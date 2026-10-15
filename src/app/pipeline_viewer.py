"""Read-only walkthrough of persisted task outputs.

The task bundle is the source of truth. Agent transcripts and reasoning are never
opened. A missing output means "not observed", not proof that an agent never ran.
Environment implementations are frozen inputs, rather than evidence that EnvGen
ran inside the selected lifecycle.
"""
from __future__ import annotations

import ast
from collections import OrderedDict
from contextvars import ContextVar
import gzip
import hashlib
import json
import os
import re
from pathlib import Path
from threading import RLock
from typing import Any

from flask import Blueprint, jsonify, render_template, request

pipeline_bp = Blueprint("pipeline", __name__, static_folder="static", static_url_path="/assets")
_BASE_DIR = Path(__file__).resolve().parents[2]
_DEFAULT_TASK_ROOTS = (
    _BASE_DIR / "task",
    Path("/data/share/mxubh/ToolAgent/task"),
    Path("/data/user/mxubh/ToolAgent/task"),
)
# Kept only while one payload is assembled. Concurrent requests use independent
# contexts; resetting the token releases all parsed artifacts after the build.
_ARTIFACT_CACHE: ContextVar[dict | None] = ContextVar("pipeline_artifact_cache", default=None)


class _BoundedCache:
    """Small, process-local LRU; signatures, rather than timeouts, ensure freshness."""

    def __init__(self, max_entries: int, max_bytes: int):
        self.max_entries, self.max_bytes = max_entries, max_bytes
        self.entries: OrderedDict = OrderedDict()
        self.bytes = 0
        self.lock = RLock()

    def get(self, key, signature):
        with self.lock:
            entry = self.entries.get(key)
            if entry is None or entry[0] != signature:
                return None
            self.entries.move_to_end(key)
            return entry[1]

    def put(self, key, signature, value):
        size = len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))
        with self.lock:
            previous = self.entries.pop(key, None)
            if previous:
                self.bytes -= previous[2]
            # Very large trajectories are served on demand, never retained.
            if size > self.max_bytes:
                return
            self.entries[key] = (signature, value, size)
            self.bytes += size
            while len(self.entries) > self.max_entries or self.bytes > self.max_bytes:
                _, (_, _, removed_size) = self.entries.popitem(last=False)
                self.bytes -= removed_size

    def clear(self):
        with self.lock:
            self.entries.clear()
            self.bytes = 0


_CATALOG_CACHE = _BoundedCache(2048, 4 * 1024 * 1024)
_PAYLOAD_CACHE = _BoundedCache(128, 8 * 1024 * 1024)
_COMPONENT_CACHE = _BoundedCache(2048, 1024 * 1024)
_COMPONENTS = ("envgen", "scengen", "querygen", "gradegen", "envevo")


def _file_signature(path: Path) -> tuple:
    try:
        stat = path.stat()
        return (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)
    except OSError:
        return ()


def _task_signature(task_dir: Path, *, catalog: bool = False) -> tuple:
    """Watch only persisted output paths, including newly committed phases.

    No transcript directory is scanned. Per-file nanosecond metadata catches
    running output updates and atomic replacements, even at the same size.
    """
    paths = [task_dir / name for name in ("plan.json", "status.json", "lifecycle.json", "run.json")]
    for folder in sorted(task_dir.glob("phase_*")):
        if folder.is_dir() and re.fullmatch(r"phase_\d+", folder.name):
            paths.extend([folder, folder / "task.json"] if catalog else [folder / name for name in (
                "task.json", "construction.json", "task.md", "reward.py", "reward_draft.py")])
    if not catalog:
        paths.extend(sorted((task_dir / "envs").glob("*.py")))
        paths.extend(task_dir / "logs" / "EnvEvo" / name for name in (
            "decision.json", "validation.json", "result.json", "revision.diff"))
    return tuple((str(path.relative_to(task_dir)), _file_signature(path)) for path in paths)


def _revision(signature: tuple) -> str:
    return hashlib.sha256(repr(signature).encode("utf-8")).hexdigest()[:24]


def _task_root() -> Path:
    raw = request.args.get("root") or os.environ.get("TASK_ROOT")
    if raw:
        return Path(raw).expanduser().resolve()
    return next((p.resolve() for p in _DEFAULT_TASK_ROOTS if p.is_dir()), _DEFAULT_TASK_ROOTS[0].resolve())


def _read_json(path: Path) -> Any:
    cache = _ARTIFACT_CACHE.get()
    key = ("json", path)
    if cache is not None and key in cache:
        return cache[key]
    try:
        value = json.loads(_read_text(path))
    except (OSError, UnicodeError, ValueError):
        value = None
    if cache is not None:
        cache[key] = value
    return value


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _array(value: Any) -> list:
    return value if isinstance(value, list) else []


def _json_obj(path: Path) -> dict:
    return _obj(_read_json(path))


def _read_text(path: Path) -> str:
    cache = _ARTIFACT_CACHE.get()
    key = ("text", path)
    if cache is not None and key in cache:
        return cache[key]
    try:
        value = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        value = ""
    if cache is not None:
        cache[key] = value
    return value


def _clip(text: Any, limit: int = 220) -> str:
    value = "" if text is None else str(text).strip()
    return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"


def _preview(value: Any, depth: int = 0) -> Any:
    """Bounded, real output values for state/evidence previews (never transcripts)."""
    if depth >= 4 and isinstance(value, (dict, list)):
        return {"field_count": len(value), "fields": list(value)[:6]} if isinstance(value, dict) else {"item_count": len(value)}
    if isinstance(value, dict):
        limit = 10 if depth == 0 else 4
        result = {str(k): _preview(v, depth + 1) for k, v in list(value.items())[:limit]}
        if len(value) > limit:
            result["…"] = f"{len(value) - limit} more fields"
        return result
    if isinstance(value, list):
        return [_preview(v, depth + 1) for v in value[:3]] + ([f"… {len(value) - 3} more items"] if len(value) > 3 else [])
    if depth >= 4 and isinstance(value, (str, int, float, bool)):
        return _clip(value, 180) if isinstance(value, str) else value
    return _clip(value, 260) if isinstance(value, str) else value


def _state_summary(state: Any) -> list[dict]:
    rows = []
    for env, body in _obj(state).items():
        fields = _obj(body)
        rows.append({"env": env, "field_count": len(fields), "collections": [
            {"field": key, "count": len(value), "sample": _preview(dict(list(value.items())[:2]) if isinstance(value, dict) else value[:2])}
            for key, value in fields.items() if isinstance(value, (dict, list))
        ][:8], "values": {key: _clip(value, 180) if isinstance(value, str) else value
                            for key, value in list(fields.items())[:16] if not isinstance(value, (dict, list))}})
    return rows


