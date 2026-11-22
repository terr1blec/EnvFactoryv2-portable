"""Protect current native ecosystem receipts when a member's source changes."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from copy import copy, deepcopy
from dataclasses import dataclass, fields
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from src.gen.artifacts import operation_folder
from .library import atomic_bytes, json_bytes, library_lock, pending_receipt, settle_commit, sha256_bytes


def _read(path):
    path = Path(path).resolve()
    return path.read_bytes() if path.is_file() else None


def _dependencies(registry, members):
    from src.gen.eco_gen.grade import _brief

    return {name: deepcopy(_brief(spec)) for name, spec in registry.items()
            if set(spec["environments"]) & set(members)}


def _verified(spec, entries):
    from src.gen.eco_gen.registry import handoff_fingerprint

    receipt = spec.get("handoff_validation", {})
    return (receipt.get("passed") is True and receipt.get("contract_hash") == handoff_fingerprint(spec)
            and set(receipt.get("source_hashes", {})) == set(spec["environments"])
            and all(entries.get(name) is None or receipt["source_hashes"][name] == entries[name].get("code_sha256")
                    for name in spec["environments"]))


@contextmanager
def _locks(config):
    from src.gen.eco_gen.registry import ecosystem_lock

    with library_lock(config.tool_folder):
        if Path(config.tool_folder).resolve().parent == Path(config.ecosystem_config_path).resolve().parent:
            yield
        else:
            with ecosystem_lock(config.ecosystem_config_path):
                yield


@dataclass(frozen=True)
class ConsumerSnapshot:
    config: object
    members: tuple[str, ...]
    dependencies: dict
    consumers: dict
    entries: dict
    source_paths: dict[str, Path]
    file_targets: dict[Path, Path]
    files: dict[Path, bytes | None]
    regressions: dict
    replays: dict
    problems: tuple[str, ...]
    excluded_consumers: tuple[str, ...] = ()


def _suites(config, name):
    from src.gen.eco_gen.grade import regression_suite_paths

    return sorted(regression_suite_paths(SimpleNamespace(config=config), name))


def capture_consumers(config, members, *, exclude=()):
    """Freeze every shared promise; exclude only scopes independently audited by the caller."""
    from src.gen.eco_gen.grade import _handoff_reports, regression_requirements
    from src.gen.eco_gen.registry import load_ecosystems, native_handoff_passed, requires_joint_validation

    members = tuple(sorted(set(members)))
    excluded = tuple(sorted(set(exclude)))
    with _locks(config):
        if pending_receipt(config.tool_folder).exists():
            raise ValueError("An interrupted publication needs recovery before consumer capture")
        registry = json.loads(Path(config.environment_config_path).read_text())
        ecosystems = load_ecosystems(config.ecosystem_config_path)
        dependencies = _dependencies(ecosystems, members)
        consumers = {name: ecosystems[name] for name in dependencies if name not in excluded
                     and requires_joint_validation(ecosystems[name])
                     and _verified(ecosystems[name], registry)}
        names = set(members) | {member for spec in consumers.values() for member in spec["environments"]}
        entries = {name: deepcopy(registry.get(name)) for name in names}
        captured, source_paths, file_targets, problems = {}, {}, {}, []
        file_targets.update({Path(path).absolute(): Path(path).resolve() for path in
                             (config.environment_config_path, config.ecosystem_config_path)})
        for name, entry in entries.items():
            source_path = Path(entry["path"]) if entry else Path(config.tool_folder) / f"{name}.py"
            source_paths[name] = source_path.resolve()
            for path in (source_path, Path(config.sketch_folder) / f"{name}.json",
                         Path(config.judge_folder) / f"{name}.json",
                         Path(config.research_folder) / f"{name}.md",
                         Path(config.tool_folder).parent / "evolution" / f"{name}.json"):
                file_targets[path.absolute()] = path.resolve()
                captured[path.resolve()] = _read(path)
            source = captured[source_path.resolve()]
            if entry is not None and (source is None or sha256_bytes(source) != entry.get("code_sha256")):
                problems.append(f"{name}: source does not match its registered hash")
            if entry is None and any(name in spec["environments"] for spec in consumers.values()):
                problems.append(f"{name}: verified consumer has a missing member")
        regressions, replays = {}, {}
        owner = SimpleNamespace(config=config)
        for name, spec in consumers.items():
            for path in _suites(config, name):
                captured[path.resolve()] = _read(path)
            regressions[name] = deepcopy(regression_requirements(owner, name))
            hashes = spec["handoff_validation"]["source_hashes"]
            candidates = _handoff_reports(owner, config, name)
            if artifact := spec["handoff_validation"].get("artifact"):
                candidates.add(Path(artifact))
            for path in sorted(candidates, key=str, reverse=True):
                content = _read(path)
                try:
                    audit = json.loads(content)
                except (TypeError, ValueError):
                    continue
                if (isinstance(audit, dict) and audit.get("source_hashes") == hashes
                        and native_handoff_passed(spec, audit) and audit.get("ledger")):
                    captured[Path(path).resolve()] = content
                    replays[name] = deepcopy(audit["ledger"])
                    break
        return ConsumerSnapshot(copy(config), members, deepcopy(dependencies), deepcopy(consumers), entries,
                                source_paths, file_targets, captured, regressions, replays, tuple(problems),
                                excluded_consumers=excluded)


def _auditor(generator, config, folder):
    """Reuse EcoGen's native driver, not another validation engine or model gate."""
    from src.gen import GenConfig
    from src.gen.eco_gen import EcoGen, EcoGenConfig

    if isinstance(generator, EcoGen):
        auditor = copy(generator)
        auditor.config = copy(generator.config)
    else:
        settings = {field.name: deepcopy(getattr(generator.config, field.name)) for field in fields(GenConfig)}
        settings["agent_settings"] = {}
        auditor = EcoGen.__new__(EcoGen)
        auditor.__dict__.update(generator.__dict__)
        auditor.config = EcoGenConfig(**settings, sketch_folder=config.sketch_folder,
            ecosystem_config_path=config.ecosystem_config_path, enable_envs_extension=False,
            report_folder=folder / "reports")
        # Replay does not need a model or an agent clone. Load only if it diverges.
        auditor.handoff_agent = SimpleNamespace(name="EcosystemHandoffAgent")
    auditor.config.environment_config_path = config.environment_config_path
    auditor.config.sketch_folder = config.sketch_folder
    auditor.config.ecosystem_config_path = config.ecosystem_config_path
    auditor.config.log_folder = folder / "logs"
    return auditor


