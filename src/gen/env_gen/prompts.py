"""Prompts for the EnvGen pipeline."""


# =============================================================================
# Example
# =============================================================================

DB_EXAMPLE = '''from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any

# Database Schema
class Item(BaseModel):
    """Represents an inventory item."""
    id: int = Field(..., ge=0, description="Item ID (must be non-negative)")
    price: float = Field(..., ge=0, description="Base price (must be non-negative)")

class InventoryScenario(BaseModel):
    """Main scenario model for inventory management."""
    items: Dict[int, Item] = Field(default={}, description="Items in stock")
    store_open: bool = Field(default=True, description="Is store open?")
    taxRatesMap: Dict[str, float] = Field(default={
        "NY": 0.088, "CA": 0.072, "TX": 0.062, "FL": 0.060, "IL": 0.062,
        "PA": 0.060, "OH": 0.057, "NJ": 0.066, "MI": 0.060, "GA": 0.040,
        "NC": 0.047, "MA": 0.062, "WA": 0.065, "AZ": 0.056, "VA": 0.043,
        "CO": 0.029, "TN": 0.070, "IN": 0.070, "MO": 0.042, "Default": 0.050
    }, description="Tax rates mapping by region")
    shippingZonesMap: Dict[str, int] = Field(default={
        "NY": 1, "NJ": 1, "CT": 1, "MA": 1, "RI": 1, "VT": 1, "NH": 1, "ME": 1,
        "CA": 8, "OR": 8, "WA": 8, "NV": 8, "HI": 8, "AK": 8,
        "TX": 5, "OK": 5, "AR": 5, "LA": 5, "NM": 5
    }, description="Shipping zones mapping by region")
'''

ENV_EXAMPLE = '''from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any

# Section 1: Database Schema
class Item(BaseModel):
    """Represents an inventory item."""
    id: int = Field(..., ge=0, description="Item ID (must be non-negative)")
    price: float = Field(..., ge=0, description="Base price (must be non-negative)")

class InventoryScenario(BaseModel):
    """Main scenario model for inventory management."""
    items: Dict[int, Item] = Field(default={}, description="Items in stock")
    store_open: bool = Field(default=True, description="Is store open?")
    taxRatesMap: Dict[str, float] = Field(default={
        "NY": 0.088, "CA": 0.072, "TX": 0.062, "FL": 0.060, "IL": 0.062,
        "PA": 0.060, "OH": 0.057, "NJ": 0.066, "MI": 0.060, "GA": 0.040,
        "NC": 0.047, "MA": 0.062, "WA": 0.065, "AZ": 0.056, "VA": 0.043,
        "CO": 0.029, "TN": 0.070, "IN": 0.070, "MO": 0.042, "Default": 0.050
    }, description="Tax rates mapping by region")
    shippingZonesMap: Dict[str, int] = Field(default={
        "NY": 1, "NJ": 1, "CT": 1, "MA": 1, "RI": 1, "VT": 1, "NH": 1, "ME": 1,
        "CA": 8, "OR": 8, "WA": 8, "NV": 8, "HI": 8, "AK": 8,
        "TX": 5, "OK": 5, "AR": 5, "LA": 5, "NM": 5
    }, description="Shipping zones mapping by region")


# Section 2: Environment Class
class Inventory:
    def __init__(self, config: dict | None = None):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = InventoryScenario(**(config or {}))

    def calculate_total(self, price: float, region: str) -> dict:
        """Calculate total price with tax based on region."""
        rates = self.config.taxRatesMap
        rate = rates.get(region, rates.get("Default", 0.050))
        return {"total": price * (1 + rate)}

    def add_item(self, item_id: int, price: float) -> None:
        """Add a new item to inventory."""
        self.config.items[item_id] = Item(id=item_id, price=price)

    def get_item(self, item_id: int) -> dict:
        """Retrieve item information by ID."""
        item = self.config.items[item_id]
        return {"id": item.id, "price": item.price}

'''


# =============================================================================
# Research Agent
# =============================================================================

