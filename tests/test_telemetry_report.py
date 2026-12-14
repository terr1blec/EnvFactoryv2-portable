import json

import pytest

from src.analysis.task_quality_report import build_report, render_markdown


@pytest.mark.parametrize("prompt,completion", [(None, 3), ("5", 3), (5, None), (5, "3"), (True, 3)])
def test_partial_telemetry_usage_keeps_report_readable_and_totals_unknown(tmp_path, prompt, completion):
    logs = tmp_path / "logs" / "QueryGen"
    logs.mkdir(parents=True)
    row = {"kind": "agent_run", "schema": 1, "run_id": "run-1", "stage": "QueryGen", "agent": "Probe",
           "duration_seconds": 1.0, "outcome": "ok", "retries": {},
           "requests": [{"request_id": "request-1", "outcome": "ok",
                         "usage": {"prompt_tokens": prompt, "completion_tokens": completion},
                         "cost": None, "currency": None}]}
    (logs / "run.json").write_text(json.dumps({"_telemetry": [row]}))

    totals = build_report(log_roots=[logs])["cost_and_speed"]["telemetry"]["totals"]

    assert totals["tokens"]["total_tokens"]["total"]["status"] == "unknown"
    assert totals["cost"]["total"]["status"] == "unknown"
    assert totals["requests_missing_usage"] == 1


def test_report_displays_source_provenance_and_prior_invocations(tmp_path):
    batch = tmp_path / "batch"
    batch.mkdir()
    commit, digest = "a" * 40, "b" * 64
    metadata = {"commit": commit, "worktree_clean": False, "dirty_files": ["src/probe.py"], "diff_sha256": digest,
                "source_provenance": {"status": "known", "scheme": "git-worktree-v1", "require_clean": False,
                                      "excluded": ["data/"], "startup": {"commit": commit, "worktree_clean": True, "diff_sha256": ""}},
                "attempts": [{"commit": "c" * 40, "dirty_files": ["src/old.py"], "diff_sha256": "d" * 64}]}
    (batch / "run.json").write_text(json.dumps(metadata))

    report = build_report([batch])
    [observed] = report["batches"]
    current = observed["source_provenance"]
    assert current["commit"]["value"] == commit
    assert current["worktree_clean"]["value"] is False
    assert current["diff_sha256"]["value"] == digest
    assert current["dirty_files"]["value"] == ["src/probe.py"]
    [prior] = observed["source_attempts"]
    assert prior["commit"]["value"] == "c" * 40
    assert prior["worktree_clean"]["status"] == "unknown"
    assert prior["diff_sha256"]["status"] == "unknown"
    markdown = render_markdown(report)
    assert "Code source provenance" in markdown
    assert commit in markdown and digest in markdown and "src/probe.py" in markdown
    assert "attempt 1" in markdown
    assert current["startup"]["value"]["worktree_clean"] is True
    assert "CLI entry snapshot" in markdown


def test_report_retains_unknown_source_when_git_unavailable(tmp_path):
    (tmp_path / "run.json").write_text(json.dumps({"commit": None, "worktree_clean": None, "dirty_files": None,
                                                  "diff_sha256": None,
                                                  "source_provenance": {"status": "unknown", "reason": "Git unavailable"}}))
    [batch] = build_report([tmp_path])["batches"]
    for name in ("commit", "worktree_clean", "dirty_files", "diff_sha256"):
        assert batch["source_provenance"][name]["status"] == "unknown"
