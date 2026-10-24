# Running generation

Run commands from the repository root. Installation and training entry points are in the [repository README](../../README.md).

## Configure models

Stage settings are in [configs/gen](../../configs/gen/). Each role chooses a provider
alias, which [the provider mapping](../../src/utils/mapping.py) resolves to environment
variables. The shipped generation configs use `deepseek`: set `DEEPSEEK_MODEL`,
`DEEPSEEK_API_KEY`, and `DEEPSEEK_BASE_URL` in `.env` or the launch environment.
The pipeline loads `.env`; existing launch variables take precedence.

Use a LiteLLM model identifier with its provider prefix, such as
`deepseek/<model-name-supported-by-your-endpoint>`. A bare name such as
`deepseek-flash` failed routing in the September 30 run before any model call.
Choose the actual model for your endpoint; a name in an old report is not a
current model recommendation. Keep credentials out of commands and reports.

Reasoning effort (`none|low|high|max`) and completion caps are set per agent in each
stage's `agent_settings`; agents not listed use `reasoning_effort` and `max_tokens`.

## Generate tasks from an existing ecosystem

```bash
ECOSYSTEM_NAME=SocialPlatformOperationsCompany \
ECOSYSTEM_CONFIG_PATH=configs/ecosystem_config.json \
python scripts/gen/run_gen.py
```

With its default empty `CKPT_PATHS`, `run_gen.py` runs ScenGen → QueryGen → GradeGen
on maintained environments. It does **not** run EnvGen or create an ecosystem.
Leaving `ECOSYSTEM_NAME` unset selects an existing ecosystem using scheduling
counts. An unavailable or unknown requested ecosystem fails selection.

The maintained library uses `configs/environment_config.json` and
`configs/ecosystem_config.json`. Keep these as the canonical registries instead of
creating versioned or per-run config copies. Saved task folders own their frozen
environment bindings, so library updates do not change previous tasks. Historical
registry snapshots belong in dated documentation archives. An ecosystem is a shared
setting with independent operator roles; a lifecycle need not use every member.

Plan normally builds each phase's core work around 2–3 complementary systems. A new Plan
must open at least two environments when its supplied scope and lifecycle cap allow two;
one remains valid for a single-system scope or cap of one. Phase `envs` is cumulative:
later phases may retain the same set or add at most one system. Their new events should
change the operational focus and make cross-system contributions explicit, rather than
adding unused systems. Actual multi-environment use still needs validation from generated traces.

| Override | Purpose |
|---|---|
| `ECOSYSTEM_NAME` | Select an existing registry entry |
| `ECOSYSTEM_CONFIG_PATH` | Select the ecosystem registry |
| `ENVIRONMENT_CONFIG_PATH` | Select the environment registry for ScenGen and QueryGen |
| `SCENGEN_SEED` | Set the scheduling seed; model outputs remain stochastic |
| `SCENGEN_MAX_PHASES` | Set the maximum phase count; plans may use fewer phases |

Every entry point (run_gen, run_envgen, run_ecosystemgen, resume_gradegen) also reads serving
overrides through `Gen.load_config`: `GEN_MODEL_FAMILY`, `GEN_FREQUENCY_PENALTY`,
`GEN_PRESENCE_PENALTY`, `GEN_MAX_TOKENS_CAP` and `GEN_MAX_CONCURRENT_REQUESTS`. Set
`GEN_DISABLE_WEB_TOOLS=1` on a cluster without internet; web tools are also off without
`ANYSEARCH_API_KEY`.

The shipped entry point schedules one lifecycle with a rolling-pool capacity of three;
each lifecycle has at most two phases.
`run_gen.py` with an empty `CKPT_PATHS` runs ScenGen and continues through
task generation and grading. To resume standalone QueryGen runs, set `CKPT_PATHS`
in [run_gen.py](../../scripts/gen/run_gen.py) to task folders: a task continues in place,
a phase folder starts a new task branched from that phase.

## Develop environments and maintain membership

```bash
python scripts/gen/run_envgen.py --num-envs 1 --concurrency 1
python scripts/gen/run_ecosystemgen.py
# Explicitly plan a pending queue below the threshold or already planned unchanged.
python scripts/gen/run_ecosystemgen.py --flush
```

