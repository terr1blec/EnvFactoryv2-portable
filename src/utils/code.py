"""Code execution and validation utilities."""

import ast
import contextlib
import io
import traceback
from typing import Any, Dict, List


def validate_syntax(code: str) -> bool:
    """Check Python code syntax.

    Returns True if valid, raises SyntaxError otherwise.
    """
    try:
        ast.parse(code)
        return True
    except SyntaxError as e:
        raise SyntaxError(
            f"Syntax error at line {e.lineno}, column {e.offset} for code: {e.text}: {e.msg}"
        ) from e


def exec_module(code: str) -> dict[str, Any]:
    """Execute Python code string and return the resulting namespace.

    Returns the namespace dict containing all defined names.
    Raises on syntax or import errors.
    """
    validate_syntax(code)
    namespace: dict[str, Any] = {}
    exec(code, namespace)
    return namespace


def execute_test_cases_from_code(test_code: str, code_under_test: str) -> Dict[str, Any]:
    """Execute test cases from executable test code string.

    This function:
    1. Executes the test code to define the run_tests function
    2. Calls run_tests(code_under_test) to get the test report
    3. Returns the test report

    Args:
        test_code: Python code string containing run_tests function.
        code_under_test: The code to be tested.

    Returns:
        A report dict with:
        - all_passed: bool indicating if all tests passed
        - total_tests: total number of tests executed
        - passed: number of passed tests
        - failed: number of failed tests
        - test_results: list of test results
        - errors: list of error details
    """
    try:
        namespace = {}
        exec(test_code, namespace)

        run_tests = namespace.get("run_tests")
        if not run_tests:
            return {
                "all_passed": False,
                "total_tests": 0,
                "passed": 0,
                "failed": 1,
                "test_results": [],
                "errors": [{"tool_name": "test_code", "error_type": "FunctionNotFound", "error_message": "run_tests function not found in test code"}]
            }

        report = run_tests(code_under_test)
        return report

    except Exception as e:
        return {
            "all_passed": False,
            "total_tests": 0,
            "passed": 0,
            "failed": 1,
            "test_results": [],
            "errors": [{"tool_name": "test_code", "error_type": type(e).__name__, "error_message": str(e)}]
        }


def execute_test_script(test_script: str, code_under_test: str) -> Dict[str, Any]:
    """Run the environment code plus a complete test script, capturing output.

    The environment implementation (`code_under_test`: Pydantic schema + tool
    class + `TOOL_CLASS`) is prepended so the test script can reference the
    environment classes directly instead of redefining them. The combined
    program is exec'd in-process with `__name__ == "__main__"` so a
    `if __name__ == "__main__": main()` guard fires, and stdout/stderr are
    captured for an agent to judge (there is no rule-based pass/fail here).

    A well-formed test script guards each tool call and prints the outcome, so
    genuine environment bugs surface as printed tracebacks with ``ran=True``.
    Only a harness-level mistake (syntax error, unguarded call that propagates)
    aborts the program, which is reported as ``ran=False``.

    Args:
        test_script: Python source defining and invoking the test harness.
        code_under_test: The full environment implementation to test against.

    Returns:
        A dict with:
        - ran: True if the program ran to completion, False if an uncaught
          exception aborted it (a script/harness fault, not an env-tool bug).
        - stdout: captured standard output (the primary signal for the judge).
        - stderr: captured standard error.
        - error: traceback string when ``ran`` is False, else None.
    """
    combined = f"{code_under_test}\n\n{test_script}"
    stdout, stderr = io.StringIO(), io.StringIO()
    namespace: dict[str, Any] = {"__name__": "__main__"}

    try:
        validate_syntax(combined)
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exec(combined, namespace)
        return {
            "ran": True,
            "stdout": stdout.getvalue(),
            "stderr": stderr.getvalue(),
            "error": None,
        }
    except Exception:
        return {
            "ran": False,
            "stdout": stdout.getvalue(),
            "stderr": stderr.getvalue(),
            "error": traceback.format_exc(),
        }


