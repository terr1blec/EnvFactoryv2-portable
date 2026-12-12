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
`reasoning_effort` and `max_tokens`; EnvGen Code retains a 262144 default budget,
its interactive Judge uses 16384, and static Grade retains 65536. `effort_cap` and
`max_tokens_cap` apply to all agents, including overrides.

Static environment/ecosystem rubric grading uses `agent_settings.grade` in its stage
YAML. Move any grade-specific overrides previously placed under `judge` or `ecosystem`
to `grade`; those interactive overrides no longer control static diagnosis. Canonical
model/effort/budgets are unchanged, and endpoint-wide caps still apply.

The shared config uses `model: deepseek`. Configure
`DEEPSEEK_MODEL`, `DEEPSEEK_API_KEY` and `DEEPSEEK_BASE_URL` in `.env`. Use a LiteLLM
identifier with its provider prefix. Launch variables take precedence over `.env`.
Run `.venv/bin/python scripts/gen/run_gen.py`.

On HPC4, select `deepseek-hpc4` for the cluster's DeepSeek Flash gateway.
The HPC4 checkout links `.env` to `../deepseek/.env`. Set `HPC4_DEEPSEEK_BASE_URL`
to the relay's `/internal/v1` URL, `HPC4_DEEPSEEK_MODEL=openai/internal/deepseek-v4.1-flash`,
and supply `DS_API_KEY`. LiteLLM uses the `openai/` prefix to select Chat
Completions and sends `internal/deepseek-v4.1-flash` to the relay.
The `Native` configuration's 131,072-token request cap passed a short tool round trip.

```bash
GEN_MODEL=deepseek-hpc4 .venv/bin/python scripts/gen/run_gen.py --ecosystem AirCapitalMRO
```

`model_family: Native` passes function schemas through Chat Completions `tools`;
SDK callbacks dispatch calls to ToolManager. GPT/Responses families use the same
adapter over the Responses API. The host owns tool-round budgets, isolated worlds
and replay evidence. `DeepSeek-V4` remains available for raw DSML text endpoints.
Unknown native tool names return an error to the model for correction within the
existing turn limits.
Chat Completions requests explicitly declare identity request/response encoding. This matches
the plain JSON transport and avoids gateway gzip-decoder failures; model selection and retry
budgets are unchanged.


## Cost and retry telemetry

Every `_run_agent` call writes one `agent_run` row to the `_telemetry` bucket of its
stage log. The row has a random `run_id`, UTC start and end times, a monotonic
duration, the outcome and retry counts by category. The duration is the elapsed
wall time of the whole Runner invocation. It includes waiting at the concurrency
gate, retry backoff and tool execution, so it is not provider latency; each request
row keeps its own duration. Concurrent runs overlap, so summed durations exceed the
stage's wall time. Failed and cancelled runs are
written and snapshotted to `in_progress/` too. Each network attempt is a request row
with a random `request_id`, including context-shrink, reasoning-replay and degenerate
resends. Its `usage` comes only from the provider. A stream without provider usage
records `usage: null`, even when LiteLLM estimates tokens. Output-contract, turn-limit,
context-overflow and missing-tag retries are separate `retry` rows. Rows hold no
prompts, keys or URLs. Raw usage capture supports OpenAI-compatible Chat Completions
(including DeepSeek and hosted vLLM) and Responses. Other native provider formats
record `usage_status: unsupported_transport` and unknown usage and cost, not a
claim that the provider omitted usage. The report counts these separately.

Costs come only from the optional `prices` table in `gen.yaml`. Keys are exact
transport model ids as logged in `usage.model`. Prices are per million tokens:

```yaml
prices:
  openai/deepseek-v4-flash: {currency: USD, input: 0.15, cached_input: 0.003, output: 0.6}
```

These numbers illustrate the format only. Verify current provider prices before
you use them. The table is empty by default, so new costs are unknown rather than
zero. `cached_input` defaults to `input`. A different cache rate leaves a request
unpriced when the provider omits cache tokens. Each request row keeps the price it
used. The built-in table in `src/utils/pricing.py` remains only for viewing old logs.

Each run record (`run.json` or `log_v5/runs/<run_id>.<stage>.json`) captures the
source state when its `recorded` stage starts in `run_gen`, `run_envgen` or `run_ecogen`:

| Field | Value |
| --- | --- |
| `commit` | `HEAD`, or `null` when unknown |
| `worktree_clean` | `true`, `false`, or `null` when Git state is unknown |
| `dirty_files` | Sorted changed source paths, or `null` when unknown |
| `diff_sha256` | `""` when clean, a sha256 when dirty, `null` when unknown |
| `source_provenance` | `status` (`known` or `unknown`), `scheme`, `require_clean`, `excluded`, then `changes` (path to `M`, `A`, `D`, `T`, `U` or `?` for untracked) or the `reason`, and `startup` after a passing entry check |

