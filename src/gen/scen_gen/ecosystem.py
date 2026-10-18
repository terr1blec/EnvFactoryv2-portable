"""Named, reusable ecosystems; the environment registry owns implementation paths."""

import json
import os
import re
import tempfile
from pathlib import Path


_ENVIRONMENT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9]*")


def validate_ecosystem(raw: dict) -> dict:
    """The same four-field contract serves agent output and registry entries."""
    if not isinstance(raw, dict):
        raise ValueError("ecosystem must be a JSON object")
    name = raw.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name):
        raise ValueError("ecosystem name must start with a letter and contain only letters, digits, _ or -")
    description = raw.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValueError("ecosystem description must be non-empty prose")
    keywords = raw.get("keywords")
    if (not isinstance(keywords, list) or not keywords
            or any(not isinstance(k, str) or not k.strip() for k in keywords)):
        raise ValueError("ecosystem keywords must be a non-empty array of phrases")
    environments = raw.get("environments")
    if (not isinstance(environments, dict) or not environments
            or any(not isinstance(k, str) or not _ENVIRONMENT_NAME.fullmatch(k)
                   or not isinstance(v, str) or not v.strip() for k, v in environments.items())):
        raise ValueError(
            "ecosystem environments must map alphanumeric environment names "
            "starting with a letter to responsibility descriptions"
        )
    lowered = [name.lower() for name in environments]
    if len(lowered) != len(set(lowered)):
        raise ValueError("ecosystem environment names must be unique ignoring case")
    return {
        "name": name, "description": description.strip(),
        "keywords": list(dict.fromkeys(k.strip() for k in keywords)),
        "environments": {k: v.strip() for k, v in environments.items()},
    }


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate ecosystem registry key: {key!r}")
        result[key] = value
    return result


def load_ecosystems(path: str | Path) -> dict:
    """Missing registry means first use; malformed registries fail without being overwritten."""
    path = Path(path)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(raw, dict):
        raise ValueError("ecosystem registry must be a JSON object keyed by unique name")
    result = {}
    for name, value in raw.items():
        if not isinstance(value, dict):
            raise ValueError(f"ecosystem {name!r} must be an object")
        if "name" in value and value["name"] != name:
            raise ValueError(f"ecosystem name does not match registry key {name!r}")
        result[name] = validate_ecosystem({**value, "name": name})
    return result


def save_ecosystems(path: str | Path, registry: dict) -> None:
    """Publish a fully validated maintenance result with one registry write."""
    normalized = {}
    for name, value in registry.items():
        if value.get("name", name) != name:
            raise ValueError(f"ecosystem name does not match registry key {name!r}")
        normalized[name] = validate_ecosystem({**value, "name": name})
    payload = {name: {k: v for k, v in entry.items() if k != "name"}
               for name, entry in normalized.items()}
    write_ecosystem_json(path, payload)


def write_ecosystem_json(path: str | Path, payload: dict) -> None:
    """Write maintenance state atomically; one maintenance process owns the files."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False) as output:
            temporary = Path(output.name)
            json.dump(payload, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def usable_ecosystems(registry: dict, admitted: list[str], max_envs: int) -> dict:
    available = set(admitted)
    return {name: spec for name, spec in registry.items()
            if len(spec["environments"]) <= max_envs
            and set(spec["environments"]) <= available}


def covered_environments(registry: dict) -> set[str]:
    return {env for spec in registry.values() for env in spec["environments"]}


def load_pending(path: str | Path) -> dict:
    path = Path(path)
    if not path.exists():
        return {"pending": {}, "last_planned": [], "checked_ecosystems": {}}
    state = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(state, dict) or not isinstance(state.get("pending"), dict)
            or any(not isinstance(k, str) or not isinstance(v, str)
                   for k, v in state["pending"].items())
            or not isinstance(state.get("last_planned"), list)
            or any(not isinstance(n, str) for n in state["last_planned"])):
        raise ValueError("Invalid ecosystem queue: expected pending reasons and last_planned names")
    checked = state.setdefault("checked_ecosystems", {})
    if (not isinstance(checked, dict)
            or any(not isinstance(env, str) or not isinstance(names, list)
                   or any(not isinstance(name, str) for name in names)
                   for env, names in checked.items())):
        raise ValueError("checked_ecosystems must map environment names to lists of ecosystem names")
    return state


def read_target_counts(task_root: str | Path) -> dict[str, int]:
    """Count scheduling attempts across batch folders, not the union of unexecuted future phases."""
    counts = {}
    for path in Path(task_root).glob("*/run.json"):
        try:
            batch = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for chain in batch.get("chains", []) if isinstance(batch, dict) else []:
            target = chain.get("target_env")
            if isinstance(target, str) and target:
                counts[target] = counts.get(target, 0) + 1
    return counts


def read_prior_storylines(task_root: str | Path, target: str, exclude: Path, limit: int = 8) -> list[str]:
    """The newest other plans opening on `target`: persona and first event, so a new plan can differ."""
    plans = []
    for path in Path(task_root).glob("*/plan.json"):
        if path.parent == exclude:
            continue
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
            if target in plan["phases"][0]["envs"]:
                plans.append((path.stat().st_mtime, str(plan["persona"]), str(plan["phases"][0]["event"])))
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
    return [f"{' '.join(persona.split())[:160]} | {' '.join(event.split())[:240]}"
            for _, persona, event in sorted(plans, reverse=True)[:limit]]


def least_scheduled(names: list[str], counts: dict[str, int], rng) -> str:
    minimum = min(counts.get(name, 0) for name in names)
    return rng.choice(sorted(name for name in names if counts.get(name, 0) == minimum))


def render_ecosystem(spec: dict) -> str:
    if not spec:
        return ""
    return "\n".join([
        f"Ecosystem: {spec['name']}", spec["description"],
        "Keywords: " + ", ".join(spec["keywords"]),
        "Environment responsibilities:",
        *(f"- {name}: {role}" for name, role in spec["environments"].items()),
    ])