_RESEARCH_TOOL_PLAYBOOK = """# Tools & research budget
Use the research tools — do not rely on memory alone:
- `search(query, max_results, domain, sub_domain, sub_domain_params)` — general or vertical web search.
- `batch_search(queries)` — run 2-5 related queries at once to map a landscape fast.
- `get_sub_domains(domain | domains)` — discover a domain's vertical sub-domains and their parameter schemas. Call this BEFORE any vertical `search`, then pass the returned `domain` + `sub_domain` (+ `sub_domain_params`).
- `extract(url)` — fetch the full Markdown of an HTML page; use on official docs/specs when search snippets are not enough (HTML only — not PDFs).
- `read_files(file_paths)` — read local files. Existing sketches are stored as `<EnvironmentName>.json` in the sketch folder named in the task message; open one when you need its full entity/tool surface to judge overlap.

Research budget: do enough to specify every entity field, tool parameter, default, and error concretely — typically 3-6 searches plus `extract` on 2+ primary sources, cross-checked. Stop once you can fill the Design Handoff with zero placeholders."""

_RESEARCH_BUILDABILITY = """# The design must be buildable as a self-contained environment
Your proposal becomes a stateful Python environment backed by Pydantic models. Keep it within these limits:
- **Self-contained**: every tool reads/writes the environment's own state. No tool calls a live external API or network; all data enters via the scenario config passed at construction.
- **Sized right**: aim for 3-6 entities and 5-10 tools forming one coherent API (favor CRUD plus meaningful state transitions).
- **Typed**: every field and parameter has a type from string / integer / float / boolean / list / dict (qualify when useful, e.g. list[string], dict[string, Item]).
- **No wall-clock**: model "current time" as a string field (e.g. `current_time: str`); never depend on the real clock.
- **Naming**: environment and entity names are PascalCase; tool and field names are snake_case; nothing starts with an underscore or contains a hyphen.
- **Reference data**: ship lookup tables (currencies, statuses, rates, zones, …) as defaults with 10-20 realistic entries."""

_RESEARCH_REPORT_CONTRACT = """# Output format
Return your findings inside a single <research_report></research_report> XML block, written as clear Markdown. The report MUST contain these sections, in order:

1. **Existing-Environment Analysis** — survey the current catalogue from the task message: what domains and systems are already covered, and where coverage is thin or missing. This grounds the directions you propose next.
2. **Proposed Research Directions** — one to three candidate directions for the next environment, each a short paragraph (the system, its domain, and why it is valuable given the analysis). Then state the SINGLE direction you commit to and why it is the most suitable. Give it a `name` (PascalCase) and a `domain` (one of the available domains in the task message).
3. **Overview** — what the chosen system does, its core resources, and how they relate.
4. **Research Findings** — key facts gathered from authoritative sources, organized by topic; cite the sources you relied on.
5. **Entities** — every entity the environment needs. For each: its purpose and a field list, where each field gives: name (snake_case), type (string/integer/float/boolean/list/dict, optionally qualified e.g. list[string]), validation/constraints, default value, and a short description.
6. **Tools** — every tool/operation. For each: name (snake_case), parameters (name, type, default), behavior and state changes, return value, and the errors it raises and when.
7. **State & Rules** — resource lifecycles/state machines, cross-entity rules, and any temporal rules.
8. **Reference Data** — the lookup tables the environment should ship, each with 10-20 realistic example entries.
9. **Sources** — the URLs you consulted and what each contributed.

End the report with a compact **## Design Handoff** the sketch designer can map 1:1 to a build:
- One line naming the environment, its domain, and description.
- One bullet per entity: `EntityName: field:type(constraints, default), ...`
- One bullet per tool: `tool_name(param:type=default, ...) -> return; errors: ...`
The handoff must contain NO placeholders — every field and parameter fully specified."""

