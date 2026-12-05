## 1. Direction

**GoalBoard** — the signed-in runner's goal-and-summary desk for the Elmridge Running Club. It fills the gap between the raw dated training log (RunnerLog, already built) and the coach's session planning: it holds Priya's personal goal with its target-event reference, computes a dated progress summary from the runner's own entry revisions, issues a shareable numbered summary version, and supersedes that version when an entry is corrected/voided or the goal changes.

## 2. Overview

Operator: Priya, an Elmridge, Massachusetts club runner (single signed-in runner; the coach is a *recipient reference*, not a caller with permissions). Two connected workflows: (a) **goal → summary → share** — she sets/keeps the goal "finish the Elmridge Harvest 10K on 4 October 2026 under 55:00", builds a 1–19 July 2026 progress summary (weekly distance, session count, average pace, runner note), issues summary version 1 and shares that exact version with her coach under a share reference; (b) **correction → supersession → reissue** — a RunnerLog entry correction (e.g. 12 July long run 16 km → 10 km) or a void is recorded here as a new source revision, which supersedes the standing summary version; she issues and shares version 2, and version 1 stays readable but is no longer the coach's planning basis.

**Scope/exclusions once:** no session planning, no reminder publication, no roster/consent, no event authoring. The coach's session revision, the EventCalendar schedule and the ReminderDesk reminder live in their own members; GoalBoard only cites an event reference and a coach reference and hands out a summary version reference and a share reference.

**API limitation (explicit):** GoalBoard is a composite, simulator-local desk; there is no public vendor API for "running-club progress summary". No primary-source endpoint, OpenAPI document or SDK operation is reproduced here, and nothing below should be read as a vendor contract. What is sourced is only the *convention layer* used for the metrics: ISO 8601 date and Monday-based week notation (ISO 8601-1:2019), kilometres/minutes/min-per-km pace as fixed by the shared brief, the Borg CR-10 perceived-exertion scale (Borg 1982; Borg & Borg 2004), and the industry-standard derivation of average pace from total duration ÷ total distance, as used by the Strava API v3 `ActivitySummary` model (`distance` in metres, `moving_time`/`elapsed_time` in seconds, `average_speed` in m/s, `start_date_local` as local ISO 8601, `type` as a closed activity-type vocabulary). Strava is cited as a convention example only — not as GoalBoard's contract, and its unit choices (metres, seconds, m/s) are **not** adopted: the brief fixes kilometres, minutes and minutes per kilometre. Local record shapes, identifiers, status catalogs and error envelopes are left to Draft.

## 3. Entities

All local to GoalBoard; IDs, prefixes and layout are Draft's choice.

