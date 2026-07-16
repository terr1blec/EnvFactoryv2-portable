import asyncio
import json
import traceback
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple
from uuid import uuid4

import random

from dotenv import load_dotenv

from agents import Agent, Runner, set_tracing_disabled

from src.gen import Gen, GenConfig
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.tools.tool_grade import compile_grade_fcn
from src.utils.decorator import retry
from src.utils.diff import diff_dict
from src.utils.parser import to_bool
from src.utils.sample import sample_environments
from src.utils.sketch import load_sketch
from src.utils.agent_tools import (
    search, batch_search, extract, get_sub_domains, read_sketch,
)
from src.gen.query_gen.instructions import (
    get_judge_agent_instructions,
    get_seed_agent_instructions,
    get_solve_agent_instructions,
)
from src.gen.query_gen.query import Turn, Task, Attempt
from src.gen.query_gen.judge_utils import (
    DEFAULT_MAX_ASSISTANT_TEXT_LEN,
    DEFAULT_MAX_SUMMARY_ENTRIES,
    DEFAULT_MAX_TOOL_ARGUMENTS_LEN,
    format_candidate_trajectory,
    format_full_candidate_trajectory,
)
from src.gen.query_gen.prompts import (
    TOOL_PARSE_ERROR,
    PLAN_AGENT_PROMPT, PLAN_AGENT_USER_PROMPT,
    SEED_AGENT_USER_PROMPT,
    EVOLVE_AGENT_PROMPT, EVOLVE_PROPOSE_USER_PROMPT, EVOLVE_MUTATE_USER_PROMPT, EVOLVE_REPAIR_USER_PROMPT,
    SOLVE_AGENT_PROMPT, SOLVE_FINALIZING_PROMPT,
    JUDGE_AGENT_USER_PROMPT,
    AGENT_JUDGE_TEACHER_PROMPT, AGENT_JUDGE_TEACHER_USER_PROMPT,
    AGENT_JUDGE_TEACHER_FINALIZE_PROMPT,
    SELECT_AGENT_PROMPT, SELECT_AGENT_USER_PROMPT,
    GRADE_AGENT_PROMPT, GRADE_AGENT_USER_PROMPT, GRADE_AGENT_MUTATE_PROMPT
)

load_dotenv()
set_tracing_disabled(True)


class QueryGenState(Enum):
    Planning = "plan"
    Evolving = "evolve"
    Solving = "solve"
    Terminated = "terminate"


@dataclass
class QueryGenConfig(GenConfig):
    # Model configuration
    plan_model: str = "deepseek"
    seed_model: str = "deepseek"
    evolve_model: str = "deepseek"
    solve_model: str = "deepseek"
    judge_model: str = "deepseek"
    select_model: str = "deepseek"
    grade_model: str = "deepseek"
    user_model: str = "deepseek"

    # Pipeline configuration
    max_retries: int = 3
    max_iterations: int = 20
    max_agent_turns: int = 15
    max_turns: int = 3

    # Environment sampling
    sample_strategy: str = "naive"
    min_envs: int = 1
    max_envs: int = 4
    seed: int = 42

    # Solve
    pass_k: int = 8
    max_solve_turns: int = 8
    max_interaction_turns: int = 5
    max_tool_response_len: int = 1024

    # Judge
    max_judge_turns: int = 8
    judge_backend: Literal["llm", "agent"] = "llm"
    judge_trajectory_mode: Literal["full", "ajbench"] = "full"
    judge_summary_max_entries: int = DEFAULT_MAX_SUMMARY_ENTRIES
    judge_summary_assistant_text_len: int = DEFAULT_MAX_ASSISTANT_TEXT_LEN
    judge_summary_tool_arguments_len: int = DEFAULT_MAX_TOOL_ARGUMENTS_LEN

    # Difficulty evolution
    max_evolve: int = 3
    accept_threshold: float = 0.5

    # File management
    environment_config_path: str = "config/environment_config.json"
    sketch_folder: str = "envs/sketches"
    save_folder: str = "data/queries"

    def __post_init__(self):
        super().__post_init__()

        if self.judge_backend not in ("llm", "agent"):
            raise ValueError("judge_backend must be either 'llm' or 'agent'")
        if self.judge_trajectory_mode not in ("full", "ajbench"):
            raise ValueError("judge_trajectory_mode must be either 'full' or 'ajbench'")

        self.environment_config_path = Path(self.environment_config_path)
        self.sketch_folder = Path(self.sketch_folder)
        self.save_folder = Path(self.save_folder)
        self.save_folder.mkdir(parents=True, exist_ok=True)


