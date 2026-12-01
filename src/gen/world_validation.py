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
    consistency_findings: list[dict] = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


def _iter_env_records(collection_value):
    """Yield `(record_id, dict_record)` from flat dict, version-list dict, or list collections."""
    if isinstance(collection_value, dict):
        for key, val in collection_value.items():
            if isinstance(val, dict):
                yield str(key), val
            elif isinstance(val, list):
                # Versioned list (e.g. AccountsPayable.vendor_invoices[inv_id] = [v1, v2])
                active = [item for item in val if isinstance(item, dict)]
                if active:
                    yield str(key), active[-1]
    elif isinstance(collection_value, list):
        for idx, val in enumerate(collection_value):
            if isinstance(val, dict):
                yield str(idx), val


def _iso_date_prefix(value) -> str | None:
    if isinstance(value, str) and len(value) >= 10:
        head = value[:10]
        if head[4:5] == "-" and head[7:8] == "-" and head[:4].isdigit() and head[5:7].isdigit() and head[8:10].isdigit():
            return head
    return None


def check_state_consistency(state: dict) -> list[dict]:
    """Deterministic cross-table consistency audit for seeded worlds.

    Catches deadlocks that guarantee downstream QueryGen failure, such as:
    1. An OPEN purchase order line whose ordered quantity is already 100% consumed by
       non-voided invoices/claims in the opening state.
    2. A child invoice/receipt whose business date predates the referenced parent PO date.
    """
    findings: list[dict] = []
    if not isinstance(state, dict):
        return findings
    for env, world in state.items():
        if not isinstance(world, dict):
            continue
        # Index OPEN/ACTIVE PO/order lines by line_id, plus parent dates
        open_lines: dict[str, dict] = {}
        parent_dates: dict[str, tuple[str, str]] = {}
        for col_name, col_val in world.items():
            if not any(tok in col_name.lower() for tok in ("order", "po_", "purchase_order")):
                continue
            for rec_id, rec in _iter_env_records(col_val):
                status = str(rec.get("status") or "").upper()
                po_date = _iso_date_prefix(rec.get("po_date") or rec.get("order_date") or rec.get("created_date"))
                if po_date:
                    parent_dates[rec_id] = (col_name, po_date)
                    for id_key in ("po_id", "order_id", "id"):
                        if isinstance(rec.get(id_key), str):
                            parent_dates[rec[id_key]] = (col_name, po_date)
                if status in {"CLOSED", "CANCELLED", "VOID", "COMPLETED", "PAID"}:
                    continue
                for line in (rec.get("lines") or []):
                    if not isinstance(line, dict):
                        continue
                    lid = line.get("po_line_id") or line.get("order_line_id") or line.get("line_id")
                    qty = line.get("quantity")
                    if isinstance(lid, str) and isinstance(qty, (int, float)) and not isinstance(qty, bool) and qty > 0:
                        open_lines[lid] = {
                            "collection": col_name,
                            "record_id": rec_id,
                            "ordered_qty": float(qty),
                            "po_date": po_date,
                        }
        if not open_lines and not parent_dates:
            continue
        consumed: dict[str, float] = {}
        consumers: dict[str, list[str]] = {}
        for col_name, col_val in world.items():
            if not any(tok in col_name.lower() for tok in ("invoice", "bill", "claim")):
                continue
            for rec_id, rec in _iter_env_records(col_val):
                statuses = {
                    str(rec.get(k) or "").upper()
                    for k in ("status", "approval_status", "payment_status")
                }
                if statuses & {"VOID", "VOIDED", "CANCELLED", "REJECTED", "WITHDRAWN"}:
                    continue
                child_date = _iso_date_prefix(rec.get("invoice_date") or rec.get("bill_date") or rec.get("claim_date"))
                for line in (rec.get("lines") or []):
                    if not isinstance(line, dict):
                        continue
                    lid = line.get("po_line_id") or line.get("order_line_id")
                    qty = line.get("quantity")
                    if isinstance(lid, str) and lid in open_lines:
                        if isinstance(qty, (int, float)) and not isinstance(qty, bool) and qty > 0:
                            consumed[lid] = consumed.get(lid, 0.0) + float(qty)
                            consumers.setdefault(lid, []).append(f"{col_name}[{rec_id}]")
                        parent_date = open_lines[lid].get("po_date")
                        if child_date and parent_date and child_date < parent_date:
                            findings.append({
                                "kind": "temporal_inversion",
                                "env": env,
                                "parent": f"{open_lines[lid]['collection']}[{open_lines[lid]['record_id']}]",
                                "child": f"{col_name}[{rec_id}]",
                                "detail": f"{env}.{col_name}[{rec_id}] date {child_date} predates referenced {open_lines[lid]['record_id']} date {parent_date}",
                            })
        for lid, info in open_lines.items():
            used = consumed.get(lid, 0.0)
            if used >= info["ordered_qty"] - 1e-9:
                findings.append({
                    "kind": "capacity_exhausted",
                    "env": env,
                    "parent": f"{info['collection']}[{info['record_id']}]",
                    "line_id": lid,
                    "ordered_qty": info["ordered_qty"],
                    "consumed_qty": used,
                    "consumers": sorted(set(consumers.get(lid, []))),
                    "detail": (
                        f"OPEN {env}.{info['collection']}[{info['record_id']}] line {lid} "
                        f"(ordered={info['ordered_qty']}) is already fully consumed (invoiced={used}) "
                        f"by {sorted(set(consumers.get(lid, [])))}."
                    ),
                })
    return findings


