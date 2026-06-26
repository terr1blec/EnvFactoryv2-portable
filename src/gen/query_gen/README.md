# QueryGen

## Overview
`QueryGen` is a subclass of [`Gen`](../__init__.py). It generates high-quality, **difficulty-controlled** tool-use trajectories on top of the locally-hosted environments produced by [`EnvGen`](../env_gen/__init__.py). EnvGen builds the environments (Pydantic state + `@tool` methods); QueryGen samples a subset of them, seeds them with realistic state, synthesizes a query that must be solved with those tools, and then **evolves the query harder while keeping it solvable**.

This is the continuation of EnvFactory's QueryGen, with two deliberate changes:
1. **The tool graph / tool chain is removed.** We sample whole environments instead of sampling a known-valid chain of tool calls.
2. **Difficulty is produced by an evolve loop** (inspired by BenchEvolver): propose → solve `k` times → measure accuracy → mutate harder-but-still-solvable → repeat.

## Key design decisions

### 1. "Scenario" is just the environment's `config` dict
Every EnvGen environment (e.g. [`PaymentProcessing`](../../../envs/tools/PaymentProcessing.py)) follows one contract:
- `__init__(self, config: dict)` builds `self.config = ScenarioModel(**config)` — **all** state lives in one Pydantic model, conventionally the **last** entry of `DATABASE_SCHEMA`.
- [`ToolManager.get_or_create_client(client_id, config)`](../../tools/tool_manager.py) = *load scenario* (instantiate the env with state).
- [`ToolManager.close_client(client_id)`](../../tools/tool_manager.py) returns `instance.config.model_dump()` = *save scenario* (final state).
- `ScenarioModel(**config)` raising = *validate / check*.

So the PlanAgent's "database schema" output is literally a JSON `config` per sampled env that validates against that env's top-level scenario model. No bespoke scenario manager is needed.

### 2. Solvability is no longer free — the solve/evaluate loop is the oracle
Because we no longer sample a valid tool chain, nothing guarantees the generated query is solvable. We recover a guarantee two ways:
- The **ProposeAgent emits a concrete `intended_solution`** (an ordered list of `{name, arguments}` tool calls). We execute it deterministically against a fresh seed; if it runs clean, the query is solvable *and* we get a **gold final state**. If it errors, the (query, config) pair is inconsistent → regenerate.
- The **pass@k solve** confirms a model can actually reach it; `accuracy == 0` after the reference solution succeeded means "too hard" → revert to the last solvable version.

### 3. The SolveAgent drives env tools through a manual ReAct loop
Env tools are `@tool`-decorated methods exposed only as JSON schemas via `ToolManager.filter_tools` — they are **not** OpenAI Agent SDK `function_tool`s. So, exactly like EnvFactory: the SolveAgent runs with `tools=[]`, gets the schemas injected into its prompt inside `<tools>`, emits `<tool_call>{...}</tool_call>`, and the pipeline parses → `tool_manager.call_tool` → feeds `<tool_response>` back → loops. This is what `Gen.tool_parser` and [`parse_structured_output`](../../utils/parser.py) already support, and it is what keeps the trajectory format under our control for training data.

## Answering the open question: stop vs. ask-user, without polluting the SolveAgent
**Principle: the stop/control signal lives in the simulator, never in the SolveAgent.** The SolveAgent emits only one of two things per step — `<tool_call>` block(s), or a plain natural-language message. It never emits `###STOP###`, `[DONE]`, or a `finish()` pseudo-tool, so its reasoning trace stays distribution-clean for evaluation/training.

Who decides the conversation ends:
- **`NoUser` mode** — deterministic: a turn ends the instant a step contains **no `<tool_call>`** (a plain message = final answer).
- **`User` mode** — when the SolveAgent emits a plain message, a *separate* simulator-side **EndConversation** judge looks at `(scenario, user_intent, conversation)` and decides stop vs. continue. Its `###STOP###` is the **judge's** output, discarded, never in the SolveAgent trace. If "continue", a **UserAgent** produces the next user turn (optionally calling user-only tools), fed back to the SolveAgent.

