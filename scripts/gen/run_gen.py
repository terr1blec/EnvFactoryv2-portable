"""Generate n flat task folders from a rolling pool of batches; EnvGen evolution may update envs/ after each lifecycle."""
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
from src.utils.run_metadata import merge_run_metadata, read_run_metadata
from src.gen import BATCH_SOFT_DEADLINE, LOG_BATCH, Gen
from src.gen.env_gen import EnvGen, EnvGenConfig, recover_pending_publication
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.gen.eco_gen import EcoGen, EcoGenConfig
from src.utils.provenance import config_models, recorded, run_id, run_record, terminate
from src.utils.query_sample import load_query_sample

logger = logging.getLogger(__name__)

# n batches make n direct task folders, each one scenario with its own phase ladder.
NUM_BATCHES = 1
# Batches generating at once (a rolling pool); evolution runs once per finished lifecycle, one at a time per env.
BATCHES_PER_ROUND = 3
CONFIG_FOLDER = Path(__file__).resolve().parents[2] / "configs" / "gen"

# Whole task folders resume in place; selected phase folders branch into a new task.
CKPT_PATHS = []
MAX_CONCURRENT_QUERYGEN_RUNS = 1
_INTERRUPTS = (KeyboardInterrupt, SystemExit, asyncio.CancelledError)
# Longest wait for an unreachable provider before no more batches are started
PROVIDER_WAIT_SECONDS = 1800


class NoYield(RuntimeError):
    """A batch that ran to its end without a valid task: a yield outcome, not a run failure."""


def _enabled_override() -> dict:
    value = os.getenv("ENV_EVO_ENABLED")
    if value is None:
        return {}
    if value.lower() not in {"1", "0", "true", "false", "yes", "no", "on", "off"}:
        raise ValueError("ENV_EVO_ENABLED must be true or false.")
    return {"evolve": value.lower() in {"1", "true", "yes", "on"}}


def _batch_counts() -> tuple[int, int]:
    batches = int(os.getenv("GEN_NUM_BATCHES", NUM_BATCHES))
    per_round = int(os.getenv("GEN_BATCHES_PER_ROUND", BATCHES_PER_ROUND))
    if batches < 1 or per_round < 1:
        raise ValueError("GEN_NUM_BATCHES and GEN_BATCHES_PER_ROUND must be positive.")
    return batches, per_round


def _batch_timeout(name: str = "GEN_BATCH_TIMEOUT") -> float | None:
    """Seconds of generation per batch; unset or 0 disables it.

    GEN_BATCH_SOFT_TIMEOUT stops new phases and task evolution; GEN_BATCH_TIMEOUT cancels the batch.
    """
    seconds = float(os.getenv(name) or 0)
    return seconds if seconds > 0 else None


async def _provider_ready() -> bool:
    """Poll GEN_HEALTH_URL (when set) until it answers, so no batch starts against a dead server."""
    url = os.getenv("GEN_HEALTH_URL")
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


