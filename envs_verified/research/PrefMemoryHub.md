## 1. Direction

`PrefMemoryHub` is the personalization-specialist member of the `VitaConcierge` ecosystem (`domain: general`): a longitudinal preference memory service for one client record (`USR-2026-309`) that separates stale, reversed and non-self "gift" order noise from currently valid conditional rules, curates them into a bounded key–value slot store, and rewrites them into a fixed 4,096-character consolidated profile buffer that the other specialists read. It fills the "who is this principal and what still holds today" gap that no other member owns — GeoChronoEngine, TransitStayHub, LocalLifeBox and CalendarGuard all consume preference facts but none may create, revise or retire them.

## 2. Overview

**Operator:** a signed-in personalization specialist at Horizon Executive Mobility & Life Concierge (Shanghai, `Asia/Shanghai`, CNY), working case `USR-2026-309` at the opening instant `2026-09-24T01:00:00Z` (09:00 local).

**Two connected workflows:**
1. *Evidence → classification:* search the raw order/dialogue log, run deterministic drift analysis so each log cluster carries exactly one label (`active`, `reversed`, `retired`, `incidental_noise`) with the evidence that caused it — the 2025-11 spicy hotpot habit is `reversed` by the 2026-06-15 gastritis-driven rule, and order `ORD-NOISE-884` (extra-spicy beef jerky + baby stroller, `recipient=colleague_gift`, 2026-08-12) is `incidental_noise`.
2. *Classification → curated memory → profile:* promote only eligible evidence into bounded KV slots (`upsert_core_preference`, `evict_stale_preference`, `list_core_preferences`), then `consolidate_user_profile` writes an immutable, versioned profile body of at most 4,096 characters that `get_consolidated_profile` reads back to the coordinator and, by operator mapping, to the other four members.

**Source status / limitation (material):** no verifiable public vendor API specification exists for "longitudinal preference drift + bounded memory + profile rewrite." `VitaBench 2.0` in the brief is a *benchmark/scenario framing supplied by the user*, not a published product API, and this run has no web or primary-source access. Consequently **every tool, argument, response envelope and state layout below is a simulation adaptation** grounded only in the shared business facts and the member responsibility statement; there are no documented vendor endpoints, defaults, error codes or pagination shapes to reproduce. The business rules (reversal date, noise tag, conditional scopes, 4,096-char bound) are fixed by the brief and are the authoritative part of this report.

**Scope once:** one principal record, its raw log, its analytical labels, its bounded slot store, and its versioned profile buffer. **Excluded:** booking/pricing/reservation/delivery/clearance actions (owned by peers), cross-principal or family-member records, authentication/session surfaces, and any ML or probabilistic scoring of preferences.

## 3. Entities

### 3.1 PrincipalMemoryCase
The case container that everything else hangs off. `principal_ref` = `USR-2026-309` (shared case key, fixed), display name `Dr. Lin Wei`, `workspace_ref` = `/concierge/2026-09-25/USR-2026-309/` (opaque to this member, used only as context), `timezone` = `Asia/Shanghai`, `currency` = `CNY`, `opened_at`. Owns: one log stream, one label set, one slot store, zero-or-more profile versions. A request for an unknown `principal_ref` is a **refusal** (`principal_not_found`) — never a fuzzy or fallback match, and never a cross-principal read, so a mistyped principal cannot silently return another client's preferences.

### 3.2 BehaviorLogEntry (raw, append-only evidence)
Purpose: the only source of truth about what the principal actually did or said. Immutable once written; corrections are made by writing *new* evidence (a reversal event or a newer observation), never by editing or deleting the old row.

Consequential fields:
- `log_id` (stable local id), `principal_ref`, `occurred_at` (ISO 8601 with `+08:00` offset; compared in UTC), `recorded_at`.
- `source` (vocabulary in §6.2): `order`, `dialogue`, `preference_reversal`, `proxy_order`.
- `channel` (e.g. `meituan`, `ctrip`, `concierge_dialogue`) — free text, not an eligibility input.
- `summary` (short human text), `merchant_ref`, `category` (`dining` | `pharmacy` | `rail` | `hotel` | `retail` | …).
- `items[]`: `{item_name, attributes{cuisine, spice_level, sodium, chili, shellfish, caffeine}, amount_cny}` — attribute values are the machine-readable basis for classification; `amount_cny` is recorded but is *not* a preference signal.
- `recipient_tag` (vocabulary in §6.3) and `recipient_note`. **`self` is the only value that can ever support a self preference.**
- `attributes_payload` may carry non-food/非-food preferences (cabin class, seat, floor, distance bound) for rail/hotel orders.
- `superseded_by` (optional, set only by the analysis layer, never by editing) — omitted when null.

