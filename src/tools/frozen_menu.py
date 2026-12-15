"""Pin the published menu even if typing.Literal/Union changed order after import.

The frozen digest is always authoritative. ONLY the order of schema choices
may be restored, and only when the entire resulting menu hashes identically.
"""
from __future__ import annotations

from copy import deepcopy

from src.utils.hashing import sha256_json


class MenuMismatch(ValueError):
    pass


_ENUM = {"enum"}
_UNION = {"anyOf", "oneOf", "type"}


def _groups(value, fields):
    if isinstance(value, dict):
        for key in sorted(value):
            child = value[key]
            if key in fields and isinstance(child, list) and len(child) > 1:
                yield child
            if key != "enum":
                yield from _groups(child, fields)
    elif isinstance(value, list):
        for item in value:
            yield from _groups(item, fields)


def _rank(value):
    # Nested choices may themselves be permuted. Rank by an order-independent
    # copy, then restore the outer list before visiting its children.
    if isinstance(value, dict):
        value = deepcopy(value)
        for group in reversed(list(_groups(value, _ENUM | _UNION))):
            group.sort(key=sha256_json)
    return sha256_json(value, strict=True)


def _order(tools, fields):
    # Positions only: this sidecar cannot introduce a new value or a type cast.
    order = []
    for group in _groups(tools, fields):
        canonical = sorted(range(len(group)), key=lambda i: _rank(group[i]))
        ranks = {index: rank for rank, index in enumerate(canonical)}
        order.append([ranks[i] for i in range(len(group))])
    return order


def enum_order(tools):
    return _order(tools, _ENUM)


def menu_order(tools):
    return {"tool_enum_order": enum_order(tools), "tool_union_order": _order(tools, _UNION)}


def _restore(tools, fields, order):
    if not isinstance(order, list):
        raise MenuMismatch("Missing frozen choice order")
    count = 0
    for i, actual in enumerate(_groups(tools, fields)):
        published = order[i] if i < len(order) else None
        if (not isinstance(published, list) or not all(type(j) is int for j in published)
                or sorted(published) != list(range(len(actual)))):
            raise MenuMismatch("Invalid tool menu permutation")
        canonical = sorted(actual, key=_rank)
        actual[:] = [canonical[j] for j in published]
        count += 1
    if count != len(order):
        raise MenuMismatch("Tool menu choice structure changed")


def pinned_menu(tools, metadata, *, archived_orders=None):
    identity = metadata.get("input_identity") or {}
    expected = identity.get("component_hashes", {}).get("tools")
    if expected is None and (identity.get("version") == 2 or "tool_enum_order" in metadata
                             or "tool_union_order" in metadata):
        raise MenuMismatch("Missing frozen tool hash")
    if expected is None or sha256_json(tools, strict=True) == expected:
        return tools
    archive = (archived_orders or {}).get(expected, {})
    if isinstance(archive, list):  # Older sidecars carried only the Literal order.
        archive = {"tool_enum_order": archive}
    restored = deepcopy(tools)
    union = metadata.get("tool_union_order", archive.get("tool_union_order"))
    if union is not None:
        _restore(restored, _UNION, union)
    _restore(restored, _ENUM, metadata.get("tool_enum_order", archive.get("tool_enum_order")))
    if sha256_json(restored, strict=True) != expected:
        raise MenuMismatch("Tool menu differs beyond schema choice order")
    return restored
