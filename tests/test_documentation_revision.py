import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("documentation_revision", ROOT / "src/gen/env_gen/documentation_revision.py")
revision = importlib.util.module_from_spec(spec)
spec.loader.exec_module(revision)


@pytest.fixture
def published(tmp_path):
    def put(path, value):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())

    paths = {"tools": "envs_new/tools/Demo.py", "sketches": "envs_new/sketches/Demo.json",
             "research": "envs_new/research/Demo.md", "judges": "envs_new/judges/Demo.json"}
    source = b'"""Original module."""\nBASIC_BASIS = "fixed"\ndef f():\n    """Original function."""\n    x = 1\n    "not a docstring"\n    return x\n'
    sketch = {"name": "Demo", "description": "Original", "entities": [
        {"name": "Item", "fields": [{"name": "factor", "type": "number", "description": "Fraction"}]}],
        "tools": [{"name": "read", "goal": "Read", "behavior": "Pure read", "parameters": [
            {"name": "factor", "type": "number", "description": "Fraction", "default": 1}],
            "outputs": {"valuation_basis": "fixed"}}]}
    put(paths["tools"], source)
    put(paths["sketches"], sketch)
    put(paths["research"], b'# Research\nOriginal prose.\n```python\nx = 1\n```\n')
    put(paths["judges"], b'{ "verdict": "PASS", "original": true }\n')
    assets = {key: {"path": path, "sha256": revision.digest((tmp_path / path).read_bytes())}
              for key, path in paths.items()}
    receipt = {"kind": "older-receipt", "evidence": "retain me"}
    manifest = {"canonical_environment_registry": "configs/environment_config.json", "other": 42,
                "environments": {"Demo": {"source_sha256": assets["tools"]["sha256"], "assets": assets,
                                           "documentation_revisions": [receipt], "native_scenarios": 1}}}
    registry = {"Demo": {"path": paths["tools"], "code_sha256": assets["tools"]["sha256"], "mode": "real"}}
    put("envs_new/publication_manifest.json", manifest)
    put("configs/environment_config.json", registry)
    put("tests/test_behavior.py", b'def test_behavior():\n    assert True\n')
    for args in (("init", "-q"), ("add", "."), ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "baseline")):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    baseline = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], check=True, capture_output=True).stdout.decode().strip()
    return tmp_path, baseline, paths, put


def refresh(published, **kwargs):
    root, baseline, _, _ = published
    return revision.refresh_documentation(root, "Demo", baseline, tests="tests/test_behavior.py", **kwargs)


def doc_edit(published):
    root, _, paths, put = published
    put(paths["tools"], (root / paths["tools"]).read_bytes().replace(b"Original", b"Clarified") + b"# explanatory comment\n")


def test_documentation_refresh_preserves_judge_history_and_records_real_tests(published):
    root, baseline, paths, put = published
    judge = (root / paths["judges"]).read_bytes()
    before = (root / "envs_new/publication_manifest.json").read_bytes()
    doc_edit(published)
    sketch = json.loads((root / paths["sketches"]).read_bytes())
    sketch["description"] = "Clarified"
    sketch["entities"][0]["fields"][0]["description"] = "Remaining-value fraction"
    sketch["tools"][0]["parameters"][0]["description"] = "Not a depreciation rate"
    sketch["tools"][0]["behavior"] = "Explained pure read"
    put(paths["sketches"], sketch)
    put(paths["research"], b'# Research\nClarified explanatory prose.\n```python\nx = 1\n```\n')
    dry = refresh(published)
    assert not dry["written"]
    assert (root / "envs_new/publication_manifest.json").read_bytes() == before
    result = refresh(published, write=True)
    manifest = json.loads((root / "envs_new/publication_manifest.json").read_bytes())
    registry = json.loads((root / "configs/environment_config.json").read_bytes())
    env = manifest["environments"]["Demo"]
    receipt = env["documentation_revisions"][-1]
    assert result["written"] and receipt == result["receipt"]
    assert env["documentation_revisions"][0] == {"kind": "older-receipt", "evidence": "retain me"}
    assert receipt["baseline_revision"] == baseline
    assert set(receipt["changed_files"]) == {paths[k] for k in ("tools", "sketches", "research")}
    for kind, path in paths.items():
        assert receipt["new_hashes"][path] == env["assets"][kind]["sha256"] == revision.digest((root / path).read_bytes())
    assert registry["Demo"]["code_sha256"] == env["source_sha256"]
    assert registry["Demo"]["mode"] == "real" and manifest["other"] == 42
    assert receipt["normalized_ast"]["equal"]
    assert receipt["normalized_ast"]["old_sha256"] == receipt["normalized_ast"]["new_sha256"]
    behavior = receipt["behavior_tests"]
    assert behavior["returncode"] == 0 and "1 passed" in behavior["output"]
    assert behavior["command"][:3] == [sys.executable, "-m", "pytest"]
    assert behavior["duration_seconds"] > 0 and behavior["started_at"] and receipt["timestamp"]
    assert len(behavior["output_sha256"]) == 64
    assert len(receipt["baseline_manifest_sha256"]) == 64
    assert receipt["judge"]["rejudged"] is False
    assert "not rejudged" in receipt["judge"]["note"]
    assert (root / paths["judges"]).read_bytes() == judge
    with pytest.raises(ValueError, match="stale evidence"):
        refresh(published, write=True)


