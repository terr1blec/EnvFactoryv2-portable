"""Saved-task assessment: re-run qualified tasks with the training policy and band their difficulty."""
from collections import Counter
from copy import copy, deepcopy
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
from uuid import uuid4

from src.data.task_bundle import append_task_evolution, assessment_verdict, validate_evolution_folder
from src.gen.lifecycle import LifecycleRuntime
from src.gen.query_gen.query import Turn, load_scenario
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import get_template
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.query_sample import load_query_sample

from . import execute

REQUESTS_PER_TRIAL = 20  # Reserved before a phase starts; a trial averages ~14 requests


@dataclass
class TaskEvoConfig:
    model: str  # PROVIDER_MAPPING key of the measured policy, e.g. vllm
    model_family: str  # The policy's chat template; QueryGen's generators keep their own
    trials: int = 4
    max_tasks: int = 5  # Phases measured across all folders
    max_calls: int = 2500  # Model requests (one per agent step), including retries and qualification

    def __post_init__(self):
        if self.model not in PROVIDER_MAPPING:
            raise ValueError(f"Policy {self.model!r} is not a provider key; use one of {sorted(PROVIDER_MAPPING)}.")
        if not os.environ.get(PROVIDER_MAPPING[self.model][0]):
            raise ValueError(f"{PROVIDER_MAPPING[self.model][0]} must name the measured policy's model.")
        get_template(self.model_family)
        if min(self.trials, self.max_tasks, self.max_calls) < 1:
            raise ValueError("trials, max_tasks and max_calls must be positive.")


class EvolutionBudgetExhausted(RuntimeError):
    """The assessment job has spent its request allowance."""


class _Budget:
    """Replace the request gate: bound model requests and report usage."""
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
        return {"requests": self.calls, "max_requests": self.config.max_calls, "usage": usage}

    def exhausted(self, reserve: int = 0) -> bool:
        return self.calls + max(reserve, 1) > self.config.max_calls

    async def __aenter__(self):
        await self.gate.__aenter__()
        if self.exhausted():
            await self.gate.__aexit__(None, None, None)
            raise EvolutionBudgetExhausted("Task evolution request budget exhausted.")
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


async def _evolve_phase(gen, folder, name, saved, context, policy) -> dict:
    """Assess one saved parent; skipped and budget-cut runs are reported but never persisted."""
    parent = saved.best_task
    result = {"folder": folder.name, "phase": name, "status": "measured"}
    try:
        if (verdict := assessment_verdict(parent.construction)) in {"disputed", "drop"}:
            result["status"] = "requires_review" if verdict == "disputed" else "dropped"
            return result
        run = await execute.assess_task(gen, context, parent, policy)
        if run["status"] == "skipped":
            result.update(status="skipped", reason=run.get("reason", ""))
        elif any("EvolutionBudgetExhausted" in (trial.get("error") or "") for trial in run["trials"]):
            result["status"] = "budget_exhausted"
        else:
            append_task_evolution(folder, name, assessments=[run])
            result.update(band=run["band"], counts=run["counts"])
            if run["counts"]["disputed"]:
                result["status"] = "requires_review"
    except Exception as exc:
        result.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:500])
    except BaseException:
        result["status"] = "interrupted"
        raise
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
            if sum("band" in item for item in results) >= config.max_tasks or budget.exhausted(config.trials * REQUESTS_PER_TRIAL):
                break
            context = _context(gen, sample, saved, index)
            contexts.append(context.id)
            gen.use_task_folder(context.id, folder)
            results.append(await _evolve_phase(gen, folder, name, saved, context, policy))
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
    """Band histogram plus unknown and disputed trial counts."""
    phases = [item for item in results if "band" in item]
    return {
        "bands": dict(Counter(item["band"] for item in phases)),
        "statuses": dict(Counter(item["status"] for item in results)),
        "unknown_trials": sum((item.get("counts") or {}).get("unknown", 0) for item in phases),
        "disputed_trials": sum((item.get("counts") or {}).get("disputed", 0) for item in phases),
    }


async def evolve(gen, folders, config: TaskEvoConfig, *, phases=None) -> dict:
    """Assess saved parents across folders under one request budget; no lifecycle is committed or advanced."""
    old_gate, old_grade_gate = gen._request_gate, gen.grade_gen._request_gate
    budget = _Budget(gen, old_gate, config)
    gen._request_gate = gen.grade_gen._request_gate = budget
    results = []
    reserve = config.trials * REQUESTS_PER_TRIAL
    try:
        policy = _policy(gen, config)
        for folder in folders:
            folder = Path(folder).resolve()
            try:
                await _evolve_folder(gen, folder, config, policy, budget, phases, results)
            except Exception as exc:
                results.append({"folder": folder.name, "phase": None, "status": "failed",
                                "error": f"{type(exc).__name__}: {exc}"[:500]})
            if sum("band" in item for item in results) >= config.max_tasks or budget.exhausted(reserve):
                break
        return {"outcome": "budget_exhausted" if budget.exhausted(reserve) else "completed",
                "phases": results, "summary": summarize(results), "budget": budget.report()}
    finally:
        gen._request_gate, gen.grade_gen._request_gate = old_gate, old_grade_gate
