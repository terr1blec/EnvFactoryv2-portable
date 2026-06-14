# EnvGen Pipeline — Improvement Plan

> Generated: 2026-06-14
> Scope: `src/gen/` and `src/gen/env_gen/`

---

## Executive Summary

The EnvGen pipeline is a well-designed multi-stage generation system that converts research reports into runnable Python environments. After thorough analysis of the codebase, I've identified improvements across **five dimensions**: code quality, architecture robustness, prompt engineering, generation quality assurance, and testing/validation mechanisms. The most critical gap is the lack of rubric-based verification and an evolving refinement loop for the Research → Draft stage.

---

## 1. Code Quality Improvements

### 1.1 Bug Fixes

| Issue | Location | Fix |
|-------|----------|-----|
| `_logger` attribute not defined | `EnvGen.terminate()` line 389 | Change to `self.logger.logger.info(...)` or add `self._logger = self.logger.logger` in `__init__` |
| `gen()` method uses `await` but is not `async` | `EnvGen.gen()` line 393 | Add `async` keyword: `async def gen(self)` |
| Missing import for `List` in type hints | `src/utils/test.py` | Already imported, but verify consistency |

### 1.2 Type Safety Enhancements

```python
# Current: Loose typing in context
context.extra_info["research_report"] = research_report

# Proposed: Typed context with dataclass validation
@dataclass
class EnvGenContext:
    config: EnvGenConfig
    id: str
    extra_info: Dict[str, Any] = field(default_factory=dict)
    
    # Add typed accessors
    @property
    def research_report(self) -> Optional[str]:
        return self.extra_info.get("research_report")
    
    @research_report.setter
    def research_report(self, value: str) -> None:
        if not isinstance(value, str) or len(value) < 100:
            raise ValueError("Research report must be a string with at least 100 characters")
        self.extra_info["research_report"] = value
```

### 1.3 Error Handling Improvements

```python
# Current: Generic assertion with string message
assert "research_report" in output_json, "Your output must include..."

# Proposed: Custom exceptions with context
class EnvGenError(Exception):
    """Base exception for EnvGen pipeline."""
    pass

class OutputFormatError(EnvGenError):
    """Raised when agent output doesn't match expected format."""
    def __init__(self, agent_name: str, missing_key: str, output: dict):
        self.agent_name = agent_name
        self.missing_key = missing_key
        self.output = output
        super().__init__(
            f"{agent_name} output missing '{missing_key}'. "
            f"Available keys: {list(output.keys())}"
        )

# Usage
if "research_report" not in output_json:
    raise OutputFormatError("ResearchAgent", "research_report", output_json)
```

### 1.4 Retry Decorator Enhancement

```python
# Current: Basic retry with traceback printing
def retry(agent_name: str):
    ...

# Proposed: Enhanced retry with exponential backoff and structured logging
def retry(agent_name: str, backoff_factor: float = 1.0, max_backoff: float = 30.0):
    """
    Decorator that retries an async method with exponential backoff.
    
    Args:
        agent_name: Name of the attribute on self that holds the agent
        backoff_factor: Multiplier for delay between retries
        max_backoff: Maximum delay in seconds
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(self, context, *args, **kwargs):
            max_retries = self.config.max_retries
            agent = getattr(self, agent_name)
            logger = logging.getLogger(func.__module__)
            
            for attempt in range(max_retries + 1):
                try:
                    return await func(self, context, *args, **kwargs)
                except Exception as e:
                    if attempt == max_retries:
                        logger.error(
                            "Max retries (%d) exceeded for %s.%s",
                            max_retries, self.__class__.__name__, func.__name__
                        )
                        raise
                    
                    delay = min(backoff_factor * (2 ** attempt), max_backoff)
                    logger.warning(
                        "Attempt %d/%d failed for %s.%s: %s. Retrying in %.1fs...",
                        attempt + 1, max_retries + 1,
                        self.__class__.__name__, func.__name__,
                        repr(e), delay
                    )
                    
                    await asyncio.sleep(delay)
                    
                    err_msg = f"Error attempt {attempt + 1}: {repr(e)}. Please retry...\n"
                    self.context_manager.add_prompt(agent.name, context.id, err_msg)
        
        return wrapper
    return decorator
```

### 1.5 Logging Standardization

```python
# Current: Mixed logging approaches (print, logger, traceback)
traceback.print_exc()

# Proposed: Structured logging with context
import structlog

logger = structlog.get_logger()

def log_agent_error(logger, agent_name: str, attempt: int, error: Exception, context_id: str):
    """Log agent execution errors with structured context."""
    logger.error(
        "agent_execution_failed",
        agent=agent_name,
        attempt=attempt,
        error_type=type(error).__name__,
        error_message=str(error),
        context_id=context_id,
        exc_info=True,
    )
```

---

## 2. Architecture Robustness

### 2.1 Pipeline State Machine Enhancement

```python
# Current: Simple loop without validation
for _ in range(self.config.max_iterations):
    if state == EnvGenState.Starting:
        state = await self.start(context)
    ...

# Proposed: State machine with transition validation and hooks
class EnvGenStateMachine:
    """Validated state machine for EnvGen pipeline."""
    
    VALID_TRANSITIONS = {
        EnvGenState.Starting: {EnvGenState.Researching},
        EnvGenState.Researching: {EnvGenState.Drafting, EnvGenState.Terminated},
        EnvGenState.Drafting: {EnvGenState.DBCoding, EnvGenState.Researching},  # Can loop back
        EnvGenState.DBCoding: {EnvGenState.DBTesting, EnvGenState.Drafting},
        EnvGenState.DBTesting: {EnvGenState.Coding, EnvGenState.DBCoding},
        EnvGenState.Coding: {EnvGenState.Testing, EnvGenState.DBCoding},
        EnvGenState.Testing: {EnvGenState.Terminated, EnvGenState.Coding, EnvGenState.DBCoding},
        EnvGenState.Terminated: set(),
    }
    
    def __init__(self):
        self._pre_hooks: Dict[EnvGenState, List[Callable]] = defaultdict(list)
        self._post_hooks: Dict[EnvGenState, List[Callable]] = defaultdict(list)
    
    def validate_transition(self, from_state: EnvGenState, to_state: EnvGenState) -> bool:
        """Validate that a state transition is allowed."""
        if to_state not in self.VALID_TRANSITIONS.get(from_state, set()):
            raise InvalidStateTransition(from_state, to_state)
        return True
    
    def pre_transition(self, state: EnvGenState):
        """Decorator to register pre-transition hooks."""
        def decorator(func):
            self._pre_hooks[state].append(func)
            return func
        return decorator
    
    def post_transition(self, state: EnvGenState):
        """Decorator to register post-transition hooks."""
        def decorator(func):
            self._post_hooks[state].append(func)
            return func
        return decorator
```