Fixed opening evidence (brief-pinned; all `occurred_at` before the opening instant):
- 2025-11 cluster: ≥2 spicy Sichuan hotpot dining orders, high `spice_level`, `recipient_tag=self` → stale habit, later `reversed`.
- `preference_reversal` event `occurred_at 2026-06-15` (with its dialogue log) recording the gastritis diagnosis and the revocation of spicy food: now strictly non-spicy, low-sodium Jiangnan/Cantonese, zero chili, zero shellfish.
- `ORD-NOISE-884`, `source=order`, `occurred_at 2026-08-12`, `recipient_tag=colleague_gift`: line items extra-spicy beef jerky **and** a baby stroller shipped to a colleague → `incidental_noise`.
- Additional prior solo-business rail/hotel orders are *not* fixed by the brief but are a required prerequisite so the conditional rules in §6.4 have eligible `active` evidence (see §6.6).

### 3.3 DriftFinding (classification record)
One finding per evidence cluster (cluster = same habit/attribute direction within one period), produced only by `detect_preference_drift`. Fields: `finding_id`, `principal_ref`, `label` (closed set §6.1), `conditional_scope` (nullable; enum `solo_business` | `family`; null = unconditional), `subject` (e.g. `cuisine`, `rail`, `hotel`, `wellness`), `derived_assertion` (normalized constraint text), `evidence_log_refs[]` (≥1), `counter_evidence_refs[]` (e.g. the 2026-06-15 reversal for a `reversed` finding), `effective_from` (date the assertion became/stopped being valid), `rationale` (fixed template string), `analysis_version`, `analyzed_at`. Labels are **derived, deterministic and reproducible**: same log set + same `as_of` ⇒ identical findings, ordered by (`subject`, `effective_from`, `finding_id`).

### 3.4 CorePreferenceSlot (bounded KV)
The curated memory. Fields: `key` (from the closed key catalogue §6.4), `value` (typed per key; string/boolean/number/list), `unit` (e.g. `min`, `km`, `floor`, nullable), `conditional_scope` (nullable; `solo_business` | `family`), `status` (`active` | `evicted`), `source_log_refs[]`, `slot_version` (increments on every write to the same key+scope), `confirmed_at`, `last_written_at`, eviction metadata (`evicted_at`, `eviction_reason` from §6.5) when `status=evicted`. A key+scope pair is unique; identity is `(principal_ref, key, conditional_scope)`. Eviction is *logical* — the row and its history stay readable via `list_core_preferences(include_evicted=true)` so the audit trail is not lost.

### 3.5 ConsolidatedProfile (fixed-capacity, versioned buffer)
The artifact peers read. Fields: `principal_ref`, `profile_version` (monotonic integer from 1), `generated_at`, `as_of` (analysis instant used), `body_text` (**≤ 4,096 characters, brief-fixed**), `char_count`, `included_slot_keys[]`, `excluded_log_refs[]` (the `reversed`/`incidental_noise` references kept for provenance), `supersedes_version` (null for v1), `slot_fingerprint` (deterministic digest of included key/value/scope/version tuples, used for staleness). Versions are immutable and never edited; re-consolidation appends a new version and the previous one remains readable by version.

## 4. Tools (workflow capabilities)

No source endpoints exist to cite (see §2). Each capability below states its established information requirements, preconditions, effects and refusals; local names, argument spelling, response envelopes, pagination and default lookback windows are **left to Draft**.

