"""Code execution and validation utilities."""

import ast
from typing import Any, Dict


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
