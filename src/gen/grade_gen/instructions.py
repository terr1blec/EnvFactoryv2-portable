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
from src.gen.task_contract import EVIDENCE_RULES, OUTCOME_CONTRACT, render_checks


def shared_task_context(ctx) -> str:
    """Cache-shared prefix: must stay byte-identical across both grading agents."""
    return f"""You are one agent in the GradeGen grading pipeline. Verify the requested business outcome from authentic evidence; your role follows the shared context.

# Evidence and Authority
Runtime inputs are initial_state, final_state and ordered tool events; the final reply is absent.
The fixed request, committed history, public tool contracts and reviewed bindings establish
authoring authority, not extra runtime inputs. Candidate tool arguments or solver-written readback
cannot prove an independent fact. Stored state proves outcomes; use events when required order,
prohibited attempts or irreversible effects cannot be established from final state alone.
Missing required business facts in a complete capture fail; broken capture or evaluation is an
error, not a business verdict. An essential unobservable obligation is an unsupported contract,
never permission to omit it.

# State Input Contract
initial_state and final_state map exact environment names to state dictionaries.
Use explicit environment keys; do not infer namespaces or adapt unsupported input shapes.

{TRAJECTORY_CONTRACT}

{OUTCOME_CONTRACT}

{EVIDENCE_RULES}

# Evidence Schema
{ctx.evidence_schema}

# Initial State
{render_json(ctx.initial_state)}"""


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
Their literal where equalities cannot express a dynamic ownership join. If the request protects
new related records that such a frozen selector omits, return unsupported_contract for QueryGen
rebinding. A rows_equal assertion with expected=[] can already represent a dynamically selected
set of prohibited additions/events; return every actual violation row, not a fabricated empty set.
For other assertions select the COMPLETE observed scope from authentic state/events, using the
declared subject/joins, including relevant added, removed or reparented members. Return actual
stored values, never expected literals or only the good rows after filtering adverse members.
Normalize only when allowed_variation and public basis justify it; preserve full identity,
currency/units and time relationships. Missing business fields fail; malformed output is an error.
For derived decisions apply frozen scope/basis to observed facts using independent authoritative
inputs. The host comparison cannot correct a wrong selector or invented decision fact.
Claims: every observed row that describes a stored record keeps that record's "@record" value
(table() rows carry it; copy it when you build a new row). A row derived from several records
gives a list of their "@record" values. The host fails any record an attempt adds, changes or
deletes that no observed row claims, so a selector that misses an extra or changed record in its
scope fails the attempt instead of passing it. Claim only the records the assertion actually
selects; "@record" is never compared and never replaces a frozen field.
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
