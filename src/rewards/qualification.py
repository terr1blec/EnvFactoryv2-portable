"""Qualification policy and read-only preflight for exported training rewards."""

import hashlib
import json
import re
import sys
from pathlib import Path

from src.utils.hashing import sha256_json


QUALIFICATION_POLICY_VERSION = 4  # Realized negatives and final-source Audit.
BOUND_POLICY_VERSION = 5  # Reviewed bindings and host comparisons, with v4 gates.
TRUSTED_POLICY_VERSIONS = (2, QUALIFICATION_POLICY_VERSION, BOUND_POLICY_VERSION)


def training_row_digest(row: dict) -> str:
    """Bind exported inputs while allowing frozen sources to move with a bundle."""
    metadata = {key: value for key, value in row["metadata"].items() if key != "export_sha256"}
    metadata["envs"] = {name: binding["sha256"] for name, binding in metadata["envs"].items()}
    return sha256_json({**row, "metadata": metadata}, strict=True)


def validate_training_file(path: str | Path, root: str | Path) -> int:
    """Reject stale qualifications and changed sources without executing any code.

    Export owns semantic qualification. This checks its retained policy marker,
    input identity, grader source and frozen environment sources before Ray starts.
    It cannot requalify a legacy dataset or prove a grader's semantic fidelity.
    """
    root = Path(root)
    source_hashes = {}
    count = 0

    def digest(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    with Path(path).open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                metadata = row["metadata"]
                qualification = metadata["qualification"]
                version = qualification.get("policy_version")
                if (qualification.get("status") != "qualified" or type(version) is not int
                        or version not in TRUSTED_POLICY_VERSIONS):
                    raise ValueError("missing or unsupported successful qualification policy")
                if not digest(qualification.get("input_sha256")):
                    raise ValueError("missing qualification input SHA-256")
                code = metadata.get("grade_fcn")
                if (not isinstance(code, str) or not code.strip()
                        or qualification.get("grade_fcn_sha256") != hashlib.sha256(code.encode()).hexdigest()):
                    raise ValueError("generated grader SHA-256 mismatch")
                envs = metadata.get("envs")
                if not isinstance(envs, dict) or not envs:
                    raise ValueError("missing frozen environment bindings")
                names = set()
                for name, binding in envs.items():
                    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", name)
                            or name.lower() in names):
                        raise ValueError(f"invalid or duplicate environment name: {name!r}")
                    names.add(name.lower())
                    source_path = binding["path"]
                    expected = binding["sha256"]
                    if not isinstance(source_path, str) or not source_path.strip() or not digest(expected):
                        raise ValueError(f"invalid frozen environment binding: {name}")
                    source = (root / source_path).resolve()
                    if source not in source_hashes:
                        source_hashes[source] = hashlib.sha256(source.read_bytes()).hexdigest()
                    if source_hashes[source] != expected:
                        raise ValueError(f"frozen environment SHA-256 mismatch: {name}")
                if metadata.get("export_sha256") != training_row_digest(row):
                    raise ValueError("exported row SHA-256 mismatch or missing; qualified inputs may have changed")
            except (ValueError, KeyError, TypeError, AttributeError, OSError) as error:
                raise ValueError(f"{path}:{line_number}: {error}; re-export qualified tasks with scripts/process_data.sh") from error
            count += 1
    if not count:
        raise ValueError(f"{path}: training dataset is empty")
    return count


if __name__ == "__main__":
    try:
        rows = validate_training_file(*sys.argv[1:])
    except (ValueError, OSError) as error:
        sys.exit(f"Training data preflight failed: {error}")
    print(f"Training data preflight: {rows} qualified rows; source hashes verified.", file=sys.stderr)
