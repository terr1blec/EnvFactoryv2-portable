import unittest
import logging
import json
import tempfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.gen.query_gen import QueryGen, QueryGenContext, QueryGenConfig
from src.gen.query_gen.query import Attempt, Task, Turn


class FakeContextManager:
    def __init__(self):
        self.session = object()
        self.prompts = {}

    def get_session(self, **kwargs):
        return self.session

    def get_prompt(self, **kwargs):
        return self.prompts.pop((kwargs["id"], kwargs["sub_id"]), None)

    def set_prompt(self, id, sub_id, prompt):
        self.prompts[(id, sub_id)] = prompt

    async def get_session_steps(self, *args, **kwargs):
        return 0

    def close_session(self, *args, **kwargs):
        return None


class FakeGenLogger:
    def __init__(self):
        self.logger = logging.getLogger("query-save-test")

    async def dump_log(self, *args, **kwargs):
        return None


class FakeParser:
    def extract_tool_calls(self, output):
        if output == "TOOL":
            return [SimpleNamespace(name="demo_write", arguments='{"value": 2}')]
        return []

    def format_tool_responses(self, responses):
        return str(responses)

    def is_tool_call_attempt(self, output):
        return output == "BAD_TOOL"


class FakeToolManager:
    def __init__(self):
        self.clients = {}
        self.call_count = 0

    def get_or_create_client(self, client_id, config):
        self.clients[client_id] = deepcopy(config)

    def resolve_server(self, tool_name):
        return "Demo"

    def call_tool(self, client_id, tool_name, arguments):
        self.call_count += 1
        self.clients[client_id]["value"] = 2
        return '{"value": 2}'

    def close_client(self, client_id):
        return self.clients.pop(client_id)


class JudgeConfigTest(unittest.TestCase):
    def test_llm_is_the_default_backend(self):
        self.assertEqual("llm", QueryGenConfig().judge_backend)

    def test_full_trajectory_is_the_default_judge_mode(self):
        self.assertEqual("full", QueryGenConfig().judge_trajectory_mode)

    def test_tool_round_limit_has_canonical_name(self):
        config = QueryGenConfig()

        self.assertEqual(8, config.max_tool_rounds)
        self.assertIsNone(config.max_solve_turns)

    def test_legacy_solve_turn_limit_sets_tool_round_limit(self):
        config = QueryGenConfig(max_solve_turns=3)

        self.assertEqual(3, config.max_tool_rounds)

    def test_conflicting_tool_round_limits_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "max_tool_rounds"):
            QueryGenConfig(max_tool_rounds=4, max_solve_turns=3)

    def test_rejects_unknown_backend(self):
        with self.assertRaisesRegex(ValueError, "judge_backend"):
            QueryGenConfig(judge_backend="unknown")

    def test_rejects_unknown_trajectory_mode(self):
        with self.assertRaisesRegex(ValueError, "judge_trajectory_mode"):
            QueryGenConfig(judge_trajectory_mode="unknown")

    def test_rejects_invalid_grade_holdout_ratio(self):
        for ratio in (0.0, 1.0, -0.1, 1.1):
            with self.subTest(ratio=ratio):
                with self.assertRaisesRegex(ValueError, "grade_holdout_ratio"):
                    QueryGenConfig(grade_holdout_ratio=ratio)


