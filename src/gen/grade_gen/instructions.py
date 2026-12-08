"""Dynamic instructions for the GradeGen pipeline.

Every agent starts with a byte-identical shared context block so the provider
prefix cache can serve it across both grading agents within one task.
"""

from agents import Agent, RunContextWrapper

from src.gen.grade_gen.prompts import (
    AUDIT_AGENT_PROMPT,
    GRADE_AGENT_INTERFACE,
    GRADE_AGENT_ROLE,
    GRADE_AGENT_RULES,
    TRAJECTORY_CONTRACT,
)
from src.gen.grade_gen.state import render_json
from src.gen.task_contract import EVIDENCE_RULES, OUTCOME_CONTRACT, render_checks


def shared_task_context(ctx) -> str:
    """Cache-shared prefix: must stay byte-identical across both grading agents."""
    return f"""You are one agent in the GradeGen pipeline; your role follows the shared context.

# Runtime and Authority
Only initial_state, final_state and ordered tool events reach the grader; the final reply is absent.
The request, committed history, public contracts and reviewed bindings are authoring authority,
not extra runtime inputs. Missing business facts in a complete capture fail; broken capture or
evaluation is an error. Essential meaning without a faithful observable predicate is unsupported.
Apply the shared contracts below to the whole request, including compound clauses. Authority
must be independent of solver writes and match the actual institution/subject it authorizes;
matching corrupted copies, solver readback, nonempty prose or semantic Booleans prove no meaning.
Use structured facts or independent authoritative copying with publicly supported paraphrase rules.
The reference is an example, not truth: check public unique identity/version rules across aliases
and current/history rows. A corrupt opening/reference is not repaired by weakening checks.

# Order and Supported Equivalence
Explicit before-first-action and don't-touch rules require ordered executed-event evidence;
final equality or restoration cannot prove compliance. Inspect failed calls when relevant: they
may mutate state, but a rejected attempt fails only when attempts themselves are prohibited.
Match prerequisites to the same business identity and the action they must precede. Allow
supported recovery, split/batched work and alternate records when they complete the whole
request without violating explicit order, prohibitions or irreversible effects. Preserve full
per-member values, multiplicity and source relationships; independently valid endpoints alone
do not establish a required join.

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
Define observe(check_id, assertion_id, trajectory, initial_state, final_state): return a LIST of
dictionaries with that assertion's frozen fields. The host owns evaluate, comparisons, expected
rows and aggregation; do not define evaluate, verdict replacements, CONSTRAINTS or SUBGOALS.
Use only the standard library: no network, files, hidden labels or execution of tool code.
unchanged assertions run entirely in the host. Their literal where equalities cannot express
dynamic ownership: if they omit newly related protected records, report unsupported_contract
for QueryGen rebinding. By contrast, rows_equal with expected=[] supports dynamic violations.
Select the complete frozen subject/joins from authentic state/events, including adverse, added,
removed and reparented members; return actual values, never expected literals or only good rows.
Apply normalization only with allowed_variation/public authority; preserve exact identities,
wire values, currency/units and time relationships. Optional unordered_fields on a row assertion
selects projected list fields whose outer membership is an unordered multiset; return the complete
actual list, including duplicates. Unlisted lists and nested ordered payloads stay ordered. Missing
fields fail; malformed output is an error. Never globally sort arrays to fit expected values.
For joins/derived predicates, apply the frozen basis to independent authoritative inputs in
ordinary Python. When a frozen expected=[] assertion represents violations, return every actual
mismatch with decisive stored values and claims, preserving copied fields and source instants.
For a raw predecessor field, report the stored immediate predecessor, not an earlier effective ancestor
chosen to fit the expected value. A permitted recovery chain requires reviewed source-relative bindings.
Do not invent decision Booleans, expected payloads or an empty list because endpoints separately
look valid: the host cannot fix a wrong selector or predicate. Never override frozen assertions.
Record provenance: keep a stored record's "@record" (table() supplies it) on its observed facts;
a multi-record fact lists its actual contributing records. Do not attach unrelated ownership claims.
When authorized mutations have no comparison row (empty mismatch sets, unfinished drafts or recovery
history), define one top-level claim_records(check_id, trajectory, initial_state, final_state)
function returning a list of [env, collection, record_id] references from table(); do not rebind it.
The host calls it once per check, independently
of assertion success. Select only real records within that binding's request/public subject and
lifecycle scope, including linked automatic events; never the whole collection or uninspected siblings.
Do not invent fact rows, claim-only rows or successful outcomes to carry these identities. An unsent
draft may retain earned partial credit without satisfying delivery; a claim cannot satisfy a check.
Both channels use ONLY the owning binding's frozen mutations: env, collection, fields (JSON paths),
create, delete, reason. mutations=[] is read-only; paths permit descendants and "*" matches list
indices only. Every other field and record remains protected; provenance is not write permission.
For publicly permitted inactive recovery, inactive_claims checks current status; supply subject and
lifecycle checks and verify no forbidden real commitment/send occurred. A cancelled/voided label
alone proves neither ownership nor safe history. No blanket log/read-flag/history exemptions.
Compare each required value on its actual subject, including nulls, supplied identities and complete
nested children; historical unbound_fields metadata never waives required meaning or mutation restrictions.
Use instant() for canonical JSON clock values and moment() for arithmetic; never truncate fractions
with strftime. Source-linked read times must match the actual producer event, not merely fall in a
permissible interval. Claims never replace these independent source/relationship comparisons.
Return the complete module inside <grade>; the same interface applies during repair.
"""
    interface = interface if bound_evidence(ctx.evidence) else GRADE_AGENT_INTERFACE
    prompt = "\n\n".join((GRADE_AGENT_ROLE, interface, GRADE_AGENT_RULES))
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
