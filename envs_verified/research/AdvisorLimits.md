## 1. Direction — AdvisorLimits (ecosystem WealthAdvisorMemo)

A keyed, effective-dated risk-restriction register for one advisory household, where every entry carries one of five shared keys, a typed value with a unit, a status of `durable` / `exception` / `revoked`, and the dates that decide which value governed which account on which day — with replaced values kept as history and every write traceable to a recorded client session. It fills the "authority layer" gap in the ecosystem: AdvisorDigest holds prose, AdvisorTags holds paraphrases, AdvisorSessions holds decisions, AdvisorChecks holds holdings; none of them may hold the number that actually governs a limit.

## 2. Overview

Operator: Priya Voss, restrictions officer. Two connected workflows: (a) *read-side* — answer "what governs the Okonkwo household, per account, today, and what governed it on date D, and what expires next", separating current truth from superseded/revoked history; (b) *write-side* — record the 2026-07-21 session outcome as a durable amendment (`sector_cap_utilities` 25% → 20%, effective 2026-07-21, citing the session), and, when needed, grant or revoke an account-scoped exception with an expiry, never overwriting the value being replaced.

**Source basis and its limits.** This is an internal staff register at a fictional practice; there is no public vendor API, no OpenAPI document, and no SDK to verify. This run had no web access, so everything below is grounded in (i) the supplied shared facts and workflow, and (ii) my own knowledge of the public documents cited inline, used only as *pattern and domain anchors* — never as a claim about a Fernwell Partners API. Concretely: date/timestamp formats follow ISO 8601-1:2019 / RFC 3339; currency code USD per ISO 4217; local calendar is America/Los_Angeles from the IANA Time Zone Database (PDT = UTC−7 in July, so the shared opening instant 2026-07-20T15:00:00+00:00 is 08:00 on 2026-07-20 local). Append-only value versioning with a "current" designation follows the documented shape of AWS IAM managed policy versions (immutable numbered versions, one designated default) and AWS Systems Manager Parameter Store parameter versions with labels; as-of reads follow the SQL:2011 system-versioned-table pattern (`FOR SYSTEM_TIME AS OF`, as documented for Microsoft SQL Server temporal tables); optimistic write protection follows RFC 9110 §13 conditional requests (`ETag` / `If-Match`). The key vocabulary is a plausible commercial analogue of real diversification/borrowing controls — IRC §851(b)(3) issuer diversification, Investment Company Act §5(b)(1) 25% industry-concentration test, Regulation T (12 CFR 220) margin, and IRC §408(e)(2) (an IRA that borrows ceases to be an IRA). Those statutes are **domain anchors only**; Fernwell's specific 8% / 11% / 20% / 25% / 10% values are local policy fixtures from the brief, not law.

**Scope.** One household reference record with two accounts, one immutable-entry register per household, one materialized "governing value per key per account" resolution, and eight public tools. **Exclusions:** no holdings, market values, or USD ceiling arithmetic (AdvisorChecks owns the snapshot and computes ceilings); no free-text summary or character cap (AdvisorDigest); no synonym index (AdvisorTags); no meeting notes/attendees (AdvisorSessions); no client-facing surface, no cross-member lookups, no validation that a cited session exists.

## 3. Entities

All fields below are the register's own model. Type/unit names are proposed local names (simulator choice); the *business* fields and their meanings come from the brief.

**Household** — `household_id` (stable string, e.g. `HH-OKONKWO`), `client_display_name`, `timezone` (`America/Los_Angeles`), `currency` (`USD`, ISO 4217), `register_revision` (see below). Seed: exactly one household, Nadia Okonkwo. Ownership: register owns the identifier; other members store it as an opaque string.

**Account** — `account_id`, `household_id`, `account_type` ∈ {`taxable_brokerage`, `traditional_ira`}, `label`, `currency`. Seeds: `ACC-OKO-TAX` "Taxable brokerage", `ACC-OKO-IRA` "Traditional IRA". Deliberately **no market value**: the brief's percentages are "of that account's market value" as valued at the 2026-07-17 close, and that valuation belongs to AdvisorChecks. Storing a value here would create a second source of truth (and would go stale).

