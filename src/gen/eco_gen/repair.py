"""Bounded repair in a private library, followed by one guarded group publication."""

import asyncio
from copy import copy, deepcopy
from dataclasses import replace
import difflib
import json
from pathlib import Path
from uuid import uuid4

from src.gen.artifacts import operation_folder, report_root
from src.gen.eco_gen.grade import (_brief, _capture, _handoff_reports, _known_blockers, _locks, _now, grade,
                                    regression_requirements)
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, save_ecosystems, validate_ecosystem, write_ecosystem_json
from src.gen.eco_gen.repair_evidence import case_spec
from src.gen.env_gen import EnvGen
from src.gen.env_gen.checks import contract_drift, public_contract, run_checks, declared_effects
from src.gen.env_gen.library import commit, json_bytes, settle_commit, sha256_bytes
from src.gen.env_gen.validation import out_of_scope, _definitions
from src.gen.patch import apply_delta, same_json
from src.tools.tool_manager import ToolManager
from src.tools.world_author import validate_authoring_compatibility


class RepairRefused(ValueError):
    pass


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
        snapshot.read(generator.config.ecosystem_config_path)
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


def _replay_candidate(generator, base, snapshot, hashes):
    paths = _handoff_reports(generator, base, snapshot.spec["name"])
    contract_hash = handoff_fingerprint(snapshot.spec)
    for path in sorted(paths, key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            old = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if (isinstance(old, dict) and old.get("ecosystem") == snapshot.spec["name"] and old.get("source_hashes") == hashes
                and old.get("contract_hash", contract_hash) == contract_hash
                and isinstance(old.get("ledger"), list) and old["ledger"]
                and not str(old.get("error") or "").startswith("Auditor reported a blocked workflow:")):
            return {"artifact": str(path), "ledger": old["ledger"]}
    return None


def _surfaces(config, names):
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
            result[name] = {"public_contract": public_contract(manager, name),
                            "authoring_policy": manager.authoring_policy(name),
                            "opening": manager.default_world(name), "bindings": sorted(_definitions(source)),
                            "source_excerpt": source.decode()[:18000]}
        return result
    finally:
        manager.shutdown()


def _contract_candidate(spec, delta):
    candidate = apply_delta(_brief(spec), delta)
    if any(edit["path"][0] not in {"facts", "handoffs"} for edit in delta):
        raise RepairRefused("Contract repair can change only facts/handoffs; membership, clock and responsibilities stay fixed")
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


def _validate_plan(plan, snapshot, surfaces, findings, blockers, published_cases, *, allow_contract_update=False):
    if not isinstance(plan, dict) or plan.get("action") not in {"repair", "evidence", "contract_update_required", "blocked"}:
        raise RepairRefused("Invalid repair action")
    if not isinstance(plan.get("reason"), str) or not plan["reason"].strip():
        raise RepairRefused("Repair plan needs a concrete reason")
    members, cases = plan.get("members", []), plan.get("regressions", [])
    if not isinstance(members, list) or len(members) > len(snapshot.entries) or not isinstance(cases, list) or len(cases) > 12:
        raise RepairRefused("Repair exceeds the member/regression budget")
    seen = set()
    for member in members:
        name = member.get("name")
        if name not in surfaces or name in seen:
            raise RepairRefused("Only distinct existing members may be revised")
        seen.add(name)
        if (not isinstance(member.get("instruction"), str) or not member["instruction"].strip()
                or not isinstance(member.get("scope"), list) or not member["scope"]
                or any(not isinstance(n, str) or not n or any(not s.isidentifier() for s in n.split("."))
                       for n in member["scope"])):
            raise RepairRefused("Member repair requires exact AST bindings and an actionable instruction")
        if not set(member["scope"]) & set(surfaces[name]["bindings"]):
            raise RepairRefused("Repair scope must include an existing defective binding")
        expected = apply_delta(surfaces[name]["public_contract"], member.get("schema_delta", []))
        if not set(surfaces[name]["public_contract"]["tools"]) <= set(expected["tools"]):
            raise RepairRefused("Schema repair cannot remove existing public tools")
        _requiredness(surfaces[name]["public_contract"], expected,
                      allow_additions=allow_contract_update and bool(plan.get("contract_delta")))
        for edit in member.get("schema_delta", []):
            new_tool = (len(edit["path"]) == 2 and edit["path"][0] == "tools"
                        and not edit["before_present"] and allow_contract_update and bool(plan.get("contract_delta")))
            if not new_tool and (len(edit["path"]) < 3 or edit["path"][0] not in {"tools", "state"}):
                raise RepairRefused("Schema delta must name a precise tool/state field")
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
        case_spec(case)
        if case["id"] in ids or (case["id"] in known and known[case["id"]] != case):
            raise RepairRefused("Regression IDs must be unique; published witnesses are immutable")
        ids.add(case["id"])
        if not isinstance(case.get("finding_ids", []), list) or not set(case.get("finding_ids", [])) <= {f["id"] for f in findings}:
            raise RepairRefused("Regression must reference actual findings")
        if not any(check.get("preserve") for check in case["assertions"]):
            raise RepairRefused("A repair witness needs normal behavior preservation assertions")
    if members and not cases:
        raise RepairRefused("Source changes require executable fail-before/pass-after cases")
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
    return result


def _regression_summary(report):
    return {"artifact": report["artifact"], "source_hashes": report["source_hashes"], "status": report["status"],
            "cases": [{k: row.get(k) for k in ("id", "passed", "assertions", "observed", "native_errors",
                                              "state_errors", "blocked_attempts", "unresolved_calls")}
                      for row in report.get("regressions", [])]}


def _check_baseline(cases, result):
    rows = {r["id"]: r for r in result["regressions"]}
    for case in cases:
        row = rows[case["id"]]
        preserve = [i for i, check in enumerate(case["assertions"]) if check.get("preserve")]
        intended = [i for i in range(len(case["assertions"])) if i not in preserve]
        if not intended or not all(row["assertions"][i] for i in preserve):
            raise RepairRefused("Baseline does not satisfy the witness's normal preservation assertions")
        if all(row["assertions"][i] for i in intended) and not row.get("native_errors") and not row.get("state_errors"):
            raise RepairRefused("The proposed defect did not reproduce on the baseline")


def _verify_member(name, config, before, member, candidate, original_surface):
    if not candidate.admission.get("admitted") or sha256_bytes(candidate.source) != candidate.admission.get("code_sha256"):
        raise RepairRefused(f"{name} candidate was not mechanically admitted")
    outside = out_of_scope(before, candidate.source, set(member["scope"]), exact=True)
    if outside:
        raise RepairRefused(f"{name} changed protected bindings: {outside}")
    manager = ToolManager(builtin_config_path="")
    try:
        entry = json.loads(config.environment_config_path.read_text())[name]
        if not manager.register_server(name, entry["path"], source_code=candidate.source):
            raise RepairRefused(f"Cannot load {name} candidate")
        validate_authoring_compatibility(manager, name)
        if original_surface["authoring_policy"] != manager.authoring_policy(name):
            raise RepairRefused(f"{name} changed protected authoring permissions")
        drift = contract_drift(original_surface["public_contract"], public_contract(manager, name),
                               schema_delta=member.get("schema_delta", []))
        if drift:
            raise RepairRefused(str(drift))
        if not same_json(apply_delta(original_surface["opening"], member.get("opening_delta", [])), manager.default_world(name)):
            raise RepairRefused(f"{name} changed protected opening facts")
        if problems := run_checks(manager, name, declared_effects(candidate.sketch)):
            raise RepairRefused(f"{name} deterministic checks failed: {problems}")
    finally:
        manager.shutdown()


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


def _check_current(generator, base, snapshot, validated):
    if any((path.read_bytes() if path.is_file() else None) != content for path, content in validated.items()):
        raise RepairRefused("stale_snapshot: candidate files changed after validation")
    with _locks(generator, base):
        if snapshot.changed(generator, base):
            raise RepairRefused("stale_snapshot: live library changed during repair")


def _publish(generator, base, snapshot, config, spec, changed, report, cases, validated):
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
                              "admitted_at": _now(), "repair_operation": report["operation_id"]}
        files[source_path] = source
        for original, target in ((config.sketch_folder, base.sketch_folder), (config.judge_folder, base.judge_folder)):
            files[Path(target) / f"{name}.json"] = validated[(original / f"{name}.json").resolve()]
        research = config.research_folder / f"{name}.md"
        if not entry and research.is_file():
            files[Path(base.research_folder) / research.name] = validated[research.resolve()]
        history_path = Path(base.tool_folder).parent / "evolution" / f"{name}.json"
        content = snapshot.files[history_path.resolve()]
        prior = json.loads(content) if content else {"env_name": name, "revisions": []}
        prior["revisions"] = [*prior.get("revisions", []), {"action": "ecosystem_repair",
            "before_sha256": entry.get("code_sha256") if entry else None, "after_sha256": digest,
            "published_at": _now(), "edit_id": report["operation_id"], "report": report["artifact"]}]
        files[history_path] = json_bytes(prior)
    hashes = {n: e["code_sha256"] for n, e in staged.items() if n in spec["environments"]}
    latest = load_ecosystems(destination)
    latest[spec["name"]] = {**spec, "handoff_validation": {
        "passed": True, "contract_hash": handoff_fingerprint(spec), "source_hashes": hashes}}
    invalidated, old_receipts = [], {}
    for name, other in latest.items():
        if name != spec["name"] and set(other["environments"]) & set(changed):
            old_receipts[name] = other.pop("handoff_validation", None)
            invalidated.append(name)
    files[destination] = json_bytes(latest)
    if cases:
        files[Path(report["artifact"]).parent / "regression_suite.json"] = json_bytes({
            "published": True, "ecosystem": spec["name"], "source_hashes": hashes, "cases": cases})
    published = {**report, "status": "passed", "outcome": "published", "published": True,
                 "receipt_published": True, "invalidated_ecosystems": invalidated,
                 "invalidated_receipts": old_receipts, "finished_at": _now()}
    files[Path(report["artifact"])] = json_bytes(published)
    # Snapshot includes the whole ecosystem registry so an unrelated concurrent binding
    # is not accidentally replaced by this precomputed dependency/receipt update.
    def guard(_registry):
        if snapshot.changed(generator, base) or any(
                (path.read_bytes() if path.is_file() else None) != content for path, content in validated.items()):
            return "stale_snapshot: library, ecosystem or candidate changed during repair"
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
        write_ecosystem_json(folder / "spec.json", snapshot.spec)
        isolated, config = await settle_commit(_isolated, generator, base, snapshot, frozen, folder)
        validated = await settle_commit(_candidate_files, config)
        original_hashes = {n: e["code_sha256"] for n, e in snapshot.entries.items() if e}
        report["source_hashes"] = original_hashes
        published_cases = regression_requirements(generator, name)
        with _locks(generator, base):
            prior_failures = _prior_failures(generator, base, snapshot)
        replay = await settle_commit(_replay_candidate, generator, base, snapshot, original_hashes)
        diagnosis = await grade(isolated, name, publish=False, replay_events=replay["ledger"] if replay else None,
                                regression_cases=published_cases)
        blockers = await settle_commit(_known_blockers, generator, base, snapshot,
                                       {"source_hashes": original_hashes, "contract_hash": handoff_fingerprint(snapshot.spec)})
        report["known_blockers"] = blockers
        if diagnosis["status"] == "passed" and diagnosis.get("regression_audit", {}).get("status") == "passed":
            covered = {path for case in published_cases for path in case.get("blocker_artifacts", [])}
            blockers = [blocker for blocker in blockers if blocker["artifact"] not in covered]
        report["pending_blockers"] = blockers
        report["baseline_grade"] = diagnosis["artifact"]
        if replay:
            report["replay_source"] = replay["artifact"]
        report["stages"].append({"phase": "baseline", "status": diagnosis["status"], "artifact": diagnosis["artifact"]})
        report["usage"] = diagnosis["usage"]
        if any(f["code"] in {"source_mismatch", "missing_admission", "missing_metadata", "grade_error"}
               for f in diagnosis["findings"]):
            raise RepairRefused("Baseline needs publication/metadata/infrastructure recovery; source repair cannot manufacture admission")
        candidate_spec, cases = deepcopy(snapshot.spec), published_cases
        missing = [n for n, e in snapshot.entries.items() if e is None]
        if diagnosis["status"] != "passed" or blockers:
            # A joint budget/provider failure without a concrete defect is not a Code request.
            only_missing = bool(missing) and all(f["code"] == "missing_member" for f in diagnosis["findings"])
            evidence_only = not missing and not blockers and all(f["owner"] in {"auditor", "infrastructure", "evidence"}
                                                                  for f in diagnosis["findings"])
            if evidence_only:
                report.update(outcome="evidence_incomplete", reason="Fresh joint evidence remains incomplete; no implementation defect established")
                return report
            report["usage"] = None # Missing-member, planning and Code costs live in linked raw logs.
            needs_plan = not only_missing or bool(prior_failures) or bool(blockers) or allow_contract_update
            if needs_plan:
                surfaces = await settle_commit(_surfaces, config, snapshot.entries)
                packet = {"spec": _brief(snapshot.spec), "findings": diagnosis["findings"],
                    "source_checks": diagnosis.get("source_checks"), "blockers": blockers,
                    "published_regressions": published_cases, "members": surfaces,
                    "allow_contract_update": allow_contract_update, "prior_member_failures": prior_failures,
                    "missing_member_research": {n: (config.research_folder / f"{n}.md").read_text()[:12000]
                        for n in missing if (config.research_folder / f"{n}.md").is_file()}}
                focused = {n for f in diagnosis["findings"] for n in f.get("members", []) if n in surfaces}
                if focused and not missing:
                    packet["members"] = {n: surfaces[n] for n in focused}
                packet["shared_consumers"] = {n: _brief(s) for n, s in load_ecosystems(generator.config.ecosystem_config_path).items()
                    if n != snapshot.spec["name"] and set(s["environments"]) & set(snapshot.entries)}
                # Native error evidence is compact; complete ledgers remain in their artifact.
                if audit := diagnosis.get("handoff_audit"):
                    detail = json.loads(Path(audit["artifact"]).read_text())
                    packet["joint_evidence"] = {"error": detail.get("error"), "checks": detail.get("checks"),
                                                 "recent_calls": detail.get("ledger", [])[-30:]}
                plan = await isolated._operation(isolated.plan_repair, packet)
                write_ecosystem_json(folder / "plan.json", plan)
                if isinstance(plan, dict) and plan.get("contract_delta") and not allow_contract_update:
                    _contract_candidate(snapshot.spec, plan["contract_delta"])
                    report.update(outcome="contract_update_required", reason=plan.get("reason", "Shared contract update required"))
                    return report
                candidate_spec = _validate_plan(plan, snapshot, surfaces, diagnosis["findings"], blockers, published_cases,
                                                allow_contract_update=allow_contract_update)
                if plan["action"] == "blocked":
                    raise RepairRefused(plan["reason"])
                if plan["action"] == "contract_update_required" and not plan.get("contract_delta"):
                    raise RepairRefused("Contract update requested without a concrete scoped delta")
                await _review(isolated, {"phase": "plan", "baseline": packet, "plan": plan}, folder / "plan_review.json")
                report["stages"].append({"phase": "plan_review", "status": "passed", "artifact": str(folder / "plan_review.json")})
                new_cases = plan.get("regressions", [])
                if new_cases:
                    before = await isolated._operation(isolated.audit_handoffs, snapshot.spec, config,
                        allow_missing_evidence=True, regression_cases=new_cases,
                        report_path=folder / "baseline_regressions.json")
                    if plan.get("members") or plan.get("contract_delta"):
                        _check_baseline(new_cases, before)
                    elif before["status"] != "passed":
                        raise RepairRefused("Evidence continuation must pass on unchanged baseline source")
                cases = [*published_cases, *(c for c in new_cases if c["id"] not in {p["id"] for p in published_cases})]
                editor = None
                for member in plan.get("members", []):
                    name = member["name"]
                    if editor is None:
                        editor = EnvGen.for_evolution(config)
                        editor._request_gate = generator._request_gate
                    entries = json.loads(config.environment_config_path.read_text())
                    path = Path(entries[name]["path"])
                    source = path.read_bytes()
                    sketch = json.loads((config.sketch_folder / f"{name}.json").read_text())
                    prior = json.loads((config.judge_folder / f"{name}.json").read_text())
                    candidate = await editor.revise(env_name=name, source=source, sketch=sketch,
                        feedback=member["instruction"] + "\nFixed repair plan and public witnesses:\n" + json.dumps({
                            "spec": _brief(candidate_spec), "member": member, "regressions": new_cases}, ensure_ascii=False),
                        staging_folder=folder / "revisions", scope=set(member["scope"]), scope_exact=True,
                        guidelines=prior.get("guidelines") or [],
                        schema_delta=member.get("schema_delta", []),
                        research_report=(config.research_folder / f"{name}.md").read_text()
                            if (config.research_folder / f"{name}.md").is_file() else "")
                    member_folder = folder / "members" / name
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
                    await settle_commit(_verify_member, name, config, source, member, candidate, surfaces[name])
                    entries[name]["path"] = str(candidate_path.resolve())
                    entries[name]["code_sha256"] = sha256_bytes(candidate.source)
                    config.environment_config_path.write_bytes(json_bytes(entries))
                    write_ecosystem_json(config.sketch_folder / f"{name}.json", candidate.sketch)
                    prior.update(registered=True, code_sha256=entries[name]["code_sha256"], repair_report=report["artifact"],
                                 validation={"passed": True, "kind": "ecosystem_repair", "artifact": report["artifact"]})
                    write_ecosystem_json(config.judge_folder / f"{name}.json", prior)
                    report["changed_members"].append(name)
                report["usage"] = None # Code/review costs are available in linked raw agent logs.
            if needs_plan:
                config.environment_guidance = "\n\n".join(filter(None, (config.environment_guidance,
                    "Reviewed repair diagnosis for missing member construction: " + plan["reason"])))
            for name in missing:
                row = {"name": name, "admitted": False, "attempts": []}
                saved = config.research_folder / f"{name}.md"
                try:
                    await isolated._build_member(candidate_spec, row,
                        research_report=saved.read_text() if saved.is_file() else "")
                finally:
                    write_ecosystem_json(folder / "missing" / f"{name}.json", row)
                if not row["admitted"]:
                    raise RepairRefused(f"Missing member {name}: {row['attempts'][-1]['error']}")
            report["changed_members"].extend(missing)
            save_ecosystems(config.ecosystem_config_path, {snapshot.spec["name"]: candidate_spec})
            validated = await settle_commit(_candidate_files, config)
            final = await grade(isolated, snapshot.spec["name"], publish=False, regression_cases=cases)
            report["candidate_grade"] = final["artifact"]
            report["stages"].append({"phase": "candidate_grade", "status": final["status"], "artifact": final["artifact"]})
            expected_hashes = {n: e["code_sha256"] for n, e in json.loads(validated[config.environment_config_path.resolve()]).items()}
            if final["status"] == "passed" and final["source_hashes"] != expected_hashes:
                raise RepairRefused("stale_snapshot: grade evaluated a different candidate source set")
            if final["status"] != "passed":
                report.update(status=final["status"], outcome="candidate_rejected", reason="Candidate ecosystem did not pass the full grade")
                return report
            await _review(isolated, {"phase": "final", "spec": _brief(candidate_spec),
                "baseline_grade": diagnosis, "candidate_grade": final, "blockers": blockers, "regressions": cases,
                "plan": plan if needs_plan else {"missing_members": missing},
                "shared_consumers": packet["shared_consumers"] if needs_plan else {},
                "baseline_regressions": _regression_summary(before) if needs_plan and new_cases else None,
                "candidate_regressions": _regression_summary(json.loads(Path(final["regression_audit"]["artifact"]).read_text()))
                    if final.get("regression_audit") else None,
                "diffs": {p.parent.name: p.read_text() for p in folder.glob("members/*/revision.diff")},
                "new_sources": {n: Path(json.loads(config.environment_config_path.read_text())[n]["path"]).read_text() for n in missing}},
                folder / "final_review.json")
        await settle_commit(_check_current, generator, base, snapshot, validated)
        report.update(status="passed", outcome="dry_run" if dry_run else "ready", validated_source_hashes={
            n: e["code_sha256"] for n, e in json.loads(validated[config.environment_config_path.resolve()]).items()})
        if not dry_run:
            new_requirements = [case for case in cases if case["id"] not in {c["id"] for c in published_cases}]
            await settle_commit(_publish, generator, base, snapshot, config, candidate_spec,
                                report["changed_members"], report, new_requirements, validated)
        return report
    except RepairRefused as exc:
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
