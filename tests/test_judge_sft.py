import json
import tempfile
import unittest
from pathlib import Path

from src.data.judge_sft import convert_sample_to_judge_sft_rows, export_judge_sft


def _teacher_trajectory(decision: bool):
    verdict = str(decision).lower()
    return [
        {"role": "user", "content": "verify this task"},
        {
            "role": "tool_call",
            "reasoning_content": "I should inspect both records.",
            "content": [
                {"name": "demo_get", "arguments": '{"id": 1}'},
                {"name": "demo_list", "arguments": "{}"},
            ],
        },
        {"role": "tool_response", "content": ['{"id": 1}', "[]"]},
        {
            "role": "assistant",
            "reasoning_content": "The evidence is sufficient.",
            "content": f"<decision>{verdict}</decision>\n<evidence>checked records</evidence>",
        },
    ]


def _attempt(
    decision,
    grade_score,
    *,
    grade_success=None,
    grade_report=None,
    mutated=False,
    error="",
):
    attempt = {
        "trajectory": [],
        "final_state": {},
        "termination_reason": "max_tool_rounds",
        "judge_decision": decision,
        "grade_score": grade_score,
        "agent_judge_teacher_trajectory": _teacher_trajectory(decision),
        "agent_judge_teacher_decision": decision,
        "agent_judge_teacher_evidence": "checked records",
        "agent_judge_teacher_state_diff": "changed" if mutated else "No environment state changed.",
        "agent_judge_teacher_mutated": mutated,
        "agent_judge_teacher_error": error,
    }
    if grade_success is not None:
        attempt["grade_success"] = grade_success
    if grade_report is not None:
        attempt["grade_report"] = grade_report
    return attempt


def _sample(attempts):
    return {
        "id": "sample-1",
        "envs": ["Demo"],
        "judge_config": {
            "backend": "agent",
            "agent_model": "teacher-model",
            "model_family": "Qwen3",
            "prompt_version": "full_trajectory_v1",
            "trajectory_mode": "full",
            "trajectory_compression": None,
            "system_prompt": "You are a verification agent.",
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "demo_get",
                        "description": "Get a record",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ],
        },
        "turns": [
            {
                "tasks": [
                    {
                        "query": "check it",
                        "attempts": attempts,
                    }
                ]
            }
        ],
    }