### 2.2 Context Manager Enhancement

```python
# Proposed: Add context validation and cleanup
class EnvGenContextManager(GenContextManager):
    """Extended context manager with validation and lifecycle hooks."""
    
    def __init__(self):
        super().__init__()
        self._validators: Dict[str, Callable] = {}
        self._cleanup_hooks: List[Callable] = []
    
    def register_validator(self, key: str, validator: Callable[[Any], bool]):
        """Register a validation function for a context key."""
        self._validators[key] = validator
    
    def add_prompt(self, agent: str, id: str, new_prompt: str):
        """Add prompt with validation."""
        if agent in self._validators:
            if not self._validators[agent](new_prompt):
                raise ValueError(f"Invalid prompt for agent {agent}")
        super().add_prompt(agent, id, new_prompt)
    
    async def cleanup(self, id: str):
        """Run cleanup hooks and close session."""
        for hook in self._cleanup_hooks:
            await hook(id)
        self.close_session(id)
```

### 2.3 Pipeline Checkpointing

```python
@dataclass
class PipelineCheckpoint:
    """Checkpoint for pipeline state persistence."""
    context_id: str
    state: EnvGenState
    extra_info: Dict[str, Any]
    timestamp: datetime
    iteration: int
    
    def save(self, path: Path):
        """Serialize checkpoint to disk."""
        path.write_text(json.dumps({
            "context_id": self.context_id,
            "state": self.state.value,
            "extra_info": self.extra_info,
            "timestamp": self.timestamp.isoformat(),
            "iteration": self.iteration,
        }, indent=2))
    
    @classmethod
    def load(cls, path: Path) -> "PipelineCheckpoint":
        """Deserialize checkpoint from disk."""
        data = json.loads(path.read_text())
        return cls(
            context_id=data["context_id"],
            state=EnvGenState(data["state"]),
            extra_info=data["extra_info"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            iteration=data["iteration"],
        )

# Usage in EnvGen.gen()
async def gen(self, checkpoint_path: Optional[Path] = None):
    """Main generation pipeline with optional checkpointing."""
    if checkpoint_path and checkpoint_path.exists():
        checkpoint = PipelineCheckpoint.load(checkpoint_path)
        context = self._restore_context(checkpoint)
        state = checkpoint.state
        start_iteration = checkpoint.iteration
    else:
        context = EnvGenContext(config=self.config, id=uuid4().hex)
        state = EnvGenState.Starting
        start_iteration = 0
    
    for i in range(start_iteration, self.config.max_iterations):
        # ... state machine logic ...
        
        # Save checkpoint after each stage
        if self.config.enable_checkpoints:
            checkpoint = PipelineCheckpoint(
                context_id=context.id,
                state=state,
                extra_info=context.extra_info,
                timestamp=datetime.now(),
                iteration=i,
            )
            checkpoint.save(checkpoint_path / f"{context.id}_iter{i}.json")
```

---

## 3. Prompt Engineering Improvements

### 3.1 Research Agent Prompts

#### 3.1.1 Add Explicit Output Validation Instructions

```python
RESEARCH_AGENT_OUTPUT_VALIDATION = """# Output Validation Checklist
Before submitting your output, verify ALL of the following:

- [ ] The <research_report> tag is properly opened and closed
- [ ] The report contains ALL required sections:
  1. Gap Analysis
  2. Direction (name, domain, description)
  3. Research Findings
  4. Entity Analysis (with fields, types, descriptions)
  5. Tool Analysis (with parameters, types, descriptions)
  6. Sources (URLs with notes)
  7. Design Decisions
  8. Complexity Additions (for complex mode)
- [ ] Each entity has at least 3 fields
- [ ] Each tool has at least 1 parameter
- [ ] All field types are valid: string, integer, float, boolean, list, dict
- [ ] Entity and tool names follow PascalCase and snake_case respectively
- [ ] No external API calls or network dependencies mentioned
- [ ] All data enters via scenario loading
"""
```

#### 3.1.2 Mode-Specific Research Depth Requirements

```python
RESEARCH_AGENT_MODE_GENERAL_DEPTH = """## Research Depth Requirements (General Mode)

For each entity identified, you MUST document:
1. **Field-level details**: name, type, description, constraints (min/max, patterns), default values
2. **Relationships**: how this entity relates to others (foreign keys, nested structures)
3. **State transitions**: lifecycle states and valid transitions
4. **Validation rules**: what makes a field value valid or invalid

For each tool identified, you MUST document:
1. **Parameter validation**: required vs optional, type constraints, value ranges
2. **Preconditions**: what state must exist before calling this tool
3. **Side effects**: what state changes this tool makes
4. **Return value**: exact structure of the return dict
5. **Error conditions**: what exceptions should be raised and when
"""
```

### 3.2 Draft Agent Prompts

#### 3.2.1 Sketch Validation Instructions