class JudgeBackendTest(unittest.IsolatedAsyncioTestCase):
    def make_gen(self, config):
        gen = QueryGen.__new__(QueryGen)
        gen.config = config
        gen.logger = SimpleNamespace(logger=logging.getLogger("judge-backend-test"))
        gen.judge_agent = SimpleNamespace(name="JudgeAgent")
        gen.agent_judge_teacher_agent = SimpleNamespace(name="AgentJudgeTeacher")
        return gen

    def make_context(self, config):
        task = Task(attempts=[Attempt(), Attempt()])
        return QueryGenContext(
            config=config,
            id="sample",
            current_turn=Turn(tasks=[task]),
        )

    async def test_agent_backend_is_canonical_and_skips_static_judge(self):
        gen = self.make_gen(SimpleNamespace(judge_backend="agent", run_agent_judge_teacher=False))
        calls = []

        async def static_judge(*args, **kwargs):
            calls.append("llm")
            return True

        async def agent_judge(context, k, **kwargs):
            calls.append(f"agent:{k}")
            context.current_turn.current_task.attempts[k].agent_judge_teacher_decision = bool(k)

        gen._judge_one = static_judge
        gen._agent_judge_teacher_one = agent_judge
        context = self.make_context(gen.config)

        await gen._run_judges(context, turn_idx=0)

        self.assertEqual(["agent:0", "agent:1"], calls)
        self.assertEqual([False, True], [a.judge_decision for a in context.current_turn.current_task.attempts])

    async def test_llm_backend_can_run_agent_teacher_in_shadow_mode(self):
        gen = self.make_gen(SimpleNamespace(judge_backend="llm", run_agent_judge_teacher=True))
        calls = []

        async def static_judge(context, k, **kwargs):
            calls.append(f"llm:{k}")
            return k == 0

        async def agent_judge(context, k, **kwargs):
            calls.append(f"agent:{k}")
            context.current_turn.current_task.attempts[k].agent_judge_teacher_decision = k == 1

        gen._judge_one = static_judge
        gen._agent_judge_teacher_one = agent_judge
        context = self.make_context(gen.config)

        await gen._run_judges(context, turn_idx=0)

        self.assertEqual([True, False], [a.judge_decision for a in context.current_turn.current_task.attempts])
        self.assertCountEqual(["llm:0", "llm:1", "agent:0", "agent:1"], calls)


