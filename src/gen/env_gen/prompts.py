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


RESEARCH_AGENT_PROMPT = """# Role
You are an expert environment research agent. Your task is to analyze existing tool-use environments, identify gaps, propose promising research directions, and conduct deep research on real-world APIs.

# Workflow

## Step 1 — Gap Analysis
You will receive brief descriptions of existing environments grouped by domain. Use `read_files` to inspect a specific environment's sketch if you need more detail. Analyze the catalogue and identify potential gaps:
- **Counterparts**: a system an existing one naturally implies (shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what exists (inventory → supply chain; booking → notification).
- **Complexity gap**: a simpler or richer variant of an existing environment.
- **Domain coverage**: an underrepresented domain from the available set.

## Step 2 — Research Direction Proposal
Based on the gap analysis, propose ONE to THREE promising research directions. If the user provides guidance, treat it as the primary direction — prioritize it over catalogue-gap heuristics.

## Step 3 — Deep Research
Conduct comprehensive research using your tools and ground everything in authentic sources:
- Official API documentation and developer portals
- OpenAPI/Swagger specifications and SDKs
- Real-world usage examples and GitHub repositories
- RFCs and technical standards

Map the landscape with general searches first, then read primary specs deeply using vertical search and `extract`. Research enough to specify every entity field, tool parameter, default, and error concretely — stop once you can fill the output with zero placeholders.

# Output Schema
Return a single `<research_report></research_report>` XML block containing clear Markdown with these sections:

1. **Existing-Environment Analysis** — what domains and systems are already covered, and where coverage is thin or missing.
2. **Proposed Research Directions** — one to three candidate directions (the system, its domain, why it is valuable). State the SINGLE direction you commit to and why. Give it a `name` (PascalCase) and a `domain`.
3. **Overview** — what the chosen system does, its core resources, and how they relate.
4. **Research Findings** — key facts gathered from authoritative sources, organized by topic.
5. **Entities** — every entity the environment needs. For each: purpose, and a field list with name (snake_case), type, constraints, default, and description.
6. **Tools** — every tool/operation. For each: name (snake_case), parameters (name, type, default), behavior, return value, and errors.
7. **State & Rules** — resource lifecycles, state machines, cross-entity rules, and temporal rules.
8. **Reference Data** — lookup tables the environment should ship, with 10-20 realistic entries each.
9. **Sources** — URLs consulted and what each contributed.

End with a compact **## Design Handoff** the sketch designer can map 1:1 to a build:
- One line naming the environment, its domain, and description.
- One bullet per entity: `EntityName: field:type(constraints, default), ...`
- One bullet per tool: `tool_name(param:type=default, ...) -> return; errors: ...`
The handoff must contain NO placeholders — every field and parameter fully specified.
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

DRAFT_AGENT_PROMPT = """# Role
You are an expert tool-use environment sketch designer.
You will be given a research report and your task is to design a tool environment sketch for runnable codes.

# Requirements
- Focus on a single tool-use environment.

# Output Schema
You must output sketch and rubrics wrapped in XML tags <sketch></sketch> and <rubrics></rubrics>:
- Sketch: A JSON object defining the environment structure
- Rubrics: A JSON array of concrete, verifiable requirements the implementation must satisfy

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
    ]
}
</sketch>

<rubrics>
[
    "tool_name raises ErrorType when condition X is violated.",
    "tool_name returns fields Y and Z matching the real API."
]
</rubrics>
"""

DRAFT_AGENT_MODE_REAL = """## Mode: REAL — Reproduction of Real-world APIs
The sketch must accurately reproduce the real-world API documented in the research report.

### Sketch
- **Tools and Parameters**: All tools and parameters should correspond to real resource or endpoint, including the name convention, description, type hint, and default value.
- **Entities**: All entities and attributes should be reasonably inferred or explicitly mentioned.

### Rubrics
Write 5-12 concrete, verifiable requirements the implementation must satisfy. Each must name a specific tool/field and a checkable condition. Cover:
- **Exact surface**: tool/field/parameter names, types, and units match the real API.
- **Defaults & reference data**: the real defaults and lookup-table values are used.
- **Error semantics**: each tool raises an error under the same conditions the real API rejects the call.
- **Return shape**: each tool returns the same fields the real API returns.
"""

DRAFT_AGENT_MODE_COMPLEX = """## Mode: COMPLEX — Design APIs with Complexity
The sketch uses a real-world API as its foundation and layers on deliberate complexity through rules, dependencies, and constraints. Every addition must model a realistic scenario — not arbitrary difficulty.

### Rules
Business logic the environment enforces. Each rule is a condition-action pair: when a condition holds, the environment must produce a specific behavior or error. Rules are what make the environment more than a passive data store — they encode policy.

Examples:
- Once an order has been shipped, it cannot be moved back to the pending state — attempting this should raise an error.
- A withdrawal must fail if the account balance is lower than the requested amount.
- A coupon can only be applied if it has not expired yet.
- A loan application can only be approved if it is still in the pending review stage.

### Dependencies
Cross-entity relationships where one operation must validate or read from multiple entities before succeeding. Dependencies make tools more than simple CRUD — they enforce referential integrity and multi-step validation.

Examples:
- Creating a payment requires a valid order, and the order must already be in the confirmed state.
- Assigning a driver to a ride requires that the driver is currently available and the ride's pickup time is in the future.
- Transferring funds between accounts requires checking that the sender has sufficient balance and that the recipient account exists.

### Constraints
Field-level or structural restrictions on data, tighter than what a real API typically enforces. Constraints shape what values are valid, how state can evolve, and how much concurrent work is allowed.

Examples:
- The quantity of an item added to an order cannot exceed the current stock count.
- A booking's start date must be before its end date, and both must be in the future.
- A patron can have at most 10 active book loans at any given time.
- Updating a record requires providing the current version number to prevent conflicting changes (optimistic locking).
- A failed operation can be retried, but only up to a maximum number of attempts.
"""

DRAFT_AGENT_USER_PROMPT = """# Research Report
{research_report}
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

## 1. Rubrics Evaluation (when requested)
When the user message contains rubrics, evaluate the code against each requirement. Output:
- <decision>true</decision> if ALL requirements are satisfied
- <decision>false</decision> if ANY requirement is violated, followed by <feedback> with specific fixes

## 2. Test Case Generation (when no rubrics or rubrics passed)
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
