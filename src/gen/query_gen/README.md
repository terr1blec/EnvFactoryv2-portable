# QueryGen

QueryGen constructs one task for each lifecycle phase. Design authors one state-independent `TaskSpec` with goal IDs, intents, dependencies, evidence kinds, and a plausible mistake. Propose explores public tools on a disposable copy of the opening state and returns `task`, `tool_calls`, and `evidence`. Each evidence entry maps a Design goal ID to a verbatim phrase in the user request and relevant call IDs. The host executes the calls afresh to produce the reference trajectory.

Review checks semantic alignment among the Design goals, user request, and reference calls. Backward Judge checks the executed outcome against each Design goal as expressed in the task; Forward Judge checks that calls and arguments follow from public evidence. In parallel the Backward Judge also labels a do-nothing attempt: a subgoal that doing nothing already satisfies rewards no work and routes back to Design, and GradeGen reuses these no-op labels. Their feedback routes to Design or Propose within a bounded candidate budget. Infrastructure failures stop construction. The three verdicts and replayable reference are the qualification input for GradeGen.

The construction contracts share the same Design check IDs:

- **Design:** `{goal, decision: {rationale}, checks: [{id, kind, intent, depends_on, evidence_kind}], required_evidence: [{fact, source}], plausible_mistake}`. This is the sole design artifact; Propose cannot edit it.
- **Propose:** `{task: {request, reference_reply}, tool_calls: [{id, tool, arguments}], evidence: {check_id: {task_description, tool_calls_proof}}}`. `task_description` quotes a span of `request` with whitespace ignored; `tool_calls_proof` contains call IDs from the reference plan. Tool arguments may refer to earlier results with `$from`.
- **Review:** `{accepted: bool, feedback: [{check_id, owner, problem, suggestion}]}`. Acceptance has no feedback; rejection routes each issue to `design` or `propose`.
- **Backward Judge:** `<decision>`, `<evidence>`, and `<check_results>` containing one Boolean for every Design check ID. Rejection also supplies `<owner>design or propose</owner>`.
- **Forward Judge:** `<decision>` and `<evidence>` for whether material calls and arguments are derivable from public information.

The host requires every Design check to appear in Propose evidence and Backward Judge results, with the Backward decision equal to the conjunction of those results. Review and both Judges must accept before GradeGen begins. The task request remains authoritative: neither Design nor evidence mapping can add a hidden requirement, and a successful final state does not erase an explicit ordering violation.

An output that breaks its contract is retried by `@retry`. Producers (Design, Propose, GradeImplement) keep their session, so the rejected output and its error stay in their context; a Propose retry is also told its disposable world was reset. A Contrast case whose judged labels miss its target, or that never finishes, is repaired once the same way. Judges and auditors (Review, both Judges, GradeAudit) restart in a fresh session with the error and the full task, so a verdict is formed again rather than anchored on the rejected one.

After acceptance, GradeGen constructs independent positive and negative cases and audits a grader. QueryGen commits the judged reference's final state whether grading qualifies or fails, recording any grading failure as diagnostic evidence. Advance then materializes the next phase's external event. The reference is also the gold tool trajectory used by data export; there is no separate Solve stage.

`execute.execute_plan()` and `execute.replay_public_calls()` are the deterministic public-tool boundary. `scripts/gen/run_rollout.py` can replay saved reference calls without changing the lifecycle. Contrast case generation, evidence shaping, grader implementation, and grader audit live under `src/gen/grade_gen/`. Contrast runs one near-miss per Design check, each counting as negative coverage only for the check it targets, plus a heldout alternative and negative; cases run concurrently.

```text
query_gen/
├── run.py           # Construction, feedback routing, lifecycle commit, persistence
├── design.py        # State-independent TaskSpec
├── propose.py       # Public exploration and task/call/goal mapping
├── review.py        # Goal alignment review and feedback ownership
├── execute.py       # Public execution, replay, Forward and Backward Judges
├── query.py         # Task, Attempt, Turn, Scenario, and checkpoint loaders
├── prompts.py       # QueryGen prompt contracts
├── instructions.py  # Agent instruction builders
└── complexity.py    # Trajectory statistics
```