def _run_prefix() -> str:
    """<date>_<QueryGen design model>_<run id>, without repeating the run's date."""
    date = f"{datetime.fromisoformat(run_record()['started_at']).astimezone():%Y%m%d}"
    config = Gen.load_config(QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml")
    model = config_models(config)[config.model_alias("design")].rsplit("/", 1)[-1]
    model = re.sub(r"[^A-Za-z0-9._-]+", "-", model).strip(".-") or "model"
    return f"{date}_{model}_{run_id().removeprefix(f'{date}_')}"


def _new_batch_folder(index: int) -> Path:
    root = Path(os.getenv("QUERYGEN_SAVE_FOLDER", "tasks")).resolve()
    root.mkdir(parents=True, exist_ok=True)
    name = f"{_run_prefix()}_{index:04d}"
    while True:
        folder = root / name
        try:
            folder.mkdir()
            break
        except FileExistsError: # A reused GEN_RUN_ID or a concurrent process cannot overwrite tasks
            name = f"{_run_prefix()}_{index:04d}_{uuid4().hex[:8]}"
    merge_run_metadata(folder, batch_id=folder.name, batch_index=index)
    save_status(folder, stage="setup", outcome="running", reason_code="batch_starting")
    return folder


def _shared_overrides() -> dict:
    path = os.getenv("ENVIRONMENT_CONFIG_PATH")
    return {"environment_config_path": path} if path else {}


def _scen_overrides() -> dict:
    overrides = _shared_overrides()
    for env, field in (("SCENGEN_SEED", "seed"), ("SCENGEN_MAX_PHASES", "max_phases")):
        if value := os.getenv(env):
            overrides[field] = int(value)
    for env, field in (("ECOSYSTEM_CONFIG_PATH", "ecosystem_config_path"), ("ECOSYSTEM_NAME", "ecosystem_name")):
        if value := os.getenv(env):
            overrides[field] = value
    return overrides


def _describe_configs(record: dict, *configs) -> None:
    record["configs"] = {type(config).__name__: asdict(config) for config in configs}
    record["models"] = config_models(*configs)


def _save_failure_status(folder: Path, reason: str, error: BaseException, *, stage: str = "setup") -> None:
    """Retain the stage and reason already reported by a generator; interrupts are not failures."""
    path = folder / "status.json"
    status = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if status.get("outcome") not in {"failed", "blocked", "partial", "interrupted"}:
        outcome = "interrupted" if isinstance(error, _INTERRUPTS) else "failed"
        save_status(folder, stage=status.get("stage", stage), outcome=outcome,
                    reason_code=reason, error=f"{type(error).__name__}: {error}")


def _shutdown(gen) -> None:
    shutdown = getattr(getattr(gen, "tool_manager", None), "shutdown", None)
    if shutdown is not None:
        try:
            shutdown()
        except Exception:
            logger.exception("Could not close generation tool manager")


async def _generate(index: int, evo_config: EnvGenConfig) -> tuple[Path | None, Exception | None]:
    """One batch reads the current shared environments and freezes its own copies."""
    try:
        folder = _new_batch_folder(index)
    except Exception as exc:
        logger.exception("Batch %d folder could not be created", index)
        return None, exc
    logger.info("Starting batch %d in %s", index, folder)
    generation_error, gen = None, None
    with recorded("scengen", record_path=folder / "run.json") as record:
        try:
            scen_config = Gen.load_config(ScenGenConfig, CONFIG_FOLDER / "scen_gen.yaml",
                **_scen_overrides(), log_folder=folder / "logs" / "ScenGen")
            if scen_config.seed is not None:
                scen_config = replace(scen_config, seed=scen_config.seed + index)
            query_config = Gen.load_config(QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml",
                **_shared_overrides(), save_folder=folder.parent, log_folder=folder / "logs" / "QueryGen")
            grade_config = Gen.load_config(GradeGenConfig, CONFIG_FOLDER / "grade_gen.yaml",
                log_folder=folder / "logs" / "GradeGen")
            _describe_configs(record, scen_config, query_config, grade_config, evo_config)
            record["seed"] = scen_config.seed
            gen = ScenGen(scen_config, query_gen_config=query_config,
                grade_gen_config=grade_config, batch_folder=folder)
            timed_out = False
            if soft := _batch_timeout("GEN_BATCH_SOFT_TIMEOUT"):
                BATCH_SOFT_DEADLINE.set(time.monotonic() + soft)
            try:
                async with asyncio.timeout(_batch_timeout()) as limit:
                    await gen.gen()
            except TimeoutError:
                if not limit.expired():
                    raise # Not the batch limit: an ordinary generation failure
                # ScenGen already finalized the committed phases; they still count
                timed_out = True
                logger.warning("Batch %d hit GEN_BATCH_TIMEOUT; keeping its committed phases", index)
            summary = getattr(gen, "last_batch_summary", None) or {}
            for key in ("lifecycles_completed", "valid_tasks", "qualified_graders"):
                record[key] = summary.get(key, 0)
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
                            reason_code="batch_timeout", error=f"TimeoutError: over {_batch_timeout():.0f}s")
            elif unfinished := next((chain.get("outcome") for chain in chains
                                     if chain.get("outcome") in {"blocked", "incomplete"}), None):
                record["generation_outcome"] = unfinished
            if not record["valid_tasks"] and generation_error is None:
                generation_error = NoYield("batch timed out without a valid task" if timed_out
                                           else "batch produced no valid tasks")
                if not timed_out:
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
            _shutdown(gen)
        record["outcome"] = ("failed" if generation_error else "partial"
                             if record["generation_outcome"] in {"blocked", "incomplete"} else "completed")
    return folder, generation_error


