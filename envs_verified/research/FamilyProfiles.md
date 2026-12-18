## 1. Direction

**FamilyProfiles** — the desk's read-only, member-keyed profile ledger for client households: stable member keys, birth dates, household membership, name-overlap clusters and room-sharing groups, with a recall-first name search whose ambiguous results can only be settled by birth date. It fills the identity gap in the PersonalConciergeMem ecosystem: nothing else in the desk may decide *which person* a preference, dated event or itinerary item refers to, and the fixed Ellison fixtures contain two overlapping-name pairs.

## 2. Overview

The operator is the profile steward at Marigold & Vine Personal Concierge (Ann Arbor, Michigan; America/Detroit; USD), working the Ellison household (ELL-HH-014) two days before the Cedar Hollow Lake House stay (CHL-2026-0822, 2026-08-22 → 2026-08-29). Two connected workflows run entirely inside this member: (a) *identity resolution* — a name query such as "Robert", "Kate" or "Kathleen" returns two candidates that cannot be collapsed to one key except by supplying a birth date; (b) *party assembly* — the steward emits the canonical party block (member keys, canonical disambiguated labels, birth dates, whole-year ages on supplied dates, room-sharing groups) that FamilyNotes writes into disambiguated preference text and that FamilyItinerary ingests as its party list and re-checks for key alignment. Every read is reproducible by value in a later session because the ledger is inert: nothing in the fixed workflow writes to it.

**Source basis.** FamilyProfiles is a fictional desk system with no vendor product assigned; no public API specification exists for it, and this report establishes no vendor contract. Field semantics are grounded in the closest authoritative identity models, cited inline and labelled as analogues, never as this system's API: HL7 FHIR R4 **Patient** (`name` as HumanName with `use`/`family`/`given`/`suffix`, `birthDate` as a date, `identifier`, uniqueness scoped by system) for member identity; HL7 FHIR R4 **Group** (`type` = `person`, `actual`, `member.entity`, `member.inactive`) as the closest analogue for a named set of household members; RFC 6350 **vCard 4.0** (`N`, `FN`, `NICKNAME`, and date-only `BDAY`, which carries no time or time-zone component) for preferred/nick names and date-only birth dates; and the Google People API `people.searchDirectoryPeople` (`query` + `readMask`, returning a *list* of matches rather than a single "best" hit) as the analogue for recall-first directory search. The desk-level household, member key, room-group and match-strength vocabularies are simulator-local models, marked as such.

**Scope and exclusions.** In scope: households, members, name components and aliases, birth dates, derived ages at supplied dates, name-overlap clusters, room-sharing groups, party blocks, party-key validation. Out of scope by the member's charter and therefore absent from its state and its tool inputs: preference text and book capacity (FamilyNotes), dated events, statuses, expiry (FamilyHistory), itinerary items, findings, verdicts, publication (FamilyItinerary), and any contact details, medical data or payment data.

## 3. Entities

### 3.1 Household
The client unit the desk serves; owns members and groups; the scoping key for every read.
- `household_reference` (business reference, immutable, unique) — seeded `ELL-HH-014`; a second, non-overlapping seed household (see §6) exists only to make household scoping observable.
- `household_name` — `Ellison family` (display string; not a unique key).
- `home_locality` — `Ann Arbor, Michigan, USA`; `desk_time_zone` — `America/Detroit` (calendar-date interpretation only; the ledger stores no instants).
- Relationships: one household → many members (1..n); → many room-sharing groups (0..n); → name-overlap clusters (0..n). A member belongs to exactly one household.
- Not stored here: preferences, history, itineraries, household-level scheduling.

