"""Bounded repair in a private library, followed by one guarded group publication."""

import asyncio
from copy import copy, deepcopy
from dataclasses import replace
import difflib
import json
from pathlib import Path
import re
from uuid import uuid4

from src.gen.artifacts import operation_folder, report_root
from src.gen.eco_gen.grade import (_brief, _capture, _handoff_reports, _known_blockers, _locks, _now,
                                    grade, matching_grades, regression_requirements)
from src.gen.eco_gen.registry import (handoff_fingerprint, load_ecosystems, native_handoff_passed, render_ecosystem,
    save_ecosystems, validate_ecosystem, write_ecosystem_json)
from src.gen.eco_gen.repair_evidence import case_spec, regressions_passed, required_cases, validate_case_routes
from src.gen.env_gen import EnvGen
from src.gen.env_gen.evolve import revision_metadata
from src.gen.env_gen.evidence import environment_context, peer_tool_excerpts
from src.gen.env_gen.grade import _research
from src.gen.env_gen.checks import public_contract, run_checks, declared_effects
from src.gen.env_gen.library import commit, json_bytes, settle_commit, sha256_bytes
from src.gen.env_gen.validation import (_definitions, validate_scope_bindings, witness_spec,
    replay_retained_regressions)
from src.gen.env_gen.consumers import capture_consumers, validate_consumers, merge_consumer_receipts
from src.utils.decorator import ModelOutputError, ModelOutputValidationError, retry
from src.utils.parser import truncate
from src.utils.tool_result import is_tool_error
from src.utils.provenance import run_id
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


