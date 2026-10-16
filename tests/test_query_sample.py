from src.utils.query_sample import (
    is_query_sample,
    sample_init_state,
    sample_narrative,
    sample_turns,
)


def test_nested_query_sample_accessors():
    turn = {"tasks": []}
    sample = {
        "scenarios": [
            {
                "narrative": "Opening phase.",
                "state": {"Workspace": {"status": "ready"}},
                "turns": [turn],
            },
            {
                "narrative": "Follow-up phase.",
                "state": {"Workspace": {"status": "updated"}},
                "turns": [],
            },
        ],
    }

    assert is_query_sample(sample)
    assert sample_turns(sample) == [turn]
    assert sample_narrative(sample) == "Opening phase.\n\nFollow-up phase."
    assert sample_init_state(sample) == {"Workspace": {"status": "ready"}}


def test_flat_query_sample_is_not_supported():
    assert not is_query_sample({
        "scenario": "Old phase.",
        "init_state": {"Workspace": {"status": "ready"}},
        "turns": [{"tasks": []}],
    })


def test_envgen_scenarios_are_not_query_samples():
    assert not is_query_sample({"scenarios": [{"trajectory": []}]})


def test_incomplete_batch_metadata_is_not_a_task(tmp_path):
    import pytest
    from src.utils.query_sample import load_query_sample, query_sample_paths
    for name in ("run.json", "status.json"):
        (tmp_path / name).write_text("{}")
    assert query_sample_paths(tmp_path) == []
    assert query_sample_paths(tmp_path / "run.json") == []
    with pytest.raises(ValueError, match="batch metadata"):
        load_query_sample(tmp_path / "run.json")


def test_flat_task_discovery_keeps_committed_batches_only(tmp_path):
    from src.utils.query_sample import query_sample_paths
    for name, artifact in (("done", "lifecycle.json"), ("failed", "run.json"),
                           ("planned", "plan.json")):
        folder = tmp_path / name
        folder.mkdir()
        (folder / artifact).write_text("{}")
    assert query_sample_paths(tmp_path) == [tmp_path / "done"]
