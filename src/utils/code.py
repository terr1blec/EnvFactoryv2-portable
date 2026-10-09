import ast

from src.utils.parser import strip_code_fences


def check_syntax(code: str) -> None:
    try:
        ast.parse(code)
    except SyntaxError as e:
        raise SyntaxError(
            f"Syntax error at line {e.lineno}, column {e.offset} for code: {e.text}: {e.msg}"
        ) from e


def get_namespace(code: str, filename: str = "<string>") -> dict:
    try:
        check_syntax(code)
    except SyntaxError:
        code = strip_code_fences(code)
        check_syntax(code)

    namespace = {}
    exec(compile(code, filename, "exec"), namespace)
    return namespace
