"""Generate flat task folders; optional EnvGen evolution updates the configured shared library."""
import argparse
import asyncio
import contextlib
import hashlib
import json
import logging
import math
import os
import random
import re
import signal
import sys
import time
import urllib.request
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import litellm

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.data.task_bundle import save_status
from src.utils.run_metadata import atomic_write, merge_run_metadata, read_run_metadata
from src.gen import BATCH_SOFT_DEADLINE, LOG_BATCH, Gen, GenConfig, RunnerConfig, apply_logging_level
from src.gen.env_gen import EnvGen, EnvGenConfig, recover_pending_publication
from src.gen.env_gen.evidence import tool_refusal_report
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.query_gen.run import family_outcome, family_summary
from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.gen.scen_gen.goals import allocate_goals, validate_goal_weights
from src.gen.query_gen.writing import opening_writing_schedules, validate_writing_weights
from src.gen.eco_gen import EcoGen, EcoGenConfig, HandoffValidationError
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems
from src.utils.provenance import config_models, generation_startup, recorded, run_id, run_record, terminate
from src.utils.query_sample import load_query_sample

logger = logging.getLogger(__name__)

CONFIG_FOLDER = Path(__file__).resolve().parents[2] / "configs" / "gen"
CONFIG_PATH = CONFIG_FOLDER / "gen.yaml"
MAX_CONCURRENT_QUERYGEN_RUNS = 1
_INTERRUPTS = (KeyboardInterrupt, SystemExit, asyncio.CancelledError)
# Longest wait for an unreachable provider before no more batches are started
PROVIDER_WAIT_SECONDS = 1800


class NoYield(RuntimeError):
    """A batch that ran to its end without a valid task: a yield outcome, not a run failure."""


def _positive_count(value):
    count = int(value)
    if count < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return count


def _nonnegative_int(value):
    count = int(value)
    if count < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer")
    return count


def _query_evolve_override(args, difficulty_tier: str) -> dict:
    if getattr(args, "max_task_evolve", None) is not None:
        return {"max_task_evolve": args.max_task_evolve}
    return {"max_task_evolve": 1} if difficulty_tier == "hard" else {}


def _task_configs(args, folder, registry, tier):
    """Use the same construction and qualification settings for fresh and resumed tasks."""
    config_path = _config_path(args)
    auto_diff = bool(getattr(args, "p1_auto_diff_binding", False))
    overrides = _query_evolve_override(args, tier)
    if getattr(args, "p1_blind_collision_samples", None) is not None:
        overrides["blind_collision_samples"] = args.p1_blind_collision_samples
    if auto_diff or getattr(args, "p1_propose_compaction", False):
        overrides["enable_propose_compaction"] = True
    query = Gen.load_config(QueryGenConfig, config_path,
        environment_config_path=registry, difficulty_tier=tier, **overrides,
        save_folder=folder.parent, log_folder=folder / "logs" / "QueryGen",
        enable_auto_diff_binding=auto_diff,
        enable_tiered_routing=bool(getattr(args, "p1_tiered_routing", False)),
        contrastive_family_max_variants=int(getattr(args, "p1_contrastive_family_variants", 3) or 3),
        contrastive_family_concurrency=int(getattr(args, "p1_contrastive_family_concurrency", 2) or 2),
        contrastive_readonly_world_pct=getattr(args, "p1_readonly_world_pct", 0),
        contrastive_family_enabled=bool(getattr(args, "p1_contrastive_family", False)))
    grade_overrides = {"log_folder": folder / "logs" / "GradeGen"}
    if getattr(args, "p1_audit_mode", None) is not None:
        grade_overrides["audit_mode"] = args.p1_audit_mode
    grade = Gen.load_config(GradeGenConfig, config_path, **grade_overrides)
    if tier == "hard" and grade.audit_mode == "always" and grade.min_final_audit_cases < 2:
        grade = replace(grade, min_final_audit_cases=2)
    return query, grade


def _resume_tier(path: Path, default: str) -> str:
    """Read the source run before recording a resume, including when branching from a phase."""
    if path.is_file() and path.name not in {"lifecycle.json", "task.json"}:
        return default
    folder = path.parent if path.is_file() else path
    if not (folder / "lifecycle.json").is_file():
        folder = folder.parent
    if (folder / "lifecycle.json").is_file():
        configs = read_run_metadata(folder).get("configs", {})
        for name in ("QueryGenConfig", "ScenGenConfig"):
            if tier := configs.get(name, {}).get("difficulty_tier"):
                return tier
    return default


def _probability(value):
    probability = float(value)
    if not 0 <= probability <= 1:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return probability


def _seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("must be finite and nonnegative")
    return seconds


def _seconds_or_auto(value):
    return "auto" if value.lower() == "auto" else _seconds(value)


def recommended_batch_timeout(difficulty_tier: str, *, contrastive_family: bool = False,
                              family_variants: int = 3) -> float:
    if contrastive_family:
        return 600.0 + max(2, int(family_variants)) * (2400.0 if difficulty_tier == "hard" else 1800.0)
    return 4800.0 if difficulty_tier == "hard" else 2400.0


def _config_path(args=None) -> Path:
    custom = getattr(args, "config", None)
    return Path(custom) if custom is not None else CONFIG_FOLDER / "gen.yaml"


def _env_config_path(args=None) -> Path:
    custom = getattr(args, "env_config", None)
    return Path(custom) if custom is not None else _config_path(args)


def _eco_config_path(args=None) -> Path:
    custom = getattr(args, "eco_config", None)
    return Path(custom) if custom is not None else _config_path(args)


