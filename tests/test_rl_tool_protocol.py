import hashlib
import json
from pathlib import Path

import pytest

from src.data import process_data
from src.data.validate_data import Report, validate_package, validate_rl


def _rl_row(protocol: str | None):
    grade = "def evaluate(trajectory, initial_state, final_state):\n    return {}\n"
    env_source = "VALUE = 1\n"
    digest = hashlib.sha256(env_source.encode()).hexdigest()
    metadata = {
        "lifecycle_id": "life",
        "phase": "phase_0",
        "initial_state": {"Test": {}},
        "final_state": {"Test": {}},
        "grade_fcn": grade,
        "grade_fcn_sha256": hashlib.sha256(grade.encode()).hexdigest(),
        "envs": {"Test": {"path": f"envs/Test_{digest}.py", "sha256": digest}},
    }
    if protocol is not None:
        metadata["tool_protocol"] = protocol
    system = "Use tools."
    if protocol == "hierarchical":
        system += "\n\n### Using Agent Tools"
    return {
        "id": "life:phase_0",
        "prompt": [{"role": "system", "content": system}, {"role": "user", "content": "Do the work."}],
        "label": {"ground_truth": [{"name": "test_lookup", "arguments": {}}]},
        "metadata": metadata,
    }, env_source, digest


def _write_rl_package(root: Path, protocol: str | None):
    row, env_source, digest = _rl_row(protocol)
    training = root / "rl/train.jsonl"
    training.parent.mkdir(parents=True)
    (root / "rl/envs").mkdir()
    (root / "rl/envs" / f"Test_{digest}.py").write_text(env_source)
    training.write_text(json.dumps(row) + "\n")
    actual = protocol or "direct"
    manifest = {
        "policy": {
            "split_policy": "success-count-v1",
            "sft_tool_protocol": "direct",
            "rl_tool_protocol": "direct",
        },
        "counts": {"rl": 1},
        "row_counts": {"rl": 1},
        "files": {"rl/train.jsonl": {
            "sha256": hashlib.sha256(training.read_bytes()).hexdigest(),
            "rows": 1,
        }},
        "rl_tool_protocols": {actual: 1},
        "phases": [{
            "lifecycle_id": "life", "phase": "phase_0", "split": "rl", "row_count": 1,
            "tool_protocol": actual, "student_successes": 0, "teacher_successes": 0,
            "student_samples": 8, "teacher_samples": 8,
        }],
    }
    (root / "manifest.json").write_text(json.dumps(manifest))
    return row


def test_resolve_rl_tool_protocol_default_and_mixed():
    assert process_data.resolve_rl_tool_protocol("direct", "hierarchical") == "direct"
    assert process_data.resolve_rl_tool_protocol("hierarchical", "direct") == "hierarchical"
    assert process_data.resolve_rl_tool_protocol("mixed", "hierarchical") == "hierarchical"
    assert process_data.resolve_rl_tool_protocol("mixed", "direct") == "direct"
    with pytest.raises(ValueError):
        process_data.resolve_rl_tool_protocol("typo")


def test_hierarchical_slime_inputs_expand_ecosystem_members_and_default_worlds(monkeypatch):
    class Manager:
        def filter_tools(self, envs, *, exporter_version=1):
            assert envs == ["A", "B"]
            return []

        def default_world(self, env):
            return {"default": env}

        def validate_config(self, env, config):
            return "Successfully validated"

    manager = Manager()
    monkeypatch.setattr(
        process_data, "ecosystem_catalog",
        lambda manager, active, version, preferred=None: ("Eco", {"A": "a", "B": "b"}, {}),
    )
    monkeypatch.setattr(
        process_data, "_snapshot_paths",
        lambda sample, active, tool_manager: {"A": {"path": "A.py", "sha256": "a" * 64}},
    )
    monkeypatch.setattr(
        process_data, "_discovery_env_binding",
        lambda env, tool_manager: {"path": f"{env}.py", "sha256": env.lower() * 64},
    )
    monkeypatch.setattr(process_data, "task_schema_exporter_version", lambda task: 3)
    name, member_map, ordered, paths, initial, final, tools = process_data._hierarchical_slime_inputs(
        {}, ["A"], {"A": {"value": 0}}, {"final_state": {"A": {"value": 1}}}, {}, manager,
    )
    assert name == "Eco"
    assert member_map == {"A": "a", "B": "b"}
    assert ordered == ["A", "B"]
    assert set(paths) == {"A", "B"}
    assert initial == {"A": {"value": 0}, "B": {"default": "B"}}
    assert final == {"A": {"value": 1}, "B": {"default": "B"}}
    assert tools == []


