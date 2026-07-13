# Full Judge Trajectory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the judge consume the complete observable candidate trajectory without actor reasoning or privileged synthesis fields, while retaining AJ-Bench compression as an ablation mode.

**Architecture:** A deterministic serializer in `judge_utils.py` owns both full and AJ-Bench trajectory rendering. Query generation selects the renderer from validated configuration, persists the exact mode, and stores the exact runtime user prompt in the teacher trajectory; SFT export therefore remains a faithful conversion rather than rebuilding the prompt.

**Tech Stack:** Python dataclasses, OpenAI Agents SDK message records, standard-library `unittest`, Flask viewer.

## Global Constraints

- `full` is the default trajectory mode and performs no semantic truncation.
- Full mode excludes every `reasoning_content` field from judge input.
- Scenario, rendered history, goals, reference answer, checklist, and state diff do not enter the agent-judge prompt.
- Full mode retains every non-initial-user observable step in original order, including tool responses and final answer.
- `ajbench` remains available with the existing 200/100-character and last-30-entry behavior.

---

### Task 1: Deterministic Full-Trajectory Serializer

**Files:**
- Modify: `src/gen/query_gen/judge_utils.py`
- Modify: `tests/test_judge_utils.py`

**Interfaces:**
- Produces: `format_full_candidate_trajectory(trajectory: List[dict]) -> str`
- Preserves: `format_candidate_trajectory(...) -> str` as AJ-Bench compatibility renderer

- [ ] **Step 1: Write failing serializer tests**

```python
def test_full_trajectory_is_lossless_but_excludes_reasoning(self):
    rendered = format_full_candidate_trajectory(trajectory)
    self.assertNotIn("hidden chain", rendered)
    self.assertNotIn("original task", rendered)
    self.assertIn('"name": "lookup"', rendered)
    self.assertIn('"content": [{"record": 1}]', rendered)
    self.assertIn("candidate final", rendered)
```

- [ ] **Step 2: Run the focused test and confirm an import failure**

Run: `/tmp/agentjudge-venv/bin/python -m unittest tests.test_judge_utils -v`

Expected: FAIL because `format_full_candidate_trajectory` does not exist.

- [ ] **Step 3: Implement deterministic JSON-lines rendering**

```python
def format_full_candidate_trajectory(trajectory: List[dict]) -> str:
    observable = []
    for index, step in enumerate(trajectory or []):
        if index == 0 and step.get("role") == "user":
            continue
        observable.append({key: value for key, value in step.items()
                           if key != "reasoning_content"})
    return "\n".join(json.dumps(step, ensure_ascii=False, sort_keys=True)
                     for step in observable)
```

- [ ] **Step 4: Run serializer tests and confirm PASS**

Run: `/tmp/agentjudge-venv/bin/python -m unittest tests.test_judge_utils -v`

Expected: all `CandidateTrajectoryFormattingTest` cases pass.

### Task 2: Prompt And Runtime Mode Selection

**Files:**
- Modify: `src/gen/query_gen/prompts.py`
- Modify: `src/gen/query_gen/__init__.py`
- Modify: `scripts/run_querygen.py`
- Modify: `tests/test_judge_utils.py`
- Modify: `tests/test_judge_backend.py`

**Interfaces:**
- Produces: `QueryGenConfig.judge_trajectory_mode: Literal["full", "ajbench"] = "full"`
- Consumes: `format_full_candidate_trajectory(...)` and existing AJ-Bench formatter

- [ ] **Step 1: Write failing prompt/config tests**

```python
def test_full_mode_is_default(self):
    self.assertEqual("full", QueryGenConfig().judge_trajectory_mode)

def test_prompt_excludes_privileged_placeholders(self):
    self.assertNotIn("{scenario}", AGENT_JUDGE_TEACHER_USER_PROMPT)
    self.assertNotIn("{goals}", AGENT_JUDGE_TEACHER_USER_PROMPT)
    self.assertNotIn("{answer}", AGENT_JUDGE_TEACHER_USER_PROMPT)
```

- [ ] **Step 2: Run focused tests and confirm expected failures**

Run: `/tmp/agentjudge-venv/bin/python -m unittest tests.test_judge_utils tests.test_judge_backend -v`

