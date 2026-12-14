"""Offline observations of generated tasks. Never imports generated or runtime code."""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import unicodedata

from src.analysis.query_writing import METHOD as WRITING_METHOD, WRITING_DIMENSIONS, WRITING_LABELS, writing_features


REQUIRED_INPUTS = [
    "tasks/ (or task/): run.json, status.json, plan.json, lifecycle.json and all phase artifacts",
    "tasks/<batch>/logs/{ScenGen,QueryGen,GradeGen}/: finalized structured agent logs, including _discarded",
    "data/slime_rl/: actual exported JSONL rows and process_data manifest.json for cohort attribution",
    "configs/environment_config.json and configs/ecosystem_config.json (or explicit alternate registries)",
    "Frozen task envs/*.py, and matching sketches with explicit writes metadata for read/write coverage",
    "envs_verified/logs/ and operation reports when library construction cost is part of the requested cohort",
    "Stage logs/<stage>/ and logs/<stage>/in_progress/ _telemetry rows for per-agent wall time, retries and request cost; older logs lack them",
]
TELEMETRY_BUCKET = "_telemetry"
TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "cache_hit_tokens", "reasoning_tokens")
BUILTINS = {"author", "clock"}


def known(value, reason=""):
    return {"status": "known", "value": value, "reason": reason}


def unknown(reason):
    return {"status": "unknown", "value": None, "reason": reason}


def obj(value):
    return value if isinstance(value, dict) else {}


def seq(value):
    return value if isinstance(value, list) else []


def strings(value):
    return sorted(set(x for x in seq(value) if isinstance(x, str) and x))


