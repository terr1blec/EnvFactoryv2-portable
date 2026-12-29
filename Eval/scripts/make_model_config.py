"""Describe a local HF checkpoint without loading any tensors."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import config
from lib.run_meta import write_json


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--checkpoint", type=Path, required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--variant")
    p.add_argument("--size", required=True)
    p.add_argument("--chips", default="0,1,2,3")
    p.add_argument("--port", type=int, default=34751)
    p.add_argument("--output", "--out", type=Path)
    a = p.parse_args()
    path = a.checkpoint.expanduser().resolve(strict=True)
    config.gpu_chips(a.chips)
    data = dict(model=config.name(a.model), variant=config.name(a.variant or a.model), size=config.name(a.size),
                checkpoint=str(path), port=config.positive(a.port, 65435), chips=a.chips, **config.weights(path))
    if a.output:
        write_json(a.output, data)
    else:
        print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
