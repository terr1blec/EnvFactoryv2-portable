"""Dynamic instructions for the GradeGen pipeline.

Every agent starts with a byte-identical shared context block so the provider
prefix cache can serve it across all three agents within one task.
"""

from agents import Agent, RunContextWrapper

from src.gen.grade_gen.prompts import (
    CONTRACT_REVIEW_AGENT_PROMPT,
    GRADE_AUDIT_AGENT_PROMPT,
    GRADE_IMPLEMENT_AGENT_PROMPT,
    TRAJECTORY_CONTRACT,
)
from src.gen.grade_gen.state import render_json
from src.gen.task_contract import OUTCOME_CONTRACT, render_design_note


def shared_task_context(ctx) -> str:
    """Cache-shared prefix for ContractReview, GradeImplement, and GradeAudit."""
    return f"""You are one agent in the GradeGen grading pipeline. The shared task context comes first; your specific role and rules follow at the end.

# Initial State
{render_json(ctx.initial_state)}

# State Input Contract
initial_state and final_state are dictionaries mapping exact environment names to
state dictionaries, as shown above. Access the required environment by its explicit
key. They are not model objects or bare environment payloads; do not infer a namespace
by scanning for familiar field names or add adapters for unsupported input shapes.

# Evidence Schema
{ctx.evidence_schema}

{TRAJECTORY_CONTRACT}"""


def query_block(ctx) -> str:
    """One shared authorization and evidence contract for every grading role."""
    block = f"# Query\n{ctx.query}"
    block += f"\n\n# Committed Conversation\n{ctx.history or 'None'}"
    block += f"\n\n# Phase Boundary\n{ctx.phase_scope or 'No lifecycle phase boundary supplied.'}"
    block += f"\n\n# Private Design Note\n{render_design_note(ctx.design_note)}"
    block += (
        "\n\n# Expected Untouched-State Check Results\n"
        + render_json(ctx.noop_check_results)
    )
    block += f"\n\n{OUTCOME_CONTRACT}"
    return block


def get_contract_review_agent_instructions(
    context: RunContextWrapper,
    agent: Agent,
) -> str:
    """Build task-scoped instructions for ContractReviewAgent."""
    del agent
    ctx = context.context
    return f"""{shared_task_context(ctx)}

{query_block(ctx)}

# Frozen Decision Sketch
{render_json(ctx.decision_sketch)}

{CONTRACT_REVIEW_AGENT_PROMPT}"""


def get_grade_implement_agent_instructions(
    context: RunContextWrapper,
    agent: Agent,
) -> str:
    """Build contract-scoped instructions for GradeImplementAgent."""
    del agent
    ctx = context.context
    return f"""{shared_task_context(ctx)}

{query_block(ctx)}

{GRADE_IMPLEMENT_AGENT_PROMPT}"""


def get_grade_audit_agent_instructions(
    context: RunContextWrapper,
    agent: Agent,
) -> str:
    """Build contract-scoped instructions for GradeAuditAgent."""
    del agent
    ctx = context.context
    return f"""{shared_task_context(ctx)}

{query_block(ctx)}

{GRADE_AUDIT_AGENT_PROMPT}"""
