"""BFCL v3 runtime eval set builder."""

from __future__ import annotations

import json
import logging
import os
import random
from pathlib import Path
from typing import Any

from src.eval.bfcl_v3.constants import (
    ANNOUNCEMENT,
    BFCL_EVAL_NAME,
    DEFAULT_EVAL_CATEGORIES,
    DEFAULT_EVAL_DATA_DIR,
    DEFAULT_EVAL_RATIO,
    DEFAULT_EVAL_SAMPLES,
    DEFAULT_EVAL_SEED,
    SYSTEM_PROMPT,
    TASK_FILE_NAMES,
)

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))


def _cfg(args, name: str, default: Any = None) -> Any:
    value = getattr(args, name, None)
    return default if value is None else value


def _read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _resolve_file(data_dir: Path, category: str, subdir: str) -> Path | None:
    for template in TASK_FILE_NAMES:
        candidate = data_dir / subdir / template.format(category=category)
        if candidate.is_file():
            return candidate
    return None


def _sample_entries(entries: list[dict], ratio: float, sample_cap: int | None, seed: int) -> list[dict]:
    """Deterministically pick min(ratio * n, cap) entries, shuffled by seed."""
    n = len(entries)
    if n == 0:
        return []
    k = int(n * min(max(float(ratio), 0.0), 1.0))
    if sample_cap is not None:
        k = min(k, max(int(sample_cap), 0))
    if k <= 0:
        return []
    if k >= n:
        return list(entries)
    shuffled = list(entries)
    random.Random(seed).shuffle(shuffled)
    return shuffled[:k]


def _load_func_docs(data_dir: Path, entries: list[dict]) -> tuple[dict[str, list[dict]], dict[str, dict]]:
    from src.eval.bfcl_v3.checkers.executable_backend_config import CLASS_FILE_PATH_MAPPING

    docs_by_class: dict[str, list[dict]] = {}
    docs_by_name: dict[str, dict] = {}
    for entry in entries:
        for class_name in entry.get("involved_classes") or []:
            if class_name in docs_by_class:
                continue
            if class_name not in CLASS_FILE_PATH_MAPPING:
                logger.warning(f"BFCL v3 entry {entry.get('id')}: no backend for {class_name}")
                docs_by_class[class_name] = []
                continue
            path = data_dir / "multi_turn_func_doc" / f"{CLASS_FILE_PATH_MAPPING[class_name].rsplit('.', 1)[-1]}.json"
            if not path.is_file():
                raise FileNotFoundError(f"BFCL v3 function-doc file for {class_name} not found: {path}")
            docs = _read_jsonl(path)
            docs_by_class[class_name] = docs
            for doc in docs:
                if doc.get("name"):
                    docs_by_name[doc["name"]] = doc
    return docs_by_class, docs_by_name


def _entry_to_row(
    entry: dict,
    category: str,
    ground_truth: list,
    docs_by_class: dict[str, list[dict]],
    docs_by_name: dict[str, dict],
) -> tuple[list[dict], dict, dict]:
    """Convert a raw BFCL v3 entry into (messages, label, metadata)."""
    involved = list(entry.get("involved_classes") or [])
    question = list(entry.get("question") or [])
    missed = entry.get("missed_function") or {}
    if not isinstance(missed, dict):
        missed = {}

    held_out = {str(n) for names in missed.values() if isinstance(names, (list, tuple)) for n in names}

    docs_by_class_initial: dict[str, list[dict]] = {}
    flat_docs: list[dict] = []
    for class_name in involved:
        docs = [d for d in (docs_by_class.get(class_name) or []) if d.get("name") not in held_out]
        docs_by_class_initial[class_name] = docs
        flat_docs.extend(docs)

    user_turns: list[list[dict]] = []
    holdout: dict[str, list[dict]] = {}
    for i in range(1, len(question)):
        names = missed.get(str(i))
        if isinstance(names, (list, tuple)) and names:
            docs = []
            for name in names:
                if isinstance(docs_by_name.get(name), dict):
                    docs.append(dict(docs_by_name[name]))
                else:
                    logger.warning(f"BFCL v3 {category}/{entry.get('id')}: no doc for held-out function {name}")
            announcement = json.dumps(docs, ensure_ascii=False) + "\n" + ANNOUNCEMENT
            user_turns.append([{"role": "user", "content": announcement}])
            holdout[str(i)] = docs
        else:
            user_turns.append([dict(m) for m in (question[i] or [])])

    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + [dict(m) for m in (question[0] if question else [])]
    metadata: dict[str, Any] = {
        "eval_name": BFCL_EVAL_NAME,
        "bfcl_category": category,
        "bfcl_entry_id": entry.get("id"),
        "involved_classes": involved,
        "envs": list(involved),
        "initial_state": dict(entry.get("initial_config") or {}),
        "bfcl_ground_truth_turns": ground_truth,
        "user_turns": user_turns,
        "bfcl_holdout_turns": holdout,
        "bfcl_function_docs": flat_docs,
        "bfcl_function_docs_by_class": docs_by_class_initial,
        "bfcl_tool_to_class": {
            doc["name"]: class_name
            for class_name in involved
            for doc in (docs_by_class.get(class_name) or [])
            if doc.get("name")
        },
    }
    label = {"bfcl_category": category, "bfcl_entry_id": entry.get("id"), "ground_truth": ground_truth}
    return messages, label, metadata


def build_eval_rows(args) -> list[tuple[list[dict], dict, dict]]:
    categories = _cfg(args, "eval_categories", None) or DEFAULT_EVAL_CATEGORIES
    if isinstance(categories, str):
        categories = [categories]
    if not isinstance(categories, (list, tuple)):
        raise ValueError(f"eval_categories must be a list, got {type(categories).__name__}: {categories}")

    data_dir = Path(
        _cfg(args, "eval_data_dir", None)
        or os.getenv("BFCL_EVAL_DATA_DIR")
        or DEFAULT_EVAL_DATA_DIR
    )
    ratio = float(_cfg(args, "eval_ratio", DEFAULT_EVAL_RATIO))
    sample_cap = _cfg(args, "eval_samples", DEFAULT_EVAL_SAMPLES)
    if sample_cap is not None:
        sample_cap = int(sample_cap)
    seed = int(_cfg(args, "eval_seed", DEFAULT_EVAL_SEED))

    rows: list[tuple[list[dict], dict, dict]] = []
    for category in list(categories):
        task_path = _resolve_file(data_dir, category, "")
        answer_path = _resolve_file(data_dir, category, "possible_answer")
        if task_path is None or answer_path is None:
            raise FileNotFoundError(f"BFCL v3 raw data for {category} not found under {data_dir}")
        entries = _read_jsonl(task_path)
        answers = {e.get("id"): e.get("ground_truth") for e in _read_jsonl(answer_path)}
        selected = _sample_entries(entries, ratio, sample_cap, seed)
        if not selected:
            logger.warning(f"BFCL v3 category {category}: no entries selected (n={len(entries)}, ratio={ratio}, cap={sample_cap})")
            continue
        docs_by_class, docs_by_name = _load_func_docs(data_dir, selected)
        for entry in selected:
            ground_truth = answers.get(entry.get("id"))
            if ground_truth is None:
                logger.warning(f"BFCL v3 entry {entry.get('id')} ({category}) has no ground truth")
                continue
            rows.append(_entry_to_row(entry, category, ground_truth, docs_by_class, docs_by_name))
    return rows
