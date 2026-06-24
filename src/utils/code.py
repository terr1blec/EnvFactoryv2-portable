import ast


def get_namespace(code: str) -> dict:
    try:
        ast.parse(code)
        namespace = {}
        exec(code, namespace)
        return namespace
    except SyntaxError as e:
        raise SyntaxError(
            f"Syntax error at line {e.lineno}, column {e.offset} for code: {e.text}: {e.msg}"
        ) from e
