"""Read committed, frozen task bundles without loading their environments."""
from __future__ import annotations

import ast
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
import inspect
import json
from pathlib import Path
import re

from src.data.task_bundle import STATUS, assessment_verdict
from src.gen.grade_gen import helpers as _grade_helpers
from src.rewards.grade_runtime import GRADE_TIMEOUT, _HOST_END, compile_grade_fcn
from src.utils.diff import diff_dict
from src.utils.hashing import sha256_json
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


@dataclass(frozen=True)
class TaskPhase:
    lifecycle_id: str
    phase: str
    folder: Path
    prior_phases: tuple[str, ...]
    selected: bool = True
    mirror_folders: tuple[Path, ...] = ()


@dataclass(frozen=True)
class RejectedBundle:
    path: Path
    reason: str
    lifecycle_id: str | None = None
    phase: str | None = None


_REQUIRED = ("task.md", "reward.py", "task.json", "state.json")
_HISTORY_REQUIRED = ("task.md", "task.json", "state.json")
_COLLECTION_LIMIT = 12
_TEXT_LIMIT = 2000
_LIVE_WRITER_MAX_AGE_SECONDS = 7200
_DEFAULT_QUARANTINE = Path(__file__).with_name("quarantine.json")

# ``GradeGen`` injects this marker and the current, verbatim helpers module before
# the frozen contract literals.  Keep the digest as a guard: a source that merely
# imitates the marker must not have arbitrary task code hidden from the judge.
_HOST_START = "# --- Host-provided helpers and frozen checks (injected; do not edit) ---"
try:
    _HOST_HELPERS_SHA256 = hashlib.sha256(inspect.getsource(_grade_helpers).encode("utf-8")).hexdigest()
except (OSError, TypeError):
    _HOST_HELPERS_SHA256 = ""
_KNOWN_HOST_HELPERS_SHA256 = frozenset(
    digest for digest in (
        "002d4395c84932fe580e3a760f0da1f8ac2a89892334d10f636280c8d5e61d42",
        _HOST_HELPERS_SHA256,
    ) if digest
)
_HOST_HELPER_SUMMARY = """# Standard host helper implementations summarized for review:
# calls() defaults to successful events in order. table() attaches @record claims.
# _gg_evaluate requires all assertions of the primary or first passing any_of branch.
# rows_equal compares unordered multisets on named fields; rows_include allows extra rows.
# Field predicates replace equality; otherwise JSON lists are ordered, finite numbers and
# aware ISO instants compare by value. @record-only rows are claims, not business facts.
# With non-None _gg_drift (INCLUDING empty dict _gg_drift = {}), unclaimed record additions,
# updates or deletions fail collateral (reward 0.0) except opening drift and volatile bookkeeping;
# ONLY _gg_drift = None disables collateral. Claims can be scoped to fields and ops.
"""

_DATE_RE = re.compile(r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}(?:[tT ]\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?\b")
_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_CODE_ID_RE = re.compile(r"\b[A-Za-z]{1,6}[-_]\d[\w-]*\b|\b\d+[A-Za-z_-]+\w*\b")
_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_WORD_RE = re.compile(r"[a-z<>]+")
_IDENT_TOKEN_RE = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9_.:/-]{2,63}\b")
_STEP_MARKER_RE = re.compile(
    r"(?:^\s*(?:\d+[.)]|[-*])\s+\b(?:call|use|run|update|create|set|post|delete|submit|fetch|check|verify)\b)"
    r"|(?:\b(?:first|second|third|next|then|after that|finally)\s*,?\s+(?:please\s+)?(?:call|use|update|create|set|post|submit|mark|record)\b)",
    re.IGNORECASE | re.MULTILINE,
)

REWARD_CONTRACT = {
    "constraints_ok": "all(CONSTRAINTS pass) and (COLLATERAL passes when defined)",
    "dense_rl_reward": (
        "passed_subgoals / len(SUBGOALS) if constraints_ok else 0.0; SUBGOALS must be nonempty. "
        "When the host freezes _gg_delivery before its host-definition marker, its passed answer-facts "
        "check adds one reward unit: (passed_subgoals + delivery_passed) / (len(SUBGOALS) + 1)."
    ),
    "binary_success": "constraints_ok and all(SUBGOALS pass) and (host answer-facts delivery passes when defined)",
    "trajectory_input": (
        "Host GradeFCN executes CONSTRAINTS, SUBGOALS, and optional COLLATERAL on normalized tool calls "
        "{call_id, name, arguments, result, ok} (final_reply excluded by default from generated checks); "
        "host _gg_delivery reads the actual closing reply separately when frozen in reward_source. "
        "Inline host wrapper definitions are optional and never required in reward_source."
    ),
}


