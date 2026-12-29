# Portable 4x H200: DRAW SFT, Slime GRPO and Bench_Eval

Run from the repository root in Bash on one Linux CUDA host with **4x H200**. The optional 8x H200 scale-up changes parallelism, not the target batch sizes or evaluation protocol. Use separate environments for MS-Swift, Slime/Megatron, and the inference engine. The group's vendored Bench_Eval (`Bench/` + `Eval/`, 2d514ad, upstream e4eaa89) is the primary offline evaluator, not the older `scripts/eval/run_*_portable.sh` launchers. No Slurm, Ascend image or HPC4 mirror is needed.

Check `nvidia-smi -L`, disk space, Git, Python 3.12 and 3.13 with venv support, and network access to GitHub, PyPI and Hugging Face. For Claw also check `docker info` and host `ffmpeg -version`. Keep all credentials outside Git. Use one checkout per host; do not run portable setup over linked HPC4 environments.

## 1. SFT on data_2883

Download the public `data_2883` package with the Hugging Face CLI. From the repository root, verify all checksums before extracting into fresh data directories. The older Mega-Mix bundles below are **not** data_2883.

```bash
hf download terr1ble/envfactory-data-2883 --repo-type dataset --local-dir downloads/data_2883
(cd downloads/data_2883 && sha256sum -c SHA256SUMS)
```

Continue only if all archives, `manifest.json`, `validation.json` and `quarantine_report.json` report `OK`.

```bash
mkdir -p data/slime_rl data/sft/data_2883
# Recommended clean RL split (613 clean tasks + 401 lifecycle-disjoint ablation + 559 frozen envs):
tar -xzf downloads/data_2883/data_2883_rl_clean_613.tar.gz -C data/slime_rl --strip-components=1 rl/
# Optional full unquarantined 990-task RL split (for reference comparison):
# tar -xzf downloads/data_2883/data_2883_rl_990.tar.gz -C data/slime_rl --strip-components=1 rl/
tar -xzf downloads/data_2883/data_2883_sft_clean_first_with_zilin_11546.tar.gz -C data/sft/data_2883 --strip-components=1 sft/
wc -l data/slime_rl/train_clean.jsonl data/slime_rl/train_clean_lifecycle_disjoint.jsonl data/sft/data_2883/swift_train.jsonl
```

Expect **613** clean RL tasks (`551` direct + `62` hierarchical) in `data/slime_rl/train_clean.jsonl` and **401** lifecycle-disjoint clean RL tasks in `data/slime_rl/train_clean_lifecycle_disjoint.jsonl` with **559** frozen environments in `data/slime_rl/envs/` (377 defective/anomaly/0-0/sft_only/REJECT rows quarantined and logged in `quarantine_report.json`), plus **11,546** `clean_first_diverse_v2_draw_with_zilin` rows in `data/sft/data_2883/swift_train.jsonl`. Override `DRAW_FILE` only for a different staging path.

```bash
conda create -n swift-qwen35 python=3.12 -y
conda activate swift-qwen35
bash scripts/sft/setup_swift.sh
hf download Qwen/Qwen3.5-4B --local-dir models/Qwen3.5-4B
export DRAW_FILE="${DRAW_FILE:-$PWD/data/sft/data_2883/swift_train.jsonl}"
MODEL_SIZE=4 MODEL_PATH="$PWD/models/Qwen3.5-4B" EXPERIMENT_NAME=draw-2883-4b \
  NGPUS_PER_NODE=4 SEQUENCE_PARALLEL_SIZE=2 GLOBAL_BATCH_SIZE=64 \
  bash scripts/sft/run_swift_portable.sh "$DRAW_FILE"
```

The effective batch matches [upstream MS-Swift](../scripts/ms-swift/run_sft.sh): SP=2 gives DP=2, so micro=1 and 32 accumulation steps yield **GBS=64**. Leave `GRADIENT_ACCUMULATION_STEPS` unset. On 8x H200, change only `NGPUS_PER_NODE=8` for DP=4 and accumulation=16. The portable layout differs from upstream's model-specific microbatch layout.