```python
DRAFT_AGENT_SKETCH_VALIDATION = """# Sketch Validation Checklist

Your sketch MUST satisfy ALL of the following before submission:

## Structural Validation
- [ ] `name` field exists and is PascalCase
- [ ] `description` field exists and is non-empty
- [ ] `domain` field exists and is from the available domains list
- [ ] `entities` is a non-empty array
- [ ] `tools` is a non-empty array

## Entity Validation
- [ ] Each entity has a `name` (PascalCase) and `fields` array
- [ ] Each field has `name` (snake_case), `type`, and `description`
- [ ] Field types are valid: string, integer, float, boolean, list, dict
- [ ] At least 3 entities defined
- [ ] At least 3 fields per entity

## Tool Validation
- [ ] Each tool has `name` (snake_case), `description`, and `parameters` array
- [ ] Each parameter has `name`, `type`, `description`, and `default` (null if required)
- [ ] At least 5 tools defined
- [ ] Each tool references existing entity fields in its parameters

## Cross-Reference Validation
- [ ] All entity names used in tool descriptions are defined in entities
- [ ] All field names referenced in tool parameters exist in their respective entities
- [ ] No circular dependencies between entities
- [ ] Tools form a coherent API (not random operations)
"""
```

#### 3.2.2 Mode-Specific Draft Requirements

```python
DRAFT_AGENT_MODE_COMPLEX_VALIDATION = """# Complex Mode Validation

For Complex mode sketches, additionally verify:
- [ ] At least 3 additional rules/constraints beyond the real API
- [ ] Each constraint has a clear rationale in the research report
- [ ] Constraints are realistic (what a real system would enforce)
- [ ] State machine has more states than the real API
- [ ] Cross-entity dependencies are present (tools check multiple entities)
- [ ] Edge case fields exist (idempotency_key, version, retry_count, etc.)
"""

DRAFT_AGENT_MODE_MANUAL_VALIDATION = """# Manual Mode Validation

For Manual mode sketches, additionally verify:
- [ ] All user-specified endpoints/features are included
- [ ] User-provided data models are respected
- [ ] Scope matches user's description (not expanded without justification)
- [ ] Any assumptions are documented in the sketch description
"""
```

### 3.3 Code Agent Prompts

#### 3.3.1 Enhanced Code Generation Instructions

```python
CODE_AGENT_ENHANCED_REQUIREMENTS = """## 5. Error Handling
- Raise `ValueError` for invalid inputs with descriptive messages
- Raise `KeyError` for missing entities (e.g., product not found)
- Raise `TypeError` for wrong parameter types
- NEVER use try-except in class methods — let exceptions propagate naturally

## 6. State Management
- All state is stored in `self.xxx` attributes
- Use `self.xxx.get(key)` for optional lookups (returns None)
- Use `self.xxx[key]` for required lookups (raises KeyError if missing)
- NEVER use `self.xxx.pop(key, default)` — explicit errors are better

## 7. Reference Data Usage
- Use `self.xxxMap` fields for lookup tables
- NEVER hardcode values that should come from scenario
- Example: Use `self.taxRatesMap.get(region)` not `0.08`

## 8. Current Time Handling
- Access time from `self.current_time` (set by load_scenario)
- NEVER use `datetime.now()` or similar
- Time fields are strings in ISO 8601 format

## 9. Method Return Values
- All methods that modify state return the updated entity as a dict
- Use `entity.model_dump()` for Pydantic models
- Return `None` or raise exception for not-found cases (prefer raising)
"""
```

### 3.4 Test Agent Prompts

#### 3.4.1 Enhanced Test Generation

```python
TEST_AGENT_ENHANCED_REQUIREMENTS = """## 5. Test Coverage Requirements
For each tool, generate tests covering:

### Valid Cases (at least 1)
- Normal inputs that should succeed
- Verify return value structure matches tool description
- Verify side effects (state changes) are correct

### Edge Cases (at least 1)
- Boundary values (0, empty string, max values)
- Optional parameters at their defaults
- Multiple operations in sequence

### Error Cases (at least 1)
- Invalid inputs that should raise exceptions
- Missing required parameters
- Invalid state transitions
- Insufficient resources (e.g., out of stock)

## 6. Test Data Generation
- Use realistic data (not random strings)
- Ensure test data is consistent across related entities
- Include reference data from scenario in test setup

## 7. Assertion Strategy
- For success cases: assert return value structure and types
- For error cases: assert specific exception type and message content
- For side effects: call save_scenario() and verify state changes
"""
```

---

## 4. Rubric-Based Verification System

### 4.1 Sketch Verification Rubric

