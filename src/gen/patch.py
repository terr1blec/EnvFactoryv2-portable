"""Exact, baseline-bound JSON changes shared by revision guards and repair plans."""

from copy import deepcopy
import json


def same_json(left, right):
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def at(value, path):
    for key in path:
        value = value[key]
    return value


def resolve_arguments(value, results):
    """Forward a previous public result through literal JSON path arrays."""
    if isinstance(value, dict):
        if "$result" in value:
            if (set(value) != {"$result", "path"} or type(value["$result"]) is not int
                    or not 0 <= value["$result"] < len(results) or not isinstance(value["path"], list)
                    or any(not isinstance(k, str) and type(k) is not int for k in value["path"])):
                raise ValueError("A wire reference needs a preceding $result index and literal path array")
            result = results[value["$result"]]
            try:
                return deepcopy(at(result, value["path"]))
            except (KeyError, IndexError, TypeError) as exc:
                raise ValueError(f"Result {value['$result']} has no path {value['path']}; it returned: "
                                 + json.dumps(result, ensure_ascii=False, default=str)[:1800]) from exc
        return {key: resolve_arguments(item, results) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_arguments(item, results) for item in value]
    return value


def apply_delta(original, delta):
    """Apply explicit leaf changes; no wildcards, root replacement, or overlapping paths."""
    result, paths = deepcopy(original), []
    if not isinstance(delta, (list, tuple)) or len(delta) > 64:
        raise ValueError("A JSON delta must contain at most 64 changes")
    for edit in delta:
        if (not isinstance(edit, dict) or set(edit) != {"path", "before_present", "before", "after_present", "after"}
                or type(edit["before_present"]) is not bool or type(edit["after_present"]) is not bool):
            raise ValueError("Each delta needs path, before/after_present booleans and before/after values")
        path = edit["path"]
        if (not isinstance(path, list) or not path or len(path) > 24
                or any(not isinstance(k, str) and type(k) is not int for k in path)
                or any(type(k) is int and k < 0 for k in path)):
            raise ValueError("Delta paths must be nonempty arrays of literal keys/indices")
        if any(path[:len(p)] == p or p[:len(path)] == path for p in paths):
            raise ValueError("Delta paths may not overlap")
        paths.append(path)
        parent = result
        try:
            for key in path[:-1]:
                parent = parent[key]
            key = path[-1]
            if isinstance(parent, dict) and isinstance(key, str):
                present = key in parent
            elif isinstance(parent, list) and type(key) is int and key <= len(parent):
                present = key < len(parent)
                if not edit["after_present"]:
                    raise ValueError("List deletion is not a leaf change")
            else:
                raise ValueError("Delta parent/key does not exist")
            if present != edit["before_present"] or (present and not same_json(parent[key], edit["before"])):
                raise ValueError(f"Delta baseline does not match at {path}")
            if edit["after_present"]:
                json.dumps(edit["after"], allow_nan=False)
                if isinstance(parent, list) and key == len(parent):
                    parent.append(deepcopy(edit["after"]))
                else:
                    parent[key] = deepcopy(edit["after"])
            elif present:
                del parent[key]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"Invalid delta path: {path}") from exc
    return result
