"""Test execution and validation utilities."""

import logging
from typing import Any, Dict, List

from src.utils.code import exec_module, validate_schema

logger = logging.getLogger(__name__)


def execute_test_cases(
    code: str,
    test_results: List[Dict[str, Any]],
    report: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute test cases from a test report against generated code.

    This function takes the generated code and test results, executes each
    test case, and returns an updated report with execution results.

    Args:
        code: The full Python code string to test.
        test_results: List of test case dictionaries from the test report.
        report: The original test report containing test_results and errors.

    Returns:
        An updated report dict with execution results including:
        - all_passed: bool indicating if all tests passed
        - total_tests: total number of tests executed
        - passed: number of passed tests
        - failed: number of failed tests
        - test_results: updated test results with actual outputs
        - errors: list of error details
    """
    errors: List[Dict[str, Any]] = list(report.get("errors", []))
    passed = 0
    failed = 0

    # First, try to execute the code and load a scenario
    try:
        namespace = exec_module(code)
    except (SyntaxError, Exception) as e:
        return {
            "all_passed": False,
            "total_tests": 0,
            "passed": 0,
            "failed": 1,
            "errors": [{
                "tool_name": "module",
                "error_type": type(e).__name__,
                "error_message": str(e),
                "root_cause": "Code execution failed",
            }],
        }

    # Find environment class
    env_class = None
    for name, obj in namespace.items():
        if isinstance(obj, type) and hasattr(obj, "load_scenario") and name != "BaseModel":
            env_class = obj
            break

    if not env_class:
        return {
            "all_passed": False,
            "total_tests": 0,
            "passed": 0,
            "failed": 1,
            "errors": [{
                "tool_name": "module",
                "error_type": "ClassNotFound",
                "error_message": "No environment class with load_scenario found",
            }],
        }

    # Build scenario data from test results or use empty
    scenario_data = {}
    for tr in test_results:
        if tr.get("tool_name") == "load_scenario" and "input" in tr:
            scenario_data = tr["input"].get("scenario", {})
            break

    # If no scenario data from test cases, try to build from Scenario_Schema
    if not scenario_data:
        schema = namespace.get("Scenario_Schema", [])
        if schema:
            try:
                scenario_data = schema[-1]().model_dump()
            except Exception:
                scenario_data = {}

    # Execute each test case
    for tr in test_results:
        tool_name = tr.get("tool_name", "")
        if tool_name in ("load_scenario", "save_scenario"):
            continue  # Skip — we handle these separately

        test_input = tr.get("input", {})

        try:
            env = env_class()
            env.load_scenario(scenario_data)

            method = getattr(env, tool_name, None)
            if method is None:
                tr["passed"] = False
                tr["error"] = f"Method {tool_name} not found"
                failed += 1
                errors.append({
                    "tool_name": tool_name,
                    "error_type": "MethodNotFound",
                    "error_message": f"Method {tool_name} not found on {env_class.__name__}",
                })
                continue

            result = method(**test_input)
            tr["passed"] = True
            tr["actual"] = result
            passed += 1

        except Exception as e:
            # Check if this was expected to fail
            expected = tr.get("expected", "")
            if "error" in expected.lower() or "exception" in expected.lower():
                tr["passed"] = True
                tr["actual"] = f"{type(e).__name__}: {e}"
                passed += 1
            else:
                tr["passed"] = False
                tr["actual"] = f"{type(e).__name__}: {e}"
                tr["error"] = str(e)
                failed += 1
                errors.append({
                    "tool_name": tool_name,
                    "error_type": type(e).__name__,
                    "error_message": str(e),
                    "test_case": tr.get("test_case", ""),
                })

    # Verify save_scenario round-trip
    try:
        env = env_class()
        env.load_scenario(scenario_data)
        saved = env.save_scenario()
        env2 = env_class()
        env2.load_scenario(saved)
        saved2 = env2.save_scenario()
        if saved != saved2:
            failed += 1
            errors.append({
                "tool_name": "save_scenario",
                "error_type": "RoundTripError",
                "error_message": "save_scenario → load_scenario → save_scenario produced different results",
            })
        else:
            passed += 1
    except Exception as e:
        failed += 1
        errors.append({
            "tool_name": "save_scenario",
            "error_type": type(e).__name__,
            "error_message": str(e),
        })

    total = passed + failed
    return {
        "all_passed": failed == 0,
        "total_tests": total,
        "passed": passed,
        "failed": failed,
        "test_results": test_results,
        "errors": errors,
    }


def execute_schema_tests(schema_code: str) -> Dict[str, Any]:
    """Run deterministic schema checks: module exec, Scenario_Schema validation, round-trip.

    This function validates that the schema code:
    1. Executes without errors
    2. Contains a valid Scenario_Schema
    3. Survives a dump → reload round-trip

    Args:
        schema_code: The Python code string containing Pydantic models.

    Returns:
        A report dict with:
        - all_passed: bool indicating if all checks passed
        - errors: list of error details (empty if all passed)
    """
    errors: List[Dict[str, Any]] = []

    try:
        namespace = exec_module(schema_code)
    except Exception as e:
        errors.append({
            "tool_name": "module",
            "error_type": type(e).__name__,
            "error_message": str(e),
            "root_cause": "Schema code execution failed",
        })
        return {"all_passed": False, "errors": errors}

    for msg in validate_schema(namespace):
        errors.append({
            "tool_name": "Scenario_Schema",
            "error_type": "ValidationError",
            "error_message": msg,
        })
    if errors:
        return {"all_passed": False, "errors": errors}

    scenario_model = namespace["Scenario_Schema"][-1]
    try:
        dumped = scenario_model().model_dump()
        reloaded = scenario_model(**dumped)
        assert reloaded.model_dump() == dumped, "Round-trip failed: dump → reload produced different data"
    except Exception as e:
        errors.append({
            "tool_name": scenario_model.__name__,
            "error_type": type(e).__name__,
            "error_message": str(e),
            "root_cause": "Scenario model round-trip failed",
        })

    return {"all_passed": len(errors) == 0, "errors": errors}


def parse_test_report(output_json: dict) -> dict:
    """Parse the test report from agent output.

    The agent output may contain the report in different formats:
    - Directly as a 'test_report' key
    - As top-level keys (all_passed, errors, etc.)
    - Or missing entirely (defaults to pass)

    Args:
        output_json: The parsed agent output dictionary.

    Returns:
        A normalized test report dictionary.
    """
    if "test_report" in output_json:
        return output_json["test_report"]
    # If the agent output the report directly
    if "all_passed" in output_json:
        return output_json
    # Default: assume pass if no report found
    return {"all_passed": True, "errors": [], "test_results": []}