1. **`search_behavior_logs`** — *discovery.* Inputs: `principal_ref`, optional `query` text, `occurred_from`/`occurred_to`, `source`, `category`, `recipient_tag`, `labels` filter, `limit`/cursor. Returns raw entries with their current label (null before analysis) in a deterministic order (`occurred_at` desc, then `log_id` asc). Read-only: it must **not** label or promote anything. Refuses `principal_not_found`; an empty match set is a distinct, valid result. This is how the operator obtains `ORD-NOISE-884` and discovers its `recipient_tag=colleague_gift` before deciding anything.

2. **`detect_preference_drift`** — *classification and the non-monotonic core.* Inputs: `principal_ref`, optional `as_of` (defaults to the environment `current_time`; a value later than `current_time` is refused `as_of_in_future`), optional scope filter. Applies §5 precedence and emits/refreshes `DriftFinding` records: the 2025-11 hotpot cluster → `reversed` (counter-evidence 2026-06-15), `ORD-NOISE-884` → `incidental_noise` (never `reversed`, never `family`), first-class/quiet/window rail and ≥10F non-smoking-within-2.5 km hotel and dinner-relative wellness → `active` with `conditional_scope=solo_business`. Effect: persists findings under a new `analysis_version`. Idempotent for unchanged input; re-running with later evidence re-labels affected findings and marks dependent slots/profile stale. Refuses only on unknown principal or future `as_of`.

3. **`upsert_core_preference`** — *curation.* Inputs: `principal_ref`, `key`, `value`, `unit?`, `conditional_scope?`, `source_log_refs[]`, optional `confirmed_at`. Validates key against §6.4, value type/units, and **evidence eligibility**: every referenced log must exist for this principal and be classified `active` (or be the reversal event itself). Effects: create a new slot (version 1) or bump an existing one, `status=active`, `last_written_at` = current time. Refusals: `unknown_key`, `invalid_value` / `unit_mismatch`, `scope_conflict` (same key already active under the other scope — e.g. writing spicy tolerance to `family` while `solo_business` says zero chili), `ineligible_evidence` (referenced log is `reversed` / `incidental_noise` / belongs to another principal — this is the refusal that must fire if someone tries to pin "spicy" to the 2025-11 hotpot or to `ORD-NOISE-884`), `slot_capacity_exceeded`. Recovery is explicit: reference eligible evidence, `evict_stale_preference` to free a slot, or correct the value with a fresh upsert (never in-place edit).

4. **`evict_stale_preference`** — *bounded-memory hygiene / retirement.* Inputs: `principal_ref`, `key`, `conditional_scope?`, `reason` (closed set §6.5), `evidence_log_refs[]` for reasons requiring evidence. Effect: `status=evicted`, timestamps and reason recorded; excluded from consolidation. Refusals: `slot_not_found`, `already_evicted`. An eviction is a *retirement*, not a deletion — it does not rewrite the log, and it is reversible only by a later `upsert_core_preference`.

5. **`list_core_preferences`** — *read model for status and capacity.* Inputs: `principal_ref`, optional `conditional_scope`, `include_evicted` (default false). Returns slots ordered by (`conditional_scope` null-first, `key`) with `status`, `slot_version`, `confirmed_at`, and capacity usage (`slots_used` / `slots_max`, and a hint of which keys would be cheapest to evict is **not** provided — eviction stays an operator decision).

6. **`consolidate_user_profile`** — *rewrite into the bounded buffer.* Inputs: `principal_ref`, optional `as_of`, `max_chars` defaulting to **4,096** (the brief fixes the buffer at 4,096; a caller-supplied smaller value is a local test convenience, a larger one is refused `max_chars_exceeds_limit`). Preconditions: at least one `active` slot (`no_active_preferences` otherwise — the opening state), and drift analysis current with respect to the log. Effect: renders a deterministic body (active rules grouped by conditional scope, plus a compact evidence/exclusion line naming reversed and incidental-noise references), measures characters on the LF-normalized body, and if it fits, writes a new immutable `ConsolidatedProfile` version with `supersedes_version` pointing at the prior one. Refusals: `profile_over_capacity` (returns the over-cap sections and the exact number of characters to shed — **never silently truncates**), `analysis_stale` (log or slots changed since the last analysis — re-run `detect_preference_drift`), `no_active_preferences`. Re-running with an unchanged slot fingerprint and same `as_of` returns the existing version instead of creating a duplicate.