async def _evolve(index: int, folder: Path, evo_config: EnvGenConfig) -> Exception | None:
    """Failed generations are evidence too; the outcome is recorded apart from generation."""
    if not evo_config.evolve:
        merge_run_metadata(folder, evolution={"outcome": "disabled", "changed_environments": []})
        return None
    try:
        result = await EnvGen.for_evolution(replace(evo_config, log_folder=folder / "logs" / "EnvEvo")).evolve(folder)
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
                EcoGenConfig, CONFIG_FOLDER / "eco_gen.yaml",
                environment_config_path=evo_config.environment_config_path,
                sketch_folder=evo_config.sketch_folder,
                **({"ecosystem_config_path": os.environ["ECOSYSTEM_CONFIG_PATH"]}
                   if os.getenv("ECOSYSTEM_CONFIG_PATH") else {}),
                log_folder=folder / "logs" / "EnvEvo" / "EcosystemMatch"))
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
    return RuntimeError(result.reason or "Environment evolution failed") if result.outcome == "failed" else None


def _check_registry_paths(registry_path) -> None:
    """A checkout copied with another checkout's absolute env paths would silently run that checkout's envs."""
    root = CONFIG_FOLDER.parents[1]
    registry = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    outside = sorted(env for env, entry in registry.items() if isinstance(entry, dict) and "path" in entry
                     and not Path(entry["path"]).resolve().is_relative_to(root))
    if outside:
        raise ValueError(f"{registry_path} points outside {root} for {outside}; use paths relative to the checkout")


async def run_scengen() -> None:
    """A rolling pool keeps GEN_BATCHES_PER_ROUND batches generating; finished lifecycles evolve outside it."""
    batches, pool = _batch_counts()
    evo_config = Gen.load_config(EnvGenConfig, CONFIG_FOLDER / "env_gen.yaml",
        **_shared_overrides(), **_enabled_override())
    # A previous process may have stopped mid-publication; restore before any library load.
    recover_pending_publication(evo_config.environment_config_path, tool_folder=evo_config.tool_folder)
    _check_registry_paths(evo_config.environment_config_path)
    # Each batch freezes the envs it loaded, so a publication never changes a running lifecycle
    slots, env_locks = asyncio.Semaphore(pool), {}
    # Set by an interrupt or an unreachable provider: running batches finish, no new one starts
    halted, provider_down = asyncio.Event(), asyncio.Event()

    async def generate_and_evolve(index: int) -> Exception | None:
        LOG_BATCH.set(f"b{index:04d}")
        async with slots:
            if not halted.is_set() and not await _provider_ready():
                provider_down.set()
                halted.set()
            if halted.is_set():
                return None
            try:
                folder, generation_error = await _generate(index, evo_config)
            except _INTERRUPTS:
                halted.set()
                raise
        if folder is None:
            return generation_error
        # Lifecycles on other envs evolve meanwhile; one env's critiques and edits stay one at a time
        async with contextlib.AsyncExitStack() as held:
            shared = set(json.loads(Path(evo_config.environment_config_path).read_text(encoding="utf-8")))
            for env in sorted(path.stem for path in (folder / "envs").glob("*.py") if path.stem in shared):
                await held.enter_async_context(env_locks.setdefault(env, asyncio.Lock()))
            evolution_error = await _evolve(index, folder, evo_config)
        # An evolution failure is a run failure even behind a batch without a valid task
        return evolution_error or generation_error

    results = await asyncio.gather(*(generate_and_evolve(index) for index in range(batches)), return_exceptions=True)
    # Interrupts let the other batches record their own outcome, then stop the run.
    if interrupt := next((item for item in results if isinstance(item, _INTERRUPTS)), None):
        raise interrupt
    failures = [(index, error) for index, error in enumerate(results) if error]
    for index, error in failures:
        logger.warning("Batch %d: %s: %s", index, type(error).__name__, error)
    hard = [(index, error) for index, error in failures if not isinstance(error, NoYield)]
    logger.info("Run ended | %d batches | %d without a valid task | %d failed", batches, len(failures) - len(hard), len(hard))
    if provider_down.is_set():
        raise RuntimeError("Provider unreachable: stopped starting batches.")
    # A batch without a valid task is a yield outcome; a run where none yields is a failure
    if bad := hard or (failures if len(failures) == batches else []):
        raise RuntimeError(f"{len(bad)}/{batches} batch(es) failed generation or evolution.") from bad[-1][1]