Changed source paths are staged and unstaged changes against `HEAD`, deletions
included, plus untracked files Git does not ignore. Renames appear as a deletion and
an addition. Scheme `git-worktree-v1` hashes each path's index entry and worktree
bytes, so it covers staged-only changes and untracked contents. Submodule source
includes its commit and recursively fingerprinted dirty contents. Unreadable or
unverifiable source has an unknown fingerprint, never a hash of an error message.
No diff text is stored. Gitignored files, the data folders `data/`, `data_v*/`, `tasks/`, `task/`,
`tasks_recovered/`, `outputs/`, `log/`, `log_*/`, `tmp/` and `temp/`, a
`TOOLAGENT_ROOT` inside the checkout, and untracked `.env*`,
`*.pem` and `*.key` files are excluded. Environment libraries and registries under
`envs_*/` and `configs/` are source. Records written before this scheme hashed the
`git diff HEAD` text, which omitted untracked files.

A dirty tree is recorded and the run continues. With `GEN_REQUIRE_CLEAN_WORKTREE=1`,
`run_gen`, `run_envgen` and `run_ecogen` check the source once at entry, before any
batch folder, generator or model request. A dirty tree writes
`log_v5/runs/<run_id>.<stage>.json` with `outcome: "rejected"` and
`error_type: "DirtyWorktreeError"`, then exits. Unknown Git state never rejects a run.
After a passing entry check, environments that the run publishes into `envs_*/` or
`configs/` appear in later stage records but do not reject them. Those records keep
the entry snapshot in `source_provenance.startup` (`commit`, `worktree_clean`,
`diff_sha256`). Other callers of `recorded` apply the same check at each stage.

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
declared keyed upsert. EnvGen reserves modest local tool room beyond required handoff endpoints;
EcoGen repair uses fresh concrete native blockers without redundant static rubric grading.
Audit preflights direct edits before execution. A final-source direct plan that cannot execute
before judging may receive one accounted replacement per bound implementation; failed labels,
duplicate cases and replay failures receive none. Consumer, witnessed repair and atomic
publication guarantees remain unchanged. No extra model agent or evidence mode is added.


## Tool schema identity

New candidates use schema exporter **3**, which keeps the structured exporter-2
contract while representing Python `object` leaves as JSON values rather than
requiring every dictionary value to be another object. This matches actual
OpeningBoard, FieldDesk and TitleIndex public inputs. Concrete field types,
TypedDict required keys and unsupported-annotation checks remain unchanged.

Historical exporters **1 and 2** retain their exact schema/documentation hashes.
Saved tasks keep their recorded version; unmarked historical tasks remain v1.
Pending v2 generation caches do not match the current-version guard and must be
revalidated, not rewritten or re-signed. A corrected tool schema supplies no
fresh source-grade, workflow-grade, permission or model-quality evidence.

## Generate tasks

```bash
.venv/bin/python scripts/gen/run_gen.py --ecosystem AirCapitalMRO

# Create a new ecosystem for approximately 15% of batches (the default).
.venv/bin/python scripts/gen/run_gen.py --num-batches 20 --concurrency 3 --enable-envs-extension

# Resume a whole task, or branch from a saved phase.
.venv/bin/python scripts/gen/run_gen.py --resume tasks/<task_name>/phase_1
```

`run_gen.py` runs ScenGen → QueryGen → GradeGen
on maintained environments. When enabled, EnvGen evolves the shared environments
after each lifecycle. EcoGen designs new ecosystems and, when extension is enabled,
assesses reused ecosystems before building missing members and validating handoffs.
Reuse samples each currently usable ecosystem with probability proportional to its
member count, then samples a target environment uniformly within that ecosystem.
Weights are read from the current registry for every selection; previous scheduling
attempts do not affect sampling. An unavailable or unknown requested ecosystem fails selection.

The maintained library uses `configs/environment_config.json` and
`configs/ecosystem_config.json`. Keep these as the canonical registries instead of
creating versioned or per-run config copies. Saved task folders own their frozen
environment bindings, so library updates do not change previous tasks. An ecosystem
is a shared setting with independent operator roles; a lifecycle need not use every member.
The canonical profiles select the verified `envs_new` library: 257 registered
environments, with 109 unique members across 22 ecosystems and 148 standalone
environments outside those ecosystems. Source paths and provenance are retained;
`_new` and versioned launch configs and previous registry snapshots are removed. EcoGen uses the live
canonical ecosystem registry as catalog context.

