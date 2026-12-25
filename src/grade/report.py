"""Grade committed task phases in-place, persisting <phase>/grade.json inside each task bundle."""
import asyncio
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from urllib.parse import quote

from . import (
    DEFAULT_MAX_INPUT_CHARS,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_TASK_GRADE_MODEL,
    TASK_GRADE_VERSION,
)
from .judge import (
    CONFIRM_PROMPT,
    EVIDENCE_PROMPT,
    PROMPT,
    TASK_FAMILIES,
    default_semantic_profile,
    judge_task,
    parse_task_grade,
)
from .scanner import RejectedBundle, build_judge_packet, phase_input_sha256, scan_task_phases
from src.utils.hashing import sha256_json
from src.utils.mapping import PROVIDER_MAPPING, PROVIDER_REASONING_EFFORTS
from src.utils.run_metadata import atomic_write
from src.utils.provenance import utc_now
from .admission import load_fresh_phase_grade

GRADE_FILENAME = "grade.json"


def _model_settings(provider, model, endpoint, api_key_env):
    from dotenv import load_dotenv

    load_dotenv()
    model_var, key_var, endpoint_var = PROVIDER_MAPPING[provider]
    if model is None:
        if provider == "deepseek":
            # Grading is pinned to its own judge model instead of tracking the
            # shared DEEPSEEK_MODEL setting used by generation pipelines.
            model = os.environ.get("TASK_GRADE_MODEL") or DEFAULT_TASK_GRADE_MODEL
        else:
            model = os.environ.get(model_var, "")
        # Provider prefixes in generation configs belong to LiteLLM, not the HTTP model ID.
        prefix, separator, name = model.partition("/")
        if separator and prefix in PROVIDER_MAPPING:
            model = name
    config = {"model": model, "endpoint": endpoint or os.environ.get(endpoint_var),
              "api_key_env": api_key_env or key_var}
    if not config["model"] or not config["endpoint"]:
        raise ValueError(f"Configure {model_var}/{endpoint_var}, or supply --model and --endpoint")
    if not os.environ.get(config["api_key_env"]):
        raise ValueError(f"Missing API credential variable: {config['api_key_env']}")
    return config


def _reasoning_effort(provider, reasoning_effort):
    """Normalize the requested effort and reject values the provider refuses."""
    if reasoning_effort is None:
        return None
    effort = str(reasoning_effort).strip().lower()
    if effort in {"", "none", "off"}:
        return None
    allowed = PROVIDER_REASONING_EFFORTS.get(provider)
    if allowed is not None and effort not in allowed:
        raise ValueError(
            f"{provider} reasoning_effort must be one of {', '.join(allowed)}, or none; "
            f"received {effort}"
        )
    return effort


def _report_path(output, lifecycle_id, phase):
    identity = quote(lifecycle_id, safe="")
    if identity in {".", ".."}:
        identity = identity.replace(".", "%2E")
    return output / "tasks" / identity / phase / "grade.json"


def _challenge_tier(rubrics):
    return next((row.get("tier") for row in (rubrics or []) if row.get("id") == "rl_challenge"), None)


def _nontrivial_operational_depth(static_signals: dict | None = None,
                                  authoring_diagnostics: dict | None = None) -> bool:
    """True when static structure shows non-dictated multi-tool workflow depth above a 1-2 call chore."""
    signals, diag = static_signals or {}, authoring_diagnostics or {}
    if (signals.get("literal_tool_mentions")
            or int(signals.get("procedural_step_markers") or 0) >= 2
            or diag.get("lever_leaks")):
        return False
    return (
        int(signals.get("unique_tool_count") or 0) >= 3
        and int(signals.get("tool_call_count") or 0) >= 4
        and (
            int(signals.get("active_env_count") or 0) >= 2
            or int(signals.get("subgoal_count") or 0) >= 2
            or int(signals.get("state_change_count") or 0) >= 3
        )
    )


def _rl_tier_for(challenge, subgoal_count, *, static_signals: dict | None = None,
                 authoring_diagnostics: dict | None = None):
    if challenge == "high" and subgoal_count >= 2:
        return "S"
    if challenge in {"high", "medium"}:
        return "A"
    if challenge == "low":
        return "A" if _nontrivial_operational_depth(static_signals, authoring_diagnostics) else "sft_only"
    return None


def _decision(
    rubrics,
    errors,
    subgoal_count,
    confirmation=None,
    *,
    static_signals: dict | None = None,
    authoring_diagnostics: dict | None = None,
):
    statuses = {row["id"]: row["status"] for row in rubrics}
    candidates = [key for key, status in statuses.items()
                  if status == "failed" and key != "rl_challenge"]
    confirmed = []
    if confirmation and not confirmation.get("errors"):
        confirmed = [row["id"] for row in confirmation.get("rubrics", [])
                     if row["status"] == "failed" and row["id"] in candidates]
    base = {"status": "passed", "verdict": "retain", "rl_tier": None,
            "owner": "none", "failed_rubrics": confirmed}
    if confirmed:
        task_defect = any(key in {"solvability", "task_authenticity"} for key in confirmed)
        return {**base, "status": "failed", "verdict": "exclude_low_quality",
                "owner": "task" if task_defect else "grader"}
    unresolved = errors or any(statuses.get(key) == "unassessed" or key not in statuses
                               for key in ("solvability", "task_authenticity", "grader_precision", "grader_recall"))
    if candidates:
        reviewed = {row["id"]: row["status"] for row in (confirmation or {}).get("rubrics", [])}
        unresolved = unresolved or bool((confirmation or {}).get("errors")) or any(
            reviewed.get(key) != "passed" for key in candidates)
    if unresolved:
        return {**base, "status": "review", "verdict": "retain_for_review", "owner": "quality_review"}
    challenge = _challenge_tier(rubrics)
    base["rl_tier"] = _rl_tier_for(
        challenge,
        subgoal_count,
        static_signals=static_signals,
        authoring_diagnostics=authoring_diagnostics,
    )
    if challenge == "low" and base["rl_tier"] == "A":
        base["rl_tier_calibrated"] = True
    return base


