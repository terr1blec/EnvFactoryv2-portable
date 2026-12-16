"""Opt-in public view of an already authenticated snapshot menu."""

import inspect
import json
from copy import deepcopy

from src.tools.argument_schema import _is_nullable_prop, schema_validator
from src.utils.hashing import sha256_json
from src.utils.qwen_tool_serialization import loads_strict

VERSION = "compact-v12"


class CompactManager:
    """Never mutate cached managers, recorded input identities or shared menus."""

    def __init__(self, manager, pinned):
        self.original = manager
        self.menu = deepcopy(pinned)
        self.fill = {}
        self.omit = {}
        for entry in self.menu:
            fn = entry["function"]
            name, schema = fn["name"], fn["parameters"]
            server = manager.resolve_server(name)
            method = getattr(
                manager._servers[server]["tool_class"], name.split("_", 1)[1]
            )
            params = inspect.signature(method).parameters
            required = schema.get("required", [])
            fill, omit = [], []
            for k, prop in schema.get("properties", {}).items():
                if not _is_nullable_prop(prop) or k not in params:
                    continue
                param = params[k]
                if param.kind not in (param.POSITIONAL_OR_KEYWORD, param.KEYWORD_ONLY):
                    continue
                if not schema_validator(json.dumps(prop, sort_keys=True)).is_valid(
                    None
                ):
                    continue
                # Filling an omitted argument with None is identical to fn(k=None).
                # Do not change non-null defaults or nested object contracts.
                if param.default is inspect.Parameter.empty and k in required:
                    fill.append(k)
                    omit.append(k)
                elif param.default is None and k not in required:
                    omit.append(k)
            if fill:
                schema["required"] = [k for k in required if k not in fill]
                fn["strict"] = False
            self.fill[name], self.omit[name] = tuple(fill), tuple(omit)
        self.digest = sha256_json(self.menu, strict=True)

    def __getattr__(self, name):
        return getattr(self.original, name)

    def compact(self, name, args):
        if not isinstance(args, dict):
            raise TypeError("Expected argument mapping")
        return {
            k: v for k, v in args.items() if v is not None or k not in self.omit[name]
        }

    def history(self, messages):
        for message in messages:
            for call in message.get("tool_calls") or ():
                fn = call["function"]
                raw = fn["arguments"]
                args = self.compact(
                    fn["name"], loads_strict(raw) if isinstance(raw, str) else raw
                )
                fn["arguments"] = (
                    json.dumps(args, ensure_ascii=False)
                    if isinstance(raw, str)
                    else args
                )

    def call_tool(self, client_id, tool_name, tool_args):
        if isinstance(tool_args, str):
            try:
                args = loads_strict(tool_args)
            except ValueError:
                return f"Error calling {tool_name}: invalid arguments."
        else:
            args = tool_args
        if isinstance(args, dict):
            args = {**dict.fromkeys(self.fill.get(tool_name, ())), **args}
        return self.original.call_tool(client_id, tool_name, args)


def activate(manager, pinned, metadata, messages):
    contract = metadata.get("tool_contract")
    if contract is None:
        return manager, pinned
    view = CompactManager(manager, pinned)
    if contract != {"version": VERSION, "sha256": view.digest}:
        raise ValueError("Unverified compact tool contract")
    view.history(messages)
    return view, view.menu
