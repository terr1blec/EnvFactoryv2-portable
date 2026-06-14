# EnvGen — Environment Generation Pipeline

EnvGen is an automated pipeline that researches, designs, and implements tool environments for agent training and evaluation.

## Pipeline Overview

```
start → research → draft → db_code → db_test → code → test → terminate
                              ↑          ↓        ↑      ↓
                              └──────────┘        └──────┘
                             (retry on failure)  (retry on failure)
```

| Stage | Agent | Input | Output | Stored in `extra_info` |
|-------|-------|-------|--------|------------------------|
| `research` | ResearchAgent | Existing sketches, mode | Research report | `research_report` |
| `draft` | DraftAgent | Research report, mode | Sketch JSON | `env_name` |
| `db_code` | DatabaseCodeAgent | Sketch | Pydantic schema code | `schema_code` |
| `db_test` | DatabaseTestAgent | Schema code | Test report | — |
| `code` | CodeAgent | Sketch, schema code | Environment class code | `tool_code` |
| `test` | TestAgent | Full code, sketch | Test report | — |
| `terminate` | — | — | Close sessions | — |

## File Structure

```
src/gen/env_gen/
├── __init__.py        # Core pipeline: EnvGen, EnvGenContext, EnvGenConfig
├── instructions.py    # Dynamic prompt builders (mode-dependent)
└── prompts.py         # Static prompt templates
```

## Key Classes

### `EnvGenConfig`
Configuration for the pipeline. Extends `GenConfig`.

```python
EnvGenConfig(
    research_model="deepseek",    # Model for research agent
    code_model="deepseek",        # Model for code/draft agents
    test_model="deepseek",        # Model for test agents
    max_retries=3,                # Retries per stage on failure
    max_iterations=20,            # Max state machine iterations
    mode="general",               # "general", "complex", or "manual"
    user_info=None,               # Required for "manual" mode: user-provided info
    research_folder="envs/research",
    sketch_folder="envs/sketches",
    database_folder="envs/schemas",
    tool_folder="envs/tools",
)
```

### `EnvGenContext`
Per-request context that flows through the pipeline. Uses `extra_info` dict for dynamic state.

```python
context = EnvGenContext(config=config, id=uuid4().hex)

# Stage functions set data dynamically:
context.extra_info["research_report"] = "..."
context.extra_info["env_name"] = "PaymentGateway"
context.extra_info["schema_code"] = "..."
context.extra_info["tool_code"] = "..."
```

### `EnvGen`
Main pipeline class. Implements the state machine.

```python
gen = EnvGen(config)
await gen.gen()  # Runs the full pipeline
```

## Modes

| Mode | Behavior |
|------|----------|
| `general` | Faithful reproduction of real-world APIs |
| `complex` | Adds rules, constraints, and edge cases beyond the real API |
| `manual` | Uses user-provided information to guide research and generation |

## Output Files

After successful completion:

| File | Contents |
|------|----------|
| `envs/research/{env_name}.md` | Research report |
| `envs/sketches/{env_name}.json` | Environment sketch |
| `envs/schemas/{env_name}.py` | Pydantic schema (Section 1) |
| `envs/tools/{env_name}.py` | Environment class (Section 1 + 2) |

## Error Handling

- Each stage has `@retry(max_retries)` decorator
- Test failures trigger improvement reports routed back to the producing agent
- State machine loops (db_test → db_code, test → code) until tests pass or max iterations reached

## Example

```python
from src.gen.env_gen import EnvGen, EnvGenConfig

config = EnvGenConfig(
    model_name="deepseek",
    mode="general",
)

gen = EnvGen(config)
await gen.gen()
```

### Manual Mode Example

```python
from src.gen.env_gen import EnvGen, EnvGenConfig

config = EnvGenConfig(
    model_name="deepseek",
    mode="manual",
    user_info="""
    I want to build an environment based on the Stripe Payment API.
    Focus on the following endpoints:
    - Create PaymentIntent
    - Confirm PaymentIntent
    - Cancel PaymentIntent
    - Create Refund

    The environment should model the payment lifecycle with states like:
    requires_payment_method, requires_confirmation, requires_action,
    processing, succeeded, canceled.

    Include support for different payment methods (card, bank_transfer)
    and currencies (USD, EUR, GBP).
    """,
)

gen = EnvGen(config)
await gen.gen()
```
