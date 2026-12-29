## 1. Direction

**NotebookParams** — the effective-dated, keyed formulation register for project PRJ-AMBER: five shared parameter keys with fixed units, dated amendments, formulation states ACTIVE/SUPERSEDED/WITHDRAWN, a current readback kept apart from immutable amendment history, and the chemist's authority to supersede an abandoned formulation line or reinstate a withdrawn one. It fills the "current truth + dated provenance" gap that NotebookDigest's prose-only journal cannot hold, and supplies the stable snapshot identity NotebookReview pins.

## 2. Overview

Operator: Dr. Owen Kase, formulation chemist. Two connected workflows: (a) **record** a dated amendment to the ACTIVE baseline (FORM-AMBER-B) or change a formulation's state, and (b) **read back** the exact current parameter set, formatted stably across sessions, so the coordinator can transcribe verbatim into the compressed journal and the review chair can pin an identical snapshot and later compare a live re-read against it. Opening truth: PRJ-AMBER, FORM-AMBER-A and swatch Amberline 04 (#C9822E) SUPERSEDED as of 2026-04-19; FORM-AMBER-B ACTIVE since 2026-04-22, current values from the dated amendment of 2026-06-11; opening instant 2026-07-20T14:00:00Z (10:00 EDT).

**Source basis and limitation.** No freely citable public API for a coatings-formulation register or a PLM "effective-dated recipe" object was verified, so the register is an **adaptation**. Its keyed, version-retained register semantics are grounded in the documented Amazon EC2 Systems Manager (SSM) Parameter Store API, API version `2014-11-06` — `PutParameter` (with `Overwrite`), `GetParameter`, `GetParameterHistory`, `GetParametersByPath`, `LabelParameterVersion` (`SSM API Reference`, API version 2014-11-06; `AWS Systems Manager User Guide`, "Working with parameter versions"). Effective dating, component states, and multi-key atomic amendments have **no SSM counterpart** and are business-driven adaptations grounded in temporal-data practice (SQL:2011 system-versioned tables, ISO/IEC 9075-2:2011; SCD-Type-2 current-vs-history convention). Unit and field semantics come from the shared brief plus domain standards: 60° gloss in gloss units per ASTM D523 / ISO 2813, `phr` as parts per hundred resin (rubber/coatings convention), °C and minutes for cure schedules, sRGB hex per CSS Color Module Level 4.

**Exclusions.** No journal text, no character-cap arithmetic, no lesson narratives, no MATCH/MISMATCH verdict and no review record (each belongs to a sibling member). No trial-level test data. No per-key value deletion or ad-hoc key creation: the five keys are a closed shared catalogue.

## 3. Entities

**Formulation** (owned by this register; one record per formulation code)
- `code` (shared identity, exact: `FORM-AMBER-A`, `FORM-AMBER-B`), `project_code` (`PRJ-AMBER`), display label, target swatch reference (`swatch_code` + hex, e.g. Amberline 05 `#C77F2A`).
- `state` ∈ `{ACTIVE, SUPERSEDED, WITHDRAWN}` — closed three-value vocabulary from the shared brief; only this member sets it.
- `state_effective_date` (calendar date; America/Indiana/Indianapolis), `state_reason`, `successor_code` (nullable), `superseded_by`/`supersedes` linkage (B supersedes A).
- `activation_date` — FORM-AMBER-B: 2026-04-22; FORM-AMBER-A's activation date is **not fixed by the brief** (unknown; do not invent it as historical fact — a "opened before the notebook window" placeholder or omission is Draft's choice).
- `current_set_version` (integer, local numbering — see State & Rules), `amendment_count`.
- Consequence of the shared dates: A is superseded on **2026-04-19** but B only becomes ACTIVE on **2026-04-22**, so the register must tolerate a legitimate **three-day window (2026-04-19 → 2026-04-22) with no ACTIVE baseline for PRJ-AMBER**. Do not "repair" this gap.

