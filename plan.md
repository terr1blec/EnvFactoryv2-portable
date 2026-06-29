## Workflow
I am working on an automated generation pipeline for tool-agentic training. It has two
components: **EnvGen**, which constructs tool-use environments, and **QueryGen**, which
synthesizes tool-use trajectories for SFT and RL training.

EnvGen is complete. This plan covers **QueryGen**. The new EnvGen/QueryGen focus on more
complex environments (rules + constraints) and harder-to-solve trajectories, rather than the
tool-graph machinery of the previous EnvFactory version (now discarded). QueryGen uses naive
environment sampling and lets the agents design the scenario/query themselves.

---

# QueryGen — Implementation Plan

## Design decisions (confirmed)
- **Correctness signal — reference-answer judging (no state diff).** ProposeAgent produces a
  natural-language **reference answer** describing the correct outcome/approach. EvaluateAgent
  judges each solve attempt's *trajectory + final reply* against that reference answer. We do
  **not** execute an intended solution or compare environment states.
- **Difficulty evolution.** Loop `propose → solve(pass@k) → evaluate → (maybe) evolve`. Accept
  the current version when `accuracy ≤ accept_threshold` (hard enough) **or** `max_evolve`
  reached. Keep the **latest solvable** version; if a mutation makes it **unsolvable
  (accuracy == 0)**, **revert** to the previous solvable version and accept that.
- **GT selection — LLM FilterAgent.** A dedicated agent reviews the correct attempts for the
  accepted query and selects (and lightly cleans) the single best trajectory as the gold.
- **Mode — NoUser only** for this pass. A turn ends when the SolveAgent stops emitting tool
  calls. User-mode agents (UserAgent / EndConversation) remain as dormant scaffolding.

## Pipeline (state machine, mirrors EnvGen)
`gen()` drives an `Enum` state machine; each state is a method that prepares a session/prompt,
runs `Runner.run`, logs via `self.log`, asserts its XML tags, and returns the next state.

```
Planning  → sample envs → plan scenario → seed each env config
Proposing → ProposeAgent: query + user_intent + reference_answer
Solving   → pass@k SolveAgent (manual ReAct) + per-attempt EvaluateAgent → accuracy → route
Evolving  → EvolveAgent: mutate query harder (+ new reference_answer) → back to Solving
Filtering → FilterAgent: select best correct trajectory as gold
Terminated→ save sample + dump log + close sessions/clients
```

Routing out of **Solving** (accept-threshold logic):
- `acc == 0` → unsolvable: revert to last solvable `best` (if any) → `Filtering`; if even the
  first attempt is unsolvable, retry `Proposing` (bounded by `max_iterations`).
- `acc ≤ accept_threshold` → hard enough: accept current → `Filtering`.
- `evolve_step ≥ max_evolve` → accept latest solvable → `Filtering`.
- else (too easy, budget left) → record `best = current` → `Evolving`.

## Components

### 1. Environment sampling — `src/utils/sample.py` (currently empty)
Extensible, registry-based. Naive strategy now; pluggable for future strategies.
```python
def naive_sample(items, min_n, max_n, rng=None) -> list: ...   # pick k∈[min_n,max_n], sample k
SAMPLERS = {"naive": naive_sample}
def sample_environments(items, min_n, max_n, strategy="naive", rng=None) -> list: ...
```
`QueryGen._sample_environments` calls `sample_environments(self.tool_manager.servers, ...)`
with the seeded `self.rng`. New `QueryGenConfig.sample_strategy: str = "naive"`.

### 2. PlanAgent (scenario) — already working
Takes the sampled envs (name/domain/description from sketches) → cohesive real-world scenario
+ user persona. No change beyond keeping it.

### 3. SchemaAgent (seed config) — already working
Per env: takes scenario + sibling configs + `get_config_schema(env, "Python")` → a JSON config
validated by `tool_manager.validate_config`. No change beyond keeping it.

### 4. ProposeAgent (query designer)
Input: scenario, available tools (`filter_tools(sampled_envs)`, namespaced
`envname_toolname`), seeded configs. Output XML tags:
- `<query>` — natural first-person request, solvable with the tools + seeded state. Encourage
  **multi-subgoal / instruction-following** difficulty (several constraints/subgoals).
- `<user_intent>` — goals/constraints behind the request.
- `<reference_answer>` — the correct approach + expected outcome, detailed enough to judge a
  trajectory against (no tool-call list required, no gold state).

