"""Transactional state authoring. No business tools, clocks, or inferred permissions.

Environment modules opt in with AUTHORING_POLICY (seed/advance path prefixes,
protected prefixes, keyed collections) and optional validate_authoring hook.
Paths are JSON pointers; '*' matches one segment in policies, never in edits.
"""

from copy import deepcopy
import json
import re


def parts(path: str) -> list[str]:
    if not isinstance(path, str) or (path and not path.startswith("/")):
        raise ValueError("Use a JSON pointer, e.g. /profile/first_name.")
    return [p.replace("~1", "/").replace("~0", "~") for p in path[1:].split("/")] if path else []


def read(value, path: str):
    for key in parts(path):
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def matches(path: tuple, prefix: str) -> bool:
    expected = parts(prefix)
    return len(path) >= len(expected) and all(a == "*" or a == b for a, b in zip(expected, path))


def overlaps(path: tuple, prefix: str) -> bool:
    """Replacing an ancestor must not bypass protection of a nested field."""
    return all(a == "*" or a == b for a, b in zip(parts(prefix), path))


def changes(before, after, path=()):
    """Changed leaves, including added/removed objects and list entries."""
    if isinstance(before, dict) and isinstance(after, dict):
        for key in before.keys() | after.keys():
            if key not in before or key not in after:
                value = after[key] if key in after else before[key]
                yield from leaves(value, path + (key,))
            else:
                yield from changes(before[key], after[key], path + (key,))
    elif isinstance(before, list) and isinstance(after, list):
        for i in range(max(len(before), len(after))):
            if i >= len(before) or i >= len(after):
                yield from leaves(after[i] if i < len(after) else before[i], path + (str(i),))
            else:
                yield from changes(before[i], after[i], path + (str(i),))
    elif before != after:
        yield path


def leaves(value, path):
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from leaves(item, path + (key,))
    elif isinstance(value, list) and value:
        for i, item in enumerate(value):
            yield from leaves(item, path + (str(i),))
    else:
        yield path


def replace(value, path, replacement):
    keys = parts(path)
    if not keys or "*" in keys:
        raise ValueError("Whole-world replacement and wildcard edits are not allowed.")
    parent = value
    for key in keys[:-1]:
        parent = parent[int(key)] if isinstance(parent, list) else parent[key]
    key = int(keys[-1]) if isinstance(parent, list) else keys[-1]
    parent[key]  # replacement cannot invent fields
    parent[key] = deepcopy(replacement)


