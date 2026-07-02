import ast


def check_syntax(code: str) -> None:
    try:
        ast.parse(code)
    except SyntaxError as e:
        raise SyntaxError(
            f"Syntax error at line {e.lineno}, column {e.offset} for code: {e.text}: {e.msg}"
        ) from e


def get_namespace(code: str) -> dict:
    check_syntax(code)
    namespace = {}
    exec(code, namespace)
    return namespace
