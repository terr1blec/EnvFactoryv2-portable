"""Read-only environment publication history; never imports environment code."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from flask import Blueprint, Flask, abort, current_app, jsonify, render_template, request, url_for

ROOT = Path(__file__).resolve().parents[2]
MAX_FILE_BYTES = 4 * 1024 * 1024
env_evo_bp = Blueprint(
    "env_evo", __name__, template_folder="templates",
    static_folder="static", static_url_path="/assets",
)


def _read_json(path: Path):
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("JSON file exceeds 4 MB")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _name(value):
    return isinstance(value, str) and bool(value.strip()) and not any(c in value for c in ("/", "\\", "\0"))


def normalize_documents(documents: list[dict], *, imported=False) -> dict:
    """One normalization path for disk files and ephemeral browser imports."""
    registry, histories, warnings = {}, {}, []
    for document in documents:
        label = str(document.get("name", "JSON"))
        data = document.get("data")
        try:
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            if "revisions" in data:
                name = data.get("env_name")
                revisions = data["revisions"]
                if not _name(name) or not isinstance(revisions, list):
                    raise ValueError("History requires env_name and a revisions array")
                if not all(isinstance(r, dict) for r in revisions):
                    raise ValueError("Each revision must be an object")
                if name in histories:
                    raise ValueError(f"Duplicate history for {name}; import only one version")
                histories[name] = deepcopy(revisions)
            else:
                if not data or not all(_name(k) and isinstance(v, dict) for k, v in data.items()):
                    raise ValueError("Registry requires an {environment: metadata} object")
                duplicates = set(data) & set(registry)
                if duplicates:
                    raise ValueError("Duplicate registry entries: " + ", ".join(sorted(duplicates)[:3]))
                registry.update(deepcopy(data))
        except ValueError as exc:
            warnings.append(f"{label}: {exc}")

    environments = []
    for name in sorted(registry.keys() | histories.keys()):
        revisions, previous = [], None
        for index, raw in enumerate(histories.get(name, []), 1):
            before, after = raw.get("before_sha256"), raw.get("after_sha256")
            gap = bool(previous and before and previous != before)
            validation = raw.get("validation")
            validation = validation if isinstance(validation, dict) else {}
            checks = validation.get("checks")
            checks = checks if isinstance(checks, dict) else {}
            revisions.append({
                "step": index, "action": str(raw.get("action") or "unknown"),
                "reason": str(raw.get("reason") or ""),
                "published_at": raw.get("published_at"),
                "before_sha256": before, "after_sha256": after,
                "gap_before": gap,
                "checks": {key: _status(checks.get(key)) for key in
                           ("interface", "runtime", "regression", "references")},
                "passed": validation.get("passed") if isinstance(validation.get("passed"), bool) else None,
                "reference_replays": validation.get("reference_replays"),
                "ref": hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()[:20],
                "raw": raw,
            })
            previous = after
        entry = registry.get(name)
        latest = revisions[-1]["after_sha256"] if revisions else None
        current_hash = entry.get("code_sha256") if entry else None
        match = current_hash == latest if current_hash and latest else None
        environments.append({
            "name": name, "registry": entry, "revisions": revisions,
            "baseline_sha256": revisions[0]["before_sha256"] if revisions else None,
            "current_matches_latest": match,
            "gap_count": sum(r["gap_before"] for r in revisions),
            "actions": dict(Counter(r["action"] for r in revisions)),
        })
    environments.sort(key=lambda e: (-len(e["revisions"]), e["name"].casefold()))
    return {
        "environments": environments, "warnings": warnings, "imported": imported,
        "stats": {
            "environments": len(environments),
            "evolved": sum(bool(e["revisions"]) for e in environments),
            "revisions": sum(len(e["revisions"]) for e in environments),
            "actions": dict(Counter(r["action"] for e in environments for r in e["revisions"])),
        },
    }


def _status(value):
    if value is True or value == "passed":
        return "passed"
    if value is False or value in ("failed", "error"):
        return "failed"
    if value == "skipped":
        return "skipped"
    return "unknown"


def _library_dir(root: Path, registry: Path) -> Path:
    """Registry source paths own the library location; older metadata uses filename conventions."""
    suffix = registry.stem.removeprefix("environment_config") if registry.stem.startswith("environment_config") else ""
    fallback = root / ("envs" + suffix)
    try:
        data = _read_json(registry)
    except (OSError, ValueError):
        return fallback
    if not isinstance(data, dict):
        return fallback
    paths = [Path(entry["path"]) for entry in data.values()
             if isinstance(entry, dict) and isinstance(entry.get("path"), str) and entry["path"]]
    if paths and all(path.parent.name == "tools" for path in paths):
        libraries = {(path if path.is_absolute() else root / path).parent.parent.resolve() for path in paths}
        if len(libraries) == 1:
            return libraries.pop()
    return fallback


def _paths():
    root = Path(current_app.config.get("ENV_EVO_ROOT", ROOT)).resolve()
    registry = Path(current_app.config.get("ENV_EVO_REGISTRY", root / "configs/environment_config.json"))
    return (
        root, registry,
        Path(current_app.config.get("ENV_EVO_HISTORY_DIR", _library_dir(root, registry) / "evolution")),
    )


def _project_sources():
    """Offer known registry/history pairs, never filesystem paths from the browser."""
    root, registry, history_dir = _paths()
    sources = []
    for path in sorted((root / "configs").glob("environment_config*.json")):
        library = _library_dir(root, path)
        name = library.name if path.name == "environment_config.json" else (
            "envs" + path.stem.removeprefix("environment_config"))
        if any(source["id"] == name for source in sources):
            name += ":" + path.stem
        sources.append({"id": name, "label": name, "registry": str(path.resolve()),
                        "history_dir": str((library / "evolution").resolve())})
    default = next((s for s in sources if Path(s["registry"]) == registry.resolve()
                    and Path(s["history_dir"]) == history_dir.resolve()), None)
    if default is None:
        default = {"id": "custom", "label": "Custom", "registry": str(registry.resolve()),
                   "history_dir": str(history_dir.resolve())}
        sources.insert(0, default)
    return sources, default


def local_catalog():
    sources, default = _project_sources()
    source_id = request.args.get("source", default["id"])
    source = next((s for s in sources if s["id"] == source_id), None)
    if source is None:
        abort(400, description="Unknown project data source")
    registry, history_dir = Path(source["registry"]), Path(source["history_dir"])
    documents, warnings = [], []
    paths = ([registry] if registry.is_file() else []) + sorted(history_dir.glob("*.json"))
    if not registry.is_file():
        warnings.append(f"Registry unavailable: {registry}. Standalone history can still be explored.")
    if not history_dir.is_dir():
        warnings.append(f"History directory unavailable: {history_dir}.")
    for path in paths:
        try:
            documents.append({"name": path.name, "data": _read_json(path)})
        except (OSError, ValueError) as exc:
            warnings.append(f"{path.name}: {exc}")
    catalog = normalize_documents(documents)
    catalog["warnings"] = warnings + catalog["warnings"]
    catalog["source"] = source
    catalog["sources"] = sources
    for env in catalog["environments"]:
        for revision in env["revisions"]:
            revision["artifact_url"] = url_for(
                "env_evo.artifacts", name=env["name"], step=revision["step"], ref=revision["ref"],
                source=source_id,
            )
    return catalog


def _artifact_folder(raw):
    """Only a known revision's local batch reports, including legacy EnvEvo logs."""
    root, _, _ = _paths()
    batch = raw.get("trigger_batch")
    if not _name(batch) or batch in (".", ".."):
        return None
    artifact = raw.get("artifact_path", "logs/EnvEvo")
    if not isinstance(artifact, str) or not artifact or any(c in artifact for c in ("\\", "\0")):
        return None
    relative = Path(artifact)
    prefix = relative.parts[:2]
    if (relative.is_absolute() or ".." in relative.parts
            or prefix not in (("logs", "EnvEvo"), ("reports", "environments"))):
        return None
    tasks = root / "tasks"
    recorded = raw.get("trigger_batch_path")
    if recorded is not None:
        if not isinstance(recorded, str):
            return None
        candidate = Path(recorded)
        task_root = candidate.parent.name
        if (not candidate.is_absolute() or candidate.name != batch
                or not (task_root == "tasks" or task_root.startswith("tasks_"))):
            return None
        # Remap the recorded collection; never borrow another collection's batch.
        tasks = root / task_root
    tasks = tasks.resolve()
    candidate = tasks / batch
    batch_folder = candidate.resolve()
    base = (candidate / Path(*prefix)).resolve()
    folder = (candidate / relative).resolve()
    if (batch_folder.is_relative_to(tasks) and base.is_relative_to(batch_folder)
            and folder.is_relative_to(base) and folder.is_dir()):
        return folder
    return None