Keep 65536 tokens, 3 epochs, LR 1e-5, cosine decay, warmup ratio 0.05, max grad norm 1.0 and `--loss_scale default --is_binary_loss_scale false`. DRAW requires continuous per-token weights. Do not binarize them or bypass an adjacent acceptance report when present. Select a specific exported HF checkpoint, not an optimizer-state folder.

## 2. Prepare the shared benchmark runtime

From a clean shell, supply judge credentials via a secret manager as `EVAL_LLM_MODEL`, `EVAL_LLM_BASE_URL` (OpenAI compatible) and `EVAL_LLM_API_KEY`. Supply a dedicated local `VLLM_API_KEY` or let setup generate one. Existing files in `Eval/secrets/` are retained. Banking and Claw need a live judge even for offline checkpoint evaluation.

```bash
export PYTHON312="$(command -v python3.12)" PYTHON313="$(command -v python3.13)"
export CLAW_SANDBOX_RUNTIME=docker
# Optional before setup: export CLAW_TASKS_FILE=/absolute/path/to/frozen/tasks.txt
bash Eval/scripts/setup_portable_runtime.sh
export CLAW_TASK_COUNT="$(wc -l < Eval/runtime/claw/tasks.txt | tr -d ' ')"
unset EVAL_LLM_API_KEY VLLM_API_KEY
```

Setup fetches and verifies manifest pins, builds isolated environments under `Eval/runtime/envs`, patches both verifiers 0.2.1 installs, and copies the patched modules to `Eval/runtime/automationbench/context-patch/modified`. The exact chat request is counted via `/tokenize`; the output cap is `min(65536, 262144 - prompt_tokens)`. An exhausted budget must carry verified stop metadata. A failed tokenizer is not a scored failure. For RL alone, use `bash Eval/scripts/setup_portable_runtime.sh --benchmarks automationbench_v1_5` without judge credentials or Docker.

Claw defaults to the offline general cohort (no live search), pinned fixture data and `claw-eval-agent:latest`. Set `CLAW_DOCKER_IMAGE` for another image and `SKIP_DOCKER_BUILD=1` for a prebuilt one. For parity use the group's exact frozen list, one ID per line, not merely another list of 139 tasks. Setup refuses to overwrite a different list. Re-export the runtime and count in new shells. Without overrides the original Apptainer assets, 139-task check and `reasoning` field remain required.

## 3. Slime GRPO with in-training AutomationBench 1.5

