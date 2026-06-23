"""Prompts for the EnvGen pipeline."""

# =============================================================================
# Example
# =============================================================================

DB_EXAMPLE = '''<code>
from pydantic import BaseModel, Field
from typing import Dict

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
</code>
'''

ENV_EXAMPLE = '''<code>
from src.utils.decorator import tool

# Environment Class
class Inventory:
    def __init__(self, config: dict | None = None):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = InventoryScenario(**(config or {}))

    def _tax_rate(self, region: str) -> float:
        """Private helper (NOT exposed to the agent), reused by the tools above to resolve a region's tax rate."""
        rates = self.config.taxRatesMap
        return rates.get(region, rates.get("Default", 0.050))

    @tool
    def add_item(self, item_id: int, price: float, quantity: int) -> dict:
        """Add a new item or restock an existing one."""
        if item_id in self.config.items:
            self.config.items[item_id].quantity += quantity
        else:
            self.config.items[item_id] = Item(id=item_id, price=price, quantity=quantity)
        return {"id": item_id, "quantity": self.config.items[item_id].quantity}

    @tool
    def record_sale(self, item_id: int, units: int, region: str) -> dict:
        """Sell units of an item, decrement stock, and return the taxed total."""
        item = self.config.items[item_id]
        item.quantity -= units
        return {"charged": units * item.price * (1 + self._tax_rate(region))}

    @tool
    def calculate_total(self, item_id: int, region: str) -> dict:
        """Calculate an item's unit price with regional tax."""
        item = self.config.items[item_id]
        return {"total": item.price * (1 + self._tax_rate(region))}


TOOL_CLASS = Inventory
</code>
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
- **Complexity gap**: a simpler or richer variant of an existing environment.
- **Domain coverage**: an underrepresented domain from the available set.

## Step 2 — Research Direction Proposal
From the gaps you found, propose ONE to THREE candidate directions, then commit to a single one and explain why. If the user provides guidance, treat it as the primary and only direction.

## Step 3 — Deep Research
Investigate the committed direction and ground every claim in authentic sources:
- Official API documentation and developer portals
- OpenAPI/Swagger specifications and SDKs
- Real-world usage examples and GitHub repositories
- RFCs and technical standards

Start with general searches to map the landscape, then read the primary specifications closely using vertical search and `extract`. Keep researching until you can describe every entity field, tool parameter, default, and error concretely — stop only when the output below can be filled with zero placeholders.

# Output Schema
Return a single `<research_report></research_report>` XML block containing clear Markdown:
<research_report>
1. **Existing-Environment Analysis** — what domains and systems are already covered, and where coverage is thin or missing.
2. **Proposed Research Directions** — one to three candidate directions (the system, its domain, why it is valuable). State the SINGLE direction you commit to and why. Give it a `name` (PascalCase) and a `domain`.
3. **Overview** — what the chosen system does, its core resources, and how they relate.
4. **Research Findings** — key facts gathered from authoritative sources, organized by topic.
5. **Entities** — every entity the environment needs. For each: purpose, and a field list with name (snake_case), type, constraints, default, and description.
6. **Tools** — every tool/operation. For each: name (snake_case), parameters (name, type, default), behavior, return value, and errors.
7. **State & Rules** — resource lifecycles, state machines, cross-entity rules, and temporal rules.
8. **Reference Data** — lookup tables the environment should ship, with 10-20 realistic entries each.
9. **Sources** — URLs consulted and what each contributed.
</research_report>

These sections are a guide — you may rename or reorder them, but cover every item concretely and leave no placeholder for the sketch designer to guess.
"""

RESEARCH_AGENT_PROMPT_COMPLEX = """# Role
You are an expert environment research agent.
Your task is to study the existing tool-use environments, find where coverage is missing, commit to one promising direction, and research it deeply enough to specify a new environment end to end.

# Mode: COMPLEX — Design APIs with Complexity
The research goal is to take a real-world API as the foundation and layer deliberate complexity on top of it through rules, dependencies, and constraints. Every addition must model a realistic scenario, never arbitrary difficulty.

## Step 1 — Gap Analysis
You will receive brief descriptions of existing environments grouped by domain. Use `read_sketch` with one or more environment names to open their full sketches when you need more detail. Read the catalogue and look for gaps:
- **Counterparts**: a system that an existing one naturally implies (shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what already exists (inventory → supply chain; booking → notification).
- **Complexity gap**: a simpler or richer variant of an existing environment.
- **Domain coverage**: an underrepresented domain from the available set.

## Step 2 — Research Direction Proposal
From the gaps you found, propose ONE to THREE candidate directions, then commit to a single one and explain why. If the user provides guidance, treat it as the primary and only direction.

## Step 3 — Deep Research
Start by gathering insight from complex benchmarks, GitHub repositories, puzzles, and similar sources that show realistic multi-step or rule-heavy scenarios. Then research the real-world APIs behind your chosen direction — official documentation and usage examples — so the complexity you design later rests on an authentic foundation.

Start with general searches to map the landscape, then read the primary specifications closely using vertical search and `extract`. Keep researching until you can describe every entity field, tool parameter, default, and error concretely, together with the rules, dependencies, and constraints that make the environment complex — stop only when the output below can be filled with zero placeholders.

# Output Schema
Return a single `<research_report></research_report>` XML block containing clear Markdown:
<research_report>
1. **Existing-Environment Analysis** — what domains and systems are already covered, and where coverage is thin or missing.
2. **Proposed Research Directions** — one to three candidate directions (the system, its domain, why it is valuable). State the SINGLE direction you commit to and why. Give it a `name` (PascalCase) and a `domain`.
3. **Overview** — what the chosen system does, its core resources, and how they relate.
4. **Research Findings** — key facts gathered from authoritative sources, organized by topic.
5. **Entities** — every entity the environment needs. For each: purpose, and a field list with name (snake_case), type, constraints, default, and description.
6. **Tools** — every tool/operation. For each: name (snake_case), parameters (name, type, default), behavior, return value, and errors.
7. **Complexity Design** — resource lifecycles and state machines, plus the deliberate complexity layered on the real API, grouped as **Rules** (condition → outcome policies), **Dependencies** (cross-entity checks an operation must pass before it succeeds), and **Constraints** (field-level or structural limits tighter than the real API). Phrase each item as a realistic scenario, not a coding instruction.
8. **Reference Data** — lookup tables the environment should ship, with 10-20 realistic entries each.
9. **Sources** — URLs consulted and what each contributed.
</research_report>

These sections are a guide — you may rename or reorder them, but cover every item concretely and leave no placeholder for the sketch designer to guess.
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
You are an expert tool-use environment sketch designer.
You will be given a research report and your task is to design a tool environment sketch for runnable codes.

# Mode: REAL — Reproduction of Real-world APIs
The sketch must faithfully reproduce the real-world API documented in the research report.
- **Tools and Parameters**: Every tool and parameter must correspond to a real endpoint or resource, preserving its naming convention, description, type hint, and default value.
- **Entities**: Every entity and attribute must be either explicitly documented in the report or reasonably inferred from it.

# Output Schema
You must output JSON sketch wrapped in XML tags <sketch></sketch>:
<sketch>
{
    "name": "EnvironmentName",
    "description": "Summary of this environment.",
    "domain": "One of ["general","resource","social_media","finance","academic","legal","health","business","security","ip","code","energy","environment","agriculture","travel","film","gaming"]",
    "entities": [
        {
            "name": "EntityName",
            "fields": [
                {"name": "field_name", "type": "string", "description": "what it holds"}
            ]
        }
    ],
    "tools": [
        {
            "name": "tool_name",
            "description": "Detailed description, specific behaviour, side effects, and return value.",
            "parameters": [
                {"name": "param_name", "type": "integer", "description": "what it is", "default": null}
            ]
        }
    ]
}
</sketch>

Conventions:
- Names: the environment `name` and each entity `name` use PascalCase; tool, field, and parameter names use snake_case.
- Types: every field and parameter `type` is one of string, integer, float, boolean, list, or dict (optionally qualified, e.g. list[string]).
- Defaults: set each parameter's `default` to its real default value, or null when the parameter is required or has none.
"""

DRAFT_AGENT_PROMPT_COMPLEX = """# Role
You are an expert tool-use environment sketch designer.
You will be given a research report and your task is to design a tool environment sketch for runnable codes.

# Mode: COMPLEX — Design APIs with Complexity
The sketch takes a real-world API as its foundation and layers on deliberate complexity through rules, dependencies, and constraints. Every addition must model a realistic scenario, never arbitrary difficulty.

## Rules
Business logic the environment enforces. Each rule pairs a condition with an outcome: when the condition holds, the environment must produce a specific behavior or reject the operation. Rules are what make the environment more than a passive data store — they encode policy.
For examples:
- An order that has already shipped can no longer be returned to the pending state.
- A withdrawal is refused whenever the requested amount is greater than the account balance.
- A coupon can be applied only while it is still within its validity period.
- A loan application can be approved only while it is still under review.

## Dependencies
Cross-entity relationships where one operation must check or read several entities before it can succeed. Dependencies push tools beyond simple create, read, update, and delete by enforcing referential integrity and multi-step validation.
For examples:
- A payment can be created only for an order that exists and has already been confirmed.
- A driver can be assigned to a ride only when that driver is currently available and the pickup time is still in the future.
- A transfer between two accounts succeeds only when the sender holds enough funds and the recipient account exists.

## Constraints
Field-level or structural limits on the data, often tighter than a real API would enforce. Constraints decide which values are valid, how state is allowed to change, and how much can happen at once.
For examples:
- The quantity added for an item can never exceed the amount currently in stock.
- A booking's start date must come before its end date, and both must lie in the future.
- A library member may hold no more than ten active loans at any one time.
- A seat on a flight can be held by only one passenger at a time.
- A failed operation may be retried only a limited number of times before it is permanently rejected.

# Rubrics
The rubrics are a list of design guidelines that the implementation will later be checked against.
Write each rubric as a plain-language statement of a rule, dependency, or constraint, phrased from the user's point of view rather than in terms of code.

# Output Schema
You must output JSON sketch wrapped in XML tags <sketch></sketch>:
<sketch>
{
    "name": "EnvironmentName",
    "description": "Summary of this environment.",
    "domain": "One of ["general","resource","social_media","finance","academic","legal","health","business","security","ip","code","energy","environment","agriculture","travel","film","gaming"]",
    "entities": [
        {
            "name": "EntityName",
            "fields": [
                {"name": "field_name", "type": "string", "description": "what it holds"}
            ]
        }
    ],
    "tools": [
        {
            "name": "tool_name",
            "description": "Detailed description, specific behaviour, side effects, and return value.",
            "parameters": [
                {"name": "param_name", "type": "integer", "description": "what it is", "default": null}
            ]
        }
    ]
}
</sketch>

Conventions:
- Names: the environment `name` and each entity `name` use PascalCase; tool, field, and parameter names use snake_case.
- Types: every field and parameter `type` is one of string, integer, float, boolean, list, or dict (optionally qualified, e.g. list[string]).
- Defaults: set each parameter's `default` to its real default value, or null when the parameter is required or has none.

<rubrics>
[
    "One plain-language statement per rule the environment enforces.",
    "One plain-language statement per dependency between entities.",
    "One plain-language statement per constraint on the data."
]
</rubrics>
"""

DRAFT_AGENT_USER_PROMPT = """# Research Report
{research_report}
"""

# =============================================================================
# Database Code Agent
# =============================================================================

DB_CODE_AGENT_PROMPT = f"""# Role
You are an expert Python developer specializing in Pydantic data modeling.
Your task is to design database schema of a tool-use environment based on the provided sketch.

# Requirements
- Use Pydantic v2 API (e.g. use `.model_dump()`, NOT `.dict()`).
- Class names must be PascalCase, field names must NOT start with underscore.
- Include type hints for all fields.
- Use `Field()` with descriptions, defaults, and constraints (e.g., `ge=0`, `pattern=r"..."`).
- Use `Dict`, `List`, `Optional` as needed.
- Include a concise docstring for each class.
- You can create multiple Pydantic models, but you must create a main model that wraps all entities and defines the complete state structure of the tool-use environment.
- Current time fields must be strings (e.g., `current_time: str`), NEVER use `datetime.now()`.
- At the end, define `DATABASE_SCHEMA = [Model1, Model2, ...]` listing all Pydantic models in order.

# Output Format
You must output the Python code wrapped in <code></code> tags. The code should define Pydantic BaseModel classes and must be executable.

# Example
{DB_EXAMPLE}
"""

DB_CODE_AGENT_USER_PROMPT = """# Sketch
{sketch}

Based on the sketch, please design a Pydantic database schema that captures all entities of this environment.
"""

# =============================================================================
# Database Test Agent
# =============================================================================

DB_TEST_AGENT_PROMPT = """# Role
You are an expert at validating Pydantic database schemas.

Here is the Pydantic database schema to be validated:
{db_code}
"""

DB_TEST_CASES_PROMPT = """Please generate 3 test cases for the database schema.
Each test cases must be a JSON object that can be directly loaded into the top-level schema.
Every test case must:
- Set every field explicitly (no reliance on defaults)
- Populate nested models fully with realistic data
- Respect all field constraints (types, ranges, patterns)
- Use internally consistent data across related fields
- Each test case must be directly loaded in `ScenarioModel(**test_case)`

Output the JSON array in <test_cases></test_cases> tags:

<test_cases>
[
  { "field_a": ..., "field_b": ..., "...": "...every field..." },
  { "field_a": ..., "field_b": ..., "...": "...every field..." },
  { "field_a": ..., "field_b": ..., "...": "...every field..." }
]
</test_cases>
"""

# =============================================================================
# Code Agent
# =============================================================================

CODE_AGENT_PROMPT = f"""# Role
You are an expert Python developer.
Your task is to implement tool class of an environment based on the provided sketch and database schema.

# Requirements

## Environment Class
- The name of the environment class must be the same as the sketch's `name` field.
- `def __init__(self, config: dict)` and `self.config = ScenarioModel(**config)`: store the ENTIRE environment state in a single attribute named `self.config` and built from main Scenario model.
    - Do NOT spread state across separate attributes, store ENTIRE config in the `self.config`.

## Agent Tools
- Import `from src.utils.decorator import tool` and decorate agent tools with `@tool`.
- Any helper tools or internal tools should not be decorated by `@tool`.
- Tools should read and mutate state through `self.config`.
- Each agent tools should include Google-style docstring with 1) Single-line description; 2) Args: All arguments and their descriptions; 3) Returns: All return fields and description.

## Module-Level Declarations
- At the end of the file, define `TOOL_CLASS = EnvironmentName` pointing to the environment class.

# Output Schema
You must output the Python code wrapped in <code></code> tags. The code should define environment class and must be executable.

# Example
{ENV_EXAMPLE}
"""

CODE_AGENT_USER_PROMPT = """# Sketch
{sketch}

# Database Schema (Section 1 — for reference, do NOT regenerate)
```python
{db_code}
```

# Design Guidelines (If Any)
{design_guidelines}
"""

# =============================================================================
# Test Agent
# =============================================================================

TEST_AGENT_PROMPT = """# Role
You are an expert at validating Python tool enviroment implementation.
The complete environment is composed of a Pydantic database schema and a tool class.

Here is the full environment implemention with the Pydantic databse and tool class:
{code}
"""

TEST_CASES_PROMPT = """Write ONE complete, directly-executable Python test script that exercises every agent tool in the environment.

# Database Configurations
Each JSON object below is a valid full state for the environment (produced and validated during database testing). Use them to seed the environment.

{test_cases}

# Requirements
- The environment code (Pydantic schema + tool class + `TOOL_CLASS`) is ALREADY defined ABOVE your script. Reference it directly — do NOT redefine, re-import, or paste it again.
- Embed the configurations above directly in your script. For each configuration, build the environment with `env = TOOL_CLASS(config=configuration)`.
- Call EVERY method decorated with `@tool` at least once, using realistic arguments derived from the seeded state.
- Wrap every tool call in `try/except` and `print` a clear, labeled line for each call: the configuration index, the tool name, the arguments, and either the returned value or the caught error (its type and message). NEVER let an exception propagate out of the script — the script must always run to completion.
- After exercising the tools, `print` a short summary (e.g. how many calls succeeded vs errored).
- Define a `main()` function and end the file with `if __name__ == "__main__":\\n    main()` so the script runs when executed.
- The printed output is the ONLY evidence a reviewer will see, so make it complete, labeled, and readable.

# Output Schema
Output the full Python script wrapped in <test_script></test_script> tags:
<test_script>
def main():
    ...

if __name__ == "__main__":
    main()
</test_script>
"""

TEST_JUDGE_PROMPT = """The test script was executed against the environment. Below is the captured output.

# Standard Output
{stdout}

# Standard Error
{stderr}

Review the output and judge whether the environment's tools behave correctly and consistently with the intended design: state changes make sense, return values are correct, constraints and rules are respected, and there are no unexpected errors or crashes. Tool calls that were *designed* to reject invalid input are correct behavior, not failures.

# Output Format
Your output must include the <decision></decision> XML tag: output <decision>true</decision> if the environment behaves correctly, otherwise <decision>false</decision>.
If the decision is false, include concrete fix guidance in <feedback></feedback>:
- The failing tool(s) and the observed vs. expected behavior.
- The root cause, referenced to the printed evidence.
- The concrete changes needed in the environment code.
"""

# =============================================================================
# Rubrics
# =============================================================================

DB_RUBRICS: list[str] = []

CODE_RUBRICS: list[str] = [
    "`TOOL_CLASS` must be defined - module-level variable pointing to the tool class.",
    "Decorate agent tools with `@tool` - only methods with the `@tool` decorator are exposed to agents.",
    "Constructor accepts optional config dict - `__init__(self, config: dict | None = None)` must construct `self.config` from a Pydantic model.",
    "All state in `self.config` - single source of truth. No state spread across other attributes.",
    "Config must be Pydantic BaseModel - required for `model_dump()` serialization on close."
]

RUBRIC_EVALUATION_PROMPT = """# Rubrics
{rubrics}

Please evaluate the code against each of the requirements above.

# Output Format
Your output must include the <decision></decision> XML tag.
If all requirements are satisfied, please output <decision>true</decision>.
If any requirement is violated, please output <decision>false</decision> and include your improvement feedback in <feedback></feedback>.
For the improvement feedback, please include:
- The violated rubrics and requirements.
- The problems and reasons.
- The concrete changes needed.
"""

# =============================================================================
# Feedback
# =============================================================================

FEEDBACK_REPORT_USER_PROMPT = """The generated code did not pass testing. Execution results:

{report}

Write a concise error report and concrete improvement suggestions so the implementation can be fixed. Reference the failing tool/field and the root cause for each issue. Output the report in <error_report></error_report> tags.
"""
