"""Offline documentation refresh. No Judge is run or rewritten.

Python docstrings/comments, curated sketch prose, and research prose may change.
The fixed BadgerClaims BASIC_BASIS reference-copy exception is recorded separately.
Run this file through scripts/gen/refresh_documentation.py to avoid importing the
model-backed generation package.
"""
from __future__ import annotations

import ast
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


ASSETS = ("tools", "sketches", "research", "judges")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def encoded(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode()


def inside(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError(f"Not a repository-relative path: {relative}")
    target = root / path
    if not target.resolve().is_relative_to(root):
        raise ValueError(f"Path escapes repository: {relative}")
    if any(parent.is_symlink() for parent in (target, *target.parents) if parent != root.parent):
        raise ValueError(f"Symlinks are not publication evidence: {relative}")
    return target


def normalized_ast(source: bytes) -> bytes:
    return _normalized_tree(ast.parse(source))


def _normalized_tree(tree: ast.Module) -> bytes:
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and type(node.body[0].value.value) is str):
                node.body = node.body[1:]

    def structural(value):
        if isinstance(value, ast.AST):
            return [type(value).__name__, [[key, structural(item)] for key, item in ast.iter_fields(value)]]
        if isinstance(value, list):
            return [structural(item) for item in value]
        return [type(value).__name__, repr(value)]

    return encoded(structural(tree))


def _basic_reference_ast(source: bytes) -> tuple[str, bytes]:
    tree = ast.parse(source)
    assignments = [node for node in tree.body if isinstance(node, ast.Assign)
                   and any(isinstance(target, ast.Name) and target.id == "BASIC_BASIS"
                           for target in node.targets)]
    if (len(assignments) != 1 or len(assignments[0].targets) != 1
            or not isinstance(assignments[0].value, ast.Constant)
            or type(assignments[0].value.value) is not str):
        raise ValueError("Executable source AST changed outside BASIC_BASIS string literal")
    literal = assignments[0].value.value
    assignments[0].value = ast.Constant(value="<BadgerClaims BASIC_BASIS reference copy>")
    return literal, _normalized_tree(tree)


def _basic_reference_sketch(sketch: dict, literal: str) -> dict:
    result = deepcopy(sketch)
    tools = [tool for tool in result.get("tools", []) if tool.get("name") == "get_reference_data"]
    if len(tools) != 1:
        raise ValueError("Sketch contract requires one get_reference_data example")
    outputs = [output for output in tools[0].get("outputs", []) if output.get("label") == "success"]
    if len(outputs) != 1:
        raise ValueError("Sketch contract requires one successful reference example")
    rows = [row for row in outputs[0].get("return", {}).get("coverage_tiers", [])
            if row.get("valuation_coverage") == "BASIC"]
    if len(rows) != 1 or rows[0].get("valuation_basis") != literal:
        raise ValueError("Sketch contract BASIC example must match its BASIC_BASIS literal")
    rows[0]["valuation_basis"] = "<BadgerClaims BASIC_BASIS reference copy>"
    return result


def sketch_contract(sketch: dict) -> bytes:
    result = deepcopy(sketch)

    def prose(record, keys):
        for key in keys:
            if key in record:
                if type(record[key]) is not str:
                    raise ValueError(f"Descriptive field {key} must be a string")
                record[key] = "<documentation>"

    prose(result, ("description",))
    for entity in result.get("entities", []):
        for field in entity.get("fields", []):
            prose(field, ("description",))
    for tool in result.get("tools", []):
        prose(tool, ("goal", "behavior"))
        for parameter in tool.get("parameters", []):
            prose(parameter, ("description",))
    return encoded(result)


def research_contract(source: bytes) -> bytes:
    """Keep code examples fixed; only surrounding Markdown prose may change."""
    protected = []
    fence = None
    for line in source.decode("utf-8").splitlines():
        match = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            protected.append(line)
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence):
                fence = None
        elif match:
            fence = match[1]
            protected.append(line)
        elif line.startswith(("    ", "\t")):
            protected.append(line)
    if fence:
        raise ValueError("Unclosed research code fence")
    return encoded(protected)


