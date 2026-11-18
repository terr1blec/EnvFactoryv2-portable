"""Bounded repair in a private library, followed by one guarded group publication."""

import asyncio
from copy import copy, deepcopy
from dataclasses import replace
import difflib
import json
from pathlib import Path
from uuid import uuid4

from src.gen.artifacts import operation_folder, report_root
from src.gen.eco_gen.grade import (_brief, _capture, _handoff_reports, _known_blockers, _locks, _now,
                                    grade, matching_grades, regression_requirements)
from src.gen.eco_gen.registry import (handoff_fingerprint, load_ecosystems, native_handoff_passed,
    save_ecosystems, validate_ecosystem, write_ecosystem_json)
from src.gen.eco_gen.repair_evidence import case_spec, regressions_passed
from src.gen.env_gen import EnvGen
from src.gen.env_gen.evolve import revision_metadata
from src.gen.env_gen.evidence import environment_context
from src.gen.env_gen.grade import _research
from src.gen.env_gen.checks import public_contract, run_checks, declared_effects
from src.gen.env_gen.library import commit, json_bytes, settle_commit, sha256_bytes
from src.gen.env_gen.validation import (_definitions, validate_scope_bindings, witness_spec,
    replay_retained_regressions)
from src.gen.env_gen.consumers import capture_consumers, validate_consumers, merge_consumer_receipts
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, retry
from types import MethodType, SimpleNamespace
from src.gen.patch import apply_delta, same_json
from src.tools.tool_manager import ToolManager
from src.gen.rubrics import RUBRICS


class RepairRefused(ValueError):
    pass


class RepairIncomplete(RepairRefused):
    """Missing evidence, not a plan defect: the planner cannot fix it by retrying."""


def _isolated(generator, base, snapshot, frozen, folder):
    """Every writer, including a missing member's EnvGen, is confined to this library."""
    root = folder / "candidate"
    overrides = {key + "_folder": root / directory for key, directory in (
        ("tool", "tools"), ("sketch", "sketches"), ("judge", "judges"), ("research", "research"),
        ("temp", "temp"), ("rejected", "rejected"), ("report", "reports"))}
    overrides.update(environment_config_path=root / "environments.json",
                     ecosystem_config_path=root / "ecosystems.json", log_folder=Path(base.log_folder) / "repair" / folder.name)
    config = replace(base, **overrides)
    entries = json.loads(frozen.environment_config_path.read_text())
    for member, entry in entries.items():
        # Unchanged sources reference the immutable baseline archive. A revision
        # later swaps this registry entry to its one retained candidate file.
        entry["path"] = str(Path(entry["path"]).resolve())
        for original, target in ((frozen.sketch_folder, config.sketch_folder), (frozen.judge_folder, config.judge_folder)):
            source = original / f"{member}.json"
            if source.is_file():
                (target / source.name).write_bytes(source.read_bytes())
    # These publication destinations and optional research must also remain unchanged.
    with _locks(generator, base):
        if snapshot.changed(generator, base):
            raise RepairRefused("stale_snapshot: library changed during capture")
        for name, entry in snapshot.entries.items():
            if entry is None and (Path(base.tool_folder) / f"{name}.py").exists():
                raise RepairRefused(f"Missing member {name} has an unpublished source; restore publication metadata first")
        for member in snapshot.entries:
            for path in (Path(base.tool_folder) / f"{member}.py", Path(base.judge_folder) / f"{member}.json",
                         Path(base.sketch_folder) / f"{member}.json", Path(base.research_folder) / f"{member}.md",
                         Path(base.tool_folder).parent / "evolution" / f"{member}.json"):
                content = snapshot.read(path)
                if content is not None and path.suffix == ".md":
                    (config.research_folder / path.name).write_bytes(content)
                elif snapshot.entries[member] is None and content is not None and path.parent == Path(base.sketch_folder):
                    (config.sketch_folder / path.name).write_bytes(content)
            research = config.research_folder / f"{member}.md"
            if snapshot.entries[member] is None and not research.exists():
                saved = list(Path(base.rejected_folder).glob(f"{member}.*.md"))
                saved += list((report_root(generator.config) / "ecosystem" / snapshot.spec["name"]).glob(
                    f"*/candidate/rejected/{member}.*.md"))
                saved.sort(key=lambda p: p.stat().st_mtime_ns)
                if saved:
                    research.write_bytes(snapshot.read(saved[-1]))
    config.environment_config_path.write_bytes(json_bytes(entries))
    save_ecosystems(config.ecosystem_config_path, {snapshot.spec["name"]: snapshot.spec})
    isolated = copy(generator)
    isolated.config = copy(generator.config)
    isolated.config.environment_config_path = config.environment_config_path
    isolated.config.ecosystem_config_path = config.ecosystem_config_path
    isolated.config.sketch_folder = config.sketch_folder
    isolated.config.report_folder = folder / "assessments"
    isolated._env_base = config
    return isolated, config


def _check_diagnosis(generator, base, snapshot, validated):
    """A private grade cannot authorize edits after any of its evidence changes."""
    if any((path.read_bytes() if path.is_file() else None) != content for path, content in validated.items()):
        raise RepairRefused("stale_snapshot: private diagnostic sources or metadata changed during grading")
    with _locks(generator, base):
        if snapshot.changed(generator, base):
            raise RepairRefused("stale_snapshot: live source, research or contract changed during grading")


def _actionable_grade(diagnosis):
    """Concrete failed findings authorize repair; unassessed judgments are never obligations."""
    if diagnosis.get("status") not in {"passed", "failed"}:
        return False
    if any(f.get("status") == "failed" for f in diagnosis.get("findings", [])):
        return True
    rows = diagnosis.get("rubrics", [])
    return (not diagnosis.get("errors") and len(rows) == len(RUBRICS["ecosystem"])
            and {row.get("id") for row in rows} == set(RUBRICS["ecosystem"])
            and all(row.get("status") in {"passed", "failed"} for row in rows)
            and all(g.get("status") in {"passed", "failed"} for g in diagnosis.get("member_grades", {}).values()))


