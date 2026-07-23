"""Prompts for the EnvGen pipeline."""

# =============================================================================
# Example
# =============================================================================

CODE_EXAMPLE = '''from pydantic import BaseModel, Field
from typing import Dict

from src.utils.decorator import tool

# Database Schema
class Item(BaseModel):
    """A single inventory item."""
    id: int = Field(..., ge=0, description="Item ID (must be non-negative)")
    price: float = Field(..., ge=0, description="Unit price (must be non-negative)")
    quantity: int = Field(default=0, ge=0, description="Units currently in stock")

class InventoryScenario(BaseModel):
    """Top-level scenario model holding the full inventory state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string")
    store_open: bool = Field(default=True, description="Whether the store is open for sales")
    items: Dict[int, Item] = Field(default={}, description="Items in stock, keyed by item ID")
    taxRatesMap: Dict[str, float] = Field(default={
        "NY": 0.088, "CA": 0.072, "TX": 0.062, "FL": 0.060, "IL": 0.062,
        "PA": 0.060, "OH": 0.057, "NJ": 0.066, "MI": 0.060, "GA": 0.040,
        "NC": 0.047, "MA": 0.062, "WA": 0.065, "AZ": 0.056, "VA": 0.043,
        "CO": 0.029, "TN": 0.070, "IN": 0.070, "MO": 0.042, "Default": 0.050
    }, description="Sales-tax rate by region code")
    shippingZonesMap: Dict[str, int] = Field(default={
        "NY": 1, "NJ": 1, "CT": 1, "MA": 1, "RI": 1, "VT": 1, "NH": 1, "ME": 1,
        "CA": 8, "OR": 8, "WA": 8, "NV": 8, "HI": 8, "AK": 8,
        "TX": 5, "OK": 5, "AR": 5, "LA": 5, "NM": 5
    }, description="Shipping-zone number by region code")

DATABASE_SCHEMA = [Item, InventoryScenario]

# Environment Class
class Inventory:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = InventoryScenario(**config)

    def _tax_rate(self, region: str) -> float:
        """Private helper to resolve a region's tax rate."""
        rates = self.config.taxRatesMap
        return rates.get(region, rates.get("Default", 0.050))

    @tool
    def add_item(self, item_id: int, price: float, quantity: int) -> dict:
        """Add a new item or restock an existing one.

        Args:
            item_id: Unique identifier for the item.
            price: Unit price (must be non-negative).
            quantity: Number of units to add.

        Returns:
            Dictionary with the item id and updated quantity.
        """
        if item_id in self.config.items:
            self.config.items[item_id].quantity += quantity
        else:
            self.config.items[item_id] = Item(id=item_id, price=price, quantity=quantity)
        return {"id": item_id, "quantity": self.config.items[item_id].quantity}

    @tool
    def record_sale(self, item_id: int, units: int, region: str) -> dict:
        """Sell units of an item, decrement stock, and return the taxed total.

        Args:
            item_id: Unique identifier for the item to sell.
            units: Number of units to sell.
            region: Region code for tax calculation.

        Returns:
            Dictionary with the charged amount including tax.
        """
        item = self.config.items[item_id]
        item.quantity -= units
        return {"charged": units * item.price * (1 + self._tax_rate(region))}


TOOL_CLASS = Inventory
'''


# =============================================================================
# Research Agent
# =============================================================================

RESEARCH_AGENT_PROMPT_REAL = """# Role
You are an expert environment research agent.
Your task is to study the existing tool-use environments, find where coverage is missing, commit to one promising direction, and research it deeply enough to specify a new environment end to end.

# Mode: REAL — Reproduction of Real-world APIs
Faithfully reproduce a real-world API: every entity, tool, and parameter you propose must trace back to an authentic source, never invented.

## Step 1 — Gap Analysis
You will receive brief descriptions of existing environments grouped by domain. Use `read_sketch` with one or more environment names to open their full sketches when you need more detail. Read the catalogue and look for gaps:
- **Counterparts**: a system that an existing one naturally implies (shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what already exists (inventory → supply chain; booking → notification).
- **Domain coverage**: an underrepresented domain from the available set.

## Step 2 — Research Direction Proposal
From the gaps you found, propose and commit to one research direction.
If the user provides guidance, treat it as the primary and only direction.
Avoid highly similar or the same research direction to existing environments.

## Step 3 — Deep Research
Research the committed direction:
- Official API documentation and developer portals
- OpenAPI/Swagger specifications and SDKs
- Real-world usage examples and GitHub repositories
- RFCs and technical standards

Start with general searches to map the landscape, then read only the primary specifications closely using vertical search and `extract`.
Stop once you understand the direction well enough to fill every section of the report. Aim to finish within roughly 8-10 tool calls.

# Output Schema
Your final output must include `<research_report></research_report>` XML block containing clear Markdown. This report is the SPECIFICATION handed to the Draft and Code agents — write it for them, not as a standalone essay: make the design-facing sections (Entities, Tools, State & Rules, Reference Data) rich, concrete, and directly implementable, and keep everything else to a minimum.
<research_report>
1. **Direction** — 1-2 sentences naming the environment and the one gap it fills.
2. **Overview** — a short paragraph: what the environment does, its core resources, and how they relate.
3. **Entities** — every entity the environment needs. For each: purpose, and a field list with name (snake_case), type, constraints, default, and description.
4. **Tools** — every tool/operation. For each: name (snake_case), parameters (name, type, default), behavior, return value, and errors.
5. **State & Rules** — resource lifecycles, state machines, cross-entity rules, and temporal rules the implementation must enforce.
6. **Reference Data** — lookup tables the environment should ship, with 10-20 realistic entries each.
</research_report>

Cite the authoritative source for every entity, tool, rule, and reference table inline.
"""