Activate your Slime `269f46a` training environment with Megatron and the matching patched SGLang. With training top-p below 1, SGLang must return kept token IDs and offsets for loss replay (see Slime's [top-p patch](../slime/docker/patch/v0.5.21/sglang-top_p.patch) for v0.5.21). Use an RL bundle with frozen environment snapshots, not a benchmark catalog or SFT JSONL.

```bash
export SLIME_ACTIVATE_SCRIPT="" MEGATRON_LM_DIR=/absolute/path/to/Megatron-LM
export MODEL_SIZE=4B MODEL_PATH=/absolute/path/to/hf-sft-checkpoint
export REF_LOAD="${MODEL_PATH}_torch_dist" TRAIN_FILE="$PWD/data/slime_rl/train_clean.jsonl"
# Optional ablations:
# export TRAIN_FILE="$PWD/data/slime_rl/train_clean_lifecycle_disjoint.jsonl"  # 401 zero-SFT-lifecycle-overlap
# export TRAIN_FILE="$PWD/data/slime_rl/train.jsonl"                           # full 990 unquarantined
export AB_VERSION=1.5 AUTOMATIONBENCH_ROOT="$PWD/Bench/automationbench-1.5"
export TOOLAGENT_EVAL_PYTHON="$PWD/Eval/runtime/envs/automationbench_v1_5/bin/python"
export CUSTOM_CONFIG="$PWD/configs/slime/slime_config.yaml" NGPUS_PER_NODE=4
bash scripts/slime/convert_ckpt.sh
bash scripts/slime/run_grpo.sh --version 1.5
```

Skip conversion only for an existing matching Megatron reference. For 9B set `MODEL_SIZE=9B` and its matching `MODEL_PATH` before deriving `REF_LOAD`. The launcher selects the layout automatically:

| Model | 4x H200 TP / CP | Tokens per GPU | GPUs per rollout engine | SGLang memory fraction | Optional 8x H200 TP / CP |
| --- | --- | ---: | ---: | ---: | --- |
| 4B | 1 / 4 | 32768 | 1 | 0.75 | 2 / 4 |
| 9B | 2 / 2 | 65536 | 2 | 0.60 | 4 / 2 |

Both four-GPU layouts offload the optimizer to CPU. For eight GPUs set `NGPUS_PER_NODE=8` (offload only for 4B). Start a fresh experiment when changing the recipe or dataset.

- **Rollout:** 131072 context, 98304 prompt, 32768 generated tokens across up to 40 turns. Temperature 1.0, top-p 0.95, top-k 20. Request 64 prompt groups for 64 slots, 8 samples each. The variance filter still runs, but its fallback keeps flat groups when there are no spare candidates. Slow groups no longer compete for the first 64 finishes.
- **Updates:** 64 x 8 / 256 global batch = 2 updates per rollout. 20 rollouts give 40 scheduled updates; save every 10 rollouts. Adam warms up for 5 updates to `ACTOR_LR` (default `2e-6`), then follows cosine decay to `--min-lr 0.0`. Slime derives the decay horizon from the run length. For a smoke run of 5 updates or fewer, pass `--lr-warmup-iters 0`.
- **Loss:** average over each trajectory's unmasked tokens, then across trajectories. Center group rewards without standard-deviation scaling. KL loss coefficient 0.01 (`low_var_kl`), entropy coefficient 0, clipping 0.2 on both sides.
- **Reward:** shaped grading on (`[0, 1]`), no success bonus (`reward_success_bonus: 0.0`), step credit off, no length penalty. Truncation scores zero, including partial progress; the 0.05 truncation deduction only applies if partial credit is re-enabled. Malformed calls (0.05) and qualifying repetitions (0.02 from the third occurrence) affect only the corresponding token advantages, capped per kind at 0.1 per trajectory and 1.0 local weight per token.

Check that preflight reports **30 tasks**. Every **5 rollouts** (10 optimizer updates), [Slime's eval config](../configs/slime/slime_config.yaml) runs AutomationBench 1.5 across six domains: 30 x K=5 = 150 slots. Sampling, toolset, turn limit and token budgets match the Bench_Eval 1.5 row below: **262144 context / 65536 per response**. Use a checkpoint and SGLang server supporting the full context; a lower advertised limit can reduce the default. In-training concurrency is 64. Slime uses its own evaluator on the shared SGLang engine, so identical sampling settings do not imply identical scores.

## 4. Offline Bench_Eval on 4x H200

Stop training and release the GPUs. Activate a dedicated CUDA environment with a Qwen3.5-capable `vllm serve` (reference vLLM 0.30.0), or use a separate SGLang environment with `python -m sglang.launch_server`. Verify native `qwen3` reasoning, `qwen3_coder` tool parsing and chat `/tokenize` support. For RL, export the chosen iteration as a complete HF safetensors checkpoint first.

```bash
export CKPT=/absolute/path/to/hf-checkpoint
export CFG="$PWD/Eval/runtime/models/draw-4b-e3.json"
python3 Eval/scripts/make_model_config.py --checkpoint "$CKPT" --model draw-4b-e3 \
  --size 4B --chips 0,1,2,3 --port 34751 --output "$CFG"
suite=(python3 Eval/orchestrator/run_suite_gpu.py --model-config "$CFG" --engine vllm --tp 1)
"${suite[@]}" --dry-run
"${suite[@]}" --run-id draw-4b-full --lane 0,1,2,3:34751
```

The explicit chips and port are the model-config defaults. Without `--lane`, the suite uses that same **single DP4 lane**. For parallel throughput across benchmarks, run **two DP2 lanes** instead of the full command above:

```bash
"${suite[@]}" --run-id draw-4b-dual --lane 0,1:34751 --lane 2,3:34761
```

Reserve each lane's port and port+100. Each lane reuses its server until context changes. For optional 8x H200, generate the config with `--chips 0,1,2,3,4,5,6,7` and omit `--lane` for DP8.

### Locked full-suite protocol

Check the dry run against [sampling_default.json](../Eval/configs/sampling_default.json): student `temperature=1.0`, `top_p=0.95`, `top_k=20`, `min_p=0.0`, `presence_penalty=1.5`, `repetition_penalty=1.0`, `chat_template_kwargs.enable_thinking=true`. Neither lane layout overrides sampling, budgets, trial counts or the [benchmark defaults](../Eval/configs/benchmarks/).

| Benchmark | Context | Concurrency | Full protocol |
| --- | ---: | ---: | --- |
| automationbench_v1_5 | 262144 | 16 | e1d85be, 30 x K=5 independent slots; limited_zapier, 50 steps, 65536 tokens per response, 3600 s per task attempt |
| automationbench | 262144 | 8 | 4a8e106, 600 x 1; same toolset, step, token and timeout limits; separate checkout, environment and scores |
| bfcl_v4_memory | 262144 | 16 | 576 generations including prerequisites, 465 scored; 1 attempt per entry, 32768 completion tokens clamped via /tokenize, 3600 s request timeout, frequency penalty 0, no seed, underscore-to-dot enabled |
| tau3_banking | 262144 | 8 | 97 tasks x 5 trials; banking_knowledge, bm25_grep, 200 steps, no added student token cap; user and judge temperature 0, thinking off |
| claw_eval | 122880 | 16 | Frozen 139-task cohort x 3 valid trials, 16384 tokens per response, sandbox enabled, judge temperature 0 |

- For a diagnostic smoke test only, run `"${suite[@]}" --run-id draw-4b-smoke --smoke --benchmarks automationbench_v1_5,automationbench,tau3_banking,claw_eval`. BFCL memory has no smoke subset.
- For SGLang use `--engine sglang` and a new run ID. This selects Claw `reasoning_content` unless explicitly overridden. The SGLang-only model-root exception still requires the requested ID and exact context; vLLM requires the checkpoint path. Keep the local engine credential separate from judge keys.
- `--repeats` affects only 1.5. `--toolset limited_zapier_drive` and `--nonefix` are separate diagnostic protocols; select the intended AutomationBench version explicitly. Use new IDs when changing settings. For interrupted work repeat the original invocation with `--resume`.
- Inspect `Eval/runs/<run-id>/{suite_status.json,scores.json,scores.md}` and each benchmark's status and native artifacts. Recollect with `python3 Eval/orchestrator/collect_scores.py --run-id draw-4b-full`. Do not compare partial or smoke results as full scores. For 1.5, average strict success is avg_at_k = pass_at_1; pass_at_k measures any success and pass_pow_k requires all successes. Partial credit is separate. Per-domain metrics are in `automationbench_v1_5/aggregate.json`.
- Service logs and PID receipts are under `Eval/runtime/services/`. For manual shutdown use `bash Eval/serving/stop_gpu.sh --instance /absolute/path/to/instance`. HPC4 operators should continue using [Eval/README.md](../Eval/README.md).

## Appendix: historical Mega-Mix data and 1.0 results

These older experiments used a different dataset and parser. Do not merge their results with the new runs.

### Download Base Models & Public SFT Datasets from HuggingFace

```bash
conda activate swift-qwen35
pip install -q huggingface_hub hf_transfer
export HF_HUB_ENABLE_HF_TRANSFER=1

mkdir -p models downloads

# Base models
hf download Qwen/Qwen3.5-4B --local-dir models/Qwen3.5-4B
# Optional for 9B training:
# hf download Qwen/Qwen3.5-9B --local-dir models/Qwen3.5-9B

# Verified SFT datasets (public HF repo)
hf download terr1ble/envfactory-sft-v13-megamix --repo-type dataset --local-dir downloads/envfactory-sft-v13-megamix

# Verify SHA-256 checksums
(cd downloads/envfactory-sft-v13-megamix && sha256sum -c SHA256SUMS)
```

Contents of `terr1ble/envfactory-sft-v13-megamix`:
- `v13_opt1_inputs_bundle.tar.gz` (~115 MB): Pre-Swift verified **Option ① Mega-Mix** inputs (`9,742` candidate trajectories across `1,834` disjoint tasks: `5,700` EnvFactoryv2 B1–B10 + `4,042` Minrui `multi_teacher_20261205`, preserving original `required nullable` schemas + `strip-all-nullable` `0-null` + `14.26%` masked recovery trajectories, `0` prompt overlap, `0` dev60 overlap).
- `v10_leg_0null_baseline.tar.gz` (~90 MB): Proven **`v1.0-0null`** baseline (`4,175` rows / `811` tasks, scored **`17.33%` (`104/600`)** on AutomationBench `schema-v1`).

---

### Finalize & Verify `v1.3-opt1-megamix` Locally (~60 seconds)

This step runs native MS-Swift `65,536`-token filtering, seeded shuffling (`seed=20261216`), exhaustive Arrow token-parity verification (`leak==0, null==0, over==0`), and atomic publication to `data/sft/v13_opt1_megamix_0null/train_swift.jsonl`:

```bash
conda activate swift-qwen35
tar -xzf downloads/envfactory-sft-v13-megamix/v13_opt1_inputs_bundle.tar.gz
# Optional: also extract the proven 17.33% baseline
tar -xzf downloads/envfactory-sft-v13-megamix/v10_leg_0null_baseline.tar.gz

MODEL_PATH="$PWD/models/Qwen3.5-4B" WORKERS=8 \
  bash scripts/sft/v13_opt1/finalize_portable.sh
```

Verify output prints `RELEASE OK` with `leak=0`, `null=0`, `req_nullable_omitted > 0`, and `data/sft/v13_opt1_megamix_0null/acceptance.json` exists.

---

### Reference Scoreboard (600-Task AutomationBench `schema-v1`, Timeouts Counted as Fail)

| Model | Data | Strict Pass (/600) | Partial | Len / Step / Loop |
| :--- | :--- | :---: | :---: | :---: |
| `4B-base` | Base | `8.33%` (`50`) | `46.25%` | 57 / 54 / 145 |
| `4B-v0.5-E3` | B1–B4 (`1,420` rows / `345` tasks) | `10.83%` (`65`) | `50.76%` | 103 / 0 / 197 |
| `4B-v0.8-E3` | B1–B6 (`3,085` rows / `600` tasks, `0-null`) | `16.17%` (`97`) | `57.44%` | 25 / 1 / 180 |
| `4B-v1.0-leg-E3` | B1–B7 (`4,175` rows, `3,003` nulls) | `14.00%` (`84`) | `53.59%` | 23 / 1 / 194 |
| **`4B-v1.0-0null-E3`** | **B1–B7 (`4,175` rows, `0-null`, orig schema)** | **`17.33%` (`104`)** | **`58.04%`** | 36 / 0 / 178 |
| `4B-v1.2-optB-E3` | B1–B10a (`4,831` rows, concise schema, 3.8% rec) | `15.83%` (`95`) | `55.40%` | 21 / 0 / 190 |
| `9B-base` | Base | `9.67%` (`58`) | `43.73%` | 48 / 58 / 85 |
| `9B-v0.8-E3` | B1–B6 (`3,085` rows, `0-null`) | `14.83%` (`89`) | `53.59%` | 20 / 3 / 154 |

---
