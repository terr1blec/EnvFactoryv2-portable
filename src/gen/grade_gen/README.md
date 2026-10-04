# GradeGen

GradeGen implements and qualifies an executable reward function for an accepted
task. Design's frozen `TaskSpec` supplies the shared check IDs and intents; the
user request remains authoritative. GradeGen uses three agents and the existing
public execution and Backward Judge path from QueryGen.

## Agents and qualification

1. **ContrastAgent** constructs one development near-miss per check, plus a heldout
   alternative solution and a heldout negative. Development near-misses are edits of
   the reference's call plan (keep, drop, change or add calls, plus the reply that
   follows), all written in one response and executed by the host's plan executor
   (`execute_calls`). An edit that fails to execute or misses its target falls back to
   an interactive rollout that follows the reference. The same response gives a paraphrase:
   another correct solution that keeps the requested actions and values but varies what the
   request leaves open (free-text wording, optional arguments, values within a bound, order of
   independent calls), so checks are calibrated against more than the reference's choices; a
   paraphrase the Judge fails is dropped. Heldout cases execute independently. Every case replays and receives complete Boolean check labels
   from Backward Judge; an intended negative must fail overall and on its target check.
   A rollout gets one repair. ContrastAgent belongs to QueryGen, where it runs and is
   logged, and is configured by `contrast_model` and the `contrast`/`contrast_edit` entries of QueryGen's `agent_settings`.
2. **GradeAgent** writes Python implementing the requested outcomes. It sees the
   reference and admitted development cases, but not heldout cases. Code must grade
   complete scope, record agreement, ordering, and factual reports without adding
   obligations from the reference solution. Checks assess their own intent:
   `depends_on` does not automatically propagate failed scores, and a truthful report
   of actual effects can pass when an action was wrong.
3. **Deterministic validation** compiles the code, validates the fixed check contract,
   and runs it on the visible evidence and the no-op attempt. A module that fails to
   compile, breaks the contract or crashes on visible evidence is returned to GradeAgent
   as an output-contract retry in the same session; it spends no repair. Check and no-op
   disagreements with the Judge labels go to bounded repair. A positive case is compared on
   every check; a negative case on its target checks and every constraint (a failed constraint
   zeroes the reward), because its other subgoal labels judge a perturbed execution and are
   unreliable (every check has its own targeted negative). A repair that breaks a previously
   matching result on the same case is marked as a regression.
4. **AuditAgent** is an adversarial tester, not a reviewer with a veto. Once the code agrees
   with all visible evidence, it reads the implementation and proposes executable challenges,
   each with `expect: fail` (a realistic wrong solution the code may pass) or `expect: pass`
   (a correct alternative it may fail), kept on the case as `audit_expect`. The budget is three
   cases per task across all repairs, with different roles: a pass variant, a state attack and,
   when the task has a report check, a report attack. Contrast executes them, and replay and the Judge label
   them; the Judge labels decide each case's role. A case without complete labels, or one
   duplicating a development case, is recorded in `audit_rejections` and spends budget; Audit
   is asked again until a case is admitted or the budget is spent. A report-only challenge can
   supply a replacement `reply`: the host executes the reference actions with that reply
   instead of a rollout. A disagreement on an executed case goes to repair like any visible
   one. Judge labels are not re-reviewed.
5. **Final qualification** requires agreement with every visible case (development, executed
   Audit cases and no-op), then evaluates the hidden cases once. On the first heldout failure the
   failed cases become development evidence, each is replaced by a fresh independently executed
   case of the same polarity, and one extra repair is allowed; the repaired code must again agree
   with all visible evidence and then with the fresh heldout cases. A second failure, or a fresh
   case that cannot be built, leaves the grader untrusted.

The configured implementation repair budget is three. Output-contract retries
are a separate mechanism: producers keep their session, while auditors and judges
restart with the task and rejection feedback.

The host injects a small standard-library `normalize_report_text` helper into new
grader modules. It handles Markdown, spacing, case and Unicode punctuation, while
keeping line boundaries and negation. It does not determine whether a claim is true;
generated code must still bind facts to their subjects and observed effects. Structured
values and case-sensitive identifiers should be compared in their original form.

## Evidence and integration

[evidence.py](evidence.py) adapts QueryGen's accepted candidate, attaches the public
audit runner, and persists construction evidence. Development and heldout cases,
`audit_cases`, grader reports, final feedback, validation findings, separation, and
qualification identities are retained for review. Evidence digests protect the
qualification record, including executed audit cases and the no-op rationale;
`audit_rejections` keeps the
invalid ones. Separation describes scored
cases; it is not an estimate of population reward accuracy.

Standalone callers must provide `GradeGenContext.audit_case_runner` using a verified
public execution path; [resume_gradegen.py](../../../scripts/gen/resume_gradegen.py) does so
through QueryGen's `_grade_for_commit`. It reruns the whole packet (Contrast, Grade, Audit,
heldout) for saved tasks, for fast GradeGen iteration without a full run. `--keep-cases` keeps
each checkpoint's own Contrast packet and `--reuse <prior resume folder>` keeps a prior resume's;
both rerun only Grade, Audit and heldout. A heldout refresh appends `_fresh` cases to the saved
packet. Commands are in the [generation guide](../README.md#replay-and-debug).
Resume defaults to two concurrent tasks, persists the summary after each result, and
stops starting tasks after a terminal provider failure (balance, rate limit or outage, after
the transport's own retries). Provider failures are `infra_error`, separate from grader
defects; tasks skipped after one are `not_started` in the resume summary. Infrastructure status does not permit trusted export.

[QueryGen](../query_gen/README.md) commits the accepted reference state even if grading
fails, preserving a diagnostic task. Trusted RL export requires a qualified grader
and matching evidence identities. Keep task validity, grader qualification, and
demonstrated reward fidelity separate when reporting results.

## Files

| File | Responsibility |
|---|---|
| [__init__.py](__init__.py) | Config/context, agent setup, implementation, Audit, and qualification loop |
| [contrast.py](contrast.py) | Plan-edit and rollout case execution, admission, and bounded case repair |
| [evidence.py](evidence.py) | QueryGen adapter, executable Audit callback, persistence, and identities |
| [grade.py](grade.py) | Grader specification, compilation, and evaluation |
| [state.py](state.py) | Parsing, visible/heldout evaluation, case admission, and metrics |
| [prompts.py](prompts.py) | Agent contracts and refinement instructions |