Rejected alternatives: a `finish` pseudo-tool (still a special token in the trajectory) and a pure max-turn cutoff (cannot distinguish success from giving up).

## Architecture

### Single class, branch on mode
One `QueryGen(Gen)` whose `solve` step checks `config.mode`: `NoUser` stops when the solver stops calling tools; `User` runs the EndConversation/User interaction. (Matches EnvGen's single-class-with-mode style; no router / `__getattr__` delegation.)

### Agents
| Agent | Role | Prepare → Run (`@retry`) → Validate |
|---|---|---|
| **PlanAgent** | Design scenario / story / background; choose what state each sampled env should hold. | Sample 1–4 envs; render their sketches + scenario-model JSON schema. Validate a coherent narrative is produced. |
| **SchemaAgent** | Materialize one `config` JSON per env (split out from PlanAgent for per-env validation + retry, like the original `schema_generate`). | Run once per env. Validate via `ScenarioModel(**config)`, retry on `ValidationError`. |
| **ProposeAgent** | Generate the initial query (+ `user_intent` + `intended_solution`), and later **mutate** it harder. | Validate `<query>`, `<intended_solution>`; reference-execute the solution to confirm solvability + capture gold state. |
| **SolveAgent** | Solve the query via manual ReAct against the seeded envs (`tools=[]`, schemas in prompt). | One `Runner.run` per ReAct step; loop `max_solve_turns`. |
| **EvaluateAgent** | Judge each pass@k trajectory pass/fail given the **gold state** + attempt final state; produce difficulty feedback. | Validate `<decision>`; aggregate `accuracy`. |
| **UserAgent** / **EndConversation** *(User mode)* | Simulate the user / decide conversation end. | Simulator scaffolding — may use control tokens freely. |

### Verification: judge + gold-state diff
- ProposeAgent emits `intended_solution`; we execute it once on a fresh seed → `gold_state` (per env, from `close_client`). Execution failure ⇒ regenerate (solvability gate).
- Each pass@k attempt is scored by the **EvaluateAgent**, which is given the query, the `gold_state`, and the attempt's trajectory + final state. It reasons about **semantic equivalence** (tolerating differing auto-generated IDs/counters) rather than exact config equality, and may use a ProposeAgent-declared set of `key_fields` as a fast deterministic pre-check. `accuracy = passes / pass_k`.

### State machine
```
Planning → Proposing → Solving → Evolving ⇄ Solving → Terminated
```
Evolve control loop (keeps the hardest-yet-solvable query):
```
plan(); propose()                          # query v0 + intended_solution + gold_state
best = None
for step in range(max_evolve + 1):
    acc, traces, feedback = solve_and_evaluate()
    if acc > 0:            best = hardest_solvable(query, traces, acc)
    if acc == 0:           break            # mutation broke solvability → revert to best
    elif acc <= target_acc_hi: break        # "hard but solvable" sweet spot → accept
    else:                  evolve()          # too easy → mutate harder, then re-solve
terminate(best)
```

## ToolManager integration

### Per-attempt seeding & routing
- Seed one client per in-scope env: `client_id = f"{EnvName}-{id}{suffix}"` (env name is the prefix before the first `-`; ids/suffixes contain no `-`).
- pass@k uses a distinct `suffix` per `k` so attempts never share state.
- Tools are presented to the solver under their **namespaced** name `f"{EnvName}-{tool_name}"` so multi-env scopes don't collide; the pipeline routes a parsed call by its prefix to the right client. `call_tool` already returns `"Error calling ..."` strings instead of raising, which the ReAct loop surfaces as a `<tool_response>`.

### Required ToolManager additions (prerequisites)
1. Capture the database schema during registration via a `_get_database_schema` helper (mirroring `_get_tool_class`), storing the full `DATABASE_SCHEMA` list as `_servers[name]["database_schema"]`. Expose `get_database_schema(name)` / `get_config_model(name)` (= `database_schema[-1]`) / `get_config_schema(name)` (the type side), and `validate_config(name, config) -> str` (a `"Successfully ..."` / `"Fail ..."` message, the instance side). `get_or_create_client` validates the seed config; `_register_server` skips invalid servers via try/except.
2. `get_config(client_id)` reads a live client's state; `close_client` reuses it.

### Logging note
[`Gen.log`](../__init__.py) returns only `parse_structured_output(final_output)`, which is `{}` for a plain (tag-less) SolveAgent message — losing the message text and reasoning. In the solve loop, read `output.final_output` directly for the message branch and `_parse_run_result(output)` for the reasoning, and use `output_json["tool_call"]` only for the tool branch. (Or extend `Gen.log` to also return `{"text", "reasoning"}`.)

## Configuration (`QueryGenConfig(GenConfig)`)
Models: `plan/propose/solve/evaluate/user_model`. Sampling: `min_envs=1`, `max_envs=4`, `seed`. Solve/eval: `pass_k`, `max_solve_turns`, `max_interaction_turns`. Evolution: `max_evolve`, `target_acc_hi`. Modes: `mode` (`NoUser`/`User`), `enable_user_tools`, `enable_user_verification`. Files: `environment_config_path` (defaults to `ENV_CONFIG_PATH` in `.env`), `save_folder`.

## Output artifact (per run)
```json
{
  "id": "...", "mode": "no_user", "env_scope": ["FlightBooking", "PaymentProcessing"],
  "scenario": "...", "configs": {"FlightBooking": {...}, "PaymentProcessing": {...}},
  "query": "...", "user_intent": "...", "intended_solution": [{"name": "...", "arguments": {...}}],
  "gold_state": {"FlightBooking": {...}}, "reference_trajectory": [...],
  "accuracy": 0.25, "evolve_steps": 2
}
```

## File layout
```
src/gen/query_gen/
  __init__.py        # QueryGenConfig, QueryGenState, QueryGenMode, QueryGenContext, QueryGen(Gen)
  prompts.py         # PLAN / SCHEMA / PROPOSE / EVOLVE / SOLVE / EVALUATE (+ USER / END) prompts
  instructions.py    # mode-aware dynamic instructions (solver, user, end-conversation)
run_querygen.py      # entrypoint mirroring run_envgen.py
```

## Status
Implemented:
- [x] Agent prompts in `prompts.py`.
- [x] `ToolManager`: `_get_database_schema` helper, `get_database_schema` / `get_config_model` / `get_config_schema` (type side), `validate_config` / `get_config` (instance side), config validation inside `get_or_create_client`, `close_client` reusing `get_config`, the flat `{name: path}` registry (no `mcpServers`), and try/except registration that skips invalid servers.
- [x] `plan` / `schema` / `propose` / `solve_and_evaluate` / `_solve_one` / `_interact` / `evolve` / `terminate`, render helpers, and the full state machine.
- [x] Gold-state `key_fields`: **ProposeAgent-declared** (`<key_fields>`), fed to the EvaluateAgent.
- [x] pass@k concurrency: each attempt uses distinct `client_id`s and its **own context copy** (per-attempt `conversation` cannot race); env tool calls are synchronous between awaits.

Remaining:
- [ ] Live end-to-end run validation against a real model (a smoke run was blocked by a local tooling outage). Run `python run_querygen.py`.
- [ ] User-mode **user tools** (`enable_user_tools`): currently forces User mode but the user simulator only asks/answers — wiring a UserToolClassifier + user-tool execution is not done yet.
- [ ] Optional: leaked-client cleanup if a `_solve_one` attempt raises mid-way (clients seeded but not closed).

### Reference
- [Gen](../__init__.py)
- [EnvGen](../env_gen/__init__.py)
- [ToolManager](../../tools/tool_manager.py)
- [Original QueryGen](D:\Documents\Projects\EnvFactory\src\gen\query_gen)
- [EnvFactory](https://arxiv.org/pdf/2605.18703)
- [EnvScaler](https://arxiv.org/pdf/2601.05808)
- [AgentWorld](https://arxiv.org/pdf/2604.18292)
- [BenchEvolver](https://arxiv.org/pdf/2606.01286)