def _git(root: Path, *args: str) -> bytes:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if result.returncode:
        raise ValueError("Git baseline unavailable: " + result.stderr.decode(errors="replace"))
    return result.stdout


def _transaction_library():
    path = Path(__file__).with_name("library.py")
    spec = importlib.util.spec_from_file_location("_documentation_publication_library", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def refresh_documentation(repo: Path, name: str, baseline: str, *,
                          tests: str, write: bool = False,
                          manifest_path: str = "envs_new/publication_manifest.json") -> dict:
    root = Path(repo).resolve()
    if Path(_git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() != root:
        raise ValueError("repo must be the Git repository root")
    revision = _git(root, "rev-parse", "--verify", "--end-of-options", baseline + "^{commit}").decode().strip()

    def previous(path):
        inside(root, path)
        return _git(root, "show", f"{revision}:{path}")

    old_manifest_bytes = previous(manifest_path)
    manifest = json.loads(old_manifest_bytes)
    registry_path = manifest["canonical_environment_registry"]
    old_registry_bytes = previous(registry_path)
    registry = json.loads(old_registry_bytes)
    publication = manifest["environments"][name]
    entry = registry[name]
    asset_paths = {kind: publication["assets"][kind]["path"] for kind in ASSETS}
    if len(set(asset_paths.values()) | {manifest_path, registry_path}) != 6:
        raise ValueError("Publication evidence paths must be distinct")
    if entry["path"] != asset_paths["tools"]:
        raise ValueError("Registry source path disagrees with manifest")
    old = {kind: previous(path) for kind, path in asset_paths.items()}
    for kind in ASSETS:
        if digest(old[kind]) != publication["assets"][kind]["sha256"]:
            raise ValueError(f"Baseline {kind} does not match published manifest")
    if not (entry["code_sha256"] == publication["source_sha256"] == digest(old["tools"])):
        raise ValueError("Baseline source does not match registry/manifest")
    snapshot = {path: inside(root, path).read_bytes()
                for path in (*asset_paths.values(), manifest_path, registry_path)}
    if snapshot[manifest_path] != old_manifest_bytes or snapshot[registry_path] != old_registry_bytes:
        raise ValueError("Current registry/manifest differs from baseline; stale evidence")
    current = {kind: snapshot[path] for kind, path in asset_paths.items()}
    if current["judges"] != old["judges"]:
        raise ValueError("Judge bytes changed; documentation refresh refused")
    old_ast, new_ast = normalized_ast(old["tools"]), normalized_ast(current["tools"])
    reference_copy_changes = []
    masked_ast = None
    old_sketch, new_sketch = json.loads(old["sketches"]), json.loads(current["sketches"])
    if old_ast != new_ast:
        if (name != "BadgerClaims" or asset_paths["tools"] != "envs_new/tools/BadgerClaims.py"
                or asset_paths["sketches"] != "envs_new/sketches/BadgerClaims.json"):
            raise ValueError("Executable source AST changed; documentation refresh refused")
        old_literal, old_masked = _basic_reference_ast(old["tools"])
        new_literal, new_masked = _basic_reference_ast(current["tools"])
        if old_literal == new_literal or old_masked != new_masked:
            raise ValueError("Executable source AST changed outside BASIC_BASIS string literal")
        reference_copy_changes.append({
            "label": "参考文案变更（会出现在工具返回中）", "type": "reference-copy",
            "path": asset_paths["tools"], "constant": "BASIC_BASIS",
            "old": old_literal, "new": new_literal,
            "returned_by": ["badgerclaims_get_reference_data", "badgerclaims_preview_claim_settlement"],
        })
        masked_ast = {"algorithm": "typed-python-ast-without-actual-docstrings-mask-BadgerClaims-BASIC_BASIS-v1",
                      "old_sha256": digest(old_masked), "new_sha256": digest(new_masked), "equal": True}
        old_sketch = _basic_reference_sketch(old_sketch, old_literal)
        new_sketch = _basic_reference_sketch(new_sketch, new_literal)
    if sketch_contract(old_sketch) != sketch_contract(new_sketch):
        raise ValueError("Sketch contract changed outside curated descriptive fields")
    if research_contract(old["research"]) != research_contract(current["research"]):
        raise ValueError("Research executable examples changed")
    changed = [asset_paths[kind] for kind in ASSETS if old[kind] != current[kind]]
    if not changed:
        raise ValueError("No documentation changes")
    test_path = inside(root, tests)
    if (not test_path.is_relative_to(root / "tests") or test_path.suffix != ".py"
            or not test_path.name.startswith("test_") or not test_path.is_file()):
        raise ValueError("Tests must name a test_*.py file inside repository tests")
    test_relative = test_path.relative_to(root).as_posix()
    test_bytes = test_path.read_bytes()
    command = [sys.executable, "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", test_relative]
    started_at = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    result = subprocess.run(command, cwd=root, capture_output=True,
                            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    output = result.stdout + result.stderr
    behavior = {"command": command, "returncode": result.returncode,
                "started_at": started_at, "duration_seconds": time.monotonic() - started,
                "output_sha256": digest(output), "output": output.decode(errors="replace"),
                "test_file": test_relative, "test_sha256": digest(test_bytes)}
    if result.returncode:
        raise ValueError("Behavior tests failed; nothing written\n" + behavior["output"])
    receipt = {"kind": "documentation-and-reference-copy-revision" if reference_copy_changes else "documentation-revision",
               "timestamp": datetime.now(timezone.utc).isoformat(),
               "baseline_revision": revision, "changed_files": changed,
               "old_hashes": {asset_paths[kind]: digest(old[kind]) for kind in ASSETS},
               "new_hashes": {asset_paths[kind]: digest(current[kind]) for kind in ASSETS},
               "baseline_registry_sha256": digest(old_registry_bytes),
               "baseline_manifest_sha256": digest(old_manifest_bytes),
               "normalized_ast": {"algorithm": "typed-python-ast-without-actual-docstrings-v1",
                                  "old_sha256": digest(old_ast), "new_sha256": digest(new_ast), "equal": old_ast == new_ast},
               "reference_copy_changes": reference_copy_changes,
               "behavior_tests": behavior,
               "historical_execution_evidence": {
                   "counts": {key: publication[key] for key in ("native_scenarios", "replayed_public_calls")
                              if key in publication},
                   "replayed": False,
                   "note": "Existing manifest execution counts are historical, not fresh current-source native replay evidence."},
               "judge": {"rejudged": False, "preserved_sha256": digest(old["judges"]),
                         "note": "Original Judge bytes retained as historical evidence; this revision was not rejudged."}}
    if masked_ast is not None:
        receipt["masked_normalized_ast"] = masked_ast
    publication.setdefault("documentation_revisions", []).append(receipt)
    publication["source_sha256"] = digest(current["tools"])
    for kind in ASSETS:
        publication["assets"][kind]["sha256"] = digest(current[kind])
    entry["code_sha256"] = digest(current["tools"])

    def guard(_registry):
        for path, value in snapshot.items():
            if inside(root, path).read_bytes() != value:
                return f"Concurrent edit to {path}; nothing written"
        if inside(root, test_relative).read_bytes() != test_bytes:
            return "Concurrent edit to behavior test; nothing written"
        return ""

    refusal = guard(None)
    if refusal:
        raise ValueError(refusal)
    if write:
        tool_folder = inside(root, asset_paths["tools"]).parent
        library_root = tool_folder.parent
        if not inside(root, manifest_path).is_relative_to(library_root):
            raise ValueError("Manifest must be inside shared environment library")
        library = _transaction_library()
        if library.pending_receipt(tool_folder).exists():
            raise ValueError("Pending publication requires explicit recovery first")
        refusal = library.commit(tool_folder, inside(root, registry_path),
                                 {inside(root, manifest_path): json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")},
                                 lambda _: registry, guard=guard)
        if refusal:
            raise ValueError(refusal)
    return {"written": write, "receipt": receipt}
