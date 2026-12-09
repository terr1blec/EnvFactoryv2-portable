# Running generation

Run commands from the repository root. Installation and training entry points are in the [repository README](../../README.md).

## Configure models

[`configs/gen/run.yaml`](../../configs/gen/run.yaml) is the single configuration source for
shared model/transport defaults, shared library paths, batch runner scheduling, and every
generation component (`scen_gen`, `eco_gen`, `env_gen`, `query_gen`, `grade_gen`).
Values resolve as Python dataclass defaults → `shared` → `library` → component section →
caller bindings (`Gen.load_config` keyword overrides, such as frozen checkpoint registries).
Generation tuning no longer reads `GEN_*` launch variables or per-parameter CLI flags;
provider credentials and machine-local gateway endpoints remain in `.env`.

`model` selects a provider alias from [the mapping](../utils/mapping.py).
`agent_settings` belongs in the corresponding component section (`scen_gen`, `eco_gen`,
`env_gen`, `query_gen`, or `grade_gen`) and can override `model`, `effort` and `max_tokens`
per agent. Entries merge per field:

```yaml
query_gen:
  agent_settings:
    design: {model: deepseek, effort: high, max_tokens: 32768}
```

Unknown sections, unknown fields, and unknown agent names fail validation. Unlisted agents
inherit `reasoning_effort` and `max_tokens`; EnvGen Code retains a 262144 default budget
and its interactive Judge uses 16384. `effort_cap` and `max_tokens_cap` apply to all
agents, including overrides.


The shared config uses `model: deepseek`. Configure
`DEEPSEEK_MODEL`, `DEEPSEEK_API_KEY` and `DEEPSEEK_BASE_URL` in `.env`. Use a LiteLLM
identifier with its provider prefix. Launch variables take precedence over `.env`.
Run `.venv/bin/python scripts/gen/run_gen.py`.

On HPC4, select `deepseek-hpc4` for the cluster's DeepSeek Flash gateway.
The HPC4 checkout links `.env` to `../deepseek/.env`. Set `HPC4_DEEPSEEK_BASE_URL`
to the relay's `/internal/v1` URL, `HPC4_DEEPSEEK_MODEL=openai/internal/deepseek-v4.1-flash`,
and supply `DS_API_KEY`. With `api_mode: chat_completions`, LiteLLM uses the `openai/` provider prefix
and sends `internal/deepseek-v4.1-flash` to the relay. The request cap is 131,072 tokens.

```bash
# Copy configs/gen/run.yaml to an experiment file, customize it, and pass --config.
.venv/bin/python scripts/gen/run_gen.py --config path/to/experiment.yaml
```

Generation selects a provider with `model` and an API with `api_mode`:
`chat_completions` (default) or `responses`. The same structured SDK function tools
are registered in either API's `tools` field; no model-specific function-calling
markup is injected into system instructions. SDK callbacks dispatch to ToolManager,
and the SDK owns native reasoning replay. The host pauses after each batch and owns
tool-round budgets, isolated worlds and full replay evidence. Calls within a batch
execute in source order, with function-tool concurrency fixed at one.

Raw Slime and local evaluation remain separate: select their textual parser with
`tool_format` and render tool schemas through the official tokenizer's tool support.
MiMo is not a Qwen-equivalent full-history replay format. DeepSeek raw rendering
requires its official encoder; do not substitute hand-written DSML templates.
Unknown native tool names return an error to the model for correction within the
existing turn limits.
Public-tool dispatch verifies registered names and validates the JSON object before
opening a world. Invalid arguments remain controller observations and participate in
the same repetition fuse as successful calls, so corrected trajectories replay exactly.
Chat Completions requests explicitly declare identity request/response encoding. This matches
the plain JSON transport and avoids gateway gzip-decoder failures; model selection and retry
budgets are unchanged.


`output_max_retries` limits output-contract retries; `max_sdk_turns` limits turns
within one SDK run. `max_interaction_steps` limits host interaction rounds, while
`max_plan_calls` limits public calls in the final reference plan. QueryGen may allow
one additional in-place repair beyond `max_repairs` for a fixable failure.
Each request's effective total timeout is at least the selected agent's `max_tokens / 15`
seconds; the SDK transport and outer guard use that same deadline. `idle_timeout`
separately limits silence between streamed chunks.
`max_evidence_item_chars` bounds rendered evidence; `max_tool_result_chars` bounds
live tool results. `max_history_chars` triggers session compaction. Zero disables
the last two limits. Compaction preserves user instructions and the latest tool
results; native reasoning, calls and results from older rounds are evicted together
when needed, leaving a short list of the evicted calls so writes are not repeated.
An oversized latest round stays intact and logs a budget warning.

### Fidelity and construction safeguards

Bound graders retain exact business values and ordered tool-event evidence. Propose's field
lint includes supplied identities, nulls and nested children; Review and native challenges own
semantic subject/field coverage. Generated unchosen values are not automatic obligations.
Review ledger semantic gaps return to Propose rather than aborting as infrastructure errors.
Supported current-version, split-correction and discarded-draft alternatives must fit the
actual bindings; no blanket status exemptions or reference-allocation pins are introduced.

Opening binding paths are checked inside Propose's existing output retry, before reference
execution. Task evolution inherits unnamed bindings before execution and judging. Review routes
children needing changes to those frozen bindings back to Design, retaining the parent; request
wording and stale quote repairs remain possible. Review/Forward reject broken candidates before
expensive Backward/no-op runs; viable candidates retain every judge.
Seed sees the complete lifecycle requirements, and task authors/judges share phase materialization
context without treating it as public solver evidence. Planning distinguishes replacement from
declared keyed upsert. Audit preflights direct edits before execution. A final-source
direct plan that cannot execute before judging may receive one accounted replacement
per bound implementation; failed labels, duplicate cases and replay failures receive
none. No extra model agent or evidence mode is added.


## Generate tasks

```bash
# Run with default configs/gen/run.yaml
.venv/bin/python scripts/gen/run_gen.py

# Run with an isolated experiment YAML (recommended when changing any parameter)
.venv/bin/python scripts/gen/run_gen.py --config path/to/experiment.yaml

# Resume a whole task, or branch from a saved phase.
.venv/bin/python scripts/gen/run_gen.py --resume tasks/<task_name>/phase_1

# Inspect recorded finalization only; no model calls or artifact rewrites.
.venv/bin/python scripts/gen/run_gen.py --inspect tasks/<task_name>
```

`run_gen.py` runs ScenGen → QueryGen → GradeGen
on maintained environments. When `env_gen.evolve: true`, EnvGen evolves the shared
environments after each lifecycle. EcoGen assesses reused workflow ecosystems when
`eco_gen.enable_envs_extension: true`, builds missing members and grades the resulting workflow.
Create new ecosystems with `run_ecogen.py`.
Generation and environment evolution keep separate outcomes. A batch timeout with saved
valid tasks is partial, not completed; zero-task yield is counted even if subsequent evolution
also fails. Disabled evolution records its outcome without rereading or locking the mutable library.

Reuse samples each currently usable ecosystem with probability proportional to its
member count, then samples a target environment uniformly within that ecosystem.
Weights are read from the current registry for every selection; previous scheduling
attempts do not affect sampling. An unavailable or unknown requested ecosystem fails selection.

The maintained library uses `configs/environment_config.json` and
`configs/ecosystem_config.json`. Keep these as the canonical registries instead of
creating versioned or per-run config copies. Saved task folders own their frozen
environment bindings, so library updates do not change previous tasks. Historical
registry snapshots belong in dated documentation archives. An ecosystem is a shared
setting with independent operator roles; a lifecycle need not use every member.
The default `run.yaml` uses the canonical `envs_new` registries. The separate
`configs/gen/run_verified.yaml` selects `envs_verified`: 36 graded ecosystems and
205 environments. Pass that file explicitly with `--config`; changing library selection
must not silently redirect an existing experiment. EcoGen uses the selected live registry.