def test_hierarchical_slime_inputs_use_lifecycle_snapshot_for_inactive_member(tmp_path, monkeypatch):
    envs = tmp_path / "envs"
    envs.mkdir()
    member_source = "VALUE = 2\n"
    member_path = envs / "B.py"
    member_path.write_text(member_source, encoding="utf-8")
    digest = hashlib.sha256(member_source.encode()).hexdigest()
    lifecycle = tmp_path / "lifecycle.json"
    lifecycle.write_text(json.dumps({
        "environment_bindings": {
            "B": {"path": "envs/B.py", "sha256": digest},
        },
    }), encoding="utf-8")

    class Manager:
        def filter_tools(self, envs, *, exporter_version=1):
            return []

        def default_world(self, env):
            return {"default": env}

        def validate_config(self, env, config):
            return "Successfully validated"

    monkeypatch.setattr(
        process_data, "ecosystem_catalog",
        lambda manager, active, version, preferred=None: ("Eco", {"A": "a", "B": "b"}, {}),
    )
    monkeypatch.setattr(
        process_data, "_snapshot_paths",
        lambda sample, active, tool_manager: {"A": {"path": "A.py", "sha256": "a" * 64}},
    )

    def fail_global_registry(*args, **kwargs):
        raise AssertionError("inactive member should use the lifecycle snapshot")

    monkeypatch.setattr(process_data, "_discovery_env_binding", fail_global_registry)
    monkeypatch.setattr(process_data, "task_schema_exporter_version", lambda task: 3)
    _name, _members, ordered, paths, initial, final, _tools = process_data._hierarchical_slime_inputs(
        {"environment_config_path": str(lifecycle)},
        ["A"], {"A": {"value": 0}}, {"final_state": {"A": {"value": 1}}}, {}, Manager(),
    )
    assert ordered == ["A", "B"]
    assert paths["B"]["sha256"] == digest
    assert Path(paths["B"]["path"]).resolve() == member_path.resolve()
    assert initial["B"] == {"default": "B"} and final["B"] == {"default": "B"}


@pytest.mark.parametrize("protocol", [None, "direct", "hierarchical"])
def test_validate_rl_accepts_direct_default_and_hierarchical_rows(tmp_path, protocol):
    row, env_source, digest = _rl_row(protocol)
    path = tmp_path / "train.jsonl"
    path.write_text(json.dumps(row) + "\n")
    envs_dir = tmp_path / "envs"
    envs_dir.mkdir()
    (envs_dir / f"Test_{digest}.py").write_text(env_source)
    report = Report(0)
    validate_rl(path, envs_dir, report)
    assert report.summary()["errors"] == 0, report.summary()


def test_validate_rl_rejects_hierarchical_row_without_instructions(tmp_path):
    row, env_source, digest = _rl_row("hierarchical")
    row["prompt"][0]["content"] = "Use tools."
    path = tmp_path / "train.jsonl"
    path.write_text(json.dumps(row) + "\n")
    envs_dir = tmp_path / "envs"
    envs_dir.mkdir()
    (envs_dir / f"Test_{digest}.py").write_text(env_source)
    report = Report(0)
    validate_rl(path, envs_dir, report)
    assert report.summary()["issues"]["error:rl_row"] == 1


def test_package_membership_requires_rl_row_protocol_to_match_phase(tmp_path):
    _write_rl_package(tmp_path, "hierarchical")
    assert validate_package(tmp_path, split="rl")["errors"] == 0

    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["phases"][0]["tool_protocol"] = "direct"
    manifest_path.write_text(json.dumps(manifest))
    result = validate_package(tmp_path, split="rl")
    assert result["issues"]["error:membership"] == 1