@pytest.mark.parametrize("old,new", [(b'x = 1', b'x = True'), (b'BASIC_BASIS = "fixed"', b'BASIC_BASIS = "clarified"'),
                                      (b'"not a docstring"', b'"changed expression"'),
                                      (b'return x', b'return x + 1')])
def test_executable_changes_refused(published, old, new):
    root, _, paths, put = published
    put(paths["tools"], (root / paths["tools"]).read_bytes().replace(old, new))
    with pytest.raises(ValueError, match="Executable source AST"):
        refresh(published, write=True)


def test_field_description_metadata_is_executable(published):
    root, _, paths, put = published
    original = (root / paths["tools"]).read_bytes()
    put(paths["tools"], original + b'field = Field(description="old")\n')
    with pytest.raises(ValueError, match="Executable source AST"):
        refresh(published, write=True)
    assert revision.normalized_ast(original + b'field = Field(description="old")\n') != revision.normalized_ast(original + b'field = Field(description="new")\n')


@pytest.mark.parametrize("change", ["type", "default", "output", "id", "added_description"])
def test_sketch_contract_changes_refused(published, change):
    root, _, paths, put = published
    value = json.loads((root / paths["sketches"]).read_bytes())
    parameter = value["tools"][0]["parameters"][0]
    if change == "type":
        parameter["type"] = "string"
    elif change == "default":
        parameter["default"] = True
    elif change == "output":
        value["tools"][0]["outputs"]["valuation_basis"] = "explanation"
    elif change == "id":
        value["tools"][0]["name"] = "different"
    else:
        value["tools"][0]["outputs"]["description"] = "not curated"
    put(paths["sketches"], value)
    with pytest.raises(ValueError, match="Sketch contract"):
        refresh(published, write=True)


@pytest.mark.parametrize("target", ["judges", "manifest", "registry", "research_code"])
def test_changed_evidence_refused(published, target):
    root, _, paths, put = published
    doc_edit(published)
    path = {"manifest": "envs_new/publication_manifest.json", "registry": "configs/environment_config.json"}.get(target, paths.get(target, paths["research"]))
    data = (root / path).read_bytes()
    put(path, data.replace(b'x = 1', b'x = 2') if target == "research_code" else data + b" \n")
    with pytest.raises(ValueError):
        refresh(published, write=True)


def test_failed_behavior_tests_cannot_write(published):
    root, _, _, put = published
    doc_edit(published)
    before = (root / "envs_new/publication_manifest.json").read_bytes()
    put("tests/test_behavior.py", b'def test_behavior():\n    assert False\n')
    with pytest.raises(ValueError, match="Behavior tests failed"):
        refresh(published, write=True)
    assert (root / "envs_new/publication_manifest.json").read_bytes() == before


@pytest.mark.parametrize("tests", ["../test_escape.py", "/tmp/test_escape.py", "tests/test_behavior.py;touch bad", "configs/environment_config.json"])
def test_test_path_allowlist(published, tests):
    root, baseline, _, _ = published
    doc_edit(published)
    with pytest.raises(ValueError):
        revision.refresh_documentation(root, "Demo", baseline, tests=tests, write=True)


def test_wrong_baseline_hash_refused(published):
    root, _, _, put = published
    manifest = json.loads((root / "envs_new/publication_manifest.json").read_bytes())
    manifest["environments"]["Demo"]["assets"]["tools"]["sha256"] = "0" * 64
    put("envs_new/publication_manifest.json", manifest)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "bad evidence"], check=True, capture_output=True)
    with pytest.raises(ValueError, match="Baseline tools"):
        revision.refresh_documentation(root, "Demo", "HEAD", tests="tests/test_behavior.py", write=True)


