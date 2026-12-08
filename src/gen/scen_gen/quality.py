"""Conservative candidate capabilities, not semantic difficulty or a solvability proof.

Only public contracts and source-pinned review overrides participate. Tool names are
identifiers, never evidence. A supported family still needs Seed facts and task review.
"""
from __future__ import annotations

import ast
import hashlib
import re
from collections import Counter
from functools import lru_cache

from src.gen.task_contract import CHECK_SEMANTIC_DIMENSIONS, TASK_FAMILIES
from src.utils.hashing import sha256_json

TARGET_POOLS = ("standard_rl", "hard_teacher")
CAPABILITY_STATES = ("supported", "unsupported", "unknown")
FAMILY_FOCUS = {
    "routine_execution": ("outcome_correctness", "identity_relation", "set_completeness", "preservation"),
    "adjudication": ("identity_relation", "set_completeness", "temporal_validity"),
    "reconciliation": ("identity_relation", "source_fidelity", "authority_lineage", "set_completeness"),
    "diagnosis_recovery": ("recovery", "identity_relation", "preservation"),
    "planning_allocation": ("joint_feasibility", "temporal_validity", "set_completeness", "optimality"),
    "transformation": ("source_fidelity", "identity_relation", "set_completeness"),
}
# Each row requires BOTH a public evidence surface and a writable decision/artifact.
# These phrases are matched in contract prose/fields, never in tool names.
_FAMILY_READ = {
    "adjudication": r"polic(?:y|ies)|criteria|eligib|qualification|threshold|rule|constraint",
    "reconciliation": r"authoritat|governing|source of truth|predecessor|supersed|lineage|current.?version|standing|effective",
    "diagnosis_recovery": r"diagnostic|blocker|cause|violation|failed dependency|failure reason|discrepanc",
    "planning_allocation": r"capacity|availability|available|remaining|budget|quota|time.?window|slots|conflict",
    "transformation": r"content|body|payload|text|source|line items|document|wire",
}
_FAMILY_WRITE = {
    "adjudication": r"decision|outcome|treatment|approve|reject|hold|eligib|status",
    "reconciliation": r"source|version|revision|reference|correct|replace|supersed|amend",
    "diagnosis_recovery": r"repair|recover|retry|restore|replace|cancel|revoke|correct|remediat",
    "planning_allocation": r"allocat|resource|quantity|amount|budget|capacity|slot|schedule|start|end|date|seat",
    "transformation": r"content|body|payload|text|source|line|item|document|wire",
}
_READ_DESCRIPTION = re.compile(r"^(?:reads?|returns?|lists?|search(?:es)?|finds?|browses?|retrieves?|inspects?|shows?|previews?|gets?|describes?|discovers?|computes?|calculates?|checks?)\b", re.I)
_WRITE_DESCRIPTION = re.compile(r"^(?:creates?|records?|updates?|sets?|submits?|saves?|assigns?|allocates?|books?|reserves?|cancels?|replaces?|amends?|imports?|publish(?:es)?|approves?|rejects?|withdraws?|restores?|corrects?|opens?|issues?|posts?|appends?|appl(?:y|ies)|releases?|registers?|sends?|schedules?|reschedules?|moves?|reassigns?|reopens?|closes?|confirms?)\b", re.I)