def _env_tool_names(source: str, env_name: str | None = None) -> list[str]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    # State models can follow the environment class; prefer the snapshot's name.
    primary = next((c for c in classes if c.name == env_name), None)
    if primary is None:
        primary = next((c for c in reversed(classes) if any(
            isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and not m.name.startswith("_")
            for m in c.body)), None)
    if primary is None:
        return []
    return [f"{primary.name}.{method.name}" for method in primary.body
            if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and not method.name.startswith("_")]


def _phase_ids(task_dir: Path) -> list[str]:
    return sorted((p.name for p in task_dir.glob("phase_*")
                   if p.is_dir() and re.fullmatch(r"phase_\d+", p.name) and (p / "task.json").is_file()),
                  key=lambda name: int(name.split("_")[1]))


def _current_attempt(lifecycle: dict) -> tuple[str | None, dict, dict]:
    """An interrupted turn may save candidate outputs before any phase commits."""
    turn = _obj(lifecycle.get("current_turn"))
    candidates = [c for c in _array(turn.get("tasks")) if isinstance(c, dict)]
    best = _obj(turn.get("best_task")) or next((c for c in reversed(candidates)
               if any(c.get(key) for key in ("spec", "query", "construction", "reference", "grade_fcn"))), {})
    if not best:
        return None, turn, {}
    covered = _array(best.get("covered"))
    scenario = _obj(next(iter(_array(lifecycle.get("scenarios"))), {}))
    phases = _array(scenario.get("phases"))
    index = next((i for i, phase in enumerate(phases) if isinstance(phase, dict) and phase.get("id") in covered), None)
    if index is None:
        index = next((i for i, phase in enumerate(phases) if isinstance(phase, dict) and phase.get("status") == "pending"), None)
    return (f"phase_{index}" if index is not None else None), turn, best


def _phase_material(task_dir: Path, phase_id: str, *, request_output: bool = True) -> tuple[dict, dict, list, str, list[str], bool]:
    folder = task_dir / phase_id
    if (folder / "task.json").is_file():
        diagnostics = _json_obj(folder / "construction.json")
        artifacts = [f"{phase_id}/{name}" for name in ("task.json", "task.md", "construction.json", "reward.py", "reward_draft.py") if (folder / name).is_file()]
        return (_json_obj(folder / "task.json"), _obj(diagnostics.get("construction")),
                _array(diagnostics.get("candidates")), _read_text(folder / "task.md") if request_output else "", artifacts, True)
    lifecycle = _json_obj(task_dir / "lifecycle.json")
    current_id, turn, best = _current_attempt(lifecycle)
    if current_id == phase_id:
        task = {**turn, "task_id": lifecycle.get("id"), "best_task": best,
                "selection_saved": bool(turn.get("best_task"))}
        return task, _obj(best.get("construction")), [c for c in _array(turn.get("tasks")) if c != best], best.get("query") or "", ["lifecycle.json"], False
    return {}, {}, [], "", [], False


def _node(title: str, subtitle: str, ran: bool, *, outputs: dict | None = None,
          per_phase: list | None = None, artifacts: list | None = None, status: str | None = None,
          note: str = "") -> dict:
    result = {"title": title, "subtitle": subtitle, "ran": bool(ran),
              "run_observed": bool(ran), "status": status or ("saved" if ran else "not_observed"),
              "artifacts": artifacts or [], "note": note}
    if outputs is not None:
        result["outputs"] = outputs
    if per_phase is not None:
        result["per_phase"] = per_phase
    return result


def _row(phase_id: str, ran: bool, artifacts: list[str], **fields) -> dict:
    return {"phase_id": phase_id, "ran": bool(ran), "status": "saved" if ran else "not_observed",
            "artifacts": artifacts if ran else [], **fields}


def _extract_envgen(task_dir: Path, *, summary: bool = False) -> dict:
    envs = []
    bindings = _json_obj(task_dir / "lifecycle.json").get("environment_bindings") or {}
    for path in sorted((task_dir / "envs").glob("*.py")):
        if path.name.startswith("_"):
            continue
        tools = [] if summary else _env_tool_names(_read_text(path), path.stem)
        binding = _obj(_obj(bindings).get(path.stem))
        envs.append({"name": path.stem, "tool_count": len(tools), "tools": tools,
                     "bytes": path.stat().st_size, "path": f"envs/{path.name}",
                     "sha256": binding.get("sha256"), "source_path": binding.get("source_path"),
                     "builtin": path.stem in {"Clock", "Author"}})
    snapshot = _node("Frozen environments", "implementations reused by this task", bool(envs),
                     status="snapshot" if envs else "not_observed", outputs={"environments": envs},
                     artifacts=[e["path"] for e in envs],
                     note="A frozen input proves availability, not an EnvGen agent execution in this lifecycle.")
    snapshot["run_observed"] = False
    business = [env for env in envs if not env["builtin"]]
    helper_count = len(envs) - len(business)
    absent = "The task bundle does not preserve this EnvGen output. Shared library files may belong to a different revision."
    return {"ran": bool(envs), "run_observed": False, "status": "snapshot" if envs else "not_observed",
            "label": "reused snapshots" if envs else "not observed",
            "summary": (f"{len(business)} frozen environments · {helper_count} helpers" if summary else
                        f"{len(business)} frozen environments · {sum(e['tool_count'] for e in business)} public methods · {helper_count} helpers") if envs else "No frozen envs/ implementations.",
            "environment_count": len(business), "helper_count": helper_count,
            "nodes": {
                "research": _node("ResearchAgent", "domain research", False, outputs={"reports": []}, note=absent),
                "sketch": _node("Sketch / Draft", "environment contract", False, outputs={"sketches": []}, note=absent),
                "code": snapshot,
                "judge": _node("JudgeAgent", "environment admission", False, outputs={"admissions": []}, note=absent),
            }}


def _phase_summaries(task_dir: Path, plan: dict, lifecycle: dict) -> list[dict]:
    scenario = _obj(next(iter(_array(lifecycle.get("scenarios"))), {}))
    planned = _array(plan.get("phases"))
    actual = _array(scenario.get("phases"))
    status_rows = _array(_json_obj(task_dir / "status.json").get("phases"))
    committed = _phase_ids(task_dir)
    current_id, _, current_best = _current_attempt(lifecycle)
    indices = {*range(max(len(planned), len(actual))), *(int(p.split("_")[1]) for p in committed)}
    result = []
    for i in sorted(indices):
        pid = f"phase_{i}"
        item = _obj(planned[i]) if i < len(planned) else {}
        phase = _obj(actual[i]) if i < len(actual) else {}
        state = next((r for r in status_rows if isinstance(r, dict) and r.get("phase") == phase.get("id")), {})
        task = _json_obj(task_dir / pid / "task.json")
        best = _obj(task.get("best_task")) or (current_best if current_id == pid else {})
        event = _obj(phase.get("event"))
        result.append({"index": i, "folder": pid, "phase_id": pid, "lifecycle_id": phase.get("id"),
                       "committed": pid in committed, "attempt_saved": current_id == pid and pid not in committed,
                       "status": phase.get("status") or state.get("status") or ("committed" if pid in committed else "pending"),
                       "at": item.get("at") or event.get("scheduled_at") or task.get("start_time"),
                       "event": item.get("event") or event.get("description") or "",
                       "situation": item.get("situation") or event.get("situation") or "",
                       "envs": item.get("envs") or phase.get("envs") or [],
                       "skip_reason": _clip(phase.get("skip_reason"), 400),
                       "validity_status": best.get("validity_status"), "grade_status": best.get("grade_status"),
                       "grade_trustworthy": best.get("grade_trustworthy")})
    return result