def summarize_env_defects(roots) -> dict:
    """Aggregate inaccessible_evidence, unsupported_transition, and observability_stall reports by environment."""
    from pathlib import Path
    defect_reasons = {"inaccessible_evidence", "unsupported_transition", "observability_stall"}
    by_env: dict[str, dict] = {}
    scanned = 0
    for root in roots:
        root_path = Path(root)
        if not root_path.exists():
            continue
        for path in sorted(root_path.rglob("construction.json")):
            scanned += 1
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            candidates = list(data.get("candidates") or [])
            if isinstance(data.get("construction"), dict):
                candidates.append({"construction": data["construction"]})
            # Discover active envs from sibling lifecycle.json if available
            envs = []
            lc_path = path.parent.parent / "lifecycle.json"
            if lc_path.is_file():
                try:
                    envs = list(json.loads(lc_path.read_text(encoding="utf-8")).get("envs") or [])
                except Exception:
                    envs = []
            env_key = "+".join(sorted(envs)) if envs else path.parent.parent.name
            for cand in candidates:
                rej = (cand.get("construction") or {}).get("rejection") or {}
                reason = rej.get("reason")
                if reason not in defect_reasons:
                    continue
                bucket = by_env.setdefault(env_key, {"counts": {}, "examples": []})
                bucket["counts"][reason] = bucket["counts"].get(reason, 0) + 1
                if len(bucket["examples"]) < 5:
                    bucket["examples"].append({
                        "reason": reason,
                        "source": str(path),
                        "evidence": str(rej.get("evidence") or "")[:300],
                    })
    return {"scanned_files": scanned, "by_environment": by_env}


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
                   primary_env=None, background_envs=(), check_consistency: bool = False):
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
    consistency_findings = check_state_consistency(state) if check_consistency else []
    for item in consistency_findings:
        issues.append(f"{item['kind']}: {item['detail']}")
    contributions = [EnvironmentContribution(
        env, ("primary" if env == primary_env else "supporting") if evidence[env] or env in related
        else ("background" if env in background_envs else "unused"),
        evidence[env], list((obligations or {}).get(env, []))) for env in state]
    receipt = WorldValidationReceipt("1", sha256_json(state), dict(source_hashes or {}),
        mode, not issues, findings, witnesses, contributions, purity, issues, consistency_findings)
    if mode == "strict" and not receipt.passed:
        raise WorldValidationError(receipt)
    return receipt