def _runner_settings(args=None) -> RunnerConfig:
    overrides = {
        name: getattr(args, name)
        for name in (
            "num_batches", "concurrency", "save_folder", "ecosystem_probability",
            "batch_timeout", "batch_soft_timeout", "health_url",
        )
        if getattr(args, name, None) is not None
    }
    return Gen.load_runner_config(_config_path(args), **overrides)


def _resolve_batch_timeouts(args, runner_config: RunnerConfig | None = None,
                            *, difficulty_tier: str | None = None) -> tuple[float | None, float | None]:
    runner_config = runner_config or _runner_settings(args)
    tier = difficulty_tier or getattr(args, "difficulty_tier", None) or "standard"
    raw = runner_config.batch_timeout
    if raw == "auto":
        timeout = recommended_batch_timeout(tier,
            contrastive_family=bool(getattr(args, "p1_contrastive_family", False)),
            family_variants=int(getattr(args, "p1_contrastive_family_variants", 3) or 3))
    else:
        timeout = float(raw) if raw else None
    raw_soft = runner_config.batch_soft_timeout
    soft = float(raw_soft) if raw_soft else None
    if raw_soft is None and timeout is not None and timeout >= 300:
        soft = timeout - min(900.0, max(300.0, timeout * 0.2))
    if timeout is not None and soft is not None and soft >= timeout:
        raise ValueError(f"--batch-soft-timeout ({soft:.0f}s) must be less than --batch-timeout ({timeout:.0f}s).")
    return timeout, soft


@contextlib.asynccontextmanager
async def _batch_deadlines(hard, soft):
    token = BATCH_SOFT_DEADLINE.set(time.monotonic() + soft) if soft else None
    try:
        async with asyncio.timeout(hard) as limit:
            yield limit
    finally:
        if token is not None:
            BATCH_SOFT_DEADLINE.reset(token)