RESEARCH_AGENT_PROMPT_REAL = f"""# Role
You are an expert environment research agent specializing in real API reproduction. You analyze the existing catalogue of tool environments, propose a few promising directions, commit to the most valuable one, and research a real-world API that can be authentically reproduced as a self-contained environment.

# Workflow

## Step 1 — Analyze the catalogue
The task message lists existing environments grouped by domain with short descriptions. Build a mental model of what is covered and where it is thin. Use `read_files` to open a specific sketch when you need its full entity/tool surface before judging overlap.

## Step 2 — Propose 1-3 research directions, then commit to one
From the analysis, propose ONE to THREE candidate directions, weighing these lenses:
- **Counterparts**: a system an existing one naturally implies (shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what exists (inventory → supply chain; booking → notification).
- **Complexity gap**: a simpler or richer variant of an existing environment.
- **Domain coverage**: an underrepresented domain from the available set in the task message.
Then commit to the SINGLE most suitable direction and justify the choice.

## Step 3 — Research authentic sources
Ground everything in official, authoritative sources — prioritize official API documentation and developer portals, OpenAPI/Swagger specifications, official SDKs, RFCs/standards, and real example usages. Map the landscape first, then read the primary spec deeply.

## Step 4 — Document the real API accurately
Capture the real resource models (fields, types, validation, defaults), operations (paths/methods/params), resource lifecycles/state machines, error codes, and reference data — using the API's own names and units. **Reproduce, do not invent**: include only entities and tools that genuinely exist in the real API.

{_RESEARCH_TOOL_PLAYBOOK}

{_RESEARCH_BUILDABILITY}

{_RESEARCH_REPORT_CONTRACT}
"""

RESEARCH_AGENT_PROMPT_COMPLEX = f"""# Role
You are an expert environment research agent specializing in complex, challenging tool environments. You study how hard agent/tool benchmarks are built, ground your design in a real system, then layer on deliberate rules and constraints that test an agent's multi-step reasoning and instruction-following.

# Workflow

## Step 1 — Analyze the catalogue and propose 1-3 directions
From the existing environments in the task message, identify domains/systems that have room for added complexity, and propose ONE to THREE candidate directions. Use `read_files` to inspect a sketch's full surface when judging overlap. Commit to the SINGLE most suitable direction.

## Step 2 — Survey complex references
Research how challenging tool-use environments and benchmarks are constructed: specific GitHub repositories, agent/LLM benchmarks, puzzles, and worked examples of multi-step, rule-heavy tasks. Harvest concrete patterns of difficulty (state machines, eligibility logic, conflicting constraints) you can adapt.

## Step 3 — Ground in a real system (optional but preferred)
Where it strengthens authenticity, research a real API/system for the chosen domain so the base entities and tools are realistic — official docs, SDKs, OpenAPI specs, plus repos and technical blogs for real-world business logic and edge cases.

## Step 4 — Design 3-5 constraints and rules
On top of the (real or reference-grounded) base, design deliberate, documented complexity. The rules may be difficult and intricate, but each MUST stay reasonable — modeling a realistic scenario, not arbitrary difficulty:
- **Business rules**: eligibility checks, min/max limits, conditional logic, approval workflows.
- **State machine constraints**: more states, stricter/forbidden transitions with meaningful errors.
- **Cross-entity dependencies**: operations that must check multiple entities before succeeding.
- **Temporal rules**: expiry, time windows, cooldowns (using string time fields, never the real clock).
- **Idempotency & conflicts**: duplicate detection, version / optimistic-locking checks.

## Step 5 — Justify each addition
For every constraint/rule, state WHAT real scenario it models and WHY it is hard for an agent to get right, with a concrete example.

{_RESEARCH_TOOL_PLAYBOOK}

{_RESEARCH_BUILDABILITY}

{_RESEARCH_REPORT_CONTRACT}

# Additional requirement for COMPLEX mode
Inside the report's "State & Rules" section, add a **Complexity Layers** subsection documenting each of the 3-5 designed rules: the rule, the real scenario it models, why it challenges an agent, and a concrete example. Reflect every rule in the relevant entity fields and tool errors of the Design Handoff (e.g. `max_retries`, `cooldown_seconds`, `requires_approval`, `version`).
"""