def _adjudicated_decision(record):
    """Apply an accepted source/execution review only to its exact frozen input."""
    review = record.get("adjudication")
    if not isinstance(review, dict) or not record.get("input_sha256"):
        return None
    if any(review.get(key) != record.get(key) for key in ("input_sha256", "grade_fcn_sha256")):
        return None
    if any(not isinstance(review.get(key), str) or not review[key].strip() for key in ("reason", "reviewer")):
        return None
    verdict = review.get("verdict")
    if verdict == "retain":
        signals = record.get("static_signals") or {}
        subgoals = int(signals.get("subgoal_count") or 0)
        challenge = _challenge_tier(record.get("rubrics"))
        rl_tier = review.get("rl_tier")
        if rl_tier not in {"S", "A", "sft_only"}:
            rl_tier = _rl_tier_for(
                challenge,
                subgoals,
                static_signals=signals,
                authoring_diagnostics=record.get("authoring_diagnostics"),
            ) or "A"
        return {"status": "passed", "verdict": "retain", "rl_tier": rl_tier,
                "owner": "none", "failed_rubrics": []}
    base = {"status": "review", "verdict": "retain_for_review", "rl_tier": None,
            "owner": "quality_review", "failed_rubrics": []}
    if verdict == "retain_for_review":
        if (record.get("self_decision") or {}).get("status") == "passed":
            return dict(record["self_decision"])
        return base
    failures = review.get("failed_rubrics")
    correctness = {"solvability", "task_authenticity", "grader_precision", "grader_recall"}
    if (verdict != "exclude_low_quality" or not isinstance(failures, list)
            or not failures or any(not isinstance(key, str) or key not in correctness for key in failures)
            or len(set(failures)) != len(failures)):
        return None
    return {**base, "status": "failed", "verdict": "exclude_low_quality",
            "owner": "task" if any(key in {"solvability", "task_authenticity"} for key in failures) else "grader",
            "failed_rubrics": failures}


def _effective_rubric_passed(row: dict, rubric_id: str) -> bool:
    decision = row.get("decision") or {}
    if decision.get("status") == "passed" and decision.get("verdict") == "retain":
        return True
    statuses = {item["id"]: item["status"] for item in (row.get("rubrics") or []) if isinstance(item, dict) and "id" in item}
    if statuses.get(rubric_id) == "passed":
        return True
    conf = row.get("confirmation") or {}
    if statuses.get(rubric_id) == "failed" and not conf.get("errors"):
        conf_statuses = {item["id"]: item["status"] for item in (conf.get("rubrics") or []) if isinstance(item, dict) and "id" in item}
        return conf_statuses.get(rubric_id) == "passed"
    return False


def _attach_curation_flags(row: dict) -> None:
    """Populate eval_grade_safe and sft_reference_safe directly on row['decision']."""
    decision = row["decision"]
    status = decision.get("status")
    decision["eval_grade_safe"] = bool(
        status == "passed" and decision.get("verdict") == "retain"
        and not (row.get("precheck") or {}).get("export_blocker")
    )
    decision["sft_reference_safe"] = bool(
        status not in {"invalid", "prechecked"}
        and not (status == "failed" and decision.get("owner") == "task")
        and not row.get("history_review")
        and _effective_rubric_passed(row, "solvability")
        and _effective_rubric_passed(row, "task_authenticity")
    )


def _apply_history(records):
    """Annotate prior uncertainty without discarding or overwriting current evidence."""
    by_phase = {(row["lifecycle_id"], row["phase"]): row for row in records}
    for row in records:
        row["decision"] = dict(row["self_decision"])
        notes = []
        for name in row["prior_phases"]:
            prior = by_phase.get((row["lifecycle_id"], name))
            task_review = False
            if prior and prior["self_decision"]["status"] == "review":
                statuses = {item["id"]: item["status"] for item in prior.get("rubrics", [])}
                task_review = bool(prior.get("errors")) or any(
                    statuses.get(key) != "passed" for key in ("solvability", "task_authenticity"))
            prior_invalid = bool(
                prior
                and prior["self_decision"]["status"] == "invalid"
                and not prior.get("missing_qualified_reward")
            )
            if not prior or prior_invalid or task_review:
                notes.append({"phase": name, "reason": "Prior quality is unassessed"})
            elif prior["self_decision"]["status"] == "failed" and prior["self_decision"]["owner"] == "task":
                notes.append({"phase": name, "reason": "Prior task has a confirmed defect; check current dependency"})
        row["history_review"] = notes
        if notes and row["decision"]["status"] == "passed":
            row["decision"].update(status="review", verdict="retain_for_review", owner="quality_review")
        _attach_curation_flags(row)


