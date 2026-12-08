# ToolAgent Viewers

Run commands from the ToolAgent repository root.

| Viewer | Command | Local URL |
|---|---|---|
| Unified viewer | `python src/app/viewer.py` | <http://127.0.0.1:5002/env-evo/> |
| Environment evolution | `python src/app/env_evo_viewer.py --port 5003` | <http://127.0.0.1:5003/env-evo/> |
| Pipeline guide | `python src/app/run_pipeline_ui.py` | <http://127.0.0.1:5012/pipeline/> |

The environment viewer reads a registry and its recorded evolution history. It does not execute environment code or call generation models. Missing historical batches are shown as unavailable evidence; current code does not substitute for historical revisions.

Use `--registry` and `--evolution-dir` on the standalone environment viewer to select another library. The pipeline guide supports `HOST` and `PORT`; its diagram is an illustration, not a live task trace or measured solver difficulty.

- [Generation pipeline](../gen/README.md): current stage contracts and qualification rules.
- [Evaluation viewer](eval_viewer/README.md): import, presentation, build and verification.

## Checks

```bash
python -m pytest -q tests/test_pipeline_viewer.py tests/test_env_evo_viewer.py
node --check src/app/static/pipeline_viewer.js
```
