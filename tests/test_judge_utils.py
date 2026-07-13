import unittest

from src.gen.query_gen.judge_utils import (
    format_candidate_trajectory,
    format_full_candidate_trajectory,
)
from src.gen.query_gen.prompts import (
    AGENT_JUDGE_TEACHER_PROMPT,
    AGENT_JUDGE_TEACHER_USER_PROMPT,
    GRADE_AGENT_PROMPT,
)


class CandidateTrajectoryFormattingTest(unittest.TestCase):
    def test_prompt_uses_tool_grounded_verification_without_privileged_fields(self):
        self.assertIn("current state of the environment", AGENT_JUDGE_TEACHER_PROMPT)
        self.assertNotIn("Do NOT repair", AGENT_JUDGE_TEACHER_PROMPT)
        self.assertNotIn("reference answer", AGENT_JUDGE_TEACHER_PROMPT.lower())
        self.assertIn("# Candidate Trajectory", AGENT_JUDGE_TEACHER_USER_PROMPT)
        self.assertNotIn("{scenario}", AGENT_JUDGE_TEACHER_USER_PROMPT)
        self.assertNotIn("{history}", AGENT_JUDGE_TEACHER_USER_PROMPT)
        self.assertNotIn("{goals}", AGENT_JUDGE_TEACHER_USER_PROMPT)
        self.assertNotIn("{answer}", AGENT_JUDGE_TEACHER_USER_PROMPT)
        self.assertIn("<decision>", AGENT_JUDGE_TEACHER_PROMPT)

    def test_full_trajectory_is_lossless_but_excludes_reasoning_and_initial_user(self):
        trajectory = [
            {"role": "user", "content": "original task"},
            {
                "role": "tool_call",
                "reasoning_content": "hidden chain",
                "content": [
                    {"name": "lookup", "arguments": '{"id": 1}'},
                    {"name": "inspect", "arguments": "{}"},
                ],
            },
            {
                "role": "tool_response",
                "content": [{"record": 1}, {"status": "ready"}],
            },
            {
                "role": "user",
                "content": "Tool call parse error; try again.",
            },
            {
                "role": "assistant",
                "reasoning_content": "more hidden chain",
                "content": "candidate final",
            },
        ]

        rendered = format_full_candidate_trajectory(trajectory)

        self.assertNotIn("hidden chain", rendered)
        self.assertNotIn("original task", rendered)
        self.assertIn('"name": "lookup"', rendered)
        self.assertIn('"name": "inspect"', rendered)
        self.assertIn('"record": 1', rendered)
        self.assertIn("Tool call parse error; try again.", rendered)
        self.assertIn("candidate final", rendered)
        self.assertLess(rendered.index('"name": "lookup"'), rendered.index('"record": 1'))

    def test_uses_aj_bench_ds_compression_rules(self):
        trajectory = [
            {"role": "user", "content": "original task"},
            {
                "role": "tool_call",
                "reasoning_content": "r" * 205,
                "content": [
                    {"name": "lookup", "arguments": "a" * 105},
                    {"name": "inspect", "arguments": "{}"},
                ],
            },
            {"role": "tool_response", "content": ["secret output"]},
            {"role": "assistant", "content": "final answer"},
        ]

        summary = format_candidate_trajectory(trajectory)

        self.assertNotIn("original task", summary)
        self.assertNotIn("secret output", summary)
        self.assertNotIn("final answer", summary)
        self.assertIn(f"[ORIGINAL AGENT] {'r' * 200}...", summary)
        self.assertIn(f"[TOOL CALL] lookup: {'a' * 100}...", summary)
        self.assertIn("[TOOL CALL] inspect: {}", summary)

    def test_keeps_only_the_last_thirty_summary_entries(self):
        trajectory = [{"role": "user", "content": "task"}]
        trajectory.extend(
            {
                "role": "tool_call",
                "content": [{"name": f"tool_{i}", "arguments": "{}"}],
            }
            for i in range(35)
        )
        trajectory.append({"role": "assistant", "content": "done"})

        lines = format_candidate_trajectory(trajectory).splitlines()

        self.assertEqual(30, len(lines))
        self.assertNotIn("tool_4", "\n".join(lines))
        self.assertIn("tool_5", lines[0])
        self.assertIn("tool_34", lines[-1])


class GradeAgentPromptTest(unittest.TestCase):
    def test_prompt_requires_structured_unweighted_binary_checks(self):
        self.assertIn("CONSTRAINTS", GRADE_AGENT_PROMPT)
        self.assertIn("SUBGOALS", GRADE_AGENT_PROMPT)
        self.assertIn("def evaluate", GRADE_AGENT_PROMPT)
        self.assertNotIn("def check_gates", GRADE_AGENT_PROMPT)
        self.assertNotIn("def score_points", GRADE_AGENT_PROMPT)
        self.assertIn("There are no weights", GRADE_AGENT_PROMPT)
        self.assertIn('{"role": "tool_call"', GRADE_AGENT_PROMPT)
        self.assertIn('{"role": "tool_response"', GRADE_AGENT_PROMPT)
        self.assertIn("same list index", GRADE_AGENT_PROMPT)


if __name__ == "__main__":
    unittest.main()