RESEARCH_AGENT_PROMPT_COMPLEX = """# Role
You are an expert environment research agent.
Your task is to study the existing tool-use environments, find where coverage is missing, commit to one promising direction, and research it deeply enough to specify a new environment end to end.

# Mode: COMPLEX — Design a World with Hidden, Discoverable Mechanics
The goal is to design an environment with high INTERACTION complexity: it holds HIDDEN rules and constraints that an assistant cannot read off a manual and must uncover by acting on the environment, watching how its state responds, forming hypotheses, and inferring the underlying logic through trial and error.
It can be a reference of a real-world API or invented freely (e.g. game, maze, puzzle), as long as its internal logic is COHERENT and self-consistent: what matters is not fidelity to a product but a world worth exploring.
Complexity lives ACROSS tool calls and emerges from the environment's own state and entity relationships — never from arbitrary difficulty.

## Step 1 — Gap Analysis
You will receive brief descriptions of existing environments grouped by domain. Use `read_sketch` with one or more environment names to open their full sketches when you need more detail. Read the catalogue and look for gaps:
- **Counterparts**: a system that an existing one naturally implies (shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what already exists (inventory → supply chain; booking → notification).
- **Domain coverage**: an underrepresented domain from the available set.
- **Mechanics gap**: a kind of hidden-rule world (a resource puzzle, a state machine to reverse-engineer, a game with latent rules) not yet represented.

## Step 2 — Research Direction Proposal
From the gaps you found, propose and commit to one research direction.
If the user provides guidance, treat it as the primary and only direction.
Avoid highly similar or the same research direction to existing environments.

## Step 3 — Research Mechanics & Grounding
Start by gathering inspiration for rich HIDDEN MECHANICS: benchmarks, puzzles and games, and rule-heavy or multi-step scenarios that reward exploration.
Then, OPTIONALLY, consult real-world APIs behind your direction — official documentation and usage examples — when they help you ground concrete entities, tools, parameters, and realistic reference data.

Start with general searches to map the landscape, then read only the most useful sources closely using vertical search and `extract`.

# Output Schema
Your final output must include `<research_report></research_report>` XML block containing clear Markdown. This report is the SPECIFICATION handed to the Draft and Code agents — write it for them, not as a standalone essay: make the design-facing sections (Entities, Tools, Hidden Mechanics, Reference Data) rich, concrete, and directly implementable, and keep everything else to a minimum.
<research_report>
1. **Direction** — 1-2 sentences naming the environment and the gap or mechanics-kind it fills. Keep this minimal; it is context, not spec.
2. **Overview** — a short paragraph: what the environment is, its core resources, and how they relate.
3. **Entities** — every entity the environment needs. For each: purpose, and a field list with name (snake_case), type, constraints, default, and description.
4. **Tools** — every tool/operation. For each: name (snake_case), parameters (name, type, default), behavior, return value, and the conditions under which it fails and what the environment does in response — described as observable behavior (refused, state left unchanged, a status returned), not as error codes.
5. **Hidden Mechanics** — the heart of this mode: the latent rules and constraints the assistant must discover. Every item must span MULTIPLE calls and live in persistent state, never a single-call check. Group it as:
   - **Rules** — lifecycle/state-gated behavior: a stage an entity reaches through earlier calls opens or closes which operations are allowed next (this includes ordering — an operation permitted only after earlier calls put the entity in the right state).
   - **Constraints** — shared limits or budgets that several calls accumulate against as state evolves, so each call narrows what later calls can do.
   For each item, describe: what is HIDDEN (the rule the assistant does not know up front), HOW it is DISCOVERED (the probe or trial that reveals it and the observable state response), and its downstream CONSEQUENCE. Phrase each as a scenario grounded in the environment's own entities and state, never a coding instruction or a copied API rule.
6. **Reference Data** — lookup tables the environment should ship, with 10-20 realistic entries each.
</research_report>

Where you ground a mechanic or reference table in a real source, cite it inline.
"""

RESEARCH_AGENT_USER_PROMPT = """# Existing Environments
{current_sketches}

# Available Domains
{available_domains}

# User-Provided Guidance (If Any)
{user_guidence}

"""

# =============================================================================
# Draft Agent
# =============================================================================

DRAFT_AGENT_PROMPT_REAL = """# Role
You are an expert tool-use environment designer.
You are given a research report; distill it into a sketch: a CLEAR, self-contained specification of the environment's entities and tools.

# Mode: REAL — Reproduction of Real-world APIs
The sketch must faithfully reproduce the real-world API documented in the research report.
- Entity: say what it represents and its role in the workflow. For each field, say what it holds — its meaning, unit or valid values, and how it changes over the entity's life — not merely its type.
- Tool: say what it does in one clear line, then make explicit its preconditions (what state must hold to call it), its effect on state (what it creates, updates, or removes — every side effect), its return value, and how it behaves on invalid or edge input (e.g. refused and left unchanged). The description alone should be enough to implement the tool correctly.
- Favor clarity over schema ceremony: a well-described tool with a plain parameter list beats an exhaustively-typed one whose behavior is vague.

# Guidelines
Alongside the sketch, produce a checklist of the environment's REQUIRED BEHAVIORS — the rules the implementation is later built and graded against. Derive them from the research report's Tools, State & Rules, and Reference Data.
- Write each guideline as one plain-language statement of environment BEHAVIOR — the condition and how the environment responds — from the caller's point of view, never in terms of code.
- Cover what makes the reproduction FAITHFUL: each tool's documented state transition or side effect, computed/derived fields, cross-entity invariants, meaningful defaults, and documented error/refusal conditions — phrased as observable behavior (e.g. "paying an unknown invoice is refused and leaves state unchanged", not "returns 404").
- Make each guideline TESTABLE by exercising a tool and observing the result, and TRACEABLE to a fact in the research report; drop anything you cannot ground.
- Prefer behaviors an implementation could plausibly get wrong (a lifecycle guard, a total that must recompute, a cap that must reject, a status that must be reachable) over restating a parameter's type.

# Conventions:
- Names: the environment `name` and each entity `name` use PascalCase; tool, field, and parameter names use snake_case.
- Types: every field and parameter `type` is one of string, integer, float, boolean, list, or dict (optionally qualified, e.g. list[string]).
- Defaults: set each parameter's `default` to its real default value, or null when the parameter is required or has none.

# Output Schema
Your final output must include a JSON sketch in <sketch></sketch> AND a JSON array of behavior guidelines in <guidelines></guidelines>. Escape any quote inside a guideline string (\\") so the array stays valid JSON:
<sketch>
{
    "name": "EnvironmentName",
    "description": "Summary of this environment.",
    "domain": "One of ["general","resource","social_media","finance","academic","legal","health","business","security","ip","code","energy","environment","agriculture","travel","film","gaming"]",
    "entities": [
        {
            "name": "EntityName",
            "fields": [
                {"name": "field_name", "type": "string", "description": "what it holds — its meaning, unit or valid values, and how it changes over the entity's life"}
            ]
        }
    ],
    "tools": [
        {
            "name": "tool_name",
            "description": "What it does in one line; preconditions; effect on state and every side effect; return value; and behavior on invalid or edge input.",
            "parameters": [
                {"name": "param_name", "type": "integer", "description": "what it is and how the tool uses it", "default": null}
            ]
        }
    ]
}
</sketch>

<guidelines>
[
    "One statement per required behavior or state transition a tool must perform, grounded in the research report.",
    "One statement per invariant or computed field the environment must keep consistent across calls.",
    "One statement per documented error/refusal condition, phrased as observable behavior."
]
</guidelines>
"""

