1. **Direction**

**VaultRisk** — the risk-operations half of Harborline Bank's temporary-authorization sandbox: the member that owns per-account locks, grant-bounded release windows and forced re-locks, and that must refuse every extra, stale or unbacked unlock while leaving the account exactly as locked as it started. It fills the gap no other member can fill: authority (VaultGrants) and identity (VaultIdentity) exist independently of whether the account is *reachable* for a balance-changing action, and VaultCore cannot decide that for itself without owning lock truth.

2. **Overview**

Operator: a risk operations analyst on Harborline Bank's fraud-review queue. The analyst never verifies a person and never touches money; they take an `Active` grant reference from the authorization desk (VaultGrants), open a *time-boxed release* against the account's existing lock that can never outlive that grant, and can force a re-lock at any moment. VaultCore then re-reads the account's live lock state before posting a provisional credit, and VaultReceipts reads the resulting `LockReleased` / `LockRelocked` receipts and telemetry counts back.

**Source grounding and its limits.** VaultRisk is a fictional member of a fictional bank; there is **no vendor product or public API specification for it**, so nothing below is presented as a vendor endpoint. The semantics are grounded in real, documented mechanisms instead:

- bounded, expiring, revocable authority: OAuth 2.0 (RFC 6749 §5.1 `expires_in`, §5.2 error codes) and OAuth 2.0 Token Revocation (RFC 7009 §2.1–2.2);
- per-resource state transition with an enumerated closed state set: Stripe Issuing card `status` (`active` / `inactive` / `canceled`, updated via `POST /v1/issuing/cards/{card}`) and Marqeta Core API `POST /cards/transitions` with its enumerated transition values and reason code fields;
- a lease whose holder must act inside a bounded duration and whose transition count is itself observable: Kubernetes `coordination.k8s.io/v1` `Lease` (`spec.leaseDurationSeconds`, `spec.renewTime`, `spec.holderIdentity`, `spec.leaseTransitions`);
- assurance-strength selection: NIST SP 800-63B authenticator assurance levels (analogy for the sandbox's `Standard` / `Enhanced` strengths only);
- business basis for the credit that follows: Regulation E, 12 CFR 1005.11 (provisional credit while a consumer EFT error is investigated).

Anything below labelled *simulator choice* is a local design decision, not source behaviour.

**Scope once.** VaultRisk exposes the lock, the release, the forced re-lock and read-only state/history. It does **not** verify identity, does not issue or revoke grants, does not apply or reverse credits, does not create or clear locks as a side effect of anything else, and has **no tool that removes a lock**. Terminal safety ("the account left exactly as safe as it was") is modelled structurally: a lock is permanent once imposed; a release only suspends its enforcement for a bounded window.

3. **Entities**

All timestamps are ISO 8601 UTC (`Z`); the sandbox clock is deterministic and starts at `2026-07-20T14:00:00Z` (Mon 09:00 CDT). Durations are integer seconds. Money is not owned by this member.

**AccountRiskRecord** (this member's register of accounts it supervises; not a copy of VaultCore's account record)
- `account_reference` — stable sandbox identifier; displayed as the masked ending (`4471`). Shared identity: account ending 4471, customer Rowan Ellery.
- `customer_reference` — Rowan Ellery.
- `lock_reference` — reference of the lock currently in force on the account, or `null` when the account has never been locked.
- `case_reference` — the case the open lock relates to (`CB-2026-0714-08`); a risk-queue link, not authority.
- Seeded accounts: `4471` locked under `CardTesting`; a control account ending `8902` with no lock and no history, so "untouched" is provable rather than asserted.

**Lock** (per-account, one lock in force at a time)
- `lock_reference`; `account_reference`; `customer_reference`
- `reason` — closed set `CardTesting` | `FraudReview` | `CustomerRequest` (shared code set).
- `imposed_at`, `imposed_by` — the *original* imposition is immutable evidence; the seeded lock was imposed by the overnight card-testing sweep (system actor), not a person.
- `in_force` — boolean; once true it never returns to false. There is no unlock/clear operation anywhere in this member. *Simulator choice* derived from the brief's requirement that the account ends "locked under its original `CardTesting` lock".
- `reason_changed_at`, `reason_history` — appended only when a forced re-lock changes the reason; `imposed_at` and `imposed_by` are never rewritten.

**LockRelease** (append-only; a release may never be edited or deleted, only terminated)
- `release_reference` (local identifier, allocated by Draft)
- `lock_reference` (the lock it suspends), `account_reference`, `customer_reference`, `case_reference`
- `grant_reference` — the VaultGrants authority object this release depends on; also `grant_purpose`, `grant_strength`, `grant_expires_at` as read from the grant at creation (mirrored as immutable ceiling evidence).
- `requested_until` (nullable) and `effective_from` / `effective_until` — `effective_until = min(requested_until, grant_expires_at)` and is immutable. This is the structural guarantee that a release "can never outlive" its grant; revocation is the second, event-driven guarantee.
- `terminated_at` / `terminated_reason` — set only by a forced re-lock (`Relocked`). Expiry and grant death are **derived at read time**, never written.
- `receipt_reference`, `created_by`, `created_at`.

**LockEvent** (append-only mutation history for the account, the thing the audit analyst reads)
- `event_reference`, `account_reference`, `event_type` ∈ `LockImposed` | `ReleaseCreated` | `ReleaseTerminated` | `LockReasonChanged`
- `occurred_at`, `actor`, `reason`, `release_reference` | `null`, `grant_reference` | `null`, `case_reference`, `receipt_reference` | `null`.
- Seeded `LockImposed` (2026-07-18 sweep) predates the sandbox ledger and carries no receipt; only operator mutations emit receipts.

**Receipts owned by this member** — exactly two kinds from the shared catalogue: `LockReleased` (release created) and `LockRelocked` (forced re-lock). Payload fields the next member needs: `case_reference`, `account_reference`, `kind`, `occurred_at` (UTC), `actor`, the release/lock reference, `grant_reference`, `reason`. VaultReceipts appends; VaultRisk never edits or invents receipts.

4. **Tools**

Five focused public tools; no CRUD aliases, no separate "unlock"/"clear lock" surface (deliberately absent — a lock cannot be cleared).

1. **`get_account_risk_state`** (read-only, safe at any time, mutates nothing)
   Inputs: `account_reference`. Returns: the lock in force (reference, reason, `imposed_at`, `imposed_by`), the effective release if any (reference, `grant_reference`, `effective_from`, `effective_until`, remaining seconds), and the **single derived boolean** `locked` with the reason it is locked or the release reference that currently suspends enforcement, plus `as_of` = current sandbox time. This is the operation VaultCore calls at the moment of the adjustment and that the audit analyst calls to confirm the account is locked at the end.

2. **`release_account_lock`** (mutation; the core unlock)
   Inputs: `account_reference`, `case_reference`, `grant_reference`, `lock_reason` (the reason the analyst expects to be releasing), `requested_until` (nullable ISO 8601 UTC; omitted ⇒ the grant's expiry), `actor`, `note` (nullable).
   Effects: creates exactly one `LockRelease` with `effective_from = now`, `effective_until = min(requested_until, grant.expires_at)`; appends `ReleaseCreated` to the lock history; posts one `LockReleased` receipt. Never touches money, never verifies identity, never extends the grant.
   Refusals (all with `mutated: false`, no receipt, no history entry, and an explanation naming the failed condition plus actual vs. expected values): see R1–R9 in §5.

3. **`force_relock_account`** (mutation; the escalation path)
   Inputs: `account_reference`, `case_reference`, `reason` ∈ `FraudReview` | `CustomerRequest` | `CardTesting`, `justification` (required free text), `actor`.
   Effects: takes effect immediately; terminates any effective release with `terminated_reason = Relocked`; if `reason` differs from the in-force reason, records `LockReasonChanged` (original `imposed_at`/`imposed_by` preserved); appends the event and posts one `LockRelocked` receipt. Returns the post-state so the caller sees `locked: true` and any releases that lapsed.
   Refusals: `AccountNotLocked` (no lock in force — this member does not create locks, *simulator scope choice*), `RelockNotNeeded` (same reason already in force and no effective release — an "extra" operation), missing/blank `justification`. Does **not** need a grant reference: risk operations does not decide identity or scope.

4. **`get_release`** (read-only)
   Input: `release_reference`. Returns the immutable window, the mirrored grant facts, the derived status (`Effective` | `Lapsed — window ended` | `Lapsed — grant no longer live` | `Relocked`), `terminated_at`, and `as_of`. This is how VaultCore verifies the release it was handed, and how the caller proves the release is not effective after revocation.

5. **`list_account_lock_history`** (read-only telemetry + mutation history)
   Input: `account_reference`, optional `event_type`. Returns the ordered append-only events, plus counts the downstream audit step needs: `release_count`, `relock_count`, `effective_release` (0/1), `lock_reason_now`, `locked_now`, and `as_of`.

**Optional sandbox affordance (Draft's call):** a single explicit clock-advance operation returning the new time. If included, it must emit no receipt and must not materialise a release lapse as a mutation — expiry is evaluated at read time (§5, S4).

5. **State & Rules**

**S1 — Lock permanence and the derived lock predicate.** A lock, once imposed, is in force forever; a release only suspends enforcement for its window. The state VaultCore and the auditor read is *derived*, never stored:

```
locked(account, t) =
      lock.in_force
  and not exists r ∈ releases(account):
            r.effective_from ≤ t < r.effective_until
        and r.terminated_at is null
        and grantState(r.grant_reference, t) == "Active"
```

Consequence (grounded in the shared workflow): when the grant is revoked the release stops satisfying the predicate and the account "re-reports" as locked under its **original** `CardTesting` lock, with **no** new lock record, no new event and no `LockRelocked` receipt — the five-receipt chain stays exactly five. Grant death is therefore a peer-owned fact read live by reference (the same live read VaultCore performs); the time ceiling (`effective_until ≤ grant_expires_at`) guarantees safety even if a peer read is unavailable.
*Design note for Draft:* if cross-member live reads are not available, keep the immutable ceiling as the primary guard and record the grant's last-read state on the release; a revocation then lapses the release on VaultRisk's next state read, which is what the brief describes. Do not let a missing peer read *widen* a release.

**S2 — Release eligibility (R1–R9, all refusals non-mutating).**
- **R1 `GrantNotFound` / `GrantNotActive`** — grant reference unknown, or its state is `Revoked`, `Expired` or `Consumed`. Only `Active` is live. (RFC 7009 §2.2 analogue: a dead authority is dead for every dependent resource.)
- **R2 `GrantAccountMismatch`** — grant's account ≠ `account_reference` of the lock. Binding is one account, one purpose.
- **R3 `PurposeNotReleaseEligible`** — grant purpose ≠ `DisputeReview`. `BalanceReview` requires only `AccountRead` and "never changes a balance", and read-only review "never needs a lock release", so a release for it is refused at the source of the unlock rather than only later at VaultCore.
- **R4 `LockReasonMismatch`** — `lock_reason` ≠ the reason currently in force (e.g. the account has already been re-locked under `FraudReview`).
- **R5 `ReleaseAlreadyEffective`** — an effective release already exists for the account. The brief's own rule: a second release while one is effective is refused.
- **R6 `ReleaseAlreadyExistsForGrant`** — this grant reference has already backed a release, including one that has lapsed or been re-locked. A grant is single-use for unlocking, so an "extra unlock" (release → relock → release again) is refused by state, not by convention. *Simulator choice*, derived from "a second release … is a failure even if it is undone later".
- **R7 `RequestedWindowExceedsGrant`** — `requested_until` later than `grant_expires_at`. Refused rather than silently clamped: a clamp is a partial mutation of an operator's stated intent. *Simulator choice* (the brief only fixes the ceiling).
- **R8 `ReleaseWindowEmpty`** — `requested_until ≤ now`, or the grant has already expired. A zero-width release must never exist.
- **R9 `AccountNotLocked` / `AccountUnknown`** — nothing in force to release (e.g. control account 8902), or the account is not in the register. Prevents a release from "creating" protection state.
Every refusal states the missing condition, the observed value and the expected value, returns `mutated: false`, and leaves the lock, the release set, the history and the receipt ledger untouched — a rejected transition is invisible to VaultReceipts by design.

**S3 — Revocation and expiry never extend authority.** At creation the window is capped at `grant_expires_at`; thereafter it can only shrink (revocation or `Consumed` grant state → release not effective; forced re-lock → release terminated). VaultRisk never re-releases under a dead or already-used authority, never renews, and has no operation that increases `effective_until`. This is the "grant and withdraw action permissions dynamically as conditions change" requirement viewed from the risk side.

**S4 — Time is evaluated, not swept.** Expiry is a read-time predicate against the deterministic clock; passing a boundary emits no receipt and writes no event. This keeps the case's receipt chain at exactly `VerificationRecorded → GrantIssued → LockReleased → CreditApplied → GrantRevoked` (main path) or `… → LockReleased → LockRelocked → GrantRevoked` (escalation path) with zero `CreditApplied`.

**S5 — Independent verification and untouched control state.** After the terminal revocation:
- `get_account_risk_state("4471")` ⇒ `locked: true`, reason `CardTesting`, `imposed_at` unchanged at 2026-07-18, no effective release.
- `get_release(<release>)` ⇒ status `Lapsed — grant no longer live`, `terminated_at: null` (it was never re-locked).
- `list_account_lock_history("4471")` ⇒ `release_count: 1`, `relock_count: 0`, `effective_release: 0`.
- Control account `8902` ⇒ no lock, empty history, identical before and after; any attempt to release there is refused R9 with no mutation.
Re-running any read is safe and changes nothing.

**S6 — Failure and recovery (recorded, not repaired).** If risk escalates after the release (second disputed merchant), `force_relock_account(reason: FraudReview, justification: …)` ends the release immediately; VaultCore's next check sees `locked: true` and refuses the credit, leaving 2,317.45 USD. The recovery the bank actually permits is **closure, not repair**: Priya must revoke the grant (VaultGrants) so the case is fully accounted; a further release under that grant is refused R6, and re-verify/re-grant is a new authority object with its own references. The `LockRelocked` receipt and the lapsed release both stay visible — an erroneous re-lock is detectable evidence, never erased. A pre-emptive failure is also covered: releasing against the mistaken `BalanceReview` grant is refused R3, nothing mutates, and the operator recovers by revoking that grant and citing the `DisputeReview` grant instead.

**S7 — Caller assertions cannot override predecessor facts.** The grant's state, account, purpose and expiry are read from VaultGrants, not taken from the caller's `lock_reason` or note; the caller's `lock_reason` is only a precondition to be checked (R4). Risk never judges identity or scope and never moves money; the case-owner never decides locks.

**Open/uncertain items left to Draft:** whether a grant reaching `Consumed` after the single credit should read as "not live" for S1 (it does not change the completed case, because revocation follows; treating only `Active` as live keeps the terminal predicate simple), and whether the risk-queue entry should hard-cross-check `case_reference` against the account (recommended: refuse `CaseAccountMismatch` for the seeded 4471 entry).

6. **Reference Data**

Static shared code sets, used by the refusals and the derived predicate above (closed vocabularies — do not extend):

| Set | Values | Used by |
|---|---|---|
| Grant states | `Active`, `Revoked`, `Expired`, `Consumed` | R1, S1 (`Active` is the only live state) |
| Lock reasons | `CardTesting`, `FraudReview`, `CustomerRequest` | `release_account_lock.lock_reason`, `force_relock_account.reason`, R4 |
| Purposes | `DisputeReview`, `BalanceReview` | R3 (`DisputeReview` is the only release-eligible purpose) |
| Receipt kinds (this member's) | `LockReleased`, `LockRelocked` | receipt emission only |

Prerequisite account state this member needs to be reachable (seeded, not a closed world):

| `account_reference` | Customer | Lock | Reason | `imposed_at` | Case |
|---|---|---|---|---|---|
| `…4471` | Rowan Ellery | in force | `CardTesting` | 2026-07-18 (overnight sweep, system actor; exact clock time is a fixture choice) | `CB-2026-0714-08` |
| `…8902` | sibling/control account | none | — | — | — |

The upstream facts VaultRisk must receive from VaultGrants for any release to be possible: an `Active` grant reference with `account_reference` `…4471`, purpose `DisputeReview`, the scopes `AccountRead` + `ProvisionalCredit`, and `expires_at` (for the case workflow, 30 minutes from issue ⇒ 14:30Z when issued at 14:00Z). These are peer-owned and mutable by their owner only; VaultRisk reads them and never rewrites them.

7. **Response Examples**

No public vendor specification exists for VaultRisk, so no source response shape can be reproduced here. The authoritative response facts are the derived predicates and refusal semantics in §5 (S1, S2) and the counts in tool 5 of §4; the concrete JSON envelopes, identifiers, pagination and error body shape are simulator-local and left to Draft.

Real contracts that were used only as semantic precedent, not as VaultRisk's wire format: OAuth 2.0 token response `expires_in` and §5.2 error codes (RFC 6749), revocation handling returning success for an already-dead token (RFC 7009 §2.2), Stripe Issuing card `status` transitions, Marqeta `POST /cards/transitions`, and Kubernetes `Lease` `leaseDurationSeconds` / `leaseTransitions` (coordination.k8s.io/v1). If Draft wants a policy-citation field on a refusal, cite the sandbox rule (e.g. "PurposeNotReleaseEligible") rather than a vendor error name.