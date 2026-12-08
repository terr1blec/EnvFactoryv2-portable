# Training evaluation

Independent evaluation of generated ToolAgent tasks lives in
[`toolagent/`](toolagent/README.md), with presets in `configs/eval/` and the entry
`python -m src.eval.toolagent`. The benchmark adapters documented below serve
Slime training evaluation.

Slime calls `src.eval.eval_rollout.eval_rollout` before training and at the
launcher's evaluation interval. Evaluation builds an independent benchmark
dataset and tool manager; it does not depend on the training environment registry
or the format used to save training-task environments.

## Tool rendering boundary

Slime rollouts and standalone local SGLang evaluation render prompts with the
configured checkpoint's official tokenizer, passing tool schemas through
`apply_chat_template(..., tools=tools or None, tokenize=False,
add_generation_prompt=...)`. Their textual tool-call parsers remain responsible
for reading raw model output. Only newly appended tool observations and user
turns are tokenized: generated token IDs, log probabilities, loss masks, and
cached prefixes remain authoritative. Live assistant history retains textual
content with the tokenizer's existing reasoning policy, not reserialized calls.
The suffix-delta renderer also accepts role-delimited official templates that
do not emit EOS, such as GLM-5.3-Flash. A literal EOS inside message content is
not a completed-turn boundary. The renderer falls back to the tokenizer's own
rendering when history is not a stable prefix, without appending its prefix
probe; there are no hand-written function-calling templates or family guesses.
The checkpoint must supply a working chat template: retaining a text parser
does not supply a missing renderer (DeepSeek-V4's official encoder is a separate
interface, not a generic Hugging Face chat template).

API generation instead registers structured tools with the SDK for either
Chat Completions or Responses. Tool documentation used for planning or grading
is semantic context, not a substitute for API tool registration. Local tokenizer
rendering and API registration are separate paths; neither injects a custom
function-calling template into instructions.
The API backend uses the native parser regardless of the raw `tool_format`;
that format selects a checkpoint parser only for local SGLang inference.

## AutomationBench