def _extract_scengen(task_dir: Path, *, summary: bool = False, node: str | None = None,
                     phase_id: str | None = None) -> dict:
    plan = _json_obj(task_dir / "plan.json")
    lifecycle = _json_obj(task_dir / "lifecycle.json")
    scenario = _obj(next(iter(_array(lifecycle.get("scenarios"))), {}))
    seed = _obj(scenario.get("seed_receipt"))
    opening = _obj(scenario.get("state"))
    advances = []
    for pid in (_phase_ids(task_dir) if node in (None, "advance") else []):
        if phase_id and pid != phase_id:
            continue
        record = _obj(_json_obj(task_dir / pid / "task.json").get("advance"))
        if not record:
            continue
        calls = _array(record.get("calls"))
        # Empty records can be host clock transitions. Only positive saved agent
        # outputs establish AdvanceAgent execution without reading a transcript.
        agent_output = bool(calls or record.get("summary"))
        advances.append({"phase": pid, "phase_id": pid, "ran": agent_output,
                         "status": "saved" if agent_output else "clock_only_or_unobserved",
                         "transition_saved": True, "target_phase_id": record.get("target_phase_id"),
                         "effective_at": record.get("effective_at"), "envs": record.get("envs") or [],
                         "seeded_envs": record.get("seeded_envs") or [], "call_count": len(calls),
                         "summary": _clip(record.get("summary"), 500),
                         "calls": [] if summary else [{key: c.get(key) for key in ("name", "tool", "arguments", "result") if key in c}
                                   for c in calls if isinstance(c, dict)],
                         "artifacts": [f"{pid}/task.json"]})
    seed_observed = bool(seed) or bool(opening)
    return {"ran": bool(plan or lifecycle), "status": "saved" if plan or lifecycle else "not_observed",
            "label": lifecycle.get("status") or ("planned" if plan else "not observed"),
            "summary": f"{len(_array(plan.get('phases')))} planned phases · {len(opening)} opening environments" if plan or lifecycle else "No scenario outputs saved.",
            "nodes": {
                "plan": _node("PlanAgent", "persona · scenario · scheduled phases", bool(plan),
                              outputs={"persona": plan.get("persona") or lifecycle.get("persona") or "",
                                       "scenario": plan.get("scenario") or scenario.get("narrative") or "",
                                       "phases": _phase_summaries(task_dir, plan, lifecycle), "envs": lifecycle.get("envs") or []},
                              artifacts=["plan.json"] if plan else []),
                "seed": _node("SeedAgent", "opening JSON world", seed_observed,
                              outputs={"status": seed.get("status"), "envs": seed.get("envs") or list(opening),
                                       "state_sha256": seed.get("state_sha256"),
                                       "automatic_counter_adjustments": seed.get("automatic_counter_adjustments") or {},
                                       "manifest": [{key: item.get(key) for key in ("claim", "records", "paths", "resolved") if key in item}
                                                    for item in _array(seed.get("manifest")) if isinstance(item, dict)],
                                       "manifest_dropped_count": len(_array(seed.get("manifest_dropped"))),
                                       "world": [] if summary or node not in (None, "seed") else _state_summary(opening),
                                       "state_preview": {} if summary or node not in (None, "seed") else _preview(opening),
                                       "turns": len(_array(scenario.get("turns")))},
                              artifacts=["lifecycle.json"] if seed_observed else []),
                "advance": _node("AdvanceAgent", "boundary after the preceding task", any(a["ran"] for a in advances),
                                 outputs={"records": advances}, per_phase=advances,
                                 artifacts=[f"{a['phase']}/task.json" for a in advances if a["ran"]],
                                 note="A transition record alone can be a host clock update. Only saved calls or an agent summary enable the agent.")}}


def _spec_summary(spec: Any) -> dict:
    spec = _obj(spec)
    if not spec:
        return {}
    return {"goal": spec.get("goal") or "", "checks": [
        {"id": c.get("id"), "kind": c.get("kind") or ("constraint" if c.get("evidence_kind") == "preservation" else "subgoal"),
         "evidence_kind": c.get("evidence_kind"), "intent": c.get("intent") or "", "mistake": c.get("mistake") or ""}
        for c in _array(spec.get("checks")) if isinstance(c, dict)],
        "levers": [{"lever": v.get("lever"), "realization": v.get("realization") or ""}
                   for v in _array(spec.get("levers")) if isinstance(v, dict)],
        "required_evidence": _array(spec.get("required_evidence"))}


def _report_summary(report: Any) -> dict:
    value = _obj(report)
    return {"reward": value.get("reward"), "success": value.get("success"), "error": _clip(value.get("error")),
            "checks": [{"id": c.get("id"), "passed": c.get("passed")}
                       for k in ("constraints", "subgoals") for c in _array(value.get(k)) if isinstance(c, dict)]}


def _case_rows(cases: Any, reports: Any = None, limit: int | None = 30) -> list[dict]:
    result = []
    for case in _array(cases)[:limit]:
        if not isinstance(case, dict):
            continue
        result.append({**{key: case.get(key) for key in (
            "id", "provenance", "judge_decision", "executor", "split", "audit_expect", "label_source")},
            "target_check_ids": case.get("target_check_ids") or [], "check_results": case.get("check_results") or {},
            "termination_reason": case.get("termination_reason"),
            "grade": _report_summary(_obj(reports).get(case.get("id")))})
    return result


def _assessment_rows(runs: Any) -> list[dict]:
    result = []
    for run in _array(runs):
        if not isinstance(run, dict):
            continue
        protocol = _obj(run.get("protocol"))
        result.append({**{key: run.get(key) for key in ("status", "band", "planned", "resolved", "successes", "counts")},
                       "policy": protocol.get("policy"), "model": protocol.get("model"),
                       "trials": [{key: trial.get(key) for key in ("outcome", "termination", "calls", "reward", "success", "failed_checks")}
                                  for trial in _array(run.get("trials")) if isinstance(trial, dict)]})
    return result


