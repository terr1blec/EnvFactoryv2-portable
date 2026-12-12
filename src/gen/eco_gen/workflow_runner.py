"""Run the ecosystem judge's chosen public calls against private member instances."""

import json
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from agents import function_tool

from src.gen.env_gen.checks import CLOCK_FIELDS, _parse_clock
from src.gen.query_gen.execute import _decode_tool_result
from src.tools.tool_manager import ENVIRONMENT_NAME, ToolManager
from src.tools.tool_template import NativeToolTemplate
from src.utils.tool_result import is_tool_error


class WorkflowRunner:
    def __init__(self, sources: dict[str, bytes]):
        self._sources = sources
        self._manager = ToolManager(builtin_config_path="", check_determinism=False)
        self._resources = ExitStack()
        self._schemas = {}
        self._clients = {}
        self._worlds = {}
        self._scenario_number = 0
        self.catalog: dict[str, list[str]] = {}
        self.ledger: list[dict] = []
        self.tools = []

    def __enter__(self):
        # 固定本轮评分使用的源码；注册、试跑和重置都只操作这个私有 manager。
        with ExitStack() as setup:
            directory = Path(setup.enter_context(TemporaryDirectory(prefix="eco-grade-")))
            setup.callback(self._manager.shutdown)
            if not self._sources:
                raise ValueError("A workflow run needs at least one member")
            for member, source in self._sources.items():
                if not ENVIRONMENT_NAME.fullmatch(member):
                    raise ValueError(f"Invalid ecosystem member name: {member!r}")
                path = directory / f"{member}.py"
                path.write_bytes(source)
                if not self._manager.register_server(member, str(path), source_code=source):
                    raise ValueError(f"Could not load the registered member {member}")
                schemas = self._manager.filter_tools([member])
                self.catalog[member] = [schema["function"]["name"] for schema in schemas]
                self._schemas.update(zip(self.catalog[member], schemas))
                self._worlds[member] = self._manager.default_world(member)
            self.tools = self._make_tools()
            self.start_scenario("Default opening world")
            self._resources = setup.pop_all()
        return self

    def __exit__(self, *exc):
        self._clients.clear()
        self._resources.close()

    def start_scenario(self, label: str) -> dict:
        """Start fresh member instances together, retaining evidence from earlier scenarios."""
        number = self._scenario_number + 1
        scenario = f"S{number}"
        clients = {}
        # 先建齐所有新实例，再换场景。某一成员初始化失败时，旧场景仍能使用。
        with ExitStack() as rollback:
            for member, world in self._worlds.items():
                client = f"{member}-workflow-{scenario}"
                self._manager.get_or_create_client(client, deepcopy(world))
                rollback.callback(self._manager.close_client, client)
                clients[member] = client
            rollback.pop_all()
        previous = self._clients
        self._clients = clients
        self._scenario_number = number
        for client in previous.values():
            self._manager.close_client(client)
        return {"scenario": scenario, "label": label}

    def advance_time(self, new_time: str) -> dict:
        """Move every clocked member forward to new_time together in the current scenario."""
        if not isinstance(new_time, str) or not new_time.strip():
            return {"error": "new_time must be a non-empty ISO 8601 timestamp."}
        requested = _parse_clock(new_time)
        if requested is None:
            return {"error": f"new_time must be an ISO 8601 timestamp; got {new_time!r}."}
        # 先核对并算出所有带时钟成员的新状态，避免只推进了一半成员。
        targets = []
        for member, client in self._clients.items():
            current = self._manager.get_config(client)
            clock_field = next((f for f in CLOCK_FIELDS if _parse_clock(current.get(f))), None)
            if clock_field is None:
                continue
            now = _parse_clock(current[clock_field])
            moment = (requested.replace(tzinfo=now.tzinfo)
                      if requested.tzinfo is None or now.tzinfo is None
                      else requested.astimezone(now.tzinfo))
            if moment <= now:
                return {"error": f"new_time must be after {member}'s current clock ({current[clock_field]}); "
                                 "time never moves backwards."}
            formatted = moment.isoformat()
            if current[clock_field].endswith("Z"):
                formatted = formatted.replace("+00:00", "Z")
            targets.append((member, client, current, formatted))
        if not targets:
            return {"error": "No ecosystem member has a current_time/current_date clock to advance."}
        updated_worlds = []
        for member, client, current, formatted in targets:
            try:
                world = self._manager.advance_state(member, current, formatted)
            except Exception as exc:
                return {"error": f"{member}: advance hook raised {type(exc).__name__}: {exc}"}
            updated_worlds.append((member, client, current, world))
        reopened = []
        clocks = {}
        try:
            for member, client, current, world in updated_worlds:
                self._manager.close_client(client)
                reopened.append((client, current))
                self._manager.get_or_create_client(client, world)
                loaded = self._manager.get_config(client)
                clocks[member] = next((loaded[f] for f in CLOCK_FIELDS if f in loaded), None)
        except Exception as exc:
            for client, old_world in reopened:
                self._manager.close_client(client)
                self._manager.get_or_create_client(client, old_world)
            return {"error": f"{member}: resulting world after advance_time is invalid: {exc}"}
        return {"scenario": f"S{self._scenario_number}", "clocks": clocks}

    def call(self, tool: str, arguments: dict) -> dict:
        if tool not in self._schemas:
            return {"error": f"Unknown public tool: {tool}. Use a name from the catalog."}
        if not isinstance(arguments, dict):
            return {"error": "Tool arguments must be a JSON object."}
        member = self._manager.resolve_server(tool)
        recorded_args = deepcopy(arguments)
        before = json.dumps(self._manager.get_config(self._clients[member]), sort_keys=True, default=str)
        raw = self._manager.call_tool(self._clients[member], tool, arguments)
        after = json.dumps(self._manager.get_config(self._clients[member]), sort_keys=True, default=str)
        if raw.startswith("Error calling "):
            outcome = "error"
        elif is_tool_error(raw):
            outcome = "refused"
        else:
            outcome = "ok"
        # 证据编号由实际调用产生；业务拒绝保留其原始返回，便于核对文档明确要求的分支。
        row = {"id": f"E{len(self.ledger) + 1}", "scenario": f"S{self._scenario_number}",
               "member": member, "tool": tool, "arguments": recorded_args,
               "outcome": outcome, "state_changed": before != after, "result": _decode_tool_result(raw)}
        self.ledger.append(row)
        return row

    def _make_tools(self):
        # 沿用训练时的 SDK 适配器，直接暴露每个成员的原生名称、参数和说明。
        def invoke(call):
            try:
                arguments = json.loads(call.arguments) if isinstance(call.arguments, str) else call.arguments
                if not isinstance(arguments, dict):
                    raise ValueError("Tool arguments must be a JSON object.")
            except (TypeError, ValueError) as exc:
                return json.dumps({"error": str(exc)})
            return json.dumps(self.call(call.name, arguments), ensure_ascii=False)

        @function_tool
        async def start_scenario(label: str) -> str:
            """Reset every member to its opening state for an independent path. Call by itself."""
            return json.dumps(self.start_scenario(label), ensure_ascii=False)

        @function_tool
        async def advance_time(new_time: str) -> str:
            """Move every clocked member's clock forward to new_time (ISO 8601 with timezone, e.g. 2026-08-02T09:00:00Z) in the current scenario, applying time-driven effects. Call by itself."""
            return json.dumps(self.advance_time(new_time), ensure_ascii=False)

        return [*NativeToolTemplate.build_tools(list(self._schemas.values()), invoke), start_scenario, advance_time]
