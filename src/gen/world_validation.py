"""Private, declarative world receipts. Never pass these contracts to a solver.

Paths are JSON pointers. Probe result paths address the list of call results;
arguments may reference earlier public results with {"$result": "/0/id"}.
Read permission is a host-owned allowlist, never inferred from a tool name.
Derivation/authority are provenance labels, not executable semantic assertions.
"""
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Literal
from uuid import uuid4
import json

from src.utils.hashing import sha256_json


@dataclass
class RelationContract:
    source_path: str
    target_path: str
    mode: Literal["exact", "allow_lag", "allow_conflict"] = "exact"
    source_version_path: str | None = None
    target_version_path: str | None = None


@dataclass
class DiscoveryProbe:
    claim_id: str
    calls: list[dict] = field(default_factory=list)
    expected_paths: list[str] = field(default_factory=list)
    derivation: str = ""
    authority: str = ""
    expected_values: dict = field(default_factory=dict)


@dataclass
class FactWitness:
    claim_id: str
    public_calls: list[dict]
    result_paths: list[str]
    derivation: str
    authority: str
    status: Literal["observable", "unknown", "contradicted"]
    issues: list[str] = field(default_factory=list)


@dataclass
class EnvironmentContribution:
    env: str
    role: Literal["primary", "supporting", "background", "unused"]
    evidence_calls: list[dict] = field(default_factory=list)
    required_obligations: list[str] = field(default_factory=list)


@dataclass
class WorldValidationReceipt:
    protocol_version: str
    state_sha256: str
    source_hashes: dict
    mode: Literal["shadow", "strict"]
    passed: bool
    relation_findings: list[dict]
    witnesses: list[FactWitness]
    contributions: list[EnvironmentContribution]
    read_purity_ok: bool
    issues: list[str]

    def to_dict(self):
        return asdict(self)


class WorldValidationError(ValueError):
    def __init__(self, receipt):
        self.receipt = receipt
        super().__init__("World validation blocked: " + "; ".join(receipt.issues))


def _path(value, pointer):
    if pointer == "":
        return value
    if not pointer.startswith("/"):
        raise ValueError("Expected JSON pointer")
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        value = value[int(token)] if isinstance(value, list) else value[token]
    return value


def _arguments(value, results):
    if isinstance(value, dict):
        if set(value) == {"$result"}:
            return deepcopy(_path(results, value["$result"]))
        return {k: _arguments(v, results) for k, v in value.items()}
    if isinstance(value, list):
        return [_arguments(v, results) for v in value]
    return value


def validate_world(manager, state, *, relations=(), probes=(), mode="shadow",
                   read_only_tools=(), source_hashes=None, obligations=None,
                   primary_env=None, background_envs=()):
    """Validate isolated clients; strict failures carry the complete receipt.

    Missing observations fail closed. No text label (including an organizational
    contact) is interpreted as personal identity or proof of signing.
    """
    if mode not in {"shadow", "strict"}:
        raise ValueError("Invalid world validation mode")
    issues, findings, witnesses = [], [], []
    evidence = {env: [] for env in state}
    related = set()
    purity = True
    for raw in relations:
        relation = RelationContract(**raw) if isinstance(raw, dict) else raw
        if relation.mode not in {"exact", "allow_lag", "allow_conflict"}:
            raise ValueError("Invalid relation mode")
        hard, detail = False, "matched"
        try:
            left, right = _path(state, relation.source_path), _path(state, relation.target_path)
            if left != right:
                detail, hard = "entity conflict", relation.mode != "allow_conflict"
            if bool(relation.source_version_path) != bool(relation.target_version_path):
                raise ValueError("Both version paths required")
            if relation.source_version_path:
                a, b = _path(state, relation.source_version_path), _path(state, relation.target_version_path)
                if a != b:
                    allowed = relation.mode == "allow_conflict" or (relation.mode == "allow_lag" and b <= a)
                    detail, hard = "version difference", hard or not allowed
        except (KeyError, IndexError, TypeError, ValueError):
            detail, hard = "missing or invalid relation key/version", True
        findings.append({**asdict(relation), "detail": detail, "blocking": hard})
        related.update(p.split("/")[1] for p in (relation.source_path, relation.target_path) if p.startswith("/"))
        if hard:
            issues.append(detail)
    for raw in probes:
        probe = DiscoveryProbe(**raw) if isinstance(raw, dict) else raw
        clients, results, calls, errors = {}, [], [], []
        status = "unknown"
        try:
            for call in probe.calls:
                name = call["name"]
                if name not in read_only_tools or name not in manager.tools:
                    raise ValueError("Tool is not an authorized public read: " + name)
                env = manager.resolve_server(name)
                if env not in clients:
                    client = f"{env}-world-validation-{uuid4().hex}"
                    manager.get_or_create_client(client, deepcopy(state[env]))
                    clients[env] = client
                args = _arguments(call.get("arguments", {}), results)
                before = sha256_json(manager.get_config(clients[env]))
                result = manager.call_tool(clients[env], name, args)
                after = sha256_json(manager.get_config(clients[env]))
                if before != after:
                    purity = False
                    raise ValueError("Read tool mutated state: " + name)
                if isinstance(result, str):
                    if result.startswith("Error calling"):
                        raise ValueError(result)
                    try:
                        result = json.loads(result)
                    except json.JSONDecodeError:
                        pass
                results.append(result)
                calls.append({"name": name, "arguments": args})
            for path in probe.expected_paths:
                _path(results, path)
            if calls and probe.expected_paths:
                status = "observable"
            for path, expected in probe.expected_values.items():
                if _path(results, path) != expected:
                    status = "contradicted"
                    errors.append("Public value contradicts claim at " + path)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            status = "unknown"
            errors.append(str(exc))
        finally:
            for client in clients.values():
                manager.close_client(client)
        if status != "observable":
            issues.append(probe.claim_id + ": " + status)
        else:
            for call in calls:
                evidence[manager.resolve_server(call["name"])].append(call)
        witnesses.append(FactWitness(probe.claim_id, calls, probe.expected_paths,
                                     probe.derivation, probe.authority, status, errors))
    if not purity:
        issues.append("Public read purity violated")
    contributions = [EnvironmentContribution(
        env, ("primary" if env == primary_env else "supporting") if evidence[env] or env in related
        else ("background" if env in background_envs else "unused"),
        evidence[env], list((obligations or {}).get(env, []))) for env in state]
    receipt = WorldValidationReceipt("1", sha256_json(state), dict(source_hashes or {}),
        mode, not issues, findings, witnesses, contributions, purity, issues)
    if mode == "strict" and not receipt.passed:
        raise WorldValidationError(receipt)
    return receipt