def _public_trajectory(value: Any) -> list[dict]:
    """Pair persisted public calls/results without retaining assistant prose.

    Supports both normalized evidence events and the role/tools format saved by
    the host executor. Missing results stay distinct from explicit JSON null.
    Payloads are kept intact; collapse and formatting are presentation choices.
    """
    result, pending = [], []
    for event in _array(value):
        if not isinstance(event, dict):
            continue
        if "role" not in event and (event.get("name") or event.get("tool")):
            name = event.get("name") or event.get("tool")
            if name in {"final_reply", "FINAL_REPLY"}:
                continue
            row = {"call_id": event.get("call_id", event.get("id", len(result))), "name": name,
                   "arguments": event.get("arguments"), "has_result": "result" in event}
            if "result" in event:
                row["result"] = event["result"]
            result.append(row)
            continue
        if event.get("role") == "assistant":
            for tool in _array(event.get("tools")):
                if not isinstance(tool, dict):
                    continue
                result.append({"call_id": tool.get("id", tool.get("call_id", len(result))),
                               "name": tool.get("name") or _obj(tool.get("function")).get("name"),
                               "arguments": tool.get("arguments", _obj(tool.get("function")).get("arguments")),
                               "has_result": False})
                pending.append(len(result) - 1)
        elif event.get("role") == "tool":
            for tool in _array(event.get("tools")):
                if not isinstance(tool, dict):
                    continue
                call_id, name = tool.get("call_id", tool.get("id")), tool.get("name")
                match = next((index for index in pending if call_id is not None and result[index]["call_id"] == call_id), None)
                if match is None:
                    match = next((index for index in pending if result[index]["name"] == name), None)
                if match is None:
                    continue
                if "result" in tool:
                    result[match].update(result=tool["result"], has_result=True)
                pending.remove(match)
    return result


def _extract_querygen_phase(task_dir: Path, phase_id: str, *, summary: bool = False,
                            node: str | None = None) -> dict:
    phase_dir = task_dir / phase_id
    task, construction, saved_candidates, request_text, artifacts, committed = _phase_material(task_dir, phase_id, request_output=not summary)
    best = _obj(task.get("best_task"))
    spec = _obj(best.get("spec"))
    ref = _obj(best.get("reference"))
    judges = _obj(construction.get("judges"))
    raw_review = construction.get("review")
    review = _obj(raw_review) or _obj(judges.get("review"))
    if isinstance(raw_review, bool):
        review = {"accepted": raw_review}
    probe = _obj(construction.get("solver_probe"))
    calls = _array(construction.get("tool_calls"))
    evidence = _obj(construction.get("evidence"))
    execution = _obj(construction.get("execution"))
    backward = _obj(judges.get("backward"))
    forward = _obj(judges.get("forward"))
    request_signature = _file_signature(phase_dir / "task.md") if summary and committed else ()
    request_saved = bool(request_signature and request_signature[2]) if summary and committed else bool(request_text)
    ran = {"design": bool(spec), "propose": bool(request_saved or calls or evidence),
           "execute": bool(execution or ref), "review": "accepted" in review,
           "backward": "decision" in backward, "forward": "decision" in forward,
           "probe": bool(probe), "noop": bool(construction.get("noop_check_results") or construction.get("noop_evidence"))}
    ran["judges"] = ran["backward"] or ran["forward"]
    if summary:
        ran["evolution"] = bool(construction.get("assessments") or any(
            _obj(candidate.get("construction")).get("assessments") for candidate in saved_candidates if isinstance(candidate, dict)))
        return {"phase_id": phase_id, "ran": ran, "committed": committed, "current_attempt": not committed,
                "available_artifacts": artifacts, "validity_status": best.get("validity_status"),
                "start_time": task.get("start_time"), "difficulty": {"level": _obj(construction.get("difficulty")).get("level") or forward.get("difficulty")},
                "review": {"accepted": review.get("accepted")},
                "judges": {"backward": {"decision": backward.get("decision")}, "forward": {"decision": forward.get("decision")}},
                "solver_probe": {"solved": probe.get("solved")},
                "tool_call_count": len(calls), "check_count": len(_array(spec.get("checks")))}
    selected_runs = _assessment_rows(construction.get("assessments"))
    candidates = []
    for candidate in [best, *saved_candidates]:
        if not isinstance(candidate, dict):
            continue
        candidate_construction = _obj(candidate.get("construction"))
        assessments = selected_runs if candidate is best else _assessment_rows(candidate_construction.get("assessments"))
        candidates.append({"candidate_index": candidate.get("candidate_index"),
                           "selected": candidate is best and (committed or bool(task.get("selection_saved"))),
                           "goal": _obj(candidate.get("spec")).get("goal") or "",
                           "validity_status": candidate.get("validity_status"), "grade_status": candidate.get("grade_status"),
                           "assessment_runs": assessments})
    ran["evolution"] = bool(selected_runs or any(c["assessment_runs"] for c in candidates))
    return {"phase_id": phase_id, "task_id": task.get("task_id"), "start_time": task.get("start_time"),
            "end_time": task.get("end_time"), "ran": ran, "spec": _spec_summary(spec),
            "committed": committed, "current_attempt": not committed,
            "available_artifacts": artifacts,
            "validity_status": best.get("validity_status"), "request_text": request_text,
            "request_excerpt": _clip(request_text, 420), "request_chars": len(request_text),
            "reference": {**{key: ref.get(key) for key in (
                "tool_calls", "model_steps", "effective_tool_calls", "rejected_tool_calls", "termination_reason", "grade_score", "grade_success")},
                "reply": construction.get("reference_reply") or "",
                "state_diff": (ref.get("state_diff") or "") if node == "execute" else _clip(ref.get("state_diff"), 6000),
                "grade_report": _report_summary(ref.get("grade_report"))},
            "reference_trajectory": _public_trajectory(ref.get("trajectory")) if node in (None, "execute") else [],
            "execution": {"termination_reason": execution.get("termination_reason") or ref.get("termination_reason"),
                          "error": _clip(execution.get("error"), 300)},
            "tool_calls": [{"id": c.get("id"), "tool": c.get("tool"),
                            "arguments": c.get("arguments") if node == "propose" else _preview(c.get("arguments"))}
                           for c in (calls if node == "propose" else calls[:50]) if isinstance(c, dict)], "tool_call_count": len(calls),
            "tool_calls_omitted": 0 if node == "propose" else max(0, len(calls) - 50),
            "evidence_keys": list(evidence), "evidence_preview": _preview(evidence),
            "exploration_tools": _array(_obj(construction.get("exploration")).get("tools")),
            "review": {"accepted": review.get("accepted"), "feedback_count": len(_array(review.get("feedback"))),
                       "lever_leak_count": len(_array(construction.get("lever_leaks")))},
            "judges": {"backward": {"decision": backward.get("decision"), "owner": backward.get("owner"),
                                    "check_results": backward.get("check_results") or {}},
                       "forward": {"decision": forward.get("decision"), "difficulty": forward.get("difficulty")},
                       "review_accepted": review.get("accepted")},
            "difficulty": {"level": _obj(construction.get("difficulty")).get("level") or forward.get("difficulty")},
            "solver_probe": {key: probe.get(key) for key in ("solved", "termination", "failed_checks", "calls", "outcome")},
            "assessment_runs": selected_runs, "candidates": candidates,
            "noop_check_results": _obj(construction.get("noop_check_results")),
            "selected_candidate_index": best.get("candidate_index") if committed or task.get("selection_saved") else None,
            "viewed_candidate_index": best.get("candidate_index"),
            "assessment_review": {key: _obj(construction.get("assessment_review")).get(key)
                                  for key in ("verdict", "status") if key in _obj(construction.get("assessment_review"))}}