- **RunnerProfile** (local, one seeded record): `member_reference` (shared handoff key; RunnerLog/GoalBoard/CoachDesk/ReminderDesk all use it), display name, timezone `America/New_York`, and the `coach_reference` used as the share recipient. No eligibility, membership status or consent is held here — those are MemberRoster's.
- **GoalVersion** (versioned, one current goal per member): `goal_reference`, `goal_version` (int, 1-based), `goal_kind` (local closed catalog; representative `finish_under_time`), `target_event_reference` (**EventCalendar-owned key, recorded as supplied — GoalBoard does not create or validate the schedule**), `target_event_name`, `target_event_date` (local date), `target_finish_time` (duration, minutes or `HH:MM:SS`; must be > 0), optional plan attributes `planned_weekly_distance_km` (km, > 0) and `planned_sessions_per_week` (int ≥ 1) that give the "goal plan" the coach compares volume against, `effective_from` (local date), `goal_note`, `status` (current / superseded), `recorded_at` (local timestamp with offset), `superseded_at` + `superseded_reason_code`.
- **RecordedWorkoutEntry** (append-only mirror of RunnerLog entry revisions — the *upstream business fact*): `runner_log_entry_id` (**RunnerLog-owned key**), `source_entry_revision` (int, as emitted by RunnerLog), `member_reference`, `workout_date` (local date), `workout_type` (pass-through token from RunnerLog's vocabulary — **no local classification or mapping is invented**; representative values seen in the workflow: long run, interval session), `distance_km` (number, ≥ 0, km), `duration_minutes` (integer ≥ 1), `perceived_effort` (integer 1–10, Borg CR-10), `voided` (bool, mirrors RunnerLog void state at that revision), `visible_to_coach` (bool, default true — simulator choice, see §5), `recorded_at`, plus local transcription-correction metadata (see §5). The pair (`runner_log_entry_id`, `source_entry_revision`) is unique and identifies exactly which source revision a summary used. Nutrition entries and body measurements are **out of scope** for GoalBoard: the brief's summary is weekly distance, session count, average pace and a note; body mass in kg stays in RunnerLog.
- **ProgressSummaryDraft** (mutable, pre-issue): window (`window_start`, `window_end`, both local dates), `runner_note`, the computed preview metrics, `goal_reference`+`goal_version` it would cite, `updated_at`. Discardable.
- **ProgressSummaryVersion** (immutable once issued): `summary_reference` (the **shared handoff key** CoachDesk cites), `version_number` (int, 1-based per member), `goal_reference`, `goal_version`, `window_start`, `window_end`, `week_buckets` (list of `{week_start, week_end, is_partial_week, distance_km, session_count, plan_variance_km?}`; weeks are Monday–Sunday ISO weeks clipped to the window, so 1–19 July 2026 yields partial Wed 1–Sun 5, Mon 6–Sun 12, Mon 13–Sun 19), `total_distance_km` (number, 2 dp), `session_count` (int, non-voided entries), `distance_bearing_session_count` (int), `average_pace_min_per_km` (number 2 dp, **nullable** — null when total distance is 0; formula total duration ÷ total distance over distance-bearing entries only), `average_pace_display` (`"m:ss"` per km convenience string), `longest_run_km`, `sessions_by_workout_type` (object: pass-through type → count, so the coach can see "only one interval session"), `excluded_entry_count` (int; entries recorded but `visible_to_coach=false`), `pinned_entries` (list of `{runner_log_entry_id, source_entry_revision}` — makes the basis auditable and supersession detectable), `runner_note`, `status` (issued / superseded / withdrawn), `issued_at`, `superseded_at`, `superseded_reason_code`, `superseded_by_summary_reference` (nullable until reissue).
- **SummaryShare** (append-only): `share_reference` (**shared handoff key** the coach retrieves by), `summary_reference` + `version_number` shared, `shared_with_coach_reference`, `shared_at`, `share_note`, `status` (current / superseded / withdrawn), `withdrawn_at` + reason. A share points at exactly one immutable version; it never silently re-points to a newer version.
- **SummaryEvent** (append-only audit): event kind, subject reference, actor (always the signed-in runner), local timestamp, reason code/note. Not part of any handoff payload.

## 4. Tools

Workflow capabilities with established inputs/preconditions; local names, signatures, defaults and envelopes are Draft's. Roughly 16–18 public tools is the intended surface; Draft selects the final set.

**Discovery / reference**
- Reference-data read: local closed catalogs only — `goal_kind`, `summary_status`, `share_status`, supersession/withdrawal reason codes, plus declared units (km, minutes, min/km, kg for nothing held here), week-start rule (Monday) and timezone `America/New_York`. It must **not** present RunnerLog's workout-type list as GoalBoard's closed catalog (peer-owned, pass-through).
- Runner-profile read: returns `member_reference`, name, timezone, `coach_reference`.

**Goal lifecycle**
- Read current goal and list goal versions (with status and supersession reason).
- Set/replace goal: inputs `goal_kind`, `target_event_reference`, `target_event_name`, `target_event_date`, `target_finish_time`, optional plan attributes, `effective_from`, `goal_note`, and `expected_goal_version` for optimistic concurrency. Effect: creates goal version N+1, marks version N superseded, and **supersedes the standing progress-summary version** (reason `goal_changed`) so the coach cannot plan on a summary describing an old goal. Refuses a target event date earlier than the effective date, non-positive finish time, or a missing event reference. The event reference/date are recorded as asserted by the runner; GoalBoard cannot contradict EventCalendar and must not "verify" the schedule.

**Entry recording (the upstream fact)**
- Record a RunnerLog entry revision: inputs `runner_log_entry_id`, `source_entry_revision`, `workout_date`, `workout_type`, `distance_km`, `duration_minutes`, `perceived_effort`, `voided`, `visible_to_coach`. Effect: appends a new recorded revision for that entry and, if the entry (or a newly dated entry) falls inside the window pinned by the current summary version, supersedes that version (reason `entry_corrected` / `entry_voided` / `entry_added`). Re-recording the same (`entry_id`, `revision`) with identical values is idempotent; with different values it is refused and routed to the transcription-correction tool below.
- Correct a recorded transcription error: same entry id and same `source_entry_revision`, corrected values, `reason_code`, `reason_note`, `expected_record_revision`. Keeps the earlier transcription readable in local history and supersedes any summary pinned to it. It can never change the source entry id/revision — a genuine RunnerLog correction arrives as a new `source_entry_revision` through the record tool.
- List recorded entries by window (optionally including superseded revisions and voided entries).

**Summary build / issue**
- Preview summary for a window (no persistence): returns the week buckets and metrics so the runner can check the basis before issuing; reports how many entries were excluded by `visible_to_coach`.
- Save / update / discard a summary draft.
- Issue summary version: from the draft (or from window + note). Preconditions: a current goal version exists; the window contains ≥ 1 non-voided recorded entry; the window ends on or before the runner's current local date; window length within the local cap (proposed 92 days). Effect: computes metrics from the recorded revisions at that instant, pins the exact (`entry_id`, `revision`) set, assigns `summary_reference` and the next `version_number`, and marks the previously current version superseded with `superseded_by_summary_reference` pointing at the new one.
- Read one summary version by reference; list summary versions (window filter, status, superseded-by links).
- Withdraw an issued version (wrong window or wrong goal cited) — terminal-but-readable, distinct from supersession.

**Share**
- Share an issued version: inputs `summary_reference`, `shared_with_coach_reference`, optional `share_note`. Refuses a draft, a superseded/withdrawn version, or a share of a version that is no longer current. Returns `share_reference`.
- Read a share as the coach receives it: `share_reference` → the immutable version payload, `version_number`, `is_current` flag, and `superseded_by_summary_reference` when it is not current. This is the readback that proves the observable outcome.
- Withdraw a share (mistaken recipient, premature share): marks the share withdrawn; the version itself stays readable.
- List summary events.

**Deliberately omitted:** per-week metric getters, nutrition/measurement reads, any coach-side write, any event-schedule CRUD, any reminder operation.

## 5. State & Rules

Sourced (brief/shared facts): member reference, summary version reference, event reference and share reference are the handoff keys; km, minutes, min/km, kg; all times local `America/New_York` with `initial_time` = 2026-07-20T14:00:00+00:00 (= Monday 20 July 2026 10:00 local); summary window 1–19 July 2026; target race Elmridge Harvest 10K, 4 October 2026.

**Sourced rules (from the ecosystem contract)**
1. GoalBoard owns the goal, the recorded entry revisions and the summary versions; it never edits RunnerLog. A wrong entry is corrected in RunnerLog, whose revision history stays there; GoalBoard picks up the new source revision.
2. A summary covers only the chosen window and only the entries in it, identified by `member_reference` + entry dates.
3. Units are never silently converted: km, minutes, min/km stay as-is; the coach-facing projection may rename fields but must keep the source entry and unit traceable (hence `pinned_entries` and unit-suffixed names).
4. The coach retrieves *that exact version*; a summary names goal, window, weekly distance, session count and the runner note. A superseding version replaces it as planning basis while the earlier one stays readable.
5. A RunnerLog correction or void → GoalBoard recomputes and supersedes the prior summary; the coach's next read must use the current version.
6. A goal change also supersedes the standing summary.
7. The runner can only act on her own records; the coach and membership secretary have no write path here.

**Simulator choices (not vendor facts; Draft may refine)**
- Entry facts arrive as recorded snapshots keyed by (`runner_log_entry_id`, `source_entry_revision`) because members share no database. The operator maps RunnerLog's list output into these fields; this is an adaptation, not a RunnerLog endpoint.
- **Week bucketing:** Monday–Sunday ISO weeks clipped to the window; the first/last bucket is flagged `is_partial_week` and must not be read as a full week's volume (for 1–19 July 2026 the 1–5 July bucket is partial). Alternative (7-day blocks from `window_start`) is a legitimate Draft alternative; either way the rule must be stated once and applied consistently.
- **Average pace:** `sum(duration_minutes) / sum(distance_km)` over non-voided, distance-bearing entries; 2 dp; `null` when total distance is 0; `average_pace_display` as `m:ss`/km for display only (industry convention; Strava's m/s `average_speed` is the analogue, not adopted).
- **Session count** counts all non-voided entries in the window; `sessions_by_workout_type` and `distance_bearing_session_count` are exposed so the coach can see interval-session frequency without GoalBoard classifying types.
- **`visible_to_coach`** models "the entries she wants the coach to see". Because a hidden session would understate volume on which the coach plans, any summary must report `excluded_entry_count` > 0 explicitly; Draft may instead drop the flag and require voiding/correction in RunnerLog as the only exclusion path (the stricter option).
- **Supersession is automatic on changed basis, reissue is explicit.** Recording a later revision, a void, a newly dated entry inside a pinned window, or a goal change immediately marks the standing version `superseded` (with reason; `superseded_by` null until reissue) and its shares not current. The runner then issues version N+1 and shares again. Nothing re-points a share silently, and no version is deleted.
- **Concurrency:** goal writes and transcription corrections take an expected version; issue takes the draft's current state. Stale expectations are refused with a read-back of the current version.
- **Window guards:** `window_start ≤ window_end`; `window_end ≤ today (local)` — no future-window summaries; length cap 92 days; ≥ 1 non-voided entry to issue; refuse issue when no current goal exists.
- **Share guards:** refuse sharing a draft, superseded or withdrawn version, and refuse a share whose `shared_with_coach_reference` is not the profile's `coach_reference`.
- **Correction coverage:** wrong window (withdraw version + reissue), wrong goal cited (goal change supersedes, then reissue), mistyped distance/duration transcribed locally (transcription correction keeping local history), wrong share recipient (withdraw share, share again), unsent draft (discard), duplicated record (idempotent if identical, else refused). A known-wrong *source* value is never "corrected" here — it is superseded by a new RunnerLog revision, so the original stays auditable.
- **Unknowns for Draft:** whether the goal carries explicit plan attributes (`planned_weekly_distance_km`, `planned_sessions_per_week`) and whether `plan_variance_km` appears per week — the brief's "below the goal plan" implies *some* stated plan, but its exact shape is not fixed. Also unknown: whether the coach-facing read requires a share *token* distinct from `share_reference` (proposed: reference only), and whether issuance needs an explicit supersede argument once supersession is automatic.

## 6. Reference Data

Prerequisite data, not a fixture database:

| Table | Purpose / needed by | Representative entries (≤10) |
|---|---|---|
| Goal kinds (local closed catalog) | validates `goal_kind` when setting the goal | `finish_under_time`; (optionally `complete_event`, `weekly_volume_target`) |
| Summary statuses (local closed catalog) | status filters and supersession logic | `draft`, `issued`, `superseded`, `withdrawn` |
| Share statuses | share readback and withdrawal | `current`, `superseded`, `withdrawn` |
| Reason codes | supersession, withdrawal, transcription correction, share withdrawal | `goal_changed`, `entry_corrected`, `entry_voided`, `entry_added`, `window_mistyped`, `recipient_mistyped` |
| Units/format declarations | every metric read | `distance_km`, `duration_minutes`, `pace_min_per_km`, week start `Monday`, timezone `America/New_York` |
| Seeded RunnerProfile | single signed-in runner | `member_reference` (e.g. `ERC-M-0042`), name Priya, `coach_reference` (e.g. `ERC-COACH-01`) |
| Seeded GoalVersion 1 | the opening goal fixed by shared facts | kind `finish_under_time`, target event name "Elmridge Harvest 10K", target event date 2026-10-04, target finish 55:00, `effective_from` ≤ 2026-07-20; **event reference value is EventCalendar's to supply** — Draft picks the token the brief calls the event reference |
| Workout types | **peer-owned, pass-through only** | not a GoalBoard catalog; the brief's own tokens (`long run`, `interval session`) are illustrative values, not a closed list |

Opening state: one profile, goal version 1 current, **zero recorded entry revisions, zero summaries, zero shares** — "no progress summary has been shared yet" and no adjusted session exists. Priya's workouts through 19 July live in RunnerLog; the operator records the ones for the summary window through the record tool at the proper step. No entry values are seeded here because the shared facts do not fix them and inventing them could contradict RunnerLog's fixtures.

## 7. Response Examples

No verified public API specification exists for this member (composite, simulator-local desk), so no source response shapes can be reproduced and none are invented. Field contracts, nullability (`average_pace_min_per_km` nullable; `superseded_by_summary_reference` null until reissue), the week-bucket list, the `pinned_entries` list, the coach-facing readback with `is_current`, and all list/pagination/error envelopes are left to Draft, consistent with §3 and §5. Consequential business fields and consequences are stated once in Entities and State & Rules; the shared wire keys (`member_reference`, summary version reference, event reference, share reference) are used as given and are not redesigned here.