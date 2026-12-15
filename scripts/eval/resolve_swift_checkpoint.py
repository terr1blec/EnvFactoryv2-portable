"""Resolve a completed MS-Swift run from the producing Slurm job's log."""

import argparse
import json
from pathlib import Path
import sys


def resolve_checkpoint(experiment: Path, log: Path, epochs: int) -> Path:
    root = experiment.resolve(strict=True)
    marker = "[INFO:swift] last_model_checkpoint: "
    with log.open(errors="replace") as stream:
        targets = {line.split(marker, 1)[1].strip() for line in stream if marker in line}
    if len(targets) != 1:
        raise ValueError(f"Expected one last_model_checkpoint in {log}, found {len(targets)}")
    path = Path(targets.pop()).resolve(strict=True)
    if path.parent.parent != root or not path.parent.match("v*-*"):
        raise ValueError(f"Checkpoint outside expected Swift experiment {root}: {path}")
    state = json.loads((path / "trainer_state.json").read_bytes())
    step = state["global_step"]
    if not (epochs > 0 and state["epoch"] == state["num_train_epochs"] == epochs
            and type(step) is int and step > 0 and step == state["max_steps"]
            and path.name == f"checkpoint-{step}"):
        raise ValueError(f"Not a completed E{epochs} checkpoint: {path}")
    index = path / "model.safetensors.index.json"
    weights = {"model.safetensors"}
    if index.exists():
        mapping = json.loads(index.read_bytes())["weight_map"]
        if not mapping or any(k.startswith("model.language_model.model.language_model.") for k in mapping):
            raise ValueError(f"Empty or unrepaired ZeRO-3 index: {index}")
        weights = set(mapping.values())
    for name in weights | {"config.json"}:
        file = path / name
        if Path(name).name != name or not file.is_file() or not file.stat().st_size:
            raise ValueError(f"Missing, empty or invalid checkpoint file: {file}")
    print(f"Verified {log}: epoch={epochs}, step={step}, weight_files={len(weights)}", file=sys.stderr)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("--epochs", type=int, required=True)
    args = parser.parse_args()
    print(resolve_checkpoint(args.experiment, args.log, args.epochs))
