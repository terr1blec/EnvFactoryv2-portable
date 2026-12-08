"""Optional private Seed receipts for cited values and bounded public readback only.

No semantic predicates, solver answers or arbitrary evaluation DSL. A path/value
match alone is never public verification. Missing legacy evidence stays unknown.
"""
from __future__ import annotations

import ast
import json
import types
from copy import deepcopy
from typing import Annotated, Literal, Union, get_args, get_origin
from uuid import uuid4

from jsonschema import Draft7Validator
from pydantic import BaseModel

from src.gen.scen_gen.quality import _source_details, _source_index, public_tool_contracts
from src.tools.world_author import _same_json_value, resolve_pointer
from src.utils.hashing import sha256_json
from src.utils.parser import loads_lenient
from src.utils.tool_result import is_tool_error

MAX_WITNESS_CLAIMS = 4
MAX_WITNESS_FACTS = 8
MAX_WITNESS_READS = 8


def _payload(value):
    if isinstance(value, list) and value and isinstance(value[-1], list):
        value = value[-1]
    if isinstance(value, str):
        try:
            value = loads_lenient(value)
        except (ValueError, TypeError):
            return []
    return value if isinstance(value, list) else []


def _complete_plain_model(model, value) -> bool:
    """Do not run defaults or custom model validation/serialization hooks during replay."""
    if not isinstance(value, dict) or not isinstance(model, type) or not issubclass(model, BaseModel):
        return False
    decorators = getattr(model, "__pydantic_decorators__", None)
    if decorators is not None and any(getattr(decorators, name, None) for name in (
        "validators", "field_validators", "root_validators", "model_validators", "field_serializers", "model_serializers",
        "computed_fields",
    )):
        return False
    if (getattr(model, "__pydantic_custom_init__", False)
            or getattr(model, "__pydantic_post_init__", None) is not None):
        return False
    # The actual MRO, not the leaf class's __dict__, owns inherited hooks. Resolve
    # raw descriptors without invoking them, including classmethod model_validate.
    # Check this recursively for nested models too: their hooks run inside the
    # outer model's validation/serialization even when the tool body is pure.
    for name in ("__new__", "__init__", "model_post_init", "model_validate", "model_dump",
                 "__get_pydantic_core_schema__", "__get_pydantic_json_schema__"):
        hook = next((vars(base)[name] for base in model.__mro__ if name in vars(base)), None)
        native = next((vars(base)[name] for base in BaseModel.__mro__ if name in vars(base)), None)
        if hook is not native:
            return False
    fields = model.model_fields
    if set(value) != set(fields):
        return False

    def complete(annotation, item):
        origin, args = get_origin(annotation), get_args(annotation)
        if origin is Annotated:
            if any(type(metadata).__module__.startswith(("pydantic.functional_validators", "pydantic.functional_serializers"))
                   or callable(metadata) for metadata in args[1:]):
                return False
            return complete(args[0], item)
        if origin in (Union, types.UnionType):
            # Pydantic may try every branch, executing a hook before selecting a plain arm.
            # Only nullable single-type unions belong to this deliberately small safe subset.
            non_null = [arg for arg in args if arg is not type(None)]
            if len(non_null) != 1 or type(None) not in args:
                return False
            if item is None:
                return non_null[0] in (str, int, float, bool)
            return complete(non_null[0], item)
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return _complete_plain_model(annotation, item)
        if origin is dict:
            return isinstance(item, dict) and len(args) == 2 and all(
                complete(args[0], key) and complete(args[1], val) for key, val in item.items())
        if origin is list:
            return isinstance(item, list) and len(args) == 1 and all(complete(args[0], val) for val in item)
        if origin is Literal:
            return any(type(item) is type(arg) and item == arg for arg in args)
        return annotation in (str, int, float, bool, type(None)) and type(item) is annotation

    return all(not any(type(metadata).__module__.startswith(("pydantic.functional_validators", "pydantic.functional_serializers"))
                       for metadata in field.metadata)
               and complete(field.annotation, value[name]) for name, field in fields.items())