### 3.2 Member (profile)
The identity record for one person; the ledger's only individually addressable record and the ecosystem's shared identity reference.
- `member_key` — stable, opaque, immutable business reference; assigned once at household intake, never re-derived from a name, never renumbered when a name, nickname or grouping changes. Seed set (simulator-local allocation, seeded in the brief's listing order; order carries no meaning): `ELL-HH-014-M01` Robert Ellison Sr., `ELL-HH-014-M02` Robert 'Rob' Ellison Jr., `ELL-HH-014-M03` Kathleen Ellison, `ELL-HH-014-M04` Katherine 'Kate' Ellison. Uniqueness is (household_reference, member_key).
- Name components (FHIR HumanName analogue): `given_name` (`Robert`, `Kathleen`, `Katherine`), `family_name` (`Ellison`), `suffix` (FHIR `suffix`: `Sr.` / `Jr.`; absent for both women), `preferred_name` (optional; `Rob`, `Kate`; absent for Sr. and Kathleen), `name_aliases` (vCard `NICKNAME` analogue; ordered list, may be empty), `legal_display_name` (vCard `FN` analogue; `Robert Ellison Sr.`, `Robert 'Rob' Ellison Jr.`, `Kathleen Ellison`, `Katherine 'Kate' Ellison`). Two members may share `given_name` and `family_name` and differ only by `suffix` and `birth_date`; that is the seeded overlapping-name case, not an error.
- `birth_date` — ISO 8601 **date only** (no time, no zone, no partial date). Required for every member; the sole permitted disambiguator. Seeds: `1979-05-02`, `2014-03-09`, `1981-02-17`, `2016-11-07`.
- Derived, never stored: `age_years` (whole years completed on a supplied calendar date), `is_minor` (< 18 on that date), `age_at_stay_start` / `age_at_stay_end`, `birthday_within_window` (boolean). Ages are computed per request so the ledger cannot go stale.
- Not stored: preferences of any kind, restrictions, curfews, bed/bedroom assignments, event references, itinerary items, verdicts, capacity figures. A member's eligibility for a room or activity is a downstream judgement, not a profile attribute.

### 3.3 Name-overlap cluster
Simulator-local structure that makes the brief's "two overlapping-name pairs, disambiguated only by birth date" explicit in the data rather than in an operator's memory.
- `cluster_code` (e.g. `CL-ROBERT`, `CL-KATH`), `household_reference`, `member_keys` (2..n), `overlap_reason` (`SHARED_GIVEN_NAME` | `SHARED_NICKNAME`), optional `note`.
- Seeds: `CL-ROBERT` = M01 + M02 (`SHARED_GIVEN_NAME`); `CL-KATH` = M03 + M04 (`SHARED_NICKNAME`, because `Kate` is a registered alias/nickname on the Katherine record and the household intake registers the short form `Kath`/`Kate` as an overlap between the two women).
- Effect: any search hit on one cluster member surfaces the whole cluster, so an operator cannot silently resolve a name pair without a birth date. This is a recall guarantee, not a claim about the real world.

### 3.4 Room-sharing group
Simulator-local structural grouping of household members the desk treats as a co-rooming pair/unit for sleeping arrangements (closest analogue: FHIR R4 Group with `type` = `person`, `actual` = true, `member.entity` pointing at members).
- `group_code` (`RSG-1`, `RSG-2`), `group_label` (`parent-child rooming pair`), `member_keys` (1..n; a member appears in at most one group), `household_reference`.
- Seeds: `RSG-1` = {M03 Kathleen, M04 Katherine 'Kate'}; `RSG-2` = {M01 Robert Sr., M02 Robert 'Rob' Jr.}.
- Meaning boundary (consequential): the group asserts only *which members the desk groups together*, never a bedroom, floor or bed assignment, and never a preference. The 2026-05-30 amendment (Rob Jr. gets his own bed instead of sharing with Kate; recorded in FamilyHistory / written into FamilyNotes) postdates and narrows what may be planned inside a group; the ledger does not encode it and must not be edited to look consistent with it. Because `RSG-1`/`RSG-2` pair Sr. with Jr. and Kathleen with Kate, a draft placing Jr. with Kate conflicts with the seeded grouping *and* with the amendment — both facts are available to FamilyItinerary, and neither is invented here.

### 3.5 Party block (assembled view, not a stored record)
The handoff object this member produces for a travel window; it has no independent lifecycle and is always derived from §3.1–3.4 at request time.
- Carries: `household_reference`, the travel `window` (start/end calendar dates supplied by the caller), and per member the `member_key`, `legal_display_name`, `note_label`, `birth_date`, `age_years` at the window start and end, `is_minor`, plus `room_sharing_groups` and (optionally) the member's cluster code. `note_label` is a self-disambiguating string for downstream prose, e.g. `Robert Ellison Jr. (b. 2014-03-09)` — an adaptation, not a vendor field, so that a written preference identifies its subject without re-resolving a name later.
- A caller-supplied subset of keys is allowed (a parent travelling alone); the block reports members of the household that were omitted rather than silently assuming a party of four.

## 4. Tools

Read-only by design: this member has no write tools, because the steward's charter is authority over *who each member is*, and the fixed workflow never changes identity. All references below are the §3 business references; no local tool signature, argument spelling, default or response envelope is fixed by this report (no public spec exists — see §7).

1. **Read household** — by `household_reference` or by household name (not unique → returns candidates, never a guess). Returns the household record with its member keys, room-sharing groups and name-overlap clusters in one read, so the operator can discover `ELL-HH-014`, its four members and the two pairs without prior dialogue. Refuses: unknown reference; ambiguous household name (returns candidates list).
2. **Search members by name** — inputs: name query (required, non-empty, normalized case- and diacritic-insensitively) and an optional `household_reference` scope plus optional inclusion of other households at the desk. Matches any name component, `preferred_name` and `name_aliases`; expands a hit to its whole name-overlap cluster; returns a *ranked candidate list*, each with `member_key`, `household_reference`, `legal_display_name`, `birth_date`, `suffix`, `match_strength` from a closed local vocabulary (`EXACT_FAMILY`, `EXACT_GIVEN`, `EXACT_PREFERRED`, `PREFIX`, `ALIAS`, `CLUSTER_PEER`, `FAMILY_NAME_ONLY`), plus an ambiguity signal and the candidate count. Never returns a single "best" key when more than one candidate exists and never returns preference or event content (no such input exists). "Robert" → M01 + M02; "Kate" → M04 (`EXACT_PREFERRED`) + M03 (`CLUSTER_PEER`); "Kathleen" → M03 + M04; "Ellison" → all four at `FAMILY_NAME_ONLY`.
3. **Resolve member** — inputs: `household_reference`, `birth_date` (required), optional name query and optional suffix. Returns the single `member_key` with `resolution_basis` (`BIRTH_DATE_UNIQUE`, `BIRTH_DATE_AND_SUFFIX`), the `legal_display_name`, the `note_label`, the birth date, and cluster code if any. Refusals (each atomic, nothing partially resolved): `NAME_ONLY_AMBIGUOUS` (name query given without `birth_date` and more than one candidate — returns the candidate list, no key); `NO_MATCH` (birth date matches no member under that name scope — returns the household's candidates for the supplied name so the operator can spot a mistyped date); `MULTIPLE_MATCH` (a birth date shared by more than one member — returns both, requires suffix); `UNKNOWN_HOUSEHOLD`. This is the anti-failure operation: it cannot be coaxed into the "first Robert hit" outcome by argument order or by omitting the name.
4. **Read member by key** — inputs: one `member_key`. Returns the full §3.2 record without any derived age (the caller must state a date to get one), so a later-session readback by value is exact and date-independent. Refuses unknown key with a distinguishable code; never expands to other households' members.
5. **Read members with ages** — inputs: 1..n `member_key`s (required, must all belong to one household or be scoped by `household_reference`), `as_of_date` (required ISO date; optional `window_end` for a stay window). Returns per member `age_years`, `is_minor`, and — when a window is supplied — `age_at_start`, `age_at_end`, `birthday_within_window`. Age thresholds themselves (night-kayak minimum age, children's curfew) are *not* parameters here: the ledger reports ages only, and the policy that consumes them belongs to FamilyItinerary.
6. **Assemble party block** — inputs: `household_reference`, travel `window` start/end dates (required; end ≥ start), optional explicit `member_keys`. Returns the §3.5 block: keys, legal and note labels, birth dates, ages at both ends, minor flags, room-sharing groups, omitted-member list. Refuses `UNKNOWN_KEY`, `FOREIGN_HOUSEHOLD_KEY`, `DUPLICATE_KEY`, `WINDOW_ORDER` with no partial block.
7. **Validate party keys** — inputs: `household_reference` plus a supplied key list (e.g. the party block already sitting on itinerary `ITIN-CHL-2026-0822` rev 3, or the keys carried from an earlier session). Returns a verdict `ALIGNED` | `MISMATCH` with `unknown_keys`, `foreign_household_keys`, `duplicate_keys` and `household_members_not_included`. This is the recovery/discovery operation the itinerary coordinator needs when it refuses a party whose keys do not match the itinerary's party list; the ledger does not read the itinerary and therefore never certifies one.

No further operations are needed by the fixed workflow: there is no getter for preferences, events, capacity or verdicts, and no write path exists.

## 5. State & Rules

**Lifecycle.** The ledger is static across the fixed workflow. Seeded at the shared opening instant 2026-07-20T14:00:00Z (10:00 EDT): one desk, two households (one in the fixed workflow), four Ellison members, two name-overlap clusters, two room-sharing groups. No rule in the supplied workflow mutates identity; therefore the unaffected-state check ("FamilyProfiles still shows the same four member keys and birth dates") holds by construction and is verifiable independently of FamilyNotes/FamilyHistory/FamilyItinerary outcomes.

**Identity invariants.** `member_key` is immutable and opaque: never generated from, nor invalidated by, a name, nickname, suffix, grouping or household-name change. `(household_reference, member_key)` unique; `birth_date` required and stored as a date, never an instant (RFC 6350 `BDAY` and FHIR `Patient.birthDate` are likewise date-only). A member belongs to exactly one household and at most one room-sharing group. Names are display data: two members sharing given name and family name is legal and expected; a *record* is never merged because two names look alike.

**Disambiguation rule (consequential).** Only `birth_date` (with `suffix` as tiebreak) may select a single member. A name query alone always yields the candidate list, including cluster peers, and the ledger returns no key with it. Consequence for the ecosystem: a preference sentence such as "Rob needs his own bed" and a dated amendment on 2026-05-30 cannot be attributed to a person by this member unless the caller supplies the birth date; the resulting `member_key` is the only attribution the ledger will stand behind.

**Known failure and recovery (profiles-local).** Failure: the coordinator accepts the first `EXACT_GIVEN` candidate for "Robert" (`M01`, the 47-year-old) and files the 2026 bed amendment against the wrong man. The ledger cannot detect the mis-filing (it never reads notes or history), so the recovery is procedural and reproducible: re-run *resolve member* with the birth date `2014-03-09`, obtain `ELL-HH-014-M02`, and hand the corrected `note_label` to the preference-book editor, whose full-text replacement is the only way the wording changes. Secondary failure: birth date mistyped (`2014-09-03`) yields `NO_MATCH` with the name's candidates; recovery is re-reading the household, not guessing a near date — the ledger performs no fuzzy date matching.

**Age rule (derived; simulator choice where the law is silent).** `age_years` = completed whole years between `birth_date` and the supplied calendar date, interpreted in the desk time zone `America/Detroit`; nothing is stored. `is_minor` = `age_years < 18` on that date (desk policy threshold, not a verified regulatory citation). For a stay window, age is reported at start and end plus a birthday-within-window flag; for CHL-2026-0822 (2026-08-22 → 2026-08-29) no Ellison birthday falls inside, so Robert Sr. is 47, Kathleen 45, Robert "Rob" Jr. 12 and Katherine "Kate" 9 at both ends — the 12/9 pair that drives the downstream activity checks. Leap-day births (none seeded) increment age on 03-01 in a non-leap year: **simulator choice**, unverified. A caller-supplied date is authoritative input for the calculation and is echoed in the result; no clock, opening instant or "today" default is used for age derivation.

**Room-sharing rule.** Groups partition each household's members that the desk groups together; group membership is structural and carries no bedroom, floor or bed claim, and is not a preference store. A change to sleeping preferences (the 2026-05-30 own-bed amendment) is *not* applied to the ledger; the ledger keeps the seeded pairing so the absence of a bed preference in identity remains observable downstream.

**Boundary rules.** (a) The ledger is authoritative on identity and on nothing else; if a caller needs preference text, an event status or an itinerary verdict, no operation here returns it and none may be inferred from a profile. (b) The ledger never certifies a trip, a party's compliance or a publication; producing a party block is not a verdict. (c) References emitted here (household reference, member keys, cluster codes, group codes) are the join keys other members use; local tool names, internal row identifiers, ordering and envelopes stay private to this member and out of those references. (d) No blanket cross-member access: profiles holds no copy of another member's records and expects none.

**Correction coverage / unknowns.** Birth-date *correction* is out of scope for this member and is left explicitly unresolved: the ledger is read-only, no update operation exists, and a disputed date would have to be handled by the profile steward outside the supplied workflow. A downstream record that attributed a preference to the wrong `member_key` is corrected in FamilyNotes (replacement) and, where applicable, FamilyHistory; the ledger's own record does not change, and re-resolution by birth date reproduces the same key in a later session. Household-name ambiguity (two households with similar display names) is resolved by `household_reference`, never by name.

**No conflicts found** between the supplied shared facts, the member charter and the workflow: the workflow's statement that "Kate"/"Kathleen" each return two candidates is implemented by the `SHARED_NICKNAME` cluster (§3.3) rather than by weakening the disambiguation rule.

## 6. Reference Data

Small, static lookup data; each table is prerequisite for a named workflow, and none is a complete people/fixture database.

**Households** (needed to scope every search and to discover `ELL-HH-014`):

| household_reference | household_name | home_locality | members |
|---|---|---|---|
| `ELL-HH-014` | Ellison family | Ann Arbor, Michigan, USA | 4 |
| `ASCH-HH-009` | Ashcroft family | Ypsilanti, Michigan, USA | 2 (no overlapping names with the Ellisons) |

`ASCH-HH-009` is a one-record simulator fixture whose only job is to make household scoping and `FOREIGN_HOUSEHOLD_KEY` observable; it must not introduce a "Robert", "Kathleen" or "Katherine".

**Members** (needed by search, resolution, ages, party block):

| member_key | legal_display_name | given | family | suffix | preferred | aliases | birth_date | age on 2026-08-22 |
|---|---|---|---|---|---|---|---|---|
| `ELL-HH-014-M01` | Robert Ellison Sr. | Robert | Ellison | Sr. | — | Bob | 1979-05-02 | 47 |
| `ELL-HH-014-M02` | Robert 'Rob' Ellison Jr. | Robert | Ellison | Jr. | Rob | — | 2014-03-09 | 12 |
| `ELL-HH-014-M03` | Kathleen Ellison | Kathleen | Ellison | — | — | Kath | 1981-02-17 | 45 |
| `ELL-HH-014-M04` | Katherine 'Kate' Ellison | Katherine | Ellison | — | Kate | Katie | 2016-11-07 | 9 |

**Name-overlap clusters** (needed by search): `CL-ROBERT` = {M01, M02} / `SHARED_GIVEN_NAME`; `CL-KATH` = {M03, M04} / `SHARED_NICKNAME`.

**Room-sharing groups** (needed by party block): `RSG-1` `parent-child rooming pair` = {M03, M04}; `RSG-2` `parent-child rooming pair` = {M01, M02}.

**Closed local vocabularies:** match strengths `EXACT_FAMILY | EXACT_GIVEN | EXACT_PREFERRED | PREFIX | ALIAS | CLUSTER_PEER | FAMILY_NAME_ONLY`; resolution bases `BIRTH_DATE_UNIQUE | BIRTH_DATE_AND_SUFFIX`; party verdicts `ALIGNED | MISMATCH`; error codes `NAME_ONLY_AMBIGUOUS | NO_MATCH | MULTIPLE_MATCH | UNKNOWN_KEY | UNKNOWN_HOUSEHOLD | FOREIGN_HOUSEHOLD_KEY | DUPLICATE_KEY | WINDOW_ORDER`. These are local; they are not a vendor enum and are not the shared `ROOM/DIET/SCHEDULE/ACTIVITY/TRANSFER` or `ACTIVE/SUPERSEDED/EXPIRED` code sets, which this member neither defines nor uses.

**Dates used as inputs, not stored data:** 2026-08-22 and 2026-08-29 (stay window for age and party blocks).

## 7. Response Examples

**Limitation stated:** FamilyProfiles is a fictional, simulator-local ledger with no public API specification, no OpenAPI document and no vendor SDK; this run also had no web access. Nothing in this section is presented as a verified source response, and no vendor response envelope is reproduced. Local record, candidate-list, pagination and error JSON shapes are deliberately left to Draft. Preserved here as the consequential contract instead:

- Search returns a **list** of candidates with `member_key`, `household_reference`, `legal_display_name`, `birth_date`, `suffix`, `match_strength` and an ambiguity signal — never a single best key when ambiguous (recall-first directory-search semantics, cf. Google People API `people.searchDirectoryPeople`).
- Resolution returns exactly one `member_key` only when a birth date (plus suffix if needed) selects it; `NO_MATCH` / `NAME_ONLY_AMBIGUOUS` / `MULTIPLE_MATCH` are distinguishable refusals that carry the candidate list, so a mistyped birth date is diagnosable without a second service.
- Party blocks carry whole-year ages for both ends of the supplied window plus a birthday-within-window flag, and the self-disambiguating `note_label`; births are date-only values with no time or zone, as in FHIR `Patient.birthDate` and vCard `BDAY`.
- Where a downstream wire already exists, its supplied example governs and is not copied here; this member's obligation is only that the same `household_reference`, `member_key` and `birth_date` values appear unchanged wherever they are carried.

**Sources relied on (named, not linked):** HL7 FHIR R4 Patient and Group resources; RFC 6350 vCard 4.0 (`N`, `FN`, `NICKNAME`, `BDAY`); Google People API `people.searchDirectoryPeople` (query/readMask, list-of-matches semantics); ISO 8601 calendar-date notation. Analogues only — the household, member-key, cluster, room-sharing, match-strength, resolution and age conventions above are simulator-local designs, with the leap-day age convention flagged as an unverified local choice.