def _dependency_history_context(records):
    """Load saved prior-phase grades so a targeted regrade sees the same history."""
    context = list(records)
    present = {(row["lifecycle_id"], row["phase"]) for row in records}
    for row in records:
        bundle = Path(row["path"]).parent
        for name in row.get("prior_phases") or ():
            key = (row["lifecycle_id"], name)
            if key in present:
                continue
            prior = load_fresh_phase_grade(bundle, name)
            if (not prior or prior.get('lifecycle_id') != row['lifecycle_id'] or prior.get('phase') != name
                    or not isinstance(prior.get('self_decision'), dict)
                    or prior['self_decision'].get('status') not in ('passed', 'failed', 'review', 'invalid')):
                continue
            prior.setdefault("lifecycle_id", row["lifecycle_id"])
            prior.setdefault("phase", name)
            prior.setdefault("prior_phases", [])
            context.append(prior)
            present.add(key)
    return context


def _grade_payload(row: dict) -> dict:
    """Keep <phase>/grade.json concise: essential quality evidence and curation flags only."""
    payload = {
        "grade_version": TASK_GRADE_VERSION,
        "lifecycle_id": row["lifecycle_id"],
        "phase": row["phase"],
        "prior_phases": row["prior_phases"],
        "input_sha256": row.get("input_sha256"),
        "grade_fcn_sha256": row.get("grade_fcn_sha256"),
        "cache_key": row.get("cache_key"),
        "model": row.get("model"),
        "reasoning_effort": row.get("reasoning_effort"),
        "precheck": row.get("precheck") or {},
        "static_signals": row.get("static_signals") or {},
        "rubrics": row.get("rubrics") or [],
        "confirmation": row.get("confirmation"),
        "semantic_profile": row.get("semantic_profile"),
        "self_decision": row["self_decision"],
        "history_review": row.get("history_review") or [],
        "decision": row["decision"],
        "errors": row.get("errors") or {},
        "usage": row.get("usage") or {},
        "graded_at": row.get("graded_at"),
        "judge_config": row.get("judge_config") or {},
    }
    for optional_key in ("error", "missing_qualified_reward", "adjudication", "llm_self_decision",
                         "authoring_diagnostics", "diversity_signature"):
        if row.get(optional_key):
            payload[optional_key] = row[optional_key]
    return payload


def _mirror_grade_payload(row: dict, mirror_dir: Path) -> dict | None:
    """Adapt canonical grade.json to a mirror phase folder (recomputing its own input_sha256)."""
    if any(part.endswith("_grade_inputs") for part in mirror_dir.parts):
        return None
    mirror_input = phase_input_sha256(mirror_dir)
    frozen_mirrors = row.get("mirror_input_sha256")
    if isinstance(frozen_mirrors, dict) and frozen_mirrors.get(str(mirror_dir)) != mirror_input:
        # A mirror changed while the judge was running; never rebind old evidence to it.
        return None
    mirror_reward = mirror_dir / "reward.py"
    if not mirror_input or not mirror_reward.is_file():
        if not mirror_reward.is_file() and (mirror_dir / "reward_draft.py").is_file():
            payload = _grade_payload(row)
            payload["input_sha256"] = mirror_input
            payload["grade_fcn_sha256"] = None
            return payload if row.get("missing_qualified_reward") else None
        return None
    mirror_grade_sha = sha256(mirror_reward.read_bytes()).hexdigest()
    if row.get("grade_fcn_sha256") and mirror_grade_sha != row["grade_fcn_sha256"]:
        return None
    # An accepted manual review is bound to the original full input; never rebind it to a trimmed copy.
    if row.get("adjudication") and mirror_input != row.get("input_sha256"):
        return None
    payload = _grade_payload(row)
    payload["input_sha256"] = mirror_input
    payload["grade_fcn_sha256"] = mirror_grade_sha
    return payload


def summarize_grade_records(
    records: list[dict],
    *,
    precheck_only: bool = False,
    rejected_bundles: list[RejectedBundle] | None = None,
) -> dict:
    selected = [row for row in records if row["selected"]]
    retained = [row for row in selected if row["decision"]["status"] in {"passed", "review", "prechecked"}]
    quality_excluded = [row for row in selected if row["decision"]["status"] == "failed"]
    rejected = list(rejected_bundles or [])
    usage = Counter()
    for row in records:
        if not row.get("cached"):
            usage.update(row.get("usage") or {})
    return {
        "grade_version": TASK_GRADE_VERSION,
        "selected": len(selected),
        "dependency_phases": len(records) - len(selected),
        "retained": len(retained),
        "eval_eligible": sum(bool(row["decision"].get("eval_grade_safe")) for row in selected),
        "rl_eligible": sum(
            bool(row["decision"].get("eval_grade_safe")) and row["decision"].get("rl_tier") in {"S", "A"}
            for row in selected
        ),
        "sft_eligible": sum(bool(row["decision"].get("sft_reference_safe")) for row in selected),
        "excluded_low_quality": len(quality_excluded),
        "invalid_inputs": sum(row["decision"]["status"] == "invalid" for row in selected),
        "corrupt_inputs": sum(
            row["decision"]["status"] == "invalid" and not row.get("missing_qualified_reward")
            for row in selected
        ),
        "draft_only_inputs": sum(
            row["decision"]["status"] == "invalid" and bool(row.get("missing_qualified_reward"))
            for row in selected
        ),
        "rejected_malformed_bundles": len(rejected),
        "review_needed": sum(row["decision"]["status"] == "review" for row in selected),
        "status_counts": dict(Counter(row["decision"]["status"] for row in selected)),
        "verdict_counts": dict(Counter(row["decision"]["verdict"] for row in selected)),
        "rubric_failures": dict(Counter(key for row in quality_excluded for key in row["decision"]["failed_rubrics"])),
        "tier_counts": dict(Counter(row["decision"]["rl_tier"] for row in retained)),
        "cached": sum(bool(row.get("cached")) for row in records),
        "usage": dict(usage),
        "precheck_only": precheck_only,
        "issues": [
            {"lifecycle_id": row["lifecycle_id"], "phase": row["phase"], "path": row["path"],
             "error": row.get("error"), **row["decision"]}
            for row in selected if row["decision"]["status"] != "passed"
        ],
        "malformed_bundles": [
            {"path": str(item.path), "lifecycle_id": item.lifecycle_id, "reason": item.reason}
            for item in rejected
        ],
    }