def _fresh_agent(auditor):
    if not hasattr(auditor.handoff_agent, "clone"):
        from agents import Agent
        from src.gen.eco_gen.prompts import ECOSYSTEM_HANDOFF_PROMPT
        auditor.handoff_agent = Agent(name="EcosystemHandoffAgent",
            model=auditor._load_model(auditor.config.model_alias("ecosystem"), replay_reasoning=False),
            model_settings=auditor.agent_model_settings("ecosystem"), instructions=ECOSYSTEM_HANDOFF_PROMPT)


def _stage(snapshot, replacements, root):
    config = copy(snapshot.config)
    config.tool_folder, config.sketch_folder = root / "tools", root / "sketches"
    config.judge_folder, config.research_folder = root / "judges", root / "research"
    config.environment_config_path = root / "environments.json"
    config.ecosystem_config_path = root / "ecosystems.json"
    entries = deepcopy(snapshot.entries)
    for name, entry in entries.items():
        if entry is None and name not in replacements:
            continue
        original = snapshot.source_paths[name]
        replacement = replacements.get(name)
        source = replacement["source"] if replacement else snapshot.files[original]
        destination = config.tool_folder / f"{name}.py"
        atomic_bytes(destination, source)
        entries[name] = {**(entry or {}), "path": str(destination.resolve()), "code_sha256": sha256_bytes(source)}
        for old, new, key, suffix in ((snapshot.config.sketch_folder, config.sketch_folder, "sketch", ".json"),
                                     (snapshot.config.judge_folder, config.judge_folder, "admission", ".json"),
                                     (snapshot.config.research_folder, config.research_folder, None, ".md")):
            content = (json_bytes(replacement[key]) if replacement and key else
                       snapshot.files[(Path(old) / f"{name}{suffix}").resolve()])
            if content is not None:
                atomic_bytes(new / f"{name}{suffix}", content)
    config.judge_folder.mkdir(parents=True, exist_ok=True)
    config.sketch_folder.mkdir(parents=True, exist_ok=True)
    atomic_bytes(config.environment_config_path, json_bytes({n: e for n, e in entries.items() if e is not None}))
    atomic_bytes(config.ecosystem_config_path, json_bytes(snapshot.consumers))
    return config