def _extract_gradegen_phase(task_dir: Path, phase_id: str, *, summary: bool = False,
                            node: str | None = None) -> dict:
    phase_dir = task_dir / phase_id
    task, construction, _, _, artifacts, committed = _phase_material(task_dir, phase_id, request_output=False)
    best = _obj(task.get("best_task"))
    grade_spec = _obj(best.get("grade_spec"))
    cases = _array(construction.get("cases"))
    audit = _array(construction.get("audit_cases"))
    rejections = _array(construction.get("audit_rejections"))
    qualification = _obj(construction.get("qualification"))
    reports = _obj(construction.get("grade_reports"))
    reward = next((name for name in ("reward.py", "reward_draft.py") if (phase_dir / name).is_file() and _read_text(phase_dir / name).strip()), None)
    saved_code = _read_text(phase_dir / reward) if reward else (best.get("grade_fcn") or "")
    contrast_saved = any(isinstance(case, dict) and case.get("provenance") in ("near_miss", "alternative")
                         and case.get("split") != "heldout" and case.get("id") not in ("heldout_negative", "heldout_alternative") for case in cases)
    ran = {"contrast": bool(contrast_saved or construction.get("contrast_repairs")), "grade": bool(saved_code),
           "validate": bool(reports or construction.get("grade_validation_findings") or construction.get("grade_feedback")),
           "audit": bool(audit or rejections), "qualification": bool(qualification)}
    if summary:
        return {"phase_id": phase_id, "ran": ran, "committed": committed, "current_attempt": not committed,
                "available_artifacts": artifacts, "grade_trustworthy": best.get("grade_trustworthy"),
                "qualification": {"status": qualification.get("status")}, "grade_status": best.get("grade_status"),
                "validation": {"report_count": len(reports), "feedback_accepted": _obj(construction.get("grade_feedback")).get("accepted"),
                               "finding_count": len(_array(construction.get("grade_validation_findings")))},
                "reward_file": reward, "case_count": len(cases), "audit_case_count": len(audit), "audit_rejection_count": len(rejections)}
    contrast = [r for r in _case_rows(cases, reports, limit=None if node == "contrast" else 30)
                    if r["provenance"] in ("near_miss", "alternative") and r["split"] != "heldout"
                    and r["id"] not in ("heldout_negative", "heldout_alternative")]
    return {"phase_id": phase_id, "ran": ran, "grade_status": best.get("grade_status"),
            "committed": committed, "current_attempt": not committed, "available_artifacts": artifacts,
            "grade_error": _clip(best.get("grade_error"), 300), "grade_trustworthy": best.get("grade_trustworthy"),
            "reward_file": reward, "reward_lines": len(saved_code.splitlines()),
            "reward_source": f"{phase_id}/{reward}" if reward else ("lifecycle.json#current_turn" if saved_code else None),
            "grade_spec": {key: [{"id": c.get("id"), "description": c.get("description") or ""}
                                 for c in _array(grade_spec.get(key)) if isinstance(c, dict)] for key in ("constraints", "subgoals")},
            "contrast_cases": contrast, "cases": _case_rows(cases, reports), "case_count": len(cases),
            "contrast_repairs": len(_array(construction.get("contrast_repairs"))),
            "audit_cases": _case_rows(audit, reports, limit=None if node == "audit" else 30),
            "audit_rejections": [{key: r.get(key) for key in ("id", "kind", "target_check_ids", "audit_expect")}
                                 for r in rejections if isinstance(r, dict)],
            "qualification": {key: qualification.get(key) for key in ("status", "stage", "reason_code", "grade_fcn_sha256", "input_sha256") if key in qualification},
            "validation": {"reports": [{"id": key, **_report_summary(report)} for key, report in reports.items()],
                           "feedback_accepted": _obj(construction.get("grade_feedback")).get("accepted"),
                           "finding_count": len(_array(construction.get("grade_validation_findings")))},
            "grade_reports_keys": list(reports)}


def _extract_envevo(task_dir: Path) -> dict:
    # These three JSON files are structured outputs despite their directory name.
    # Do not enumerate or open agent log files in this directory.
    folder = task_dir / "logs" / "EnvEvo"
    decision = _json_obj(folder / "decision.json")
    if set(decision) == {"decision"}:
        decision = _obj(decision.get("decision"))
    validation = _json_obj(folder / "validation.json")
    result = _json_obj(folder / "result.json")
    if not result:
        result = _obj(_json_obj(task_dir / "run.json").get("evolution"))
    action, outcome = decision.get("action"), result.get("outcome")
    disabled = outcome == "disabled"
    observed = bool(decision or validation or result) and not disabled
    revised = bool(validation) or (folder / "revision.diff").is_file()
    result_artifact = "logs/EnvEvo/result.json" if (folder / "result.json").is_file() else "run.json"
    return {"ran": observed, "status": "disabled" if disabled else ("saved" if observed else "not_observed"),
            "label": outcome or action or "not observed", "summary": f"{action or 'host check'} · {outcome or 'output saved'}" if observed else ("Environment evolution disabled." if disabled else "No evolution output saved for this task."),
            "nodes": {
                "critique": _node("EnvCritiqueAgent", "structured evolution decision", bool(decision),
                                  outputs={"action": action, "environment": decision.get("environment"),
                                           "required_behavior": decision.get("required_behavior") or [], "preserve": decision.get("preserve") or [],
                                           "evidence_count": len(_array(decision.get("evidence")))},
                                  artifacts=["logs/EnvEvo/decision.json"] if decision else []),
                "revise": _node("EnvGen.revise", "candidate implementation and host checks", revised,
                                outputs={"validation_passed": validation.get("passed"),
                                         "checks": {key: _preview(value) for key, value in validation.items() if key not in {"reason", "evidence"}},
                                         "has_diff": (folder / "revision.diff").is_file()},
                                artifacts=[str(p.relative_to(task_dir)) for p in (folder / "validation.json", folder / "revision.diff") if p.is_file()]),
                "publish": _node("Publish", "validated shared environment update", outcome == "published",
                                 outputs={"outcome": outcome, "changed_environments": result.get("changed_environments") or [],
                                          "source_hashes": result.get("source_hashes") or {}, "edit_id": result.get("edit_id")},
                                 artifacts=[result_artifact] if outcome == "published" else [],
                                 note="Proposed, rejected, unchanged and dry-run candidates do not establish publication."),
                "result": _node("Evolution result", "host outcome receipt", bool(result), status="disabled" if disabled else None,
                                outputs={key: result.get(key) for key in ("outcome", "changed_environments", "validation", "edit_id") if key in result},
                                artifacts=[result_artifact] if result else [])}}


