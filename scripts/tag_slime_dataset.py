"""Stamp scenario/image routing onto an existing slime RL JSONL.

`convert_to_slime_format` writes these keys for newly generated data, but an
already-converted dataset predates them and regenerating it needs the whole
QueryGen pipeline. Both keys must live in the row: rollouts run in Ray workers
that receive only an allow-listed subset of the launcher's environment, so
`UNI_AGENT_SCENARIO` and `UNI_AGENT_TOOLAGENT_IMAGE` exported at launch never
reach the code that reads them.

    python scripts/tag_slime_dataset.py data/rl/toolagent_slime_rl.jsonl \
        --image registry.example.com/toolagent:runtime-20260826
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    # The converter owns this default. Its import chain pulls in the generation
    # dependencies, which a training host has no reason to install, so fall back
    # to the same literal rather than making stamping require them.
    from src.data.process_data import SLIME_SCENARIO
except ImportError:  # pragma: no cover - exercised only where src.gen is absent
    SLIME_SCENARIO = "toolagent"


def stamp(source: Path, destination: Path, scenario: str, image: str) -> int:
    """Rewrite every row with routing metadata, atomically replacing the output."""
    rows = 0
    fd, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out, open(source, encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                metadata = row.setdefault("metadata", {})
                metadata["scenario"] = scenario
                if image:
                    metadata["image"] = image
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                rows += 1
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, destination)
        # mkstemp creates 0600; a dataset other processes read must not become
        # more restrictive just because it was rewritten.
        os.chmod(destination, source.stat().st_mode & 0o7777)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", type=Path, help="slime-format JSONL to stamp")
    parser.add_argument("--scenario", default=SLIME_SCENARIO)
    parser.add_argument("--image", default="", help="sandbox image URI the cluster can pull")
    parser.add_argument("--output", type=Path, help="write here instead of replacing the input")
    args = parser.parse_args()

    destination = args.output or args.dataset
    destination.parent.mkdir(parents=True, exist_ok=True)
    rows = stamp(args.dataset, destination, args.scenario, args.image)
    print(f"stamped {rows} rows -> {destination} (scenario={args.scenario!r}, image={args.image or '<unset>'})")
    if not args.image:
        print("warning: no --image, so each row falls back to the scenario default, "
              "which is a local name no cluster can pull", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
