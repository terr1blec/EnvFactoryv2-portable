"""Independent grading of a frozen library snapshot; no design or member publication."""

import asyncio
from contextlib import contextmanager
from copy import copy, deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from src.gen.artifacts import audit_reference, operation_folder, report_root
from src.gen.eco_gen.registry import (
    HANDOFF_VALIDATION_VERSION, ecosystem_lock, handoff_fingerprint, load_ecosystems,
    save_ecosystems, write_ecosystem_json,
)
from src.gen.env_gen.library import library_lock, pending_receipt, settle_commit
from src.tools.tool_manager import ToolManager
from src.tools.world_author import validate_authoring_compatibility
from src.utils.hashing import sha256_json
from src.utils.sketch import load_sketches_from_config


GRADE_VERSION = 1


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read(path):
    return path.read_bytes() if path.is_file() else None


def _brief(spec):
    return {key: value for key, value in spec.items() if key != "handoff_validation"}


@contextmanager
def _locks(generator, base):
    # Library writers never acquire the ecosystem lock. Keep this order in future
    # repair publishers too, and avoid flocking the same directory twice.
    with library_lock(base.tool_folder):
        if Path(base.tool_folder).resolve().parent == generator.config.ecosystem_config_path.resolve().parent:
            yield
        else:
            with ecosystem_lock(generator.config.ecosystem_config_path):
                yield


@dataclass
class Snapshot:
    spec: dict
    entries: dict
    files: dict[Path, bytes | None] = field(default_factory=dict)

    def read(self, path):
        path = Path(path).resolve()
        if path not in self.files:
            self.files[path] = _read(path)
        return self.files[path]

    def changed(self, generator, base):
        if pending_receipt(base.tool_folder).exists():
            return True
        current = load_ecosystems(generator.config.ecosystem_config_path).get(self.spec["name"])
        registry = json.loads(base.environment_config_path.read_text())
        return (current is None or _brief(current) != _brief(self.spec)
                or any(registry.get(name) != entry for name, entry in self.entries.items())
                or any(_read(path) != content for path, content in self.files.items()))


def _capture(generator, base, name, folder):
    with _locks(generator, base):
        if pending_receipt(base.tool_folder).exists():
            raise RuntimeError("An interrupted library publication needs recovery before grading.")
        registry = load_ecosystems(generator.config.ecosystem_config_path)
        if name not in registry:
            raise ValueError(f"Unknown ecosystem {name!r}; --grade requires an existing ecosystem.")
        members = json.loads(base.environment_config_path.read_text())
        snapshot = Snapshot(deepcopy(registry[name]),
                            {member: deepcopy(members.get(member)) for member in registry[name]["environments"]})
        frozen = copy(base)
        frozen.environment_config_path = folder / "environments.json"
        frozen.judge_folder, frozen.sketch_folder = folder / "judges", folder / "sketches"
        frozen.judge_folder.mkdir()
        frozen.sketch_folder.mkdir()
        entries = deepcopy(snapshot.entries)
        for member, entry in entries.items():
            if entry is None:
                continue
            source = snapshot.read(Path(entry["path"]))
            if source is not None:
                path = folder / f"{member}.py"
                path.write_bytes(source)
                entry["path"] = str(path)
            for original, destination in ((base.judge_folder, frozen.judge_folder),
                                          (generator.config.sketch_folder, frozen.sketch_folder)):
                content = snapshot.read(Path(original) / f"{member}.json")
                if content is not None:
                    (destination / f"{member}.json").write_bytes(content)
        frozen.environment_config_path.write_text(json.dumps({k: v for k, v in entries.items() if v is not None}))
    return snapshot, frozen


def _finding(report, code, owner, message, *, members=(), edge=None, status="incomplete", reproduced=False,
             route="fresh_audit", evidence=None):
    item = {"id": f"F{len(report['findings']) + 1}", "code": code, "owner": owner, "status": status,
            "message": message, "members": list(members), "reproduced": reproduced, "route": route}
    if edge is not None:
        item["edge"] = edge
    if evidence is not None:
        item["evidence"] = evidence
    report["findings"].append(item)


