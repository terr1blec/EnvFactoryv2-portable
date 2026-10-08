# GradeGen

GradeGen implements and qualifies an executable reward function for an accepted
task. Design's frozen `TaskSpec` supplies the shared check IDs and intents; the
user request remains authoritative. GradeGen uses three agents and the existing
public execution and Backward Judge path from QueryGen.

## Agents and qualification

1. **ContrastAgent** writes one development near-miss per check as an edit of the reference's
   call plan (keep, drop, change or add calls, plus the reply that follows), all in one response,
   executed by the host's plan executor (`execute_calls`). An edit that fails to execute, misses
   its target or is missing is redone once in a second edit response that names each failure; a
   check still without a near-miss is left to Audit. One heldout alternative executes
   independently as a rollout with one repair. Every case replays and receives complete Boolean
   check labels from the Backward Judge, which sees only the checks (no goal, levers, evidence
   plan or `mistake`); an intended negative must fail overall and on its target check.
   ContrastAgent belongs to QueryGen, where it runs and is logged, and is configured by
   `contrast_model` and the `contrast`/`contrast_edit` entries of QueryGen's `agent_settings`.
   Older packets may also hold a paraphrase and a heldout negative; Contrast no longer builds
   them, and `resume_gradegen.py` drops them from reused packets.
2. **GradeAgent** writes Python implementing the requested outcomes. It sees the checks, the
   request phrase per check, the reference and the visible cases (tool use and state only), but
   not heldout cases. Graders read structured values only: final state and the tool calls. The
   final reply never reaches `evaluate()`, so there are no report checks (a stored packet with
   one is refused) and an edit that only changes the reply cannot be a negative. The host injects
   standard-library helpers ([helpers.py](helpers.py)) into every module: `calls` (decoded tool
   events, successful only by default), `table`, `delta`, `day` and `verdict`. A module that
   redefines a helper or imports a text-matching module (`re`, `regex`, `fnmatch`, `difflib`) is
   rejected as an output-contract error.
3. **Deterministic validation** compiles the code, validates the fixed check contract,
   and runs it on the visible evidence and the no-op attempt. A module that fails to
   compile, breaks the contract or crashes on visible evidence is returned to GradeAgent
   as an output-contract retry in the same session; it spends no repair. Check and no-op
   disagreements with the labels go to bounded repair. A positive case is compared on every check; a negative case on its target checks and every constraint (a failed
   constraint zeroes the reward), because its other subgoal labels judge a perturbed execution
   and are unreliable. A repair that breaks a previously matching result on the same case is
   marked as a regression.
4. **AuditAgent** is an adversarial tester, not a reviewer with a veto. Once the code agrees
   with all visible evidence, it reads the implementation (without the injected helpers) and
   proposes executable challenges, each with `expect: fail` (a realistic wrong solution the code
   may pass) or `expect: pass` (a correct alternative it may fail), kept on the case as
   `audit_expect`. The budget is three cases per task across all repairs, plus one for each check
   Contrast left without a near-miss (replacing the old rollout fallback). Audit is told which
   checks still lack an executed negative and covers those first; it is asked again until a case
   is admitted and every check is covered, or the budget is spent; an empty answer while a check
   is uncovered is an output-contract retry. Contrast executes the cases,
   and replay and the Judge label them; the Judge labels decide each case's role. A case without
   complete labels, or one duplicating a development case, is recorded in `audit_rejections` and
   spends budget. A disagreement on an executed case goes to repair like any visible one.
5. **Final qualification** requires every check to have an executed, Judge-labeled negative
   aimed at it (a near-miss or an Audit case), and agreement with every visible case, then
   evaluates the hidden alternative once. On a heldout failure the failed case becomes
   development evidence, a fresh independently executed alternative replaces it (its build is
   retried once), and one extra repair is allowed; the repaired code must again agree with all
   visible evidence and then with the fresh case. A second failure leaves the grader untrusted.

The configured implementation repair budget is three. Output-contract retries
are a separate mechanism: producers keep their session, while auditors and judges
restart with the task and rejection feedback.

Tool events reach graders normalized as `{call_id, name, arguments, result, ok}`, with the final
reply removed; `ok` is the host's success verdict (`src/utils/tool_result.is_tool_error`), the same at generation and RL time.

## Evidence and integration

[evidence.py](evidence.py) adapts QueryGen's accepted candidate, attaches the public
audit runner, and persists construction evidence. Development and heldout cases,
`audit_cases`, grader reports, final feedback, validation findings
and qualification identities are retained for review. Evidence digests protect the
qualification record, including executed audit cases and the no-op rationale;
`audit_rejections` keeps the invalid ones.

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
| [contrast.py](contrast.py) | Near-miss plan edits with one redo, heldout rollout, admission, and case repair |
| [evidence.py](evidence.py) | QueryGen adapter, executable Audit callback, persistence, and identities |
| [grade.py](grade.py) | Grader specification, helper injection, compilation, and evaluation |
| [helpers.py](helpers.py) | Standard-library helpers injected verbatim into every grade module |
| [state.py](state.py) | Parsing, coverage, visible/heldout evaluation, and case admission |
| [prompts.py](prompts.py) | Agent contracts and refinement instructions |
