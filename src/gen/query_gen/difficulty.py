"""Private, versioned difficulty provenance; never a reward or a hardness certificate."""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, is_dataclass

from src.gen.task_contract import phase_quality_target
from src.gen.task_quality import review_quality_metrics
from src.utils.hashing import sha256_json, sha256_text

from .complexity import reference_profile, workload_level


TARGET_POOLS = ("standard_rl", "hard_teacher")
PROFILE_VERSION = 1
_GENERATION_BUDGETS = (
    "max_plan_calls", "max_propose_steps", "max_interaction_steps", "max_designs",
    "max_repairs", "max_task_evolve",
)


def _get(value, key, default=None):
    return value.get(key, default) if isinstance(value, dict) else getattr(value, key, default)


def _json_size(value) -> int | None:
    if value is None:
        return None
    return len(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8"))


def public_witness_summary(receipt: object) -> dict:
    """Expose only bounded preflight counts to Design, never private keys/values/claims."""
    receipt = receipt if isinstance(receipt, dict) else {}
    witness = receipt.get("problem_witness")
    witness = witness if isinstance(witness, dict) else {}
    summary = witness.get("summary")
    summary = summary if isinstance(summary, dict) else {}
    status = summary.get("status", witness.get("status"))
    if status not in ("host_verified", "failed", "unresolved", "unknown"):
        status = "unknown"
    return {
        "status": status,
        "validation_scope": "cited_values_and_public_readback_only",
        **{key: summary[key] for key in ("claims", "facts_checked", "facts_publicly_verified")
           if type(summary.get(key)) is int and summary[key] >= 0},
        "semantic_topology_verified": False,
    }


def quality_acceptance(result: dict, repair_count: int) -> dict:
    """Record a style-only waiver, not a pass inferred from an absent finding."""
    waived = result.get("quality_only") is True
    reasons = sorted({
        item["reason"] for item in result.get("feedback") or []
        if isinstance(item, dict) and isinstance(item.get("reason"), str) and item["reason"]
    }) if waived else []
    return {
        "status": "waived" if waived else "passed", "source": "review",
        "reasons": reasons or (["quality_only"] if waived else []),
        "repair_count": repair_count,
    }


def build_difficulty_profile(task, *, opening_state=None, target_pool="standard_rl",
                             quality_target=None, generation_budgets=None, opening_witness=None) -> dict:
    """Separate host-observed work, Review claims and unavailable solver evidence.

    Legacy tasks remain readable. Missing choice evidence is unknown, never zero/easy.
    The public reference demonstrates feasibility, not the teacher's success probability.
    """
    if target_pool not in TARGET_POOLS:
        raise ValueError(f"target_pool must be one of {TARGET_POOLS}.")
    construction = _get(task, "construction", {}) or {}
    reference = _get(task, "reference")
    trajectory = _get(reference, "trajectory", []) or []
    spec = _get(task, "spec")
    spec_json = asdict(spec) if is_dataclass(spec) else spec
    checks = _get(spec, "checks", []) or []
    observed = reference_profile(trajectory)
    # No reference is not an observed zero-call execution.
    structural = {
        **observed, "reference_calls": observed["calls"] if reference is not None else None,
        "reference_status": "observed" if reference is not None else "missing",
        "workload_level": workload_level(observed, checks) if reference is not None else "unassessed",
        "opening_state_bytes": _json_size(opening_state), "checks": len(checks),
    }
    items = ((construction.get("judges") or {}).get("review") or {}).get("items") or {}
    reviewed = review_quality_metrics(items)
    profile = {
        "schema_version": PROFILE_VERSION,
        "target_pool": target_pool,
        "measured_pool": None,
        "target": deepcopy(quality_target or {}),
        "structural": structural,
        "decision": {
            "attribution_status": reviewed["attribution_status"],
            "consumer_choices_reported": reviewed["consumer_selected_count"],
            "verified_consumer_choices": None,
            "verified_coupling_edges": None,
            "opening_witness": public_witness_summary(opening_witness),
            "review": reviewed,
            "note": "Validated report shape/references do not prove semantic independence or difficulty.",
        },
        "empirical": {"status": "unmeasured", "calibration_id": None, "solver_results": None},
        "budgets": {"generation": deepcopy(generation_budgets or {}), "solver": None},
        "identity": {
            "query_sha256": sha256_text(_get(task, "query", "")),
            "opening_sha256": sha256_json(opening_state) if opening_state is not None else None,
            "contract_sha256": sha256_json(spec_json) if spec_json is not None else None,
            "evidence_sha256": sha256_json(construction["evidence"]) if "evidence" in construction else None,
            "grader_sha256": sha256_text(_get(task, "grade_fcn")) if _get(task, "grade_fcn") else None,
        },
    }
    profile["profile_sha256"] = sha256_json(profile)
    return profile


def record_difficulty_profile(gen, context, task) -> None:
    """Refresh current-candidate metadata after repairs; never relabel saved history."""
    config = gen.config
    if not getattr(config, "record_difficulty_profile", True):
        return
    target = phase_quality_target(getattr(context, "plan", {}), len(getattr(context, "turns", [])))
    pool = target.get("target_pool", getattr(config, "target_pool", "standard_rl"))
    # Old/advisory packets must not smuggle in an unrecognized policy value.
    if pool not in TARGET_POOLS:
        pool = getattr(config, "target_pool", "standard_rl")
    turn = getattr(context, "current_turn", None)
    task.construction["difficulty_profile"] = build_difficulty_profile(
        task, opening_state=getattr(turn, "init_state", None), target_pool=pool, quality_target=target,
        generation_budgets={name: getattr(config, name) for name in _GENERATION_BUDGETS if hasattr(config, name)},
        # Seed evidence is opening-specific; never carry it into a changed later phase.
        opening_witness=(getattr(getattr(context, "current_scenario", None), "seed_receipt", None)
                         if not getattr(context, "turns", []) else None),
    )


def pool_guidance(target_pool: str) -> str:
    """Private Design guidance; never withhold known facts or prescribe call quotas."""
    if target_pool == "hard_teacher":
        return (
            "Seek a publicly solvable decision problem rather than a longer execution: competing feasible "
            "assignments linked by shared capacity/time/eligibility; heterogeneous cases under public rules; "
            "conflicting authoritative versions; or evidence-sensitive bounded recovery. Prefer a consequential "
            "choice whose resolution changes another choice. Materialize and discover the discriminating facts; "
            "do not preselect the answer, hide user-known facts, remove tool capabilities, add unrelated duties, "
            "or impose minimum calls/checks. The target is advisory: unsupported structure must be reported, "
            "not invented; routine fallbacks remain honestly labeled and empirically unmeasured."
        )
    return (
        "Preserve student-learnable tasks, including useful routine execution. Vary the public decision "
        "mechanism and check relations within the supported business goal; add substantive alternatives only "
        "when natural and executable. Do not maximize calls, checks or difficulty, and do not discard a task "
        "merely because the teacher may find it easy."
    )
