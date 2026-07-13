# Tool-Round Finalization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give SolveAgent an explicit tool-round budget and guarantee a final assistant response after that budget is exhausted.

**Architecture:** Keep the existing manual tool execution loop, but count only executed tool-call rounds. A dedicated no-tools finalizer performs one extra inference after the final allowed tool response. Persist the termination path on `Attempt` and expose it through existing export/view surfaces.

**Tech Stack:** Python dataclasses, OpenAI Agents SDK, standard-library `unittest`, Flask viewer.

## Global Constraints

- `max_tool_rounds` is canonical; `max_solve_turns` remains a deprecated compatibility alias.
- Finalization runs exactly once after the final allowed tool call and never executes additional tools.
- `termination_reason` must be one of `assistant_final`, `max_tool_rounds`, or `error`.
- Do not change AgentJudgeTeacher loop behavior in this task.

---

### Task 1: Configuration And Attempt Metadata

**Files:**
- Modify: `src/gen/query_gen/__init__.py`
- Modify: `src/gen/query_gen/query.py`
- Modify: `scripts/run_querygen.py`
- Test: `tests/test_judge_backend.py`

**Interfaces:**
- Produces: `QueryGenConfig.max_tool_rounds: int`
- Produces: deprecated `QueryGenConfig.max_solve_turns: Optional[int]`
- Produces: `Attempt.termination_reason: str`

- [x] Write tests asserting the canonical default, legacy alias behavior, conflict rejection, and persisted attempt field.
- [x] Run the focused tests and confirm they fail for missing fields.
- [x] Add the canonical field, compatibility validation, and attempt metadata.
- [x] Run the focused tests and confirm they pass.

### Task 2: Guaranteed Finalization

**Files:**
- Modify: `src/gen/query_gen/__init__.py`
- Modify: `src/gen/query_gen/prompts.py`
- Test: `tests/test_judge_backend.py`

**Interfaces:**
- Produces: `QueryGen.solve_finalize_agent`
- Produces: `_solve_one(...) -> Tuple[List[dict], Dict[str, dict], str]`

- [x] Write async tests for normal completion, budget exhaustion, non-execution of finalizer tool syntax, and exception termination.
- [x] Run the focused tests and confirm the budget-exhaustion test fails because the trajectory ends on `tool_response`.
- [x] Add the no-tools finalizer agent and update `_solve_one` to reserve one final inference after `max_tool_rounds` tool calls.
- [x] Wire the returned termination reason into constructed attempts.
- [x] Run the focused tests and confirm they pass.

### Task 3: Export And Viewer Surfaces

**Files:**
- Modify: `src/data/judge_sft.py`
- Modify: `src/app/data_viewer.py`
- Test: `tests/test_judge_sft.py`
- Test: `tests/test_sft_viewer.py`

**Interfaces:**
- Adds `metadata.termination_reason` to Judge SFT rows.
- Adds `termination_reason` to the viewer attempt API.

- [x] Write failing assertions for exporter and viewer metadata.
- [x] Add the two metadata projections.
- [x] Run exporter/viewer tests and confirm they pass.

### Task 4: Verification And Publication

**Files:**
- Modify: `README.md`

- [x] Document `max_tool_rounds`, the compatibility alias, and forced finalization.
- [x] Run `git diff --check`.
- [x] Run the full test suite with the repository's local dependency compatibility bootstrap.
- [ ] Commit the implementation separately from commit `68c9721`.
- [ ] Push `codex/agent-judge-sft` to `origin`.