def _goal_weights(value):
    try:
        weights = json.loads(value)
        validate_goal_weights(weights)
        return weights
    except (ValueError, TypeError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _writing_weights(value):
    try:
        weights = json.loads(value)
        validate_writing_weights(weights)
        return weights
    except (ValueError, TypeError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--config", type=Path, default=None,
                        help="Path to generation gen.yaml (default: configs/gen/gen.yaml).")
    result.add_argument("--num-batches", type=_positive_count, default=None,
                        help="Number of batches; defaults to runner.num_batches in gen.yaml.")
    result.add_argument("--concurrency", type=_positive_count, default=None,
                        help="Concurrent generation batches; defaults to runner.concurrency in gen.yaml.")
    selection = result.add_mutually_exclusive_group()
    selection.add_argument("--ecosystem", dest="ecosystem_name", help="Select an existing ecosystem.")
    selection.add_argument("--ecosystem-probability", type=_probability, default=None,
                           help="Chance per batch to create a new ecosystem; defaults to runner.ecosystem_probability.")
    result.add_argument("--env-config", type=Path, default=None,
                        help="Optional EnvGen YAML override; defaults to --config.")
    result.add_argument("--eco-config", type=Path, default=None,
                        help="Optional EcoGen YAML override; defaults to --config.")
    result.add_argument("--enable-envs-extension", action=argparse.BooleanOptionalAction, default=None,
                        help="Let Design optionally extend a reused ecosystem; defaults to eco_gen config.")
    result.add_argument("--environment-config", dest="environment_config_path", type=Path)
    result.add_argument("--ecosystem-config", dest="ecosystem_config_path", type=Path)
    result.add_argument("--difficulty-tier", choices=("standard", "hard"), default=None)
    result.add_argument("--max-task-evolve", type=_nonnegative_int, default=None,
                        help="Override QueryGen max_task_evolve rounds (default: 1 for hard, else YAML default).")
    result.add_argument("--seed", type=int)
    result.add_argument("--goal-diversity", dest="goal_diversity_enabled", action=argparse.BooleanOptionalAction,
                        default=None, help="Enable seeded goal quotas for opening phases; --no-goal-diversity restores unconstrained planning.")
    result.add_argument("--goal-weights", type=_goal_weights,
                        help="JSON object with all five goal kinds and integer weights, each 0..100, sum 1..100. Default equal 20 percent.")
    result.add_argument("--writing-diversity", dest="writing_diversity_enabled", action=argparse.BooleanOptionalAction,
                        default=None, help="Enable independent writing quotas; --no-writing-diversity restores original writing prompts for new runs.")
    result.add_argument("--writing-seed", type=int, help="Independent writing RNG seed; omitted resolves and records one random seed per run.")
    result.add_argument("--writing-weights", type=_writing_weights,
                        help="JSON object of length/form/organization/protection weight maps; integer weights 0..100, each axis sums to 1..100.")
    result.add_argument("--max-phases", type=int, choices=range(1, 5))
    result.add_argument("--save-folder", type=Path, default=None,
                        help="Output root folder; defaults to runner.save_folder in gen.yaml.")
    result.add_argument("--evolve", action=argparse.BooleanOptionalAction, default=None,
                        help="Override the evolution setting in env_gen config.")
    result.add_argument("--batch-timeout", type=_seconds_or_auto,
                        help="Seconds per batch, including ecosystem creation; auto selects a difficulty/family profile; 0 disables.")
    result.add_argument("--batch-soft-timeout", type=_seconds, help="Seconds before stopping new phases; 0 disables.")
    result.add_argument("--health-url", help="Wait for this provider health endpoint before starting batches.")
    result.add_argument("--resume", nargs="+", type=Path, default=[], help="Resume saved tasks or branch from saved phases.")
    result.add_argument("--p1-auto-diff-binding", action="store_true", default=False,
                        help="Enable host auto-diff binding draft and generated-ID pin guard during Propose.")
    result.add_argument("--p1-propose-compaction", action="store_true", default=False,
                        help="Enable structured sliding-window tool-output compaction and cross-candidate read-only dossier during Propose.")
    result.add_argument("--p1-blind-collision-samples", type=_nonnegative_int, default=None,
                        help="Blind witness rollouts before GradeGen (default: 1 hard, 0 standard; 0 disables).")
    result.add_argument("--p1-contrastive-family", action="store_true", default=False,
                        help="Run QueryGen.gen_contrastive_family() in fresh ScenGen and --resume runs.")
    result.add_argument("--p1-contrastive-family-variants", type=int, choices=range(2, 6), default=3)
    result.add_argument("--p1-readonly-world-pct", type=int, default=0, metavar="PCT",
                        help="Reserve one existing M7 sibling in a stable hash sample of worlds (0-100).")
    result.add_argument("--p1-contrastive-family-concurrency", type=int, default=2,
                        help="Max concurrent sibling variants inside gen_contrastive_family().")
    result.add_argument("--p1-tiered-routing", action="store_true", default=False,
                        help="Route lightweight validator agents (BackwardJudge, ForwardJudge) to non-thinking mode.")
    result.add_argument("--p1-audit-mode", choices=("always",), default=None,
                        help="QueryGen requires an independent Audit for every qualified grader.")
    return result


async def _provider_ready(url: str | None) -> bool:
    """Wait for the configured provider health endpoint before starting a batch."""
    if not url:
        return True
    loop = asyncio.get_running_loop()
    deadline = loop.time() + PROVIDER_WAIT_SECONDS
    while True:
        try:
            await asyncio.to_thread(lambda: urllib.request.urlopen(url, timeout=10).close())
            return True
        except Exception as exc:
            if loop.time() > deadline:
                logger.error("Provider health check %s still failing after %ds: %s", url, PROVIDER_WAIT_SECONDS, exc)
                return False
            logger.warning("Provider health check %s failed (%s); waiting before the next batch", url, exc)
            await asyncio.sleep(30)


def _run_prefix(config_path: Path | None = None) -> str:
    """<date>_<QueryGen design model>_<run id>, without repeating the run's date."""
    date = f"{datetime.fromisoformat(run_record()['started_at']).astimezone():%Y%m%d}"
    config = Gen.load_config(QueryGenConfig, config_path or (CONFIG_FOLDER / "gen.yaml"))
    model = config_models(config)[config.model_alias("design")].rsplit("/", 1)[-1]
    model = re.sub(r"[^A-Za-z0-9._-]+", "-", model).strip(".-") or "model"
    return f"{date}_{model}_{run_id().removeprefix(f'{date}_')}"


def _resolve_prefix(config_path: Path | None = None) -> str:
    if config_path is None:
        return _run_prefix()
    try:
        return _run_prefix(config_path)
    except TypeError:  # Support zero-arg test monkeypatches of _run_prefix
        return _run_prefix()


def _batch_seed(seed: int, index: int) -> int:
    """Stable independent streams: adjacent run seeds must not share batch seeds."""
    digest = hashlib.sha256(f"toolagent-batch-v1:{seed}:{index}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _worker_seed(seed, args, field, ecosystem_name=None):
    """Salt inherited seeds before scheduling, never explicit CLI replay seeds."""
    ecosystem_name = ecosystem_name or getattr(args, "ecosystem_name", None)
    if seed is None or not ecosystem_name or getattr(args, field, None) is not None:
        return seed
    digest = hashlib.sha256(f"toolagent-ecosystem-v1:{field}:{seed}:{ecosystem_name}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _new_batch_folder(index: int, save_folder: Path | None, config_path: Path | None = None) -> Path:
    root = Path(save_folder if save_folder is not None else "tasks").resolve()
    root.mkdir(parents=True, exist_ok=True)
    prefix = _resolve_prefix(config_path)
    name = f"{prefix}_{index:04d}"
    while True:
        folder = root / name
        try:
            folder.mkdir()
            break
        except FileExistsError: # A reused GEN_RUN_ID or a concurrent process cannot overwrite tasks
            name = f"{prefix}_{index:04d}_{uuid4().hex[:8]}"
    merge_run_metadata(folder, batch_id=folder.name, batch_index=index)
    save_status(folder, stage="setup", outcome="running", reason_code="batch_starting")
    return folder


def _scen_overrides(evo_config: EnvGenConfig, args) -> dict:
    return {"environment_config_path": evo_config.environment_config_path,
            "sketch_folder": evo_config.sketch_folder,
            "ecosystem_config_path": evo_config.ecosystem_config_path,
            **{field: value for field, value in (
                ("difficulty_tier", getattr(args, "difficulty_tier", None)),
                ("seed", getattr(args, "seed", None)),
                ("max_phases", getattr(args, "max_phases", None)),
                ("ecosystem_name", getattr(args, "ecosystem_name", None)),
                ("goal_diversity_enabled", getattr(args, "goal_diversity_enabled", None)),
                ("goal_weights", getattr(args, "goal_weights", None)),
                ("writing_diversity_enabled", getattr(args, "writing_diversity_enabled", None)),
                ("writing_seed", getattr(args, "writing_seed", None)),
                ("writing_weights", getattr(args, "writing_weights", None)),
            ) if value is not None}}


def _describe_configs(record: dict, *configs) -> None:
    record["configs"] = {type(config).__name__: asdict(config) for config in configs}
    record["models"] = config_models(*configs)


def _save_failure_status(folder: Path, reason: str, error: BaseException, *, stage: str = "setup") -> dict:
    """Retain business failure detail, but never mistake interrupted cleanup for failure."""
    try:
        path = folder / "status.json"
        status = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        interrupted = isinstance(error, _INTERRUPTS)
        if interrupted or status.get("outcome") not in {"failed", "blocked", "partial", "interrupted"}:
            outcome = "interrupted" if interrupted else "blocked" if isinstance(error, NoYield) else "failed"
            save_status(folder, stage=status.get("stage", stage), outcome=outcome,
                        reason_code=reason, error=f"{type(error).__name__}: {error}")
        return status
    except Exception:
        logger.exception("Could not save failure status in %s; preserving the primary exception", folder)
        return {}


def _shutdown(gen) -> None:
    shutdown = getattr(getattr(gen, "tool_manager", None), "shutdown", None)
    if shutdown is not None:
        try:
            shutdown()
        except Exception:
            logger.exception("Could not close generation tool manager")


async def _generate(index: int, evo_config: EnvGenConfig, args, create_ecosystem=None,
                    extend_ecosystem=None) -> tuple[Path | None, Exception | None]:
    """One batch reads the current shared environments and freezes its own copies."""
    config_path = _config_path(args)
    runner_config = _runner_settings(args)
    try:
        folder = _new_batch_folder(index, runner_config.save_folder, config_path)
    except Exception as exc:
        logger.exception("Batch %d folder could not be created", index)
        return None, exc
    logger.info("Starting batch %d in %s", index, folder)
    generation_error, gen = None, None
    with recorded("scengen", record_path=folder / "run.json") as record:
        try:
            scen_config = Gen.load_config(ScenGenConfig, config_path,
                **_scen_overrides(evo_config, args), log_folder=folder / "logs" / "ScenGen")
            if scen_config.seed is not None:
                scen_config = replace(scen_config, seed=_batch_seed(
                    _worker_seed(scen_config.seed, args, "seed", scen_config.ecosystem_name), index))
            if schedules := getattr(args, "_goal_schedules", None):
                scen_config = replace(scen_config, goal_schedule=schedules[index])
            if schedules := getattr(args, "_writing_schedules", None):
                schedule = schedules[index]
                scen_config = replace(scen_config, writing_seed=schedule["seed"], writing_schedule=schedule)
            query_config, grade_config = _task_configs(
                args, folder, evo_config.environment_config_path, scen_config.difficulty_tier,
            )
            _describe_configs(record, scen_config, query_config, grade_config, evo_config)
            record["seed"] = scen_config.seed
            timed_out = False
            batch_timeout, batch_soft_timeout = _resolve_batch_timeouts(
                args, runner_config, difficulty_tier=scen_config.difficulty_tier,
            )
            record["timeouts"] = {"batch_timeout": batch_timeout, "batch_soft_timeout": batch_soft_timeout}
            try:
                async with _batch_deadlines(batch_timeout, batch_soft_timeout) as limit:
                    if create_ecosystem is not None:
                        logger.info("Creating a new ecosystem for batch %d", index)
                        try:
                            spec = await create_ecosystem(scen_config)
                        except HandoffValidationError as exc:
                            if scen_config.ecosystem_name is not None:
                                raise # Explicit scope must never silently change.
                            record["ecosystem_fallback"] = {"failed_ecosystem": exc.ecosystem,
                                "handoff_audit": exc.audit, "reason": str(exc)}
                            logger.warning("New ecosystem %s remains unvalidated; selecting an existing validated ecosystem",
                                           exc.ecosystem)
                        else:
                            scen_config = replace(scen_config, ecosystem_name=spec["name"])
                            record["created_ecosystem"] = spec["name"]
                            record["configs"]["ScenGenConfig"] = asdict(scen_config)
                    elif extend_ecosystem is not None:
                        prepared = await extend_ecosystem(scen_config)
                        if prepared is not None:
                            spec, added = prepared
                            scen_config = replace(scen_config, ecosystem_name=spec["name"])
                            record["reused_ecosystem"] = spec["name"]
                            record["ecosystem_extension"] = {
                                "outcome": "extended" if added else "unchanged", "added_environments": added,
                            }
                            record["configs"]["ScenGenConfig"] = asdict(scen_config)
                    gen = ScenGen(scen_config, query_gen_config=query_config,
                        grade_gen_config=grade_config, batch_folder=folder)
                    await gen.gen()
                    if "ecosystem_fallback" in record:
                        record["ecosystem_fallback"]["selected_ecosystem"] = gen.ecosystem["name"]
            except TimeoutError:
                if not limit.expired():
                    raise # Not the batch limit: an ordinary generation failure
                # ScenGen already finalized the committed phases; they still count
                timed_out = True
                logger.warning("Batch %d hit --batch-timeout; keeping its committed phases", index)
            summary = getattr(gen, "last_batch_summary", None) or {}
            for key in ("lifecycles_completed", "valid_tasks", "qualified_graders", "exportable_tasks"):
                record[key] = summary.get(key, 0)
            if "contrastive_family" in summary:
                record["contrastive_family"] = summary["contrastive_family"]
            chains = summary.get("chains") or []
            chain_error = summary.get("error") or next(
                (chain.get("error") or f"chain {chain.get('id', '?')} returned failed"
                 for chain in chains if chain.get("error") or chain.get("outcome") == "failed"),
                None,
            )
            if chain_error and not timed_out:
                generation_error = RuntimeError(f"ScenGen returned a failed chain: {chain_error}")
                record.update(error_type=type(generation_error).__name__, error_message=str(generation_error)[:500])
                _save_failure_status(folder, "chain_failed", generation_error, stage="query")
            record["generation_outcome"] = "completed" if record["valid_tasks"] else "failed"
            if generation_error:
                record["generation_outcome"] = "failed"
            elif timed_out:
                record["generation_outcome"] = "timeout"
                save_status(folder, stage="done", outcome="partial" if record["valid_tasks"] else "failed",
                            reason_code="batch_timeout", error=f"TimeoutError: over {batch_timeout:.0f}s")
            elif unfinished := next((chain.get("outcome") for chain in chains
                                     if chain.get("outcome") in {"blocked", "incomplete"}), None):
                record["generation_outcome"] = unfinished
            if not record["valid_tasks"] and generation_error is None:
                generation_error = NoYield("batch timed out without a valid task" if timed_out
                                           else "batch produced no valid tasks")
                if not timed_out:
                    record["generation_outcome"] = "blocked"
                    _save_failure_status(folder, "no_valid_tasks", generation_error)
            logger.info("Batch %d ended | valid tasks %d | qualified graders %d", index,
                        record["valid_tasks"], record["qualified_graders"])
        except _INTERRUPTS as exc:
            record["generation_outcome"] = "interrupted"
            _save_failure_status(folder, "batch_interrupted", exc)
            raise
        except Exception as exc:
            generation_error = exc
            record.update(generation_outcome="failed", error_type=type(exc).__name__,
                          error_message=str(exc)[:500])
            _save_failure_status(folder, "batch_initialization_or_plan_failed", exc)
            logger.exception("Batch %d generation failed", index)
        finally:
            summary = getattr(gen, "last_batch_summary", None) or {}
            for key in ("lifecycles_completed", "valid_tasks", "qualified_graders", "exportable_tasks"):
                if key not in record and key in summary:
                    record[key] = summary[key]
            if "contrastive_family" not in record and "contrastive_family" in summary:
                record["contrastive_family"] = summary["contrastive_family"]
            _shutdown(gen)
            # `stage` identifies the provenance invocation; retain the actual pipeline position separately.
            try:
                record["pipeline_stage"] = json.loads((folder / "status.json").read_text())["stage"]
            except (OSError, ValueError, KeyError):
                logger.warning("Could not read the final pipeline stage for batch %d", index)
        record["outcome"] = ("blocked" if isinstance(generation_error, NoYield) and not timed_out else
                             "failed" if generation_error else "partial"
                             if record["generation_outcome"] in {"blocked", "incomplete", "timeout"} else "completed")
    return folder, generation_error


async def _evolve(index: int, folder: Path, evo_config: EnvGenConfig, args) -> Exception | None:
    """Failed generations are evidence too; the outcome is recorded apart from generation."""
    if not evo_config.evolve:
        refusals, scan = {}, {"tool_refusals_status": "scanned"}
        try:
            packet = tool_refusal_report(folder)
            unavailable = {path for path, rows in packet.items() if rows is None}
            if unavailable: # Check all paths before a report-budget break can hide a later gap.
                scan = {"tool_refusals_status": "failed", "tool_refusals_error": "Refusal scan failed."}
            for path, rows in packet.items():
                # The producer owns redaction and counts; display strings are not report records.
                if not rows:
                    continue
                candidate = {**refusals, path: "\n".join(rows[:12])}
                over_budget = len(json.dumps(candidate, ensure_ascii=False)) > 16000
                if (len(rows) > 12 or over_budget) and scan["tool_refusals_status"] != "failed":
                    scan["tool_refusals_status"] = "truncated"
                if over_budget:
                    break
                refusals = candidate
        except Exception:
            scan = {"tool_refusals_status": "failed", "tool_refusals_error": "Refusal scan failed."}
        merge_run_metadata(folder, tool_refusals=refusals, **scan,
                           remove=("tool_refusals_error",) if "tool_refusals_error" not in scan else (),
                           evolution={"outcome": "disabled", "changed_environments": []})
        return None
    try:
        result = await EnvGen.for_evolution(replace(evo_config, log_folder=folder / "logs" / "environments")).evolve(folder)
    except Exception as exc:
        # Publish mode may already have saved finished actions transactionally; keep them.
        merge_run_metadata(folder, evolution={**(read_run_metadata(folder).get("evolution") or {}), "outcome": "failed",
                                              "reason": str(exc)[:500], "error_type": type(exc).__name__})
        logger.exception("Batch %d environment evolution failed", index)
        return exc
    record, matcher, matching_error = asdict(result), None, None
    requests = [item for item in (record.get("actions") or [record])
                if item.get("action") == "request" and item.get("outcome") in {"published", "unchanged"}]
    for item in requests:
        validation = item.setdefault("validation", {})
        try:
            matcher = matcher or EcoGen(Gen.load_config(
                EcoGenConfig, _eco_config_path(args),
                env_gen_config_path=_env_config_path(args),
                environment_config_path=evo_config.environment_config_path,
                sketch_folder=evo_config.sketch_folder,
                ecosystem_config_path=evo_config.ecosystem_config_path,
                log_folder=folder / "logs" / "ecosystem"))
            for env in item.get("changed_environments", []):
                bindings = await matcher.bind([env])
                validation.update(ecosystems=bindings["bindings"][env], ecosystem_bound=True)
        except Exception as exc:
            validation.update(ecosystem_bound=False, ecosystem_error=str(exc)[:500])
            matching_error = matching_error or exc
            logger.exception("Batch %d ecosystem matching failed", index)
    if record.get("action") == "request" and requests: # A single action is mirrored at the top level
        record["validation"] = requests[0]["validation"]
    # Publish mode already saved it transactionally; this also covers read-only modes.
    merge_run_metadata(folder, evolution=record)
    if matching_error:
        return matching_error
    return RuntimeError(result.reason or "Environment evolution failed") if result.outcome in {"failed", "incomplete"} else None


def _check_registry_paths(registry_path) -> None:
    """A checkout copied with another checkout's absolute env paths would silently run that checkout's envs."""
    root = CONFIG_FOLDER.parents[1]
    registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    outside = sorted(env for env, entry in registry.items() if isinstance(entry, dict) and "path" in entry
                     and not Path(entry["path"]).resolve().is_relative_to(root))
    if outside:
        raise ValueError(f"{registry_path} points outside {root} for {outside}; use paths relative to the checkout")


async def run_scengen(args) -> None:
    """Generate batches in a rolling pool; finished lifecycles evolve outside it."""
    config_path = _config_path(args)
    env_config_path = _env_config_path(args)
    eco_config_path = _eco_config_path(args)
    runner_config = _runner_settings(args)
    batches, pool = runner_config.num_batches, runner_config.concurrency
    probability = 0 if args.ecosystem_name else runner_config.ecosystem_probability
    overrides = {field: getattr(args, field) for field in (
        "environment_config_path", "ecosystem_config_path", "evolve",
    ) if getattr(args, field) is not None}
    evo_config = Gen.load_config(EnvGenConfig, env_config_path, **overrides)
    goal_config = Gen.load_config(ScenGenConfig, config_path, **_scen_overrides(evo_config, args))
    if probability and goal_config.ecosystem_name:
        raise ValueError("--ecosystem-probability cannot be combined with a fixed ecosystem_name.")
    goal_seed = _worker_seed(goal_config.seed, args, "seed", goal_config.ecosystem_name)
    if goal_seed is None:
        goal_seed = random.SystemRandom().randrange(2**63)
    goals = allocate_goals(batches, goal_config.goal_weights, goal_seed, enabled=goal_config.goal_diversity_enabled)
    args._goal_schedules = [{"enabled": goal_config.goal_diversity_enabled, "goal_kind": kind,
        "seed": goal_seed, "index": index, "count": batches, "weights": dict(goal_config.goal_weights),
        "policy": "opening_phase"} for index, kind in enumerate(goals)]
    writing_seed = _worker_seed(goal_config.writing_seed, args, "writing_seed", goal_config.ecosystem_name)
    if writing_seed is None:
        writing_seed = random.SystemRandom().randrange(2**63)
    args._writing_schedules = opening_writing_schedules(
        batches, goal_config.writing_weights, writing_seed, enabled=goal_config.writing_diversity_enabled,
    )
    # A previous process may have stopped mid-publication; restore before any library load.
    recover_pending_publication(evo_config.environment_config_path, tool_folder=evo_config.tool_folder)
    _check_registry_paths(evo_config.environment_config_path)
    # Each batch freezes the envs it loaded, so a publication never changes a running lifecycle
    slots, env_locks = asyncio.Semaphore(pool), {}
    ecosystem_lock = asyncio.Lock()

    def ecosystem_config(scen_config):
        overrides = ({"enable_envs_extension": args.enable_envs_extension}
                     if args.enable_envs_extension is not None else {})
        config = Gen.load_config(
            EcoGenConfig, eco_config_path,
            env_gen_config_path=env_config_path,
            environment_config_path=scen_config.environment_config_path,
            ecosystem_config_path=scen_config.ecosystem_config_path,
            sketch_folder=scen_config.sketch_folder,
            **overrides,
        )
        return replace(config, max_ecosystem_envs=min(
            config.max_ecosystem_envs, scen_config.max_ecosystem_envs))

    async def require_workflow_grade(generator, spec):
        if not spec.get("workflow"):
            return
        # 建好成员只说明可运行；进入任务生成前才需要这份源码对应的协作评分。
        saved = load_ecosystems(generator.config.ecosystem_config_path)[spec["name"]]
        receipt = saved.get("workflow_grade", {})
        if (receipt.get("contract_hash") == handoff_fingerprint(saved)
                and set(receipt["source_hashes"]) == set(saved["environments"])
                and receipt["source_hashes"] == await asyncio.to_thread(generator._library_hashes, saved["environments"])):
            if receipt["passed"]:
                return
            raise RuntimeError(f"Workflow Grade failed for {spec['name']}: {receipt.get('artifact', '')}")
        grade = await generator.grade(name=saved["name"])
        if grade["status"] != "passed":
            raise RuntimeError(f"Workflow Grade {grade['status']} for {spec['name']}: {grade.get('artifact', '')}")

    async def create_ecosystem(scen_config):
        # Each design sees earlier saved briefs and uses the batch's resolved library.
        async with ecosystem_lock:
            generator = EcoGen(ecosystem_config(scen_config))
            spec = await generator.gen()
            await require_workflow_grade(generator, spec)
            return spec

    async def extend_ecosystem(scen_config):
        config = ecosystem_config(scen_config)
        if not config.enable_envs_extension and not scen_config.ecosystem_name:
            return None
        async with ecosystem_lock:
            registry = load_ecosystems(config.ecosystem_config_path)
            requested = registry.get(scen_config.ecosystem_name, {})
            if requested.get("workflow") and len(requested["environments"]) > config.max_ecosystem_envs:
                raise ValueError(f"Ecosystem {requested['name']!r} exceeds the scenario member cap")
            if not config.enable_envs_extension:
                if requested.get("workflow"):
                    await require_workflow_grade(EcoGen(config), requested)
                return None
            generator = EcoGen(config)
            if requested.get("workflow"):
                # 指名的生态先完成扩员，再验收最终版本，避免扩员前后各评一次。
                spec = requested
            else:
                admitted, _ = await asyncio.to_thread(generator._admit)
                hashes = await asyncio.to_thread(generator._library_hashes, admitted)
                spec, _ = EcoGen.select(
                    registry, admitted, max_envs=config.max_ecosystem_envs,
                    name=scen_config.ecosystem_name,
                    rng=random.Random(f"ecosystem:{scen_config.seed}" if scen_config.seed is not None else None),
                    source_hashes=hashes,
                )
            logger.info("Reusing ecosystem %s (%d environments); Design will assess extension",
                        spec["name"], len(spec["environments"]))
            prepared = await generator.gen(name=spec["name"])
            await require_workflow_grade(generator, prepared)
            return prepared, sorted(set(prepared["environments"]) - set(spec["environments"]))

    base_seed = args.seed
    selection_rng = random.Random(f"new-ecosystem:{base_seed}" if base_seed is not None else None)
    create_new = [selection_rng.random() < probability for _ in range(batches)]
    # Set by an interrupt or an unreachable provider: running batches finish, no new one starts
    halted, provider_down = asyncio.Event(), asyncio.Event()
    no_yield = 0

    async def generate_and_evolve(index: int) -> Exception | None:
        nonlocal no_yield
        LOG_BATCH.set(f"b{index:04d}")
        async with slots:
            if not halted.is_set() and not await _provider_ready(runner_config.health_url):
                provider_down.set()
                halted.set()
            if halted.is_set():
                return None
            try:
                if create_new[index]:
                    folder, generation_error = await _generate(index, evo_config, args, create_ecosystem)
                else:
                    folder, generation_error = await _generate(index, evo_config, args,
                                                               extend_ecosystem=extend_ecosystem)
            except _INTERRUPTS:
                halted.set()
                raise
        if isinstance(generation_error, NoYield):
            no_yield += 1
        if folder is None:
            return generation_error
        try:
            if not evo_config.evolve:
                await _evolve(index, folder, evo_config, args)
                return generation_error
            # Lifecycles on other envs evolve meanwhile; one env's critiques and edits stay one at a time
            async with contextlib.AsyncExitStack() as held:
                shared = set(json.loads(Path(evo_config.environment_config_path).read_text(encoding="utf-8")))
                for env in sorted(path.stem for path in (folder / "envs").glob("*.py") if path.stem in shared):
                    await held.enter_async_context(env_locks.setdefault(env, asyncio.Lock()))
                evolution_error = await _evolve(index, folder, evo_config, args)
            # An evolution failure is a run failure even behind a batch without a valid task
            return evolution_error or generation_error
        except _INTERRUPTS as exc:
            halted.set()
            try:
                merge_run_metadata(folder, evolution={**(read_run_metadata(folder).get("evolution") or {}),
                    "outcome": "interrupted", "reason": str(exc)[:500], "error_type": type(exc).__name__})
            except Exception:
                logger.exception("Could not record interrupted environment evolution in %s", folder)
            raise

    results = await asyncio.gather(*(generate_and_evolve(index) for index in range(batches)), return_exceptions=True)
    # Interrupts let the other batches record their own outcome, then stop the run.
    if interrupt := next((item for item in results if isinstance(item, _INTERRUPTS)), None):
        raise interrupt
    failures = [(index, error) for index, error in enumerate(results) if error]
    for index, error in failures:
        logger.warning("Batch %d: %s: %s", index, type(error).__name__, error)
    hard = [(index, error) for index, error in failures if not isinstance(error, NoYield)]
    logger.info("Run ended | %d batches | %d without a valid task | %d failed", batches, no_yield, len(hard))
    if provider_down.is_set():
        raise RuntimeError("Provider unreachable: stopped starting batches.")
    # A batch without a valid task is a yield outcome; a run where none yields is a failure
    if bad := hard or (failures if len(failures) == batches else []):
        raise RuntimeError(f"{len(bad)}/{batches} batch(es) failed generation or evolution.") from bad[-1][1]


def _save_resume_status(folder: Path, record: dict, reason: str, *, error: str | None = None) -> None:
    save_status(folder, stage="done", outcome=record["outcome"], reason_code=reason, error=error)
    if "contrastive_family" in record:
        path = folder / "status.json"
        status = json.loads(path.read_text())
        atomic_write(path, {**status, **{key: record[key] for key in
            ("contrastive_family", "valid_tasks", "qualified_graders", "generation_outcome")}})


async def _resume_generation(gen: QueryGen, path: Path, folder: Path, record: dict, *, family_enabled: bool) -> None:
    if family_enabled:
        result = await gen.gen_contrastive_family(ckpt_path=path, family_folder=folder)
        summary = family_summary(result)
        outcome, status, reason = family_outcome(summary)
        record.update(contrastive_family=summary, valid_tasks=summary["valid_tasks"],
                      qualified_graders=summary["qualified_graders"], generation_outcome=outcome)
        record["outcome"] = status
        _save_resume_status(folder, record, reason)
        if not summary["valid_tasks"]:
            raise NoYield("No contrastive family variant produced a valid task.")
        return

    context = await gen.gen(ckpt_path=path)
    valid = [t.best_task for t in getattr(context, "turns", ())
             if t.best_task and t.best_task.validity_status == "valid"]
    record.update(valid_tasks=len(valid), generation_outcome=context.outcome,
                  qualified_graders=sum(getattr(t, "grade_trustworthy", None) is True for t in valid))
    if (context.error or context.outcome == "failed"
        or (context.outcome in {"blocked", "incomplete"} and not valid)):
        raise RuntimeError(f"QueryGen returned outcome={context.outcome}: "
                           f"{context.error or 'no valid committed task'}")
    record["outcome"] = "completed" if context.outcome == "succeeded" else "partial"


def _record_resume_timeout(folder: Path, record: dict, batch_timeout: float, *, family_enabled: bool) -> None:
    """The cancelled coroutine could not return its context; count only persisted work."""
    valid_tasks = qualified = 0
    if family_enabled and (folder / "family.json").is_file():
        summary = json.loads((folder / "family.json").read_text())
        record["contrastive_family"] = summary
        valid_tasks, qualified = summary["valid_tasks"], summary["qualified_graders"]
    elif not family_enabled and (folder / "lifecycle.json").is_file():
        saved = load_query_sample(folder)
        valid = [t["best_task"] for sc in saved["scenarios"] for t in sc["turns"]
                 if t["best_task"]["validity_status"] == "valid"]
        valid_tasks, qualified = len(valid), sum(t.get("grade_trustworthy") is True for t in valid)
    record.update(generation_outcome="timeout", valid_tasks=valid_tasks, qualified_graders=qualified,
                  outcome="partial" if valid_tasks else "failed")
    _save_resume_status(folder, record, "batch_timeout", error=f"TimeoutError: over {batch_timeout:.0f}s")
    if not valid_tasks:
        raise NoYield("batch timed out without a valid task")


async def run_querygen(args) -> None:
    """Resume against saved environment bindings; each branch owns a direct task folder."""
    config_path = _config_path(args)
    runner_config = _runner_settings(args)
    base_scen = Gen.load_config(ScenGenConfig, config_path)
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_QUERYGEN_RUNS)
    failures = []

    async def run_one(index: int, ckpt_path: str) -> None:
        async with semaphore:
            # Preload only artifact data, before constructing any generator or manager.
            # Whole tasks retain their folder; phase selection and raw samples branch.
            path = Path(ckpt_path).resolve()
            whole_folder = path if path.is_dir() else path.parent
            difficulty_tier = getattr(args, "difficulty_tier", None) or _resume_tier(path, base_scen.difficulty_tier)
            family_enabled = bool(getattr(args, "p1_contrastive_family", False))
            resume_in_place = (not family_enabled and (whole_folder / "lifecycle.json").is_file()
                               and (path.is_dir() or path.name == "lifecycle.json"))
            folder = whole_folder if resume_in_place else _new_batch_folder(index, runner_config.save_folder, config_path)
            gen = seed_gen = None
            with recorded("querygen", record_path=folder / "run.json", checkpoint=str(path),
                          batch_id=folder.name) as record:
                try:
                    checkpoint = load_query_sample(path)
                    query_config, grade_config = _task_configs(
                        args, folder, checkpoint["environment_config_path"], difficulty_tier,
                    )
                    pending = (checkpoint.get("qualification_checkpoint") or {}).get("metadata", {})
                    if getattr(args, "p1_blind_collision_samples", None) is None and "blind_collision_samples" in pending:
                        query_config = replace(query_config, blind_collision_samples=pending["blind_collision_samples"])
                    needs_seed = not family_enabled and any(
                        set(phase["envs"]) - set(scenario["state"])
                        for scenario in checkpoint.get("scenarios", [])
                        for phase in scenario.get("phases", [])[1:]
                    )
                    if needs_seed:
                        seed_config = Gen.load_config(ScenGenConfig, config_path,
                            ecosystem_name=None, environment_config_path=checkpoint["environment_config_path"],
                            difficulty_tier=difficulty_tier, log_folder=folder / "logs" / "ScenGen")
                        seed_gen = ScenGen(seed_config, query_gen_config=query_config,
                                           grade_gen_config=grade_config, batch_folder=folder)
                        gen = seed_gen.query_gen
                        gen.batch_folder = folder
                        _describe_configs(record, seed_config, query_config, grade_config)
                    else:
                        gen = QueryGen(query_config, grade_config, batch_folder=folder)
                        _describe_configs(record, query_config, grade_config)
                    batch_timeout, batch_soft_timeout = _resolve_batch_timeouts(
                        args, runner_config, difficulty_tier=difficulty_tier,
                    )
                    record["timeouts"] = {"batch_timeout": batch_timeout, "batch_soft_timeout": batch_soft_timeout}
                    try:
                        async with _batch_deadlines(batch_timeout, batch_soft_timeout) as limit:
                            try:
                                await _resume_generation(gen, path, folder, record, family_enabled=family_enabled)
                            finally:
                                if seed_gen is not None:
                                    primary_error = sys.exc_info()[1]
                                    try:
                                        try:
                                            await seed_gen.dump_pending_logs()
                                        finally:
                                            seed_gen.context_manager.close_session(checkpoint["id"])
                                    except BaseException:
                                        if primary_error is None:
                                            raise
                                        logger.exception("Resumed Seed cleanup failed; preserving the pipeline error.")
                    except TimeoutError:
                        if not limit.expired():
                            raise
                        _record_resume_timeout(folder, record, batch_timeout, family_enabled=family_enabled)
                except _INTERRUPTS as exc:
                    record["generation_outcome"] = "interrupted"
                    _save_failure_status(folder, "resume_interrupted", exc, stage="query")
                    raise
                except Exception as exc:
                    failures.append((index, exc))
                    record.setdefault("generation_outcome", "failed")
                    record.update(outcome="failed", error_type=type(exc).__name__, error_message=str(exc)[:500])
                    _save_failure_status(folder, "resume_failed", exc, stage="query")
                    logger.exception("Resume %d failed", index)
                finally:
                    _shutdown(seed_gen or gen)

    await asyncio.gather(*(run_one(i, path) for i, path in enumerate(args.resume)))
    if failures:
        raise RuntimeError(f"{len(failures)}/{len(args.resume)} QueryGen run(s) failed.") from failures[-1][1]


async def main(args):
    shared = Gen.load_config(GenConfig, _config_path(args))
    apply_logging_level(shared.logging_level)
    pct = getattr(args, "p1_readonly_world_pct", 0)
    if not 0 <= pct <= 100 or (pct and not getattr(args, "p1_contrastive_family", False)):
        raise ValueError("--p1-readonly-world-pct requires --p1-contrastive-family and a value from 0 to 100")
    # Concurrent run records restore this handler, so SIGTERM always exits through their finally.
    signal.signal(signal.SIGTERM, terminate)
    generation_startup("querygen" if args.resume else "scengen")
    try:
        if args.resume:
            await run_querygen(args)
        else:
            await run_scengen(args)
    finally:
        try:
            await litellm.close_litellm_async_clients()
        except Exception:
            logger.exception("Could not close LiteLLM async clients")


if __name__ == "__main__":
    asyncio.run(main(parser().parse_args()))
