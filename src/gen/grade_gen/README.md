# GradeGen

GradeGen implements and qualifies an executable reward function for an accepted
task. Design's frozen `TaskSpec` supplies the shared check IDs and intents; the
user request remains authoritative. GradeGen uses three agents and the existing
public execution and Backward Judge path from QueryGen.

## Agents and qualification

New QueryGen proposals bind every check in `construction.evidence[check_id].binding` before
Review. The small strict contract has three operations: `rows_equal` (exact unordered typed
multiset), `rows_include` (required rows, extras allowed), and `unchanged` (complete protected
object/collection, optionally selected by relationship equality). Expected rows include complete
identity/value components and cite request spans, publicly exposed opening facts, or tool rules.
Review owns source authority, full clause coverage, exactness and supported alternatives.

For bound tasks GradeAgent defines
`observe(check_id, assertion_id, trajectory, initial_state, final_state) -> list[dict]`.
The host injects `evaluate`, the frozen comparisons and per-check conjunction. Generated
observations cannot change expected rows or omit a declared field from comparison. Scoped
preservation runs in host code, using both snapshots to retain reparented members. Missing
captures and malformed producer containers are evaluator errors; missing business fields fail.
No derivation interface, rule language, extra agent or additional case allowance is introduced.
Selectors and derived decision facts remain generated Python and require semantic challenges.
Every observed row about a stored record carries that record's `"@record"` claim
(`table()` rows carry it). Text fields compare without regard to case, spacing or punctuation.
Each binding may declare `unbound_fields` (`"Env.collection.field": reason`): Propose must either
compare or declare every value its reference calls set on a record (an argument supplied it by
name or as the same text), checked inside Propose's own output retry. A frozen alias value
counts as compared only with JSON-aware equality: Boolean values are not numbers. The successful
execution and replay are retained as the reference rather than repeated by construction.

1. **ContrastAgent** writes one development near-miss per check as an edit of the reference's
   call plan (keep, drop, change or add calls, plus the reply that follows), all in one response,
   executed by the host's plan executor (`execute_calls`). An edit that fails to execute, misses
   its target or is missing is redone once in a second edit response that names each failure; a
   check still without a near-miss is left to Audit. The same response writes up to three
   variation edits, each realizing a route a check's `allowed_variation` permits; an admitted
   variation is an executed positive, and one the world refuses or the Judge rejects is kept in
   `variation_rejections`, never repaired. Every case replays and receives complete Boolean check
   labels from the Backward Judge, which sees the checks without `mistake`s and the frozen
   evidence bindings; an intended negative must fail overall and on its target check.
   ContrastAgent runs and is logged on QueryGen; its implementation is in GradeGen.
   QueryGen's `agent_settings.contrast` selects its model and execution settings.
   `contrast_edit` overrides the edit-packet settings; its model defaults to Contrast's.
   Older packets may also hold a paraphrase and a heldout negative; Contrast no longer builds
   them. Every case is visible: older packets' `heldout_*` cases count as visible evidence.
2. **GradeAgent** writes Python implementing the requested outcomes. It sees the checks, the
   request quote and public basis per check, the reference, the variations and the near-misses (tool use and
   state only). Graders read structured values only: final state and the tool calls. The
   final reply never reaches `evaluate()`, so there are no report checks (a stored packet with
   one is refused) and an edit that only changes the reply cannot be a negative. The host injects
   standard-library helpers ([helpers.py](helpers.py)) into every module: `calls` (decoded tool
   events, successful only by default), `table`, `same_records`, `delta`, `day`, `moment` and `verdict`. A module that
   redefines a helper or imports a text-matching module (`re`, `regex`, `fnmatch`, `difflib`) is
   rejected as an output-contract error.
   Each check derives independently sourced expected facts, selects observed facts and compares
   them. `same_records(rows, expected, fields)` compares an exact multiset of selected identity/value
   rows without losing duplicates; scope, source selection, ranges and permitted variation remain
   ordinary task-specific Python. Use inclusion instead when extras are permitted. `delta` retains
   missing/null and Boolean/numeric changes; executed tool errors may also have changed state.
   `table` indexes list rows by ID, or by position when IDs are missing or repeat.
3. **Deterministic validation** compiles the code, validates the fixed check contract,
   and runs it on the visible evidence and the no-op attempt. A module that fails to
   compile, breaks the contract or crashes on visible evidence is returned to GradeAgent
   as an output-contract retry in the same session; it spends no repair. Check and no-op
   disagreements with the accepted labels go to bounded repair. Every check is compared on every
   case, since every subgoal contributes to reward. Definite defects are repaired first.
   If only negative-case non-target subgoal disagreements (`label_dispute`) remain,
   qualification stops with QueryGen-owned feedback without another Python repair;
   automatic adjudication is not added. The judged reference must pass the closed-world check:
   a module whose observed rows leave a reference change unclaimed is an output-contract retry.
   A Judge-accepted case the closed world rejects is a `collateral_mismatch` for repair.
   The no-progress guard compares the unclaimed records too: reducing that set is progress,
   while identical remaining disagreements still stop further repair.