Expected: FAIL for missing mode and legacy placeholders.

- [ ] **Step 3: Implement prompt contract and mode validation**

```python
judge_trajectory_mode: Literal["full", "ajbench"] = "full"

if self.judge_trajectory_mode not in ("full", "ajbench"):
    raise ValueError("judge_trajectory_mode must be either 'full' or 'ajbench'")
```

Build the user prompt only from `query`, the selected trajectory rendering, and the verification instruction. Update the system protocol so it no longer refers to goals or a reference answer.

- [ ] **Step 4: Persist mode-specific metadata**

Store `trajectory_mode` in `judge_config`; set `trajectory_compression` to the existing limits for `ajbench` and `None` for `full`. Bump the prompt version to `full_trajectory_v1`.

- [ ] **Step 5: Run focused tests and confirm PASS**

Run: `/tmp/agentjudge-venv/bin/python -m unittest tests.test_judge_utils tests.test_judge_backend -v`

Expected: all focused tests pass.

### Task 3: SFT Export And Viewer Fidelity

**Files:**
- Modify: `src/data/judge_sft.py`
- Modify: `src/app/data_viewer.py`
- Modify: `src/app/templates/data_viewer.html`
- Modify: `tests/test_judge_sft.py`
- Modify: `tests/test_sft_viewer.py`

**Interfaces:**
- Consumes: stored `agent_judge_teacher_trajectory`, whose first user step is the exact runtime prompt
- Produces: metadata fields `trajectory_mode` and optional `trajectory_compression`

- [ ] **Step 1: Write failing export/viewer metadata tests**

```python
self.assertEqual("full", row["metadata"]["trajectory_mode"])
self.assertIsNone(row["metadata"]["trajectory_compression"])
self.assertEqual(runtime_prompt, row["messages"][1]["content"])
```

- [ ] **Step 2: Run export and viewer tests and confirm expected failures**

Run: `/tmp/agentjudge-venv/bin/python -m unittest tests.test_judge_sft tests.test_sft_viewer -v`

Expected: FAIL because the new metadata is absent.

- [ ] **Step 3: Forward mode metadata without rebuilding prompts**

```python
"trajectory_mode": judge_config.get("trajectory_mode", "ajbench"),
"trajectory_compression": judge_config.get("trajectory_compression"),
```

Expose the fields in the viewer metadata/status area while continuing to render the exact exported messages.

- [ ] **Step 4: Run export and viewer tests and confirm PASS**

Run: `/tmp/agentjudge-venv/bin/python -m unittest tests.test_judge_sft tests.test_sft_viewer -v`

Expected: all focused tests pass.

### Task 4: End-To-End Verification

**Files:**
- Modify: `README.md`
- Create at runtime: ignored query sample under `data/queries_v1/`

**Interfaces:**
- Validates: full runtime prompt, complete tool results, absence of actor reasoning, SFT conversion, and viewer rendering

- [ ] **Step 1: Run the complete unit suite**

Run: `/tmp/agentjudge-venv/bin/python -m unittest discover -v`

Expected: all tests pass.

- [ ] **Step 2: Run static and exporter checks**

Run: `/tmp/agentjudge-venv/bin/python -m compileall -q src scripts tests`

Run: `git diff --check`

Expected: both commands exit zero.

- [ ] **Step 3: Generate one live full-mode judge sample**

Use the ignored `.env` model configuration with `judge_backend="agent"`, `judge_trajectory_mode="full"`, and a bounded judge turn count. Confirm the first teacher user step contains the full candidate tool output but no `reasoning_content`, scenario, goals, or reference answer.

- [ ] **Step 4: Export and inspect the live SFT row**

Run: `/tmp/agentjudge-venv/bin/python scripts/export_judge_sft.py --raw-data-folder data/queries_v1 --output-dir /tmp/agentjudge-full-sft`

Expected: JSONL parses, metadata reports `full`, and the exported user prompt exactly equals the saved runtime prompt.

- [ ] **Step 5: Verify the viewer at desktop and 390px**

Open `http://127.0.0.1:5003/?data_dirs=queries_v1`, inspect the newest sample's Judge SFT tab, and confirm prompt sections, wrapping, and console logs are correct.
