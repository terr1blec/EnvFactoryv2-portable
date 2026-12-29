# HPC4 benchmark evaluation

Run these commands from the directory containing `Bench/` and `Eval/`. The login-node tools use Python 3.9+ and Git. Each native worker uses its linked benchmark environment. `BENCH_EVAL_ROOT` overrides the project root.

## Bootstrap and preflight

```bash
bash Eval/scripts/sync_to_hpc4.sh --dry-run
# To deploy from the workstation, omit --dry-run. Run the following commands on HPC4.
bash Eval/scripts/bootstrap_bench.sh
bash Eval/scripts/link_runtime.sh
python3 Eval/scripts/check_env.py
```

Bootstrap checks every existing checkout and stops on a dirty tree or a different HEAD. It stages missing repos before publishing them. Both BFCL protocols use the same Gorilla revision. The τ² archive must reproduce the signed release commit’s Git tree. For a loose Toolathlon v1.3 mirror, bootstrap verifies both client blobs and creates a shallow, sparse checkout at the official commit. Its offline pack contains Git trees, the commit object and the upstream ignore file. A full Git mirror yields a full checkout. To use another mirror, run `bootstrap_bench.sh --mirror /path/to/checkout-or-bundle REPOSITORY`. Explicit `--fetch` permits fetching a missing pin from its official URL. [Toolathlon client source](https://github.com/hkust-nlp/Toolathlon/blob/314408ac6140bb04f2f215449c3a9bea7d93c534/eval_client.py)

Runtime linking preserves existing files. It links environments, images, frozen task lists and fixtures, copies missing credentials into `Eval/secrets/` with mode 0700, and publishes the two patched overlays. Judge settings use the three variables in `configs/judge.example.env`. The offline environment check can run immediately after linking. Atlas needs an allocation-specific route for its runner preflight and evaluation. With a working upstream HTTP proxy on the login node’s loopback interface, start `python3 Eval/adapters/mcp_atlas/relay.py COMPUTE_HOST LISTEN_PORT UPSTREAM_PORT` there before running Atlas. The relay writes its current route to `Eval/runtime/atlas/proxy-route.json` and accepts the named compute host. The Atlas worker also tests routing, tool responses and judge behavior on the compute node.

## Run a benchmark or suite

Copy the example JSON to a candidate-specific filename, then set its actual checkpoint path, served model name, port and logical chip IDs. The example checkpoint path illustrates the schema. Supply an existing **single-node** Slurm allocation with sufficient chips and CPUs for overlapping server and client steps.

```bash
model=Eval/configs/models/example_qwen35_4b.json
python3 Eval/runners/run_tau3_banking.py --model-config "$model" --dry-run
python3 Eval/runners/run_tau3_banking.py --model-config "$model" --preflight
python3 Eval/orchestrator/run_suite.py --benchmark tau3_banking --model-config "$model" --run-id banking
python3 Eval/orchestrator/run_suite.py --benchmarks bfcl_v3,bfcl_v4_memory --model-config "$model" --run-id bfcl
python3 Eval/orchestrator/run_suite.py --model-config "$model" --run-id full \
  --lane 0,1:34751 --lane 2,3:34761 --lane 4,5:34771 --allocated-chips 6
```

The suite defaults to all nine benchmarks. Use `--dry-run` to inspect lanes and contexts without runtime assets. Use `--jobid` or export `SLURM_JOB_ID`. Each lane uses DP2 or DP4. File locks reserve individual chips and ports. Workers share a service until its model context must change between 262144, 122880 and 65536 tokens. Repeat the original invocation with `--resume` to continue the same protocol. The child manifest records the upstream pin and a digest of its adapter, runner and control code. Independent model evaluations require distinct run IDs. Atlas resume archives tasks with hard proxy errors before replay. On a scored cohort, the direct Atlas runner also accepts `--resume --recover-proxy` to stage targeted network recovery and compare recovered scores before publication.

To use an already running service, invoke a runner on its compute node. For example, with a verified 262144-token service on port 34751, run `python3 Eval/runners/run_tau3_banking.py --model-config "$model" --run-dir Eval/runs/smoke/tau3_banking --port 34751 --smoke`. Each runner accepts `--bench-config` and `--concurrency`. AutomationBench accepts `--toolset` and VibeLife accepts `--task domain/task_name`. Use `--help` for the supported smoke subsets. BFCL v4 evaluates Memory, including 111 prerequisites and 465 scored entries. Atlas uses the frozen 197-task cohort. VibeLife runs 100 Harbor tasks sequentially by default.

## Protocol and validation notes

- AutomationBench defaults to `limited_zapier`. Pass `--toolset limited_zapier_drive` to `Eval/runners/run_automationbench.py` to add `google_drive_find_multiple_files` only when a task offers `google_sheets_get_spreadsheet_by_id` and lacks Drive search. The runner records the selected toolset and uses the effective tool list in the task contract. Use a separate run directory for each toolset.
- AutomationBench uses the official tool arguments by default. For a diagnostic run, add `--nonefix` to `Eval/runners/run_automationbench.py` and use a separate run directory. It converts only top-level tool argument values equal to the string `"None"` to JSON `null`. The run protocol records the flag and the HTTP timings record `none_fixed`.
- Claw-Eval sets `CLAW_CONTEXT_LIMIT=122880` to match the serving context. The legacy 262144 check missed these context failures. Collecting mixed legacy traces at 122880 can count retries as extra trials. Check trial provenance before reusing traces. Each task must have exactly three valid trials.
- The five τ³-Banking runs on December 11, 2026 used one trial per task. Infrastructure errors prevented complete scores for all five models. The full default is five trials per task. Toolathlon has single-task smoke evidence only. VibeLife has environment, Oracle and mock checks, with a full 100-task model evaluation still unverified.

## Artifacts and scores

The local tests require `pytest` and `httpx`.

```bash
python3 Eval/orchestrator/collect_scores.py --run-id full
pytest -q Eval/tests
```

`Eval/runs/<run_id>/` holds metadata, logs, timings and native evidence. The collector writes `scores.json` and `scores.md`, with missing metrics represented by null. Toolathlon retains its hosted statistics as supplied. Harbor job trees, downloaded task bundles and generated sandbox contents live under `Eval/runtime/work/`. Their paths appear in the corresponding receipts. Workers execute private exports of tracked source files under that directory, which uses additional disk space per run. The two published overlays and all eight upstream checkouts can be shared across lanes.
