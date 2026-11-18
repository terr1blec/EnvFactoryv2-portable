"""Standalone rubric grade and witnessed repair using the existing evolver."""

import asyncio
from copy import copy, deepcopy
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from agents import Agent

from src.gen.artifacts import operation_folder
from src.gen.evidence import last_payload
from src.gen.rubrics import GRADE_VERSION, judge
from src.gen.env_gen.evolve import EvolutionDecision, _witness_problem, parse_decision, prior_publications
from src.gen.env_gen.library import atomic_bytes, json_bytes, library_lock, pending_receipt, settle_commit, sha256_bytes
from src.gen.env_gen.validation import _definitions, witness_spec
from src.gen.env_gen.consumers import _locks
from src.gen.env_gen.evidence import research_excerpt
from src.utils.hashing import sha256_json
from src.utils.provenance import utc_now
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, retry


REPAIR_PROMPT = """Plan a focused repair of the supplied defects. The original contract, guidelines,
shared handoffs and fixtures stay fixed; research supports them. Do not manufacture prerequisites,
weaken gates or edit unrelated code. Return only a JSON object:
{"reason":"specific root cause","scope":["Class.method"],
"regression":{"initial_state":{},"calls":[{"tool":"environmentlowercase_publicmethod","arguments":{}}],
"assertions":[{"target":"result","call":0,"path":["field"],"equals":expected,"preserve":false}]}}.
Copy exact bindings, including module helpers and any needed new private helpers. Use public calls
with the supplied prefix, e.g. counter_add, and forward IDs with {"$result":0,"path":["id"]}.
For a finding about validate_authoring or AUTHORING_POLICY, you may also use
{"tool":"author_apply_changes","mode":"seed|advance","arguments":{"edits":[{"env":"ExactMember",
"op":"replace","path":"/field","value":"..."}]}}. It returns {"applied":true|false}; assert normal permitted
edits as well as the illegal edit. These scoped calls run the actual WorldAuthor policy and invariant checks.
The witness must fail on baseline in corrected behavior and preserve normal behavior with preserve:true
assertions that already pass. Include legal neighboring cases and history/correction paths affected by
the changed guard. The host derives behavior requirements from the diagnosis; do not restate them.
Use 1..20 public calls and 1..20 assertions, including normal-behavior assertions marked preserve:true.
initial_state is {} for the unchanged default or {"ExactMember":{"state_field":value}} for authentic
prerequisites. State assertion paths start with ExactMember; all paths use literal JSON arrays.
Return {"blocked":"specific conflict or unavailable public witness"} when unsupported.
Native correction and preservation witnesses plus an independent review gate publication.
"""

class RepairBlocked(ValueError):
    """A deliberate, validated planning refusal rather than an output/provider failure."""


def contract_hash(sketch, guidelines, research=""):
    return sha256_json({"sketch": sketch, "guidelines": list(guidelines), "research": research}, strict=True)


def _research(config, name):
    if not getattr(config, "research_folder", None):
        return ""
    path = Path(config.research_folder) / f"{name}.md"
    return path.read_text() if path.is_file() else ""


def shared_contracts(config, name):
    from src.gen.env_gen.consumers import _dependencies
    from src.gen.eco_gen.registry import load_ecosystems

    return _dependencies(load_ecosystems(config.ecosystem_config_path), [name])