```python
# src/gen/env_gen/rubrics.py

from dataclasses import dataclass
from enum import Enum
from typing import List, Dict, Any, Callable

class RubricLevel(Enum):
    """Rubric scoring levels."""
    FAIL = 0
    PASS = 1
    GOOD = 2
    EXCELLENT = 3

@dataclass
class RubricCriterion:
    """A single rubric criterion."""
    name: str
    description: str
    weight: float  # 0.0 to 1.0
    validator: Callable[[Any], RubricLevel]
    
@dataclass
class RubricResult:
    """Result of rubric evaluation."""
    criterion: str
    level: RubricLevel
    score: float  # weight * level value
    details: str

class SketchRubric:
    """Rubric for evaluating environment sketches."""
    
    def __init__(self):
        self.criteria: List[RubricCriterion] = [
            # Naming conventions
            RubricCriterion(
                name="naming_conventions",
                description="Entity and tool names follow conventions",
                weight=0.15,
                validator=self._validate_naming,
            ),
            # Structural completeness
            RubricCriterion(
                name="structural_completeness",
                description="All required fields present",
                weight=0.20,
                validator=self._validate_structure,
            ),
            # Entity quality
            RubricCriterion(
                name="entity_quality",
                description="Entities have sufficient fields and types",
                weight=0.20,
                validator=self._validate_entities,
            ),
            # Tool quality
            RubricCriterion(
                name="tool_quality",
                description="Tools have clear parameters and descriptions",
                weight=0.20,
                validator=self._validate_tools,
            ),
            # Cross-references
            RubricCriterion(
                name="cross_references",
                description="Entities and tools reference each other correctly",
                weight=0.15,
                validator=self._validate_cross_references,
            ),
            # Coherence
            RubricCriterion(
                name="api_coherence",
                description="Tools form a coherent, usable API",
                weight=0.10,
                validator=self._validate_coherence,
            ),
        ]
    
    def evaluate(self, sketch: dict) -> List[RubricResult]:
        """Evaluate a sketch against all rubric criteria."""
        results = []
        for criterion in self.criteria:
            level = criterion.validator(sketch)
            score = criterion.weight * level.value
            results.append(RubricResult(
                criterion=criterion.name,
                level=level,
                score=score,
                details=self._get_details(criterion.name, level, sketch),
            ))
        return results
    
    def _validate_naming(self, sketch: dict) -> RubricLevel:
        """Validate naming conventions."""
        issues = []
        
        # Check environment name
        name = sketch.get("name", "")
        if not name[0].isupper():
            issues.append("Environment name must be PascalCase")
        
        # Check entity names
        for entity in sketch.get("entities", []):
            entity_name = entity.get("name", "")
            if not entity_name[0].isupper():
                issues.append(f"Entity '{entity_name}' must be PascalCase")
            
            # Check field names
            for field in entity.get("fields", []):
                field_name = field.get("name", "")
                if field_name.startswith("_"):
                    issues.append(f"Field '{field_name}' cannot start with underscore")
                if "-" in field_name:
                    issues.append(f"Field '{field_name}' cannot contain hyphens")
        
        # Check tool names
        for tool in sketch.get("tools", []):
            tool_name = tool.get("name", "")
            if not tool_name.islower() or " " in tool_name:
                issues.append(f"Tool '{tool_name}' must be snake_case")
        
        if not issues:
            return RubricLevel.EXCELLENT
        elif len(issues) <= 2:
            return RubricLevel.GOOD
        elif len(issues) <= 4:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_structure(self, sketch: dict) -> RubricLevel:
        """Validate structural completeness."""
        required_fields = ["name", "description", "domain", "entities", "tools"]
        missing = [f for f in required_fields if f not in sketch]
        
        if not missing:
            # Check nested structure
            for entity in sketch.get("entities", []):
                if "name" not in entity or "fields" not in entity:
                    return RubricLevel.PASS
            
            for tool in sketch.get("tools", []):
                if "name" not in tool or "description" not in tool or "parameters" not in tool:
                    return RubricLevel.PASS
            
            return RubricLevel.EXCELLENT
        elif len(missing) <= 1:
            return RubricLevel.GOOD
        elif len(missing) <= 2:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_entities(self, sketch: dict) -> RubricLevel:
        """Validate entity quality."""
        entities = sketch.get("entities", [])
        
        if len(entities) < 3:
            return RubricLevel.FAIL
        
        issues = []
        for entity in entities:
            fields = entity.get("fields", [])
            if len(fields) < 3:
                issues.append(f"Entity '{entity.get('name')}' has fewer than 3 fields")
            
            # Check field types
            valid_types = {"string", "integer", "float", "boolean", "list", "dict"}
            for field in fields:
                field_type = field.get("type", "")
                # Handle complex types like "list[string]"
                base_type = field_type.split("[")[0]
                if base_type not in valid_types:
                    issues.append(f"Invalid type '{field_type}' in {entity.get('name')}.{field.get('name')}")
        
        if not issues:
            return RubricLevel.EXCELLENT
        elif len(issues) <= 2:
            return RubricLevel.GOOD
        elif len(issues) <= 4:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_tools(self, sketch: dict) -> RubricLevel:
        """Validate tool quality."""
        tools = sketch.get("tools", [])
        
        if len(tools) < 5:
            return RubricLevel.FAIL
        
        issues = []
        for tool in tools:
            params = tool.get("parameters", [])
            desc = tool.get("description", "")
            
            if len(desc) < 20:
                issues.append(f"Tool '{tool.get('name')}' has insufficient description")
            
            for param in params:
                if "name" not in param or "type" not in param:
                    issues.append(f"Tool '{tool.get('name')}' has incomplete parameter definition")
        
        if not issues:
            return RubricLevel.EXCELLENT
        elif len(issues) <= 2:
            return RubricLevel.GOOD
        elif len(issues) <= 4:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_cross_references(self, sketch: dict) -> RubricLevel:
        """Validate cross-references between entities and tools."""
        entity_names = {e.get("name") for e in sketch.get("entities", [])}
        entity_fields = {}
        for entity in sketch.get("entities", []):
            entity_fields[entity.get("name")] = {f.get("name") for f in entity.get("fields", [])}
        
        issues = []
        for tool in sketch.get("tools", []):
            # Check if tool description references valid entities
            desc = tool.get("description", "")
            for entity_name in entity_names:
                if entity_name in desc:
                    # Good - tool references an entity
                    pass
            
            # Check if parameters reference valid fields
            for param in tool.get("parameters", []):
                param_name = param.get("name", "")
                # This is a simplified check - could be enhanced
                pass
        
        if not issues:
            return RubricLevel.EXCELLENT
        elif len(issues) <= 1:
            return RubricLevel.GOOD
        elif len(issues) <= 3:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_coherence(self, sketch: dict) -> RubricLevel:
        """Validate API coherence."""
        tools = sketch.get("tools", [])
        tool_names = {t.get("name") for t in tools}
        
        # Check for common CRUD patterns
        has_create = any("create" in name or "add" in name for name in tool_names)
        has_read = any("get" in name or "list" in name or "search" in name for name in tool_names)
        has_update = any("update" in name or "modify" in name for name in tool_names)
        has_delete = any("delete" in name or "remove" in name for name in tool_names)
        
        crud_count = sum([has_create, has_read, has_update, has_delete])
        
        if crud_count >= 3:
            return RubricLevel.EXCELLENT
        elif crud_count >= 2:
            return RubricLevel.GOOD
        elif crud_count >= 1:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _get_details(self, criterion: str, level: RubricLevel, sketch: dict) -> str:
        """Get detailed explanation for a rubric level."""
        # This could be expanded with more detailed explanations
        return f"{criterion}: {level.name}"
```

