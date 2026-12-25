# ToolAgent Evaluation

Independent evaluation of ToolAgent tasks: freeze inputs and environment code,
run API or SGLang solvers, judge executed evidence, and aggregate pass@k.
Evaluation budgets and settings are independent of Slime training.
For read-only recovery of saved scores, use [saved score reconciliation](<SCORE_RECONCILIATION.md>).

## Layout

| Path | Purpose |
| --- | --- |
| `src/eval/toolagent/` | Python package and CLI |
| `core/` | Configuration, task loading, evidence storage and exports |
| `runtime/` | Solver backends, isolated tool sessions and rollout |
| `evaluation/` | Grade functions, LLM judging and metrics |
| `ui/` | Terminal progress and trajectory display |
| `configs/eval/` | General presets for DeepSeek 4.1 and Qwen 9B |
| `src/app/eval_viewer/` | React viewer for saved results |
| `outputs/eval/runs/` | Legacy saved runs; new runs default to system temp scratch |
| `data/eval/toolagent/` | Optional imported evaluation datasets |

Repository paths resolve from the ToolAgent root. The neighboring
`src/eval/automationbench/` and `src/eval/bfcl_v3/` packages provide training
benchmark adapters; this package provides independent evaluation of generated tasks.

## Run

Install the root `requirements.txt`, configure model credentials in `.env`, and
run from the repository root. Keep credentials in environment variables, referenced
with `api_key_env` in YAML.

```bash
# API preset: RL JSONL with its bundled envs/ directory.
TOOLAGENT_ROOT="$PWD/data/slime_rl" python -m src.eval.toolagent \
  --input data/slime_rl/train.jsonl

# Existing SGLang service; set QWEN_CHECKPOINT and QWEN_ENDPOINT.
TOOLAGENT_ROOT="$PWD/data/slime_rl" python -m src.eval.toolagent \
  --input data/slime_rl/train.jsonl --backend sglang

# Qwen 9B via API.
python -m src.eval.toolagent --config configs/eval/eval_qwen9b.yaml \
  --input data/slime_rl/train.jsonl --samples 4

# Task bundles: require a current standalone passed grade and save metrics in phase/eval/.
python -m src.eval.toolagent --task-dir ../ToolAgent-data/tasks \
  --config configs/eval/eval_ds41.yaml --require-grade --judge-mode grade

# Bind an existing run without running a solver or grader.
python -m src.eval.toolagent bind --run-dir /path/to/existing/run \
  --task-root ../ToolAgent-data/tasks --judge-mode grade

# QueryGen checkpoint: committed phase openings, LLM Judge by default.
python -m src.eval.toolagent --query-json path/to/query_checkpoint.json
```

RL presets default to 8 independent samples and both Grade and LLM judging.
QueryGen checkpoints default to 4 samples and LLM judging; Grade requires a
qualified `grade_fcn`. Use `--row` for one RL record, `--judge-mode llm|grade|both`
to select judges, and `--display normal|full|quiet|progress` for terminal output.
Shared runtime defaults are bundled in
[core/runtime_defaults.yaml](core/runtime_defaults.yaml); custom YAML can override them.
Both presets use `query_defaults` for checkpoint sampling and judging.
Set `EVAL_DEEPSEEK_MODEL`, `DEEPSEEK_OFFICIAL_BASE_URL` and
`DEEPSEEK_OFFICIAL_API_KEY` for the DS41 solver and the LLM judge.
Qwen 9B via API uses `QWEN_BASE_URL` and `QWEN_API_KEY`.

DeepSeek V4.1 Flash always runs at `reasoning_effort=high`: config loading pins it
under `generation.extra_body` (`reasoning.effort` in `responses` mode) for any
solver or judge whose model ID contains `deepseek_v41_flash`, and rejects an
explicit `medium`, which the gateway refuses. Set another supported effort
(`low`, `xhigh`, `max`) only when an experiment needs it; the resolved value is
part of the run manifest.

The `--backend sglang` shortcut selects the Qwen preset's local solver using
`QWEN_CHECKPOINT` and `QWEN_ENDPOINT`. For pass@8 with only the frozen grader,
use `--samples 8 --judge-mode grade`.

The same runner is available to async pipelines without changing their working directory:

```python
from src.eval.toolagent import evaluate

result = await evaluate(exported_rl_path, samples=4, judge_mode="both")
# Resume without supplying new input or configuration.
result = await evaluate(run_dir=result["run_dir"])
```

The result includes `run_dir`, `complete`, `exit_code`, per-judge `reports` and
an optional `comparison`. `complete=False` indicates unresolved execution or
judging records; a valid unsuccessful solution is still a completed sample.

## Evidence and resume

New runs use a temporary run workspace by default (override with
`TOOLAGENT_EVAL_WORK_DIR`); canonical phase evidence still writes to each task's
`<phase>/eval/`. Passing `--run-dir` keeps the complete run workspace explicitly.
Each workspace contains `README.md`, full `results.json`, compact `report.json`,
live `progress.json`, summary Markdown and `console.log`. The `details/` directory
holds frozen tasks, private grading inputs, attempts, judgments, environment source
and implementation snapshots. Snapshots include both `src/eval/toolagent/` and
`configs/eval/`.