EnvGen also evolves existing environments. `run_gen.py` evolves after each lifecycle when
`evolve: true` in `configs/gen/env_gen.yaml`; offline use `--evolve` or `--requests`:

```bash
python scripts/gen/run_envgen.py --evolve tasks/<batch_a> tasks/<batch_b> --dry-run
python scripts/gen/run_envgen.py --requests tasks   # build systems evolution requested
```

See [evolution](env_gen/EVOLVE.md) for actions (repair, clarify, extend, request, decompose),
validation and publication.

The five evolution actions are `repair`, `clarify`, `extend`, `request`, and `decompose`.
In publish mode, `request` runs EnvGen to build and admit the missing system, then run_gen
matches it to existing ecosystems. An admitted system without a suitable setting stays
in the maintenance queue. This does not change existing task snapshots or run initial
environment or ecosystem generation. Read-only evolution modes do not build requested systems.

These are separate development and maintenance commands. Ecosystem membership
can overlap; it does not imply shared mutable state or automatic API integration.
See [ScenGen](../../src/gen/scen_gen/README.md#ecosystem-maintenance) for admission,
queue handling, membership caps, persistence, and CLI overrides.

## Replay and debug

Replay the saved reference on its frozen opening state:

```bash
python scripts/gen/run_rollout.py --checkpoint tasks/<task_name>/phase_1 --task 1
```

This executes calls without advancing the lifecycle or running judges. Its
`audited: false` result and exit status do not establish task success.
A phase folder selects its scenario and turn (`--scenario` / `--turn` select within a whole task).
`--task` indexes the turn's candidates, rejected drafts included; the selected one is `best_task.candidate_index`.

Rebuild the Contrast packet and rerun GradeGen for every valid committed task of saved runs:

```bash
python scripts/gen/resume_gradegen.py --batch tasks/<batch_id>/run.json --tag <name>
python scripts/gen/resume_gradegen.py tasks/<task_name> --only 0:1
python scripts/gen/resume_gradegen.py tasks/<task_name>/phase_1 --keep-cases
```

This is the fast GradeGen iteration loop: no Design, Propose or lifecycle work runs.
`--keep-cases` reuses the task's saved Contrast cases and reruns only Grade and Audit.
Logs and `summary.json` (qualification, case executors, findings and cost by agent)
go to `log_v5/GradeGenResume/<tag>/`; task folders remain unchanged.
The default concurrency is two (`--concurrency` overrides it). The summary updates
after each task and separates completed qualification from provider errors and tasks
not started after balance exhaustion.

## Read results

Default production paths come from the stage YAML files:

| Artifact | Default location |
|---|---|
| One planned lifecycle: Plan, resume state, environment snapshot, agent logs, phases | `tasks/<task_name>/` ([layout](query_gen/README.md#saved-tasks)) |
| Batch accounting and provenance | `tasks/<batch_id>/run.json` |
| GradeGen resume experiments | `log_v5/GradeGenResume/<tag>/` |
| SFT and RL exports | written explicitly by `process_data.py` |

Use `run.json`'s chain IDs and artifact paths to collect one cohort.
During a run, inspect console milestones and `tasks/<batch_id>/logs/*/in_progress/`; the batch
summary in `run.json` is written at scheduling and completion, so its initial zero counts are
not a live progress meter. Inspect the final process exit status and final summary.

Count `lifecycles_completed`, `valid_tasks`, and `qualified_graders` separately.
QueryGen can commit a valid task whose grader failed, and a completed lifecycle
can have no qualified grader. A qualified grader passed its available evidence
gates; this does not prove full reward fidelity. The selected valid reference advances
the lifecycle regardless of grader qualification; no solver runs during generation.
Graders read tool use and final state only, never the final reply.

Focused offline regression checks:

```bash
python -m pytest -q tests/test_query_gen_construction.py tests/test_ecosystem_maintenance.py
```

These checks cover construction and qualification safeguards. Assess live agent
performance from the actual traces and report the scope of any reproduced defect.