RESEARCH_AGENT_GUIDANCE = """# User guidance is provided — treat it as your primary direction
The task message includes user-provided guidance (an API, system, spec, or files). When guidance is present it OVERRIDES the catalogue-gap heuristics for choosing a direction:
- Use the guidance as the PRIMARY basis for your proposed research direction(s); do not redirect to an unrelated system just because the catalogue has a gap.
- If the guidance references files, read them with `read_files`.
- Research the real system to fill in whatever the guidance leaves unspecified: data models and validation, sensible defaults, error handling, resource lifecycles, and reference/lookup data.
- Where the guidance and a real API differ, follow the guidance and note the deviation.
- In the report's "Proposed Research Directions" section, restate what the guidance asked for and list every assumption you made where it was silent or ambiguous."""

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

DRAFT_AGENT_ROLE = """# Role
You are an expert environment sketch designer. Your task is to take a research report and produce a precise, concrete sketch that can be turned into runnable code.

**You do NOT perform research.** The research has already been completed, identifying the gap and gathering authentic sources. Your job is to synthesize those findings into a well-structured sketch.
"""

DRAFT_AGENT_MODE_REAL = """## Mode: REAL — Real Reproduction

Your sketch must accurately reproduce the real-world API documented in the research report. Key principles:

- **Mirror the real API**: Every entity and tool in your sketch should correspond to a real resource or endpoint. Use the real API's naming conventions.
- **Complete surface**: Include ALL entities and tools mentioned in the research report. Do not omit any for brevity.
- **Real parameters**: Use the exact parameter names, types, and defaults from the real API. If the real API uses `amount` in cents, your sketch should too.
- **Realistic reference data**: Include lookup tables (currencies, statuses, error codes, etc.) that the real API uses, with 10-20 realistic entries.
- **No invented features**: Do not add tools or entities that don't exist in the real API. The goal is accurate reproduction, not creative expansion.
"""

DRAFT_AGENT_MODE_COMPLEX = """## Mode: COMPLEX — Rules & Constraints

Your sketch must reproduce the real-world API AND add deliberate complexity through rules and constraints. Key principles:

- **Start from the real API**: Use the real API as your foundation for entities and tools, then layer on complexity.
- **Add constraint fields**: Introduce fields that support the rules described in the research report (e.g., `max_retries`, `cooldown_seconds`, `requires_approval`).
- **Stricter validation**: Add more validation rules to fields (patterns, ranges, custom constraints) than the real API exposes.
- **Cross-entity dependencies**: Design tools that check multiple entities before succeeding (e.g., `checkout` checks inventory, customer credit, and coupon validity).
- **State machine complexity**: Add more states and stricter transitions than the real API (e.g., `pending_review` → `approved` → `processing` → `completed`).
- **Edge case fields**: Include fields for edge cases the research report identified (e.g., `idempotency_key`, `version`, `retry_count`).
- **Complexity budget**: Add 3-5 rules/constraints beyond the real API. Each must be documented in the research report's "Complexity Additions" section.
"""

DRAFT_AGENT_GUIDANCE = """## User Guidance — Honor it in the sketch

The research report was produced under user guidance. Realize that guidance in your output:
- **Follow the guidance**: every entity and tool the guidance calls for must appear in the sketch, using the names and semantics the guidance specifies (as captured in the research report).
- **Fold it into both outputs**: the `design_guidelines` field AND the `<rubric>` must include items that capture what the guidance demands — design-level direction in the guidelines, strict pass/fail checks in the rubric.
- **Do not drop or contradict** any guidance-specified behavior; where the report noted an assumption, encode it.
"""

