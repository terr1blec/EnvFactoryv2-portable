"""Transactional state authoring. No business tools, clocks, or inferred permissions.

Environment modules opt in with AUTHORING_POLICY (seed/advance path prefixes,
protected prefixes, keyed collections) and optional validate_authoring hook.
Paths are JSON pointers; '*' matches one segment in policies, never in edits.
"""

from copy import deepcopy
import json
import re


def validate_authoring_compatibility(manager, env: str) -> dict:
    """Validate one registered environment against the host authoring consumer.

    This is intentionally a consumer preflight: it checks the real ToolManager
    default-world serialization and WorldAuthor initialization/no-op validation,
    rather than duplicating the authoring contract in EnvGen.
    """
    state = manager.default_world(env)
    if not isinstance(state, dict):
        raise ValueError(f"{env} default world must serialize to an object")
    # Strict round-trip through the manager's authoritative schema.
    try:
        strict_state = json.loads(json.dumps(state, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{env} default world is not strict JSON") from exc
    if not _same_json_value(manager.canonicalize_config(env, deepcopy(strict_state)), strict_state):
        raise ValueError(f"{env} default world does not round-trip strictly")
    if hasattr(manager, "validate_state"):
        manager.validate_state(env, strict_state)

    # The actual consumer performs policy validation and invokes the generated
    # domain hook. Run both modes against isolated no-op candidates.
    for mode in ("seed", "advance"):
        author = WorldAuthor(manager, {env: deepcopy(state)}, [env], mode)
        author.validate()
    # Seed hands complete states to the same materializer; a default world it rejects cannot be seeded
    clock = next((state[f] for f in ("current_time", "current_date") if isinstance(state.get(f), str)),
                 "2025-01-01T00:00:00Z")
    try:
        materialize_seed_states(manager, {env: deepcopy(strict_state)}, [env], clock)
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"{env} default world fails Seed materialization: {exc}") from exc
    return {"environment": env, "status": "compatible"}


def parts(path: str) -> list[str]:
    if not isinstance(path, str) or (path and not path.startswith("/")):
        raise ValueError("Use a JSON pointer, e.g. /profile/first_name.")
    return [p.replace("~1", "/").replace("~0", "~") for p in path[1:].split("/")] if path else []


def read(value, path: str):
    for key in parts(path):
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def _row_id(row):
    """The first id-like field value of a list row."""
    return next((str(v) for k, v in row.items() if k == "id" or k.endswith("_id")), "?") if isinstance(row, dict) else "?"


def _slot(container, token: str):
    """The key or index a pointer token addresses; a list row may be named by its id field."""
    if isinstance(container, dict):
        return token
    if isinstance(container, list):
        named = next((i for i, row in enumerate(container) if isinstance(row, dict) and any(
            (name == "id" or name.endswith("_id")) and str(row[name]) == token for name in row)), None)
        if named is None:
            index = int(token)
            if index < 0:
                raise ValueError(f"negative list index {token}")
            return index
        if token.isdigit() and int(token) != named and int(token) < len(container):
            raise ValueError(
                f"/{token} is ambiguous: row id '{token}' is index {named} while index {token} is id "
                f"'{_row_id(container[int(token)])}'; address the row by its id")
        return named # A record key wins over a list index of the same spelling
    raise KeyError(token)


def resolve_pointer(state, pointer: str):
    """Resolve /Env/collection/key/... through dicts, list indexes and list rows named by id."""
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise KeyError(pointer)
    value = state
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        value = value[_slot(value, token)]
    return value


def apply_edits(state: dict, edits) -> dict:
    """A copy of `state` with pointer edits {path, value} (set or add) or {path, remove: true} applied in order."""
    if not isinstance(edits, list) or not edits or not all(isinstance(e, dict) for e in edits):
        raise ValueError('<fix> must be a non-empty JSON list of {"path": ..., "value": ...} or {"path": ..., "remove": true}')
    result = deepcopy(state)
    for edit in edits:
        path = edit.get("path")
        if set(edit) - {"path", "value", "remove"} or ("value" in edit) == bool(edit.get("remove")):
            raise ValueError(f'edit {edit!r} needs "path" plus exactly one of "value" or "remove": true')
        tokens = parts(path) if isinstance(path, str) else []
        if not tokens:
            raise ValueError(f"edit path {path!r} must be a non-root JSON pointer")
        if "" in tokens:
            raise ValueError(f"edit path {path!r} has an empty token")
        try:
            parent = result
            for token in tokens[:-1]:
                parent = parent[_slot(parent, token)]
            if tokens[-1] == "-" and isinstance(parent, dict):
                raise ValueError("'-' appends to a list only")
            if isinstance(parent, list) and tokens[-1] == "-" and "value" in edit:
                parent.append(deepcopy(edit["value"]))
            elif edit.get("remove"):
                del parent[_slot(parent, tokens[-1])]
            elif isinstance(parent, list):
                parent[_slot(parent, tokens[-1])] = deepcopy(edit["value"])
            else:
                parent[tokens[-1]] = deepcopy(edit["value"])
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError(f"edit path {path} does not apply to your last <seed> (stops at {type(exc).__name__} {exc})") from exc
    return result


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
    elif type(before) is not type(after) or before != after:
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


def _collection_ids(rows, key: str, label: str) -> list[str]:
    """The same keyed-collection invariant at initialization and after an edit."""
    if not isinstance(rows, (dict, list)):
        raise ValueError(f"{label} must be a keyed object or list")
    values = rows.values() if isinstance(rows, dict) else rows
    ids = []
    for row in values:
        if not isinstance(row, dict) or key not in row:
            raise ValueError(f"{label} row is missing key {key}")
        ids.append(str(row[key]))
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate {key} values at {label}")
    for name, row_id in zip(rows if isinstance(rows, dict) else (), ids):
        if row_id != name:
            raise ValueError(
                f"Inconsistent row keys at {label}: row {name!r} must be stored under its {key} {row_id!r}"
            )
    return ids


_ID_FIELD = re.compile(r"(?:^|_)[iI][dD]$|[a-z]Id$") # `user_id`, `ID`, `userId`; never `paid` or `valid`
_SERIAL_ID = re.compile(r"^(.*[A-Za-z][-_]?)(\d+)$")


def dangling_references(state: dict, policy: dict) -> list[str]:
    """Id fields whose value has a collection's own id pattern (Unit-12 beside Unit-1..6) but no row."""
    known = {}
    for pointer, spec in (policy.get("collections") or {}).items():
        rows = read(state, pointer)
        ids = {str(row.get(spec["key"])) for row in (rows.values() if isinstance(rows, dict) else rows or [])
               if isinstance(row, dict)}
        prefixes = {match.group(1) for value in ids if (match := _SERIAL_ID.match(value))}
        if len(prefixes) == 1 and len(ids) == sum(bool(_SERIAL_ID.match(value)) for value in ids):
            known.setdefault(prefixes.pop(), (pointer, set()))[1].update(ids)
    counters = {spec["counter"] for spec in (policy.get("collections") or {}).values() if spec.get("counter")}
    found = []

    def walk(value, path: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                child = f"{path}/{key}"
                if (isinstance(item, str) and _ID_FIELD.search(str(key)) and child not in counters
                        and (match := _SERIAL_ID.match(item)) and match.group(1) in known
                        and item not in known[match.group(1)][1]):
                    found.append(f"{child} = {item!r} has no row in {known[match.group(1)][0]}")
                else:
                    walk(item, child)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}/{index}")

    walk(state, "")
    return found


def collection_errors(policy: dict, state: dict) -> list[str]:
    """Why the state's keyed collections break the policy that Seed and Advance enforce, one line each."""
    errors = []
    for pointer, spec in (policy.get("collections") or {}).items() if isinstance(policy, dict) else ():
        try:
            _collection_ids(read(state, pointer), spec["key"], pointer)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            errors.append(str(exc))
    return errors


def _counter_floor(ids: list[str], spec: dict) -> int:
    """Derive the minimum safe counter from an environment's ID convention."""
    base = spec.get("counter_base", 10)
    offset = spec.get("counter_offset", 1)
    prefix = spec.get("counter_prefix", "")
    counter_pattern = spec.get("counter_pattern")
    if type(base) is not int or not 2 <= base <= 36:
        raise ValueError("counter_base must be an integer from 2 through 36")
    if type(offset) is not int:
        raise ValueError("counter_offset must be an integer")
    if not isinstance(prefix, str):
        raise ValueError("counter_prefix must be a string")
    if counter_pattern is not None and not isinstance(counter_pattern, str):
        raise ValueError("counter_pattern must be a string")
    suffixes = []
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyz"[:base]
    for key in ids:
        if counter_pattern is not None:
            match = re.fullmatch(counter_pattern, key)
            if match is None:
                continue
            if len(match.groups()) != 1:
                raise ValueError("counter_pattern must contain exactly one capture group")
            suffixes.append(int(match.group(1), base))
            continue
        if prefix and not key.startswith(prefix):
            continue
        key = key[len(prefix):]
        matcher = re.fullmatch if prefix else re.search
        suffix_pattern = rf"([{re.escape(alphabet)}]+)" + ("" if prefix else "$")
        match = matcher(suffix_pattern, key, flags=re.IGNORECASE)
        if match:
            suffixes.append(int(match.group(1), base))
    return max([value + offset for value in suffixes] or [0])


def _counter_value(state: dict, pointer: str, env: str) -> int:
    """An ID counter; a key not yet present in its parent object counts as 0."""
    *parent, leaf = parts(pointer)
    counters = _lookup(state, parent)
    if not isinstance(counters, dict):
        raise ValueError(f"{env} counter {pointer} has no parent object in the state")
    value = counters.get(leaf, 0)
    if type(value) is not int:
        raise ValueError(f"{env} counter {pointer} must be an integer, got {value!r}")
    return value


def _initializes_protected_collection_row(before, after, path, policy) -> bool:
    """Allow immutable fields to be initialized only on a genuinely new keyed row."""
    for pointer, spec in policy.get("collections", {}).items():
        collection_path = tuple(parts(pointer))
        if len(path) <= len(collection_path) or path[:len(collection_path)] != collection_path:
            continue
        protected = [
            tuple(parts(prefix))
            for prefix in policy.get("protected", [])
            if overlaps(path, prefix)
        ]
        # A protected collection root is read-only, not immutable-after-creation.
        if not protected or any(len(prefix) <= len(collection_path) for prefix in protected):
            return False
        before_rows = read(before, pointer)
        row_key = path[len(collection_path)]
        # A new identifier does not make replacement of an existing row a creation.
        if (isinstance(before_rows, dict) and row_key in before_rows
                or isinstance(before_rows, list) and int(row_key) < len(before_rows)):
            return False
        before_ids = set(_collection_ids(before_rows, spec["key"], pointer))
        try:
            row = after
            for key in path[:len(collection_path) + 1]:
                row = row[int(key)] if isinstance(row, list) else row[key]
        except (KeyError, IndexError, TypeError, ValueError):
            return False
        return isinstance(row, dict) and str(row.get(spec["key"])) not in before_ids
    return False


def _validate_writable_prefix(state: dict, prefix: str, label: str) -> None:
    """Require the concrete portion of a writable prefix to exist."""
    value = state
    traversed = []
    for key in parts(prefix):
        if key == "*":
            return
        traversed.append(key)
        try:
            value = value[int(key)] if isinstance(value, list) else value[key]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            path = "/" + "/".join(traversed)
            raise ValueError(f"{label} points to missing or malformed state at {path}") from exc


_MISSING = object()


def _pointer(path: tuple[str, ...]) -> str:
    """Encode path segments as one RFC 6901 pointer."""
    return "/" + "/".join(
        str(part).replace("~", "~0").replace("/", "~1")
        for part in path
    )


def _stored_as(authored, canonical, path) -> str:
    """The key canonicalization stored a dropped key's value under (a field alias), or ''."""
    for depth, key in enumerate(path):
        parent_a, parent_c = _lookup(authored, path[:depth]), _lookup(canonical, path[:depth])
        if isinstance(parent_c, dict) and key not in parent_c and isinstance(parent_a, dict):
            return next((name for name, value in parent_c.items()
                         if name not in parent_a and value == parent_a.get(key)), "")
    return ""


def _lookup(value, path):
    """Read a segment path, or _MISSING when any segment is absent."""
    for key in path:
        try:
            value = value[int(key)] if isinstance(value, list) else value[key]
        except (KeyError, IndexError, TypeError, ValueError):
            return _MISSING
    return value


def _same_json_value(left, right) -> bool:
    """Compare JSON values without Python's bool/int or int/float coercion."""
    options = {
        "sort_keys": True,
        "separators": (",", ":"),
        "ensure_ascii": False,
        "allow_nan": False,
    }
    return json.dumps(left, **options) == json.dumps(right, **options)


def changed_record_paths(before: dict, after: dict, policy: dict) -> list[str]:
    """Return stable changed record roots for a compact authoring receipt."""
    collection_paths = sorted(
        (tuple(parts(pointer)) for pointer in policy.get("collections", {})),
        key=len,
        reverse=True,
    )
    result = set()
    for path in changes(before, after):
        summarized = path
        for collection in collection_paths:
            if len(path) > len(collection) and path[:len(collection)] == collection:
                summarized = path[:len(collection) + 1]
                break
        result.add(_pointer(summarized))
    return sorted(result)


def _env_step(env: str, stage: str, step, *args):
    """Run one environment hook, naming the environment and stage in the error it raises."""
    try:
        return step(env, *args)
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"{env} {stage} failed: {type(exc).__name__}: {exc}") from exc