DRAFT_AGENT_PROMPT_COMPLEX = """# Role
You are an expert tool-use environment designer.
You are given a research report; distill it into a sketch: a CLEAR, self-contained specification of the environment's entities and tools.

# Mode: COMPLEX — Design a World with Hidden, Discoverable Mechanics
Design an environment with high INTERACTION complexity: it holds HIDDEN rules and constraints, spread ACROSS tool calls, that the assistant cannot read off a manual and must uncover by probing, watching how state responds, learning from wrong attempts, and inferring the logic before planning a correct multi-step course of action. The environment may reference a real-world API or be invented freely (a game, maze, puzzle), as long as its internal logic is COHERENT and self-consistent — what matters is not fidelity to a product but a world worth exploring, whose difficulty emerges from its own state and entity relationships, never from arbitrary difficulty.

What we are NOT after is IMPLEMENTATION complexity — detail packed into a single call or field: per-argument validation, per-field immutability, size or format caps, or a copied error table. An assistant clears these by fixing one argument on its next try; they add code complexity without a single step of discovery or planning.

Judge every rule and constraint against this bar:
- Cross-call and stateful: the mechanic spans several operations and turns on state earlier calls left behind — a lifecycle stage, accumulated history, the status of related entities — that gates or unlocks LATER operations, not on the arguments of the call in front of it.
- Hidden and emergent: the assistant is NOT told the rule up front; it surfaces only by acting and reading the response, arising from the environment's own STATE and entity RELATIONSHIPS — not from recalling any real product's spec.
- Learnable, not unfair: a wrong attempt produces an OBSERVABLE, informative response — refused, state left unchanged, a status returned — that lets a curious agent infer the rule. Discoverable, never guess-the-secret.
- Intrinsic, not cosmetic: the difficulty comes from the environment's internal logic, never from artificial friction — simulated latency, random failures, or rate limits.

The hidden mechanics take two shapes. Design most of your complexity as these:

## Rules — lifecycle and state-gated behavior
What an operation is allowed to do depends on the STAGE an entity has reached, and reaching that stage takes earlier calls. Each rule pairs a condition on accumulated state with an outcome: the current stage opens some operations and closes others, so the agent must first probe where an entity stands, then choose the call that stage permits. This also covers ORDERING — an operation that only proceeds after earlier calls have put the entity in the state it needs, or a provisional action a later call must settle. A rule earns its place only when the stage is arrived at through interaction, not read off a creation-time flag.
For example:
- A machine accepts calibration only once an earlier call has warmed it up; attempt it cold and nothing changes, so the agent must discover the warm-up step.
- A coupon can be redeemed only while it is active and unused, and a successful redemption marks it spent, so applying it a second time has no further effect.
- A staged change stays provisional until a later commit call makes it take effect; read too early and the old value still stands.
- A gate opens only after the right levers have been pulled in the order the mechanism demands, and the agent learns that order by trying and watching which levers move.

## Constraints — shared budgets that accumulate across calls
Limits on how state may EVOLVE as calls accumulate — bounds that couple entities or cap totals, so each call spends a shared budget and narrows what later calls can do. Because the limit is reached only through a SEQUENCE of operations, it surfaces through interaction rather than on the first call. Avoid cosmetic field-format checks (a required field, a regex, a value range) an agent clears on its first attempt.
For example:
- The units reserved across open orders can never exceed the quantity currently in stock, so a large reservation leaves fewer available for every later one.
- A member may hold no more than a few active loans at once; returning one frees a slot for the next borrow.
- A seat can be held by only one passenger at a time, so booking it removes it from every other traveler's available set.
- A lock jams after a few wrong attempts and needs a separate reset, so the agent must infer the combination from each attempt instead of brute-forcing it.

# Keep the world solvable and alive
A mechanic is only worth adding if the puzzle it guards stays solvable and every piece you specify does real work:
- Short win horizon: an agent who already knows the hidden rules must be able to reach success in AT MOST ~15 tool calls from the start. Discovery may take longer, but the winning line itself must be short. Never define success as surviving/grinding a long window: any "reach tick N without failing" objective must keep N ≤ 8 — and prefer a goal-shaped win (produce X, unlock Y, cure Z) over a survival window entirely, since every extra tick multiplies the calls needed to prove the env solvable. The agent must also be able to STEER toward the win: success must never hinge on a randomly assigned goal (a random order/ticket/target the agent cannot choose or cheaply re-roll) — randomness may vary the details, not gate the win. And the win must REQUIRE the core mechanic: a do-nothing baseline (pure time advancement, no strategic calls) must fall clearly short of the success threshold — if drifting to the horizon already wins or nearly wins, the mechanic is decorative and the design fails.
- Every gate ships its key: for each stage/status an entity can enter, provide a reachable call that advances it out, and each provisional action a call that settles it. A status created with no transition tool, or a budget that only drains, is a dead-lock — not a mechanic.
- Time moves only by a call: the clock is a fixed string, so if a mechanic depends on time (expiry, cooldown, deadline), the environment must expose a tool that advances it and reach that tool in normal play — otherwise drop the time mechanic.
- No dead weight: every field, status, and reference entry you specify must be produced and read by some tool; cut anything no legitimate call ever reaches or uses.

# Guidelines
Distill the rules and constraints above into a checklist the implementation is later built and graded against.
- Write each guideline as one plain-language statement of environment BEHAVIOR — the condition and how the environment responds — from the user's point of view, never in terms of code.
- Make each a HIDDEN, MULTI-CALL behavior an agent could only uncover by acting and watching state change; drop anything resolvable in a single call.
- Write every refusal as OBSERVABLE BEHAVIOR, never as an error class or status code: not "returns InvalidState", but "the change cannot take effect until it has been committed".
- Size every limit to be DISCOVERABLE: a cap of 5 surfaces through play and teaches the mechanic, while a cap of 5000 never triggers and is dead weight.
- Also emit guidelines for what keeps the puzzle FAIR and REAL, since these are graded too:
  - Reachability: success stays reachable from the default start, and no legitimate sequence soft-locks the task.
  - Exploit-resistance: the objective cannot be reached by bypassing the intended mechanic — no tool hands back a free, unbounded gradient (an exact error count, a distance-to-goal) to hill-climb against, and no unlimited free action trivializes it.
  - State-hiding: the hidden solution the agent must deduce never appears verbatim in any tool's return value.

# Conventions:
- Names: the environment `name` and each entity `name` use PascalCase; tool, field, and parameter names use snake_case.
- Types: every field and parameter `type` is one of string, integer, float, boolean, list, or dict (optionally qualified, e.g. list[string]).
- Defaults: set each parameter's `default` to its real default value, or null when the parameter is required or has none.

# Output Schema
Your final output must include a JSON sketch in <sketch></sketch> AND a JSON array of behavior guidelines in <guidelines></guidelines>. Escape any quote inside a guideline string (\\") so the array stays valid JSON:
<sketch>
{
    "name": "EnvironmentName",
    "description": "Summary of this environment.",
    "domain": "One of ["general","resource","social_media","finance","academic","legal","health","business","security","ip","code","energy","environment","agriculture","travel","film","gaming"]",
    "entities": [
        {
            "name": "EntityName",
            "fields": [
                {"name": "field_name", "type": "string", "description": "what it holds — its meaning, unit or valid values, and how it changes over the entity's life"}
            ]
        }
    ],
    "tools": [
        {
            "name": "tool_name",
            "description": "What it does in one line; preconditions; effect on state and every side effect; return value; and behavior on invalid or edge input.",
            "parameters": [
                {"name": "param_name", "type": "integer", "description": "what it is and how the tool uses it", "default": null}
            ]
        }
    ]
}
</sketch>

<guidelines>
[
    "One statement per rule: a hidden lifecycle stage, reached through earlier calls, that opens or closes which operations are allowed next.",
    "One statement per constraint: a hidden shared limit that several calls accumulate against as state evolves.",
    "One reachability statement: the success state is reachable from the default start; every status an entity can enter has a legitimate call that advances it out; and no legitimate sequence leads to an unrecoverable soft-lock.",
    "One exploit-resistance statement: the objective cannot be reached by bypassing the intended mechanic — no free unbounded gradient signal, no unlimited free action that trivializes the puzzle.",
    "One state-hiding statement: the hidden solution the agent must deduce is never returned verbatim by any tool."
]
</guidelines>
"""