class SolveFinalizationTest(unittest.IsolatedAsyncioTestCase):
    def make_gen_and_context(self, *, max_tool_rounds=2):
        config = SimpleNamespace(max_tool_rounds=max_tool_rounds, max_agent_turns=2)
        context = QueryGenContext(
            config=config,
            id="solve-finalization",
            current_turn=Turn(
                init_state={"Demo": {"value": 1}},
                tasks=[Task(query="set value and report the result")],
            ),
        )
        gen = QueryGen.__new__(QueryGen)
        gen.config = config
        gen.solve_agent = SimpleNamespace(name="SolveAgent")
        gen.solve_finalize_agent = SimpleNamespace(name="SolveFinalizeAgent")
        gen.context_manager = FakeContextManager()
        gen.template = SimpleNamespace(tool_parser=FakeParser())
        gen.tool_manager = FakeToolManager()
        gen.logger = SimpleNamespace(logger=logging.getLogger("solve-finalization-test"))
        return gen, context

    async def test_normal_assistant_response_stops_without_finalizer(self):
        gen, context = self.make_gen_and_context()
        outputs = [SimpleNamespace(final_output="TOOL"), SimpleNamespace(final_output="DONE")]
        gen.log = AsyncMock(side_effect=[
            {"reasoning_content": "write"},
            {"reasoning_content": "report"},
        ])
        runner = AsyncMock(side_effect=outputs)

        with patch("src.gen.query_gen.Runner.run", new=runner):
            trajectory, final_state, termination_reason = await gen._solve_one(
                context, 0, sub_id="solve:0"
            )

        self.assertEqual("assistant_final", termination_reason)
        self.assertEqual("assistant", trajectory[-1]["role"])
        self.assertEqual("DONE", trajectory[-1]["content"])
        self.assertEqual(1, gen.tool_manager.call_count)
        self.assertEqual(gen.solve_agent, runner.await_args_list[-1].args[0])
        self.assertEqual(2, final_state["Demo"]["value"])

    async def test_tool_budget_runs_one_no_tools_finalization(self):
        gen, context = self.make_gen_and_context(max_tool_rounds=2)
        outputs = [
            SimpleNamespace(final_output="TOOL"),
            SimpleNamespace(final_output="TOOL"),
            SimpleNamespace(final_output="FINAL REPORT"),
        ]
        gen.log = AsyncMock(side_effect=[
            {"reasoning_content": "write once"},
            {"reasoning_content": "write twice"},
            {"reasoning_content": "finalize"},
        ])
        runner = AsyncMock(side_effect=outputs)

        with patch("src.gen.query_gen.Runner.run", new=runner):
            trajectory, _, termination_reason = await gen._solve_one(
                context, 0, sub_id="solve:0"
            )

        self.assertEqual("max_tool_rounds", termination_reason)
        self.assertEqual(2, gen.tool_manager.call_count)
        self.assertEqual(3, runner.await_count)
        self.assertEqual(gen.solve_finalize_agent, runner.await_args_list[-1].args[0])
        self.assertEqual("assistant", trajectory[-1]["role"])
        self.assertEqual("FINAL REPORT", trajectory[-1]["content"])

    async def test_malformed_tool_attempt_does_not_consume_tool_round(self):
        gen, context = self.make_gen_and_context(max_tool_rounds=1)
        outputs = [
            SimpleNamespace(final_output="BAD_TOOL"),
            SimpleNamespace(final_output="TOOL"),
            SimpleNamespace(final_output="FINAL REPORT"),
        ]
        gen.log = AsyncMock(side_effect=[
            {"reasoning_content": "malformed"},
            {"reasoning_content": "write"},
            {"reasoning_content": "finalize"},
        ])
        runner = AsyncMock(side_effect=outputs)

        with patch("src.gen.query_gen.Runner.run", new=runner):
            trajectory, _, termination_reason = await gen._solve_one(
                context, 0, sub_id="solve:0"
            )

        self.assertEqual("max_tool_rounds", termination_reason)
        self.assertEqual(1, gen.tool_manager.call_count)
        self.assertEqual(3, runner.await_count)
        self.assertEqual("FINAL REPORT", trajectory[-1]["content"])

    async def test_finalizer_tool_syntax_is_recorded_but_not_executed(self):
        gen, context = self.make_gen_and_context(max_tool_rounds=1)
        outputs = [SimpleNamespace(final_output="TOOL"), SimpleNamespace(final_output="TOOL")]
        gen.log = AsyncMock(side_effect=[
            {"reasoning_content": "write"},
            {"reasoning_content": "bad finalizer output"},
        ])

        with patch("src.gen.query_gen.Runner.run", new=AsyncMock(side_effect=outputs)):
            trajectory, _, termination_reason = await gen._solve_one(
                context, 0, sub_id="solve:0"
            )

        self.assertEqual("max_tool_rounds", termination_reason)
        self.assertEqual(1, gen.tool_manager.call_count)
        self.assertEqual("assistant", trajectory[-1]["role"])
        self.assertEqual("TOOL", trajectory[-1]["content"])

    async def test_tool_execution_error_sets_error_termination_reason(self):
        gen, context = self.make_gen_and_context(max_tool_rounds=1)
        gen.log = AsyncMock(return_value={"reasoning_content": "write"})

        def fail_tool(*args, **kwargs):
            raise RuntimeError("tool failed")

        gen.tool_manager.call_tool = fail_tool
        with patch(
            "src.gen.query_gen.Runner.run",
            new=AsyncMock(return_value=SimpleNamespace(final_output="TOOL")),
        ):
            trajectory, _, termination_reason = await gen._solve_one(
                context, 0, sub_id="solve:0"
            )

        self.assertEqual("error", termination_reason)
        self.assertEqual("tool_call", trajectory[-1]["role"])


