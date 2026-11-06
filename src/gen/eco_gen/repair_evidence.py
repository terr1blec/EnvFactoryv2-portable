"""Declarative public-call regressions; execution stays in the joint audit driver."""

import json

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


def regressions_passed(cases, report, *, source_hashes=None):
    """A partial case run cannot discharge the required recovery obligations."""
    rows = report.get("regressions", []) if isinstance(report, dict) else None
    return (isinstance(report, dict) and report.get("status") == "passed" and not report.get("error")
            and (source_hashes is None or report.get("source_hashes") == source_hashes)
            and isinstance(rows, list) and len(rows) == len(cases)
            and all(isinstance(row, dict) and row.get("passed") is True for row in rows)
            and {row.get("id") for row in rows} == {case["id"] for case in cases})


def execute_case(case, call, state):
    case_spec(case)
    results, unresolved = [], []
    for index, step in enumerate(case["calls"]):
        try:
            arguments = resolve_arguments(step["arguments"], results)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            unresolved.append(index)
            result = {"error": {"code": "REGRESSION_REFERENCE_UNAVAILABLE", "message": str(exc)}}
        else:
            result = call(step["tool"], arguments)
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
            checks.append(same_json(actual, assertion["equals"]))
            observed.append(actual)
    return {"id": case["id"], "passed": all(checks) and not unresolved, "assertions": checks,
            "observed": observed, "unresolved_calls": unresolved}