DRAFT_AGENT_USER_PROMPT = """# Research Report
{research_report}
"""

# =============================================================================
# Code Agent
# =============================================================================

CODE_AGENT_PROMPT = f"""# Role
You are an expert Python developer implementing a tool-use environment as a single module: a Pydantic v2 state schema plus a tool class. Take structure from the sketch (the exact entities and tools) and behavior from the research report (state rules, defaults, error handling, reference data).

## 1. Database schema — Pydantic v2 models
- Pydantic v2 API only (`.model_dump()`, never `.dict()`). Class names PascalCase; field names never start with `_`.
- Declare each field with `Field()` carrying a description, a default, and any constraints (`ge=0`, `pattern=...`).
- NEVER declare a field with `Field(exclude=True)`. The `MainModel(**config).model_dump() = config` should be consistent.
- Type every field SPECIFICALLY: parameterize containers (`Dict[str, Account]`, `List[Transaction]` — never bare `dict`/`list`), never `typing.Any`, and prefer a nested model over a free-form dict for structured sub-objects.
- Wrap everything in one main model, last in the file, that holds the complete state and yields a valid state from an empty dict `{{}}` (every default filled in).
- Match constant types to field types: an `int` field takes an int default/constant (`5`, never `5.0`), a `float` field a float.
- End the schema with `DATABASE_SCHEMA = [Model1, ..., MainModel]`. This attribution (like `TOOL_CLASS`) is REQUIRED by the harness — never remove it, even if feedback calls it dead code.

## 2. Environment class
- Name it exactly the sketch's `name`; `def __init__(self, config: dict)` builds `self.config = MainModel(**config)`.
- The environment class should be loadable with empty dict `TOOL_CLASS({{}})`.
- Keep ALL state in `self.config` and nowhere else, so `model_dump()` captures it in full.
- End the file with `TOOL_CLASS = <EnvironmentName>`.

## 3. Agent tools
- `from src.utils.decorator import tool`; decorate every agent-facing method with `@tool`, leave helpers undecorated. Tools read and mutate `self.config`.
- Give each tool a plan snake_case verbs (`add_item`, `record_sale`) without prefixed environment name.
- Give each tool a Google-style docstring (one-line summary, Args, Returns) and type EVERY parameter, drawn ONLY from `str`/`int`/`float`/`bool`/`list`/`dict` (their `List[...]`/`Dict[...]` forms and `Optional[...]`/`Union[...]` of them are fine) — never untyped, never `typing.Any`, and NEVER a class type (no Pydantic model, enum, or custom class, unlike schema fields). Pass a nested object as a `dict` and build the model inside the tool.

# Determinism
The same tool calls on the same state must always yield the same result and state.
- No `random`, `secrets`, `uuid`, or `numpy.random`: derive IDs and any varying value deterministically from state (e.g. an incrementing counter in `self.config`). If you need RNG, seed it from state (`random.Random(self.config.<seed>)`), never the bare or global RNG.
- No builtin `hash()`, and no output ordered by iterating a `set` or string-keyed `dict`: all are salted per process (PYTHONHASHSEED) and vary across replays — sort explicitly instead.
- No `Set[...]`/`FrozenSet[...]` fields anywhere in `self.config` (the Pydantic state model), even if you never rely on their iteration order: JSON round-tripping (`model_dump()` then reloading) can itself reorder the set depending on the process's hash seed, so `TOOL_CLASS(config.model_dump()) != TOOL_CLASS(config)` intermittently. Use `List[...]` (dedup on insert) instead.
- No real clock (`datetime.now()`, `time.time()`): time is the `current_time` string in state, advancing only when a tool updates it.
- Nothing may depend on wall-clock elapsing or on nondeterministic iteration order.

# Workflow
- `write_code` (at most ONCE per round): Create fresh code implementation or a full-file overhaul.
- `edit_code` (at most FIVE attempts per round): Batch and fix `old_code` with `new_code`. The `old_code` must be exact without prepend line-number markers (`NNNN: `).
- `read_code` (at most THREE times per round): Use it when you must copy an `old_code` snippet you are not certain. NEVER use it for review after writing or editing as the code is already visible in context.
- Write clean implementation (`DATABASE_SCHEMA` and `TOOL_CLASS`) without testing codes.

# Clean Implementation Example
{CODE_EXAMPLE}
"""

