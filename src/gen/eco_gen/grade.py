"""Run documented workflows on frozen ecosystem members via public tools."""

import asyncio
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from src.gen.artifacts import operation_folder, report_root
from src.gen.eco_gen.registry import (
    ecosystem_fingerprint, ecosystem_lock, load_ecosystems, save_ecosystems, write_ecosystem_json,
)
from src.gen.eco_gen.workflow_grade import assess_workflow
from src.gen.eco_gen.workflow_runner import WorkflowRunner
from src.tools.environment_library import library_lock, pending_receipt, settle_commit
from src.utils.hashing import sha256_json


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read(path):
    return path.read_bytes() if path.is_file() else None


def _brief(spec):
    return {key: value for key, value in spec.items() if key not in {"handoff_validation", "workflow_grade"}}


@contextmanager
def _locks(generator, base):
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

    def grade_key(self):
        return sha256_json({
            "spec": _brief(self.spec),
            "entries": self.entries,
            "files": {str(path): hashlib.sha256(value).hexdigest() if value is not None else None
                      for path, value in self.files.items()},
        }, strict=True)

    def changed(self, generator, base):
        if pending_receipt(base.tool_folder).exists():
            return True
        current = load_ecosystems(generator.config.ecosystem_config_path).get(self.spec["name"])
        registry = json.loads(base.environment_config_path.read_text())
        return (current is None or _brief(current) != _brief(self.spec)
                or any(registry.get(name) != entry for name, entry in self.entries.items())
                or any(_read(path) != content for path, content in self.files.items()))


def grade_inputs(spec, entries, *, source_root=Path("."), interface_folder=None):
    snapshot = Snapshot(deepcopy(spec), deepcopy(entries))
    for entry in entries.values():
        if entry is not None:
            snapshot.read(source_root / entry["path"])
    if spec.get("workflow") and interface_folder is not None:
        snapshot.read(Path(interface_folder) / f"{spec['name']}.md")
    return snapshot


def _capture(generator, base, name):
    with _locks(generator, base):
        if pending_receipt(base.tool_folder).exists():
            raise RuntimeError("An interrupted library publication needs recovery before grading.")
        registry = load_ecosystems(generator.config.ecosystem_config_path)
        if name not in registry:
            raise ValueError(f"Unknown ecosystem {name!r}; --grade requires an existing ecosystem.")
        spec = registry[name]
        if not spec.get("workflow"):
            raise ValueError(f"Ecosystem {name!r} has no workflow guide; --grade only supports workflow ecosystems.")
        members_registry = json.loads(base.environment_config_path.read_text())
        interface_folder = getattr(generator.config, "interface_folder", None)
        snapshot = grade_inputs(
            spec,
            {member: members_registry.get(member) for member in spec["environments"]},
            interface_folder=interface_folder,
        )
        if interface_folder:
            document = snapshot.read(Path(interface_folder) / f"{name}.md")
            if document is not None and document.decode("utf-8").strip() != spec["workflow"]:
                raise ValueError(f"{name}.md differs from the published workflow. Synchronize the design before grading.")
    return snapshot


