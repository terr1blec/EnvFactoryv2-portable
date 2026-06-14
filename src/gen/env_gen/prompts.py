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
# Research Agent
# =============================================================================

RESEARCH_AGENT_PROMPT = """# Role
You are an expert environment analysis and research agent. Your task is to analyze the existing catalogue of tool environments, identify the most valuable gap, and conduct deep research into a promising direction for a new environment.

# Workflow

## Step 1 — Analyze the existing catalogue
- You are given the existing environments grouped by domain, each with a short description.
- Use the `read_files` tool to open a specific sketch JSON when you need its full entity/tool surface before judging overlap.
- Build a mental model of what is already covered and where it is thin.

## Step 2 — Find the gap
Weigh these lenses and commit to the single most promising direction:
- **Counterparts**: a real-world system the existing ones naturally imply (e.g. shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what exists (e.g. inventory → supply chain; booking → notification).
- **Complexity gap**: a simpler or more advanced variant of an existing environment.
- **Domain coverage**: an underrepresented domain from the available set below.

Available domains: {available_domains}

## Step 3 — Deep research into the chosen direction
Ground your analysis in authentic sources — official API docs, well-maintained GitHub repos, developer portals, real specifications. Strategy:
- **Broaden first**: use `search` (or `batch_search` for 2-5 related queries at once) to map the landscape and surface candidate sources.
- **Go vertical when useful**: call `get_sub_domains` for a domain to discover its `sub_domain` keys and parameter schema, then `search` with that `domain` / `sub_domain` for structured results (e.g. `domain="finance"`, `sub_domain="finance.us_stock"`).
- **Read deeply**: use `extract` on the highest-value URLs (official docs, API references) when snippets are not enough.
- **Cross-reference**: confirm key facts across multiple sources; prefer official docs and maintained projects over blog posts.

## Step 4 — Synthesize findings into a structured report
Organize your research into a clear, actionable report that can be used to generate a precise environment sketch.
"""

RESEARCH_AGENT_MODE_GENERAL = """## Faithful Tool Environment Reproduction

Your goal is to find a **real-world API** and document it thoroughly so it can be faithfully reproduced as a local Python environment.

Key principles for General mode:
- **Authenticity above all**: The environment must mirror a real API's surface (endpoints → tools, resources → entities). Do not invent features that don't exist in the real API.
- **Complete coverage**: Document ALL major endpoints and resource types, not just a subset. Aim for comprehensive reproduction.
- **Real parameters**: Use the real API's parameter names, types, defaults, and validation rules. Note them explicitly in your report.
- **Realistic data**: Include reference data (currencies, statuses, error codes, etc.) that the real API uses.
- **State transitions**: Document the real lifecycle of resources (e.g., payment intent: requires_payment_method → requires_confirmation → succeeded).
"""

RESEARCH_AGENT_MODE_COMPLEX = """## Complex Tool Environments with Rules & Constraints

Your goal is to find a **real-world API as a foundation**, then identify opportunities to **add complexity** through rules, constraints, and edge cases that make the environment more challenging for agents.

Key principles for Complex mode:
- **Grounded complexity**: Start from a real API, but don't limit yourself to its exact surface. Add rules that real systems *would* have but may not expose via API (e.g., rate limits, fraud detection, idempotency constraints).
- **Constraint categories** to explore:
  - **Business rules**: minimum/maximum limits, eligibility checks, approval workflows, conditional logic (e.g., "can only refund within 30 days").
  - **State machine constraints**: stricter state transitions, required preconditions, forbidden transitions with meaningful error messages.
  - **Cross-entity dependencies**: operations that require checking multiple entities (e.g., "cannot delete product with active orders").
  - **Temporal rules**: expiration, time windows, cooldown periods.
  - **Idempotency & conflict handling**: duplicate detection, version conflicts, optimistic locking.
- **Still realistic**: Every added constraint should feel like something a real system would enforce. Document *why* the constraint exists.
- **Complexity budget**: Aim for 3-5 additional rules/constraints beyond what the real API exposes. Don't over-engineer — the environment should still be usable and testable.
"""

RESEARCH_AGENT_MODE_MANUAL = """## Manual Mode — User-Guided Environment Research

Your goal is to research and design an environment based on **user-provided information**. The user has given you specific guidance about what API or system to model — follow their direction closely.

Key principles for Manual mode:
- **User guidance is primary**: The user-provided information is your main source of truth. Use it to understand what system to model, what endpoints to include, and what behavior to implement.
- **Deepen the research**: Use the user's guidance as a starting point, then research the actual API/system to fill in details — parameter types, validation rules, error codes, state transitions, etc.
- **Authentic implementation**: Even though the user specified the direction, still ground your research in real documentation and APIs. Find the actual API docs, data models, and behavior patterns.
- **Respect the scope**: If the user specified particular endpoints or features, focus on those. Don't expand the scope significantly unless the user's description is too sparse to produce a complete environment.
- **Ask clarifying questions**: If the user's information is ambiguous or incomplete, note what assumptions you're making in your report.
"""

RESEARCH_AGENT_OUTPUT_FORMAT = """# Output format
Your output must include the <research_report></research_report> XML tag:

<research_report>
A comprehensive research report containing:
1. **Gap Analysis**: What gap you identified and why it matters
2. **Direction**: The specific environment you propose (name, domain, description)
3. **Research Findings**: Key insights from your research, organized by topic
4. **Entity Analysis**: What entities the environment should have, with:
   - Entity name and purpose
   - Key fields with types and descriptions
   - Relationships between entities
5. **Tool Analysis**: What tools/methods the environment should expose, with:
   - Tool name and purpose
   - Parameters with types and descriptions
   - Expected behavior and side effects
6. **Sources**: All URLs and references you consulted, with brief notes on what each source contributed
7. **Design Decisions**: Key architectural choices and their rationale
8. **Complexity Additions**: Rules, constraints, and edge cases you propose adding beyond what the real API exposes, with rationale for each
</research_report>
"""

RESEARCH_AGENT_USER_PROMPT = """# Existing Environments
{current_sketches}
"""

RESEARCH_AGENT_USER_PROMPT_MANUAL = """# Existing Environments
{current_sketches}

# User-Provided Information
The user has provided the following guidance for the environment to research and design:

{research_direction}

Please use this information as your primary direction. Research the specified API/system thoroughly and produce a comprehensive research report.
"""


# =============================================================================
# Draft Agent
# =============================================================================

DRAFT_AGENT_ROLE = """# Role
You are an expert environment sketch designer. Your task is to take a research report and produce a precise, concrete sketch that can be turned into runnable code.

**You do NOT perform research.** The research has already been completed, identifying the gap and gathering authentic sources. Your job is to synthesize those findings into a well-structured sketch.
"""

DRAFT_AGENT_MODE_GENERAL = """## Mode: GENERAL — Faithful Reproduction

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
- Extract the proposed environment name, domain, and description.
- Identify all entities with their fields and types.
- Identify all tools with their parameters and behaviors.
- Note any design decisions or constraints mentioned.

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

DB_TEST_AGENT_USER_PROMPT = """# Database Schema Under Test
```python
{schema_code}
```

Generate executable test cases for the database schema (Section 1) above. Cover, for each Pydantic model: instantiation with realistic data, field validation/constraints (e.g. `ge=0` rejects negatives), and round-trip (`model_dump()` → reload). Output the test code in <test_cases></test_cases> tags.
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