def _saved_diagnosis(config, spec, snapshot_key):
    # A second opinion on identical inputs cannot discharge an outstanding failure.
    diagnosis, failures = None, {}
    for path, report in matching_grades(config, spec, snapshot_key):
        has_failures = any(f["status"] == "failed" for f in report["findings"])
        if (diagnosis is None and _actionable_grade(report)) or (has_failures and not failures):
            diagnosis = {**report, "artifact": str(path)}
        for finding in report["findings"]:
            if finding["status"] == "failed":
                issue = {k: v for k, v in finding.items() if k != "id"}
                failures.setdefault(json.dumps(issue, sort_keys=True), {**issue, "source_grade": str(path)})
    if failures:
        diagnosis["status"] = "failed"
        diagnosis["findings"] = [dict(f, id=f"F{i}") for i, f in enumerate(failures.values(), 1)] + [
            dict(f, id=f"F{i}") for i, f in enumerate(
                (f for f in diagnosis["findings"] if f["status"] != "failed"), len(failures) + 1)]
        for row in diagnosis["rubrics"]:
            row["findings"] = [f["id"] for f in diagnosis["findings"]
                               if f.get("level") == "ecosystem" and f.get("rubric") == row["id"]]
            if any(f["status"] == "failed" and f["id"] in row["findings"] for f in diagnosis["findings"]):
                row["status"] = "failed"
    return diagnosis


def _prior_failures(generator, base, snapshot):
    failures = {}
    for name, entry in snapshot.entries.items():
        if entry is not None:
            continue
        paths = list(Path(base.rejected_folder).glob(f"{name}.*.judge.json"))
        paths += list((report_root(generator.config) / "ecosystem" / snapshot.spec["name"]).glob(
            f"*/candidate/rejected/{name}.*.judge.json"))
        for path in sorted(paths, key=lambda p: p.stat().st_mtime_ns, reverse=True):
            try:
                item = json.loads(snapshot.read(path))
            except (OSError, ValueError):
                continue
            if isinstance(item, dict) and item.get("outcome") == "contract_conflict":
                failures[name] = {"artifact": str(path), "reason": item.get("reason", ""),
                                  "outcome": item["outcome"]}
                break
    return failures


def _surfaces(config, names, findings=()):
    manager = ToolManager(builtin_config_path="")
    entries = json.loads(config.environment_config_path.read_text())
    try:
        result = {}
        for name in names:
            if name not in entries:
                continue
            entry = entries[name]
            source = Path(entry["path"]).read_bytes()
            if not manager.register_server(name, entry["path"], source_code=source):
                raise RepairRefused(f"Could not load {name}")
            sketch = json.loads((config.sketch_folder / f"{name}.json").read_text())
            relevant = [f for f in findings if name in f.get("members", [])]
            bindings = [binding for finding in relevant for binding in finding.get("scope", [])]
            result[name] = {"public_contract": public_contract(manager, name),
                            "authoring_policy": manager.authoring_policy(name),
                            "opening": manager.default_world(name), "bindings": sorted(_definitions(source)),
                            "source_context": environment_context(name, source.decode(), sketch,
                                json.dumps(relevant, ensure_ascii=False), config.max_evidence_chars,
                                _research(config, name), bindings=bindings)}
        return result
    finally:
        manager.shutdown()


def _contract_candidate(spec, delta):
    candidate = apply_delta(_brief(spec), delta)
    for edit in delta:
        if edit["path"][0] not in {"facts", "handoffs"}:
            raise RepairRefused("Contract repair can change only facts/handoffs; membership, clock and "
                                "responsibilities stay fixed")
    candidate = validate_ecosystem(candidate)
    old_edges = spec.get("handoffs", [])
    new_edges = candidate.get("handoffs", [])
    for edge in old_edges:
        matches = [e for e in new_edges if all(e[k] == edge[k] for k in
                   ("producer", "recipient", "produce_tool", "receive_tool", "payload_path"))]
        if len(matches) != 1 or not set(edge["payload"]) <= set(matches[0]["payload"]):
            raise RepairRefused("Contract repair cannot remove/redirect an existing edge or wire field")
    return candidate


def _requiredness(old, new, *, allow_additions=False):
    """Nullable never silently becomes optional or acquires a synthetic default."""
    if isinstance(old, dict) and isinstance(new, dict):
        if "required" in old:
            before, after = old["required"], new.get("required")
            if before != after and not (allow_additions and isinstance(after, list) and set(before) <= set(after)):
                raise RepairRefused("Schema repair must preserve requiredness")
        if ("default" in old) != ("default" in new) or ("default" in old and not same_json(old["default"], new["default"])):
            raise RepairRefused("Schema repair must preserve existing default semantics")
        for key in old.keys() & new.keys():
            _requiredness(old[key], new[key], allow_additions=allow_additions)
    elif isinstance(old, list) and isinstance(new, list):
        for left, right in zip(old, new):
            _requiredness(left, right, allow_additions=allow_additions)


def _authoring_candidate(policy, delta, *, allow_contract_update=False, contract_delta=()):
    """Only an explicit contract repair may change an existing allocation prefix."""
    if not delta:
        return policy
    if not allow_contract_update or not contract_delta:
        raise RepairRefused("Counter namespace metadata requires an approved contract repair")
    for edit in delta:
        path = edit.get("path") if isinstance(edit, dict) else None
        if (not isinstance(path, list) or len(path) != 3 or path[0] != "collections"
                or not isinstance(path[1], str) or path[2] != "counter_prefix"
                or edit.get("before_present") is not True or edit.get("after_present") is not True
                or not isinstance(edit.get("before"), str) or not isinstance(edit.get("after"), str)
                or not edit["after"]):
            raise RepairRefused("Authoring exceptions may only replace an existing collection counter_prefix")
    return apply_delta(policy, delta)