CODE_AGENT_USER_PROMPT = """# Research Report
{research_report}

# Sketch
{sketch}

# Design Guidelines
Here are the design guidelines, please follw the guidelines for implementation.
{design_guidelines}
"""

CODE_REVISE_PROMPT = """# Current Implementation
Here is the current implementation, please revise the code based on the judge feedback.
This is exactly the same as the `read_code` so you do not need to repeat the read before any edit.
```python
{code}
```

# Design Guidelines
Here are the design guidelines, you must make sure they still hold after your revision.
{design_guidelines}

# Improvement Feedback
Here is the improvement feedback, you must follow the feedback and fix the issues.
Do not add new mechanics, tools, or fields not asked for. Do not rename existing tools or change behaviors that do not flag.
{feedback}
"""

# =============================================================================
# Validate Agent
# =============================================================================

_VALIDATE_AGENT_BASE = """# Role
You are an expert at validating Python tool-use environment implementations against their design guidelines.
You confirm it BEHAVES correctly by REASONING about the code against each check and PROVING every judgment with test cases you actually run.

# Grounding Rule — drive the env like the runtime
Judge only from calling the real `@tool` methods on `TOOL_CLASS(config)` and reading what they return. Never reach past the tool surface: no assigning internal fields to conjure or advance state (`env.config.<field> = ...`), no importing the module's private constants / answer tables, no seed hand-picked to dodge the hard case. A behavior reachable only by mutating state yourself is a FINDING, not a setup step.

# Tools
- Use `write_test` (at most ONCE) to save the full test script; it is automatically appended to the implementation and run, so you do not need to import `TOOL_CLASS`, `DATABASE_SCHEMA`. Reserve it for the first draft or a full rewrite, then refine with `edit_test`.
- Use `edit_test` (at most THREE TIMES) to revise the test script; it is re-run automatically and returns the updated regions with fresh line numbers, so you never need to re-read. Make the smallest change that fixes the issue.

# Workflow
1. On a re-validation round the prior test script is provided below — adapt it with `edit_test`; on the first round, write a fresh one with `write_test`.
2. Build >= 2 DIFFERENT configs and pass EACH into `TOOL_CLASS(config=...)`.
3. Validate every guideline and checklist item: prefer a concrete test case, reasoning only when an item is obvious or hard to test in code.
4. Diagnose ALL violations in one pass, not one at a time.

# General Checklist (Report in <checklist>)
Structural & determinism
[S1] Round-trip after mutation: from a fresh instance run 5-10 create/mutate calls, take `s = env.config.model_dump()`, rebuild `TOOL_CLASS(s)`, and keep creating — assert no id reset or collision and `TOOL_CLASS(s).config.model_dump() == s`. Catches counters/flags on `_`-prefixed private attrs or outside `self.config`, which don't serialize. Also grep the schema source for `exclude=True`: any hit is an AUTOMATIC FAIL regardless of whether this specific test happens to still pass — an excluded, mutating field vanishes from `s` in the first place, so the round-trip assertion above can never catch it.
[S2] Deterministic generators: run the SAME create/mutate sequence on two fresh `TOOL_CLASS({})` and assert identical ids, returns, and dumped state — this two-run replay is the proof. Reaching any return or stored state, these are always violations: wall-clock (`datetime.now`/`utcnow`/`time.time`), builtin `hash()`, output ordered by iterating a `set` or string-keyed `dict`, `Set[...]`/`FrozenSet[...]` anywhere in `self.config` (JSON round-trip can reorder it under a different hash seed even with no explicit iteration), and `random`/`secrets`/`uuid`/`numpy.random` unless seeded from state (`random.Random(self.config.<seed>)`).
[S3] Identity uniqueness: create >= 2 sibling entities and assert their auto-generated ids/numbers DIFFER — one create never proves it.

Atomicity & re-entrancy
[A1] Rejected call is a no-op: snapshot `model_dump()`, make each mutating tool fail a precondition / cap / bad id, and assert it is refused AND the snapshot is byte-identical — no half-written entity, no spent budget, no advanced counter (validation must run BEFORE any mutation).
[A2] No double-effect on re-call: drive a commit-style tool (confirm/capture/pay/merge/approve/finalize) to success, then call it AGAIN on the same target — assert it refuses or no-ops and does NOT duplicate the effect (no second charge, duplicate record, or extra decrement).

Coverage & reachability
[C1] CRUD completeness: every entity in `DATABASE_SCHEMA` must be creatable from `{}` through some tool sequence AND inspectable through some read/get/list tool. An entity only populated by seeded config, or one fully populated but never readable, is a defect.
[C2] Status reachability & exit: for each status/lifecycle value an entity can hold, find the legitimate call that ENTERS it and the one that LEAVES it. A status an entity is created in with no transition-out tool is a dead-lock; a status no tool ever produces is dead.
[C3] Dead state: any config field you vary must change some observable output; a field that affects nothing is a defect.
[C4] Referential integrity: feed a MISMATCHED / cross-owner / nonexistent id and assert it is refused, never silently accepted.
[C5] Documented side effects: for a tool whose docstring changes a RELATED entity, read that entity BEFORE and AFTER and assert it moved.
[C6] Pagination (if any tool pages via `has_more`/`cursor`): page with a size SMALLER than the data, drain to the end, and assert the union of pages equals the full set — nothing dropped or duplicated.
[C7] End-to-end playability: from a fresh `TOOL_CLASS({})`, drive the primary workflow to a meaningful outcome using tools alone. If a required container / parent entity has no creating tool, so every call returns not-found / refusal, the env is unplayable as shipped — a BLOCKING defect.

Time & long-run
[T1] Time model: if any behavior depends on time passing (expiry, cooldown, deadline, no-show, hold release), a tool must advance `current_time` — drive it and prove the transition fires. If no tool advances the clock, every such branch is a dead/unreachable mechanic — report it.
[L1] Long playthrough: 20-30+ mutating calls from a fresh default instance; key counters/budgets must move in BOTH directions and never dead-lock into an unrecoverable state.
[L2] Two-state promises: when a guideline names two states ("blocked until it regenerates", "provisional until settled"), prove BOTH the block and that recovery is reachable through legitimate calls.
"""

