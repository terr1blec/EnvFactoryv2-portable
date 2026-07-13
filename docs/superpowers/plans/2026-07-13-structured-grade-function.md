# Structured Grade Function Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate and execute diagnostic Grade Functions that return equal-weight binary subgoals and hard constraints, with separate RL reward and completion success.

**Architecture:** `tool_grade.py` validates generated definitions and normalizes per-attempt reports. QueryGen stores scalar, success, and full report; SFT filtering consumes success; the Flask viewer renders task-level source and attempt-level diagnostics.

**Tech Stack:** Python dataclasses, standard-library execution/schema validation, OpenAI Agents SDK, Flask, `unittest`.

## Global Constraints

- Generated code defines `CONSTRAINTS`, `SUBGOALS`, and `evaluate(trajectory, state)`.
- Subgoals and constraints are binary and unweighted.
- Missing positive outcomes reduce reward; harmful constraint failures set reward to zero.
- Success requires every constraint and subgoal to pass.
- Legacy samples without `grade_success` derive completion from full-credit `grade_score`.

---

### Task 1: Grade Runtime And Schema

**Files:**
- Modify: `src/tools/tool_grade.py`
- Create: `tests/test_tool_grade.py`

**Interfaces:**
- Produces: `GradeReport`, `GradeFCN.evaluate(...)`, `GradeFCN.grade(...)`
- Consumes: generated `CONSTRAINTS`, `SUBGOALS`, and `evaluate`

- [ ] Write failing tests for 3/4 partial reward, constraint-zeroed reward, full success, duplicate IDs, mismatched runtime IDs, invalid evidence, and runtime exceptions.
- [ ] Run `/tmp/agentjudge-venv/bin/python -m unittest tests.test_tool_grade -v` and confirm failures are caused by the missing structured interface.
- [ ] Implement definition validation, runtime report normalization, aggregation, explicit error reports, and scalar compatibility.
- [ ] Re-run the focused suite and confirm all cases pass.

### Task 2: GradeAgent And QueryGen Persistence

**Files:**
- Modify: `src/gen/query_gen/prompts.py`
- Modify: `src/gen/query_gen/query.py`
- Modify: `src/gen/query_gen/__init__.py`
- Modify: `tests/test_judge_backend.py`

**Interfaces:**
- Produces: `Attempt.grade_success: Optional[bool]` and `Attempt.grade_report: dict`
- Consumes: `GradeFCN.evaluate(...) -> GradeReport`

- [ ] Write failing tests that the prompt requires the new interface and QueryGen persists reward, success, report, and failed item evidence.
- [ ] Run focused tests and confirm the legacy scalar path fails the new assertions.
- [ ] Replace the GradeAgent prompt/example, execute `evaluate` for every attempt, calculate agreement from `grade_success`, and include failed item diagnostics in mutation feedback.
- [ ] Re-run focused tests and confirm pass.

### Task 3: SFT Filtering And Viewer Diagnostics

**Files:**
- Modify: `src/data/judge_sft.py`
- Modify: `src/app/data_viewer.py`
- Modify: `src/app/templates/data_viewer.html`
- Modify: `tests/test_judge_sft.py`
- Modify: `tests/test_sft_viewer.py`

**Interfaces:**
- Consumes: `grade_success`, `grade_report`, and task `grade_fcn`
- Produces: structured export metadata and visible diagnostic sections

- [ ] Write failing tests for `grade_success` precedence, legacy fallback, Grade Report API data, and visible task-level Grade Function/attempt report UI.
- [ ] Run focused tests and confirm failures.
- [ ] Update exporter agreement logic, API fields, task-level Grade Function section, and per-attempt report rendering.
- [ ] Re-run focused tests and confirm pass.

### Task 4: Verification

**Files:**
- Modify: `README.md`
- Create at runtime: ignored smoke sample under `data/queries_v1/`

**Interfaces:**
- Validates: generation, compilation, execution, persistence, export, and Viewer

- [ ] Run `/tmp/agentjudge-venv/bin/python -m unittest discover -v`.
- [ ] Run `/tmp/agentjudge-venv/bin/python -m compileall -q src scripts tests docs` and `git diff --check`.
- [ ] Run GradeAgent against a real PaymentGate task and attempts, then save the structured reports.
- [ ] Inspect reward/success/evidence in the exported SFT row and verify the Viewer at desktop and 390px with no console errors or overflow.