def matching_grades(config, spec, snapshot_key):
    """Newest matching workflow grade reports first."""
    name = spec["name"]
    root = report_root(config) / "ecosystem" / name
    for path in sorted(root.glob("*/grade.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            report = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        if (isinstance(report, dict) and report.get("ecosystem") == name
                and report.get("assessment") == "workflow_execution"
                and report.get("snapshot_hash") == snapshot_key
                and not any(f.get("code") == "stale_snapshot" for f in report.get("findings", []))):
            yield path, report


def _finding(report, code, owner, message, *, members=(), status="incomplete", route="fresh_audit"):
    report["findings"].append({
        "id": f"F{len(report['findings']) + 1}",
        "code": code,
        "owner": owner,
        "status": status,
        "message": message,
        "members": list(members),
        "reproduced": False,
        "route": route,
    })


def _publish_grade(generator, base, snapshot, report):
    with _locks(generator, base):
        if snapshot.changed(generator, base):
            report["status"] = "incomplete"
            _finding(report, "stale_snapshot", "infrastructure", "Library or shared brief changed during grade.",
                     route="retry_current_snapshot")
            return False
        report["finished_at"] = _now()
        write_ecosystem_json(Path(report["artifact"]), report)
        path = generator.config.ecosystem_config_path
        registry = load_ecosystems(path)
        registry[snapshot.spec["name"]]["workflow_grade"] = {
            "passed": report["status"] == "passed",
            "contract_hash": report["contract_hash"],
            "source_hashes": report["source_hashes"],
            "artifact": report["artifact"],
        }
        save_ecosystems(path, registry)
        return True


async def grade(generator, name):
    if not name:
        raise ValueError("grade requires an existing ecosystem name")
    spec = load_ecosystems(generator.config.ecosystem_config_path).get(name)
    if spec is None:
        raise ValueError(f"Unknown ecosystem {name!r}; --grade requires an existing ecosystem.")
    if not spec.get("workflow"):
        raise ValueError(f"Ecosystem {name!r} has no workflow guide; --grade only supports workflow ecosystems.")
    identifier = uuid4().hex
    artifact = operation_folder(generator.config, "ecosystem", name, identifier) / "grade.json"
    report = {
        "ecosystem": name,
        "operation_id": identifier,
        "artifact": str(artifact),
        "started_at": _now(),
        "status": "incomplete",
        "assessment": "workflow_execution",
        "scope": "Execute the workflow through public member tools and assess every stated requirement.",
        "source_hashes": {},
        "requirements": [],
        "findings": [],
        "warnings": [],
        "rubrics": [],
        "tool_ledger": [],
    }
    base, snapshot = None, None
    try:
        base = generator._env_config()
        snapshot = await settle_commit(_capture, generator, base, name)
        workflow = snapshot.spec["workflow"]
        report["contract_hash"] = ecosystem_fingerprint(snapshot.spec)
        report["snapshot_hash"] = snapshot.grade_key()
        write_ecosystem_json(artifact.parent / "spec.json", snapshot.spec)
        (artifact.parent / "interface.md").write_text(workflow + "\n", encoding="utf-8")

        sources = {}
        for member, entry in snapshot.entries.items():
            if entry is None:
                _finding(report, "missing_member", "member", "Member has not been registered.",
                         members=[member], route="build_missing_member")
                continue
            source = snapshot.files[Path(entry["path"]).resolve()]
            digest = hashlib.sha256(source).hexdigest() if source is not None else None
            if digest is None or digest != entry.get("code_sha256"):
                _finding(report, "source_mismatch", "evidence", "Source is missing or differs from its registry hash.",
                         members=[member], route="restore_publication")
                continue
            report["source_hashes"][member] = digest
            sources[member] = source

        if report["findings"]:
            return report

        with WorkflowRunner(sources) as runtime:
            report["tool_ledger"] = runtime.ledger
            if snapshot.spec.get("initial_time"):
                for member in sources:
                    problem = generator._initial_time_problem(runtime._manager, member, snapshot.spec["initial_time"])
                    if problem:
                        raise ValueError(problem)
            report.update(await assess_workflow(generator, name, workflow, snapshot.spec["environments"], runtime))
        return report
    except asyncio.CancelledError:
        report["status"] = "incomplete"
        _finding(report, "cancelled", "infrastructure", "Grade was cancelled.")
        raise
    except Exception as exc:
        report["status"] = "incomplete"
        _finding(report, "grade_error", "infrastructure", f"{type(exc).__name__}: {exc}", route="retry_grade")
    finally:
        if snapshot is not None and report["status"] in {"passed", "failed"}:
            try:
                await settle_commit(_publish_grade, generator, base, snapshot, report)
            except Exception as exc:
                report["status"] = "incomplete"
                _finding(report, "grade_publication_error", "infrastructure", str(exc), route="retry_grade")
        if report["status"] == "incomplete" or "finished_at" not in report:
            report["finished_at"] = _now()
            write_ecosystem_json(artifact, report)
    return report
