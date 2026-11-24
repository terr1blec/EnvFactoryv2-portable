# Environment visualizations

## HPC4 ecosystem construction

Open the [live ecosystem atlas](http://127.0.0.1:8765/). To start the viewer on your Mac, run this from the ToolAgent root.

```bash
python3 src/analysis/ecosystem_atlas.py --ssh hkust-hpc4
```

The viewer reads the HPC4 checkout at `/data/user/hxu827/Envfactory/ToolAgent` via SSH when the page requests an update. The page refreshes every 15 seconds while visible. Its [single HTML file](templates/ecosystem_atlas.html) also contains the design map and index for offline use.

The batch follows the row order in [the English EcoGen plan](../../configs/gen/ecosystems_new.tsv). For direct scheduling, `envs_new/logs/direct/status.json` supplies process IDs, the current concurrency limit, API errors and a heartbeat. A queued retry shows the previous exit code. Its PID appears when the next process starts. A stale heartbeat marks unfinished rows unknown. For an array run without a direct manifest, Slurm supplies the latest task state. Member counts use the two `configs/*_config_new.json` registries. For a design with handoffs, joint validation requires a passing receipt for the registered member versions. The direct dashboard counts an ecosystem as complete when independent Grade also passes for the same member sources and handoff contract. The table shows queued repairs, active repairs, and pending or incomplete grades separately. During grading or repair, its PID column follows the active worker. Build errors come from `envs_new/reports/ecosystem/<name>/<operation>/build.json`. An interrupted connection keeps the last snapshot and its timestamp. Benchmark links describe intended coverage. EcoGen grading and benchmark evaluation are separate runs. When the batch delivery audit writes `envs_new/logs/direct/quality.json`, selecting an ecosystem shows its source-bound admission evidence, independent Grade status and the recorded failure attempts for unpublished members. The delivery panel shows the affected member, its latest business replay and the repair status. When another ecosystem takes the same repair slot, the previous ecosystem still shows its most recent repair.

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