def _prior_review(folder, snapshot_key, cases):
    """保留同一发布基线上被实跑或终审退回的工作稿，下轮仍须完整验收。"""
    for path in sorted(folder.glob("*/repair.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            operation = path.parent
            prior = json.loads(path.read_bytes())
            key = prior.get("snapshot_hash")
            if not key and prior.get("baseline_grade"):
                key = json.loads(Path(prior["baseline_grade"]).read_bytes()).get("snapshot_hash")
            if key != snapshot_key or prior.get("published"):
                continue
            if prior.get("outcome") == "candidate_rejected":
                replay = json.loads((operation / "candidate_regressions.json").read_bytes())
                failed = _planning_joint_evidence(replay).get("failed_cases")
                if not failed:
                    continue
                review = {"kind": "candidate_execution", "reason": "Private candidate failed native regressions.",
                          "failed_cases": failed}
            elif prior.get("outcome") == "refused":
                review = json.loads((operation / "final_review.json").read_bytes())
                if review.get("approved") is not False:
                    continue
            else:
                continue
            plan = json.loads((operation / "plan.json").read_bytes())
            submitted = operation / "submitted_cases.json"
            witnesses = json.loads(submitted.read_bytes()) if submitted.is_file() else []
            if all(case in cases for case in [*witnesses, *plan.get("regressions", [])]):
                return operation, {"review": review, "members": plan["members"]}
        except (OSError, ValueError, KeyError):
            continue
    return None, {}


def _prior_failures(generator, base, snapshot):
    failures = {}
    linked = {name: set() for name, entry in snapshot.entries.items() if entry is None}
    if not linked:
        return failures
    history = report_root(generator.config) / "ecosystem" / snapshot.spec["name"]
    # A Research conflict can precede naming the environment. The build still
    # records the requested member and its canonical, operation-ID-based report.
    for build_path in history.glob("*/build.json"):
        try:
            build = json.loads(build_path.read_bytes())
            spec = json.loads(build_path.with_name("spec.json").read_bytes())
        except (OSError, ValueError):
            continue
        if (not isinstance(build, dict) or build.get("ecosystem") != snapshot.spec["name"]
                or not isinstance(spec, dict) or _brief(spec) != _brief(snapshot.spec)):
            continue
        for row in build.get("environments", []):
            if row.get("name") in linked and not row.get("admitted"):
                linked[row["name"]].update(Path(a["artifact"]) for a in row.get("attempts", []) if a.get("artifact"))
    for name in linked:
        paths = list(Path(base.rejected_folder).glob(f"{name}.*.judge.json"))
        paths += list(history.glob(f"*/candidate/rejected/{name}.*.judge.json"))
        paths += [path for path in linked[name] if path.is_file()]
        for path in sorted(paths, key=lambda p: p.stat().st_mtime_ns, reverse=True):
            try:
                item = json.loads(snapshot.read(path))
            except (OSError, ValueError):
                continue
            if (isinstance(item, dict) and item.get("outcome") == "contract_conflict"
                    and (path not in linked[name] or item.get("requested_name") == name)):
                failures[name] = {"artifact": str(path), "reason": item.get("reason", ""),
                                  "outcome": item["outcome"]}
                break
    return failures


def _surfaces(config, names, findings=(), contract_findings=()):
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
            cited = [f for f in contract_findings if name in f.get("members", ())
                     and f.get("rubric") in {"contract", "handoffs"} and f.get("status") == "failed"]
            tools = {binding.rsplit(".", 1)[-1] for f in cited for binding in f.get("scope", ())}
            if clauses := {t["name"]: t["behavior"] for t in sketch.get("tools", ())
                           if t.get("name") in tools and isinstance(t.get("behavior"), str)}:
                citations = json.dumps(cited, ensure_ascii=False)
                # 评分常写业务字段 focus，而草稿定位用 Session.focus。把原句交给修复者逐字修改。
                mentioned = set(re.findall(r"\b\w+\b", " ".join(f["message"] for f in cited)))
                field_text = {key: field["description"] for key, field in _draft_fields(sketch).items()
                              if (key in citations or field["name"] in mentioned) and isinstance(field.get("description"), str)}
                result[name]["draft_review"] = {"behaviors": clauses, "field_descriptions": field_text,
                    "callable_parameters": {t["name"] + "." + p["name"]: p["description"]
                        for t in sketch["tools"] if t["name"] in tools for p in t.get("parameters", [])
                        if isinstance(p, dict) and p.get("name") in mentioned and isinstance(p.get("description"), str)},
                    "guidelines": json.loads((config.judge_folder / f"{name}.json").read_bytes()).get("guidelines", []),
                    "read_examples": {t["name"]: {o["label"]: list(o["return"]) for o in t.get("outputs", [])
                                      if isinstance(o.get("return"), dict) and o.get("label")}
                                      for t in sketch["tools"] if t["name"] in tools and t.get("writes") is False},
                    "findings": list(dict.fromkeys(f["message"] for f in cited))}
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
    if delta:
        validate_case_routes(candidate.get("acceptance_cases", []), candidate.get("handoffs", []))
    old_edges = spec.get("handoffs", [])
    new_edges = candidate.get("handoffs", [])
    for edge in old_edges:
        matches = [e for e in new_edges if all(e[k] == edge[k] for k in
                   ("producer", "recipient", "produce_tool", "receive_tool", "payload_path"))]
        if len(matches) != 1 or not set(edge["payload"]) <= set(matches[0]["payload"]):
            raise RepairRefused("Contract repair cannot remove/redirect an existing edge or wire field")
    return candidate


def _draft_fields(sketch):
    fields = {}
    for entity in sketch.get("entities", ()):
        if not isinstance(entity, dict) or not entity.get("name"):
            continue
        for field in entity.get("fields", ()):
            if isinstance(field, dict) and field.get("name"):
                fields[f"{entity['name']}.{field['name']}"] = field
    return fields


def _align_read_example(env, tool, edit, cases):
    """删除草稿读回示例的多余外层字段；保留原示例数据，完整返回必须有用例逐项验收。"""
    matches = [o for o in tool.get("outputs", ()) if o.get("label") == edit["output_label"]]
    body = matches[0].get("return") if len(matches) == 1 else None
    key = edit["remove_key"]
    if (tool.get("writes") is not False or not isinstance(body, dict) or key not in body
            or is_tool_error(json.dumps(body))):
        raise RepairRefused("An output correction must name an existing field in a single read-only example")
    expected_keys = set(body) - {key}
    name = env.lower() + "_" + tool["name"]
    if not any(a["target"] == "result" and a["path"] == [] and case["calls"][a["call"]]["tool"] == name
               and isinstance(a["equals"], dict) and set(a["equals"]) == expected_keys
               for case in cases for a in case["assertions"]):
        raise RepairRefused("A read example correction needs a whole-result assertion for the same public tool")
    del body[key]


def _align_draft(sketch, guidelines, edits, spec, *, allow_contract_update, cases=()):
    """按原接口逐字修正草稿与成员判据中的冲突条款。"""
    if not allow_contract_update or not isinstance(edits, list):
        raise RepairRefused("Draft edits require contract-update permission and a list of literal replacements")
    amended = deepcopy(sketch)
    criteria = list(guidelines)
    tools = {t["name"]: t for t in amended["tools"]}
    fields = _draft_fields(amended)
    rules = [spec.get("facts", ""), *(e.get("rules", "") for e in spec.get("handoffs", ()))]
    required = {"tool", "before", "after", "shared_rule"}
    for edit in edits:
        if (not isinstance(edit, dict) or not isinstance(edit.get("shared_rule"), str) or not edit["shared_rule"].strip()
                or not any(edit["shared_rule"] in rule for rule in rules)):
            raise RepairRefused("Draft alignment must cite an existing shared fact or handoff rule verbatim")
        if set(edit) == {"tool", "output_label", "remove_key", "shared_rule"}:
            if not all(isinstance(v, str) and v.strip() for v in edit.values()) or edit["tool"] not in tools:
                raise RepairRefused("A read example correction needs an existing tool, label and key")
            _align_read_example(sketch["name"], tools[edit["tool"]], edit, cases)
            continue
        if (set(edit) - required not in (set(), {"field"}, {"guideline"})
                or not all(isinstance(edit.get(k), str) and edit[k].strip() for k in required)):
            raise RepairRefused("Draft edits need tool, before, after and an exact shared_rule quotation")
        if "guideline" in edit:
            number = edit["guideline"]
            if type(number) is not int or not 1 <= number <= len(criteria):
                raise RepairRefused("Draft guideline must name an existing one-based criterion")
            target, key = criteria, number - 1
            clause = target[key]
        else:
            target, key = tools.get(edit["tool"]), "behavior"
            if "field" in edit:
                target = fields.get(edit["field"]) if isinstance(edit["field"], str) else None
                key = "description"
            clause = target.get(key) if target else None
        before, after = edit["before"], edit["after"]
        if edit["tool"] not in tools or not isinstance(clause, str) or clause.count(before) != 1 or before == after:
            raise RepairRefused(f"Draft edit must replace one exact clause of {edit.get('field', edit['tool'])}.{key}")
        target[key] = clause.replace(before, after, 1)
    if "guidelines" in amended:
        amended["guidelines"] = criteria
    return amended, criteria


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


def _shared_reference_addition(edit, recipient, surfaces, spec):
    """接收方可以补录发送方已有、且接口文档明确列出的静态目录行。"""
    path, row = edit["path"], edit["after"]
    if (edit["before_present"] or not edit["after_present"] or len(path) != 2
            or not isinstance(row, dict) or not all(isinstance(k, str) and isinstance(v, str)
                and (k.endswith("_id") or k in {"name", "display_name"}) for k, v in row.items())):
        return False
    collection, key = path
    label = row.get("display_name") or row.get("name")
    facts = spec.get("facts", "")
    if not isinstance(collection, str) or not isinstance(key, str) or not label or key not in facts or label not in facts:
        return False
    local = surfaces[recipient]["opening"].get(collection)
    if not isinstance(local, dict) or not any(isinstance(v, dict) and v.keys() == row.keys() for v in local.values()):
        return False
    for edge in spec.get("handoffs", ()):
        if edge["recipient"] != recipient or not any(field.endswith("_id") and row.get(field) == key for field in edge["payload"]):
            continue
        catalogue = surfaces.get(edge["producer"], {}).get("opening", {}).get(collection)
        if isinstance(catalogue, dict) and same_json(catalogue.get(key), row):
            return True
    return False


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
    candidate_spec = _contract_candidate(snapshot.spec, plan.get("contract_delta", []))
    seen = set()
    for member in members:
        if not isinstance(member, dict):
            raise RepairRefused("Member repairs must be objects")
        name = member.get("name")
        if name not in surfaces or name in seen:
            raise RepairRefused("Only distinct members with authoritative source baselines may be revised")
        seen.add(name)
        if (not isinstance(member.get("instruction"), str) or not member["instruction"].strip()
                or not isinstance(member.get("scope"), list)
                or any(not isinstance(n, str) or not n or any(not s.isidentifier() for s in n.split("."))
                       for n in member["scope"])):
            raise RepairRefused("Member repair requires exact AST bindings and an actionable instruction")
        if not member["scope"] and any(member.get(key) for key in ("schema_delta", "opening_delta", "authoring_delta")):
            raise RepairRefused("A declaration does not change runtime code. Include the existing binding that implements "
                                "the change in scope (for an opening row, the constructor or default factory that seeds it).")
        if not member["scope"] and not member.get("draft_edits"):
            raise RepairRefused("Provide an existing code binding to revise or an explicit Draft edit")
        if member["scope"] and not set(member["scope"]) & set(surfaces[name]["bindings"]):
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
            path = edit["path"]
            new_schema = (len(path) == 2 and path[0] in {"tools", "state"}
                          and not edit["before_present"] and allow_contract_update and bool(plan.get("contract_delta")))
            if not new_schema and (len(path) < 3 or path[0] not in {"tools", "state"}):
                raise RepairRefused("Schema delta must name a precise tool/state field")
            if (not edit["before_present"] and edit["after_present"] and len(path) >= 6 and path[0] == "state"
                    and path[-4] == "$defs" and path[-2] == "properties" and path[-3] in member["scope"]
                    and not any(s.startswith(path[-3] + ".") and s not in surfaces[name]["bindings"] for s in member["scope"])):
                raise RepairRefused(f"Adding {path[-3]}.{path[-1]} requires its new Python field in scope; "
                                    f"{path[-3]} alone covers only the class header")
        _authoring_candidate(surfaces[name]["authoring_policy"], member.get("authoring_delta", []),
                             allow_contract_update=allow_contract_update, contract_delta=plan.get("contract_delta", []))
        apply_delta(surfaces[name]["opening"], member.get("opening_delta", []))
        for edit in member.get("opening_delta", []):
            neutral_addition = (allow_contract_update and bool(plan.get("contract_delta")) and not edit["before_present"]
                                and edit["after_present"] and edit["after"] in (None, [], {}))
            reference_alignment = (edit["before_present"] and edit["after_present"]
                    and isinstance(edit["before"], str) and isinstance(edit["after"], str)
                    and str(edit["path"][-1]).endswith(("_id", "_ref", "reference_id")))
            shared_reference = allow_contract_update and _shared_reference_addition(edit, name, surfaces, candidate_spec)
            if not (neutral_addition or reference_alignment or shared_reference):
                raise RepairRefused("Opening deltas may only align a reference ID, copy a documented producer reference row, "
                                    "or add explicitly approved empty contract state")
    ids = set()
    known = {case["id"]: case for case in published_cases}
    replayed = {f["id"]: [known[key] for key in f["replayed_cases"]] for f in findings
                if f.get("code") == "recovery_regression" and f.get("replayed_cases")
                and set(f["replayed_cases"]) <= known.keys()}
    for case in cases:
        case_spec(case, members=snapshot.entries)
        if case["id"] in ids or (case["id"] in known and known[case["id"]] != case):
            raise RepairRefused("Regression IDs must be unique; published witnesses are immutable")
        ids.add(case["id"])
        if not isinstance(case.get("finding_ids", []), list) or not set(case.get("finding_ids", [])) <= {f["id"] for f in findings}:
            raise RepairRefused("Regression must reference actual findings")
        if not any(check.get("preserve") for check in case["assertions"]):
            raise RepairRefused("A repair witness needs normal behavior preservation assertions")
    if members and not cases and not replayed:
        raise RepairRefused("Source changes require executable fail-before/pass-after cases")
    required = {f["id"] for f in findings if f["status"] == "failed"}
    if not required <= replayed.keys() | {identifier for case in cases for identifier in case.get("finding_ids", [])}:
        raise RepairRefused("Repair witnesses must address every failed rubric and native finding")
    if required and not members and not plan.get("contract_delta"):
        raise RepairRefused("Failed findings require a witnessed source or approved contract correction")
    for finding in findings:
        if finding["status"] != "failed":
            continue
        related = [case for case in cases if finding["id"] in case.get("finding_ids", [])]
        related.extend(replayed.get(finding["id"], []))
        if finding["id"] not in replayed and not any(
                any(not check.get("preserve") for check in case["assertions"]) for case in related):
            raise RepairRefused(f"Finding {finding['id']} needs a correction witness, not only preservation controls")
        if not plan.get("contract_delta") and not seen.intersection(finding.get("members", [])):
            raise RepairRefused(f"Finding {finding['id']} has no affected member correction")
        if not any(any(call["tool"].startswith(name.lower() + "_")
                       for call in case["calls"] for name in finding.get("members", [])) for case in related):
            raise RepairRefused(f"Finding {finding['id']} has no affected public workflow witness")
    executed_cases = [*cases, *(case for group in replayed.values() for case in group)]
    used_tools = {call["tool"] for case in executed_cases for call in case["calls"]}
    for member in members:
        name = member["name"]
        if not any(tool.startswith(name.lower() + "_") for tool in used_tools):
            raise RepairRefused(f"No public regression exercises {name}")
        if "read_peer_tools" in member:
            tools = member["read_peer_tools"]
            public = {tool for peer, surface in surfaces.items() if peer != name for tool in surface["public_contract"]["tools"]}
            allowed = public & used_tools
            if (not isinstance(tools, list) or len(tools) > 2
                    or any(not isinstance(tool, str) or tool not in allowed for tool in tools)
                    or len(set(tools)) != len(tools)):
                raise RepairRefused("read_peer_tools accepts up to two witnessed public tools from other members")
    addressed = {path for case in cases for path in case.get("blocker_artifacts", [])}
    if not {b["artifact"] for b in blockers} <= addressed:
        raise RepairRefused("Every historical business blocker needs a fixed recovery regression")
    return candidate_spec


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


def _regression_summary(report, baseline=None):
    previous = {case["id"]: case for case in baseline["cases"]} if baseline else {}
    cases = []
    for row in report.get("regressions", []):
        summary = {k: row.get(k) for k in ("id", "passed", "assertions", "observed", "native_errors",
                                          "state_errors", "blocked_attempts", "unresolved_calls")}
        summary["executed_calls"] = [{k: event[k] for k in ("sequence", "environment", "tool_name", "arguments", "outcome")}
                                     for event in row.get("ledger", []) if not event.get("duplicate_probe")]
        # 两份实跑记录逐项完全相同时，审阅者可以按用例 ID 直接读基线那份。
        cases.append({"id": row["id"], "passed": row["passed"], "same_as_baseline": True}
                     if row["id"] in previous and same_json(summary, previous[row["id"]]) else summary)
    return {"artifact": report["artifact"], "source_hashes": report["source_hashes"], "status": report["status"],
            "cases": cases}


def _shared_prefixes(rows, anchors, key):
    """给审阅者引用原设计用例的相同步骤，所有断言和发生分歧后的步骤仍逐项提供。"""
    result = []
    anchor_ids = {case["id"] for case in anchors}
    for row in rows:
        if row["id"] in anchor_ids or key not in row:
            result.append(row)
            continue
        best, length = None, 0
        steps = row[key]
        for anchor in anchors:
            prefix = anchor[key]
            n = next((i for i, (a, b) in enumerate(zip(steps, prefix)) if not same_json(a, b)),
                     min(len(steps), len(prefix)))
            if n > length:
                best, length = anchor["id"], n
        result.append({**row, "prefix_from": {"case": best, "length": length}, key: steps[length:]}
                      if length >= 3 else row)
    return result


def _planning_joint_evidence(report):
    evidence = {key: report.get(key) for key in ("artifact", "error", "source_checks")}
    if "regressions" not in report:
        return {**evidence, "checks": report.get("checks", []), "recent_calls": report.get("ledger", [])[-30:]}
    # 回归套件的顶层 ledger 只属于最后一个用例。用各失败用例的实录区分实际拒收和未送达。
    failures = []
    for row in report["regressions"]:
        if row["passed"]:
            continue
        calls = [e for e in row.get("ledger", ()) if not e.get("duplicate_probe")]
        responses = [e for e in calls if e.get("outcome") == "rejected" or e.get("expected_refusal")]
        failures.append({"id": row["id"],
            "failed_assertions": [{"index": i, "observed": truncate(json.dumps(value, ensure_ascii=False), 700)}
                                  for i, (ok, value) in enumerate(zip(row["assertions"], row["observed"])) if not ok],
            "native_errors": row.get("native_errors", []), "state_errors": row.get("state_errors", {}),
            "executed_tools": list(dict.fromkeys(e["tool_name"] for e in calls)),
            "blocked_before_execution": list(dict.fromkeys(e["tool_name"] for e in row.get("blocked_attempts", ()))),
            "responses": [{"sequence": e["sequence"], "tool": e["tool_name"], "outcome": e["outcome"],
                           "result": truncate(e["result"], 700)} for e in responses[:6]]})
    return {**evidence, "failed_cases": failures}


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
    replayed = {f["id"] for f in findings if f.get("code") == "recovery_regression" and f.get("replayed_cases")}
    if not reproduced and not replayed:
        raise RepairRefused("Source changes require a reproduced correction, not only preservation controls")
    for finding in findings:
        if finding["status"] != "failed" or finding["id"] in replayed:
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


async def _native_audit(generator, spec, config, folder, *, replay_paths=()):
    for path in replay_paths:
        try:
            prior = json.loads(path.read_text())
            # 普通生成直接登记联测报告，修复发布登记的是持有联测报告路径的 repair.json。
            if isinstance(prior, dict) and prior.get("published") and prior.get("candidate_native"):
                prior = json.loads(Path(prior["candidate_native"]).read_bytes())
        except (OSError, ValueError):
            continue
        if (not isinstance(prior, dict) or prior.get("contract_hash") != handoff_fingerprint(spec)
                or "regressions" in prior or not isinstance(prior.get("ledger"), list) or not prior["ledger"]):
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
        for member in plan.get("members", []):
            if edits := member.get("draft_edits"):
                name = member["name"]
                sketch = json.loads((config.sketch_folder / f"{name}.json").read_bytes())
                prior = json.loads((config.judge_folder / f"{name}.json").read_bytes())
                _align_draft(sketch, prior.get("guidelines") or sketch.get("guidelines", []), edits,
                             snapshot.spec, allow_contract_update=allow_contract_update,
                             cases=[*published_cases, *plan.get("regressions", [])])
                exercised = {c["tool"] for case in [*published_cases, *plan.get("regressions", [])] for c in case["calls"]}
                if any(name.lower() + "_" + e["tool"] not in exercised for e in edits):
                    raise RepairRefused("Each edited Draft operation must run in the candidate's public regressions")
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
        raise RepairRefused(f"{name} candidate was not mechanically admitted: {candidate.admission.get('reason') or 'no reason recorded'}")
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
                              "run_id": run_id(generator.config.run_id),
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
                reason=report.get("plan_reason") or report.get("reason", "Resolve ecosystem rubric and native blockers"),
                before_sha256=entry.get("code_sha256") if entry else None,
                after_sha256=digest, edit_id=report["operation_id"], report=report["artifact"],
                validation={"passed": True, "path": report["artifact"]}, trigger_ecosystem=spec["name"],
                run_id=generator.config.run_id,
                artifact_path=str(Path(report["artifact"]).parent))
            files[history_path] = json_bytes(history)
            files[Path(base.judge_folder) / f"{name}.json"] = json_bytes(admission)
    hashes = {n: e["code_sha256"] for n, e in staged.items() if n in spec["environments"]}
    interface_doc = None
    if action == "extension" and spec.get("workflow") and native is None:
        # 新版扩展与接口文档同时发布，变更后的成员组合需重新取得 Eco Grade。
        interface_doc = (Path(generator.config.interface_folder) / f"{spec['name']}.md").resolve()
        files[interface_doc] = (spec["workflow"].rstrip() + "\n").encode()
    elif not native_handoff_passed(spec, native) or native["source_hashes"] != hashes:
        raise RepairRefused("Full current native proof is required for publication")
    if cases:
        files[Path(report["artifact"]).parent / "regression_suite.json"] = json_bytes({
            "published": True, "ecosystem": spec["name"], "source_hashes": hashes, "cases": cases})
    published = {**report, "outcome": "published", "published": True,
                 "receipt_published": interface_doc is None, "finished_at": _now()}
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
        definition = _brief(spec)
        if interface_doc is None:
            definition["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(spec),
                "source_hashes": hashes, "artifact": str(Path(report["artifact"]).resolve())}
        latest[spec["name"]] = definition
        files[destination] = json_bytes(latest)
        files[Path(report["artifact"])] = json_bytes(published)
        return ""
    for path in files:
        target = Path(path).resolve()
        if target not in (destination, interface_doc) and not target.is_relative_to(Path(base.tool_folder).resolve().parent):
            raise RepairRefused(f"Repair publication target is outside the recoverable library: {target}")
    refusal = commit(base.tool_folder, base.environment_config_path, files,
        lambda registry: {**registry, **replacements}, guard=guard, edit_id=report["operation_id"],
        ecosystem_config_path=destination, interface_doc=interface_doc)
    if refusal:
        raise RepairRefused(refusal)
    report.update(published)


async def repair(generator, name, *, dry_run=False, allow_contract_update=False, cases=()):
    if type(dry_run) is not bool or type(allow_contract_update) is not bool:
        raise TypeError("Repair flags must be booleans")
    spec = load_ecosystems(generator.config.ecosystem_config_path).get(name)
    if spec is None:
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
        if spec.get("workflow"):
            report.update(outcome="workflow_review_required", reason=(
                "Run --grade to review this workflow. Address any reported interaction in the affected "
                "member, then regrade. Automatic ecosystem repair currently uses structured handoff cases."))
            return report
        base = generator._env_config()
        baseline = folder / "baseline"
        baseline.mkdir()
        snapshot, frozen = await settle_commit(_capture, generator, base, name, baseline)
        grade_key = snapshot.grade_key()
        report["snapshot_hash"] = grade_key
        write_ecosystem_json(folder / "spec.json", snapshot.spec)
        isolated, config = await settle_commit(_isolated, generator, base, snapshot, frozen, folder)
        validated = await settle_commit(_candidate_files, config)
        member_regressions = await settle_commit(_member_history_regressions, base, snapshot)
        original_hashes = {n: e["code_sha256"] for n, e in snapshot.entries.items() if e}
        report["source_hashes"] = original_hashes
        history = regression_requirements(generator, name)
        if not isinstance(cases, (list, tuple)):
            raise RepairRefused("Repair cases must be a list of public-call regressions")
        published_cases = required_cases(snapshot.spec, history)
        submitted = [case for case in cases if case not in published_cases]
        for case in submitted:
            case_spec(case, members=snapshot.spec["environments"])
            if not any(item.get("preserve") for item in case["assertions"]):
                raise RepairRefused("A submitted reproducer needs a normal preservation assertion")
        validate_case_routes(submitted, snapshot.spec.get("handoffs", []))
        # 外部复现与原有用例一起冻结。只有修复后全部通过并正式发布，才进入长期回归。
        if submitted:
            published_cases = required_cases(snapshot.spec, [*history, *submitted])
            write_ecosystem_json(folder / "submitted_cases.json", submitted)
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
        baseline_entries = json.loads(validated[config.environment_config_path.resolve()])
        baseline_hashes = {n: e["code_sha256"] for n, e in baseline_entries.items()}
        diagnostic_sources = {Path(entry["path"]).resolve(): validated[Path(entry["path"]).resolve()]
                              for entry in baseline_entries.values()}
        baseline_regressions = None
        if published_cases:
            # 固定业务用例已能复现失败时，直接用这份账本规划修复，省下一轮联测 agent。
            baseline_regressions = await isolated._operation(isolated.audit_handoffs, candidate_spec, config,
                regression_cases=published_cases, report_path=folder / "published_regressions.json")
            if baseline_regressions.get("source_hashes") != baseline_hashes or not (
                    baseline_regressions["status"] == "defect" or regressions_passed(published_cases, baseline_regressions)):
                report.update(outcome="evidence_incomplete", reason="Published recovery regression assessment is incomplete")
                return report
            if submitted:
                _check_baseline(submitted, baseline_regressions)
        failed_regression = baseline_regressions is not None and baseline_regressions["status"] == "defect"
        if failed_regression:
            native = baseline_regressions
        else:
            paths = _handoff_reports(generator, base, name) if not missing and candidate_spec == snapshot.spec else ()
            native = await _native_audit(isolated, candidate_spec, config, baseline,
                replay_paths=sorted(paths, key=lambda path: path.stat().st_mtime_ns, reverse=True))
        report["baseline_native"] = native["artifact"]
        saved = (await settle_commit(_saved_diagnosis, generator.config, snapshot.spec, grade_key)
                 if not missing and candidate_spec == snapshot.spec else None)
        if saved:
            report["baseline_grade"] = saved["artifact"]
        if saved and not failed_regression:
            diagnosis = saved
        elif native["status"] in {"defect", "invalid_sources"}:
            # Concrete current native failures already authorize witnessed repair. Static
            # member/ecosystem rubrics add no prerequisite to fixing this exact blocker.
            diagnosis = {"status": "failed", "rubrics": [], "findings": [], "usage": None,
                         "artifact": native["artifact"], "intake": "native"}
            if saved and saved["status"] != "passed":
                # 先修固定用例中能重放的缺陷，原独立评分继续保留，换版后必须重评。
                report["deferred_grade"] = saved["artifact"]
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
            code = "native_blocker" if concrete else "native_evidence"
            detail = native.get("error")
            proof = {}
            if failed_regression:
                code = "recovery_regression"
                rows = [row for row in native.get("regressions", []) if not row["passed"]]
                failed = [row["id"] for row in rows]
                detail = detail or "Required business cases failed" + (": " + ", ".join(failed) if failed else "")
                # 真实失败且同一用例中有通过的对照断言，原用例本身就能验收这次修正。
                if rows and all(any(row["assertions"]) and not row.get("unresolved_calls") for row in rows):
                    proof["replayed_cases"] = failed
            add_finding(code=code,
                owner="member" if concrete else "evidence", status="failed" if concrete else "incomplete",
                message=detail or json.dumps(native.get("checks", [])),
                members=list(snapshot.entries), evidence=native["artifact"],
                source_checks=native.get("source_checks", []), native_checks=[] if failed_regression else native.get("checks", []),
                **proof)
        blockers = await settle_commit(_known_blockers, generator, base, snapshot,
            {"source_hashes": original_hashes, "contract_hash": handoff_fingerprint(snapshot.spec)}, exclude=(folder,))
        report["known_blockers"] = blockers
        if baseline_regressions:
            # 已在本轮重放的收据用例会在候选上再次强制运行。其他历史阻断仍须另给复现。
            witnessed = {row["id"] for row in baseline_regressions["regressions"] if row["passed"]}
            witnessed.update(case for finding in diagnosis["findings"] for case in finding.get("replayed_cases", []))
            covered = {path for case in published_cases if case["id"] in witnessed for path in case.get("blocker_artifacts", [])}
            blockers = [blocker for blocker in blockers if blocker["artifact"] not in covered]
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
            surfaces = await settle_commit(_surfaces, config, snapshot.entries, diagnosis["findings"],
                (saved or {}).get("findings", ()) if allow_contract_update else ())
            prior_folder, reviewed = await settle_commit(_prior_review, folder.parent, grade_key, published_cases)
            packet = {"spec": _brief(snapshot.spec), "findings": diagnosis["findings"], "blockers": blockers,
                "grade": obligations, "published_regressions": published_cases, "members": surfaces,
                "member_regressions": member_regressions,
                "construction_plan": plan, "current_spec": _brief(candidate_spec),
                "allow_contract_update": allow_contract_update, "prior_member_failures": prior_failures,
                "missing_member_research": {n: (config.research_folder / f"{n}.md").read_text()[:12000]
                    for n in missing if (config.research_folder / f"{n}.md").is_file()},
                "joint_evidence": _planning_joint_evidence(native)}
            if reviewed:
                report["continued_from"] = str(prior_folder / "repair.json")
                packet["previous_private_attempt"] = reviewed
            focused = {n for f in diagnosis["findings"] for n in f.get("members", []) if n in surfaces}
            if focused and not missing:
                packet["members"] = {n: surfaces[n] for n in focused}
            packet["shared_consumers"] = {n: deepcopy(s) for n, s in consumers.dependencies.items()
                if n != snapshot.spec["name"]}
            plan, candidate_spec, before = await isolated._operation(planner, packet, snapshot, surfaces,
                diagnosis["findings"], blockers, published_cases, config, folder, allow_contract_update)
            if before is None and failed_regression:
                before = baseline_regressions
            report["reason"] = plan["reason"]
            if plan.get("contract_delta") and not allow_contract_update:
                report.update(outcome="contract_update_required", reason=plan.get("reason", "Shared contract update required"))
                return report
            if plan["action"] == "blocked":
                raise RepairRefused(plan["reason"])
            new_cases = plan.get("regressions", [])
            cases = [*published_cases, *(c for c in new_cases if c["id"] not in {p["id"] for p in published_cases})]
            replayed_ids = {key for finding in diagnosis["findings"] for key in finding.get("replayed_cases", [])}
            repair_cases = [c for c in cases if c["id"] in replayed_ids or c in new_cases or c in submitted]
            interface = render_ecosystem(candidate_spec)
            editor = None
            for member in plan.get("members", []):
                env = member["name"]
                entries = json.loads(config.environment_config_path.read_text())
                path = Path(entries[env]["path"])
                source = path.read_bytes()
                sketch_path = config.sketch_folder / f"{env}.json"
                sketch = json.loads(sketch_path.read_bytes())
                judge_path = config.judge_folder / f"{env}.json"
                prior = json.loads(judge_path.read_bytes())
                guidelines = prior.get("guidelines") or sketch.get("guidelines") or []
                if edits := member.get("draft_edits"):
                    sketch, amended = _align_draft(sketch, guidelines, edits, snapshot.spec,
                                                   allow_contract_update=allow_contract_update, cases=cases)
                    if amended != guidelines:
                        prior["guidelines"] = guidelines = amended
                        write_ecosystem_json(judge_path, prior)
                    if not member["scope"]:
                        # 已经执行正确的成员只更新草稿；整组仍走原用例、联测与独立审阅。
                        write_ecosystem_json(sketch_path, sketch)
                        if env not in report["changed_members"]:
                            report["changed_members"].append(env)
                        continue
                if editor is None:
                    editor = EnvGen.for_evolution(config)
                    editor._request_gate = generator._request_gate
                accepted = await settle_commit(_baseline_findings, config, env, source, sketch)
                starting = None
                prior_member = next((item for item in reviewed.get("members", ()) if item["name"] == env), None)
                if prior_member and set(prior_member["scope"]) <= set(member["scope"]):
                    draft = prior_folder / "members" / env / "candidate.py"
                    if draft.is_file():
                        starting = draft.read_bytes()
                candidate = await editor.revise(env_name=env, source=source, sketch=sketch,
                    feedback=member["instruction"] + "\nShared interface.md:\n" + interface
                    + "\nFixed repair plan and public witnesses:\n" + json.dumps({
                        "member": member, "regressions": repair_cases,
                        **({"frozen_peer_tools": peer_tool_excerpts({
                            n: diagnostic_sources[Path(e["path"]).resolve()] for n, e in baseline_entries.items()
                        }, member["read_peer_tools"])} if member.get("read_peer_tools") else {}),
                        **({"previous_private_review": reviewed["review"]} if reviewed else {}),
                        "research_guidance": candidate_spec.get("research_guidance", {}).get(env, ""),
                        "findings": diagnosis["findings"],
                        "required_behavior": [f["message"] for f in diagnosis["findings"]
                                              if f["status"] == "failed" and env in f.get("members", [])],
                        "member_regressions": member_regressions[env]}, ensure_ascii=False, separators=(",", ":")),
                    staging_folder=folder / "revisions", starting_source=starting, scope=set(member["scope"]), scope_exact=True,
                    guidelines=guidelines,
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
                write_ecosystem_json(judge_path, prior)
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
            # 用候选源码实跑上次发布的整条轨迹。真实违规直接拦截，轨迹漂移才重新探索。
            receipt = snapshot.spec.get("handoff_validation") or {}
            previous = receipt.get("artifact") if receipt.get("passed") else None
            final = await _native_audit(isolated, candidate_spec, config, folder / "candidate_audit",
                replay_paths=[Path(previous)] if previous else ())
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
            original, proposed = _brief(snapshot.spec), _brief(candidate_spec)
            prior_cases = _regression_summary(before) if before else None
            candidate_cases = _regression_summary(regression, baseline=prior_cases) if regression else None
            design = proposed.get("acceptance_cases", [])
            design_ids = {case["id"] for case in design}
            if prior_cases:
                anchors = [case for case in prior_cases["cases"] if case["id"] in design_ids]
                for summary in (prior_cases, candidate_cases):
                    if summary:
                        summary["cases"] = _shared_prefixes(summary["cases"], anchors, "executed_calls")
            await _review(isolated, {"phase": "final", "spec": proposed,
                **({"baseline_spec": original} if not same_json(original, proposed) else {}),
                "baseline_diagnosis": obligations, "candidate_native": final, "blockers": blockers,
                "regressions": _shared_prefixes([case for case in cases if case["id"] not in design_ids], design, "calls"),
                "plan": plan or {"missing_members": missing},
                "shared_consumers": packet.get("shared_consumers", {}),
                "consumer_validation": consumer_result,
                "baseline_regressions": prior_cases,
                "candidate_regressions": candidate_cases,
                "member_regressions": retained,
                "diffs": {p.parent.name: p.read_text() for p in folder.glob("members/*/revision.diff")},
                "new_sources": {n: Path(staged[n]["path"]).read_text() for n in missing}}, folder / "final_review.json")
        if dry_run:
            # Publication re-runs this guard under both locks inside commit.
            await settle_commit(_check_current, generator, base, snapshot, validated,
                consumers, consumer_result, consumer_replacements)
        if plan:
            report["plan_reason"] = plan["reason"]
        # 规划理由描述旧版缺陷。验收结果应说明候选通过了什么，以及还差哪项评分。
        report.update(status="incomplete" if report.get("deferred_grade") else "passed",
                      reason="Candidate passed the required regressions and joint acceptance."
                          + (" A fresh independent grade is pending." if report.get("deferred_grade") else ""),
                      outcome="dry_run" if dry_run else "ready", validated_source_hashes=expected_hashes)
        if not dry_run:
            design_ids = {case["id"] for case in candidate_spec.get("acceptance_cases", [])}
            recovery_cases = [case for case in cases if case["id"] not in design_ids]
            await settle_commit(_publish, generator, base, snapshot, config, candidate_spec,
                                report["changed_members"], report, recovery_cases, validated, consumers, consumer_result, final,
                                existing_cases=history)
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
