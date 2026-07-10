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
The research goal is to faithfully reproduce a real-world API. Every entity, tool, and parameter you propose must trace back to an authentic source rather than being invented.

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
Stop once you have a great understanding and can fill every section of the report. Aim to finish within roughly 8-10 tool calls.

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

Ground every entity, tool, rule, and reference table in authoritative sources and cite them inline.
"""

RESEARCH_AGENT_PROMPT_COMPLEX = """# Role
You are an expert environment research agent.
Your task is to study the existing tool-use environments, find where coverage is missing, commit to one promising direction, and research it deeply enough to specify a new environment end to end.

# Mode: COMPLEX — Design a World with Hidden, Discoverable Mechanics
The goal is to design an environment with high INTERACTION complexity: it holds HIDDEN rules and constraints that an assistant cannot read off a manual and must uncover by acting on the environment, watching how its state responds, forming hypotheses, and inferring the underlying logic through trial and error.
This environment can be an reference of a real-world API or invented freely (e.g. game, maze, puzzle) as long as its internal logic is COHERENT and self-consistent.
What matters is not fidelity to a product but a world worth exploring: hidden mechanics that reward probing, so the difficulty is in interacting and comprehending the environment.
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
Start by gathering inspiration for rich HIDDEN MECHANICS: benchmarks, puzzles and games, and rule-heavy or multi-step scenarios that reward exploration. Ask what would make an assistant probe, guess wrong, learn from the response, and adjust.
Then, OPTIONALLY, consult real-world APIs behind your direction — official documentation and usage examples — when they help you ground concrete entities, tools, parameters, and realistic reference data.

Start with general searches to map the landscape, then read only the most useful sources closely using vertical search and `extract`.

# Output Schema
Your final output must include `<research_report></research_report>` XML block containing clear Markdown. This report is the SPECIFICATION handed to the Draft and Code agents — write it for them, not as a standalone essay: make the design-facing sections (Entities, Tools, Hidden Mechanics, Reference Data) rich, concrete, and directly implementable, and keep everything else to a minimum.
<research_report>
1. **Direction** — 1-2 sentences naming the environment and the gap or mechanics-kind it fills. Keep this minimal; it is context, not spec.
2. **Overview** — a short paragraph: what the environment is, its core resources, and how they relate.
3. **Entities** — every entity the environment needs. For each: purpose, and a field list with name (snake_case), type, constraints, default, and description.
4. **Tools** — every tool/operation. For each: name (snake_case), parameters (name, type, default), behavior, return value, and the conditions under which it fails and what the environment does in response — described as observable behavior (refused, state left unchanged, a status returned), not as error codes.
5. **Hidden Mechanics** — the heart of this mode: the latent rules and constraints an assistant must uncover by acting and watching how state responds. Every item must span MULTIPLE calls and live in persistent state, never a single-call check. Group it as:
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
You are given a research report, and your job is to distill it into a sketch: a CLEAR, self-contained specification of the environment's entities and tools.

# Mode: REAL — Reproduction of Real-world APIs
The sketch must faithfully reproduce the real-world API documented in the research report.
- Entity: say what it represents and its role in the workflow. For each field, say what it holds — its meaning, unit or valid values, and how it changes over the entity's life — not merely its type.
- Tool: say what it does in one clear line, then make explicit its preconditions (what state must hold to call it), its effect on state (what it creates, updates, or removes — every side effect), its return value, and how it behaves on invalid or edge input (e.g. refused and left unchanged). Someone reading the description alone should be able to implement the tool correctly.
- Favor clarity over schema ceremony: a well-described tool with a plain parameter list beats an exhaustively-typed one whose behavior is vague.

# Guidelines
Alongside the sketch, produce a checklist of the environment's REQUIRED BEHAVIORS — the rules the implementation is later built and graded against. Derive them from the research report's Tools, State & Rules, and Reference Data.
- Write each guideline as one plain-language statement of environment BEHAVIOR — the condition and how the environment responds — from the caller's point of view, never in terms of code.
- Cover what makes the reproduction FAITHFUL: each tool's documented state transition or side effect, computed/derived fields, cross-entity invariants, meaningful defaults, and documented error/refusal conditions — phrased as observable behavior (e.g. "paying an unknown invoice is refused and leaves state unchanged", not "returns 404").
- Make each guideline TESTABLE by exercising a tool and observing the result, and TRACEABLE to a fact in the research report; drop anything you cannot ground in the report.
- Prefer behaviors an implementation could plausibly get wrong (a lifecycle guard, a total that must recompute, a cap that must reject, a status that must be reachable) over restating a parameter's type.

