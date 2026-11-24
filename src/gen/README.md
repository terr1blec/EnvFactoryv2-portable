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
```

`run_gen.py` runs ScenGen → QueryGen → GradeGen
on maintained environments. When `env_gen.evolve: true`, EnvGen evolves the shared
environments after each lifecycle. EcoGen assesses reused workflow ecosystems when
`eco_gen.enable_envs_extension: true`, builds missing members and grades the resulting workflow.
Create new ecosystems with `run_ecogen.py`.
Reuse samples each currently usable ecosystem with probability proportional to its
member count, then samples a target environment uniformly within that ecosystem.
Weights are read from the current registry for every selection; previous scheduling
attempts do not affect sampling. An unavailable or unknown requested ecosystem fails selection.

The maintained library uses `configs/environment_config.json` and
`configs/ecosystem_config.json`. Keep these as the canonical registries instead of
creating versioned or per-run config copies. Saved task folders own their frozen
environment bindings, so library updates do not change previous tasks. An ecosystem
is a shared setting with independent operator roles; a lifecycle need not use every member.
The canonical profiles select the verified `envs_new` library (257 environments in
22 ecosystems). Source paths and provenance are retained; `_new` and versioned
launch configs and previous registry snapshots are removed. EcoGen uses the live
canonical ecosystem registry as catalog context.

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
| Query: `max_task_evolve`, `task_evolve_levels` | `2`, `[easy, medium]` | Task evolution only if rounds are nonzero, parent level is eligible and soft deadline allows starting it. |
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

Count `lifecycles_completed`, `valid_tasks`, and `qualified_graders` separately.
QueryGen can commit a valid task whose grader failed, and a completed lifecycle
can have no qualified grader. A qualified grader passed its available evidence
gates; this does not prove full reward fidelity. The selected valid reference advances
the lifecycle regardless of grader qualification; no solver runs during generation.
Graders read tool use and final state only, never the final reply.
New bound graders use GradeGen policy 11: exact identity/value comparisons, assertion-linked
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

Tests are organized by subsystem rather than individual fixes. Keep behavioral,
boundary, publication and qualification regressions in those suites; do not add
separate wording, forwarding or duplicated sample suites.

Native SDK rejection results use the same unknown-tool and JSON-object argument
errors as host replay, so a corrected call does not invalidate its trajectory.

Keep parser recovery in `tests/test_tool_parsers.py` and contract-bound stage-output
and retry recovery in `tests/test_retry_contract.py`. After changing shared fixtures, run the complete suite:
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