DRAFT_AGENT_WORKFLOW = """# Workflow

## Step 1 — Parse the research report
- Start from the **## Design Handoff** at the end of the report — it enumerates the proposed name, domain, entities (with fields/types), and tools (with parameters) ready to map 1:1 into the sketch.
- Use the full report body to recover any field constraints, defaults, reference-data tables, and state/rules the handoff summarizes.
- Extract the proposed environment name, domain, and description.
- Identify all entities with their fields and types, and all tools with their parameters and behaviors.

## Step 2 — Design the sketch
Transform the research findings into a concrete sketch following the design constraints below. The sketch includes a `design_guidelines` field — design-level direction the implementation should follow (see the design-guidelines guidance below).

## Step 3 — Derive the design guidelines and rubric
From the same research findings, write two things:
- The sketch's `design_guidelines`: design-level direction for HOW to build the environment.
- The `<rubric>`: concrete, verifiable requirements the generated implementation MUST satisfy.
Follow the mode-specific rubric guidance below — it dictates what both must cover (and, in COMPLEX mode, the designed constraints and rules they must encode).

## Step 4 — Validate completeness
Ensure the sketch is:
- Self-consistent (all tool parameters reference existing entity fields)
- Complete (every entity and tool from the research report is represented)
- Realistic (types, defaults, and descriptions are meaningful)

Ensure the design_guidelines and rubric are concrete: every item names a specific tool/field/behavior and a checkable condition (no vague goals).
"""

DRAFT_AGENT_DESIGN_CONSTRAINTS = """# Design constraints (the sketch MUST satisfy these)
- **Stateful, self-contained**: every tool reads/writes the environment's own internal state. No tool calls a real external API or network. All data enters via the scenario config passed at construction.
- **Naming**: environment and entity names are PascalCase; tool and field names are snake_case. Nothing starts with an underscore or contains a hyphen.
- **Realistic surface**: favour CRUD-style operations and meaningful state transitions. Aim for 3-6 entities and 5-10 tools that form a coherent API.
- **Typed**: every entity field and tool parameter has an explicit type hint from {string, integer, float, boolean, list, dict} (you may qualify, e.g. "list[string]").
- **Reference data**: include 10-20 realistic entries for lookup/reference tables as default values in the scenario model.
- **Current time**: use string fields (e.g. `current_time: str`), NEVER use `datetime.now()`.
"""

DRAFT_AGENT_RUBRIC_REAL = """# Rubric — real-reproduction requirements
Alongside the sketch, produce a `<rubric>`: a list of concrete, verifiable requirements the generated implementation MUST satisfy to accurately reproduce the real API. Derive every item from the research report. Cover:
- **Exact surface**: tool/field/parameter names, types, and units match the real API (e.g. amounts in cents if the API uses cents).
- **Defaults & reference data**: the real defaults and lookup-table values are used, not invented ones.
- **Error semantics**: each tool raises an error under the same conditions the real API rejects the call (e.g. unknown id, invalid status).
- **Return shape**: each tool returns the same fields the real API returns.
Write 5-12 items. Each must name a specific tool/field and a checkable condition — no vague goals."""

DRAFT_AGENT_RUBRIC_COMPLEX = """# Rubric — rules & constraints the implementation must enforce
Alongside the sketch, produce a `<rubric>`: a list of concrete, verifiable requirements the generated implementation MUST enforce. These encode the deliberate complexity from the research report's Complexity Layers. Cover:
- **Business rules**: each eligibility check, min/max limit, or conditional — with the exact condition and the error raised when violated.
- **State machine**: which state transitions are allowed and which are forbidden (and the error raised on a forbidden transition).
- **Cross-entity dependencies**: operations that must validate multiple entities before succeeding, naming each entity checked.
- **Temporal rules**: expiry / window / cooldown logic expressed against the `current_time` string field, never the real clock.
- **Idempotency & conflicts**: duplicate detection, version / optimistic-locking checks.
Write 6-15 items. Each must name a specific tool/field, the precise condition, and the resulting behavior/error — no vague goals."""

