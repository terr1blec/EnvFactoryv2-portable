# Running generation

Run commands from the repository root. Installation and training entry points are in the [repository README](../../README.md).

## Configure models

[configs/gen/gen.yaml](../../configs/gen/gen.yaml) contains shared model,
transport and retry settings. Stage YAMLs contain only overrides; other
controls use their Python dataclass defaults. Values resolve as Python defaults →
`gen.yaml` → stage YAML → `GEN_*` environment → caller overrides. A custom YAML
without a sibling `gen.yaml` remains self-contained.

`model` selects a provider alias from [the mapping](../utils/mapping.py).
`agent_settings` belongs in the corresponding stage YAML and can override
`model`, `effort` and `max_tokens` per agent. Entries merge per field:

```yaml
agent_settings:
  design: {model: deepseek, effort: high, max_tokens: 32768}
```

Unknown fields and agent names fail validation. Unlisted agents inherit
`reasoning_effort` and `max_tokens`; EnvGen Code/Judge retain their distinct
262144/65536 default budgets. `effort_cap` and `max_tokens_cap` apply to all agents,
including overrides.

The shared config uses `model: deepseek`. Configure
`DEEPSEEK_MODEL`, `DEEPSEEK_API_KEY` and `DEEPSEEK_BASE_URL` in `.env`. Use a LiteLLM
identifier with its provider prefix. Launch variables take precedence over `.env`.
Run `.venv/bin/python scripts/gen/run_gen.py`.

For the internal gateway, set `model: internal` in `gen.yaml` and `INTERNAL_MODEL_ID`
in `.env`, then run `.venv/bin/python scripts/gen/run_gen_internal.py`. The launcher
uses the host gateway in the sibling `benchmark` checkout (`BENCHMARK_ROOT`
overrides its path) and injects temporary credentials into the process.
For `internal/gpt-6.1-sol` and `internal/DeepSeek-V4-Pro`, also set
`GEN_EFFORT_CAP=high`: these gateway models reject the `max` effort used by some
shipped agents. This override is only needed for that launch.

`model_family: Native` passes function schemas through Chat Completions `tools`;
SDK callbacks dispatch calls to ToolManager. GPT/Responses families use the same
adapter over the Responses API. The host owns tool-round budgets, isolated worlds
and replay evidence. `DeepSeek-V4` remains available for raw DSML text endpoints.
Unknown native tool names return an error to the model for correction within the
existing turn limits.

`output_max_retries` limits output-contract retries; `max_sdk_turns` limits turns
within one SDK run. `max_interaction_steps` limits host interaction rounds, while
`max_plan_calls` limits public calls in the final reference plan. QueryGen may allow
one additional in-place repair beyond `max_repairs` for a fixable failure.
`max_evidence_item_chars` bounds rendered evidence; `max_tool_result_chars` bounds
live tool results. `max_history_chars` triggers session compaction. Zero disables
the last two limits. Compaction preserves user instructions and the latest tool
results; native reasoning, calls and results from older rounds are evicted together
when needed, leaving a short list of the evicted calls so writes are not repeated.
An oversized latest round stays intact and logs a budget warning.

## Generate tasks from an existing ecosystem

```bash
ECOSYSTEM_NAME=SocialPlatformOperationsCompany \
ECOSYSTEM_CONFIG_PATH=configs/ecosystem_config.json \
.venv/bin/python scripts/gen/run_gen.py
```

With its default empty `CKPT_PATHS`,
`run_gen.py` runs ScenGen → QueryGen → GradeGen
on maintained environments. When enabled, EnvGen evolves the shared environments
after each lifecycle; EcoGen creates ecosystems and builds their missing members separately.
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

Every entry point (run_gen, run_envgen, run_ecogen, bind_eco_env, resume_gradegen) also reads serving
overrides through `Gen.load_config`: `GEN_MODEL`, `GEN_MODEL_FAMILY`, `GEN_FREQUENCY_PENALTY`,
`GEN_PRESENCE_PENALTY`, `GEN_MAX_TOKENS_CAP` and `GEN_MAX_CONCURRENT_REQUESTS`. Set
`GEN_DISABLE_WEB_TOOLS=1` on a cluster without internet; web tools are also off without
`ANYSEARCH_API_KEY`.

The existing `GEN_MAX_CONCURRENT_REQUESTS` launch variable overrides
`max_concurrent_agent_runs`; it limits agent runs per instance, not process-wide
HTTP requests. Lifecycle count and parallel scheduling remain entry-point controls
(`GEN_NUM_BATCHES` and `GEN_BATCHES_PER_ROUND`), separate from stage configuration.

The shipped entry point schedules one lifecycle with a rolling-pool capacity of three;
each lifecycle has at most three phases.
`run_gen.py` with an empty `CKPT_PATHS` runs ScenGen and continues through
task generation and grading. To resume standalone QueryGen runs, set `CKPT_PATHS`
in [run_gen.py](../../scripts/gen/run_gen.py) to task folders: a task continues in place,
a phase folder starts a new task branched from that phase.

## Develop environments and maintain membership

```bash
python scripts/gen/run_ecogen.py --ecosystem-guidance "A university and its regular partners"
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --max-env-retries 1
python scripts/gen/run_envgen.py --environment-guidance "A payroll office" --num-envs 1
python scripts/gen/bind_eco_env.py
```

`ecosystem_guidance` describes the shared setting; `environment_guidance` describes
the desired environment. EcoGen passes both the ecosystem brief and environment guidance
to each member build. `max_env_retries: 1` allows one extra full attempt after failure.
Resume missing builds by ecosystem name. Binding handles currently unbound admitted
environments immediately, creating settings for those that fit no existing ecosystem.
It derives unfinished work from the registries; there is no threshold, flush, or pending file.
See [EcoGen](eco_gen/README.md) and [EnvGen](env_gen/README.md) for config and API details.

EnvGen also evolves existing environments. `run_gen.py` evolves after each lifecycle when
`evolve: true` in `configs/gen/env_gen.yaml`; offline use `--evolve` or `--requests`:

```bash
python scripts/gen/run_envgen.py --evolve tasks/<batch_a> tasks/<batch_b> --dry-run
python scripts/gen/run_envgen.py --requests tasks   # build systems evolution requested
```

See [evolution](env_gen/EVOLVE.md) for actions (repair, clarify, extend, request, decompose),
validation and publication. One critique proposes up to `max_evolve_actions` (default 3)
edits, at most one per environment, which are validated and published in parallel. Failed
validation can feed back for `max_evolve_repairs` corrections (default 1); other actions are unaffected.

The five evolution actions are `repair`, `clarify`, `extend`, `request`, and `decompose`.
In publish mode, `request` runs EnvGen to build and admit the missing system, then run_gen
delegates binding to EcoGen. An admitted system without a suitable setting receives a
new ecosystem. This does not change existing task snapshots. Read-only evolution modes
do not build requested systems.

These are separate development and maintenance commands. Ecosystem membership
can overlap; it does not imply shared mutable state or automatic API integration.
See [EcoGen](eco_gen/README.md) for admission, membership caps, persistence, and CLI overrides.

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
python -m pytest -q tests/test_query_gen_construction.py tests/test_ecosystem_binding.py
```

These checks cover construction and qualification safeguards. Assess live agent
performance from the actual traces and report the scope of any reproduced defect.