def _preflight(generator, snapshot, base, report):
    manager = ToolManager(builtin_config_path="")
    entries = json.loads(base.environment_config_path.read_text())
    try:
        for name, entry in snapshot.entries.items():
            if entry is None:
                _finding(report, "missing_member", "member", "Member has not been registered.",
                         members=[name], route="build_missing_member")
                continue
            source = snapshot.files[Path(entry["path"]).resolve()]
            digest = hashlib.sha256(source).hexdigest() if source is not None else None
            if digest is None or digest != entry.get("code_sha256"):
                _finding(report, "source_mismatch", "member", "Source is missing or differs from its registry hash.",
                         members=[name], status="failed", reproduced=True, route="restore_publication")
                continue
            report["source_hashes"][name] = digest
            if not manager.register_server(name, entries[name]["path"], source_code=source):
                _finding(report, "member_load", "member", "Registered source could not be loaded.",
                         members=[name], status="failed", reproduced=True, route="member_repair")
                continue
            try:
                sketch = json.loads((base.sketch_folder / f"{name}.json").read_text())
                if (not isinstance(sketch, dict) or not isinstance(sketch.get("description"), str)
                        or not sketch["description"].strip()):
                    raise ValueError("A readable capability sketch is required.")
            except (OSError, ValueError) as exc:
                _finding(report, "missing_metadata", "evidence", str(exc), members=[name], route="restore_metadata")
                continue
            try:
                validate_authoring_compatibility(manager, name)
                if snapshot.spec.get("initial_time"):
                    problem = generator._initial_time_problem(manager, name, snapshot.spec["initial_time"])
                    if problem:
                        raise ValueError(problem)
            except (ValueError, TypeError) as exc:
                _finding(report, "member_preflight", "member", str(exc), members=[name],
                         status="failed", reproduced=True, route="member_repair")
                continue
            try:
                admission = json.loads((base.judge_folder / f"{name}.json").read_text())
            except (OSError, ValueError):
                admission = {}
            if (not isinstance(admission, dict) or admission.get("registered") is not True
                    or admission.get("code_sha256") != digest):
                _finding(report, "missing_admission", "evidence", "No current source-bound admission metadata.",
                         members=[name], route="restore_admission")
        schemas = {s["function"]["name"]: s["function"]["parameters"]
                   for s in manager.filter_tools(list(manager.servers))}
        if not report["findings"]:
            for index, contract in enumerate(snapshot.spec.get("handoffs", [])):
                for member, tool in ((contract["producer"], contract["produce_tool"]),
                                     (contract["recipient"], contract["receive_tool"])):
                    if f"{member.lower()}_{tool}" not in schemas:
                        _finding(report, "missing_handoff_tool", "contract", f"{member}.{tool} is not public.",
                                 members=[member], edge=index, status="failed", reproduced=True, route="contract_repair")
    finally:
        manager.shutdown()


def _handoff_reports(generator, base, name):
    """Current reports and legacy agent logs used by both grading and replay."""
    roots = {Path(generator.config.log_folder), Path(generator.config.sketch_folder).parent / "logs" / "EcoGen",
             Path("log/EcoGen"), Path("log_v5/EcoGen")}
    if getattr(base, "log_folder", None):
        roots.add(Path(base.log_folder).parent / "EcoGen")
    paths = {path for root in roots for path in root.rglob(f"handoff_audit_{name}_*.json")}
    paths.update((report_root(generator.config) / "ecosystem" / name).rglob("handoff*.json"))
    return paths


def _known_blockers(generator, base, snapshot, report):
    """Never erase an earlier source-bound business blocker with a simpler smoke.

    Legacy reports lack a contract fingerprint, so these are pending regression
    requirements, not proof that current code is defective. Evidence replay/repair
    can later discharge them with an executable business recovery witness.
    """
    blockers, seen = [], set()
    for path in sorted(_handoff_reports(generator, base, snapshot.spec["name"])):
        try:
            old = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if (isinstance(old, dict) and old.get("ecosystem") == snapshot.spec["name"]
                and old.get("source_hashes") == report["source_hashes"]
                and str(old.get("error") or "").startswith("Auditor reported a blocked workflow:")
                and old.get("contract_hash", report["contract_hash"]) == report["contract_hash"]):
            if old["error"] not in seen:
                blockers.append({"artifact": str(path), "error": old["error"]})
                seen.add(old["error"])
    return blockers