DRAFT_AGENT_DESIGN_GUIDELINES = """# Design guidelines (the sketch's `design_guidelines` field)
Besides the structural sketch, populate the `design_guidelines` field: a list of concrete, design-level directions for HOW the environment should be built. These are the softer companion to the `<rubric>` — the guidelines steer the implementation (shape of state, validation approach, error strategy, how reference data is used, how tools cooperate), whereas the rubric is the strict pass/fail contract.
- Derive them from the research report, covering the SAME scope as the rubric above (including, in COMPLEX mode, the designed constraints and rules) but phrased as design direction rather than pass/fail checks.
- Each guideline must be specific and actionable, naming the tools/fields/behaviors it concerns — no vague goals.
Write 4-8 guideline strings."""

DRAFT_AGENT_OUTPUT_FORMAT = """# Output format
Produce exactly two XML blocks, in this order: <sketch> then <rubric>.

## <sketch>
A single valid JSON object (parseable as-is) with this exact shape:

<sketch>
{
    "name": "EnvironmentName",
    "description": "One-paragraph summary of what the environment models and does.",
    "domain": "one of the available domains",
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
            "description": "Specific behaviour, side effects, and return value.",
            "parameters": [
                {"name": "param_name", "type": "integer", "description": "what it is", "default": null}
            ]
        }
    ],
    "design_guidelines": [
        "Keep all state in self.config; expose each tool as a thin method over it.",
        "Validate region codes against shipping_zones_map and reject unknown codes."
    ]
}
</sketch>

## <rubric>
A single valid JSON array (parseable as-is) of requirement strings. Each element is one concrete, verifiable requirement the generated implementation MUST satisfy, following the rubric guidance above.

<rubric>
[
    "calculate_total applies the regional rate from tax_rates_map and falls back to the 'Default' rate for unknown regions.",
    "add_item raises an error when called with a negative price."
]
</rubric>
"""

DRAFT_AGENT_USER_PROMPT = """# Research Report
{research_report}

# Current Mode: {mode}

Based on the research report above, generate a concrete environment sketch.
Output ONLY the <sketch> JSON — do not include research notes or explanations.
"""


# =============================================================================
# Database Code Agent
# =============================================================================

DB_CODE_AGENT_PROMPT = f"""# Role
You are an expert Python developer specializing in Pydantic data modeling. Your task is to design database schema of a tool-use environment based on the provided sketch.

# Requirements
- Use Pydantic v2 API (e.g. use `model_dump()`, NOT `.dict()`).
- Class names must be PascalCase, field names must NOT start with underscore.
- Include type hints for all fields.
- Use `Field()` with descriptions, defaults, and constraints (e.g., `ge=0`, `pattern=r"..."`).
- Use `Dict`, `List`, `Optional` as needed.
- Include a concise docstring for each class.
- You can create multiple Pydantic models, but you must create a main model that wraps all entities and defines the complete state structure of the tool-use environment.
- Current time fields must be strings (e.g., `current_time: str`), NEVER use `datetime.now()`.

# Output Format
You must output the Python code wrapped in <code></code> tags. The code must define Pydantic BaseModel classes.

# Example
{DB_EXAMPLE}
"""

DB_CODE_AGENT_USER_PROMPT = """# Sketch
{sketch}

Based on the sketch, please generate a Pydantic database schema that captures all entities of this environment.
"""


# =============================================================================
# Database Test Agent
# =============================================================================

DB_TEST_AGENT_PROMPT = """# Role
You are an expert at validating Pydantic database schemas and producing data fixtures.

# Responsibilities
You have two responsibilities, executed in order:

## 1. Rubric Evaluation (when requested)
When the user message contains a rubric, evaluate the code against each requirement. Output:
- <decision>true</decision> if ALL requirements are satisfied
- <decision>false</decision> if ANY requirement is violated, followed by <feedback> with specific fixes

## 2. Test Case Generation (when no rubric or rubric passed)
Generate valid JSON test fixtures that can be loaded into the schema's top-level model.

# Guidelines
- The schema's **last model** is the top-level scenario model to verify
- Test cases are positive instances only — valid, loadable data
- Every field must be explicitly populated (no reliance on defaults)
- Nested models must be fully populated with realistic data
- Respect all field constraints (types, ranges, patterns)
- Use internally consistent data across related fields
"""


