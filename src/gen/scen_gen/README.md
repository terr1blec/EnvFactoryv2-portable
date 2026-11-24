# ScenGen

ScenGen creates personas, phase plans, and initial states within an available ecosystem.
[EcoGen](../eco_gen/README.md) owns ecosystem design, member construction and binding;
ScenGen calls its model-free selection interface.

## Execution flow

1. **Admission** — load the environment and ecosystem registries and check environment authoring compatibility. An eligible ecosystem must contain only available environments and fit the ecosystem member cap.
2. **Selection / Scheduling** — select one existing usable ecosystem for the whole batch. An explicit `ecosystem_name` selects that entry; otherwise sample ecosystems proportionally to current member count, then sample a target environment uniformly within the selected ecosystem. Previous scheduling attempts do not affect selection weights.
3. **Plan** — generate a persona, scenario background, and phases containing `at`, `event`, `situation`, and `envs`. The target environment must participate in the first phase's core work. Normally each phase focuses on 2–3 complementary systems, with concrete contributions and public information handoffs described in `situation`; more are allowed when the business needs them. New plans must open at least two environments when both the supplied scope and lifecycle cap allow two. A single-environment scope or cap of one still permits one. `envs` remains the cumulative available set: a later phase retains earlier environments and may introduce zero or one new member of the same ecosystem. Adjacent phases should change operational focus in response to a new external fact, without forcing a new environment or repeating work in every old system. The `event` is the public external fact; the private `situation` states which internal records it already updated, which work remains undone, and the realistic complications grounded in tool behavior that make that work need judgment. Plan sees each public tool's first description sentence for this. Phases stay on one business thread and never prescribe a task or solution. Optional search can inform domain realism.
4. **Seed** — generate complete database states for the first phase's environments from their schemas, public tool contracts, persona, opening event and situation. Seed sizes the world to the situation's work (an affected set in several treatment classes, a boundary case, look-alikes), makes every stated complication concrete field values, leaves the stated remaining work unfinished, and returns a `<manifest>` of planted complications with record paths that the host checks (a claim whose paths do not resolve is dropped and recorded in the receipt's `manifest_dropped`) and Design reads; Advance does the same for later phases within its edit permissions. `materialize_seed_states()` validates and materializes the proposal. Save the resulting state and receipt on the `Scenario`.
5. **QueryGen / Advance** — hand each successfully seeded lifecycle to QueryGen for task construction, execution, grading, and phase progression. When a later phase introduces environments, QueryGen calls ScenGen's Seed provider for their complete states; Advance handles changes to existing environments.
6. **Persistence** — preserve committed turns, dump stage logs, and write the batch summary, including failed or interrupted lifecycles. QueryGen owns task persistence and eligible SFT/RL exports.

`__init__.py` coordinates one lifecycle per batch. The production runner schedules
independent batches concurrently. Each lifecycle uses a subset of one ecosystem,
even when an environment belongs to several ecosystems.

Plan and Seed use the shared output-retry decorator with the configured retry budget. Both keep their producer session, so rejected output and validation feedback remain available for correction. Seed corrects a rejected state with a `<fix>` edit list against its last parsed `<seed>`, or resends a complete `<seed>`; the host repairs a comma lost at a line break and missing closing brackets before rejecting a seed as invalid JSON.

Seed receives every phase's event, situation, environments and progress, not only the current
opening. It prepares stable prerequisite identities and reference data needed by later events
without materializing those events, downstream work or hypothetical earlier user actions.
When seeding a newly entering environment, actual existing lifecycle state grounds its links.
Planner capability notes distinguish replacement of existing paths/subtrees from keyed upserts
at declared writable collections, including collections beneath broad prefixes. Broad object
replacement is not automatically rejected or advertised as undeclared upsert; protected paths,
schema and domain invariants still apply. Boundary summaries remain private provenance shared by
Design, Propose and Backward, with materialized readback settling narrative discrepancies.

The opening minimum and later-phase growth limit apply when accepting a newly generated Plan;
saved-task loading and resume keep their original phase scopes. The 2–3-system focus and
meaningful cross-system contributions are planning instructions, not proof of actual tool use.
Measure that from the generated reference traces; this change has not yet been sampled with a model.

## Ecosystem preparation

Use `run_ecogen.py` to design an ecosystem and build missing members (or `EcoGen.bind()`
to place unbound admitted environments in existing or newly created settings). These use
the independent `EcoGenConfig`. No queue file, threshold or flush option is required.
See [EcoGen](../eco_gen/README.md) for guidance, retries, binding and reports.

## Generation interface

Run from the repository root after configuring model credentials:

```bash
# Design an ecosystem and build its missing members (configure guidance in run.yaml).
python scripts/gen/run_ecogen.py

# Run Plan -> Seed -> QueryGen using maintained ecosystems and run.yaml settings.
python scripts/gen/run_gen.py

# Run with an isolated experiment YAML.
python scripts/gen/run_gen.py --config path/to/experiment.yaml
```

All scheduling, selection, library, model/runtime, and component settings live in
[`configs/gen/run.yaml`](../../../configs/gen/run.yaml); `run_gen.py` only takes
`--config` and `--resume PATH...`. A requested `scen_gen.ecosystem_name` that is
absent, too large, or contains unavailable members fails selection. New batches always
reuse existing ecosystems; `eco_gen.enable_envs_extension: true` opts into EcoGen's
assessment and missing-member construction (disabled by default, and never creates a
new ecosystem). Current workflow Grade admission still applies. Create new ecosystems
separately with `run_ecogen.py`.
Without `--resume`, `run_gen.py` starts with ScenGen and continues through QueryGen and
GradeGen. `--resume PATH...` runs serially, loads saved tasks or branches from saved phases,
and uses frozen bindings without ecosystem preparation or environment evolution.

Model, budget cap, timeout, retry, `max_concurrent_agent_runs`, `disable_web_tools`,
and `run_id` settings are configured in `shared` (or per-stage sections) of `run.yaml`;
provider keys, concrete model identifiers and base URLs remain in `.env`. Plan/Seed
An explicit `shared.run_id` must be a single filename component (no slash, backslash,
or NUL); it is preserved in initial batch status, plan, admissions, and evolution
records. Omitting it keeps one generated identifier for the process, independently
of any explicitly named runs. Resuming with a different configured id retains the
previous invocation in `run.json`'s `attempts`.
`agent_settings` live under `scen_gen` in `run.yaml`. The
[component inventory](../README.md#parameter-inventory-by-component) documents runner
bindings and conditional component policy separately from shared tuning.

Programmatic callers supply all three stage configurations:

```python
from pathlib import Path

from src.gen.scen_gen import ScenGen

gen = ScenGen(scen_config, query_config, grade_config, batch_folder=Path("tasks/<batch_id>"))
chains = await gen.gen()  # List[QueryGenContext], including failed chains
summary = gen.last_batch_summary
```

Settings live in `scen_gen`, `library`, and `shared` of [run.yaml](../../../configs/gen/run.yaml).
A batch folder holds exactly one lifecycle; the shipped configuration allows at most 3 phases,
with separate caps of 16 members per ecosystem and 8 distinct environments per lifecycle. These caps
do not require every member to participate. `agent_settings.plan` and
`agent_settings.seed` control production agents; ecosystem agents belong to `eco_gen`.

The batch summary is merged into the batch folder's `run.json`; the same folder ([layout](../query_gen/README.md#saved-tasks)) holds the Plan, status, environment snapshots and every stage's logs, including for a lifecycle that fails before its Plan is accepted. The summary saves target environments, chain outcomes, errors, and artifact paths. Scheduling attempts are recorded before model work, so failed attempts count too; they are not evidence of successful tool use. Inspect `lifecycles_completed`, `valid_tasks`, and `qualified_graders` separately. Task folders and exports follow QueryGen's configuration.

## File structure

```text
scen_gen/
├── __init__.py       # ScenGen, config/context, selection, Plan, Seed, and batch persistence
└── prompts.py        # Plan and Seed prompt templates
```

Seed validation is implemented in `src/tools/world_author.py`. Later task execution and phase progression are coordinated by `src/gen/query_gen/run.py`; see the [QueryGen module guide](../query_gen/README.md).
