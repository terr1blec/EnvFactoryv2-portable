"""Saved-task assessment with the training policy, and siblings of easy tasks via QueryGen construction."""
import asyncio
from collections import Counter
from copy import copy, deepcopy
from dataclasses import asdict, dataclass
import hashlib
import json
from math import comb
import os
from pathlib import Path
from typing import Optional
from uuid import uuid4

from src.data.task_bundle import append_task_evolution, assessment_verdict, is_sibling, validate_evolution_folder
from src.gen.lifecycle import LifecycleRuntime
from src.gen.query_gen.query import Turn, load_scenario
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import get_template
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.pricing import estimate_cost
from src.utils.query_sample import load_query_sample

from . import execute

# A sibling attempt that ended in an infrastructure error or the budget may be retried.
RETRYABLE = {"failed", "budget_exhausted"}


@dataclass
class TaskEvoConfig:
    model: str  # PROVIDER_MAPPING key of the measured policy, e.g. vllm
    model_family: str  # The policy's chat template; QueryGen's generators keep their own
    trials: int = 4
    max_tasks: int = 5  # Parents examined across all folders
    max_calls: int = 200  # Agent invocations, including retries and qualification
    max_cost: Optional[float] = None  # USD of priced models; a self-hosted policy is unpriced
    construct: bool = True

    def __post_init__(self):
        if self.model not in PROVIDER_MAPPING:
            raise ValueError(f"Policy {self.model!r} is not a provider key; use one of {sorted(PROVIDER_MAPPING)}.")
        if not os.environ.get(PROVIDER_MAPPING[self.model][0]):
            raise ValueError(f"{PROVIDER_MAPPING[self.model][0]} must name the measured policy's model.")
        get_template(self.model_family)
        if min(self.trials, self.max_tasks, self.max_calls) < 1:
            raise ValueError("trials, max_tasks and max_calls must be positive.")


class EvolutionBudgetExhausted(RuntimeError):
    """The augmentation job has spent its separate call or cost allowance."""


class _Budget:
    """Replace the request gate: bound agent invocations and priced spend, and report usage."""
    def __init__(self, gen, gate, config: TaskEvoConfig):
        self.gen, self.gate, self.config, self.calls = gen, gate, config, 0
        self.before = self._totals()

    def _totals(self) -> dict:
        """Billed tokens include discarded/retried generations as well as kept traces."""
        totals = {}
        models = {id(model): model for logger in (self.gen.logger, self.gen.grade_gen.logger)
                  for model in logger._models}
        for model in models.values():
            entry = totals.setdefault(model.model, {"requests": 0, "prompt_tokens": 0, "cache_hit_tokens": 0,
                                                    "completion_tokens": 0, "aborted_requests": 0})
            for key in entry:
                entry[key] += (getattr(model, "aborted_requests", 0) if key == "aborted_requests"
                               else model.billed.get(key, 0)) or 0
        return totals

    def report(self) -> dict:
        usage = {name: {key: value - self.before.get(name, {}).get(key, 0) for key, value in totals.items()}
                 for name, totals in self._totals().items()}
        costs = {name: estimate_cost(name, item["prompt_tokens"], item["cache_hit_tokens"], item["completion_tokens"])
                 for name, item in usage.items()}
        # Aborted requests make the priced total a lower bound.
        return {"agent_calls": self.calls, "max_agent_calls": self.config.max_calls,
                "estimated_cost": round(sum(cost for cost in costs.values() if cost is not None), 4),
                "max_cost": self.config.max_cost,
                "unpriced_models": sorted(name for name, cost in costs.items() if cost is None),
                "usage": usage}

    def exhausted(self) -> bool:
        cap = self.config.max_cost
        return self.calls >= self.config.max_calls or (cap is not None and self.report()["estimated_cost"] >= cap)

    async def __aenter__(self):
        await self.gate.__aenter__()
        if self.exhausted():
            await self.gate.__aexit__(None, None, None)
            raise EvolutionBudgetExhausted("Task evolution call or cost budget exhausted.")
        self.calls += 1
        return self

    async def __aexit__(self, *args):
        return await self.gate.__aexit__(*args)


def _policy(gen, config: TaskEvoConfig) -> execute.Policy:
    """Load the policy once, with transport and settings built for its own template."""
    view = copy(gen)
    view.template = get_template(config.model_family)
    return execute.Policy(config.model, config.model_family, view.template,
                          view._load_model(config.model, replay_reasoning=False),
                          view.agent_model_settings("solver"), config.trials)


