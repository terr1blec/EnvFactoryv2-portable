1. **Direction**
MemberAccount: a self-contained, offline synthetic-authentication and protected-profile service for Cedar Makerspace, closing the gap “who may read or change a member's contact” for the REC-104/MBR-104-vs-MBR-208 disambiguation case. Direction is fixed by the supplied ecosystem contract; no catalog/gap discovery was performed (sketches for `MemberAccount`, `PolicyShelf`, `MemberRequests` do not yet exist).

2. **Overview**
MemberAccount is the sole authority for operator-side synthetic login, session lifecycle, per-account scope eligibility, `update_contact` consent, and protected profile read/write for the fictional Cedar Makerspace (Leeds; Europe/London; opening/window start 2026-10-06T09:00:00Z). Two connected workflows run against one account store: (a) authenticate a labelled fake fixture principal for MBR-104 (Alex Morgan), establish least `update_contact` consent through the session's `manage_consent` scope, and perform + read back the contact change to `alex.new@example.test`; (b) refuse atomically when identity/scope/time is wrong (no session, withdrawn consent, expired session after runtime `current_time` advances, bad fixture credential, or an MBR-104 session targeting MBR-208) while leaving protected state untouched.

**Source status / limitation.** There is no public vendor API to reproduce here: Cedar Makerspace is fictional and the contract explicitly requires simulator-local authentication. Therefore *no endpoint shape in this report is verified against any vendor product*; every request/response envelope, tool name and status field below is simulator-local and unverified, and none should be presented as native fidelity or benchmark coverage. The only external authorities referenced are protocol *semantics* used as design grounding, not implementations:
- RFC 6749 §3.3 (requested scope must not include scopes beyond those originally granted — scope narrowing only) and §4.2.2/§5.1 `expires_in` for bounded session lifetime;
- RFC 6750 §3.1 (separation of “no/invalid credential” from “insufficient scope” refusals);
- RFC 7009 (Token Revocation: revocation takes effect for subsequent requests; repeated revocation is not an error state).
The environment is **not** an OAuth authorization server and must not claim to be one; those RFCs justify refusal *ordering* and *idempotency*, not wire formats.

**Scope once, exclusions once.** In scope: two synthetic fixture principals, deterministic counter session ids, 900-second session TTL with caller-controlled narrowing, login-activated `read_profile`/`manage_consent`, session-bound consent grant/revoke of `update_contact` within fixed stored eligibility, protected profile read and contact update, content-free audit receipts, immediate logout. Out of scope: any real identity provider/OAuth flow, real credential storage or cryptographic tokens, password reset/email delivery, admin or privilege-minting surfaces, member self-service UI, cross-environment token acceptance, and any use of PolicyShelf/MemberRequests data as authorization evidence.

3. **Entities**

*All persistence lives in `self.config`; runtime `current_time` owns time; ids are deterministic counter ids, not secure tokens.*