@dataclass
class QueryGenContext:
    config: QueryGenConfig
    id: str

    # Envs
    scenario: str = ""
    envs: List[str] = field(default_factory=list)
    init_state: Dict[str, dict] = field(default_factory=dict)
    assistant_tools: List[dict] = field(default_factory=list)
    assistant_prompt: str = ""
    agent_judge_teacher_prompt: str = ""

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


class QueryGen(Gen):
    def __init__(self, config: QueryGenConfig):
        self.tool_manager = ToolManager(str(config.environment_config_path))
        super().__init__(config)
        self.rng = random.Random(self.config.seed)

    def load_models(self):
        """Load models and settings through litellm interface."""
        self.plan_model = self._load_model(self.config.plan_model)
        self.seed_model = self._load_model(self.config.seed_model)
        self.evolve_model = self._load_model(self.config.evolve_model)
        self.solve_model = self._load_model(self.config.solve_model)
        self.judge_model = self._load_model(self.config.judge_model)
        self.select_model = self._load_model(self.config.select_model)
        self.grade_model = self._load_model(self.config.grade_model)
        self.user_model = self._load_model(self.config.user_model)
        self.model_settings = self._load_model_setting()

    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        self.plan_agent = Agent(
            name="PlanAgent",
            model=self.plan_model,
            model_settings=self.model_settings,
            instructions=PLAN_AGENT_PROMPT,
            tools=[search, batch_search, extract, get_sub_domains, read_sketch],
        )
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
        self.agent_judge_teacher_finalize_agent = Agent(
            name="AgentJudgeTeacherFinalize",
            model=self.judge_model,
            model_settings=self.model_settings,
            instructions=AGENT_JUDGE_TEACHER_FINALIZE_PROMPT,
        )
        self.select_agent = Agent(
            name="SelectAgent",
            model=self.select_model,
            model_settings=self.model_settings,
            instructions=SELECT_AGENT_PROMPT,
        )
        self.grade_agent = Agent(
            name="GradeAgent",
            model=self.grade_model,
            model_settings=self.model_settings,
            instructions=GRADE_AGENT_PROMPT,
        )

    def _prepare_assistent_context(self, context: QueryGenContext) -> None:
        """Get assistant tools and system prompt."""
        tools = self.tool_manager.filter_tools(context.envs)
        context.assistant_tools = tools
        context.assistant_prompt = self.template.build_system(SOLVE_AGENT_PROMPT, tools)
        context.agent_judge_teacher_prompt = self.template.build_system(AGENT_JUDGE_TEACHER_PROMPT, tools)

    def _render_environments(self, env_names: List[str]) -> str:
        """Render the sampled environments (name, domain, description) for the PlanAgent."""
        sections = []
        for name in env_names:
            sketch = load_sketch(name, self.config.sketch_folder)
            domain = sketch.get("domain") or "uncategorized"
            description = (sketch.get("description") or "").strip()
            sections.append(f"## {name} (domain: {domain})\n{description}")
        return "\n\n".join(sections)

    def _render_state_diff(self, init_state: Dict[str, dict], final_state: Dict[str, dict]) -> str:
        """Render the diff between the initial and final environment state."""
        blocks = []
        for env in sorted(final_state):
            changes = diff_dict(init_state.get(env, {}), final_state[env])
            if changes:
                blocks.append(f"## {env}\n" + "\n".join(changes))
        return "\n\n".join(blocks) if blocks else "No environment state changed."

    def _truncate_step(self, text: str) -> str:
        """Truncate overly long step."""
        max_len = self.config.max_tool_response_len
        if len(text) <= max_len:
            return text
        marker = " ... (truncated) ... "
        budget = max_len - len(marker) - 1
        if budget < 2:
            return text[:max(max_len - 1, 0)]
        head = (budget + 1) // 2
        tail = budget - head
        return text[:head] + marker + text[len(text) - tail:]

    def _format_trajectory(self, trajectory: List[dict]) -> str:
        """Render one trajectory, skipping the leading task query."""
        lines = []
        trajectory = trajectory[1:] if trajectory[0]["role"] == "user" else trajectory
        for i, step in enumerate(trajectory):
            role, content = step["role"], step["content"]
            if role == "tool_response":
                content = json.dumps([self._truncate_step(r) for r in content], ensure_ascii=False)
            elif role == "tool_call":
                content = json.dumps(content, ensure_ascii=False)
            elif role == "assistant":
                content = self._truncate_step(content)
            lines.append(f"- {i+1}. [{role}] {content}")
        return "\n".join(lines)

    def _render_attempts(self, task: Task, max_correct: int = 2, max_failed: int = 2, indices: Optional[List[int]] = None) -> str:
        """Render attempts preserving original order — beyond-limit attempts show heading only."""
        blocks = []
        correct = failed = 0
        indices = indices or list(range(len(task.attempts)))
        for i, index in enumerate(indices):
            attempt = task.attempts[index]
            if attempt.judge.decision:
                show_detail = correct < max_correct
                correct += 1
            else:
                show_detail = failed < max_failed
                failed += 1
            verdict = "Correct" if attempt.judge.decision else "Failed"
            evidence = attempt.judge.evidence
            if evidence and not isinstance(evidence, str):
                evidence = json.dumps(evidence, ensure_ascii=False)
            evidence_line = f"Judge Evidence: {evidence}\n" if evidence else ""
            blocks.append(
                f"## Attempt {i} (Judge: {verdict})\n"
                f"{evidence_line}"
                f"{self._format_trajectory(attempt.trajectory) if show_detail else "The attempt detail is hidden."}"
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

    async def plan(self, context: QueryGenContext) -> QueryGenState:
        """Sample environments, plan a cohesive scenario, and seed each environment's config."""
        # Sample environments
        if not context.envs:
            available = self.tool_manager.servers
            if not available:
                raise ValueError("No environments are registered; nothing to sample.")
            envs = sample_environments(
                available, self.config.min_envs, self.config.max_envs,
                strategy=self.config.sample_strategy, rng=self.rng,
            )
            self.logger.logger.info("🎲 Sampled %d environment(s): %s", len(envs), ", ".join(envs))
            context.envs = envs

        # Plan a cohesive scenario
        await self._plan_scenario(context)

        # Seed the environment state for each env
        for env in context.envs:
            if env not in context.init_state:
                await self._seed_state(context, env)

        # Check whether all state for environments exist
        for env in context.envs:
            if env not in context.init_state:
                self.logger.logger.warning("❌ Fail to seed states for all environments. Abort.")
                return QueryGenState.Evolving

        # Render assistant system prompt for convenience
        self._prepare_assistent_context(context)
        return QueryGenState.Evolving

    @retry("plan_agent")
    async def _plan_scenario(self, context: QueryGenContext) -> None:
        """Design a real-world scenario that ties the sampled environments together."""
        if context.scenario:
            return

        # Prepare session and prompt
        agent = self.plan_agent
        session = self.context_manager.get_session(id=context.id, sub_id=agent.name)
        history_steps = await self.context_manager.get_session_steps(id=context.id, sub_id=agent.name)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            environments = self._render_environments(context.envs)
            prompt = PLAN_AGENT_USER_PROMPT.format(environments=environments)

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=agent.name, agent=agent, output=output, history=history_steps)

        # Validate the agent output
        assert "scenario" in output_json, "Your final output must include the XML tag <scenario></scenario>."
        context.scenario = output_json["scenario"]

    @retry("seed_agent")
    async def _seed_state(self, context: QueryGenContext, env: str) -> None:
        """Generate and validate the initial database state for ONE environment."""
        # Prepare session and prompt
        agent = self.seed_agent
        session = self.context_manager.get_session(id=context.id, sub_id=agent.name)
        history_steps = await self.context_manager.get_session_steps(id=context.id, sub_id=agent.name)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=agent.name)
        if prompt is None:
            seeded = context.init_state
            prompt = SEED_AGENT_USER_PROMPT.format(
                current_configs=json.dumps(seeded, ensure_ascii=False, indent=2) if seeded else "None",
                env_name=env,
                schema=self.tool_manager.get_config_schema(env, mode="Python"),
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=agent.name, agent=agent, output=output, history=history_steps)

        # Validate the agent output against the environment's Pydantic schema
        assert "schema" in output_json, "Your final output must include the XML tag <schema></schema>."
        env_state = output_json["schema"]
        result = self.tool_manager.validate_config(env, env_state)
        assert result.startswith("Successfully"), result
        context.init_state[env] = env_state

    @retry("evolve_agent")
    async def evolve(self, context: QueryGenContext) -> QueryGenState:
        """Propose a fresh query, mutate the current query harder, or repair it toward solvability."""
        # Start a new turn
        if context.current_turn is None:
            last_state = context.turns[-1].final_state if context.turns else context.init_state
            context.current_turn = Turn(init_state=deepcopy(last_state))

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
        history_steps = await self.context_manager.get_session_steps(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            if mode == "propose":
                prompt = EVOLVE_PROPOSE_USER_PROMPT.format(
                    scenario=context.scenario,
                    tools=render_tools(context.assistant_tools),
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
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output, history=history_steps)

        # Validate the agent output
        assert "goals" in output_json, "Your final output must include the XML tag <goals></goals>."
        assert "query" in output_json, "Your final output must include the XML tag <query></query>."
        assert "answer" in output_json, "Your final output must include the XML tag <answer></answer>."

        # Record
        turn.tasks.append(Task(
            query=output_json["query"],
            goals=output_json["goals"],
            answer=output_json["answer"],
            evolve_step=evolve_step,
            mode=mode,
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
        if self.config.judge_backend == "llm":
            await asyncio.gather(
                *(self._judge_one(context, k, sub_id=f"{self.judge_agent.name}:{turn_idx}:{task.evolve_step}:{k}")
                for k in range(len(task.attempts))),
                return_exceptions=True,
            )

        # Use Agent-as-Judge
        elif self.config.judge_backend == "agent":
            await asyncio.gather(
                *(self._agent_judge_one(context, k, sub_id=f"{self.judge_agent.name}:{turn_idx}:{task.evolve_step}:{k}")
                for k in range(len(task.attempts))),
                return_exceptions=True,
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

        # Evolve again
        accepted = 0.0 < task.judge_acc <= self.config.accept_threshold
        if not (task.evolve_step >= self.config.max_evolve or accepted):
            return QueryGenState.Evolving

        # Discard the unsolvable turn
        if turn.best_task is None:
            self.logger.logger.info("🗑️ Finish evolving without a solvable task.")
            return QueryGenState.Terminated

        # Commit the finished turn
        self.logger.logger.info("🏁 Finish evolving with best acc %.2f.", turn.best_task.judge_acc)
        turn.final_state = turn.best_task.best_attempt.final_state
        context.turns.append(turn)

        # Record the gold attempt's trajectory as assistant memory for the next turn
        gold_task = turn.best_task
        k_gold = next(k for k, a in enumerate(gold_task.attempts) if a is gold_task.best_attempt)
        gold_sub_id = f"{self.solve_agent.name}:{turn_idx}:{gold_task.evolve_step}:{k_gold}"
        gold_session = self.context_manager.get_session(id=context.id, sub_id=gold_sub_id)
        context.assistant_memory = await gold_session.get_items()

        # Route
        self.context_manager.close_session(context.id)
        if len(context.turns) < self.config.max_turns:
            self.logger.logger.info("➡️ Turn %d succeed; starting the next turn.", len(context.turns))
            context.current_turn = None
            return QueryGenState.Evolving

        return QueryGenState.Terminated

    async def _solve_one(self, context: QueryGenContext, k: int, *, sub_id: str) -> Tuple[List[dict], Dict[str, dict], str]:
        """Solve the task with tool agentic loop."""
        # Prepare
        agent = self.solve_agent
        parser = self.template.tool_parser
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        init_state = context.current_turn.init_state
        query = context.current_turn.current_task.query
        trajectory = [{"role": "user", "content": query}]
        client_ids = {}
        final_state = deepcopy(init_state)
        solve_step = 0
        termination_reason = "error"

        # Carry the assistant memory
        if context.assistant_memory:
            await session.add_items(context.assistant_memory)

        def get_client(env: str) -> str:
            client_id = client_ids.get(env)
            if client_id is None:
                client_id = f"{env}-{context.id}-{k}"
                self.tool_manager.get_or_create_client(client_id, init_state[env])
                client_ids[env] = client_id
            return client_id

        # Start the tool agentic loop
        try:
            while solve_step <= self.config.max_solve_turns:
                if solve_step == 0:
                    prompt = query
                elif solve_step == self.config.max_solve_turns:
                    prompt = f"{prompt}\n\n{SOLVE_FINALIZING_PROMPT}"
                    termination_reason = "max_step"

                history_steps = await self.context_manager.get_session_steps(context.id, sub_id)
                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                )
                output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output, history=history_steps)
                reasoning_content = output_json["reasoning_content"]
                tool_calls = parser.extract_tool_calls(output.final_output)

                if tool_calls:
                    trajectory.append({
                        "role": "tool_call",
                        "reasoning_content": reasoning_content,
                        "content": [{"name": tc.name, "arguments": tc.arguments} for tc in tool_calls],
                    })
                    tool_responses = []
                    for tc in tool_calls:
                        server = self.tool_manager.resolve_server(tc.name)
                        tool_responses.append(self.tool_manager.call_tool(get_client(server), tc.name, tc.arguments))
                    trajectory.append({
                        "role": "tool_response",
                        "content": tool_responses
                    })
                    prompt = parser.format_tool_responses(tool_responses)
                    solve_step += 1
                else:
                    trajectory.append({
                        "role": "assistant",
                        "reasoning_content": reasoning_content,
                        "content": output.final_output,
                    })
                    # if parser.is_tool_call_attempt(output.final_output):
                    #     trajectory.append({
                    #         "role": "user",
                    #         "content": TOOL_PARSE_ERROR,
                    #     })
                    #     prompt = TOOL_PARSE_ERROR
                    #     solve_step += 1
                    #     continue
                    termination_reason = "assistant_final"
                    break
        except Exception as e:
            self.logger.logger.warning("❌ Solve attempt %d failed: %s", k, e, exc_info=True)
        finally:
            for env, client_id in client_ids.items():
                final_state[env] = self.tool_manager.close_client(client_id)

        return trajectory, final_state, termination_reason

    @retry("judge_agent")
    async def _agent_judge_one(self, context: QueryGenContext, k: int, *, sub_id: str) -> None:
        """Judge the k-th attempt of the current task using Agent-as-Judge."""
        task = context.current_turn.current_task
        attempt = task.attempts[k]
        agent = self.judge_agent
        parser = self.template.tool_parser
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        init_state = deepcopy(attempt.final_state)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        previous_trajectory = []
        if prompt is None:
            trajectory_mode = getattr(self.config, "judge_trajectory_mode", "full")
            if trajectory_mode == "ajbench":
                candidate_trajectory = format_candidate_trajectory(
                    attempt.trajectory,
                    max_entries=getattr(
                        self.config,
                        "judge_summary_max_entries",
                        DEFAULT_MAX_SUMMARY_ENTRIES,
                    ),
                    max_assistant_text_len=getattr(
                        self.config,
                        "judge_summary_assistant_text_len",
                        DEFAULT_MAX_ASSISTANT_TEXT_LEN,
                    ),
                    max_tool_arguments_len=getattr(
                        self.config,
                        "judge_summary_tool_arguments_len",
                        DEFAULT_MAX_TOOL_ARGUMENTS_LEN,
                    ),
                )
            else:
                candidate_trajectory = format_full_candidate_trajectory(attempt.trajectory)
            prompt = AGENT_JUDGE_TEACHER_USER_PROMPT.format(
                query=task.query,
                trajectory=candidate_trajectory,
            )
        else:
            attempt.judge.retry_count += 1
            previous_trajectory = deepcopy(attempt.judge.trajectory)

        trajectory = previous_trajectory + [{"role": "user", "content": prompt}]
        client_ids = {}
        final_state = deepcopy(init_state)
        output_json = {}
        decision = None
        evidence = ""
        error = ""
        tool_rounds = 0
        malformed_tool_attempts = 0

        def get_client(env: str) -> str:
            client_id = client_ids.get(env)
            if client_id is None:
                client_id = f"{env}-{context.id}-agent-judge-teacher-{k}"
                self.tool_manager.get_or_create_client(client_id, init_state[env])
                client_ids[env] = client_id
            return client_id

        try:
            while tool_rounds < self.config.max_judge_turns:
                history_steps = await self.context_manager.get_session_steps(context.id, sub_id)
                output = await Runner.run(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                )
                output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output, history=history_steps)
                reasoning_content = output_json["reasoning_content"]
                tool_calls = parser.extract_tool_calls(output.final_output)

                if tool_calls:
                    trajectory.append({
                        "role": "tool_call",
                        "reasoning_content": reasoning_content,
                        "content": [{"name": tc.name, "arguments": tc.arguments} for tc in tool_calls],
                    })
                    tool_responses = []
                    for tc in tool_calls:
                        server = self.tool_manager.resolve_server(tc.name)
                        tool_responses.append(self.tool_manager.call_tool(get_client(server), tc.name, tc.arguments))
                    trajectory.append({
                        "role": "tool_response",
                        "content": tool_responses,
                    })
                    prompt = parser.format_tool_responses(tool_responses)
                    tool_rounds += 1
                else:
                    trajectory.append({
                        "role": "assistant",
                        "reasoning_content": reasoning_content,
                        "content": output.final_output,
                    })
                    if parser.is_tool_call_attempt(output.final_output):
                        malformed_tool_attempts += 1
                        if malformed_tool_attempts >= self.config.max_agent_turns:
                            raise RuntimeError(
                                "AgentJudgeTeacher repeatedly emitted malformed tool calls"
                            )
                        trajectory.append({
                            "role": "user",
                            "content": TOOL_PARSE_ERROR,
                        })
                        prompt = TOOL_PARSE_ERROR
                        continue
                    break
            else:
                history_steps = await self.context_manager.get_session_steps(
                    context.id, sub_id
                )
                output = await Runner.run(
                    self.agent_judge_teacher_finalize_agent,
                    input=prompt,
                    session=session,
                    context=context,
                    max_turns=self.config.max_agent_turns,
                )
                output_json = await self.log(
                    id=context.id,
                    sub_id=sub_id,
                    agent=self.agent_judge_teacher_finalize_agent,
                    output=output,
                    history=history_steps,
                )
                trajectory.append({
                    "role": "assistant",
                    "reasoning_content": output_json["reasoning_content"],
                    "content": output.final_output,
                })
            assert "decision" in output_json, "Your final output must include the XML tag <decision></decision>."
            assert "evidence" in output_json, "Your final output must include the XML tag <evidence></evidence>."
            decision = to_bool(output_json["decision"])
            evidence = output_json["evidence"]
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            attempt.judge.retry_errors.append(error)
            raise
        finally:
            for env, client_id in client_ids.items():
                final_state[env] = self.tool_manager.close_client(client_id)
            attempt.judge.mode = "agent"
            attempt.judge.trajectory = trajectory
            state_diff = self._render_state_diff(init_state, final_state)
            mutated = state_diff != "No environment state changed."
            if mutated or not attempt.judge.mutated:
                attempt.judge.state_diff = state_diff
            attempt.judge.mutated = attempt.judge.mutated or mutated
            attempt.judge.decision = decision if decision is not None else False
            attempt.judge.evidence = evidence
            attempt.judge.error = error
            if attempt.judge.mutated:
                self.logger.logger.warning(
                    "AgentJudgeTeacher mutated environment while judging attempt %d: %s",
                    k, attempt.judge.state_diff,
                )

    @retry("judge_agent")
    async def _judge_one(self, context: QueryGenContext, k: int, *, sub_id: str) -> None:
        """Judge the k-th attempt of the current task using LLM-as-Judge."""
        # Prepare session and prompt
        task = context.current_turn.current_task
        attempt = task.attempts[k]
        agent = self.judge_agent
        session = self.context_manager.get_session(id=context.id, sub_id=sub_id)
        history_steps = await self.context_manager.get_session_steps(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            prompt = JUDGE_AGENT_USER_PROMPT.format(
                scenario=context.scenario,
                history=self._render_history(context),
                query=task.query,
                goals=task.goals,
                answer=task.answer,
                trajectory=self._format_trajectory(attempt.trajectory),
                state_diff=attempt.state_diff,
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output, history=history_steps)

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
        history_steps = await self.context_manager.get_session_steps(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            candidates = "\n\n".join(
                f"## Attempt {i}\n{self._format_trajectory(task.attempts[k].trajectory)}"
                for i, k in enumerate(correct_idx)
            )
            prompt = SELECT_AGENT_USER_PROMPT.format(
                history=self._render_history(context),
                query=task.query,
                goals=task.goals,
                answer=task.answer,
                candidates=candidates,
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output, history=history_steps)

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
        history_steps = await self.context_manager.get_session_steps(id=context.id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=context.id, sub_id=sub_id)
        if prompt is None:
            prompt = GRADE_AGENT_USER_PROMPT.format(
                query=task.query,
                goals=task.goals,
                answer=task.answer,
                attempts=self._render_attempts(task, indices=calibration_indices),
                best_final_state=json.dumps(best_attempt.final_state, ensure_ascii=False, indent=2),
                best_state_diff=best_attempt.state_diff,
            )

        # Run the agent
        output = await Runner.run(
            agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=context.id, sub_id=sub_id, agent=agent, output=output, history=history_steps)

        # Compile the grade function
        if "grade" in output_json:
            code = output_json["grade"]
        else:
            code = output.final_output
        grade_fcn = compile_grade_fcn(code)

        # Run the grade function
        total_reward = 0.0
        calibration_pairs: List[Tuple[bool, bool]] = []
        heldout_pairs: List[Tuple[bool, bool]] = []
        calibration_summary = []
        cal_correct_rewards = []
        cal_incorrect_rewards = []

        for i, attempt in enumerate(task.attempts):
            grade_report = grade_fcn.evaluate(attempt.trajectory, attempt.final_state)
            attempt.grade_score = grade_report.reward
            attempt.grade_success = grade_report.success
            attempt.grade_report = grade_report.to_dict()
            total_reward += grade_report.reward
            pair = (bool(attempt.judge.decision), bool(grade_report.success))

            if i in heldout_indices:
                heldout_pairs.append(pair)
                continue

            calibration_pairs.append(pair)
            (cal_correct_rewards if attempt.judge.decision else cal_incorrect_rewards).append(grade_report.reward)
            calibration_summary.append(
                f"Attempt {len(calibration_summary)} | "
                f"Judge Decision {attempt.judge.decision} | "
                f"Grade Success {grade_report.success} | "
                f"Grade Reward {grade_report.reward:.3f} | "
                f"Failed Constraints {grade_report.failed_constraint_ids} | "
                f"Failed Subgoals {grade_report.failed_subgoal_ids} | "
                f"Report {json.dumps(grade_report.to_dict(), ensure_ascii=False)}"
            )

        # Class-balanced agreement so a grader that just fails everything cannot pass.
        calibration_consistency = _balanced_consistency(calibration_pairs) or 0.0
        heldout_consistency = _balanced_consistency(heldout_pairs)

        # Calculate reward seperation
        mean_correct = sum(cal_correct_rewards) / len(cal_correct_rewards) if cal_correct_rewards else float("nan")
        mean_incorrect = sum(cal_incorrect_rewards) / len(cal_incorrect_rewards) if cal_incorrect_rewards else float("nan")

        # Record the grade function
        if not task.grade_fcn or calibration_consistency > (task.grade_calibration_consistency or 0.0):
            task.grade_fcn = code
            task.grade_acc = total_reward / len(task.attempts)
            task.grade_calibration_consistency = calibration_consistency
            task.grade_heldout_consistency = heldout_consistency
            task.consistency = heldout_consistency if heldout_consistency is not None else 0.0

        self.logger.logger.info(
            "🧮 Grade ACC = %.2f | Calibration Consistency = %.2f | Held-out Consistency = %s",
            task.grade_acc, task.grade_calibration_consistency, task.grade_heldout_consistency,
        )

        # Mutate the grade function when it disagrees with the judge on either class
        assert calibration_consistency > 0.8, GRADE_AGENT_MUTATE_PROMPT.format(
            consistency=f"{calibration_consistency:.3f}",
            summary="\n".join(calibration_summary),
            mean_correct_reward=f"{mean_correct:.3f}",
            mean_incorrect_reward=f"{mean_incorrect:.3f}",
        )

    async def terminate(self, context: QueryGenContext, completed: bool = False, error: Optional[str] = None) -> None:
        """Persist final artifacts, dump the run log, and close sessions."""
        name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}-evo_{self.config.evolve_model}-sol_{self.config.solve_model}-seed{self.config.seed}"

        # Save the sample
        sample = {
            "id": context.id,
            "completed": completed,
            "error": error,
            "envs": context.envs,
            "scenario": context.scenario,
            "init_state": context.init_state,
            "turns": [asdict(turn) for turn in context.turns],
        }
        save_path = self.config.save_folder / f"{name}.json"
        save_path.write_text(json.dumps(sample, ensure_ascii=False, indent=2), encoding="utf-8")
        self.logger.logger.info("✅ Query sample saved to %s", save_path)

        # Dump log
        log_filename = f"{name}.json"
        await self.logger.dump_log(context.id, log_filename)
        self.logger.logger.info("💾 Logs dumped to %s", log_filename)

        # Close session
        self.context_manager.close_session(context.id)

    async def gen(self, ckpt_path: Optional[str | Path] = None):
        context = QueryGenContext(config=self.config, id=uuid4().hex)

        # Resume from checkpoint if provided
        if ckpt_path:
            try:
                ckpt = json.loads(Path(ckpt_path).read_text(encoding="utf-8"))
                context.envs = ckpt["envs"]
                context.scenario = ckpt["scenario"]
                context.init_state = ckpt["init_state"]
                self._prepare_assistent_context(context)
                self.logger.logger.info(
                    "📌 Resumed from checkpoint %s | envs: %s", ckpt_path, ", ".join(context.envs)
                )
                state = QueryGenState.Evolving
            except Exception as e:
                self.logger.logger.error("❌ Failed to resume from checkpoint %s", ckpt_path)
                state = QueryGenState.Planning
        else:
            state = QueryGenState.Planning
        
        # Start the main loop
        error = None
        try:
            for iteration in range(self.config.max_turns * self.config.max_iterations):
                self.logger.logger.info("🔄 Iter: %d | State: %s", iteration, state.value)

                if state == QueryGenState.Planning:
                    state = await self.plan(context)
                elif state == QueryGenState.Evolving:
                    state = await self.evolve(context)
                elif state == QueryGenState.Solving:
                    state = await self.solve(context)
                elif state == QueryGenState.Terminated:
                    break
        except Exception:
            error = traceback.format_exc()
            self.logger.logger.exception("❌ Pipeline aborted, saving artifacts and logs: {error}.")
        finally:
            await self.terminate(context, completed=(state == QueryGenState.Terminated), error=error)
