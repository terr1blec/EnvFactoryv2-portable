#!/usr/bin/env python3
"""Audit EnvFactoryv2 qualified Hard task pool & optional Teacher rollout reward signal density.

Reports:
  - Ecosystem coverage against the verified ecosystem catalog (missing & underrepresented ecosystems)
  - Contrastive family completeness (1/3, 2/3, 3/3 sibling variants) & variant distribution
  - Complexity quantiles (tool calls, distinct tools, subgoals, constraints)
  - Cross-family near-duplicate query check (token Jaccard >= 0.85)
  - Optional GRPO signal density comparison: coarse `reward` vs `shaped_reward` variance gain
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
WORD_RE = re.compile(r"[a-z0-9]+")


def _quantile(vals: list[float], pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return round(float(s[idx]), 2)


def _tokenize(text: str) -> set[str]:
    return set(WORD_RE.findall((text or "").lower()))


def _extract_task_dir(row: dict) -> Path | None:
    for key in ("variant_dir", "task_dir", "source_dir"):
        val = row.get(key)
        if val:
            return Path(str(val))
    for key in ("task_json", "reward_py", "state_json"):
        val = row.get(key)
        if val:
            p = Path(str(val))
            # .../variant_xxx/phase_0/task.json -> .../variant_xxx
            return p.parents[1] if p.parent.name.startswith("phase_") else p.parent
    return None


def _family_key(row: dict) -> str:
    for k in ("family_dir", "family_id", "job_id"):
        if row.get(k):
            return str(row[k])
    tdir = _extract_task_dir(row)
    if tdir is not None:
        return str(tdir.parent if tdir.name.startswith("variant_") else tdir)
    return f"{row.get('ecosystem', 'unknown')}::{row.get('task_id') or row.get('task_uid') or ''}"


def _variant_name(row: dict) -> str:
    for k in ("variant", "family_variant", "variant_id"):
        if row.get(k):
            return str(row[k])
    tdir = _extract_task_dir(row)
    if tdir is not None and tdir.name.startswith("variant_"):
        return tdir.name
    return str(row.get("kind") or "single")


def _as_count(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, (list, tuple, set, dict)):
        return float(len(value))
    return None


def audit_pool_rows(
    rows: list[dict],
    *,
    verified_ecosystems: set[str] | None = None,
    dup_jaccard_threshold: float = 0.85,
) -> dict[str, Any]:
    """Compute pool coverage, family completeness, complexity, and near-duplicate diagnostics."""
    eco_counts: Counter[str] = Counter()
    kind_counts: Counter[str] = Counter()
    variant_counts: Counter[str] = Counter()
    family_members: dict[str, list[dict]] = defaultdict(list)

    tool_calls: list[float] = []
    distinct_tools: list[float] = []
    checks_total: list[float] = []
    subgoals_list: list[float] = []
    constraints_list: list[float] = []

    query_tokens: list[tuple[str, str, set[str]]] = []

    for row in rows:
        eco = str(row.get("ecosystem") or "unknown")
        eco_counts[eco] += 1
        kind_counts[str(row.get("kind") or "unknown")] += 1
        variant_counts[_variant_name(row)] += 1
        fkey = _family_key(row)
        family_members[fkey].append(row)

        tc_v = _as_count(row.get("num_tool_calls") if row.get("num_tool_calls") is not None else row.get("tool_calls"))
        if tc_v is not None:
            tool_calls.append(tc_v)
        dt_v = _as_count(row.get("num_distinct_tools") if row.get("num_distinct_tools") is not None else row.get("distinct_tools"))
        if dt_v is not None:
            distinct_tools.append(dt_v)
        sub_v = _as_count(row.get("num_subgoals") if row.get("num_subgoals") is not None else row.get("subgoals"))
        if sub_v is not None:
            subgoals_list.append(sub_v)
        con_v = _as_count(row.get("num_constraints") if row.get("num_constraints") is not None else row.get("constraints"))
        if con_v is not None:
            constraints_list.append(con_v)
        chk_v = _as_count(row.get("num_checks") if row.get("num_checks") is not None else row.get("checks"))
        if chk_v is not None:
            checks_total.append(chk_v)
        elif sub_v is not None and con_v is not None:
            checks_total.append(sub_v + con_v)

        qtext = str(row.get("query") or row.get("request") or "")
        toks = _tokenize(qtext)
        if len(toks) >= 12:
            query_tokens.append((eco, fkey, toks))

    # Contrastive family completeness (only for family3-style rows)
    fam_size_hist: Counter[int] = Counter()
    for fkey, members in family_members.items():
        if any("family" in str(m.get("kind") or "") or _variant_name(m).startswith("variant_") for m in members):
            fam_size_hist[len(members)] += 1

    # Cross-family near-duplicate detection within same ecosystem
    near_dups: list[dict[str, Any]] = []
    by_eco_q: dict[str, list[tuple[str, set[str]]]] = defaultdict(list)
    for eco, fkey, toks in query_tokens:
        by_eco_q[eco].append((fkey, toks))
    for eco, items in by_eco_q.items():
        for i in range(len(items)):
            f1, t1 = items[i]
            for j in range(i + 1, len(items)):
                f2, t2 = items[j]
                if f1 == f2:
                    continue
                union = len(t1 | t2)
                if not union:
                    continue
                jacc = len(t1 & t2) / union
                if jacc >= dup_jaccard_threshold:
                    near_dups.append({"ecosystem": eco, "family_a": f1, "family_b": f2, "jaccard": round(jacc, 3)})

    missing_ecos: list[str] = []
    underrep_ecos: list[str] = []
    if verified_ecosystems:
        missing_ecos = sorted(verified_ecosystems - set(eco_counts.keys()))
        underrep_ecos = sorted(e for e in verified_ecosystems if eco_counts.get(e, 0) == 1)

    def _stats(vals: list[float]) -> dict[str, float]:
        if not vals:
            return {"avg": 0.0, "p50": 0.0, "p90": 0.0, "max": 0.0}
        return {
            "avg": round(statistics.fmean(vals), 2),
            "p50": _quantile(vals, 50),
            "p90": _quantile(vals, 90),
            "max": round(max(vals), 2),
        }

    return {
        "total_tasks": len(rows),
        "unique_ecosystems": len(eco_counts),
        "verified_catalog_size": len(verified_ecosystems) if verified_ecosystems else 0,
        "missing_ecosystems": missing_ecos,
        "single_task_ecosystems": underrep_ecos,
        "by_kind": dict(kind_counts),
        "by_variant": dict(variant_counts.most_common()),
        "contrastive_family_completeness": {f"{k}_of_3": v for k, v in sorted(fam_size_hist.items())},
        "complexity": {
            "tool_calls": _stats(tool_calls),
            "distinct_tools": _stats(distinct_tools),
            "checks": _stats(checks_total),
            "subgoals": _stats(subgoals_list),
            "constraints": _stats(constraints_list),
        },
        "cross_family_near_duplicates_count": len(near_dups),
        "cross_family_near_duplicates_sample": near_dups[:10],
    }


def audit_attempts_reward_density(attempts: list[dict]) -> dict[str, Any]:
    """Quantify GRPO signal density: coarse `reward` vs dense `shaped_reward` across rollout groups."""
    by_task: dict[str, list[dict]] = defaultdict(list)
    for a in attempts:
        tid = str(a.get("task_id") or f"row_{a.get('row_idx')}")
        by_task[tid].append(a)

    multi_groups = 0
    coarse_active = 0
    shaped_active = 0
    shaped_gain = 0
    collateral_failures = 0
    partial_positive_coarse = 0
    partial_positive_shaped = 0
    failed_attempts = 0

    for _tid, group in by_task.items():
        for a in group:
            if a.get("collateral_passed") is False:
                collateral_failures += 1
            if not a.get("success"):
                failed_attempts += 1
                if float(a.get("reward", 0.0)) > 0.0:
                    partial_positive_coarse += 1
                if float(a.get("shaped_reward", 0.0)) > 0.0:
                    partial_positive_shaped += 1
        if len(group) < 2:
            continue
        multi_groups += 1
        c_vals = [float(a.get("reward", 0.0)) for a in group]
        s_vals = [float(a.get("shaped_reward", a.get("reward", 0.0))) for a in group]
        c_var = statistics.pstdev(c_vals) > 1e-6
        s_var = statistics.pstdev(s_vals) > 1e-6
        if c_var:
            coarse_active += 1
        if s_var:
            shaped_active += 1
        if (not c_var) and s_var:
            shaped_gain += 1

    return {
        "total_attempts": len(attempts),
        "failed_attempts": failed_attempts,
        "collateral_failures": collateral_failures,
        "failed_with_nonzero_coarse_reward": partial_positive_coarse,
        "failed_with_nonzero_shaped_reward": partial_positive_shaped,
        "multi_rollout_groups": multi_groups,
        "coarse_active_groups": coarse_active,
        "shaped_active_groups": shaped_active,
        "shaped_variance_gain_groups": shaped_gain,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Audit qualified Hard task pool coverage, balance, and reward density.")
    ap.add_argument("--pool", type=Path, required=True, help="Path to hard_only_qualified_tasks_and_trajectories.jsonl")
    ap.add_argument(
        "--ecosystem-config",
        type=Path,
        default=REPO_ROOT / "configs/ecosystem_config_verified.json",
        help="Verified ecosystem catalog JSON",
    )
    ap.add_argument("--attempts", type=Path, default=None, help="Optional Teacher rollout attempts.jsonl for reward density audit")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = ap.parse_args()

    rows = [json.loads(line) for line in args.pool.read_text(encoding="utf-8").splitlines() if line.strip()]
    verified_ecos: set[str] | None = None
    if args.ecosystem_config and args.ecosystem_config.exists():
        cfg = json.loads(args.ecosystem_config.read_text(encoding="utf-8"))
        if isinstance(cfg, dict):
            verified_ecos = set(cfg.keys())

    report: dict[str, Any] = {"pool_audit": audit_pool_rows(rows, verified_ecosystems=verified_ecos)}
    if args.attempts and args.attempts.exists():
        attempts = [json.loads(line) for line in args.attempts.read_text(encoding="utf-8").splitlines() if line.strip()]
        report["reward_density_audit"] = audit_attempts_reward_density(attempts)

    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