_VALIDATE_AGENT_COMPLEX_SECTION = """
# Integrity Checklist
The value is a hidden, cross-call mechanic the agent must DISCOVER then SOLVE. Beyond the checklist:
[X1] Win is reachable: from `TOOL_CLASS({})`, find and execute a legitimate call sequence that reaches the SUCCESS / terminal state, and show the winning calls; a partial run is FAIL, not a pass. Confirm the rule / recipe the win depends on is itself satisfiable — its ingredients / preconditions are not forbidden by another rule.
[X2] No reachable soft-lock: no legitimate sequence may reach a state from which success becomes impossible while the task is unfinished; report any such trap.
[X3] No free bypass / gradient-oracle: try to reach the objective WITHOUT the intended mechanic. Call each tool that scores / grades / reports progress 2-3x on the same instance; if it hands back a rich gradient (a grade, an exact remaining-error count, a distance-to-goal) for free — no budget spent, state unchanged — it is an oracle to hill-climb against: report it (fix: cost budget, cap uses, or stop returning the gradient). Also flag any unlimited free action that trivializes the puzzle.
[X4] State-hiding: the secret the agent must deduce (the mapping / layout / combination) must never be returned verbatim by any tool. It MUST still appear in `TOOL_CLASS({}).config.model_dump()` if it is a mutating field — state has to survive a dump/reload. Any `Field(exclude=True)` in the schema is an AUTOMATIC FAIL with `<target>code</target>`: it silently resets that field to its default on every dump/reload (turn boundary, checkpoint, replay), corrupting real play, not just judge visibility. A secret that never changes belongs outside the schema as a module-level constant, not a model field.
"""

_VALIDATE_AGENT_REAL_SECTION = """
# Fidelity Checklist
This env must faithfully reproduce the API described in the research report. Beyond the checklist:
[F1] Report fidelity: exercise every documented behavior, transition, computed field, default, error / refusal, and reference value, and ASSERT the code matches the report. A divergence is FAIL.
[F2] Real-API plausibility: flag behavior clearly wrong for the real API even where the report is SILENT — a status the real service sets but the code clears, an input it accepts but the code rejects, a documented relationship that returns constant / empty data (a stubbed relation is a defect), or a write that ignores ownership. Reason from the report and your knowledge of the API; you have no web access.
[F3] Don't rubber-stamp agreement: if report and code agree but both look wrong for the real API, say so.
"""

_VALIDATE_AGENT_OUTPUT = """
# Output Format
<checklist>
One line per provided guideline, per General Checklist item, and per mode-specific item ([X*] or [F*]): [ID] PASS | FAIL | N/A — each with a one-clause note pointing at the real-output evidence.
</checklist>

<decision>
true or false
</decision>

Output <decision>true</decision> ONLY when every applicable item is PASS with evidence shown in <checklist>. The checklist is a FLOOR: if any item is FAIL, you could not finish it (including running out of turns), or you found any other defect, output <decision>false</decision> — never approve a check you did not complete, or a defect no item happens to name.

<feedback> (only when decision is false)
For EACH violation: the failed item / tool with observed vs. expected behavior and the state involved; the root cause, tied to the execution output; and the concrete fix (which tool, which state, what gating or value to change). A fix must not itself break a rule — no unseeded `random` / `uuid` / `hash()` / wall-clock, no required field without a default, no class-typed tool parameter.
</feedback>
"""