def _publish(generator, base, snapshot, report):
    with _locks(generator, base):
        if snapshot.changed(generator, base):
            report["status"] = "incomplete"
            _finding(report, "stale_snapshot", "infrastructure", "Library or shared brief changed during grade.",
                     route="retry_current_snapshot")
            return
        latest = load_ecosystems(generator.config.ecosystem_config_path)
        latest[snapshot.spec["name"]]["handoff_validation"] = {
            "passed": report["status"] == "passed", "contract_hash": report["contract_hash"],
            "source_hashes": report["source_hashes"] if report["status"] == "passed" else {},
        }
        save_ecosystems(generator.config.ecosystem_config_path, latest)
        report["receipt_published"] = True


def regression_requirements(generator, name):
    """Published recovery witnesses survive future source edits and fresh grades."""
    cases = {}
    root = report_root(generator.config) / "ecosystem" / name
    for path in sorted(root.glob("*/regression_suite.json")):
        suite = json.loads(path.read_text())
        if suite.get("published") is not True:
            continue
        for case in suite.get("cases", []):
            if case["id"] in cases and cases[case["id"]] != case:
                raise ValueError("Conflicting published regression: " + case["id"])
            cases[case["id"]] = case
    return list(cases.values())


async def grade(generator, name, *, publish=True, replay_events=None, regression_cases=()):
    if not name:
        raise ValueError("grade requires an existing ecosystem name")
    # Fail before constructing report names or touching the library for unknown names.
    if name not in load_ecosystems(generator.config.ecosystem_config_path):
        raise ValueError(f"Unknown ecosystem {name!r}; --grade requires an existing ecosystem.")
    identifier = uuid4().hex
    report = {"ecosystem": name, "grade_version": GRADE_VERSION,
              "handoff_validation_version": HANDOFF_VALIDATION_VERSION, "started_at": _now(),
              "status": "incomplete", "source_hashes": {}, "findings": [], "stages": [],
              "receipt_published": False, "usage": {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0},
              "scope": "Member authoring/clock/admission, observed wire types, bounded joint native workflows; "
                       "not exhaustive business-rule or branch coverage."}
    artifact = operation_folder(generator.config, "ecosystem", name, identifier) / "grade.json"
    report["artifact"] = str(artifact)
    report["operation_id"] = identifier
    base, snapshot = None, None
    try:
        base = generator._env_config()
        with TemporaryDirectory(prefix="toolagent-ecosystem-grade-") as temporary:
            snapshot, frozen = await settle_commit(_capture, generator, base, name, Path(temporary))
            report["contract_hash"] = handoff_fingerprint(snapshot.spec)
            write_ecosystem_json(artifact.parent / "spec.json", snapshot.spec)
            report["snapshot_hash"] = sha256_json({"spec": _brief(snapshot.spec), "entries": snapshot.entries,
                "files": {str(path): hashlib.sha256(value).hexdigest() if value is not None else None
                          for path, value in snapshot.files.items()}}, strict=True)
            await settle_commit(_preflight, generator, snapshot, frozen, report)
            report["stages"].append({"phase": "preflight", "status": "passed" if not report["findings"] else "blocked"})
            cases = {}
            if not report["findings"]:
                cases = {case["id"]: case for case in regression_requirements(generator, name)}
                for case in regression_cases:
                    if case["id"] in cases and cases[case["id"]] != case:
                        raise ValueError("A repair cannot rewrite a published regression")
                    cases[case["id"]] = case
            if not report["findings"] and snapshot.spec.get("handoffs"):
                blockers = await settle_commit(_known_blockers, generator, base, snapshot, report)
                catalog = load_sketches_from_config(frozen.environment_config_path, frozen.sketch_folder,
                                                   env_names=list(snapshot.spec["environments"]))
                if blockers:
                    catalog += ("\n\n# Previously blocked business paths to revisit\n"
                                + json.dumps(blockers, ensure_ascii=False)[:6000])
                report["usage"] = None # A request may fail before returning any usage.
                audit_options = dict(allow_missing_evidence=True, catalog=catalog,
                                     report_path=artifact.parent / "handoff.json")
                audited = None
                if replay_events is not None and not blockers:
                    audited = await generator._operation(generator.audit_handoffs, snapshot.spec, frozen,
                        **audit_options, replay_events=replay_events)
                    report["replay"] = audit_reference(audited)
                    if audited["status"] not in {"passed", "invalid_sources"}:
                        audit_options["report_path"] = artifact.parent / "handoff_fresh.json"
                        audited = None
                if audited is None:
                    audited = await generator._operation(generator.audit_handoffs, snapshot.spec, frozen, **audit_options)
                report["usage"] = audited.get("usage")
                report["handoff_audit"] = audit_reference(audited)
                # The joint driver checks observed wires against the schemas it
                # actually loaded, before requesting a model. Reuse that result.
                checks = audited.get("source_checks", [])
                report["source_checks"] = checks
                for index, check in enumerate(checks):
                    if check["status"] in {"incompatible", "invalid_source"}:
                        _finding(report, "wire_incompatible", "member", check.get("error", "Invalid source evidence"),
                                 members=[check["producer"], check["recipient"]], edge=index,
                                 status="failed", reproduced=True, route="member_repair", evidence=check)
                report["stages"].append({"phase": "source_compatibility",
                                        "status": "blocked" if report["findings"] else "passed"})
                if not report["findings"]:
                    report["stages"].append({"phase": "joint_workflows", "status": audited["status"]})
                    passed = (audited["status"] == "passed" and bool(audited["checks"])
                              and all(check["passed"] for check in audited["checks"])
                              and audited["source_hashes"] == report["source_hashes"])
                    if not passed:
                        defect = audited["status"] == "defect"
                        _finding(report, "joint_defect" if defect else "joint_unassessed",
                                 "member" if defect else "auditor", audited.get("error") or "Joint proof incomplete.",
                                 status="failed" if defect else "incomplete", reproduced=defect,
                                 route="member_repair" if defect else "evidence_repair", evidence=audited["artifact"])
                    elif any(b["artifact"] not in {path for case in cases.values()
                                                    for path in case.get("blocker_artifacts", [])} for b in blockers):
                        _finding(report, "known_blocker_requires_regression", "evidence",
                                 "Earlier business blockers need explicit recovery regression evidence; green edges do not clear them.",
                                 route="replay_regression", evidence=blockers)
            if cases and not report["findings"]:
                regression = await generator._operation(generator.audit_handoffs, snapshot.spec, frozen,
                    allow_missing_evidence=True, regression_cases=list(cases.values()),
                    report_path=artifact.parent / "regressions.json")
                report["regression_audit"] = audit_reference(regression)
                if regression["status"] != "passed":
                    _finding(report, "recovery_regression", "member", "A fixed public recovery regression failed.",
                             status="failed", reproduced=True, route="member_repair", evidence=regression["artifact"])
            report["status"] = ("failed" if any(f["status"] == "failed" for f in report["findings"])
                                else "incomplete" if report["findings"] else "passed")
            if publish:
                await settle_commit(_publish, generator, base, snapshot, report)
    except asyncio.CancelledError:
        # settle_commit may have completed publication before delivering cancellation.
        # Keep a completed result consistent with its already committed receipt.
        if not report["receipt_published"]:
            report["status"] = "incomplete"
            _finding(report, "cancelled", "infrastructure", "Grade was cancelled.")
        raise
    except Exception as exc:
        report["status"] = "incomplete"
        _finding(report, "grade_error", "infrastructure", f"{type(exc).__name__}: {exc}", route="retry_grade")
        if snapshot is not None and publish:
            try:
                await settle_commit(_publish, generator, base, snapshot, report)
            except Exception as publication_error:
                _finding(report, "receipt_publication_error", "infrastructure", str(publication_error),
                         route="retry_grade")
    finally:
        report["finished_at"] = _now()
        write_ecosystem_json(artifact, report)
    return report