def test_concurrent_asset_edit_during_tests_refused(published):
    root, _, paths, put = published
    doc_edit(published)
    before = (root / "envs_new/publication_manifest.json").read_bytes()
    put("tests/test_behavior.py", ('from pathlib import Path\ndef test_behavior():\n    Path(' + repr(paths["research"]) + ').write_text("concurrent edit")\n').encode())
    with pytest.raises(ValueError, match="Concurrent edit"):
        refresh(published, write=True)
    assert (root / "envs_new/publication_manifest.json").read_bytes() == before


def test_repository_escape_in_manifest_refused(published):
    root, _, _, put = published
    manifest = json.loads((root / "envs_new/publication_manifest.json").read_bytes())
    manifest["environments"]["Demo"]["assets"]["tools"]["path"] = "../outside.py"
    registry = json.loads((root / "configs/environment_config.json").read_bytes())
    registry["Demo"]["path"] = "../outside.py"
    put("envs_new/publication_manifest.json", manifest)
    put("configs/environment_config.json", registry)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "escaping evidence"], check=True, capture_output=True)
    with pytest.raises(ValueError, match="repository-relative"):
        revision.refresh_documentation(root, "Demo", "HEAD", tests="tests/test_behavior.py", write=True)


def test_transaction_rolls_back_both_metadata_files(published, monkeypatch):
    root, _, _, _ = published
    doc_edit(published)
    metadata = [root / "envs_new/publication_manifest.json", root / "configs/environment_config.json"]
    before = {path: path.read_bytes() for path in metadata}
    library = revision._transaction_library()
    original_atomic = library.atomic_bytes
    failed = False

    def fail_once(path, value):
        nonlocal failed
        if path == metadata[1] and not failed:
            failed = True
            raise OSError("injected registry failure")
        original_atomic(path, value)

    monkeypatch.setattr(library, "atomic_bytes", fail_once)
    monkeypatch.setattr(revision, "_transaction_library", lambda: library)
    with pytest.raises(OSError, match="injected registry failure"):
        refresh(published, write=True)
    assert failed
    assert all(path.read_bytes() == value for path, value in before.items())
    assert not (root / "envs_new/.pending_publication.json").exists()


def test_actual_docstrings_only_and_typed_ast_constants():
    assert revision.normalized_ast(b'"""old"""\nclass C:\n "old"\n async def f(self):\n  "old"\n  return 1\n') == revision.normalized_ast(b'"""new"""\nclass C:\n "new"\n async def f(self):\n  "new"\n  return 1\n')
    assert revision.normalized_ast(b'x = 1') != revision.normalized_ast(b'x = True')


@pytest.fixture
def badger_published(published):
    root, _, paths, put = published
    manifest = json.loads((root / "envs_new/publication_manifest.json").read_bytes())
    registry = json.loads((root / "configs/environment_config.json").read_bytes())
    publication = manifest["environments"].pop("Demo")
    publication["replayed_public_calls"] = 124
    entry = registry.pop("Demo")
    for kind, extension in (("tools", "py"), ("sketches", "json")):
        paths[kind] = f"envs_new/{kind}/BadgerClaims.{extension}"
        data = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{paths[kind]}"],
                              check=True, capture_output=True).stdout
        put(paths[kind], data)
        publication["assets"][kind] = {"path": paths[kind], "sha256": revision.digest(data)}
    publication["source_sha256"] = publication["assets"]["tools"]["sha256"]
    entry.update(path=paths["tools"], code_sha256=publication["source_sha256"])
    manifest["environments"]["BadgerClaims"] = publication
    registry["BadgerClaims"] = entry
    put("envs_new/publication_manifest.json", manifest)
    put("configs/environment_config.json", registry)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c",
                    "user.email=fixture@example.invalid", "commit", "-qm", "real BadgerClaims baseline"],
                   check=True, capture_output=True)
    return root, "HEAD", paths, put


def badger_refresh(published, **kwargs):
    root, baseline, _, _ = published
    return revision.refresh_documentation(root, "BadgerClaims", baseline,
                                          tests="tests/test_behavior.py", **kwargs)


