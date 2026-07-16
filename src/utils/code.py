import ast
import re


def _strip_code_fences(code: str) -> str:
    """Extract code from a Markdown fenced block, tolerating a missing closing fence."""
    # Well-formed block: take the content between the opening and closing fence.
    match = re.search(r"```[a-zA-Z0-9_+-]*\n?(.*?)```", code, re.DOTALL)
    if match:
        return match.group(1).strip()
    # Opening fence only (the agent forgot to close): drop it and any stray trailing fence.
    opening = re.search(r"```[a-zA-Z0-9_+-]*\n?", code)
    if opening:
        return re.sub(r"\n?```\s*$", "", code[opening.end():]).strip()
    return code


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