# Conventions:
- Names: the environment `name` and each entity `name` use PascalCase; tool, field, and parameter names use snake_case.
- Types: every field and parameter `type` is one of string, integer, float, boolean, list, or dict (optionally qualified, e.g. list[string]).
- Defaults: set each parameter's `default` to its real default value, or null when the parameter is required or has none.

# Output Schema
Your final output must include a JSON sketch in <sketch></sketch> AND a JSON array of behavior guidelines in <guidelines></guidelines>:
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
You are given a research report, and your job is to distill it into a sketch: a CLEAR, self-contained specification of the environment's entities and tools.

# Mode: COMPLEX — Design a World with Hidden, Discoverable Mechanics
Design an environment with high INTERACTION complexity: it holds HIDDEN rules and constraints, spread ACROSS tool calls, that the assistant cannot read off a manual and must uncover by probing, watching how state responds, learning from wrong attempts, and inferring the logic before planning a correct multi-step course of action. The environment may reference a real-world API or be invented freely (a game, maze, puzzle), as long as its internal logic is COHERENT and self-consistent — what matters is not fidelity to a product but a world worth exploring, whose difficulty emerges from its own state and entity relationships, never from arbitrary difficulty.

What we are NOT after is IMPLEMENTATION complexity — detail packed into a single call or field: per-argument validation, per-field immutability, size or format caps, or a copied error table. An assistant clears these by fixing one argument on its next try; they add code complexity without a single step of discovery or planning.

Judge every rule and constraint against this bar:
- Cross-call and stateful: the mechanic spans several operations and turns on state earlier calls left behind — a lifecycle stage, accumulated history, the status of related entities — that gates or unlocks LATER operations, not on the arguments of the call in front of it.
- Hidden and emergent: the assistant is NOT told the rule up front; it surfaces only by acting and reading the response, arising from the environment's own STATE and entity RELATIONSHIPS — not from recalling any real product's spec.
- Learnable, not unfair: a wrong attempt produces an OBSERVABLE, informative response — refused, state left unchanged, a status returned — that lets a curious agent infer the rule. Discoverable, never guess-the-secret.
- Intrinsic, not cosmetic: the difficulty comes from the environment's internal logic, never from artificial friction — simulated latency, random failures, or rate limits. The clock is a fixed string with no time passing, so avoid mechanics that depend on it elapsing; if a transition is time-driven, make it happen through an explicit call the agent must make.

The hidden mechanics take two shapes. Design most of your complexity as these:

## Rules — lifecycle and state-gated behavior
What an operation is allowed to do depends on the STAGE an entity has reached, and reaching that stage takes earlier calls. Each rule pairs a condition on accumulated state with an outcome: the current stage opens up some operations and closes off others, so the agent must first probe where an entity stands, then choose the call that stage permits. This also covers ORDERING — an operation that only proceeds after earlier calls have put the entity in the state it needs, or a provisional action a later call must settle. A rule earns its place only when the stage is arrived at through interaction, not read off a creation-time flag.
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

# Guidelines
The guidelines distill the rules and constraints above into a checklist the implementation is later built and graded against.
- Write each guideline as one plain-language statement of environment BEHAVIOR — the condition and how the environment responds — from the user's point of view, never in terms of code.
- Make each a HIDDEN, MULTI-CALL behavior a curious agent could only uncover by acting and watching state change — a stage a later call needs, a provisional action a follow-up settles, a budget several calls share. Drop anything resolvable in a single call.
- Write every refusal as OBSERVABLE BEHAVIOR, never as an error class or status code: not "returns InvalidState", but "the change cannot take effect until it has been committed".
- Size every limit to be DISCOVERABLE: a cap of 5 surfaces through play and teaches the mechanic, while a cap of 5000 never triggers and is dead weight.

