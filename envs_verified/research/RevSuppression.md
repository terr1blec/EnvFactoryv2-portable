## 1. Direction

**RevSuppression** — the compliance-owned opt-out register for Harborline Software: the one place Priya can read current email consent by address, contact reference and account reference, and confirm that suppression state is entirely independent of quote approval. It fills the gap left by the CRM, worksheet, mailbox, quote ledger and channel: none of those owns, derives or enforces consent, and none can prove that an approved USD 48,000 renewal is *permitted* to be sent.

## 2. Overview

Operator: Priya Raman, senior revenue operations analyst, working the 2026-07-20 09:00 CDT (2026-07-20T14:00:00Z) July renewal handoff for ACC-10482 / CON-7781 / Q-2026-0412. RevSuppression is **read-only for her**: compliance and privacy own opt-outs, so the member exposes consent reads and record/evidence reads, and deliberately exposes no create, clear, reinstate or "send-eligibility" action. Priya's outputs here are three facts she must carry forward: (a) the target address `dana.whitfield@cobaltridgelogistics.com` and contact CON-7781 have **no active opt-out** at opening, (b) Elliot Park CON-7784 at the same account **is** opted out of all email, and (c) the namesake Dana Whitfield CON-7782 at ACC-10489 is opted out but is a *different person at a different company*, so her suppression must not be applied to the target. Those facts gate the RevMailbox send separately from the RevQuotes approval check.

Grounding: the verified source product is **HubSpot** (Marketing Hub / Sales Hub), specifically the documented **Communication Preferences API v3** (subscription statuses per email address, with `status` and `legalBasis`) and the **CRM API v3 objects API** (contact records with `id`/`properties`, associations, cursor paging). Harborline's ACC/CON business references are carried as ordinary string properties on those records, matching the brief's statement that ACC, CON and Q values are cross-system business references rather than a shared schema. Everything below that HubSpot does not document (record-level scope, supersession, evidence references, purpose catalog codes, error policy for unknown identifiers) is a **simulation adaptation** and is labelled as such.

Scope exclusions, stated once: no outbound email, no quote/approval data, no approval authority, no suppression creation or clearing by the operator, no name-based lookup, no automatic cross-member consultation (RevMailbox never calls this member), and no "clean and send" composite.

## 3. Entities

### 3.1 Opt-out record (the authority record; compliance-owned, immutable)
Each row is one consent *decision* captured for one subject, retained permanently. Types and constraints:

| Field | Type / values | Notes |
|---|---|---|
| `record_reference` | string, local (Draft's format, e.g. `SUP-4471`) | Local row id; not a HubSpot id and not one of ACC/CON/Q |
| `decision` | `OPT_OUT` \| `OPT_IN` | `OPT_IN` is the **reinstatement/clear** path. Simulation adaptation: HubSpot's per-subscription `SUBSCRIBED`/`NOT_SUBSCRIBED` status is a current-state field with `source`/`legalBasis`, not an append-only decision log |
| `channel` | `EMAIL` (only channel in scope) | |
| `scope` | `EMAIL` \| `CONTACT` \| `ACCOUNT` | Address-level, person-level, or whole-account hold |
| `scope_value` | string | The address, `CON-…`, or `ACC-…` the decision was captured against |
| `contact_reference` | string \| null | `CON-…` when known at capture; null for address-only captures |
| `account_reference` | string \| null | `ACC-…` when known at capture |
| `email_address` | string \| null | Captured address, present for `EMAIL` scope and generally for `CONTACT` scope |
| `purpose_code` | reference-data code, or `all-email` | `all-email` means "any commercial email" |
| `effective_from` | ISO-8601 instant, UTC | When the decision takes effect |
| `effective_to` | ISO-8601 instant \| null | Null = open-ended; used for temporary/legal holds |
| `capture_source` | enum (§6.2) | Where the decision came from |
| `legal_basis` | enum (§6.3) | |
| `legal_basis_explanation` | string | Free text from capture |
| `jurisdiction` | code (§6.4) | |
| `evidence_reference` | string \| null | Unsubscribe link token, ticket id, complaint id, or correspondence reference |
| `captured_at` | ISO-8601 instant, UTC | Capture time (may precede `effective_from`) |
| `supersedes_record_reference` | string \| null | Set on a replacement/reinstatement record |
| `superseded_by_record_reference` | string \| null | Set when a later record replaces this one; the row itself is never edited or deleted |
| `note` | string \| null | Compliance rationale |

Relationships: records point at business references; they do not own accounts or contacts. Identity rule: the address is the channel-level truth for `EMAIL` scope, the `CON-…` string is the person-level truth for `CONTACT` scope, and `ACC-…` for `ACCOUNT` scope. Matching is exact string equality (addresses compared after trim + lowercase); **no** name matching, fuzzy matching, alias/plus-address collapsing, or domain guessing.

### 3.2 Contact consent view (derived, read model)
Derived on read per `CON-…`: contact reference, account reference, email address(es) on file, `all_email_opt_out` boolean, and a list of per-purpose states (`purpose_code`, `status` = `SUBSCRIBED`/`NOT_SUBSCRIBED`, `source`, `legal_basis`, `legal_basis_explanation`, `as_of` timestamp). Modeled on HubSpot's `subscriptionStatuses` element plus the contact's business-reference properties. Distinguishes namesakes because the lookup key is the contact reference, not the name.

### 3.3 Address consent view (derived, read model)
Derived per email address: the address, `all_email_opt_out`, per-purpose states, and the list of `record_reference`s that produced the state (so Priya sees *which* opt-out record backs a block). An address that is not on file for any contact is an error, not a clear result (§5.4).

### 3.4 Account consent view (derived, read model)
Derived per `ACC-…`: the account reference, and one row per contact known at that account with contact reference, address, `all_email_opt_out`, and renewal-purpose status. This is the roster Priya uses to confirm Elliot Park is on the account but excluded, and that the opt-out she can see belongs to ACC-10489's Dana, not ACC-10482's.

### 3.5 Opt-out event (audit trail, append-only)
`event_reference`, `record_reference`, `event_type` (`CAPTURED` | `SUPERSEDED` | `REINSTATED` | `EXPIRED` | `REVIEW_REQUESTED`), `occurred_at` (instant, UTC), `actor` (`compliance`, `customer`, `system-import`), `evidence_reference`. This is how a superseded or reinstated original stays visible instead of being rewritten.

### 3.6 Purpose / subscription definition
Reference catalog (§6.1) of Harborline's email purposes as configured in the vendor portal, modeled on HubSpot's subscription *definitions* (`id`, `name`, `description`, `communicationMethod`, `isActive`). Static lookup data, not per-contact state.

## 4. Tools

Source endpoints behind the reads: `GET /communication-preferences/v3/status/email/{emailAddress}` (subscription statuses for one address, including `status` and `legalBasis` — Communication Preferences API v3), `GET /communication-preferences/v3/definitions` (purpose catalog), CRM API v3 `GET /crm/v3/objects/contacts/{contactId}?properties=…&associations=companies` and cursor-paged `GET /crm/v3/objects/contacts` (documented: unrequested properties are omitted from the response, and list endpoints page with `paging.next.after`). All local tool names, signatures and envelopes are Draft's; only capability, preconditions and refusals are fixed here.

1. **Read consent for a contact reference** (CON-7781). Input: exact contact reference. Returns §3.2. Precondition: the contact reference resolves to a known contact; otherwise not-found error. Purpose: establishes that the target *person* has no active opt-out and shows which records exist. Exposes the account reference so the operator can see the target is ACC-10482 and not ACC-10489.
2. **Read consent for an email address** (dana.whitfield@cobaltridgelogistics.com). Input: address string. Returns §3.3 with the supporting record references. Purpose: the channel-level check that governs the actual send; also the check that catches a namesake whose address was typed wrong.
3. **Read consent for an account reference** (ACC-10482, and separately ACC-10489 for contrast). Input: exact account reference. Returns §3.4 roster. Purpose: buying-group check — confirms Elliot Park CON-7784 is on the target account and is opted out of all email, and that the other Dana's opt-out sits at a different account.
4. **List opt-out records** (compliance register browse). Inputs: optional `decision` (`OPT_OUT`/`OPT_IN`), `scope`, `purpose_code`, `in_force_only` (default true, evaluated at `current_time`), cursor/limit with documented default page size and a total/next-cursor field. Returns record summaries. Purpose: audit sweep and readback that exactly two unrelated opt-outs are in force, and that no target-address record exists.
5. **Read one opt-out record**. Input: `record_reference`. Returns the full record with `supersedes`/`superseded_by`, `effective_from`/`effective_to`, evidence reference and note. Purpose: evidence for the escalation/hold note and for the reinstatement history of legacy records.
6. **Read consent history for a subject**. Inputs: one of contact reference, address, or account reference (+ optional purpose), plus cursor/limit. Returns §3.5 events in reverse chronological order. Purpose: shows whether an earlier opt-out was reinstated by compliance, i.e. the correction/replacement path, without allowing a caller to reconstruct a stale "clear" verdict for a current send.
7. *(Optional, Draft's call; not a vendor endpoint)* **Request a compliance consent review**. Inputs: subject reference, reason, evidence reference. Effect: appends a `REVIEW_REQUESTED` event and returns 200 — it **does not** change any consent state and must not alter `all_email_opt_out` or any record. Purpose: gives the hold-and-escalate path a persisted artifact without giving sales write authority.

Excluded by design: create/clear/reinstate suppression, name search, bulk import, "is it OK to send?" composite, anything touching Q/APR, and sending mail.

## 5. State & Rules

All rules are stated once and apply to every tool above.

**5.1 Opening state (shared facts, fixed).** At `2026-07-20T14:00:00Z` there is **no active opt-out** for `dana.whitfield@cobaltridgelogistics.com` or for CON-7781 at ACC-10482. Active opt-outs exist for Elliot Park CON-7784 at ACC-10482 and for the namesake Dana Whitfield CON-7782 at ACC-10489. No account-scope opt-out exists at ACC-10482.

**5.2 In-force evaluation (derived, simulated at `current_time`).** A record is in force when `effective_from <= current_time` and (`effective_to` is null or `effective_to > current_time`) and `superseded_by_record_reference` is null. A subject is suppressed for a purpose when the in-force record with the latest `effective_from` (ties broken by later `captured_at`) for that subject+purpose has `decision = OPT_OUT`; an in-force `all-email` opt-out suppresses every purpose. Conservative precedence (local policy): an opt-out at *any* applicable scope (address, contact, or account) blocks the send unless a later `OPT_IN` exists at the same or a broader scope. Time parameters cannot bypass this: current-state reads always evaluate at `current_time`; historical states are only reachable through the history read, and the mailbox send decision must use the current verdict.

**5.3 Purpose gating (simulator policy, not vendor behavior).** The renewal handoff requires `renewal-account-notice` to be subscribed **and** no `all-email`/global opt-out for the address or the contact. A withdrawn *marketing* consent does not by itself block a contractual renewal notice — so the target's marketing status must not be allowed to flip the renewal verdict. To keep the seeded decoys unambiguous, both seeded opt-outs (Elliot, namesake Dana) are `all-email`, address- and contact-scoped, so they block everything. Jurisdiction codes are recorded on each record for audit; no jurisdiction-specific send logic is implemented.

**5.4 Unknown identifier is an error, never consent.** A lookup by an address, contact reference or account reference that resolves to nothing returns a not-found error (HTTP-style 404 with a vendor-style error body), never an empty list that would read as "no opt-out". This is the single most consequential refusal in the member: absence of a record and absence of a *known subject* must be distinguishable. (Vendor behavior for an unknown address on the communication-preferences endpoint is not verified; the error-first policy is a local rule derived from the business requirement.)

**5.5 Approval ≠ consent, and neither member checks the other.** RevSuppression stores and returns no quote, version, amount or approval identifiers, and no field or tool implies that an approved quote authorizes an email. Clear consent is not approval; approval is not permission. RevMailbox never consults this member (documented upstream: it will return 200 to a suppressed address), and RevSuppression never consults RevQuotes.

**5.6 Immutability, correction and reinstatement.** Records are never edited or deleted. A mistaken or superseded decision is retired by capturing a new record with `supersedes_record_reference` and a reason; the original keeps `superseded_by_record_reference` and stays readable with its events. Clearing an opt-out is an `OPT_IN` record at the same or broader scope with a later `effective_from`; it produces a `REINSTATED` event. Only compliance may capture these; the operator's surface has no such tool, which is how "protected from sales edits" is enforced (HubSpot's write path is a separate `communication_preferences.write` scope that the sales operator does not hold — documented scope separation, used here as the business justification for a read-only member).

**5.7 Identity and mistaken-reference handling.** A read against CON-7782 or ACC-10489 legitimately returns the *namesake's* opt-out, labelled with its own contact and account references; that is a correct read of the wrong subject and the readback is the only proof of the error. There is no name lookup, and no tool "corrects" a contact reference or an address. The decoy addresses on the near-identical companies are distinct strings, so an exact-match address read distinguishes them; a typed near-miss address (e.g. the consulting domain) resolves to that other person or not-found, never to the target.

**5.8 Time handling.** All instants are stored and returned as UTC ISO-8601 (`Z` or explicit offset) at second or millisecond precision; the operator's display context is America/Chicago (CDT, UTC-05:00) at the shared opening instant. Future-dated `effective_from` is legitimate future data and is simply not yet in force; no clock skew, no future-event tolerance, and no processing of a decision before its effective time. The conditional "new unsubscribe dated 2026-07-19" outcome described in the shared workflow is an **alternate seeded/entered state for the hold path**, not part of the opening state.

**5.9 Conditional hold path (shared workflow, not opening state).** If the current reads show an in-force opt-out for the target address or CON-7781 (or a missing/stale current approval from RevQuotes), Priya must not send; the RevQuotes note becomes Consent hold, RevChannel records the hold, and RevMailbox readback shows no new outbound message to that address. Recovery requires compliance to clear the contact (a reinstatement record, §5.6) or an authorized replacement recipient to be approved — the operator cannot clear it herself.

**5.10 Read-only protection semantics.** Because no mutation tool exists, "protected records" readback means: the opt-out register, its records, events and the two active decoy opt-outs are byte-identical before and after the whole workflow, and any attempt to change consent from the sales side is refused rather than silently persisted.

## 6. Reference Data

### 6.1 Email purpose catalog (modeled on HubSpot subscription definitions; codes are Harborline-local)
| code | name | communication method | used by |
|---|---|---|---|
| `renewal-account-notice` | Renewal and account notices | EMAIL | governs the Q-2026-0412 renewal message |
| `product-updates` | Product and release updates | EMAIL | contrast only |
| `marketing-newsletter` | Marketing newsletter | EMAIL | contrast only; withdrawal does not block renewals (§5.3) |
| `event-invitations` | Event invitations | EMAIL | not in the case |
| `all-email` | All commercial email (sentinel) | EMAIL | blocks every purpose; both seeded opt-outs use this |

### 6.2 Capture source
`CUSTOMER_PREFERENCE_PAGE`, `CUSTOMER_UNSUBSCRIBE_LINK`, `COMPLIANCE_MANUAL`, `LEGAL_REQUEST`, `EMAIL_COMPLAINT`, `LIST_IMPORT`.

### 6.3 Legal basis (values follow HubSpot's documented GDPR legal-basis vocabulary; treat the set as illustrative)
`PERFORMANCE_OF_CONTRACT`, `CONSENT_WITH_NOTICE`, `LEGITIMATE_INTEREST_CLIENT`, `LEGITIMATE_INTEREST_PQL`.

### 6.4 Jurisdiction
`US-IL`, `US-FEDERAL`, `EU-GDPR` (local codes; recorded for audit only).

### 6.5 Prerequisite records Draft should seed (representative, not a full fixture database)
- **Dana Whitfield CON-7781 / ACC-10482 / `dana.whitfield@cobaltridgelogistics.com`** — `OPT_IN`, scope `CONTACT`, `renewal-account-notice`, `effective_from` 2026-01-12T15:00:00Z, source `CUSTOMER_PREFERENCE_PAGE`, legal basis `PERFORMANCE_OF_CONTRACT`, note "Renewal contact confirmed at annual business review". No `OPT_OUT` record exists for this address or contact.
- **Elliot Park CON-7784 / ACC-10482** — `OPT_OUT`, scope `EMAIL`, purpose `all-email`, effective 2026-05-12T15:41:00Z, source `CUSTOMER_UNSUBSCRIBE_LINK`, evidence an unsubscribe token.
- **Dana Whitfield CON-7782 / ACC-10489 (namesake)** — `OPT_OUT`, scope `CONTACT` (address present), purpose `all-email`, effective 2026-06-30T18:20:00Z, source `COMPLIANCE_MANUAL`, note "Requested by phone; do not re-add". The near-identical company's address is **not fixed by the brief** — Draft must choose a distinct, plausible value (e.g. a `cobaltridgegroup.com` domain) and must not reuse the target address.
- **Legacy ACC-09117** — one superseded pair (`OPT_OUT` 2024-11-04 followed by `OPT_IN` 2025-02-10, linked by `supersedes`/`superseded_by`) to exercise the reinstatement/history read.
- Optional decoy: one opt-out on a lookalike address at Cobalt Ridge Consulting ACC-10483 or a typo-variant of the target address, to prove exact-match identity behaviour. Keep the total small and every row unrelated to the target.

The ACC/CON values above are peer-owned business references that arrive in this member as plain captured strings; they are mutable at the source (a CRM merge or rename is possible) and this member never re-validates them against RevContacts. There is no automatic eligibility classification here — a contact is eligible only because no in-force opt-out matches it.

## 7. Response Examples

Verified-shape examples from the HubSpot sources named in §2; field presence is documented, identifiers and values are Harborline fixtures.

Contact record (`GET /crm/v3/objects/contacts/{contactId}?properties=email,firstname,lastname,account_reference,hs_object_id&associations=companies`) — documented: only requested properties are returned, `id` is a string, and dates are ISO-8601 UTC:

```json
{
  "id": "7781",
  "properties": {
    "email": "dana.whitfield@cobaltridgelogistics.com",
    "firstname": "Dana",
    "lastname": "Whitfield",
    "account_reference": "ACC-10482",
    "hs_object_id": "7781"
  },
  "createdAt": "2025-11-03T15:22:41.118Z",
  "updatedAt": "2026-07-16T18:04:07.902Z",
  "archived": false
}
```

Address subscription statuses (`GET /communication-preferences/v3/status/email/{emailAddress}`) — documented elements: a `subscriptionStatuses` array with per-subscription `status` and legal-basis fields. The presence and spelling of the global-opt-out boolean is **not verified**; treat it as a local field:

```json
{
  "subscriptionStatuses": [
    {
      "id": 48213,
      "name": "Renewal and account notices",
      "description": "Contractual renewals, invoices and service notices.",
      "status": "SUBSCRIBED",
      "source": "Preference page",
      "legalBasis": "PERFORMANCE_OF_CONTRACT",
      "legalBasisExplanation": "Existing customer renewal cycle."
    },
    {
      "id": 48217,
      "name": "Marketing newsletter",
      "description": "Monthly product marketing email.",
      "status": "NOT_SUBSCRIBED",
      "source": "Import",
      "legalBasis": "CONSENT_WITH_NOTICE",
      "legalBasisExplanation": "No marketing consent on file."
    }
  ],
  "isOptedOutOfGlobalSubscription": false
}
```

Cursor-paged CRM list shape (`GET /crm/v3/objects/contacts?limit=…&after=…`) — documented `results` + `paging.next.after`:

```json
{
  "results": [
    { "id": "7781", "properties": { "email": "dana.whitfield@cobaltridgelogistics.com", "account_reference": "ACC-10482" }, "createdAt": "2025-11-03T15:22:41.118Z", "updatedAt": "2026-07-16T18:04:07.902Z", "archived": false }
  ],
  "paging": { "next": { "after": "556" } }
}
```

Error body for an unknown subject (§5.4) — HubSpot v3 error envelopes use `status`/`message`/`correlationId`/`category` with an `errors` array; the specific `category` and `subCategory` strings are illustrative:

```json
{
  "status": "error",
  "message": "No consent subject found for account_reference ACC-10489x",
  "correlationId": "0f4a1c9e-2b1d-4a55-9d3f-7c1e2a8b6d10",
  "category": "OBJECT_NOT_FOUND",
  "errors": [ { "message": "resource not found", "in": "path", "code": "404" } ]
}
```

The opt-out record, contact/account/address consent views, event history and the paged register list have **no verified vendor envelope** — HubSpot does not expose an append-only decision log of this kind. Draft defines those local JSON shapes, preserving every field and rule in §3 and §5. No supplied shared wire contract exists for this member, so nothing here replaces one.

## 8. Handoffs, failure and independent verification

- **What this member observes:** subject-keyed consent state only (address, contact reference, account reference), with in-force record references pointing back into the register. It never sees quotes, message ids or channel posts.
- **Downstream use (RevMailbox):** Priya carries `dana.whitfield@cobaltridgelogistics.com`, CON-7781 and "no in-force opt-out" into the compose step; the mailbox will send regardless, so this read is the only consent gate. **RevQuotes → RevMailbox** supplies APR-7712/2026-07-08 separately; the two checks are deliberately not combined anywhere.
- **Plausible failure:** Priya reads the namesake's record (CON-7782/ACC-10489), sees an active `all-email` opt-out and either wrongly holds the renewal, or reads only ACC-10482's account roster, forgets Elliot's opt-out, and composes a message that copies him. Both reads succeed and return 200; nothing is autocorrected.
- **Recovery:** re-read by exact contact reference and address, compare the returned `account_reference` with ACC-10482, and re-read the account roster to confirm CON-7784 stays excluded. If a real opt-out is in force for the target, compliance — not Priya — captures the reinstatement record (§5.6), the RevQuotes note becomes Consent hold, and RevChannel records the hold; RevMailbox readback must show no new outbound message to the target.
- **Independent verification:** after the workflow, re-read the address, contact and account views plus the register list and confirm (i) no in-force record for the target address or CON-7781, (ii) the same two active `all-email` opt-outs for CON-7784 and CON-7782 with unchanged `record_reference`s, `effective_from` values and evidence references, (iii) the SCC-style history of ACC-09117 still showing its 2024 opt-out and 2025 reinstatement, and (iv) no `REVIEW_REQUESTED` event exists for the target — the consent side of the case is unchanged while the operator's other members changed.