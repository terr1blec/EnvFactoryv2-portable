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
from src.gen.task_contract import OUTCOME_CONTRACT, render_checks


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
        block += f"\n\n# Request and Public Basis per Check\n{render_json(ctx.evidence)}"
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
    from src.gen.grade_gen.bindings import bound_evidence
    interface = """# Interface
Define observe(check_id, assertion_id, trajectory, initial_state, final_state).
Return a LIST of dictionaries containing the frozen fields for that assertion.
The host owns evaluate, comparison operators, expected rows and per-check aggregation.
Do NOT define evaluate, verdict replacements, CONSTRAINTS or SUBGOALS.
unchanged assertions execute entirely in the host; observe is never called for them.
For other assertions select the COMPLETE observed scope from authentic state/events, using the
declared subject/joins. Return actual stored values, never expected literals masquerading as
observations. Missing business fields fail; malformed output is a verifier error.
Only normalize representations when allowed_variation and the public basis justify it.
Do not truncate phone identity, discard currency/units, omit extras, or hide bad values.
For derived decisions use the frozen scope/basis and opening input facts. Such selection and
derivation remain your responsibility: the fixed comparison cannot correct a wrong selector.
Return the complete module inside <grade>; this interface also applies to every repair.
"""
    prompt = GRADE_AGENT_PROMPT
    if bound_evidence(ctx.evidence):
        head, _, rest = prompt.partition("# Interface")
        _, _, rules = rest.partition("# Implement each check")
        prompt = head + interface + "\n# Implement each check" + rules
    return f"""{shared_task_context(ctx)}

{query_block(ctx)}

{prompt}"""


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
