"""Check declared system usage on successful executed references, not exploration."""
from __future__ import annotations

from src.utils.decorator import ModelOutputValidationError
from src.utils.tool_result import is_tool_error


def require_goal_dependencies(tool_manager, phases, reference) -> dict:
    """Usage is necessary evidence only, not proof of semantic necessity."""
    declared = sorted({env for phase in phases for env in phase.goal_dependencies})
    used = set()
    if reference is not None and reference.termination_reason == "assistant_final":
        tool_envs = {}
        for env, info in tool_manager._servers.items():
            prefix = env.lower() + "_"
            for tool in info["tool_names"]:
                full_name = tool if tool.lower().startswith(prefix) else prefix + tool
                tool_envs[full_name] = env
        for index, step in enumerate(reference.trajectory):
            if step.get("role") != "assistant":
                continue
            following = reference.trajectory[index + 1] if index + 1 < len(reference.trajectory) else {}
            results = following.get("tools", []) if following.get("role") == "tool" else []
            for call, result in zip(step.get("tools", []), results):
                name = call.get("name", "")
                if result.get("name") != name or is_tool_error(result.get("result")):
                    continue
                env = tool_envs.get(name)
                if env:
                    used.add(env)
    receipt = {"declared": declared, "used": sorted(used), "missing": sorted(set(declared) - used)}
    if receipt["missing"]:
        reasons = {env: phase.goal_dependencies[env] for phase in phases
                   for env in receipt["missing"] if env in phase.goal_dependencies}
        raise ModelOutputValidationError(
            f"The successfully executed reference omitted declared goal dependencies: {reasons}. "
            "Preserve the supported goal and realize its genuine evidence/action dependencies through "
            "public tools, or reject an infeasible Design. Exploration and proposed-only calls do not count. "
            "Do not add redundant reads, artificial writes, or unnecessary $from edges."
        )
    return receipt