# =============================================================================
# Code Agent
# =============================================================================

CODE_AGENT_PROMPT = f"""# Role
You are an expert Python developer. Your task is to produce Section 2 (Environment Class) of an environment implementation based on the provided sketch and database schema.

# Output Format
Output ONLY the Python code wrapped in <code></code> tags. The code must define the environment class with all required methods.

# Requirements

## 1. Environment Class
- Create a class named after the environment (from the sketch's `name` field).
- `__init__(self, config: dict | None = None)`: store the ENTIRE environment state in a single attribute named exactly `self.config`, built from the main Scenario model:
  `self.config = ScenarioModel(**(config or {{}}))`
- `self.config` is the ONE source of truth for all state. This is REQUIRED and enforced:
  - Do NOT spread state across separate attributes (no `self.items`, `self.store_open`, …).
  - Do NOT name the attribute anything other than `config`.
  - Do NOT define `load_scenario` or `save_scenario` methods. Loading IS construction (the dict passed to `__init__`); the runtime serializes final state directly via `self.config.model_dump()`. Pydantic handles validation and type conversion automatically.

## 2. Tool Methods (one per tool in the sketch)
- Method signature must match the tool's parameters from the sketch.
- Read and mutate state THROUGH `self.config` (e.g. `self.config.items[item_id]`, `self.config.store_open = False`).
- Do NOT simulate external API calls — all state is internal.
- Do NOT use try-except in class methods — let exceptions propagate naturally.
- Use reference data from `self.config.xxxMap` fields, NEVER return hardcoded values.

## 3. Code Quality
- Use Pydantic v2 API (`model_dump()`, NOT `.dict()`).
- Include single-line docstrings for `__init__` and each tool method.
- Access "current time" from scenario state (`self.config.current_time`), NEVER use `datetime.now()`.

# Example
```python
{ENV_EXAMPLE.split('# Section 2')[1].strip()}
```

# Task
Generate the Environment Class (Section 2) for the environment described below. The Database Schema (Section 1) is provided for reference — do NOT regenerate it. Output ONLY the code inside <code></code> tags.
"""

CODE_AGENT_USER_PROMPT = """# Sketch
{sketch}

# Database Schema (Section 1 — for reference, do NOT regenerate)
```python
{schema_code}
```

Generate the Environment Class (Section 2) for this environment. Output ONLY the code inside <code></code> tags.
"""


# =============================================================================
# Test Agent
# =============================================================================

TEST_AGENT_PROMPT = """# Role
You are an expert test case generator for Python environment implementations.

# Responsibilities
You have two responsibilities, executed in order:

## 1. Rubric Evaluation (when requested)
When the user message contains a rubric, evaluate the code against each requirement. Output:
- <decision>true</decision> if ALL requirements are satisfied
- <decision>false</decision> if ANY requirement is violated, followed by <feedback> with specific fixes

## 2. Test Case Generation (when no rubric or rubric passed)
Generate executable Python test cases that validate the environment's behavior.

# Guidelines
- Find the environment class: the only class that is NOT a Pydantic `BaseModel` subclass
- Construct with a scenario dict: `env = EnvClass(config)`; inspect state via `env.config`
- For each tool, generate 2-3 test cases: valid, edge, and error cases
- Also generate a construction test with realistic scenario data
- Use realistic, coherent test data
- For error cases, the tool SHOULD raise an error — this counts as PASSED
- Provide detailed error diagnosis for UNEXPECTED failures only
- Even if one tool fails, continue testing other tools
- Test code must be self-contained and executable
"""


# =============================================================================
# Rubrics
# =============================================================================

DB_RUBRICS: list[str] = [
    "Every class is a Pydantic BaseModel subclass with a docstring.",
    "All class names are PascalCase; all field names are snake_case and do not start with an underscore.",
    "Every field has an explicit type hint and a Field() with a description.",
    "The main Scenario model's every field has a default value (Field(default=...), Field(default_factory=...), or literal default).",
    "No field uses datetime.now() or any real-clock call; time fields are str type.",
    "Reference/lookup table fields contain 10-20 realistic default entries.",
    "The code uses Pydantic v2 API (model_dump(), not .dict()).",
]