def _normalized_entropy(counts: Counter, vocab_size: int) -> float:
    total = sum(counts.values())
    if total <= 0 or vocab_size <= 1:
        return 0.0
    entropy = -sum((cnt / total) * math.log(cnt / total) for cnt in counts.values() if cnt > 0)
    return round(entropy / math.log(vocab_size), 4)


def _shingle_jaccard(shingles_a: set[str], shingles_b: set[str]) -> float:
    if not shingles_a or not shingles_b:
        return 0.0
    union = len(shingles_a | shingles_b)
    return len(shingles_a & shingles_b) / union if union else 0.0


def select_rl_training_tasks(selected_records: list[dict], *, max_per_template: int = 10) -> tuple[list[dict], dict]:
    """Filter retained tasks down to clean, semantically challenging, and diverse RL tasks."""
    dropped = Counter()
    eligible = []
    for row in selected_records:
        decision = row.get("decision") or {}
        if decision.get("status") != "passed" or decision.get("verdict") != "retain":
            dropped["not_clean_pass"] += 1
            continue
        rl_tier = decision.get("rl_tier")
        if rl_tier == "sft_only":
            dropped["low_challenge_sft_only"] += 1
            continue
        if rl_tier not in {"S", "A"}:
            dropped["unassessed_challenge"] += 1
            continue
        if (row.get("diversity_signature") or {}).get("rl_export_blocker"):
            dropped["rl_export_blocked"] += 1
            continue
        eligible.append(row)

    def _quality_rank(row: dict) -> tuple:
        decision = row.get("decision") or {}
        signals = row.get("static_signals") or {}
        div = row.get("diversity_signature") or {}
        challenge = _challenge_tier(row.get("rubrics"))
        profile = row.get("semantic_profile") or default_semantic_profile(signals, challenge_tier=challenge)
        tier_score = 2 if decision.get("rl_tier") == "S" else (1 if challenge == "high" else 0)
        non_prescribed = int(profile.get("reasoning_pattern") != "prescribed_execution")
        dictation_penalty = int(signals.get("procedural_step_markers") or 0) + len(signals.get("literal_tool_mentions") or [])
        has_diag = int(bool(div.get("has_construction")))
        richness = (
            int(signals.get("active_env_count") or 0)
            + min(4, int(signals.get("subgoal_count") or 0))
            + min(3, int(signals.get("constraint_count") or 0))
        )
        return (
            -tier_score,
            -non_prescribed,
            dictation_penalty,
            -has_diag,
            -richness,
            row["lifecycle_id"],
            row["phase"],
        )

    ranked = sorted(eligible, key=_quality_rank)
    kept_by_env_group: dict[str, list[tuple[dict, set[str], str, str, str]]] = {}
    template_counts: Counter = Counter()
    selected_rl: list[dict] = []
    duplicate_examples: list[dict] = []

    for row in ranked:
        signals = row.get("static_signals") or {}
        div = row.get("diversity_signature") or {}
        challenge = _challenge_tier(row.get("rubrics"))
        profile = row.get("semantic_profile") or default_semantic_profile(signals, challenge_tier=challenge)
        env_group = str(div.get("env_group") or signals.get("env_group") or "")
        workflow = str(div.get("workflow_signature") or signals.get("workflow_signature") or "")
        query_fp = str(div.get("query_fingerprint") or "")
        shingles = set(div.get("query_shingles") or ())
        family = str(profile.get("task_family") or "policy_eligibility_adjudication")

        duplicate_of = None
        if env_group:
            for prev_row, prev_shingles, prev_fp, prev_workflow, prev_family in kept_by_env_group.get(env_group, ()):
                if query_fp and prev_fp and query_fp == prev_fp:
                    duplicate_of = f"{prev_row['lifecycle_id']}/{prev_row['phase']}"
                    break
                if len(shingles) >= 4 and len(prev_shingles) >= 4:
                    sim = _shingle_jaccard(shingles, prev_shingles)
                    if sim >= 0.65 or (sim >= 0.48 and workflow and workflow == prev_workflow and family == prev_family):
                        duplicate_of = f"{prev_row['lifecycle_id']}/{prev_row['phase']}"
                        break

        if duplicate_of is not None:
            dropped["near_duplicate"] += 1
            if len(duplicate_examples) < 25:
                duplicate_examples.append({
                    "dropped": f"{row['lifecycle_id']}/{row['phase']}",
                    "kept": duplicate_of,
                    "env_group": env_group,
                })
            continue

        if env_group and workflow:
            template_key = (env_group, workflow, family)
            if template_counts[template_key] >= max_per_template:
                dropped["template_overconcentration"] += 1
                continue
            template_counts[template_key] += 1

        if env_group:
            kept_by_env_group.setdefault(env_group, []).append((row, shingles, query_fp, workflow, family))
        selected_rl.append(row)

    selected_rl.sort(key=lambda item: (item["lifecycle_id"], len(item.get("prior_phases") or ()), item["phase"]))
    rl_families = Counter(
        (row.get("semantic_profile") or default_semantic_profile(
            row.get("static_signals"), challenge_tier=_challenge_tier(row.get("rubrics"))
        ))["task_family"]
        for row in selected_rl
    )
    rl_patterns = Counter(
        (row.get("semantic_profile") or default_semantic_profile(
            row.get("static_signals"), challenge_tier=_challenge_tier(row.get("rubrics"))
        ))["reasoning_pattern"]
        for row in selected_rl
    )
    rl_env_groups = {
        (row.get("diversity_signature") or {}).get("env_group")
        or (row.get("static_signals") or {}).get("env_group")
        for row in selected_rl
    } - {None, ""}
    rl_workflows = {
        (row.get("diversity_signature") or {}).get("workflow_signature")
        or (row.get("static_signals") or {}).get("workflow_signature")
        for row in selected_rl
    } - {None, ""}

    stats = {
        "selected_count": len(selected_rl),
        "eligible_clean_count": len(eligible),
        "max_per_template": max_per_template,
        "tier_counts": dict(Counter(row["decision"]["rl_tier"] for row in selected_rl)),
        "challenge_counts": dict(Counter(_challenge_tier(row.get("rubrics")) for row in selected_rl)),
        "task_family_counts": dict(rl_families),
        "reasoning_pattern_counts": dict(rl_patterns),
        "task_family_entropy_norm": _normalized_entropy(rl_families, len(TASK_FAMILIES)),
        "unique_env_groups": len(rl_env_groups),
        "unique_workflows": len(rl_workflows),
        "dropped_counts": dict(dropped),
        "near_duplicate_examples": duplicate_examples,
    }
    return selected_rl, stats