def numeric(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def strict_json(text):
    def reject(value):
        raise ValueError("non-finite JSON number: " + value)
    def finite_float(value):
        number = float(value)
        return number if math.isfinite(number) else reject(value)
    return json.loads(text, parse_constant=reject, parse_float=finite_float)


@dataclass
class PhaseObservation:
    lifecycle_id: str
    phase_id: str
    folder_phase: str | None
    source: str
    status: dict
    planned_systems: dict
    actual_systems: dict
    valid_task: dict
    qualified_grader: dict
    qualification_receipt: dict
    reference_calls: dict
    reference_steps: dict
    tools: dict
    judges: dict
    grade_status: dict
    grade_error: str
    query: dict
    discarded_candidates: int = 0
    candidate_judges: list = field(default_factory=list)
    candidate_rejections: list = field(default_factory=list)
    repair_lineage: list = field(default_factory=list)
    assessment: dict = field(default_factory=lambda: unknown("No assessment review persisted"))
    skip_reason: dict = field(default_factory=lambda: unknown("No skipped-phase reason persisted"))
    repair_count: dict = field(default_factory=lambda: unknown("No exhaustive repair counter; lineage markers cover binding repair only"))
    writing_style: dict = field(default_factory=lambda: {key: unknown("No writing quota label persisted") for key in WRITING_DIMENSIONS})
    writing_features: dict = field(default_factory=lambda: unknown("No committed query text"))
    goal_kind: dict = field(default_factory=lambda: unknown("No goal kind persisted"))
    goal_dependencies: dict = field(default_factory=lambda: unknown("No goal dependencies persisted"))
    goal_dependencies_used: dict = field(default_factory=lambda: unknown("Need declared goal dependencies and a saved executed-reference check"))
    missing_goal_systems: dict = field(default_factory=lambda: unknown("Need declared goal dependencies and a saved executed-reference check"))


@dataclass
class LifecycleObservation:
    source: str
    lifecycle_id: str | None
    format: str
    outcome: dict
    ecosystem: dict
    planned_phase_count: dict
    phases: list[PhaseObservation] = field(default_factory=list)


class Reader:
    def __init__(self):
        self.issues = []
        self.files = set()

    def issue(self, path, reason):
        self.issues.append({"path": str(path), "reason": reason})

    def json(self, path, *, required=False):
        path = Path(path)
        if not path.is_file():
            if required:
                self.issue(path, "missing artifact")
            return None
        self.files.add(path.resolve())
        try:
            value = strict_json(path.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError("expected JSON object")
            return value
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            self.issue(path, f"unparseable: {type(exc).__name__}: {exc}")
            return None

    def text(self, path):
        path = Path(path)
        if not path.is_file():
            return unknown("Missing task text")
        self.files.add(path.resolve())
        try:
            return known(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            self.issue(path, f"unreadable text: {exc}")
            return unknown("Unreadable task text")


def inside(path, root):
    return path.resolve().is_relative_to(root.resolve())


def safe_child(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        return None
    result = root / relative
    return result if inside(result, root) else None


def discover(roots, reader):
    batches, raw = set(), set()
    for item in roots:
        root = Path(item).resolve()
        if not root.exists():
            reader.issue(root, "input does not exist")
            continue
        if root.is_file():
            if root.name in {"lifecycle.json", "run.json", "plan.json", "status.json"}:
                batches.add(root.parent)
            elif root.name == "task.json" and (root.parent.parent / "lifecycle.json").is_file():
                batches.add(root.parent.parent)
            else:
                raw.add(root)
            continue
        if (root.parent / "lifecycle.json").is_file() and root.name.startswith("phase_"):
            batches.add(root.parent)
            continue
        candidates = [root, *(p for p in root.rglob("*") if p.is_dir() and inside(p, root))]
        for folder in candidates:
            if any((folder / name).is_file() for name in ("run.json", "lifecycle.json", "plan.json", "status.json")):
                batches.add(folder.resolve())
        for path in root.glob("*.json"):
            if path.name not in {"run.json", "lifecycle.json", "plan.json", "status.json"}:
                raw.add(path.resolve())
    return sorted(batches), sorted(raw)


def judge_observations(construction):
    results = {}
    judges = obj(construction.get("judges"))
    for name, key in (("review", "accepted"), ("forward", "decision"), ("backward", "decision")):
        record = obj(judges.get(name))
        if name == "review" and not record:
            record = obj(construction.get("review"))
        verdict = record.get(key)
        if record.get("status") == "skipped":
            result = {"status": "skipped", "value": None, "reason": record["reason"] if isinstance(record.get("reason"), str) else "Judge explicitly skipped"}
        elif isinstance(verdict, bool):
            result = known("pass" if verdict else "reject")
        else:
            result = unknown("Judge verdict absent or unsupported")
        result["evidence"] = record.get("evidence") or record.get("feedback") or record.get("findings") or []
        results[name] = result
    return results


def read_writing_metadata(phase, record, construction=None):
    labels = record.get("writing_style") if "writing_style" in record else obj(construction).get("writing_style")
    for key in WRITING_DIMENSIONS:
        value = obj(labels).get(key)
        if isinstance(value, str) and value in WRITING_LABELS[key]:
            phase.writing_style[key] = known(value, "Assigned quota label, not independently classified writing")
        elif key in obj(labels):
            phase.writing_style[key] = unknown("Unsupported writing quota label")


def read_goal_metadata(phase, record, dependency_use=None):
    kind = record.get("goal_kind")
    if isinstance(kind, str) and kind.strip():
        phase.goal_kind = known(kind, "Planner label, not an independently classified task goal")
    dependencies = record.get("goal_dependencies")
    if not isinstance(dependencies, dict) or not dependencies or not all(
        isinstance(env, str) and env.strip() and isinstance(reason, str) and reason.strip()
        for env, reason in dependencies.items()
    ):
        return
    if phase.planned_systems["status"] != "known" or not set(dependencies) <= set(phase.planned_systems["value"]):
        phase.goal_dependencies = unknown("Goal dependencies are outside the recorded phase scope")
        return
    phase.goal_dependencies = known(dependencies)
    receipt = obj(dependency_use)
    if all(isinstance(receipt.get(key), list) and all(isinstance(env, str) and env for env in receipt[key])
           for key in ("declared", "used", "missing")):
        declared, used, missing = (set(receipt[key]) for key in ("declared", "used", "missing"))
        if declared == set(dependencies) and missing == declared - used:
            phase.missing_goal_systems = known(sorted(missing), "Recorded executed-reference dependency check")
            phase.goal_dependencies_used = known(not missing, "Recorded executed-reference dependency check, not proof of semantic necessity")
    if phase.goal_dependencies_used["status"] != "known":
        phase.goal_dependencies_used = unknown("No consistent executed-reference dependency check persisted")
        phase.missing_goal_systems = unknown("No consistent executed-reference dependency check persisted")


def normalize_phase(reader, folder, lifecycle_id, phase_id, plan_phase, turn=None):
    source = str(folder)
    folder_phase = folder.name if turn is None else turn.get("phase")
    if turn is None:
        turn = reader.json(folder / "task.json", required=True)
        if turn is None:
            return None
        diagnostics = reader.json(folder / "construction.json", required=True) or {}
        construction = obj(diagnostics.get("construction"))
        candidates = seq(diagnostics.get("candidates"))
        text = reader.text(folder / "task.md")
    else:
        diagnostics = {}
        construction = obj(obj(turn.get("best_task")).get("construction"))
        selected = obj(turn.get("best_task")).get("candidate_index")
        candidates = [x for x in seq(turn.get("tasks")) if obj(x).get("candidate_index") != selected]
        query = obj(turn.get("best_task")).get("query")
        text = known(query) if isinstance(query, str) else unknown("Missing task text")
    best = turn.get("best_task")
    if not isinstance(best, dict):
        reader.issue(source, "unparseable phase: best_task is not an object")
        return None
    covered = strings(best.get("covered"))
    phase_id = covered[0] if len(covered) == 1 else phase_id
    reference = obj(best.get("reference"))
    trajectory = reference.get("trajectory")
    calls, steps, malformed = [], 0, False
    if isinstance(trajectory, list):
        for step in trajectory:
            if not isinstance(step, dict):
                malformed = True
                continue
            if step.get("role") == "assistant":
                steps += 1
                if step.get("tools") is not None and not isinstance(step["tools"], list):
                    malformed = True
                for call in seq(step.get("tools")):
                    name = obj(call).get("name")
                    if isinstance(name, str) and name:
                        calls.append(name)
                    else:
                        malformed = True
    actual, unmapped = set(), []
    planned = strings(plan_phase.get("envs"))
    for name in calls:
        prefix, separator, local = name.partition("_")
        if not separator or not local:
            unmapped.append(name)
        elif prefix.lower() not in BUILTINS:
            matching = [env for env in planned if env.lower() == prefix.lower()]
            actual.add(matching[0] if len(matching) == 1 else prefix)
    trace_reason = "Missing reference trajectory" if not isinstance(trajectory, list) else "Malformed reference trajectory" if malformed else ""
    if malformed or (trajectory is not None and not isinstance(trajectory, list)) or (best.get("reference") is not None and not isinstance(best.get("reference"), dict)):
        reader.issue(source, "unparseable reference trajectory or reference object")
    def trace(value):
        return unknown(trace_reason) if trace_reason else known(value)
    decision = obj(reference.get("judge")).get("decision")
    validity = best.get("validity_status")
    valid = known(validity == "valid" and decision) if isinstance(validity, str) and isinstance(decision, bool) else unknown("Need validity_status and Boolean reference.judge.decision")
    trust = best.get("grade_trustworthy")
    qualified = known(trust) if isinstance(trust, bool) else unknown("grade_trustworthy is absent or null")
    receipt = obj(construction.get("qualification"))
    receipt_status = known(receipt["status"], "Recorded receipt only; not requalified or replayed") if isinstance(receipt.get("status"), str) else unknown("No qualification receipt status")
    status = plan_phase.get("status")
    planned_obs = known(planned) if isinstance(plan_phase.get("envs"), list) and all(isinstance(x, str) and x for x in plan_phase["envs"]) else unknown("No valid phase envs list; lifecycle scope is not phase usage")
    actual_obs = trace(sorted(actual))
    if unmapped:
        actual_obs = unknown("Unattributed reference tool names: " + ", ".join(sorted(set(unmapped))))
    phase = PhaseObservation(
        lifecycle_id, phase_id, folder_phase, source,
        known(status) if isinstance(status, str) else unknown("Missing phase status"), planned_obs, actual_obs,
        valid, qualified, receipt_status, trace(len(calls)), trace(steps), trace(calls),
        judge_observations(construction),
        known(best["grade_status"]) if isinstance(best.get("grade_status"), str) else unknown("Missing grade_status"),
        best.get("grade_error") if isinstance(best.get("grade_error"), str) else "", text,
        len(candidates), [judge_observations(obj(obj(x).get("construction"))) for x in candidates],
    )
    constructions = [construction, *(obj(obj(x).get("construction")) for x in candidates)]
    phase.candidate_rejections = [obj(x.get("rejection")) for x in constructions[1:] if isinstance(x.get("rejection"), dict)]
    phase.repair_lineage = [obj(x.get("contract_repair")) for x in constructions if isinstance(x.get("contract_repair"), dict)]
    if isinstance(construction.get("assessment_review"), dict):
        phase.assessment = known(construction["assessment_review"], "Recorded review only; source binding not independently requalified")
    if isinstance(plan_phase.get("skip_reason"), str) and plan_phase["skip_reason"]:
        phase.skip_reason = known(plan_phase["skip_reason"])
    read_goal_metadata(phase, plan_phase, construction.get("goal_dependency_use"))
    read_writing_metadata(phase, plan_phase, construction)
    if text["status"] == "known":
        phase.writing_features = known(writing_features(text["value"]), "Deterministic lexical observations of saved query text")
    return phase


def ecosystem_observation(data, run):
    for value in (data.get("ecosystem"), run.get("ecosystem"), run.get("created_ecosystem"), run.get("reused_ecosystem"), obj(run.get("ecosystem_fallback")).get("selected_ecosystem")):
        name = value.get("name") if isinstance(value, dict) else value
        if isinstance(name, str) and name:
            return known(name, "Explicit saved provenance; not inferred from registry membership")
    return unknown("Selected ecosystem not persisted; membership is not selection provenance")


def normalize_lifecycle(reader, path, data, plan, run, *, bundle):
    scenarios = data.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios or not all(isinstance(x, dict) for x in scenarios):
        reader.issue(path, "unparseable/unsupported lifecycle: expected scenarios list")
        return None
    identity = data.get("id")
    if not isinstance(identity, str) or not identity:
        reader.issue(path, "unparseable lifecycle: missing id")
        return None
    phases = []
    planned_count = 0
    count_known = True
    for scenario in scenarios:
        ladder = scenario.get("phases")
        if not isinstance(ladder, list):
            ladder = seq(plan.get("phases"))
            count_known = bool(ladder)
        planned_count += len(ladder)
        planned = {str(p.get("id", f"phase_{i + 1}")): p for i, p in enumerate(seq(plan.get("phases"))) if isinstance(p, dict)}
        by_id = {}
        for i, record in enumerate(ladder):
            if isinstance(record, dict):
                phase_id = str(record.get("id", f"phase_{i + 1}"))
                by_id[phase_id] = {**obj(planned.get(phase_id)), **record}
        turns = scenario.get("turns")
        if not isinstance(turns, list):
            reader.issue(path, "unparseable lifecycle: turns is not a list")
            continue
        used = set()
        for index, entry in enumerate(turns):
            if bundle and isinstance(entry, str):
                folder = safe_child(path, entry)
                if folder is None:
                    reader.issue(path, f"unsafe phase path: {entry!r}")
                    continue
                task = reader.json(folder / "task.json")
                covered = strings(obj(obj(task).get("best_task")).get("covered"))
                phase_id = covered[0] if len(covered) == 1 else f"phase_{index + 1}"
                phase = normalize_phase(reader, folder, identity, phase_id, obj(by_id.get(phase_id)))
            elif isinstance(entry, dict):
                covered = strings(obj(entry.get("best_task")).get("covered"))
                phase_id = covered[0] if len(covered) == 1 else f"phase_{index + 1}"
                phase = normalize_phase(reader, path, identity, phase_id, obj(by_id.get(phase_id)), entry)
            else:
                reader.issue(path, "unparseable turn: expected folder name or object")
                continue
            if phase:
                phases.append(phase)
                used.add(phase.phase_id)
        for phase_id, record in by_id.items():
            if phase_id not in used:
                phases.append(PhaseObservation(identity, phase_id, None, str(path),
                    known(record.get("status")) if isinstance(record.get("status"), str) else unknown("Missing phase status"),
                    known(strings(record["envs"])) if isinstance(record.get("envs"), list) else unknown("Missing phase envs"),
                    unknown("No committed reference"), unknown("No committed task"), unknown("No committed grader"),
                    unknown("No committed grader"), unknown("No committed reference"), unknown("No committed reference"),
                    unknown("No committed reference"), judge_observations({}), unknown("No committed grader"), "", unknown("No committed request"),
                    skip_reason=known(record["skip_reason"]) if isinstance(record.get("skip_reason"), str) and record["skip_reason"] else unknown("No skipped-phase reason persisted")))
                read_goal_metadata(phases[-1], record)
                read_writing_metadata(phases[-1], record)
    outcome = data.get("outcome")
    return LifecycleObservation(str(path), identity, "task_bundle" if bundle else "legacy_nested_json",
        known(outcome) if isinstance(outcome, str) else unknown("No lifecycle outcome"), ecosystem_observation(data, run),
        known(planned_count) if count_known else unknown("No phase ladder"), phases)


def distribution(values, *, unknown_count=0):
    counts = Counter(values)
    total = sum(counts.values())
    return {"counts": dict(sorted(counts.items(), key=lambda x: str(x[0]))), "observed": total, "unknown": unknown_count,
            "top_share": known(max(counts.values()) / total) if total else unknown("No observed values"),
            "entropy_bits": known(-sum((v / total) * math.log2(v / total) for v in counts.values())) if total else unknown("No observed values")}


def observation_distribution(observations):
    return distribution([x["value"] for x in observations if x["status"] == "known"],
                        unknown_count=sum(x["status"] != "known" for x in observations))


def query_writing_report(phases, committed):
    labels = {
        cohort: {key: observation_distribution([p.writing_style[key] for p in rows]) for key in WRITING_DIMENSIONS}
        for cohort, rows in (("planned", phases), ("committed", committed))
    }
    values = [p.writing_features["value"] for p in committed if p.writing_features["status"] == "known"]
    flattened = [{key + "." + term: count for key in ("negation_terms", "protection_terms") for term, count in value[key].items()} |
                 {key: item for key, item in value.items() if key not in {"negation_terms", "protection_terms"}} for value in values]
    template = writing_features("")
    keys = sorted([key for key in template if not isinstance(template[key], dict)] +
                  [key + "." + term for key in ("negation_terms", "protection_terms") for term in template[key]])
    features = {}
    for key in keys:
        observed = [row[key] for row in flattened]
        metric = distribution(observed, unknown_count=len(committed) - len(values))
        if observed and all(numeric(value) for value in observed):
            ordered = sorted(observed)
            middle = len(ordered) // 2
            metric["numeric_summary"] = {
                "min": ordered[0], "median": (ordered[middle] + ordered[(len(ordered) - 1) // 2]) / 2,
                "p90": ordered[math.ceil(0.9 * len(ordered)) - 1], "max": ordered[-1], "sum": sum(ordered),
            }
        features[key] = metric
    return {"method": WRITING_METHOD, "labels": labels, "features_committed": features,
            "committed_queries_observed": len(values), "committed_queries_unknown": len(committed) - len(values)}


def boolean_counts(observations):
    counts = Counter("yes" if x["value"] is True else "no" if x["value"] is False else "unknown" for x in observations)
    return {key: counts[key] for key in ("yes", "no", "unknown")}


def text_ngrams(text, size=3):
    tokens = re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())
    return set(tuple(tokens[i:i + size]) for i in range(max(1, len(tokens) - size + 1))) if tokens else set()


def duplicate_report(phases, threshold):
    items = [(p, text_ngrams(p.query["value"])) for p in phases if p.query["status"] == "known" and p.query["value"].strip()]
    pairs = []
    for i, (left, a) in enumerate(items):
        for right, b in items[i + 1:]:
            similarity = len(a & b) / len(a | b) if a | b else 1.0
            if similarity >= threshold:
                pairs.append({"left": left.source + ":" + left.phase_id, "right": right.source + ":" + right.phase_id, "jaccard": similarity})
    return {"method": "NFKC casefold word-trigram exact Jaccard; lexical signal, not semantic equivalence", "threshold": threshold,
            "texts_observed": len(items), "texts_unknown_or_empty": len(phases) - len(items), "pairs": pairs,
            "comparisons": len(items) * (len(items) - 1) // 2,
            "affected_text_fraction": known(len({x[key] for x in pairs for key in ("left", "right")}) / len(items)) if items else unknown("No nonempty task text"),
            "matching_pair_fraction": known(len(pairs) / (len(items) * (len(items) - 1) // 2)) if len(items) > 1 else unknown("Need at least two task texts")}


def ast_tools(source):
    tree = ast.parse(source)
    tools = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.name.startswith("_"):
            continue
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            name = target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else ""
            if name != "tool":
                continue
            writes = None
            if isinstance(decorator, ast.Call):
                for keyword in decorator.keywords:
                    if keyword.arg == "writes" and isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                        writes = keyword.value.value
            tools[node.name] = writes
    return tools


def source_inventory(reader, env, source, expected, registry_root=None):
    try:
        content = source.read_bytes()
        reader.files.add(source.resolve())
        digest = hashlib.sha256(content).hexdigest()
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)):
            raise ValueError("unsupported source hash identity")
        if expected is not None and digest != expected:
            raise ValueError("source hash mismatch")
        prefix = env.lower() + "_"
        tools = {(name[len(prefix):] if name.lower().startswith(prefix) else name): writes for name, writes in ast_tools(content).items()}
        metadata_reason = "No source-matching sketch effects metadata or explicit decorator effects"
        if registry_root is not None:
            sketch_path = source.parent.parent / "sketches" / (env + ".json")
            if inside(sketch_path, registry_root) and sketch_path.is_file():
                sketch = reader.json(sketch_path) or {}
                for record in seq(sketch.get("tools")):
                    record = obj(record)
                    if not isinstance(record.get("name"), str):
                        reader.issue(sketch_path, "unparseable sketch tool name")
                    if isinstance(record.get("name"), str) and record["name"] in tools and isinstance(record.get("writes"), bool):
                        tools[record["name"]] = record["writes"]
                metadata_reason = "Explicit writes metadata in source-matching registry sketch; no heuristic name classification"
        return digest, {"environment": env, "source_sha256": known(digest), "all_tools": known(sorted(tools)),
                        "tool_writes": tools, "observed_tools": Counter(), "calls": Counter(), "effect_metadata": metadata_reason}
    except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError) as exc:
        reader.issue(source, "tool coverage: " + str(exc))
        return "unreadable:" + str(source), {"environment": env, "source_sha256": unknown(str(exc)), "all_tools": unknown("Unusable source"), "observed_tools": Counter(), "calls": Counter()}


def tool_coverage(reader, batches, lifecycles, registry, registry_root):
    versions = {}
    registry_versions = {}
    inventory = {}
    if registry_root is not None:
        for env, entry in sorted(registry.items()):
            source = safe_child(registry_root, obj(entry).get("path"))
            if source is None:
                reader.issue(str(registry_root), "unsafe or missing registry source path for " + env)
                continue
            digest, row = source_inventory(reader, env, source, obj(entry).get("code_sha256"), registry_root)
            inventory[(env, digest)] = row
            registry_versions[(env.lower(), digest)] = row
    batch_by_source = {str(p): p for p in batches}
    for lifecycle in lifecycles:
        folder = batch_by_source.get(lifecycle.source)
        if folder:
            header = reader.json(folder / "lifecycle.json") or {}
            for env, binding in obj(header.get("environment_bindings")).items():
                source = safe_child(folder, obj(binding).get("path"))
                if source is not None:
                    versions[(lifecycle.source, env.lower())] = (env, source, obj(binding).get("sha256"))
    rows = inventory
    frozen_cache = {}
    for lifecycle in lifecycles:
        for phase in lifecycle.phases:
            if phase.tools["status"] != "known":
                continue
            for full_name in phase.tools["value"]:
                prefix, separator, local = full_name.partition("_")
                if not separator or prefix.lower() in BUILTINS:
                    continue
                version = versions.get((lifecycle.source, prefix.lower()))
                if version is None:
                    env = next((name for name in registry if name.lower() == prefix.lower()), prefix)
                    key = (env, "unknown")
                    row = rows.setdefault(key, {"environment": env, "source_sha256": unknown("No frozen source binding for this trace"), "all_tools": unknown("Cannot substitute current registry tools for historical source"), "observed_tools": Counter(), "calls": Counter(), "reason": "No source-bound denominator"})
                else:
                    env, source, expected = version
                    cache_key = (str(source.resolve()), canonical(expected))
                    if cache_key not in frozen_cache:
                        frozen_cache[cache_key] = source_inventory(reader, env, source, expected)
                    digest, candidate = frozen_cache[cache_key]
                    key = (env, digest)
                    matched = registry_versions.get((env.lower(), digest))
                    row = rows.setdefault(key, matched if matched is not None else candidate)
                row["observed_tools"][local] += 1
                writes = row.get("tool_writes", {}).get(local)
                row["calls"]["write" if writes is True else "read" if writes is False else "unknown"] += 1
    for row in rows.values():
        observed = sorted(row["observed_tools"])
        row["tool_call_counts"] = dict(sorted(row.pop("observed_tools").items()))
        row["observed_tools"] = observed
        all_tools = row["all_tools"]
        if all_tools["status"] == "known" and all_tools["value"]:
            denominator = set(all_tools["value"])
            row["coverage"] = known(len(set(observed) & denominator) / len(denominator))
            row["unrecognized_tools"] = sorted(set(observed) - denominator)
        else:
            row["coverage"] = unknown("No nonempty source-bound public @tool denominator")
        counts = row.pop("calls")
        row["read_write_calls"] = {key: counts[key] for key in ("read", "write", "unknown")}
        measured = counts["read"] + counts["write"]
        row["read_write_ratio"] = known(counts["read"] / counts["write"]) if counts["write"] else unknown("No explicitly classified write calls; names/docstrings do not prove effects")
        row["classified_call_fraction"] = known(measured / sum(counts.values())) if counts else unknown("No calls")
        row.pop("tool_writes", None)
    return [rows[key] for key in sorted(rows)]


def log_files(roots):
    """Finalized logs, and in_progress snapshots that are read only for telemetry rows."""
    finals, snapshots = set(), set()
    for root in roots:
        root = Path(root).resolve()
        if root.is_file():
            (snapshots if "in_progress" in root.parts else finals).add(root)
        elif root.is_dir():
            for path in root.rglob("*.json"):
                if inside(path, root):
                    (snapshots if "in_progress" in path.parts else finals).add(path.resolve())
    return sorted(finals), sorted(snapshots - finals)


class Ledger:
    """Telemetry rows unioned by identity, so snapshots, finals and copies count once."""

    def __init__(self, reader):
        self.reader = reader
        self.runs, self.requests, self.retries = {}, {}, {}

    def _keep(self, table, key, row, path):
        if not isinstance(key, str) or not key:
            self.reader.issue(path, "telemetry row without identity")
        elif key not in table:
            table[key] = row
        elif canonical(table[key]) != canonical(row):
            self.reader.issue(path, f"conflicting telemetry row {key}; first copy kept")

    def add(self, path, rows):
        for row in seq(rows):
            row = obj(row)
            if row.get("kind") == "agent_run":
                if not isinstance(row.get("run_id"), str) or not row["run_id"]:
                    self.reader.issue(path, "telemetry row without identity")
                    continue
                requests = [obj(x) for x in seq(row.get("requests"))]
                self._keep(self.runs, row.get("run_id"), {**row, "requests": [x.get("request_id") for x in requests]}, path)
                for request in requests:
                    self._keep(self.requests, request.get("request_id"), {**request, "run_id": row.get("run_id")}, path)
            elif row.get("kind") == "retry":
                self._keep(self.retries, row.get("event_id"), row, path)
            else:
                self.reader.issue(path, "unsupported telemetry row")

    def summarize(self):
        groups = defaultdict(lambda: {"runs": [], "requests": [], "retry_events": []})
        for run in self.runs.values():
            groups[(str(run.get("stage")), str(run.get("agent")))]["runs"].append(run)
        for request in self.requests.values():
            run = self.runs[request["run_id"]]
            groups[(str(run.get("stage")), str(run.get("agent")))]["requests"].append(request)
        for event in self.retries.values():
            groups[(str(event.get("stage")), str(event.get("agent")))]["retry_events"].append(event)
        rows = [{"stage": stage, "agent": agent, **telemetry_summary(**group)} for (stage, agent), group in sorted(groups.items())]
        return rows, telemetry_summary(list(self.runs.values()), list(self.requests.values()), list(self.retries.values()))


def telemetry_summary(runs, requests, retry_events):
    retries = Counter()
    for run in runs:
        for category, count in obj(run.get("retries")).items():
            if numeric(count):
                retries[category] += count
    retries.update(str(x.get("category")) for x in retry_events)
    durations = [x["duration_seconds"] for x in runs if numeric(x.get("duration_seconds"))]
    measured = [obj(x.get("usage")) for x in requests if isinstance(x.get("usage"), dict)]
    missing = [x for x in requests if not all(numeric(obj(x.get("usage")).get(name)) for name in ("prompt_tokens", "completion_tokens"))]
    reason = f"{len(missing)} request(s) have missing, incomplete or uncaptured usage" if missing else "No request telemetry" if not runs and not requests else ""
    tokens = {}
    for name in (*TOKEN_FIELDS, "total_tokens"):
        values = [(x["prompt_tokens"] + x["completion_tokens"] if all(numeric(x.get(key)) for key in ("prompt_tokens", "completion_tokens")) else None)
                  if name == "total_tokens" else x.get(name) for x in measured]
        observed = [v for v in values if numeric(v)]
        gap = reason or (f"{len(values) - len(observed)} request(s) lack {name}" if len(observed) < len(values) else "")
        tokens[name] = {"observed_sum": sum(observed), "known_requests": len(observed),
                        "total": unknown(gap) if gap else known(sum(observed))}
    by_currency, unpriced = defaultdict(float), 0
    for request in requests:
        if isinstance(request.get("usage"), dict) and numeric(request.get("cost")) and isinstance(request.get("currency"), str):
            by_currency[request["currency"]] += request["cost"]
        elif isinstance(request.get("usage"), dict):
            unpriced += 1
    cost_gap = reason or (f"{unpriced} request(s) have no configured price" if unpriced else "")
    return {
        "agent_runs": len(runs), "outcomes": dict(sorted(Counter(str(x.get("outcome")) for x in runs).items())),
        "wall_seconds": known(sum(durations), "Sum of elapsed agent-run durations including gate waiting, backoff and tool time; concurrent runs overlap") if len(durations) == len(runs) and runs else unknown("No complete agent-run durations"),
        "retries": dict(sorted(retries.items())), "requests": len(requests),
        "requests_failed": sum(x.get("outcome") != "ok" for x in requests),
        "requests_missing_usage": len(missing),
        "requests_missing_usage_ok": sum(x.get("outcome") == "ok" and x.get("usage_status") != "unsupported_transport" for x in missing),
        "requests_usage_unsupported": sum(x.get("usage_status") == "unsupported_transport" for x in requests),
        "tokens": tokens,
        "cost": {"observed_by_currency": dict(sorted(by_currency.items())), "unpriced_requests": unpriced,
                 "total": unknown(cost_gap) if cost_gap else known(dict(sorted(by_currency.items())), "Configured prices snapshotted per request")},
    }


def log_usage(reader, roots):
    finals, snapshots = log_files(roots)
    groups = defaultdict(list)
    ledger = Ledger(reader)
    ledger_backed = 0
    for path in [*finals, *snapshots]:
        data = reader.json(path)
        if data is None:
            continue
        ledger.add(path, data.get(TELEMETRY_BUCKET))
        if path in snapshots:
            continue
        for bucket, records in data.items():
            if bucket == TELEMETRY_BUCKET:
                continue
            for entry in seq(records):
                if not isinstance(entry, dict):
                    reader.issue(path, "unparseable agent log entry")
                    entry = {}
                usage = obj(entry.get("usage"))
                if "telemetry_schema" in usage:
                    ledger_backed += 1 # Its requests are ledger rows; adding the summary would count them twice
                    continue
                agent = entry.get("agent") if isinstance(entry.get("agent"), str) else "unknown"
                groups[(path.parent.name, agent)].append(usage)
    fields = ("requests", "prompt_tokens", "completion_tokens", "reasoning_tokens", "total_tokens", "cache_hit_tokens", "cache_miss_tokens", "cost")
    def summarize(records):
        result = {"usage_records": len(records)}
        for name in fields:
            observed = [x[name] for x in records if numeric(x.get(name))]
            result[name] = {"observed_sum": sum(observed) if observed else None, "known_records": len(observed), "unknown_records": len(records) - len(observed),
                            "total": known(sum(observed)) if records and len(observed) == len(records) else unknown("Missing/non-numeric usage in one or more records" if records else "No finalized usage records")}
        return result
    all_records = [record for records in groups.values() for record in records]
    by_agent, telemetry = ledger.summarize()
    legacy = bool(all_records)
    if not ledger.runs:
        wall = unknown("No agent-run telemetry; legacy logs do not record wall duration and phase clocks are simulated time")
        retries = unknown("No agent-run telemetry; legacy requests, log entries and candidate counts do not identify retries")
    elif legacy:
        wall = retries = unknown("Mixed cohort: legacy usage records have no wall time or retry telemetry; see telemetry for the instrumented part")
    else:
        wall, retries = telemetry["wall_seconds"], known(telemetry["retries"])
    return {"totals": summarize(all_records), "by_stage_agent": [{"stage": stage, "agent": agent, **summarize(records)} for (stage, agent), records in sorted(groups.items())],
            "agent_wall_seconds": wall, "retries": retries,
            "telemetry": {"totals": telemetry, "by_stage_agent": by_agent, "ledger_backed_summaries_excluded": ledger_backed},
            "scope": "Legacy totals: finalized logs without telemetry, _discarded included and attributed batch-wide; unreturned timeout usage is unmeasurable; in_progress snapshots excluded. "
                     "Telemetry: _telemetry rows from finalized logs and in_progress snapshots, unioned by run, request and retry identity; summaries backed by those rows are excluded from legacy totals."}


def combined_total(usage, name):
    """Legacy summaries plus the telemetry ledger; neither covers the other's requests."""
    legacy, ledger = usage["totals"], usage["telemetry"]["totals"]
    if name == "total_tokens":
        parts = [legacy[name]["total"] if legacy["usage_records"] else known(0), ledger["tokens"][name]["total"] if ledger["requests"] else known(0)]
        missing = [x["reason"] for x in parts if x["status"] != "known"]
        return unknown("; ".join(missing)) if missing else known(sum(x["value"] for x in parts))
    if not ledger["requests"]:
        return legacy[name]["total"]
    if legacy["usage_records"]:
        return unknown("Mixed cohort: legacy built-in USD estimates are not combined with configured ledger prices")
    total = ledger["cost"]["total"]
    if total["status"] != "known" or len(total["value"]) != 1:
        return unknown(total["reason"] or "Ledger cost spans several currencies")
    return known(next(iter(total["value"].values())), "Configured " + next(iter(total["value"])) + " prices")


def source_observation(run):
    metadata = obj(run.get("source_provenance"))
    complete = metadata.get("status") == "known" and metadata.get("scheme") == "git-worktree-v1"
    reason = metadata.get("reason") or "Legacy provenance omits untracked source and explicit worktree cleanliness"
    commit = run.get("commit")
    digest = run.get("diff_sha256")
    paths = run.get("dirty_files")
    return {
        "commit": known(commit) if isinstance(commit, str) and re.fullmatch(r"[0-9a-fA-F]{40,64}", commit) else unknown("Git commit unavailable"),
        "worktree_clean": known(run["worktree_clean"]) if complete and type(run.get("worktree_clean")) is bool else unknown(reason),
        "diff_sha256": known(digest) if complete and isinstance(digest, str) and (digest == "" or re.fullmatch(r"[0-9a-f]{64}", digest)) else unknown(reason),
        "dirty_files": known(paths) if complete and isinstance(paths, list) and all(isinstance(x, str) for x in paths) else unknown(reason),
        "scheme": known(metadata["scheme"]) if complete else unknown(reason),
        "require_clean": known(metadata["require_clean"]) if type(metadata.get("require_clean")) is bool else unknown("No clean-worktree switch recorded"),
        "excluded": seq(metadata.get("excluded")),
        "startup": known(metadata["startup"], "Source state checked at CLI entry") if isinstance(metadata.get("startup"), dict) else unknown("No CLI startup snapshot persisted"),
    }


def batch_wall_time(run):
    try:
        start, end = run["started_at"], run["finished_at"]
        start, end = datetime.fromisoformat(start.replace("Z", "+00:00")), datetime.fromisoformat(end.replace("Z", "+00:00"))
        seconds = (end - start).total_seconds()
        if seconds < 0:
            raise ValueError("negative duration")
        return known(seconds, "Latest invocation wall time only; attempts and concurrent stages are not summed")
    except (KeyError, TypeError, AttributeError, ValueError):
        return unknown("Need valid started_at and finished_at in run.json")


def read_exports(reader, paths, identities, run_ids):
    rows, manifests, seen, parse_errors = [], [], set(), 0
    files = set()
    unavailable = []
    jsonl_files_read = 0
    for item in paths:
        path = Path(item).resolve()
        if not path.exists():
            unavailable.append(str(path))
            reader.issue(path, "export input does not exist")
            continue
        if path.is_dir():
            files.update(p.resolve() for p in path.rglob("*.jsonl") if inside(p, path))
            files.update(p.resolve() for p in path.rglob("*manifest*.json") if inside(p, path))
        else:
            files.add(path)
    for path in sorted(files):
        if path.suffix == ".jsonl":
            try:
                with path.open(encoding="utf-8") as stream:
                    reader.files.add(path.resolve())
                    jsonl_files_read += 1
                    for line_number, line in enumerate(stream, 1):
                        try:
                            row = strict_json(line)
                            if not isinstance(row, dict):
                                raise ValueError("row is not object")
                        except (ValueError, UnicodeError, RecursionError) as exc:
                            reader.issue(path, f"unparseable JSONL line {line_number}: {exc}")
                            parse_errors += 1
                            continue
                        metadata = obj(row.get("metadata"))
                        identity = row.get("id") or metadata.get("id")
                        if isinstance(identity, str) and identity in identities:
                            attribution = "cohort"
                            if identity in seen:
                                duplicate = True
                            else:
                                seen.add(identity)
                                duplicate = False
                        elif isinstance(identity, str):
                            attribution, duplicate = "outside_cohort", False
                        else:
                            attribution, duplicate = "unknown", False
                        rows.append({"file": str(path), "line": line_number, "id": identity, "attribution": attribution, "duplicate_identity": duplicate})
            except (OSError, UnicodeError) as exc:
                unavailable.append(str(path))
                reader.issue(path, f"unreadable export: {exc}")
        else:
            manifest = reader.json(path, required=True)
            if manifest:
                sources = strings(manifest.get("source_runs"))
                attribution = "matching_source_runs" if sources and run_ids and set(sources) <= run_ids else "mixed_or_unattributed"
                manifests.append({"path": str(path), "attribution": attribution, "source_runs": sources, "files": obj(manifest.get("files")), "filters": obj(manifest.get("filters")), "excluded": seq(manifest.get("excluded"))})
    unidentified = sum(x["attribution"] == "unknown" for x in rows)
    complete = bool(jsonl_files_read) and not unavailable and not parse_errors and not unidentified
    return {"provided": bool(paths), "rows": rows, "manifests": manifests, "observed_unique_cohort_phases": len(seen),
            "unique_cohort_phases": known(len(seen)) if complete else unknown("Need readable actual JSONL exports with identifiable rows; unavailable, malformed or unidentifiable evidence is not zero"),
            "unavailable_inputs": unavailable,
            "unattributed_rows": sum(x["attribution"] == "unknown" for x in rows), "outside_cohort_rows": sum(x["attribution"] == "outside_cohort" for x in rows),
            "malformed_rows": parse_errors, "note": "Rows joined by exact lifecycle_id:authored_phase_id, never folder phase index. SFT without identity remains unattributed. Manifest totals are not silently assigned to a cohort."}


def build_report(task_roots=(), *, export_paths=(), log_roots=(), environment_config=None, ecosystem_config=None, near_duplicate_threshold=0.8):
    if not 0 <= near_duplicate_threshold <= 1:
        raise ValueError("near_duplicate_threshold must be between 0 and 1")
    reader = Reader()
    batches, raw = discover(task_roots, reader)
    lifecycles, batch_rows, rejected = [], [], []
    implicit_logs, run_ids = [], set()
    for folder in batches:
        run = reader.json(folder / "run.json") or {}
        status = reader.json(folder / "status.json") or {}
        plan = reader.json(folder / "plan.json") or {}
        if isinstance(plan.get("run_id"), str):
            run_ids.add(plan["run_id"])
        batch_rows.append({"source": str(folder), "outcome": known(run["generation_outcome"]) if isinstance(run.get("generation_outcome"), str) else unknown("No generation_outcome"),
            "status": status, "wall_seconds": batch_wall_time(run),
            "source_provenance": source_observation(run),
            "source_attempts": [source_observation(obj(attempt)) for attempt in seq(run.get("attempts"))],
            "accounting": {key: known(run[key], "Recorded final summary, not live progress") if key in run and run.get("finished_at") else unknown("No finalized batch accounting") for key in ("lifecycles_completed", "valid_tasks", "qualified_graders")}})
        implicit_logs.append(folder / "logs")
        data = reader.json(folder / "lifecycle.json")
        if data is not None:
            lifecycle = normalize_lifecycle(reader, folder, data, plan, run, bundle=True)
            if lifecycle:
                lifecycles.append(lifecycle)
        elif plan:
            phases = seq(plan.get("phases"))
            placeholder = {"id": "uncommitted:" + str(folder), "scenarios": [{"phases": [{"id": f"phase_{i + 1}", **obj(p)} for i, p in enumerate(phases)], "turns": []}]}
            lifecycle = normalize_lifecycle(reader, folder, placeholder, plan, run, bundle=True)
            if lifecycle:
                lifecycle.lifecycle_id = None
                lifecycle.format = "plan_only"
                lifecycles.append(lifecycle)
        for path in sorted(folder.glob("phase_*/construction.json")):
            if not inside(path, folder) or (path.parent / "task.json").exists():
                continue
            record = reader.json(path)
            if record:
                construction = obj(record.get("construction"))
                candidates = seq(record.get("tasks")) if isinstance(record.get("tasks"), list) else seq(record.get("candidates"))
                candidate_constructions = [obj(obj(x).get("construction")) for x in candidates]
                rejected.append({"source": str(path), "rejection": construction.get("rejection") or unknown("No explicit rejection reason"),
                                 "candidates": len(candidates), "candidate_judges": [judge_observations(x) for x in candidate_constructions],
                                 "candidate_rejections": [obj(x.get("rejection")) for x in candidate_constructions if isinstance(x.get("rejection"), dict)],
                                 "repair_lineage": [obj(x.get("contract_repair")) for x in candidate_constructions if isinstance(x.get("contract_repair"), dict)]})
    for path in raw:
        data = reader.json(path, required=True)
        if data is not None:
            lifecycle = normalize_lifecycle(reader, path, data, obj(data.get("plan")), {}, bundle=False)
            if lifecycle:
                lifecycles.append(lifecycle)
    env_path = Path(environment_config).resolve() if environment_config else None
    eco_path = Path(ecosystem_config).resolve() if ecosystem_config else None
    environments = reader.json(env_path, required=True) if env_path else None
    ecosystems = reader.json(eco_path, required=True) if eco_path else None
    env_registry_known = environments is not None
    eco_registry_known = ecosystems is not None
    if environments is not None and any(not isinstance(value, dict) for value in environments.values()):
        reader.issue(env_path, "unparseable environment registry: entries must be objects")
        env_registry_known = False
    if ecosystems is not None and any(not isinstance(value, dict) or not isinstance(value.get("environments"), (list, dict)) or any(not isinstance(x, str) for x in value["environments"]) for value in ecosystems.values()):
        reader.issue(eco_path, "unparseable ecosystem registry: entries need environment role maps or name lists")
        eco_registry_known = False
    environments = environments if env_registry_known else {}
    ecosystems = ecosystems if eco_registry_known else {}
    members = {name for spec in ecosystems.values() for name in spec["environments"]}
    phases = [p for lifecycle in lifecycles for p in lifecycle.phases]
    committed = [p for p in phases if p.folder_phase is not None or p.query["status"] == "known"]
    actual_envs = [env for p in committed if p.actual_systems["status"] == "known" for env in p.actual_systems["value"]]
    planned_envs = [env for p in phases if p.planned_systems["status"] == "known" for env in p.planned_systems["value"]]
    selected_ecosystems = [x.ecosystem["value"] for x in lifecycles if x.ecosystem["status"] == "known"]
    identities = {p.lifecycle_id + ":" + p.phase_id for p in committed}
    exports = read_exports(reader, export_paths, identities, run_ids)
    usage = log_usage(reader, [*implicit_logs, *log_roots])
    valid_count = sum(p.valid_task["value"] is True for p in committed)
    qualified_count = sum(p.qualified_grader["value"] is True for p in committed)
    cohort_export_ids = {x["id"] for x in exports["rows"] if x["attribution"] == "cohort"}
    valid_ids = {p.lifecycle_id + ":" + p.phase_id for p in committed if p.valid_task["value"] is True}
    exported_valid = len(valid_ids & cohort_export_ids)
    exports_complete = exports["unique_cohort_phases"]["status"] == "known"
    usage["per_exported_valid_task"] = {}
    for name in ("total_tokens", "cost"):
        total = combined_total(usage, name)
        usage["per_exported_valid_task"][name] = known(total["value"] / exported_valid, "Observed cohort log spend divided by unique exported valid phases; not incremental export cost") if total["status"] == "known" and exports_complete and exported_valid else unknown("Need complete observed usage and readable, completely attributable exports with a valid phase")
    coverage = tool_coverage(reader, batches, lifecycles, environments, env_path.parent.parent if env_path else None)
    judges = {}
    for name in ("review", "forward", "backward"):
        results = [p.judges[name] for p in committed]
        judges[name] = observation_distribution(results)
        judges[name]["skipped"] = sum(x["status"] == "skipped" for x in results)
    skipped = {}
    for row in batch_rows:
        for phase in seq(row["status"].get("phases")):
            if obj(phase).get("status") == "skipped":
                identity, code = obj(phase).get("phase"), obj(phase).get("skip_code")
                if not isinstance(identity, str):
                    reader.issue(row["source"], "unparseable status phase identity")
                    continue
                if not isinstance(code, str):
                    reader.issue(row["source"], "unparseable status skip_code")
                    code = "unknown"
                skipped[(row["source"], identity)] = code or "unknown"
    for lifecycle in lifecycles:
        for phase in lifecycle.phases:
            if phase.status["value"] == "skipped":
                reason = phase.skip_reason["value"]
                code = reason.split(":", 2)[1].strip() if isinstance(reason, str) and reason.startswith("ladder_blocked:") else reason
                skipped[(lifecycle.source, phase.phase_id)] = code or skipped.get((lifecycle.source, phase.phase_id), "unknown")
    phase_reasons = Counter(skipped.values())
    rejection_counts = Counter()
    judge_reason_categories = Counter()
    discarded_verdicts = [verdicts for phase in committed for verdicts in phase.candidate_judges]
    discarded_verdicts += [verdicts for record in rejected for verdicts in record["candidate_judges"]]
    candidate_rejections = [record for phase in committed for record in phase.candidate_rejections]
    candidate_rejections += [reason for record in rejected for reason in record["candidate_rejections"]]
    for record in candidate_rejections:
        rejection_counts[record.get("reason") if isinstance(record.get("reason"), str) else "unknown"] += 1
    for verdicts in [*(phase.judges for phase in committed), *discarded_verdicts]:
        for judge, result in verdicts.items():
            if result["value"] != "reject":
                continue
            evidence = result.get("evidence")
            categories = {str(obj(x).get("owner") or obj(x).get("kind") or "unstructured") for x in seq(evidence)}
            for category in categories or {"unstructured"}:
                judge_reason_categories[judge + "/" + category] += 1
    for record in rejected:
        reason = obj(record.get("rejection")).get("reason")
        rejection_counts[reason if isinstance(reason, str) else "unknown"] += 1
    wall_observations = [x["wall_seconds"] for x in batch_rows]
    wall_sum = known(sum(x["value"] for x in wall_observations), "Sum of latest batch invocation durations; concurrent aggregate, not elapsed run time") if wall_observations and all(x["status"] == "known" for x in wall_observations) else unknown("Need completed run.json wall timestamps for every observed batch")
    usage["batch_wall_seconds_sum"] = wall_sum
    usage["per_exported_valid_task"]["batch_wall_seconds"] = known(wall_sum["value"] / exported_valid, "Concurrent batch-duration aggregate per attributed exported valid phase, not agent latency") if wall_sum["status"] == "known" and exports_complete and exported_valid else unknown("Need complete observed batch wall durations and complete attributed exports with a valid phase")
    unknown_actual = sum(p.actual_systems["status"] != "known" for p in committed)
    goal_groups = defaultdict(list)
    for phase in committed:
        goal_groups[phase.goal_kind["value"] if phase.goal_kind["status"] == "known" else "unknown"].append(phase.goal_dependencies_used)
    registry = {"environments": known(len(environments)) if env_registry_known else unknown("No readable, supported environment registry supplied"),
                "ecosystems": known(len(ecosystems)) if eco_registry_known else unknown("No readable, supported ecosystem registry supplied"),
                "unique_members": known(len(members)) if eco_registry_known else unknown("No readable, supported ecosystem registry supplied"),
                "standalone": known(len(set(environments) - members)) if env_registry_known and eco_registry_known else unknown("Need both readable, supported registries"),
                "unregistered_members": sorted(members - set(environments)),
                "environments_not_observed_in_references": sorted(set(environments) - set(actual_envs)),
                "standalone_not_observed_in_references": sorted((set(environments) - members) - set(actual_envs)),
                "ecosystems_not_observed_in_provenance": sorted(set(ecosystems) - set(selected_ecosystems)),
                "absence_interpretation": "Not observed in supplied cohort, not proof of never used globally. Missing traces and ecosystem provenance make absence inconclusive."}
    report = {"required_inputs": REQUIRED_INPUTS, "schema_version": 1,
        "scope": {"task_roots": sorted(set(str(Path(p).resolve()) for p in task_roots)), "export_paths": sorted(set(str(Path(p).resolve()) for p in export_paths)), "read_only": True,
                  "limitations": ["Recorded qualification is not independent reward fidelity or trusted export eligibility; no reward or environment is executed.", "No ecosystem inferred from environment membership; overlapping memberships are not attribution.", "Lexical duplicates are a screening signal; exact comparison is quadratic in observed task texts.", "Per-agent wall time, retries and request cost exist only for logs with _telemetry rows; an agent run interrupted by a hard kill leaves no row."]},
        "funnel": {"batch_folders": len(batches), "parsed_lifecycles": sum(x.format != "plan_only" for x in lifecycles), "plan_only_batches": sum(x.format == "plan_only" for x in lifecycles),
                   "planned_phases_observed": len(phases), "committed_phases": len(committed), "review_pass": sum(p.judges["review"]["value"] == "pass" for p in committed),
                   "valid_tasks": valid_count, "valid_task_unknown": sum(p.valid_task["status"] != "known" for p in committed),
                   "qualified_graders": qualified_count, "qualification_unknown": sum(p.qualified_grader["status"] != "known" for p in committed),
                   "actual_exported_phases": exports["unique_cohort_phases"], "observed_exported_valid_phases": exported_valid,
                   "actual_exported_valid_phases": known(exported_valid) if exports_complete else unknown("Actual export attribution is incomplete or unavailable")},
        "registry": registry,
        "diversity": {"goal_kinds_planned": observation_distribution([p.goal_kind for p in phases]),
                       "goal_kinds_committed": observation_distribution([p.goal_kind for p in committed]),
                       "environment_phase_use": distribution(actual_envs, unknown_count=unknown_actual), "planned_environment_phase_use": distribution(planned_envs),
                      "member_environment_phase_use": distribution([env for env in actual_envs if env in members], unknown_count=unknown_actual if eco_registry_known else len(committed)),
                      "standalone_environment_phase_use": distribution([env for env in actual_envs if env in environments and env not in members], unknown_count=unknown_actual if env_registry_known and eco_registry_known else len(committed)),
                      "ecosystem_lifecycles": distribution(selected_ecosystems, unknown_count=sum(x.ecosystem["status"] != "known" for x in lifecycles)),
                      "phase_counts": observation_distribution([x.planned_phase_count for x in lifecycles]),
                      "reference_calls": observation_distribution([p.reference_calls for p in committed]), "reference_steps": observation_distribution([p.reference_steps for p in committed]),
                      "planned_system_counts": observation_distribution([known(len(p.planned_systems["value"])) if p.planned_systems["status"] == "known" else p.planned_systems for p in phases]),
                      "actual_system_counts": observation_distribution([known(len(p.actual_systems["value"])) if p.actual_systems["status"] == "known" else p.actual_systems for p in committed]),
                      "near_duplicates": duplicate_report(committed, near_duplicate_threshold)},
        "quality": {"goal_dependencies_used": boolean_counts([p.goal_dependencies_used for p in committed]),
                     "goal_dependencies_used_by_kind": {kind: boolean_counts(values) for kind, values in sorted(goal_groups.items())},
                     "valid_tasks": boolean_counts([p.valid_task for p in committed]), "qualified_graders": boolean_counts([p.qualified_grader for p in committed]),
                    "qualification_receipts": observation_distribution([p.qualification_receipt for p in committed]), "grade_status": observation_distribution([p.grade_status for p in committed]),
                    "judges": judges, "discarded_candidates": sum(p.discarded_candidates for p in committed) + sum(x["candidates"] for x in rejected), "rejected_phase_artifacts": rejected,
                    "skipped_phase_reason_counts": dict(sorted(phase_reasons.items())),
                    "rejection_reason_counts": dict(sorted(rejection_counts.items())), "judge_rejection_categories": dict(sorted(judge_reason_categories.items())),
                    "discarded_candidate_judges": {name: observation_distribution([verdicts[name] for verdicts in discarded_verdicts]) for name in ("review", "forward", "backward")},
                    "discarded_candidates_without_rejection_reason": sum(p.discarded_candidates for p in committed) + sum(x["candidates"] for x in rejected) - len(candidate_rejections),
                    "observed_binding_repair_candidates": sum(len(p.repair_lineage) for p in committed) + sum(len(x["repair_lineage"]) for x in rejected),
                    "repairs": unknown("Binding repair lineage is counted separately. Propose output, transport and Design repair counts are not exhaustively persisted")},
        "query_writing": query_writing_report(phases, committed),
        "tool_coverage": coverage, "cost_and_speed": usage, "exports": exports,
        "batches": batch_rows, "lifecycles": [asdict(x) for x in lifecycles],
        "input_issues": sorted(reader.issues, key=lambda x: (x["path"], x["reason"]))}
    report["evidence"] = {"files_read": len(reader.files), "input_files": sorted(str(x) for x in reader.files), "unparseable_or_missing_artifacts": len(reader.issues)}
    return report


def display(observation):
    if not isinstance(observation, dict) or "status" not in observation:
        return str(observation)
    if observation["status"] == "known":
        value = observation["value"]
        return ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    return "unknown (" + observation.get("reason", "no evidence") + ")"


def escape(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_markdown(report):
    lines = ["# Missing logs and required inputs", "", "Supply these to complete all metric families. Missing evidence remains unknown, never zero.", ""]
    lines += ["- " + value for value in report["required_inputs"]]
    lines += ["", "# Generated task quality report", "", "Read-only offline observations. Qualification labels are recorded evidence, not an independent fidelity audit.", "", "## Funnel", "", "| Gate | Observed |", "|---|---:|"]
    lines += [f"| {key} | {escape(display(value))} |" for key, value in report["funnel"].items()]
    lines += ["", "## Code source provenance", "", "Source-only worktree snapshots include staged, unstaged and untracked files. Legacy snapshots lack this completeness guarantee.", "", "| Batch / invocation | Commit | Source worktree clean | Diff SHA256 | Changed source files | Require clean |", "|---|---|---|---|---|---|"]
    startup_notes = []
    for batch in report["batches"]:
        snapshots = [("current", batch["source_provenance"]), *[(f"attempt {index + 1}", row) for index, row in enumerate(batch["source_attempts"])]]
        for label, row in snapshots:
            lines.append("| " + " | ".join(escape(x) for x in [batch["source"] + " / " + label, *[display(row[key]) for key in ("commit", "worktree_clean", "diff_sha256", "dirty_files", "require_clean")]]) + " |")
            if row["startup"]["status"] == "known":
                startup_notes.append(f"- CLI entry snapshot ({escape(batch['source'])} / {escape(label)}): {escape(canonical(row['startup']['value']))}.")
    lines += ["", *startup_notes, "", "## Registry and unobserved library", ""]
    for key in ("environments", "ecosystems", "unique_members", "standalone"):
        lines.append(f"- {key}: {display(report['registry'][key])}.")
    for key in ("environments_not_observed_in_references", "standalone_not_observed_in_references", "ecosystems_not_observed_in_provenance"):
        values = report["registry"][key]
        lines.append(f"- {key} ({len(values)}): {', '.join(values) or '(none)' }.")
    lines += ["", report["registry"]["absence_interpretation"], "", "## Diversity", "", "| Distribution | Counts | Unknown | Top share | Entropy bits |", "|---|---|---:|---|---|"]
    for name, metric in report["diversity"].items():
        if name != "near_duplicates":
            lines.append(f"| {name} | {escape(canonical(metric['counts']))} | {metric['unknown']} | {escape(display(metric['top_share']))} | {escape(display(metric['entropy_bits']))} |")
    duplicates = report["diversity"]["near_duplicates"]
    lines += ["", f"Near duplicates: {len(duplicates['pairs'])} pairs at Jaccard >= {duplicates['threshold']}. Affected-text fraction {display(duplicates['affected_text_fraction'])}. Matching-pair fraction {display(duplicates['matching_pair_fraction'])}. {duplicates['method']}.", "", "## Phase planned versus actual systems", "", "| Lifecycle | Authored phase / folder | Planned systems | Actual reference systems | Calls / steps | Valid | Qualified |", "|---|---|---|---|---|---|---|"]
    for lifecycle in report["lifecycles"]:
        for phase in lifecycle["phases"]:
            lines.append("| " + " | ".join(escape(x) for x in [lifecycle["lifecycle_id"] or lifecycle["source"], phase["phase_id"] + " / " + str(phase["folder_phase"]), display(phase["planned_systems"]), display(phase["actual_systems"]), display(phase["reference_calls"]) + " / " + display(phase["reference_steps"]), display(phase["valid_task"]), display(phase["qualified_grader"])]) + " |")
    writing = report["query_writing"]
    lines += ["", "## Query writing", "", "Assigned quota labels are not observed writing styles. Missing historical labels remain unknown. Features use committed query text only.", "", "### Assigned writing quotas", "", "| Cohort | Dimension | Counts | Unknown |", "|---|---|---|---:|"]
    for cohort, dimensions in writing["labels"].items():
        for key, metric in dimensions.items():
            lines.append(f"| {cohort} | {key} | {escape(canonical(metric['counts']))} | {metric['unknown']} |")
    lines += ["", "### Committed query features", "", "Numeric summaries use nearest-rank p90 and the ordinary median. Full frequency distributions and per-query features are retained in JSON.", "", "| Feature | Counts or numeric summary | Unknown |", "|---|---|---:|"]
    for key, metric in writing["features_committed"].items():
        lines.append(f"| {escape(key)} | {escape(canonical(metric.get('numeric_summary', metric['counts'])))} | {metric['unknown']} |")
    lines += ["", "### Feature method", ""]
    lines += [f"- {key}: {escape(value)}" for key, value in writing["method"].items()]
    lines += ["", "## Goal dependency use", "", "Planner labels and recorded reference coverage do not prove semantic necessity.", "", "| Goal kind | Used | Missing | Unknown |", "|---|---:|---:|---:|"]
    for kind, counts in report["quality"]["goal_dependencies_used_by_kind"].items():
        lines.append(f"| {escape(kind)} | {counts['yes']} | {counts['no']} | {counts['unknown']} |")
    for lifecycle in report["lifecycles"]:
        for phase in lifecycle["phases"]:
            if phase["missing_goal_systems"]["status"] == "known" and phase["missing_goal_systems"]["value"]:
                lines.append(f"- {escape(phase['lifecycle_id'])} / {escape(phase['phase_id'])} missing goal systems: {escape(display(phase['missing_goal_systems']))}.")
    quality = report["quality"]
    lines += ["", "## Quality", "", "| Evidence | Observed counts | Unknown |", "|---|---|---:|"]
    for name in ("qualification_receipts", "grade_status"):
        lines.append(f"| {name} | {escape(canonical(quality[name]['counts']))} | {quality[name]['unknown']} |")
    for name, metric in quality["judges"].items():
        lines.append(f"| {name} | {escape(canonical(metric['counts']))} | {metric['unknown']} |")
    for key in ("discarded_candidates", "observed_binding_repair_candidates", "rejection_reason_counts", "judge_rejection_categories", "skipped_phase_reason_counts"):
        lines.append(f"- {key}: {escape(canonical(quality[key]))}.")
    lines += [f"- Exhaustive repairs: {display(quality['repairs'])}.", f"- Rejected phase artifacts: {len(quality['rejected_phase_artifacts'])}. Full verdict evidence and discarded-candidate summaries are retained in JSON.", "", "## Source-bound tool coverage", "", "| Environment | Source version | Observed / available tools | Coverage | Read / write / unknown calls |", "|---|---|---|---|---|"]
    for row in report["tool_coverage"]:
        available = row["all_tools"]
        denominator = len(available["value"]) if available["status"] == "known" else "unknown"
        lines.append(f"| {escape(row['environment'])} | {escape(display(row['source_sha256']))} | {len(row['observed_tools'])} / {denominator} | {escape(display(row['coverage']))} | {escape(canonical(row['read_write_calls']))} |")
    lines += ["", "Read/write effects require explicit metadata. Tool names and docstrings are not proof of mutation.", "", "## Cost and speed", "", report["cost_and_speed"]["scope"], "", "| Stage / agent | Usage records | Total tokens | Cost USD |", "|---|---:|---|---|"]
    for row in report["cost_and_speed"]["by_stage_agent"]:
        lines.append(f"| {escape(row['stage'] + ' / ' + row['agent'])} | {row['usage_records']} | {escape(display(row['total_tokens']['total']))} | {escape(display(row['cost']['total']))} |")
    totals = report["cost_and_speed"]["totals"]
    lines += [f"| Total | {totals['usage_records']} | {escape(display(totals['total_tokens']['total']))} | {escape(display(totals['cost']['total']))} |", ""]
    for name in ("agent_wall_seconds", "retries"):
        lines.append(f"- {name}: {display(report['cost_and_speed'][name])}.")
    telemetry = report["cost_and_speed"]["telemetry"]
    lines += ["", "### Agent-run telemetry", "", "| Stage / agent | Runs (outcomes) | Wall seconds | Retries | Requests / failed / unknown usage / unsupported capture | Total tokens | Cost |", "|---|---|---|---|---|---|---|"]
    for row in [*telemetry["by_stage_agent"], {"stage": "Total", "agent": "", **telemetry["totals"]}]:
        label = row["stage"] + (" / " + row["agent"] if row["agent"] else "")
        lines.append("| " + " | ".join(escape(x) for x in [label, f"{row['agent_runs']} {canonical(row['outcomes'])}", display(row["wall_seconds"]), canonical(row["retries"]),
                                                          f"{row['requests']} / {row['requests_failed']} / {row['requests_missing_usage']} / {row['requests_usage_unsupported']}", display(row["tokens"]["total_tokens"]["total"]),
                                                          display(row["cost"]["total"]) if row["cost"]["total"]["status"] != "known" else canonical(row["cost"]["total"]["value"])]) + " |")
    lines.append(f"- Usage summaries backed by telemetry rows, excluded from legacy totals: {telemetry['ledger_backed_summaries_excluded']}.")
    lines.append("- Per exported valid task: " + canonical(report["cost_and_speed"]["per_exported_valid_task"]) + ".")
    lines += ["", "## Actual exports", "", f"Unique attributed phases: {display(report['exports']['unique_cohort_phases'])}.", report["exports"]["note"], "", "## Input issues and limitations", ""]
    lines += [f"- {escape(x['path'])}: {escape(x['reason'])}." for x in report["input_issues"]]
    if not report["input_issues"]:
        lines.append("- No input parse issues observed.")
    lines += ["- " + x for x in report["scope"]["limitations"]]
    return "\n".join(lines) + "\n"


def protected_inputs(task_roots, exports, logs, registries):
    paths = [Path(x).resolve() for x in (*task_roots, *exports, *logs, *registries) if x is not None]
    for value in task_roots:
        path = Path(value).resolve()
        if path.is_file():
            paths.append(path.parent)
        if path.name.startswith("phase_") and (path.parent / "lifecycle.json").is_file():
            paths.append(path.parent)
    return paths


def validate_outputs(outputs, protected):
    resolved = [Path(x).resolve() for x in outputs if x]
    if len(resolved) != len(set(resolved)):
        raise ValueError("JSON and Markdown outputs must be distinct")
    for destination in resolved:
        for source in protected:
            if destination == source or (source.is_dir() and destination.is_relative_to(source)) or (destination.exists() and source.exists() and destination.samefile(source)):
                raise ValueError(f"Output {destination} is inside or aliases protected input {source}")
        if destination.exists() and not destination.is_file():
            raise ValueError(f"Output is not a regular file: {destination}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", nargs="*", type=Path, help="Task roots, task bundles, phase folders or legacy nested sample JSON")
    parser.add_argument("--exports", nargs="+", type=Path, default=[], help="Actual JSONL exports, manifest files or directories")
    parser.add_argument("--logs", nargs="+", type=Path, default=[], help="Additional finalized structured stage log roots")
    parser.add_argument("--environment-config", type=Path)
    parser.add_argument("--ecosystem-config", type=Path)
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--markdown-output", type=Path)
    parser.add_argument("--near-duplicate-threshold", type=float, default=0.8)
    args = parser.parse_args(argv)
    try:
        protected = protected_inputs(args.tasks, args.exports, args.logs, [args.environment_config, args.ecosystem_config])
        validate_outputs([args.json_output, args.markdown_output], protected)
        report = build_report(args.tasks, export_paths=args.exports, log_roots=args.logs, environment_config=args.environment_config,
                              ecosystem_config=args.ecosystem_config, near_duplicate_threshold=args.near_duplicate_threshold)
        read_files = [Path(x) for x in report["evidence"]["input_files"]]
        source_trees = [p.parent for p in read_files if p.suffix == ".py" or p.parent.name == "sketches"]
        validate_outputs([args.json_output, args.markdown_output], [*protected, *read_files, *source_trees])
        text = render_markdown(report)
        for output, content in ((args.json_output, json.dumps({"required_inputs": report["required_inputs"], **{key: report[key] for key in sorted(report) if key != "required_inputs"}}, indent=2, ensure_ascii=False, allow_nan=False) + "\n"), (args.markdown_output, text)):
            if output:
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(content, encoding="utf-8")
        if not args.markdown_output:
            print(text, end="")
        return 0
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