class JudgeSftConversionTest(unittest.TestCase):
    def test_builds_standard_tool_messages_and_verified_subset(self):
        sample = _sample([
            _attempt(True, 1.0),
            _attempt(True, 0.0),
            _attempt(False, 0.0, mutated=True),
        ])

        all_rows, verified_rows, stats = convert_sample_to_judge_sft_rows(sample, "sample.json")

        self.assertEqual(3, len(all_rows))
        self.assertEqual(1, len(verified_rows))
        self.assertEqual(3, stats["complete"])
        row = verified_rows[0]
        self.assertEqual("You are a verification agent.", row["messages"][0]["content"])
        assistant_call = row["messages"][2]
        self.assertEqual("I should inspect both records.", assistant_call["reasoning_content"])
        self.assertEqual("call_0001_00", assistant_call["tool_calls"][0]["id"])
        self.assertEqual("call_0001_00", row["messages"][3]["tool_call_id"])
        self.assertEqual("call_0001_01", row["messages"][4]["tool_call_id"])
        self.assertEqual("The evidence is sufficient.", row["messages"][5]["reasoning_content"])
        self.assertEqual("demo_get", row["tools"][0]["function"]["name"])
        self.assertEqual("full", row["metadata"]["trajectory_mode"])
        self.assertIsNone(row["metadata"]["trajectory_compression"])
        self.assertEqual("max_tool_rounds", row["metadata"]["termination_reason"])
        self.assertEqual("verify this task", row["messages"][1]["content"])

    def test_legacy_config_recovers_ajbench_trajectory_mode(self):
        sample = _sample([_attempt(True, 1.0)])
        sample["judge_config"].pop("trajectory_mode")
        sample["judge_config"].pop("trajectory_compression")
        sample["judge_config"]["prompt_version"] = "ajbench_ds_v1"

        all_rows, _, _ = convert_sample_to_judge_sft_rows(sample, "legacy.json")

        self.assertEqual("ajbench", all_rows[0]["metadata"]["trajectory_mode"])

    def test_explicit_grade_success_takes_precedence_over_scalar_score(self):
        report = {
            "constraints": [],
            "subgoals": [{
                "id": "done",
                "description": "Task is done.",
                "passed": False,
                "evidence": {"actual": "missing"},
            }],
            "reward": 1.0,
            "success": False,
            "error": "",
        }
        sample = _sample([
            _attempt(
                False,
                1.0,
                grade_success=False,
                grade_report=report,
            )
        ])

        all_rows, verified_rows, _ = convert_sample_to_judge_sft_rows(
            sample, "structured.json"
        )

        self.assertEqual(1, len(verified_rows))
        self.assertFalse(all_rows[0]["metadata"]["grade_success"])
        self.assertEqual("done", all_rows[0]["metadata"]["grade_report"]["subgoals"][0]["id"])

    def test_skips_incomplete_teacher_trajectories(self):
        incomplete = _attempt(True, 1.0)
        incomplete["agent_judge_teacher_decision"] = None
        incomplete["agent_judge_teacher_evidence"] = ""

        all_rows, verified_rows, stats = convert_sample_to_judge_sft_rows(
            _sample([incomplete]), "sample.json"
        )

        self.assertEqual([], all_rows)
        self.assertEqual([], verified_rows)
        self.assertEqual(1, stats["incomplete"])

    def test_retry_trace_is_kept_in_all_but_rejected_from_verified(self):
        retried = _attempt(True, 1.0)
        retried["agent_judge_teacher_retry_count"] = 1
        retried["agent_judge_teacher_retry_errors"] = ["AssertionError: missing decision"]

        all_rows, verified_rows, stats = convert_sample_to_judge_sft_rows(
            _sample([retried]), "sample.json"
        )

        self.assertEqual(1, len(all_rows))
        self.assertEqual([], verified_rows)
        self.assertEqual(1, stats["rejected"]["retry"])
        self.assertEqual(1, all_rows[0]["metadata"]["judge_retry_count"])

    def test_legacy_retry_prompt_is_rejected_from_verified(self):
        retried = _attempt(True, 1.0)
        retried["agent_judge_teacher_trajectory"][0] = {
            "role": "user",
            "content": "⚠️ Error attempt: AssertionError('missing decision'). Please retry...",
        }

        all_rows, verified_rows, stats = convert_sample_to_judge_sft_rows(
            _sample([retried]), "legacy.json"
        )

        self.assertEqual(1, len(all_rows))
        self.assertEqual([], verified_rows)
        self.assertEqual(1, stats["rejected"]["retry"])

    def test_includes_uncommitted_current_turn(self):
        sample = _sample([])
        sample["current_turn"] = {
            "tasks": [{"query": "unfinished", "attempts": [_attempt(False, None)]}]
        }

        all_rows, verified_rows, stats = convert_sample_to_judge_sft_rows(sample, "sample.json")

        self.assertEqual(1, len(all_rows))
        self.assertEqual([], verified_rows)
        self.assertEqual(1, stats["complete"])

    def test_exports_all_and_verified_with_shared_file_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            for index in range(2):
                sample = _sample([_attempt(True, 1.0)])
                sample["id"] = f"sample-{index}"
                (raw / f"sample-{index}.json").write_text(json.dumps(sample), encoding="utf-8")

            stats = export_judge_sft(raw, root / "out", train_ratio=0.5)

            expected = [
                "judge_all_train.jsonl",
                "judge_all_val.jsonl",
                "judge_export_stats.json",
                "judge_verified_train.jsonl",
                "judge_verified_val.jsonl",
            ]
            self.assertEqual(expected, sorted(p.name for p in (root / "out").iterdir()))
            self.assertEqual(1, stats["splits"]["train"]["all"])
            self.assertEqual(1, stats["splits"]["val"]["verified"])


if __name__ == "__main__":
    unittest.main()
