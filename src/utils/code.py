import ast
import re


def _strip_code_fences(code: str) -> str:
    """Extract code from a Markdown fenced block (```python ... ``` or ``` ... ```)."""
    match = re.search(r"```[a-zA-Z0-9_+-]*\n?(.*?)```", code, re.DOTALL)
    return match.group(1).strip() if match else code


def check_syntax(code: str) -> None:
    try:
        ast.parse(code)
    except SyntaxError as e:
        raise SyntaxError(
            f"Syntax error at line {e.lineno}, column {e.offset} for code: {e.text}: {e.msg}"
        ) from e


def get_namespace(code: str) -> dict:
    try:
        check_syntax(code)
    except SyntaxError:
        code = _strip_code_fences(code)
        check_syntax(code)

    namespace = {}
    exec(code, namespace)
    return namespace
