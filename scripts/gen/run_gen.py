"""Generate flat task folders; optional EnvGen evolution updates the configured shared library."""
import argparse
import asyncio
import contextlib
import json
import logging
import os
import re
import signal
import sys
import time
import urllib.request
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.data.task_bundle import save_status
from src.gen import BATCH_SOFT_DEADLINE, LOG_BATCH, Gen, GenConfig, RunnerConfig, apply_logging_level
from src.gen.eco_gen import EcoGen, EcoGenConfig, prepare_ecosystem
from src.gen.env_gen import EnvGen, EnvGenConfig, recover_pending_publication
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.utils.provenance import config_models, recorded, run_id, run_record, terminate
from src.utils.query_sample import load_query_sample
from src.utils.run_metadata import atomic_write, inspect_run_metadata, merge_run_metadata, read_run_metadata

logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).resolve().parents[2] / "configs" / "gen" / "run.yaml"
MAX_CONCURRENT_QUERYGEN_RUNS = 1
_INTERRUPTS = (KeyboardInterrupt, SystemExit, asyncio.CancelledError)
# Longest wait for an unreachable provider before no more batches are started
PROVIDER_WAIT_SECONDS = 1800


class NoYield(RuntimeError):
    """A batch that ran to its end without a valid task: a yield outcome, not a run failure."""


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--config", type=Path, default=CONFIG_PATH,
                        help="Path to generation run.yaml (default: configs/gen/run.yaml).")
    action = result.add_mutually_exclusive_group()
    action.add_argument("--resume", nargs="+", type=Path, default=[],
                        help="Resume saved tasks or branch from saved phases.")
    action.add_argument("--inspect", nargs="+", type=Path, default=[],
                        help="Read batch finalization evidence without modifying or resuming work.")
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


def _run_prefix(config_path: Path, run_identifier: str | None = None) -> str:
    """<date>_<QueryGen design model>_<run id>, without repeating the run's date."""
    config = Gen.load_config(QueryGenConfig, config_path)
    identifier = run_identifier if run_identifier is not None else config.run_id
    date = f"{datetime.fromisoformat(run_record(identifier)['started_at']).astimezone():%Y%m%d}"
    model = config_models(config)[config.model_alias("design")].rsplit("/", 1)[-1]
    model = re.sub(r"[^A-Za-z0-9._-]+", "-", model).strip(".-") or "model"
    return f"{date}_{model}_{run_id(identifier).removeprefix(f'{date}_')}"


def _new_batch_folder(index: int, save_folder: Path, config_path: Path, run_identifier: str | None = None) -> Path:
    root = Path(save_folder).resolve()
    root.mkdir(parents=True, exist_ok=True)
    prefix = _run_prefix(config_path, run_identifier)
    name = f"{prefix}_{index:04d}"
    while True:
        folder = root / name
        try:
            folder.mkdir()
            break
        except FileExistsError: # A reused run_id or a concurrent process cannot overwrite tasks
            name = f"{prefix}_{index:04d}_{uuid4().hex[:8]}"
    merge_run_metadata(folder, batch_id=folder.name, batch_index=index, run_id=run_id(run_identifier))
    save_status(folder, stage="setup", outcome="running", reason_code="batch_starting")
    return folder


def _library_overrides(evo_config: EnvGenConfig) -> dict:
    return {
        "environment_config_path": evo_config.environment_config_path,
        "sketch_folder": evo_config.sketch_folder,
        "ecosystem_config_path": evo_config.ecosystem_config_path,
    }


def _describe_configs(record: dict, *configs) -> None:
    record["configs"] = {type(config).__name__: asdict(config) for config in configs}
    record["models"] = config_models(*configs)


def _record_generation_usage(record: dict, gen) -> None:
    """Count each generation logger once; include failed/discarded spend, not unknown token estimates."""
    query = getattr(gen, "query_gen", gen)
    stages = (gen, query, getattr(query, "grade_gen", None))
    totals, seen = {}, set()
    for stage in stages:
        stage_logger = getattr(stage, "logger", None)
        if stage_logger is None or id(stage_logger) in seen or not callable(getattr(stage_logger, "usage_totals", None)):
            continue
        seen.add(id(stage_logger))
        for key, value in stage_logger.usage_totals().items():
            totals[key] = totals.get(key, 0) + value
    if not seen:
        return
    qualified = record.get("qualified_graders", 0)
    totals["metered_sdk_requests"] = totals.pop("requests", 0)
    totals["scope"] = "generation_agents"
    totals["prompt_tokens_per_qualified_phase"] = totals["prompt_tokens"] / qualified if qualified else None
    totals["completion_tokens_per_qualified_phase"] = totals["completion_tokens"] / qualified if qualified else None
    record["usage"] = totals