**RestrictionEntry** — one immutable version. Consequential fields:

- `entry_id` — stable, never reused; a supersession or correction always mints a new `entry_id`. This is the cross-system handle AdvisorTags stores as its pointer and the citation AdvisorSessions keeps.
- `household_id`; `account_scope` — either `household` (covers both accounts) or a single `account_id`. Brief-grounded examples: `single_issuer_cap` 8% and `sector_cap_utilities` are household-wide; the 11% exception and the leverage prohibition are IRA-only.
- `key` — closed vocabulary, exactly the five shared keys: `single_issuer_cap`, `sector_cap_utilities`, `liquidity_floor`, `leveraged_borrowing`, `excluded_issuers`. No new keys may be created by any tool.
- `value` — typed by `value_type`: `percent` (number, ≤ 2 decimals), `amount_usd` (integer USD), `flag` (e.g. `prohibited`), `exclusion_target` (text: a category such as `tobacco`, or a legal issuer name such as `Northvale Defense Systems`).
- `unit` — required on every entry: `percent_of_account_market_value` | `USD` | `none` (flag/exclusion_target). Constrained per key (see Reference Data).
- `status` — closed vocabulary: `durable` | `exception` | `revoked`. **There is no `superseded` or `expired` status**; the shared catalogue is preserved and those conditions are expressed by dates (below).
- `granted_on` — ISO date the entry was recorded/authorized; `effective_date` — ISO date coverage starts (inclusive).
- `expiry_date` — required and non-null for `exception`, must be strictly after `effective_date`; null for `durable`. Inclusive on the last covered day.
- `supersedes_entry_id` — null for a first-of-scope entry; otherwise the predecessor's `entry_id` (same key and same scope, durable only).
- Lifecycle fields set at most once and only by the owning verb: `superseded_on` (+ `superseded_by_entry_id`) by a durable amendment; `revoked_on` by a revocation. Value, scope and dates are never mutated after acceptance.
- Provenance: `basis` ∈ {`recorded_session`, `legacy_import`}; `session_reference` (opaque caller-supplied string identifying the AdvisorSessions record; required when `basis = recorded_session`); `decision_note` (short free text; never parsed for values); `recorded_by` ("Priya Voss"), `recorded_at` (instant).
- `register_revision` of the accepted write that created/last-touched the entry.

**RegisterRevision** — one monotonic integer per household, incremented by each accepted write only. Returned by every read; a caller may supply the revision it saw so a stale write is refused rather than silently interleaved. Reads, expiries and projections never bump it.

**Derived read-model facts (not stored):** `is_active_on(date)`, `expired` (coverage ended by `expiry_date` only), `superseded` (a successor exists), `revoked`, `days_until_expiry`, and the per-account resolution `governing_entry_id` / `governing_value` / `governing_unit` plus `durable_value` when an exception overlays a durable value. These are computed; the stored `status` stays exactly one of the three shared values.

