# Environment analysis

## Report generated task quality offline

The [task quality CLI](<../../scripts/analysis/task_quality_report.py>) reads saved artifacts without importing generated environments, rewards, generator code, or model libraries. It uses only the Python standard library. It does not replay tasks or establish grader fidelity.

Run from the repository root. Output paths must stay outside every supplied input tree and every source directory the report reads.

```bash
python3 scripts/analysis/task_quality_report.py tasks task \
  --exports data/slime_rl \
  --environment-config configs/environment_config.json \
  --ecosystem-config configs/ecosystem_config.json \
  --json-output reports/task-quality.json \
  --markdown-output reports/task-quality.md
```

Pass only the task roots that exist. Multiple roots, an individual task bundle, a phase folder, and older nested sample JSON are accepted. Overlapping inputs deduplicate by resolved bundle path. A phase-folder input reports its full lifecycle, not an export selection. Unsupported older layouts remain input issues rather than assumed empty tasks.

For registry counts and static public-tool inventories without tasks, run:

```bash
python3 scripts/analysis/task_quality_report.py \
  --environment-config configs/environment_config.json \
  --ecosystem-config configs/ecosystem_config.json \
  --json-output reports/library-quality.json \
  --markdown-output reports/library-quality.md
```

Use explicit alternate registry paths for another library if needed. Source paths resolve relative to the registry directory's parent, as in the maintained configs layout. Current canonical registry membership is 359 environments across 66 verified ecosystems (0 standalone environments). These counts do not prove runtime admission or task yield.

Both outputs start with the inputs needed to complete all metric families. Without `--markdown-output`, Markdown goes to standard output. `--logs PATH...` adds finalized structured stage logs, including library operation logs when that spend belongs in the report. The task-local logs are discovered automatically. `in_progress` snapshots are excluded because they duplicate pending finalized entries. Files are deduplicated by resolved path.

### Observation and metric definitions

The [analysis module](<task_quality_report.py>) normalizes artifacts into `LifecycleObservation` and `PhaseObservation`. A measurement has `status`, `value`, and `reason`. Missing evidence has an unknown status and a null value. Counts explicitly describe the observed cohort, with unknown counts beside measured distributions.

