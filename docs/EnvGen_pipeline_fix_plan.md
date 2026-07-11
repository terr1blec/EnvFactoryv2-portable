# EnvGen Pipeline Fix Plan

## Context

An audit of three freshly-generated environments (AlchemistsLaboratory, EntombedMaze, GitHubIssues) found that EnvGen reliably produces code that *conforms to its own generated spec*, but has no mechanism to check that the env (a) loads the way the runtime actually loads it, (b) is playable (solvable, no reachable dead-lock), or (c) has *real* difficulty (no bypass/free-oracle). The concrete failures traced to four root causes:

1. **The code-gate fails open and uses the wrong loader.** `code()` validates with `get_namespace` (exec-into-bare-dict), which is *not* how the runtime loads envs (the runtime uses `ToolManager._load_module` → `importlib`). Worse, `ToolManager.validate_server` **returns** an error list on instantiation failure instead of raising, and `code()` discards that return — so a broken env passes silently. (Verified: GitHubIssues fails under `get_namespace` but loads fine under the runtime importlib path — the gate is unreliable in *both* directions.)
2. **ValidateAgent tests through yet another loader** (`execute_test` subprocess `python -`) and tests the *easy* path — teleporting internal state (`config.player.row = ...`), importing internal constants, cherry-picking easy seeds — so it never exercises the shipped default config.
3. **Nothing checks solvability, reachability, or exploit-resistance.** → AlchemistsLaboratory's zero-cost `propose_theory` oracle makes deduction optional; EntombedMaze soft-locks ~77% of the time on the default seed.
4. **Guidelines (the only contract ValidateAgent checks) never mention** exploit surface, reachability, or state-hiding.

**Intended outcome:** the pipeline validates envs the way the runtime loads them, mechanically catches load/determinism failures for near-zero tokens, and drives ValidateAgent to play the real default config and hunt bypasses/dead-locks. **Scope: pipeline fixes only** (the 3 shipped envs are left for regeneration; token-efficiency work is out of scope). REAL-mode fidelity checking is done by ValidateAgent **reasoning from the research report** (no web tools added).

---

## Fix A — Make the code-gate correct and runtime-aligned

**A1. `src/tools/tool_manager.py:171-173` — `validate_server` must raise, not return.**
Replace the `except` branch's `return [f"Cannot instantiate..."]` with `raise ValueError(...)` (matching the style of the existing `raise ValueError` at `:200`). Result: `validate_server` = "raise on any failure, return `None` on success" — the invariant both call sites (`_register_server:60`, `env_gen/__init__.py:245`) already assume.

**A2. `src/tools/tool_manager.py:84-96` — expose the runtime loader for reuse.**
`_load_module` uses no instance state; make it reusable (convert to `@staticmethod` or add a thin public `import_module_from_path(name, path)` wrapper) so the code-gate and smoke harness load envs the **exact** way `_register_server` / rollout does (`spec_from_file_location` + `exec_module`, registered in `sys.modules`). Use a **unique module name per call** (e.g. suffix a counter) to avoid stale `sys.modules` caching across retries.

**A3. `src/gen/env_gen/__init__.py:240-246` — swap the gate to the runtime path + smoke check.**
Keep the cheap in-process checks (`get_namespace` for syntax + `DATABASE_SCHEMA`/`TOOL_CLASS` presence asserts). Then replace the `ToolManager.validate_server(namespace["TOOL_CLASS"])` line with a call to the new `run_smoke_check(env_name, code_path)` (Fix B), loading from the already-written `code_path` (`{temp_folder}/{env_name}_code.py`, set at `:219`). Because `code()` is wrapped by `@retry("code_agent")` (`src/utils/decorator.py:29-49`), any raised smoke failure is **automatically routed back to the CodeAgent's mailbox** as feedback and retried — no new plumbing needed.

---

## Fix B — Non-LLM smoke harness

**New module `src/gen/env_gen/smoke.py`**, function `run_smoke_check(env_name: str, code_path: str) -> None` that aggregates **all** problems and raises a single `SmokeCheckError` with a readable multi-line message (so the CodeAgent gets every issue in one retry). Reuse `ToolManager` (Fix A2) and `validate_server`. High-signal, low-false-positive checks only:

1. **Load** via the runtime importlib path → catches load/import errors the runtime would hit.
2. **`validate_server(tool_class)`** → type-hint allow-list + per-tool schema build (now raises).
3. **Instantiate** `tool_class({})` → catches the `model_rebuild`/forward-ref class under the real loader.
4. **Config round-trip**: `dump = inst.config.model_dump()`; assert `tool_class(dump).config.model_dump() == dump` → catches state kept outside `self.config` / non-roundtrippable state.
5. **Init determinism**: two fresh `tool_class({})`; assert equal `model_dump()` → catches `random`/`uuid`/clock in defaults or `__init__` (the most common nondeterminism).
6. **No-arg tool determinism**: for each `@tool` whose non-`self` params are all defaulted, call it on two fresh instances and assert equal returns → catches nondeterministic reads.

Deliberately **not** fuzzing arg-tools with synthesized values (envs legitimately raise on bad ids, per the Inventory example) — arg-level playthrough is the LLM ValidateAgent's job (Fix C). Enumerate `@tool` methods via the existing `_is_agent_tool` marker (`src/utils/decorator.py:6-14`), same as `ToolManager._get_tools`.