class WorldAuthor:
    """One invocation's private candidate, scoped to explicit writable environments."""

    def __init__(self, manager, state: dict, envs: list[str], mode: str):
        if mode not in {"seed", "advance"}:
            raise ValueError(f"Unknown authoring mode: {mode}")
        self.manager, self.mode = manager, mode
        self.baseline = deepcopy(state)
        self.state = deepcopy(state)
        self.policies = {env: manager.authoring_policy(env) for env in envs}
        if not envs or any(env not in state for env in envs):
            raise ValueError("Authoring requires bound environments present in the baseline.")
        for env, policy in self.policies.items():
            if not isinstance(policy, dict) or set(policy) - {"seed", "advance", "protected", "collections"}:
                raise ValueError(f"Invalid AUTHORING_POLICY for {env}")
            for kind in ("seed", "advance", "protected"):
                prefixes = policy.get(kind, [])
                if not isinstance(prefixes, list) or any(not parts(p) for p in prefixes):
                    raise ValueError(f"{env} policy {kind} must contain non-root JSON pointers")
            for path, spec in policy.get("collections", {}).items():
                if not parts(path) or not isinstance(spec.get("key"), str):
                    raise ValueError(f"Invalid collection policy at {env}{path}")
                read(state[env], path)
                if spec.get("counter"):
                    counter = read(state[env], spec["counter"])
                    if type(counter) is not int:
                        raise ValueError(f"Counter must be an integer at {env}{spec['counter']}")

    def inspect(self, env: str, path: str = "", offset: int = 0, limit: int = 20,
                snapshot: str = "candidate") -> dict:
        if snapshot not in {"candidate", "baseline"}:
            raise ValueError("snapshot must be candidate or baseline")
        if not isinstance(offset, int) or offset < 0 or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("offset >= 0 and 1 <= limit <= 50 required")
        source = self.state if snapshot == "candidate" else self.baseline
        value = read(source[env], path)
        total = len(value) if isinstance(value, (dict, list, str)) else 1
        if isinstance(value, dict):
            value = dict(list(value.items())[offset:offset + limit])
        elif isinstance(value, list):
            value = value[offset:offset + limit]
        elif isinstance(value, str):
            # Strings use character offsets and a fixed bounded page.
            value = value[offset:offset + 4000]
        elif offset:
            raise ValueError("Scalar values do not support offsets")
        result = {"env": env, "path": path, "value": deepcopy(value), "total": total,
                  "next_offset": offset + (4000 if isinstance(value, str) else limit)
                  if offset + (4000 if isinstance(value, str) else limit) < total else None}
        if len(json.dumps(result)) > 20000:
            return {"env": env, "path": path, "error": "Page too large; inspect child paths or use limit=1.",
                    "keys": list(value)[:50] if isinstance(value, dict) else [], "total": total}
        return result

    def apply(self, edits: list[dict]) -> dict:
        if not isinstance(edits, list) or not 1 <= len(edits) <= 50:
            raise ValueError("Provide between 1 and 50 edits in one atomic batch.")
        candidate = deepcopy(self.state)
        automatic = {env: set() for env in self.policies}
        for edit in edits:
            if not isinstance(edit, dict) or set(edit) - {"env", "op", "path", "key", "value"}:
                raise ValueError("Invalid edit fields")
            env, path, op = edit["env"], edit["path"], edit["op"]
            if env not in self.policies:
                raise ValueError(f"{env} is not writable in this invocation")
            policy = self.policies[env]
            keys = tuple(parts(path))
            if not keys or "*" in keys:
                raise ValueError("An edit must target one concrete schema path")
            if not any(matches(keys, prefix) for prefix in policy.get(self.mode, [])):
                raise ValueError(f"{env}{path} is not writable in {self.mode} mode")
            collections = policy.get("collections", {})
            if op == "replace":
                if path in collections:
                    raise ValueError("Use upsert for keyed collections; replacing a collection is not allowed")
                replace(candidate[env], path, edit["value"])
            elif op == "upsert":
                spec = collections.get(path)
                if not spec:
                    raise ValueError(f"No keyed collection declared at {path}")
                key, row = str(edit["key"]), deepcopy(edit["value"])
                if not isinstance(row, dict) or str(row.get(spec["key"])) != key:
                    raise ValueError(f"Row {spec['key']} must match the upsert key")
                rows = read(candidate[env], path)
                if isinstance(rows, dict):
                    rows[key] = row
                elif isinstance(rows, list):
                    index = next((i for i, r in enumerate(rows) if str(r[spec["key"]]) == key), len(rows))
                    if index == len(rows):
                        rows.append(row)
                    else:
                        rows[index] = row
                else:
                    raise ValueError("Declared collection is not a list or dictionary")
            else:
                raise ValueError("op must be replace or upsert")
        for env, policy in self.policies.items():
            # Validate author-controlled deltas BEFORE applying runtime-owned counters.
            self._permissions(env, self.state[env], candidate[env], set())
            for path, spec in policy.get("collections", {}).items():
                rows = read(candidate[env], path)
                values = list(rows.values()) if isinstance(rows, dict) else rows
                ids = [str(row[spec["key"]]) for row in values]
                if len(ids) != len(set(ids)) or (isinstance(rows, dict) and set(rows) != set(ids)):
                    raise ValueError(f"Inconsistent row keys at {env}{path}")
                counter = spec.get("counter")
                if counter:
                    floor = max([int(m.group(1)) + 1 for key in ids if (m := re.search(r"(\d+)$", key))] or [0])
                    replace(candidate[env], counter, max(read(candidate[env], counter), floor))
                    automatic[env].add(tuple(parts(counter)))
            candidate[env] = self.manager.canonicalize_config(env, candidate[env])
            self._permissions(env, self.state[env], candidate[env], automatic[env])
            self.manager.validate_authoring(env, self.baseline[env], candidate[env], self.mode)
        self.state = candidate
        return {"status": "applied", "edits": len(edits)}

    def _permissions(self, env, before, after, automatic):
        policy = self.policies[env]
        for path in changes(before, after):
            if path in automatic:
                continue
            if (any(overlaps(path, p) for p in policy.get("protected", []))
                    or path[:1] in {("current_time",), ("current_date",)}
                    or any(path == tuple(parts(s["counter"])) for s in policy.get("collections", {}).values() if s.get("counter"))
                    or not any(matches(path, p) for p in policy.get(self.mode, []))):
                raise ValueError(f"Protected change: {env}/{'/'.join(path)}")

    def validate(self):
        for env in self.policies:
            self.manager.validate_authoring(env, self.baseline[env], self.state[env], self.mode)