def _corpus_diversity_summary(rows: list[dict]) -> dict:
    families = Counter()
    patterns = Counter()
    styles = Counter()
    env_groups = set()
    workflows = set()
    for row in rows:
        signals = row.get("static_signals") or {}
        div = row.get("diversity_signature") or {}
        challenge = _challenge_tier(row.get("rubrics"))
        profile = row.get("semantic_profile") or default_semantic_profile(signals, challenge_tier=challenge)
        families[profile["task_family"]] += 1
        patterns[profile["reasoning_pattern"]] += 1
        styles[profile["interaction_style"]] += 1
        if eg := (div.get("env_group") or signals.get("env_group")):
            env_groups.add(eg)
        if wf := (div.get("workflow_signature") or signals.get("workflow_signature")):
            workflows.add(wf)
    return {
        "unique_env_groups": len(env_groups),
        "unique_workflows": len(workflows),
        "task_family_counts": dict(families),
        "reasoning_pattern_counts": dict(patterns),
        "interaction_style_counts": dict(styles),
        "task_family_entropy_norm": _normalized_entropy(families, len(TASK_FAMILIES)),
    }


def _write_reports(output, records, precheck_only, *, max_per_template=10, rejected_bundles=None):
    for row in records:
        _attach_curation_flags(row)
    selected = [row for row in records if row["selected"]]
    retained = [row for row in selected if row["decision"]["status"] in {"passed", "review", "prechecked"}]
    excluded = [row for row in selected if row["decision"]["status"] in {"failed", "invalid"}]
    quality_excluded = [row for row in excluded if row["decision"]["status"] == "failed"]
    rl_selected, rl_stats = ([], {"selected_count": 0, "precheck_only": True}) if precheck_only else (
        select_rl_training_tasks(selected, max_per_template=max_per_template)
    )
    usage = Counter()
    for row in records:
        if not row["cached"]:
            usage.update(row.get("usage", {}))
    summary = {
        "grade_version": TASK_GRADE_VERSION,
        "output_dir": str(output),
        "selected": len(selected),
        "dependency_phases": len(records) - len(selected),
        "retained": len(retained),
        "excluded_low_quality": len(quality_excluded),
        "invalid_inputs": sum(row["decision"]["status"] == "invalid" for row in selected),
        "corrupt_inputs": sum(
            row["decision"]["status"] == "invalid" and not row.get("missing_qualified_reward")
            for row in selected
        ),
        "draft_only_inputs": sum(
            row["decision"]["status"] == "invalid" and bool(row.get("missing_qualified_reward"))
            for row in selected
        ),
        "review_needed": sum(row["decision"]["status"] == "review" for row in selected),
        "status_counts": dict(Counter(row["decision"]["status"] for row in selected)),
        "verdict_counts": dict(Counter(row["decision"]["verdict"] for row in selected)),
        "rubric_failures": dict(Counter(key for row in quality_excluded for key in row["decision"]["failed_rubrics"])),
        "tier_counts": dict(Counter(row["decision"]["rl_tier"] for row in retained)),
        "diversity": _corpus_diversity_summary(retained),
        "rl_training": rl_stats,
        "cached": sum(row["cached"] for row in records),
        "usage": dict(usage),
        "precheck_only": precheck_only,
        "issues": [
            {"lifecycle_id": row["lifecycle_id"], "phase": row["phase"], "path": row["path"],
             "error": row.get("error"), **row["decision"]}
            for row in selected if row["decision"]["status"] != "passed"
        ],
    }
    entries = lambda rows: [
        {"lifecycle_id": row["lifecycle_id"], "phase": row["phase"], "path": row["path"],
         "input_sha256": row.get("input_sha256"),
         "grade_fcn_sha256": row.get("grade_fcn_sha256"), **row["decision"]}
        for row in rows
    ]
    rl_entries = [
        {
            "lifecycle_id": row["lifecycle_id"],
            "phase": row["phase"],
            "path": row["path"],
            "input_sha256": row.get("input_sha256"),
            "grade_fcn_sha256": row.get("grade_fcn_sha256"),
            **row["decision"],
            "challenge_tier": _challenge_tier(row.get("rubrics")),
            "semantic_profile": row.get("semantic_profile") or default_semantic_profile(
                row.get("static_signals"), challenge_tier=_challenge_tier(row.get("rubrics"))
            ),
            "env_group": (row.get("diversity_signature") or {}).get("env_group")
            or (row.get("static_signals") or {}).get("env_group"),
            "workflow_signature": (row.get("diversity_signature") or {}).get("workflow_signature")
            or (row.get("static_signals") or {}).get("workflow_signature"),
        }
        for row in rl_selected
    ]
    summary.update(summarize_grade_records(
        records, precheck_only=precheck_only, rejected_bundles=rejected_bundles,
    ))
    atomic_write(output / "summary.json", summary)
    atomic_write(output / "retained_tasks.json", {"tasks": entries(retained)})
    atomic_write(output / "rl_training_tasks.json", {"grade_version": TASK_GRADE_VERSION, "tasks": rl_entries})
    atomic_write(output / "excluded_tasks.json", {"tasks": entries(excluded)})
    atomic_write(output / "source_exclusions.json", {"grade_version": TASK_GRADE_VERSION, "sources": [],
                                                     "tasks": entries(quality_excluded)})
    return summary