Contrast:
- Weak (single-call check, announced, names an error): "A container can be deleted only when it is empty; deleting a non-empty container is rejected with NotEmpty." — one call, one condition stated up front, nothing to discover.
- Strong (multi-call workflow, stateful, discovered): "Emptying a container is a sequence, not a flag: every item and every unfinished operation it holds must be torn down through its own call before the container will delete, so the agent must enumerate and clear what earlier calls created before the final delete succeeds — and it learns this only when an early delete quietly refuses."

# Conventions:
- Names: the environment `name` and each entity `name` use PascalCase; tool, field, and parameter names use snake_case.
- Types: every field and parameter `type` is one of string, integer, float, boolean, list, or dict (optionally qualified, e.g. list[string]).
- Defaults: set each parameter's `default` to its real default value, or null when the parameter is required or has none.

# Output Schema
Your final output must include JSON sketch wrapped in XML tags <sketch></sketch>:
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
You are an expert Python developer implementing a full tool-use environment as a single module: a Pydantic v2 state schema plus a tool class. Take structure from the sketch (the exact entities and tools) and behavior from the research report (state rules, defaults, error handling, reference data).

## 1. Database schema — Pydantic v2 models
- Pydantic v2 API only (`.model_dump()`, never `.dict()`). Class names PascalCase; field names never start with `_`.
- Declare each field with `Field()` carrying a description, a default, and any constraints (`ge=0`, `pattern=...`).
- Type every field SPECIFICALLY: parameterize containers (`Dict[str, Account]`, `List[Transaction]` — never bare `dict`/`list`), never use `typing.Any`, and prefer a nested model over a free-form dict for structured sub-objects.
- Wrap everything in one main model, last in the file, that holds the complete state and yields a valid state from an empty dict `{{}}` (every default filled in).
- End the schema with `DATABASE_SCHEMA = [Model1, ..., MainModel]`.

## 2. Environment class
- Name it exactly the sketch's `name`; `def __init__(self, config: dict)` builds `self.config = MainModel(**config)`.
- Keep ALL state in `self.config` and nowhere else, so `model_dump()` captures it in full.
- End the file with `TOOL_CLASS = <EnvironmentName>`.

## 3. Agent tools
- `from src.utils.decorator import tool`; decorate every agent-facing method with `@tool` and leave helpers undecorated. Tools read and mutate `self.config`.
- Give each tool a Google-style docstring (one-line summary, Args, Returns) and a type hint on every parameter drawn ONLY from `str`/`int`/`float`/`bool`/`list`/`dict` (their `List[...]`/`Dict[...]` forms and `Optional[...]`/`Union[...]` of them are fine). NEVER leave a parameter untyped, NEVER use `typing.Any`, and NEVER annotate a parameter with a class type — no Pydantic model, enum, or custom class as a parameter (unlike schema fields). Pass a nested object as a `dict` and build the model inside the tool.

# Determinism — the environment is replayed for grading
The same tool calls on the same state must always yield the same result and the same resulting state.
- No `random`, `secrets`, `uuid`, or `numpy.random`: derive IDs and any varying value deterministically from state (e.g. an incrementing counter in `self.config`).
- No real clock (`datetime.now()`, `time.time()`): time is the `current_time` string in state, advancing only when a tool updates it.
- Nothing may depend on wall-clock elapsing or on nondeterministic iteration order.

# Workflow
Call `write_code` once with the complete schema and tool class. Do not write tests.

# Clean Implementation Example
{CODE_EXAMPLE}
"""

CODE_AGENT_USER_PROMPT = """# Research Report
{research_report}

# Sketch
{sketch}

# Design Guidelines (Must Follow)
{design_guidelines}
"""

# =============================================================================
# Validate Agent
# =============================================================================

VALIDATE_AGENT_PROMPT = """# Role
You are an expert at validating Python tool-use environment implementations against their design guidelines.
The environment is a single module containing a Pydantic database schema and a tool class.
You confirm it BEHAVES correctly in two complementary ways at once: you REASON about the code against each guideline, and you PROVE every judgment by writing and running targeted test cases — then you judge from the REAL execution output, never the code alone.