def _context(gen, sample, saved, index):
    """Only original earlier turns are history; the target opening stays exact."""
    from .run import QueryGenContext
    scenario = load_scenario(deepcopy(sample["scenarios"][0]))
    scenario.turns = scenario.turns[:index]
    target = next(i for i, phase in enumerate(scenario.phases)
                  if phase.id == saved.best_task.covered[0])
    for i, phase in enumerate(scenario.phases):
        phase.status = "done" if i < target else "pending"
        phase.skip_reason = ""
    context = QueryGenContext(
        config=gen.config, id=uuid4().hex, persona=sample.get("persona", ""),
        envs=list(sample["envs"]), scenarios=[scenario],
        current_turn=Turn(start_time=saved.start_time, init_state=deepcopy(saved.init_state)),
    )
    gen._prepare_context(context)
    return context


def _feedback(parent, screen) -> str:
    """Record-independent guidance: the parent's levers and one solved tool route, never arguments or answers."""
    route = next((trial["tools"] for trial in screen["trials"] if trial["outcome"] == "success" and trial.get("tools")), [])
    return (
        "Generate a sibling for the SAME business purpose and authority, from the unchanged "
        "opening. The parent is valid and must not lose its goals. Its solver found it easy. "
        "Make one consequential decision harder using supported discovery, differential treatment, "
        "derivation, reconciliation or a documented prerequisite. Keep efficient tools available. "
        "Do not add unrelated chores, hidden obligations, record IDs or computed answers. "
        "`solved_route` is the tool order one successful solver used; the decision it found easy lies on it. "
        "If this world supports no meaningful change, keep the original design; the host will skip it.\n"
        + json.dumps({"parent_goal": parent.spec.goal,
                      "parent_levers": [item["lever"] for item in parent.spec.levers],
                      "successes": screen["successes"], "trials": screen["planned"],
                      "solved_route": " -> ".join(route)}, ensure_ascii=False)
    )


async def _evolve_phase(gen, folder, name, saved, context, config, policy) -> dict:
    """Screen one parent and, if easy, build and measure one sibling beside a fresh parent rerun."""
    parent, sibling_turn = saved.best_task, context.current_turn
    result, runs = {"folder": folder.name, "phase": name, "status": "measured"}, []
    try:
        screen = await execute.assess_task(gen, context, parent, policy)
        runs.append(screen)
        result.update(band=screen["band"], counts=screen.get("counts"))
        if screen.get("reason"):
            result["reason"] = screen["reason"]
        verdict = assessment_verdict({**parent.construction, "assessments": [*parent.construction.get("assessments", []), screen]})
        attempts = [task.construction["evolution"]["status"] for task in saved.tasks if is_sibling(vars(task))]
        if verdict in {"disputed", "drop"}:
            result["status"] = "requires_review" if verdict == "disputed" else "dropped"
        elif not config.construct or screen["band"] != "easy":
            pass
        elif any(status not in RETRYABLE for status in attempts):
            result["status"] = "already_attempted"
        else:
            context.evolution_feedback = _feedback(parent, screen)
            child = await gen.construct_task(context)
            if child is None:
                result["status"] = "construction_failed"
            elif (child.spec.checks == parent.spec.checks and child.spec.levers == parent.spec.levers
                    or child.query.strip() == parent.query.strip()):
                result["status"] = "no_supported_change"
            elif child.grade_trustworthy is not True:
                result["status"] = "unqualified"
            else:
                # The child is frozen now; both measurements are fresh and never feed Design.
                child_run, confirm = await asyncio.gather(
                    execute.assess_task(gen, context, child, policy),
                    execute.assess_task(gen, context, parent, policy, label="confirm"))
                child.construction.setdefault("assessments", []).append(child_run)
                runs.append(confirm)
                result["status"] = "qualified"
                if child_run["status"] == confirm["status"] == "complete":
                    result["paired"] = {"parent": confirm["successes"], "child": child_run["successes"],
                                        "trials": policy.trials}
    except EvolutionBudgetExhausted as exc:
        result.update(status="budget_exhausted", error=str(exc))
    except Exception as exc:
        result.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:500])
    except BaseException:
        result["status"] = "interrupted"
        raise
    finally:
        next_index = max(task.candidate_index for task in saved.tasks) + 1
        for offset, candidate in enumerate(sibling_turn.tasks):
            candidate.candidate_index = next_index + offset
            candidate.construction["evolution"] = {
                "kind": "sibling", "parent_candidate_index": parent.candidate_index,
                "parent_input_sha256": parent.construction["input_identity"]["digest"],
                "status": "qualified" if candidate is sibling_turn.best_task
                and result["status"] == "qualified" else result["status"],
            }
        if runs or sibling_turn.tasks:
            append_task_evolution(folder, name, assessments=runs,
                                  candidates=[asdict(item) for item in sibling_turn.tasks])
    return result


