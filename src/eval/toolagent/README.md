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
| `configs/eval/` | Two general presets: `eval_api.yaml` and `eval_sglang.yaml` |
| `src/app/eval_viewer/` | React viewer for saved results |
| `outputs/eval/runs/` | Generated runs and frozen evidence |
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

# Custom configuration.
python -m src.eval.toolagent --config configs/eval/eval_api.yaml \
  --input data/slime_rl/train.jsonl --samples 4

# QueryGen checkpoint: committed phase openings, LLM Judge by default.
python -m src.eval.toolagent --query-json path/to/query_checkpoint.json
```

RL presets default to 8 independent samples and both Grade and LLM judging.
QueryGen checkpoints default to 4 samples and LLM judging; Grade requires a
qualified `grade_fcn`. Use `--row` for one RL record, `--judge-mode llm|grade|both`
to select judges, and `--display normal|full|quiet|progress` for terminal output.
Shared runtime defaults are bundled in
[core/runtime_defaults.yaml](core/runtime_defaults.yaml); custom YAML can override them.
The API preset reuses its solver and runtime for QueryGen inputs, with the
checkpoint-specific sampling and judging settings in `query_defaults`.
Set `EVAL_DEEPSEEK_MODEL`, `DEEPSEEK_OFFICIAL_BASE_URL` and
`DEEPSEEK_OFFICIAL_API_KEY` for the API solver and judge. The SGLang preset also
requires `QWEN_CHECKPOINT` and `QWEN_ENDPOINT` for its existing local service.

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

New runs default to `outputs/eval/runs/<timestamp>/`. Each run contains
`README.md`, full `results.json`, compact `report.json`, live `progress.json`,
summary Markdown and `console.log`. The `details/` directory holds frozen tasks,
private grading inputs, attempts, judgments, environment source and implementation
snapshots. Snapshots include both `src/eval/toolagent/` and `configs/eval/`.

```bash
python -m src.eval.toolagent prepare --input data/slime_rl/train.jsonl \
  --run-dir outputs/eval/runs/check
python -m src.eval.toolagent --run-dir outputs/eval/runs/check
python -m src.eval.toolagent inspect --run-dir outputs/eval/runs/check
python -m src.eval.toolagent replay --run-dir outputs/eval/runs/check --sample 0
python -m src.eval.toolagent judge --run-dir outputs/eval/runs/check \
  --judge-mode llm --judge-id review2 --judge-config /path/to/judge.yaml
python -m src.eval.toolagent summarize --run-dir outputs/eval/runs/check
```

Prepare freezes the run settings without calling a model. Resume reuses completed
attempts and judgments; earlier retries remain in history. Replay reads saved
evidence without loading a backend or environment. Changed inputs or settings
require a new run directory; changed judging settings require a new judge ID.
For bundled RL environments, set `TOOLAGENT_ROOT` to the dataset directory before
preparing the run.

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