async def run_querygen() -> None:
    """Resume against saved environment bindings; each branch owns a direct task folder."""
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_QUERYGEN_RUNS)
    failures = []

    async def run_one(index: int, ckpt_path: str) -> None:
        async with semaphore:
            # Preload only artifact data, before constructing any generator or manager.
            # Whole tasks retain their folder; phase selection and raw samples branch.
            path = Path(ckpt_path).resolve()
            whole_folder = path if path.is_dir() else path.parent
            resume_in_place = ((whole_folder / "lifecycle.json").is_file()
                               and (path.is_dir() or path.name == "lifecycle.json"))
            folder = whole_folder if resume_in_place else _new_batch_folder(index)
            gen = None
            with recorded("querygen", record_path=folder / "run.json", checkpoint=str(path),
                          batch_id=folder.name) as record:
                try:
                    checkpoint = load_query_sample(path)
                    query_config = Gen.load_config(QueryGenConfig, CONFIG_FOLDER / "query_gen.yaml",
                        environment_config_path=checkpoint["environment_config_path"],
                        save_folder=folder.parent, log_folder=folder / "logs" / "QueryGen")
                    grade_config = Gen.load_config(GradeGenConfig, CONFIG_FOLDER / "grade_gen.yaml",
                        log_folder=folder / "logs" / "GradeGen")
                    _describe_configs(record, query_config, grade_config)
                    gen = QueryGen(query_config, grade_config, batch_folder=folder)
                    context = await gen.gen(ckpt_path=path)
                    valid_tasks = sum(turn.best_task is not None and turn.best_task.validity_status == "valid"
                                      for turn in getattr(context, "turns", ()))
                    record.update(valid_tasks=valid_tasks, generation_outcome=context.outcome)
                    if (context.error or context.outcome == "failed"
                        or (context.outcome in {"blocked", "incomplete"} and not valid_tasks)):
                        raise RuntimeError(f"QueryGen returned outcome={context.outcome}: "
                                           f"{context.error or 'no valid committed task'}")
                    record["outcome"] = "completed" if context.outcome == "succeeded" else "partial"
                    logger.info("Finished resume %d | outcome %s | valid tasks %d", index, context.outcome, valid_tasks)
                except _INTERRUPTS as exc:
                    record["generation_outcome"] = "interrupted"
                    _save_failure_status(folder, "resume_interrupted", exc, stage="query")
                    raise
                except Exception as exc:
                    failures.append((index, exc))
                    record.update(outcome="failed", error_type=type(exc).__name__, error_message=str(exc)[:500])
                    _save_failure_status(folder, "resume_failed", exc, stage="query")
                    logger.exception("Resume %d failed", index)
                finally:
                    _shutdown(gen)

    await asyncio.gather(*(run_one(i, path) for i, path in enumerate(CKPT_PATHS)))
    if failures:
        raise RuntimeError(f"{len(failures)}/{len(CKPT_PATHS)} QueryGen run(s) failed.") from failures[-1][1]


async def main():
    # Concurrent run records restore this handler, so SIGTERM always exits through their finally.
    signal.signal(signal.SIGTERM, terminate)
    if CKPT_PATHS:
        await run_querygen()
    else:
        await run_scengen()


if __name__ == "__main__":
    asyncio.run(main())