The default configuration in `configs/slime/slime_config.yaml` selects
[AutomationBench](https://github.com/zapier/AutomationBench) at commit
`4a8e1061254004d9dac807054eed33fad7d1ff14`, with `verifiers==0.2.1` for its official
tool-schema conversion. We retain the upstream task builders, simulated world,
tools, and executable assertions. The six public domains (sales, marketing,
operations, support, finance, and HR) supply 600 tasks. `simple` is an optional
200-task diagnostic domain, excluded from the default score.

The default `limited_zapier` mode exposes only the tools listed in each task's
`zapier_tools`, matching upstream's per-task tool filtering. The worker enforces
that task's tool allowlist independently of the caller. Set `eval_tool_mode: zapier`
to expose `search_tools` and `execute_tool` over the full Zapier catalog, or `api`
to expose `api_search`, `api_fetch`, and `base64_encode`. All three modes use the
same upstream tasks and native assertions; tool mode is recorded in the task and
terminal-state protocol, so results from different modes cannot be mixed.
The pinned upstream catalog omits its existing `slack_find_user_by_id` function
from `ALL_TOOLS`, although public task `hr:5007` requires it. The adapter registers
that original function in memory for direct and discovery modes and records
`tool_registry_patch: register_upstream_slack_find_user_by_id_v1` in the protocol.
Task data and native assertions remain unchanged. Launcher preflight constructs,
closes, and grades every selected task before GPU startup.
Documentation is part of the tool response, so
evaluation does not apply the training tool-response truncation limit. Each task
receives one model rollout, sampled with Qwen3.5's thinking-mode settings (temperature 0.6, top-p 0.95, top-k 20), with up to 50 interaction rounds.
`--eval-max-response-len` bounds each model call, not the episode: upstream
verifiers sets no total completion limit. `--eval-max-context-len` bounds the
whole conversation. The GRPO launcher defaults to 32768 tokens per call and a
131072-token context; repeated tool observations also consume that context.
Pass a larger `--eval-max-context-len` after the launcher command when the serving
engine allows it. Every saved sample records `eval_protocol.response_budget:
per_call`. Earlier runs without that field may have used a cumulative episode
budget; compare their deployed rollout code before comparing scores.
The round limit counts model responses, matching the pinned upstream runner:
calls emitted on the last permitted response are recorded as attempts but are
not executed. At a budget stop, native assertions still grade the world produced
by earlier executed calls; truncation is reported separately.

Tools run against an isolated in-memory world. Reward uses deterministic Python
assertions, including the upstream treatment of assertions satisfied initially;
it does not call an LLM judge. The adapter grades the world actually produced by
executed calls, so a recorded but unexecuted last call cannot receive credit.
As in upstream's rubric, an assertion that raises scores the task 0 and keeps it
in the denominator; the error is recorded in `rubric_errors`, not reported as an
evaluator failure.
The tool worker has model credentials removed and network access blocked.
Upstream optional ChatGPT helper tools use their offline simulated behavior under
this protocol. Model inference itself still runs through the configured SGLang
service, as it does for training.

The primary metric is strict task completion (`task_completed_correctly`);
partial credit and per-domain results help diagnose failures. Runtime/evaluator
errors are reported separately from model task failures. Keep the benchmark
revision, tool mode, domains, seed, response/context limits, round limit, and
sampling settings fixed when comparing checkpoints. These are public development
scores; the official leaderboard uses a separate private task set.

By default, `eval_fail_on_error: true` aborts an evaluation containing ungraded
tasks instead of publishing a misleading model score. For diagnosis only, setting
it to `false` retains the attempted-task denominator and reports the ungraded
count and rate explicitly. Tolerated evaluator failures contribute zero to both
raw sample scores and aggregate scores; partial credit also retains the full
attempted-task denominator. The `simple` domain never contributes to the public
overall score.

## Install and launch

AutomationBench requires Python 3.13 while the Slime environment may use 3.12.
Its worker runs in a separate CPU environment; installing it does not upgrade the
training interpreter or install a second GPU training stack.

```bash
# Example if the cluster uses Conda and has no Python 3.13 interpreter:
conda create -n automationbench-bootstrap python=3.13
EVAL_PYTHON_BIN="$(conda run -n automationbench-bootstrap python -c 'import sys; print(sys.executable)')" \
  bash scripts/eval/setup_automationbench.sh

# Or use any existing Python 3.13 interpreter directly:
EVAL_PYTHON_BIN=python3.13 bash scripts/eval/setup_automationbench.sh
```

The setup script clones a clean pinned checkout at `../AutomationBench`, creates
its `.venv/`, installs upstream dependencies at the versions in upstream's
`uv.lock` (exported to `scripts/eval/automationbench-constraints.txt`; openai-agents
renders the tool schemas), and writes an installed-package
snapshot to `.venv/toolagent-requirements.freeze.txt`. It refuses to overwrite an
existing checkout at another revision or one with modified or untracked source files. Set
`AUTOMATIONBENCH_ROOT` and `AUTOMATIONBENCH_VENV` before setup to choose other
locations; export the `AUTOMATIONBENCH_ROOT` and `TOOLAGENT_EVAL_PYTHON` paths printed
afterward when launching training.

For a cluster without internet access, transfer a clean checkout including its
Git metadata and the required Python 3.13 wheels first. Setup honors pip's
`PIP_NO_INDEX=1` and `PIP_FIND_LINKS=/shared/wheels` settings for offline installation.

```bash
export AUTOMATIONBENCH_ROOT=/shared/benchmarks/AutomationBench
export TOOLAGENT_EVAL_PYTHON=/shared/benchmarks/AutomationBench/.venv/bin/python
bash scripts/slime/run_grpo.sh
```

These absolute paths must exist on every Ray node. The benchmark checkout and
runtime stay on shared storage rather than being included in Ray's project
upload. The launchers check the runtime before starting Ray or creating training
artifacts. They do not install benchmark packages automatically.

The YAML options `eval_automationbench_root` and `eval_python` override these
environment variables when explicitly set. `eval_domains`, `eval_ratio`,
`eval_samples`, and `eval_seed` control a reproducible evaluation subset.
The ratio applies within each domain; `eval_samples` caps the total after the
selected domains are interleaved. The default evaluates all 600 public tasks.
`eval_max_concurrent` bounds concurrent benchmark rollouts; the default is 64.

## BFCL v3 multi-turn

`eval_dataset: bfcl_v3` evaluates the four BFCL v3 multi-turn categories (base,
miss_func, miss_param, long_context; 200 tasks each). Questions, ground truth,
and function docs are copied from upstream Gorilla `6ea5797`, which now publishes
these categories under `BFCL_v4_*` file names; the function backends and the
state/response checker match that revision. Data and backend must move together: upstream changes
both in the same commits, and an older ground truth replayed on a newer backend
records failure states as the reference.

Place that pinned dataset under `data/bfcl_v3/`, including the category JSON,
`possible_answer/`, and `multi_turn_func_doc/` files. The dataset is external to
the source package; configure `eval_data_dir` or `BFCL_EVAL_DATA_DIR` to select
another local copy. Runtime does not download benchmark data automatically.

The prompt follows upstream's Qwen FC handler: no added system prompt, the
Python 3 hint on the initially available function docs, and held-out functions
announced in a user message with upstream's prompting template. As upstream, an
announced function appears only in that message; the rendered tool list does not
change. Unlike upstream's handler, which hard-codes Qwen3's JSON tool-call template,
the prompt uses the model's own chat template. Live calls run through the grader's
executor. A user turn may execute at most 20 steps (upstream's
`MAXIMUM_STEP_LIMIT`); exceeding it ends the rollout. As upstream, a rollout that
misses a later user turn fails, and one stopped on its last turn is graded as it
stands. `eval_max_interaction_turns` still caps the whole conversation, so
raise it above 50 for BFCL. The score is the mean over all selected tasks, which
equals the mean of the four category scores when every category is complete.
BFCL is kept for historical comparisons; AutomationBench is the default.

## Add a benchmark

`src/eval/backend.py` dispatches built-in benchmark names and supports an explicit
`eval_backend: your_package.benchmark_backend` module in custom configuration.
Keep benchmark-specific dataset loading, tool state, and scoring in that module.
The common rollout layer handles model generation and concurrency.

Implement the same three operations as the built-in backends:

- `build_eval_rows(args)` constructs prompts, hidden labels, and replay metadata.
- `create_eval_manager(args, metadata)` creates an isolated tool manager for one task.
- `grade_sample(args, sample, **kwargs)` returns the task score and diagnostics.

Use the manager contract in `src/eval/base.py`, keep hidden assertions and initial
state out of model-visible prompts, and score only calls that actually executed.
Report infrastructure errors distinctly. Set a stable benchmark name in
`eval_dataset`; adding a custom module does not require modifying the generator
or Slime rollout code.

```yaml
eval_dataset: my_benchmark
eval_backend: my_package.evaluation.backend
```

Rows may set `eval_domain` for domain metrics and `eval_scored: false` for a
diagnostic group excluded from the overall benchmark score. A grader returns
`score`, `success`, and `graded` in `[0, 1]`, with optional `partial_credit`.
`graded: 0` denotes an evaluator failure, rather than an ordinary unsuccessful
task. The default `eval_fail_on_error: true` prevents publishing a checkpoint
score when such failures occur.