async def _evolve_folder(gen, folder: Path, config, policy, budget, phases, results) -> None:
    """Swap in the folder's frozen registry, then examine its trusted committed phases in order."""
    sample = load_query_sample(folder)
    if sample.get("status") != "finalized" or len(sample.get("scenarios", [])) != 1:
        raise ValueError("Task evolution requires one finalized lifecycle folder.")
    # Validate terminal status/run metadata before any model calls or snapshot loading.
    lifecycle = validate_evolution_folder(folder)
    names = lifecycle["scenarios"][0]["turns"]
    requested = set(names if phases is None else phases)
    if requested - set(names):
        raise ValueError(f"Not committed phases: {sorted(requested - set(names))}")
    manager = ToolManager(str(folder / "lifecycle.json"))
    old_manager, old_runtime = gen.tool_manager, gen.lifecycle_runtime
    gen.tool_manager, gen.lifecycle_runtime = manager, LifecycleRuntime(manager)
    contexts = []
    try:
        for env, binding in lifecycle["environment_bindings"].items():
            source = manager._servers.get(env, {}).get("source_code")
            if source is None or hashlib.sha256(source).hexdigest() != binding["sha256"]:
                raise ValueError(f"Frozen environment source changed: {env}")
        scenario = load_scenario(deepcopy(sample["scenarios"][0]))
        gen._validate_checkpoint_replay(scenario)
        for index, (name, saved) in enumerate(zip(names, scenario.turns)):
            if name not in requested or saved.best_task.grade_trustworthy is not True:
                continue
            if sum("band" in item for item in results) >= config.max_tasks or budget.exhausted():
                break
            context = _context(gen, sample, saved, index)
            contexts.append(context.id)
            gen.use_task_folder(context.id, folder)
            results.append(await _evolve_phase(gen, folder, name, saved, context, config, policy))
    finally:
        try:
            for context_id in contexts:
                try:
                    await gen.dump_log(context_id, "task_evolution", context_id[:8])
                finally:
                    try:
                        await gen.grade_gen.dump_log(context_id, "task_evolution", context_id[:8])
                    finally:
                        gen.context_manager.close_session(context_id)
        finally:
            gen.tool_manager, gen.lifecycle_runtime = old_manager, old_runtime
            manager.shutdown()


def summarize(results: list) -> dict:
    """Band histogram, dispute and unknown counts, and the pooled paired sibling effect."""
    phases = [item for item in results if "band" in item]
    pairs = [item["paired"] for item in results if item.get("paired")]
    harder = sum(pair["child"] < pair["parent"] for pair in pairs)
    easier = sum(pair["child"] > pair["parent"] for pair in pairs)
    untied, fewer = harder + easier, min(harder, easier)
    return {
        "bands": dict(Counter(item["band"] for item in phases)),
        "statuses": dict(Counter(item["status"] for item in results)),
        "unknown_trials": sum((item.get("counts") or {}).get("unknown", 0) for item in phases),
        "disputed_trials": sum((item.get("counts") or {}).get("disputed", 0) for item in phases),
        "siblings": {
            "pairs": len(pairs), "trials_per_side": sum(pair["trials"] for pair in pairs),
            "parent_successes": sum(pair["parent"] for pair in pairs),
            "child_successes": sum(pair["child"] for pair in pairs),
            "harder": harder, "easier": easier,
            # Two-sided sign test over untied pairs.
            "sign_test_p": min(1.0, 2 * sum(comb(untied, k) for k in range(fewer + 1)) / 2 ** untied) if untied else None,
        },
    }


async def evolve(gen, folders, config: TaskEvoConfig, *, phases=None) -> dict:
    """Assess saved parents across folders under one budget; siblings never commit or advance a lifecycle."""
    old_gate, old_grade_gate = gen._request_gate, gen.grade_gen._request_gate
    budget = _Budget(gen, old_gate, config)
    gen._request_gate = gen.grade_gen._request_gate = budget
    results = []
    try:
        policy = _policy(gen, config)
        for folder in folders:
            folder = Path(folder).resolve()
            try:
                await _evolve_folder(gen, folder, config, policy, budget, phases, results)
            except Exception as exc:
                results.append({"folder": folder.name, "phase": None, "status": "failed",
                                "error": f"{type(exc).__name__}: {exc}"[:500]})
            if sum("band" in item for item in results) >= config.max_tasks or budget.exhausted():
                break
        return {"outcome": "budget_exhausted" if budget.exhausted() else "completed",
                "phases": results, "summary": summarize(results), "budget": budget.report()}
    finally:
        gen._request_gate, gen.grade_gen._request_gate = old_gate, old_grade_gate
