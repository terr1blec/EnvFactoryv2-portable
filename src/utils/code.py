"""Code execution and validation utilities."""

import ast
from typing import Any


def validate_syntax(code: str) -> bool:
    """Check Python code syntax.

    Returns True if valid, raises SyntaxError otherwise.
    """
    try:
        ast.parse(code)
        return True
    except SyntaxError as e:
        raise SyntaxError(
            f"Syntax error at line {e.lineno}, column {e.offset}: {e.msg}"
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


def validate_schema(namespace: dict) -> list[str]:
    """Validate that Scenario_Schema exists and models are instantiable.

    Returns a list of error messages (empty = valid).
    """
    errors: list[str] = []

    if "Scenario_Schema" not in namespace:
        errors.append("Missing `Scenario_Schema` variable in generated code.")
        return errors

    schema = namespace["Scenario_Schema"]
    if not isinstance(schema, list) or len(schema) == 0:
        errors.append("`Scenario_Schema` must be a non-empty list of Pydantic models.")
        return errors

    scenario_model = schema[-1]

    try:
        instance = scenario_model()
        if not hasattr(instance, "model_dump"):
            errors.append(f"{scenario_model.__name__} does not have model_dump() — is it a Pydantic BaseModel?")
    except Exception as e:
        errors.append(f"Failed to instantiate {scenario_model.__name__}(): {e}")

    return errors


def validate_round_trip(model_class: type) -> list[str]:
    """Verify that a Pydantic model survives dump -> reload round-trip.

    Returns a list of error messages (empty = valid).
    """
    errors: list[str] = []

    try:
        dumped = model_class().model_dump()
        reloaded = model_class(**dumped)
        if reloaded.model_dump() != dumped:
            errors.append(f"{model_class.__name__}: dump -> reload produced different data")
    except Exception as e:
        errors.append(f"{model_class.__name__} round-trip failed: {e}")

    return errors


def exec_and_load_scenario(
    code: str, scenario_data: dict
) -> tuple[Any, list[str]]:
    """Execute code, instantiate the environment class, and load a scenario.

    Returns (env_instance, errors_list).
    """
    try:
        namespace = exec_module(code)
    except (SyntaxError, Exception) as e:
        return None, [f"Failed to execute code: {e}"]

    schema = namespace.get("Scenario_Schema")
    if not schema:
        return None, ["Missing Scenario_Schema"]

    env_class = None
    for name, obj in namespace.items():
        if isinstance(obj, type) and hasattr(obj, "load_scenario") and name != "BaseModel":
            env_class = obj
            break

    if env_class is None:
        return None, ["No environment class found (must have load_scenario method)"]

    try:
        env = env_class()
    except Exception as e:
        return None, [f"Failed to instantiate {env_class.__name__}(): {e}"]

    try:
        env.load_scenario(scenario_data)
    except Exception as e:
        return None, [f"load_scenario failed: {e}"]

    return env, []
