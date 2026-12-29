"""Hierarchical discovery execution for Slime training rollouts."""
from __future__ import annotations

import json

from src.tools.discovery import Discovery, TOOLS
from src.rollout.slime.repetition import state_digest


def build_hierarchical_discovery(tool_manager, envs, exporter_version: int) -> Discovery:
    """Build the per-sample discovery resolver from frozen direct tool schemas."""
    envs = list(envs)
    business_tools = tool_manager.filter_tools(envs, exporter_version=exporter_version)
    groups = tool_manager.discovery_groups(envs, business_tools)
    return Discovery(groups, tools=TOOLS)


def _client_state_digest(tool_manager, client_ids: dict[str, str]) -> str:
    state = {
        env: tool_manager.get_config(client_id)
        for env, client_id in sorted(client_ids.items())
    }
    return state_digest(state)


def _observation_arguments(tool_call) -> dict:
    try:
        value = json.loads(tool_call.arguments) if isinstance(tool_call.arguments, str) else tool_call.arguments
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {"value": value}


def execute_hierarchical_tools(
    tool_manager,
    tool_calls: list,
    tools: set[str],
    discovery: Discovery,
    client_ids: dict[str, str],
    initial_state: dict,
    session_id: str,
    repetition_tracker=None,
) -> tuple[list[str], list[dict]]:
    """Resolve discovery calls and execute only native business actions.

    The returned results stay one-for-one with the model's emitted calls. The
    separate execution events contain only actually executed native calls so
    graders see the same evidence shape as direct-protocol rollouts.
    """
    results: list[str] = []
    execution_events: list[dict] = []
    if repetition_tracker is not None:
        repetition_tracker.start_batch()
    # Unlock state is snapshotted for the whole parallel batch: an unlock in
    # this turn cannot authorize a call_agent_tool in the same turn.
    loaded = discovery.loaded.copy()
    for index, tool_call in enumerate(tool_calls):
        name = tool_call.name
        before = _client_state_digest(tool_manager, client_ids) if repetition_tracker is not None else None
        if name not in tools:
            result = f"Unknown function '{name}'. Available tools: {sorted(tools)}"
            results.append(result)
        else:
            try:
                resolved = discovery.resolve(tool_call, loaded)
            except ValueError as exc:
                result = f"Error calling {name}: {exc}"
                results.append(result)
            else:
                if isinstance(resolved, str):
                    result = resolved
                    results.append(result)
                else:
                    native_arguments = json.loads(resolved.arguments)
                    env = tool_manager.resolve_server(resolved.name)
                    client_id = client_ids.get(env)
                    if client_id is None:
                        client_id = f"{env}-{session_id}"
                        tool_manager.get_or_create_client(client_id, initial_state.get(env, {}))
                        client_ids[env] = client_id
                    result = tool_manager.call_tool(client_id, resolved.name, native_arguments)
                    results.append(result)
                    execution_events.append({
                        "name": resolved.name,
                        "arguments": native_arguments,
                        "raw_result": result,
                    })
        if repetition_tracker is not None:
            after = _client_state_digest(tool_manager, client_ids)
            repetition_tracker.observe(
                index, name, _observation_arguments(tool_call), result, before, after,
            )
    return results, execution_events
