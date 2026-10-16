from src.data.process_judge_sft import convert_querygen_sample_to_rows


def _sample():
    reference = {
        "grade_success": True,
        "judge": {
            "decision": True,
            "evidence": "Verified.",
            "termination_reason": "assistant_final",
            "trajectory": [
                {"role": "user", "content": "Verify it."},
                {"role": "assistant", "content": "Approved.", "tools": []},
            ],
        },
    }
    task = {"covered": ["first"], "reference": reference}
    return {
        "envs": ["App"],
        "scenarios": [{
            "phases": [{"id": "first", "envs": ["App"]}],
            "turns": [{
                "init_state": {"App": {}},
                "tasks": [task],
                "best_task": task,
            }],
        }],
    }


def test_judge_sft_exports_verified_trajectories():
    assert len(convert_querygen_sample_to_rows(_sample())) == 1


def test_judge_sft_uses_the_turns_progressively_unlocked_tools():
    sample = _sample()
    turn = sample["scenarios"][0]["turns"][0]
    turn["init_state"] = {"Early": {}, "Future": {}}
    turn["best_task"] = {"covered": ["first"]}
    sample["envs"] = ["Early", "Future"]
    sample["scenarios"] = [{
        "phases": [
            {"id": "first", "envs": ["Early"]},
            {"id": "second", "envs": ["Future"]},
        ],
        "turns": [turn],
    }]

    class Manager:
        def filter_tools(self, envs):
            return [{"name": f"{env.lower()}_lookup"} for env in envs]

    rows = convert_querygen_sample_to_rows(sample, tool_manager=Manager())

    assert rows[0]["meta_info"]["envs"] == ["Early"]
    assert rows[0]["tools"] == [{"name": "early_lookup"}]
