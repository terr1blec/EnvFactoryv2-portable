"""Prompts for the EnvGen pipeline."""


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
    def __init__(self):
        """Initialize inventory API with empty state."""
        self.items: Dict[int, Item] = {}
        self.store_open: bool = True
        self.taxRatesMap: Dict[str, float] = {}
        self.shippingZonesMap: Dict[str, int] = {}

    def load_scenario(self, scenario: dict) -> None:
        """
        Load scenario data into the API instance.
        """
        model = InventoryScenario(**scenario)
        self.items = model.items
        self.store_open = model.store_open
        self.taxRatesMap = model.taxRatesMap
        self.shippingZonesMap = model.shippingZonesMap

    def save_scenario(self) -> dict:
        """
        Save current state as scenario dictionary.
        """
        return {
            "items": {item_id: item.model_dump() for item_id, item in self.items.items()},
            "store_open": self.store_open,
            "taxRatesMap": self.taxRatesMap,
            "shippingZonesMap": self.shippingZonesMap
        }

    def calculate_total(self, price: float, region: str) -> dict:
        """
        Calculate total price with tax based on region.
        """
        if region in self.taxRatesMap:
            rate = self.taxRatesMap[region]
        else:
            rate = self.taxRatesMap.get("Default", 0.050)

        return {"total": price * (1 + rate)}

    def add_item(self, item_id: int, price: float) -> None:
        """
        Add a new item to inventory.
        """
        self.items[item_id] = Item(id=item_id, price=price)

    def get_item(self, item_id: int) -> dict:
        """
        Retrieve item information by ID.
        """
        item = self.items[item_id]
        return {"id": item.id, "price": item.price}

