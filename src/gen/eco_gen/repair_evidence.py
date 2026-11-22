"""Declarative public-call regressions; execution stays in the joint audit driver."""

import json

from src.gen.evidence import wire_values_equal
from src.gen.patch import at, resolve_arguments, same_json


def case_spec(case, *, members=None):
    if not isinstance(case, dict) or not isinstance(case.get("id"), str) or not case["id"]:
        raise ValueError("Every regression needs a nonempty id")
    calls, assertions = case.get("calls"), case.get("assertions")
    if not isinstance(calls, list) or not 1 <= len(calls) <= 80:
        raise ValueError("A regression needs 1..80 public calls")
    if not isinstance(assertions, list) or not 1 <= len(assertions) <= 40:
        raise ValueError("A regression needs 1..40 assertions")
    for call in calls:
        if (not isinstance(call, dict) or set(call) != {"tool", "arguments"}
                or not isinstance(call["tool"], str) or not isinstance(call["arguments"], dict)):
            raise ValueError("Regression calls need a public tool and object arguments")
    for check in assertions:
        if (not isinstance(check, dict) or check.get("target") not in {"result", "state"}
                or "equals" not in check or not isinstance(check.get("path"), list)
                or any(not isinstance(k, str) and type(k) is not int for k in check["path"])
                or ("preserve" in check and type(check["preserve"]) is not bool)):
            raise ValueError("Assertions need target, literal path array, equals and optional preserve boolean")
        if check["target"] == "result" and (type(check.get("call")) is not int
                                             or not 0 <= check["call"] < len(calls)):
            raise ValueError("Assertion call index is outside the regression")
        if check["target"] == "state" and members is not None:
            if not check["path"] or check["path"][0] not in members:
                raise ValueError(f"Regression state path must start with a known member: {sorted(members)}")


def required_cases(spec, published):
    """Combine design commitments and later repairs without changing either source."""
    cases = {}
    for case in [*spec.get("acceptance_cases", ()), *published]:
        key = case["id"]
        if key in cases and cases[key] != case:
            raise ValueError(f"Conflicting ecosystem case id: {key}")
        cases[key] = case
    return list(cases.values())


def _result_refs(value):
    if isinstance(value, dict):
        if "$result" in value:
            yield value
        else:
            for item in value.values():
                yield from _result_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _result_refs(item)


def acceptance_interface(cases, members, handoffs=()):
    """Expose the tool inputs and output paths needed by callers, without private test values."""
    tools = {}
    prefixes = tuple(name.lower() + "_" for name in members)
    for case in cases:
        case_spec(case, members=members)
        if set(case) != {"id", "calls", "assertions"}:
            raise ValueError("Design acceptance cases contain only id, calls and assertions")
        calls = case["calls"]
        for i, call in enumerate(calls):
            name, args = call["tool"], call["arguments"]
            if name != "advance_ecosystem_time" and not name.startswith(prefixes):
                raise ValueError(f"{case['id']}: {name} must use a member's public tool prefix")
            entry = tools.setdefault(name, {"inputs": set(), "returns": set()})
            if "$result" not in args:
                entry["inputs"].update(args)
            for ref in _result_refs(args):
                index, path = ref.get("$result"), ref.get("path")
                if (set(ref) != {"$result", "path"} or type(index) is not int or not 0 <= index < i
                        or not isinstance(path, list) or any(type(k) not in (str, int) for k in path)):
                    raise ValueError(f"{case['id']}: call {i} needs a preceding $result and a literal path")
                tools[calls[index]["tool"]]["returns"].add(json.dumps(path, ensure_ascii=False))
        for check in case["assertions"]:
            if check["target"] == "result":
                tools[calls[check["call"]]["tool"]]["returns"].add(json.dumps(check["path"], ensure_ascii=False))
    for edge in handoffs:
        prefix = edge["recipient"].lower() + "_"
        receive = prefix + edge["receive_tool"]
        if receive in tools:
            tools[receive]["inputs"].update(edge["payload"])
        # 终态读回和稳定收据也是调用者可依赖的公开路径。
        if terminal := edge.get("terminal_replay"):
            read = tools.setdefault(prefix + terminal["read_tool"], {"inputs": set(), "returns": set()})
            read["inputs"].update(terminal["read_args"])
            read["returns"].add(json.dumps(terminal["read_path"], ensure_ascii=False))
        if path := edge.get("duplicate", {}).get("receipt_path"):
            receipt = tools.setdefault(receive, {"inputs": set(), "returns": set()})
            receipt["inputs"].update(edge["payload"])
            receipt["returns"].add(json.dumps(path, ensure_ascii=False))
    return tools