class AgentJudgePersistenceTest(unittest.IsolatedAsyncioTestCase):
    def make_gen_and_context(self):
        config = SimpleNamespace(max_tool_rounds=2, max_agent_turns=2, max_retries=1)
        attempt = Attempt(
            trajectory=[{"role": "user", "content": "do it"}],
            final_state={"Demo": {"value": 1}},
        )
        task = Task(query="do it", goals="value must be 2", answer="value is 2", attempts=[attempt])
        context = QueryGenContext(
            config=config,
            id="sample",
            scenario="demo",
            current_turn=Turn(tasks=[task]),
        )
        gen = QueryGen.__new__(QueryGen)
        gen.config = config
        gen.logger = SimpleNamespace(logger=logging.getLogger("judge-persistence-test"))
        gen.agent_judge_teacher_agent = SimpleNamespace(name="AgentJudgeTeacher")
        gen.agent_judge_teacher_finalize_agent = SimpleNamespace(
            name="AgentJudgeTeacherFinalize"
        )
        gen.context_manager = FakeContextManager()
        gen.template = SimpleNamespace(tool_parser=FakeParser())
        gen.tool_manager = FakeToolManager()
        return gen, context, attempt

    async def test_write_tool_mutates_only_the_judge_copy(self):
        gen, context, attempt = self.make_gen_and_context()
        outputs = [SimpleNamespace(final_output="TOOL"), SimpleNamespace(final_output="DONE")]
        gen.log = AsyncMock(side_effect=[
            {"reasoning_content": "inspect"},
            {"reasoning_content": "verified", "decision": "true", "evidence": "value is 2"},
        ])

        with patch("src.gen.query_gen.Runner.run", new=AsyncMock(side_effect=outputs)):
            await QueryGen._agent_judge_teacher_one.__wrapped__(gen, context, 0, sub_id="judge:0")

        self.assertEqual({"Demo": {"value": 1}}, attempt.final_state)
        self.assertTrue(attempt.agent_judge_teacher_mutated)
        self.assertIn("value", attempt.agent_judge_teacher_state_diff)
        self.assertEqual(True, attempt.agent_judge_teacher_decision)
        self.assertEqual("", attempt.agent_judge_teacher_error)

    async def test_tool_budget_runs_one_no_tools_judge_finalization(self):
        gen, context, attempt = self.make_gen_and_context()
        outputs = [
            SimpleNamespace(final_output="TOOL"),
            SimpleNamespace(final_output="TOOL"),
            SimpleNamespace(final_output="DONE"),
        ]
        gen.log = AsyncMock(side_effect=[
            {"reasoning_content": "inspect once"},
            {"reasoning_content": "inspect twice"},
            {
                "reasoning_content": "finalize",
                "decision": "true",
                "evidence": "value is 2",
            },
        ])
        runner = AsyncMock(side_effect=outputs)

        with patch("src.gen.query_gen.Runner.run", new=runner):
            await QueryGen._agent_judge_teacher_one.__wrapped__(
                gen, context, 0, sub_id="judge:0"
            )

        self.assertEqual(2, gen.tool_manager.call_count)
        self.assertEqual(3, runner.await_count)
        self.assertEqual(
            gen.agent_judge_teacher_finalize_agent,
            runner.await_args_list[-1].args[0],
        )
        self.assertEqual("assistant", attempt.agent_judge_teacher_trajectory[-1]["role"])
        self.assertTrue(attempt.agent_judge_teacher_decision)

    async def test_successful_retry_preserves_original_judge_trajectory(self):
        gen, context, attempt = self.make_gen_and_context()
        gen.log = AsyncMock(side_effect=[
            {"reasoning_content": "missing verdict"},
            {
                "reasoning_content": "corrected verdict",
                "decision": "true",
                "evidence": "verified after retry",
            },
        ])
        runner = AsyncMock(side_effect=[
            SimpleNamespace(final_output="I am not done"),
            SimpleNamespace(final_output="<decision>true</decision>"),
        ])

        with patch("src.gen.query_gen.Runner.run", new=runner):
            await gen._agent_judge_teacher_one(context, 0, sub_id="judge:0")

        trajectory = attempt.agent_judge_teacher_trajectory
        self.assertIn("# Task", trajectory[0]["content"])
        self.assertEqual(
            ["user", "assistant", "user", "assistant"],
            [step["role"] for step in trajectory],
        )
        self.assertIn("Error attempt", trajectory[2]["content"])
        self.assertEqual(1, attempt.agent_judge_teacher_retry_count)
        self.assertEqual(1, len(attempt.agent_judge_teacher_retry_errors))
        self.assertEqual("", attempt.agent_judge_teacher_error)

    async def test_invalid_verdict_saves_partial_trajectory_and_error(self):
        gen, context, attempt = self.make_gen_and_context()
        gen.log = AsyncMock(return_value={"reasoning_content": "uncertain"})

        with patch(
            "src.gen.query_gen.Runner.run",
            new=AsyncMock(return_value=SimpleNamespace(final_output="I cannot decide")),
        ):
            with self.assertRaises(AssertionError):
                await QueryGen._agent_judge_teacher_one.__wrapped__(gen, context, 0, sub_id="judge:0")

        self.assertEqual("assistant", attempt.agent_judge_teacher_trajectory[-1]["role"])
        self.assertIsNone(attempt.agent_judge_teacher_decision)
        self.assertIn("decision", attempt.agent_judge_teacher_error)

    async def test_full_mode_runtime_prompt_uses_observable_trace_only(self):
        gen, context, attempt = self.make_gen_and_context()
        gen.config.judge_trajectory_mode = "full"
        context.scenario = "privileged scenario"
        context.current_turn.current_task.goals = "privileged goals"
        context.current_turn.current_task.answer = "privileged reference"
        attempt.trajectory = [
            {"role": "user", "content": "do it"},
            {
                "role": "tool_call",
                "reasoning_content": "hidden actor reasoning",
                "content": [{"name": "demo_get", "arguments": "{}"}],
            },
            {"role": "tool_response", "content": ["full tool evidence"]},
            {
                "role": "assistant",
                "reasoning_content": "hidden conclusion",
                "content": "candidate final answer",
            },
        ]
        gen.log = AsyncMock(return_value={
            "reasoning_content": "judge reasoning",
            "decision": "true",
            "evidence": "verified",
        })
        runner = AsyncMock(return_value=SimpleNamespace(final_output="DONE"))

        with patch("src.gen.query_gen.Runner.run", new=runner):
            await QueryGen._agent_judge_teacher_one.__wrapped__(
                gen, context, 0, sub_id="judge:0"
            )

        prompt = runner.await_args.kwargs["input"]
        self.assertIn("full tool evidence", prompt)
        self.assertIn("candidate final answer", prompt)
        self.assertNotIn("hidden actor reasoning", prompt)
        self.assertNotIn("hidden conclusion", prompt)
        self.assertNotIn("privileged scenario", prompt)
        self.assertNotIn("privileged goals", prompt)
        self.assertNotIn("privileged reference", prompt)


