# QueryGen

QueryGen constructs one task for each lifecycle phase. Design owns difficulty: it authors one record-independent `TaskSpec` built on the phase's private situation, choosing difficulty levers from a fixed rubric (request levers such as implicit reference or an implied constraint; world levers such as an affected set needing different treatment, derivation or reconciliation) and giving every check a plausible mistake. It sees the situation, the claims of Seed's host-checked manifest of planted complications (not their record paths) (or, after a boundary, Advance's own summary of what it materialized), and bounded collection counts and outcome flags from the opening state, but must leave record identities and values for Propose, which owns solvability, to discover through public tools. Propose explores those tools on a disposable copy of the opening state and returns `task`, `tool_calls`, and `evidence`. Each evidence entry grounds a Design check in a verbatim phrase of the request (`task_description`), in the public `basis` that determines it when the request leaves it implied (a policy, tool document or discoverable record), or in both. The request states the goal and what only the user decides; rules, thresholds, classifications and prohibitions the world determines stay implied so the solver must find them. Propose sees only the goal, levers and check intents, never the `mistake`s. The host executes the calls afresh to produce the reference trajectory.

Review compares the request with the frozen Design and asks three questions no judge asks: does the request ask for each check's outcome (steps, chosen records and computed values stay lever work, settled by a cited public basis), does it leave each lever's work to the solver, and does every deliverable it asks for map to a check. Backward Judge checks the executed outcome against each Design goal as expressed in the task; Forward Judge checks that calls and arguments follow from public evidence, including that a chosen write target is singled out among the records a discovery call returned. Once those three leave no finding but lever leaks, the Backward Judge also labels a do-nothing attempt: a subgoal that doing nothing already satisfies rewards no work and routes back to Design, and GradeGen reuses these no-op labels. Their feedback routes to Design or Propose: each phase gets `max_designs` Design drafts, and each draft one Propose plus `max_repairs` repairs, and one extra repair for a failure Propose can fix in place (a failed call, a copied id or a propose-owned judge finding). Propose's final packet counts even when the futility fuse forced it, because the host re-executes `tool_calls`. A provider failure stops construction; a judge whose output contract is exhausted costs only that candidate. Before the judges, the host rejects a plan that passes a record id (a key of a keyed opening-state collection) that neither the request, the conversation, the tool docs nor an earlier result in `tool_calls` exposes; the repair names each call and id. After acceptance an ordinary SolverAgent attempts the request alone (no spec, no brief) beside GradeGen, judged on every check; reaching the reference's exact final state on an all-state task counts as solved without a Judge call. The probe labels difficulty and decides nothing. The outcome (`solver_probe`: solved, termination, failed checks, calls, judge evidence) is also shown to later Design calls; a probe that stopped before finishing is inconclusive. The probe records its own errors and never costs the accepted task. The three verdicts and replayable reference are the qualification input for GradeGen.

The construction contracts share the same Design check IDs:

- **Design:** `{goal, rationale, levers: [{lever, realization}], checks: [{id, intent, evidence_kind, mistake}]}` with 1-5 checks of kind `state` or `preservation` (the final reply is not graded; stored `report` checks load but are not gradable) and at least one state check, and 2-4 distinct levers (stored specs are not re-bounded). `kind` is derived: a preservation check is a constraint, every other check a subgoal; stored specs keep their `kind`, and a stored `depends_on` is dropped on load; a stored `required_evidence` loads but is never authored or read. This is the sole design artifact; Propose cannot edit it, but must realize every lever or reject naming it.
- **Propose:** `{task: {request, reference_reply}, tool_calls: [{id, tool, arguments}], evidence: {check_id: {task_description?, basis?}}}` with at least one of the two. `task_description` quotes a span of `request` (whitespace and letter case ignored; `...` may join ordered spans), and every miss is reported at once; `basis` names the public source and rule of an implied obligation. Stored packets with `tool_calls_proof` still load for regrading. Tool arguments may refer to earlier results with `$from`.
- **Review:** `{checks: [{check_id, verdict: ok|propose|design, problem}], levers: [{lever, leak}], unchecked_asks: [{quote, problem}]}`, one entry per check and lever. Leak and ask quotes must be exact request spans. The host derives acceptance and routed feedback. A leaked lever makes a task easier, not wrong: it gets a Propose repair, and once repairs run out a candidate whose only findings are leaks is accepted with `construction.lever_leaks`.
- **Backward Judge:** `<decision>`, `<evidence>`, and `<check_results>` containing one Boolean for every Design check ID. Rejection also supplies `<owner>design or propose</owner>`.
- **Forward Judge:** `<decision>` and `<evidence>` for whether material calls and arguments are derivable from public information. Difficulty is measured only by the solver probe.

The host requires every Design check to appear in Propose evidence and Backward Judge results, with the Backward decision equal to the conjunction of those results. Review and both Judges must accept before GradeGen begins. The task request remains authoritative: neither Design nor evidence mapping can add a hidden requirement, and a successful final state does not erase an explicit ordering violation.

An output that breaks its contract is retried by `@retry`. Producers (Design, Propose, Grade) keep their session, so the rejected output and its error stay in their context; a Propose retry is also told its disposable world was reset. A Contrast case whose judged labels miss its target, or that never finishes, is repaired once the same way. Judges and auditors (Review, both Judges, Audit) restart in a fresh session with the error and the full task, so a verdict is formed again rather than anchored on the rejected one.

After acceptance, GradeGen constructs independent positive and negative cases and audits a grader. QueryGen commits the judged reference's final state whether grading qualifies or fails, recording any grading failure as diagnostic evidence. Advance then materializes the next phase's external event; when every existing environment's Advance policy covers only clocks the runtime already moves, no Advance agent runs. The reference is also the gold tool trajectory used by data export; there is no separate Solve stage.

## Saved tasks

`save_folder` is the task root (production: `task`). `run_gen.py` allocates one direct
folder per batch before constructing generators, named `<date>_<run_id>_<batch_index>`.
Each batch has one scenario and may have several phase tasks. Ten batches produce ten
folders, without an outer run folder or a `batches/` layer. The full lifecycle id stays
in `lifecycle.json`, logs and explicitly exported training rows.

```text
task/<batch_id>/
├── run.json             # Local provenance, batch summary and optional evolution result
├── status.json          # Progress and failure information, including early Plan failures
├── plan.json            # PlanAgent outcome (persona, scenario, phases), never rewritten by later stages
├── lifecycle.json       # Resume state: id, status/outcome, persona, envs, phase statuses, Seed receipt,
│                        #   opening state, current turn, metrics, judge prompts, environment bindings
├── envs/<Env>.py        # The environment code this lifecycle ran on, built-ins included
├── logs/<Stage>/        # ScenGen, QueryGen and GradeGen agent logs; in_progress/ while running
└── phase_<k>/           # One committed plan phase
    ├── task.md          # The user request
    ├── reward.py        # The qualified grader; reward_draft.py instead when the grader did not qualify
    ├── state.json       # init_state, final_state, next_state
    ├── task.json        # task_id, phase, previous_phase, times, Advance record, selected task
    │                    #   (spec, reference, grade spec and qualification)
    └── construction.json  # Diagnostics: the selected task's construction record and rejected candidates
```

ScenGen binds the preallocated folder before Plan and freezes the loaded environment
source before execution. Early failure logs stay in that folder. QueryGen rewrites the
phases and `lifecycle.json` (last, so it never names a missing phase) at every commit and
at termination. Generation does not export training rows automatically; run the separate
data conversion CLI when a training export is needed. Batch summaries live in `run.json`.

`lifecycle.json` doubles as the task's environment registry: ToolManager resolves its
bindings to `envs/`, so a copied task replays, regrades and trains on the code it was built
with. ToolManager captures source bytes and the original source path at registration, so the
input-identity check still detects a changed implementation. Saving refuses to overwrite a
snapshot whose code changed within a lifecycle. Optional EnvEvo runs between batches,
publishing validated edits to the shared `envs/` library. The next batch reloads it, while
evaluation and resume of an old task continue using that task's own frozen files.

`load_query_sample()` reads a task folder (the whole lifecycle), a phase folder (the lifecycle
as it stood when that phase committed, exporting only that phase) or a raw sample JSON from
before task folders. `query_sample_paths()` finds each task once under a root and skips
folders that hold only a Plan. Resuming a task folder (`QueryGen.gen(ckpt_path=...)`,
`CKPT_PATHS` in `run_gen.py`) continues it in place under the same id; resuming a phase folder
starts a new task branched from that phase. Data conversion, reference replay, GradeGen resume
and EnvEval accept these paths, and the conversion CLIs default to `task`. Train/validation
splitting keeps all phases of one task together.

The later phase keeps the frozen reference dialogue and the opening state after Advance;
a Solver running a whole lifecycle would instead carry its own messages and world state.
The folder layout is not a process or container sandbox. Private material and logs never
enter the Solver prompt.

`execute.execute_plan()` and `execute.replay_public_calls()` are the deterministic public-tool boundary. `scripts/gen/run_rollout.py` can replay saved reference calls without changing the lifecycle. Contrast case generation, evidence shaping, grader implementation, and grader audit live under `src/gen/grade_gen/`. Contrast writes one near-miss per Design check as an edit of the reference plan, each counting as negative coverage only for the check it targets, plus an independently executed correct alternative; cases run concurrently.

[GradeGen](../grade_gen/README.md) keeps the frozen TaskSpec and documents Contrast, executable Audit challenges and qualification.

Each check assesses its own requested outcome; one check's failure does not propagate to the others.

## Optional task evolution

`evolve.py` measures already-qualified tasks with the policy being trained. It is a separate
job over finalized `task/<batch_id>/` folders; ordinary `gen()` never calls it and nothing in
`configs/gen/query_gen.yaml` enables it.

```bash
# Measure every qualified phase in several folders under one budget
python scripts/gen/run_task_evo.py task/<a> task/<b> --model vllm --model-family Qwen3.5 --max-tasks 40 --max-calls 2500
# Release (keep) or exclude (drop) a parent quarantined by a disputed trial
python scripts/gen/run_task_evo.py task/<a> --phase phase_0 --review keep --note "grader too strict"
```

**Policy.** `--model` must be a `PROVIDER_MAPPING` key whose model variable is set (for a
served checkpoint, `vllm` with `VLLM_MODEL`); anything else raises before a model call.
`--model-family` builds the solver's own chat template, so a Qwen policy is measured in the
Qwen format while Design, Propose and the Judges keep QueryGen's `model_family`. Sampling
and effort come from `agent_settings.solver`; the protocol records policy, model, family,
settings and step budgets, and its digest identifies the measurement.

**Measurement.** Each parent gets `--trials` (default 4) fresh trials, run concurrently under
the request gate, scored by its own qualified grader before any tool-crash check: a passing
trial is `success` even if a tool crashed (the crash is recorded for EnvEvo), a failing crash
is `unknown`. A failed check is corroborated by the public Backward Judge; disagreement is
`disputed`. Provider, tool and grader errors are `unknown`. The band uses resolved trials
only (success, confirmed_failure) and needs at least 3 of them, else it stays `unknown`:
easy (>= 3/4 of resolved), mixed, or very_hard (none). Each trial records its tool-name route.

**Budget and idempotence.** `--max-tasks` measured phases and `--max-calls` model requests
(one per agent step) are shared across all folders. A phase starts only if `trials x 20`
requests remain; a run cut by the budget is discarded, never written. A phase whose latest
assessment is complete with the same protocol digest and identity is skipped (reported, not
persisted, not counted). Exhaustion ends the job with `budget_exhausted`, not a failure.

**Storage.** Everything lands in the phase's `construction.json`:
- `assessments`: an append-only list of runs (protocol, identity, counts, trials). Another
  policy's measurement or an earlier dispute is never overwritten.
- `assessment_review`: a reviewer's `{verdict: keep|drop, note, at}`.

Traces go to `logs/QueryGen` and `logs/GradeGen` with a `task_evolution` tag. Parent
task/reward/state, lifecycle and run files never change; resume retains these records and
refuses conflicting parent changes. Run one writer per folder at a time (disjoint folder sets
may run in parallel processes).

**Export.** A parent with any disputed trial is quarantined (`assessment_disputed`) until a
review keeps it; `drop` excludes it (`assessment_drop`). Unknown trials do not revoke trust.
The last band feeds `difficulty.level`; without one the solver probe does.

```text
query_gen/
├── run.py           # Construction, feedback routing, lifecycle commit, persistence
├── design.py        # State-independent TaskSpec
├── propose.py       # Public exploration and task/call/goal mapping
├── review.py        # Request-vs-Design review: coverage, lever leaks, unchecked asks
├── execute.py       # Public execution, replay, Forward and Backward Judges
├── evolve.py        # Saved-task assessment job, budget and summary
├── query.py         # Task, Attempt, Turn, Scenario, and strict checkpoint loaders
├── prompts.py       # QueryGen prompt contracts
├── instructions.py  # Agent instruction builders
└── complexity.py    # Trajectory statistics
```