def _validate_plan(plan, snapshot, surfaces, findings, blockers, published_cases, *, allow_contract_update=False,
                   construction=False):
    if not isinstance(plan, dict) or plan.get("action") not in {"repair", "evidence", "contract_update_required", "blocked"}:
        raise RepairRefused("Invalid repair action")
    if not isinstance(plan.get("reason"), str) or not plan["reason"].strip():
        raise RepairRefused("Repair plan needs a concrete reason")
    if plan["action"] == "blocked":
        return deepcopy(snapshot.spec)
    if plan["action"] == "contract_update_required" and not plan.get("contract_delta"):
        raise RepairRefused("Contract update requested without a concrete scoped delta")
    if construction and (plan.get("members") or plan.get("regressions")):
        raise RepairRefused("Construction triage may only return a contract_delta; members are built separately "
                            "and witnesses belong to the repair plan after construction")
    members, cases = plan.get("members", []), plan.get("regressions", [])
    if not isinstance(members, list) or len(members) > len(snapshot.entries) or not isinstance(cases, list) or len(cases) > 12:
        raise RepairRefused("Repair exceeds the member/regression budget")
    seen = set()
    for member in members:
        if not isinstance(member, dict):
            raise RepairRefused("Member repairs must be objects")
        name = member.get("name")
        if name not in surfaces or name in seen:
            raise RepairRefused("Only distinct members with authoritative source baselines may be revised")
        seen.add(name)
        if (not isinstance(member.get("instruction"), str) or not member["instruction"].strip()
                or not isinstance(member.get("scope"), list) or not member["scope"]
                or any(not isinstance(n, str) or not n or any(not s.isidentifier() for s in n.split("."))
                       for n in member["scope"])):
            raise RepairRefused("Member repair requires exact AST bindings and an actionable instruction")
        if not set(member["scope"]) & set(surfaces[name]["bindings"]):
            raise RepairRefused("Repair scope must include an existing defective binding")
        try:
            validate_scope_bindings(member["scope"], surfaces[name]["bindings"])
        except ValueError as exc:
            raise RepairRefused(str(exc)) from exc
        expected = apply_delta(surfaces[name]["public_contract"], member.get("schema_delta", []))
        if not set(surfaces[name]["public_contract"]["tools"]) <= set(expected["tools"]):
            raise RepairRefused("Schema repair cannot remove existing public tools")
        _requiredness(surfaces[name]["public_contract"], expected,
                      allow_additions=allow_contract_update and bool(plan.get("contract_delta")))
        for edit in member.get("schema_delta", []):
            new_schema = (len(edit["path"]) == 2 and edit["path"][0] in {"tools", "state"}
                          and not edit["before_present"] and allow_contract_update and bool(plan.get("contract_delta")))
            if not new_schema and (len(edit["path"]) < 3 or edit["path"][0] not in {"tools", "state"}):
                raise RepairRefused("Schema delta must name a precise tool/state field")
        _authoring_candidate(surfaces[name]["authoring_policy"], member.get("authoring_delta", []),
                             allow_contract_update=allow_contract_update, contract_delta=plan.get("contract_delta", []))
        apply_delta(surfaces[name]["opening"], member.get("opening_delta", []))
        for edit in member.get("opening_delta", []):
            neutral_addition = (allow_contract_update and bool(plan.get("contract_delta")) and not edit["before_present"]
                                and edit["after_present"] and edit["after"] in (None, [], {}))
            reference_alignment = (edit["before_present"] and edit["after_present"]
                    and isinstance(edit["before"], str) and isinstance(edit["after"], str)
                    and str(edit["path"][-1]).endswith(("_id", "_ref", "reference_id")))
            if not neutral_addition and not reference_alignment:
                raise RepairRefused("Opening deltas may only align a reference ID or add explicitly approved empty contract state")
    ids = set()
    known = {case["id"]: case for case in published_cases}
    for case in cases:
        case_spec(case, members=snapshot.entries)
        if case["id"] in ids or (case["id"] in known and known[case["id"]] != case):
            raise RepairRefused("Regression IDs must be unique; published witnesses are immutable")
        ids.add(case["id"])
        if not isinstance(case.get("finding_ids", []), list) or not set(case.get("finding_ids", [])) <= {f["id"] for f in findings}:
            raise RepairRefused("Regression must reference actual findings")
        if not any(check.get("preserve") for check in case["assertions"]):
            raise RepairRefused("A repair witness needs normal behavior preservation assertions")
    if members and not cases:
        raise RepairRefused("Source changes require executable fail-before/pass-after cases")
    required = {f["id"] for f in findings if f["status"] == "failed"}
    if not required <= {identifier for case in cases for identifier in case.get("finding_ids", [])}:
        raise RepairRefused("Repair witnesses must address every failed rubric and native finding")
    if required and not members and not plan.get("contract_delta"):
        raise RepairRefused("Failed findings require a witnessed source or approved contract correction")
    for finding in findings:
        if finding["status"] != "failed":
            continue
        related = [case for case in cases if finding["id"] in case.get("finding_ids", [])]
        if not any(any(not check.get("preserve") for check in case["assertions"]) for case in related):
            raise RepairRefused(f"Finding {finding['id']} needs a correction witness, not only preservation controls")
        if not plan.get("contract_delta") and not seen.intersection(finding.get("members", [])):
            raise RepairRefused(f"Finding {finding['id']} has no affected member correction")
        if not any(any(call["tool"].startswith(name.lower() + "_")
                       for call in case["calls"] for name in finding.get("members", [])) for case in related):
            raise RepairRefused(f"Finding {finding['id']} has no affected public workflow witness")
    for member in seen:
        if not any(any(call["tool"].startswith(member.lower() + "_") for call in case["calls"]) for case in cases):
            raise RepairRefused(f"No public regression exercises {member}")
    addressed = {path for case in cases for path in case.get("blocker_artifacts", [])}
    if not {b["artifact"] for b in blockers} <= addressed:
        raise RepairRefused("Every historical business blocker needs a fixed recovery regression")
    return _contract_candidate(snapshot.spec, plan.get("contract_delta", []))


async def _review(generator, packet, artifact):
    result = await generator._operation(generator.review_repair, packet)
    write_ecosystem_json(artifact, result)
    if (not isinstance(result, dict) or result.get("approved") is not True
            or not isinstance(result.get("reason"), str) or not result["reason"].strip()):
        raise RepairRefused("Independent preservation review did not approve the repair")
    required = {f["id"] for f in packet["baseline_diagnosis"]["findings"] if f["status"] == "failed"}
    reviewed = result.get("findings", [])
    # Every obligation needs a passed resolution; extra passed rows (e.g. a rubric id) are harmless,
    # while any failed/incomplete row blocks even under an approved verdict.
    if required and (not isinstance(reviewed, list)
            or any(not isinstance(row, dict) or row.get("status") != "passed"
                   or not isinstance(row.get("reason"), str) or not row["reason"].strip() for row in reviewed)
            or not required <= {row.get("id") for row in reviewed}):
        raise RepairRefused("Independent review must resolve every original failed rubric and native finding")
    return result


def _regression_summary(report):
    cases = []
    for row in report.get("regressions", []):
        summary = {k: row.get(k) for k in ("id", "passed", "assertions", "observed", "native_errors",
                                          "state_errors", "blocked_attempts", "unresolved_calls")}
        summary["executed_calls"] = [{k: event[k] for k in ("sequence", "environment", "tool_name", "arguments", "outcome")}
                                     for event in row.get("ledger", []) if not event.get("duplicate_probe")]
        cases.append(summary)
    return {"artifact": report["artifact"], "source_hashes": report["source_hashes"], "status": report["status"],
            "cases": cases}


