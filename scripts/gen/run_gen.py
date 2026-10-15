"""Generate n flat task folders in concurrent rounds; EnvEvo may update envs/ after each lifecycle."""
import asyncio
import json
import logging
import os
import signal
import sys
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from src.data.task_bundle import save_status
from src.utils.run_metadata import merge_run_metadata
from src.gen import Gen
from src.gen.env_evo import EnvEvo, EnvEvoConfig, recover_pending_publication
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.utils.provenance import config_models, recorded, run_id, run_record, terminate
from src.utils.query_sample import load_query_sample

logger = logging.getLogger(__name__)

# n batches make n direct task folders, each one scenario with its own phase ladder.
NUM_BATCHES = 1
# Batches in a round run concurrently; EnvEvo runs once per finished lifecycle, one at a time.
BATCHES_PER_ROUND = 3
CONFIG_FOLDER = Path(__file__).resolve().parents[2] / "configs" / "gen"

# Whole task folders resume in place; selected phase folders branch into a new task.
CKPT_PATHS = []
MAX_CONCURRENT_QUERYGEN_RUNS = 1
_INTERRUPTS = (KeyboardInterrupt, SystemExit, asyncio.CancelledError)


def _enabled_override() -> dict:
    value = os.getenv("ENV_EVO_ENABLED")
    if value is None:
        return {}
    if value.lower() not in {"1", "0", "true", "false", "yes", "no", "on", "off"}:
        raise ValueError("ENV_EVO_ENABLED must be true or false.")
    return {"enabled": value.lower() in {"1", "true", "yes", "on"}}


def _batch_counts() -> tuple[int, int]:
    batches = int(os.getenv("GEN_NUM_BATCHES", NUM_BATCHES))
    per_round = int(os.getenv("GEN_BATCHES_PER_ROUND", BATCHES_PER_ROUND))
    if batches < 1 or per_round < 1:
        raise ValueError("GEN_NUM_BATCHES and GEN_BATCHES_PER_ROUND must be positive.")
    return batches, per_round


def _run_prefix() -> str:
    """<date>_<run id>, dated by the run's local start; a default run id already starts with its date."""
    date = f"{datetime.fromisoformat(run_record()['started_at']).astimezone():%Y%m%d}"
    return run_id() if run_id().startswith(date) else f"{date}_{run_id()}"


def _new_batch_folder(index: int) -> Path:
    root = Path(os.getenv("QUERYGEN_SAVE_FOLDER", "task")).resolve()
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
    if int(os.getenv("SCENGEN_NUM_LIFECYCLES", "1")) != 1:
        raise ValueError("Each batch has one lifecycle; set GEN_NUM_BATCHES and GEN_BATCHES_PER_ROUND instead.")
    overrides["num_lifecycles"] = 1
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


async def _generate(index: int, evo_config: EnvEvoConfig) -> tuple[Path | None, Exception | None]:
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
            await gen.gen()
            summary = gen.last_batch_summary
            for key in ("lifecycles_attempted", "lifecycles_completed", "valid_tasks", "qualified_graders"):
                record[key] = summary.get(key, 0)
            record["generation_outcome"] = "completed" if record["valid_tasks"] else "failed"
            if not record["valid_tasks"]:
                generation_error = RuntimeError("batch produced no valid tasks")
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
        record["outcome"] = "failed" if generation_error else "completed"
    return folder, generation_error


async def _evolve(index: int, folder: Path, evo_config: EnvEvoConfig) -> Exception | None:
    """Failed generations are evidence too; the outcome is recorded apart from generation."""
    if not evo_config.enabled:
        merge_run_metadata(folder, evolution={"outcome": "disabled", "changed_environments": []})
        return None
    try:
        result = await EnvEvo(replace(evo_config, log_folder=folder / "logs" / "EnvEvo")).gen(folder)
    except Exception as exc:
        merge_run_metadata(folder, evolution={"outcome": "failed", "reason": str(exc)[:500],
                                              "error_type": type(exc).__name__})
        logger.exception("Batch %d environment evolution failed", index)
        return exc
    # Publish mode already saved it transactionally; this also covers read-only modes.
    merge_run_metadata(folder, evolution=asdict(result))
    return RuntimeError(result.reason or "Environment evolution failed") if result.outcome == "failed" else None


async def run_scengen() -> None:
    """Each round generates its batches concurrently; each finished lifecycle is evolved right away."""
    batches, per_round = _batch_counts()
    evo_config = Gen.load_config(EnvEvoConfig, CONFIG_FOLDER / "env_evo.yaml",
        **_shared_overrides(), **_enabled_override())
    failures = []
    for start in range(0, batches, per_round):
        # A previous process may have stopped mid-publication; restore before any library load.
        recover_pending_publication(evo_config.environment_config_path, tool_folder=evo_config.tool_folder)
        indices = range(start, min(start + per_round, batches))
        # Each batch freezes the envs it loaded, so a publication never changes a running lifecycle
        evolving = asyncio.Lock()

        async def generate_and_evolve(index: int) -> Exception | None:
            folder, generation_error = await _generate(index, evo_config)
            if folder is None:
                return generation_error
            async with evolving:
                evolution_error = await _evolve(index, folder, evo_config)
            return generation_error or evolution_error

        results = await asyncio.gather(*(generate_and_evolve(index) for index in indices), return_exceptions=True)
        # Interrupts let the round's other batches record their own outcome, then stop the run.
        if interrupt := next((item for item in results if isinstance(item, _INTERRUPTS)), None):
            raise interrupt
        failures += [(index, error) for index, error in zip(indices, results) if error]
    if failures:
        raise RuntimeError(f"{len(failures)}/{batches} batch(es) failed generation or evolution.") from failures[-1][1]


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