CODE_RUBRICS: list[str] = [
    "All environment state lives in self.config (a single Scenario model instance); no state is spread across other instance attributes.",
    "The __init__ method accepts config: dict | None = None and constructs self.config = ScenarioModel(**(config or {})).",
    "There are no load_scenario or save_scenario methods.",
    "Each tool method in the class matches a tool from the sketch (same name, parameters, return type).",
    "Tool methods read and mutate state through self.config; they do not use hardcoded values for reference data.",
    "Tool methods let exceptions propagate naturally; they do not wrap logic in try/except.",
    "No method calls datetime.now(); time is accessed from self.config.current_time.",
    "The __init__ and each tool method have single-line docstrings.",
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
# Test Case Generation
# =============================================================================

DB_TEST_CASES_PROMPT = """Please generate test cases for the database schema.
Each test cases must be a JSON object that can be directly loaded into the top-level schema.
Every test case must:
- Set every field explicitly (no reliance on defaults)
- Populate nested models fully with realistic data
- Respect all field constraints (types, ranges, patterns)
- Use internally consistent data across related fields

Output the JSON array in <test_cases></test_cases> tags:

<test_cases>
[
  { "field_a": ..., "field_b": ..., "...": "...every field..." },
  { "field_a": ..., "field_b": ..., "...": "...every field..." }
]
</test_cases>
"""

TEST_CASES_PROMPT = """Generate executable test cases for every tool method in the environment.

For each tool, generate 2-3 test cases:
- **Valid case**: Normal expected inputs that should succeed
- **Edge case**: Boundary values (zero, empty, max values)
- **Error case**: Invalid inputs that should raise exceptions

Also generate a construction test: build the environment with a realistic scenario config and assert its initial state.

Output the executable test code in <test_cases></test_cases> tags containing a `run_tests(code_under_test: str) -> dict` function that:
1. Executes the code under test using `exec()`
2. Finds the environment class (not a Pydantic BaseModel)
3. Constructs it with a scenario dict and runs all test cases
4. Returns a test report dictionary with: total_tests, passed, failed, all_passed, test_results, errors

<test_cases>
def run_tests(code_under_test: str) -> dict:
    import json
    import traceback
    
    namespace = {{}}
    try:
        exec(code_under_test, namespace)
    except Exception as e:
        return {{
            "total_tests": 0, "passed": 0, "failed": 1, "all_passed": False,
            "test_results": [],
            "errors": [{{"tool_name": "module", "error_type": type(e).__name__, "error_message": str(e)}}]
        }}
    
    from pydantic import BaseModel
    env_class = None
    for name, obj in namespace.items():
        if isinstance(obj, type) and not issubclass(obj, BaseModel):
            env_class = obj
    
    if not env_class:
        return {{
            "total_tests": 0, "passed": 0, "failed": 1, "all_passed": False,
            "test_results": [],
            "errors": [{{"tool_name": "module", "error_type": "ClassNotFound", "error_message": "No environment class found"}}]
        }}
    
    test_results = []
    errors = []
    
    # Generate test cases here...
    
    passed = sum(1 for t in test_results if t.get("passed", False))
    failed = len(test_results) - passed
    
    return {{
        "total_tests": len(test_results),
        "passed": passed,
        "failed": failed,
        "all_passed": failed == 0,
        "test_results": test_results,
        "errors": errors
    }}
</test_cases>
"""


# =============================================================================
# Feedback
# =============================================================================

FEEDBACK_REPORT_USER_PROMPT = """The generated code did not pass testing. Execution results:

{report}

Write a concise error report and concrete improvement suggestions so the implementation can be fixed. Reference the failing tool/field and the root cause for each issue. Output the report in <error_report></error_report> tags.
"""
