# PuzzleBranchBench — evidence handoff

## 1. Direction

`PuzzleBranchBench` is the read-only branch-preview station of the `PuzzleArena` table: the Bench Analyst loads the Copper Kite snapshot published by `PuzzleTurnEngine` (ruleset Kite-2, revision 7) and dry-runs two or more analyst-supplied candidate action sequences through the *same* transition rules, returning per-step legality, energy use and goal-check results, without mutating anything. It fills the gap between "the host has a snapshot and guesses" and "the host commits one move at a time": a deterministic what-if evaluator whose output the host can mechanically translate into engine commits.

## 2. Overview

Operator: the **Bench Analyst**, a staff console, signed in as staff. The client (Mira Sol / Cobalt Finch) and the board are records, not callers. The Analyst (a) registers the snapshot that the Arena Host published at revision 7, (b) submits ≥2 labelled candidate sequences against that single basis and receives each candidate's simulated step trace, energy use and the pass/fail of `TOKEN_PLACEMENT`, `SWITCH_PATTERN` and `ENERGY_BUDGET`, and (c) compares two divergent previews for the same basis without ranking them. The Host then commits the chosen list move-by-move in `PuzzleTurnEngine`; `PuzzleReplayJudge` verifies independently.

**Source status.** No public API specification exists for a "dry-run/branch-preview of candidate action sequences under a bounded-episode puzzle" service, and none of the workflow sources offers such an endpoint. The behavioural grounding is the stateful-play contract of **TextWorld** (Microsoft Research, `textworld` / `textworld.gym`: an episode's state is owned by the environment, advanced only by `env.step(command)`, and the resulting `GameState`/`infos` exposes `won`, `lost`, `moves`, `score`, `max_score` — the caller never supplies or edits state) and **MiniGrid/Minigrid `DoorKeyEnv`** (Farama docs, `minigrid` ≥ 2.x, Gymnasium API: fixed `Actions` enum including `toggle`, coupled preconditions — the key must be carried before the locked door opens, then the goal must be reached — a bounded `max_steps` budget, `step()` returning observation/reward/terminated/truncated/info, deterministic given seed, and a shaped terminal reward `1 - 0.9·(step_count/max_steps)`). Those confirm *semantics* (single-writer state, per-step cost, coupled gates, terminal truncation), not a preview wire contract. Everything about this member's request/response shape is therefore a **simulator-local adaptation** and is marked as such below; the fixed business vocabulary comes from the `PuzzleArena` shared facts.

**Scope.** One basis per case revision; 2–4 candidates per preview; preview only. Excluded: committing, move selection, solution enumeration, ranking, scoring beyond energy used + check results, and any read of the engine's live board beyond the published snapshot the operator supplies.

## 3. Entities

All fields below are JSON-representable (strings, ints, booleans, lists, objects, null) so every record round-trips through JSON; no floats, no opaque binary digests — fingerprints are hex strings over canonical (sorted-key) JSON.

**BenchBasis** (bench-local copy of the engine's published snapshot; immutable once registered)
- `basis_id` (bench-local identifier; local IDs are never emitted upstream).
- Case identity as shared facts: client `Mira Sol`, team `Cobalt Finch`, board `Copper Kite`, ruleset `Kite-2`, `revision` int (7 at open), session window `2026-07-20T14:00:00+00:00`–`2026-07-20T14:30:00+00:00`.
- Board state (as published): `board_size` 4; quadrant cell membership; `tokens`: Sun → `A1`, Moon → `D4`; `sockets`: Sun → `B2`, Moon → `C3`; `switches`: `S1` ON, `S2` OFF, `S3` ON (states are exactly `ON`/`OFF`); `energy`: used int `0`, limit int `6`, unit `action_point`.
- Ruleset echo (Kite-2 static constants, see Reference Data): 90° rotation, gate map (S1 → NW/SW, S2 → NE/SE), direction switch S3 (ON → `CW`, OFF → `CCW`), goal spec with the three named checks, action kinds `TOGGLE_SWITCH`/`ROTATE_QUADRANT`.
- `fingerprint` (canonical digest of the whole payload), `registered_at` (bench-local audit time), `status` (`ACTIVE` | `RETRACTED`), `retraction_reason` (nullable), `retracted_at` (nullable).

**CandidateSequence** — operator-supplied, never engine-supplied: `label` (operator's handle, e.g. `A`/`B`; unique within a preview call), ordered `steps[]`, each step being exactly one of `{kind: "TOGGLE_SWITCH", switch: "S1"|"S2"|"S3"}` or `{kind: "ROTATE_QUADRANT", quadrant: "NW"|"NE"|"SW"|"SE"}`. A rotation step carries **no** direction: direction is derived from S3 at the instant of rotation (shared fact), so a `direction` field is not part of the candidate grammar. Steps carry no expected revision and no state assertions — the basis supplies state, the bench supplies transitions.

**PreviewRecord** — one per (basis, candidate) evaluated; read-only afterwards: `preview_id`, `basis_id`, basis `revision`, `label`, submitted `steps[]`, `step_attempts[]`, `energy_used` int, `remaining_energy` int, `simulated_revision` int (= basis revision + number of applied steps), `final_state` (tokens + sockets + switches as the bench computed them), `checks[]` (one entry per goal check: name, PASS/FAIL, and the observed values it was decided on), `failed_checks[]`, `outcome`, `refusal` (nullable object), `trace_fingerprint`, `basis_retracted` flag on read, `created_at`.

**StepAttempt** (nested, per submitted step): `index` (1-based), submitted action, `status` (`APPLIED` | `REFUSED` | `NOT_ATTEMPTED`), `energy_before`/`energy_after` ints, `revision_before`/`revision_after` ints (simulated), `direction_applied` (`CW`/`CCW`/null, rotations only), `moves[]` (`{token, from, to}`; empty list when the quadrant holds no token), `content_changed` boolean, `refusal_code` (null unless refused: `ENERGY_EXHAUSTED`, `QUADRANT_DISABLED`), `refusal_detail` (the switch/quadrant condition that blocked it). `revision_before` on step *n* is exactly the expected revision the Host must supply to the engine for that move — that is the handoff built into the trace.

**ComparisonView** — derived on read (not persisted): candidate labels in caller order, per-candidate outcome/energy/failed checks, first-divergence step index per ordered pair, `identical` flag per pair (trace-fingerprint equality), and canonical sorted set summaries (e.g. the set of labels that solved). It contains no ordering by quality.

## 4. Tools

Six public operator tools; local names are Draft's to settle. Names below are descriptive.

1. **Register the published snapshot (basis).** Input: the snapshot exactly as published by `PuzzleTurnEngine` (case identity, revision, tokens, sockets, switches, energy, ruleset echo) — the operator maps public field names onto bench fields. Effects: validate, compute `fingerprint`, store `ACTIVE` basis. Preconditions/refusals: reject (no record created) a payload that (a) names an unknown board or ruleset, (b) contradicts Kite-2 static constants (board size ≠ 4, wrong gate map, wrong direction map, wrong sockets `B2`/`C3`, wrong goal spec, energy limit ≠ 6), (c) is internally inconsistent (duplicate or out-of-board cells, two tokens on one cell, switch value outside `ON`/`OFF`, `energy_used > 6` or negative, non-integer revision), (d) is not JSON-round-trippable, or (e) is missing a field needed to reproduce transitions. Re-registering an **identical** payload for the same board+ruleset+revision is idempotent and returns the existing `basis_id`; a **differing** payload for the same board+ruleset+revision is refused as a basis conflict while an `ACTIVE` basis exists for that revision (see the correction path in §5). Mutable fields (revision, token cells, switch states, energy used) are accepted as published — the bench does not recompute them from the engine.
2. **Retract a basis.** Input: `basis_id`, reason text. Effect: status → `RETRACTED`, timestamp, reason recorded; the payload is retained unchanged (evidence is retired, not rewritten). Retracted bases refuse new previews; their existing `PreviewRecord`s stay readable and are flagged `basis_retracted: true`. This is the only way to free a revision number for a corrected re-registration.
3. **Preview candidate sequences.** Input: `basis_id` (must reference an `ACTIVE` basis) plus 2–4 `{label, steps[]}` candidates. Each candidate is evaluated **independently from the basis' start state** (never chained from another candidate), by the pure transition function in §5 on a private copy. Effects: creates one `PreviewRecord` per candidate; **no** mutation of the basis, no cross-member write, no commit, no ranking. Refusals at call level (nothing stored): fewer than 2 candidates; duplicate labels; unknown basis or `RETRACTED` basis; unknown action kind / unknown switch or quadrant label / rotation step carrying a direction / a step carrying state, score, revision or final-state assertions; a candidate whose step list is empty or exceeds the remaining energy plus slack (see §5 for how an over-long list is handled — it is *not* a call-level error, it becomes a `REFUSED` trace). Returns, per candidate: outcome, `energy_used`, `remaining_energy`, `simulated_revision`, final tokens/switches, per-check results with `failed_checks`, the full `step_attempts[]` trace (including derived `direction_applied`), `trace_fingerprint`, and `preview_id`.
4. **Read a basis.** Input: `basis_id`. Returns the registered payload, `fingerprint`, `status`, `registered_at` — the operator's proof that the revision-7 basis is still byte-identical after previews ("nothing was mutated by the dry run").
5. **Read a preview.** Input: `preview_id`. Returns the full `PreviewRecord` including every `StepAttempt`; the audit use is to compare a preview's per-step `revision_before` with what the engine actually reported at commit time.
6. **Compare previews.** Input: 2–4 `preview_id`s that must share one `basis_id` (mixed bases are refused as a basis mismatch, because previews on different revisions are not comparable). Effect: pure read producing a `ComparisonView` — no `PreviewRecord` written, no new evaluation, no ranking. Its job is to make the divergent 6th step (`TOGGLE_SWITCH S1` vs `TOGGLE_SWITCH S3`) legible: common prefix length, first-divergence index, and the differing check outcomes.

## 5. State & Rules

**Rule table (Kite-2, as executed by both the bench's copy and the engine — one transition function, no bench-specific variants).**

| # | Rule | Content |
|---|---|---|
| R1 | Per-action evaluation order | (1) action shape/vocabulary is validated for the whole call up front; per step: (2) energy availability → (3) quadrant gate (rotations only) → (4) direction derivation from S3 **now** → (5) apply 90° mapping → (6) `energy_used += 1` → (7) simulated revision `+= 1`. Total order, no step may reorder these. |
| R2 | Cost | Every applied action — switch toggle or quadrant rotation — costs exactly 1 `action_point`. No free, bulk or partial-cost actions; rotations are always 90°; no action is reversible at zero cost. |
| R3 | Gate | `ROTATE_QUADRANT NW`, `ROTATE_QUADRANT SW` require `S1 = ON`; `ROTATE_QUADRANT NE`, `ROTATE_QUADRANT SE` require `S2 = ON`. `TOGGLE_SWITCH S1/S2/S3` is never gated. |
| R4 | Direction | Rotation direction is read from `S3` at the moment of rotation: `S3 = ON` → `CW`, `S3 = OFF` → `CCW`. A caller cannot assert direction. |
| R5 | Mapping | A rotation moves only the tokens standing inside that quadrant, along the quadrant's own cyclic cell order (Reference Data). Sockets are fixed board cells and never move. |
| R6 | Refusal precedence | If two conditions block one step, exactly one primary code is reported, precedence `ENERGY_EXHAUSTED` > `QUADRANT_DISABLED` (budget exhaustion freezes the board, so the gate is not consulted). |
| R7 | Refusal is free | A refused step spends no energy and mutates nothing: `energy_after == energy_before` and `revision_after == revision_before`. An illegal action neither spends a turn nor advances the simulated revision. |
| R8 | Legal no-op | Rotating a quadrant that holds no token (SW at open; NE and SW after any play that does not involve them) is **APPLIED**; it costs 1 energy, advances the revision, returns `moves: []` and `content_changed: false`. Rationale: real quadrant tiles physically rotate; every accepted action in a bounded episode consumes a turn (MiniGrid/TextWorld step semantics). *Simulator choice* — the alternative (refusing token-free rotations) is rejected because it would make an entire legal action class vanish and would hand the host free information about which quadrants matter. |
| R9 | Terminal | A candidate's trace halts at its first `REFUSED` step; all remaining steps are recorded `NOT_ATTEMPTED` with unchanged energy/revision. Energy at the limit is terminal for the sequence: every subsequent action would refuse on R6/R7. A candidate that consumes exactly 6/6 and has no more steps is complete, not truncated. |
| R10 | Goal checks | Evaluated once, on the state reached after the last applied step, in the fixed order `TOKEN_PLACEMENT` (Sun on `B2` **and** Moon on `C3`), `SWITCH_PATTERN` (`S1 ≠ S2` **and** `S3 = ON`), `ENERGY_BUDGET` (`energy_used ≤ 6`). Each check reports PASS/FAIL with the observed values it decided on. |
| R11 | Outcome precedence | `REFUSED` (any refused step) > `SOLVED` (all three checks PASS) > `UNSOLVED` (checks evaluated, at least one FAIL). A `REFUSED` record still carries its check results for the reached state, clearly labelled as evaluated before/at the refusal. A budget refusal is reported as `REFUSED` with `refusal_code = ENERGY_EXHAUSTED` so the operator can tell "plan too long" from "plan illegal". |
| R12 | No scoring, no ranking | The bench reports `energy_used` and per-check PASS/FAIL only; no normalised score, no ordering by quality, no solver, no suggestion. A caller-supplied score, final state or verdict is not accepted as input anywhere. |
| R13 | Determinism & reproducibility | Preview is a pure function of (basis payload, candidate step list). Two calls with the same basis and same steps must return the same `trace_fingerprint` and the same outcome; timestamps and local IDs are excluded from the fingerprint. The basis payload plus the step list is by construction sufficient to reproduce every transition from the initial state — that is the stated purpose of storing the ruleset echo with the state. |
| R14 | Comparison tie-breaks | Comparison orders candidates by the caller's label order for display; any set-valued summary is sorted canonically (label ascending); first-divergence is reported per caller-ordered pair; equal fingerprints are reported `identical: true`. If several candidates solve, they are listed as a set with no preference — the choice is the Host's, not the bench's. |
| R15 | Basis immutability & version identity | A registered basis is never rewritten. Same board + ruleset + revision with a differing payload while `ACTIVE` is a conflict; correction path = `RetractBasis` (reason recorded, payload kept) then re-register the corrected payload at the same revision. A later engine snapshot (e.g. revision 13) is registered as a **new** basis with its own `basis_id`; previews keep pointing at the revision they were run on, so a preview can never be silently reinterpreted under a newer board. |
| R16 | Identity & no cross-member trust | The bench matches the case on the shared facts (client `Mira Sol`, board `Copper Kite`, ruleset `Kite-2`, revision) and nothing else; bench IDs are local. The bench never reads the engine's live board, never claims a commit happened, and never treats a preview as a reservation — a preview stays valid as a what-if for its own basis even after the live board has moved on. |

**Worked derivation of the two required candidates** (the arithmetic the bench must reproduce; verified against the corpus in §Reference Data — no source conflict found).

Start (rev 7): Sun `A1`, Moon `D4`; `S1` ON, `S2` OFF, `S3` ON; energy 0/6.

| # | Step | Gate (R3) | Dir (R4) | Effect (R5) | energy | sim. rev |
|---|---|---|---|---|---|---|
| 1 | ROTATE NW | S1 ON ✔ | CW | Sun A1→B1 | 1 | 8 |
| 2 | ROTATE NW | S1 ON ✔ | CW | Sun B1→B2 | 2 | 9 |
| 3 | TOGGLE S2 | — | — | S2 OFF→ON | 3 | 10 |
| 4 | ROTATE SE | S2 ON ✔ | CW | Moon D4→C4 | 4 | 11 |
| 5 | ROTATE SE | S2 ON ✔ | CW | Moon C4→C3 | 5 | 12 |
| 6a | TOGGLE S1 | — | — | S1 ON→OFF | 6 | 13 |
| 6b | TOGGLE S3 | — | — | S3 ON→OFF | 6 | 13 |

- **Candidate B** (`…, TOGGLE_SWITCH S1`): final Sun `B2`, Moon `C3`, S1 OFF, S2 ON, S3 ON, energy 6/6 → `TOKEN_PLACEMENT` PASS, `SWITCH_PATTERN` PASS (opposite pair, S3 ON), `ENERGY_BUDGET` PASS → **SOLVED**. The bench output for this candidate is exactly what the Host then commits (6 moves, revisions 7→8→9→10→11→12→13).
- **Candidate A** (`…, TOGGLE_SWITCH S3`): identical placement, but S1 ON, S2 ON, S3 OFF → `TOKEN_PLACEMENT` PASS, `SWITCH_PATTERN` **FAIL** (pair not opposite; S3 not ON), `ENERGY_BUDGET` PASS → **UNSOLVED**, and terminal: 0 energy remain while repairing the switch pattern needs two toggles (> 0), so no continuation exists. This is the "tempting legal sequence that fails": every step is legal and the two token goals are met.
- **Coupling the bench must expose:** toggling `S1` OFF before step 1 or 2 would make `ROTATE NW` refuse `QUADRANT_DISABLED` (S1 gates NW/SW *and* appears in the goal); `S2` must be ON before either SE rotation; a rotation placed after a `TOGGLE_SWITCH S3` would flip to CCW and reverse the mapping. Refusal cases to grade: `ROTATE_QUADRANT NE` at rev 7 → `QUADRANT_Disabled` (S2 OFF, 0 energy spent, revision unchanged, trace halts); `ROTATE_QUADRANT SW` at rev 7 → APPLIED, `moves: []`, energy 1 (R8); any action at 6/6 → `ENERGY_EXHAUSTED`.

**Temporal rules.** Default `current_time` for every bench record is `2026-07-20T14:00:00+00:00` (shared `initial_time`); `registered_at`/`created_at`/`retracted_at` are bench-local audit metadata and are not part of any shared wire value, and are excluded from fingerprints. The 14:00–14:30 UTC session window is descriptive context from the shared facts: neither the brief nor any source authorises the bench to refuse a preview because of wall-clock time, so no cutoff, no skew and no future-tolerance is invented. Previews on a revision-7 basis remain legitimate after the engine has reached revision 13; they are labelled with their own basis.

**Marked unknowns / delegated to Draft.** Exact outcome and refusal-code spellings, the primary error envelope, page/list shape, the 2–4 candidate cap, whether comparison is its own tool or a preview parameter, and whether retraction folds into registration. Nothing in public documentation settles these.

## 6. Reference Data

Static Kite-2 lookup data the bench needs to evaluate and to validate a basis (the bench ships these; it never learns them from the engine):

**Quadrant cell membership and CW cyclic order** (each rotation is 90°; the table is the derived, internally consistent mapping required by R5; CCW is the reverse cycle).

| Quadrant | Cells | CW cycle |
|---|---|---|
| NW | A1, B1, A2, B2 | A1 → B1 → B2 → A2 → A1 |
| NE | C1, D1, C2, D2 | C1 → D1 → D2 → C2 → C1 |
| SW | A3, B3, A4, B4 | A3 → B3 → B4 → A4 → A3 |
| SE | C3, D3, C4, D4 | C3 → D3 → D4 → C4 → C3 |

**Switch catalogue**

| Switch | Role | Values |
|---|---|---|
| S1 | enables rotation of NW, SW | ON / OFF |
| S2 | enables rotation of NE, SE | ON / OFF |
| S3 | direction at the moment of rotation | ON = CW, OFF = CCW |

**Goal-check catalogue** — `TOKEN_PLACEMENT` (Sun `B2` ∧ Moon `C3`), `SWITCH_PATTERN` (`S1 ≠ S2` ∧ `S3 = ON`), `ENERGY_BUDGET` (`energy_used ≤ 6`); action kinds `TOGGLE_SWITCH`, `ROTATE_QUADRANT`; direction values `CW`, `CCW`.

**Prerequisite / peer-owned data.** The board state itself (revision, token cells, switch states, energy used) is *mutable peer-owned* evidence produced by `PuzzleTurnEngine`; it reaches the bench only as the operator-registered published snapshot, and a later revision arrives as a new registration (R15), never as an in-place edit. The static tables above are *lookup codes* the bench owns and uses to reject a malformed basis. The two candidate sequences (`A`, `B` above) are operator input for the session, not reference data; the bench stores them only inside `PreviewRecord`s.

## 7. Response Examples

No verified source response shape exists for this member: there is no public vendor API for branch previews, and TextWorld/MiniGrid are single-agent step APIs whose return values (`GameState` with `won`/`lost`/`moves`/`score`; Gymnasium `obs, reward, terminated, truncated, info`) document the *semantics* of one advancing step, not a multi-candidate dry-run envelope. Consistent with that limitation, no JSON envelope is specified here; local record, list, pagination, fingerprint and error JSON is left to Draft. The consequential business content those shapes must carry is fixed above: basis identity and revision, the full published state plus ruleset echo needed to reproduce transitions, per-step `APPLIED`/`REFUSED`/`NOT_ATTEMPTED` status with `energy_before`/`energy_after`, `revision_before`/`revision_after` (the expected-revision handoff), derived `direction_applied`, `moves[]`, the three named checks with observed values, `OUTCOME` under the R11 precedence, and a reproducible `trace_fingerprint`. The shared wire examples supplied with the ecosystem brief are the reference for the upstream snapshot and downstream commit shapes and are not restated or replaced here.

*Source/brief conflicts: none found.* The Candidate A/B arithmetic, energy counts, revision 7→13 span and switch end-states all reconstruct exactly under the derived Kite-2 mapping in §5/§6.