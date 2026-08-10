"""Structural diff for JSON-like values (dicts, lists, scalars).

Produces a flat list of human-readable change lines describing how ``old`` became ``new``:

    ~ path: <old> -> <new>     a value changed
    + path: <new>              a key / list item was added
    - path: <old>              a key / list item was removed

Paths are dotted for dict keys and bracketed for list items. Lists of objects are matched by
a stable identity field (``id`` or a ``*_id`` key) when every item carries a unique one, so an
insert / delete / reorder shows up as a single add/remove rather than a cascade of spurious
positional changes. Lists without such a key fall back to index-based matching.
"""

import difflib
import json
from typing import Any, List, Optional


def unified_text_diff(old: str, new: str, fromfile: str = "prior", tofile: str = "revised") -> str:
    """Unified diff of two texts; empty string when there is no textual change."""
    return "\n".join(
        difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile=fromfile, tofile=tofile, lineterm="")
    )


def _list_identity_key(items: List[Any]) -> Optional[str]:
    """Return a field that uniquely identifies every item in ``items``, or None.

    Prefers ``id``; otherwise the first ``*_id`` key. The key qualifies only if it is present
    on every item and its values are unique (so it can pair items across the two lists).
    """
    if not items or not all(isinstance(x, dict) for x in items):
        return None
    candidates = ["id"] + [k for k in items[0] if k.endswith("_id")]
    for key in candidates:
        if all(key in x for x in items):
            values = [x[key] for x in items]
            if len(set(values)) == len(values):
                return key
    return None


def diff_dict(old: Any, new: Any, path: str = "") -> List[str]:
    """Recursively diff two JSON-like values into readable ``~``/``+``/``-`` change lines."""
    changes: List[str] = []

    if isinstance(old, dict) and isinstance(new, dict):
        old = {str(k): v for k, v in old.items()}
        new = {str(k): v for k, v in new.items()}
        for key in sorted(old.keys() | new.keys()):
            child = f"{path}.{key}" if path else str(key)
            if key not in old:
                changes.append(f"+ {child}: {json.dumps(new[key], ensure_ascii=False)}")
            elif key not in new:
                changes.append(f"- {child}: {json.dumps(old[key], ensure_ascii=False)}")
            else:
                changes.extend(diff_dict(old[key], new[key], child))

    elif isinstance(old, list) and isinstance(new, list):
        # Match list items by identity when both sides expose a stable key; else by index.
        key = _list_identity_key(old) or _list_identity_key(new)
        if key and all(isinstance(x, dict) and key in x for x in (*old, *new)):
            changes.extend(_diff_keyed_list(old, new, key, path))
        else:
            changes.extend(_diff_indexed_list(old, new, path))

    elif old != new:
        changes.append(
            f"~ {path}: {json.dumps(old, ensure_ascii=False)} -> {json.dumps(new, ensure_ascii=False)}"
        )

    return changes


def _diff_keyed_list(old: List[dict], new: List[dict], key: str, path: str) -> List[str]:
    """Diff two lists of dicts by matching items on ``key`` rather than position."""
    changes: List[str] = []
    old_map = {x[key]: x for x in old}
    new_map = {x[key]: x for x in new}
    for ident in sorted(old_map.keys() | new_map.keys(), key=lambda v: json.dumps(v, sort_keys=True, default=str)):
        child = f"{path}[{key}={ident}]"
        if ident not in old_map:
            changes.append(f"+ {child}: {json.dumps(new_map[ident], ensure_ascii=False)}")
        elif ident not in new_map:
            changes.append(f"- {child}: {json.dumps(old_map[ident], ensure_ascii=False)}")
        else:
            changes.extend(diff_dict(old_map[ident], new_map[ident], child))
    return changes


def _diff_indexed_list(old: list, new: list, path: str) -> List[str]:
    """Diff two lists positionally (fallback for primitives / id-less dicts)."""
    changes: List[str] = []
    for i in range(max(len(old), len(new))):
        child = f"{path}[{i}]"
        if i >= len(old):
            changes.append(f"+ {child}: {json.dumps(new[i], ensure_ascii=False)}")
        elif i >= len(new):
            changes.append(f"- {child}: {json.dumps(old[i], ensure_ascii=False)}")
        else:
            changes.extend(diff_dict(old[i], new[i], child))
    return changes
