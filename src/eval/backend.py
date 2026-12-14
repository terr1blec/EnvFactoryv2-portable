"""Runtime eval backend dispatch."""

from __future__ import annotations

import importlib
import inspect
import logging
import math
import os

from src.eval.base import EvalManager

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

EVAL_BACKENDS = {
    "automationbench": "src.eval.automationbench.backend",
    "bfcl_v3": "src.eval.bfcl_v3.backend",
}


def get_eval_backend(eval_dataset: str, backend_path: str | None = None):
    """Load a built-in benchmark, or a module supplied by ``eval_backend``."""
    if not isinstance(eval_dataset, str) or not eval_dataset:
        raise ValueError(f"eval_dataset must be a non-empty string, got {repr(eval_dataset)}")
    if backend_path is not None and (not isinstance(backend_path, str) or not backend_path.strip()):
        raise ValueError("eval_backend must be a non-empty module path")
    if backend_path is None and eval_dataset not in EVAL_BACKENDS:
        raise NotImplementedError(f"Unknown eval_dataset {repr(eval_dataset)}; registered: {sorted(EVAL_BACKENDS)}")
    module = importlib.import_module(backend_path or EVAL_BACKENDS[eval_dataset])
    for function in ("build_eval_rows", "create_eval_manager", "grade_sample"):
        if not callable(getattr(module, function, None)):
            raise TypeError(f"Eval backend {module.__name__!r} must implement {function}()")
    return module


def _backend_path(args, metadata: dict | None = None) -> str | None:
    # A row's backend is captured when it is built, including for custom modules.
    if isinstance(metadata, dict) and "eval_backend" in metadata:
        return metadata["eval_backend"]
    return getattr(args, "eval_backend", None)


def _resolve_eval_name(args, metadata: dict | None) -> str:
    """Prefer metadata['eval_name'], fall back to args.eval_dataset."""
    if isinstance(metadata, dict) and metadata.get("eval_name"):
        return str(metadata["eval_name"])
    if getattr(args, "eval_dataset", None):
        return str(args.eval_dataset)
    raise ValueError("eval_dataset is not configured")


def create_eval_manager(args, metadata: dict | None = None) -> EvalManager:
    return get_eval_backend(_resolve_eval_name(args, metadata), _backend_path(args, metadata)).create_eval_manager(args, metadata or {})


def build_eval_rows(args) -> tuple[str, list[tuple[list[dict], dict, dict]]]:
    """Return (eval_dataset_name, rows) for the configured eval backend."""
    eval_name = _resolve_eval_name(args, None)
    module = get_eval_backend(eval_name, _backend_path(args))
    rows = []
    for messages, label, metadata in module.build_eval_rows(args):
        if not isinstance(messages, list) or not messages or not isinstance(metadata, dict):
            raise ValueError(f"Eval backend {eval_name!r} returned an invalid row")
        metadata = dict(metadata)
        metadata.update(eval_name=eval_name, eval_backend=module.__name__)
        rows.append((messages, label, metadata))
    return eval_name, rows


def _normalize_reward(sample, result: dict) -> dict:
    if not isinstance(result, dict) or "score" not in result:
        raise ValueError("Eval grade_sample must return a reward dictionary with score")
    result = dict(result)
    for key in ("score", "success", "graded", "partial_credit"):
        if key not in result:
            continue
        value = float(result[key])
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"Invalid eval reward {key}={result[key]!r}; expected a finite value in [0, 1]")
        result[key] = value
    result.setdefault("success", result["score"])
    result.setdefault("graded", 1.0)
    result.setdefault("penalty", 0.0)
    status = str(getattr(getattr(sample, "status", None), "name", "")).lower()
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    if not result["graded"] or status in {"failed", "aborted"} or metadata.get("eval_error"):
        result.update(score=0.0, success=0.0, graded=0.0)
    elif status not in {"completed", "truncated"}:
        # The benchmark owns scoring at a budget stop. State-based benchmarks
        # can pass after the final allowed action, provided it really executed.
        result.update(score=0.0, success=0.0)
    return result


def grade_eval_sample(args, sample, **kwargs) -> dict:
    """Grade an eval sample with the backend selected by its metadata."""
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    result = get_eval_backend(_resolve_eval_name(args, metadata), _backend_path(args, metadata)).grade_sample(args, sample, **kwargs)
    if inspect.isawaitable(result):
        async def finish():
            return _normalize_reward(sample, await result)
        return finish()
    return _normalize_reward(sample, result)