def _summarize_saved(phases, rejected_bundles):
    """Account for every selected phase without executing graders or calling a model."""
    records, unavailable = [], []
    for phase in phases:
        if not phase.selected:
            continue
        path = phase.folder / GRADE_FILENAME
        # Draft-only inputs have no reward bytes to hash. Count the missing
        # evaluator directly, without trusting any saved safety flags.
        if not (phase.folder / 'reward.py').is_file():
            row = dict(lifecycle_id=phase.lifecycle_id, phase=phase.phase,
                       missing_qualified_reward=(phase.folder / 'reward_draft.py').is_file(),
                       decision=dict(status='invalid', verdict='exclude_invalid_input'))
        else:
            row = load_fresh_phase_grade(phase.folder.parent, phase.phase)
            decision = (row or {}).get('decision')
            if (not isinstance(decision, dict) or row.get('lifecycle_id') != phase.lifecycle_id
                    or row.get('phase') != phase.phase or not isinstance(decision.get('verdict'), str)
                    or decision.get('status') not in ('passed', 'failed', 'review', 'invalid', 'prechecked')
                    or decision.get('rl_tier') not in (None, 'S', 'A', 'sft_only')
                    or not isinstance(decision.get('failed_rubrics'), list)
                    or not all(isinstance(k, str) for k in decision['failed_rubrics'])
                    or type(decision.get('sft_reference_safe')) is not bool
                    or type(decision.get('eval_grade_safe')) is not bool
                    or (decision['eval_grade_safe'] and (decision['status'], decision['verdict']) != ('passed', 'retain'))):
                unavailable.append({'path': str(path), 'reason': 'stale_or_invalid' if path.exists() else 'missing'})
                continue
        records.append(dict(row, path=str(phase.folder), selected=True, cached=True))
    summary = summarize_grade_records(records, rejected_bundles=rejected_bundles)
    summary.update(summarize_only=True, scanned=len(records) + len(unavailable), unavailable=unavailable,
                   unavailable_counts=dict(Counter(x['reason'] for x in unavailable)),
                   judge_models=dict(Counter(str(r['model']) for r in records if r.get('model'))),
                   cached=sum(bool(r.get('cached')) for r in records))
    return summary


