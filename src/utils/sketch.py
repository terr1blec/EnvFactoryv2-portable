"""Sketch loading and management utilities."""

import json
import logging
import re
from pathlib import Path
from typing import Dict, List, Tuple

logger = logging.getLogger(__name__)

# Field/parameter types a sketch may use (mirrors the draft design constraints).
SKETCH_FIELD_TYPES = {"string", "integer", "float", "boolean", "list", "dict"}

_PASCAL_CASE = re.compile(r"[A-Z][A-Za-z0-9]*$")
_SNAKE_CASE = re.compile(r"[a-z][a-z0-9_]*$")


def _base_type(type_hint: str) -> str:
    """Return the unqualified base of a (possibly qualified) type, e.g. 'list[string]' -> 'list'."""
    return str(type_hint).split("[", 1)[0].strip().lower()


def validate_sketch(sketch: dict) -> None:
    """Validate a draft sketch against the build contract.

    Raises ValueError with an actionable message on the first violation so the
    pipeline's retry loop can feed it back to the draft agent. Checks structure,
    naming conventions (PascalCase entities, snake_case fields/tools/params, no
    leading underscore or hyphen), and that every type is in SKETCH_FIELD_TYPES.
    """
    if not isinstance(sketch, dict):
        raise ValueError("The <sketch> content must be a single JSON object.")

    name = sketch.get("name")
    if not name or not isinstance(name, str):
        raise ValueError("The sketch must include a non-empty string `name`.")
    if not _PASCAL_CASE.match(name):
        raise ValueError(
            f"Sketch `name` must be PascalCase letters/digits with no underscore or hyphen: got {name!r}."
        )

    if not sketch.get("domain") or not isinstance(sketch.get("domain"), str):
        raise ValueError("The sketch must include a non-empty string `domain`.")

    entities = sketch.get("entities")
    if not isinstance(entities, list) or not entities:
        raise ValueError("The sketch must include a non-empty `entities` list.")
    tools = sketch.get("tools")
    if not isinstance(tools, list) or not tools:
        raise ValueError("The sketch must include a non-empty `tools` list.")

    for entity in entities:
        if not isinstance(entity, dict) or not entity.get("name"):
            raise ValueError("Each entity must be an object with a non-empty `name`.")
        ename = entity["name"]
        if not _PASCAL_CASE.match(ename):
            raise ValueError(f"Entity name must be PascalCase: got {ename!r}.")
        fields = entity.get("fields")
        if not isinstance(fields, list) or not fields:
            raise ValueError(f"Entity {ename!r} must have a non-empty `fields` list.")
        for fld in fields:
            if not isinstance(fld, dict) or not fld.get("name"):
                raise ValueError(f"Each field of entity {ename!r} must be an object with a `name`.")
            fname = fld["name"]
            if not _SNAKE_CASE.match(fname):
                raise ValueError(
                    f"Field name must be snake_case with no leading underscore/hyphen: got {fname!r} in {ename!r}."
                )
            if _base_type(fld.get("type", "")) not in SKETCH_FIELD_TYPES:
                raise ValueError(
                    f"Field {fname!r} in {ename!r} has invalid type {fld.get('type')!r}; "
                    f"use one of {sorted(SKETCH_FIELD_TYPES)} (optionally qualified, e.g. list[string])."
                )

    for tool in tools:
        if not isinstance(tool, dict) or not tool.get("name"):
            raise ValueError("Each tool must be an object with a non-empty `name`.")
        tname = tool["name"]
        if not _SNAKE_CASE.match(tname):
            raise ValueError(f"Tool name must be snake_case with no leading underscore/hyphen: got {tname!r}.")
        params = tool.get("parameters", [])
        if not isinstance(params, list):
            raise ValueError(f"Tool {tname!r} `parameters` must be a list.")
        for param in params:
            if not isinstance(param, dict) or not param.get("name"):
                raise ValueError(f"Each parameter of tool {tname!r} must be an object with a `name`.")
            pname = param["name"]
            if not _SNAKE_CASE.match(pname):
                raise ValueError(f"Parameter name must be snake_case: got {pname!r} in tool {tname!r}.")
            if _base_type(param.get("type", "")) not in SKETCH_FIELD_TYPES:
                raise ValueError(
                    f"Parameter {pname!r} in tool {tname!r} has invalid type {param.get('type')!r}; "
                    f"use one of {sorted(SKETCH_FIELD_TYPES)}."
                )

    guidelines = sketch.get("design_guidelines")
    if not isinstance(guidelines, list) or not guidelines:
        raise ValueError("The sketch must include a non-empty `design_guidelines` list of strings.")
    for guideline in guidelines:
        if not isinstance(guideline, str) or not guideline.strip():
            raise ValueError("Each `design_guidelines` item must be a non-empty string.")


def load_sketches_by_domain(sketch_folder: Path) -> str:
    """Render existing environment sketches as a domain-grouped summary.

    Args:
        sketch_folder: Path to the folder containing sketch JSON files.

    Returns:
        A formatted string of sketches grouped by domain, or a message
        indicating no sketches exist.
    """
    by_domain: Dict[str, List[Tuple[str, str]]] = {}

    for sketch_file in sorted(sketch_folder.glob("*.json")):
        try:
            sketch = json.loads(sketch_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Skipping unreadable sketch %s: %s", sketch_file, e)
            continue

        name = sketch.get("name") or sketch_file.stem
        description = (sketch.get("description") or "").strip()
        domain = sketch.get("domain") or "uncategorized"
        by_domain.setdefault(domain, []).append((name, description))

    if not by_domain:
        return "(No existing environments yet. This is the first environment to be generated.)"

    sections = []
    for domain in sorted(by_domain):
        lines = [f"## Domain: {domain}"]
        for name, description in sorted(by_domain[domain]):
            lines.append(f"- **{name}**: {description}" if description else f"- **{name}**")
        sections.append("\n".join(lines))

    return "\n\n".join(sections)


def load_sketch(sketch_folder: Path, env_name: str) -> dict:
    """Load the sketch JSON for a specific environment.

    Args:
        sketch_folder: Path to the folder containing sketch JSON files.
        env_name: Name of the environment (without .json extension).

    Returns:
        The parsed sketch dictionary.

    Raises:
        FileNotFoundError: If the sketch file doesn't exist.
        json.JSONDecodeError: If the file contains invalid JSON.
    """
    sketch_path = sketch_folder / f"{env_name}.json"
    if not sketch_path.exists():
        raise FileNotFoundError(f"Sketch file not found: {sketch_path}")
    return json.loads(sketch_path.read_text(encoding="utf-8"))