### 4.2 Mode-Specific Rubrics

```python
class ComplexModeRubric(SketchRubric):
    """Extended rubric for Complex mode sketches."""
    
    def __init__(self):
        super().__init__()
        self.criteria.extend([
            RubricCriterion(
                name="complexity_additions",
                description="Has 3+ additional rules/constraints",
                weight=0.25,
                validator=self._validate_complexity,
            ),
            RubricCriterion(
                name="constraint_realism",
                description="Constraints are realistic and justified",
                weight=0.20,
                validator=self._validate_constraint_realism,
            ),
            RubricCriterion(
                name="state_machine_complexity",
                description="Has more states than typical API",
                weight=0.15,
                validator=self._validate_state_complexity,
            ),
            RubricCriterion(
                name="cross_entity_dependencies",
                description="Tools check multiple entities",
                weight=0.15,
                validator=self._validate_dependencies,
            ),
        ])
    
    def _validate_complexity(self, sketch: dict) -> RubricLevel:
        """Validate that enough complexity was added."""
        # Count tools with complex validation logic descriptions
        complex_tools = 0
        for tool in sketch.get("tools", []):
            desc = tool.get("description", "").lower()
            if any(word in desc for word in ["validate", "check", "verify", "ensure", "require"]):
                complex_tools += 1
        
        if complex_tools >= 5:
            return RubricLevel.EXCELLENT
        elif complex_tools >= 3:
            return RubricLevel.GOOD
        elif complex_tools >= 1:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_constraint_realism(self, sketch: dict) -> RubricLevel:
        """Validate that constraints are realistic."""
        # Check for realistic constraint patterns
        realistic_patterns = [
            "minimum", "maximum", "limit", "threshold",
            "cooldown", "expiration", "retry", "idempoten",
            "approval", "review", "audit", "compliance",
        ]
        
        found_patterns = set()
        for tool in sketch.get("tools", []):
            desc = tool.get("description", "").lower()
            for pattern in realistic_patterns:
                if pattern in desc:
                    found_patterns.add(pattern)
        
        if len(found_patterns) >= 5:
            return RubricLevel.EXCELLENT
        elif len(found_patterns) >= 3:
            return RubricLevel.GOOD
        elif len(found_patterns) >= 1:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_state_complexity(self, sketch: dict) -> RubricLevel:
        """Validate state machine complexity."""
        # Count entities with status/state fields
        stateful_entities = 0
        for entity in sketch.get("entities", []):
            for field in entity.get("fields", []):
                if field.get("name") in ("status", "state", "phase", "stage"):
                    stateful_entities += 1
                    break
        
        if stateful_entities >= 3:
            return RubricLevel.EXCELLENT
        elif stateful_entities >= 2:
            return RubricLevel.GOOD
        elif stateful_entities >= 1:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_dependencies(self, sketch: dict) -> RubricLevel:
        """Validate cross-entity dependencies."""
        # Check if tools reference multiple entities
        multi_entity_tools = 0
        entity_names = {e.get("name").lower() for e in sketch.get("entities", [])}
        
        for tool in sketch.get("tools", []):
            desc = tool.get("description", "").lower()
            referenced_entities = sum(1 for name in entity_names if name in desc)
            if referenced_entities >= 2:
                multi_entity_tools += 1
        
        if multi_entity_tools >= 3:
            return RubricLevel.EXCELLENT
        elif multi_entity_tools >= 2:
            return RubricLevel.GOOD
        elif multi_entity_tools >= 1:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL

class ManualModeRubric(SketchRubric):
    """Extended rubric for Manual mode sketches."""
    
    def __init__(self, user_requirements: str):
        super().__init__()
        self.user_requirements = user_requirements
        self.criteria.extend([
            RubricCriterion(
                name="requirement_coverage",
                description="All user requirements are addressed",
                weight=0.30,
                validator=self._validate_coverage,
            ),
            RubricCriterion(
                name="scope_adherence",
                description="Scope matches user description",
                weight=0.20,
                validator=self._validate_scope,
            ),
        ])
    
    def _validate_coverage(self, sketch: dict) -> RubricLevel:
        """Validate that user requirements are covered."""
        # This is a simplified version - in practice, use NLP or LLM to extract requirements
        # and check coverage
        return RubricLevel.PASS  # Placeholder
    
    def _validate_scope(self, sketch: dict) -> RubricLevel:
        """Validate scope adherence."""
        # Check if sketch doesn't expand beyond user requirements
        return RubricLevel.PASS  # Placeholder
```

### 4.3 Code Verification Rubric