async def validate_consumers(generator, snapshot, replacements, folder):
    """Validate exact private candidates against each affected native promise and recovery case."""
    from src.gen.eco_gen.registry import native_handoff_passed
    from src.gen.eco_gen.repair_evidence import regressions_passed, required_cases

    if not set(replacements) <= set(snapshot.members):
        return {"passed": False, "reason": "Consumer capture omitted a changed member", "members": [],
                "consumers": {}, "candidate_hashes": {}, "validated_files": {}}
    changed = {name: replacement for name, replacement in replacements.items()
               if replacement["source"] != snapshot.files.get(snapshot.source_paths[name])}
    result = {"passed": False, "reason": "", "members": sorted(changed), "consumers": {},
              "candidate_hashes": {n: sha256_bytes(r["source"]) for n, r in changed.items()},
              "candidate_sketch_hashes": {n: sha256_bytes(json_bytes(r["sketch"])) for n, r in changed.items()},
              "validated_files": {}}
    for name, replacement in changed.items():
        admission = replacement["admission"]
        if "code_sha256" in admission and admission["code_sha256"] != result["candidate_hashes"][name]:
            result["reason"] = f"{name}: candidate admission does not match its source hash"
            return result
    consumers = {name: spec for name, spec in snapshot.consumers.items()
                 if set(spec["environments"]) & set(changed)}
    if snapshot.problems:
        result["reason"] = "; ".join(snapshot.problems)
        return result
    if not consumers:
        result["passed"] = True
        return result
    folder = Path(folder)
    try:
        config = await settle_commit(_stage, snapshot, changed, folder / "candidate")
        auditor = _auditor(generator, config, folder)
        for name, spec in consumers.items():
            artifacts = folder / name
            artifacts.mkdir(parents=True, exist_ok=True)
            row = result["consumers"][name] = {}
            replay = snapshot.replays.get(name)
            if replay:
                audit = await auditor._operation(auditor.audit_handoffs, spec, config,
                    replay_events=replay, report_path=artifacts / "replay.json")
                row["replay"] = audit
            else:
                audit = None
            if audit is None or audit.get("status") in {"replay_drift", "replay_incomplete"}:
                _fresh_agent(auditor)
                audit = await auditor._operation(auditor.audit_handoffs, spec, config,
                    report_path=artifacts / "handoff.json")
            row["audit"] = audit
            expected = {member: (sha256_bytes(changed[member]["source"]) if member in changed
                                 else snapshot.entries[member]["code_sha256"]) for member in spec["environments"]}
            if not native_handoff_passed(spec, audit) or audit.get("source_hashes") != expected:
                result["incomplete"] = audit.get("status") not in {"defect", "invalid_sources", "blocked"}
                result["reason"] = f"Verified consumer {name} did not pass complete native validation: " + str(
                    audit.get("error") or audit.get("status"))
                return result
            cases = required_cases(spec, snapshot.regressions[name])
            if cases:
                regression = await auditor._operation(auditor.audit_handoffs, spec, config,
                    regression_cases=cases, report_path=artifacts / "regressions.json")
                row["regressions"] = regression
                if not regressions_passed(cases, regression) or regression.get("source_hashes") != expected:
                    result["incomplete"] = regression.get("status") != "defect"
                    result["reason"] = f"Verified consumer {name} did not preserve its published recovery regressions"
                    return result
        result["validated_files"] = {str(path.resolve()): sha256_bytes(path.read_bytes())
            for path in folder.rglob("*") if path.is_file() and path != folder / "validation.json"
            and "logs" not in path.relative_to(folder).parts}
        result["passed"] = True
    except (asyncio.CancelledError, KeyboardInterrupt, SystemExit) as exc:
        result.update(reason=f"Consumer validation interrupted: {type(exc).__name__}: {exc}", incomplete=True)
        raise
    except Exception as exc:
        result.update(reason=f"Consumer validation incomplete: {type(exc).__name__}: {exc}", incomplete=True)
    finally:
        atomic_bytes(folder / "validation.json", json_bytes(result))
    return result


def merge_consumer_receipts(config, snapshot, result, files):
    """Guard and merge inside the library → ecosystem group commit; never publish separately."""
    try:
        return _merge_consumer_receipts(config, snapshot, result, files)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"stale_snapshot: consumer publication refused: {type(exc).__name__}: {exc}"