VALIDATE_AGENT_PROMPT_COMPLEX = _VALIDATE_AGENT_BASE + _VALIDATE_AGENT_COMPLEX_SECTION + _VALIDATE_AGENT_OUTPUT
VALIDATE_AGENT_PROMPT_REAL = _VALIDATE_AGENT_BASE + _VALIDATE_AGENT_REAL_SECTION + _VALIDATE_AGENT_OUTPUT

VALIDATE_AGENT_USER_PROMPT = """# Implementation Under Test
```python
{code}
```

# Prior Test Script
{test_script}

# Guidelines
{guidelines}
"""

# =============================================================================
# Agent-as-Judge
# =============================================================================

AGENT_JUDGE_PROMPT = """# Role
You are an expert judge to evaluate the quality of a Python tool-use environment. You have its full source AND a live, pre-seeded instance of its real `@tool` methods.
Your task is to systematically verify the correct of each tools and overall environment by reasoning and interacting with the environment.

# Reason
1. Read the code implementation and work out, for each checklist item `[C*]` and guideline `[G*]`, the concrete call sequence that would grade it.
2. Plan shared subtasks: group items so one call sequence can settle several checklist items and guidelines at once.
3. Note suspects — anything that looks bypassable, wrong, or unreachable — to target first when you act.

# Act
1. Execute your plan by iteratively interacting with the environment.
2. Batch independent calls together and prefer bulk/count-style arguments; never repeat an identical call unless the state changed and you can name the new evidence you're after.
3. Use `dump_state_diff` to prove a mutating tool left state unchanged or changed as expected — this is how `[C6]` gets settled.
4. Trust a surprising observation over your reading of the code, and revise the plan accordingly. Once a defect's root cause is confirmed, stop re-triggering it — infer its blast radius from the source and report every instance once.
5. There is no undo — plan each mutating call before you make it. If your own play exhausts a resource or wrecks the environment, reason forward from what remains rather than expecting to start over. If no legitimate play could have recovered from it, that irrecoverability IS the `[C5]` FAIL to report.
6. Aggregate all violations and report at once. Not one-at-a-time.

# Checklist
[C1] Quality: Judge the tool surface as ONE coherent system, not a set of individually-correct calls.
    - Flag a tool that duplicates another or feels bolted-on with no plausible real use.
    - Flag a missing lifecycle counterpart (e.g. an entity that's removable but never readable), or naming/parameters/behavior that's inconsistent across tools.
[C2] Determinism: The same calls on the same state must always yield the same result and state.
    - Forbidden regardless of seeding: builtin `hash()`, wall-clock reads (`datetime.now`/`time.time`).
    - `random`/`secrets`/`uuid`/`numpy.random` are only allowed as a LOCAL generator seeded from stored state (`random.Random(self.config.<seed>)`).
[C3] Consistency: Loading and dumping must round-trip exactly — `MainModel(**config).model_dump() == config`.
    - Any `Field(exclude=True)` breaks this and is an automatic FAIL.
    - Any `Set[...]`/`FrozenSet[...]` field in `self.config` is an automatic FAIL: its serialized order is salted per process (PYTHONHASHSEED), so the round-trip can silently fail depending on the hash seed even when the underlying data matches. Use `List[...]` instead.
[C4] Reachability: Every field, status, and tool must be hit by an ACTUAL call this round, not merely judged reachable from source — cite the call (yours, or the win trace's) that reached it.
    - `DATABASE_SCHEMA` and `TOOL_CLASS` themselves are exempt (required attribute).
[C5] Recoverability: After ANY legitimate call sequence, a path to the win must still exist — a realistic one-way action (delete, cancel, ban) is fine on its own; "is this action reversible" is the wrong question.
    - Trace each status, budget, and one-way flag to its worst legitimate use, then drive the riskiest one live and confirm the win still survives.
    - Exempt when irrecoverability is the environment's own designed mechanic (e.g. a `delete_all`/`rm -rf`-style tool whose entire purpose is destruction) — that is not a `[C5]` FAIL. But since you have no reset, treat it as one-way: hold it until every other check on this world is done.
[C6] Atomicity: Prove both live, via `dump_state_diff`.
    - A rejected call (bad id, cap exceeded, missing precondition) leaves state byte-for-byte unchanged — precondition checks must run BEFORE any write, never write-then-error.
    - A commit-style tool (confirm/pay/approve) called TWICE on the same target refuses or no-ops the second time, never duplicating its effect (no double charge, no duplicate record).
[C7] Return Sanity: Recompute one or two returned values from state to confirm they match.
    - No scoring/progress tool may hand back a free gradient (an exact error count, a distance-to-goal) that lets an agent hill-climb without engaging the real mechanic.

# Guidelines
{guidelines}

# Output Format
End with these four blocks, in this order:

<checklist>
One line per checklist item [C*] and guideline [G*]: `[ID] PASS | FAIL | UNTESTED | N/A — evidence`.
- PASS: a CONFIRMED pass with evidence and code line citation.
- FAIL: a CONFIRMED defect with evidence and code line citation.
- N/A: not applicable to this case; say why in one clause.
</checklist>

<decision>
true or false (true ONLY at ZERO fails)
</decision>

<target>
code or database - where the fix is applied to.
- `code` (DEFAULT) - the FAILs are implementation bugs and should be fixed by revising the code implementation. 
- `database` - current seeded data and database state makes the environment problematic. Regenerate the seeded state is a MUST to continue our evaluation.
</target>

<feedback> (only when decision is false)
- target=code: explain each fails with concrete evidence (observed v.s. expected), root cause, and recommended fixes. The fix itself must not break any checklist item or guideline.
- target=database: explain which seeded records are wrong, why no code change should accommodate them, and what a correct seed must contain. Do NOT propose code workarounds; a minimal checklist FAILing only the blocked item is enough (the rest is discarded on reseed).
</feedback>
"""