def _save_failure_status(folder: Path, reason: str, error: BaseException, *, stage: str = "setup") -> dict:
    """Retain business failure detail, but never mistake interrupted cleanup for failure."""
    try:
        path = folder / "status.json"
        status = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        interrupted = isinstance(error, _INTERRUPTS)
        if interrupted or status.get("outcome") not in {"failed", "blocked", "partial", "interrupted"}:
            save_status(folder, stage=status.get("stage", stage), outcome="interrupted" if interrupted else "failed",
                        reason_code=reason, error=f"{type(error).__name__}: {error}")
        return status
    except Exception:
        logger.exception("Could not save failure status in %s; preserving the primary exception", folder)
        return {}


def _record_failure(record: dict, folder: Path, reason: str, exc: BaseException, *,
                    stage: str = "setup", outcome_key: str = "generation_outcome") -> None:
    record.update(error_type=type(exc).__name__, error_message=str(exc)[:500])
    if isinstance(exc, _INTERRUPTS):
        record.update(outcome="interrupted", generation_outcome="interrupted", reason_code=reason)
    else:
        record[outcome_key] = "failed"
    status = _save_failure_status(folder, reason, exc, stage=stage)
    if isinstance(exc, _INTERRUPTS) and status.get("phases"):
        record["valid_tasks"] = sum(phase.get("status") == "done" for phase in status["phases"])
        record["qualified_graders"] = sum(phase.get("qualified") is True for phase in status["phases"])


@contextlib.contextmanager
def _batch_record(stage: str, folder: Path, **fields):
    """Let provenance finish first, then reconcile the interrupted status with that receipt."""
    record = {}
    try:
        with recorded(stage, record_path=folder / "run.json", stage_elapsed_seconds={}, **fields) as record:
            yield record
    finally:
        if record.get("outcome") == "interrupted":
            try:
                saved = read_run_metadata(folder)
                path = folder / "status.json"
                status = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
                status.update(outcome="interrupted", reason_code=record.get("reason_code", "batch_interrupted"),
                              error_type=record.get("error_type", ""), error_message=record.get("error_message", ""))
                if saved.get("outcome") == "interrupted" and saved.get("finished_at"):
                    status["finished_at"] = saved["finished_at"]
                atomic_write(path, status)
            except Exception:
                logger.exception("Could not reconcile interrupted status in %s", folder)


@contextlib.contextmanager
def _elapsed(record: dict, stage: str):
    """Elapsed boundary time, including awaits; not summed agent or provider work."""
    started = time.monotonic()
    try:
        yield
    finally:
        record.setdefault("stage_elapsed_seconds", {})[stage] = time.monotonic() - started


async def _run_workers(worker, items):
    """Cancel sibling stage calls on interruption, then let their existing cleanup finish."""
    interrupt = None

    async def run(item):
        nonlocal interrupt
        try:
            return await worker(item)
        except _INTERRUPTS as exc:
            if interrupt is None:
                interrupt = exc
                current = asyncio.current_task()
                for task in tasks:
                    if task is not current and not task.done() and not task.cancelling():
                        task.cancel()
            return exc
        except Exception as exc:
            return exc

    tasks = [asyncio.create_task(run(item)) for item in items]
    try:
        results = await asyncio.gather(*tasks, return_exceptions=True)
    except BaseException:
        for task in tasks:
            if not task.done() and not task.cancelling():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    if interrupt is not None:
        raise interrupt
    return results


def _shutdown(gen) -> None:
    shutdown = getattr(getattr(gen, "tool_manager", None), "shutdown", None)
    if shutdown is not None:
        try:
            shutdown()
        except Exception:
            logger.exception("Could not close generation tool manager")