The current review keeps native replay, frozen execution provenance, retained semantic witnesses
and scoped mutation protection; it removes obsolete waiver/route coverage receipts and their
zero-execution closing reviews. Bound qualification is policy 25; unbound qualification is policy 8.
The offline integration sweep passed 2,779 checks and exposed 29 failures. After correction,
173 affected-path checks passed; all four generation CLI entrypoints launched with `--help`.
These checks do not establish a population semantic-quality improvement or requalify saved artifacts.

Plan normally builds each phase's core work around 2–3 complementary systems. A new Plan
must open at least two environments when its supplied scope and lifecycle cap allow two;
one remains valid for a single-system scope or cap of one. Phase `envs` is cumulative:
later phases may retain the same set or add at most one system. Their new events should
change the operational focus and make cross-system contributions explicit, rather than
adding unused systems. Actual multi-environment use still needs validation from generated traces.

All run controls live in `configs/gen/run.yaml` (`--config PATH` selects another file).
Defaults are one batch and three concurrent batch slots (`runner.num_batches: 1`,
`runner.concurrency: 3`). New batches always reuse an existing ecosystem;
`scen_gen.ecosystem_name` selects a fixed name. A fixed `scen_gen.seed` reproduces
selection RNG inputs; model outputs remain stochastic.

`library` in `run.yaml` sets the shared registries and library directories once for all
stages (`environment_config_path`, `ecosystem_config_path`, `tool_folder`, `sketch_folder`,
`research_folder`, `judge_folder`, `temp_folder`, `rejected_folder`, `interface_folder`).
`eco_gen.enable_envs_extension` defaults to `false`; setting it to `true` lets Design
assess adding connected environments on reuse. Extension uses the existing serialized
development lock; task generation loads and freezes the resulting validated scope afterwards.

Use `scen_gen.max_phases` for the phase cap, `runner.save_folder` for new task output
(default `tasks`), and `env_gen.evolve` for post-lifecycle evolution.
`runner.batch_timeout` bounds ecosystem preparation, its lock wait and scenario generation
together; `runner.batch_soft_timeout` stops new phases and task evolution. Zero or `null`
disables either timeout. `runner.health_url` optionally checks provider readiness before a batch.
Required evolution validation that fails or remains incomplete makes the generation
command fail, while preserving completed task artifacts and its separate evolution outcome.

Cooperative cancellation stops scheduling and cancels pending sibling stage calls rather than
waiting for their model work to finish. Existing finalizers retain committed phase artifacts,
close sessions and release quality reservations through terminal status. Both `run.json` and
`status.json` record `interrupted`, the interruption reason and the same `finished_at`; cleanup
failures are logged without replacing the primary exception. Already completed generation is
not reclassified if later environment evolution is interrupted: its separate evolution outcome
records that interruption. Filesystem failure or hard process kill can still prevent final writes.

`--resume PATH...` continues task folders in place; a phase folder starts a new task
branched from that phase. Resumes run serially and use their frozen environment bindings.
All generation scripts (`run_gen.py`, `run_envgen.py`, `run_ecogen.py`, and
`run_rollout.py`) read the same unified `run.yaml` schema via `--config PATH`;
CLI flags are limited to `--config` and imperative action/target selectors.

### Unified `run.yaml` configuration

[`configs/gen/run.yaml`](../../configs/gen/run.yaml) replaces the older separate stage YAMLs
and shared CLI overrides. Settings under `shared` apply to all nested generation
components in that run; `library` provides shared paths; `runner` configures `run_gen.py`;
and each stage section (`scen_gen`, `eco_gen`, `env_gen`, `query_gen`, `grade_gen`) holds
component settings and `agent_settings`.

| `shared` field | Scope |
|---|---|
| `model`, `api_mode` | Provider alias / `chat_completions` or `responses`; both use native SDK tools. Component `agent_settings` overrides only `model`, `effort` and `max_tokens`. |
| `temperature`, `top_p`, `presence_penalty`, `frequency_penalty` | Sampling settings, where supported by the provider. |
| `max_tokens`, `reasoning_effort` | Fallback completion budget / effort for agents without explicit settings; built-in agent defaults also take precedence. |
| `max_tokens_cap`, `effort_cap` | Ceilings for every agent, including explicit per-agent budgets. |
| `request_timeout`, `idle_timeout` | Total request seconds (at least selected token budget / 15) / maximum streamed silence seconds. |
| `connection_retry_delay`, `connection_max_retries` | Provider connection retry delay seconds / retries, not malformed-output or implementation repair attempts. |
| `max_concurrent_agent_runs` | Concurrent agent runs per generator, not batch or member-build parallelism. |
| `max_sdk_turns`, `output_max_retries` | SDK turns in one agent run / malformed-output retries; neither is the host interaction-round budget. |
| `disable_web_tools`, `run_id`, `logging_level` | Runtime controls: disable web tools even when `ANYSEARCH_API_KEY` is set; fixed run identifier; root logging level. |

API keys, concrete provider model identifiers and base URLs remain connection settings in
`.env` or the launch environment, not YAML fields. Internal member identity and opening
time (`expected_name`, `expected_initial_time`) are supplied by builders in code and
rejected in YAML files.

