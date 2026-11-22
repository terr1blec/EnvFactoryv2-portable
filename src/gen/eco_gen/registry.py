"""Named, reusable ecosystems; the environment registry owns implementation paths."""

import json
import fcntl
import os
import re
import tempfile
from collections import Counter
from copy import deepcopy
from contextlib import contextmanager
from pathlib import Path

from src.gen.eco_gen.repair_evidence import acceptance_interface, has_handoff_readback
from src.gen.patch import at
from src.tools.tool_manager import BUILTIN_ENVS, ENVIRONMENT_NAME
from src.utils.parser import parse_iso_time
from src.utils.hashing import sha256_json

WORKFLOW_GRADE_VERSION = 7


def requires_joint_validation(spec):
    return bool(spec.get("handoffs") or spec.get("acceptance_cases"))


def handoff_validation_version(spec):
    edges = spec.get("handoffs", [])
    # 旧联测只检查外层字段，含对象或列表的交接需要按实际嵌套类型重验。
    if any(isinstance(value, (dict, list)) for edge in edges for value in edge.get("payload", {}).values()):
        return 8
    if any("no_transfer" in edge for edge in edges):
        return 7
    # 只有承诺返回原收据的接口需要按新证据重验，旧拒收契约仍可复用。
    if any(edge.get("duplicate", {}).get("mode") == "return_existing" for edge in edges):
        return 6
    return 5 if any("terminal_replay" in edge for edge in edges) else 4


def handoff_fingerprint(spec):
    """Bind each review to the design it actually used, preserving old native receipts."""
    if spec.get("workflow"):
        # 实际执行的成绩不能复用旧版源码阅读的结论。
        return sha256_json({"grade_version": WORKFLOW_GRADE_VERSION,
                            "design": {k: v for k, v in spec.items() if k != "workflow_grade"}}, strict=True)
    # Earlier receipts do not certify observed producer values against the loaded
    # receiver's primitive types/nullability, even with unchanged source hashes.
    return sha256_json({"validation_version": handoff_validation_version(spec),
                        **{key: spec.get(key) for key in ("facts", "initial_time", "environments", "handoffs")},
                        **({"acceptance_cases": spec["acceptance_cases"]} if spec.get("acceptance_cases") else {})},
                       strict=True)