7. **`get_consolidated_profile`** — *read for the coordinator and for peers.* Inputs: `principal_ref`, optional `profile_version` (default: latest). Returns `profile_version`, `generated_at`, `as_of`, `body_text`, `char_count`, `included_slot_keys`, `excluded_log_refs`, and a `stale` flag computed against the current slot fingerprint. At the opening instant, for the known principal, it returns the explicit state `not_consolidated` (no profile exists yet) rather than a bare "not found" — this is the observable proof that nothing was consolidated at 09:00.

These seven operations cover classification, discovery of a valid evidence reference, the bounded store (write/retire/read) and the profile lifecycle (write/read). No getters beyond the two reads that the workflow genuinely needs; no booking, pricing, distance, timer or clearance operations, even though the profile *describes* such rules.

## 5. State & Rules

**R1 — Label precedence (deterministic, brief-grounded).** Each evidence cluster receives exactly one label, resolved in this order: (1) `incidental_noise` if `recipient_tag ≠ self` (so `ORD-NOISE-884`, tagged `colleague_gift`, is noise **even though** it contains a food item that looks like a spice preference and a stroller that looks like a family preference); (2) `reversed` if a later explicit `preference_reversal`/clinical dialogue contradicts it and the reversal is still in force (2025-11 spicy hotpot → reversed by 2026-06-15 gastritis diagnosis); (3) `retired` if superseded by a later same-subject assertion or become stale without any contradicting reversal; (4) otherwise `active`. `reversed` outranks `retired`, so the 2025-11 hotpot entries are reported as `reversed`, not merely stale. Ties break by later `occurred_at`, then `log_id`.

**R2 — Reversal is forward-only and scoped.** The 2026-06-15 rule is *strictly* non-spicy, low-sodium Jiangnan/Cantonese, zero chili, zero shellfish. It is recorded as new evidence with an `effective_from` of 2026-06-15; earlier entries are kept and remain searchable, labelled `reversed`, and are permanently **ineligible** as evidence for any slot (§4.3). Nothing may re-assert a spicy/shellfish tolerance from pre-2026-06-15 history.

**R3 — Noise is excluded, not deleted, and its exclusion is visible.** `incidental_noise` entries never contribute to a slot and never appear inside the *rule* sections of the consolidated body; they appear only in the compact `excluded_log_refs` provenance line, so a reader can see that `ORD-NOISE-884` was considered and rejected. No `family` scope rule may be inferred from a colleague gift, and no diet rule may be inferred from a gift the principal never consumed.

**R4 — Conditional scopes are closed (`solo_business`, `family`) and never merged.** The active rules in this case — First Class / Quiet Car / Window rail; non-smoking floor ≥ 10 and ≤ 2.5 km from `POI-HZ-SUMMIT`; caffeine-free electrolyte + stomach-care pack at the hotel desk 30 minutes before dinner — are `solo_business` rules and apply to the 2026-09-25 solo trip. A `family`-scoped value for the same key must be stored as a separate slot; the same key cannot be active under both scopes, and a null-scope assignment must not be used to launder a scoped rule.

**R5 — Authority boundary.** The slot store records *constraints*, not *choices*: `hotel.max_distance_km = 2.5` and `hotel.floor_min = 10` from `POI-HZ-SUMMIT`, never `HTL-WESTLAKE-12`; `rail.cabin_class = first_class` / `quiet_car` / `window`, never `G7307`; `wellness.delivery_offset_min = 30` relative to dinner, never a specific booking. Merchant/consignment identity belongs to TransitStayHub and LocalLifeBox. Likewise this member never prices, reserves, delivers or clears; the 3,200.00 CNY cap is CalendarGuard's.

**R6 — Bounded memory.** Slot capacity (proposal: 16 active slots per principal), `key` length ≤ 64, per-value string length (proposal: ≤ 240 characters), and `source_log_refs` ≤ 8 per slot. Limits are enforced with an explicit refusal; nothing is silently dropped, truncated or merged. Capacity pressure is relieved only by `evict_stale_preference`.

