"""Sketch loading and management utilities."""

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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


def _render_sketches_by_domain(sketches: List[dict], notes: Optional[Dict[str, str]] = None) -> str:
    """Render a list of sketch dicts as a domain-grouped Markdown summary, with one optional extra line per env."""
    by_domain: Dict[str, List[Tuple[str, str, str, str]]] = {}
    for sketch in sketches:
        name = sketch.get("name") or "Unknown"
        description = (sketch.get("description") or "").strip()
        domain = sketch.get("domain") or "uncategorized"
        tools = ", ".join(t.get("name", "") for t in sketch.get("tools") or [] if isinstance(t, dict))
        by_domain.setdefault(domain, []).append((name, description, tools, (notes or {}).get(name, "")))

    if not by_domain:
        return "No existing environments. This is the first environment to be generated."

    sections = []
    for domain in sorted(by_domain):
        lines = [f"## Domain: {domain}"]
        for name, description, tools, note in sorted(by_domain[domain]):
            line = f"- **{name}**: {description}" if description else f"- **{name}**"
            if tools:
                line += f"\n  - Tools: {tools}"
            if note:
                line += f"\n  - {note}"
            lines.append(line)
        sections.append("\n".join(lines))

    return "\n\n".join(sections)


def load_sketches_from_config(
    config_path: Path,
    sketch_folder: Path,
    notes: Optional[Dict[str, str]] = None,
    env_names: Optional[List[str]] = None,
) -> str:
    """Render registered environment sketches, optionally restricted by name."""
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
    selected = registry if env_names is None else {
        name: registry[name] for name in env_names if name in registry
    }
    for env_name in selected:
        sketch_path = sketch_folder / f"{env_name}.json"
        if not sketch_path.exists():
            logger.warning("⚠️ Skipping %s: sketch not found at %s", env_name, sketch_path)
            continue
        try:
            sketch = json.loads(sketch_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("Skipping unreadable sketch %s: %s", sketch_path, e)
            continue
        sketch.setdefault("name", env_name)
        sketches.append(sketch)

    return _render_sketches_by_domain(sketches, notes)