### 5. SolveAgent (manual ReAct, NoUser) — `_solve_once(context, k)`
**Not** SDK tools — environment tools are `ToolManager` methods, so we drive a manual ReAct
loop and reuse the **tool template**:
- System prompt rendered once via `self.template.build_system(SOLVE_INSTRUCTION, tools)` and
  stashed in `extra_info["solve_system"]`; `get_solve_agent_instructions` returns it.
- Each `k` is isolated: session id `f"{id}:solve:{k}"`, client id `f"{env}-{id}-{k}"` built
  from the seeded config (one client per sampled env).
- Loop up to `max_solve_turns`: `Runner.run` → `self.log` (usage/trace) → parse the assistant
  text with `self.template.tool_parser.extract_tool_calls`:
  - tool calls present → **route** each to its env client (prefix match `env.lower()+"_"`),
    `tool_manager.call_tool`, append `assistant`/`tool_call` + `tool_response` to the
    trajectory, feed `<tool_response>…` back as the next input.
  - no tool calls → record the final `assistant` reply and **stop** (NoUser).
- pass@k runs concurrently (`asyncio.gather`, `return_exceptions=True`); clients/sessions for
  each `k` are closed afterward.

Fix the existing **namespacing mismatch**: prompts must use the real `ToolManager` names
(`envname_toolname`, lowercase + underscore), not `EnvName-tool_name`.

### 6. EvaluateAgent — `_evaluate_once(context, k, trajectory)`
Input: query, reference_answer, the attempt trajectory (incl. final reply). Output:
`<decision>true|false</decision>` + `<feedback>` (why wrong, or — when correct — what made it
easy, fed to EvolveAgent). `accuracy = #correct / k`.

### 7. EvolveAgent (difficulty mutation)
Input: current query + the "too easy" feedback. Mutates harder but still solvable/natural
(implicit references, parameter omission, action compression, realistic constraints,
cross-environment reasoning — BenchEvolver-style), and re-derives the reference answer. Same
output tags as ProposeAgent. (Reuses one agent/prompt family with ProposeAgent.)

### 8. FilterAgent (GT selection)
Input: query, reference_answer, the correct attempts. Output `<selection>index</selection>`
(+ optional light cleanup) → the gold trajectory saved for training.

## Output / saved sample (`data/queries/<timestamp>_<id>.json`)
```json
{
  "id": "...", "mode": "no_user", "envs": [...], "scenario": "...",
  "configs": {EnvName: {...}},
  "query": "...", "user_intent": "...", "reference_answer": "...",
  "accuracy": 0.25, "evolve_step": 2,
  "gold_trajectory": [ {"role": "user"|"assistant"|"tool_call"|"tool_response", "content": ...} ],
  "all_trajectories": [ ... ]   // optional, for inspection
}
```

## Config additions (`QueryGenConfig`)
`sample_strategy="naive"`, `accept_threshold=0.5` (replaces `target_acc_hi`),
`max_evolve=3`, `pass_k=4`, `max_solve_turns=8`. (Mode fixed to `NoUser`.)

## Files to touch
- `src/utils/sample.py` — write the sampler (new).
- `src/gen/query_gen/__init__.py` — implement `propose`, `solve` (+`_solve_once`,
  `_evaluate_once`), `evolve`, `filter`, `terminate` (save sample), routing/render helpers;
  fix the duplicate-`propose` / missing-`evaluate` / `solve_and_evaluate` bugs; use
  `self.template` for SolveAgent system prompt + tool parsing.
- `src/gen/query_gen/prompts.py` — ProposeAgent (reference_answer, multi-subgoal), EvaluateAgent
  (reference-answer judging), EvolveAgent, FilterAgent (new), SolveAgent (role-only instruction;
  tools injected by the template; underscore namespacing).
- `src/gen/query_gen/instructions.py` — `get_solve_agent_instructions` returns the
  template-rendered system prompt; keep User-mode functions dormant.

## Requirements (unchanged)
1. Strictly follow EnvGen's coding style.
2. Reuse `utils/`; prefer utility functions over class helpers where it makes sense.
3. Use the ToolManager for environments and the tool template for parser/template/role mapping.
4. Support User and NoUser modes (NoUser implemented now; User scaffolded).

## Reference
- [EnvGen](src/gen/env_gen) · [QueryGen](src/gen/query_gen) · [Tool Manager](src/tools/tool_manager.py)
  · [Tool Template](src/tools/tool_template.py) · [Previous QueryGen](/Users/roland/Documents/Workspace/EnvFactory/src/gen/query_gen)
- EnvFactory (arXiv 2605.18703) · BenchEvolver (arXiv 2606.01286)