def _merge_consumer_receipts(config, snapshot, result, files):
    from src.gen.eco_gen.grade import _brief, regression_requirements
    from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, native_handoff_passed, requires_joint_validation
    from src.gen.eco_gen.repair_evidence import regressions_passed, required_cases

    if result.get("passed") is not True:
        return result.get("reason") or "Verified consumer validation did not pass"
    latest = load_ecosystems(config.ecosystem_config_path)
    dependencies = _dependencies(latest, snapshot.members)
    registry = json.loads(Path(config.environment_config_path).read_text())
    if dependencies != snapshot.dependencies:
        return "stale_snapshot: shared ecosystem contract or membership changed during revision"
    consumers = {name: latest[name] for name in dependencies
                 if name not in snapshot.excluded_consumers and requires_joint_validation(latest[name])
                 and _verified(latest[name], registry)}
    if consumers != snapshot.consumers:
        return "stale_snapshot: verified dependent ecosystem receipt changed during revision"
    if any(path.resolve() != target for path, target in snapshot.file_targets.items()):
        return "stale_snapshot: registered consumer source or metadata target changed during revision"
    if (any(registry.get(name) != entry for name, entry in snapshot.entries.items())
            or any(_read(path) != content for path, content in snapshot.files.items())):
        return "stale_snapshot: consumer member source or metadata changed during revision"
    owner = SimpleNamespace(config=snapshot.config)
    if any(regression_requirements(owner, name) != cases for name, cases in snapshot.regressions.items()):
        return "stale_snapshot: published consumer regressions changed during revision"
    evidence = {}
    for path, digest in result.get("validated_files", {}).items():
        content = _read(path)
        if content is None or sha256_bytes(content) != digest:
            return "stale_snapshot: private consumer candidate or evidence changed after validation"
        evidence[str(Path(path).resolve())] = content
    normalized_files = {Path(path).resolve(): value for path, value in files.items()}
    published_members = set()
    for name, entry in snapshot.entries.items():
        path = snapshot.source_paths[name]
        if path in normalized_files and normalized_files[path] != snapshot.files.get(path):
            published_members.add(name)
    if published_members != set(result.get("candidate_hashes", {})):
        return "Consumer validation did not capture every published member change"
    for name, digest in result.get("candidate_hashes", {}).items():
        path = snapshot.source_paths[name]
        if path not in normalized_files or sha256_bytes(normalized_files[path]) != digest:
            return "stale_snapshot: publication differs from the consumer-validated source for " + name
        sketch = normalized_files.get((Path(config.sketch_folder) / f"{name}.json").resolve())
        if sketch is None or sha256_bytes(json_bytes(json.loads(sketch))) != result["candidate_sketch_hashes"][name]:
            return "stale_snapshot: publication differs from the consumer-validated catalog for " + name
    expected_consumers = {name for name, spec in snapshot.consumers.items()
                          if set(spec["environments"]) & set(result.get("members", []))}
    if set(result.get("consumers", {})) != expected_consumers:
        return "Verified consumer validation omitted a dependent scope"
    updates = {}
    for name, row in result["consumers"].items():
        artifact = str(Path(row["audit"]["artifact"]).resolve())
        if artifact not in evidence:
            return "Verified consumer native evidence was not captured: " + name
        audit = json.loads(evidence[artifact])
        spec = snapshot.consumers[name]
        expected = {member: result["candidate_hashes"].get(member, snapshot.entries[member]["code_sha256"])
                    for member in spec["environments"]}
        if not native_handoff_passed(spec, audit) or audit.get("source_hashes") != expected:
            return "Verified consumer lacks complete source-bound native proof: " + name
        history = snapshot.regressions[name]
        cases = required_cases(spec, history)
        if cases:
            regression_artifact = str(Path(row.get("regressions", {}).get("artifact", "")).resolve())
            if regression_artifact not in evidence:
                return "Verified consumer recovery evidence was not captured: " + name
            regression = json.loads(evidence[regression_artifact])
            if not regressions_passed(cases, regression) or regression.get("source_hashes") != expected:
                return "Verified consumer recovery evidence did not pass: " + name
        identifier = uuid4().hex
        destination = operation_folder(snapshot.config, "ecosystem", name, identifier)
        audit_path = destination / "handoff.json"
        updates[audit_path] = json_bytes(audit)
        if history:
            updates[destination / "regression_suite.json"] = json_bytes({
                "published": True, "ecosystem": name, "source_hashes": expected, "cases": history})
        receipt = {"passed": True, "contract_hash": handoff_fingerprint(spec), "source_hashes": expected,
                   "artifact": str(audit_path.resolve())}
        latest[name]["handoff_validation"] = receipt
        updates[destination / "consumer.json"] = json_bytes({"published": True, "ecosystem": name,
            "source_hashes": expected, "handoff_validation": receipt, "validation": row})
    if updates:
        destination = Path(config.ecosystem_config_path).resolve()
        # A repair may already have staged its own changed definition in the same transaction.
        if destination in normalized_files:
            staged = json.loads(normalized_files[destination])
            for name in result["consumers"]:
                if name not in staged or _brief({**staged[name], "name": name}) != snapshot.dependencies[name]:
                    return "Consumer publication cannot silently change a verified dependent contract: " + name
                staged[name]["handoff_validation"] = latest[name]["handoff_validation"]
            updates[destination] = json_bytes(staged)
        else:
            updates[destination] = json_bytes(latest)
        files.update(updates)
    return ""
