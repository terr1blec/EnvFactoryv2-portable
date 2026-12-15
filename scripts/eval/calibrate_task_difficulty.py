#!/usr/bin/env python3
"""Calibrate exported training rows against an unauthenticated local model server."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "slime"))

from src.eval.task_calibration import CalibrationConfig, LocalRuntime, calibrate, load_training_settings, verify_served_model


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--dataset", required=True, type=Path)
    result.add_argument("--model", required=True, help="Local tokenizer/checkpoint path, never downloaded")
    result.add_argument("--endpoint", default="http://127.0.0.1:30000")
    result.add_argument("--backend", choices=("sglang", "vllm"), default="sglang")
    result.add_argument("--output-dir", required=True, type=Path)
    result.add_argument("--training-config", type=Path, default=ROOT / "configs/slime/slime_config.yaml")
    result.add_argument("--stage-metadata", type=Path, help="JSON mapping exact exported row IDs to ecosystem metadata")
    result.add_argument("--k", type=int, default=8)
    result.add_argument("--temperature", type=float, default=1.0)
    result.add_argument("--top-p", type=float, default=1.0)
    result.add_argument("--top-k", type=int, default=-1)
    result.add_argument("--max-context-len", type=int, default=131072)
    result.add_argument("--max-response-len", type=int, default=32768)
    result.add_argument("--max-interaction-turns", type=int)
    result.add_argument("--concurrency", type=int, default=4)
    result.add_argument("--request-timeout", type=float, default=300.0)
    result.add_argument("--limit", type=int, help="Calibrate only the first N exported rows")
    result.add_argument("--shadow", action="store_true", help="Measure step support without updating an actor")
    result.add_argument("--shaped", action="store_true", help="Use assertion and delivery fractions")
    result.add_argument("--link-share", type=float, help="Optional read ID transfer, separate ablation")
    result.add_argument("--prerequisite-share", type=float, help="Transfer to prerequisite writes in shadow mode")
    result.add_argument("--resume", action="store_true")
    result.add_argument("--retry-unresolved", action="store_true", help="Retry only infrastructure and grading errors on resume")
    return result


async def main(argv=None):
    options = parser().parse_args(argv)
    settings = dict(load_training_settings(options.training_config))
    if options.shadow:
        settings["reward_step_mode"] = "shadow"
    if options.shaped:
        settings["reward_use_shaped"] = True
    if options.link_share is not None:
        if settings.get("reward_step_mode") != "shadow" or settings.get("max_tool_response_length") != 0:
            raise ValueError("Read transfer requires shadow mode with untruncated observations")
        settings["reward_step_link_share"] = options.link_share
    if options.prerequisite_share is not None:
        if settings.get("reward_step_mode") != "shadow":
            raise ValueError("Prerequisite transfer requires shadow mode")
        settings["reward_step_prerequisite_share"] = options.prerequisite_share
    os.environ["TOOLAGENT_ROOT"] = str(options.dataset.resolve().parent)
    if options.max_interaction_turns is not None:
        settings["max_interaction_turns"] = options.max_interaction_turns
    rows = [json.loads(line) for line in options.dataset.read_text().splitlines() if line.strip()]
    if options.limit is not None:
        if options.limit < 1:
            raise ValueError("--limit must be positive")
        rows = rows[:options.limit]
    if not rows:
        raise ValueError("Dataset contains no rows")
    if options.stage_metadata:
        sidecar = json.loads(options.stage_metadata.read_text())
        for row in rows:
            metadata = row.setdefault("metadata", {})
            row_id = row.get("id", metadata.get("id"))
            if row_id not in sidecar:
                raise ValueError(f"Stage metadata missing exact row ID {row_id!r}")
            metadata["calibration_stage"] = sidecar[row_id]
    checkpoint = Path(options.model)
    if not checkpoint.is_dir():
        raise ValueError("--model must be an existing local checkpoint directory")
    model_files = sorted(p for p in checkpoint.rglob("*") if p.is_file())
    model_identity = hashlib.sha256(json.dumps([(str(p.relative_to(checkpoint)), p.stat().st_size, p.stat().st_mtime_ns) for p in model_files]).encode()).hexdigest()
    config = CalibrationConfig(dataset=str(options.dataset.resolve()), model=str(checkpoint.resolve()),
        endpoint=options.endpoint, backend=options.backend, k=options.k,
        temperature=options.temperature, top_p=options.top_p, top_k=options.top_k,
        max_context_len=options.max_context_len, max_response_len=options.max_response_len,
        concurrency=options.concurrency, request_timeout=options.request_timeout, limit=options.limit,
        training_settings=tuple(sorted(settings.items())), model_identity=model_identity,
        dataset_sha256=hashlib.sha256(options.dataset.read_bytes()).hexdigest())
    import httpx
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(options.model, local_files_only=True, trust_remote_code=False)
    async with httpx.AsyncClient(trust_env=False, timeout=config.request_timeout, follow_redirects=False) as client:
        from dataclasses import replace
        server_info = await verify_served_model(config, client)
        config = replace(config, server_info=tuple(sorted(server_info.items())))
        summary = await calibrate(config, rows, options.output_dir, LocalRuntime(config, tokenizer, client),
                                  resume=options.resume, retry_unresolved=options.retry_unresolved)
    print(json.dumps({key: summary[key] for key in ("run_identity", "planned", "completed", "valid", "unresolved")}))
    return 1 if summary["unresolved"] or summary["completed"] != summary["planned"] else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