def _find_main_model(namespace: Dict[str, Any]) -> Any:
    """Return the main schema model from an executed schema namespace.

    A schema may define several Pydantic models (entities + a wrapping
    scenario model). By convention the schema ends with
    `DATABASE_SCHEMA = [Model1, Model2, ...]` and the wrapping scenario model
    is listed LAST, so we return `DATABASE_SCHEMA[-1]` when available. If that
    list is missing or malformed, we fall back to the last-defined `BaseModel`
    subclass in insertion order, ignoring the imported `BaseModel` base itself.
    """
    from pydantic import BaseModel

    schema = namespace.get("DATABASE_SCHEMA")
    if isinstance(schema, (list, tuple)) and schema:
        candidate = schema[-1]
        if isinstance(candidate, type) and issubclass(candidate, BaseModel) and candidate is not BaseModel:
            return candidate

    main_model = None
    for obj in namespace.values():
        if isinstance(obj, type) and issubclass(obj, BaseModel) and obj is not BaseModel:
            main_model = obj
    return main_model


def _error_report(error_type: str, error_message: str) -> Dict[str, Any]:
    """Build a module-level failure report (no test cases were run)."""
    return {
        "all_passed": False,
        "total_tests": 0,
        "passed": 0,
        "failed": 1,
        "test_results": [],
        "errors": [{"error_type": error_type, "error_message": error_message}],
    }


def load_test_cases_into_schema(
    test_cases: List[Dict[str, Any]],
    schema_code: str,
    require_all_fields: bool = True,
) -> Dict[str, Any]:
    """Validate that each JSON test case loads into the schema's main model.

    The generated schema (`schema_code`) may define several Pydantic models;
    only the last-defined one (the scenario wrapper) is verified. Each test
    case is a JSON object that should instantiate that model successfully via
    `MainModel(**test_case)`.

    Args:
        test_cases: List of JSON objects, each a candidate scenario instance.
        schema_code: Python source defining the Pydantic schema.
        require_all_fields: If True, a test case must explicitly provide every
            top-level field of the main model — relying on defaults counts as a
            failure (ensures full field coverage).

    Returns:
        A report dict with `all_passed`, `total_tests`, `passed`, `failed`,
        `model`, `test_results`, and `errors`, matching the shape consumed by
        the pipeline's feedback routing.
    """
    # Execute the schema code.
    try:
        namespace = exec_module(schema_code)
    except Exception as e:
        return _error_report(type(e).__name__, f"Schema code failed to execute: {e}")

    # Locate the main (last-defined) model.
    main_model = _find_main_model(namespace)
    if main_model is None:
        return _error_report(
            "ModelNotFound",
            "No Pydantic BaseModel subclass found in the schema code.",
        )

    if not isinstance(test_cases, list):
        return _error_report(
            "InvalidTestCases",
            f"test_cases must be a JSON array of objects, got {type(test_cases).__name__}.",
        )
    if not test_cases:
        return _error_report(
            "EmptyTestCases",
            "No test cases were provided; expected at least one scenario instance.",
        )

    field_names = set(main_model.model_fields.keys())
    test_results: list[dict] = []

    for index, case in enumerate(test_cases):
        result: Dict[str, Any] = {"case_index": index, "model": main_model.__name__, "passed": False}

        if not isinstance(case, dict):
            result["error_type"] = "TypeError"
            result["error_message"] = f"Test case must be a JSON object, got {type(case).__name__}."
            test_results.append(result)
            continue

        # Enforce full field coverage: every field must be supplied explicitly.
        if require_all_fields:
            missing = field_names - set(case.keys())
            if missing:
                result["error_type"] = "MissingFields"
                result["missing_fields"] = sorted(missing)
                result["error_message"] = (
                    "Test case must explicitly provide every field of "
                    f"{main_model.__name__} (no defaults). Missing: {sorted(missing)}."
                )
                test_results.append(result)
                continue

        # Attempt to load the case into the main model.
        try:
            main_model(**case)
            result["passed"] = True
        except Exception as e:
            result["error_type"] = type(e).__name__
            result["error_message"] = str(e)

        test_results.append(result)

    passed = sum(1 for t in test_results if t["passed"])
    failed = len(test_results) - passed

    return {
        "all_passed": failed == 0,
        "model": main_model.__name__,
        "total_tests": len(test_results),
        "passed": passed,
        "failed": failed,
        "test_results": test_results,
        "errors": [],
    }