def _apply_batch_summary(folder: Path, record: dict, gen, timed_out: bool, batch_timeout: float | None) -> Exception | None:
    summary = getattr(gen, "last_batch_summary", None) or {}
    for key in ("lifecycles_completed", "valid_tasks", "qualified_graders"):
        record[key] = summary.get(key, 0)
    chains = summary.get("chains") or []
    chain_error = summary.get("error") or next(
        (chain.get("error") or f"chain {chain.get('id', '?')} returned failed"
         for chain in chains if chain.get("error") or chain.get("outcome") == "failed"),
        None,
    )
    valid = record["valid_tasks"]
    if chain_error and not timed_out:
        error = RuntimeError(f"ScenGen returned a failed chain: {chain_error}")
        record.update(generation_outcome="failed", error_type=type(error).__name__, error_message=str(error)[:500])
        _save_failure_status(folder, "chain_failed", error, stage="query")
        return error
    if timed_out:
        record["generation_outcome"] = "timeout"
        save_status(folder, stage="done", outcome="partial" if valid else "failed",
                    reason_code="batch_timeout", error=f"TimeoutError: over {batch_timeout:.0f}s")
        return None if valid else NoYield("batch timed out without a valid task")
    unfinished = next((chain.get("outcome") for chain in chains if chain.get("outcome") in {"blocked", "incomplete"}), None)
    record["generation_outcome"] = unfinished or ("completed" if valid else "failed")
    if valid:
        return None
    error = NoYield("batch produced no valid tasks")
    _save_failure_status(folder, "no_valid_tasks", error)
    return error


async def _generate(index: int, config_path: Path, evo_config: EnvGenConfig, runner_config: RunnerConfig,
                    extend_ecosystem=None, *, base_configs: tuple | None = None,
                    provider_wait_seconds: float = 0.0) -> tuple[Path | None, Exception | None]:
    """One batch reads the current shared environments and freezes its own copies."""
    try:
        folder = _new_batch_folder(index, runner_config.save_folder, config_path, evo_config.run_id)
    except Exception as exc:
        logger.exception("Batch %d folder could not be created", index)
        return None, exc
    logger.info("Starting batch %d in %s", index, folder)
    generation_error, gen = None, None
    with _batch_record("scengen", folder, run_identifier=evo_config.run_id) as record:
        record["stage_elapsed_seconds"] = {"provider_wait": provider_wait_seconds}
        try:
            if base_configs is None:
                scen_config = Gen.load_config(ScenGenConfig, config_path, **_library_overrides(evo_config))
                query_config = Gen.load_config(QueryGenConfig, config_path, environment_config_path=evo_config.environment_config_path)
                grade_config = Gen.load_config(GradeGenConfig, config_path)
            else:
                scen_config, query_config, grade_config = base_configs
            scen_config = replace(scen_config, log_folder=folder / "logs" / "ScenGen",
                                  **({"seed": scen_config.seed + index} if scen_config.seed is not None else {}))
            query_config = replace(query_config, save_folder=folder.parent, log_folder=folder / "logs" / "QueryGen")
            grade_config = replace(grade_config, log_folder=folder / "logs" / "GradeGen")
            _describe_configs(record, scen_config, query_config, grade_config, evo_config)
            record["seed"] = scen_config.seed
            timed_out = False
            if soft := runner_config.batch_soft_timeout:
                BATCH_SOFT_DEADLINE.set(time.monotonic() + soft)
            try:
                async with asyncio.timeout(runner_config.batch_timeout or None) as limit:
                    prepared = None
                    if extend_ecosystem is not None:
                        with _elapsed(record, "ecosystem_preparation"):
                            prepared = await extend_ecosystem(scen_config)
                    if prepared is not None:
                        spec, added = prepared
                        scen_config = replace(scen_config, ecosystem_name=spec["name"])
                        record["reused_ecosystem"] = spec["name"]
                        record["ecosystem_extension"] = {
                            "outcome": "extended" if added else "unchanged", "added_environments": added,
                        }
                        record["configs"]["ScenGenConfig"] = asdict(scen_config)
                    with _elapsed(record, "generation"):
                        gen = ScenGen(scen_config, query_gen_config=query_config,
                                      grade_gen_config=grade_config, batch_folder=folder)
                        await gen.gen()
            except TimeoutError:
                if not limit.expired():
                    raise # Not the batch limit: an ordinary generation failure
                # ScenGen already finalized the committed phases; they still count
                timed_out = True
                logger.warning("Batch %d hit batch_timeout; keeping its committed phases", index)
            generation_error = _apply_batch_summary(folder, record, gen, timed_out, runner_config.batch_timeout)
            logger.info("Batch %d ended | valid tasks %d | qualified graders %d", index,
                        record["valid_tasks"], record["qualified_graders"])
        except _INTERRUPTS as exc:
            _record_failure(record, folder, "batch_interrupted", exc)
            raise
        except Exception as exc:
            generation_error = exc
            _record_failure(record, folder, "batch_initialization_or_plan_failed", exc)
            logger.exception("Batch %d generation failed", index)
        finally:
            summary = getattr(gen, "last_batch_summary", None) or {}
            for key in ("lifecycles_completed", "valid_tasks", "qualified_graders"):
                if key in summary:
                    record[key] = summary[key]
            _record_generation_usage(record, gen)
            _shutdown(gen)
        record["outcome"] = ("failed" if generation_error else "partial"
                             if record["generation_outcome"] in {"blocked", "incomplete", "timeout"} else "completed")
    return folder, generation_error