def _check_baseline(cases, result, findings=()):
    rows = {r["id"]: r for r in result["regressions"]}
    reproduced = False
    for case in cases:
        row = rows[case["id"]]
        preserve = [i for i, check in enumerate(case["assertions"]) if check.get("preserve")]
        intended = [i for i in range(len(case["assertions"])) if i not in preserve]
        if not all(row["assertions"][i] for i in preserve):
            raise RepairRefused("Baseline does not satisfy the witness's normal preservation assertions")
        if not intended:
            if not row["passed"]:
                raise RepairRefused("Baseline preservation control did not pass native execution")
            continue
        if all(row["assertions"][i] for i in intended) and not row.get("native_errors") and not row.get("state_errors"):
            raise RepairRefused("The proposed defect did not reproduce on the baseline")
        reproduced = True
    if not reproduced:
        raise RepairRefused("Source changes require a reproduced correction, not only preservation controls")
    for finding in findings:
        if finding["status"] != "failed":
            continue
        covered = False
        for case in cases:
            if finding["id"] not in case.get("finding_ids", []):
                continue
            row = rows[case["id"]]
            intended = [i for i, check in enumerate(case["assertions"]) if not check.get("preserve")]
            if intended and (any(not row["assertions"][i] for i in intended)
                             or row.get("native_errors") or row.get("state_errors")):
                covered = True
                break
        if not covered:
            raise RepairRefused(f"Finding {finding['id']} did not reproduce in its correction witnesses")


async def _native_audit(generator, spec, config, folder, *, replay_from=None):
    if replay_from is not None:
        paths = _handoff_reports(*replay_from, spec["name"])
        for path in sorted(paths, key=lambda path: path.stat().st_mtime_ns, reverse=True):
            try:
                prior = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if (not isinstance(prior, dict) or prior.get("contract_hash") != handoff_fingerprint(spec)
                    or "regressions" in prior
                    or not isinstance(prior.get("ledger"), list) or not prior["ledger"]):
                continue
            replay = await generator._operation(generator.audit_handoffs, spec, config,
                replay_events=prior["ledger"], report_path=folder / "handoff_replay.json")
            if native_handoff_passed(spec, replay) or replay.get("status") in {"defect", "invalid_sources"}:
                return replay
            break
    return await generator._operation(generator.audit_handoffs, spec, config,
        report_path=folder / "handoff.json")


@retry("_repair_plan_agent")
async def _planned_repair(generator, context, packet, snapshot, surfaces, findings, blockers,
                          published_cases, config, folder, allow_contract_update, construction=False):
    plan = await generator.plan_repair(context, packet)
    write_ecosystem_json(folder / "plan.json", plan)
    before = None
    try:
        if isinstance(plan, dict) and plan.get("action") == "blocked":
            unchanged = _validate_plan(plan, snapshot, surfaces, findings, blockers, published_cases,
                allow_contract_update=allow_contract_update, construction=construction)
            return plan, unchanged, None
        if isinstance(plan, dict) and plan.get("contract_delta") and not allow_contract_update:
            return plan, _contract_candidate(snapshot.spec, plan["contract_delta"]), None
        held = (packet.get("construction_plan") or {}).get("contract_delta", [])
        if held and (not isinstance(plan, dict) or any(not any(same_json(edit, current)
                for current in plan.get("contract_delta", [])) for edit in held)):
            raise RepairRefused("Repair plan must retain every approved construction contract delta")
        candidate_spec = _validate_plan(plan, snapshot, surfaces, findings, blockers, published_cases,
            allow_contract_update=allow_contract_update, construction=construction)
        new_cases = plan.get("regressions", [])
        if new_cases:
            before = await generator.audit_handoffs(context, packet.get("current_spec", snapshot.spec), config,
                regression_cases=new_cases, report_path=folder / "baseline_regressions.json")
            if before["status"] not in {"passed", "defect"}:
                raise RepairIncomplete("Baseline witness execution is incomplete; no source defect established")
            if plan.get("members") or plan.get("contract_delta"):
                _check_baseline(new_cases, before, findings)
            elif not regressions_passed(new_cases, before):
                raise RepairRefused("Evidence continuation must pass on unchanged baseline source")
        return plan, candidate_spec, before
    except (ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, RepairIncomplete):
            raise
        evidence = _regression_summary(before) if before is not None else None
        raise ModelOutputValidationError(str(exc) + "\nBaseline witness feedback: " +
            json.dumps(evidence, ensure_ascii=False)) from exc


def _verify_member(name, config, member, candidate, original_surface, *, allow_contract_update=False, contract_delta=()):
    """revise() already enforces exact scope, compatibility, schema drift, checks and admission hashes."""
    if not candidate.admission.get("admitted"):
        raise RepairRefused(f"{name} candidate was not mechanically admitted")
    manager = ToolManager(builtin_config_path="")
    try:
        entry = json.loads(config.environment_config_path.read_text())[name]
        if not manager.register_server(name, entry["path"], source_code=candidate.source):
            raise RepairRefused(f"Cannot load {name} candidate")
        expected_policy = _authoring_candidate(original_surface["authoring_policy"], member.get("authoring_delta", []),
                                               allow_contract_update=allow_contract_update, contract_delta=contract_delta)
        if expected_policy != manager.authoring_policy(name):
            raise RepairRefused(f"{name} changed protected authoring permissions")
        if not same_json(apply_delta(original_surface["opening"], member.get("opening_delta", [])), manager.default_world(name)):
            raise RepairRefused(f"{name} changed protected opening facts")
    finally:
        manager.shutdown()


def _baseline_findings(config, name, source, sketch):
    """Deterministic findings the admitted baseline already has; a scoped repair is not asked to fix them."""
    manager = ToolManager(builtin_config_path="")
    try:
        entry = json.loads(config.environment_config_path.read_text())[name]
        if not manager.register_server(name, entry["path"], source_code=source):
            raise RepairRefused(f"Could not load {name} baseline")
        return run_checks(manager, name, declared_effects(sketch))
    finally:
        manager.shutdown()


def _member_history_regressions(base, snapshot):
    """Retain the same member-local witnesses consumed by ordinary environment revision."""
    result = {}
    for name in snapshot.entries:
        content = snapshot.files[(Path(base.tool_folder).parent / "evolution" / f"{name}.json").resolve()]
        prior = snapshot.files.get((Path(base.judge_folder) / f"{name}.json").resolve())
        admission = json.loads(prior) if prior else {}
        history = json.loads(content) if content else {"revisions": admission.get("revisions", [])}
        if not isinstance(history, dict) or not isinstance(history.get("revisions", []), list):
            raise RepairRefused(f"Invalid evolution history for {name}; restore publication metadata first")
        cases = []
        for row in history.get("revisions", []):
            if not isinstance(row, dict):
                raise RepairRefused(f"Invalid evolution revision for {name}")
            if regression := row.get("regression"):
                witness_spec(regression, members=[name])
                cases.append(deepcopy(regression))
        result[name] = cases
    return result