---

## Fix C — Mode-aware ValidateAgent: adversarial + solvability (complex) and report-fidelity (real)

Mirror the existing mode-aware pattern used for Research/Draft (`src/gen/env_gen/instructions.py:13-34`; `agent.instructions` as a callable is already handled by `Gen.log`).

**C1. `src/gen/env_gen/prompts.py`** — split `VALIDATE_AGENT_PROMPT` (`:390-421`) into `VALIDATE_AGENT_PROMPT_COMPLEX` and `VALIDATE_AGENT_PROMPT_REAL` (shared base + a mode-specific section), following the `_REAL`/`_COMPLEX` naming already used at `:92/:134` and `:194/:252`.
- **Shared methodology rule (both modes):** drive the env **from `config={}` via real `@tool` calls only** — no teleporting/mutating internal state directly, no importing internal module constants, no cherry-picking configs/seeds. (Directly fixes the whitebox-cheat + easy-seed habits seen in the logs.)
- **COMPLEX section adds:**
  - **Reachability:** prove a terminal success state is reachable from `config={}` through legitimate calls; probe for a reachable dead-lock / soft-lock (a state from which no legitimate call can reach success).
  - **Adversarial bypass:** actively try to reach the objective *without* the intended mechanic — an unlimited/free tool, a return value that leaks a gradient (e.g. an exact error count at no cost), or reading the answer from `model_dump()`. If success is achievable without the intended mechanic → violation.
  - **State-hiding:** the hidden solution must not be trivially readable from tool outputs.
- **REAL section adds (report-only, per decision):** critically scrutinize the implementation's fidelity to the research report — verify every documented behavior/state-transition/reference-table matches, and flag internal contradictions or behaviors implausible for the real API from the model's own knowledge. (Note: report-*origin* fidelity errors are only partially catchable this way; upstream research hardening is a follow-up, below.)

**C2. `src/gen/env_gen/instructions.py`** — add `get_validate_agent_instructions(context, agent)` returning the `_REAL`/`_COMPLEX` variant by `context.context.config.mode.value`, same shape as `get_research_agent_instructions`.

**C3. `src/gen/env_gen/__init__.py:149` + import at `:26`** — change `instructions=VALIDATE_AGENT_PROMPT` → `instructions=get_validate_agent_instructions`. Tools stay `[write_test, execute_test]` (no web tools). No change to the `<decision>`/`<feedback>` output contract, so `validate()` parsing (`:274-277`) is untouched.

---

## Fix D — Strengthen the guidelines contract (enables Fix C)

**`src/gen/env_gen/prompts.py` `DRAFT_AGENT_PROMPT_COMPLEX` (Guidelines section, ~`:285-294`)** — require the DraftAgent to emit guidelines covering three categories it currently omits, so ValidateAgent has a concrete contract to test: **exploit-resistance** (the objective cannot be reached bypassing the intended mechanic; no free gradient oracle), **reachability** (success reachable from the default state; no reachable dead-lock), and **state-hiding** (the hidden solution is not exposed in tool outputs). Optionally add 1-2 items to `BASIC_GUIDELINES` (`:436-441`) restating determinism/round-trip now that the smoke harness enforces them mechanically.

---

## Out of scope (recommended follow-ups)

- **Patching the 3 shipped envs** — better regenerated by the fixed pipeline.
- **Token efficiency** — structured `<decision>` output to kill reformat retries; incremental (diff-based) re-validation instead of re-running the full guideline suite each loop; trimming Research/Validate context re-accumulation.
- **ResearchAgent hardening** — a solvability-proof-sketch requirement (complex) and a fidelity checklist / "don't drop facts" rule (real); the deeper cure for report-origin fidelity errors.

---

## Verification

**Mechanical (fast, no LLM):**
1. Run `run_smoke_check` standalone against the 3 existing envs: AlchemistsLaboratory & EntombedMaze pass; **GitHubIssues now passes** (loads under the runtime importlib path) — confirming the gate no longer false-fails on runtime-valid code.
2. Write two throwaway toy envs to a temp path and assert the harness catches them: (a) a non-instantiable one (missing `model_rebuild` under a construct that needs it) → `validate_server` now **raises**; (b) a nondeterministic one (`__init__` uses `uuid`/`datetime.now`) → init-determinism check fails. Confirms both new nets fire.
3. Confirm `validate_server` returns `None` on success and raises `ValueError` on failure (unit-level call).

**End-to-end:**
4. Run `scripts/run_envgen.py` (mode `complex`, a narrow `research_guidance`, small `max_iterations`) and inspect the dumped `log/EnvGen/*.json`: verify the smoke check runs at the code gate, that a smoke failure is routed back to CodeAgent as feedback (via `@retry`), and that the ValidateAgent transcript now shows a `config={}` playthrough + an explicit bypass/dead-lock probe. Repeat once with mode `real` to confirm the REAL validate variant loads and the report-fidelity scrutiny appears.
5. Sanity: existing envs still register via `ToolManager(configs/environment_config_v1.json)` with no regression from the `validate_server` change.