**ParameterKeyDefinition** (reference data, closed catalogue — see §6): `key`, `unit` (verbatim string), `value_type` (`decimal` | `integer`), display order. Units are fixed once and carried verbatim downstream: `pigment_load_pct` = "percent by mass"; `dispersant_dosage_phr` = "parts per hundred resin"; `cure_temp_c` = "degrees Celsius"; `cure_min` = "minutes"; `gloss_60` = "gloss units".

**ParameterValueVersion** (per `(formulation_code, key)`; the unit of keyed history)
- `value` stored and returned as a **string** (SSM stores `Value` as a string — `GetParameter`/`GetParameterHistory`, SSM API 2014-11-06), formatted canonically: `18.5`, `1.2`, `145`, `25`, `62` (no trailing zeros, no thousands separators, `.` decimal point, no unit suffix inside `value`).
- `unit` (verbatim, from the key definition), `effective_date` (date), `recorded_at` (instant, UTC with local rendering), `amendment_ref`, `superseded` (true except for the version in force).
- Versions are never edited or deleted; a new dated version supersedes the prior one for that key.

**Amendment** (dated amendment record; immutable once accepted)
- Local `amendment_ref` (not shared with any sibling), `formulation_code`, `effective_date`, `recorded_at`, `reason` (required free text), `changes[]` each `{key, previous_value (nullable on first set), new_value, unit}`, `resulting_set_version`, optional `evidence_refs[]` (shared `TRL-…` codes, e.g. `TRL-2606-C`, as provenance only — trials themselves are NotebookLessons' records).

**FormulationStateChange** (dated state transition record): `formulation_code`, `from_state`, `to_state`, `effective_date`, `recorded_at`, `reason`, `successor_code` (nullable). Keeps supersession and reinstatement dated rather than a single mutable flag on the Formulation.

**CurrentReadback** (computed projection, not stored truth): formulation `state` + `state_effective_date`, `as_of` (instant + local date), `set_version`, `latest_effective_date`, `values[]` in fixed key order with `{key, value, unit, effective_date, amendment_ref}`, plus a **canonical snapshot fingerprint** and a flag/statement of whether these values are the project's current baseline truth (only when `state = ACTIVE`). Fingerprint is simulator-local: deterministic string over the five keys in catalogue order including the raw value strings, e.g. `pigment_load_pct=18.5|dispersant_dosage_phr=1.2|cure_temp_c=145|cure_min=25|gloss_60=62`, hashed or returned literally — Draft picks the encoding, but it must be byte-stable across sessions so a pinned snapshot can be re-compared without re-derivation ambiguity.

**Swatch / project references** (prerequisite data only, not this member's business objects): `PRJ-AMBER`; swatches `Amberline 04` #C9822E (SUPERSEDED 2026-04-19), `Amberline 05` #C77F2A (active baseline's target), `Mistgrey 12` #9AA6A0, `Olive Drift 03` #7E8C4A. Hex values are synthetic, benign, fictional fixtures.

## 4. Tools

Six focused capabilities. Local names/signatures are Draft's; each must map to a documented source operation or be labelled an adaptation.

1. **List formulations for a project** (`project_code` = `PRJ-AMBER`) — read-only. Returns each formulation's code, state, state effective date, supersedes/superseded-by, swatch reference, current set version, amendment count. This is how a chemist discovers that A is SUPERSEDED and B is the ACTIVE baseline. Analogue: `GetParametersByPath` over a project path (`SSM API Reference`, API version 2014-11-06; supports `Recursive`, `ParameterFilters`, `MaxResults`/`NextToken` pagination) — but SSM has no state attribute or formulation grouping, so grouping and states are an **adaptation**.

2. **Get current parameter readback** (`formulation_code`) — read-only, the member's central operation. Returns state, `as_of`, set version, latest effective date, the five keyed values with fixed units and per-key effective dates, and the canonical fingerprint. For a non-ACTIVE formulation the same values are returned **frozen at the state effective date and labelled with that non-ACTIVE state**, so FORM-AMBER-A's frozen numbers can never be mistaken for current project truth. Analogue: SSM `GetParameter` returns `Name, Value, Type, Version, LastModifiedDate, ARN, DataType, Selector` for one key — a **composite five-key readback is a simulator composition**, because SSM has no transactional multi-key read.

3. **Get amendment history** (`formulation_code`, optional `since_date`/`until_date`) — read-only, deliberately separate from tool 2 (shared brief: "a current readback separated from amendment history"). Chronological, dated amendments with `previous_value → new_value` per key, reason, `resulting_set_version`. Analogue: `GetParameterHistory` returns per-version `Version, Value, LastModifiedDate, LastModifiedUser, Description, Labels, AllowedPattern, Policies, Tier, Type`, `MaxResults`/`NextToken`-paginated — per-key only; a formulation-level amendment grouping is an **adaptation**.

4. **Record dated parameter amendment** (`formulation_code`, `effective_date`, `changes[]`, `reason`) — the only write that changes values. Effect: appends one immutable amendment, creates new `ParameterValueVersion` records, increments `set_version`; the current readback changes only if `effective_date` ≤ the current local date. **All-or-nothing across the submitted keys** (adaptation: SSM `PutParameter` writes one parameter per call and offers no multi-key transaction, so a partial-write hazard exists in the source model and must not be reproduced). Preconditions and refusals in §5. Analogue: `PutParameter` with `Overwrite` (documented: creates a new version; without `Overwrite` an existing name yields `ParameterAlreadyExists`), `AllowedPattern` value validation (`InvalidAllowedPatternException`), `DataType`/`Type` typing (`UnsupportedParameterType`).

5. **Change formulation state** (`formulation_code`, `new_state`, `effective_date`, `reason`, optional `successor_code`) — the chemist's authority to supersede the abandoned line, withdraw, or reinstate a withdrawn entry. Effect: appends a dated `FormulationStateChange`, sets `state`/`state_effective_date`, freezes that formulation's values as of that date. Must at minimum support `ACTIVE → SUPERSEDED` (as happened to FORM-AMBER-A effective 2026-04-19) and `WITHDRAWN → ACTIVE` (reinstatement); Draft may add `ACTIVE → WITHDRAWN` and `SUPERSEDED → WITHDRAWN`. No SSM counterpart exists — pure **adaptation**; SSM parameters have no lifecycle state and `DeleteParameter(s)` removes rather than retires, which is precisely the behaviour this register must *not* reproduce (a withdrawn/superseded formulation stays readable as history).

6. **Get parameter key catalogue** — read-only reference data the operator needs before any amendment: the five keys with their exact unit strings, value type, and display order. No SSM equivalent (SSM has no shared typed schema registry); units are grounded in the shared brief and ASTM D523 / ISO 2813 and `phr` convention. If Draft prefers, the same content may be exposed as catalogue data plus a documented constant rather than a tool — but the closed key set and unit strings must be discoverable from inside this environment without prior dialogue.

**Explicitly out of scope:** no tool that compares a pinned snapshot and returns `MATCH`/`MISMATCH` (that verdict belongs to NotebookReview), no tool returning journal text or lengths, no lesson search, no ad-hoc key creation, no hard deletion of parameters or amendments.

## 5. State & Rules

**Identity and ordering.** Case identity is `project_code` + `formulation_code`, never a local row id. Shared wire values carried verbatim: `PRJ-AMBER`, `FORM-AMBER-A`, `FORM-AMBER-B`, the five keys, the five unit strings. Sibling members match on these strings plus `set_version`/`effective_date`/fingerprint; internal ids, audit metadata and routing fields stay local and are not part of what a peer must echo.

**Effective-dating resolution.** Values resolve per key to the version with the latest `effective_date` ≤ the current local date (America/Indiana/Indianapolis; opening 2026-07-20, EDT/UTC-4), tie-broken by `recorded_at`. The 2026-06-11 amendment is therefore in force at opening. Dates are calendar dates, not instants; do not invent clock skew or a future-event tolerance.

**Opening truth fixed by the brief (must not drift).** FORM-AMBER-A + swatch Amberline 04 #C9822E SUPERSEDED effective 2026-04-19; FORM-AMBER-B ACTIVE effective 2026-04-22; in force values from 2026-06-11: `pigment_load_pct` 18.5 percent by mass, `dispersant_dosage_phr` 1.2 parts per hundred resin, `cure_temp_c` 145 degrees Celsius, `cure_min` 25, `gloss_60` 62 gloss units. The values in force *before* 2026-06-11, and FORM-AMBER-A's frozen values, are **not fixed by the brief**: Draft may seed plausible simulator-authored history or omit untraceable numbers, but must label them simulator data and must never let them appear as current truth or contradict the 2026-06-11 set. Likewise A's activation date is unknown.

**Amendment preconditions and refusals (all refusals atomic — no version created, no `set_version` bump, no partial key application).** Refuse when:
- the formulation is unknown (analogue: `ParameterNotFound`);
- the formulation state is not `ACTIVE` (values of a SUPERSEDED/WITHDRAWN line are frozen history; reinstate first via tool 5) — an **adaptation**, since SSM permits overwriting any parameter at any time;
- `effective_date` is earlier than the formulation's `activation_date`, earlier than the latest already-recorded `effective_date` for that formulation (no retroactive insertion into dated history), or later than the current local date (no future dating — simulator choice; whether a real register schedules future amendments is unverified);
- any key is outside the closed catalogue, or the value does not parse as the key's `value_type`, or is negative/non-finite (analogue: `AllowedPattern`/type rejection). **No numeric plausibility bounds are established by the brief or any source** — do not invent tolerances; a local range, if added, must be labelled simulator policy;
- `reason` is empty (a dated amendment is evidence; an unexplained amendment is not);
- every submitted `new_value` equals the value already in force at that date ("no change") — simulator choice, stated so a client can predict the refusal.

**Corrections and history.** An accepted amendment is immutable. A wrong value or wrong date is corrected by a **new** amendment dated at the current local date, with `reason` naming the amendment being corrected; the erroneous version remains readable in history, marked superseded. Free-text `reason` is the only channel for correction narrative — this member issues no journal prose.

**State machine.** Closed vocabulary `ACTIVE | SUPERSEDED | WITHDRAWN`. Rules: at most one ACTIVE formulation per project at any instant; **zero is legal** (the 2026-04-19 → 2026-04-22 gap proves it); a state change requires `effective_date` ≥ activation date, ≤ current local date, and a non-empty `reason`; `successor_code`, if supplied, must be a different existing formulation in the same project; `WITHDRAWN → ACTIVE` is refused while another formulation is ACTIVE in the project (the operator must supersede or withdraw that one first — the resulting no-ACTIVE interval is legal). Whether `SUPERSEDED → ACTIVE` is permitted is a **Draft choice**; the verification workflow only needs `ACTIVE → SUPERSEDED` and `WITHDRAWN → ACTIVE`. Superseding the ACTIVE baseline (the brief's later scenario for FORM-AMBER-B) must be permitted and must **not** require a named successor, because the register already tolerates a baseline-less interval; once superseded, readback for that code returns frozen values labelled non-ACTIVE.

**Downstream consequences this member must make observable, not decide.** Because the readback is stable and dated, a review that pinned the 2026-06-11 snapshot returns MATCH while B is ACTIVE and unchanged; after a later dated amendment that raises `cure_temp_c` (or after B is superseded), the same live readback differs in value, `set_version`, `latest_effective_date` and fingerprint, which is what turns a downstream comparison into a mismatch. This register states the change; it never states the verdict. Reinstating or amending A can never be mistaken for the B baseline because the state and code travel with every readback.

**Retention.** Nothing purges. History spans months (2026-03 → 2026-07) and beyond; superseded amendments and superseded/withdrawn formulations stay readable indefinitely so a later session with no prior dialogue can reconstruct how the current set came to be.

**Unknowns / open for Draft.** Exact local ids and `set_version` numbering (recommend: version 1 = values at activation, so the 2026-06-11 amendment produces version 2); whether a no-successor supersession records `successor_code: null` or a "to be determined" marker; the precise fingerprint encoding; whether to ship simulator-authored pre-2026-06-11 and FORM-AMBER-A values.

## 6. Reference Data

**Parameter key catalogue (closed, 5 entries)** — needed by any amendment (valid input discovery) and carried verbatim into the journal and review snapshot.

| key | unit (verbatim) | value_type | in force 2026-06-11 (FORM-AMBER-B) |
|---|---|---|---|
| `pigment_load_pct` | percent by mass | decimal | `18.5` |
| `dispersant_dosage_phr` | parts per hundred resin | decimal | `1.2` |
| `cure_temp_c` | degrees Celsius | integer | `145` |
| `cure_min` | minutes | integer | `25` |
| `gloss_60` | gloss units | integer | `62` |

Key order above is the shared declaration order; use it for display and for the canonical fingerprint.

**Formulation register seed (prerequisite state, not a closed catalogue)**

| code | project | swatch | state | state effective | values in force |
|---|---|---|---|---|---|
| `FORM-AMBER-A` | PRJ-AMBER | Amberline 04 `#C9822E` | SUPERSEDED | 2026-04-19 | frozen history (numbers simulator-authored or omitted) |
| `FORM-AMBER-B` | PRJ-AMBER | Amberline 05 `#C77F2A` | ACTIVE | 2026-04-22 | as table above, amendment dated 2026-06-11 |
| `FORM-AMBER-C` (only if Draft needs a post-B line) | PRJ-AMBER | any of the listed swatches | not present at opening | — | — |

**Swatch codes** (reference attributes only): `Amberline 04` #C9822E (SUPERSEDED 2026-04-19), `Amberline 05` #C77F2A, `Mistgrey 12` #9AA6A0, `Olive Drift 03` #7E8C4A. Trial codes `TRL-2603-A`, `TRL-2604-B`, `TRL-2606-C`, `TRL-2607-D` and failure categories `ORANGE_PEEL`, `CRACKING`, `BLUSH`, `SETTLING`, `HAZE` are **owned by NotebookLessons**; this register only ever echoes a trial code as optional amendment provenance and must not define category semantics, lesson states or trial results.

Time zone `America/Indiana/Indianapolis` and currency USD are ambient fixtures; no money is transacted here.

## 7. Response Examples

**Limitation.** No public API for this exact business object was verified, so there is **no verified response envelope for the register itself** — local readback/history/error JSON is Draft's to design within §3–§5. What is verified is the *source analogue's* shape, given here so the adaptation's field vocabulary (string values, integer versions, epoch-second modification times, paginated history) stays honest.

`GetParameter` (SSM, API version `2014-11-06`) — single key, value as string, integer `Version`, epoch-seconds `LastModifiedDate`; errors include `ParameterNotFound`, `ParameterVersionNotFound`, `InvalidKeyId`, `InternalServerError`:

```json
{"Parameter": {"ARN": "arn:aws:ssm:us-east-2:111122223333:parameter/example",
 "DataType": "text", "LastModifiedDate": 1.539950869E9, "Name": "example",
 "Selector": ":3", "Type": "String", "Value": "18.5", "Version": 3}}
```

`PutParameter` with `Overwrite: true` — response is only the new version (and tier); the write creates a version rather than mutating history:

```json
{"Version": 4, "Tier": "Standard"}
```

`GetParameterHistory` — paginated per-key versions; note omitted-or-null optional fields (`AllowedPattern`, `Description`, `KeyId`, `Labels`, `Policies`, `SourceResult` equivalent) which the adaptation should mirror by omitting rather than emitting empty strings:

```json
{"NextToken": "opaque",
 "Parameters": [{"LastModifiedDate": 1.539950869E9, "LastModifiedUser": "arn:aws:iam::111122223333:user/chemist",
   "Name": "example", "Type": "String", "Value": "18.5", "Version": 3, "Tier": "Standard",
   "Labels": ["current"]}]}
```

Adaptation notes to state in the build: SSM responses carry no `state`, no `effective_date`, no cross-key amendment grouping, no snapshot fingerprint, and no multi-key atomic write — those are simulator properties (business-grounded, unverified against any vendor). Downstream pinning uses `formulation_code` + `set_version` + `effective_date` + the five canonical value strings + fingerprint; NotebookDigest's own revision identity (`revision_number`, `content_sha256`) is pinned by NotebookReview, not by this member.