An explicit `shared.run_id` is a single filename component: `/`, `\` and NUL
are rejected rather than sanitized. Batch status, planning records, admissions,
publication history and evolution operations retain this identifier; resuming
the same folder with a different identifier preserves the previous invocation.

EcoGen shares its agent-run gate with member builders; QueryGen shares its gate
with nested GradeGen. Separate generator instances have separate gates, not one
process-global semaphore. `runner.concurrency` controls batches in `run_gen`,
`eco_gen.concurrency` controls member builds/maintenance in `run_ecogen`, and
`env_gen.concurrency` controls standalone environment construction and requested builds in `run_envgen`.
These are independent of `shared.max_concurrent_agent_runs`.

### Parameter inventory by component

Defaults below are Python dataclass defaults, with shipped `configs/gen/run.yaml`
differences shown as `→ YAML`. All generation scripts read `configs/gen/run.yaml` (or
`--config PATH`). `agent_names` is class metadata, not a YAML argument.

#### Runner (`runner` section & CLI)

| Field / CLI flag | Default | Actual scope / behavior |
|---|---|---|
| `runner.num_batches`, `runner.concurrency` | `1`, `3` | New batches / rolling batch slots; not agent concurrency. |
| `runner.save_folder` | `tasks` | New batch/branch parent; whole-task resume stays in place. |
| `runner.batch_timeout`, `runner.batch_soft_timeout` | `null`, `null` | Hard batch deadline (seconds) / stop starting phases and task evolution. Zero or `null` disables. |
| `runner.health_url` | `null` | Optional provider readiness endpoint checked before starting batches. |
| CLI `--config PATH` | `configs/gen/run.yaml` | Selects the unified YAML file for the entire run. |
| CLI `--resume PATH...` | `[]` | Serial QueryGen/GradeGen path using checkpoint bindings; bypasses ScenGen, ecosystem preparation, environment evolution, batch count/concurrency, health and batch deadlines. |

CLI consumers: [runner](../../scripts/gen/run_gen.py). Resume still loads `query_gen` /
`grade_gen` / `shared` from `--config` and preserves checkpoint environment bindings.

#### Inherited public `GenConfig` (`shared` section)

| Arguments | Default / shipped YAML | Consumption and caveat |
|---|---|---|
| `model`, `api_mode` | `deepseek`, `chat_completions` | Provider alias and API transport; `responses` is also supported. Tools are always structured SDK tools. |
| `temperature`, `top_p` | `1.0`, `1.0` | Shared sampling; provider support determines whether knobs are honored. |
| `presence_penalty`, `frequency_penalty` | `0.0`, `0.0` | Shared sampling. |
| `max_tokens`, `reasoning_effort` | `131072`, `high` | Shared fallback budgets; `query_gen` YAML sets `max_tokens: 65536`; explicit per-agent settings and built-in agent budgets take precedence. |
| `max_tokens_cap`, `effort_cap` | `None`, `None` | Shared agent caps, including explicit budgets. |
| `agent_settings` | `{}` | Per-agent `model` / `effort` / `max_tokens` in each component section; not allowed in `shared`. |
| `request_timeout`, `idle_timeout` | `900.0`, `300.0` | Shared request guard (raised to token budget / 15) and stream silence limit. |
| `connection_retry_delay`, `connection_max_retries` | `10.0`, `5` | Shared connection backoff/retry. |
| `max_concurrent_agent_runs`, `max_sdk_turns` | `4`, `15` | Shared agent gate / SDK-run turns. Not a global semaphore or host-round limit. |
| `output_max_retries` | `3`; `grade_gen` YAML `4` | Shared structured-output retries, distinct from transport retries and component repairs. |
| `disable_web_tools`, `run_id`, `logging_level` | `false`, `None`, `INFO` | Disable web tools; process provenance/folder identifier; root logger level. |
| `log_folder` | `log` | Stage fallback logs; `run_gen` replaces batch logs under `<batch>/logs/<Stage>`. |
| `environment_config_path` | `configs/environment_config.json` | Set once in `library`; injected into stages. GradeGen execution uses QueryGen's bound runner. |

Consumers: [Gen](./__init__.py) `load_config`, `load_runner_config`, `load_section_runner_options`,
`_load_model`, `_load_model_setting`, `_run_stage`; [web tools](../utils/agent_tools.py) `web_enabled`;
[provenance](../utils/provenance.py) `run_record`.

#### ScenGen (`scen_gen` section)

| Arguments | Default / shipped YAML | Actual use |
|---|---|---|
| `seed`, `ecosystem_name` | `None → 30`, `None` | Selection RNG (batches add batch index) / fixed existing ecosystem. |
| `max_phases`, `max_lifecycle_envs`, `max_ecosystem_envs` | `4 → 3`, `8`, `16` | Plan validation; cumulative lifecycle scope; usable ecosystem cap (EcoGen preparation uses `min`). |
| `sketch_folder`, `ecosystem_config_path` | `envs/sketches → envs_new/sketches`, `configs/ecosystem_config.json` | Injected from `library`. |
| inherited `log_folder` | `log → tasks_new/logs/ScenGen` | Replaced by batch log path in `run_gen`. |
| `agent_settings` agents | `plan`, `seed`; `{}` | Plan and Seed generation, not ecosystem design. |

#### QueryGen (`query_gen` section) and GradeGen (`grade_gen` section)

| Component / arguments | Default / shipped YAML | Actual use |
|---|---|---|
| Query: `max_evidence_item_chars`, `max_tool_result_chars`, `max_history_chars` | `2048`, `16000`, `260000` | Evidence rendering, live results, session compaction; zero disables the latter two. |
| Query: `max_interaction_steps`, `max_repeated_results`, `max_plan_calls` | `40`, `3`, `28` | Host interaction budget, repeated-result fuse and reference-plan calls. |
| Query: `max_designs`, `max_repairs` | `3`, `2 → 1` | Design attempts and task repairs; fixable failures can receive one extra in-place repair. |
| Query: `max_task_evolve`, `task_evolve_levels` | `2`, `[easy, medium, unassessed]` | Decision hardening within the round budget and soft deadline. Eligibility always follows the configured structural workload buckets, including unknown effects (`unassessed`); an empty list selects none. Routine parents are preserved; workload growth alone never establishes hardening. |
| Query: `save_folder` | `tasks` | Replaced by `runner.save_folder` in `run_gen`. |
| Query: inherited `log_folder` | `log → tasks/logs/QueryGen` | Replaced with batch logs in `run_gen`. |
| Query: `agent_settings` agents | `design`, `propose`, `review`, `backward_judge`, `forward_judge`, `advance`, `contrast`, `contrast_edit` | YAML: design `max/131072`; backward_judge tokens `49152`; review `low/65536`; forward_judge `low/32768`; contrast `low/16384`. Others inherit. |
| Grade: `max_repairs` | `3` | Grade implementation repair budget, independent from Query repairs. |
| Grade: inherited `log_folder`, `output_max_retries` | `log → log_v5/GradeGen`, `3 → 4` | Log path replaced in `run_gen`; output retry override remains active. |
| Grade: `agent_settings` agents | `grade`, `audit` | YAML grade `max/98304`, audit `low/65536`. |

#### EnvGen (`env_gen` section)

| Arguments | Default / shipped YAML | Actual use / condition |
|---|---|---|
| `evolve`, `evolve_actions`, `evolve_mode` | `false`, `[repair, clarify, extend, request, decompose]`, `publish` | After-lifecycle EnvGen evolution only with `evolve: true`; modes also permit `dry_run`, `critique_only`. |
| `max_evolve_actions`, `max_evolve_repairs`, `evolve_review` | `3`, `1`, `true` | Evolution/repair action and correction budgets, validated-edit review. |
| `max_evidence_chars` | `60000` | Evolution critique evidence and code-view budget. |
| `mode`, `max_iterations` | `real`, `20` | Research/Draft/Code/Judge member pipelines and revision budgets. |
| `max_tools`, `max_guidelines`, `max_entities` | `30`, `8`, `10` | Draft surface ceilings. |
| `max_judge_rounds`, `max_interaction_steps` | `4`, `80` | EnvGen implementation audit and interaction budgets. |
| `num_envs`, `concurrency` | `1`, `2` | Standalone `run_envgen.py` generation count and construction/request concurrency. |
| `library` paths (`tool_folder`, `sketch_folder`, `research_folder`, `judge_folder`, `temp_folder`, `rejected_folder`, `ecosystem_config_path`) | `envs_new/*`, `configs/ecosystem_config.json` | Set once in `library` and injected into EnvGen. |
| `log_folder`, `report_folder` | `None → <tool parent>/logs/environments`, `None → <tool parent>/reports` | Derived paths; evolution logs overridden per batch. |
| `environment_guidance`, `research_guidance` | `None`, `None` | Build brief and Research guidance. |
| internal bindings (code-only): `expected_name`, `expected_initial_time` | `None`, `None` | Member identity and opening time supplied by EcoGen/builders in code; rejected if set in YAML. |
| `member_case_limit` | `2` | Component self-test policy (`0..2`). Zero disables self-tests. |
| `agent_settings` agents | `research`, `draft`, `code`, `judge`, `critique`, `review` | Additional Python defaults: code tokens `262144`, judge `low/16384`. |
| CLI `--config PATH` | `configs/gen/run.yaml` | Selects the unified YAML; construction tuning stays in `env_gen`, `library`, and `shared`. |
| CLI `--requests ROOT`, `--evolve FOLDER...` | unset | Mutually exclusive actions: build pending requested environments or evolve saved batches in order. Without either, generate `env_gen.num_envs` environments. |
| CLI `--critique-only`, `--dry-run` | `false` | Mutually exclusive evolution modes; both require `--evolve`. |

#### EcoGen (`eco_gen` section)

| Arguments | Default / shipped YAML | Actual use / condition |
|---|---|---|
| `enable_envs_extension` | `false` | Assess selected reused ecosystem and build missing members. |
| `max_ecosystem_envs` | `16` | Selection/design/binding cap; preparation clamps to ScenGen cap. |
| `concurrency`, `max_env_retries`, `count` | `2`, `1`, `1` | Parallel missing member builds / extra build attempts / standalone `run_ecogen.py` count. |
| `ecosystem_guidance`, `environment_guidance` | `None`, `None` | Ecosystem Design/binding brief and optional member build brief. |
| `env_gen_config_path` | loaded `run.yaml` | Member build config source; defaults to the same `run.yaml` passed to EcoGen. |
| `environment_config_path`, `sketch_folder`, `ecosystem_config_path`, `interface_folder` | from `library` | Injected from `library`; `eco_gen` values override `library` when set. |
| `report_folder`, `log_folder` | `None → <sketch parent>/reports`, `None → <sketch parent>/logs/ecosystem` | Preparation reports/logs; post-evolution binding log path replaced per batch. |
| `agent_settings` agents | `ecosystem`, `grade` | Design/matching/binding and public-tool workflow assessment; grade defaults to `low/16384`. |
| CLI `--config PATH` | `configs/gen/run.yaml` | Selects the unified YAML; count, concurrency, guidance and extension tuning stay in YAML. |
| CLI `--ecosystem NAME` | unset | Create the exact name or resume/optionally extend its saved workflow; requires `eco_gen.count: 1`. |
| CLI `--grade` | `false` | Fresh workflow assessment for `--ecosystem NAME`, or every saved workflow ecosystem; requires `eco_gen.count: 1`, never runs Design or member builds. |

#### Parameter ownership and naming recommendations

These are audit recommendations, not field renames or deletion claims. No field
was proved globally consumer-free; conditional use and caller replacement do not
make a public setting dead.

| Ownership | Boundary / recommendation |
|---|---|
| Shared model / transport | Configure `model` and `api_mode` in `run.yaml`; generation entrypoints accept `--config`, not shared per-parameter CLI flags. Per-agent overrides remain `model`, `effort` and `max_tokens`. |
| Shared library | Registry paths and library directories propagate from EnvGen. Prefer future `*_registry_path` for registry files and `*_dir` for directories. Redundant shipped stage paths are profile-cleanup candidates, not automatic dataclass removals. |
| Scen selection / ladder | Own selection RNG, phase and lifecycle caps. Scen's `max_ecosystem_envs` is a selection cap; Eco's is a design/build/bind cap, currently combined with `min`. A future entry-point name could be `--max-ecosystem-members`, without blindly merging the owners. |
| Query task construction | Suggested names: `max_designs` → `max_design_attempts`, `max_repairs` → `max_task_repairs`, `max_interaction_steps` → `max_tool_rounds`, `max_plan_calls` → `max_reference_calls`. SDK turns, host rounds and reference calls remain distinct budgets. |
| Grade implementation qualification | `max_repairs` counts implementation repairs (suggested `max_implementation_repairs`), not Query task repairs. Inherited `environment_config_path` is not an independent execution-library selector: Query supplies bound execution. Nested Grade uses Query's agent gate, not a second independent limit. |
| Env research / Draft / admission | Suggested `max_iterations` → `max_code_judge_steps`, `max_interaction_steps` → `max_judge_steps`. Surface ceilings and self-test policy are active in construction, including missing-member builds when automatic evolution is off. |
| Eco design / member build | Suggested `max_env_retries` → `member_build_retries`; member parallelism is separate from shared agent concurrency. Build knobs apply only when members need building. |
| Maintenance / evolution | Keep proposal, evidence, repair and review budgets with their workflows; `max_evidence_chars` serves evolution critique. Disabling default evolution does not remove explicit `run_envgen --evolve` or ecosystem extension consumers. |
| Runner options | Own batch scheduling, selection overrides, extension/evolution opt-ins, deadlines, readiness and resume. New-batch creation probability/callback/fallback were removed; ecosystem creation remains standalone with no replacement probability flag. |
| Internal member bindings | Builders own `expected_name` and `expected_initial_time`; do not expose them as ordinary CLI tuning. |
| Logs versus artifacts | `log_folder` is diagnostic logging; `report_folder` owns formal operation artifacts. Do not merge them. Runner-replaced log/output paths can be simplified in profiles while preserving direct/programmatic callers and resume bindings. |

This migration changes the runtime tuning interface only; component fields retain
their current names and behavior. Agent-specific settings remain stage-YAML policy.



## Shared runtime boundaries

`Gen._run_stage` returns an explicitly tagged alternate response for the caller to
validate; prose mentions cannot override the normal result. Research report recovery
unwraps an outer Markdown fence before restoring its missing XML close, leaving
embedded examples intact. Known gateway content refusals are not resent.

`ToolManager.advance_state` isolates its input before calling an environment hook,
so mutating hooks cannot overwrite committed history. Tool-result classification
distinguishes native refusal envelopes from failed business records; tracing IDs
are envelope metadata, not business identities.
`get_or_create_client` isolates config before validation and generated construction, so
constructors cannot mutate frozen openings or share caller-owned state across candidates.
Failed or cancelled log writes restore detached records ahead of concurrently arriving
records; the original error still propagates and billed usage is not lost.

Web search preserves query headings and source URLs while bounding each scraped
excerpt to 1,200 characters. Unknown response previews use 12,000 characters;
extracted pages use 50,000 characters and explicitly mark truncation.
MCP text blocks are combined before excerpting so later queries and sources remain visible.
Domain discovery accepts either a single `domain` or a `domains` batch through the SDK.


## Develop environments and maintain membership

```bash
python scripts/gen/run_ecogen.py --config path/to/experiment.yaml
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity
python scripts/gen/run_envgen.py --config path/to/experiment.yaml
```

`eco_gen.ecosystem_guidance` describes the shared setting; `eco_gen.environment_guidance`
(or `env_gen.environment_guidance`) describes the desired environment. EcoGen passes both
the ecosystem brief and environment guidance to each member build. The shipped `run.yaml`
allows two parallel member builds (`eco_gen.concurrency: 2`), with a shared limit of four
agent runs (`shared.max_concurrent_agent_runs: 4`) and one additional attempt per missing
member (`eco_gen.max_env_retries: 1`). With `--ecosystem NAME`, the default is to resume
missing builds without redesigning; set `eco_gen.enable_envs_extension: true` in YAML
to let Design add compatible members that close workflow gaps. The existing workflow
core and opening facts stay fixed; missing members are built and the final workflow is graded.
Binding handles currently unbound admitted environments immediately, creating settings for
those that fit no existing ecosystem. It derives unfinished work from the registries; there
is no threshold, flush, or pending file. See [EcoGen](eco_gen/README.md) and
[EnvGen](env_gen/README.md) for config and API details.

EnvGen also evolves existing environments. The curated profile defaults to `env_gen.evolve: false`;
set `env_gen.evolve: true` in YAML to evolve after each lifecycle. Offline use `--evolve` or `--requests`:

```bash
python scripts/gen/run_envgen.py --evolve tasks/<batch_a> tasks/<batch_b> --dry-run
python scripts/gen/run_envgen.py --requests tasks   # build systems evolution requested
```

See [evolution](env_gen/README.md#evolution) for actions (repair, clarify, extend, request, decompose),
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
See [EcoGen](eco_gen/README.md) for admission, membership caps, persistence, and YAML config.

## Replay and debug

Replay the saved reference on its frozen opening state:

```bash
python scripts/gen/run_rollout.py --checkpoint tasks/<task_name>/phase_1 --task 1
```

This executes calls without advancing the lifecycle or running judges. Its
`audited: false` result and exit status do not establish task success.
A phase folder selects its scenario and turn (`--scenario` / `--turn` select within a whole task).
`--task` indexes the turn's candidates, rejected drafts included; the selected one is `best_task.candidate_index`.


## Environment library artifacts

Paths derive from the selected library; a named library uses the same layout as
`envs`. `log_folder` overrides raw logs; `report_folder` defaults to
`<library>/reports` and environment reports must stay inside the library for rollback.

| Artifact | Library-relative location |
|---|---|
| Current source, capabilities, research and admission | `tools/<Env>.py`, `sketches/<Env>.json`, `research/<Env>.md`, `judges/<Env>.json` |
| Published revision history | `evolution/<Env>.json` |
| Raw agent traces | `logs/environments/`, `logs/ecosystem/` |
| Archived generation version and result | `reports/environments/<Env>/<operation_id>/{source.py,sketch.json,research.md,judge.json}` |
| Published evolution index linking to batch evidence | `reports/environments/<Env>/<edit_id>/evolve.json` |
| Ecosystem brief, build and workflow grade evidence | `reports/ecosystem/<Name>/<operation_id>/{spec.json,build.json,interface.md,grade.json}` |
| Membership binding report | `reports/ecosystem/_bindings/<operation_id>/bindings.json` |
| Rejected generation artifacts | Uniquely named files in `rejected/` |

Only relevant files exist. Operation IDs are distinct from the process `run_id`;
multiple operations may share a run. Generation preserves the admitted version
before later edits, including unnamed research when Draft fails. Workflow grade reports
retain the actual public calls, state changes and requirement verdicts for their frozen source.

[Evolution](env_gen/README.md#evolution-storage) keeps each invocation's diagnostics under the
triggering batch. Raw logs and diagnostic reports cannot serve as independent evidence
for another evolution. Legacy files remain readable in place, and the viewer accepts
historical `logs/EnvEvo` references with the same path and symlink boundaries.
Workflow selection requires a passing grade tied to the current brief and member hashes;
legacy structured-handoff ecosystems retain their published read-only selection receipts.

`<library>/.pending_publication.json` is temporary rollback state, removed after
commit or recovery. `temp/` and agent `in_progress` files are scratch/checkpoints,
not evidence archives, and are cleaned on normal completion.

## Read results

Default production paths come from `configs/gen/run.yaml`:

| Artifact | Default location |
|---|---|
| One planned lifecycle: Plan, resume state, environment snapshot, agent logs, phases | `tasks/<task_name>/` ([layout](query_gen/README.md#saved-tasks)) |
| Batch accounting and provenance | `tasks/<batch_id>/run.json` |
| SFT and RL exports | written explicitly by `process_data.py` |

Use `run.json`'s chain IDs and artifact paths to collect one cohort.
During a run, inspect console milestones and `tasks/<batch_id>/logs/*/in_progress/`; the batch
summary in `run.json` is written at scheduling and completion, so its initial zero counts are
not a live progress meter. Inspect the final process exit status and final summary.

`--inspect PATH...` is read-only and does not start/resume work or repair historical files.
An unfinished record is `unreconciled`, or carries `interrupted` evidence if status recorded it;
neither a saved `running` label nor old timestamps establishes current process activity.
Activity remains `unverified` until checked against the external supervisor. No finish time is
invented. Explicit resume warns about an unfinished prior attempt and keeps its original
provenance in `attempts`; only the new invocation gets new finalization metadata.

`run.json.stage_elapsed_seconds` measures current runner boundaries: `provider_wait` before
batch allocation, `ecosystem_preparation` including its serialized lock wait, `generation`
(ScenGen/QueryGen/GradeGen, including finalization), and `environment_evolution` including
publication lock wait. Whole-task resume measures its own `generation` boundary. Missing
fields mean the boundary was not reached, not zero work. Generation's `started_at`/`finished_at`
already provide its run-record interval; provider readiness precedes it and evolution follows it.
These are elapsed seconds including awaits, not CPU time, exclusive provider latency, or a
sum to compare directly with cohort wall time: concurrent batches overlap.

For finer work/usage attribution, use existing `logs/ScenGen`, `logs/QueryGen`, `logs/GradeGen`
and environment/ecosystem logs with lifecycle IDs, agent/sub-IDs and `usage.requests`.
Use final logs instead of also counting their `in_progress` snapshots. Retain `_discarded`
usage and aborted-request warnings; completed agent summaries are not unique provider requests,
and reasoning tokens are already included in completion tokens. Output retries and semantic
repairs have distinct existing attempt budgets/logs. Reference call counts describe execution
work, not elapsed execution time. The coarse runner timing does not separate reference replay,
grading repair and provider wait inside generation; do not infer that split or dollar costs from
summary counts. No baseline rerun, concurrency increase or speculative optimization is implied.

Public-tool and Backward Judge log entries now retain `execution`: role/purpose, phase identifiers
when available, immutable attempt hash, tool rounds, interaction rounds, effective limit, termination
and usage-bearing SDK requests. Propose also saves per-run metrics in `construction.exploration.runs`.
`_unmetered` records generator-wide deltas for requests returning no usage; the phase receiving a
delta is not its attribution. Do not add those records to the same terminal warnings again.
`run.json.usage` sums generation-agent loggers once, including failed/discarded metered spend,
and reports prompt/completion tokens per internally qualified phase (null when none qualify).
Reasoning tokens remain a subset of completion; unknown aborted-request tokens are not estimated.

Count `lifecycles_completed`, `valid_tasks`, and `qualified_graders` separately.
QueryGen can commit a valid task whose grader failed, and a completed lifecycle
can have no qualified grader. A qualified grader passed its available evidence
gates; this does not prove full reward fidelity. The selected valid reference advances
the lifecycle regardless of grader qualification; no solver runs during generation.
Graders read tool use and final state only, never the final reply.
New bound graders use GradeGen policy 25: exact identity/value comparisons, assertion-linked
Review coverage and a verified whole-request verdict for check-passing evidence. Audit can reuse
the existing public plan executor for direct edits; independent labels and actual final-source
qualification remain required. See [GradeGen's reliability boundaries](grade_gen/README.md#reliability-boundaries).


Focused offline regression checks:

```bash
python -m pytest -q tests/test_query_gen_construction.py tests/test_ecosystem_binding.py
```

These checks cover construction and qualification safeguards. Assess live agent
performance from the actual traces and report the scope of any reproduced defect.

Keep all maintained Python test scripts directly under `tests/`; do not create
nested test directories such as `tests/gen/`.

Regression suites follow subsystem ownership, not individual fixes. Retain state,
boundary, publication, replay and qualification coverage; remove prose/source pins,
actor-wiring/default echoes and duplicate cases. Reuse local fixtures.

Native SDK rejection results use the same unknown-tool and JSON-object argument
errors as host replay, so a corrected call does not invalidate its trajectory.

Keep parser recovery in `tests/test_tool_parsers.py` and contract-bound stage-output
and retry recovery in `tests/test_retry_contract.py`. After changing shared fixtures,
run every consuming suite. For changes spanning the whole test harness, run the
complete suite:

```bash
python -m pytest -q tests
```


## Published environment library

The canonical registries `configs/environment_config.json` and
`configs/ecosystem_config.json` contain 257 environments and 22 ecosystems.
Every retained environment ships its source, sketch, research and source-bound
Judge record. Every retained ecosystem ships a current-protocol native replay
receipt under `envs_new/verification/ecosystems/`, referenced by its registry entry.
Research and sketches are contract evidence, not unfinished candidates.

`envs_new/publication_manifest.json` records asset hashes, replayed public-call
counts and exclusions. The strict cleanup removes the seven previously preserved
members of KestrelLift and DonorHospitalStandalone: their old receipts do not
provide complete current-protocol replay proofs. This does not classify a
proof-driver incompatibility as a source-code defect.

The legacy `envs` root retains only Author, Clock and interface templates. Four
legacy environments required by regression tests live in `tests/fixtures/envs`,
not in the registered library. Unused legacy sources, research-only/sketch-only
entries and evolution artifacts are removed. Untracked development files are
left untouched and are not part of this publication. Raw logs, temporary
candidates, evidence archives and `envs_v2` remain unpublished. Proofs cover the
recorded business scenarios, not all inputs, concurrency or training yield.


## Round 4 implementation and validation pilot

The [Round 4 audit](../../docs/2026-12-02/analsysi/v100_round3_deep_quality_audit_and_round4_plan.md)
remains a historical read-only analysis. Its implementation uses the existing pipeline stages:

- QueryGen's component/exception ledger preserves every material public clause and rejects
  reply-only obligations, unverified satisfiability and privately invented exceptions. Quality
  records distinguish actual consumer choices, tool computation, supplied answers and goal narrowing.
- GradeGen supports opt-in unordered membership without weakening literal identities, ordered
  payloads or collateral protection. Explicit evidence-backed label corrections preserve review
  history and still require final-source Audit; uncontested immutable evidence is reused.
- Propose receives its cap before tool binding; repair packets reuse bounded captured facts with
  provenance. Seed aggregates independent deterministic errors and exposes exact hash calculators.
- Stop artifacts distinguish accepted-best errors from the last rejected repair. Loop and cost
  accounting use explicit units and retain unmetered-request uncertainty.
- Exact-source quarantine holds five unsafe Round 3 graders and two incorrect references.
  Historical tasks, embedded rewards and qualification receipts are not rewritten.

### Complete text artifacts versus external previews

The verified HandInBox exposes `compute_text_checksum(content_text)` for exact UTF-8 bytes and
SHA-256. `save_submission_draft(..., content_mode="complete")` requires the full supported text
artifact and matching declared byte size/digest; mode persists through submission and readback.
Changing bytes, including line endings, changes the digest. Model loading and authoring validation
enforce the same consistency and preserve immutable submitted content.

`content_mode="preview"` is explicitly external/unverified. Preview metadata equality does not prove
uploaded-byte integrity: checksum results expose `EXTERNAL_UNVERIFIED`, `content_verified=false`
and `matches=null`, with declaration equality separate. Only a genuine complete-content match
emits `CHECKSUM_VERIFIED`. Required full-artifact integrity cannot be waived as a device declaration.
A changed environment source requires genuine workflow regrading; never edit an old receipt's hash.

### Verification evidence

The 22 affected-subsystem/caller test files covered 2,196 cases. The first collected run passed
2,189 and exposed seven fixture/assertion failures; after their correction, all seven passed in
the targeted rerun. Production code did not change between those runs. A separate configuration
preflight confirmed the B200 model, six batches/two workers, unchanged stage budgets, exact
quarantine hashes and the registered HandInBox source hash.

- [Focused run and its seven failures](../../logs/round4_focused_20261202_112313.log)
- [Post-fix targeted verification and launch preflight](../../logs/round4_targeted_20261202_113719.log)

The native SDK regression runs Propose through an actual cloned tool-bound agent: 24 tool rounds,
then one tool-free final response. A lower general cap is also exercised. Deterministic witnesses
cover the captured bad CSVs, communication/satisfiability boundaries, valid unordered and recovery
alternatives, authenticated semantic correction, final-source Audit and collateral rejection.
These tests establish mechanism behavior, not an independent population semantic error rate.

### Pilot configuration

[`run_verified_6_round4_20261202.yaml`](../../configs/gen/run_verified_6_round4_20261202.yaml)
uses six lifecycles, concurrency two and prior V100 seeds 349–354. The first seed previously
selected EveningSchool. Stage budgets remain unchanged; environment extension/evolution and
task hardening stay disabled. Fresh Plan/Seed outputs and the B200 model switch mean this is
a regression pilot, not a fixed-opening or causal old/new comparison. Runtime truth remains
in the new cohort's `run.json`, `status.json` and stage logs under `tasks_verified6_round4_20261202`.

The initial pilot used `deepseek/deepseek_v41_flash_1017_B200_32card`; launch variables
take precedence over `.env`. Its original regrade/launch commands were:

```bash
export DEEPSEEK_MODEL=deepseek/deepseek_v41_flash_1017_B200_32card
.venv-linux/bin/python scripts/gen/run_ecogen.py --config configs/gen/run_verified_6_round4_20261202.yaml --ecosystem EveningSchool --grade && \
.venv-linux/bin/python scripts/gen/run_gen.py --config configs/gen/run_verified_6_round4_20261202.yaml
```


The active default is now `deepseek/deepseek_v41_flash_1017_H100_64card` after a successful
gateway completion probe. The two B200 Plan/Seed checkpoints (seeds 349–350) are retained
and resumed on H100; no completed phase existed at the switch.
[`run_verified_4_round4_h100_20261202.yaml`](../../configs/gen/run_verified_4_round4_h100_20261202.yaml)
then generates only the four remaining seeds 351–354, maintaining the six-lifecycle total
and two-worker limit. Historical B200 folders/logs retain their names and provenance;
the continued cohort has mixed-model provenance, not a pure-model comparison.
Checkpoint resumes that introduce later environments now retain ScenGen Seed support
against the frozen checkpoint registry, without rerunning Plan or the opening Seed.
Seed logs, accounting, session cleanup and phase-branch destinations remain preserved.

## Post-pilot root causes and simplification

The six-lifecycle pilot ended with six saved tasks and one internally qualified grader. The
H100 continuation recorded 264 stage usage entries, 573 metered SDK requests, 22,606,283 prompt
tokens and 5,098,271 completion tokens (3,945,514 reasoning tokens are a subset). These figures
exclude the earlier interrupted B200 work and library workflow regrades. One empty interrupted
B200 GradeGen JSON file was excluded from the stage census, not repaired or treated as evidence.

### Findings from exact requests, captures and rejected repairs

| Case | Demonstrated cause | Correct disposition / implemented mechanism |
|---|---|---|
| EveningSchool, seed 349, phase 1 | Retention of marked v2 was coupled to extension-derived fields; a subsequent binding pinned immediate predecessor 2. The observer walked past withdrawn v3 and reported 2 where the stored field was 3. | Preserve independent retention/window duties; compare current lineage and retained history honestly, not a preferred ordinal. Binding repairs receive the actual recovery witness and keep final-source Audit. |
| SurveyOffice, seed 350 | Seed accepted `site_code.allowed_values = S01–S12`, although the public writer, default fixture and sketch require null for that non-enumerated column. The separate site-code catalogue still restricts membership. | Shared SiteIndex manifest validation at load, Seed, public save and publication rejects invalid metadata. Do not change the writer to fit a malformed opening or call null unrestricted. |
| SupperClub, seed 351 | The unchanged public request says both “Every party on that sheet” and “affected asks.” Review and Audit selected different scopes. Advance then tried to correct and rebook Avery despite empty TableBook Advance permissions. | The Avery mutation is not independently established as unauthorized: reject/redesign ambiguous scope rather than use private Design to decide it. Explicit public-input events deliver new requests without author writes; cancellation/rebooking remains solver work. |
| SurveyOffice, seed 352 | Review repeatedly failed copied punctuation/partition checks; one output exhausted 65,536 completion tokens. Seed feedback also printed 412 missing-reference paths. | Whole numbered clauses replace copied partitions, one choice record replaces duplicated prose, and field waivers are removed. Reference-error feedback is bounded, not validation. Genuine missing content/classification/order evidence remains a rejection. |
| BenefitsOffice, seed 353 | No Design check owned the explicit USD 450.60 global footing. Repair attached it to the independent radiology-intake check, so a wellness error also failed correctly completed radiology work. | Own global and local obligations explicitly; do not delete the total or relabel correct partial credit. Reuse native cases and show their actual disagreement during repair. |
| CarShare, seed 354, phase 0 | Thirty-minute grace was mistaken for free hourly usage. The accepted reference also left July 13 underbilled by USD 12. A separate stale mirror timestamp had unresolved authority, not a dishonest observer. | Public started-hour arithmetic governs; quarantine the exact incomplete reference. Preserve historical postings as repairable evidence and keep unknown timestamp authority blocked. |
| CarShare, seed 354, phase 1 | Bindings pinned a single predecessor and a single credit. Supported two-step recovery posted −17,775 and −7,740 cents, net 6,000, with originals readable; repaired joins then collided with waiver bookkeeping. | Compare final net, cumulative signed delta, current lineage and required history as distinct facts. Remove artificial waiver conflicts and do not substitute an expected ancestor for a raw observed predecessor. |

Sources are retained under [`tasks_verified6_round4_20261202`](../../tasks_verified6_round4_20261202)
and the [final continuation log](../../logs/run_verified6_round4_h100_20261202_122000.log).
Seed 349/350 use the original B200-named directories but contain H100 resume attempts; seeds
351–354 use the H100 `round4_h100_0000`–`0003` directories. Read `task.json.best_task` with
top-level `construction.json.construction`, not the last rejected candidate as a replacement best.

### Why the previous format was costly

Seed 350's JSON-complete Review outputs repeated 62 lever/choice prose pairs (13 paraphrased
mismatches), 22,587 duplicate prose characters, 27,706 copied-span characters and 618 waiver
objects. Its final candidate first failed four prose-equality checks, then punctuation/blockquote
partition checks. Seed 352's four attempts included a truncated JSON object and omitted commas
or periods. Exact copies of descriptions and punctuation were not independent semantic proof.

The new Review wire contract has four top-level sections, three fields per lever, and whole-clause
evidence modes/joint satisfiability. It retains complete numbered-sentence coverage, exact real
citations, authenticated exceptions, explicit missing obligations and the state-only boundary.
Propose's heuristic field-disposition gate and authored waivers are gone; exact mutation
permissions, source fidelity, whole-request judgments and executable negative/alternative evidence
remain. No review hierarchy, general predicate language, extra retries or larger budgets were added.

### Billing correction and containment

| Rental | Public started-hour computation | Correct amount | Saved posting/reference amount |
|---|---|---:|---:|
| July 13 | 10:00–15:12 = 6 hours; 32 excess miles; protection unchanged | USD 101.40 | USD 89.40 left unchanged |
| July 18 after allowance correction | 09:00–14:20 = 6 hours; 111 excess miles; protection unchanged | USD 136.95 | USD 136.95 in the accepted reference |
| Whole July control | All six settlements reconciled | USD 748.50 | USD 736.50 in the reference |

The pricing formula itself was not changed to fit a five-hour label. A separate real implementation
defect truncated fractional seconds/minutes before started-hour and grace tests; shared `_compute`
now uses exact timedelta ceilings. Preview, settle and resettle use the same rule. Historical
underbilling remains readable; it is documentary evidence, not schema corruption.

Reference `44a36a0c753a21580d8746c7113555185a7bac8d9e8b4cdf255fd1773dec1329` is in the
[exact-reference quarantine](../data/grade_quarantine.json), blocking invalid gold/SFT and dependent
history without rewriting its task, verdict or source. SupperClub's ambiguous interpretation and
CarShare's unresolved timestamp requirement were not turned into invented definitive labels.

### Verification and readiness

The [19-file focused run](../../logs/round5_focused_20261202_162556.log) exercised 1,724 cases:
1,709 passed and 15 failed because test doubles still assumed binding repairs regenerated Contrast.
After migrating those doubles and the rebind/relabel sequence, all 367 construction/evolution
caller tests passed in the [post-fix rerun](../../logs/round5_callers_20261202_163253.log).
No production code changed between those two runs. Model/configuration/source-hash checks passed,
and the export quarantine matched the saved invalid reference.

Coverage includes actual public manifest roundtrips and invalid Seed rejection, legitimate draft
repair states, exact billing/grace boundaries, split credit/history alternatives, mandatory
coverage, mutation denial, retained-case/final-source gates, immutable public-input composition,
and public-input boundaries that do not perform the solver's work. Passing these mechanisms is
not population-wide semantic certification and does not requalify the six historical tasks.

[`run_verified_6_round5_20261202.yaml`](../../configs/gen/run_verified_6_round5_20261202.yaml)
prepares six matched seeds with two workers and unchanged stage budgets. Inference remains
`deepseek/deepseek_v41_flash_1017_H100_64card`. No new lifecycle cohort is launched by this repair
task. Changed SiteIndex and ChargeSheet sources require genuine source-bound SurveyOffice and
CarShare workflow regrades before use; their historical receipts are never retagged.

Genuine post-fix H100 workflow checks:

| Ecosystem | Result | Evidence and limit |
|---|---|---|
| CarShare | Passed against current ChargeSheet source | [Receipt](../../envs_verified/reports/ecosystem/CarShare/cb8fc15b40a54cb4aceb07348ae70b32/grade.json), [inference log](../../logs/round5_carshare_20261202_163447.log). Seven required outcomes passed; the conditional maintenance-hold/reassignment branch was unassessed. |
| SurveyOffice | Incomplete; not admitted | [Receipt](../../envs_verified/reports/ecosystem/SurveyOffice/2a418cff565f4508a2c391cd976e935e/grade.json), [inference log](../../logs/round5_surveyoffice_20261202_163447.log). The current-source run made 44 SDK requests but returned an empty final response, leaving zero requirement verdicts. The existing bare-JSON decoder was not the failure: there was no verdict to decode. |

SurveyOffice remains ineligible: its retained older passing receipt names the old SiteIndex hash,
and the new incomplete assessment does not replace or retag it. Successful native calls and local
manifest regressions cannot replace the missing current-source verdict. Do not label the next
matched cohort ready while this admission is incomplete, or infer a population
quality improvement from the offline checks. Neither the incomplete receipt nor the historical
pilot was overwritten or relabeled to improve yield.


## Round 6 partial-cohort audit and repair

The requested [20-lifecycle cohort](../../tasks_verified20_round5_20261203) was still running when
this audit began. The frozen 14:16 UTC snapshot covers terminal batches **0000–0007**, their seven
selected tasks, all four internally qualified graders, three unqualified saved tasks, and failed
construction histories. Two batches were active and ten had not started. At 15:09 UTC ten batches
were terminal and two active; later outcomes are not part of the seven-task semantic audit.
This is **not a completed-20 report** or a population-wide correctness claim.

Evidence: [scope, exact case findings, candidate census and native proofs](../../reports/round6_quality_20261203/audit.json),
[generation log](../../logs/run_verified20_round5_20261203_095459.log), and the earlier
[six-lifecycle failure analysis](#post-pilot-root-causes-and-simplification).
Selected identities use `task.json.best_task` with `construction.json.construction`; rejected
repair chronology is never substituted for the selected task.

### Quality and progress against prior problems

The eight terminal batches planned 16 phases, saved seven valid tasks, and internally qualified
four graders. Four batches produced no valid task. The saved-phase qualification ratio is 4/7
(57.1%), versus 1/6 in the preceding six-lifecycle pilot, but ecosystem mix, selected scope and
unfinished work differ. That ratio does not establish semantic improvement: the four qualified
sources below all have independently demonstrated defects and are now source-quarantined for RL.

Useful task behavior remains: BenefitsOffice separates void/reinstate/correct/retain/defer decisions;
EveningSchool reconciles an authoritative new marking basis with a stale desk mirror; SupperClub
keeps menu and package prices distinct across desks. StanislausBloom's opening is an honest routine
wire-intake/scheduling control. These are useful moderate operational tasks, not a calibrated hard
reasoning benchmark. Supplied recipes and a tool-computed PASS/NONE are not consumer derivations.

| Prior issue | Current evidence | Limit |
|---|---|---|
| Attachment ordering / retained native cases | EveningSchool's reversed-attachment `audit_1` passes after `unordered_fields` repair; fresh `audit_4` tests the final source. | Other list memberships remain vulnerable; see SupperClub below. |
| Package recovery ordinal pins | SupperClub's captured package-v2 withdrawal/correct-v3 recovery passes. | Acceptance and certificate history overrestriction persists on other phases. |
| Advance pre-solving incoming requests | Across three saved chains, predecessor-final to successor-opening changes are clocks/new-environment baselines; saved Advance calls are empty. | This is the captured subset, not all possible boundaries or disabled environment evolution. |
| Earlier EveningSchool retention/window coupling | Current selected continuation separates the base window, approved extension and retained submissions. | The exact old withdrawn-v3/retained-v2 witness was not exercised. |
| BenefitsOffice global footing ownership | Current triage reference is useful and qualified internally. | It does not exercise the earlier USD 450.60 global-total defect. |
| CarShare billing/repair | Current source-bound workflow receipt is retained; this batch is blocked on an unrepairable pinned-fleet mismatch. | No saved new CarShare task; the old underbilled reference remains quarantined. |
| SurveyOffice manifest change | Current-source admission stays closed. | No live task evidence; its incomplete regrade was not retagged. |

Naturalness regressed through duplicated input: 24 of 40 selected/candidate records have an exact
public-input body duplicated by host composition. Four selected requests duplicate the complete
literal input, and another repeats material from it. SupperClub's 912-word request is internally
labeled `short_request`; that label is not a length or naturalness measurement.

In StanislausBloom `ReviewAgent:1:1`, a citation-only retry changed two `public_given` choices to
`consumer_selected` and credited two levers, despite identical task evidence. The request already
names the existing inspection to reuse. This was quality-label drift, not new reasoning.

### Independently executed grader witnesses

All four below executed through the frozen public tools and replayed successfully; collateral
checks also passed. Original grader sources and historical receipts were not edited. These are
fixed native witnesses assessed against public contracts, not new model-Judge labels or an
empirical population error rate.

| Exact selected source | Native witness | Original grader result |
|---|---|---|
| `0000/phase_1` EveningSchool | Copy publication time one second later than the actual AssignmentBoard instant. The writer accepts the past instant; no frozen comparison checks it. | Wrong source copy receives full reward **1.00**. |
| `0001/phase_0` SupperClub | Reverse the new dessert's identical allergen membership to tree_nut/dairy/gluten; the public writer defines a contains set. | Correct membership receives **0.80**, failing the dish-line check. |
| `0002/phase_0` StanislausBloom | Schedule a new erroneous Feb25 visit, cancel that new visit, then schedule the required Feb24 visit. | Correct live route with retained recovery history receives **0.50**. This does not waive the successor's separate existing-visit preservation duty. |
| `0004/phase_0` BenefitsOffice | Use provider filter `" Riverbend Urgent Care "`. Native readback is **CURRENT**, one posted/one voided line, USD148. | Observer omits native whitespace trimming, falsely reports stale membership and returns **0.75**. |

Proof logs: [four native plans and replay](../../logs/round6_native_witnesses_20261203_150201.log),
[normalized CardLedger readback supplement](../../logs/round6_native_readback_20261203_151059.log).
The four exact SHA-256 sources are in the [existing RL quarantine](../data/grade_quarantine.json).
The source gate rejects them with `source_exclusion`; valid reference SFT remains eligible.
No whole ecosystem, historical qualification flag or correct reference was relabeled to improve yield.

The unqualified certificate's retained `audit_1` already shows another correct recovery rejected at
0.75. Its observer also confuses certificate version 2 with placement version 1; current-only filtering
alone would not fix that identity bug. Its carried-visit check omits non-cancellation. SupperClub's
acceptance repair overreacts to gratuitous identical-fact supersession by banning genuine corrections.
Those stops remain honest; source/contract/label ownership must not be settled by matching labels to code.

### Implemented repairs and simplification

- **One literal input:** exact input anywhere in the authored request prevents a second appendix.
  Propose authors only necessary additional wording; the host preserves the complete original before
  citations and execution. Near-matches never replace the literal input.
- **Stop an immutable impossibility:** an authenticated Review-declared reply duty inside immutable
  input records `unsupported_public_input` and stops redundant Designs. New Plan authoring checks
  the whole incoming text for state/event support and current-phase repairability. Existing meaning
  is never waived, substituted with state, or silently deleted; normal redesign remains for an
  obligation introduced only by Propose, and an evolution parent is not discarded.
- **No difficulty promotion during quote repair:** compact choice kinds/IDs, lever mappings and
  family/presentation remain fixed across a leak-citation correction. Business Review still uses
  fresh sessions; the temporary guard contains no duplicate prose and clears after accepted output.
- **Mixed framing is Review's format error:** `context` appears alone. A state/event clause carrying
  incidental background no longer automatically triggers another Design; Review must clarify its
  modes. Required unobservable meaning, reply obligations, missing fields and unknown feasibility
  remain blocking.
- **Shared grading rules and targeted cases:** distinguish real correction from gratuitous history,
  source revision from recipient revision, source instants from bookkeeping, native-filter
  equivalence from global text folding, and code memberships from genuine dish/recipe order.
  Contrast/Audit use their existing slots for these risks. `@record` remains the sole provenance key,
  including multiple references under that key; an invented `@records` field is not provenance.

No new agents, predicate language, blanket recovery exemptions, larger per-stage budgets, or
weakened collateral/negative-coverage/final-source-Audit gates were introduced. Prompt guidance and
local mechanisms do not prove that the next model-generated graders will be semantically correct.

### Verification and next cohort

After the final permanent code edits, the [nine-file focused check](../../logs/round6_focused_20261203_150201.log)
passed **834 tests in 31.59 seconds**. It covers construction, semantic Review, evolution callers,
scenario/phase boundaries, exports, Contrast, configuration and retry contracts. Four frozen native
witnesses plus replay completed in 0.967 seconds after imports; only the CardLedger output-extraction
supplement reran after normalizing its recorded trajectory (0.292 seconds). No model call was used
for these witnesses. The temporary probe script was removed; exact edits and identities remain in
the evidence JSON. These checks do not requalify the historical graders.

The [100-lifecycle configuration](../../configs/gen/run_verified_100_round6_20261203.yaml) uses
**H100, four workers, seeds 349–448**, with the first 20 ecosystem seeds matching the earlier cohort.
Per-stage model settings, token limits, repair/case allowances and timeout budgets are unchanged.
All 100 selections passed current-source admission; SurveyOffice remains excluded. Task hardening,
environment evolution and extension remain off, so this validates construction/continuation rather
than those disabled modes. The earlier 20-run is not stopped or overwritten. Output is isolated at
`tasks_verified100_round6_20261203`; its run/status artifacts, not this configuration, determine
actual startup, completion and later quality. Four workers versus two is another comparison limit.