class JudgeMetadataPersistenceTest(unittest.IsolatedAsyncioTestCase):
    async def test_query_sample_records_reproducible_judge_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = SimpleNamespace(
                save_folder=Path(tmp),
                evolve_model="evolve",
                solve_model="solve",
                seed=7,
                judge_backend="agent",
                agent_judge_teacher_model="teacher",
                model_family="Qwen3",
                judge_trajectory_mode="full",
                judge_summary_max_entries=30,
                judge_summary_assistant_text_len=200,
                judge_summary_tool_arguments_len=100,
            )
            context = QueryGenContext(
                config=config,
                id="sample",
                envs=["Demo"],
                assistant_tools=[{"type": "function", "function": {"name": "demo_get"}}],
                current_turn=Turn(tasks=[Task(
                    query="unfinished",
                    attempts=[Attempt(termination_reason="max_tool_rounds")],
                )]),
            )
            gen = QueryGen.__new__(QueryGen)
            gen.config = config
            gen.logger = FakeGenLogger()
            gen.context_manager = FakeContextManager()

            await gen.terminate(context, completed=True)

            saved = json.loads(next(Path(tmp).glob("*.json")).read_text(encoding="utf-8"))
            self.assertEqual("agent", saved["judge_config"]["backend"])
            self.assertEqual("teacher", saved["judge_config"]["agent_model"])
            self.assertEqual("full_trajectory_v1", saved["judge_config"]["prompt_version"])
            self.assertEqual("demo_get", saved["judge_config"]["tools"][0]["function"]["name"])
            self.assertEqual("full", saved["judge_config"]["trajectory_mode"])
            self.assertIsNone(saved["judge_config"]["trajectory_compression"])
            self.assertEqual("unfinished", saved["current_turn"]["tasks"][0]["query"])
            self.assertEqual(
                "max_tool_rounds",
                saved["current_turn"]["tasks"][0]["attempts"][0]["termination_reason"],
            )


