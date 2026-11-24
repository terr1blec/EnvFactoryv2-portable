#!/usr/bin/env python3
"""Compare offline Propose request counts against a trusted baseline run.py."""

import argparse
import importlib.util
import json
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-run", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root), str(root / "tests")]
    import pytest
    import test_query_gen_hard_blocks as replay
    from src.gen.query_gen.run import QueryGen

    name = "src.gen.query_gen._baseline_run"
    spec = importlib.util.spec_from_file_location(name, args.baseline_run)
    baseline = importlib.util.module_from_spec(spec)
    sys.modules[name] = baseline
    spec.loader.exec_module(baseline)

    result = {}
    sequences = [
        ("historical_distinct", replay.historical_sequence()),
        ("synthetic_exact_repeat", [{"spec": replay.spec(), "rejection": replay.rejection()["rejection"]}] * 3),
    ]
    for label, sequence in sequences:
        counts = {}
        for revision, cls in [("main", baseline.QueryGen), ("changed", QueryGen)]:
            with pytest.MonkeyPatch.context() as patch:
                _, _, drafts, requests = replay.replay_rejections(patch, sequence, query_gen=cls)
                counts[revision] = {"designs": drafts.await_count, "mock_model_requests": requests.await_count}
        result[label] = counts
    assert result["historical_distinct"]["main"]["mock_model_requests"] == 3
    assert result["historical_distinct"]["changed"]["mock_model_requests"] == 3
    assert result["synthetic_exact_repeat"]["main"]["mock_model_requests"] == 3
    assert result["synthetic_exact_repeat"]["changed"]["mock_model_requests"] == 2
    print(json.dumps({
        "protocol": "one mocked request per real Propose; not SDK usage or lifecycle savings",
        "results": result,
    }, indent=2))


if __name__ == "__main__":
    main()