Plan normally builds each phase's core work around 2–3 complementary systems. A new Plan
must open at least two environments when its supplied scope and lifecycle cap allow two;
one remains valid for a single-system scope or cap of one. Phase `envs` is cumulative:
later phases may retain the same set or add at most one system. Their new events should
change the operational focus and make cross-system contributions explicit, rather than
adding unused systems. Actual multi-environment use still needs validation from generated traces.

Run controls use CLI flags. Defaults are one batch, three concurrent batch slots and
`--ecosystem-probability 0.15`. Set it to `0` to reuse existing ecosystems only.
A creation batch designs and builds its new ecosystem before generating a lifecycle.
An explicit `--ecosystem` always reuses that ecosystem and cannot be combined with an
explicit `--ecosystem-probability`; a YAML `ecosystem_name` requires probability `0`.
A fixed `--seed` reproduces the creation choices; model outputs remain stochastic.

`--env-config` selects the EnvGen YAML and shared library for all stages.
`--eco-config` selects EcoGen settings for creation, extension and binding after
evolution. They default to `configs/gen/env_gen.yaml` and `configs/gen/eco_gen.yaml`.
`--enable-envs-extension` / `--no-enable-envs-extension` override its
`enable_envs_extension` setting (default true). On reuse, extension runs the existing
Design flow, which may add connected environments or leave the ecosystem unchanged.
Creation and extension share the existing serialized development lock; task generation
loads and freezes the resulting validated scope afterwards.
`--environment-config` and `--ecosystem-config` override
the selected library's registry paths. Stable stage budgets and agent settings stay
in YAML; explicit CLI values override them.

Use `--max-phases` for the phase cap, `--save-folder` for new task output (default
`tasks`), and `--evolve` / `--no-evolve` to override the EnvGen YAML's evolution
switch. `--batch-timeout` bounds creation, its lock wait and scenario generation
together; `--batch-soft-timeout` stops new phases and task evolution. Zero disables
either timeout. `--health-url` optionally checks provider readiness before a batch.
Required evolution validation that fails or remains incomplete makes the generation
command fail, while preserving completed task artifacts and its separate evolution outcome.

`--resume PATH...` continues task folders in place; a phase folder starts a new task
branched from that phase. Resumes run serially and use their frozen environment bindings.
`run_envgen`, `run_ecogen` and `bind_eco_env` select their YAML with `--config`;
EcoGen and binding also accept `--env-config` to select their member library.

Every entry point (run_gen, run_envgen, run_ecogen, bind_eco_env) reads model and transport
overrides through `Gen.load_config`: `GEN_MODEL`, `GEN_MODEL_FAMILY`, `GEN_FREQUENCY_PENALTY`,
`GEN_PRESENCE_PENALTY`, `GEN_MAX_TOKENS_CAP`, `GEN_EFFORT_CAP`,
`GEN_MAX_CONCURRENT_REQUESTS`, `GEN_CONNECTION_MAX_RETRIES`, `GEN_REQUEST_TIMEOUT`
and `GEN_IDLE_TIMEOUT`. Set
`GEN_DISABLE_WEB_TOOLS=1` on a cluster without internet; web tools are also off without
`ANYSEARCH_API_KEY`.

The existing `GEN_MAX_CONCURRENT_REQUESTS` launch variable overrides
`max_concurrent_agent_runs`; EcoGen shares this limit with its member builders, and
QueryGen shares it with GradeGen. Separate generator instances have separate limits.
`--concurrency` counts batches in run_gen, member builds in run_ecogen, or full
environment pipelines in run_envgen; it is separate from the agent-run limit set by
`GEN_MAX_CONCURRENT_REQUESTS`.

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

Shared handoff evidence requires finite JSON wire values, type-preserving public
readback, and native duplicate refusal without writes. Missing evidence is not an
implementation defect. See [execution evidence helpers](evidence.py).

## Develop environments and maintain membership

```bash
python scripts/gen/run_ecogen.py --ecosystem-guidance "A university and its regular partners"
python scripts/gen/run_ecogen.py --ecosystem AirCapitalMRO
python scripts/gen/run_ecogen.py --ecosystem AirCapitalMRO --no-enable-envs-extension --max-env-retries 1
python scripts/gen/run_envgen.py --environment-guidance "A payroll office" --num-envs 1
python scripts/gen/bind_eco_env.py
```