def _json(path: Path) -> dict:
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def _component(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or value in {".", ".."} or "/" in value or "\\" in value:
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def _live_writer(folder: Path, *, max_age_seconds: int = _LIVE_WRITER_MAX_AGE_SECONDS) -> bool:
    """True only when status.json marks an actively running writer with a fresh heartbeat."""
    status_path = folder / STATUS
    if not status_path.is_file():
        return False
    try:
        record = json.loads(status_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(record, dict) or record.get("outcome") != "running":
        return False
    updated_raw = record.get("updated_at")
    if not isinstance(updated_raw, str) or not updated_raw.strip():
        return False
    try:
        updated = datetime.fromisoformat(updated_raw.replace("Z", "+00:00"))
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - updated).total_seconds()
        return 0 <= age <= max_age_seconds
    except ValueError:
        return False


def _committed(root: Path) -> tuple[dict, list[list[str]]]:
    header = _json(root / "lifecycle.json")
    _component(header.get("id"), "lifecycle id")
    chains = []
    seen = set()
    scenarios = header.get("scenarios", [])
    if not isinstance(scenarios, list) or any(not isinstance(scenario, dict) for scenario in scenarios):
        raise ValueError("Committed scenarios must be a list of objects")
    for scenario in scenarios:
        chain = scenario.get("turns", [])
        if not isinstance(chain, list):
            raise ValueError("Committed scenario turns must be a list")
        for name in chain:
            if not isinstance(name, str) or not re.fullmatch(r"phase_\d+", name) or name in seen:
                raise ValueError(f"Invalid or repeated committed phase: {name!r}")
            seen.add(name)
        chains.append(chain)
    return header, chains


def _sources(root: Path, header: dict) -> dict[str, bytes]:
    sources = {}
    bindings = header.get("environment_bindings")
    if not isinstance(bindings, dict) or not bindings:
        raise ValueError("Missing frozen environment_bindings")
    frozen = (root / "envs").resolve()
    for env, binding in sorted(bindings.items()):
        _component(env, "environment name")
        if not isinstance(binding, dict) or not isinstance(binding.get("path"), str):
            raise ValueError(f"Invalid environment binding: {env}")
        relative = Path(binding["path"])
        path = (root / relative).resolve()
        if relative.is_absolute() or not path.is_relative_to(frozen):
            raise ValueError(f"Snapshot escapes frozen envs/: {env}")
        source = path.read_bytes()
        expected = binding.get("sha256")
        if not isinstance(expected, str) or len(expected) != 64:
            raise ValueError(f"Missing frozen snapshot checksum: {env}")
        if hashlib.sha256(source).hexdigest() != expected:
            raise ValueError(f"Frozen snapshot hash mismatch: {env}")
        sources[env] = source
    return sources


def _files(phase: TaskPhase, *, diagnostics: bool, require_reward: bool = True) -> dict[str, bytes]:
    root = phase.folder.parent
    header = _json(root / "lifecycle.json")
    files = {"lifecycle.json": (root / "lifecycle.json").read_bytes()}
    for env, source in _sources(root, header).items():
        files[f"envs/{env}.py"] = source
    for name in (*phase.prior_phases, phase.phase):
        folder = root / name
        required = _REQUIRED if (name == phase.phase and (require_reward or (folder / "reward.py").is_file())) else _HISTORY_REQUIRED
        for filename in required:
            files[f"{name}/{filename}"] = (folder / filename).read_bytes()
        if diagnostics and (folder / "construction.json").is_file():
            files[f"{name}/construction.json"] = (folder / "construction.json").read_bytes()
    return files


def _hash(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name, content in sorted(files.items()):
        label = name.encode("utf-8")
        digest.update(len(label).to_bytes(8, "big"))
        digest.update(label)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def phase_input_sha256(phase_folder: str | Path) -> str | None:
    """Compute the frozen input_sha256 for a committed phase folder (ignores grade.json and eval/)."""
    folder = Path(phase_folder).resolve()
    root = folder.parent
    if not (root / "lifecycle.json").is_file():
        return None
    try:
        header, chains = _committed(root)
        chain = next((c for c in chains if folder.name in c), None)
        if chain is None:
            return None
        prior = tuple(chain[: chain.index(folder.name)])
        tp = TaskPhase(header["id"], folder.name, folder, prior)
        return _hash(_files(tp, diagnostics=True))
    except (OSError, ValueError, KeyError):
        return None


def _validate_phase_files(folder: Path, lifecycle_id: str, previous: str | None) -> None:
    """Fast structural check on task.json and state.json existence without decoding huge state blobs."""
    task = _json(folder / "task.json")
    if (task.get("task_id") != lifecycle_id or task.get("phase") != folder.name
            or task.get("previous_phase") != previous):
        raise ValueError(f"Phase identity or prior chain mismatch: {folder}")
    best = task.get("best_task")
    if not isinstance(best, dict):
        raise ValueError(f"Missing selected best_task: {folder}")
    reference = best.get("reference")
    if not isinstance(reference, dict) or not isinstance(reference.get("trajectory"), list):
        raise ValueError(f"Missing reference trajectory: {folder}")
    if not (folder / "state.json").is_file() or (folder / "state.json").stat().st_size < 2:
        raise ValueError(f"Missing initial/reference final state: {folder}")


def _core_fingerprint(phase: TaskPhase) -> str:
    """Hash canonical core inputs (ignoring optional judge_config/current_turn or construction trimming)."""
    root = phase.folder.parent
    header = _json(root / "lifecycle.json")
    sources = _sources(root, header)
    # Copy equivalence is not an admission/cache identity: only known export metadata may differ.
    core_header = {key: value for key, value in header.items() if key not in {"judge_config", "current_turn"}}
    files = {"lifecycle.json": sha256_json(core_header).encode("utf-8")}
    files.update({f"envs/{env}.py": source for env, source in sources.items()})
    for name in (*phase.prior_phases, phase.phase):
        folder = root / name
        for filename in _HISTORY_REQUIRED:
            files[f"{name}/{filename}"] = (folder / filename).read_bytes()
    return _hash(files)


def _optional_copy_fingerprints(phase: TaskPhase) -> dict[str, object]:
    """Compare present grading inputs while allowing copies to omit diagnostics or rewards."""
    fingerprints: dict[str, object] = {}
    reward = phase.folder / "reward.py"
    if reward.is_file():
        fingerprints["reward.py"] = hashlib.sha256(reward.read_bytes()).hexdigest()
    for name in (*phase.prior_phases, phase.phase):
        diagnostics = phase.folder.parent / name / "construction.json"
        if diagnostics.is_file():
            construction = _json(diagnostics).get("construction")
            if isinstance(construction, dict) and construction:
                fingerprints[f"{name}/construction.json"] = {
                    k: sha256_json(v) for k, v in construction.items()
                }
            elif construction:
                fingerprints[f"{name}/construction.json"] = sha256_json(construction)
    return fingerprints


def _merge_optional_artifact(
    known_optional: dict[str, object],
    name: str,
    digest: object,
    key: tuple[str, str],
) -> None:
    if name not in known_optional:
        known_optional[name] = digest
        return
    prev = known_optional[name]
    if prev == digest:
        return
    if name.endswith("/construction.json") and isinstance(prev, dict) and isinstance(digest, dict):
        is_sub = all(prev.get(k) == h for k, h in digest.items())
        is_sup = all(digest.get(k) == h for k, h in prev.items())
        if is_sub or is_sup:
            if is_sup:
                known_optional[name] = digest
            return
    raise ValueError(f"Conflicting {name} artifacts for {key[0]}/{key[1]}")


def _candidate_rank(item: TaskPhase) -> tuple:
    root = item.folder.parent
    has_reward = (item.folder / "reward.py").is_file()
    trustworthy = False
    if has_reward:
        try:
            trustworthy = (_json(item.folder / "task.json").get("best_task") or {}).get("grade_trustworthy") is True
        except (OSError, ValueError):
            pass
    synth_copy = any(part.endswith("_grade_inputs") for part in root.parts)
    const_bytes = sum(
        (root / name / "construction.json").stat().st_size
        for name in (item.phase, *item.prior_phases)
        if (root / name / "construction.json").is_file()
    )
    full = tuple(
        (root / name / "construction.json").is_file()
        for name in (item.phase, *item.prior_phases)
    )
    construction_keys = sum(
        len(_json(root / name / "construction.json").get("construction") or {})
        for name in (item.phase, *item.prior_phases)
        if (root / name / "construction.json").is_file()
    )
    return (int(synth_copy), -int(has_reward and trustworthy), -int(has_reward),
            tuple(not present for present in full), -construction_keys, -const_bytes, str(item.folder))


def scan_task_phases(
    paths: list[str | Path],
    *,
    rejected_bundles: list[RejectedBundle] | None = None,
) -> list[TaskPhase]:
    """Scan roots/batches/cohorts or a committed phase, adding its ancestors.

    Conflicting copies fail explicitly: present rewards and selected construction
    evidence must agree. Minimal copies may omit these inputs; fuller copies win.
    Up to three container levels are inspected (e.g. ToolAgent-data/tasks/<cohort>/<task>).
    Malformed legacy bundles discovered under container directories are rejected and
    recorded in ``rejected_bundles`` when supplied; direct malformed targets raise.
    """
    if not paths:
        raise ValueError("At least one task input is required")
    candidates = []
    multi_root = len(paths) > 1

    def reject_discovered(bundle_path: Path, exc: Exception) -> None:
        if rejected_bundles is not None:
            lid = None
            try:
                raw_id = json.loads((bundle_path / "lifecycle.json").read_bytes()).get("id")
                if isinstance(raw_id, str) and raw_id:
                    lid = raw_id
            except Exception:
                pass
            rejected_bundles.append(RejectedBundle(bundle_path.resolve(), f"{type(exc).__name__}: {exc}", lifecycle_id=lid))

    def validate_discovered_bundle(bundle: Path) -> tuple[dict, list[list[str]]] | None:
        try:
            header, chains = _committed(bundle)
            if not any(chains):
                return None
            bindings = header.get("environment_bindings")
            if not isinstance(bindings, dict) or not bindings:
                raise ValueError("Missing frozen environment_bindings")
            frozen = (bundle / "envs").resolve()
            for env, binding in bindings.items():
                _component(env, "environment name")
                if not isinstance(binding, dict) or not isinstance(binding.get("path"), str):
                    raise ValueError(f"Invalid environment binding: {env}")
                rel = Path(binding["path"])
                resolved_env = (bundle / rel).resolve()
                if rel.is_absolute() or not resolved_env.is_relative_to(frozen) or not resolved_env.is_file():
                    raise ValueError(f"Missing or escaping frozen snapshot: {env}")
                expected = binding.get("sha256")
                if not isinstance(expected, str) or len(expected) != 64:
                    raise ValueError(f"Missing frozen snapshot checksum: {env}")
            for chain in chains:
                for idx, name in enumerate(chain):
                    pdir = (bundle / name).resolve()
                    if pdir.parent != bundle.resolve():
                        raise ValueError(f"Escaping committed phase: {bundle / name}")
                    for req in _HISTORY_REQUIRED:
                        if not (pdir / req).is_file():
                            raise FileNotFoundError(f"Missing {name}/{req}")
                    _validate_phase_files(pdir, header["id"], chain[idx - 1] if idx else None)
            return header, chains
        except (OSError, ValueError, KeyError) as exc:
            reject_discovered(bundle, exc)
            return None

    def lifecycle(root: Path, selected_phase: str | None = None, *, validated: tuple[dict, list[list[str]]] | None = None) -> None:
        header, chains = validated if validated is not None else _committed(root)
        found = False
        for chain in chains:
            if selected_phase is not None and selected_phase not in chain:
                continue
            chosen = chain if selected_phase is None else chain[:chain.index(selected_phase) + 1]
            for index, name in enumerate(chosen):
                folder = (root / name).resolve()
                if folder.parent != root.resolve():
                    raise ValueError(f"Escaping committed phase: {root / name}")
                candidates.append(TaskPhase(header["id"], name, folder, tuple(chain[:index]),
                                            selected_phase is None or name == selected_phase))
                found = True
        if not found:
            raise ValueError(f"No selected committed phases: {root}")

    def container(path: Path, depth: int, *, direct: bool = False) -> None:
        if (path / "lifecycle.json").is_file():
            if not direct and _live_writer(path):
                return
            if direct:
                lifecycle(path)
            elif (validated := validate_discovered_bundle(path)) is not None:
                lifecycle(path, validated=validated)
            return
        if depth == 0:
            return
        for child in sorted(path.iterdir(), key=lambda item: item.name):
            if child.name.startswith(("_", ".")) or not child.is_dir():
                continue
            if (child / "lifecycle.json").is_file():
                if _live_writer(child):
                    continue
                if (validated := validate_discovered_bundle(child.resolve())) is not None:
                    lifecycle(child.resolve(), validated=validated)
            else:
                container(child, depth - 1)

    first_resolved: Path | None = None
    for value in paths:
        if not str(value).strip():
            raise ValueError("Empty task input")
        raw_path = Path(value).expanduser().resolve(strict=True)
        if first_resolved is None:
            first_resolved = raw_path
        was_file = raw_path.is_file()
        path = raw_path
        if was_file:
            if path.name not in {"lifecycle.json", "task.json"}:
                raise ValueError(f"Not a lifecycle.json or task.json: {path}")
            path = path.parent
        if not path.is_dir():
            raise ValueError(f"Not a task directory: {path}")
        is_phase = re.fullmatch(r"phase_\d+", path.name) is not None and (path.parent / "lifecycle.json").is_file()
        is_direct_target = was_file or (path / "lifecycle.json").is_file() or is_phase
        before = len(candidates)
        if is_phase:
            lifecycle(path.parent, path.name)
        else:
            container(path, 3, direct=is_direct_target)
        if len(candidates) == before and (is_direct_target or not multi_root):
            raise ValueError(f"No committed task phases: {path}")
    if not candidates:
        raise ValueError(f"No committed task phases: {first_resolved}")

    unique: dict[tuple[str, str], TaskPhase] = {}
    fingerprints: dict[tuple[str, str], str] = {}
    optional_fingerprints: dict[tuple[str, str], dict[str, object]] = {}
    mirrors_by_key: dict[tuple[str, str], set[Path]] = {}
    for phase in candidates:
        key = (phase.lifecycle_id, phase.phase)
        mirrors_by_key.setdefault(key, set()).add(phase.folder)
        if key in unique:
            old = unique[key]
            if old.prior_phases != phase.prior_phases:
                raise ValueError(f"Conflicting prior chain for {key[0]}/{key[1]}")
            if old.folder != phase.folder:
                if key not in fingerprints:
                    fingerprints[key] = _core_fingerprint(old)
                if fingerprints[key] != _core_fingerprint(phase):
                    raise ValueError(f"Conflicting core artifacts for {key[0]}/{key[1]}")
                known_optional = optional_fingerprints.setdefault(key, {})
                for copy in (old, phase):
                    for name, digest in _optional_copy_fingerprints(copy).items():
                        _merge_optional_artifact(known_optional, name, digest, key)
            unique[key] = replace(min((old, phase), key=_candidate_rank), selected=old.selected or phase.selected)
        else:
            unique[key] = phase
    result = [
        replace(
            phase,
            mirror_folders=tuple(sorted((mirrors_by_key[key] - {phase.folder}), key=str)),
        )
        for key, phase in unique.items()
    ]
    return sorted(result, key=lambda item: (item.lifecycle_id, len(item.prior_phases), item.phase))


def _collect_scalar_tokens(value, out: set[str]) -> None:
    if isinstance(value, str):
        stripped = value.strip()
        if 2 <= len(stripped) <= 64 and "\n" not in stripped:
            out.add(stripped)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        text = str(value)
        if len(text) >= 2:
            out.add(text)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_scalar_tokens(item, out)
    elif isinstance(value, list):
        for item in value[:40]:
            _collect_scalar_tokens(item, out)


def _relevant_tokens(request: str, trajectory: list[dict], state_changes: list[str]) -> tuple[str, ...]:
    tokens: set[str] = set()
    for match in _IDENT_TOKEN_RE.findall(request):
        if any(ch.isdigit() or ch in "_-:/." for ch in match) or match[:1].isupper():
            tokens.add(match)
    for event in trajectory:
        _collect_scalar_tokens(event.get("arguments"), tokens)
    for line in state_changes[:80]:
        for match in _IDENT_TOKEN_RE.findall(line):
            if len(match) >= 2:
                tokens.add(match)
    return tuple(sorted(tokens, key=lambda item: (-len(item), item))[:100])


def _matches_relevant(value, relevant_tokens: tuple[str, ...]) -> bool:
    if not relevant_tokens:
        return False
    try:
        rendered = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:
        rendered = str(value)
    return any(tok in rendered for tok in relevant_tokens)


def _compact(value, *, relevant_tokens: tuple[str, ...] = ()):
    """Summarize evidence, recording every omitted collection item or character."""
    if isinstance(value, dict):
        items = list(value.items())
        if len(items) > _COLLECTION_LIMIT and all(isinstance(item, dict) for _, item in items):
            if relevant_tokens:
                key_matched, val_matched, other = [], [], []
                for pair in items:
                    if str(pair[0]) in relevant_tokens:
                        key_matched.append(pair)
                    elif _matches_relevant(pair[1], relevant_tokens):
                        val_matched.append(pair)
                    else:
                        other.append(pair)
                chosen = (key_matched + val_matched + other)[:_COLLECTION_LIMIT]
            else:
                chosen = items[:_COLLECTION_LIMIT]
            return {"items": {key: _compact(item, relevant_tokens=relevant_tokens) for key, item in chosen},
                    "omitted_count": len(items) - _COLLECTION_LIMIT,
                    "summary_kind": "mapping_sample_not_exhaustive"}
        return {key: _compact(item, relevant_tokens=relevant_tokens) for key, item in items}
    if isinstance(value, list):
        if len(value) > _COLLECTION_LIMIT:
            if relevant_tokens:
                matched_items, other_items = [], []
                for item in value:
                    (matched_items if _matches_relevant(item, relevant_tokens) else other_items).append(item)
                chosen_list = (matched_items + other_items)[:_COLLECTION_LIMIT]
            else:
                chosen_list = value[:_COLLECTION_LIMIT]
            rendered = [_compact(item, relevant_tokens=relevant_tokens) for item in chosen_list]
            return {"items": rendered, "omitted_count": len(value) - _COLLECTION_LIMIT,
                    "summary_kind": "list_sample_not_exhaustive"}
        return [_compact(item, relevant_tokens=relevant_tokens) for item in value]
    if isinstance(value, str) and len(value) > _TEXT_LIMIT:
        return {"text": value[:_TEXT_LIMIT], "omitted_characters": len(value) - _TEXT_LIMIT,
                "summary_kind": "text_prefix_not_exhaustive"}
    return value


def _trace(trajectory: list) -> list[dict]:
    result = []
    for event in normalize_trajectory(trajectory):
        value = event["result"]
        if event["name"] == FINAL_REPLY:
            result.append(event)
            continue
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                pass
        result.append({**event, "result": _compact(value)})
    return result


def _state_view(state, *, relevant_tokens: tuple[str, ...] = ()):
    # Environment and collection names are never sampled away, only collection contents.
    return {
        env: {key: _compact(value, relevant_tokens=relevant_tokens) for key, value in payload.items()}
        if isinstance(payload, dict) else _compact(payload, relevant_tokens=relevant_tokens)
        for env, payload in state.items()
    }


def _public_tools(env: str, source: bytes) -> dict:
    tree = ast.parse(source.decode("utf-8"))
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    assignments = {}
    decorators = {"tool"}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            decorators.update(alias.asname or alias.name for alias in node.names if alias.name == "tool")
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and node.value is not None:
                    assignments[target.id] = node.value
    # Resolve local tool-registration wrappers without executing frozen modules.
    changed = True
    while changed:
        changed = False
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.args.args:
                continue
            parameter = node.args.args[0].arg
            for statement in node.body:
                value = statement.value if isinstance(statement, ast.Return) else None
                if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                        and value.func.id in decorators and node.name not in decorators
                        and any(isinstance(item, ast.Name) and item.id == parameter for item in ast.walk(value))):
                    decorators.add(node.name)
                    changed = True
    target = assignments.get("TOOL_CLASS")
    visited = set()
    while isinstance(target, ast.Name) and target.id not in classes and target.id not in visited:
        visited.add(target.id)
        target = assignments.get(target.id)
    class_name = target.id if isinstance(target, ast.Name) else target.value if isinstance(target, ast.Constant) else None
    if class_name not in classes:
        raise ValueError(f"Cannot resolve frozen TOOL_CLASS: {env}")

    def methods(name: str, stack: tuple[str, ...] = ()) -> dict:
        if name in stack:
            raise ValueError(f"Cyclic frozen class inheritance: {env}")
        cls = classes[name]
        result = {}
        for base in reversed(cls.bases):
            if isinstance(base, ast.Name) and base.id in classes:
                result.update(methods(base.id, (*stack, name)))
        for node in cls.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                result[node.name] = node
        return result

    tools = []
    used_aliases = set()
    for name, node in sorted(methods(class_name).items()):
        marks = {item.id if isinstance(item, ast.Name) else item.attr if isinstance(item, ast.Attribute) else ""
                 for item in node.decorator_list}
        if not marks.intersection(decorators) or "staticmethod" in marks:
            continue
        arguments = ast.parse(f"def f({ast.unparse(node.args)}): pass").body[0].args
        positional = arguments.posonlyargs or arguments.args
        if positional:
            positional.pop(0)
        signature = f"({ast.unparse(arguments)})"
        if node.returns:
            signature += f" -> {ast.unparse(node.returns)}"
        annotations = [item.annotation for item in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
                       if item.annotation is not None]
        annotations += [item.annotation for item in (node.args.vararg, node.args.kwarg)
                        if item is not None and item.annotation is not None]
        if node.returns:
            annotations.append(node.returns)
        for annotation in annotations:
            used_aliases.update(item.id for item in ast.walk(annotation) if isinstance(item, ast.Name))
            if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
                used_aliases.update(re.findall(r"\b[A-Za-z_]\w*\b", annotation.value))
        prefix = env.lower() + "_"
        tools.append({"name": name if name.lower().startswith(prefix) else prefix + name,
                      "signature": signature, "docstring": ast.get_docstring(node, clean=False) or ""})
    aliases = {}
    pending = used_aliases.intersection(assignments) - {"TOOL_CLASS"}
    while pending:
        name = pending.pop()
        if name in aliases:
            continue
        aliases[name] = ast.unparse(assignments[name])
        pending.update({item.id for item in ast.walk(assignments[name]) if isinstance(item, ast.Name)}
                       .intersection(assignments) - set(aliases) - {"TOOL_CLASS"})
    return {"environment": env, "annotation_aliases": dict(sorted(aliases.items())), "tools": tools}


def _phase_data(folder: Path, lifecycle_id: str, previous: str | None) -> tuple[dict, dict, dict, list]:
    task, state = _json(folder / "task.json"), _json(folder / "state.json")
    if (task.get("task_id") != lifecycle_id or task.get("phase") != folder.name
            or task.get("previous_phase") != previous):
        raise ValueError(f"Phase identity or prior chain mismatch: {folder}")
    best = task.get("best_task")
    if not isinstance(best, dict):
        raise ValueError(f"Missing selected best_task: {folder}")
    reference = best.get("reference")
    if not isinstance(reference, dict) or not isinstance(reference.get("trajectory"), list):
        raise ValueError(f"Missing reference trajectory: {folder}")
    initial = state.get("init_state")
    final = reference.get("final_state", state.get("final_state"))
    if not isinstance(initial, dict) or not isinstance(final, dict):
        raise ValueError(f"Missing initial/reference final state: {folder}")
    return task, initial, final, reference["trajectory"]


def _load_quarantine(quarantine_path: str | Path | None = None) -> tuple[dict[str, str], dict[str, str]]:
    path = Path(quarantine_path) if quarantine_path is not None else _DEFAULT_QUARANTINE
    if not path.is_file():
        return {}, {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    sources = {
        item["grade_fcn_sha256"]: str(item.get("finding") or "quarantined_source")
        for item in data.get("sources") or []
        if isinstance(item, dict) and isinstance(item.get("grade_fcn_sha256"), str)
    }
    references = {
        item["reference_sha256"]: str(item.get("finding") or "quarantined_reference")
        for item in data.get("references") or []
        if isinstance(item, dict) and isinstance(item.get("reference_sha256"), str)
    }
    return sources, references


def _reference_sha256(reference: dict) -> str:
    return sha256_json({key: reference.get(key) for key in ("trajectory", "final_state")})


def _compact_reward_source(source: str) -> str:
    """Summarize only recognized GradeGen boilerplate, never the frozen checks inside the markers."""
    head, marker, tail = source.partition(_HOST_START + "\n")
    if not marker or (head and not head.endswith("\n")) or source.count(_HOST_START) != 1:
        return source
    helper, separator, checks = tail.partition("\nCONSTRAINTS = ")
    if not separator or "\nSUBGOALS = " not in checks or f"\n{_HOST_END}\n" not in checks:
        return source
    if hashlib.sha256(helper.encode("utf-8")).hexdigest() not in _KNOWN_HOST_HELPERS_SHA256:
        return source
    return head + marker + _HOST_HELPER_SUMMARY + separator + checks


def _canonical_query_tokens(query: str) -> list[str]:
    lowered = _DATE_RE.sub(" <date> ", query.lower())
    lowered = _UUID_RE.sub(" <id> ", lowered)
    lowered = _CODE_ID_RE.sub(" <id> ", lowered)
    lowered = _NUM_RE.sub(" <num> ", lowered)
    return [tok for tok in _WORD_RE.findall(lowered) if len(tok) > 1]


def _query_diversity_signatures(query: str) -> tuple[str, list[str]]:
    tokens = _canonical_query_tokens(query)
    canonical = " ".join(tokens)
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
    if len(tokens) < 3:
        shingles = [hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]] if canonical else []
        return fingerprint, shingles
    grams = {
        hashlib.sha256(" ".join(tokens[idx:idx + 3]).encode("utf-8")).hexdigest()[:12]
        for idx in range(len(tokens) - 2)
    }
    return fingerprint, sorted(grams)[:96]


def _extract_authoring_diagnostics(construction: dict, *, grade_sha: str) -> dict:
    verdict = assessment_verdict(construction)
    qual = construction.get("qualification") or {}
    qual_status = qual.get("status") if isinstance(qual, dict) else None
    qual_sha = qual.get("grade_fcn_sha256") if isinstance(qual, dict) else None
    stale_qual = bool(isinstance(qual_sha, str) and qual_sha and qual_sha != grade_sha)

    review_items = (((construction.get("judges") or {}).get("review") or {}).get("items") or {})
    leaked_levers = []
    for item in review_items.get("levers") or []:
        if isinstance(item, dict) and isinstance(item.get("leak"), str) and item["leak"].strip():
            lever = str(item.get("lever") or "lever")
            leaked_levers.append(f"{lever}: {item['leak'].strip()[:200]}")

    evidence = construction.get("evidence") or {}
    cases = construction.get("cases") if isinstance(construction.get("cases"), list) else (
        evidence.get("cases") if isinstance(evidence, dict) else None
    )
    audit_cases = construction.get("audit_cases") if isinstance(construction.get("audit_cases"), list) else (
        evidence.get("audit_cases") if isinstance(evidence, dict) else None
    )

    out = {}
    if verdict:
        out["assessment_verdict"] = verdict
    if qual_status:
        out["qualification_status"] = qual_status
    if stale_qual:
        out["stale_qualification_sha256"] = True
    if leaked_levers:
        out["lever_leaks"] = leaked_levers[:8]
    if isinstance(cases, list):
        out["contrast_case_count"] = len(cases)
    if isinstance(audit_cases, list):
        out["audit_case_count"] = len(audit_cases)
    if isinstance(review_items.get("quality"), dict):
        out["authoring_review_quality"] = review_items["quality"]
    return out


def build_judge_packet(phase: TaskPhase, *, quarantine_path: str | Path | None = None) -> dict:
    """Build task-only evidence and run deterministic grader/quarantine checks.

    This executes reward.py under the existing runtime deadline, never frozen
    environment source. Summaries are intentionally non-exhaustive; changes,
    requests, call arguments and task-specific grader source are retained verbatim.
    """
    root = phase.folder.parent
    header, chains = _committed(root)
    if header["id"] != phase.lifecycle_id:
        raise ValueError("TaskPhase lifecycle identity mismatch")
    chain = next((chain for chain in chains if phase.phase in chain), None)
    if chain is None or tuple(chain[:chain.index(phase.phase)]) != phase.prior_phases:
        raise ValueError("TaskPhase is not the committed prior chain")
    files = _files(phase, diagnostics=True)
    task, initial, final, trajectory = _phase_data(
        phase.folder, phase.lifecycle_id, phase.prior_phases[-1] if phase.prior_phases else None)
    best = task["best_task"]
    scenario = next(item for item in header["scenarios"] if phase.phase in item.get("turns", []))
    covered = best.get("covered", [])
    phase_spec = next((item for item in scenario.get("phases", []) if item.get("id") in covered), None)
    if phase_spec is None:
        index = int(phase.phase.removeprefix("phase_"))
        phase_specs = scenario.get("phases", [])
        phase_spec = phase_specs[index] if index < len(phase_specs) else {}
    active = set(phase_spec.get("envs", header.get("envs", [])))
    if active - header["environment_bindings"].keys():
        raise ValueError("Active environments lack frozen bindings")
    tools = [_public_tools(env, files[f"envs/{env}.py"]) for env in sorted(active)]
    history = []
    prior_ref_shas = []
    for index, name in enumerate(phase.prior_phases):
        prior_task, prior_initial, prior_final, prior_trace = _phase_data(
            root / name, phase.lifecycle_id, phase.prior_phases[index - 1] if index else None)
        prior_ref_shas.append(_reference_sha256(prior_task["best_task"]["reference"]))
        history.append({"phase": name, "opening_time": prior_task.get("start_time"),
                        "request": files[f"{name}/task.md"].decode("utf-8"),
                        "reference_trace": _trace(prior_trace),
                        "state_changes": diff_dict(prior_initial, prior_final)})

    source = files[f"{phase.phase}/reward.py"]
    grade_sha = hashlib.sha256(source).hexdigest()
    ref_sha = _reference_sha256(best["reference"])
    normalized = normalize_trajectory(trajectory)
    non_reply_calls = [event for event in normalized if event["name"] != FINAL_REPLY]

    precheck = {
        "passed": False,
        "error": "",
        "owner": "grader",
        "reference_reward": None,
        "noop_reward": None,
        "repeat_deterministic": None,
        "reply_only_reward": None,
        "failed_calls_reward": None,
    }
    subgoal_count = 0
    constraint_count = 0
    try:
        code_text = source.decode("utf-8")
        grade = compile_grade_fcn(code_text, execution_timeout=GRADE_TIMEOUT)
        subgoal_count = len(grade.subgoals)
        constraint_count = len(grade.constraints)
        reference_report = grade.evaluate(trajectory, initial, final)
        repeat_report = grade.evaluate(trajectory, initial, final)
        repeat_deterministic = repeat_report.to_dict() == reference_report.to_dict()

        probe_grade = compile_grade_fcn(code_text, execution_timeout=GRADE_TIMEOUT)
        noop_report = probe_grade.evaluate([], initial, initial)
        reply_report = probe_grade.evaluate(
            [{"call_id": 0, "name": FINAL_REPLY, "arguments": {}, "result": "Completed.", "ok": True}],
            initial,
            initial,
            include_final_reply=True,
        )

        precheck.update(
            reference_reward=reference_report.reward,
            noop_reward=noop_report.reward,
            repeat_deterministic=repeat_deterministic,
            reply_only_reward=reply_report.reward,
        )
        errors = [message for message in (reference_report.error, noop_report.error) if message]
        if reference_report.reward != 1:
            errors.append("Reference reward must equal 1")
        elif not reference_report.error and not reference_report.success:
            errors.append("Reference trajectory must be marked successful")
        if noop_report.reward != 0:
            errors.append("Noop reward must equal 0")
        elif not noop_report.error and noop_report.success:
            errors.append("Noop trajectory must not be marked successful")
        if not repeat_deterministic:
            errors.append("Grader is stateful or nondeterministic across repeated evaluations")
        if reply_report.error:
            errors.append(f"Final-reply-only rollout crashed grader: {reply_report.error}")
        elif reply_report.reward != 0 or reply_report.success:
            errors.append(f"Final-reply-only rollout must score 0, got {reply_report.reward}")

        if non_reply_calls:
            failed_traj = [
                {**call, "ok": False, "result": {"status": "error", "error": "Tool execution refused"}}
                for call in non_reply_calls
            ]
            failed_report = probe_grade.evaluate(failed_traj, initial, initial)
            precheck["failed_calls_reward"] = failed_report.reward
            if failed_report.error:
                errors.append(f"Failed-tool-calls rollout crashed grader: {failed_report.error}")
            elif failed_report.reward != 0 or failed_report.success:
                errors.append(f"Failed-tool-calls rollout earned nonzero reward ({failed_report.reward})")

            if len(non_reply_calls) >= 2:
                prefix_report = probe_grade.evaluate(
                    non_reply_calls[: len(non_reply_calls) // 2],
                    initial,
                    initial,
                )
                if prefix_report.error:
                    errors.append(f"Partial-prefix rollout crashed grader: {prefix_report.error}")

        precheck.update(passed=not errors, error="; ".join(errors))
    except Exception as exc:
        precheck["error"] = f"{type(exc).__name__}: {exc}"

    q_sources, q_refs = _load_quarantine(quarantine_path)
    quarantine_exclusion = None
    if grade_sha in q_sources:
        quarantine_exclusion = {
            "owner": "grader",
            "failed_rubrics": ["grader_precision"],
            "reason": f"Quarantined grade_fcn_sha256: {q_sources[grade_sha]}",
        }
    elif ref_sha in q_refs:
        quarantine_exclusion = {
            "owner": "task",
            "failed_rubrics": ["task_authenticity"],
            "reason": f"Quarantined reference_sha256: {q_refs[ref_sha]}",
        }
    else:
        for anc_sha in prior_ref_shas:
            if anc_sha in q_refs:
                quarantine_exclusion = {
                    "owner": "task",
                    "failed_rubrics": ["task_authenticity"],
                    "reason": f"Quarantined ancestor reference_sha256: {q_refs[anc_sha]}",
                }
                break

    construction_key = f"{phase.phase}/construction.json"
    request_text = files[f"{phase.phase}/task.md"].decode("utf-8")
    reward_text = source.decode("utf-8")
    evidence = None
    authoring_diagnostics = {}
    rl_export_blocker = "untrusted" if best.get("grade_trustworthy") is False else None
    if construction_key in files:
        construction_doc = json.loads(files[construction_key])
        construction = construction_doc.get("construction") or {}
        evidence = construction.get("evidence")
        authoring_diagnostics = _extract_authoring_diagnostics(construction, grade_sha=grade_sha)
        if quarantine_exclusion is None and authoring_diagnostics.get("assessment_verdict") == "drop":
            quarantine_exclusion = {
                "owner": "grader",
                "failed_rubrics": ["grader_precision"],
                "reason": "Saved assessment_review verdict marked this task/grader as drop",
            }
        if rl_export_blocker is None:
            qual_status = authoring_diagnostics.get("qualification_status")
            if authoring_diagnostics.get("assessment_verdict") == "disputed":
                rl_export_blocker = "assessment_disputed"
            elif authoring_diagnostics.get("stale_qualification_sha256"):
                rl_export_blocker = "stale_grade_fcn_sha256"
            elif qual_status and qual_status != "qualified":
                rl_export_blocker = f"qualification_{qual_status}"
    if quarantine_exclusion is not None:
        precheck["quarantine"] = quarantine_exclusion

    if rl_export_blocker is not None:
        precheck["export_blocker"] = rl_export_blocker
    state_changes = diff_dict(initial, final)
    relevant_tokens = _relevant_tokens(request_text, non_reply_calls, state_changes)

    all_public_tool_names = [
        fn["name"]
        for env_entry in tools
        for fn in env_entry.get("tools", [])
        if fn.get("name")
    ]
    literal_tool_mentions = sorted(
        name for name in all_public_tool_names
        if "_" in name and re.search(rf"\b{re.escape(name)}\b", request_text)
    )
    collapsed_workflow: list[str] = []
    for call in non_reply_calls:
        if not collapsed_workflow or collapsed_workflow[-1] != call["name"]:
            collapsed_workflow.append(call["name"])
    query_fp, query_shingles = _query_diversity_signatures(request_text)
    env_group = "+".join(sorted(active))

    static_signals = {
        "tool_call_count": len(non_reply_calls),
        "unique_tool_count": len({call["name"] for call in non_reply_calls}),
        "active_env_count": len(active),
        "state_change_count": len(state_changes),
        "subgoal_count": subgoal_count,
        "constraint_count": constraint_count,
        "prior_turn_count": len(phase.prior_phases),
        "query_word_count": len(request_text.split()),
        "literal_tool_mentions": literal_tool_mentions,
        "procedural_step_markers": len(_STEP_MARKER_RE.findall(request_text)),
        "workflow_signature": " -> ".join(collapsed_workflow),
        "env_group": env_group,
    }

    return {
        "lifecycle_id": phase.lifecycle_id, "phase": phase.phase,
        "prior_phases": list(phase.prior_phases), "input_sha256": _hash(files),
        "grade_fcn_sha256": grade_sha,
        "reference_sha256": ref_sha,
        "opening_time": task.get("start_time", scenario.get("start_time")),
        "active_envs": sorted(active), "prior_history": history,
        "reward_contract": REWARD_CONTRACT,
        "request": request_text,
        "public_tools": tools, "initial_state": _state_view(initial, relevant_tokens=relevant_tokens),
        "state_changes": state_changes, "reference_trace": _trace(trajectory),
        "spec": best.get("spec"), "grade_spec": best.get("grade_spec"),
        "reward_source": _compact_reward_source(reward_text),
        "construction_evidence": _compact(evidence),
        "authoring_diagnostics": authoring_diagnostics,
        "evidence_note": "Initial state, tool results and construction evidence may be summarized; omitted counts are explicit and samples are not exhaustive. Requests, arguments, task-specific grader source and all state changes are unabridged.",
        "validation_evidence": {
            "initial_state": initial,
            "environment_sources": {env: files[f"envs/{env}.py"].decode("utf-8") for env in sorted(active)},
            "reference_trajectory": normalize_trajectory(trajectory),
            "note": "Private implementation evidence for validating reachability and findings; not additional solver-visible knowledge or task obligations.",
            "diversity_signature": {
                "env_group": env_group,
                "workflow_signature": " -> ".join(collapsed_workflow),
                "query_fingerprint": query_fp,
                "query_shingles": query_shingles,
                "has_construction": construction_key in files,
                **({"rl_export_blocker": rl_export_blocker} if rl_export_blocker else {}),
            },
        },
        "static_signals": static_signals,
        "precheck": precheck,
    }
