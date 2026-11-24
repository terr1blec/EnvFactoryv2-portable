## 1. Direction

**Wyoming511** — the Wyoming Department of Transportation traveler-information supervisor's desk for **WY-22-PASS (Tamarack Pass)**, 2025-26 winter season. It fills the one gap no other TamarackPass member can fill: the public-facing layer that *states* the pass's planned closure window and current closure/restriction/reopening to drivers, while owning no road, terrain, mission, forecast or incident record.

## 2. Overview

The signed-in operator is a WYDOT traveler-information supervisor. Two connected workflows cover the whole desk:

1. **Planned-closure publication from an advance road notice.** The resort (producer) exports a versioned road notice; Wyoming511 imports it verbatim and publishes a *planned* advisory for the requested window across its own publication channels (511, variable-message signs, highway-advisory radio). A later notice version with status `CANCELLED` retracts the advance advisory.
2. **Actual-state publication from a road-status wire.** The road district (producer) exports a versioned road status; Wyoming511 imports it verbatim and publishes the *actual* closure, restriction or reopening. Only a received road status may do this.

Around those two, the desk must support correction and retirement of **its own** advisories (never silent edits, never amendment of a peer wire), readback of every received wire version, and refusal whenever caller assertion outruns the received evidence.

**Scope boundary (stated once):** Wyoming511 never sets road state, closure gates, chain-law level, signing evidence, terrain state, missions or forecasts. The chain-law restriction level (`CHAIN_LAW_L1|CHAIN_LAW_L2`), closure gates and signing evidence stay local to TamarackPassRoads and never appear on the wire, so Wyoming511 publishes `RESTRICTED` **without naming a level** and must not infer one. Peer records are peer-owned; Wyoming511 changes none of them and holds them only as received copies.

**Source basis and limitation:** the wire keys, units, enums, null meanings, version order and identity policy used below are the *supplied ecosystem contracts*, and are authoritative here. Public WYDOT/Wyoming 511 data-interface documentation (endpoint names, query parameters, response envelopes, feed versions) could **not** be retrieved in this session — the search and page-extraction tooling returned a hard daily-quota failure on every call. Therefore **no WYDOT endpoint, parameter or response envelope is asserted anywhere in this report**, and general familiarity with WYDOT traveler-information practice is *not* used to alter or extend the declared wire. Wyoming511 is a simulator-local desk on a declared wire contract, not a reproduction of a verified WYDOT API.

## 3. Entities

### 3.1 ReceivedRoadNotice — peer-owned by TamarackMountain (resort), imported
Purpose: the resort's advance request that the pass be closed for avalanche control; the only source of a *planned* window.
Identity: `notice_id` + `notice_version`; `version 1` initial; later versions increment by 1 and name the immediately prior version in `supersedes_version`; highest version is current regardless of arrival order.
Fields (fixed, supplied contract): `notice_id` (string), `notice_version` (int), `supersedes_version` (int, **null = first version**), `mission_id` (string), `mission_version` (int), `road_segment_id` (string, `WY-22-PASS`), `reason` (string, e.g. `AVALANCHE_CONTROL`; no verified closed catalog — carry verbatim), `closure_start` (ISO 8601 UTC), `closure_end` (ISO 8601 UTC), `status` (`REQUESTED|CANCELLED`).
Semantics: `closure_start`/`closure_end` are a **requested window** — never the observed closure, never a promised reopening. `REASON`/mission keys are references the desk may display but does not act on.
Held at opening: `RN-2026-0018` v1, already processed, values exactly as supplied (see §7).

### 3.2 ReceivedRoadStatus — peer-owned by TamarackPassRoads (road district), imported
Purpose: the authoritative peer-owned road state and its effective instant; the only source of an *actual* closure, restriction or reopening.
Identity: `road_status_id` + `road_status_version`, same supersession policy.
Fields (fixed, supplied contract): `road_status_id`, `road_status_version` (int), `supersedes_version` (int, null = first), `road_segment_id` (`WY-22-PASS`), `notice_id`, `notice_version` (the notice version the district acted on), `road_state` (`OPEN|CLOSED|RESTRICTED`), `effective_at` (ISO 8601 UTC; the instant the peer-owned state took effect), `reopened_at` (ISO 8601 UTC, **null = not reopened**), `status`.
Status vocabulary: `ACTIVE` is the only value the supplied examples show; the brief separately establishes that a `CANCELLED` road status is terminal and retracts the published closure or restriction. Any other producer status is **unknown** — do not invent one; accept and preserve it without acting on it.
Held at opening: **none.** No road status exists at any member at the opening instant, so Wyoming511 holds no actual-closure advisory.