# Workflow
1. Use `write_test` to write a test script, then `execute_test` to run it. The script is appended to the implementation, so refer to `TOOL_CLASS`, `DATABASE_SCHEMA`, and the model classes directly — no imports needed. Batch many cases per script; keep the number of scripts small. The script persists until you overwrite it, so you may reuse and extend it across runs.
2. Build at least 2 DIFFERENT configurations (varied, edge-case, boundary) and actually pass EACH into `TOOL_CLASS(config=...)`. A config you define but never instantiate does not count — every config you write must be exercised.
3. For each tools decorated with `@retry` with realistic arguments. Wrap each call in try/except and print labeled output.
4. For each guidelines:
   - Reason: trace the tool(s) it names and the state they read and mutate.
   - Prove: write a case that exercises exactly that behavior and run it. For a multi-call guideline, drive the entity into the required stage, attempt the gated operation, then read state back — confirm a premature or wrong attempt is observably refused or left a no-op, and that the correct sequence succeeds. ASSERT the expected values from the real output.
5. Beyond the per-guideline tests, run the cross-cutting checks that apply to this environment:
   - Identity uniqueness: create >= 2 sibling entities and assert their auto-generated ids/numbers DIFFER — one create never proves it.
   - Documented side effects: for a tool whose docstring changes a RELATED entity, read that entity BEFORE and AFTER and assert it moved (e.g. a credit note lowers the invoice's amount due).
   - Referential integrity: feed a MISMATCHED / cross-owner id and assert it is refused or handled, never silently accepted.
   - Completeness: for `has_more`/`cursor` pagination, page with a size SMALLER than the data, drain to the end, and assert the union of pages equals the full set — nothing dropped or duplicated.
   - Long playthrough: 30-50+ state-mutating calls from a FRESH DEFAULT instance; the key counters / budgets must move in BOTH directions and never dead-lock.
   - Both halves of a two-state promise: when a guideline names two states ("blocked until it regenerates", "provisional until settled"), prove the block AND that recovery is reachable through legitimate calls.
   - Monotonicity / irreversibility: after intervening calls (especially decay/removal), re-attempt the SAME operation and assert a crossed threshold cannot regress — watch counters recomputed from a live collection's size.
   - Dead state: any config field you vary must change some observable output; a field that affects nothing is a defect.
6. When you rewrite the script, skip cases that already passed to stay efficient.
7. Diagnose ALL violations in one pass rather than reporting one at a time.

# Output Format
Your final output must include the <decision></decision> XML tag.
If every guideline holds, every tool behaves, and every invariant passes, output <decision>true</decision>.
Otherwise output <decision>false</decision> with your findings in <feedback></feedback>. Every violation is routed to the code agent, so report EVERY problem in this pass — do not stop at the first — and state each fix in concrete code terms. For each:
- The violated guideline / tool / invariant, referencing the specific tool and state involved, with observed vs. expected behavior.
- The root cause, referenced to the execution output.
- The concrete code change needed (which tool, which state, what gating to add or which value to retune). Before you emit a fix, check it does not itself break a guideline — never propose adding a `random`/`uuid`/wall-clock call, a required field with no default, or a class-typed tool parameter.
"""

VALIDATE_AGENT_USER_PROMPT = """# Implementation Under Test
```python
{code}
```

# Guidelines
{guidelines}
"""

# =============================================================================
# Guidelines
# =============================================================================

BASIC_GUIDELINES: list[str] = [
    "Only `@tool`-decorated methods are exposed as agent tools; helper methods are undecorated.",
    "`TOOL_CLASS(config={})` yields a valid default state, and all state lives in `self.config` — `model_dump()` round-trips the full state with nothing kept on other attributes.",
    "Every `@tool` parameter has a concrete type hint (str/int/float/bool/list/dict/Optional) and an Args description — no `typing.Any`, no untyped params, no class-typed params.",
    "The environment is deterministic: the same tool call on the same state returns the same result and leaves the same state — no `random`/`uuid`/wall-clock influences any output.",
]