async def _evolve(index: int, folder: Path, config_path: Path, evo_config: EnvGenConfig,
                  *, base_eco_config: EcoGenConfig | None = None) -> Exception | None:
    """Failed generations are evidence too; the outcome is recorded apart from generation."""
    if not evo_config.evolve:
        merge_run_metadata(folder, evolution={"outcome": "disabled", "changed_environments": []})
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
            if matcher is None:
                eco_config = (
                    replace(base_eco_config, log_folder=folder / "logs" / "ecosystem")
                    if base_eco_config is not None
                    else Gen.load_config(EcoGenConfig, config_path, **_library_overrides(evo_config),
                                         log_folder=folder / "logs" / "ecosystem")
                )
                matcher = EcoGen(eco_config)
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
    root = CONFIG_PATH.parents[2]
    registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    outside = sorted(env for env, entry in registry.items() if isinstance(entry, dict) and "path" in entry
                     and not Path(entry["path"]).resolve().is_relative_to(root))
    if outside:
        raise ValueError(f"{registry_path} points outside {root} for {outside}; use paths relative to the checkout")


def _load_verified_ecosystem_index(scen_config: ScenGenConfig) -> tuple[dict, list[str], dict[str, str]] | None:
    """Read current registry and source hashes without importing the whole library."""
    import hashlib
    from src.gen.eco_gen.registry import load_ecosystems
    from src.utils.data_root import resolve_data_path

    eco_path = Path(scen_config.ecosystem_config_path)
    env_path = Path(scen_config.environment_config_path)
    if not eco_path.is_file() or not env_path.is_file():
        return None
    registry = load_ecosystems(eco_path)
    env_registry = json.loads(env_path.read_text(encoding="utf-8"))
    if not registry or not isinstance(env_registry, dict):
        return None
    admitted, source_hashes = [], {}
    for env_name, info in env_registry.items():
        if not isinstance(info, dict) or not isinstance(info.get("path"), str):
            continue
        try:
            resolved = Path(resolve_data_path(info["path"]))
            if not resolved.is_file():
                continue
            digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
        except OSError as exc:
            logger.warning("Excluding unavailable environment %s from selection: %s", env_name, exc)
            continue
        recorded = info.get("code_sha256")
        if recorded is not None and recorded != digest:
            continue
        admitted.append(env_name)
        source_hashes[env_name] = digest
    return (registry, admitted, source_hashes) if admitted else None


def _fast_select_verified_ecosystem(
    scen_config: ScenGenConfig,
    eco_config: EcoGenConfig,
) -> dict | None:
    """Select from the current library without importing unrelated environment servers."""
    import random

    loaded = _load_verified_ecosystem_index(scen_config)
    if loaded is None:
        return None
    registry, admitted, source_hashes = loaded
    try:
        spec, _ = EcoGen.select(
            registry, admitted,
            max_envs=min(eco_config.max_ecosystem_envs, scen_config.max_ecosystem_envs),
            name=scen_config.ecosystem_name,
            rng=random.Random(scen_config.seed),
            source_hashes=source_hashes,
        )
    except ValueError:
        return None
    return spec