### 3.3 Advisory — local, owned by Wyoming511
Purpose: the traveler-facing statement, per publication channel, of what a received wire supports.
Consequential attributes (names/layout left to Draft): a local advisory identity and its own revision/correction lineage; the publication channel; the advisory kind (planned-window vs. actual closure / restriction / reopening); the road segment `WY-22-PASS`; the **source citation** — either `notice_id`+`notice_version` or `road_status_id`+`road_status_version` — and the instant it was derived; the displayed message content; the applicable time window (planned window for a notice-derived advisory; `effective_at` for a state-derived advisory); publication state (unsent draft / published / retired) with `retired_at` and a retirement reason.
Constraints: it carries **no** peer field beyond what the cited wire states; it must never carry a chain-law level, gate state, signing evidence, terrain state, mission outcome or forecast content; and its existence never feeds back into any peer wire (Wyoming511 produces no outbound wire in the contract at all). A retired advisory is kept, not deleted.

### 3.4 Received-wire copies are read-only
Imported notices and road statuses are retained verbatim, one record per `(business_id, version)`. Wyoming511 never edits, re-versions, or deletes them, and never derives its advisory by mutating them.

## 4. Tools

The supplied contract fixes exactly two inbound handoffs and no outbound wire: `import_road_notice` (from TamarackMountain's `export_road_notice`) and `import_road_status` (from TamarackPassRoads' `export_road_status`). Local tool names, signatures, arguments and envelopes are Draft's choice; the workflow capabilities and constraints are these.

**Import capability (both wire families).** Accepts the declared payload, preserves every value and the exact `(id, version)` identity, makes the highest version current regardless of arrival order, and returns a readback. An **exact duplicate import** (same business ID, same version, same values) returns a native error and writes nothing — no silent overwrite, no acknowledgement. A *different* payload claiming an already-held `(id, version)` is not a correction path and must not replace the stored wire. `supersedes_version` naming a version not yet held, or the arrival of an older version after a newer one, is legal and must not roll back currentness. A road status citing a `notice_id`/`notice_version` Wyoming511 never received is legal: the road status stays authoritative for state, and no refusal or match requirement may be imposed on the peer's citation.

**Publish advance advisory.** Preconditions: a current received notice version with status `REQUESTED` for `WY-22-PASS`. Effect: one planned advisory per channel, stating the requested window (`closure_start`–`closure_end`) as a plan. Refusals: publishing any *actual* closure, restriction or reopening from a notice; publishing a reopening at `closure_end`; presenting `closure_end` as a promised opening time.

**Publish actual-state advisory.** Preconditions: a current received road status for `WY-22-PASS`. Effect: publish `CLOSED`, `RESTRICTED` (no level named) or `OPEN` (reopening) with `effective_at` as the instant the peer state took effect, citing the exact `road_status_id`+`road_status_version`. Refusals: publishing any state without a received road status; publishing `OPEN` when `reopened_at` is null; naming a chain-law level or any sign/gate evidence; publishing a state on a terminal `CANCELLED` road status.

**Correct an advisory.** Retire the mistaken advisory (with reason and `retired_at`, retained) and publish a replacement derived from the then-current wire version. Covers a misidentified or stale source version, a wrong channel, and a wrong window; the peer wire history is untouched. An unsent advisory draft is discardable with no publication effect.

**Retire an advisory.** Local, evidence-based retirement for: a notice version superseded by `CANCELLED`; a road status superseded by a higher version; a peer status of `CANCELLED` retracting the closure/restriction; or an operator-detected mistake.

**Readback/list capability.** Retain and return every received notice version and road status version and every advisory (including retired ones), addressable by business ID plus version, so a peer wire value is recoverable exactly as received. Wire timestamps may be normalized in offset spelling only, preserving the instant.

