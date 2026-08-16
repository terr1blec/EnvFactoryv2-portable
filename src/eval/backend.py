"""Runtime eval backend dispatch."""

from __future__ import annotations

import importlib
import logging
import os

from src.eval.base import EvalManager

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

EVAL_BACKENDS = {"bfcl_v3": "src.eval.bfcl_v3.backend"}


def get_eval_backend(eval_dataset: str):
    """Import the backend module registered for eval_dataset."""
    if not isinstance(eval_dataset, str) or not eval_dataset:
        raise ValueError(f"eval_dataset must be a non-empty string, got {repr(eval_dataset)}")
    if eval_dataset not in EVAL_BACKENDS:
        raise NotImplementedError(f"Unknown eval_dataset {repr(eval_dataset)}; registered: {sorted(EVAL_BACKENDS)}")
    return importlib.import_module(EVAL_BACKENDS[eval_dataset])


def _resolve_eval_name(args, metadata: dict | None) -> str:
    """Prefer metadata['eval_name'], fall back to args.eval_dataset."""
    if isinstance(metadata, dict) and metadata.get("eval_name"):
        return str(metadata["eval_name"])
    if getattr(args, "eval_dataset", None):
        return str(args.eval_dataset)
    raise ValueError("eval_dataset is not configured")


def create_eval_manager(args, metadata: dict | None = None) -> EvalManager:
    return get_eval_backend(_resolve_eval_name(args, metadata)).create_eval_manager(args, metadata or {})


def build_eval_rows(args) -> tuple[str, list[tuple[list[dict], dict, dict]]]:
    """Return (eval_dataset_name, rows) for the configured eval backend."""
    eval_name = _resolve_eval_name(args, None)
    return eval_name, get_eval_backend(eval_name).build_eval_rows(args)


def grade_eval_sample(args, sample, **kwargs) -> dict:
    """Grade an eval sample with the backend selected by its metadata."""
    metadata = sample.metadata if isinstance(sample.metadata, dict) else {}
    return get_eval_backend(_resolve_eval_name(args, metadata)).grade_sample(args, sample, **kwargs)