def _phase_node(title: str, subtitle: str, key: str, rows: list[dict], fields: list[str], *, note: str = "") -> dict:
    per_phase = []
    for value in rows:
        ran = bool(value["ran"].get(key))
        pid = value["phase_id"]
        artifacts = [f"{pid}/construction.json"]
        if key == "design":
            artifacts = [f"{pid}/task.json"]
        elif key == "propose":
            artifacts = [f"{pid}/task.md", f"{pid}/construction.json"]
        elif key == "execute":
            artifacts = [f"{pid}/task.json", f"{pid}/construction.json"]
        elif key == "grade":
            artifacts = [f"{pid}/{value['reward_file']}", f"{pid}/task.json"] if value.get("reward_file") else []
        artifacts = [path for path in artifacts if path in value.get("available_artifacts", [])]
        if value.get("current_attempt") and ran:
            artifacts = ["lifecycle.json"]
        per_phase.append(_row(pid, ran, artifacts, committed=value.get("committed"), current_attempt=value.get("current_attempt"),
                              **{field: value.get(field) for field in fields}))
        for counter in ("tool_call_count", "check_count", "case_count", "audit_case_count", "audit_rejection_count"):
            if counter in value:
                per_phase[-1][counter] = value[counter]
    return _node(title, subtitle, any(p["ran"] for p in per_phase), per_phase=per_phase, note=note)


def _query_nodes(query: list[dict]) -> dict:
    nodes = {
        "design": _phase_node("DesignAgent", "goal · checks · difficulty levers", "design", query, ["spec", "difficulty"]),
        "propose": _phase_node("ProposeAgent", "request · public tool plan · evidence mapping", "propose", query,
                               ["request_text", "request_excerpt", "request_chars", "tool_calls", "tool_call_count", "tool_calls_omitted", "evidence_keys", "evidence_preview", "exploration_tools"]),
        "execute": _phase_node("Execute reference", "host executes the proposed public tool plan", "execute", query, ["reference", "reference_trajectory", "execution"]),
        "review": _phase_node("Review", "request coverage and visible clues", "review", query, ["review", "validity_status"]),
        "backward": _phase_node("Backward Judge", "goal and preservation check results", "backward", query, ["judges"]),
        "forward": _phase_node("Forward Judge", "public derivability verdict", "forward", query, ["judges"]),
        "judges": _phase_node("Backward · Forward", "concurrent saved verdicts", "judges", query, ["judges"]),
        "noop": _phase_node("No-op check", "baseline check results before grader construction", "noop", query, ["noop_check_results"]),
        "probe": _phase_node("SolverProbe", "diagnostic run alongside GradeGen", "probe", query, ["solver_probe", "difficulty"],
                             note="The probe is diagnostic; it does not establish that evolution increased difficulty."),
        "evolution": _phase_node("Difficulty assessment", "saved solver trials and candidate selection", "evolution", query,
                                 ["assessment_runs", "candidates", "selected_candidate_index", "assessment_review"],
                                 note="Assessments follow grading, and can also be appended later. Candidate retries alone do not establish difficulty evolution."),
    }
    # Preserve the original flattened DesignAgent output fields for older clients.
    for row in nodes["design"]["per_phase"]:
        row.update(row.get("spec") or {})
    return nodes


def _grade_nodes(grade: list[dict]) -> dict:
    nodes = {
        "contrast": _phase_node("ContrastAgent", "QueryGen handoff: near-miss and alternative executions", "contrast", grade, ["contrast_cases", "case_count", "contrast_repairs"]),
        "grade": _phase_node("GradeAgent", "bound rubric and grader implementation", "grade", grade, ["grade_status", "grade_error", "grade_trustworthy", "reward_file", "reward_source", "reward_lines", "grade_spec"]),
        "validate": _phase_node("Validate", "host evaluates grader on execution cases", "validate", grade, ["validation"]),
        "audit": _phase_node("AuditAgent", "adversarial execution challenges", "audit", grade, ["audit_cases", "audit_rejections"]),
        "qualification": _phase_node("Qualification", "evidence identity and acceptance gates", "qualification", grade, ["qualification", "grade_status", "grade_trustworthy"]),
    }
    for row in nodes["contrast"]["per_phase"]:
        row["cases"] = row.get("contrast_cases") or []
    return nodes


def build_task_payload(task_dir: Path, *, summary: bool = False) -> dict:
    token = _ARTIFACT_CACHE.set({})
    try:
        return _build_task_payload(task_dir, summary=summary)
    finally:
        _ARTIFACT_CACHE.reset(token)


def _build_task_payload(task_dir: Path, *, summary: bool = False) -> dict:
    lifecycle = _json_obj(task_dir / "lifecycle.json")
    plan = _json_obj(task_dir / "plan.json")
    status = _json_obj(task_dir / "status.json")
    metrics = _obj(lifecycle.get("metrics"))
    phase_ids = _phase_ids(task_dir)
    current_id, _, _ = _current_attempt(lifecycle)
    if current_id and current_id not in phase_ids:
        phase_ids = sorted([*phase_ids, current_id], key=lambda name: int(name.split("_")[1]))
    query = [_extract_querygen_phase(task_dir, pid, summary=summary) for pid in phase_ids]
    grade = [_extract_gradegen_phase(task_dir, pid, summary=summary) for pid in phase_ids]
    query_nodes, grade_nodes = _query_nodes(query), _grade_nodes(grade)
    query_ran = any(any(p["ran"].values()) for p in query)
    grade_ran = any(any(ran for key, ran in p["ran"].items() if key != "contrast") for p in grade)
    stages = {"envgen": _extract_envgen(task_dir, summary=summary), "scengen": _extract_scengen(task_dir, summary=summary),
              "querygen": {"ran": query_ran, "status": "saved" if query_ran else "not_observed",
                           "label": f"{len(query)} saved phases" if query_ran else "not observed",
                           "summary": f"{sum(p['validity_status'] == 'valid' for p in query)}/{len(query)} valid tasks" if query else "No phase task output saved.",
                           "nodes": query_nodes},
              "gradegen": {"ran": grade_ran, "status": "saved" if grade_ran else "not_observed",
                           "label": f"{sum(p['qualification'].get('status') == 'qualified' for p in grade)}/{len(grade)} qualified" if grade_ran else "not observed",
                           "summary": f"{sum(p['grade_trustworthy'] is True for p in grade)} trusted graders · {sum(bool(p['reward_file']) and p['grade_trustworthy'] is not True for p in grade)} draft graders",
                           "nodes": grade_nodes}, "envevo": _extract_envevo(task_dir)}
    phases = _phase_summaries(task_dir, plan, lifecycle)
    workflow = [{"id": key, "stage": key, "phase_id": None, "status": stages[key]["status"],
                 "ran": stages[key]["ran"], "node_ids": [node_id for node_id in stages[key]["nodes"] if node_id != "advance"]}
                for key in ("envgen", "scengen")]
    for phase in phases:
        pid = phase["phase_id"]
        for stage in ("querygen", "gradegen"):
            workflow.append({"id": f"{pid}:{stage}", "stage": stage, "phase_id": pid,
                             "ran": any(next((r["ran"] for r in node.get("per_phase", []) if r["phase_id"] == pid), False)
                                        for node in stages[stage]["nodes"].values()),
                             "status": phase["status"], "node_ids": [key for key in stages[stage]["nodes"] if key not in {"evolution", "judges"}],
                             "parallel": "solver_probe_and_gradegen" if stage == "gradegen" else None})
        assessment = next((p for p in query_nodes["evolution"]["per_phase"] if p["phase_id"] == pid), None)
        if assessment and assessment["ran"]:
            workflow.append({"id": f"{pid}:assessment", "stage": "querygen", "phase_id": pid,
                             "status": "saved", "ran": True, "node_ids": ["evolution"]})
        advance = next((a for a in stages["scengen"]["nodes"]["advance"]["outputs"]["records"] if a["phase_id"] == pid), None)
        if advance:
            workflow.append({"id": f"{pid}:advance", "stage": "scengen", "phase_id": pid,
                             "status": advance["status"], "ran": advance["ran"], "node_ids": ["advance"]})
    workflow.append({"id": "envevo", "stage": "envevo", "phase_id": None, "status": stages["envevo"]["status"],
                     "ran": stages["envevo"]["ran"], "node_ids": list(stages["envevo"]["nodes"])})
    payload = {"id": task_dir.name, "path": str(task_dir), "has_run_json": (task_dir / "run.json").is_file(),
            "has_status_json": (task_dir / "status.json").is_file(),
            "persona": plan.get("persona") or lifecycle.get("persona") or "", "scenario": plan.get("scenario") or "",
            "lifecycle": {**{key: lifecycle.get(key) for key in ("id", "status", "outcome", "completed")},
                          "error": _clip(lifecycle.get("error"), 300), "envs": lifecycle.get("envs") or [], "metrics": metrics},
            "generation": {key: status.get(key) for key in ("stage", "outcome", "reason_code", "error_type", "error_message", "updated_at") if key in status},
            "phases": phase_ids, "phase_summaries": phases, "stages": stages, "query_phases": query, "grade_phases": grade,
            "workflow": workflow, "concurrency": [["review", "backward", "forward"], ["probe", "gradegen"]],
            "evidence_policy": "Only saved output artifacts are shown. Missing output does not prove an agent never ran. Retries cannot be reconstructed without logs."}
    return _compact_payload(payload) if summary else payload


