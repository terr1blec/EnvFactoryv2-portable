"""Row paths stay relative to the repo/data root so exported datasets move between machines."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def data_root() -> Path:
    return Path(os.environ.get("TOOLAGENT_ROOT") or ROOT).resolve()


def portable_path(path: str | Path | None) -> str | None:
    """Relative to the data root when under it; anything else is kept as given."""
    if not path:
        return path
    candidate = Path(path)
    try:
        return candidate.resolve().relative_to(data_root()).as_posix()
    except ValueError:
        return str(path)


def resolve_data_path(path: str | Path) -> str:
    """Absolute paths (old rows) pass through; relative ones resolve against the data root."""
    candidate = Path(path)
    if candidate.is_absolute():
        return str(candidate)
    resolved = data_root() / candidate
    if not resolved.exists():
        raise FileNotFoundError(f"{resolved} does not exist; set TOOLAGENT_ROOT to the folder that holds `{candidate.parts[0]}/`")
    return str(resolved)