async def run_scengen(args) -> None:
    """Generate batches in a rolling pool; finished lifecycles evolve outside it."""
    config_path = Path(args.config)
    runner_config = Gen.load_runner_config(config_path)
    batches, pool = runner_config.num_batches, runner_config.concurrency
    evo_config = Gen.load_config(EnvGenConfig, config_path)
    # A previous process may have stopped mid-publication; restore before any library load.
    recover_pending_publication(evo_config.environment_config_path, tool_folder=evo_config.tool_folder)
    _check_registry_paths(evo_config.environment_config_path)
    base_configs = (
        Gen.load_config(ScenGenConfig, config_path, **_library_overrides(evo_config)),
        Gen.load_config(QueryGenConfig, config_path, environment_config_path=evo_config.environment_config_path,
                        save_folder=runner_config.save_folder),
        Gen.load_config(GradeGenConfig, config_path),
    )
    base_eco = Gen.load_config(EcoGenConfig, config_path, **_library_overrides(evo_config))
    # Each batch freezes the envs it loaded, so a publication never changes a running lifecycle
    slots, env_locks, eco_locks, global_eco_lock = asyncio.Semaphore(pool), {}, {}, asyncio.Lock()
    halted, provider_down = asyncio.Event(), asyncio.Event()
    no_yield = 0

    async def extend_ecosystem(scen_config):
        eco_config = replace(base_eco, max_ecosystem_envs=min(base_eco.max_ecosystem_envs, scen_config.max_ecosystem_envs))
        if not eco_config.enable_envs_extension and not scen_config.ecosystem_name:
            # Re-read admission each batch: publication may change membership, receipts or sources.
            # ScenGen still imports only the selected members and validates their frozen sources.
            spec = _fast_select_verified_ecosystem(scen_config, eco_config)
            return (spec, []) if spec is not None else None
        lock = (
            eco_locks.setdefault(scen_config.ecosystem_name, asyncio.Lock())
            if scen_config.ecosystem_name else global_eco_lock
        )
        async with lock:
            return await prepare_ecosystem(
                eco_config, ecosystem_name=scen_config.ecosystem_name,
                seed=scen_config.seed, eco_cls=EcoGen,
            )

    async def generate_and_evolve(index: int) -> Exception | None:
        nonlocal no_yield
        LOG_BATCH.set(f"b{index:04d}")
        async with slots:
            provider_started = time.monotonic()
            if not halted.is_set() and not await _provider_ready(runner_config.health_url):
                provider_down.set()
                halted.set()
            if halted.is_set():
                return None
            try:
                folder, generation_error = await _generate(
                    index, config_path, evo_config, runner_config,
                    extend_ecosystem=extend_ecosystem, base_configs=base_configs,
                    provider_wait_seconds=time.monotonic() - provider_started,
                )
            except _INTERRUPTS:
                halted.set()
                raise
        if isinstance(generation_error, NoYield):
            no_yield += 1
        if folder is None:
            return generation_error
        evolution_record = {}
        try:
            with _elapsed(evolution_record, "environment_evolution"):
                if not evo_config.evolve:
                    await _evolve(index, folder, config_path, evo_config, base_eco_config=base_eco)
                    return generation_error
                # Include lock wait: publications on one environment remain serialized.
                async with contextlib.AsyncExitStack() as held:
                    shared = set(json.loads(Path(evo_config.environment_config_path).read_text(encoding="utf-8")))
                    for env in sorted(path.stem for path in (folder / "envs").glob("*.py") if path.stem in shared):
                        await held.enter_async_context(env_locks.setdefault(env, asyncio.Lock()))
                    evolution_error = await _evolve(index, folder, config_path, evo_config, base_eco_config=base_eco)
            return evolution_error or generation_error
        except _INTERRUPTS as exc:
            halted.set()
            try:
                merge_run_metadata(folder, evolution={**(read_run_metadata(folder).get("evolution") or {}),
                    "outcome": "interrupted", "reason": str(exc)[:500], "error_type": type(exc).__name__})
            except Exception:
                logger.exception("Could not record interrupted environment evolution in %s", folder)
            raise
        finally:
            try:
                previous = read_run_metadata(folder).get("stage_elapsed_seconds") or {}
                merge_run_metadata(folder, stage_elapsed_seconds={**previous, **evolution_record["stage_elapsed_seconds"]})
            except Exception:
                logger.exception("Could not record environment evolution elapsed time in %s", folder)

    results = await _run_workers(generate_and_evolve, range(batches))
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


