# Environment PCA Visualization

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