- The funnel separates discovered batch folders, parsed lifecycles, observed planned phases, committed phases, accepted Review results, valid tasks, recorded qualified graders, and actual exported phases. Plan-only and failed batches remain in the batch denominator.
- A valid task needs `validity_status == "valid"` and a true reference Judge decision. A recorded qualified grader needs `grade_trustworthy is True`. The qualification receipt status remains a separate observation. Neither label proves that the current exporter would accept the task.
- Phase identities retain both the authored phase ID and the zero-based folder name. Planned systems come from the phase ladder. Actual systems come only from assistant reference tool calls. Tool results, frozen source scope, and planned systems do not count as actual use. Author and Clock calls are excluded from business-system usage.
- Environment distributions count each actual environment once per phase. Ecosystem distributions require an explicit saved ecosystem name. Membership overlap never supplies missing selection provenance. Standalone and ecosystem-member use are separate distributions.
- Each distribution includes observed counts, unknown observations, top share, and Shannon entropy in bits. The reference-length distributions count assistant decision steps and public tool calls separately.
- Static tool coverage groups each environment by source SHA256. The denominator contains public `@tool` functions found by AST in that exact frozen source. Current registry versions have separate inventory rows. Different source versions never share an arbitrary denominator. AST inventory is not runtime schema validation and does not resolve dynamically added or inherited tools.
- Read and write counts require explicit Boolean `writes` metadata. A current registry sketch can classify a frozen source only when its bytes match that registry source version. Names and docstrings do not establish mutation. Unclassified calls remain unknown.
- Quality retains Review, Forward, and Backward verdicts and evidence. Rejection categories use structured owners or kinds. Unstructured reasons are not guessed. Discarded candidates, rejected phase artifacts, skipped-phase reasons, and binding-repair lineage are reported separately. Exact transport retries and exhaustive Design or Propose repair counts remain unknown without telemetry.
- Near-duplicate screening uses NFKC normalization, case folding, word trigrams, and exact Jaccard similarity. The default threshold is 0.8, adjustable with `--near-duplicate-threshold`. The JSON includes matching pairs, comparison count, affected-text fraction, and matching-pair fraction. This lexical method misses semantic paraphrases and costs quadratic pair comparisons.
- Logs from before telemetry use the structured `usage` object, including token fields, request count, and `cost`. Unknown model prices or missing usage stay unknown. Observed sums remain available beside completeness counts. `_discarded` spend is included, but its exact attribution is batch-wide rather than phase-specific. Provider timeouts without usage can still be billed and cannot be measured from these artifacts.
- Newer logs carry `_telemetry` rows (see [generation telemetry](../gen/README.md#cost-and-retry-telemetry)). `cost_and_speed.telemetry` reads them from finalized logs and `in_progress/` snapshots and unions them by `run_id`, `request_id` and retry `event_id`. Repeated snapshots, finals, copies and merged multi-step summaries therefore count once. Usage summaries marked `telemetry_schema` are excluded from the legacy totals because their requests are already ledger rows. Per stage and agent, the report gives runs and outcomes, summed run durations, retries by category, requests, failed requests and requests without provider usage. It also gives token totals and cost per configured currency. A total is unknown when any request lacks provider usage or a configured price. Mixed cohorts keep legacy and ledger totals apart. Their combined cost and the top-level wall time and retries stay unknown.
- Batch wall time uses the latest invocation's `run.json` start and finish timestamps. Summed batch durations are a concurrent aggregate, not elapsed run time. Phase clocks and Advance timestamps are simulated business time, never generation latency. An agent run killed without a chance to clean up (for example SIGKILL) leaves no telemetry row.
- Actual exports join JSONL row IDs of the form `lifecycle_id:authored_phase_id`. Duplicated identities count once. Rows outside the cohort and SFT rows without identity remain separate. Manifest source runs, filters, exclusions, and file summaries are preserved without assigning mixed-cohort totals to these tasks. Missing, malformed, or unidentifiable exports do not become zero. No export command runs.
- Per-exported-valid-task token, cost, and batch-duration averages use exactly attributed exported phases whose saved references are valid. Their denominator is not the number of eligible graders. These averages describe observed supplied logs, not incremental export cost or complete lifetime spend.
- Library absence means not observed in the supplied cohort. Missing traces or ecosystem provenance prevent a claim that an environment or ecosystem was never used globally.

The CLI rejects outputs inside supplied task, export, or log trees. It also rejects writes over registry files, read source files, sketch directories, symbolic-link targets, and existing hardlink aliases. Reports contain task text and diagnostic evidence, so handle the JSON as private generation data.

### Verify the report

The synthetic fixture uses the current bundle writer. Tests cover current and nested legacy layouts, actual export attribution, malformed shapes, missing evidence, finalized usage, AST source versions, deterministic output, and input-write protection.

```bash
python3 -m pytest tests/test_task_quality_report.py
python3 -m pytest tests/
```

The wider suite needs the repository's test dependencies. The standalone report itself does not need those dependencies.

## Ecosystem Atlas

Open the [live ecosystem atlas](http://127.0.0.1:8765/). To start the viewer on your Mac, run this from the ToolAgent root.

```bash
python3 src/analysis/ecosystem_atlas.py --ssh hkust-hpc4 --library verified --port 8765
```

The viewer reads `envs_verified` from `/data/user/hxu827/Envfactory/ToolAgent` on HPC4 via SSH (or locally without `--ssh`). Keep the Atlas script current on both checkouts so the local server can request progress, ecosystem details, and the global catalog from HPC4. The page checks for updates every 15 seconds while visible.

The library view shows admission and grade records, member roles, and public tool signatures. The catalog searches environments and tools and links results to the relevant member. The Benchmark view shows proposed coverage and the native environment index. These two Benchmark resources are also available in the [standalone HTML file](templates/ecosystem_atlas.html).

#### Benchmark mapping

`atlas-data` in the template holds three lists: seven benchmarks, 66 ecosystems from the registry snapshot used to author the mapping, and 301 relation rows. Each row names one ecosystem, one benchmark and one native entry, in Chinese and English, plus a source link and a role. A native entry is one tool package of the benchmark, not a ToolAgent environment.

Role `t=0` marks the single ecosystem that owns the entry; role `t=1` marks another ecosystem that reuses it. The seven benchmarks are AutomationBench, BFCL, VitaBench, VibeLifeBench, MCP-Atlas, Toolathlon and Claw-Eval.

Claw-Eval contributes 20 native entries: the 19 services under `mock_services/` and the container sandbox. Claw-Eval also carries `envs`, its official grouping of 300 tasks into three groups and nine categories. Selecting a benchmark in the inspector lists that grouping first, then every native entry with its owner, then the ecosystems that hold rows for it. Use that list to compare a benchmark's original environment surface against the library.

Claw-Eval rows link to commit `5680b8b` of `claw-eval/claw-eval`. The mapping is a hand-written proposal: `tool-baselines` and `catalog()` do not read it, and no rule matches tool names across the two sides. `PuzzleArena` intentionally has no relation row: the seven benchmarks have no direct native tool package for stateful logic-puzzle play, and the ecosystem inspector states that coverage gap explicitly.

### Tool distribution

[EnvFactory VR · 工具分布](http://127.0.0.1:8765/#distribution) opens the heatmap. The [bar chart](http://127.0.0.1:8765/#distribution/bar) compares a selected type or parameter group across the current library and all six benchmark configurations. The dashed line marks the library value. Differences are benchmark minus library, in percentage points or counts. The [donut chart](http://127.0.0.1:8765/#distribution/pie) shows each catalog's composition and the selected value in the center. For parameters, each ring shows either the argument-count groups or the requiredness groups to avoid double counting.

Select a category or slice to change the focus. Select a benchmark to inspect its tools alongside the library. Local results link to the environment and its public signature. The three views keep the current ecosystem, comparison and unit. On narrow screens only the heatmap switches to a single benchmark picker.

The library tab counts tools declared in sketches. Distribution counts parsed public functions, excludes missing signatures, and counts shared members once per scope. Tool types are rule-based primary labels from service, operation, parameters, and write metadata. The parameter view counts top-level arguments and treats defaults as optional. An operation can have multiple signatures in a benchmark. The family view deduplicates service and name, while the parameter view counts those variants separately.

The page reuses the last successful catalog while it checks the HPC4 progress snapshot. Changes to membership or admission versions trigger a catalog refresh. The six reference menus are the 2026-12-12 analysis snapshot embedded in the template as `tool-baselines`. Each row contains service, function name, family, parameter count and required count. The banking column covers initial tools only. Distributions describe interface supply, not task success.

### EcoGen batch progress

Use `--library new` in the startup command to inspect the `envs_new` batch when it is present on HPC4.

For direct scheduling, `envs_verified/logs/direct/status.json` supplies process IDs, the current concurrency limit, API errors and a heartbeat. A queued retry shows the previous exit code. Its PID appears when the next process starts. A stale heartbeat marks unfinished rows unknown. For an array run without a direct manifest, Slurm supplies the latest task state. Member counts use `configs/environment_config.json` and `configs/ecosystem_config.json`. For a design with handoffs, joint validation requires a passing receipt for the registered member versions. The direct dashboard counts an ecosystem as complete when independent Grade also passes for the same member sources and handoff contract. The table shows queued repairs, active repairs, and pending or incomplete grades separately. During grading or repair, its PID column follows the active worker. Build errors come from `envs_verified/reports/ecosystem/<name>/<operation>/build.json`. An interrupted connection keeps the last snapshot and its timestamp. Benchmark links describe intended coverage. EcoGen grading and benchmark evaluation are separate runs. When the batch delivery audit writes `envs_verified/logs/direct/quality.json`, selecting an ecosystem shows its source-bound admission evidence, independent Grade status and the recorded failure attempts for unpublished members. The delivery panel shows the affected member, its latest business replay and the repair status. When another ecosystem takes the same repair slot, the previous ecosystem still shows its most recent repair.

The handoff column displays a failed native audit when its artifact matches the current member sources. An unfinished audit is shown as pending. While an independent Grade is running, its log supplies the latest activity and API retries.

## Environment PCA visualization

Run from the repository root with Python 3.12.

## Setup

```bash
pip install -r src/analysis/requirements.txt
```

Add the embedding settings to `.env`:

```dotenv
EMBEDDING_MODEL=Qwen/Qwen3-Embedding-0.6B
EMBEDDING_DEVICE=auto
EMBEDDING_BATCH_SIZE=8
```

The model downloads on the first run. To use existing weights offline, set
`EMBEDDING_MODEL` to the local model directory. No API key is required.
`EMBEDDING_DEVICE` accepts `auto`, `cpu`, `mps`, or `cuda`.

## Run

```bash
# Export an offline HTML visualization
python scripts/analysis/visualize_envs.py

# Watch for data changes and open the printed local URL
python scripts/analysis/visualize_envs.py --watch --interval 10

# Visualize only the registered ToolAgent environments
python scripts/analysis/visualize_envs.py --toolagent-only
```

Output: `data/analysis/environment_atlas/environment-atlas.html`.
Use `--output <directory>` to change the output location, or `--help` for all options.
