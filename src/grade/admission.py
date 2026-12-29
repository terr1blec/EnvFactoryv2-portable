"""Hash-bound standalone grade admission for saved task bundles.

Keep this independent of training export gates: a standalone audit can authorize
an old bundle's evaluator, but does not certify a generation qualification receipt.
"""
import hashlib
import json
from pathlib import Path

from src.utils.hashing import sha256_json


_QUARANTINE = json.loads(Path(__file__).with_name("quarantine.json").read_text(encoding="utf-8"))
QUARANTINED_SOURCES = frozenset(record["grade_fcn_sha256"] for record in _QUARANTINE["sources"])
_QUARANTINED_REFERENCES = frozenset(record["reference_sha256"] for record in _QUARANTINE["references"])


def quarantined_reference(reference):
    return isinstance(reference, dict) and sha256_json({
        key: reference.get(key) for key in ("trajectory", "final_state")
    }) in _QUARANTINED_REFERENCES


def load_fresh_phase_grade(bundle_dir, folder_phase):
    """Read a decision only while both its frozen input and reward bytes match."""
    if bundle_dir is None or not folder_phase:
        return None
    phase_dir = Path(bundle_dir) / folder_phase
    try:
        grade = json.loads((phase_dir / "grade.json").read_text(encoding="utf-8"))
        if not isinstance(grade, dict):
            return None
        from .scanner import phase_input_sha256

        current_input = phase_input_sha256(phase_dir)
        if not current_input or grade.get("input_sha256") != current_input:
            return None
        digest = hashlib.sha256((phase_dir / "reward.py").read_bytes()).hexdigest()
        if grade.get("grade_fcn_sha256") != digest:
            return None
        return grade
    except (OSError, ValueError, TypeError, KeyError):
        return None