def materialize_seed_states(
    manager,
    states: dict,
    envs: list[str],
    effective_at: str,
) -> tuple[dict, dict]:
    """Validate privately, collecting independent failures without loading a partial world.

    Schema and clock failures block dependent checks only in that environment.
    Opaque domain validators remain atomic: never repair or probe modified states
    to discover their next error.
    """
    expected = set(envs)
    if not expected or set(states) != expected:
        missing = sorted(expected - set(states))
        extra = sorted(set(states) - expected)
        raise ValueError(
            "Seed states must cover exactly the new environments; "
            f"missing={missing}, extra={extra}"
        )

    result = {}
    automatic_changes = {}
    diagnostics = []

    def report(env, stage, exc, path=""):
        # Pydantic exposes every independent schema failure with exact locations.
        # Do not repeat its full input serializers in correction feedback.
        errors = getattr(exc, "errors", None)
        details = list(errors()) if callable(errors) else []
        # An exception still rejects the candidate when it has no structured details.
        if details:
            for error in details:
                location = _pointer((env, *parts(path), *error["loc"]))
                diagnostics.append(f"{location} [{stage}]: {error['msg']}")
        else:
            location = _pointer((env, *parts(path)))
            diagnostics.append(f"{location} [{stage}]: {type(exc).__name__}: {exc}")

    for env in envs:
        authored = states[env]
        stage = "schema validation"
        try:
            if not isinstance(authored, dict):
                raise ValueError(f"Seed state for {env} must be an object")
            canonical = manager.canonicalize_config(env, deepcopy(authored))
            # Preserve the existing policy: defaults/numeric widening are harmless,
            # but an authored value cannot be dropped or rewritten silently.
            mismatches = [
                path for path in changes(authored, canonical)
                if (value := _lookup(authored, path)) is not _MISSING
                and value != _lookup(canonical, path)
            ]
            if mismatches:
                for path in sorted(mismatches):
                    renamed = _stored_as(authored, canonical, path)
                    detail = f" (stored as `{renamed}`)" if renamed else ""
                    diagnostics.append(
                        f"{_pointer((env, *path))} [canonicalization]: "
                        f"not a canonical database state; canonicalization dropped or changed value{detail}"
                    )
                continue
            stage = "clock advance"
            candidate = manager.advance_state(env, canonical, effective_at)
            stage = "authoring policy"
            policy = manager.authoring_policy(env)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            report(env, stage, exc)
            continue

        collection_failed = False
        for path, spec in policy.get("collections", {}).items():
            try:
                rows = read(candidate, path)
                ids = _collection_ids(rows, spec["key"], f"{env}{path}")
                counter = spec.get("counter")
                if not counter:
                    continue
                floor = _counter_floor(ids, spec)
                previous = _counter_value(candidate, counter, env)
                *parent, leaf = parts(counter)
                counters = _lookup(candidate, parent)
                adjusted = max(previous, floor)
                counters[leaf] = adjusted
                if adjusted != previous:
                    automatic_changes[f"{env}{counter}"] = {
                        "before": previous,
                        "after": adjusted,
                    }
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                report(env, "collection/counter validation", exc, path)
                collection_failed = True
        if collection_failed:
            continue

        try:
            candidate = manager.canonicalize_config(env, candidate)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            report(env, "schema validation", exc)
            continue
        try:
            if dangling := dangling_references(candidate, policy):
                shown = dangling[:8]
                detail = "; ".join(shown)
                if len(dangling) > len(shown):
                    detail = (f"{len(dangling)} missing references; showing {len(shown)} examples: "
                              + detail + f"; {len(dangling) - len(shown)} more omitted. "
                              "Correct every missing reference, not only the displayed examples.")
                raise ValueError("references records that do not exist (create them or reference existing ids): "
                                 + detail)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            report(env, "reference validation", exc)
            continue
        try:
            manager.validate_state(env, candidate)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            report(env, "invariant check", exc)
        result[env] = candidate

    if diagnostics:
        raise ValueError("Seed validation failed (no states loaded):\n" + "\n".join(diagnostics))

    return result, {
        "status": "seeded",
        "envs": list(envs),
        "automatic_counter_adjustments": automatic_changes,
    }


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
                if not isinstance(prefixes, list) or not all(isinstance(p, str) for p in prefixes):
                    raise ValueError(
                        f"{env} policy {kind} must be a flat list of JSON-pointer strings such as "
                        f'["/orders", "/profile/name"], not a {type(prefixes).__name__} of them'
                    )
                if any(not parts(p) for p in prefixes):
                    raise ValueError(f"{env} policy {kind} must contain non-root JSON pointers")
                if glob := next((p for p in prefixes if any("*" in s and s != "*" for s in parts(p))), None):
                    raise ValueError(
                        f"{env} policy {kind} prefix {glob}: '*' matches one whole path segment, never part of a name; "
                        "list each path instead"
                    )
                if kind != "protected":
                    for prefix in prefixes:
                        _validate_writable_prefix(
                            state[env],
                            prefix,
                            f"{env} policy {kind} prefix {prefix}",
                        )
            collections = policy.get("collections", {})
            if not isinstance(collections, dict):
                raise ValueError(f"{env} policy collections must be an object")
            for path, spec in collections.items():
                if (not parts(path) or not isinstance(spec, dict)
                        or set(spec) - {
                            "key", "counter", "counter_base", "counter_offset",
                            "counter_prefix", "counter_pattern",
                        }
                        or not isinstance(spec.get("key"), str) or not spec["key"]
                        or any(name in spec for name in (
                            "counter_base", "counter_offset", "counter_prefix",
                            "counter_pattern",
                        ))
                        and not spec.get("counter")):
                    raise ValueError(f"Invalid collection policy at {env}{path}")
                try:
                    rows = read(state[env], path)
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    raise ValueError(f"Collection {env}{path} is missing from the default state") from exc
                ids = _collection_ids(rows, spec["key"], f"{env}{path}")
                if spec.get("counter") is not None:
                    _counter_value(state[env], spec["counter"], env)
                    _counter_floor(ids, spec)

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
        if not path and env in self.policies:
            policy = self.policies[env]
            result["authoring"] = {
                "mode": self.mode, "writable_prefixes": policy.get(self.mode, []),
                "keyed_collections": policy.get("collections", {}),
                "replace": "Existing paths only; cannot insert a missing dictionary key or replace a declared collection.",
                "upsert": "Requires an exact declared keyed collection path and matching row ID; permissions and protected fields still apply.",
            }
            result["authoring"] = deepcopy(result["authoring"])
        if len(json.dumps(result)) > 20000:
            return {"env": env, "path": path, "error": "Page too large; inspect child paths or use limit=1.",
                    "keys": list(value)[:50] if isinstance(value, dict) else [], "total": total}
        return result

    def apply(self, edits: list[dict]) -> dict:
        if not isinstance(edits, list) or not 1 <= len(edits) <= 50:
            raise ValueError("Provide between 1 and 50 edits in one atomic batch.")
        candidate = deepcopy(self.state)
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
                    raise ValueError(
                        f"No keyed collection declared at {path}; upsert requires an exact collections entry. "
                        "replace can change existing paths only, subject to protected fields; "
                        "a writable prefix alone does not authorize inserting a new keyed row."
                    )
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
        receipt = self._commit(candidate)
        return {"status": "applied", "edits": len(edits), **receipt}

    def _commit(self, candidate: dict) -> dict:
        """Validate and commit one candidate, reconciling runtime-owned counters."""
        automatic = {env: set() for env in self.policies}
        automatic_changes = {}
        for env, policy in self.policies.items():
            # Validate author-controlled deltas BEFORE applying runtime-owned counters.
            self._permissions(env, self.state[env], candidate[env], set())
            for path, spec in policy.get("collections", {}).items():
                rows = read(candidate[env], path)
                ids = _collection_ids(rows, spec["key"], f"{env}{path}")
                counter = spec.get("counter")
                if counter:
                    floor = _counter_floor(ids, spec)
                    previous = _counter_value(candidate[env], counter, env)
                    adjusted = max(previous, floor)
                    *parent, leaf = parts(counter)
                    _lookup(candidate[env], parent)[leaf] = adjusted
                    automatic[env].add(tuple(parts(counter)))
                    if adjusted != previous:
                        automatic_changes[f"{env}{counter}"] = {
                            "before": previous,
                            "after": adjusted,
                        }
            canonical = _env_step(env, "schema validation", self.manager.canonicalize_config, deepcopy(candidate[env]))
            if not _same_json_value(canonical, candidate[env]):
                mismatches = sorted(_pointer(path) for path in changes(candidate[env], canonical))
                detail = ", ".join(mismatches[:12])
                if len(mismatches) > 12:
                    detail += f", +{len(mismatches) - 12} more"
                raise ValueError(
                    f"{env} canonicalization would change the authored candidate; "
                    f"provide complete schema-valid values. Changed paths: {detail}"
                )
            candidate[env] = canonical
            self._permissions(env, self.state[env], candidate[env], automatic[env])
            _env_step(env, "invariant check", self.manager.validate_authoring, self.baseline[env], candidate[env], self.mode)
        changed_paths = {
            env: changed_record_paths(
                self.state[env],
                candidate[env],
                self.policies[env],
            )
            for env in self.policies
        }
        self.state = candidate
        return {
            "changed_paths": changed_paths,
            "automatic_counter_adjustments": automatic_changes,
        }

    def _permissions(self, env, before, after, automatic):
        policy = self.policies[env]
        for path in changes(before, after):
            if path in automatic:
                continue
            protected = any(overlaps(path, p) for p in policy.get("protected", []))
            if (protected and not _initializes_protected_collection_row(
                    before, after, path, policy
                )
                    or path[:1] in {("current_time",), ("current_date",)}
                    or any(path == tuple(parts(s["counter"])) for s in policy.get("collections", {}).values() if s.get("counter"))
                    or not any(matches(path, p) for p in policy.get(self.mode, []))):
                raise ValueError(f"Protected change: {env}/{'/'.join(path)}")

    def validate(self):
        for env in self.policies:
            _env_step(env, "invariant check", self.manager.validate_authoring, self.baseline[env], self.state[env], self.mode)