`ecosystem_guidance` describes the shared setting; `environment_guidance` describes
the desired environment. EcoGen passes both the ecosystem brief and environment guidance
to each member build. The shipped EcoGen YAML allows two parallel member builds,
with a shared limit of four agent runs and one additional attempt per missing member.
With a saved ecosystem name, `enable_envs_extension` defaults to true:
Design may add compatible members to that saved ecosystem to close workflow gaps;
it may also keep the ecosystem unchanged. Use `--no-enable-envs-extension` to resume
missing builds without redesigning. Existing contracts stay fixed, missing
members are built, and the expanded handoffs are validated together.
Binding handles currently unbound admitted
environments immediately, creating settings for those that fit no existing ecosystem.
It derives unfinished work from the registries; there is no threshold, flush, or pending file.
See [EcoGen](eco_gen/README.md) and [EnvGen](env_gen/README.md) for config and API details.

EnvGen also evolves existing environments. The curated profile defaults to `evolve: false`;
use `run_gen.py --evolve` to evolve after each lifecycle. Offline use `--evolve` or `--requests`:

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
| Standalone environment rubric grade and repair | `reports/environments/<Env>/<operation_id>/{grade.json,repair.json,plan.json,attempts/}` |
| Ecosystem brief, build, handoff and grade evidence | `reports/ecosystem/<Name>/<operation_id>/{spec.json,build.json,handoff.json,grade.json}` |
| Repair plan, reviews, sources and assessments | Same ecosystem operation folder: `repair.json`, `plan.json`, `baseline/`, `members/<Env>/candidate.py`, `candidate/`, `assessments/` |
| Published recovery requirements | Repair operation's `regression_suite.json` |
| Membership binding report | `reports/ecosystem/_bindings/<operation_id>/bindings.json` |
| Rejected generation artifacts | Uniquely named files in `rejected/` |

Only relevant files exist. Operation IDs are distinct from the process `run_id`;
multiple operations may share a run. Generation preserves the admitted version
before later edits, including unnamed research when Draft fails. Rubric grades reference
member assessments; native build summaries reference their joint ledger. Repair retains unchanged
sources in `baseline/` and changed sources in `members/`; its report and recovery
requirements publish in the same transaction as source and registries.

[Evolution](env_gen/README.md#evolution-storage) keeps each invocation's diagnostics under the
triggering batch. Raw logs and diagnostic reports cannot serve as independent evidence
for another evolution. Legacy files remain readable in place: repair still discovers
blockers in `logs/EcoGen`, and the viewer accepts historical `logs/EnvEvo` references
with the same path and symlink boundaries. Native handoff receipts remain the only
structured-ecosystem selection authority; static rubric grades are diagnostic reports.

`<library>/.pending_publication.json` is temporary rollback state, removed after
commit or recovery. `temp/` and agent `in_progress` files are scratch/checkpoints,
not evidence archives, and are cleaned on normal completion.

## Read results

Default production paths come from the stage YAML files:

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
Generated graders read tool use and final state only, never the final reply. The host checks
[requested answer facts](grade_gen/README.md#requested-answer-facts) in the reply separately.
New bound graders use GradeGen policy 15: exact identity/value comparisons, assertion-linked
Review coverage, requested answer-fact delivery, and a verified whole-request verdict for
check-passing evidence. Earlier qualification receipts keep their recorded policy and identity. Audit can reuse
the existing public plan executor for direct edits; independent labels and actual final-source
qualification remain required. See [GradeGen's reliability boundaries](grade_gen/README.md#reliability-boundaries).


Focused CPU-only offline checks (after installing the repository's test dependencies):

```bash
# Recount both registries and load/select AirCapitalMRO (canonical) and CarShare (xhy).
.venv/bin/python scripts/check_readme_registries.py
.venv/bin/python -m pytest -q tests/test_query_gen_construction.py tests/test_ecosystem_binding.py
```

The [registry check](../../scripts/check_readme_registries.py) uses the production
registry loader and ecosystem selector on each example's members. It needs no GPU,
model credentials, downloads or live model calls; it does not replay native proofs
or establish that every registered environment loads. Generation commands above
still require a configured model endpoint.

These checks cover construction and qualification safeguards. Assess live agent
performance from the actual traces and report the scope of any reproduced defect.

Keep all maintained Python test scripts directly under `tests/`; do not create
nested test directories such as `tests/gen/`.

Tests are organized by subsystem rather than individual fixes. Keep behavioral,
boundary, publication and qualification regressions in those suites; do not add
separate wording, forwarding or duplicated sample suites. After changing shared
test fixtures, run the complete suite:

```bash
python -m pytest -q tests
```


## Published environment library

The canonical registries `configs/environment_config.json` and
`configs/ecosystem_config.json` contain 257 registered environments: 109 unique
members across 22 ecosystems and 148 standalone environments. The xhy registries
contain 81 registered environments, all members of 13 ecosystems (no standalone
environments). Counts describe registry membership, not successful runtime admission.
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

