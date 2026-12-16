"""Run documented workflows on frozen members; retain the historical source-grade path."""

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

from src.gen.artifacts import operation_folder, report_root
from src.gen.eco_gen.registry import (
    ecosystem_lock, handoff_validation_version, handoff_fingerprint, load_ecosystems,
    save_ecosystems, write_ecosystem_json,
)
from src.gen.env_gen.library import library_lock, pending_receipt, settle_commit
from src.gen.env_gen.grade import _research, contract_hash, grade_interface, grade_source, reusable_grade
from src.gen.env_gen.profiles import profile_metadata, render_profile_prompt
from src.gen.rubrics import GRADE_VERSION, gateway_retry_options, judge
from src.gen.eco_gen.workflow_grade import assess_workflow
from src.gen.eco_gen.workflow_runner import WorkflowRunner
from src.utils.hashing import sha256_json


def _assessment(spec):
    if spec.get("workflow"):
        return {"assessment": "workflow_execution", "requirements": [], "tool_ledger": [],
                "scope": "Execute the workflow through public member tools and assess every stated requirement."}
    return {"assessment": "llm_source_judgment",
            "scope": "Fixed local member rubrics plus one high-level ecosystem judgment; no live tool exploration."}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read(path):
    return path.read_bytes() if path.is_file() else None


def _brief(spec):
    return {key: value for key, value in spec.items() if key not in {"handoff_validation", "workflow_grade"}}


@contextmanager
def _locks(generator, base):
    from src.gen.env_gen.library import library_and_ecosystem_locks

    with library_and_ecosystem_locks(base.tool_folder, generator.config.ecosystem_config_path):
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

    def grade_key(self):
        reads_interface = not self.spec.get("workflow") and (self.spec.get("facts") or self.spec.get("handoffs"))
        return sha256_json({"spec": _brief(self.spec), "entries": self.entries,
            **({"member_grade_reads_interface": True} if reads_interface else {}),
            "files": {str(path): hashlib.sha256(value).hexdigest() if value is not None else None
                      for path, value in self.files.items()}}, strict=True)

    def changed(self, generator, base):
        if pending_receipt(base.tool_folder).exists():
            return True
        current = load_ecosystems(generator.config.ecosystem_config_path).get(self.spec["name"])
        registry = json.loads(base.environment_config_path.read_text())
        return (current is None or _brief(current) != _brief(self.spec)
                or any(registry.get(name) != entry for name, entry in self.entries.items())
                or any(_read(path) != content for path, content in self.files.items()))


def grade_inputs(spec, entries, sketches, judges, research, *, source_root=Path("."), interface_folder=None):
    snapshot = Snapshot(deepcopy(spec), deepcopy(entries))
    for member, entry in entries.items():
        if entry is not None:
            snapshot.read(source_root / entry["path"])
            if spec.get("workflow"):
                continue
            snapshot.read(Path(sketches) / f"{member}.json")
            snapshot.read(Path(judges) / f"{member}.json")
            if research:
                snapshot.read(Path(research) / f"{member}.md")
    if spec.get("workflow") and interface_folder is not None:
        snapshot.read(Path(interface_folder) / f"{spec['name']}.md")
    return snapshot


def _capture(generator, base, name, folder, *, members=None, for_grade=False):
    with _locks(generator, base):
        if pending_receipt(base.tool_folder).exists():
            raise RuntimeError("An interrupted library publication needs recovery before grading.")
        registry = load_ecosystems(generator.config.ecosystem_config_path)
        if name not in registry:
            raise ValueError(f"Unknown ecosystem {name!r}; --grade requires an existing ecosystem.")
        members_registry = json.loads(base.environment_config_path.read_text())
        snapshot = grade_inputs(registry[name],
            {member: members_registry.get(member) for member in (members or registry[name]["environments"])},
            generator.config.sketch_folder, base.judge_folder, getattr(base, "research_folder", None),
            interface_folder=getattr(generator.config, "interface_folder", None) if for_grade else None)
        if for_grade and snapshot.spec.get("workflow"):
            folder = getattr(generator.config, "interface_folder", None)
            if folder:
                document = snapshot.read(Path(folder) / f"{name}.md")
                if document is not None and document.decode("utf-8").strip() != snapshot.spec["workflow"]:
                    raise ValueError(f"{name}.md differs from the published workflow. Synchronize the design before grading.")
            return snapshot, None
        frozen = copy(base)
        frozen.environment_config_path = folder / "environments.json"
        frozen.judge_folder, frozen.sketch_folder = folder / "judges", folder / "sketches"
        frozen.research_folder = folder / "research"
        frozen.judge_folder.mkdir()
        frozen.sketch_folder.mkdir()
        frozen.research_folder.mkdir()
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
            if getattr(base, "research_folder", None):
                content = snapshot.read(Path(base.research_folder) / f"{member}.md")
                if content is not None:
                    (frozen.research_folder / f"{member}.md").write_bytes(content)
        frozen.environment_config_path.write_text(json.dumps({k: v for k, v in entries.items() if v is not None}))
    return snapshot, frozen