```bash
python -m src.eval.toolagent prepare --input data/slime_rl/train.jsonl \
  --run-dir /tmp/toolagent-eval/check
python -m src.eval.toolagent --run-dir /tmp/toolagent-eval/check
python -m src.eval.toolagent inspect --run-dir /tmp/toolagent-eval/check
python -m src.eval.toolagent replay --run-dir /tmp/toolagent-eval/check --sample 0
python -m src.eval.toolagent judge --run-dir /tmp/toolagent-eval/check \
  --judge-mode llm --judge-id review2 --judge-config /path/to/judge.yaml
python -m src.eval.toolagent summarize --run-dir /tmp/toolagent-eval/check
```

Prepare freezes the run settings without calling a model. Resume reuses completed
attempts and judgments; earlier retries remain in history. Replay reads saved
evidence without loading a backend or environment. Changed inputs or settings
require a new run directory; changed judging settings require a new judge ID.
For bundled RL environments, set `TOOLAGENT_ROOT` to the dataset directory before
preparing the run.

## Task-local evaluation and grading compatibility

Task bundles accept roots, cohort folders, batches or committed phase folders.
By default the loader skips phases marked excluded or review; `--require-grade`
also requires a current `grade.json` with `status: passed`, `eval_grade_safe: true`,
and matching input/reward hashes. `--ignore-grade` is an explicit diagnostic bypass
of selection, not a waiver of Grade's qualification checks. These flags are mutually
exclusive. A standalone safe audit can qualify a legacy grader without a trust flag;
freezing verifies its actual prompt, opening and environment. An explicit
`grade_trustworthy: false` or an existing qualification blocker remains unsafe under
the original Task Grade policy; a semantic pass alone does not override it.

Attempts and judgments are stored in `phase/eval/`. Matching runtime and solver
fingerprints permit rollout reuse across runs; a changed grader does not force a
new rollout, but its old score is never reused as a new judgment. Session mismatches
invalidate judgments and cached solver metrics. Each solver report uses planned
sample denominators; `summary.json` combines only compatible fingerprints. Optional
`--student-solver` and `--teacher-solver` select routing diagnostics and do not export
training data. `--no-bind-tasks` disables both task-local reuse and writes.
QueryGen checkpoints with saved lifecycle and phase IDs can also bind through
`--task-root`, even when the checkpoint is outside its task bundle.

Set `--output-dir <output_dir>` to store phase evidence separately under
`<output_dir>/tasks/<lifecycle_id>/<phase>/eval/`. It uses the same `attempts/`,
`judgments/`, `solvers/`, and `summary.json` layout. Hierarchical runs use
`eval_hierarchical/`. The corresponding YAML and Python API option is `output_dir`.
New runs freeze this setting for resume. To export a saved run to a different
root without sampling or judging, use
`bind --run-dir <run_dir> --output-dir <output_dir>`.

For folder exports, pass `--eval-root <output_dir>` to `src.data.process_data`
to read receipts exclusively from that root. Grade and environment inputs still
come from the original task bundles. With `--tool-protocol hierarchical`, export
uses native hierarchical receipts when the phase has an `eval_hierarchical/`
directory and otherwise converts direct evidence from the same root.

Saved attempts are immutable within a session. If you manually change a trajectory,
state or reply, create a new attempt session and rejudge it; session matching cannot
detect an edited record that keeps its old session ID. Boolean verdict completeness
and raw reward coverage are separate: missing or non-finite rewards keep reward
aggregates null, even when valid boolean verdicts complete pass@k. Use trusted local
task trees; path checks do not sandbox hostile symlinks inside evidence directories.

Existing `phase/eval/summary.json` is not updated merely by upgrading the code.
Run `bind` on the corresponding saved evaluation run to rebuild summaries without
model calls or executing a grader. Rejudging is a separate `judge` action. This
restoration does not change existing reward files, judge records or GradeGen policy:
legacy rewards retain state/tool scoring, while graders with a host-frozen answer
contract retain the current delivery check. In particular, the source diff in
`src/gen/grade_gen/grade.py` describes generation/binding, not a replacement for each
saved phase's `reward.py`. Record the runtime revision when comparing regrades.
Task Grade retains the historical tool/state reference precheck for legacy graders;
independent solver grading also supplies the closing reply. A non-host legacy grader
that directly requires reply text can therefore fail the Task Grade precheck while
passing independent grading. Host-frozen answer-delivery contracts are checked in both.

Grade preserves the original grader's reward and errors. Strict success also
requires normal rollout completion. LLM Judge evaluates the same saved evidence
independently. Metrics retain planned-sample denominators and identify incomplete
judgments separately.

## Viewer and historical runs

The [results viewer](../../app/eval_viewer/README.md) imports full results,
compact reports, session JSON and curated Markdown reports without executing
solvers or graders.

This package replaces the former root `Evalsystem/` directory. Use
`python -m src.eval.toolagent` and `from src.eval.toolagent import evaluate`.
Existing runs remain readable in both the old flat layout and the `details/`
layout; pass their directory directly with `--run-dir`. Frozen historical paths
and provenance are preserved. The `evalsystem-report` and `evalsystem-session`
format identifiers remain unchanged for saved-file compatibility.
