# ScenGen

ScenGen creates personas, phase plans, and initial environment states within a maintained ecosystem. Ecosystem maintenance is a separate entry point; neither flow generates environment implementations.

## Execution flow

1. **Admission** — load the environment and ecosystem registries and check environment authoring compatibility. An eligible ecosystem must contain only available environments and fit the ecosystem member cap.
2. **Selection / Scheduling** — select one ecosystem for the whole batch. An explicit `ecosystem_name` selects that existing entry; otherwise, pick an environment with the fewest recorded scheduling attempts and then an ecosystem containing it. Assign each lifecycle a target environment within the selected ecosystem.
3. **Plan** — generate a persona, scenario background, and phases containing `at`, `event`, `situation`, and `envs`. The target environment must participate in the first phase's core work. Normally each phase focuses on 2–3 complementary systems, with concrete contributions and public information handoffs described in `situation`; more are allowed when the business needs them. New plans must open at least two environments when both the supplied scope and lifecycle cap allow two. A single-environment scope or cap of one still permits one. `envs` remains the cumulative available set: a later phase retains earlier environments and may introduce zero or one new member of the same ecosystem. Adjacent phases should change operational focus in response to a new external fact, without forcing a new environment or repeating work in every old system. The `event` is the public external fact; the private `situation` states which internal records it already updated, which work remains undone, and the realistic complications grounded in tool behavior that make that work need judgment. Plan sees each public tool's first description sentence for this. Phases stay on one business thread and never prescribe a task or solution. Optional search can inform domain realism.
4. **Seed** — generate complete database states for the first phase's environments from their schemas, public tool contracts, persona, opening event and situation. Seed sizes the world to the situation's work (an affected set in several treatment classes, a boundary case, look-alikes), makes every stated complication concrete field values, leaves the stated remaining work unfinished, and returns a `<manifest>` of planted complications with record paths that the host checks (a claim whose paths do not resolve is dropped and recorded in the receipt's `manifest_dropped`) and Design reads; Advance does the same for later phases within its edit permissions. `materialize_seed_states()` validates and materializes the proposal. Save the resulting state and receipt on the `Scenario`.
5. **QueryGen / Advance** — hand each successfully seeded lifecycle to QueryGen for task construction, execution, grading, and phase progression. When a later phase introduces environments, QueryGen calls ScenGen's Seed provider for their complete states; Advance handles changes to existing environments.
6. **Persistence** — preserve committed turns, dump stage logs, and write the batch summary, including failed or interrupted lifecycles. QueryGen owns task persistence and eligible SFT/RL exports.

`__init__.py` coordinates the batch. Plan, Seed, and QueryGen run concurrently across independent lifecycles within their respective stages; a failed chain does not prevent successful peers from continuing. Each lifecycle uses a subset of one ecosystem, even when an environment belongs to several ecosystems.

Plan and Seed use the shared output-retry decorator with the configured retry budget. Both keep their producer session, so rejected output and validation feedback remain available for correction. Seed corrects a rejected state with a `<fix>` edit list against its last parsed `<seed>`, or resends a complete `<seed>`; the host repairs a comma lost at a line break and missing closing brackets before rejecting a seed as invalid JSON. Ecosystem matching and batch planning use fresh sessions for output retries.

The opening minimum and later-phase growth limit apply when accepting a newly generated Plan;
saved-task loading and resume keep their original phase scopes. The 2–3-system focus and
meaningful cross-system contributions are planning instructions, not proof of actual tool use.
Measure that from the generated reference traces; this change has not yet been sampled with a model.

## Ecosystem maintenance

`EcosystemGen` shares `ScenGenConfig` but runs independently of persona, Seed, and task generation:

1. **Match** — for each available environment, consider all eligible ecosystems not already checked and not already containing it. One model call can return several matches. Each match may add only that environment and must preserve existing members and their responsibilities.
2. **Queue** — retain environments with no usable membership in `pending`, with reasons. Save completed environment/ecosystem decisions in `checked_ecosystems` so repeated runs skip those pairs.
3. **Batch planning** — when the queue reaches the configured threshold and differs from `last_planned`, plan the whole queue together. New ecosystems may reuse already-covered environments; every pending environment must be included or explicitly left in `remaining`.
4. **Backfill** — after new ecosystems are saved, check all available environments against the new circles, including environments already covered elsewhere. Persist assignments and queue state after each decision so another run can continue unfinished matching.

`--flush` forces planning of a nonempty queue even below the threshold or unchanged since its last planning. It does not clear previous pair decisions. Changes to an existing ecosystem's description alone do not trigger rematching.

The registry maps ecosystem names to `description`, `keywords`, and an `environments` mapping of names to responsibilities. Membership can overlap and does not imply shared state, automatic API integration, or one persona's access to every member. The current mechanism does not automatically merge ecosystems or enforce a minimum member count. Run one maintenance writer at a time.

## Generation interface

Run from the repository root after configuring model credentials:

```bash
# Maintain ecosystem membership after adding environments.
python scripts/gen/run_ecosystemgen.py

# Explicitly plan the remaining queue.
python scripts/gen/run_ecosystemgen.py --flush

# Run Plan -> Seed -> QueryGen using maintained ecosystems.
python scripts/gen/run_gen.py

# Run with a reproducible scheduling seed.
SCENGEN_SEED=30 python scripts/gen/run_gen.py
```

The production entry point also accepts `ECOSYSTEM_NAME`, `ECOSYSTEM_CONFIG_PATH`, and `ENVIRONMENT_CONFIG_PATH` environment overrides. A requested ecosystem that is absent, too large, or contains unavailable members fails selection; production does not implicitly create or shrink it. `run_gen.py` (with an empty `CKPT_PATHS`) runs `run_scengen()` and continues through QueryGen and GradeGen, rather than stopping after Seed.

The maintenance CLI accepts `--config`, `--environment-config`, `--ecosystem-config`, `--pending-file`, `--log-folder`, and `--threshold`. See its `--help` for details. Model setup and production overrides are described in the [generation guide](../README.md).

Programmatic callers supply all three stage configurations:

```python
from pathlib import Path

from src.gen.scen_gen import ScenGen

gen = ScenGen(scen_config, query_config, grade_config, batch_folder=Path("tasks/<batch_id>"))
chains = await gen.gen()  # List[QueryGenContext], including failed chains
summary = gen.last_batch_summary
```

Settings live in [scen_gen.yaml](../../../configs/gen/scen_gen.yaml). A batch folder holds exactly one lifecycle; the shipped configuration allows at most 2 phases, a queue threshold of 8, and separate caps of 16 members per ecosystem and 8 distinct environments per lifecycle. These caps do not require every member to participate. `ecosystem_model` controls maintenance; `plan_model` and `seed_model` control production.

Maintenance writes model logs and `maintenance_<id>.json` reports under `log_v5/EcosystemGen/`, with membership in `configs/ecosystem_config.json` and queue/check history in `configs/ecosystem_pending.json`. Pending environments are an explicit outcome; the CLI reports admission exclusions or API/validation failures as errors.

The batch summary is merged into the batch folder's `run.json`; the same folder ([layout](../query_gen/README.md#saved-tasks)) holds the Plan, status, environment snapshots and every stage's logs, including for a lifecycle that fails before its Plan is accepted. The summary saves target environments, chain outcomes, errors, and artifact paths. Scheduling attempts are recorded before model work, so failed attempts count too; they are not evidence of successful tool use. Inspect `lifecycles_completed`, `valid_tasks`, and `qualified_graders` separately. Task folders and exports follow QueryGen's configuration.

## File structure

```text
scen_gen/
├── __init__.py       # ScenGen, config/context, selection, Plan, Seed, and batch persistence
├── ecosystem_gen.py  # Multi-ecosystem matching, queue planning, and backfill orchestration
├── ecosystem.py      # Registry validation/storage, queue loading, and scheduling helpers
├── prompts.py        # Ecosystem, Plan, and Seed prompt templates
└── instructions.py   # Dynamic Plan instructions and phase/environment limits
```

Seed validation is implemented in `src/tools/world_author.py`. Later task execution and phase progression are coordinated by `src/gen/query_gen/run.py`; see the [QueryGen module guide](../query_gen/README.md).
