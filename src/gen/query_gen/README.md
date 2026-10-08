# QueryGen

QueryGen constructs one task for each lifecycle phase. Design owns difficulty: it authors one record-independent `TaskSpec` built on the phase's private situation, choosing difficulty levers from a fixed rubric (request levers such as implicit reference or an implied constraint; world levers such as an affected set needing different treatment, derivation or reconciliation) and giving every check a plausible mistake. It sees the situation, the claims of Seed's host-checked manifest of planted complications (not their record paths) (or, after a boundary, Advance's own summary of what it materialized), and bounded collection counts and outcome flags from the opening state, but must leave record identities and values for Propose, which owns solvability, to discover through public tools. Propose explores those tools on a disposable copy of the opening state and returns `task`, `tool_calls`, and `evidence`. Each evidence entry grounds a Design check in a verbatim phrase of the request (`task_description`), in the public `basis` that determines it when the request leaves it implied (a policy, tool document or discoverable record), or in both. The request states the goal and what only the user decides; rules, thresholds, classifications and prohibitions the world determines stay implied so the solver must find them. Propose sees only the goal, levers and check intents, never the `mistake`s. The host executes the calls afresh to produce the reference trajectory.

Review checks semantic alignment among the Design goals, user request, and reference calls. Backward Judge checks the executed outcome against each Design goal as expressed in the task; Forward Judge checks that calls and arguments follow from public evidence. In parallel the Backward Judge also labels a do-nothing attempt: a subgoal that doing nothing already satisfies rewards no work and routes back to Design, and GradeGen reuses these no-op labels. Their feedback routes to Design or Propose: each phase gets `max_designs` Design drafts, and each draft one Propose plus `max_repairs` repairs. A provider failure stops construction; a judge whose output contract is exhausted costs only that candidate. Before the judges, the host rejects a plan that passes a record id (a key of a keyed opening-state collection) that neither the request, the conversation, the tool docs nor an earlier result in `tool_calls` exposes; the repair names each call and id. After acceptance an ordinary SolverAgent attempts the request alone (no spec, no brief) beside GradeGen, judged on every check; reaching the reference's exact final state on an all-state task counts as solved without a Judge call. The probe labels difficulty and decides nothing. The outcome (`solver_probe`: solved, termination, failed checks, calls, judge evidence) is also shown to later Design calls; a probe that stopped before finishing is inconclusive. The probe records its own errors and never costs the accepted task. The three verdicts and replayable reference are the qualification input for GradeGen.

The construction contracts share the same Design check IDs:

- **Design:** `{goal, rationale, levers: [{lever, realization}], checks: [{id, intent, evidence_kind, mistake}]}` with 1-5 checks of kind `state` or `preservation` (the final reply is not graded; stored `report` checks load but are not gradable) and at least one state check, and 2-4 distinct levers (stored specs are not re-bounded). `kind` is derived: a preservation check is a constraint, every other check a subgoal; stored specs keep their `kind`, and a stored `depends_on` is dropped on load; a stored `required_evidence` loads but is never authored or read. This is the sole design artifact; Propose cannot edit it, but must realize every lever or reject naming it.
- **Propose:** `{task: {request, reference_reply}, tool_calls: [{id, tool, arguments}], evidence: {check_id: {task_description?, basis?}}}` with at least one of the two. `task_description` quotes a span of `request` with whitespace ignored; `basis` names the public source and rule of an implied obligation. Stored packets with `tool_calls_proof` still load for regrading. Tool arguments may refer to earlier results with `$from`.
- **Review:** `{accepted: bool, feedback: [{check_id, owner, problem, suggestion}]}`. Acceptance has no feedback; rejection routes each issue to `design` or `propose`.
- **Backward Judge:** `<decision>`, `<evidence>`, and `<check_results>` containing one Boolean for every Design check ID. Rejection also supplies `<owner>design or propose</owner>`.
- **Forward Judge:** `<decision>` and `<evidence>` for whether material calls and arguments are derivable from public information. Difficulty is measured only by the solver probe.

The host requires every Design check to appear in Propose evidence and Backward Judge results, with the Backward decision equal to the conjunction of those results. Review and both Judges must accept before GradeGen begins. The task request remains authoritative: neither Design nor evidence mapping can add a hidden requirement, and a successful final state does not erase an explicit ordering violation.

An output that breaks its contract is retried by `@retry`. Producers (Design, Propose, Grade) keep their session, so the rejected output and its error stay in their context; a Propose retry is also told its disposable world was reset. A Contrast case whose judged labels miss its target, or that never finishes, is repaired once the same way. Judges and auditors (Review, both Judges, Audit) restart in a fresh session with the error and the full task, so a verdict is formed again rather than anchored on the rejected one.

After acceptance, GradeGen constructs independent positive and negative cases and audits a grader. QueryGen commits the judged reference's final state whether grading qualifies or fails, recording any grading failure as diagnostic evidence. Advance then materializes the next phase's external event. The reference is also the gold tool trajectory used by data export; there is no separate Solve stage.

## Saved tasks

`save_folder` is the task root (production: `task`); `data_folder` is the
training export root (production: `data_v5`). Each planned lifecycle owns one task
folder, and its phases are children of that folder. New folders default to
`<business-systems>_<generation-date>_<short-id>`; a descriptive business topic can
replace the systems part when naming an existing task. The internal lifecycle ID is
retained for checkpoints, logs and training-row identity:

```text
task/
└── <task_name>/
    ├── scenario.json               # Exact PlanAgent <plan> outcome
    ├── log.json                    # Complete ScenGen / QueryGen / GradeGen records
    ├── phase_0/
    │   ├── task.md                 # Exact selected user request
    │   ├── scenario.json           # History, reference, specs, qualification and bindings
    │   ├── state.json              # Scenario opening, phase initial / final / next state
    │   ├── reward.py               # Exact grade_fcn; empty if no grader was produced
    │   └── envs/*.py               # Loaded environment implementations for this phase
    └── phase_1/                    # Same five entries

data_v5/
├── sft/*.jsonl                     # Task SFT and Judge SFT
└── rl/*.jsonl                      # verl RL and slime RL
```

The root `scenario.json` contains only the original Plan's `persona`, `scenario` and
`phases`. Seed state, generated queries, references, grading and progress never overwrite
that Plan. An existing sample recovers its original Plan from the recorded PlanAgent
output when available. `log.json` is saved once for the entire task and refreshed at
ScenGen completion; stage logs also remain in their usual `log_v5` folders.

All phases share the lifecycle `task_id`. The zero-based `phase_id` and
`previous_phase_id` identify their directory and predecessor. Each phase's `state.json`
contains `scenario_state`, `init_state`, `final_state` and `next_state`. Its
`scenario.json` records relative environment bindings, public history and the selected
reference / grading material. Earlier committed turns are referenced by sibling paths,
so their state and scoring code are not copied into every later phase. Copy the entire
task folder to replay or regrade it with the shared ToolAgent runtime. This directory
layout does not create a process or container sandbox. Private materials and logs never
enter the Solver prompt.

The later phase retains frozen reference dialogue and the opening state after Advance.
A Solver executing an entire lifecycle must instead carry its own preceding messages and
world state. This change does not add that episode runner or an EnvEvolve agent;
`phase_1` currently remains the next phase produced by the existing Advance flow.

Generator progress and uncommitted work stay in
`log_v5/QueryGen/checkpoints/<task_id>.json`. Resuming this checkpoint preserves the
original ID and task folder; a selected phase can still seed a new generation branch.

`load_query_sample()` accepts a task folder, phase folder, generation checkpoint or
existing raw JSON. `query_sample_paths()` discovers each phase once under `task/` and
ignores root Plans, states and logs. Data conversion, reference replay, GradeGen resume
and EnvEval accept these paths. Each phase exports only itself while retaining prior
history. SFT, Judge SFT, verl RL and slime RL keep their schemas and eligibility rules;
RL environment paths point to the corresponding phase's snapshot registry. Exports stay
in `data_v5/sft/` and `data_v5/rl/` as cumulative files per task. Bulk train / validation
splitting keeps all phases of one task together.

The Python data-conversion CLIs also default to `task` as their input, matching
the export shell scripts. Omit `--raw_data_folder` (task SFT / RL) or `--data-dir`
(Judge SFT) to discover the saved phases. Use those options for another task root
or existing raw JSON directory; `data_v5` remains the training export root.

ToolManager captures source bytes at registration. Snapshots preserve those bytes and
the original logical source path, so moving a task keeps an unchanged grader qualified.
The existing input-identity check still detects a changed implementation; no additional
hash protocol or relaxed grading rule is introduced. EnvGen still writes its normal
environment files; phase snapshots copy the loaded versions.

`execute.execute_plan()` and `execute.replay_public_calls()` are the deterministic public-tool boundary. `scripts/gen/run_rollout.py` can replay saved reference calls without changing the lifecycle. Contrast case generation, evidence shaping, grader implementation, and grader audit live under `src/gen/grade_gen/`. Contrast writes one near-miss per Design check as an edit of the reference plan, each counting as negative coverage only for the check it targets, plus an independently executed heldout alternative; cases run concurrently.

[GradeGen](../grade_gen/README.md) keeps the frozen TaskSpec and documents Contrast, executable Audit challenges and qualification.

Each check assesses its own requested outcome; one check's failure does not propagate to the others.

```text
query_gen/
├── run.py           # Construction, feedback routing, lifecycle commit, persistence
├── design.py        # State-independent TaskSpec
├── propose.py       # Public exploration and task/call/goal mapping
├── review.py        # Goal alignment review and feedback ownership
├── execute.py       # Public execution, replay, Forward and Backward Judges
├── query.py         # Task, Attempt, Turn, Scenario, and strict checkpoint loaders
├── prompts.py       # QueryGen prompt contracts
├── instructions.py  # Agent instruction builders
└── complexity.py    # Trajectory statistics
```