@env_evo_bp.get("/")
def page():
    links = [(label, path) for blueprint, label, path in (
        ("pipeline", "Pipeline", "/pipeline/"), ("logs", "Logs", "/logs/"), ("data", "Data", "/data/"),
    ) if blueprint in current_app.blueprints]
    return render_template("env_evo_viewer.html", viewer_links=links)


@env_evo_bp.get("/api/catalog")
def catalog():
    return jsonify(local_catalog())


@env_evo_bp.post("/api/import")
def import_documents():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("documents"), list):
        return jsonify(error="Expected a documents array"), 400
    documents = payload["documents"]
    if len(documents) > 1000 or not all(isinstance(d, dict) for d in documents):
        return jsonify(error="Too many files or invalid document format"), 400
    result = normalize_documents(documents, imported=True)
    if not result["environments"]:
        return jsonify(error="No readable environment data", warnings=result["warnings"]), 400
    result["source"] = {"files": [str(d.get("name", "JSON")) for d in documents]}
    return jsonify(result)


@env_evo_bp.get("/api/environments/<name>/revisions/<int:step>/artifacts")
def artifacts(name, step):
    env = next((e for e in local_catalog()["environments"] if e["name"] == name), None)
    if not env or not 1 <= step <= len(env["revisions"]):
        return jsonify(error="Revision not found. Refresh the data."), 404
    revision = env["revisions"][step - 1]
    if request.args.get("ref") != revision["ref"]:
        return jsonify(error="History has changed. Refresh and try again."), 409
    folder = _artifact_folder(revision["raw"])
    result = {"decision": None, "validation": None, "diff": None, "result": None, "warnings": []}
    if not folder:
        result["warnings"].append("No local evolution artifacts for this batch. The history summary is still available.")
        return jsonify(result)
    for key, filename in (
        ("decision", "decision.json"), ("validation", "validation.json"),
        ("diff", "revision.diff"), ("result", "result.json"),
    ):
        path = (folder / filename).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            result["warnings"].append(f"{filename} unavailable")
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("Artifact exceeds 4 MB and was not loaded")
            value = path.read_text(encoding="utf-8") if key == "diff" else _read_json(path)
            if key != "diff" and not isinstance(value, dict):
                raise ValueError("Expected an artifact object")
            result[key] = value
        except (OSError, ValueError) as exc:
            result["warnings"].append(f"{filename}: {exc}")
    # A batch may have been rerun: never label another environment/edit's evidence as this revision.
    decision, publication = result["decision"] or {}, result["result"] or {}
    if (decision.get("environment") not in (None, name)
            or decision.get("action") not in (None, revision["action"])
            or publication.get("edit_id") not in (None, revision["raw"].get("edit_id"))):
        return jsonify(decision=None, validation=None, diff=None, result=None,
                       warnings=["Batch artifacts do not match this revision and were not displayed."])
    return jsonify(result)


def create_app(*, registry=None, evolution_dir=None, root=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024
    if root:
        app.config["ENV_EVO_ROOT"] = str(root)
    if registry:
        app.config["ENV_EVO_REGISTRY"] = str(Path(registry).resolve())
    if evolution_dir:
        app.config["ENV_EVO_HISTORY_DIR"] = str(Path(evolution_dir).resolve())
    app.register_blueprint(env_evo_bp, url_prefix="/env-evo")
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", help="Path to environment_config.json")
    parser.add_argument("--evolution-dir", help="Path to the envs/evolution directory")
    parser.add_argument("--port", type=int, default=5003)
    args = parser.parse_args()
    create_app(registry=args.registry, evolution_dir=args.evolution_dir).run(
        host="127.0.0.1", port=args.port, debug=False,
    )
