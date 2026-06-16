"""Code execution and validation utilities."""

import ast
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


def _find_main_model(namespace: Dict[str, Any]) -> Any:
    """Return the main schema model from an executed schema namespace.

    A schema may define several Pydantic models (entities + a wrapping
    scenario model). The wrapping model is conventionally defined LAST, so we
    return the last-defined `BaseModel` subclass in insertion order, ignoring
    the imported `BaseModel` base itself.
    """
    from pydantic import BaseModel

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