@contextmanager
def ecosystem_lock(path):
    """Serialize ecosystem writers on the registry directory, independent of environment libraries."""
    folder = Path(path).resolve().parent
    folder.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def validate_ecosystem(raw: dict) -> dict:
    """The same contract serves agent output and registry entries; shared facts/time are optional."""
    if not isinstance(raw, dict):
        raise ValueError("ecosystem must be a JSON object")
    name = raw.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name):
        raise ValueError("ecosystem name must start with a letter and contain only letters, digits, _ or -")
    description = raw.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ValueError("ecosystem description must be non-empty prose")
    keywords = raw.get("keywords")
    if (not isinstance(keywords, list) or not keywords
            or any(not isinstance(k, str) or not k.strip() for k in keywords)):
        raise ValueError("ecosystem keywords must be a non-empty array of phrases")
    environments = raw.get("environments")
    if (not isinstance(environments, dict) or not environments
            or any(not isinstance(k, str) or not ENVIRONMENT_NAME.fullmatch(k)
                   or not isinstance(v, str) or not v.strip() for k, v in environments.items())):
        raise ValueError(
            "ecosystem environments must map alphanumeric environment names "
            "starting with a letter to responsibility descriptions"
        )
    lowered = [name.lower() for name in environments]
    if len(lowered) != len(set(lowered)):
        raise ValueError("ecosystem environment names must be unique ignoring case")
    if set(lowered) & {name.lower() for name in BUILTIN_ENVS}:
        raise ValueError("ecosystem members cannot use names reserved for host-provided environments")
    research_guidance = raw.get("research_guidance", {})
    if (not isinstance(research_guidance, dict)
            or any(not isinstance(member, str) or member not in environments
                   or not isinstance(text, str) or not text.strip()
                   for member, text in research_guidance.items())):
        raise ValueError("research_guidance must map ecosystem member names to non-empty research instructions")
    facts = raw.get("facts")
    if facts is not None and (not isinstance(facts, str) or not facts.strip()):
        raise ValueError("ecosystem facts must be non-empty prose when present")
    initial_time = None
    if "initial_time" in raw:
        value = raw["initial_time"]
        initial_time = parse_iso_time(value, require_timezone=True) if isinstance(value, str) else None
        if initial_time is None:
            raise ValueError("ecosystem initial_time must be a timezone-aware ISO 8601 timestamp")
    workflow = raw.get("workflow")
    if "workflow" in raw:
        if not isinstance(workflow, str) or not workflow.strip():
            raise ValueError("workflow must contain the Design agent's Markdown guide")
        if name.casefold() == "interface":
            raise ValueError("Choose an ecosystem name other than Interface, the shared template filename")
        if raw.get("handoffs") or raw.get("acceptance_cases") or "handoff_validation" in raw:
            raise ValueError("A workflow design uses Markdown guidance; explicit handoff contracts belong to legacy designs")
        workflow = workflow.strip()
    elif "workflow_grade" in raw:
        raise ValueError("workflow_grade requires a workflow guide")
    handoffs = raw.get("handoffs", [])
    if not isinstance(handoffs, list):
        raise ValueError("ecosystem handoffs must be an array")
    seen = set()
    for handoff in handoffs:
        if not isinstance(handoff, dict) or set(handoff) - {"terminal_replay", "rules", "duplicate", "no_transfer"} != {
            "producer", "recipient", "produce_tool", "receive_tool", "payload", "payload_path",
        }:
            raise ValueError("each handoff needs producer, recipient, produce_tool, receive_tool, payload and payload_path")
        if "rules" in handoff and (not isinstance(handoff["rules"], str) or not handoff["rules"].strip()):
            raise ValueError("handoff rules must describe field ownership and observable behavior")
        if "duplicate" in handoff:
            rule = handoff["duplicate"]
            if not isinstance(rule, dict) or rule.get("mode") not in ("reject", "return_existing"):
                raise ValueError("duplicate.mode must be reject or return_existing")
            if rule["mode"] == "return_existing":
                path = rule.get("receipt_path")
                if (set(rule) != {"mode", "receipt_path"} or not isinstance(path, list) or not path
                        or any(not isinstance(key, str) or not key for key in path)):
                    raise ValueError("return_existing needs a receipt_path to a stable public identifier")
            elif set(rule) != {"mode"}:
                raise ValueError("duplicate reject takes only mode")
        producer, recipient = handoff["producer"], handoff["recipient"]
        if (not isinstance(producer, str) or not isinstance(recipient, str)
                or producer not in environments or recipient not in environments or producer == recipient):
            raise ValueError("handoff producer and recipient must be distinct ecosystem members")
        for key in ("produce_tool", "receive_tool"):
            value = handoff[key]
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", value):
                raise ValueError(f"handoff {key} must be a public tool name without an environment prefix")
        path = handoff["payload_path"]
        if not isinstance(path, list) or any(not isinstance(segment, str) or not segment for segment in path):
            raise ValueError("handoff payload_path must be a JSON path array of object keys; [] means the whole response")
        if not isinstance(handoff["payload"], dict) or not handoff["payload"]:
            raise ValueError("handoff payload must be a non-empty literal wire object")
        if "no_transfer" in handoff:
            empty = handoff["no_transfer"]
            try:
                if not path or not isinstance(empty, dict) or at(empty, path) is not None:
                    raise ValueError
                json.dumps(empty, allow_nan=False)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("no_transfer must be a finite result with explicit null at the nested payload_path") from exc
        try:
            json.dumps(handoff["payload"], allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("handoff payload must contain finite JSON values") from exc
        if "terminal_replay" in handoff:
            rule = handoff["terminal_replay"]
            wire = handoff["payload"]
            if (not isinstance(rule, dict) or set(rule) != {"field", "value", "read_tool", "read_args", "read_path"}
                    or not isinstance(rule["field"], str) or rule["field"] not in wire
                    or not isinstance(rule["value"], str) or not rule["value"]
                    or not isinstance(rule["read_tool"], str) or not re.fullmatch(r"[A-Za-z]\w*", rule["read_tool"])
                    or not isinstance(rule["read_args"], dict) or not rule["read_args"]
                    or any(not isinstance(k, str) or not k or not isinstance(v, str) or v not in wire or v == rule["field"]
                           for k, v in rule["read_args"].items())
                    or not isinstance(rule["read_path"], list) or not rule["read_path"]
                    or any(not isinstance(k, str) or not k for k in rule["read_path"])):
                raise ValueError("terminal_replay needs a wire state/value, identity-bound read arguments and result path")
        identity = (producer, handoff["produce_tool"], recipient, handoff["receive_tool"])
        if identity in seen:
            raise ValueError("duplicate handoff operations")
        seen.add(identity)
    cases = raw.get("acceptance_cases", [])
    if not isinstance(cases, list):
        raise ValueError("acceptance_cases must be an array")
    if cases:
        acceptance_interface(cases, environments)
        if len({case["id"] for case in cases}) != len(cases):
            raise ValueError("duplicate acceptance case id")
        if handoffs and not has_handoff_readback(cases, handoffs):
            raise ValueError("An acceptance case must pass the producer's actual wire as receiver arguments "
                             "using $result and assert a later public read from that recipient.")
    receipt_key = "workflow_grade" if workflow else "handoff_validation"
    validation = raw.get(receipt_key)
    if validation is not None:
        if (not isinstance(validation, dict)
                or not {"passed", "contract_hash", "source_hashes"} <= set(validation)
                or set(validation) - {"passed", "contract_hash", "source_hashes", "artifact"}
                or type(validation["passed"]) is not bool
                or not isinstance(validation["contract_hash"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", validation["contract_hash"])
                or ("artifact" in validation and (not isinstance(validation["artifact"], str)
                    or not validation["artifact"].strip()))
                or not isinstance(validation["source_hashes"], dict)
                or any(name not in environments or not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                       for name, value in validation["source_hashes"].items())):
            raise ValueError(f"{receipt_key} must contain passed, contract_hash and member source_hashes")
    return {
        "name": name, "description": description.strip(),
        "keywords": list(dict.fromkeys(k.strip() for k in keywords)),
        **({"facts": facts.strip()} if facts else {}),
        **({"initial_time": initial_time} if initial_time is not None else {}),
        **({"handoffs": deepcopy(handoffs)} if handoffs else {}),
        **({"acceptance_cases": deepcopy(cases)} if cases else {}),
        **({"workflow": workflow} if workflow else {}),
        **({receipt_key: deepcopy(validation)} if validation is not None else {}),
        **({"research_guidance": {member: text.strip() for member, text in research_guidance.items()}}
           if research_guidance else {}),
        "environments": {k: v.strip() for k, v in environments.items()},
    }


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate ecosystem registry key: {key!r}")
        result[key] = value
    return result


def load_ecosystems(path: str | Path) -> dict:
    """Missing registry means first use; malformed registries fail without being overwritten."""
    path = Path(path)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(raw, dict):
        raise ValueError("ecosystem registry must be a JSON object keyed by unique name")
    result = {}
    for name, value in raw.items():
        if not isinstance(value, dict):
            raise ValueError(f"ecosystem {name!r} must be an object")
        if "name" in value and value["name"] != name:
            raise ValueError(f"ecosystem name does not match registry key {name!r}")
        result[name] = validate_ecosystem({**value, "name": name})
    return result


def save_ecosystems(path: str | Path, registry: dict) -> None:
    """Publish validated ecosystem definitions with one registry write."""
    normalized = {}
    for name, value in registry.items():
        if value.get("name", name) != name:
            raise ValueError(f"ecosystem name does not match registry key {name!r}")
        normalized[name] = validate_ecosystem({**value, "name": name})
    payload = {name: {k: v for k, v in entry.items() if k != "name"}
               for name, entry in normalized.items()}
    write_ecosystem_json(path, payload)


def write_ecosystem_json(path: str | Path, payload: dict) -> None:
    """Replace complete JSON atomically; registry writers also hold ecosystem_lock."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False) as output:
            temporary = Path(output.name)
            json.dump(payload, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def native_handoff_passed(spec, audit):
    """Only a complete, successful native audit can issue a joint execution receipt."""
    if spec.get("workflow"):
        return False
    contracts = spec.get("handoffs", [])
    if (not isinstance(audit, dict) or audit.get("status") != "passed" or "regressions" in audit
            or audit.get("error") or audit.get("contract_hash") != handoff_fingerprint(spec)
            or any(row.get("status") not in {"compatible", "needs_evidence"}
                   for row in audit.get("source_checks", []))):
        return False
    hashes = audit.get("source_hashes", {})
    if (not isinstance(hashes, dict) or set(hashes) != set(spec["environments"])
            or any(not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                   for digest in hashes.values())):
        return False
    expected = {(h["producer"], h["recipient"], f"{h['producer'].lower()}_{h['produce_tool']}",
                 f"{h['recipient'].lower()}_{h['receive_tool']}") for h in contracts}
    terminal_edges = {(h["producer"], h["recipient"], f"{h['producer'].lower()}_{h['produce_tool']}",
                       f"{h['recipient'].lower()}_{h['receive_tool']}") for h in contracts if "terminal_replay" in h}
    checks = audit.get("checks", [])
    return (isinstance(checks, list) and len(checks) == len(expected)
            and all(isinstance(row, dict) and row.get("passed") is True and not row.get("errors")
                    and type(row.get("required_receipts")) is int and row["required_receipts"] >= 1
                    and type(row.get("fresh_receipts")) is int
                    and row.get("completed_receipts") == row["fresh_receipts"] >= row["required_receipts"]
                    and not row.get("pending_receipts")
                    and ((row.get("producer"), row.get("recipient"), row.get("produce_tool"), row.get("receive_tool"))
                         not in terminal_edges or (bool(row.get("terminal_probes"))
                            and all(isinstance(p, dict) and p.get("passed") is True for p in row["terminal_probes"])))
                    for row in checks)
            and {(row.get("producer"), row.get("recipient"), row.get("produce_tool"), row.get("receive_tool"))
                 for row in checks} == expected)


def usable_ecosystems(registry: dict, admitted: list[str], max_envs: int, source_hashes=None) -> dict:
    available = set(admitted)
    def verified(spec):
        if not spec.get("workflow") and not requires_joint_validation(spec):
            return True # Legacy settings retain their existing admission policy.
        receipt = spec.get("workflow_grade" if spec.get("workflow") else "handoff_validation", {})
        return (receipt.get("passed") is True and receipt.get("contract_hash") == handoff_fingerprint(spec)
                and source_hashes is not None
                and set(receipt.get("source_hashes", {})) == set(spec["environments"])
                and all(receipt.get("source_hashes", {}).get(name) == source_hashes.get(name)
                        and source_hashes.get(name) for name in spec["environments"]))
    return {name: spec for name, spec in registry.items()
            if len(spec["environments"]) <= max_envs
            and set(spec["environments"]) <= available and verified(spec)}


def covered_environments(registry: dict) -> set[str]:
    return {env for spec in registry.values() for env in spec["environments"]}


def read_target_counts(task_root: str | Path) -> dict[str, int]:
    """Count scheduling attempts across batch folders, not the union of unexecuted future phases."""
    counts = {}
    for path in Path(task_root).glob("*/run.json"):
        try:
            batch = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for chain in batch.get("chains", []) if isinstance(batch, dict) else []:
            target = chain.get("target_env")
            if isinstance(target, str) and target:
                counts[target] = counts.get(target, 0) + 1
    return counts


def read_prior_storylines(task_root: str | Path, target: str, exclude: Path, limit: int = 8) -> list[str]:
    """The newest other plans opening on `target`: persona and first event, so a new plan can differ."""
    plans = []
    for path in Path(task_root).glob("*/plan.json"):
        if path.parent == exclude:
            continue
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
            if target in plan["phases"][0]["envs"]:
                plans.append((path.stat().st_mtime, str(plan["persona"]), str(plan["phases"][0]["event"])))
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
    return [f"{' '.join(persona.split())[:160]} | {' '.join(event.split())[:240]}"
            for _, persona, event in sorted(plans, reverse=True)[:limit]]


def summarize_ecosystems(registry: dict) -> str:
    """Bound the Design prompt; full-catalog name validation remains with the caller."""
    if not registry:
        return "None."

    def compact(value, limit):
        value = " ".join(str(value).split())
        return value if len(value) <= limit else value[:limit - 1] + "…"

    lines, keywords, shapes = [], Counter(), Counter()
    for name, spec in registry.items():
        place = compact((spec.get("facts") or spec["description"]).split(". ")[0], 160)
        members = list(spec["environments"])
        handoffs = spec.get("handoffs", [])
        edges = {(h["producer"], h["recipient"]) for h in handoffs}
        direction = ", reciprocal" if any((b, a) in edges for a, b in edges) else ""
        shape = f"{len(members)} members, {len(handoffs)} declared handoffs{direction}"
        shapes[shape] += 1
        keywords.update(sorted(set(compact(k, 40) for k in spec["keywords"])))
        more = f" (+{len(members) - 6} more)" if len(members) > 6 else ""
        lines.append(
            f"- {compact(name, 80)}: {', '.join(compact(k, 40) for k in spec['keywords'][:6])}; "
            f"{place}; members: {', '.join(compact(m, 40) for m in members[:6])}{more}; shape: {shape}"
        )
    if sum(map(len, lines)) + len(lines) - 1 <= 12_000:
        return "\n".join(lines)

    # Aggregate every setting before keeping example details. This is prompt context,
    # not the registry used for collision checks or admission.
    header = (
        f"Catalog: {len(registry)} ecosystems. Frequent domain cues: "
        + ", ".join(f"{k} ({count})" for k, count in keywords.most_common(40))
        + ". Shapes: "
        + "; ".join(f"{shape} ({count})" for shape, count in shapes.most_common(8))
        + ".\nSelected setting examples (other details omitted; names remain reserved):"
    )
    selected, used = [], len(header)
    for line in reversed(lines):
        if used + len(line) + 1 > 12_000:
            break
        selected.append(line)
        used += len(line) + 1
    return "\n".join([header, *reversed(selected)])


def render_ecosystem(spec: dict, *, member=None, surface=None, rules_only=False) -> str:
    if not spec:
        return ""
    handoffs = spec.get("handoffs", [])
    if surface is None:
        surface = (acceptance_interface(spec.get("acceptance_cases", []), spec["environments"], handoffs)
                   if not rules_only and not spec.get("workflow") else {})
    contracts = []
    visible = set()
    # 全图的端点始终可见，成员只展开自己参与的条款。节选与全本共用同一段渲染。
    if handoffs:
        contracts.append("## Shared handoff contracts")
        contracts.append("A refused request writes no receipt and consumes no ID. "
                         "A completed business decision may store a negative outcome and return its record.")
    for edge in handoffs:
        send = edge["producer"].lower() + "_" + edge["produce_tool"]
        receive = edge["recipient"].lower() + "_" + edge["receive_tool"]
        contracts.append(f"- `{send}` → `{receive}`")
        if member and member not in (edge["producer"], edge["recipient"]):
            continue
        visible.update((send, receive))
        if edge.get("rules"):
            contracts.append("  " + edge["rules"])
        if "no_transfer" in edge:
            contracts.append("  - No delivery or state change for this exact result: "
                             + json.dumps(edge["no_transfer"], ensure_ascii=False) + ".")
        policy = edge.get("duplicate", {"mode": "reject"})
        contracts.append("  - Exact repeat, with no writes: " + json.dumps(policy, ensure_ascii=False) + ".")
        if not rules_only:
            contracts.append(f"  - Producer result path `{json.dumps(edge['payload_path'])}`. "
                             f"Receiver wire example `{json.dumps(edge['payload'], ensure_ascii=False)}`.")
        if edge.get("terminal_replay"):
            visible.add(edge["recipient"].lower() + "_" + edge["terminal_replay"]["read_tool"])
            contracts.append(f"  - Terminal readback `{json.dumps(edge['terminal_replay'], ensure_ascii=False)}`.")
    return "\n".join([
        f"Ecosystem: {spec['name']}", spec["description"],
        *([f"Shared facts every member uses: {spec['facts']}"] if spec.get("facts") else []),
        *([f"Shared initial_time: {spec['initial_time']}. Every member default current_time must represent this exact instant; align opening fixtures with it."]
          if spec.get("initial_time") else []),
        *([spec["workflow"]] if spec.get("workflow") else []),
        *contracts,
        *(["Public operations used by callers (preserve these named arguments and result paths):"] if surface else []),
        *(f"- {tool}: named arguments {sorted(fields['inputs'])}, result paths {', '.join(sorted(fields['returns'])) or 'unspecified'}"
          for tool, fields in surface.items() if tool != "advance_ecosystem_time"
          and (not member or tool.startswith(member.lower() + "_") or tool in visible)),
        "Keywords: " + ", ".join(spec["keywords"]),
        "Environment responsibilities:",
        *(f"- {name}: {role}" for name, role in spec["environments"].items()),
    ])