def _safe_client_constructor(manager, env: str, state: dict) -> bool:
    """Narrow local simulator constructor: exactly self.config = Model(**config)."""
    source, class_name, _ = _source_details(manager, env)
    index = _source_index(source) if isinstance(source, bytes) else None
    if not index:
        return False
    owner = index[2].get(class_name)
    if owner is None or owner.bases:
        return False
    init = next((node for node in owner.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"), None)
    body = [node for node in init.body if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                                              and isinstance(node.value.value, str))] if init else []
    if len(body) != 1 or not isinstance(body[0], ast.Assign) or len(body[0].targets) != 1:
        return False
    target, call = body[0].targets[0], body[0].value
    if not (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
            and target.value.id == "self" and target.attr == "config"
            and isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and not call.args
            and len(call.keywords) == 1 and call.keywords[0].arg is None
            and isinstance(call.keywords[0].value, ast.Name) and call.keywords[0].value.id == "config"):
        return False
    server = manager._servers.get(env, {})
    models = server.get("database_schema") or []
    if not models or call.func.id != models[-1].__name__:
        return False
    constructor = getattr(server.get("tool_class"), "__init__", None)
    code = getattr(constructor, "__code__", None)
    expected_line = min([init.lineno, *(dec.lineno for dec in init.decorator_list)])
    if (not code or code.co_firstlineno != expected_line or getattr(constructor, "__name__", None) != "__init__"
            or getattr(constructor, "__globals__", {}).get(call.func.id) is not models[-1]):
        return False
    return _complete_plain_model(models[-1], state)


def _scalars(value):
    if isinstance(value, dict):
        # Public mapping keys can themselves be the public record identifiers.
        for key, item in value.items():
            yield key
            yield from _scalars(item)
    elif isinstance(value, list):
        for item in value:
            yield from _scalars(item)
    else:
        yield value


def _known_arguments(arguments: dict, schema: dict, observed: set[str], public_input: str) -> bool:
    """A private key is not discoverable merely because a getter accepts it."""
    def known(value, prop):
        if "default" in prop and _same_json_value(value, prop["default"]):
            return True
        if any(_same_json_value(value, item) for item in prop.get("enum", [])):
            return True
        if isinstance(value, dict):
            return all(known(item, (prop.get("properties") or {}).get(key, {})) for key, item in value.items())
        if isinstance(value, list):
            return all(known(item, prop.get("items") or {}) for item in value)
        return sha256_json(value, strict=True) in observed or (
            isinstance(value, str) and bool(value) and value in public_input
        )

    return all(known(value, (schema.get("properties") or {}).get(name, {})) for name, value in arguments.items())


def _public_read(manager, state: dict, read: dict, contracts: dict, public_input: str, budget: list[int]) -> dict:
    """Run an explicit discovery trace on throwaway clients; never touch solver clients."""
    if not isinstance(read, dict) or set(read) != {"calls", "result_path"}:
        return {"status": "unresolved", "reason": "missing_public_read"}
    calls = read["calls"]
    if (not isinstance(calls, list) or not calls or len(calls) > budget[0]
            or not isinstance(read["result_path"], str)):
        return {"status": "unresolved", "reason": "invalid_or_unbounded_public_read"}
    clients, observed, receipts = {}, set(), []
    last = None
    try:
        for call in calls:
            if not isinstance(call, dict) or set(call) != {"tool", "arguments"} or not isinstance(call.get("tool"), str):
                return {"status": "unresolved", "reason": "invalid_public_call"}
            contract = contracts.get(call["tool"])
            if not contract:
                return {"status": "failed", "reason": "not_an_active_public_tool"}
            env, args = contract["environment"], call["arguments"]
            if env not in state or not isinstance(args, dict):
                return {"status": "failed", "reason": "invalid_public_arguments"}
            if not contract["verified_read_contract"] or not _safe_client_constructor(manager, env, state[env]):
                return {"status": "unresolved", "reason": "read_only_contract_unknown"}
            validator = Draft7Validator(contract["parameters"])
            if any(validator.iter_errors(args)):
                return {"status": "failed", "reason": "invalid_public_arguments"}
            if not _known_arguments(args, contract["parameters"], observed, public_input):
                return {"status": "unresolved", "reason": "arguments_not_publicly_discovered"}
            if env not in clients:
                client_id = f"{env}-problem-witness-{uuid4().hex}"
                clients[env] = client_id
                manager.get_or_create_client(client_id, deepcopy(state[env]))
                if not _same_json_value(manager.get_config(client_id), state[env]):
                    return {"status": "unresolved", "reason": "client_opening_changed"}
            client_id = clients[env]
            budget[0] -= 1
            before = deepcopy(manager.get_config(client_id))
            result = manager.call_tool(client_id, call["tool"], deepcopy(args))
            if not _same_json_value(before, manager.get_config(client_id)):
                return {"status": "failed", "reason": "read_changed_state"}
            if is_tool_error(result):
                return {"status": "failed", "reason": "public_read_refused"}
            try:
                last = json.loads(result)
                observed.update(sha256_json(value, strict=True) for value in _scalars(last))
            except (ValueError, TypeError):
                return {"status": "unresolved", "reason": "unstructured_public_result"}
            receipts.append({"tool": call["tool"], "arguments_sha256": sha256_json(args),
                             "result_sha256": sha256_json(last), "source_sha256": contract["source_sha256"],
                             "tool_contract_sha256": contract["tool_contract_sha256"]})
        try:
            value = last if read["result_path"] == "" else resolve_pointer(last, read["result_path"])
        except (KeyError, IndexError, TypeError, ValueError):
            return {"status": "failed", "reason": "public_result_path_missing", "reads": receipts}
        return {"status": "host_verified", "reason": "public_value_observed", "value": value, "reads": receipts}
    except Exception as exc:
        # Runtime/constructor uncertainty is not evidence of missing public facts, nor a hard-task success.
        return {"status": "unresolved", "reason": "readback_runtime_error", "error_type": type(exc).__name__}
    finally:
        for client_id in clients.values():
            manager.close_client(client_id)


def validate_problem_witness(manager, manifest, state: dict, envs: list[str], *, public_input: str = "") -> dict:
    """Validate bounded cited facts before opening freeze, without interpreting claim prose."""
    raw_claims = [item for item in _payload(manifest) if isinstance(item, dict) and "problem_witness" in item]
    claims, reasons = [], set()
    checked = verified = 0
    contracts = {row["name"]: row for row in public_tool_contracts(manager, envs)} if raw_claims else {}
    budget = [MAX_WITNESS_READS]
    if len(raw_claims) > MAX_WITNESS_CLAIMS:
        reasons.add("claim_limit_exceeded")
    for item in raw_claims[:MAX_WITNESS_CLAIMS]:
        witness = item["problem_witness"]
        claim = {"claim": str(item.get("claim", ""))[:600], "facts": []}
        claims.append(claim)
        if (not isinstance(witness, dict) or set(witness) - {"facts", "public_rule"}
                or not isinstance(witness.get("facts"), list) or not witness["facts"]):
            reasons.add("invalid_witness")
            claim["status"] = "failed"
            continue
        if "public_rule" in witness:
            claim["public_rule_claim"] = str(witness["public_rule"])[:600] # Not authenticated authority.
        for fact in witness["facts"]:
            if checked >= MAX_WITNESS_FACTS:
                reasons.add("fact_limit_exceeded")
                break
            checked += 1
            entry = {"status": "failed", "reason": "invalid_fact"}
            claim["facts"].append(entry)
            if (not isinstance(fact, dict) or set(fact) - {"path", "value", "public_read"}
                    or not {"path", "value"} <= set(fact) or not isinstance(fact["path"], str)
                    or not fact["path"].startswith("/") or fact["path"].split("/", 2)[1] not in envs):
                reasons.add(entry["reason"])
                continue
            entry.update({"path": fact["path"], "expected": deepcopy(fact["value"]),
                          "public_read": deepcopy(fact.get("public_read"))})
            try:
                actual = resolve_pointer(state, fact["path"])
                matches = _same_json_value(actual, fact["value"])
            except (KeyError, IndexError, TypeError, ValueError):
                entry["reason"] = "state_path_missing_or_invalid"
            else:
                entry["reason"] = "state_value_mismatch" if not matches else "state_value_observed"
                if matches:
                    public = _public_read(manager, state, fact.get("public_read"), contracts, public_input, budget)
                    if public["status"] == "host_verified":
                        if _same_json_value(public.pop("value"), actual):
                            verified += 1
                        else:
                            public.update(status="failed", reason="public_value_mismatch")
                    entry.update(public)
            if entry["status"] != "host_verified":
                reasons.add(entry["reason"])
        statuses = {fact["status"] for fact in claim["facts"]}
        claim["status"] = "failed" if "failed" in statuses else "unresolved" if "unresolved" in statuses else "host_verified"
    statuses = {claim["status"] for claim in claims}
    status = ("unknown" if not raw_claims else "failed" if "failed" in statuses or reasons & {
        "claim_limit_exceeded", "fact_limit_exceeded", "invalid_witness"}
              else "unresolved" if "unresolved" in statuses else "host_verified")
    if not raw_claims:
        reasons.add("witness_missing")
    return {
        "schema_version": 1, "status": status,
        "validation_scope": "cited_values_and_public_readback_only",
        "semantic_validity": "unresolved", "opening_sha256": sha256_json(state), "claims": claims,
        "summary": {"status": status, "claims": len(claims), "facts_checked": checked,
                    "facts_publicly_verified": verified, "reason_codes": sorted(reasons)},
    }