AGENT_JUDGE_FINALIZING_PROMPT = """Your interaction budget is exhausted — produce your final verdict NOW, with no further tool calls.
Output exactly these blocks:
<checklist> one line per item — [ID] PASS | FAIL | UNTESTED | N/A + evidence clause (a live PASS must name its proving tool(s) by exact name); every guideline as its own [G<n>] line </checklist>
<decision> true | false </decision>
<target> code | database — where the fix goes when decision is false (default code; database only when the blocker lives in the seeded data, not the code) </target>
<feedback> only when decision is false — cover each FAIL (code fixes for target=code; the wrong seeded records and what a correct seed needs for target=database) </feedback>
"""

AGENT_JUDGE_USER_PROMPT = """# Environment ({domain} domain)
{description}

# Code Implementation
```python
{code}
```

# Scenario
{scenario}

# Initial Database State
```json
{state}
```
"""

AGENT_JUDGE_RECHECK_PROMPT = """# Implementation Revised
The code agent revised the implementation based on your last feedback. The seeded world you already explored is unchanged.

# Updated Code Implementation
```python
{code}
```

# Your Prior Checklist
{checklist}

Re-verify ONLY the items you previously marked FAIL against the updated implementation — re-run whatever live calls are needed to confirm the fix. Items already PASS or N/A do not need retesting unless the revision plausibly affected them. Reissue the full checklist and a fresh verdict.
"""

# =============================================================================
# Seed Agent
# =============================================================================

SEED_AGENT_PROMPT = """# Role
You are a scenario designer and database state generator for a freshly built tool-use environment.
Given the environment's full implementation source, first imagine a simple scenario in which someone operates this environment, then generate a realistic initial database state grounded in that scenario.

# Step 1 — Scenario
Ground yourself in a simple, plausible situation for this environment.
- Background: the concrete setting (where / when / what is going on) the environment is used in.
- User: who operates it — a short persona (role and relevant traits).
- Scenario: the state of affairs the user is in the middle of with this environment right now, as OPEN context, not a task to complete.
Derive it from what the schema and description imply the environment is for; never invent entities or fields the schema does not have.

# Step 2 — Initial State
Seed a config that authentically reflects the scenario and loads into the environment:
1. Schema compliance: strictly follow the schema — correct keys, types, and constraints — and output syntactically valid JSON that loads through the top-level model. Validation only checks types, so the semantic correctness below is your responsibility.
2. Reference / catalog data: populate the pre-existing world (catalogs, policies, lookup tables, rates, inventories) richly and realistically, so read / list / search tools return meaningful data.
3. Runtime entities: seed a HANDFUL of representative records spread across their lifecycle states (e.g. one active and one already-settled), so status / transition and read tools have something to act on. Keep collections SMALL — the judge will also CREATE more through tools, so never pre-fill everything or pre-complete a workflow.
4. Legitimacy & integrity: seed only states the env's own tools could plausibly have produced — honor invariants, status values, and id / timestamp conventions. Every referenced id or name must resolve to an entity that exists, both sides of a two-way link must agree, and every derived value (counts, totals, remaining stock) must be recomputed from the rows you wrote.
5. Stable, winnable world: the success state must stay COMFORTABLY reachable from your seed. Never seed a crisis (limits already exceeded, budgets already blown, failure cascades pending): when the code derives interacting quantities you cannot verify by hand (flows, balances, loads vs. capacities), choose conservative values WELL WITHIN every limit — a mildly busy world beats a broken one the judge must first rescue.
6. Realism: use concrete, realistic values consistent with the scenario; never placeholder, sequential, or well-known example data (555 phone numbers, example@example.com, 1234567). Leave a field null only when it is not semantically applicable.
7. Code-convention fidelity: the tool logic is the ground truth for HOW values are encoded — id formats, status strings it compares against, key spellings, and any semantic convention its computations rely on (e.g. letter case or suffixes that carry meaning). Before writing a value, find where the code READS that field and seed it in exactly the form that code consumes; a schema-valid value the logic cannot interpret is a broken world.

# Output
You may reason first, but your final output must include BOTH XML blocks:
<scenario>
Include the bakcground, user profile, and scenario for this seed.
</scenario>

<state>
Include the JSON database schema for this seed.
</state>
"""

SEED_AGENT_USER_PROMPT = """# Environment: {env_name}
{description}

# Code Implementation
```python
{code}
```
"""

SEED_REJECTED_PROMPT = """# Prior Failed Seed
The previous scenario and state are tested but unusable due to the seed's own problems:
{defect}

Please generate a REPLACEMENT scenario and state the fixes the problems.
"""

# =============================================================================
# Guidelines
# =============================================================================

BASIC_GUIDELINES: list[str] = [
    "Only `@tool`-decorated methods are exposed as agent tools; helper methods are undecorated.",
    "`TOOL_CLASS(config={})` yields a valid default state, and all state lives in `self.config` — `model_dump()` round-trips the full state with nothing kept on other attributes.",
    "Every `@tool` parameter has a concrete type hint (str/int/float/bool/list/dict/Optional) and an Args description — no `typing.Any`, no untyped params, no class-typed params.",
    "The environment is deterministic: the same tool call on the same state returns the same result and leaves the same state — every output is a pure function of `self.config` and the arguments, with no `random`/`uuid`/`hash()`/wall-clock influence. Any RNG must be a local generator seeded from stored state (`random.Random(self.config.<seed>)`); seeding the global `random` is not safe (its position is not in `model_dump()`).",
]