async def grade_paths(paths, *, output_dir=None, summary_path=None, provider="deepseek", model=None, endpoint=None,
                      api_key_env=None, reasoning_effort=None, concurrency=8,
                      precheck_only=False, force=False, retry_review=False,
                      skip_dependencies=False,
                      max_input_chars=DEFAULT_MAX_INPUT_CHARS, max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
                      max_per_template=10, timeout=600, summarize_only=False):
    """Grade in-place by default, or keep input bundles unchanged with external cohort reports."""
    if (concurrency < 1 or max_input_chars < 1 or max_output_tokens < 1
            or max_per_template < 1 or timeout <= 0):
        raise ValueError("Invalid concurrency, input/output/template budget, or timeout")
    if reasoning_effort is None and provider in ("deepseek", "deepseek-pro"):
        reasoning_effort = DEFAULT_REASONING_EFFORT
    reasoning_effort = _reasoning_effort(provider, reasoning_effort)
    rejected_bundles: list[RejectedBundle] = []
    phases = scan_task_phases(paths, rejected_bundles=rejected_bundles)
    output = Path(output_dir).resolve() if output_dir is not None else None
    bundle_roots = {folder.parent for phase in phases for folder in (phase.folder, *phase.mirror_folders)}
    if skip_dependencies:
        # Explicit phase targets only: ancestors stay available for the judge packet,
        # but were already graded and are not re-judged with the current model.
        phases = [phase for phase in phases if phase.selected]
    if output is not None:
        report_paths = [_report_path(output, phase.lifecycle_id, phase.phase).resolve() for phase in phases]
        if any(path.is_relative_to(root) for path in (output, *report_paths) for root in bundle_roots):
            raise ValueError("Reports must be outside the input task bundles")
    if summary_path is not None and any(Path(summary_path).resolve().is_relative_to(root) for root in bundle_roots):
        raise ValueError("Summary must be outside the input task bundles")
    if summarize_only:
        if output is not None or precheck_only or force or retry_review:
            raise ValueError('Summarize-only reads in-place grades; use only --summary-path for output')
        summary = _summarize_saved(phases, rejected_bundles)
        if summary_path is not None:
            atomic_write(Path(summary_path), summary)
        return summary
    config = {} if precheck_only else _model_settings(provider, model, endpoint, api_key_env)
    client = None
    if not precheck_only:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(base_url=config["endpoint"], api_key=os.environ[config["api_key_env"]],
                             timeout=timeout, max_retries=0,
                             default_headers={"Accept-Encoding": "identity"})
    semaphore = asyncio.Semaphore(concurrency)

    async def one(phase):
        destination = (_report_path(output, phase.lifecycle_id, phase.phase)
                       if output is not None else phase.folder / GRADE_FILENAME)
        record = {"grade_version": TASK_GRADE_VERSION, "lifecycle_id": phase.lifecycle_id,
                  "phase": phase.phase, "path": str(phase.folder), "prior_phases": list(phase.prior_phases),
                  "mirror_folders": [str(m) for m in phase.mirror_folders],
                  "selected": phase.selected, "cached": False, "rubrics": [], "errors": {}, "usage": {},
                  "confirmation": None, "model": config.get("model"), "grade_fcn_sha256": None,
                  "judge_config": {"provider": provider, "model": config.get("model"),
                                   "reasoning_effort": reasoning_effort,
                                   "max_output_tokens": max_output_tokens, "max_input_chars": max_input_chars},
                  "reasoning_effort": reasoning_effort,
                  "self_decision": {"status": "review", "verdict": "retain_for_review", "rl_tier": None,
                                    "owner": "quality_review", "failed_rubrics": []}}
        async with semaphore:
            try:
                packet = build_judge_packet(phase)
                record.update({key: packet[key] for key in (
                    "input_sha256", "grade_fcn_sha256", "precheck", "static_signals",
                )})
                record["mirror_input_sha256"] = {
                    str(mirror): phase_input_sha256(mirror) for mirror in phase.mirror_folders
                }
                record["authoring_diagnostics"] = packet.get("authoring_diagnostics") or {}
                record["diversity_signature"] = (packet.get("validation_evidence") or {}).get("diversity_signature") or {}
                payload = json.dumps({key: value for key, value in packet.items()
                                      if key != "validation_evidence"}, ensure_ascii=False)
                record["input_chars"] = len(payload) + len(PROMPT)
                record["cache_key"] = sha256_json({
                    "version": TASK_GRADE_VERSION,
                    "prompt": PROMPT,
                    "evidence_prompt": EVIDENCE_PROMPT,
                    "confirmation_prompt": CONFIRM_PROMPT,
                    "input": packet["input_sha256"],
                    "model": config.get("model"),
                    "endpoint": config.get("endpoint"),
                    "reasoning_effort": reasoning_effort,
                    "max_output_tokens": max_output_tokens,
                    "max_input_chars": max_input_chars,
                })
                saved = None
                if not precheck_only and packet["precheck"]["passed"] and destination.is_file():
                    try:
                        saved = json.loads(destination.read_text(encoding="utf-8"))
                        if isinstance(saved, dict):
                            record["adjudication"] = saved.get("adjudication")
                        else:
                            saved = None
                    except (OSError, ValueError):
                        pass
                quarantine = packet["precheck"].get("quarantine")
                if not packet["precheck"]["passed"]:
                    record["error"] = packet["precheck"]["error"]
                    record["self_decision"].update(status="invalid", verdict="exclude_invalid_input",
                                                   owner=packet["precheck"]["owner"], rl_tier=None)
                elif quarantine is not None:
                    record["error"] = quarantine["reason"]
                    record["self_decision"].update(
                        status="failed",
                        verdict="exclude_low_quality",
                        owner=quarantine["owner"],
                        rl_tier=None,
                        failed_rubrics=list(quarantine["failed_rubrics"]),
                    )
                elif precheck_only:
                    record["self_decision"].update(status="prechecked", verdict="retain_prechecked")
                elif record["input_chars"] > max_input_chars:
                    record["error"] = (
                        f"Evidence and rubric prompt have {record['input_chars']} characters; "
                        f"limit is {max_input_chars}. Increase --max-input-chars with sufficient model context."
                    )
                else:
                    cached = None
                    if not force and saved is not None:
                        try:
                            parsed = parse_task_grade(saved)
                            candidates = [row["id"] for row in parsed["rubrics"]
                                          if row["status"] == "failed" and row["id"] != "rl_challenge"]
                            confirmation = saved.get("confirmation")
                            checked = (parse_task_grade({"rubrics": confirmation.get("rubrics")}, requested=candidates)
                                       if candidates and isinstance(confirmation, dict) else None)
                            confirmation_ok = not candidates or (
                                checked is not None and not checked["errors"] and not confirmation.get("errors"))
                            llm_status = (saved.get("llm_self_decision") or saved.get("self_decision") or {}).get("status")
                            review_reusable = not (retry_review and llm_status == "review")
                            if (saved.get("input_sha256") == record["input_sha256"]
                                    and saved.get("grade_fcn_sha256") == record["grade_fcn_sha256"]
                                    and saved.get("cache_key") == record["cache_key"] and not saved.get("errors")
                                    and not parsed["errors"] and confirmation_ok and review_reusable):
                                cached = saved
                        except (OSError, ValueError, AttributeError, KeyError, TypeError):
                            pass
                    if cached is not None:
                        record.update(
                            rubrics=cached["rubrics"],
                            errors={},
                            usage=cached.get("usage", {}),
                            confirmation=cached.get("confirmation"),
                            raw_responses=cached.get("raw_responses", []),
                            semantic_profile=parsed.get("semantic_profile"),
                            graded_at=cached.get('graded_at'),
                            cached=True,
                        )
                    else:
                        judged = await judge_task(
                            client,
                            packet,
                            model=config["model"],
                            reasoning_effort=reasoning_effort,
                            max_output_tokens=max_output_tokens,
                            max_input_chars=max_input_chars,
                            transport_retries=5,
                        )
                        record.update(judged)
                        record['graded_at'] = utc_now()
                    if not record.get("semantic_profile"):
                        record["semantic_profile"] = default_semantic_profile(
                            packet["static_signals"],
                            challenge_tier=_challenge_tier(record["rubrics"]),
                        )
                    record["self_decision"] = _decision(
                        record["rubrics"],
                        record["errors"],
                        packet["static_signals"]["subgoal_count"],
                        record.get("confirmation"),
                        static_signals=packet["static_signals"],
                        authoring_diagnostics=record["authoring_diagnostics"],
                    )
            except Exception as exc:
                record["error"] = f"{type(exc).__name__}: {exc}"
                own_files = ("task.md", "reward.py", "task.json", "state.json")
                if (
                    isinstance(exc, FileNotFoundError)
                    and not (phase.folder / "reward.py").is_file()
                    and (phase.folder / "reward_draft.py").is_file()
                    and all((phase.folder / name).is_file() for name in ("task.md", "task.json", "state.json"))
                ):
                    record["missing_qualified_reward"] = True
                if not record.get("precheck", {}).get("passed") and (
                        isinstance(exc, ValueError) or any(not (phase.folder / name).is_file() for name in own_files)):
                    record["self_decision"].update(status="invalid", verdict="exclude_invalid_input", owner="input")
                if not record.get("grade_fcn_sha256"):
                    try:
                        record["grade_fcn_sha256"] = sha256((phase.folder / "reward.py").read_bytes()).hexdigest()
                    except OSError:
                        pass  # Absent sources have no fabricated identity.
            if not precheck_only and record["self_decision"]["status"] != "invalid":
                # A prior manual dismissal cannot override newly confirmed quarantine
                # evidence (including a current saved assessment drop).
                decision = (None if record.get("precheck", {}).get("quarantine")
                            else _adjudicated_decision(record))
                if decision is not None:
                    record["llm_self_decision"] = record["self_decision"]
                    record["self_decision"] = decision
                else:
                    record.pop("adjudication", None)
            record["decision"] = dict(record["self_decision"])
            _attach_curation_flags(record)
            if not precheck_only and output is not None:
                atomic_write(destination, record)
            elif not precheck_only and phase.folder.is_dir():
                # Persist cacheable self-evidence, but do not certify history until the
                # cohort pass below has reviewed every ancestor (even if interrupted).
                _apply_history([record])
                atomic_write(destination, _grade_payload(record))
                for mirror_dir in phase.mirror_folders:
                    if mirror_dir.is_dir() and (m_payload := _mirror_grade_payload(record, mirror_dir)) is not None:
                        atomic_write(mirror_dir / GRADE_FILENAME, m_payload)
            print(f"{phase.lifecycle_id}/{phase.phase}: self={record['self_decision']['verdict']}"
                  f"{' (cached)' if record['cached'] else ''}", flush=True)
            return record

    try:
        records = await asyncio.gather(*(one(phase) for phase in phases))
    finally:
        if client is not None:
            await client.close()
    _apply_history(_dependency_history_context(records) if skip_dependencies else records)
    if not precheck_only:
        for row in records:
            phase_dir = Path(row["path"])
            if output is not None:
                atomic_write(_report_path(output, row["lifecycle_id"], row["phase"]), row)
            elif phase_dir.is_dir():
                atomic_write(phase_dir / GRADE_FILENAME, _grade_payload(row))
                for m_str in row.get("mirror_folders") or []:
                    m_dir = Path(m_str)
                    if m_dir.is_dir() and (m_payload := _mirror_grade_payload(row, m_dir)) is not None:
                        atomic_write(m_dir / GRADE_FILENAME, m_payload)
    if output is not None:
        summary = _write_reports(output, records, precheck_only, max_per_template=max_per_template,
                                 rejected_bundles=rejected_bundles)
    else:
        summary = summarize_grade_records(records, precheck_only=precheck_only, rejected_bundles=rejected_bundles)
        _, rl_stats = ([], {"selected_count": 0, "precheck_only": True}) if precheck_only else (
            select_rl_training_tasks([row for row in records if row["selected"]], max_per_template=max_per_template)
        )
        retained = [row for row in records if row["selected"] and row["decision"]["status"] in {"passed", "review", "prechecked"}]
        summary.update(diversity=_corpus_diversity_summary(retained), rl_training=rl_stats)
    if summary_path is not None:
        atomic_write(Path(summary_path), summary)
    return summary
