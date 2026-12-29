"""The agent-facing protocol for a frozen ecosystem."""
import json

from src.tools.tool_parser import ToolCall
from src.utils.strict_json import parse_json
from src.tools.tool_schema import schema_validator


PROTOCOL = "hierarchical"
LOAD_ENVIRONMENT = "load_environment_tools"
UNLOCK = "unlock_agent_tool"
CALL = "call_agent_tool"
_LEGACY_LIST = "list_environment_tools"
_LEGACY_LOAD = "load_agent_tool"


def _schema(name, description, fields):
    properties = {
        field: {"type": "string", **({"description": detail} if detail else {})}
        for field, detail in (fields.items() if isinstance(fields, dict) else ((field, None) for field in fields))
    }
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(properties), "additionalProperties": False},
    }}


TOOLS = [
    _schema(
        LOAD_ENVIRONMENT,
        "Browse one environment's tool catalog and return its tool names with one-line summaries. "
        "Browsing does not unlock any tools.",
        {
            "environment_name": "Exact environment name from the available environments list (case-sensitive).",
        },
    ),
    _schema(
        UNLOCK,
        "Unlock one agent tool for the current attempt and return its full parameter schema. "
        "Wait for the result before calling the tool in a later turn.",
        {
            "agent_tool_name": "Exact name of the agent tool to unlock.",
        },
    ),
    _schema(
        CALL,
        "Execute an agent tool unlocked in an earlier turn of the current attempt. "
        "Do not call agent tools directly by name.",
        {
            "agent_tool_name": "Exact name of the unlocked agent tool to execute.",
            "arguments": (
                "Single-encoded JSON object string matching the unlocked tool's schema "
                "(e.g., '{}' or '{\"id\": \"135\", \"limit\": 10}'). "
                "Must be a string—never a raw object, null, or double-encoded string."
            ),
        },
    ),
]

# Saved evaluation attempts and SFT packages carry their original tool menu.
PREVIOUS_TOOLS = [
    _schema(LOAD_ENVIRONMENT, "List tool names and short summaries in one environment without unlocking them.", ("environment_name",)),
    _schema(UNLOCK, "Unlock a named agent tool and return its full contract. Wait for the result before calling it.", ("agent_tool_name",)),
    _schema(CALL, "Execute a tool unlocked in an earlier turn of this attempt. Encode its business arguments as a JSON object string.", ("agent_tool_name", "arguments")),
]

LEGACY_TOOLS = [
    _schema(_LEGACY_LIST, "List tool names and short summaries in one environment.", ("environment_name",)),
    _schema(_LEGACY_LOAD, "Load a named agent tool and return its full contract. Wait for the result before calling it.", ("agent_tool_name",)),
    _schema(CALL, "Execute a loaded tool. Encode its business arguments as a JSON object string.", ("agent_tool_name", "arguments")),
]

KNOWN_TOOL_MENUS = (TOOLS, PREVIOUS_TOOLS, LEGACY_TOOLS)


def _object(value):
    if not isinstance(value, str):
        raise ValueError("Expected a JSON object string")
    result = parse_json(value)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def _validate(params, arguments):
    issue = next(schema_validator(json.dumps(params)).iter_errors(arguments), None)
    if issue:
        raise ValueError(f"{issue.json_path}: {issue.message}")


def select_ecosystem(ecosystems, active, preferred=None):
    matches = [name for name, config in ecosystems.items()
               if set(active).issubset(config["environments"]) and preferred in (None, name)]
    if len(matches) != 1:
        raise ValueError(f"Expected one ecosystem containing {sorted(active)}, found {matches}")
    return matches[0], ecosystems[matches[0]]["environments"]


def instructions(name, members):
    directory = "\n".join(f"- {env}: {members[env]}" for env in sorted(members))
    return (
        "### Using Agent Tools\n"
        "Agent tools are not directly callable; discover, unlock, and execute them using the advertised tools:\n\n"
        "1. **Discover (optional):** Call `load_environment_tools(environment_name)` to list an environment's tool names "
        "and summaries (this does not unlock them). Do not guess environment or tool names.\n"
        "2. **Unlock:** Call `unlock_agent_tool(agent_tool_name)` with the exact tool name to view its full parameter schema "
        "(skip step 1 if you already know the exact name). Unlock each tool in the current attempt—even if it appeared in "
        "earlier history—and wait for the unlock result before calling it in a later turn.\n"
        "3. **Call:** After unlocking, execute the tool with `call_agent_tool(agent_tool_name, arguments)`. "
        "Pass `arguments` as a JSON object string (e.g., `'{}'` or `'{\"id\": \"135\", \"limit\": 10}'`)"
        "—never a raw object, `null`, or a double-encoded string. Never call an agent tool directly by name.\n\n"
        f"Available environments in {name}:\n{directory}"
    )


class Discovery:
    def __init__(self, groups, *, tools=TOOLS):
        self.loaded = set()
        self.catalog = {env: [] for env in groups}
        self.targets = {}
        self.meta = {item["function"]["name"]: item["function"]["parameters"] for item in tools}
        self.environment_tool, self.unlock_tool = (
            (_LEGACY_LIST, _LEGACY_LOAD) if tools == LEGACY_TOOLS
            else (LOAD_ENVIRONMENT, UNLOCK)
        )
        self.owners = {}
        self.browsed = set()
        for env, items in groups.items():
            for item in items:
                function = item["function"]
                name = function["name"]
                if name in self.targets or name in self.meta:
                    raise ValueError(f"Duplicate tool name: {name}")
                self.targets[name] = function
                self.owners[name] = env
                description = function.get("description", "").strip().splitlines()
                self.catalog[env].append({"name": name, "summary": description[0] if description else ""})

    def discovery_steps(self, name):
        """Produce the missing discovery exchanges for a recorded native action."""
        if name not in self.owners:
            raise ValueError(f"Source tool absent from frozen ecosystem: {name}")
        env = self.owners[name]
        if env not in self.browsed:
            args = {"environment_name": env}
            action = self.environment_tool
            yield action, args, self.resolve(ToolCall(name=action, arguments=json.dumps(args)), self.loaded)
            self.browsed.add(env)
        if name not in self.loaded:
            args = {"agent_tool_name": name}
            action = self.unlock_tool
            yield action, args, self.resolve(ToolCall(name=action, arguments=json.dumps(args)), self.loaded)

    def resolve(self, call, previously_loaded):
        """Return an observation or a validated native business call."""
        if call.name not in self.meta:
            raise ValueError("Use the advertised discovery and execution tools")
        args = _object(call.arguments)
        _validate(self.meta[call.name], args)
        if call.name == self.environment_tool:
            env = args["environment_name"]
            if env not in self.catalog:
                raise ValueError(f"Unknown environment: {env}")
            return json.dumps(self.catalog[env], ensure_ascii=False)
        name = args["agent_tool_name"]
        if name not in self.targets:
            raise ValueError(f"Unknown agent tool: {name}")
        function = self.targets[name]
        if call.name == self.unlock_tool:
            self.loaded.add(name)
            return json.dumps(function, ensure_ascii=False)
        if name not in previously_loaded:
            raise ValueError(f"Use {self.unlock_tool} for {name} in an earlier turn of this attempt first")
        business = _object(args["arguments"])
        params = function["parameters"]
        _validate({**params, "additionalProperties": params.get("additionalProperties", False)}, business)
        return ToolCall(name=name, arguments=args["arguments"])