## 5. State & Rules

**Currentness.** For each versioned wire family, business ID + version identifies the revision; version 1 is initial; later versions increment by 1 and name the immediately prior version in `supersedes_version`; the highest version held is current regardless of arrival order; cancellation is a new version with status `CANCELLED`. Applies identically to notices and road statuses. Wyoming511's published state must always be derived from the *current* version at the moment of publication, and re-evaluated when a higher version arrives.

**Planned vs. actual is a hard separation.** A notice supports *only* a planned advisory: `closure_start`/`closure_end` are a requested window, never the observed closure and never a promised reopening. Only a received road status may publish an actual closure, restriction or reopening, and `effective_at` is the instant the peer-owned state took effect — not a time Wyoming511 chooses, and not the notice boundary.

**Disagreement rule.** When a current road status and the current notice disagree, the **current road status governs the published road state**, and the notice governs only the planned window. Consequence: reaching `closure_start` does not authorize an actual-closure advisory; no clock rule, "future-event tolerance" or skew assumption may be used to publish the example window early or to convert a planned window into an observed closure. Both facts may coexist (e.g. a planned window with the actual state still `OPEN`), and the desk states each on its own evidence.

**Reopening.** `road_state` `OPEN` requires `reopened_at` set; `reopened_at` null means not reopened. A reopening advisory is publication of a received `OPEN` state, never an inference from `closure_end` elapsing or from a higher-versioned `CLOSED` being quiet.

**Restriction without level.** `RESTRICTED` is published as a restriction with no level. `CHAIN_LAW_L1|CHAIN_LAW_L2`, closure gates and signing evidence are local to TamarackPassRoads and never appear on the wire; Wyoming511 must not derive or guess a level from any source, including its own prior advisory text.

**Terminal retraction.** A notice version with status `CANCELLED` retracts the advance advisory (retire, do not delete). A road status with status `CANCELLED` is terminal and retracts the published closure or restriction. After terminal cancellation, no further publishing from that version chain's earlier versions.

**Authority chain and immutability.** Control ownership passes to TetonHeli on the physical control flight; the resort remains the author of notices and mission corrections; the road district owns road state; the patrol signs incident records. Wyoming511 holds none of those authorities. It may state only what the received wires support, and it never amends a peer wire — corrections to its own advisories are local retirements plus replacements, leaving the resort's and district's version histories unchanged. It also must not assume a received road status is the same record as a road status another member received (the supplied illustrative examples carry different `road_status_id` values, e.g. `RS-2026-0115-01` for this recipient); identity is per received wire, never inferred across members.

**Correction coverage (all supported).** Mistaken identity or reference: an advisory published from the wrong notice version, from a version later superseded, from a `CANCELLED` notice, or citing a road status that a higher version has replaced. Mistaken time: a window keyed to `closure_end` instead of `effective_at`, or an `OPEN` advisory attempted with `reopened_at` null. Mistaken channel: the same content on the wrong channel. Unsent drafts: absent from publication, discardable. Immutable source evidence is retired/replaced on the advisory side; a known-wrong original advisory is never left standing as if current, and never "forced" into publication.

**Temporal conventions.** Wire timestamps are ISO 8601 UTC; calendar dates, local display windows and deadlines use `America/Denver` (MST, UTC-7 in January). Opening instant `2026-01-15T13:00:00Z` = 06:00 local; the opening notice window `2026-01-15T13:45Z`–`14:30Z` = 06:45–07:30 MST. Every member's clock is that exact instant — no skew, no early processing of the future window.

**Opening-state rules.** The opening notice copy `RN-2026-0018` v1 is *already processed* and its advance advisory *already published*; re-importing the identical payload is an exact duplicate and must fail with a native error without writing. The TamarackPassRoads-side copy of the same notice remains unprocessed there — that is a fact about another member, not something Wyoming511 can observe or must reconcile. **No road status exists at opening**, so no actual-closure advisory exists and none may be published until a road status is imported; the presence of a road-status shape in the contract examples does not establish that event. Later records (mission report `CM-2026-0042`, road status `RS-*`, incident `INC-2026-0007`) are reachable only through normal peer flow at the proper time.

