"""Sketch loading and management utilities."""

import json
import logging
from pathlib import Path
from typing import Dict, List, Tuple

logger = logging.getLogger(__name__)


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
