# Tool-Round Finalization Design

## Goal

Prevent SolveAgent trajectories from ending on a tool response merely because the
tool-call budget was exhausted, while preserving compatibility with existing
QueryGen configurations.

## Configuration

`QueryGenConfig.max_tool_rounds` is the canonical limit for executed tool-call
rounds. The deprecated `max_solve_turns` field remains as an optional compatibility
alias: when supplied, it sets `max_tool_rounds`; supplying conflicting values is an
error. Internal loops no longer interpret the limit as a total assistant-turn
budget.

## Solve Lifecycle

SolveAgent may execute at most `max_tool_rounds` tool-call rounds. If it emits a
normal assistant response before the limit, the attempt ends normally. If the last
allowed round emits tools, QueryGen executes and records those tool responses, then
runs exactly one extra finalization inference.

The finalization inference uses a dedicated agent with the same model and model
settings but a system prompt that exposes no tool schemas and explicitly forbids
tool syntax. Its output is always recorded as the final assistant step; tool-like
output is not executed.

## Persistence

Each `Attempt` stores `termination_reason`:

- `assistant_final`: SolveAgent stopped normally with a final response.
- `max_tool_rounds`: the tool budget was exhausted and the dedicated finalizer ran.
- `error`: the solve loop raised before normal completion.

The value is serialized with the existing dataclass-based query sample format and
is included in Judge SFT metadata and the viewer attempt API.

## Scope

This change applies to SolveAgent. AgentJudgeTeacher keeps its existing bounded
judge loop because its failure and partial-trajectory semantics are already
separately persisted.

## Testing

Unit tests cover configuration aliasing and conflicts, normal assistant completion,
forced finalization after exactly the configured number of tool rounds, lack of
additional tool execution during finalization, error termination, sample
persistence, viewer API exposure, and SFT metadata export.