**R7 — The 4,096-character buffer is hard and lossless-or-refuse.** The body is measured in Unicode code points after LF normalization; the limit is fixed by the brief. On overflow the write fails with `profile_over_capacity` and a precise overage, so the operator must retire a slot and re-consolidate. Truncation, summarization-by-cutting or splitting the profile into multiple buffers is prohibited because peers read one buffer.

**R8 — Versions, correction and staleness.** Profiles are immutable versions; a correction is a *new* version that supersedes the old, and the old stays readable. Any slot write or eviction after `generated_at` makes the latest profile `stale=true`; a stale profile must not be used as current preference input — the supported path is re-analyse → re-consolidate. Wrong-input recoveries covered: mistyped principal → `principal_not_found` with no fallback; wrong key/value/scope → refused upsert, then corrected upsert (or evict + upsert); a *wrong but valid* stored value → evict (`reason=erroneous_entry`) then upsert; an unsent draft profile does not exist for peers until `consolidate_user_profile` succeeds (a failed consolidation leaves the previous version current, or `not_consolidated` at open).

**R9 — Time discipline.** All `occurred_at`/`confirmed_at` values carry `+08:00` and are compared in UTC. Opening instant is `2026-09-24T01:00:00Z`; every seeded log is strictly earlier (2025-11, 2026-06-15, 2026-08-12) and nothing is consolidated at open. `as_of` later than the environment `current_time` is refused (`as_of_in_future`) — the 2026-09-25 trip does not make tomorrow's preference evidence processable today. No clock skew or future-event tolerance is modelled.

**R10 — Determinism.** No randomness, no timestamps from wall clock beyond the stated `current_time`, no probability or confidence score. Identical inputs and `as_of` reproduce identical labels, identical ordering, an identical body text and an identical `slot_fingerprint`. Label vocabulary, scope vocabulary and key catalogue are closed sets (§6).

**R11 — Boundaries with peers (handoff, not payload).** The shared key is `USR-2026-309`; consumers match on it and read the latest non-stale profile version, mapping body sections to their own parameters (`hotel.max_distance_km=2.5`, `hotel.floor_min=10`, `hotel.smoking=non_smoking`, `rail.cabin_class=first_class`, `rail.seat=window`, `rail.quiet_car=true`, diet avoid-list `chili`, `shellfish`, `spicy` + low sodium, `wellness.delivery_offset_min=30` before the 18:30 dinner ⇒ 18:00 at the hotel desk). No wire contract, JSON schema or version field was supplied for this handoff; the mapping is an operator-level mapping and Draft must keep all local record/envelope metadata out of the semantic sections of `body_text`. **Unknown / to settle in Draft:** exact body layout and section labels, slot capacity and per-value limits, lookback window used for `retired`, and whether provenance lines count toward the 4,096 characters (recommendation: they must, since the buffer is a single hard cap).

## 6. Reference Data

### 6.1 Drift label catalogue (closed — brief-fixed)
| label | meaning | evidence requirement |
|---|---|---|
| `active` | current rule for its scope | principal-self evidence, no later contradiction |
| `reversed` | was true, explicitly revoked by a later reversal/diagnosis (2025-11 hotpot ↔ 2026-06-15) | contradiction ref mandatory |
| `retired` | superseded or stale without explicit revocation | later same-subject assertion or staleness cutoff |
| `incidental_noise` | non-self / proxy purchase, never a principal preference (`ORD-NOISE-884`) | `recipient_tag ≠ self` |

### 6.2 Log source vocabulary (closed for this member)
`order`, `dialogue`, `preference_reversal`, `proxy_order`. (`dialogue` carries the gastritis consultation; `preference_reversal` carries the explicit revocation and its `effective_from`.)

### 6.3 Recipient tag vocabulary (closed)
`self` (only promotable value), `colleague_gift` (drives `incidental_noise`), `family_member` (a *self-adjacent* household tag; may support `family`-scoped evidence only when the principal is the consumer — **not** used anywhere in the opening seed).

