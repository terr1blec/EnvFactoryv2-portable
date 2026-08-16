"""BFCL v3 backend entry points."""

from __future__ import annotations

from src.eval.bfcl_v3.bfcl_env import BfclEnvironment
from src.eval.bfcl_v3.bfcl_reward import grade_sample
from src.eval.bfcl_v3.data import build_eval_rows


def create_eval_manager(args, metadata: dict):
    return BfclEnvironment(metadata)


__all__ = ["build_eval_rows", "create_eval_manager", "grade_sample"]