async def run_querygen(args) -> None:
    """Resume against saved environment bindings; each branch owns a direct task folder."""
    config_path = Path(args.config)
    runner_config = Gen.load_runner_config(config_path)
    shared_config = Gen.load_config(GenConfig, config_path)
    base_grade = Gen.load_config(GradeGenConfig, config_path)
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_QUERYGEN_RUNS)
    failures = []

    async def run_one(item) -> None:
        index, ckpt_path = item
        async with semaphore:
            # Preload only artifact data, before constructing any generator or manager.
            # Whole tasks retain their folder; phase selection and raw samples branch.
            path = Path(ckpt_path).resolve()
            whole_folder = path if path.is_dir() else path.parent
            resume_in_place = ((whole_folder / "lifecycle.json").is_file()
                               and (path.is_dir() or path.name == "lifecycle.json"))
            if resume_in_place:
                inspection = inspect_run_metadata(whole_folder)
                if inspection["outcome"] in {"unreconciled", "interrupted"}:
                    logger.warning("Resume %s: prior attempt %s (%s); no completion time inferred",
                                   whole_folder, inspection["outcome"], inspection["reason_code"])
            try:
                folder = whole_folder if resume_in_place else _new_batch_folder(
                    index, runner_config.save_folder, config_path, shared_config.run_id,
                )
            except Exception as exc:
                failures.append((index, exc))
                logger.exception("Resume %d folder could not be created", index)
                return
            gen = seed_gen = None
            with _batch_record("querygen", folder, run_identifier=shared_config.run_id,
                               checkpoint=str(path), batch_id=folder.name) as record:
                try:
                    checkpoint = load_query_sample(path)
                    query_config = Gen.load_config(
                        QueryGenConfig, config_path,
                        environment_config_path=checkpoint["environment_config_path"],
                        save_folder=folder.parent, log_folder=folder / "logs" / "QueryGen",
                    )
                    grade_config = replace(base_grade, log_folder=folder / "logs" / "GradeGen")
                    needs_seed = any(
                        set(phase["envs"]) - set(scenario["state"])
                        for scenario in checkpoint.get("scenarios", [])
                        for phase in scenario.get("phases", [])[1:]
                    )
                    if needs_seed:
                        seed_config = Gen.load_config(
                            ScenGenConfig, config_path, ecosystem_name=None,
                            environment_config_path=checkpoint["environment_config_path"],
                            log_folder=folder / "logs" / "ScenGen",
                        )
                        seed_gen = ScenGen(seed_config, query_gen_config=query_config,
                                           grade_gen_config=grade_config, batch_folder=folder)
                        gen = seed_gen.query_gen
                        gen.batch_folder = folder
                        _describe_configs(record, seed_config, query_config, grade_config)
                    else:
                        gen = QueryGen(query_config, grade_config, batch_folder=folder)
                        _describe_configs(record, query_config, grade_config)
                    with _elapsed(record, "generation"):
                        try:
                            context = await gen.gen(ckpt_path=path)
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
                    valid_tasks = sum(turn.best_task is not None and turn.best_task.validity_status == "valid"
                                      for turn in getattr(context, "turns", ()))
                    record.update(valid_tasks=valid_tasks, generation_outcome=context.outcome,
                                  qualified_graders=sum(
                                      getattr(turn.best_task, "grade_trustworthy", None) is True
                                      for turn in getattr(context, "turns", ()) if turn.best_task is not None))
                    if (context.error or context.outcome == "failed"
                        or (context.outcome in {"blocked", "incomplete"} and not valid_tasks)):
                        raise RuntimeError(f"QueryGen returned outcome={context.outcome}: "
                                           f"{context.error or 'no valid committed task'}")
                    record["outcome"] = "completed" if context.outcome == "succeeded" else "partial"
                    logger.info("Finished resume %d | outcome %s | valid tasks %d", index, context.outcome, valid_tasks)
                except _INTERRUPTS as exc:
                    _record_failure(record, folder, "resume_interrupted", exc, stage="query", outcome_key="outcome")
                    raise
                except Exception as exc:
                    failures.append((index, exc))
                    _record_failure(record, folder, "resume_failed", exc, stage="query", outcome_key="outcome")
                    logger.exception("Resume %d failed", index)
                finally:
                    _record_generation_usage(record, seed_gen or gen)
                    if seed_gen is not None and seed_gen.tool_manager is not getattr(gen, "tool_manager", None):
                        _shutdown(seed_gen)
                    _shutdown(gen)

    results = await _run_workers(run_one, enumerate(args.resume))
    failures.extend((index, error) for index, error in enumerate(results) if isinstance(error, Exception))
    if failures:
        raise RuntimeError(f"{len(failures)}/{len(args.resume)} QueryGen run(s) failed.") from failures[-1][1]


async def main(args):
    if args.inspect:
        for path in args.inspect:
            print(json.dumps(inspect_run_metadata(path), ensure_ascii=False))
        return
    shared = Gen.load_config(GenConfig, args.config)
    apply_logging_level(shared.logging_level)
    # Concurrent run records restore this handler, so SIGTERM always exits through their finally.
    signal.signal(signal.SIGTERM, terminate)
    if args.resume:
        await run_querygen(args)
    else:
        await run_scengen(args)


if __name__ == "__main__":
    asyncio.run(main(parser().parse_args()))