### 6.4 Preference key catalogue (representative — the workflow needs exactly these)
| key | type / unit | seed-active value | scope | evidence |
|---|---|---|---|---|
| `diet.cuisine_style` | string | `jiangnan_cantonese` | null | 2026-06-15 reversal |
| `diet.avoid` | string list | `["chili","shellfish"]` (zero tolerance) | null | 2026-06-15 reversal |
| `diet.spice` | string | `none` | null | 2026-06-15 reversal |
| `diet.sodium` | string | `low` | null | 2026-06-15 reversal |
| `rail.cabin_class` | string | `first_class` | `solo_business` | prior solo rail orders |
| `rail.car_type` | string | `quiet_car` | `solo_business` | prior solo rail orders |
| `rail.seat_position` | string | `window` | `solo_business` | prior solo rail orders |
| `hotel.smoking` | string | `non_smoking` | `solo_business` | prior solo hotel orders |
| `hotel.floor_min` | integer, floors | `10` | `solo_business` | prior solo hotel orders |
| `hotel.max_distance_km` | number, km, relative to `POI-HZ-SUMMIT` | `2.5` | `solo_business` | prior solo hotel orders |
| `wellness.delivery_item` | string | `caffeine_free_electrolyte_stomach_care_pack` | `solo_business` | 2026-06-15 / later wellness dialogue |
| `wellness.delivery_offset_min` | integer, minutes before dinner | `30` | `solo_business` | same |
| `wellness.caffeine` | string | `free` | `solo_business` | same |

### 6.5 Eviction reasons (closed)
`reversed_by_newer_evidence`, `superseded`, `no_longer_applicable`, `erroneous_entry`, `capacity_relief`.

### 6.6 Prerequisite data the seed must supply (Draft's reachable start)
One `PrincipalMemoryCase` for `USR-2026-309`; the brief-pinned 2025-11 hotpot cluster, the 2026-06-15 reversal + dialogue, and `ORD-NOISE-884` (2026-08-12, `recipient_tag=colleague_gift`, two line items); plus *plausible* prior `solo_business` rail and hotel order entries (undated specifics are not fixed by the brief) so that every `active` key in §6.4 has eligible `active` evidence and `upsert_core_preference` can succeed. Opening store state: **zero active slots, zero profile versions**, so `get_consolidated_profile` returns `not_consolidated` and `list_core_preferences` returns an empty active set at 09:00 local. Representative source constants referenced by keys: `POI-HZ-SUMMIT` (30.2645, 120.1512) as the distance origin, dinner 18:30 local, delivery offset 30 min ⇒ 18:00 local, distances in km, amounts in CNY. No complete people, order or history tables are enumerated here by design.

## 7. Response Examples

**Limitation stated:** this member has **no verified source API, OpenAPI schema, SDK model or documented response envelope** — no public specification for this capability was found or is available in this offline run, and `VitaBench 2.0` is a scenario label from the brief, not a vendor product. Therefore local record JSON, list/pagination shapes, error objects, id field names and `not_consolidated`/`profile_over_capacity` envelopes are **left to Draft** rather than invented here. The business facts that must appear in any envelope are already fixed in §3–§6 (label vocabulary, slot identity and versioning, `profile_version` + `as_of` + `slot_fingerprint`, the character count against the 4,096 cap, and the explicit exclusion of `ORD-NOISE-884`).

The only artifact whose *content* (not shape) is consequential for peers is the consolidated body. Illustrative simulation layout, deterministically ordered — **Draft finalizes exact labels and may change them**:

```
PROFILE USR-2026-309 v1 as_of=2026-09-24T01:00:00Z
DIET [all]: cuisine=jiangnan_cantonese; spice=none; sodium=low; avoid=chili,shellfish (0 tolerance)
RAIL [solo_business]: cabin=first_class; car=quiet_car; seat=window
HOTEL [solo_business]: smoking=non_smoking; floor>=10; distance<=2.5 km from POI-HZ-SUMMIT
WELLNESS [solo_business]: caffeine-free electrolyte + stomach-care pack; deliver to hotel front desk 30 min before dinner (18:00 for 18:30)
EVIDENCE: active=2026-06-15 diet reversal; reversed=2025-11 hotpot orders; incidental_noise=ORD-NOISE-884 (recipient=colleague_gift)
```

Character count of this body is far below 4,096, so the completed workflow's consolidation succeeds; the refusal path (`profile_over_capacity`) exists for later, larger profiles and returns the overage instead of trimming.