def _verify_member_history(snapshot, config, validated, regressions, changed):
    result = {"passed": True, "members": {}}
    entries = json.loads(validated[config.environment_config_path.resolve()])
    for name in changed:
        cases = regressions[name]
        if not cases:
            continue
        entry = snapshot.entries[name]
        if entry is None:
            raise RepairRefused(f"Retained {name} witnesses need an authoritative baseline opening")
        before, after = ToolManager(builtin_config_path=""), ToolManager(builtin_config_path="")
        row = {"passed": False, "preservation_replays": 0}
        result["members"][name] = row
        try:
            baseline = snapshot.files[Path(entry["path"]).resolve()]
            candidate = validated[Path(entries[name]["path"]).resolve()]
            if (not before.register_server(name, entry["path"], source_code=baseline)
                    or not after.register_server(name, entries[name]["path"], source_code=candidate)):
                raise RepairRefused(f"Could not load {name} for retained public witness replay")
            replay_retained_regressions(before, after, cases, report=row)
            row["passed"] = True
        except RepairRefused:
            raise
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            row["reason"] = str(exc)
            result.update(passed=False, reason=f"{name}: {exc}")
            return result
        finally:
            before.shutdown()
            after.shutdown()
    return result


def _candidate_files(config):
    paths = [config.environment_config_path, config.ecosystem_config_path]
    registry = json.loads(config.environment_config_path.read_text())
    for name, entry in registry.items():
        paths += [Path(entry["path"]), config.sketch_folder / f"{name}.json",
                  config.judge_folder / f"{name}.json", config.research_folder / f"{name}.md"]
    files = {path.resolve(): path.read_bytes() if path.is_file() else None for path in paths}
    for name, entry in registry.items():
        source = files[Path(entry["path"]).resolve()]
        if source is None or sha256_bytes(source) != entry["code_sha256"]:
            raise RepairRefused(f"Candidate source hash mismatch for {name}")
    return files


def _check_current(generator, base, snapshot, validated, consumers, consumer_result, replacements):
    if any((path.read_bytes() if path.is_file() else None) != content for path, content in validated.items()):
        raise RepairRefused("stale_snapshot: candidate files changed after validation")
    with _locks(generator, base):
        if snapshot.changed(generator, base):
            raise RepairRefused("stale_snapshot: live library changed during repair")
        proposed = {}
        for name, replacement in replacements.items():
            entry = snapshot.entries[name]
            path = Path(entry["path"]) if entry else Path(base.tool_folder) / f"{name}.py"
            proposed[path.resolve()] = replacement["source"]
            proposed[(Path(base.sketch_folder) / f"{name}.json").resolve()] = json_bytes(replacement["sketch"])
        if refusal := merge_consumer_receipts(base, consumers, consumer_result, proposed):
            raise RepairRefused(refusal)


def _publish(generator, base, snapshot, config, spec, changed, report, cases, validated, consumers, consumer_result, native,
             *, action="repair", reserved_members=(), existing_cases=None):
    """The library lock precedes the ecosystem lock throughout commit and rollback."""
    destination = generator.config.ecosystem_config_path.resolve()
    files, replacements = {}, {}
    staged = json.loads(validated[config.environment_config_path.resolve()])
    for name in changed:
        entry = snapshot.entries[name]
        source_path = Path(entry["path"]).resolve() if entry else (base.tool_folder / f"{name}.py").resolve()
        source = validated[Path(staged[name]["path"]).resolve()]
        digest = sha256_bytes(source)
        replacements[name] = {**(entry or staged[name]), "path": str(source_path), "code_sha256": digest,
                              "admitted_at": _now(), **({"repair_operation": report["operation_id"]} if action == "repair" else {})}
        files[source_path] = source
        for original, target in ((config.sketch_folder, base.sketch_folder), (config.judge_folder, base.judge_folder)):
            files[Path(target) / f"{name}.json"] = validated[(original / f"{name}.json").resolve()]
        research = config.research_folder / f"{name}.md"
        if not entry and research.is_file():
            files[Path(base.research_folder) / research.name] = validated[research.resolve()]
        if action == "repair":
            history_path = Path(base.tool_folder).parent / "evolution" / f"{name}.json"
            content = snapshot.files[history_path.resolve()]
            prior = json.loads(files[Path(base.judge_folder) / f"{name}.json"]) if files.get(Path(base.judge_folder) / f"{name}.json") else {}
            history, admission = revision_metadata(name, prior, content, action="repair",
                reason=report.get("reason", "Resolve ecosystem rubric and native blockers"), before_sha256=entry.get("code_sha256") if entry else None,
                after_sha256=digest, edit_id=report["operation_id"], report=report["artifact"],
                validation={"passed": True, "path": report["artifact"]}, trigger_ecosystem=spec["name"],
                artifact_path=str(Path(report["artifact"]).parent))
            files[history_path] = json_bytes(history)
            files[Path(base.judge_folder) / f"{name}.json"] = json_bytes(admission)
    hashes = {n: e["code_sha256"] for n, e in staged.items() if n in spec["environments"]}
    if not native_handoff_passed(spec, native) or native["source_hashes"] != hashes:
        raise RepairRefused("Full current native proof is required for publication")
    if cases:
        files[Path(report["artifact"]).parent / "regression_suite.json"] = json_bytes({
            "published": True, "ecosystem": spec["name"], "source_hashes": hashes, "cases": cases})
    published = {**report, "status": "passed", "outcome": "published", "published": True,
                 "receipt_published": True, "finished_at": _now()}
    files[Path(report["artifact"])] = json_bytes(published)
    # Dependency receipts are merged inside the commit guard under both locks.
    def guard(_registry):
        if snapshot.changed(generator, base) or any(
                (path.read_bytes() if path.is_file() else None) != content for path, content in validated.items()):
            return "stale_snapshot: library, ecosystem or candidate changed during repair"
        if existing_cases is not None and regression_requirements(generator, spec["name"]) != list(existing_cases):
            return "stale_snapshot: published ecosystem recovery requirements changed during revision"
        # Merge receipts under both publication locks, allowing independent ecosystem
        # repairs to finish concurrently without overwriting each other's definitions.
        if refusal := merge_consumer_receipts(base, consumers, consumer_result, files):
            return refusal
        latest = json.loads(files[destination]) if destination in files else load_ecosystems(destination)
        reserved = {member.casefold() for name, other in latest.items() if name != spec["name"]
                    for member in other["environments"]}
        if reserved & {name.casefold() for name in reserved_members}:
            return "stale_snapshot: new member names were reserved by another ecosystem"
        latest[spec["name"]] = {**_brief(spec), "handoff_validation": {
            "passed": True, "contract_hash": handoff_fingerprint(spec), "source_hashes": hashes,
            "artifact": str(Path(report["artifact"]).resolve())}}
        files[destination] = json_bytes(latest)
        files[Path(report["artifact"])] = json_bytes(published)
        return ""
    for path in files:
        target = Path(path).resolve()
        if target != destination and not target.is_relative_to(Path(base.tool_folder).resolve().parent):
            raise RepairRefused(f"Repair publication target is outside the recoverable library: {target}")
    refusal = commit(base.tool_folder, base.environment_config_path, files,
        lambda registry: {**registry, **replacements}, guard=guard, edit_id=report["operation_id"],
        ecosystem_config_path=destination)
    if refusal:
        raise RepairRefused(refusal)
    report.update(published)