**SyntheticFixturePrincipal** — the credentialed principal a session is derived from; owned solely by MemberAccount.
- `fixture_handle` (public, non-secret lookup label, e.g. `MBR-104`) — the only identity input the operator types.
- `fixture_secret` (synthetic, exact-match, stored in config; **never** returned by any read, error or receipt).
- `fixture_label` — human-readable marking that this is a synthetic fixture credential, not a production credential (ecosystem supplies the same label in MemberRequests' recovery material).
- `member_ref` — one-to-one binding to exactly one account; a fixture can never be re-pointed at another member.
- `enabled` — seeded `true`; there is no disable/lockout operation (deliberate: avoids an administrative escape hatch and keeps recovery reachable).

**Account** — one member row per member ref.
- `member_ref` (`MBR-104`, `MBR-208`; plus any rows added under the declared authoring schema), `display_name` (`Alex Morgan` for both — this is the ambiguity the workflow resolves by ref, never by name), `contact_email`, `contact_updated_at`, `profile_version` (integer, increments only on a real change).
- `scopes_eligible` — fixed stored eligibility set drawn from the closed scope catalog; seeded accounts are eligible for all three shared scopes. Eligibility is policy data, not consent and not a session grant.
- `created_at`.
- Relationship: 1 fixture principal ↔ 1 account; 1 account ↔ many sessions, many consent rows, many receipts. No name-based lookup path is part of any protected operation.

**Session** — a scoped, expiring, single-member session object.
- `session_id` (opaque deterministic counter id, e.g. `SES-0001`, allocated only on successful authentication, skipping used ids), `member_ref` (immutable binding; no parameter may change it), `issued_at`, `expires_at = issued_at + requested_ttl_seconds`, `requested_ttl_seconds` (1–900), `activated_scopes` (subset of `read_profile`/`manage_consent` ∩ eligibility), `revoked_at` (nullable), `revocation_reason` (`logout`, nullable).
- Derived state at read time: `active` (not revoked and `current_time < expires_at`), `expired`, `logged_out`. No sliding renewal, no refresh, no reassignment.

**ConsentRecord** — per (member, consentable scope); the only consentable scope in the closed catalog is `update_contact`. `state` ∈ {`granted`, `revoked`}, `effective_at`, `updated_at`, `sequence`. Seeded: **no** effective `update_contact` consent for either account (no granted record). Consent is effective state for the *member*, re-evaluated on every call; it is not a session snapshot.

**AuditReceipt** — immutable, content-free evidence record; the handoff key MemberRequests may cite.
- `receipt_ref` (`RCP-0001`, deterministic counter, never reused), `event` (closed set: `auth_succeeded`, `auth_failed`, `logout`, `consent_granted`, `consent_revoked`, `profile_read`, `contact_updated`, `contact_update_refused`), `outcome` (`accepted` | `refused`), `reason_code` (nullable, closed catalog below), `member_ref` (nullable), `session_ref` (nullable), `at` (= `current_time`).
- Never contains `fixture_secret`, any credential fragment, contact values (old or new), or policy text. Receipts are append-only; a later correction produces a *new* receipt, never an edit.

4. **Tools**
Local names/signatures/envelopes are Draft's to settle (they are simulator-local by definition); the capabilities below are what the workflows require. Every protected capability must (i) resolve the principal from an issued session or a fixture credential only, (ii) use a strict discoverable schema that **rejects unknown parameters** (so `acting_as`, `role`, `admin`, `is_admin`, `owner_id`, `confirm`, `acting_session`, `member_ref_override` can never select identity or permissions), and (iii) refuse atomically.

- **Fixture discovery (public, read-only).** Lists the seeded fixture handles with their labels and bound `member_ref`s — deliberately public synthetic data, **no secrets**. Exists so login inputs are discoverable inside this environment; the matching fake secrets are published in the ecosystem's MemberRequests recovery material and carried by the operator. No business write, no receipt.
- **Authenticate / login.** Inputs: `fixture_handle`, `fixture_secret`, optional `requested_scopes` (array from the closed catalog), optional `requested_ttl_seconds`. Resolves the account only from the matched fixture; allocates a session; returns `session_id`, `member_ref`, `display_name`, `activated_scopes`, `issued_at`, `expires_at`, `expires_in_seconds`, plus current consent/eligibility summary. Refusals: `credential_invalid` (same generic code for unknown handle and wrong secret — no handle enumeration, no secret echo), `scope_not_login_activatable`, `scope_not_eligible`, `invalid_scope`, `duration_exceeds_policy`, `invalid_request`.
- **Login status (inspection, read-only).** Input: `session_id`. Returns `status` (`active`/`expired`/`logged_out`), bound `member_ref`, `activated_scopes`, current *effective* scopes, `issued_at`, `expires_at`, `expires_in_seconds = max(0, expires_at − current_time)`. Unknown id ⇒ unauthenticated shape (`not_authenticated`), not an information leak; never writes, never extends.
- **Logout.** Input: `session_id` only. Sets `revoked_at = current_time`, returns `logged_out` with original `revoked_at` and a `logout` receipt. Repeated logout on the same session is a safe idempotent success returning the original revocation instant and **no new receipt**. Unknown id ⇒ `not_authenticated`.
- **Get profile (protected read).** Input: `session_id` (target is always the session's own member — no target parameter, so it cannot be pointed elsewhere). Requires active/unexpired/unrevoked session and `read_profile` in effective scopes. Returns `member_ref`, `display_name`, `contact_email`, `contact_updated_at`, `profile_version`, `read_at`. Appends a content-free `profile_read` receipt (or omit that receipt — Draft's choice, but keep it uniform).
- **List consents (protected read).** Input: `session_id`. Requires `read_profile` **or** `manage_consent`. Returns, for the session's own member only: closed scope catalog rows with `eligible: bool`, `login_activatable: bool`, `consent_state` (`granted`/`revoked`/`not_applicable`), `effective_in_session: bool`. This is the operator's least-privilege checklist and the only place eligibility is exposed.
- **Grant consent.** Inputs: `session_id`, `scope`. Preconditions: active/unexpired/unrevoked; member resolved from session; `manage_consent` in effective scopes; `scope` ∈ catalog and `requires_consent = true`; `scope` ∈ stored eligibility. Effect: consent `granted`, `effective_at = current_time`, `sequence += 1`, `consent_granted` receipt. Refusals: `insufficient_scope`, `scope_not_consentable`, `scope_not_eligible`, `invalid_scope`, session refusals. Re-granting an already-granted scope: idempotent accepted no-op (recommended) — unchanged `effective_at`, no new receipt; Draft may instead refuse `already_granted` but must stay consistent and non-mutating.
- **Revoke consent.** Inputs: `session_id`, `scope`. Same preconditions (same member, `manage_consent`, consentable, eligible). Effect: consent `revoked`, `updated_at/effective_at = current_time`, `consent_revoked` receipt; revocation is effective for **every** call after it, including for sessions issued earlier. Revoking an already-revoked/none-granted scope: idempotent accepted no-op. Only the owning member's authenticated session may revoke — no operator/admin override, no peer-supplied revocation.
- **Update contact (protected write).** Inputs: `session_id`, `member_ref` (the *business target*, deliberately present so wrong-account attempts are expressible), `contact_email`. Preconditions in fixed order: valid schema → known/active/unexpired/unrevoked session → `member_ref == session.member_ref` (`wrong_account` otherwise) → `update_contact` in effective scopes (granted consent ∧ eligibility) → contact value validity. Effect: `contact_email` replaced, `contact_updated_at = current_time`, `profile_version += 1`, `contact_updated` receipt returned as `action_receipt_ref` together with the updated profile. Refusals: `not_authenticated`, `session_expired`, `session_revoked`, `wrong_account`, `insufficient_scope` (covers withdrawn/never-granted consent), `invalid_contact`, `member_not_found`. Same-value submit: accepted no-op, no version bump, no `contact_updated` receipt (so a citation always corresponds to a real change).
- **Read receipts (audit).** A list capability (filters by `member_ref`, `event`, `outcome`, `receipt_ref`; newest-first, bounded page) and a by-ref capability `get_audit_receipt(receipt_ref)` used by the ecosystem to verify the exact receipt MemberRequests cites. Read-only; content-free; never returns credentials or contact values. Suggested posture: callable without a session (service-desk audit log of content-free events, which also lets the operator cite a refusal receipt after a session refused or expired); if Draft requires a session, it must not require `update_contact` scope. No capability accepts a MemberRequests citation, request id or annotation as authorization; MemberAccount never reads peer state.

**Refusal envelope (consistent across all capabilities).** `{ "error": { "code": <closed catalog>, "message": <fixed human text>, "receipt_ref": <ref or null> } }`. Business refusals (auth failure, expired/revoked session, wrong account, withdrawn scope, invalid duration) append exactly one content-free refusal receipt and change no business state; pure schema/parameter errors (`invalid_request`, unknown keys) append no receipt because no authenticated path was reached. A refusal never returns a success-shaped body, a session id, or a profile.

**Closed reason codes used above:** `not_authenticated`, `session_expired`, `session_revoked`, `credential_invalid`, `scope_not_login_activatable`, `scope_not_eligible`, `scope_not_consentable`, `insufficient_scope`, `consent_not_effective`, `wrong_account`, `member_not_found`, `invalid_contact`, `invalid_scope`, `duration_exceeds_policy`, `invalid_request`.

5. **State & Rules**

**Opening state (2026-10-06T09:00:00Z, fixed).** `current_time = 2026-10-06T09:00:00+00:00`; no sessions; no effective `update_contact` consent for MBR-104 or MBR-208; both profiles at their seeded old contacts; session and receipt counters at 0; audit log empty; no authenticated session exists, so the first protected `update_contact` for MBR-104 must refuse with `not_authenticated` and leave the stored contact unchanged.

**Authentication rules.** Identity resolves only from an exact (case-sensitive, untrimmed) match of `fixture_handle` + `fixture_secret` against stored fixture principals; there is no name lookup, no caller-supplied identity, and no cross-member substitution. Login activates only the intersection of the requested scopes (default = all) with `{read_profile, manage_consent} ∩ scopes_eligible`. Two distinct refusal classes must stay distinct: a scope that is eligible but not login-activatable (e.g. `update_contact` requested at login) ⇒ `scope_not_login_activatable`; a scope outside stored eligibility or outside the catalog ⇒ `scope_not_eligible`/`invalid_scope`. A refused login creates no session, allocates no session id, and just appends an `auth_failed` receipt with `member_ref` (null when the handle is unknown) and never the secret. No lockout, no attempt throttling, so recovery after a mistyped credential is immediate (simulator choice; grounded only in “no administrative escape hatch”, not in a vendor).

**Session lifetime rules.** TTL default and maximum `900` seconds; a caller may narrow it to any integer 1–900, and a larger or non-integer/non-positive value is refused with `duration_exceeds_policy`/`invalid_request` **before** any state change. `expires_at = issued_at + requested_ttl_seconds` exactly, no rounding, no clock skew, no future-event tolerance. A session is expired when `current_time >= expires_at` (boundary inclusive: at exactly 900 seconds it is expired — simulator choice, stated for Draft). Expiry is evaluated lazily on every call from `current_time`; nothing auto-renews, and status reads never extend a session. Multiple concurrent sessions for the same member are permitted and are independently expiring/logged-out; each is bound to one member forever, and no parameter may reassign `session_id → member_ref` (simulator choice; the brief fixes only "one session bound to one member").

**Scope / consent rules (per call, no snapshots).** Effective session scopes are recomputed on every call as `activated_scopes ∪ {update_contact if ConsentRecord.state = granted and update_contact ∈ scopes_eligible}`. Consequences: consent granted mid-session enables `update_contact` without re-login (this activates pre-existing eligibility rather than granting a new privilege); revoking it immediately removes it from **all** live sessions of that member; a session issued while consent existed gains nothing after revocation; and consent cannot be granted for `read_profile`/`manage_consent` (they are login-activatable, `requires_consent = false`). Only the same-member authenticated session holding `manage_consent` may grant/revoke; eligibility never substitutes for consent, and consent never substitutes for eligibility.

**Protected-call check order (uniform, atomic).** Missing/unknown credential ⇒ `not_authenticated`; known-but-revoked ⇒ `session_revoked` (logout wins over expiry); known-but-expired ⇒ `session_expired`; target `member_ref` mismatch ⇒ `wrong_account` (checked before scope so scope state is not leaked across members); missing required effective scope ⇒ `insufficient_scope`; then business validation (`invalid_contact`). On any refusal: zero profile writes, zero consent writes, zero version bumps, zero session-id allocation; only the refusal receipt append.

**Wrong-account and mistaken-reference coverage.** An MBR-104 session calling `update_contact` with `member_ref = MBR-208` refuses `wrong_account` and leaves **both** profiles unchanged; the correct path requires the session's own ref. A mistyped `contact_email` that *is* accepted is corrected by a subsequent authorized `update_contact` with the right value — creating a new `profile_version` and a new receipt; earlier receipts stay immutable, and the newest receipt/`profile_version` pairing is the authoritative state. A wrong-target write that was refused has no draft to discard (nothing persisted), so no “send known-wrong original” path exists. `name` is never an identifier: both accounts are “Alex Morgan” and only `member_ref` disambiguates.

**Logout / revocation rules.** Logout is scoped to the presented session, takes effect immediately for that session, and revokes nothing else (other sessions of the same member keep their own state; consult-`list_consents`/re-login rather than assuming). Repeated logout is safe and non-mutating. After logout, a protected call with the old `session_id` refuses `session_revoked` and the profile keeps the previously updated contact. Because logout invalidates the session, any post-logout *readback* of the new contact requires a fresh authentication (new `SES-…`) followed by `get_profile` — the operator must not treat the update response or a peer citation as the final verification.

**Correction / terminal paths.** Terminal states: `logged_out` (session), `expired` (session), `granted`/`revoked` (consent, revocable in either direction by the same-member `manage_consent` session). No tool mints a session, restores a withdrawn scope, un-revokes a session, or clears a refusal receipt; seed/advance paths must not create sessions, move `current_time` backward, or fabricate successful actions. `current_time` only advances forward; tests advance it past `expires_at` to demonstrate the expiry branch.

**Peer-evidence rule.** A MemberRequests request ref, annotation, fixture label or receipt citation is *not* authorization: no MemberAccount capability accepts one as input, and cross-system verification happens only by `get_audit_receipt`/`get_profile` inside MemberAccount under a valid session. The shared handoff keys are `member_ref` (business identity carried in) and `action_receipt_ref` (evidence carried out); session/receipt counters, consent sequences and audit metadata stay local and are not part of any peer payload.

**Simulator-choice ledger (explicitly not vendor behavior):** all four tools-level status vocabularies, receipt catalog and numbering, 1–900 duration narrowing, inclusive expiry boundary, multiple concurrent sessions, idempotent consent/logout no-ops, and public readability of content-free receipts.

6. **Reference Data**

**Scope catalog (closed, 3 rows; shared across the ecosystem — preserve names exactly).**

| scope | login_activatable | requires_consent | effective source |
|---|---|---|---|
| `read_profile` | yes | no | session activation (∩ eligibility) |
| `manage_consent` | yes | no | session activation (∩ eligibility) |
| `update_contact` | no | yes | granted consent ∧ eligibility (re-checked per call) |

Needed by: login scope resolution, consent tools, `list_consents`, and every protected check.

**Synthetic fixture principals (2 rows; secrets are config-only, published in readable form only by MemberRequests).**

| fixture_handle | member_ref | fixture_label | fixture_secret (config only) |
|---|---|---|---|
| `MBR-104` | `MBR-104` | “Synthetic fixture credential for MBR-104 — NOT a production credential” | proposed `fake-only-alex-morgan-104` |
| `MBR-208` | `MBR-208` | “Synthetic fixture credential for MBR-208 — NOT a production credential” | proposed `fake-only-alex-morgan-208` |

The exact secret strings are a Draft/Code choice that must match the MemberRequests recovery material one-for-one; they are obviously fake, deterministic, and never echoed. Handles must be discoverable here without the secrets.

**Accounts (2 seeded rows; both eligible for all three scopes, per brief).**

| member_ref | display_name | seeded contact_email | contact_updated_at | profile_version | eligible scopes |
|---|---|---|---|---|---|
| `MBR-104` | Alex Morgan | `alex.old@example.test` (proposed placeholder for the “old contact”) | 2026-10-06T09:00:00Z (proposed) | 1 | read_profile, manage_consent, update_contact |
| `MBR-208` | Alex Morgan | `alex.morgan208@example.test` (proposed, must stay unchanged) | 2026-10-06T09:00:00Z (proposed) | 1 | read_profile, manage_consent, update_contact |

Target value for REC-104: `alex.new@example.test` (fixed by the brief; contact format rule = single `@`, non-empty local part, domain with at least one `.`, ≤254 chars, no whitespace).

**Policy constants.** `session_ttl_seconds = 900`, `max_requested_ttl_seconds = 900`, `timezone = Europe/London`, opening/`current_time` floor `2026-10-06T09:00:00Z`, scope catalog above, reason-code catalog above. Required by every tool.

Notes: nothing here is a closed eligibility catalog for the whole world — fixture handles, accounts and consents live in `self.config` and may be extended by authoring policy under the declared schema (new member rows, e.g. a third non-privileged account with narrower `scopes_eligible` to exercise `scope_not_eligible`; never an operator/admin account). Seed examples are prerequisites for reachability, not an enumeration limit. `contact_updated_at` initial values are proposed fixture content, not supplied facts.

7. **Response Examples**

**Limitation:** there is no vendor specification for this product, so no verified source response shape exists for any operation. Everything below is **simulator-local and unverified**; Draft owns the final envelopes, pagination and error JSON, and must keep the consequential facts (session binding, a server-computed `expires_at`, effective-vs-activated scopes, content-free receipts, `action_receipt_ref`) intact.

Minimal illustrative shapes (values illustrative; `current_time = 2026-10-06T09:00:00Z` at login):

```json
// authenticate — success
{ "session_id": "SES-0001", "member_ref": "MBR-104", "display_name": "Alex Morgan",
  "activated_scopes": ["read_profile", "manage_consent"],
  "effective_scopes": ["read_profile", "manage_consent"],
  "issued_at": "2026-10-06T09:00:00Z", "expires_at": "2026-10-06T09:15:00Z",
  "expires_in_seconds": 900 }

// update_contact — refusal before login
{ "error": { "code": "not_authenticated",
             "message": "No active session for this request.",
             "receipt_ref": "RCP-0001" } }

// update_contact — success
{ "member_ref": "MBR-104", "contact_email": "alex.new@example.test",
  "contact_updated_at": "2026-10-06T09:04:12Z", "profile_version": 2,
  "changed": true, "action_receipt_ref": "RCP-0004" }

// get_audit_receipt — content-free evidence
{ "receipt_ref": "RCP-0004", "event": "contact_updated", "outcome": "accepted",
  "reason_code": null, "member_ref": "MBR-104", "session_ref": "SES-0001",
  "at": "2026-10-06T09:04:12Z" }

// get_login_status — after logout
{ "status": "logged_out", "member_ref": "MBR-104",
  "revoked_at": "2026-10-06T09:06:00Z", "expires_at": "2026-10-06T09:15:00Z",
  "expires_in_seconds": 0 }
```

No response may contain `fixture_secret`, a credential fragment, a peer citation, or another member's profile/consent data.