class StructuredGradePersistenceTest(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _grade_code():
        return """
CONSTRAINTS = []
SUBGOALS = [{"id": "value_updated", "description": "Value is updated."}]
def evaluate(trajectory, state):
    actual = state.get("Demo", {}).get("value")
    return {
        "constraints": [],
        "subgoals": [{
            "id": "value_updated",
            "passed": actual == 2,
            "evidence": {
                "expected": 2,
                "actual": actual,
                "marker": state.get("Demo", {}).get("marker"),
            },
        }],
    }
"""

    @staticmethod
    def _attempt(index, *, value=2, judge=True):
        marker = f"attempt-marker-{index}"
        return Attempt(
            trajectory=[
                {"role": "user", "content": "update value"},
                {"role": "assistant", "content": marker},
            ],
            final_state={"Demo": {"value": value, "marker": marker}},
            state_diff=marker,
            judge_decision=judge,
        )

    @staticmethod
    def _make_gen(config, code):
        gen = QueryGen.__new__(QueryGen)
        gen.config = config
        gen.grade_agent = SimpleNamespace(name="GradeAgent")
        gen.context_manager = FakeContextManager()
        gen.logger = SimpleNamespace(logger=logging.getLogger("structured-grade-test"))
        gen.log = AsyncMock(return_value={"grade": code})
        return gen

    def test_grade_split_is_deterministic_disjoint_and_handles_one_attempt(self):
        config = SimpleNamespace(seed=17, grade_holdout_ratio=0.25)
        gen = QueryGen.__new__(QueryGen)
        gen.config = config
        task = Task(query="stable split", attempts=[self._attempt(i) for i in range(8)])

        first = gen._grade_split(task)
        second = gen._grade_split(task)

        self.assertEqual(first, second)
        calibration, heldout = first
        self.assertEqual(6, len(calibration))
        self.assertEqual(2, len(heldout))
        self.assertEqual(set(range(8)), set(calibration) | set(heldout))
        self.assertFalse(set(calibration) & set(heldout))

        single = Task(query="one", attempts=[self._attempt(0)])
        self.assertEqual(([0], []), gen._grade_split(single))

    async def test_initial_grade_prompt_hides_labels_and_heldout_attempts(self):
        config = SimpleNamespace(
            seed=23,
            grade_holdout_ratio=0.25,
            max_agent_turns=2,
            max_tool_response_len=1024,
        )
        attempts = [self._attempt(i) for i in range(8)]
        task = Task(
            query="update value",
            goals="value is 2",
            answer="value becomes 2",
            attempts=attempts,
            best_attempt=attempts[0],
        )
        context = QueryGenContext(
            config=config,
            id="grade-hidden-prompt",
            current_turn=Turn(tasks=[task]),
        )
        gen = self._make_gen(config, self._grade_code())
        calibration, heldout = gen._grade_split(task)
        task.best_attempt = attempts[heldout[0]]
        runner = AsyncMock(return_value=SimpleNamespace(final_output="GRADE"))

        with patch("src.gen.query_gen.Runner.run", new=runner):
            await QueryGen._grade.__wrapped__(gen, context, sub_id="grade:0")

        prompt = runner.await_args.kwargs["input"]
        self.assertNotIn("Judge:", prompt)
        for index in calibration:
            self.assertIn(f"attempt-marker-{index}", prompt)
        for index in heldout:
            self.assertNotIn(f"attempt-marker-{index}", prompt)

    async def test_calibration_feedback_excludes_heldout_attempts(self):
        config = SimpleNamespace(
            seed=29,
            grade_holdout_ratio=0.25,
            max_agent_turns=2,
            max_tool_response_len=1024,
        )
        attempts = [self._attempt(i, judge=False) for i in range(8)]
        task = Task(
            query="update value",
            goals="value is 2",
            answer="value becomes 2",
            attempts=attempts,
            best_attempt=attempts[0],
        )
        context = QueryGenContext(
            config=config,
            id="grade-calibration-feedback",
            current_turn=Turn(tasks=[task]),
        )
        gen = self._make_gen(config, self._grade_code())
        calibration, heldout = gen._grade_split(task)

        with patch(
            "src.gen.query_gen.Runner.run",
            new=AsyncMock(return_value=SimpleNamespace(final_output="GRADE")),
        ):
            with self.assertRaises(AssertionError) as caught:
                await QueryGen._grade.__wrapped__(gen, context, sub_id="grade:0")

        feedback = str(caught.exception)
        self.assertIn("Judge Decision", feedback)
        for index in calibration:
            self.assertIn(f"attempt-marker-{index}", feedback)
        for index in heldout:
            self.assertNotIn(f"attempt-marker-{index}", feedback)

    async def test_heldout_disagreement_is_reported_without_retry(self):
        config = SimpleNamespace(
            seed=31,
            grade_holdout_ratio=0.25,
            max_agent_turns=2,
            max_tool_response_len=1024,
        )
        attempts = [self._attempt(i) for i in range(8)]
        task = Task(
            query="update value",
            goals="value is 2",
            answer="value becomes 2",
            attempts=attempts,
            best_attempt=attempts[0],
        )
        context = QueryGenContext(
            config=config,
            id="grade-heldout-eval",
            current_turn=Turn(tasks=[task]),
        )
        gen = self._make_gen(config, self._grade_code())
        calibration, heldout = gen._grade_split(task)
        for index in heldout:
            attempts[index].judge_decision = False
        runner = AsyncMock(return_value=SimpleNamespace(final_output="GRADE"))

        with patch("src.gen.query_gen.Runner.run", new=runner):
            await QueryGen._grade.__wrapped__(gen, context, sub_id="grade:0")

        self.assertEqual(1, runner.await_count)
        self.assertEqual(calibration, task.grade_calibration_indices)
        self.assertEqual(heldout, task.grade_heldout_indices)
        self.assertEqual(1.0, task.grade_calibration_consistency)
        self.assertEqual(0.0, task.grade_heldout_consistency)
        self.assertEqual(0.0, task.consistency)
        self.assertTrue(all(attempt.grade_report for attempt in attempts))

    async def test_one_attempt_uses_calibration_consistency_as_legacy_fallback(self):
        config = SimpleNamespace(
            seed=37,
            grade_holdout_ratio=0.25,
            max_agent_turns=2,
            max_tool_response_len=1024,
        )
        attempts = [self._attempt(0)]
        task = Task(
            query="update value",
            goals="value is 2",
            answer="value becomes 2",
            attempts=attempts,
            best_attempt=attempts[0],
        )
        context = QueryGenContext(
            config=config,
            id="grade-one-attempt",
            current_turn=Turn(tasks=[task]),
        )
        gen = self._make_gen(config, self._grade_code())

        with patch(
            "src.gen.query_gen.Runner.run",
            new=AsyncMock(return_value=SimpleNamespace(final_output="GRADE")),
        ):
            await QueryGen._grade.__wrapped__(gen, context, sub_id="grade:0")

        self.assertEqual([0], task.grade_calibration_indices)
        self.assertEqual([], task.grade_heldout_indices)
        self.assertEqual(1.0, task.grade_calibration_consistency)
        self.assertIsNone(task.grade_heldout_consistency)
        self.assertEqual(1.0, task.consistency)

    async def test_heldout_runtime_error_is_persisted_without_retry(self):
        config = SimpleNamespace(
            seed=41,
            grade_holdout_ratio=0.25,
            max_agent_turns=2,
            max_tool_response_len=1024,
        )
        attempts = [self._attempt(i) for i in range(8)]
        task = Task(
            query="update value",
            goals="value is 2",
            answer="value becomes 2",
            attempts=attempts,
            best_attempt=attempts[0],
        )
        gen = QueryGen.__new__(QueryGen)
        gen.config = config
        _, heldout = gen._grade_split(task)
        heldout_markers = [f"attempt-marker-{index}" for index in heldout]
        for index in heldout:
            attempts[index].judge_decision = False
        code = f"""
CONSTRAINTS = []
SUBGOALS = [{{"id": "value_updated", "description": "Value is updated."}}]
def evaluate(trajectory, state):
    marker = state.get("Demo", {{}}).get("marker")
    if marker in {heldout_markers!r}:
        raise RuntimeError("held-out-only failure")
    return {{
        "constraints": [],
        "subgoals": [{{
            "id": "value_updated",
            "passed": True,
            "evidence": {{"marker": marker}},
        }}],
    }}
"""
        gen = self._make_gen(config, code)
        context = QueryGenContext(
            config=config,
            id="grade-heldout-error",
            current_turn=Turn(tasks=[task]),
        )
        runner = AsyncMock(return_value=SimpleNamespace(final_output="GRADE"))

        with patch("src.gen.query_gen.Runner.run", new=runner):
            await QueryGen._grade.__wrapped__(gen, context, sub_id="grade:0")

        self.assertEqual(1, runner.await_count)
        self.assertEqual(0.0, task.grade_heldout_consistency)
        for index in heldout:
            self.assertIn("held-out-only failure", attempts[index].grade_report["error"])

    async def test_grade_stores_reward_success_and_diagnostic_report(self):
        code = self._grade_code()
        attempts = [
            Attempt(
                trajectory=[{"role": "user", "content": "update value"}],
                final_state={"Demo": {"value": 2}},
                judge_decision=True,
            ),
            Attempt(
                trajectory=[{"role": "user", "content": "update value"}],
                final_state={"Demo": {"value": 1}},
                judge_decision=False,
            ),
        ]
        task = Task(
            query="update value",
            goals="value is 2",
            answer="value becomes 2",
            attempts=attempts,
            best_attempt=attempts[0],
        )
        context = QueryGenContext(
            config=SimpleNamespace(max_agent_turns=2),
            id="grade-sample",
            current_turn=Turn(tasks=[task]),
        )
        gen = self._make_gen(context.config, code)

        with patch(
            "src.gen.query_gen.Runner.run",
            new=AsyncMock(return_value=SimpleNamespace(final_output="GRADE")),
        ):
            await QueryGen._grade.__wrapped__(gen, context, sub_id="grade:0")

        self.assertEqual(1.0, attempts[0].grade_score)
        self.assertTrue(attempts[0].grade_success)
        self.assertEqual("value_updated", attempts[0].grade_report["subgoals"][0]["id"])
        self.assertEqual(0.0, attempts[1].grade_score)
        self.assertFalse(attempts[1].grade_success)
        self.assertEqual(1, attempts[1].grade_report["subgoals"][0]["evidence"]["actual"])
        self.assertEqual(1.0, task.consistency)


if __name__ == "__main__":
    unittest.main()