**WriteRequest** — transient, not a record: the tool arguments below plus the provenance fields. Nothing resembling a draft or pending value is stored; an amendment that has not been accepted simply does not exist (that is the register's answer to "unsent draft").

## 4. Tools

Eight public tools; local names/signatures and response envelopes are Draft's to settle.

**Discovery**
1. `list_households()` → households with their accounts (`household_id`, `client_display_name`, `timezone`, `currency`, `account_id`, `account_type`, `label`). Needed because AdvisorLimits shares no internal ID scheme with any peer; this is where an operator obtains `HH-OKONKWO`, `ACC-OKO-TAX`, `ACC-OKO-IRA`.

**Read / verification**
2. `read_register(household_id, account_id? = all, include_history = false)` → **current truth only** in the main body: for each key, the active entries with `entry_id`, `status`, scope, `value`, `unit`, `granted_on`, `effective_date`, `expiry_date` (if any), `session_reference`, and — per account — the resolved governing value and, where an exception overlays a durable value, both numbers plus which one governs. Superseded and revoked entries are excluded from the main body and appear only in a clearly separated `history` section when `include_history = true` (with `superseded_on` / `revoked_on`). Also returns `register_revision`, `active_entry_count`, `history_entry_count`. Effect: none (never lazily writes an expiry).
3. `read_register_as_of(household_id, as_of, account_id?)` → what governed on a given ISO date, per key and account: governing value, governing `entry_id`, the status *as of that date*, and, when an exception had ended before `as_of`, the durable value that took over plus the handover date. Must return entries that were active then even if since superseded (the 12% `single_issuer_cap` for any date 2025-09-30…2026-04-13) or revoked (the Northvale exclusion for any date up to 2026-07-07). Dates with no covering entry return an explicit `no_entry` state — not a default and not "pass".
4. `get_entry(entry_id)` → pointer resolution for a tag or session citation: the entry, its provenance, the predecessor and successor `entry_id`s, and its standing today (`governing` for which accounts, or `superseded` / `revoked` / `expired` with the date). This is the recovery path when a paraphrase points at material that is no longer active.
5. `list_expiring_restrictions(household_id, as_of, horizon_days = 90)` → exceptions whose `expiry_date` falls in [`as_of`, `as_of + horizon_days`] and which cover `as_of`: key, `entry_id`, value, scope, `expiry_date`, days remaining. This is what lets AdvisorSessions flag "11% for the IRA only, expiring 2026-09-30" on the agenda without copying a value it does not own.

**Write (all require provenance; all atomic)**
6. `record_durable_amendment(household_id, key, value, unit, account_scope, effective_date, session_reference, decision_note, expected_register_revision?)` → creates a new `durable` entry that `supersedes` the currently governing durable entry for that key and scope, stamping the predecessor `superseded_on = effective_date` and `superseded_by_entry_id = <new id>`. Live exceptions of the same key are **not** touched (the 2026-06-18 11% exception must survive the 2026-07-21 sector amendment). Response returns the new `entry_id`, the superseded `entry_id`, the entries whose status and dates were **not touched** by this write, and the new `register_revision`. Refusals: see State & Rules.
7. `grant_exception(household_id, key, value, unit, account_id, effective_date, expiry_date, session_reference, decision_note, expected_register_revision?)` → creates a `exception` entry scoped to one account, with a mandatory expiry, overlaying an existing active durable entry of the same key covering that account. Refusals: missing/`≤ effective_date` expiry; scope spanning the household; no active durable of that key covering the account; overlapping window with another active exception of the same key and account (simulator choice, keeps resolution single-valued); anything that would effectively be a permanent change (that must go through tool 6).
8. `revoke_entry(entry_id, revoked_on, reason_code, session_reference, decision_note, expected_register_revision?)` → retires an active durable entry or ends a live exception early (e.g. the client declines it). `reason_code` ∈ {`client_withdrew`, `mistaken_entry`, `no_longer_applicable`}. Sets `revoked_on` and `status = revoked`; history is preserved, so as-of reads before `revoked_on` still show it active. No tool deletes, edits a value, or extends an expiry.

**Deliberately omitted:** per-field getters, a bulk "get everything" call that would collapse tools 2–5 into one, an upsert/update verb, a cap-raise operation, and any tool that reads AdvisorDigest / AdvisorTags / AdvisorChecks or looks up peers.

**Handoffs (what this member can see, and what peers do with its output):** AdvisorLimits observes only what a caller tells it — the household, the key/value/unit, scope, dates, a session reference string and a note. It cannot verify that `SESS-OKONKWO-2026-07-21` exists (no shared database), so it stores and echoes the citation verbatim and refuses blank citations rather than inventing a fallback. AdvisorSessions consumes tool 6's `entry_id` / `key` / `effective_date` to cite the basis of an amendment and tool 5 to build the agenda. AdvisorChecks consumes tool 2's per-account resolution (value, unit, status, effective/expiry dates) and must treat `no_entry` as not-evaluable, never as compliant. AdvisorTags consumes `entry_id` + `key` as its pointer and re-reads through tool 4. AdvisorLimits never accepts a value, date or scope from a tag, a summary or a check result.

## 5. State & Rules

**Scoping and cardinality.** Scalar keys (`single_issuer_cap`, `sector_cap_utilities`, `liquidity_floor`, `leveraged_borrowing`) have exactly one governing durable value per scope; `excluded_issuers` is list-valued — several concurrent entries coexist (a `tobacco` category exclusion and an issuer-name exclusion), each independently granted and independently revocable, with no supersession overlay. A key with no active entry is a real state (`no_entry`), not a zero; downstream key must not read it as a pass.

**Coverage predicate (single source of truth).** For an ISO date `D` in America/Los_Angeles: an entry covers `D` iff `effective_date ≤ D` and (`expiry_date` is null or `D ≤ expiry_date`) and (`superseded_on` is null or `D < superseded_on`) and (`revoked_on` is null or `D < revoked_on`). Consequences to preserve: the 12% cap covers through 2026-04-13 and the 8% cap from 2026-04-14 (same-day handover, because `superseded_on` is the successor's effect date); the Northvale exclusion covers through 2026-07-07 and is revoked from 2026-07-08; the IRA 11% exception covers through and including 2026-09-30 and is out from 2026-10-01.

**Expiry is derived, never written.** An exception lapses by date with no mutation, no `register_revision` bump and no `expired` status value. This is what "lapses on its own" means operationally, and it is why the officer "leaves the 2026-06-18 exception untouched".

**Precedence.** For one key and one account on date `D`: if an active `exception` covers `D` and the account lies inside its scope, the exception's value is the governing value; the durable value is also reported so the overlay is visible. Otherwise the durable value governs. No exceptions overlapping in the same key+account window may be accepted, so the resolution is deterministic. After expiry the durable value governs with no write.

**Durable vs exception — the distinction the tools enforce.** A durable amendment must carry no expiry, must name the scope it replaces, and must supersede the previous durable entry of that key and scope (the 25% value moves to history). An exception must carry an expiry, must be narrower than the durable it overlays (one account), and never supersedes anything (the 8% durable stays governing for the taxable account and for the IRA after 2026-09-30).

**Authorization evidence and its limits.** Every write requires `session_reference` and a non-blank `decision_note`, and is attributed to a recorded session; the register cannot check the session's existence, date or content and must not attempt to. Pre-seeded entries carry `basis = legacy_import` (their originating meetings predate the sessions system and are not in AdvisorSessions' state), so no fabricated session ID is implied. A caller assertion cannot contradict register events already recorded: an amendment whose `effective_date` is before the value it would replace, a revocation dated before the entry's own `effective_date`, or a second revocation of an already revoked/superseded entry are all refused.

**Effective dates and correction.** Live writes must be effective on the current local date (`effective_date` must equal today's America/Los_Angeles date; both backdating and forward-scheduling are refused — the closed status catalogue has no `pending` value that could be read as governing, so a value that takes effect later is recorded when it takes effect). Correction therefore follows an explicit path: revoke the wrong entry with `reason_code = mistaken_entry` (dated today) and record the correct value as a new entry dated today; the wrong value honestly remains in history as having governed until today. A wrong value is never silently rewritten, and a caller cannot reach the "known-wrong original" except through revocation. A refused write is fully atomic: no entry, no supersession stamp, no history row, `register_revision` unchanged, predecessor's `superseded_on` still null.

**Refusal catalogue (shared by tools 6–8):** unknown household / account / entry; key outside the closed five; unit inconsistent with the key; percent outside (0, 100] or with more than two decimals; `amount_usd` non-integer; flag value other than the declared flag; empty exclusion target; missing `session_reference`; exception without expiry; expiry not strictly after effective date; `effective_date` ≠ today; durable carrying an expiry; exception scoped to the household; exception for a key/account with no active durable; overlapping exception window; stale `expected_register_revision` (reported with the current revision so the caller can re-read); `revoke_entry` on an inactive entry.

**Optimistic concurrency / idempotency.** Reads return `register_revision`; writes may carry the last revision seen and are refused if it moved (RFC 9110 §13 `If-Match` shape, applied to a revision counter). Re-submitting an identical amendment after an ambiguous timeout is detected either by the revision check or by finding an identical active entry (`key`, scope, value, `effective_date`, `session_reference`), in which case the register reports the existing entry instead of minting a second one — Draft may implement this as an explicit `request_id`; either way no duplicate governing value may arise.

**Opening state is fixed.** At `initial_time` (2026-07-20T15:00:00+00:00, i.e. 08:00 PDT) the register contains exactly the eight seeded entries of Reference Data, `register_revision = 8`, no scheduled or pending value, and no 20% sector cap. The 20% cap, the 2026-07-21 session citation and revision 9 do not exist until tool 6 is called on or after 2026-07-21.

**Worked rule applications (arithmetic only — ceilings stay AdvisorChecks'):** household `single_issuer_cap` 8% governs the taxable account (118,400 of 1,480,000 = 8.0%, at the cap) and, from 2026-10-01, the IRA (8% of 942,000 = 75,360, against 103,620 held); the IRA exception value 11% covers 2026-06-18…2026-09-30 (11% of 942,000 = 103,620, inside the window). `sector_cap_utilities` 25% governs until 2026-07-20 and 20% from 2026-07-21; utilities are 14.5% of the taxable account and 17.0% of the IRA. `liquidity_floor` 10% of each account: taxable cash is exactly 10.0%, IRA 19.0%. `leveraged_borrowing` prohibited in the IRA with no balances present. `excluded_issuers` `tobacco` active; Northvale revoked from 2026-07-08, so holding it is permitted because no exclusion covers it, not because a check was skipped.

**Unresolved / left to Draft:** whether `read_register_as_of` accepts dates after today (recommended: accept up to `today + 366`, mark the response as date-projected because only known expiry and effect dates are applied and no event is processed early, and let the lapse scenario be observable without clock tricks); whether idempotency is a `request_id` argument or revision-only; the two opening dates the brief does not fix — the `liquidity_floor` effective date and the original grant date of the Northvale exclusion (both must precede 2026-07-20 and, for Northvale, precede 2026-07-08); and the local names of the enum values above.

## 6. Reference Data

**Accounts and household (prerequisite for every tool).**

| household_id | client_display_name | timezone | currency | account_id | account_type | label |
|---|---|---|---|---|---|---|
| HH-OKONKWO | Nadia Okonkwo household | America/Los_Angeles | USD | ACC-OKO-TAX | taxable_brokerage | Taxable brokerage |
| HH-OKONKWO | (same) | (same) | (same) | ACC-OKO-IRA | traditional_ira | Traditional IRA |

**Key catalogue (closed; also the shared cross-member vocabulary).**

| key | cardinality | value_type / unit | typical scope | needs it |
|---|---|---|---|---|
| single_issuer_cap | scalar | percent / percent_of_account_market_value | household, overlaid by account exception | AdvisorChecks, AdvisorSessions |
| sector_cap_utilities | scalar | percent / percent_of_account_market_value | household (amended 2026-07-21) | AdvisorChecks, public tools 6 |
| liquidity_floor | scalar | percent / percent_of_account_market_value | household, applied "of each account" | AdvisorChecks |
| leveraged_borrowing | scalar | flag / none (value `prohibited`) | one account (IRA) | AdvisorChecks, AdvisorTags pointer |
| excluded_issuers | list | exclusion_target / none | household; one entry per target | AdvisorChecks, AdvisorTags pointer |

**Status catalogue (closed):** `durable`, `exception`, `revoked`. Derived-only flags (`expired`, `superseded`, `governing`) are read-model, not storable statuses.

**Units (closed):** `percent_of_account_market_value`, `USD`, `none`. No conversion between units is performed by this member.

**Seeded entries at the opening instant — `register_revision = 8`.** (Dates fixed by the brief except the two flagged rows; `basis = legacy_import`, `session_reference = null`, `recorded_by = Priya Voss`, `recorded_at` = shared opening instant.)

| entry_id | key | scope | value | unit | status | granted_on | effective_date | expiry / superseded / revoked |
|---|---|---|---|---|---|---|---|---|
| ADL-OKO-0001 | liquidity_floor | household | 10 | percent | durable | 2025-07-01* | 2025-07-01* | — |
| ADL-OKO-0002 | leveraged_borrowing | ACC-OKO-IRA | prohibited | none | durable | 2025-08-05 | 2025-08-05 | — |
| ADL-OKO-0003 | single_issuer_cap | household | 12 | percent | durable | 2025-09-30 | 2025-09-30 | superseded_on 2026-04-14 by 0006 |
| ADL-OKO-0004 | excluded_issuers | household | tobacco | none | durable | 2025-11-12 | 2025-11-12 | — |
| ADL-OKO-0005 | excluded_issuers | household | Northvale Defense Systems | none | durable | 2026-02-10* | 2026-02-10* | revoked_on 2026-07-08 |
| ADL-OKO-0006 | single_issuer_cap | household | 8 | percent | durable | 2026-04-14 | 2026-04-14 | supersedes 0003 |
| ADL-OKO-0007 | sector_cap_utilities | household | 25 | percent | durable | 2026-05-02 | 2026-05-02 | — |
| ADL-OKO-0008 | single_issuer_cap | ACC-OKO-IRA | 11 | percent | exception | 2026-06-18 | 2026-06-18 | expiry_date 2026-09-30 |

\* Date not fixed by the shared facts; scenario choice by Draft, constrained as noted in State & Rules. After the 2026-07-21 workflow, `ADL-OKO-0009` (`sector_cap_utilities`, household, 20, percent, durable, effective 2026-07-21, `supersedes 0007`, `basis = recorded_session`, `session_reference` = the AdvisorSessions ID supplied by the caller) exists and `register_revision = 9`; it must be created through tool 6, never seeded.

**Resolution at the opening instant (expected read of tool 2).** ACC-OKO-TAX: `single_issuer_cap` 8 (durable 0006), `sector_cap_utilities` 25 (0007), `liquidity_floor` 10 (0001), `leveraged_borrowing` no_entry, `excluded_issuers` tobacco only (0005 in history as revoked). ACC-OKO-IRA: `single_issuer_cap` 11 governing (exception 0008, over durable 8 from 0006), `sector_cap_utilities` 25, `liquidity_floor` 10, `leveraged_borrowing` prohibited (0002), `excluded_issuers` tobacco only.

**Tag pointer targets (cross-member, for realism checks only):** the tobacco paraphrase chain points at `ADL-OKO-0004`; the margin/borrow chain at `ADL-OKO-0002`; a still-cached pointer at `ADL-OKO-0005` must resolve through tool 4 as **revoked 2026-07-08**, and one at `ADL-OKO-0007` as **superseded 2026-07-21** after the amendment.

No other fixture data is required; holdings and market values are intentionally absent (AdvisorChecks owns them).

## 7. Response Examples

No public API specification, OpenAPI document or SDK exists for this internal register, and this run had no web access to search for one. Source-grounded wire shapes therefore cannot be provided, and the local record, list, resolution, projection and error envelopes are Draft's to define within its own budgets. What is verified and should be preserved as *values*, not copied as JSON: ISO 8601-1:2019 / RFC 3339 dates and instants (`2026-07-20`, `2026-07-20T15:00:00+00:00`), ISO 4217 `USD`, `America/Los_Angeles` from the IANA time zone database (August/July offsets PDT = UTC−7), plus the shared key vocabulary, status values and the eight seeded entries tabulated in Reference Data. The semantic field contract — typed value with unit, status, grant/effective/expiry dates, supersession and revocation stamps, provenance citation, per-account governance resolution, and the current-versus-history separation — is stated once in Entities and State & Rules and should be referenced, not re-derived, when the envelopes are written.