def _compact_payload(payload: dict) -> dict:
    """Keep outline headers and availability, ship output bodies on node demand."""
    metadata = {"phase_id", "ran", "status", "artifacts", "committed", "current_attempt", "tool_call_count", "case_count", "check_count",
                "audit_case_count", "audit_rejection_count", "review", "judges", "solver_probe", "grade_status", "grade_trustworthy", "qualification", "validation"}
    for stage in payload["stages"].values():
        for node in stage["nodes"].values():
            node.pop("outputs", None)
            if "per_phase" in node:
                node["per_phase"] = [{key: value for key, value in row.items() if key in metadata}
                                     for row in node["per_phase"]]
            node["detail_available"] = node["ran"]
    payload["query_phases"] = [{key: row.get(key) for key in (
        "phase_id", "committed", "current_attempt", "validity_status", "difficulty", "start_time")}
                               for row in payload["query_phases"]]
    payload["grade_phases"] = [{key: row.get(key) for key in ("phase_id", "qualification", "reward_file")}
                               for row in payload["grade_phases"]]
    payload["view"] = "summary"
    return payload


def _is_task_folder(path: Path) -> bool:
    return path.is_dir() and (any((path / filename).is_file() for filename in ("plan.json", "lifecycle.json", "status.json"))
                              or bool(_phase_ids(path)))


def _has_component(task_dir: Path, component: str, *, refresh: bool = False) -> bool:
    """Inspect only the requested component, caching its saved-output presence.

    The default catalog still avoids loading construction/world snapshots. A
    filtered catalog pays for its selected component once, rather than building
    every task's complete walkthrough or reading agent transcripts.
    """
    if component == "envgen":
        paths = sorted((task_dir / "envs").glob("*.py"))
    elif component == "scengen":
        paths = [task_dir / name for name in ("plan.json", "lifecycle.json")]
    elif component == "envevo":
        paths = [task_dir / "run.json", *(task_dir / "logs" / "EnvEvo" / name for name in (
            "decision.json", "validation.json", "result.json", "revision.diff"))]
    else:
        paths = None
    signature = (tuple((str(path), _file_signature(path)) for path in paths)
                 if paths is not None else _task_signature(task_dir))
    key = (str(task_dir.resolve()), component)
    cached = None if refresh else _COMPONENT_CACHE.get(key, signature)
    if cached is not None:
        return cached
    token = _ARTIFACT_CACHE.set({})
    try:
        if component == "envgen":
            observed = any(p.is_file() and not p.name.startswith("_")
                           for p in (task_dir / "envs").glob("*.py"))
        elif component == "scengen":
            observed = bool(_json_obj(task_dir / "plan.json") or _json_obj(task_dir / "lifecycle.json"))
        elif component == "envevo":
            observed = _extract_envevo(task_dir)["ran"]
        else:
            extract = _extract_querygen_phase if component == "querygen" else _extract_gradegen_phase
            observed = False
            phases = _phase_ids(task_dir)
            for phase_id in phases:
                # Committed requests and grader code are already conclusive
                # outputs. Avoid parsing large trajectories just to find them.
                if component == "querygen":
                    request_file = _file_signature(task_dir / phase_id / "task.md")
                    if request_file and request_file[2] > 0:
                        observed = True
                        break
                elif any(_read_text(task_dir / phase_id / name).strip()
                         for name in ("reward.py", "reward_draft.py")):
                    observed = True
                    break
                flags = extract(task_dir, phase_id, summary=True)["ran"]
                if any(value for key, value in flags.items() if component != "gradegen" or key != "contrast"):
                    observed = True
                    break
            if not observed:
                current_id, _, _ = _current_attempt(_json_obj(task_dir / "lifecycle.json"))
                if current_id and current_id not in phases:
                    flags = extract(task_dir, current_id, summary=True)["ran"]
                    observed = any(value for key, value in flags.items()
                                   if component != "gradegen" or key != "contrast")
    finally:
        _ARTIFACT_CACHE.reset(token)
    _COMPONENT_CACHE.put(key, signature, observed)
    return observed