def reference_edit(published):
    root, _, paths, put = published
    source = (root / paths["tools"]).read_bytes()
    old_literal, _ = revision._basic_reference_ast(source)
    new_literal = old_literal + " Remaining value is not depreciation rate."
    import ast
    tree = ast.parse(source)
    node = next(node for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "BASIC_BASIS" for target in node.targets))
    lines = source.decode().splitlines(keepends=True)
    lines[node.lineno - 1:node.end_lineno] = ["BASIC_BASIS = " + repr(new_literal) + "\n"]
    put(paths["tools"], "".join(lines).encode())
    sketch = json.loads((root / paths["sketches"]).read_bytes())
    tool = next(tool for tool in sketch["tools"] if tool["name"] == "get_reference_data")
    row = next(row for row in tool["outputs"][0]["return"]["coverage_tiers"] if row["valuation_coverage"] == "BASIC")
    assert row["valuation_basis"] == old_literal
    row["valuation_basis"] = new_literal
    put(paths["sketches"], sketch)
    return old_literal, new_literal


def test_badger_reference_copy_complete_receipt(badger_published):
    root, _, paths, _ = badger_published
    old_source = (root / paths["tools"]).read_bytes()
    judge = (root / paths["judges"]).read_bytes()
    old, new = reference_edit(badger_published)
    result = badger_refresh(badger_published, write=True)
    receipt = result["receipt"]
    assert receipt["kind"] == "documentation-and-reference-copy-revision"
    assert receipt["reference_copy_changes"] == [{
        "label": "参考文案变更（会出现在工具返回中）", "type": "reference-copy",
        "path": paths["tools"], "constant": "BASIC_BASIS", "old": old, "new": new,
        "returned_by": ["badgerclaims_get_reference_data", "badgerclaims_preview_claim_settlement"]}]
    raw = receipt["normalized_ast"]
    assert raw["equal"] is False
    assert raw["old_sha256"] == revision.digest(revision.normalized_ast(old_source))
    assert raw["new_sha256"] == revision.digest(revision.normalized_ast((root / paths["tools"]).read_bytes()))
    assert raw["old_sha256"] != raw["new_sha256"]
    masked = receipt["masked_normalized_ast"]
    assert masked["equal"] is True
    assert masked["old_sha256"] == masked["new_sha256"] == revision.digest(revision._basic_reference_ast(old_source)[1])
    assert masked["old_sha256"] != raw["old_sha256"]
    assert receipt["behavior_tests"]["returncode"] == 0
    assert "1 passed" in receipt["behavior_tests"]["output"]
    assert receipt["judge"]["rejudged"] is False
    assert receipt["judge"]["preserved_sha256"] == revision.digest(judge)
    assert (root / paths["judges"]).read_bytes() == judge
    saved = json.loads((root / "envs_new/publication_manifest.json").read_bytes())
    assert saved["environments"]["BadgerClaims"]["documentation_revisions"][-1] == receipt
    assert list(saved) == ["canonical_environment_registry", "other", "environments"]
    history = receipt["historical_execution_evidence"]
    assert history["counts"] == {"native_scenarios": 1, "replayed_public_calls": 124}
    assert history["replayed"] is False
    assert "not fresh current-source native replay evidence" in history["note"]
    assert saved["environments"]["BadgerClaims"]["native_scenarios"] == 1
    assert saved["environments"]["BadgerClaims"]["replayed_public_calls"] == 124


@pytest.mark.parametrize("change", ["other_constant", "same_name_elsewhere", "expression", "fstring",
                                    "field_metadata", "duplicate", "annotated", "multiple_targets"])
def test_badger_executable_refusals(badger_published, change):
    root, _, paths, put = badger_published
    _, new = reference_edit(badger_published)
    source = (root / paths["tools"]).read_text()
    if change == "other_constant":
        source = source.replace('OPENING_TIME = "2026-06-15T13:00:00+00:00"', 'OPENING_TIME = "changed"')
    elif change == "same_name_elsewhere":
        source += '\ndef unrelated():\n    BASIC_BASIS = "changed"\n'
    elif change == "expression":
        source = source.replace("BASIC_BASIS = " + repr(new), "BASIC_BASIS = " + repr(new) + ' + ""')
    elif change == "fstring":
        source = source.replace("BASIC_BASIS = " + repr(new), "BASIC_BASIS = f" + repr(new))
    elif change == "field_metadata":
        assert 'description="' in source
        source = source.replace('description="', 'description="changed ', 1)
    elif change == "duplicate":
        source += '\nBASIC_BASIS = "duplicate"\n'
    elif change == "annotated":
        source = source.replace("BASIC_BASIS = " + repr(new), "BASIC_BASIS: str = " + repr(new))
    else:
        source = source.replace("BASIC_BASIS = " + repr(new), "BASIC_BASIS = OTHER = " + repr(new))
    put(paths["tools"], source.encode())
    with pytest.raises(ValueError, match="Executable source AST"):
        badger_refresh(badger_published, write=True)


