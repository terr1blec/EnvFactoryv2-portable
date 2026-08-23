import asyncio
import json
import re
import traceback
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple
from uuid import uuid4

import math

from dotenv import load_dotenv

from agents import Agent, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.tools.tool_grade import compile_grade_fcn, canonical_trajectory
from src.tools.grade_signals import (
    drop_ungrounded_defects, inspect_outcomes, noop_suspicion, parse_audit_review, render_defects,
    render_for_rewrite, render_outcome_table, subgoal_vectors, unquoted_subgoals,
)
from src.utils.decorator import retry
from src.utils.diff import diff_dict
from src.utils.parser import strip_code_fences, to_bool, truncate
from src.gen.query_gen.instructions import (
    get_grade_agent_instructions,
    get_grade_audit_agent_instructions,
    get_judge_agent_instructions,
    get_seed_agent_instructions,
    get_solve_agent_instructions,
)
from src.gen.query_gen.metrics import dependency_density, schema_field_names
from src.gen.query_gen.query import (
    Turn, Task, Attempt, TodoItem,
    load_todo_item, mark_covered_done, pending_todos, skip_pending,
)
from src.gen.query_gen.prompts import (
    SEED_AGENT_USER_PROMPT,
    EVOLVE_AGENT_PROMPT, EVOLVE_PROPOSE_USER_PROMPT, EVOLVE_MUTATE_USER_PROMPT, EVOLVE_REPAIR_USER_PROMPT,
    SOLVE_AGENT_PROMPT,
    JUDGE_AGENT_USER_PROMPT,
    AGENT_JUDGE_PROMPT, AGENT_JUDGE_USER_PROMPT,
    SELECT_AGENT_PROMPT, SELECT_AGENT_USER_PROMPT,
    GRADE_AGENT_USER_PROMPT, GRADE_AGENT_MUTATE_PROMPT, GRADE_AGENT_REGRESSION_PROMPT,
    GRADE_AUDIT_AGENT_USER_PROMPT, GRADE_AUDIT_RETRY_PROMPT,
)

load_dotenv()
set_tracing_disabled(True)


class QueryGenState(Enum):
    Seeding = "seed"
    Evolving = "evolve"
    Solving = "solve"
    Terminated = "terminate"


@dataclass
class QueryGenConfig(GenConfig):
    # Model configuration
    seed_model: str = "deepseek"
    evolve_model: str = "deepseek"
    solve_model: str = "deepseek"
    judge_model: str = "deepseek"
    select_model: str = "deepseek"
    grade_model: str = "deepseek"
    grade_audit_model: str = "deepseek"

    # Pipeline configuration
    max_retries: int = 3
    max_turns: int = 8 # Global turn budget per chain across rounds
    max_iterations_per_turn: int = 8
    max_agent_turns: int = 15

    # Solve
    pass_k: int = 8
    max_tool_response_len: int = 1024
    max_interaction_steps: int = 30

    # Judge
    judge_backend: Literal["llm", "agent"] = "agent"

    # Difficulty evolution
    max_evolve: int = 3
    max_repair: int = 2 # Abort evolving when two successive repair failed
    accept_threshold: float = 0.5

    # File management
    environment_config_path: str = "config/environment_config.json"
    sketch_folder: str = "envs/sketches"
    save_folder: str = "data/queries"

    def __post_init__(self):
        super().__post_init__()

        if self.judge_backend not in ("llm", "agent"):
            raise ValueError("judge_backend must be either 'llm' or 'agent'")

        self.environment_config_path = Path(self.environment_config_path)
        self.sketch_folder = Path(self.sketch_folder)
        self.save_folder = Path(self.save_folder)
        self.save_folder.mkdir(parents=True, exist_ok=True)


@dataclass
class QueryGenContext:
    config: QueryGenConfig
    id: str

    # Lifecycle
    status: str = "pending"  # pending -> generating -> completed; completed is stamped by terminate
    error: Optional[str] = None  # Set by gen when a chain aborts; completed stays false in the sample

    # Plan
    persona: str = ""
    scenario: str = ""
    todo_list: List[TodoItem] = field(default_factory=list)
    clock: str = ""

    # Envs
    envs: List[str] = field(default_factory=list)
    init_state: Dict[str, dict] = field(default_factory=dict)
    assistant_tools: List[dict] = field(default_factory=list)
    assistant_prompt: str = ""
    agent_judge_prompt: str = ""

    # Turns
    turns: List[Turn] = field(default_factory=list)
    current_turn: Optional[Turn] = None

    # Memory
    assistant_memory: List = field(default_factory=list)


def _balanced_consistency(pairs: List[Tuple[bool, bool]]) -> Optional[float]:
    """Judge/grade agreement averaged per judge-class, robust to class imbalance."""
    correct = [g == j for j, g in pairs if j]
    incorrect = [g == j for j, g in pairs if not j]
    parts = [sum(s) / len(s) for s in (correct, incorrect) if s]
    return sum(parts) / len(parts) if parts else None


def _parse_covered(value) -> List[str]:
    """Normalize <covered> (a comma-separated string or a JSON list) into todo ids."""
    if isinstance(value, list):
        ids = [str(v).strip() for v in value]
    else:
        ids = [v.strip() for v in str(value).split(",")]
    return [v for v in ids if v]


