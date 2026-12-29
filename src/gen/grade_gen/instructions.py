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
wire values, currency/units and time relationships. Observe declared unordered stable-ID children
as complete business-ID rows, iterating sets of IDs in stable sorted order across Python hash
seeds. Preserve duplicate rows, raw values and genuinely ordered payloads. Missing fields fail;
malformed output is an error.
For joins/derived predicates, apply the frozen basis to independent authoritative inputs in
ordinary Python. When a frozen expected=[] assertion represents violations, return every actual
mismatch with decisive stored values and claims, preserving copied fields and source instants.
Do not invent decision Booleans, expected payloads or an empty list because endpoints separately
look valid: the host cannot fix a wrong selector or predicate. Never override frozen assertions.
Claims: keep a stored record's "@record" (table() supplies it) when constructing observed rows.
A multi-record row lists every contributing "@record", including intended recipients for receipt.
When joining two peer records (e.g. sender and receiver copies) into a single observed row, verify
that EVERY contributing peer record is present and agrees on every compared field — never return
fields copied solely from the first/primary record while silently ignoring a missing or disagreeing peer.
Claim only records selected and substantively checked by that assertion; never attach a whole
collection or uninspected siblings to silence collateral failures. For verified inactive
self-correction drafts (e.g. voided/superseded/cancelled), attach inactive_claims(rows,
status_field=..., allowed=..., check=...) instead of claiming active siblings. Check the current
version's inactivity and subject, not an old inactive version. Reading a record does not authorize
changing it. For an expected=[] assertion, verified claims may be returned separately as an
exact {"@record": [claim_ref, ...]} row alongside any actual violation rows. The host ignores
only that exact claim-only shape in fact comparison, not rows missing some business fields.
Use initial_rows=table(initial_state, ...) in inactive_claims for deleted opening drafts only
when their opening status and scope already permit deletion. Never claim deleted active work.
When a frozen binding's allowed_variation explicitly permits an optional update on a named target
or an inactive/released/superseded recovery record, emit a scoped {"env", "collection", "id",
"fields", "ops"} or inactive_claims(...) reference for that exact permitted variation so the host's
closed-world collateral check does not reject a valid solver; if an allowed_variation promise
contradicts a frozen assertion, report unsupported_contract. When allowed_variation permits split
writes/reads or incidental ordering of an unordered list field, aggregate split coverage or
canonicalize the unordered list in observe() instead of pinning one combined range string or order.
Passing unchanged assertions automatically cover only ignored-field updates on their exact
protected records; they do not authorize added/deleted siblings or unrelated fields.
The host fails unclaimed added/changed/deleted records. Compare each required value on its
actual subject, including nulls, supplied identities and complete nested children; declare only
genuinely arbitrary fields unbound. Correct dynamic mismatch predicates may return no rows.
When a check binding includes optional `any_of` alternative branches, implement `observe()` for
every `assertion_id` in both primary `assertions` and every `any_of` branch; the host evaluates
each branch independently and applies `@record` claims only from the winning branch.
Claims never replace substantive compared fields or independent source/relationship predicates.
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