def list_tasks(root: Path, query: str = "", *, refresh: bool = False,
               component: str | None = None) -> list[dict]:
    if not root.is_dir():
        return []
    paths = [root] if _is_task_folder(root) else sorted(root.iterdir(), key=lambda p: p.name)
    result = []
    for path in paths:
        if (query and query.casefold() not in path.name.casefold()) or not _is_task_folder(path):
            continue
        if component and not _has_component(path, component, refresh=refresh):
            continue
        # Check metadata first; large lifecycle snapshots contain full state and
        # trajectories. The catalog only needs the small plan/status outputs.
        signature = _task_signature(path, catalog=True)
        cached = None if refresh else _CATALOG_CACHE.get(str(path.resolve()), signature)
        if cached is not None:
            result.append(cached)
            continue
        plan = _json_obj(path / "plan.json")
        status = _json_obj(path / "status.json")
        lifecycle = _json_obj(path / "lifecycle.json") if not (plan and status) else {}
        metrics = _obj(lifecycle.get("metrics"))
        row = {"id": path.name, "outcome": status.get("outcome") or lifecycle.get("outcome") or lifecycle.get("status") or "unknown",
                       "status": status.get("outcome") or lifecycle.get("status"), "stage": status.get("stage"),
                       "envs": lifecycle.get("envs") or sorted({e for p in _array(plan.get("phases")) if isinstance(p, dict) for e in _array(p.get("envs")) if isinstance(e, str)}),
                       "phases": len(_phase_ids(path)), "planned_phases": len(_array(plan.get("phases"))),
                       "grader_qualified": _obj(status.get("metrics")).get("grader_qualified", metrics.get("grader_qualified")),
                       "persona": _clip(plan.get("persona") or lifecycle.get("persona"), 160)}
        _CATALOG_CACHE.put(str(path.resolve()), signature, row)
        result.append(row)
    return result


@pipeline_bp.route("/")
def index():
    return render_template("pipeline_viewer.html")


@pipeline_bp.route("/api/overview")
def api_overview():
    root = _task_root()
    component = request.args.get("component", "").strip().lower()
    if component and component not in _COMPONENTS:
        return jsonify({"error": "invalid component filter"}), 400
    tasks = list_tasks(root, request.args.get("q", "").strip(), refresh=request.args.get("refresh") == "1",
                       component=component or None)
    total = len(tasks)
    if (component or request.args.get("q")) and root.is_dir():
        paths = [root] if _is_task_folder(root) else root.iterdir()
        total = sum(_is_task_folder(path) for path in paths)
    roots = [{"path": str(p), "exists": p.is_dir()} for p in _DEFAULT_TASK_ROOTS]
    if os.environ.get("TASK_ROOT"):
        roots.append({"path": os.environ["TASK_ROOT"], "exists": Path(os.environ["TASK_ROOT"]).is_dir(), "from_env": True})
    return jsonify({"root": str(root), "root_exists": root.is_dir(), "roots": roots, "tasks": tasks,
                    "folder_filter": request.args.get("q", "").strip(),
                    "component_filter": component, "total_tasks": total})


@pipeline_bp.route("/api/task/<task_id>")
def api_task(task_id: str):
    task_dir, error = _resolve_task(task_id)
    if error:
        return error
    summary = request.args.get("view") == "summary"
    signature = _task_signature(task_dir)
    key = (str(task_dir), "summary" if summary else "full")
    payload = None if request.args.get("refresh") == "1" else _PAYLOAD_CACHE.get(key, signature)
    if payload is None:
        payload = build_task_payload(task_dir, summary=summary)
        _PAYLOAD_CACHE.put(key, signature, payload)
    return jsonify({**payload, "revision": _revision(signature), "root": str(_task_root())})


def _resolve_task(task_id: str):
    root = _task_root()
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", task_id) or task_id in {".", ".."}:
        return None, (jsonify({"error": "invalid task id"}), 400)
    task_dir = root if _is_task_folder(root) and root.name == task_id else (root / task_id).resolve()
    if not task_dir.is_relative_to(root.resolve()) or not _is_task_folder(task_dir):
        return None, (jsonify({"error": "task not found"}), 404)
    return task_dir, None


@pipeline_bp.route("/api/task/<task_id>/node/<stage>/<node>")
def api_node(task_id: str, stage: str, node: str):
    task_dir, error = _resolve_task(task_id)
    if error:
        return error
    phase_id = request.args.get("phase") or None
    if phase_id and not re.fullmatch(r"phase_\d+", phase_id):
        return jsonify({"error": "invalid phase id"}), 400
    if stage not in {"envgen", "scengen", "querygen", "gradegen", "envevo"}:
        return jsonify({"error": "node not found"}), 404
    if stage in {"querygen", "gradegen"} and not phase_id:
        return jsonify({"error": "phase is required"}), 400
    signature = _task_signature(task_dir)
    if request.args.get("revision") and request.args["revision"] != _revision(signature):
        return jsonify({"error": "Saved task changed; reload overview.", "revision": _revision(signature)}), 409
    key = (str(task_dir), stage, node, phase_id)
    detail = None if request.args.get("refresh") == "1" else _PAYLOAD_CACHE.get(key, signature)
    if detail is None:
        token = _ARTIFACT_CACHE.set({})
        try:
            if stage == "querygen":
                nodes = _query_nodes([_extract_querygen_phase(task_dir, phase_id, node=node)])
            elif stage == "gradegen":
                nodes = _grade_nodes([_extract_gradegen_phase(task_dir, phase_id, node=node)])
            elif stage == "envgen":
                nodes = _extract_envgen(task_dir)["nodes"]
            elif stage == "scengen":
                nodes = _extract_scengen(task_dir, node=node, phase_id=phase_id)["nodes"]
            else:
                nodes = _extract_envevo(task_dir)["nodes"]
            detail = nodes.get(node)
            if detail is None or not detail["ran"]:
                return jsonify({"error": "no saved output for this node"}), 404
        finally:
            _ARTIFACT_CACHE.reset(token)
        latest_signature = _task_signature(task_dir)
        if latest_signature != signature:
            return jsonify({"error": "Saved task changed; reload overview.", "revision": _revision(latest_signature)}), 409
        _PAYLOAD_CACHE.put(key, signature, detail)
    return jsonify({"task_id": task_id, "stage": stage, "node": node, "phase_id": phase_id,
                    "detail": detail, "revision": _revision(signature)})


@pipeline_bp.after_request
def _pipeline_response(response):
    """Standalone and unified viewers share transport compression/revalidation."""
    compressible = response.mimetype in {"application/json", "text/html", "application/javascript", "text/javascript", "text/css"}
    if compressible:
        response.vary.add("Accept-Encoding")
        if request.endpoint == "pipeline.static" and response.status_code == 200:
            response.direct_passthrough = False
        if (response.status_code == 200 and not response.direct_passthrough
                and not response.headers.get("Content-Encoding")
                and (response.content_length or 0) >= 1024
                and request.accept_encodings["gzip"] > 0):
            response.set_data(gzip.compress(response.get_data(), compresslevel=5, mtime=0))
            response.headers["Content-Encoding"] = "gzip"
            if request.endpoint == "pipeline.static" and response.get_etag()[0]:
                response.set_etag(response.get_etag()[0], weak=True)
    if response.status_code == 200 and response.mimetype in {"application/json", "text/html"}:
        response.cache_control.private = True
        response.cache_control.no_cache = True
        response.add_etag()
        response.make_conditional(request)
    return response