class QueryGen(Gen):
    def __init__(self, config: QueryGenConfig):
        self.tool_manager = ToolManager(str(config.environment_config_path))
        super().__init__(config)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.seed_model = self._load_model(self.config.seed_model, replay_reasoning=False)
        self.evolve_model = self._load_model(self.config.evolve_model, replay_reasoning=False)
        self.solve_model = self._load_model(self.config.solve_model)
        self.judge_model = self._load_model(self.config.judge_model)
        self.select_model = self._load_model(self.config.select_model, replay_reasoning=False)
        self.grade_model = self._load_model(self.config.grade_model, replay_reasoning=False)
        self.grade_audit_model = self._load_model(self.config.grade_audit_model, replay_reasoning=False)

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.seed_agent = Agent(
            name="SeedAgent",
            model=self.seed_model,
            model_settings=self.model_settings,
            instructions=get_seed_agent_instructions,
        )
        self.evolve_agent = Agent(
            name="EvolveAgent",
            model=self.evolve_model,
            model_settings=self.model_settings,
            instructions=EVOLVE_AGENT_PROMPT,
        )
        self.solve_agent = Agent(
            name="SolveAgent",
            model=self.solve_model,
            model_settings=self.model_settings,
            instructions=get_solve_agent_instructions,
        )
        self.judge_agent = Agent(
            name="JudgeAgent",
            model=self.judge_model,
            model_settings=self.model_settings,
            instructions=get_judge_agent_instructions,
        )
        self.select_agent = Agent(
            name="SelectAgent",
            model=self.select_model,
            model_settings=self.non_think_model_settings,
            instructions=SELECT_AGENT_PROMPT,
        )
        self.grade_agent = Agent(
            name="GradeAgent",
            model=self.grade_model,
            model_settings=self.model_settings,
            instructions=get_grade_agent_instructions,
        )
        self.grade_audit_agent = Agent(
            name="GradeAuditAgent",
            model=self.grade_audit_model,
            model_settings=self.model_settings,
            instructions=get_grade_audit_agent_instructions,
        )

    def _prepare_context(self, context: QueryGenContext) -> None:
        """Get assistant tools and system prompt."""
        tools = self.tool_manager.filter_tools(context.envs)
        context.assistant_tools = tools
        context.assistant_prompt = self.template.build_system(SOLVE_AGENT_PROMPT, tools)
        context.agent_judge_prompt = self.template.build_system(AGENT_JUDGE_PROMPT, tools)

    def _render_state_diff(self, init_state: Dict[str, dict], final_state: Dict[str, dict]) -> str:
        """Render the diff between the initial and final environment state."""
        blocks = []
        for env in sorted(final_state):
            changes = diff_dict(init_state.get(env, {}), final_state[env])
            if changes:
                blocks.append(f"## {env}\n" + "\n".join(changes))
        return "\n\n".join(blocks) if blocks else "No environment state changed."

    def _format_trajectory(self, trajectory: List[dict]) -> str:
        """Render a complete trajectory with truncation."""
        lines = []
        max_len = self.config.max_tool_response_len
        trajectory = trajectory[1:] if trajectory[0]["role"] == "user" else trajectory
        for i, step in enumerate(trajectory):
            role, content, tools = step["role"], step["content"], step.get("tools", [])
            content = truncate(content, max_len)
            tools = json.dumps([truncate(t, max_len) for t in tools], ensure_ascii=False) # tool calls or tool responses
            lines.append(f"- {i+1}. [{role}] {content}\n{tools}")

        return "\n".join(lines)

    def _format_trajectory_tools(self, trajectory: List[dict]) -> str:
        """Render the canonical tool-call/result turns as raw dicts — the exact input evaluate() receives."""
        max_len = self.config.max_tool_response_len
        return "\n".join(
            json.dumps({"role": msg["role"], "tools": [truncate(t, max_len) for t in msg["tools"]]}, ensure_ascii=False)
            for msg in canonical_trajectory(trajectory)
        )

    def _render_attempts(
        self, task: Task, max_correct: int = 2, max_failed: int = 2,
        indices: Optional[List[int]] = None, show_state_diff: bool = False,
        tool_view: bool = False,
    ) -> str:
        """Render attempts labelled by GLOBAL index, so grade summaries and outcome tables match."""
        blocks = []
        correct = failed = 0
        indices = indices or list(range(len(task.attempts)))
        for index in indices:
            attempt = task.attempts[index]
            representative = show_state_diff and attempt is task.best_attempt
            if attempt.judge.decision:
                # The representative attempt is always detailed, so its state evidence is never hidden
                show_detail = correct < max_correct or representative
                correct += 1
            else:
                show_detail = failed < max_failed
                failed += 1
            verdict = "Correct" if attempt.judge.decision else "Failed"
            evidence = attempt.judge.evidence
            if evidence and not isinstance(evidence, str):
                evidence = json.dumps(evidence, ensure_ascii=False)
            evidence_line = f"Judge Evidence: {evidence}\n" if evidence else ""
            formatter = self._format_trajectory_tools if tool_view else self._format_trajectory
            body = formatter(attempt.trajectory) if show_detail else "The attempt detail is hidden."
            if show_detail and show_state_diff:
                body += f"\n### State Diff of Attempt {index} (Comparing to Initial State)\n{attempt.state_diff}"
            blocks.append(
                f"## Attempt {index} (Judge: {verdict}{', representative' if representative else ''})\n"
                f"{evidence_line}"
                f"{body}"
            )
        return "\n\n".join(blocks) if blocks else "No trajectories."

    def _render_history(self, context: QueryGenContext) -> str:
        """Render conversation history."""
        blocks = [
            f"## Turn {i+1}\n- [user] {turn.best_task.query}\n"
            f"{self._format_trajectory(turn.best_task.best_attempt.trajectory)}"
            for i, turn in enumerate(context.turns)
        ]
        return "\n\n".join(blocks) if blocks else "No previous conversation."

    def _render_remaining_todos(self, context: QueryGenContext) -> str:
        """Render the pending todo items as `[n] id: description`, numbered from the next one."""
        pending = pending_todos(context.todo_list)
        if not pending:
            return "No remaining todo items."
        return "\n".join(
            f"[{i+1}] {item.id}: {item.goal}" for i, item in enumerate(pending)
        )

    @retry("seed_agent")
    async def _seed_one(self, context: QueryGenContext, env: str) -> None:
        """Generate and validate the initial database state for ONE environment."""
        # Prepare session and prompt
        agent = self.seed_agent
        session = self.context_manager.get_session(id=context.id, sub_id=agent.name)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            seeded = context.init_state
            prompt = SEED_AGENT_USER_PROMPT.format(
                current_configs=json.dumps(seeded, ensure_ascii=False, indent=2) if seeded else "None",
                env_name=env,
                schema=self.tool_manager.get_config_schema(env, mode="Python"),
            )

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=agent.name, agent=agent, output=output)

        # Validate the agent output against the environment's Pydantic schema
        assert "schema" in output_json, "Your final output must include the XML tag <schema></schema>."
        env_state = output_json["schema"]
        result = self.tool_manager.validate_config(env, env_state)
        assert result.startswith("Successfully"), result
        context.init_state[env] = env_state

    async def seed(self, context: QueryGenContext) -> QueryGenState:
        """Seed the initial database state for each provisioned environment."""
        # Seed the environment state for each env
        for env in context.envs:
            if env not in context.init_state:
                await self._seed_one(context, env)

        # Check whether all state for environments exist
        for env in context.envs:
            if env not in context.init_state:
                self.logger.logger.warning("❌ Fail to seed states for all environments. Abort.")
                return QueryGenState.Terminated

        # Render assistant system prompt for convenience
        self._prepare_context(context)
        return QueryGenState.Evolving

    @retry("evolve_agent")
    async def evolve(self, context: QueryGenContext) -> QueryGenState:
        """Propose a fresh query, mutate the current query harder, or repair it toward solvability."""
        # Start a new turn
        if context.current_turn is None:
            last_state = context.turns[-1].final_state if context.turns else {}
            context.current_turn = Turn(
                init_state=deepcopy({**context.init_state, **last_state}),
            )

        turn = context.current_turn
        task = turn.current_task

        # Evolve the current task
        if task is None:
            mode, evolve_step = "propose", 0
        elif task.solvable == 0:
            mode, evolve_step = "repair", task.evolve_step + 1
        else:
            mode, evolve_step = "mutate", task.evolve_step + 1

        # Prepare prompt and session
        agent = self.evolve_agent
        turn_idx = len(context.turns)
        sub_id = f"{agent.name}:{turn_idx}"
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            if mode == "propose":
                prompt = EVOLVE_PROPOSE_USER_PROMPT.format(
                    scenario=context.scenario,
                    remaining_todos=self._render_remaining_todos(context),
                    clock=context.clock or "unspecified",
                    tools=render_tools(context.assistant_tools, mode="md"),
                    init_state=json.dumps(turn.init_state, ensure_ascii=False, indent=2),
                    history=self._render_history(context),
                )
            elif mode == "repair":
                prompt = EVOLVE_REPAIR_USER_PROMPT.format(
                    query=task.query,
                    n_total=len(task.attempts),
                    failed_attempts=self._render_attempts(task, max_failed=3),
                )
            else:
                prompt = EVOLVE_MUTATE_USER_PROMPT.format(
                    query=task.query,
                    n_correct=len(task.successful_attempts),
                    n_total=len(task.attempts),
                    attempts=self._render_attempts(task),
                )

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        # Validate the agent output
        assert "query" in output_json, "Your final output must include the XML tag <query></query>."
        assert "rubric" in output_json, "Your final output must include the XML tag <rubric></rubric>."
        assert "covered" in output_json, "Your final output must include the XML tag <covered></covered>."
        rubric = output_json["rubric"]
        covered = _parse_covered(output_json["covered"])
        pending_ids = {item.id for item in pending_todos(context.todo_list)}
        assert covered and len(covered) == len(set(covered)) and set(covered) <= pending_ids, (
            "<covered> must be a non-empty list of pending todo ids without repeats, "
            f"e.g. order_sample, bench_test_sample; got {covered}."
        )

        # Record
        turn.tasks.append(Task(
            query=output_json["query"],
            rubric_draft=rubric if isinstance(rubric, str) else json.dumps(rubric, ensure_ascii=False),
            evolve_step=evolve_step,
            mode=mode,
            covered=covered,
        ))
        return QueryGenState.Solving

    async def solve(self, context: QueryGenContext) -> QueryGenState:
        """Solve the current task k times, judge each attempt, and select a gold attempt if solvable."""
        turn = context.current_turn
        task = turn.current_task
        turn_idx = len(context.turns)

        # Solve the task
        results = await asyncio.gather(
            *(self._solve_one(context, k, sub_id=f"{self.solve_agent.name}:{turn_idx}:{task.evolve_step}:{k}")
            for k in range(self.config.pass_k))
        )
        task.attempts = [
            Attempt(
                trajectory=trajectory,
                final_state=final_state,
                state_diff=self._render_state_diff(turn.init_state, final_state),
                termination_reason=termination_reason,
            )
            for trajectory, final_state, termination_reason in results
        ]

        # Use LLM-as-Judge
        judge_results = []
        if self.config.judge_backend == "llm":
            judge_results = await asyncio.gather(
                *(self._judge_one(context, k, sub_id=f"{self.judge_agent.name}:{turn_idx}:{task.evolve_step}:{k}")
                for k in range(len(task.attempts))),
                return_exceptions=True,
            )

        # Use Agent-as-Judge
        elif self.config.judge_backend == "agent":
            judge_results = await asyncio.gather(
                *(self._agent_judge_one(context, k, sub_id=f"{self.judge_agent.name}:{turn_idx}:{task.evolve_step}:{k}")
                for k in range(len(task.attempts))),
                return_exceptions=True,
            )

        # Mark the failed judge
        judge_errors = [(k, r) for k, r in enumerate(judge_results) if isinstance(r, Exception)]
        for k, _ in judge_errors:
            task.attempts[k].judge.termination_reason = "error"
        if judge_errors:
            self.logger.logger.warning(
                "⚠️ %d/%d judge calls failed after retries (first error: %s)", len(judge_errors), len(task.attempts), judge_errors[0][1],
            )

        task.judge_acc = sum(a.judge.decision for a in task.attempts) / len(task.attempts) if task.attempts else 0.0
        self.logger.logger.info(
            "🎯 [%s] Accuracy: %.2f (%d/%d) | Evolve Step %d",
            self.config.judge_backend, task.judge_acc, len(task.successful_attempts), len(task.attempts), task.evolve_step,
        )

        if task.solvable:
            # Select the best attempt
            sub_id = f"{self.select_agent.name}:{turn_idx}:{task.evolve_step}"
            try:
                await self._select(context, sub_id=sub_id)
            except Exception as e:
                self.logger.logger.warning("⚠️ Select fell back to the first correct attempt: %s", e)
            if task.best_attempt is None:
                task.best_attempt = next(a for a in task.attempts if a.judge.decision)
            if turn.best_task is None or task.judge_acc < turn.best_task.judge_acc:
                turn.best_task = task

            # Design the graded reward function
            sub_id = f"{self.grade_agent.name}:{turn_idx}:{task.evolve_step}"
            try:
                await self._grade(context, sub_id=sub_id)
            except Exception as e:
                self.logger.logger.warning("⚠️ Grade function generation failed: %s", e)

        # Evolve
        accepted = 0.0 < task.judge_acc <= self.config.accept_threshold
        repair_failures = 0
        for t in reversed(turn.tasks):
            if (t.mode == "repair" or t.mode == "propose") and not t.solvable:
                repair_failures += 1
            else:
                break
        aborted = turn.best_task is None and repair_failures >= self.config.max_repair
        if aborted:
            self.logger.logger.info("❌ Abort evolving since %d successive repairs fail.", repair_failures)
        if not (task.evolve_step >= self.config.max_evolve or accepted or aborted):
            return QueryGenState.Evolving

        # TODO: Think about whether this is necessary
        # Discard the unsolvable turn and skip the todo item it got stuck on
        if turn.best_task is None:
            evidence = next(
                (a.judge.evidence for a in reversed(task.attempts) if a.judge.evidence), ""
            )
            skipped = skip_pending(
                context.todo_list,
                f"repair_exhausted: {truncate(str(evidence), self.config.max_tool_response_len)}",
                ids=task.covered,
            )
            self.logger.logger.info(
                "⏭️ Stop evolving without a solvable task; skipping todo item: %s",
                skipped.goal if skipped else "none",
            )
            context.current_turn = None
            self.context_manager.close_session(context.id)
            return self._route(context)

        # Commit the finished turn
        self.logger.logger.info("🏁 Finish evolving with best judge acc %.2f. and grade score %.2f", turn.best_task.judge_acc, turn.best_task.grade_acc)
        turn.final_state = turn.best_task.best_attempt.final_state
        context.turns.append(turn)
        mark_covered_done(context.todo_list, turn.best_task.covered)

        # Record the gold attempt's trajectory as assistant memory for the next turn
        gold_task = turn.best_task
        k_gold = next(k for k, a in enumerate(gold_task.attempts) if a is gold_task.best_attempt)
        gold_sub_id = f"{self.solve_agent.name}:{turn_idx}:{gold_task.evolve_step}:{k_gold}"
        gold_session = self.context_manager.get_session(id=context.id, sub_id=gold_sub_id)
        context.assistant_memory = await gold_session.get_items()

        # Route
        context.current_turn = None
        self.context_manager.close_session(context.id)
        return self._route(context)

    async def _solve_one(self, context: QueryGenContext, k: int, *, sub_id: str) -> Tuple[List[dict], Dict[str, dict], str]:
        """Solve the task with tool agentic loop."""
        # Prepare
        agent = self.solve_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        init_state = context.current_turn.init_state
        query = context.current_turn.current_task.query
        prompt = query
        trajectory = [{"role": "user", "content": query}]

        client_ids = {}
        final_state = deepcopy(init_state)
        solve_step = 0
        termination_reason = "error"

        # Carry the assistant memory
        if context.assistant_memory:
            await session.add_items(context.assistant_memory)

        self.logger.reset_run(context.id, sub_id, agent)

        def call_tool(tc) -> str:
            env = self.tool_manager.resolve_server(tc.name)
            if env not in client_ids:
                client_ids[env] = f"{env}-{context.id}-{k}"
                self.tool_manager.get_or_create_client(client_ids[env], init_state[env])
            return self.tool_manager.call_tool(client_ids[env], tc.name, tc.arguments)

        # Start the tool agentic loop
        try:
            while solve_step < self.config.max_interaction_steps:
                output = await self._run_agent(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                )
                output_json = await self.log(
                    id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
                )
                reasoning_content = output_json["reasoning_content"]
                prompt, reason = self._handle_agent_output(trajectory, output.final_output, reasoning_content, call_tool)
                solve_step += 1
                if prompt is None:
                    termination_reason = reason
                    break
            else:
                await self._finalize(
                    trajectory, agent, prompt, session=session, context=context,
                    sub_id=sub_id, max_turns=self.config.max_agent_turns, aggregate=True,
                )
                termination_reason = "max_step"
        except Exception as e:
            self.logger.logger.warning("❌ Solve attempt %d failed: %s", k, e, exc_info=True)
        finally:
            for env, client_id in client_ids.items():
                final_state[env] = self.tool_manager.close_client(client_id)
            self.logger.flush_run(context.id, sub_id)

        return trajectory, final_state, termination_reason

    @retry("judge_agent")
    async def _agent_judge_one(self, context: QueryGenContext, k: int, *, sub_id: str) -> None:
        """Judge the k-th attempt of the current task using Agent-as-Judge."""
        # Prepare
        # TODO: Need to carry the previous turns' memory or summary
        agent = self.judge_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        task = context.current_turn.current_task
        attempt = task.attempts[k]
        init_state = deepcopy(attempt.final_state)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            prompt = AGENT_JUDGE_USER_PROMPT.format(
                query=task.query,
                trajectory=self._format_trajectory(attempt.trajectory),
            )

        trajectory = [{"role": "user", "content": prompt}]
        client_ids = {}
        final_state = deepcopy(init_state)
        judge_step = 0
        decision = None
        evidence = ""
        termination_reason = "error"
        self.logger.reset_run(context.id, sub_id, agent)

        def call_tool(tc) -> str:
            env = self.tool_manager.resolve_server(tc.name)
            if env not in client_ids:
                client_ids[env] = f"{env}-{context.id}-agent-judge-{k}"
                self.tool_manager.get_or_create_client(client_ids[env], init_state[env])
            return self.tool_manager.call_tool(client_ids[env], tc.name, tc.arguments)

        # Start the tool agentic loop
        try:
            while judge_step < self.config.max_interaction_steps:
                output = await self._run_agent(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                )
                output_json = await self.log(
                    id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
                )
                reasoning_content = output_json["reasoning_content"]
                prompt, reason = self._handle_agent_output(trajectory, output.final_output, reasoning_content, call_tool)
                judge_step += 1
                if prompt is None:
                    if ("decision" not in output_json) or ("evidence" not in output_json):
                        termination_reason = "missing_verdict"
                        prompt = "Your final output must include the XML tag <decision></decision> and <evidence></evidence>."
                        continue
                    termination_reason = reason
                    decision = to_bool(output_json["decision"])
                    evidence = output_json["evidence"]
                    break
            else:
                output_json = await self._finalize(
                    trajectory, agent, prompt, session=session, context=context,
                    sub_id=sub_id, max_turns=self.config.max_agent_turns, aggregate=True,
                )
                if ("decision" in output_json) and ("evidence" in output_json):
                    termination_reason = "max_step"
                    decision = to_bool(output_json["decision"])
                    evidence = output_json["evidence"]
                else:
                    termination_reason = "missing_verdict"
        except Exception as e:
            self.logger.logger.warning("❌ Judge attempt %d failed: %s", k, e, exc_info=True)
        finally:
            for env, client_id in client_ids.items():
                final_state[env] = self.tool_manager.close_client(client_id)
            self.logger.flush_run(context.id, sub_id)

            attempt.judge.mode = "agent"
            attempt.judge.trajectory = trajectory
            attempt.judge.state_diff = self._render_state_diff(init_state, final_state)
            attempt.judge.decision = decision if decision is not None else False
            attempt.judge.evidence = evidence
            attempt.judge.termination_reason = termination_reason

    @retry("judge_agent")
    async def _judge_one(self, context: QueryGenContext, k: int, *, sub_id: str) -> None:
        """Judge the k-th attempt of the current task using LLM-as-Judge."""
        # Prepare session and prompt
        task = context.current_turn.current_task
        attempt = task.attempts[k]
        agent = self.judge_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            prompt = JUDGE_AGENT_USER_PROMPT.format(
                scenario=context.scenario,
                clock=context.clock or "unspecified",
                history=self._render_history(context),
                query=task.query,
                trajectory=self._format_trajectory(attempt.trajectory),
                state_diff=attempt.state_diff,
            )

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        # Validate the agent output
        assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
        assert "evidence" in output_json, "Your final output must include the XML tag <evidence></evidence>."
        evidence = output_json["evidence"]
        attempt.judge.mode = "llm"
        attempt.judge.decision = to_bool(output_json["decision"])
        attempt.judge.evidence = evidence if isinstance(evidence, str) else json.dumps(evidence, ensure_ascii=False)

    @retry("select_agent")
    async def _select(self, context: QueryGenContext, *, sub_id: str) -> None:
        """Pick the gold attempt among the successful ones for the current task."""
        task = context.current_turn.current_task
        correct_idx = [k for k, a in enumerate(task.attempts) if a.judge.decision]

        # Skip the failed task
        if len(correct_idx) <= 1:
            task.best_attempt = task.attempts[correct_idx[0]] if correct_idx else None
            return

        # Select the best among the successful attempts
        agent = self.select_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            candidates = "\n\n".join(
                f"## Attempt {i}\n{self._format_trajectory(task.attempts[k].trajectory)}"
                for i, k in enumerate(correct_idx)
            )
            prompt = SELECT_AGENT_USER_PROMPT.format(
                history=self._render_history(context),
                query=task.query,
                candidates=candidates,
            )

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        # Validate the agent output
        assert "selection" in output_json, "Your final output must include the XML tag <selection></selection>."
        selected_idx = int(output_json["selection"])
        assert 0 <= selected_idx < len(correct_idx), f"<selection> must be an integer in [0, {len(correct_idx) - 1}]."
        task.best_attempt = task.attempts[correct_idx[selected_idx]]

    @retry("grade_agent")
    async def _grade(self, context: QueryGenContext, *, sub_id: str) -> None:
        """Design a grade function based on calibration and heldout attempts."""
        task = context.current_turn.current_task
        best_attempt = task.best_attempt

        # Set calibration and heldout set
        best_idx = next((k for k, a in enumerate(task.attempts) if a is best_attempt), None)
        failed = [k for k, a in enumerate(task.attempts) if not a.judge.decision and k != best_idx]
        passed = [k for k, a in enumerate(task.attempts) if a.judge.decision and k != best_idx]
        heldout_indices = sorted([*failed[:2], *passed[:2]])
        calibration_indices = [k for k in range(len(task.attempts)) if k not in heldout_indices]
        task.grade_calibration_indices = calibration_indices
        task.grade_heldout_indices = heldout_indices

        # Prepare session and prompt
        agent = self.grade_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            # R10: run unquoted_subgoals before grader to flag invented quotes
            unquoted = unquoted_subgoals(task.rubric_draft, task.query)
            unquoted_section = ""
            if unquoted:
                unquoted_section = (
                    "\n# Draft Entries With No Source In The Query (do NOT include these as subgoals)\n"
                    + "\n".join(f"- {s}" for s in unquoted) + "\n"
                )
            prompt = GRADE_AGENT_USER_PROMPT.format(
                attempts=self._render_attempts(task, indices=calibration_indices, show_state_diff=True, tool_view=True),
            ) + unquoted_section

        # Run the agent
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output)

        # Compile the grade function
        match = re.search(r"(?s)<grade>(.*)</grade>", output.final_output)
        code = match.group(1) if match else output_json.get("grade") or output.final_output
        if isinstance(code, list):
            code = code[-1]
        code = strip_code_fences(code.strip())
        grade_fcn = compile_grade_fcn(code)

        # Score and audit; an unusable function raises the mutate prompt into the retry mailbox
        await self._grade_audit(context, code=code, grade_fcn=grade_fcn, sub_id=sub_id)

    async def _grade_audit(self, context: QueryGenContext, *, code: str, grade_fcn, sub_id: str) -> None:
        """Score every attempt with the compiled function, then let the audit agent judge it."""
        task = context.current_turn.current_task
        heldout = set(task.grade_heldout_indices or [])
        calibration = [i for i in range(len(task.attempts)) if i not in heldout]

        # Score every attempt; the summary keeps global attempt indices to match the outcome table
        grade_reports = [grade_fcn.evaluate(a.trajectory, a.final_state) for a in task.attempts]
        judge_decisions = [bool(a.judge.decision) for a in task.attempts]
        pairs = list(zip(judge_decisions, (bool(r.success) for r in grade_reports)))
        total_reward = sum(r.reward for r in grade_reports)

        # R2: detect crashes — if every report has an error, short-circuit without audit
        crash_errors = [grade_reports[i].error for i in range(len(grade_reports)) if grade_reports[i].error]
        if len(crash_errors) == len(grade_reports):
            crash_msg = "\n".join(f"Attempt {i}: {grade_reports[i].error}" for i in range(len(grade_reports)))
            self.logger.logger.warning("⚠️ Grade function crashed on ALL attempts; skipping audit.")
            assert False, (
                f"Your grade function crashed on every attempt. Here are the errors:\n{crash_msg}\n\n"
                "Fix the crash. You may restructure the code if needed to resolve the error. "
                "Return complete replacement code in the <grade> tag."
            )

        # R3: summary over ALL attempts (not just calibration), with crash errors surfaced
        summary = "\n".join(
            f"Attempt {i} | Judge Decision {judge_decisions[i]} | "
            f"Grade Success {grade_reports[i].success} | Grade Reward {grade_reports[i].reward:.3f} | "
            f"Failed Constraints {grade_reports[i].failed_constraint_ids} | "
            f"Failed Subgoals {grade_reports[i].failed_subgoal_ids}"
            + (f" | Error: {grade_reports[i].error}" if grade_reports[i].error else "")
            for i in range(len(task.attempts))
        )

        # Calculate consistency and reward seperation
        consistency = _balanced_consistency(pairs) or 0.0
        calibration_consistency = _balanced_consistency([pairs[i] for i in calibration])
        heldout_consistency = _balanced_consistency([pairs[i] for i in sorted(heldout)])
        cal_correct_rewards = [grade_reports[i].reward for i in calibration if judge_decisions[i]]
        cal_incorrect_rewards = [grade_reports[i].reward for i in calibration if not judge_decisions[i]]
        separation = (
            sum(cal_correct_rewards) / len(cal_correct_rewards) - sum(cal_incorrect_rewards) / len(cal_incorrect_rewards)
            if cal_correct_rewards and cal_incorrect_rewards else float("nan")
        )

        cal_str = "N/A" if calibration_consistency is None else f"{calibration_consistency:.2f}"
        held_str = "N/A" if heldout_consistency is None else f"{heldout_consistency:.2f}"
        sep_str = "N/A" if math.isnan(separation) else f"{separation:.2f}"
        metrics = (
            f"- Balanced consistency between grade successes and judge decisions: {consistency:.2f} overall"
            f" | calibration {cal_str} | held-out {held_str}.\n"
            f"- Reward separation (mean reward of judge-correct minus judge-incorrect calibration attempts): {sep_str}."
        )

        # Computed observations: cross-attempt vectors, uncited query spans, init-state negative control
        vectors = subgoal_vectors([r.to_dict() for r in grade_reports], [s["id"] for s in grade_fcn.subgoals])

        # Noop as attempt 0: run grade function on empty trajectory + init_state
        noop_report = grade_fcn.evaluate(
            [{"role": "user", "content": task.query}], context.current_turn.init_state,
        )
        noop = noop_suspicion(noop_report)

        # Build extended vectors/decisions with noop prepended as attempt "noop"
        noop_vectors = subgoal_vectors([noop_report.to_dict()], [s["id"] for s in grade_fcn.subgoals])
        vectors_with_noop = {
            sid: [noop_vectors[sid][0]] + vec for sid, vec in vectors.items()
        }
        judge_with_noop = [False] + list(judge_decisions)
        rewards_with_noop = [noop_report.reward] + [r.reward for r in grade_reports]

        suspicions = (
            inspect_outcomes(vectors, judge_decisions)
            + unquoted_subgoals(task.rubric_draft, task.query)
        )
        if noop:
            suspicions.append(noop)

        # Mechanical ratchet: an unflagged check whose outcome vector moved is a regression —
        # reject it deterministically without spending an audit round
        prev_flagged = set(task.grade_prev_flagged)
        regressed = sorted(
            sid for sid, vec in task.grade_prev_vectors.items()
            if sid not in prev_flagged and vectors.get(sid) != vec
        )
        if regressed:
            details = "\n".join(
                f"- {sid}: per-attempt results changed from {task.grade_prev_vectors[sid]}"
                f" to {vectors.get(sid, 'the check no longer exists')}"
                for sid in regressed
            )
            assert False, GRADE_AGENT_REGRESSION_PROMPT.format(details=details)

        # Run the grade audit agent with retry; the session persists across rewrite rounds
        # so the auditor verifies its earlier defects were fixed instead of re-judging blind
        audit_sub_id = f"{sub_id}:audit"
        audit_session = self.context_manager.get_session(id=context.id, sub_id=audit_sub_id)
        # R1: render computed signals for audit
        signals_str = render_for_rewrite(suspicions) or "No computed signals."
        # Outcome table with noop as first column
        audit_input = GRADE_AUDIT_AGENT_USER_PROMPT.format(
            code=code,
            metrics=metrics,
            outcomes=render_outcome_table(
                vectors_with_noop, judge_with_noop, rewards=rewards_with_noop,
                heldout={i + 1 for i in heldout}, noop_index=0,
            ),
            signals=signals_str,
        )

        defects = None
        for _ in range(self.config.max_retries + 1):
            review = await self._run_agent(
                self.grade_audit_agent, input=audit_input, session=audit_session,
                context=context, max_turns=self.config.max_agent_turns,
            )
            review_json = await self.log(id=context.id, sub_id=audit_sub_id, agent=self.grade_audit_agent, output=review)
            defects = parse_audit_review(review_json)
            if defects is not None:
                break
            self.logger.logger.warning("⚠️ Grade audit output unparsable; asking the auditor to reformat.")
            audit_input = GRADE_AUDIT_RETRY_PROMPT

        # An unreadable audit must not fail open: the computed observations gate directly
        if defects is None:
            usable = not suspicions
            findings = (
                f"\nThe audit was unreadable, so these computed observations gate directly:\n"
                f"{render_for_rewrite(suspicions)}\n"
                if suspicions else ""
            )
        else:
            # Evidence filter: drop defects that lack empirical support from the outcome table
            if defects:
                kept = drop_ungrounded_defects(defects, vectors, judge_decisions)
                if len(kept) < len(defects):
                    self.logger.logger.info(
                        "🔬 Dropped %d ungrounded defect(s) of %d reported",
                        len(defects) - len(kept), len(defects),
                    )
                defects = kept
            usable = not defects
            findings = (
                f"\nAn independent auditor read the code and the outcomes; the defects it reports:\n"
                f"{render_defects(defects)}\n"
                if defects else ""
            )
        verdict = "unreadable" if defects is None else ("accept" if not defects else "revise")

        # Baseline for the next round's ratchet: this round's vectors, and the ids the findings
        # put in play — only those may change behavior in a revision
        flagged: set = set()
        for d in (defects or []):
            flagged.update(p.strip() for p in d["id"].split(","))
        if defects is None:
            for s in suspicions:
                flagged.update(p.strip() for p in s.subgoal_id.split(","))
        task.grade_prev_vectors = vectors
        task.grade_prev_flagged = sorted(flagged)

        # Record the accepted function, or the closest-to-clean rejected one when no round ever
        # passes: fewest findings first, consistency as the tie-breaker
        defect_count = len(defects) if defects is not None else len(suspicions)
        if (
            usable or not task.grade_fcn or task.grade_defect_count is None
            or defect_count < task.grade_defect_count
            or (defect_count == task.grade_defect_count and consistency > (task.consistency or 0.0))
        ):
            task.grade_fcn = code
            task.grade_acc = total_reward / len(task.attempts)
            for attempt, grade_report in zip(task.attempts, grade_reports):
                attempt.grade_score = grade_report.reward
                attempt.grade_success = grade_report.success
                attempt.grade_report = grade_report.to_dict()
            task.grade_calibration_consistency = calibration_consistency
            task.grade_heldout_consistency = heldout_consistency
            task.consistency = consistency
            task.separation = separation
            task.grade_suspicions = [str(s) for s in suspicions] + [
                f"auditor: {d['id']} | {d['defect']} | {d['why']}" for d in (defects or [])
            ]
            task.grade_trustworthy = usable and defects is not None
            task.grade_defect_count = defect_count

        self.logger.logger.info(
            "🧮 Grade Score = %.2f | Consistency = %.2f | Calibration = %s | Held-out = %s | Separation = %s | Audit Verdict = %s",
            task.grade_acc, task.consistency, cal_str, held_str, sep_str, verdict,
        )
        if suspicions:
            self.logger.logger.info("🔎 Computed observations on %d count(s): %s", len(suspicions), "; ".join(s.subgoal_id for s in suspicions))

        # R13: stuck abort — same defect set 3 consecutive rounds
        defect_history = getattr(task, "_audit_defect_sets", [])
        if defects is not None:
            current_set = frozenset((d.get("id"), d.get("defect")) for d in defects) if defects else frozenset()
            defect_history.append(current_set)
            task._audit_defect_sets = defect_history
            if defects and len(defect_history) >= 3 and defect_history[-1] == defect_history[-2] == defect_history[-3]:
                self.logger.logger.info("⏹️ Stuck defect detected (3 identical rounds); aborting grade retries.")
                usable = True
                defects = []

        # R4: build noop warning for grader
        noop_warning = ""
        if noop:
            noop_subgoals = [
                s["id"] for s in grade_fcn.evaluate(
                    [{"role": "user", "content": task.query}], context.current_turn.init_state,
                ).to_dict().get("subgoals", []) if s.get("passed")
            ]
            noop_warning = (
                f"\nWARNING: Your function scores reward on the untouched initial state with zero tool calls. "
                f"Subgoals that pass without agent action: {noop_subgoals}. "
                f"These measure the seed environment, not the agent — fix them.\n"
            )

        # R3: build outcome table for grader mutate prompt (with noop as attempt 0)
        outcomes = render_outcome_table(
            vectors_with_noop, judge_with_noop, rewards=rewards_with_noop,
            heldout={i + 1 for i in heldout}, noop_index=0,
        )

        # Rewrites re-enter this same gate, so clearing a defect cannot come at consistency's expense
        assert usable, GRADE_AGENT_MUTATE_PROMPT.format(
            summary=summary, findings=findings, outcomes=outcomes, noop_warning=noop_warning,
        )

    def _route(self, context: QueryGenContext) -> QueryGenState:
        """Route after finishing the current turn based on the pending todo items."""
        if len(context.turns) >= self.config.max_turns:
            return QueryGenState.Terminated
        if pending_todos(context.todo_list):
            self.logger.logger.info("➡️ Turn %d done; starting the next turn.", len(context.turns))
            return QueryGenState.Evolving
        return QueryGenState.Terminated

    async def terminate(self, context: QueryGenContext, completed: bool = False, error: Optional[str] = None) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        # Dump the log first so the sample below shares its filename
        name = await self.dump_log(context.id, f"evo_{self.config.evolve_model}", f"sol_{self.config.solve_model}")

        # Save the sample
        metrics = {
            "turns": len(context.turns),
            "todos_done": sum(t.status == "done" for t in context.todo_list),
            "todos_skipped": sum(t.status == "skipped" for t in context.todo_list),
            "dependency_density": dependency_density(
                context.turns,
                exclude_tokens=schema_field_names(self.tool_manager.get_config_schema(context.envs, mode="Python")),
            ),
        }
        sample = {
            "id": context.id,
            "status": "completed",
            "completed": completed,
            "error": error,
            "envs": context.envs,
            "persona": context.persona,
            "scenario": context.scenario,
            "clock": context.clock,
            "todo_list": [asdict(t) for t in context.todo_list],
            "metrics": metrics,
            "init_state": context.init_state,
            "turns": [asdict(turn) for turn in context.turns],
        }
        save_path = self.config.save_folder / name
        save_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        self.logger.logger.info("✅ Query sample saved to %s", save_path)
        self.logger.logger.info(
            "📊 Turns %d | Todos done %d, skipped %d | Dependency density %.2f",
            metrics["turns"], metrics["todos_done"],
            metrics["todos_skipped"], metrics["dependency_density"],
        )
        context.status = "completed"

        # Close session
        self.context_manager.close_session(context.id)

    async def gen(self, ckpt_path: Optional[str | Path] = None, context: Optional[QueryGenContext] = None, *, finalize: bool = False, **overrides) -> QueryGenContext:
        self._replace_config(**overrides)
        context = context or QueryGenContext(config=self.config, id=uuid4().hex)
        context.status, context.error = "generating", None

        # Run standalone: restore a checkpoint or take an already-planned context, then finalize
        try:
            if ckpt_path:
                ckpt = json.loads(Path(ckpt_path).read_text(encoding="utf-8"))
                context.envs = ckpt["envs"]
                context.persona = ckpt.get("persona", "")
                context.scenario = ckpt.get("scenario", "")
                context.clock = ckpt.get("clock", "")
                context.todo_list = [load_todo_item(t) for t in ckpt.get("todo_list", [])]
                context.init_state = ckpt["init_state"]
                for item in context.todo_list:
                    item.status, item.skip_reason = "pending", ""
                self.logger.logger.info("📌 Resumed from checkpoint %s | envs: %s", ckpt_path, ", ".join(context.envs))
            if not finalize:
                if not context.todo_list:
                    raise ValueError("QueryGen.gen() requires a checkpoint or an already-planned context.")
                state = QueryGenState.Seeding
                for iteration in range(self.config.max_turns * self.config.max_iterations_per_turn):
                    self.logger.logger.info("🔄 Iter: %d | State: %s", iteration, state.value)

                    if state == QueryGenState.Seeding:
                        state = await self.seed(context)
                    elif state == QueryGenState.Evolving:
                        state = await self.evolve(context)
                    elif state == QueryGenState.Solving:
                        state = await self.solve(context)
                    elif state == QueryGenState.Terminated:
                        break
        except Exception:
            context.error = traceback.format_exc()
            self.logger.logger.exception("❌ Pipeline aborted, saving artifacts and logs.")

        # Finalize only a finished chain; early stops stay "generating" so ScenGen can re-plan them
        if context.error is not None or finalize or len(context.turns) >= self.config.max_turns:
            await self.terminate(context, completed=context.error is None, error=context.error)
        return context