## 6. Reference Data

Small and static; the desk needs very little, because it displays received strings rather than classifying them.

| Record | Values used | Needed by |
|---|---|---|
| Road segment | `WY-22-PASS`, display name **Tamarack Pass** | Every advisory and both wire families (shared reference record; use the ID and name exactly) |
| Publication channels | 511 traveler information; variable-message sign; highway-advisory radio | Selecting where an advisory is stated; local to Wyoming511, no wire field |
| Advisory kinds | planned closure window; actual closure; restriction (no level); reopening | Deriving the statement from notice vs. road status |
| Notice status catalog | `REQUESTED`, `CANCELLED` | Whether an advance advisory stands or is retracted |
| Road-state catalog | `OPEN`, `CLOSED`, `RESTRICTED` | Which actual statement is supported; `RESTRICTED` published without a level |
| Road-status status | `ACTIVE` (from examples); `CANCELLED` (terminal retraction) | Currentness and retraction; other values unknown |

Deliberately **not** reference data here: forecast zone `BR-07`, control areas `NR-01`/`SB-02`, resort `TAM-01`, chain-law levels, gates, signing evidence, and mission/incident records — Wyoming511 holds no forecast, no terrain, no mission outcome and no incident, and the areas appear only inside verbatim received values (`mission_id`, `target`-style references) if displayed at all. No milepost range, condition code, level, or estimated-opening field may be invented: the wire carries none, so an advisory must not fabricate limits the peer did not state. The two illustrative `road_status_id` values are examples, not reference rows; future business IDs become records only when the corresponding wire is actually imported.

## 7. Response Examples

**Verified source shapes: none available.** No public WYDOT/Wyoming 511 specification could be retrieved in this session (tooling quota failure on search and extraction), so this report asserts no vendor response shape, parameter list, pagination or error envelope. Local advisory, list and error JSON — including pagination and native duplicate-import errors — is left to Draft.

The received-wire shapes below are the **supplied contract**, reproduced only to show what this member holds; they do not replace or extend the contract and add no field.

Held at opening, processed, exact values (advance advisory published for the 13:45–14:30Z window):

```json
{"notice_id":"RN-2026-0018","notice_version":1,"supersedes_version":null,"mission_id":"CM-2026-0042","mission_version":1,"road_segment_id":"WY-22-PASS","reason":"AVALANCHE_CONTROL","closure_start":"2026-01-15T13:45:00Z","closure_end":"2026-01-15T14:30:00Z","status":"REQUESTED"}
```

Not held at opening — no road status exists at any member; the contract's illustrative received shape (values illustrative, produced later through normal flow) is:

```json
{"road_status_id":"RS-2026-0115-01","road_status_version":1,"supersedes_version":null,"road_segment_id":"WY-22-PASS","notice_id":"RN-2026-0018","notice_version":1,"road_state":"CLOSED","effective_at":"2026-01-15T13:45:00Z","reopened_at":null,"status":"ACTIVE"}
```

Reading notes for these shapes: `supersedes_version` null means first version; `reopened_at` null means not reopened; `CLOSED` with `reopened_at` null supports a closure advisory only, and the corresponding reopening requires a later version carrying `road_state` `OPEN` with `reopened_at` set.

## 8. Unresolved / for Draft

- **Naming and envelopes** for advisory records, imports, readbacks and errors: local choices; no vendor model to copy.
- **Whether an actual-closure advisory retires the contemporaneous planned advisory** for the same window: not stated by the brief. Safe reading — the planned window remains a distinct, valid fact until `closure_end`, a superseding notice version, or a `CANCELLED` notice, while the actual state is stated from the road status. Draft should pick one display behavior without inventing a rule about peer state.
- **Channel-level duplication behavior** (one advisory per channel vs. one advisory with a channel set): local design.
- **Advisory message text**: must be composed only from received values plus the fixed reference names; no level, gate, milepost or estimated-opening content may be introduced.
- **Public WYDOT feed fidelity** remains unknown for this session; if later verified, it may inform message wording only, never the declared wire or the ownership rules.