def matching_grades(config, spec, snapshot_key):
    """Newest first. Private repair diagnostics are not standalone grades."""
    name = spec["name"]
    root = report_root(config) / "ecosystem" / name
    for path in sorted(root.glob("*/grade.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            report = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        version_ok = (report.get("assessment") == "workflow_execution" if spec.get("workflow")
                      else report.get("grade_version") == GRADE_VERSION
                      and report.get("handoff_validation_version") == handoff_validation_version(spec))
        if (isinstance(report, dict) and report.get("ecosystem") == name and version_ok
                and report.get("snapshot_hash") == snapshot_key
                and not any(f.get("code") == "stale_snapshot" for f in report.get("findings", []))):
            yield path, report


def _finding(report, code, owner, message, *, members=(), edge=None, status="incomplete", reproduced=False,
             route="fresh_audit", evidence=None):
    item = {"id": f"F{len(report['findings']) + 1}", "code": code, "owner": owner, "status": status,
            "message": message, "members": list(members), "reproduced": reproduced, "route": route}
    if edge is not None:
        item["edge"] = edge
    if evidence is not None:
        item["evidence"] = evidence
    report["findings"].append(item)


def _handoff_reports(generator, base, name):
    """Current reports and legacy agent logs used by both grading and replay."""
    roots = {Path(generator.config.log_folder), Path(generator.config.sketch_folder).parent / "logs" / "EcoGen",
             Path("log/EcoGen"), Path("log_v5/EcoGen")}
    if getattr(base, "log_folder", None):
        roots.add(Path(base.log_folder).parent / "EcoGen")
    paths = {path for root in roots for path in root.rglob(f"handoff_audit_{name}_*.json")}
    paths.update((report_root(generator.config) / "ecosystem" / name).rglob("handoff*.json"))
    spec = load_ecosystems(generator.config.ecosystem_config_path).get(name, {})
    if artifact := spec.get("handoff_validation", {}).get("artifact"):
        paths.update(Path(artifact).resolve().parent.parent.rglob("handoff*.json"))
    return paths


def _known_blockers(generator, base, snapshot, report, *, exclude=()):
    """Never erase an earlier source-bound business blocker with a simpler smoke.

    Legacy reports lack a contract fingerprint, so these are pending regression
    requirements, not proof that current code is defective. Evidence replay/repair
    can later discharge them with an executable business recovery witness.
    ``exclude`` holds the caller's own operation folders, whose fresh baseline is
    current evidence rather than history.
    """
    excluded = [Path(folder).resolve() for folder in exclude]
    blockers, seen = [], set()
    for path in sorted(_handoff_reports(generator, base, snapshot.spec["name"])):
        if any(path.resolve().is_relative_to(folder) for folder in excluded):
            continue
        try:
            old = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if (isinstance(old, dict) and old.get("ecosystem") == snapshot.spec["name"]
                and old.get("source_hashes") == report["source_hashes"]
                and (str(old.get("error") or "").startswith("Auditor reported a blocked workflow:")
                     or old.get("status") == "defect"
                     or any(row.get("status") == "incompatible" for row in old.get("source_checks", [])))
                and old.get("contract_hash", report["contract_hash"]) == report["contract_hash"]):
            failed_cases = [row["id"] for row in old.get("regressions", [])
                            if row.get("id") and row.get("passed") is False]
            reason = old.get("error") or ("Failed native workflow regressions: " + ", ".join(failed_cases)
                                          if failed_cases else "Observed incompatible native producer wire.")
            if reason not in seen:
                blockers.append({"artifact": str(path), "error": reason})
                seen.add(reason)
    return blockers


def _check_snapshot(generator, base, snapshot, report, *, publish_grade=False):
    with _locks(generator, base):
        if snapshot.changed(generator, base):
            report["status"] = "incomplete"
            _finding(report, "stale_snapshot", "infrastructure", "Library or shared brief changed during grade.",
                     route="retry_current_snapshot")
            return True
        if publish_grade and report["status"] in {"passed", "failed"}:
            # 先落报告，再用同一把锁把其结论绑定到当前设计与源码。旧报告不能给新版发放凭据。
            report["finished_at"] = _now()
            write_ecosystem_json(Path(report["artifact"]), report)
            path = generator.config.ecosystem_config_path
            registry = load_ecosystems(path)
            registry[snapshot.spec["name"]]["workflow_grade"] = {
                "passed": report["status"] == "passed", "contract_hash": report["contract_hash"],
                "source_hashes": report["source_hashes"], "artifact": report["artifact"],
            }
            save_ecosystems(path, registry)
        return False


def regression_suite_paths(generator, name):
    """Use the native publication reference, not the maintenance caller's diagnostic root."""
    config = generator.config
    paths = set((report_root(config) / "ecosystem" / name).glob("*/regression_suite.json"))
    spec = load_ecosystems(config.ecosystem_config_path).get(name, {})
    artifact = spec.get("handoff_validation", {}).get("artifact")
    if artifact:
        paths.update(Path(artifact).resolve().parent.parent.glob("*/regression_suite.json"))
    else:
        # Older native receipts lack references. Recover already published suites
        # inside the crash-recoverable library, including custom diagnostic roots.
        base = generator._env_config() if hasattr(generator, "_env_config") else config
        library = Path(getattr(base, "tool_folder", Path(config.sketch_folder).parent / "tools")).resolve().parent
        paths.update(library.rglob(f"ecosystem/{name}/*/regression_suite.json"))
    return sorted(paths)


def regression_requirements(generator, name):
    """Published recovery witnesses survive future source edits and native reassessment."""
    cases = {}
    for path in regression_suite_paths(generator, name):
        suite = json.loads(path.read_text())
        if not isinstance(suite, dict) or suite.get("published") is not True:
            continue
        for case in suite.get("cases", []):
            if case["id"] in cases and cases[case["id"]] != case:
                raise ValueError("Conflicting published regression: " + case["id"])
            cases[case["id"]] = case
    return list(cases.values())


async def grade(generator, name, *, member_grades=None):
    if not name:
        raise ValueError("grade requires an existing ecosystem name")
    # Fail before constructing report names or touching the library for unknown names.
    spec = load_ecosystems(generator.config.ecosystem_config_path).get(name)
    if spec is None:
        raise ValueError(f"Unknown ecosystem {name!r}; --grade requires an existing ecosystem.")
    identifier = uuid4().hex
    report = {"ecosystem": name, "grade_version": GRADE_VERSION,
              "started_at": _now(),
              "status": "incomplete", "source_hashes": {}, "findings": [], "rubrics": [], "member_grades": {},
              "usage": None, **_assessment(spec)}
    artifact = operation_folder(generator.config, "ecosystem", name, identifier) / "grade.json"
    report["artifact"] = str(artifact)
    report["operation_id"] = identifier
    base, snapshot = None, None
    try:
        base = generator._env_config()
        report.update(profile_metadata(base))
        generation_contract = render_profile_prompt("", base, "maintenance")
        with TemporaryDirectory(prefix="toolagent-ecosystem-grade-") as temporary:
            snapshot, frozen = await settle_commit(_capture, generator, base, name, Path(temporary), for_grade=True)
            workflow = snapshot.spec.get("workflow")
            report.update(_assessment(snapshot.spec))
            report["handoff_validation_version"] = handoff_validation_version(snapshot.spec)
            report["contract_hash"] = handoff_fingerprint(snapshot.spec)
            write_ecosystem_json(artifact.parent / "spec.json", snapshot.spec)
            if workflow:
                (artifact.parent / "interface.md").write_text(workflow + "\n", encoding="utf-8")
            report["snapshot_hash"] = snapshot.grade_key()
            interface = "" if workflow else grade_interface({name: snapshot.spec})
            members = {}
            sources = {}
            for member, entry in snapshot.entries.items():
                if entry is None:
                    _finding(report, "missing_member", "member", "Member has not been registered.",
                             members=[member], route="build_missing_member")
                    members[member] = {"source": None}
                    continue
                source = snapshot.files[Path(entry["path"]).resolve()]
                digest = hashlib.sha256(source).hexdigest() if source is not None else None
                if digest is None or digest != entry.get("code_sha256"):
                    _finding(report, "source_mismatch", "evidence", "Source is missing or differs from its registry hash.",
                             members=[member], route="restore_publication")
                    continue
                report["source_hashes"][member] = digest
                if workflow:
                    sources[member] = source
                    continue
                try:
                    sketch = json.loads((frozen.sketch_folder / f"{member}.json").read_text())
                    if not isinstance(sketch, dict):
                        raise ValueError("Capability sketch must be an object")
                    path = frozen.judge_folder / f"{member}.json"
                    prior = json.loads(path.read_text()) if path.is_file() else {}
                    if not isinstance(prior, dict):
                        raise ValueError("Admission metadata must be an object")
                    guidelines = prior.get("guidelines") or sketch.get("guidelines") or []
                except (OSError, ValueError) as exc:
                    _finding(report, "missing_metadata", "evidence", str(exc), members=[member], route="restore_metadata")
                    continue
                cached = (member_grades or {}).get(member, {})
                research = _research(frozen, member)
                expected = contract_hash(sketch, guidelines, research, interface=interface,
                                         generation_contract=generation_contract)
                if not reusable_grade(cached, digest, expected):
                    cached = await grade_source(generator, member, source, sketch, guidelines,
                                                research=research, interface=interface, profile_config=base)
                report["member_grades"][member] = cached
                for finding in cached["findings"]:
                    report["findings"].append({**finding, "id": f"F{len(report['findings']) + 1}"})
                members[member] = {"source": source.decode(), "sketch": sketch}
                # 维修可能在等模型时发布新版。保留已经评出的成员，省下旧版后续评分请求。
                if await settle_commit(_check_snapshot, generator, base, snapshot, report):
                    return report
            if workflow:
                if report["findings"]:
                    return report
                # 作者的源码只用于装载环境。验收 agent 仅使用文档和这些成员的公开工具。
                with WorkflowRunner(sources) as runtime:
                    report["tool_ledger"] = runtime.ledger
                    if snapshot.spec.get("initial_time"):
                        for member in sources:
                            problem = generator._initial_time_problem(runtime._manager, member, snapshot.spec["initial_time"])
                            if problem:
                                raise ValueError(problem)
                    report.update(await assess_workflow(generator, name, workflow, snapshot.spec["environments"], runtime))
                return report
            assessed = await judge(generator, "ecosystem", {
                **profile_metadata(base),
                **({"generation_contract": generation_contract} if generation_contract else {}),
                "name": name, "members": members,
                "spec": {k: v for k, v in _brief(snapshot.spec).items() if k != "acceptance_cases"},
                "member_grades": report["member_grades"]}, **gateway_retry_options(report))
            report["rubrics"] = assessed["rubrics"]
            if assessed.get("errors"):
                report["errors"] = assessed["errors"]
            if assessed.get("gateway_rubric_groups"):
                report["gateway_rubric_groups"] = assessed["gateway_rubric_groups"]
            for finding in assessed["findings"]:
                report["findings"].append({**finding, "id": f"F{len(report['findings']) + 1}"})
            # Rubric references must use the final report's finding identifiers.
            for rubric in report["rubrics"]:
                rubric["findings"] = [f["id"] for f in report["findings"]
                                     if f.get("level") == "ecosystem" and f.get("rubric") == rubric["id"]]
            report["status"] = ("failed" if assessed["status"] == "failed" or any(f["status"] == "failed" for f in report["findings"])
                                else "incomplete" if assessed["status"] == "incomplete" or report["findings"]
                                or any(g["status"] == "incomplete" for g in report["member_grades"].values()) else "passed")
            await settle_commit(_check_snapshot, generator, base, snapshot, report)
    except asyncio.CancelledError:
        report["status"] = "incomplete"
        _finding(report, "cancelled", "infrastructure", "Grade was cancelled.")
        raise
    except Exception as exc:
        report["status"] = "incomplete"
        _finding(report, "grade_error", "infrastructure", f"{type(exc).__name__}: {exc}", route="retry_grade")
        if snapshot is not None:
            await settle_commit(_check_snapshot, generator, base, snapshot, report)
    finally:
        if snapshot and snapshot.spec.get("workflow") and report["status"] in {"passed", "failed"}:
            # 即使调用方此时取消，也要让已启动的落盘操作完整结束。
            try:
                await settle_commit(_check_snapshot, generator, base, snapshot, report, publish_grade=True)
            except Exception as exc:
                report["status"] = "incomplete"
                _finding(report, "grade_publication_error", "infrastructure", str(exc), route="retry_grade")
        if report["status"] == "incomplete" or "finished_at" not in report:
            report["finished_at"] = _now()
            write_ecosystem_json(artifact, report)
    return report
