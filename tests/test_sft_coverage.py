import json

import pytest

from scripts.analysis.sft_coverage import audit


def test_coverage_separates_retries_new_tasks_and_rows(tmp_path):
    def save(path, records):
        path.write_text("".join(json.dumps(record) + "\n" for record in records))

    source = tmp_path / "train.jsonl"
    save(source, [dict(id=key, metadata={"difficulty": {"level": "hard"}}) for key in "abcd"])
    attempts = [dict(task_id="a", replicate=0, termination_reason="api_error")]
    attempts.extend(dict(task_id="a", replicate=rep, termination_reason="completed", success=True)
                    for rep in range(8))
    attempts.extend(dict(task_id=key, replicate=0, termination_reason="completed", success=key != "d")
                    for key in "bcd")
    save(tmp_path / "attempts_k8.jsonl", attempts)
    export = tmp_path / "sft_export_k8"
    export.mkdir()
    save(export / "sft_swift.jsonl", [dict(metadata=dict(task_id="a", rep=i)) for i in (0, 1)])
    extra = export / "sft_swift_extended.jsonl"
    save(extra, [dict(metadata=dict(task_id=key, rep=2 if key == "a" else 0)) for key in "ab"])
    data = audit([source])
    assert data["raw_termination_counts"]["api_error"] == 1
    counts = data["coverage"]["total"]
    assert (counts["attempts"], counts["complete"], counts["first_two_exported"]) == (11, 1, 1)
    assert (counts["input_tasks"], counts["solved"], counts["covered"], counts["rows"]) == (4, 3, 1, 2)
    assert (counts["extended_rows"], counts["extended_only"], counts["solved_unexported"]) == (2, 1, 1)
    save(extra, [dict(metadata=dict(task_id="d", rep=0))])
    with pytest.raises(ValueError, match="Unverified"):
        audit([source])