```python
class CodeRubric:
    """Rubric for evaluating generated code."""
    
    def __init__(self):
        self.criteria = [
            RubricCriterion(
                name="syntax_validity",
                description="Code has valid Python syntax",
                weight=0.20,
                validator=self._validate_syntax,
            ),
            RubricCriterion(
                name="schema_completeness",
                description="All sketch entities are implemented",
                weight=0.20,
                validator=self._validate_schema_completeness,
            ),
            RubricCriterion(
                name="tool_completeness",
                description="All sketch tools are implemented",
                weight=0.20,
                validator=self._validate_tool_completeness,
            ),
            RubricCriterion(
                name="type_annotations",
                description="All methods have type annotations",
                weight=0.15,
                validator=self._validate_type_annotations,
            ),
            RubricCriterion(
                name="docstrings",
                description="All classes and methods have docstrings",
                weight=0.10,
                validator=self._validate_docstrings,
            ),
            RubricCriterion(
                name="error_handling",
                description="Methods raise appropriate exceptions",
                weight=0.15,
                validator=self._validate_error_handling,
            ),
        ]
    
    def _validate_syntax(self, code: str, sketch: dict = None) -> RubricLevel:
        """Validate Python syntax."""
        try:
            ast.parse(code)
            return RubricLevel.EXCELLENT
        except SyntaxError:
            return RubricLevel.FAIL
    
    def _validate_schema_completeness(self, code: str, sketch: dict) -> RubricLevel:
        """Validate that all sketch entities are implemented."""
        entity_names = {e.get("name") for e in sketch.get("entities", [])}
        
        # Check if entity classes exist in code
        implemented = set()
        for entity_name in entity_names:
            if f"class {entity_name}" in code:
                implemented.add(entity_name)
        
        coverage = len(implemented) / len(entity_names) if entity_names else 0
        
        if coverage >= 1.0:
            return RubricLevel.EXCELLENT
        elif coverage >= 0.8:
            return RubricLevel.GOOD
        elif coverage >= 0.5:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_tool_completeness(self, code: str, sketch: dict) -> RubricLevel:
        """Validate that all sketch tools are implemented as methods."""
        tool_names = {t.get("name") for t in sketch.get("tools", [])}
        
        implemented = set()
        for tool_name in tool_names:
            if f"def {tool_name}" in code:
                implemented.add(tool_name)
        
        coverage = len(implemented) / len(tool_names) if tool_names else 0
        
        if coverage >= 1.0:
            return RubricLevel.EXCELLENT
        elif coverage >= 0.8:
            return RubricLevel.GOOD
        elif coverage >= 0.5:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_type_annotations(self, code: str, sketch: dict = None) -> RubricLevel:
        """Validate that methods have type annotations."""
        # Parse AST to find function definitions
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return RubricLevel.FAIL
        
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
        
        annotated = 0
        for func in functions:
            # Check if return annotation exists
            if func.returns is not None:
                annotated += 1
            # Check if all arguments have annotations
            elif all(arg.annotation is not None for arg in func.args.args):
                annotated += 1
        
        if not functions:
            return RubricLevel.FAIL
        
        ratio = annotated / len(functions)
        
        if ratio >= 0.9:
            return RubricLevel.EXCELLENT
        elif ratio >= 0.7:
            return RubricLevel.GOOD
        elif ratio >= 0.5:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_docstrings(self, code: str, sketch: dict = None) -> RubricLevel:
        """Validate that classes and methods have docstrings."""
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return RubricLevel.FAIL
        
        classes = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
        
        documented = 0
        total = len(classes) + len(functions)
        
        for node in classes + functions:
            if (node.body and isinstance(node.body[0], ast.Expr) and 
                isinstance(node.body[0].value, ast.Str)):
                documented += 1
        
        if total == 0:
            return RubricLevel.FAIL
        
        ratio = documented / total
        
        if ratio >= 0.9:
            return RubricLevel.EXCELLENT
        elif ratio >= 0.7:
            return RubricLevel.GOOD
        elif ratio >= 0.5:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
    
    def _validate_error_handling(self, code: str, sketch: dict = None) -> RubricLevel:
        """Validate that methods raise appropriate exceptions."""
        # Check for raise statements in methods
        raise_count = code.count("raise ")
        
        if raise_count >= 10:
            return RubricLevel.EXCELLENT
        elif raise_count >= 5:
            return RubricLevel.GOOD
        elif raise_count >= 2:
            return RubricLevel.PASS
        else:
            return RubricLevel.FAIL
```

---

## 5. Evolving Loop Mechanism

### 5.1 Research → Draft Evolution Loop

```python
class EvolvingPipeline:
    """Pipeline with evolving refinement loop between Research and Draft stages."""
    
    def __init__(self, config: EnvGenConfig):
        self.config = config
        self.sketch_rubric = self._get_rubric_for_mode(config.mode)
        self.max_refinement_iterations = config.max_refinement_iterations or 3
    
    def _get_rubric_for_mode(self, mode: EnvGenMode) -> SketchRubric:
        """Get the appropriate rubric for the current mode."""
        if mode == EnvGenMode.Complex:
            return ComplexModeRubric()
        elif mode == EnvGenMode.Manual:
            return ManualModeRubric(self.config.research_direction)
        else:
            return SketchRubric()
    
    async def research_and_draft(self, context: EnvGenContext) -> EnvGenState:
        """Research and Draft with evolving refinement loop."""
        
        for iteration in range(self.max_refinement_iterations):
            # Run research
            state = await self.research(context)
            if state != EnvGenState.Drafting:
                return state
            
            # Run draft
            state = await self.draft(context)
            if state != EnvGenState.DBCoding:
                return state
            
            # Evaluate sketch against rubric
            sketch = self._load_sketch(context)
            rubric_results = self.sketch_rubric.evaluate(sketch)
            
            # Calculate overall score
            total_score = sum(r.score for r in rubric_results)
            max_score = sum(c.weight * 3 for c in self.sketch_rubric.criteria)  # 3 = EXCELLENT
            normalized_score = total_score / max_score if max_score > 0 else 0
            
            # Check if sketch passes minimum threshold
            if normalized_score >= self.config.sketch_quality_threshold:
                # Sketch is good enough - proceed
                return EnvGenState.DBCoding
            
            # Sketch needs improvement
            if iteration < self.max_refinement_iterations - 1:
                # Generate improvement feedback
                feedback = self._generate_rubric_feedback(rubric_results)
                
                # Add feedback to research agent context for next iteration
                self.context_manager.add_prompt(
                    self.research_agent.name,
                    context.id,
                    f"The previous sketch did not meet quality standards. "
                    f"Please refine your research to address these issues:\n\n{feedback}"
                )
                
                # Clear draft agent context to force regeneration
                self.context_manager.clear_prompt(
                    self.draft_agent.name,
                    context.id
                )
            else:
                # Max iterations reached - log warning and proceed
                logger.warning(
                    "Sketch quality threshold not met after %d iterations. "
                    "Score: %.2f (threshold: %.2f). Proceeding with current sketch.",
                    self.max_refinement_iterations,
                    normalized_score,
                    self.config.sketch_quality_threshold,
                )
                return EnvGenState.DBCoding
        
        return EnvGenState.DBCoding
    
    def _generate_rubric_feedback(self, results: List[RubricResult]) -> str:
        """Generate human-readable feedback from rubric results."""
        feedback_parts = []
        
        for result in results:
            if result.level in (RubricLevel.FAIL, RubricLevel.PASS):
                criterion = next(
                    (c for c in self.sketch_rubric.criteria if c.name == result.criterion),
                    None
                )
                if criterion:
                    feedback_parts.append(
                        f"- **{criterion.name}** ({result.level.name}): {criterion.description}"
                    )
        
        return "\n".join(feedback_parts) if feedback_parts else "General quality improvements needed."
```

