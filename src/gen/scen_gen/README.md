# ScenGen

ScenGen creates personas, phase plans, and initial states within an available ecosystem.
[EcoGen](../eco_gen/README.md) owns ecosystem design, member construction and binding;
ScenGen calls its model-free selection interface.

## Execution flow

1. **Admission** — load the environment and ecosystem registries and check environment authoring compatibility. An eligible ecosystem must contain only available environments and fit the ecosystem member cap.
2. **Selection / Scheduling** — select one ecosystem for the whole batch. An explicit `ecosystem_name` selects that existing entry; otherwise, pick an environment with the fewest recorded scheduling attempts and then an ecosystem containing it. Assign each lifecycle a target environment within the selected ecosystem.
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

## Goal diversity

Goal diversity is enabled by default. The five kinds are `audit_correct`,
`retrieve_explain`, `conditional_decision`, `plan_schedule`, and `create_build`.
[Planner prompts](<prompts.py>) define each kind with positive and negative examples.
They describe supported work opportunities, not an exact task, answer, or tool sequence.

Each kind has a default weight of 20. Equal weights are a conservative neutral correction
because there is no evidence that one kind deserves preference. They are target shares of
scheduled opening phases, not a claim about successful tasks or later-phase distributions.
The runner resolves the entire sequence before concurrent batches start. Largest-remainder
integer allocation assigns exactly `num_batches` slots. A seeded shuffle breaks remainder
ties and orders the slots. Zero-weight kinds receive no slots. Small runs need not contain
every kind. Failed batches do not cause quota retries or replacement attempts.

The scheduler accepts these options:

```bash
python scripts/gen/run_gen.py --num-batches 25 --seed 30
python scripts/gen/run_gen.py --no-goal-diversity
python scripts/gen/run_gen.py --goal-weights '{"audit_correct":10,"retrieve_explain":30,"conditional_decision":20,"plan_schedule":20,"create_build":20}'
```

`ScenGenConfig.goal_diversity_enabled` and `goal_weights` provide the same settings for
programmatic callers. Weights must name all five kinds, be nonnegative integers bounded
by 100, and sum to 1 through 100. Direct ScenGen calls use the same allocator for one slot.
Without a seed, the scheduler samples one seed once and persists it for replay.

The batch run metadata and accepted plan contain `goal_schedule` with `enabled`,
`goal_kind`, `seed`, zero-based `index`, `count`, `weights`, and `policy`.
The policy is `opening_phase`. The opening phase must support the assigned kind.
Later phases may choose any registry kind so a lifecycle can change operational focus.
No quota adds generation attempts or changes admission, grading, or call budgets.

Every fresh enabled phase declares `goal_kind` and `goal_dependencies`, a mapping of
exact environment names to concrete reasons why the goal needs their public evidence or
actions. Dependencies must be within that phase's cumulative `envs`, with at least
`min(2, len(envs))` true core systems. They need not include all cumulative systems.
For example, `{"Dispatch": "departure evidence", "Incidents": "cause and impact evidence"}`
can support a read-only explanation without an artificial write.
The shared ladder renderer exposes these fields to task authors. Lifecycle persistence
retains them. Old checkpoints load with `goal_kind=null` and `goal_dependencies={}`.
Legacy schema-only planner fixtures without an assigned schedule remain supported.

[Dependency validation](<../query_gen/goal_dependencies.py>) checks only the executed
reference after existing proposal choice validation succeeds. It requires matching,
non-error public call results from a successfully executed reference. Exploration,
proposed-only calls, failed executions, and unused cumulative systems do not satisfy a
declaration. Missing dependencies enter the existing lightweight proposal repair path,
with its existing retry and call limits. Successful validation saves the exact-name
`goal_dependency_use` receipt with `declared`, `used`, and `missing` lists.
Tool usage does not prove semantic necessity. Authors still must avoid redundant reads,
artificial writes, and unnecessary `$from` edges.

The quality report reads saved metadata and usage receipts. It does not infer or
reclassify goals. Absent metadata, including old and pending phases, stays unknown.
No telemetry definitions change.

Run the offline suite from the repository root with Python 3.12:

```bash
python3.12 -m pytest tests/
```

## Ecosystem preparation

Use `run_ecogen.py` to design an ecosystem and build missing members, or `bind_eco_env.py`
to place unbound admitted environments in existing or newly created settings. These use
the independent `EcoGenConfig`. No queue file, threshold or flush option is required.
See [EcoGen](../eco_gen/README.md) for guidance, retries, binding and reports.

## Generation interface

Run from the repository root after configuring model credentials:

```bash
# Design an ecosystem and build its missing members.
python scripts/gen/run_ecogen.py --ecosystem-guidance "A university community"

# Bind unbound environments after adding them.
python scripts/gen/bind_eco_env.py

# Run Plan -> Seed -> QueryGen using maintained ecosystems.
python scripts/gen/run_gen.py

# Run with a reproducible scheduling seed.
python scripts/gen/run_gen.py --seed 30
```

The production entry point accepts `--ecosystem NAME`, `--ecosystem-config PATH` and
`--environment-config PATH`. A requested ecosystem that is absent, too large, or
contains unavailable members fails selection. To build a new ecosystem before sampling,
use `--ecosystem-probability` instead of a fixed name. Without `--resume`, `run_gen.py`
starts with ScenGen and continues through QueryGen and GradeGen. `--resume PATH...`
loads saved tasks or branches from saved phases.

Model setup and production overrides are described in the [generation guide](../README.md).

Programmatic callers supply all three stage configurations:

```python
from pathlib import Path

from src.gen.scen_gen import ScenGen

gen = ScenGen(scen_config, query_config, grade_config, batch_folder=Path("tasks/<batch_id>"))
chains = await gen.gen()  # List[QueryGenContext], including failed chains
summary = gen.last_batch_summary
```

Settings live in [configs/gen/gen.yaml](../../../configs/gen/gen.yaml) under `scen_gen`. A batch folder holds
exactly one lifecycle; the shipped configuration allows at most 3 phases, with separate
caps of 16 members per ecosystem and 8 distinct environments per lifecycle. These caps
do not require every member to participate. `agent_settings.plan` and
`agent_settings.seed` control production agents; ecosystem agents belong to EcoGen config.

The batch summary is merged into the batch folder's `run.json`; the same folder ([layout](../query_gen/README.md#saved-tasks)) holds the Plan, status, environment snapshots and every stage's logs, including for a lifecycle that fails before its Plan is accepted. The summary saves target environments, chain outcomes, errors, and artifact paths. Scheduling attempts are recorded before model work, so failed attempts count too; they are not evidence of successful tool use. Inspect `lifecycles_completed`, `valid_tasks`, and `qualified_graders` separately. Task folders and exports follow QueryGen's configuration.

## File structure

```text
scen_gen/
├── __init__.py       # ScenGen, config/context, selection, Plan, Seed, and batch persistence
└── prompts.py        # Plan and Seed prompt templates
```

Seed validation is implemented in `src/tools/world_author.py`. Later task execution and phase progression are coordinated by `src/gen/query_gen/run.py`; see the [QueryGen module guide](../query_gen/README.md).