async def repair(generator, name, *, dry_run=False, allow_contract_update=False):
    if type(dry_run) is not bool or type(allow_contract_update) is not bool:
        raise TypeError("Repair flags must be booleans")
    if name not in load_ecosystems(generator.config.ecosystem_config_path):
        raise ValueError(f"Unknown ecosystem {name!r}; repair requires an existing ecosystem")
    identifier = uuid4().hex
    folder = operation_folder(generator.config, "ecosystem", name, identifier)
    folder.mkdir(parents=True)
    report = {"ecosystem": name, "repair_version": 1, "operation_id": identifier,
        "artifact": str(folder / "repair.json"), "started_at": _now(), "status": "incomplete",
        "outcome": "incomplete", "dry_run": dry_run, "allow_contract_update": allow_contract_update,
        "published": False, "receipt_published": False, "changed_members": [], "stages": [], "usage": None,
        "log_folder": str(generator.config.log_folder)}
    snapshot, base = None, None
    try:
        base = generator._env_config()
        baseline = folder / "baseline"
        baseline.mkdir()
        snapshot, frozen = await settle_commit(_capture, generator, base, name, baseline)
        grade_key = snapshot.grade_key()
        write_ecosystem_json(folder / "spec.json", snapshot.spec)
        isolated, config = await settle_commit(_isolated, generator, base, snapshot, frozen, folder)
        validated = await settle_commit(_candidate_files, config)
        member_regressions = await settle_commit(_member_history_regressions, base, snapshot)
        original_hashes = {n: e["code_sha256"] for n, e in snapshot.entries.items() if e}
        report["source_hashes"] = original_hashes
        published_cases = regression_requirements(generator, name)
        with _locks(generator, base):
            prior_failures = _prior_failures(generator, base, snapshot)
        consumers = await settle_commit(capture_consumers, base, list(snapshot.entries), exclude=(name,))
        missing = [n for n, e in snapshot.entries.items() if e is None]
        candidate_spec, cases = deepcopy(snapshot.spec), published_cases
        plan, before, packet = None, None, {}
        isolated._repair_plan_agent = SimpleNamespace(name="EcosystemRepairPlanAgent")
        planner = MethodType(_planned_repair, isolated)
        if missing and (prior_failures or allow_contract_update):
            # Triage saved construction conflicts, never request edits of absent source.
            findings = [{"id": f"F{i + 1}", "code": "missing_member", "owner": "member", "status": "incomplete",
                         "message": "Member has not been registered.", "members": [member]}
                        for i, member in enumerate(missing)]
            triage = {"spec": _brief(snapshot.spec), "findings": findings, "members": {}, "blockers": [],
                "published_regressions": published_cases, "prior_member_failures": prior_failures,
                "allow_contract_update": allow_contract_update,
                "missing_member_research": {n: _research(config, n)[:12000] for n in missing}}
            plan, candidate_spec, _ = await isolated._operation(planner, triage, snapshot, {}, findings, [],
                published_cases, config, folder / "construction", allow_contract_update, True)
            report["reason"] = plan["reason"]
            if plan.get("contract_delta") and not allow_contract_update:
                report.update(outcome="contract_update_required")
                return report
            if plan["action"] == "blocked":
                raise RepairRefused(plan["reason"])
            config.environment_guidance = "\n\n".join(filter(None, (config.environment_guidance,
                "Reviewed missing member construction diagnosis: " + plan["reason"])))
            save_ecosystems(config.ecosystem_config_path, {snapshot.spec["name"]: candidate_spec})
        for member in missing:
            row = {"name": member, "admitted": False, "attempts": []}
            saved = config.research_folder / f"{member}.md"
            try:
                await isolated._build_member(candidate_spec, row,
                    research_report=saved.read_text() if saved.is_file() else "")
            finally:
                write_ecosystem_json(folder / "missing" / f"{member}.json", row)
            if not row["admitted"]:
                raise RepairRefused(f"Missing member {member}: {row['attempts'][-1]['error']}")
            report["changed_members"].append(member)
        validated = await settle_commit(_candidate_files, config)
        baseline_hashes = {n: e["code_sha256"] for n, e in json.loads(validated[config.environment_config_path.resolve()]).items()}
        diagnostic_sources = {Path(entry["path"]).resolve(): validated[Path(entry["path"]).resolve()]
                              for entry in json.loads(validated[config.environment_config_path.resolve()]).values()}
        native = await _native_audit(isolated, candidate_spec, config, baseline,
            replay_from=(generator, base) if not missing and candidate_spec == snapshot.spec else None)
        report["baseline_native"] = native["artifact"]
        saved = (await settle_commit(_saved_diagnosis, generator.config, snapshot.spec, grade_key)
                 if not missing and candidate_spec == snapshot.spec else None)
        if saved:
            diagnosis = saved
            report["baseline_grade"] = saved["artifact"]
        elif native["status"] in {"defect", "invalid_sources"}:
            # Concrete current native failures already authorize witnessed repair. Static
            # member/ecosystem rubrics add no prerequisite to fixing this exact blocker.
            diagnosis = {"status": "failed", "rubrics": [], "findings": [], "usage": None,
                         "artifact": native["artifact"], "intake": "native"}
        else:
            diagnosis = await grade(isolated, name)
            report["baseline_grade"] = diagnosis["artifact"]
        await settle_commit(_check_diagnosis, generator, base, snapshot, validated)
        diagnosis = deepcopy(diagnosis)
        diagnosis["artifact"] = str(baseline / "diagnosis.json")
        report["baseline_diagnosis"] = diagnosis["artifact"]
        if diagnosis.get("intake") != "native" and not _actionable_grade(diagnosis):
            write_ecosystem_json(Path(diagnosis["artifact"]), diagnosis)
            report.update(outcome="evidence_incomplete", reason="Two-level rubric grading has no complete verdict or "
                          "concrete failed finding; no source edits or publication authorized")
            return report
        # Unassessed judgments stay on record but are never repair obligations.
        diagnosis["unassessed"] = [f for f in diagnosis.get("findings", []) if f.get("status") == "incomplete"]
        diagnosis["findings"] = [f for f in diagnosis.get("findings", []) if f.get("status") != "incomplete"]

        def add_finding(**item):
            finding_id = f"F{len(diagnosis['findings']) + len(diagnosis['unassessed']) + 1}"
            diagnosis["findings"].append({"id": finding_id, **item})

        if not native_handoff_passed(candidate_spec, native):
            concrete = native["status"] in {"defect", "invalid_sources"}
            if diagnosis["status"] != "failed":
                diagnosis["status"] = "failed" if concrete else "incomplete"
            add_finding(code="native_blocker" if concrete else "native_evidence",
                owner="member" if concrete else "evidence", status="failed" if concrete else "incomplete",
                message=native.get("error") or json.dumps(native.get("checks", [])),
                members=list(snapshot.entries), evidence=native["artifact"],
                source_checks=native.get("source_checks", []), native_checks=native.get("checks", []))
        blockers = await settle_commit(_known_blockers, generator, base, snapshot,
            {"source_hashes": original_hashes, "contract_hash": handoff_fingerprint(snapshot.spec)}, exclude=(folder,))
        report["known_blockers"] = blockers
        if published_cases:
            baseline_regressions = await isolated._operation(isolated.audit_handoffs, candidate_spec, config,
                regression_cases=published_cases,
                report_path=folder / "published_regressions.json")
            if regressions_passed(published_cases, baseline_regressions) and baseline_regressions["source_hashes"] == baseline_hashes:
                covered = {path for case in published_cases for path in case.get("blocker_artifacts", [])}
                blockers = [blocker for blocker in blockers if blocker["artifact"] not in covered]
            elif baseline_regressions["status"] != "defect":
                report.update(outcome="evidence_incomplete", reason="Published recovery regression assessment is incomplete")
                return report
            else:
                diagnosis["status"] = "failed"
                add_finding(code="recovery_regression", owner="member", status="failed",
                    message="A published recovery witness failed.", members=list(snapshot.entries),
                    evidence=baseline_regressions["artifact"])
        report["pending_blockers"] = blockers
        for blocker in blockers:
            add_finding(code="known_blocker_requires_regression", owner="evidence", status="incomplete",
                message=blocker["error"], members=list(snapshot.entries), evidence=blocker["artifact"])
        write_ecosystem_json(Path(diagnosis["artifact"]), diagnosis)
        # Native evidence reaches agents once, through the capped joint_evidence/candidate_native fields.
        obligations = {key: diagnosis.get(key, []) for key in ("status", "rubrics", "findings")}
        report["stages"].append({"phase": "baseline", "status": diagnosis["status"], "artifact": diagnosis["artifact"]})
        report["usage"] = diagnosis["usage"]
        if diagnosis["status"] != "passed" or blockers:
            # A joint budget/provider failure without a concrete defect is not a Code request.
            evidence_only = not blockers and all(f["owner"] in {"auditor", "infrastructure", "evidence"}
                                                 for f in diagnosis["findings"])
            if evidence_only:
                report.update(outcome="evidence_incomplete", reason="Fresh joint evidence remains incomplete; no implementation defect established")
                return report
            report["usage"] = None # Missing-member, planning, Code and review costs live in linked raw logs.
            surfaces = await settle_commit(_surfaces, config, snapshot.entries, diagnosis["findings"])
            packet = {"spec": _brief(snapshot.spec), "findings": diagnosis["findings"], "blockers": blockers,
                "grade": obligations, "published_regressions": published_cases, "members": surfaces,
                "member_regressions": member_regressions,
                "construction_plan": plan, "current_spec": _brief(candidate_spec),
                "allow_contract_update": allow_contract_update, "prior_member_failures": prior_failures,
                "missing_member_research": {n: (config.research_folder / f"{n}.md").read_text()[:12000]
                    for n in missing if (config.research_folder / f"{n}.md").is_file()},
                "joint_evidence": {"artifact": native["artifact"], "error": native.get("error"),
                    "source_checks": native.get("source_checks", []), "checks": native.get("checks", []),
                    "recent_calls": native.get("ledger", [])[-30:]}}
            focused = {n for f in diagnosis["findings"] for n in f.get("members", []) if n in surfaces}
            if focused and not missing:
                packet["members"] = {n: surfaces[n] for n in focused}
            packet["shared_consumers"] = {n: deepcopy(s) for n, s in consumers.dependencies.items()
                if n != snapshot.spec["name"]}
            plan, candidate_spec, before = await isolated._operation(planner, packet, snapshot, surfaces,
                diagnosis["findings"], blockers, published_cases, config, folder, allow_contract_update)
            report["reason"] = plan["reason"]
            if plan.get("contract_delta") and not allow_contract_update:
                report.update(outcome="contract_update_required", reason=plan.get("reason", "Shared contract update required"))
                return report
            if plan["action"] == "blocked":
                raise RepairRefused(plan["reason"])
            new_cases = plan.get("regressions", [])
            cases = [*published_cases, *(c for c in new_cases if c["id"] not in {p["id"] for p in published_cases})]
            editor = None
            for member in plan.get("members", []):
                env = member["name"]
                if editor is None:
                    editor = EnvGen.for_evolution(config)
                    editor._request_gate = generator._request_gate
                entries = json.loads(config.environment_config_path.read_text())
                path = Path(entries[env]["path"])
                source = path.read_bytes()
                sketch = json.loads((config.sketch_folder / f"{env}.json").read_text())
                prior = json.loads((config.judge_folder / f"{env}.json").read_text())
                accepted = await settle_commit(_baseline_findings, config, env, source, sketch)
                candidate = await editor.revise(env_name=env, source=source, sketch=sketch,
                    feedback=member["instruction"] + "\nFixed repair plan and public witnesses:\n" + json.dumps({
                        "spec": _brief(candidate_spec), "member": member, "regressions": new_cases,
                        "findings": diagnosis["findings"],
                        "required_behavior": [f["message"] for f in diagnosis["findings"]
                                              if f["status"] == "failed" and env in f.get("members", [])],
                        "member_regressions": member_regressions[env]}, ensure_ascii=False),
                    staging_folder=folder / "revisions", scope=set(member["scope"]), scope_exact=True,
                    guidelines=prior.get("guidelines") or sketch.get("guidelines") or [],
                    accepted_findings=accepted, schema_delta=member.get("schema_delta", []),
                    research_report=(config.research_folder / f"{env}.md").read_text()
                        if (config.research_folder / f"{env}.md").is_file() else "")
                member_folder = folder / "members" / env
                member_folder.mkdir(parents=True)
                candidate_path = member_folder / "candidate.py"
                candidate_path.write_bytes(candidate.source)
                write_ecosystem_json(member_folder / "artifacts.json", {
                    "baseline": str(path), "candidate": str(candidate_path)})
                write_ecosystem_json(member_folder / "admission.json", candidate.admission)
                write_ecosystem_json(member_folder / "sketch.json", candidate.sketch)
                diff = "".join(difflib.unified_diff(source.decode().splitlines(True), candidate.source.decode().splitlines(True),
                                                    fromfile="baseline.py", tofile="candidate.py"))
                (member_folder / "revision.diff").write_text(diff)
                if candidate.admission.get("incomplete"):
                    report.update(outcome="incomplete", reason=candidate.admission.get("reason"))
                    return report
                await settle_commit(_verify_member, env, config, member, candidate, surfaces[env],
                                    allow_contract_update=allow_contract_update, contract_delta=plan.get("contract_delta", []))
                entries[env]["path"] = str(candidate_path.resolve())
                entries[env]["code_sha256"] = sha256_bytes(candidate.source)
                config.environment_config_path.write_bytes(json_bytes(entries))
                write_ecosystem_json(config.sketch_folder / f"{env}.json", candidate.sketch)
                prior.update(registered=True, code_sha256=entries[env]["code_sha256"], repair_report=report["artifact"],
                             validation={"passed": True, "kind": "ecosystem_repair", "artifact": report["artifact"]})
                write_ecosystem_json(config.judge_folder / f"{env}.json", prior)
                if env not in report["changed_members"]:
                    report["changed_members"].append(env)
            save_ecosystems(config.ecosystem_config_path, {snapshot.spec["name"]: candidate_spec})
            validated = await settle_commit(_candidate_files, config)
            validated.update(diagnostic_sources)
        retained = await settle_commit(_verify_member_history, snapshot, config, validated,
                                      member_regressions, report["changed_members"])
        report["member_regressions"] = retained
        if not retained["passed"]:
            report.update(status="failed", outcome="candidate_rejected", reason=retained["reason"])
            return report
        expected_hashes = {n: e["code_sha256"] for n, e in json.loads(validated[config.environment_config_path.resolve()]).items()}
        regression = None
        if cases:
            # Deterministic witnesses run first so a failing regression never spends the joint audit.
            regression = await isolated._operation(isolated.audit_handoffs, candidate_spec, config,
                regression_cases=cases, report_path=folder / "candidate_regressions.json")
            if not regressions_passed(cases, regression) or regression["source_hashes"] != expected_hashes:
                status = "failed" if regression["status"] == "defect" else "incomplete"
                report.update(status=status, outcome="candidate_rejected" if status == "failed" else "incomplete",
                    reason="Required candidate recovery regressions did not pass")
                return report
        final = native if not report["changed_members"] and candidate_spec == snapshot.spec else None
        if final is None:
            final = await _native_audit(isolated, candidate_spec, config, folder / "candidate_audit")
        report["candidate_native"] = final["artifact"]
        report["stages"].append({"phase": "candidate_native", "status": final["status"], "artifact": final["artifact"]})
        if final["source_hashes"] != expected_hashes:
            raise RepairRefused("stale_snapshot: native audit evaluated a different candidate source set")
        if not native_handoff_passed(candidate_spec, final):
            concrete = final["status"] in {"defect", "invalid_sources"}
            report.update(status="failed" if concrete else "incomplete",
                outcome="candidate_rejected" if concrete else "evidence_incomplete",
                reason=final.get("error") or "Candidate ecosystem lacks complete original-scope native proof")
            return report
        staged = json.loads(config.environment_config_path.read_text())
        consumer_replacements = {n: {"source": Path(staged[n]["path"]).read_bytes(),
            "sketch": json.loads((config.sketch_folder / f"{n}.json").read_text()),
            "admission": json.loads((config.judge_folder / f"{n}.json").read_text())}
            for n in report["changed_members"]}
        consumer_result = await validate_consumers(generator, consumers, consumer_replacements, folder / "consumers")
        report["consumer_validation"] = consumer_result
        if not consumer_result.get("passed"):
            raise RepairRefused(consumer_result.get("reason") or "Affected verified consumers did not pass")
        if diagnosis["status"] != "passed" or blockers or report["changed_members"]:
            await _review(isolated, {"phase": "final", "spec": _brief(candidate_spec),
                "baseline_spec": _brief(snapshot.spec),
                "baseline_diagnosis": obligations, "candidate_native": final, "blockers": blockers, "regressions": cases,
                "plan": plan or {"missing_members": missing},
                "shared_consumers": packet.get("shared_consumers", {}),
                "consumer_validation": consumer_result,
                "baseline_regressions": _regression_summary(before) if before else None,
                "candidate_regressions": _regression_summary(regression) if regression else None,
                "member_regressions": retained,
                "diffs": {p.parent.name: p.read_text() for p in folder.glob("members/*/revision.diff")},
                "new_sources": {n: Path(staged[n]["path"]).read_text() for n in missing}}, folder / "final_review.json")
        if dry_run:
            # Publication re-runs this guard under both locks inside commit.
            await settle_commit(_check_current, generator, base, snapshot, validated,
                consumers, consumer_result, consumer_replacements)
        report.update(status="passed", outcome="dry_run" if dry_run else "ready", validated_source_hashes=expected_hashes)
        if not dry_run:
            await settle_commit(_publish, generator, base, snapshot, config, candidate_spec,
                                report["changed_members"], report, cases, validated, consumers, consumer_result, final,
                                existing_cases=published_cases)
        return report
    except (RepairRefused, ModelOutputError, ModelOutputValidationError) as exc:
        report.update(status="incomplete", outcome="stale_snapshot" if str(exc).startswith("stale_snapshot") else "refused", reason=str(exc))
        return report
    except asyncio.CancelledError:
        if not report["published"]:
            report.update(status="incomplete", outcome="cancelled", reason="Repair cancelled; candidates were not published")
        raise
    except Exception as exc:
        report.update(status="incomplete", outcome="error", reason=f"{type(exc).__name__}: {exc}")
        return report
    finally:
        report["finished_at"] = _now()
        write_ecosystem_json(Path(report["artifact"]), report)
