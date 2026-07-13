# Grade Calibration And Held-Out Evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate and calibrate grade functions on a visible rollout subset, then measure Judge agreement once on an unseen held-out subset.

**Architecture:** `QueryGen` owns a deterministic per-task index split. The first GradeAgent prompt renders only unlabeled calibration attempts; retries may receive labeled calibration reports. After calibration exceeds the existing threshold, the verifier is frozen, evaluated across all attempts for persistence, and its held-out agreement becomes the backward-compatible `consistency` metric.

**Tech Stack:** Python 3.10+, dataclasses, OpenAI Agents runner, standard-library `unittest`, Flask/Jinja viewer.

## Global Constraints

- Default hold-out ratio is `0.25`.
- Held-out trajectories, states, decisions, and metrics never enter GradeAgent prompts.
- Held-out performance never triggers a retry.
- Existing query JSON, viewer behavior, and SFT exports remain readable.
- No new runtime or test dependencies.

---

### Task 1: Split And Prompt Isolation

**Files:**
- Modify: `src/gen/query_gen/__init__.py`
- Modify: `src/gen/query_gen/query.py`
- Modify: `src/gen/query_gen/prompts.py`
- Test: `tests/test_judge_backend.py`

**Interfaces:**
- Produces: `QueryGen._grade_split(task) -> tuple[list[int], list[int]]`
- Produces: `QueryGen._render_attempts(task, attempt_indices, include_judge_labels) -> str`
- Persists: calibration/held-out indices and consistencies on `Task`

- [ ] **Step 1: Write failing split and initial-prompt isolation tests**
- [ ] **Step 2: Run the focused tests and confirm expected failures**
- [ ] **Step 3: Add config validation, Task fields, deterministic split, and unlabeled rendering**
- [ ] **Step 4: Run the focused tests and confirm they pass**

### Task 2: Calibration Retry And Frozen Held-Out Evaluation

**Files:**
- Modify: `src/gen/query_gen/__init__.py`
- Modify: `src/gen/query_gen/prompts.py`
- Test: `tests/test_judge_backend.py`

**Interfaces:**
- Calibration feedback consumes only calibration indices and may include their Judge labels.
- Frozen evaluation writes reports for every attempt and computes held-out consistency without another model call.

- [ ] **Step 1: Write failing tests for calibration-only feedback and no held-out retry**
- [ ] **Step 2: Run the focused tests and confirm expected failures**
- [ ] **Step 3: Refactor `_grade` into calibration evaluation and final frozen evaluation**
- [ ] **Step 4: Run the focused tests and confirm they pass**

### Task 3: Viewer Metadata And Compatibility

**Files:**
- Modify: `src/app/data_viewer.py`
- Modify: `src/app/templates/data_viewer.html`
- Modify: `tests/fixtures/judge_sft_sample.json`
- Test: `tests/test_sft_viewer.py`

**Interfaces:**
- Viewer task payload exposes both split sizes and calibration/held-out consistency.
- Legacy tasks continue falling back to the existing `consistency` field.

- [ ] **Step 1: Write failing viewer payload and legacy compatibility tests**
- [ ] **Step 2: Run focused viewer tests and confirm expected failures**
- [ ] **Step 3: Expose and render split metadata with legacy fallbacks**
- [ ] **Step 4: Run focused viewer tests and confirm they pass**

### Task 4: Verification

**Files:**
- Verify all modified production and test files.

- [ ] **Step 1: Run grade pipeline, structured grade, viewer, and exporter unit tests**
- [ ] **Step 2: Re-evaluate the two saved eight-rollout samples with deterministic splits as a smoke test**
- [ ] **Step 3: Run `git diff --check` and inspect the final diff for unrelated changes**