### 5.2 Code → Test Evolution Loop

```python
class CodeTestEvolvingLoop:
    """Evolving loop between Code and Test stages."""
    
    def __init__(self, config: EnvGenConfig):
        self.config = config
        self.code_rubric = CodeRubric()
        self.max_refinement_iterations = config.max_code_refinement_iterations or 5
    
    async def code_and_test(self, context: EnvGenContext) -> EnvGenState:
        """Code and Test with evolving refinement loop."""
        
        for iteration in range(self.max_refinement_iterations):
            # Run code generation
            state = await self.code(context)
            if state != EnvGenState.Testing:
                return state
            
            # Run test generation and execution
            state = await self.test(context)
            
            if state == EnvGenState.Terminated:
                # Tests passed - verify with rubric
                full_code = context.extra_info.get("tool_code", "")
                sketch = self._load_sketch(context)
                
                rubric_results = self.code_rubric.evaluate(full_code, sketch)
                total_score = sum(r.score for r in rubric_results)
                max_score = sum(c.weight * 3 for c in self.code_rubric.criteria)
                normalized_score = total_score / max_score if max_score > 0 else 0
                
                if normalized_score >= self.config.code_quality_threshold:
                    return EnvGenState.Terminated
                
                # Code quality below threshold - generate feedback
                feedback = self._generate_code_feedback(rubric_results)
                self.context_manager.add_prompt(
                    self.code_agent.name,
                    context.id,
                    f"The generated code passed tests but did not meet quality standards. "
                    f"Please improve:\n\n{feedback}"
                )
                
                # Continue loop for refinement
                continue
            
            if state == EnvGenState.Coding:
                # Tests failed - feedback already added by test stage
                continue
            
            # Unexpected state
            return state
        
        # Max iterations reached
        logger.warning(
            "Code quality threshold not met after %d iterations. Proceeding.",
            self.max_refinement_iterations,
        )
        return EnvGenState.Terminated
    
    def _generate_code_feedback(self, results: List[RubricResult]) -> str:
        """Generate feedback for code improvement."""
        feedback_parts = []
        
        for result in results:
            if result.level in (RubricLevel.FAIL, RubricLevel.PASS):
                criterion = next(
                    (c for c in self.code_rubric.criteria if c.name == result.criterion),
                    None
                )
                if criterion:
                    feedback_parts.append(
                        f"- **{criterion.name}** ({result.level.name}): {criterion.description}"
                    )
        
        return "\n".join(feedback_parts) if feedback_parts else "General code quality improvements needed."
```

### 5.3 Configuration Extensions

```python
@dataclass
class EnvGenConfig(GenConfig):
    # ... existing fields ...
    
    # Quality thresholds (0.0 to 1.0)
    sketch_quality_threshold: float = 0.7
    code_quality_threshold: float = 0.8
    
    # Refinement iterations
    max_refinement_iterations: int = 3
    max_code_refinement_iterations: int = 5
    
    # Checkpointing
    enable_checkpoints: bool = False
    checkpoint_folder: str = "checkpoints"
```

---

## 6. Testing and Validation Enhancements

### 6.1 Unit Tests for Pipeline Components

```python
# tests/test_gen/test_env_gen.py

import pytest
from unittest.mock import AsyncMock, MagicMock

from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenState
from src.gen.env_gen.rubrics import SketchRubric, CodeRubric, RubricLevel

class TestSketchRubric:
    """Tests for sketch rubric evaluation."""
    
    def test_valid_shopping_cart_sketch(self):
        """Test that ShoppingCart sketch passes rubric."""
        sketch = {
            "name": "ShoppingCart",
            "description": "A shopping cart environment",
            "domain": "ecommerce",
            "entities": [
                {"name": "Product", "fields": [
                    {"name": "id", "type": "string", "description": "Product ID"},
                    {"name": "name", "type": "string", "description": "Product name"},
                    {"name": "price", "type": "integer", "description": "Price in cents"},
                ]},
                # ... more entities
            ],
            "tools": [
                {"name": "add_to_cart", "description": "Add product to cart", "parameters": [
                    {"name": "product_id", "type": "string", "description": "Product ID", "default": None},
                ]},
                # ... more tools
            ],
        }
        
        rubric = SketchRubric()
        results = rubric.evaluate(sketch)
        
        # Check that all criteria pass
        for result in results:
            assert result.level in (RubricLevel.PASS, RubricLevel.GOOD, RubricLevel.EXCELLENT)
    
    def test_invalid_naming_conventions(self):
        """Test that invalid naming fails rubric."""
        sketch = {
            "name": "shoppingCart",  # Should be PascalCase
            "description": "Test",
            "domain": "ecommerce",
            "entities": [
                {"name": "product", "fields": [  # Should be PascalCase
                    {"name": "_id", "type": "string", "description": "ID"},  # Starts with underscore
                ]},
            ],
            "tools": [
                {"name": "Add_To_Cart", "description": "Add to cart", "parameters": []},  # Should be snake_case
            ],
        }
        
        rubric = SketchRubric()
        results = rubric.evaluate(sketch)
        
        naming_result = next(r for r in results if r.criterion == "naming_conventions")
        assert naming_result.level == RubricLevel.FAIL

class TestEvolvingPipeline:
    """Tests for evolving pipeline mechanism."""
    
    @pytest.mark.asyncio
    async def test_refinement_loop_exits_on_quality(self):
        """Test that refinement loop exits when quality threshold is met."""
        config = EnvGenConfig(
            sketch_quality_threshold=0.8,
            max_refinement_iterations=3,
        )
        
        pipeline = EvolvingPipeline(config)
        
        # Mock the research and draft methods
        pipeline.research = AsyncMock(return_value=EnvGenState.Drafting)
        pipeline.draft = AsyncMock(return_value=EnvGenState.DBCoding)
        
        # Mock sketch loading to return a high-quality sketch
        pipeline._load_sketch = MagicMock(return_value={
            "name": "TestEnv",
            "description": "Test environment",
            "domain": "general",
            "entities": [{"name": "Entity", "fields": [
                {"name": "id", "type": "string", "description": "ID"},
                {"name": "name", "type": "string", "description": "Name"},
                {"name": "value", "type": "integer", "description": "Value"},
            ]}],
            "tools": [
                {"name": "create", "description": "Create entity", "parameters": []},
                {"name": "read", "description": "Read entity", "parameters": []},
                {"name": "update", "description": "Update entity", "parameters": []},
                {"name": "delete", "description": "Delete entity", "parameters": []},
                {"name": "list", "description": "List entities", "parameters": []},
            ],
        })
        
        context = EnvGenContext(config=config, id="test")
        
        result = await pipeline.research_and_draft(context)
        
        assert result == EnvGenState.DBCoding
        assert pipeline.research.call_count == 1  # Only called once
        assert pipeline.draft.call_count == 1  # Only called once
```

