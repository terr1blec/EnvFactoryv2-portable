"""Sketch loading and management utilities."""

import json
import logging
from pathlib import Path
from typing import Dict, List, Tuple

logger = logging.getLogger(__name__)


def load_sketch(env_name: str, sketch_folder: Path) -> dict:
    """Load a single environment's sketch (name/description/domain/...) from disk.

    Returns an empty sketch (with ``name`` filled in) when the file is missing or
    unreadable, so callers can render a placeholder rather than crash.
    """
    sketch_path = Path(sketch_folder) / f"{env_name}.json"
    try:
        sketch = json.loads(sketch_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        logger.warning("Sketch not found for %s at %s", env_name, sketch_path)
        sketch = {}
    sketch.setdefault("name", env_name)
    return sketch


def _render_sketches_by_domain(sketches: List[dict]) -> str:
    """Render a list of sketch dicts as a domain-grouped Markdown summary."""
    by_domain: Dict[str, List[Tuple[str, str]]] = {}
    for sketch in sketches:
        name = sketch.get("name") or "Unknown"
        description = (sketch.get("description") or "").strip()
        domain = sketch.get("domain") or "uncategorized"
        by_domain.setdefault(domain, []).append((name, description))

    if not by_domain:
        return "No existing environments. This is the first environment to be generated."

    sections = []
    for domain in sorted(by_domain):
        lines = [f"## Domain: {domain}"]
        for name, description in sorted(by_domain[domain]):
            lines.append(f"- **{name}**: {description}" if description else f"- **{name}**")
        sections.append("\n".join(lines))

    return "\n\n".join(sections)


def load_sketches_from_config(config_path: Path, sketch_folder: Path) -> str:
    """Render the sketches of environments registered in the environment config.

    Reads the environment config (a JSON object mapping each environment name to
    a path), then loads each registered environment's sketch from
    `<sketch_folder>/<env_name>.json` and groups them by domain. Only environments
    listed in the config are included.

    Args:
        config_path: Path to the environment config JSON file.
        sketch_folder: Path to the folder containing sketch JSON files.

    Returns:
        A formatted string of sketches grouped by domain, or a message
        indicating no environments are registered yet.
    """
    config_path = Path(config_path)
    sketch_folder = Path(sketch_folder)
    try:
        registry = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("Could not read environment config %s: %s", config_path, e)
        registry = {}
    if not isinstance(registry, dict):
        registry = {}

    sketches: List[dict] = []
    for env_name in registry:
        sketch_path = sketch_folder / f"{env_name}.json"
        if not sketch_path.exists():
            logger.warning("Skipping %s: sketch not found at %s", env_name, sketch_path)
            continue
        try:
            sketch = json.loads(sketch_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Skipping unreadable sketch %s: %s", sketch_path, e)
            continue
        sketch.setdefault("name", env_name)
        sketches.append(sketch)

    return _render_sketches_by_domain(sketches)