def validate_capability_overrides(overrides: dict) -> None:
    """An operator-reviewed override is pinned to one immutable implementation."""
    if not isinstance(overrides, dict):
        raise ValueError("capability_overrides must map environment names to reviewed source-pinned entries")
    for env, entry in overrides.items():
        if (not isinstance(env, str) or not env or not isinstance(entry, dict)
                or set(entry) != {"schema_version", "source_sha256", "families"}
                or type(entry["schema_version"]) is not int or entry["schema_version"] != 1
                or not isinstance(entry["source_sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["source_sha256"])
                or not isinstance(entry["families"], dict)):
            raise ValueError("capability override needs schema_version=1, source_sha256 and families")
        for family, decision in entry["families"].items():
            if (family not in TASK_FAMILIES or not isinstance(decision, dict)
                    or set(decision) != {"status", "evidence", "tools"}
                    or decision["status"] not in CAPABILITY_STATES
                    or not isinstance(decision["evidence"], str) or not decision["evidence"].strip()
                    or not isinstance(decision["tools"], list) or not decision["tools"]
                    or any(not isinstance(name, str) or not name for name in decision["tools"])):
                raise ValueError("family override needs status, nonempty evidence and public tools")


# Restricted local-read proof. Unknown Python is deliberately NOT executed by witness replay.
# This is for the repository's local Pydantic simulators, not a sandbox for arbitrary Python.
_PURE_BUILTINS = {"dict", "list", "tuple", "str", "int", "float", "bool", "len", "sorted", "min", "max",
                  "sum", "any", "all", "enumerate", "zip", "range", "isinstance", "next", "abs", "round",
                  "ValueError", "TypeError", "KeyError", "IndexError"}
_PURE_METHODS = {"get", "keys", "values", "items", "model_dump", "lower", "upper", "strip", "lstrip", "rstrip",
                 "casefold", "startswith", "endswith", "split", "rsplit", "join", "replace", "format", "count",
                 "index", "isdigit", "isalpha", "isalnum", "copy", "isoformat", "date", "time", "weekday",
                 "strftime", "astimezone", "total_seconds"}
_LOCAL_MUTATORS = {"append", "extend", "sort", "reverse", "update", "pop", "setdefault", "add"}
_PURE_IMPORTED = {"datetime": {"date", "datetime", "time", "timedelta", "timezone"},
                  "copy": {"deepcopy"}, "json": {"dumps", "loads"}}
_PURE_CLASS_METHODS = {"fromisoformat", "strptime", "combine"}


@lru_cache(maxsize=128)
def _source_index(source: bytes):
    try:
        tree = ast.parse(source)
    except (SyntaxError, UnicodeDecodeError, ValueError):
        return None
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    constants, imported, assigned = set(), {}, set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                name = alias.asname or alias.name
                imported.pop(name, None)
                if alias.name in _PURE_IMPORTED.get(node.module, ()):
                    imported[name] = (node.module, alias.name)
                elif name in _PURE_BUILTINS:
                    assigned.add(name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.asname or alias.name
                imported.pop(name, None)
                if alias.name in ("json", "copy", "datetime"):
                    imported[name] = (alias.name, "")
                elif name in _PURE_BUILTINS:
                    assigned.add(name)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    assigned.add(target.id)
                    # Constants may refer only to previous literal constants, not arbitrary objects.
                    if node.value is not None and all(
                        not isinstance(part, (ast.Call, ast.Attribute, ast.Subscript, ast.Lambda))
                        and (not isinstance(part, ast.Name) or part.id in constants)
                        for part in ast.walk(node.value)
                    ):
                        constants.add(target.id)
                    else:
                        constants.discard(target.id)
    def nested_bindings(node):
        # Conditional/loop/import-time bindings can shadow a builtin or an earlier constant.
        # Do not descend into function/class local scopes; those are checked separately.
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name
            return
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            yield node.id
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield from (alias.asname or alias.name.split(".")[0] for alias in node.names)
        for child in ast.iter_child_nodes(node):
            yield from nested_bindings(child)

    nested = set()
    for node in tree.body:
        if isinstance(node, (ast.If, ast.Try, ast.For, ast.While, ast.With, ast.Match)):
            nested.update(nested_bindings(node))
        elif isinstance(node, ast.ClassDef):
            assigned.add(node.name)
    assigned.update(nested)
    constants.difference_update(nested)
    # A rebound import is not the standard library object whose behavior we audited.
    imported = {name: value for name, value in imported.items() if name not in assigned}
    return tree, functions, classes, constants, imported, assigned


@lru_cache(maxsize=1024)
def verified_read_contract(source: bytes | None, class_name: str, method_name: str) -> bool:
    """Prove a small local read subset, including pure helper calls; otherwise unknown.

    State/argument aliases are never mutated. Only fresh local containers can be changed.
    Unknown decorators, I/O, dynamic dispatch and custom serialization fail closed.
    """
    if not isinstance(source, bytes) or not (index := _source_index(source)):
        return False
    tree, functions, classes, constants, imported, assigned = index
    owner = classes.get(class_name)
    if owner is None:
        return False
    methods = {node.name: node for node in owner.body if isinstance(node, ast.FunctionDef)}
    if method_name not in methods:
        return False
    # Overrides/properties can make an innocent attribute read or model_dump execute side effects.
    for cls in classes.values():
        for node in cls.body:
            if isinstance(node, ast.FunctionDef) and (
                node.name in _PURE_METHODS | _LOCAL_MUTATORS | {"model_post_init"}
                or node.name.startswith("__") and node.name.endswith("__") and node.name != "__init__"
                or any((isinstance(dec, ast.Name) and dec.id in {"property", "model_serializer", "field_serializer"})
                       or isinstance(dec, ast.Call) and getattr(dec.func, "id", "") in {"model_serializer", "field_serializer"}
                       for dec in node.decorator_list)
            ):
                return False
    checked, visiting = {}, set()

    def pure(node, is_method=False):
        key = (is_method, node.name)
        if key in checked:
            return checked[key]
        if key in visiting:
            return False
        visiting.add(key)
        local = {arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
        local.update(part.id for part in ast.walk(node) if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store))
        local.update(part.arg for part in ast.walk(node) if isinstance(part, ast.arg))
        fresh = set()
        # A fresh alias must be fresh on EVERY assignment; no control-flow optimistic inference.
        assignments, assignment_targets = {}, set()
        for part in ast.walk(node):
            if isinstance(part, (ast.Assign, ast.AnnAssign)):
                targets = part.targets if isinstance(part, ast.Assign) else [part.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        assignment_targets.add(id(target))
                        value = part.value
                        is_fresh = isinstance(value, (ast.Dict, ast.List, ast.Set, ast.DictComp, ast.ListComp, ast.SetComp))
                        if isinstance(value, ast.Call):
                            is_fresh |= isinstance(value.func, ast.Name) and value.func.id in {"dict", "list", "sorted"}
                            is_fresh |= isinstance(value.func, ast.Attribute) and value.func.attr in {"model_dump", "copy"}
                        assignments.setdefault(target.id, []).append(is_fresh)
        fresh.update(name for name, values in assignments.items() if all(values))
        # An argument, loop/comprehension target, unpacking or exception alias can
        # overwrite a formerly fresh name with shared state on another path.
        for part in ast.walk(node):
            if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store) and id(part) not in assignment_targets:
                fresh.discard(part.id)
            elif isinstance(part, ast.arg):
                fresh.discard(part.arg)
            elif isinstance(part, ast.ExceptHandler) and part.name:
                fresh.discard(part.name)

        def allowed_target(target):
            if isinstance(target, ast.Name):
                return True
            if isinstance(target, (ast.Tuple, ast.List)):
                return all(allowed_target(item) for item in target.elts)
            return (isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name)
                    and target.value.id in fresh)

        ok = True
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Name) or dec.id not in {"tool", "staticmethod"}:
                ok = False
        # Do not walk annotations/decorators/defaults, which execute at module definition, not replay.
        for part in (part for statement in node.body for part in ast.walk(statement)):
            if isinstance(part, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.With, ast.AsyncWith,
                                 ast.Await, ast.Yield, ast.YieldFrom, ast.Delete, ast.While, ast.NamedExpr,
                                 ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                ok = False
            elif isinstance(part, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = part.targets if isinstance(part, ast.Assign) else [part.target]
                if not all(allowed_target(target) for target in targets):
                    ok = False
                if isinstance(part, ast.AugAssign):  # Could mutate a list alias in place.
                    ok = False
            elif isinstance(part, ast.Attribute) and isinstance(part.value, ast.Name) and part.value.id == "self":
                if part.attr in methods:
                    ok &= pure(methods[part.attr], True) # Also validate methods passed as callbacks.
                elif part.attr != "config":
                    ok = False
            elif isinstance(part, ast.Call):
                fn = part.func
                if isinstance(fn, ast.Name):
                    if fn.id in local or fn.id in assigned:  # Never call an alias, including shadowed builtins/helpers.
                        ok = False
                    elif fn.id in functions:
                        ok &= pure(functions[fn.id])
                    elif fn.id not in _PURE_BUILTINS and fn.id not in imported:
                        ok = False
                elif isinstance(fn, ast.Attribute):
                    base = fn.value
                    if isinstance(base, ast.Name) and base.id == "self":
                        ok &= fn.attr in methods and pure(methods[fn.attr], True)
                    elif isinstance(base, ast.Name) and base.id in imported:
                        module, symbol = imported[base.id]
                        ok &= (fn.attr in _PURE_IMPORTED.get(module, set()) if not symbol
                               else module == "datetime" and fn.attr in _PURE_CLASS_METHODS)
                    elif fn.attr in _LOCAL_MUTATORS:
                        ok &= isinstance(base, ast.Name) and base.id in fresh
                    else:
                        ok &= fn.attr in _PURE_METHODS
                else:
                    ok = False
            elif isinstance(part, ast.Name) and isinstance(part.ctx, ast.Load):
                if part.id in functions and part.id not in local:
                    ok &= part.id not in assigned and pure(functions[part.id])
                elif part.id in assigned and part.id not in local | constants:
                    ok = False
                elif part.id not in local | constants | set(imported) | _PURE_BUILTINS:
                    ok = False
        visiting.remove(key)
        checked[key] = bool(ok)
        return bool(ok)

    return pure(methods[method_name], True)


def _source_details(manager, env: str) -> tuple[bytes | None, str, str]:
    server = (getattr(manager, "_servers", {}) or {}).get(env, {})
    source = server.get("source_code")
    digest = hashlib.sha256(source).hexdigest() if isinstance(source, bytes) else ""
    return source, getattr(server.get("tool_class"), "__name__", ""), digest


def public_tool_contracts(manager, envs: list[str]) -> list[dict]:
    """Expose inputs AND return documentation; pure-read eligibility is separate."""
    tools = []
    for env in envs:
        source, class_name, digest = _source_details(manager, env)
        for tool in manager.filter_tools([env]):
            fn = tool.get("function", tool)
            name = fn.get("name", "")
            short = name.removeprefix(env.lower() + "_")
            description = fn.get("description") or ""
            intro, _, returns = description.partition("Returns:")
            schema = fn.get("parameters") or {}
            params = schema.get("properties") or {}
            read_only = verified_read_contract(source, class_name, short)
            if read_only:
                owner = _source_index(source)[2][class_name]
                # A source-level proof is stale if import-time wrappers replaced the public method,
                # constructor or a helper. Do not unwrap them and silently bypass their behavior.
                for node in owner.body:
                    if not isinstance(node, ast.FunctionDef):
                        continue
                    method = getattr(manager._servers[env]["tool_class"], node.name, None)
                    code = getattr(method, "__code__", None)
                    expected_line = min([node.lineno, *(dec.lineno for dec in node.decorator_list)])
                    if not (code and code.co_firstlineno == expected_line and getattr(method, "__name__", None) == node.name):
                        read_only = False
                        break
            # Documentation is useful for potential eligibility, never sufficient to run a witness read.
            effect = "read" if read_only else "write" if _WRITE_DESCRIPTION.search(intro.strip()) else "unknown"
            read_surface = read_only or bool(_READ_DESCRIPTION.search(intro.strip()))
            tools.append({
                "name": name, "environment": env, "parameters": schema,
                "description": description, "returns": returns.strip(), "effect": effect,
                "read_surface": read_surface, "verified_read_contract": read_only,
                "source_sha256": digest, "tool_contract_sha256": sha256_json(tool),
                "input_fields": list(params),
            })
    return tools


def capability_report(manager, envs: list[str], overrides: dict | None = None) -> dict:
    """Tri-state support for candidate structures; combine evidence within an owner only."""
    overrides = overrides or {}
    validate_capability_overrides(overrides)
    tools = public_tool_contracts(manager, envs) if manager is not None and hasattr(manager, "filter_tools") else []
    by_env = {}
    for env in envs:
        scoped = [tool for tool in tools if tool["environment"] == env]
        readers = [tool for tool in scoped if tool["read_surface"]]
        writers = [tool for tool in scoped if tool["effect"] == "write" and tool["input_fields"]]
        only_reads = bool(scoped) and all(tool["verified_read_contract"] for tool in scoped)
        known_empty = not scoped and manager is not None and hasattr(manager, "filter_tools")
        source_hash = _source_details(manager, env)[2]
        override = overrides.get(env, {})
        pins_match = bool(source_hash) and override.get("source_sha256") == source_hash
        names = {tool["name"] for tool in scoped}
        families = {}
        for family in TASK_FAMILIES:
            decision = (override.get("families") or {}).get(family)
            if decision is not None:
                if pins_match and set(decision["tools"]) <= names:
                    families[family] = {"status": decision["status"], "basis": "source_pinned_review",
                                        "evidence": decision["evidence"][:400], "tools": decision["tools"][:4]}
                else:
                    families[family] = {"status": "unknown", "basis": "stale_or_invalid_override",
                                        "evidence": "Override source hash or public-tool references do not match."}
                continue
            reads = readers if family == "routine_execution" else [tool for tool in readers if re.search(
                r"\b(?:" + _FAMILY_READ[family] + ")", tool["description"].replace("_", " "), re.I)]
            writes = writers if family == "routine_execution" else [tool for tool in writers if re.search(
                r"\b(?:" + _FAMILY_WRITE[family] + ")", (" ".join(tool["input_fields"]) + " " + tool["description"]).replace("_", " "), re.I)]
            supported = bool(writes) and (family == "routine_execution" or bool(reads))
            status = "supported" if supported else "unsupported" if only_reads or known_empty else "unknown"
            families[family] = {
                "status": status,
                "basis": "public_contract_candidate" if supported else "no_public_write" if status == "unsupported" else "incomplete_contract",
                "evidence": ("Public read/return and accepted write fields support a candidate; actual facts, "
                             "residual choices and feasibility remain unverified." if supported else
                             "No supported public state transition." if status == "unsupported" else
                             "Missing documented evidence surface or accepted decision fields; absence is not proof of impossibility."),
                "tools": list(dict.fromkeys(tool["name"] for tool in [*reads[:1], *writes[:1]])),
            }
        by_env[env] = {"source_sha256": source_hash or None, "families": families}
    families = {}
    for family in TASK_FAMILIES:
        entries = [(env, data["families"][family]) for env, data in by_env.items()]
        supported = [(env, row) for env, row in entries if row["status"] == "supported"]
        status = "supported" if supported else "unsupported" if entries and all(row["status"] == "unsupported" for _, row in entries) else "unknown"
        families[family] = {
            "status": status,
            "evidence": [{"environment": env, **row} for env, row in (supported or entries)[:4]],
        }
    return {
        "schema_version": 1, "scope": "candidate_eligibility_not_materialized_difficulty",
        "families": families, "environments": by_env,
        "eligible": [name for name, row in families.items() if row["status"] == "supported"],
        "excluded": [name for name, row in families.items() if row["status"] == "unsupported"],
        "unknown": [name for name, row in families.items() if row["status"] == "unknown"],
    }


def check_semantics_focus(family: str, counts: Counter, rng) -> str:
    """Rotate one applicable advisory dimension, without prescribing a check quota."""
    choices = [name for name in FAMILY_FOCUS.get(family, ()) if name in CHECK_SEMANTIC_DIMENSIONS]
    rng.shuffle(choices)
    return min(choices, key=lambda name: counts[name]) if choices else "outcome_correctness"


def render_capabilities(contracts: list[dict]) -> str:
    lines = []
    for tool in contracts:
        required = set(tool["parameters"].get("required") or [])
        params = [name + ("" if name in required else "?") for name in tool["input_fields"]]
        doc = " ".join(tool["description"].split())
        result = " ".join(tool["returns"].split())
        lines.append(f"- {tool['name']}({', '.join(params)}): {doc[:350]} "
                     f"[effect={tool['effect']}; read_contract={'verified_local_subset' if tool['verified_read_contract'] else 'unknown'}]"
                     + (f" Returns: {result[:300]}" if result else " Returns: undocumented (unknown)."))
    return "\n".join(lines) or "No public tool contract is available; capabilities are unknown."