@pytest.mark.parametrize("change", ["mismatch", "other_row", "other_value", "shape", "other_tool", "duplicate_basic"])
def test_badger_sketch_refusals(badger_published, change):
    root, _, paths, put = badger_published
    old, _ = reference_edit(badger_published)
    sketch = json.loads((root / paths["sketches"]).read_bytes())
    tool = next(tool for tool in sketch["tools"] if tool["name"] == "get_reference_data")
    output = tool["outputs"][0]["return"]
    row = output["coverage_tiers"][1]
    if change == "mismatch":
        row["valuation_basis"] = old
    elif change == "other_row":
        output["coverage_tiers"][0]["valuation_basis"] = "unrelated"
    elif change == "other_value":
        row["deductible_usd"] = 0
    elif change == "shape":
        row["extra"] = "not permitted"
    elif change == "other_tool":
        sketch["tools"][0]["outputs"][0]["return"]["extra"] = "not permitted"
    else:
        output["coverage_tiers"].append(dict(row))
    put(paths["sketches"], sketch)
    with pytest.raises(ValueError, match="Sketch contract"):
        badger_refresh(badger_published, write=True)


@pytest.mark.parametrize("change", ["environment", "source_path", "sketch_path"])
def test_badger_wrong_identity_refused(badger_published, change):
    root, _, paths, put = badger_published
    manifest = json.loads((root / "envs_new/publication_manifest.json").read_bytes())
    registry = json.loads((root / "configs/environment_config.json").read_bytes())
    name = "BadgerClaims"
    if change == "environment":
        name = "Other"
        manifest["environments"][name] = manifest["environments"].pop("BadgerClaims")
        registry[name] = registry.pop("BadgerClaims")
    else:
        kind = "tools" if change == "source_path" else "sketches"
        data = (root / paths[kind]).read_bytes()
        paths[kind] = paths[kind].replace("BadgerClaims", "Other")
        put(paths[kind], data)
        manifest["environments"][name]["assets"][kind]["path"] = paths[kind]
        if kind == "tools":
            registry[name]["path"] = paths[kind]
    put("envs_new/publication_manifest.json", manifest)
    put("configs/environment_config.json", registry)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c",
                    "user.email=fixture@example.invalid", "commit", "-qm", "wrong identity baseline"],
                   check=True, capture_output=True)
    reference_edit(badger_published)
    with pytest.raises(ValueError, match="Executable source AST"):
        revision.refresh_documentation(root, name, "HEAD", tests="tests/test_behavior.py", write=True)


def test_badger_pure_documentation_stays_documentation(badger_published):
    root, _, paths, put = badger_published
    put(paths["tools"], (root / paths["tools"]).read_bytes() + b"\n# Reference explanation.\n")
    receipt = badger_refresh(badger_published)["receipt"]
    assert receipt["kind"] == "documentation-revision"
    assert receipt["reference_copy_changes"] == []
    assert receipt["normalized_ast"]["equal"] is True
    assert "masked_normalized_ast" not in receipt



def test_badger_mirrored_output_requires_literal_exception(badger_published):
    root, _, paths, put = badger_published
    original = (root / paths["tools"]).read_bytes()
    reference_edit(badger_published)
    put(paths["tools"], original)
    with pytest.raises(ValueError, match="Sketch contract"):
        badger_refresh(badger_published, write=True)


def test_badger_old_example_must_match_old_literal(badger_published):
    root, _, paths, put = badger_published
    original = (root / paths["tools"]).read_bytes()
    reference_edit(badger_published)
    revised = (root / paths["tools"]).read_bytes()
    put(paths["tools"], original)
    manifest = json.loads((root / "envs_new/publication_manifest.json").read_bytes())
    manifest["environments"]["BadgerClaims"]["assets"]["sketches"]["sha256"] = revision.digest(
        (root / paths["sketches"]).read_bytes())
    put("envs_new/publication_manifest.json", manifest)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c",
                    "user.email=fixture@example.invalid", "commit", "-qm", "mismatched old example"],
                   check=True, capture_output=True)
    put(paths["tools"], revised)
    with pytest.raises(ValueError, match="Sketch contract BASIC example must match"):
        badger_refresh(badger_published, write=True)
