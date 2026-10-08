"""Dynamic instructions for the GradeGen pipeline.

Every agent starts with a byte-identical shared context block so the provider
prefix cache can serve it across both grading agents within one task.
"""

from agents import Agent, RunContextWrapper

from src.gen.grade_gen.prompts import (
    AUDIT_AGENT_PROMPT,
    GRADE_AGENT_PROMPT,
    TRAJECTORY_CONTRACT,
)
from src.gen.grade_gen.state import render_json
from src.gen.task_contract import OUTCOME_CONTRACT, check_phrase, render_checks


def shared_task_context(ctx) -> str:
    """Cache-shared prefix: must stay byte-identical across both grading agents."""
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
    block += f"\n\n# Checks\n{render_checks(ctx.spec)}"
    if ctx.evidence:
        phrases = {check_id: check_phrase(item) for check_id, item in ctx.evidence.items()}
        block += f"\n\n# Request Phrase per Check\n{render_json(phrases)}"
    block += (
        "\n\n# Expected Untouched-State Check Results\n"
        + render_json(ctx.noop_check_results)
    )
    block += f"\n\n{OUTCOME_CONTRACT}"
    if ctx.noop_evidence:
        block += f"\n\n# Untouched-State Judge Rationale\n{ctx.noop_evidence}"
    return block


def get_grade_agent_instructions(
    context: RunContextWrapper,
    agent: Agent,
) -> str:
    """Build contract-scoped instructions for GradeAgent."""
    del agent
    ctx = context.context
    return f"""{shared_task_context(ctx)}

{query_block(ctx)}

{GRADE_AGENT_PROMPT}"""


def get_audit_agent_instructions(
    context: RunContextWrapper,
    agent: Agent,
) -> str:
    """Build contract-scoped instructions for AuditAgent."""
    del agent
    ctx = context.context
    return f"""{shared_task_context(ctx)}

{query_block(ctx)}

{AUDIT_AGENT_PROMPT}"""