def reusable_grade(report, source_hash, expected_contract):
    from src.gen.rubrics import RUBRICS
    if not isinstance(report, dict):
        return False
    rows = report.get("rubrics", [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in rows):
        return False
    return (report.get("grade_version") == GRADE_VERSION and report.get("status") in {"passed", "failed"}
            and not report.get("errors") and {row.get("id") for row in rows} == set(RUBRICS["environment"])
            and len(rows) == len(RUBRICS["environment"])
            and all(row.get("status") in ("passed", "failed") for row in rows)
            and report.get("source_hash") == source_hash and report.get("contract_hash") == expected_contract)


@retry("critique_agent")
async def _plan(generator, context, folder, name, source, sketch, diagnosis, *, sub_id, environment=None,
                previous=None, feedback=None):
    atomic_bytes(folder / "diagnosis.json", json_bytes(diagnosis))
    output = await generator._run_stage(generator.critique_agent, id=context.id, sub_id=sub_id, context=context,
        tags=("repair",), bare_json_tag="repair", build_prompt=lambda: json.dumps({
            "environment": name, "source": source.decode(), "sketch": sketch, "grade": diagnosis,
            **(environment or {}), **({"validation_feedback": feedback} if feedback else {}),
            "tool_prefix": f"{name.lower()}_", "bindings": sorted(_definitions(source))}, ensure_ascii=False))
    plan = last_payload(output.get("repair"))
    if isinstance(plan, str):
        try:
            plan = json.loads(plan)
        except ValueError as exc:
            raise ModelOutputValidationError(f"Repair plan must contain valid JSON: {exc}") from exc
    atomic_bytes(folder / "plan.json", json_bytes(plan))
    if isinstance(plan, dict) and "blocked" in plan:
        if isinstance(plan["blocked"], str) and plan["blocked"].strip():
            raise RepairBlocked(plan["blocked"])
        raise ModelOutputValidationError("blocked must contain a concrete nonempty reason")
    try:
        if not isinstance(plan, dict):
            raise ValueError("Repair plan must be an object")
        failed = [f["message"] for f in diagnosis["findings"] if f["status"] == "failed"]
        regression = {**plan["regression"], "scope": plan["scope"]}
        if any(isinstance(c, dict) and c.get("tool") == "author_apply_changes" for c in regression["calls"]):
            if not any(binding.split(".")[-1] in {"validate_authoring", "AUTHORING_POLICY"}
                       for f in diagnosis["findings"] if f["status"] == "failed" for binding in f.get("scope", [])):
                raise ValueError("Authoring witnesses require a failed authoring finding")
            regression["authoring_member"] = name
        else:
            regression.pop("authoring_member", None)
        decision = parse_decision({
            "action": "repair", "environment": name, "reason": plan["reason"],
            "evidence": [{"path": "diagnosis.json", "detail": "Frozen failed rubric findings"}],
            "required_behavior": failed,
            "preserve": ["Preserve the original interface, authoring permissions, fixtures and all unrelated behavior."],
            "regression": regression}, folder, {name: source}, ("repair",), previous=previous,
            allow_authoring=True, scope_may_grow=((feedback or {}).get("validation") or {}).get("failure_stage") == "review")
        witness_spec(decision.regression, members=[name])
        if not any(item.get("preserve") for item in decision.regression["assertions"]):
            raise ValueError("Repair witness needs normal behavior preservation assertions")
        if problem := await asyncio.to_thread(_witness_problem, folder, name, source, decision.regression, "repair"):
            raise ValueError(problem)
        return decision
    except (ValueError, TypeError, KeyError) as exc:
        raise ModelOutputValidationError(
            f"{exc}\nCorrect the public-call witness against the same source and ALL rubric findings. "
            "Use independent records when one defect's baseline behavior breaks another defect's prerequisites. "
            "Preserve the required behavior, fixtures and business gates; choose blocked if unsupported.") from exc


def latest_grades(config, names):
    """Find the newest completed grade matching current metadata; callers recheck their frozen snapshot."""
    from src.gen.artifacts import report_root
    result = {}
    registry = json.loads(config.environment_config_path.read_text())
    for name in names:
        try:
            sketch = json.loads((config.sketch_folder / f"{name}.json").read_text())
            admission = config.judge_folder / f"{name}.json"
            prior = json.loads(admission.read_text()) if admission.is_file() else {}
            if not isinstance(sketch, dict) or not isinstance(prior, dict):
                continue
            expected_contract = contract_hash(sketch, prior.get("guidelines") or sketch.get("guidelines") or [],
                                              _research(config, name))
            source_hash = registry[name]["code_sha256"]
        except (OSError, ValueError, TypeError, KeyError):
            continue
        paths = sorted((report_root(config) / "environments" / name).glob("*/grade.json"),
                       key=lambda p: p.stat().st_mtime_ns, reverse=True)
        for path in paths:
            try:
                report = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(report, dict) and reusable_grade(report, source_hash, expected_contract):
                result[name] = report
                break
    return result


def _capture(generator, name, *, shared=None, for_repair=False):
    config = generator.config
    with _locks(config):
        if pending_receipt(config.tool_folder).exists():
            raise ValueError("Recover interrupted publication before grading")
        registry = json.loads(config.environment_config_path.read_text())
        if name not in registry:
            raise ValueError(f"Unknown environment {name!r}")
        entry = deepcopy(registry[name])
        if for_repair and Path(entry["path"]).resolve().parent != config.tool_folder.resolve():
            raise ValueError(f"Cannot repair {name}: source must belong to the configured tool folder")
        paths = [Path(entry["path"]).resolve(), (config.sketch_folder / f"{name}.json").resolve(),
                 (config.judge_folder / f"{name}.json").resolve(), generator._evolution_path(name).resolve(),
                 (config.research_folder / f"{name}.md").resolve()]
        files = {p: p.read_bytes() if p.is_file() else None for p in paths}
        if shared is not None:
            shared.update(shared_contracts(config, name))
        if files[paths[0]] is None or sha256_bytes(files[paths[0]]) != entry.get("code_sha256"):
            raise ValueError(f"{name} source does not match its registry hash; restore publication first")
        sketch = json.loads(files[paths[1]])
        if not isinstance(sketch, dict):
            raise ValueError(f"{name} sketch must be an object")
        prior = json.loads(files[paths[2]]) if files[paths[2]] else {}
        if not isinstance(prior, dict):
            raise ValueError(f"{name} admission metadata must be an object")
        return entry, files, files[paths[0]], sketch, prior.get("guidelines") or sketch.get("guidelines") or []


async def grade_source(generator, name, source, sketch, guidelines=(), *, research=None):
    """Source-bound static diagnosis; never publishes admission or execution readiness."""
    artifact = operation_folder(generator.config, "environments", name, uuid4().hex) / "grade.json"
    research = _research(generator.config, name) if research is None else research
    report = {"environment": name, "grade_version": GRADE_VERSION, "source_hash": sha256_bytes(source),
              "contract_hash": contract_hash(sketch, guidelines, research),
              "artifact": str(artifact), "started_at": utc_now(), "status": "incomplete",
              "rubrics": [], "findings": [], "assessment": "llm_source_judgment"}
    try:
        report.update(await judge(generator, "environment", {"name": name, "members": [name],
            "source": source.decode("utf-8"), "sketch": sketch, "guidelines": list(guidelines),
            "research": research_excerpt(research, [t["name"] for t in sketch.get("tools", [])],
                                         getattr(generator.config, "max_evidence_chars", 60000) // 6)}))
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        report["finished_at"] = utc_now()
        atomic_bytes(artifact, json_bytes(report))
    return report


async def grade(generator, name):
    entry, files, source, sketch, guidelines = await settle_commit(_capture, generator, name)
    research = files[(generator.config.research_folder / f"{name}.md").resolve()]
    report = await grade_source(generator, name, source, sketch, guidelines,
                                research=research.decode() if research else "")
    with library_lock(generator.config.tool_folder):
        registry = json.loads(generator.config.environment_config_path.read_text())
        if registry.get(name) != entry or any((p.read_bytes() if p.is_file() else None) != b for p, b in files.items()):
            report.update(status="incomplete", error="stale_snapshot: environment changed during grade")
            atomic_bytes(Path(report["artifact"]), json_bytes(report))
    return report


async def repair(generator, name, *, dry_run=False):
    """Use the evolver's exact witness, revise, validation, review and publication path."""
    shared = {}
    entry, files, source, sketch, guidelines = await settle_commit(
        _capture, generator, name, shared=shared, for_repair=True)
    # The evolver compares resolved artifact paths (e.g. /home symlinked to /data00/home).
    folder = operation_folder(generator.config, "environments", name, uuid4().hex).resolve()
    folder.mkdir(parents=True)
    report = {"environment": name, "artifact": str(folder / "repair.json"), "status": "incomplete",
              "outcome": "incomplete", "published": False, "started_at": utc_now()}
    try:
        research = files[(generator.config.research_folder / f"{name}.md").resolve()]
        research = research.decode() if research else ""
        environment = {"baseline": source, "source": source.decode(), "sketch": sketch,
                       "research": research, "guidelines": guidelines,
                       "publications": prior_publications(files[generator._evolution_path(name).resolve()])}
        environment["shared_contracts"] = shared
        digest, expected = sha256_bytes(source), contract_hash(sketch, guidelines, research)
        diagnosis = latest_grades(generator.config, [name]).get(name)
        if not reusable_grade(diagnosis, digest, expected):
            diagnosis = await grade_source(generator, name, source, sketch, guidelines, research=research)
        report["baseline_grade"] = diagnosis["artifact"]
        if diagnosis["status"] == "passed":
            report.update(status="passed", outcome="unchanged")
            return report
        # Concrete failed findings are the repair obligations; unassessed rubrics carry none.
        if diagnosis["status"] != "failed":
            report["reason"] = "No concrete failed rubric finding to repair; the judgment is incomplete"
            return report
        # Frozen bindings let the normal evolver validate public witnesses without an artificial task.
        saved = folder / "envs" / f"{name}.py"
        atomic_bytes(saved, source)
        atomic_bytes(folder / "run.json", json_bytes({"environment_bindings": {
            name: {"path": f"envs/{name}.py", "source_path": str(Path(entry["path"]).resolve()),
                   "sha256": sha256_bytes(source)}}}))
        # A private worker reuses evolution's correction loop, validation, mandatory review and publication.
        worker = copy(generator)
        worker.config = replace(generator.config, evolve_mode="dry_run" if dry_run else "publish",
                                evolve_review=True, max_evolve_actions=1)
        worker.critique_agent = Agent(name="EnvironmentRepairPlanAgent", model=generator.critique_model,
                                     model_settings=generator.agent_model_settings("critique"), instructions=REPAIR_PROMPT)
        context = SimpleNamespace(id=folder.name)
        planning = {key: environment[key] for key in ("research", "guidelines", "publications", "shared_contracts")}
        decision = await _plan(worker, context, folder, name, source, sketch, diagnosis,
                               sub_id=worker.critique_agent.name, environment=planning)

        async def correct(feedback, previous):
            try:
                return [await _plan(worker, context, folder, name, source, sketch, diagnosis,
                                    sub_id=worker.critique_agent.name, environment=planning,
                                    previous=previous, feedback=feedback)]
            except RepairBlocked as exc:
                return [EvolutionDecision("unchanged", reason=str(exc))]

        records = []
        await worker._run_action(0, decision, folder, folder / "action", {"diagnosis.json": diagnosis},
                                 {name: environment}, {name: entry}, {name: files}, ("repair",), "defects",
                                 records, correct=correct)
        [record] = records
        outcome = record["outcome"]
        report.update(status=("passed" if outcome in {"published", "would_publish"} else
                              "incomplete" if outcome == "incomplete" else "failed"),
                      outcome="dry_run" if outcome == "would_publish" else outcome,
                      published=outcome == "published", reason=record["reason"],
                      evolution=record, attempts=[{**row, "artifact_path": str(folder / row["artifact_path"])}
                                                  for row in record["attempts"]])
        return report
    except asyncio.CancelledError:
        report.update(outcome="cancelled")
        raise
    except RepairBlocked as exc:
        report.update(outcome="refused", reason=f"{type(exc).__name__}: {exc}")
        return report
    except (ModelOutputError, ModelOutputValidationError) as exc:
        report.update(outcome="incomplete", reason=f"{type(exc).__name__}: {exc}")
        return report
    except Exception as exc:
        report.update(outcome="error", reason=f"{type(exc).__name__}: {exc}")
        return report
    finally:
        report["finished_at"] = utc_now()
        try:
            log_name = await generator.dump_log(folder.name, name, "repair")
            log_path = generator.logger.folder(folder.name) / log_name
            if log_path.is_file():
                report["agent_log"] = str(log_path)
        except Exception:
            generator.logger.logger.exception("Could not flush repair agent logs for %s", folder)
        finally:
            try:
                atomic_bytes(Path(report["artifact"]), json_bytes(report))
            finally:
                generator.context_manager.close_session(folder.name)