4. **AuditAgent** checks the contract and proposes executable tests. Once the code agrees
   with all visible evidence, it reads the implementation (without the injected helpers) and
   proposes executable challenges, each with `expect: fail` (a realistic wrong solution the code
   may pass) or `expect: pass` (a correct alternative it may fail), kept on the case as
   `audit_expect`. It can instead report a request-quoted `contract_finding`, which stops
   qualification for QueryGen contract review without changing frozen bindings or counting
   as an executed case. The budget is three cases per task, plus one for each check Contrast left
   without a near-miss (replacing the old rollout fallback). Audit is told which checks still lack
   an executed negative and covers those first; it is asked again until an admitted case has tested
   the current implementation and every check has an executed negative, or the budget is spent. Empty answers
   without this evidence are output-contract retries. Contrast executes the cases,
   and replay and the Judge label them; the Judge labels decide each case's role. A case without
   complete labels, or one duplicating a development case, is recorded in `audit_rejections` and
   spends budget. The host records the bound grader hash in each Audit case. Old cases remain
   regression evidence after repair. Every permitted implementation repair retains at least
   one remaining fresh Audit opportunity, including the final repair; `max_repairs` bounds growth.
   Evidence for an identical bound source can be reused without another Audit call.
5. **Final qualification** requires full per-check agreement, an executed Judge-labeled negative
   aimed at every check, and an admitted Audit case against the final bound grader hash.
   Refused or unrealized attacks never waive negative coverage. Budget exhaustion without
   final-source evidence leaves the task unqualified. Variation cases are visible from the first
   implementation; a post-repair Audit is fresh to that version, not an independent held-out
   benchmark or proof of semantic correctness.

The configured implementation repair budget is three. Output-contract retries
are a separate mechanism: producers keep their session, while auditors and judges
restart with the task and rejection feedback.

Tool events reach graders normalized as `{call_id, name, arguments, result, ok}`, with the final
reply removed; `ok` is the host's success verdict (`src/utils/tool_result.is_tool_error`), the same at generation and RL time.

## Evidence and integration

[evidence.py](evidence.py) adapts QueryGen's accepted candidate, attaches the public
audit runner, and persists construction evidence. Contrast cases, `audit_cases`, grader reports, final feedback, validation findings
and qualification identities are retained for review. Evidence digests protect the
qualification record, including executed audit cases and the no-op rationale;
`audit_rejections` retains rejection diagnostics, not the full rejected state captures.
Error-returning calls retain their environment state in the fixed evidence scope. Audit captures
must be complete; changed state outside that scope is rejected rather than silently removed.
Unchanged outside state may be narrowed while retaining the full tool trajectory.

Bound qualifications use `policy_version: 9`; legacy unbound regeneration uses version 4.
Version 9 adds two checks outside the frozen checks:
- **Closed world.** Any record an attempt adds, changes or removes must be claimed by an observed
  row of some `rows_*` assertion (its `"@record"`); otherwise it fails the attempt like a violated
  constraint (`GradeReport.collateral`). Bookkeeping fields, append-only logs and `_gg_drift`, what
  the environments change merely on opening, are exempt. List collections without unique IDs are
  keyed by position. Version 8 instead learned an allowlist from accepted cases and let new records
  through in any collection an accepted case also added to.
- **Whole-request gaps.** The Backward Judge returns `request_satisfied` beside the check vector. A
  reference with a gap goes back to Propose; an admitted case that passes every check and the
  collateral check while the request is unmet is a `contract_gap`, which stops qualification for
  QueryGen contract review.
RL export uses the saved `best_task.grade_trustworthy: true` in each phase's
`task.json`, with a nonempty saved grader and a reference object. Policy versions
in `construction.json` are generation provenance only, not export eligibility.
Export does not recheck qualification hashes/identities, specification bindings,
Audit evidence, reference/no-op replay, validity/judge status, or later assessments.
Frozen environment path/hash verification and builtin-tool safety remain enforced.
The generation-time qualification, binding, replay, and Audit checks above are unchanged.

Standalone callers must provide `GradeGenContext.audit_case_runner` using a verified
public execution path. QueryGen supplies that runner while building fresh Contrast
evidence and qualifying each task; contract binding repairs repeat candidate judging
and the full qualification path.

[QueryGen](../query_gen/README.md) commits the accepted reference state even if grading
fails, preserving a diagnostic task. Trusted RL export requires the saved GradeGen
qualification boolean, not matching evidence identities at export time. Keep task
validity, grader qualification, and demonstrated reward fidelity separate when reporting results.

## Files

| File | Responsibility |
|---|---|
| [__init__.py](__init__.py) | Config/context, agent setup, implementation, Audit, and qualification loop |
| [contrast.py](contrast.py) | Near-miss and variation plan edits with one near-miss redo, Audit rollouts, and admission |
| [evidence.py](evidence.py) | QueryGen adapter, executable Audit callback, persistence, and identities |
| [grade.py](grade.py) | Grader specification, helper injection, compilation, and evaluation |
| [bindings.py](bindings.py) | Strict compact assertion parameters and opening-path validation |
| [helpers.py](helpers.py) | Standard-library helpers injected verbatim into every grade module |
| [state.py](state.py) | Parsing, coverage, evaluation, and case admission |
| [prompts.py](prompts.py) | Agent contracts and refinement instructions |