### 6.2 Integration Tests

```python
# tests/test_gen/test_integration.py

import pytest
from pathlib import Path

from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenMode

class TestEnvGenIntegration:
    """Integration tests for the full EnvGen pipeline."""
    
    @pytest.mark.integration
    @pytest.mark.asyncio
    async def test_full_pipeline_general_mode(self, tmp_path):
        """Test full pipeline execution in General mode."""
        config = EnvGenConfig(
            mode=EnvGenMode.General,
            log_folder=str(tmp_path / "logs"),
            research_folder=str(tmp_path / "research"),
            sketch_folder=str(tmp_path / "sketches"),
            database_folder=str(tmp_path / "schemas"),
            tool_folder=str(tmp_path / "tools"),
            max_iterations=5,
            max_retries=1,
        )
        
        pipeline = EnvGen(config)
        
        # This would require actual LLM calls - mark as integration test
        # For unit testing, mock the Runner.run calls
        ...
    
    @pytest.mark.integration
    @pytest.mark.asyncio
    async def test_full_pipeline_complex_mode(self, tmp_path):
        """Test full pipeline execution in Complex mode."""
        config = EnvGenConfig(
            mode=EnvGenMode.Complex,
            log_folder=str(tmp_path / "logs"),
            research_folder=str(tmp_path / "research"),
            sketch_folder=str(tmp_path / "sketches"),
            database_folder=str(tmp_path / "schemas"),
            tool_folder=str(tmp_path / "tools"),
            max_iterations=5,
            max_retries=1,
        )
        
        pipeline = EnvGen(config)
        ...
```

---

## 7. Implementation Priority

### Phase 1: Critical Fixes (Week 1)
1. Fix `_logger` attribute bug in `EnvGen.terminate()`
2. Add `async` to `EnvGen.gen()` method
3. Implement custom exceptions (`OutputFormatError`, `InvalidStateTransition`)
4. Add structured logging

### Phase 2: Rubric System (Week 2)
1. Implement `SketchRubric` with basic criteria
2. Implement `CodeRubric` for code validation
3. Add rubric evaluation to draft and code stages
4. Add rubric results to logging

### Phase 3: Evolving Loop (Week 3)
1. Implement `EvolvingPipeline` with Research → Draft loop
2. Implement `CodeTestEvolvingLoop` with Code → Test loop
3. Add configuration for quality thresholds
4. Add checkpointing support

### Phase 4: Prompt Enhancements (Week 4)
1. Add validation checklists to all agent prompts
2. Add mode-specific depth requirements
3. Enhance error reporting prompts
4. Add example-based few-shot prompts

### Phase 5: Testing & Documentation (Week 5)
1. Add unit tests for rubric system
2. Add integration tests for evolving loops
3. Document the pipeline architecture
4. Create usage examples

---

## 8. Summary of Key Improvements

| Category | Improvement | Impact | Effort |
|----------|-------------|--------|--------|
| **Code Quality** | Custom exceptions, structured logging | High | Medium |
| **Architecture** | State machine validation, checkpointing | High | High |
| **Prompts** | Validation checklists, mode-specific depth | High | Low |
| **Rubrics** | Sketch and code quality evaluation | Critical | Medium |
| **Evolving Loop** | Research ↔ Draft, Code ↔ Test refinement | Critical | High |
| **Testing** | Unit and integration tests | Medium | Medium |

---

## 9. Open Questions

1. **Quality Threshold Calibration**: What are the optimal thresholds for `sketch_quality_threshold` and `code_quality_threshold`? These will need empirical tuning based on actual pipeline runs.

2. **Refinement Cost**: The evolving loop increases LLM API calls. Should we add a cost budget or token limit per pipeline run?

3. **Manual Mode Validation**: How should we validate Manual mode sketches against user requirements? Options:
   - LLM-based requirement extraction and coverage checking
   - User-provided checklist
   - Hybrid approach

4. **Complex Mode Metrics**: How do we objectively measure "complexity"? The current rubric uses heuristics (counting validation keywords). Should we develop more sophisticated metrics?

5. **Parallelization**: Can we parallelize the Research and Draft stages? Currently they're sequential, but research could potentially spawn multiple draft candidates.

---

*End of Improvement Plan*
