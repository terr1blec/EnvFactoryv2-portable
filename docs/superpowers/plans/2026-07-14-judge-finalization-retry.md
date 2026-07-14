# Judge Finalization And Retry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Guarantee a no-tools AgentJudgeTeacher verdict after 20 tool rounds and keep retry-contaminated traces out of verified SFT data.

**Architecture:** Add a dedicated no-tools finalizer to the existing manual judge loop. Preserve prior retry segments on `Attempt`, then make the shared SFT eligibility function reject both explicit and legacy retry traces.

**Tech Stack:** Python dataclasses, OpenAI Agents SDK, standard-library `unittest`, JSONL exporter, Flask viewer.

## Global Constraints

- `max_tool_rounds=20` remains the configured inspection budget.
- Only executed tool-call batches consume a tool round.
- The finalization inference has no tools and runs exactly once after budget exhaustion.
- Retried trajectories remain eligible for `all` but never for `verified`.

---

### Task 1: Judge Finalization

**Files:**
- Modify: `src/gen/query_gen/__init__.py`
- Modify: `src/gen/query_gen/prompts.py`
- Test: `tests/test_judge_backend.py`

- [x] Add a failing test where the last allowed judge round calls a tool.
- [x] Add a no-tools AgentJudgeTeacher finalizer using the same model and session.
- [x] Count only executed tool-call batches and append one final assistant verdict.
- [x] Run the focused finalization test.

### Task 2: Retry Persistence

**Files:**
- Modify: `src/gen/query_gen/query.py`
- Modify: `src/gen/query_gen/__init__.py`
- Test: `tests/test_judge_backend.py`

- [x] Add a failing test for a failed verdict followed by a successful retry.
- [x] Preserve the original prompt and failed trajectory segment.
- [x] Persist retry count, retry errors, and cumulative mutation status.
- [x] Run the focused retry test.

### Task 3: Verified SFT Filtering

**Files:**
- Modify: `src/data/judge_sft.py`
- Modify: `src/app/data_viewer.py`
- Test: `tests/test_judge_sft.py`
- Test: `tests/test_sft_viewer.py`

- [x] Add failing tests for explicit and legacy retry traces.
- [x] Keep complete retry traces in `all` and reject them from `verified`.
- [x] Export and display retry metadata.
- [x] Run the complete test suite and regenerate the seed-1321 SFT files.