def refusal_calls(case):
    """固定用例中明确要求接口拒绝的调用；普通业务状态不表示拒收。"""
    return {a["call"] for a in case["assertions"] if a["target"] == "result" and (
        (a["path"][:1] == ["error"] and bool(a["equals"]))
        or (a["path"] == ["success"] and a["equals"] is False)
        or (a["path"] == ["status"] and a["equals"] == "error"))}


def validate_case_routes(cases, handoffs):
    """Check the source of each positive transfer before building either member."""
    receivers = {}
    for edge in handoffs:
        name = edge["recipient"].lower() + "_" + edge["receive_tool"]
        receivers.setdefault(name, []).append(edge)
    for case in cases:
        calls = case["calls"]
        refusals = refusal_calls(case)
        for index, call in enumerate(calls):
            edges = receivers.get(call["tool"])
            if not edges:
                continue
            # 显式的拒收反例可以有意传错值；正常交接必须使用真实上游结果。
            if index in refusals:
                continue
            args = call["arguments"]
            for edge in edges:
                producer = edge["producer"].lower() + "_" + edge["produce_tool"]
                if "$result" in args:
                    ref = args["$result"]
                    if calls[ref]["tool"] == producer and args["path"] == edge["payload_path"]:
                        break
                else:
                    # 可选的本地参数不属于传输字段；所有传输字段须来自同一次导出。
                    refs = [args.get(key) for key in edge["payload"]]
                    if all(isinstance(ref, dict) and "$result" in ref and
                           calls[ref["$result"]]["tool"] == producer and ref["path"] == edge["payload_path"] + [key]
                           for key, ref in zip(edge["payload"], refs)) and len({ref["$result"] for ref in refs}) == 1:
                        break
            else:
                raise ValueError(f"{case['id']} call {index} ({call['tool']}): forward the declared "
                                 "producer output at its payload_path; use a separate export step if needed.")


def has_handoff_readback(cases, handoffs):
    """At least one design case must forward a real wire and assert a later recipient read."""
    recipients = {h["recipient"].lower() + "_" + h["receive_tool"]: h["recipient"].lower() + "_"
                  for h in handoffs}
    routes = {(h["producer"].lower() + "_" + h["produce_tool"], h["recipient"].lower() + "_" + h["receive_tool"],
               tuple(h["payload_path"])) for h in handoffs}
    for case in cases:
        calls = case["calls"]
        for i, call in enumerate(calls):
            name, ref = call["tool"], call["arguments"]
            if name not in recipients or "$result" not in ref:
                continue
            if (calls[ref["$result"]]["tool"], name, tuple(ref["path"])) not in routes:
                continue
            for check in case["assertions"]:
                if check["target"] == "result" and check["call"] > i:
                    read = calls[check["call"]]["tool"]
                    if read != name and read.startswith(recipients[name]):
                        return True
    return False


def regressions_passed(cases, report, *, source_hashes=None):
    """A partial case run cannot discharge the required recovery obligations."""
    rows = report.get("regressions", []) if isinstance(report, dict) else None
    return (isinstance(report, dict) and report.get("status") == "passed" and not report.get("error")
            and (source_hashes is None or report.get("source_hashes") == source_hashes)
            and isinstance(rows, list) and len(rows) == len(cases)
            and all(isinstance(row, dict) and row.get("passed") is True for row in rows)
            and {row.get("id") for row in rows} == {case["id"] for case in cases})


def execute_case(case, call, state, *, call_refusal=None):
    case_spec(case)
    results, unresolved = [], []
    refusals = refusal_calls(case) if call_refusal else set()
    for index, step in enumerate(case["calls"]):
        try:
            arguments = resolve_arguments(step["arguments"], results)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            unresolved.append(index)
            result = {"error": {"code": "REGRESSION_REFERENCE_UNAVAILABLE", "message": str(exc)}}
        else:
            invoke = call_refusal if index in refusals else call
            result = invoke(step["tool"], arguments)
        try:
            result = json.loads(result)
        except (TypeError, ValueError):
            pass
        results.append(result)
    world = state()
    checks, observed = [], []
    for assertion in case["assertions"]:
        try:
            actual = at(world if assertion["target"] == "state" else results[assertion["call"]], assertion["path"])
        except (KeyError, IndexError, TypeError):
            checks.append(False) # A missing key is never proof of a JSON null.
            observed.append({"missing": True})
        else:
            # 公开返回按交接读回的 JSON 值比较；状态快照保留原有的精确比较。
            equal = wire_values_equal if assertion["target"] == "result" else same_json
            checks.append(equal(actual, assertion["equals"]))
            observed.append(actual)
    return {"id": case["id"], "passed": all(checks) and not unresolved, "assertions": checks,
            "observed": observed, "unresolved_calls": unresolved}