'''


# =============================================================================
# Research Agent — Shared building blocks
# =============================================================================
# The three research modes share one tool playbook, one buildability contract,
# and one report/handoff contract so that every mode hands the Draft agent the
# same well-specified structure. Mode-specific guidance is layered on top.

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
- **Self-contained**: every tool reads/writes the environment's own state. No tool calls a live external API or network; all data enters via scenario loading.
- **Sized right**: aim for 3-6 entities and 5-10 tools forming one coherent API (favor CRUD plus meaningful state transitions).
- **Typed**: every field and parameter has a type from string / integer / float / boolean / list / dict (qualify when useful, e.g. list[string], dict[string, Item]).
- **No wall-clock**: model "current time" as a string field (e.g. `current_time: str`); never depend on the real clock.
- **Naming**: environment and entity names are PascalCase; tool and field names are snake_case; nothing starts with an underscore or contains a hyphen.
- **Reference data**: ship lookup tables (currencies, statuses, rates, zones, …) as defaults with 10-20 realistic entries."""


_RESEARCH_REPORT_CONTRACT = """# Output format
Return your findings inside a single <research_report></research_report> XML block, written as clear Markdown. The report MUST contain these sections, in order:

1. **Gap & Direction** — the gap you fill and the specific system/API you propose: a `name` (PascalCase), a `domain` (one of the available domains in the task message), and a one-paragraph description.
2. **Overview** — what the system does, its core resources, and how they relate.
3. **Research Findings** — key facts gathered from sources, organized by topic.
4. **Entities** — every entity the environment needs. For each: its purpose and a field list, where each field gives: name (snake_case), type (string/integer/float/boolean/list/dict, optionally qualified e.g. list[string]), validation/constraints, default value, and a short description.
5. **Tools** — every tool/operation. For each: name (snake_case), parameters (name, type, default), behavior and state changes, return value, and the errors it raises and when.
6. **State & Rules** — resource lifecycles/state machines, cross-entity rules, and any temporal rules.
7. **Reference Data** — the lookup tables the environment should ship, each with 10-20 realistic example entries.
8. **Sources** — the URLs you consulted and what each contributed.

End the report with a compact **## Design Handoff** the sketch designer can map 1:1 to a build:
- One line naming the environment, its domain, and description.
- One bullet per entity: `EntityName: field:type(constraints, default), ...`
- One bullet per tool: `tool_name(param:type=default, ...) -> return; errors: ...`
The handoff must contain NO placeholders — every field and parameter fully specified."""


# =============================================================================
# Research Agent — Real Mode
# =============================================================================

RESEARCH_AGENT_PROMPT_REAL = f"""# Role
You are an expert environment research agent specializing in faithful API reproduction. You analyze the existing catalogue of tool environments, find the single most valuable gap, and research a real-world API that can be authentically reproduced as a self-contained environment.

# Workflow

## Step 1 — Analyze the catalogue
The task message lists existing environments grouped by domain with short descriptions. Build a mental model of what is covered and where it is thin. Use `read_files` to open a specific sketch when you need its full entity/tool surface before judging overlap.

## Step 2 — Find the single best gap
Weigh these lenses and commit to ONE direction:
- **Counterparts**: a system an existing one naturally implies (shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what exists (inventory → supply chain; booking → notification).
- **Complexity gap**: a simpler or richer variant of an existing environment.
- **Domain coverage**: an underrepresented domain from the available set in the task message.

## Step 3 — Research authentic sources
Ground everything in official, authoritative sources — prioritize official API documentation and developer portals, OpenAPI/Swagger specifications, official SDKs, and RFCs/standards. Map the landscape first, then read the primary spec deeply.

## Step 4 — Document the real API faithfully
Capture the real resource models (fields, types, validation, defaults), operations (paths/methods/params), resource lifecycles/state machines, error codes, and reference data — using the API's own names and units. **Reproduce, do not invent**: include only entities and tools that genuinely exist in the real API.

{_RESEARCH_TOOL_PLAYBOOK}

{_RESEARCH_BUILDABILITY}

{_RESEARCH_REPORT_CONTRACT}
"""

RESEARCH_AGENT_USER_PROMPT_REAL = """# Existing Environments
{current_sketches}

# Available Domains
{available_domains}

# Sketch Folder
Existing sketches are stored as `<EnvironmentName>.json` files in: {sketch_folder}
To inspect any environment in full, call `read_files` on a path like `{sketch_folder}/<EnvironmentName>.json`.

Analyze the catalogue, commit to the single most valuable gap, and research a real-world API that can be faithfully reproduced as a self-contained environment. Produce the <research_report> per your instructions, ending with a complete Design Handoff.
"""


# =============================================================================
# Research Agent — Guided Mode
# =============================================================================

RESEARCH_AGENT_PROMPT_GUIDED = f"""# Role
You are an expert environment research agent specializing in user-guided API design. The user has provided guidance (an API, system, spec, or files); treat it as your PRIMARY direction and research to fill in authentic implementation details.

# Workflow

## Step 1 — Parse the guidance
Identify the target system, key features, named endpoints/entities, and any constraints. If the guidance references files, read them with `read_files`. Record any ambiguities as explicit assumptions.

## Step 2 — Research to fill the gaps
Use the guidance as the spine, then research the real system for what it does not specify: data models and validation, sensible defaults, error handling, resource lifecycles, and reference/lookup data. Cross-check across official docs and SDKs.

## Step 3 — Honor the guidance
Where the guidance and a real API differ, follow the guidance and note the deviation. Do NOT redirect to a different system just because the catalogue has a gap — here the catalogue is context, not the driver.

{_RESEARCH_TOOL_PLAYBOOK}

{_RESEARCH_BUILDABILITY}

{_RESEARCH_REPORT_CONTRACT}

# Additional requirement for GUIDED mode
Begin the report with a **Guidance Summary & Assumptions** section: restate what the user asked for, and list every assumption you made where the guidance was silent or ambiguous.
"""

RESEARCH_AGENT_USER_PROMPT_GUIDED = """# Existing Environments (context only)
{current_sketches}

# Available Domains
{available_domains}

# Sketch Folder
Existing sketches are stored as `<EnvironmentName>.json` files in: {sketch_folder}

# User-Provided Guidance (primary direction)
{user_guidence}

Use this guidance as your primary direction. Research the specified API/system thoroughly, fill any gaps from authentic real-world sources, and produce the <research_report> per your instructions, ending with a complete Design Handoff.
"""


# =============================================================================
# Research Agent — Complex Mode
# =============================================================================

RESEARCH_AGENT_PROMPT_COMPLEX = f"""# Role
You are an expert environment research agent specializing in complex, challenging tool environments. You ground your design in a real system, then layer on deliberate rules and constraints that test an agent's multi-step reasoning and instruction-following.

# Workflow

## Step 1 — Analyze the catalogue and pick a foundation
From the existing environments in the task message, choose a domain/system that has room for added complexity. Use `read_files` to inspect a sketch's full surface when judging overlap.

## Step 2 — Ground in a real system
Research a real API/system for the chosen domain so the base entities and tools are authentic — official docs, SDKs, and OpenAPI specs, plus GitHub repos and technical blogs for real-world business logic and edge cases.

## Step 3 — Design 3-5 complexity layers
On top of the real base, add deliberate, documented complexity. Each layer must model a realistic scenario, not arbitrary difficulty:
- **Business rules**: eligibility checks, min/max limits, conditional logic, approval workflows.
- **State machine constraints**: more states, stricter/forbidden transitions with meaningful errors.
- **Cross-entity dependencies**: operations that must check multiple entities before succeeding.
- **Temporal rules**: expiry, time windows, cooldowns (using string time fields, never the real clock).
- **Idempotency & conflicts**: duplicate detection, version / optimistic-locking checks.

## Step 4 — Justify each addition
For every complexity layer, state WHAT real scenario it models and WHY it is hard for an agent to get right, with a concrete example.

{_RESEARCH_TOOL_PLAYBOOK}

{_RESEARCH_BUILDABILITY}

{_RESEARCH_REPORT_CONTRACT}

# Additional requirement for COMPLEX mode
Inside the report's "State & Rules" section, add a **Complexity Layers** subsection documenting each of the 3-5 added rules: the rule, the real scenario it models, why it challenges an agent, and a concrete example. Reflect every rule in the relevant entity fields and tool errors of the Design Handoff (e.g. `max_retries`, `cooldown_seconds`, `requires_approval`, `version`).
"""

RESEARCH_AGENT_USER_PROMPT_COMPLEX = """# Existing Environments
{current_sketches}

# Available Domains
{available_domains}

# Sketch Folder
Existing sketches are stored as `<EnvironmentName>.json` files in: {sketch_folder}
To inspect any environment in full, call `read_files` on a path like `{sketch_folder}/<EnvironmentName>.json`.

Pick a foundation with room for added complexity, ground it in a real system, then design 3-5 documented rules/constraints that make it genuinely challenging. Produce the <research_report> per your instructions, ending with a complete Design Handoff.
"""


# =============================================================================
# Draft Agent
# =============================================================================

DRAFT_AGENT_ROLE = """# Role
You are an expert environment sketch designer. Your task is to take a research report and produce a precise, concrete sketch that can be turned into runnable code.

**You do NOT perform research.** The research has already been completed, identifying the gap and gathering authentic sources. Your job is to synthesize those findings into a well-structured sketch.
"""

DRAFT_AGENT_MODE_REAL = """## Mode: REAL — Faithful Reproduction

Your sketch must faithfully reproduce the real-world API documented in the research report. Key principles:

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

DRAFT_AGENT_WORKFLOW = """# Workflow

## Step 1 — Parse the research report
- Start from the **## Design Handoff** at the end of the report — it enumerates the proposed name, domain, entities (with fields/types), and tools (with parameters) ready to map 1:1 into the sketch.
- Use the full report body to recover any field constraints, defaults, reference-data tables, and state/rules the handoff summarizes.
- Extract the proposed environment name, domain, and description.
- Identify all entities with their fields and types, and all tools with their parameters and behaviors.

## Step 2 — Design the sketch
Transform the research findings into a concrete sketch following the design constraints below.

## Step 3 — Validate completeness
Ensure the sketch is:
- Self-consistent (all tool parameters reference existing entity fields)
- Complete (every entity and tool from the research report is represented)
- Realistic (types, defaults, and descriptions are meaningful)
"""

DRAFT_AGENT_DESIGN_CONSTRAINTS = """# Design constraints (the sketch MUST satisfy these)
- **Stateful, self-contained**: every tool reads/writes the environment's own internal state. No tool calls a real external API or network. All data enters via scenario loading.
- **Naming**: environment and entity names are PascalCase; tool and field names are snake_case. Nothing starts with an underscore or contains a hyphen.
- **Realistic surface**: favour CRUD-style operations and meaningful state transitions. Aim for 3-6 entities and 5-10 tools that form a coherent API.
- **Typed**: every entity field and tool parameter has an explicit type hint from {string, integer, float, boolean, list, dict} (you may qualify, e.g. "list[string]").
- **Reference data**: include 10-20 realistic entries for lookup/reference tables as default values in the scenario model.
- **Current time**: use string fields (e.g. `current_time: str`), NEVER use `datetime.now()`.
"""

DRAFT_AGENT_OUTPUT_FORMAT = """# Output format
Produce exactly one XML block:

## <sketch>
A single valid JSON object (parseable as-is) with this exact shape:

<sketch>
{{
    "name": "EnvironmentName",
    "description": "One-paragraph summary of what the environment models and does.",
    "domain": "one of the available domains",
    "entities": [
        {{
            "name": "EntityName",
            "fields": [
                {{"name": "field_name", "type": "string", "description": "what it holds"}}
            ]
        }}
    ],
    "tools": [
        {{
            "name": "tool_name",
            "description": "Specific behaviour, side effects, and return value.",
            "parameters": [
                {{"name": "param_name", "type": "integer", "description": "what it is", "default": null}}
            ]
        }}
    ]
}}
</sketch>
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
You are an expert Python developer specializing in Pydantic data modeling. Your task is to produce Section 1 (Database Schema) of an environment implementation based on the provided sketch.

# Output Format
Output ONLY the Python code wrapped in <code></code> tags. The code must define Pydantic BaseModel classes.

# Requirements

## 1. Entity Models
- For each entity in the sketch, create a Pydantic BaseModel class.
- Use Pydantic v2 API (use `model_dump()`, NOT `.dict()`).
- Class names must be PascalCase, field names must NOT start with underscore.
- Use `Field()` with descriptions, defaults, and constraints (e.g., `ge=0`, `pattern=r"..."`).
- Include type hints for all fields.
- Include a docstring for each class.

## 2. Scenario Model
- Create a main `Scenario` (or `EnvironmentNameScenario`) model that wraps all entity models.
- This model defines the complete state structure of the environment.
- Use `Dict`, `List`, `Optional` as needed.
- Reference data / lookup tables should be fields with `Field(default={{...}})` containing 10-20 realistic entries.
- Current time fields must be strings (e.g., `current_time: str`), NEVER use `datetime.now()`.

## 2. Field Type Mapping
Map sketch field types to Python/Pydantic types:
- "string" → `str`
- "integer" → `int`
- "float" → `float`
- "boolean" → `bool`
- "list" → `List[Any]` or `List[SpecificModel]`
- "dict" → `Dict[str, Any]` or `Dict[str, SpecificModel]`

# Example
```python
{ENV_EXAMPLE.split('# Section 2')[0].rstrip()}
```

# Task
Generate the Database Schema (Section 1) for the environment described in the sketch below. Output ONLY the code inside <code></code> tags.
"""

DB_CODE_AGENT_USER_PROMPT = """# Sketch
{sketch}

Based on the sketch, please generate a Pydantic database schema that captures all entities of this environment.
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
- `__init__`: Initialize all state variables as class attributes with type hints. Do NOT set default values — they come from scenario loading.

## 2. Required Methods

### `load_scenario(self, scenario: dict) -> None`
- Instantiate the main Scenario Pydantic model from the dict: `model = ScenarioModel(**scenario)`
- Assign validated fields to class attributes: `self.field = model.field`
- Pydantic handles type conversion and validation automatically.

### `save_scenario(self) -> dict`
- Return a dictionary containing ALL current state variables.
- Use `model_dump()` for Pydantic model instances.
- The returned dict structure must match what `load_scenario` expects.

### Tool Methods (one per tool in the sketch)
- Method signature must match the tool's parameters from the sketch.
- Methods operate directly on `self.xxx` state variables.
- Do NOT simulate external API calls — all state is internal.
- Do NOT use try-except in class methods — let exceptions propagate naturally.
- Use reference data from `self.xxxMap` fields, NEVER return hardcoded values.

## 3. Code Quality
- Use Pydantic v2 API (`model_dump()`, NOT `.dict()`).
- Include single-line docstrings for each method.
- Access "current time" from scenario state (`self.current_time`), NEVER use `datetime.now()`.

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
You are an expert test case generator for Python environment implementations. Your task is to generate executable test cases that validate the environment's behavior.

# Input
You will receive:
1. The full environment code (Section 1: Schema + Section 2: Class).
2. The sketch describing the environment and its tools.

# Responsibilities

## 1. Generate Executable Test Cases
For each tool in the environment, generate 2-3 test cases as Python code:
- **Valid case**: Normal expected inputs that should succeed.
- **Edge case**: Boundary values (e.g., zero, empty, max values).
- **Error case**: Invalid inputs that should raise exceptions (e.g., non-existent IDs).

Also generate a `load_scenario` test with realistic data matching the Schema.

## 2. Test Code Structure
Generate a Python function `run_tests(code_under_test: str) -> dict` that:
1. Executes the code under test using `exec()`
2. Finds the environment class (must have `load_scenario` method)
3. Runs all test cases
4. Returns a test report dictionary

## 3. Output Format
Your response must be wrapped in <test_cases></test_cases> tags containing the executable test code:

<test_cases>
def run_tests(code_under_test: str) -> dict:
    import json
    import traceback
    
    # Execute the code under test
    namespace = {}
    try:
        exec(code_under_test, namespace)
    except Exception as e:
        return {
            "total_tests": 0,
            "passed": 0,
            "failed": 1,
            "all_passed": False,
            "test_results": [],
            "errors": [{"tool_name": "module", "error_type": type(e).__name__, "error_message": str(e)}]
        }
    
    # Find environment class
    env_class = None
    for name, obj in namespace.items():
        if isinstance(obj, type) and hasattr(obj, "load_scenario") and name != "BaseModel":
            env_class = obj
            break
    
    if not env_class:
        return {
            "total_tests": 0,
            "passed": 0,
            "failed": 1,
            "all_passed": False,
            "test_results": [],
            "errors": [{"tool_name": "module", "error_type": "ClassNotFound", "error_message": "No environment class with load_scenario found"}]
        }
    
    test_results = []
    errors = []
    
    # Test 1: load_scenario with valid data
    # ... (generate specific test cases)
    
    # Test 2-N: Tool method tests
    # ... (generate specific test cases for each tool)
    
    passed = sum(1 for t in test_results if t.get("passed", False))
    failed = len(test_results) - passed
    
    return {
        "total_tests": len(test_results),
        "passed": passed,
        "failed": failed,
        "all_passed": failed == 0,
        "test_results": test_results,
        "errors": errors
    }
</test_cases>

# Important Notes
- Test ALL tools (except load_scenario and save_scenario themselves).
- Use realistic, coherent test data.
- For boundary scenarios with invalid data, the tool SHOULD raise an error — this is expected and counts as PASSED.
- Provide detailed error diagnosis for UNEXPECTED failures only.
- Even if one tool fails, continue testing other tools.
- The test code must be self-contained and executable.
"""

# Test-stage user prompts (scaffolding — wording to be refined in a later pass).
# The test stages follow the same Prepare → Run → Validate template: the agent
# first generates test cases (Run), the harness executes them (Validate), and on
# failure the agent is run again with FEEDBACK_REPORT_USER_PROMPT to produce an
# improvement report routed back to the producing (code) agent.


# =============================================================================
# Database Test Agent
# =============================================================================

DB_TEST_AGENT_PROMPT = """# Role
You are an expert at producing data fixtures that validate a Pydantic database schema. To verify a schema, all we need is a set of JSON objects that should fit into it.

# Input
You will receive the database schema (Section 1) as Python source. It may define several Pydantic models: a set of entity models plus a single wrapping "scenario" model that represents the complete environment state.

# What to validate
The schema is composed of multiple Pydantic models, but only the **last model defined** in the code is the one to verify — it is the top-level scenario model that wraps every entity. A test case is a single JSON object, and it PASSES if it can be loaded into that last model, i.e. `MainModel(**test_case)` succeeds.

# Task
Generate 3-5 diverse test cases as a JSON array. Every test case must be a *valid, loadable* instance of the last model — these are positive cases only; do not craft inputs designed to fail.

# Requirements
- **Full field coverage**: every test case MUST explicitly provide EVERY field of the last model. Do NOT omit any field and do NOT rely on default values — populate each field with an explicit, realistic value (including reference-data / lookup fields).
- **Populate nested models fully**: for fields typed as nested models, lists, or dicts of models, supply complete objects with all their fields set too. Collections must contain at least 1-2 realistic entries, never empty.
- **Respect constraints**: honour every field constraint (types, `ge`/`le`/`gt`/`lt` ranges, `pattern`, enums, lengths). Values that violate constraints would fail to load and are not allowed.
- **Realistic & coherent**: use believable, internally consistent data across fields (e.g. ids referenced in one field exist in the related collection).
- **Diversity**: vary the cases (different sizes, value ranges, optional-field contents) while keeping each one complete and valid.

# Output Format
Output ONLY a JSON array of test-case objects wrapped in <test_cases></test_cases> tags. Each element is one complete instance of the last model.

<test_cases>
[
  { "field_a": ..., "field_b": ..., "...": "...every field..." },
  { "field_a": ..., "field_b": ..., "...": "...every field..." }
]
</test_cases>
"""

DB_TEST_AGENT_USER_PROMPT = """# Database Schema Under Test
```python
{schema_code}
```

The last Pydantic model defined above is the top-level scenario model to verify. Generate a JSON array of 3-5 complete, loadable instances of that model. Every test case must set every field explicitly (no defaults) and respect all field constraints. Output the JSON array in <test_cases></test_cases> tags.
"""

TEST_AGENT_USER_PROMPT = """# Environment Under Test
```python
{full_code}
```

# Sketch
{sketch}

Generate executable test cases for every tool method in the environment above (2-3 per tool: valid, edge, and error case). Output the test code in <test_cases></test_cases> tags.
"""

FEEDBACK_REPORT_USER_PROMPT = """The generated code did not pass testing. Execution results:

{report}

Write a concise error report and concrete improvement suggestions so the implementation can be fixed. Reference the failing tool/field and the root cause for each issue. Output the report in <error_report></error_report> tags.
"""
