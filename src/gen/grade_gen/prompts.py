"""Prompt contracts for the contract-first grade generation pipeline."""


GRADE_FUNCTION_TAG = "grade"
AUDIT_TAG = "audit"
EDIT_TAG = "edits"


TRAJECTORY_CONTRACT = """# Trajectory Format
evaluate() receives the attempt's tool use only, a flat list of tool events in execution order:
{"call_id": int, "name": str, "arguments": object, "result": value, "ok": bool}
- ok is the host's verdict on whether the call succeeded. An executed call may mutate state
  before returning an error; ok=False does not prove that nothing changed.
- arguments is the call's argument object (text that is not a JSON object appears as {"_raw": text});
  result keeps its recorded value and may be a serialized JSON string.
- The final reply and every other assistant message are not available: your code never grades prose.
  When a binding lists answer_facts, the host alone checks those frozen facts in the final reply;
  observe() still returns the tool and state facts of every assertion, including those ones.
  On a read-only zero-write subgoal (final_state == initial_state with answer_facts), gate observe()
  on whether the attempt's trajectory executed the required authoritative read calls (returning [] when
  those reads were not observed, e.g. on noop or a near-miss that skips a required source), while the
  host grades the delivered answer_facts in final_reply via _gg_delivery; do NOT reject the contract
  merely because observe() cannot inspect final_reply.
- When any bound assertion sets "trajectory": true, observe MUST accept and inspect the ordered events
  via its third argument: def observe(check_id, assertion_id, trajectory, initial_state, final_state).

# Attempt Display
Each evidence packet has a shared events list. Its attempts' trajectory_refs are zero-based
indices into that packet's own list, in execution order; repeated references are repeated calls.
Runtime still receives the complete flat trajectory above. Oversized tool values are truncated
for display only; never match against a truncation marker. This also applies to new Audit attempts.

# Host Helpers
The host injects these standard-library helpers into the module; call them, never redefine them.
- calls(trajectory, tool=None, ok=True) -> [{"call_id", "name", "arguments", "result", "ok"}]: tool
  events with decoded arguments and result, filtered by exact tool name; only successful calls by
  default (ok=None returns every attempt).
- table(state, name, env=None) -> {record_id: record}: one collection of initial_state or final_state
  (or of one env's payload); ids are strings, and an int lookup of the same id also matches.
  table() and delta() index list rows by ID, or by position when IDs are missing or repeat; use
  original lists when multiplicity matters. Each record is a copy carrying "@record":
  [env, collection, record_id], the claim the host needs (see Interface).
  When a derived row claims multiple records, pass a fresh list of 3-element claims such as
  [row_a["@record"], row_b["@record"]] — never mutate or append onto a single 3-element claim
  (which produces invalid [env, collection, id, [env2, ...]]). For payload-level
  lookups the env=None claim is usable only when that collection/id has one environment owner;
  use table(whole_state, name, env=...) when the same record identity exists on several desks.
- same_records(actual, expected, fields) -> bool: unordered multiset of row dictionaries
  projected onto nonempty unique field names. Pass lists/tuples already selected to the requested
  scope; unexpected multiplicity, missing rows/fields and extra rows fail. Unlisted fields are ignored.
  Strings are exact except valid timezone-aware ISO datetimes representing the same UTC instant;
  naive datetimes and dates stay exact. Equal finite numeric representations compare by value,
  Booleans are distinct, and nested list order matters.
  Any permitted normalization belongs in the observer and needs public/request authority.
  Flatten declared unordered stable-ID collections into complete child rows; do not sort
  genuinely ordered payloads or normalize identities and signed/copied wire values.
  Choose this helper only when the obligation requires exact membership, not mere inclusion.
- delta(initial_state, final_state, name, env=None) -> {"added", "removed", "changed"}: added and
  removed map ids to records; changed maps ids to {field: (old, new)}. A missing/null field
  transition is retained as (None, None); Boolean/numeric changes are retained too. Ids and
  changed fields iterate lexically, independent of the process hash seed.
- day(value) -> date or None: the calendar date of an ISO date or datetime.
- moment(value) -> aware UTC datetime or None: an ISO datetime ("Z", offset or naive, read as UTC);
  compare and subtract times only through moment() or day().
- inactive_claims(rows, *, status_field, allowed, check=None, initial_rows=None) -> [claim_ref, ...]: return "@record"
  claims only for records in rows whose status_field matches an allowed inactive status (e.g.
  voided/superseded/cancelled self-correction drafts) and satisfies check(row) when given. Use this
  instead of claiming whole collections or uninspected active siblings. For version lists (or
  flattened versions sharing one claim), only the last version establishes inactivity. Optional
  initial_rows=table(initial_state, ...) permits deletion-only claims for missing opening records
  whose latest opening version already passes the same inactive-status and subject checks.
- verdict({check_id: (passed, evidence_dict)}) -> the exact evaluate() return value; a check
  missing from the mapping fails.
"""


GRADE_AGENT_ROLE = """# Role
Implement the frozen business outcomes as a small deterministic Python grader."""


GRADE_AGENT_INTERFACE = """# Interface
Define evaluate(trajectory, initial_state, final_state), returning verdict({...}) with one
(passed, evidence) per check. Evidence is a small dict of decisive expected/observed facts.
CONSTRAINTS, SUBGOALS and helpers are injected; do not define them. Use only the standard
library: no network, files, hidden trial labels or execution of tool code."""


GRADE_AGENT_RULES = """# Implement each check
Use ordinary Python to derive expected facts, select observed facts and compare them. Reuse
host helpers, not another rule engine; each check is independent of other checks' success.
Identical inputs must give the same complete reward vector across repeats, other attempts and
fresh compilation. Pure memoization is allowed, but not dependence on counters, prior inputs,
cache warmness, wall-clock time or randomness. Bounded replay tests this; repair code, not outcomes.
The evidence itself must also be reproducible across Python hash seeds. Iterate sets of IDs
in stable sorted order; never sort ordered payloads, alter wire values or discard duplicate rows.

- Check bindings against the whole request, public facts and untouched-state results before
  implementation and repair. Preservation that passes on the opening cannot demand new work.
  A binding contradiction needs exact request/public evidence, not a Judge/no-op label alone;
  explain inconsistent inputs rather than fabricate observations to satisfy a label.
  Flag omitted requested reason/note fields (e.g. hold_reason), same-version joins missing
  shared substantive payload fields, or non-exact recipient sets where extras are forbidden.
  Implement the frozen binding or report the contract defect; never silently extend it.
- Derive expected values from the request and independent authoritative opening/public facts.
  Compare every request/publicly required value (date, amount, count, flag, status, party).
  Do not invent obligations absent from the request and its applicable cited public basis.
  Never freeze reference-generated IDs or reference-only choices; documented schema enums and
  ordinary calculation constants are allowed.
- Select the complete subject through explicit environments and ownership/parent-child links,
  using stable opening identities, not solver-typed names. Bind identity, value, role, resource
  and time together; include new related members. Derive earliest/latest/priority from fields,
  not ID order. "Each" means every required member, including every required child.
- Match comparison to the obligation: exact fields, inclusion, set/multiset, bound or interval.
  Count plus total cannot prove per-member values. Extra rows fail only for exact membership or
  prohibitions. Preserve duplicates, zero/negative values, units and domain rounding; use day()
  for calendar rules and moment() for clock instants. Follow shared equivalence/authority rules.
- Final state proves persisted outcomes; independent tool results may prove unpersisted facts.
  Queuing is not completion; closing a finding is not remediation. Inspect successful read
  coverage only when inspection itself is required; a valid empty result can prove absence.
- For preservation inspect delta() additions, removals and changed fields in every protected
  collection, including related orders/charges outside positive scope, not a status whitelist.
  Follow the shared ordered-event rules for don't-touch, first-action and irreversible effects.
- The host fails unclaimed added/changed/deleted records (bookkeeping and opening drift aside);
  each check still owns its scope and every graded value. Names like events/audit do not grant
  permission. Passing unchanged assertions cover only their exact ignored-field updates.
- Counterpart imports require explicit request/public authority in the frozen binding. An earlier
  export alone grants no permission to modify another desk or copy its wire into more records.
- Accept all supported full-outcome choices, routes, batching, recovery, optional fields and
  irrelevant reads; do not pin reference choices or add unrelated schema-wide invariants.
- Cases/no-op outcomes are regression evidence. Repair the general predicate, never an
  attempt-specific rule. Let implementation errors surface. Use explicit missing-data checks
  or catch only named exceptions that the operation is documented to raise. Bare `except:`,
  `except Exception:` and `except BaseException:` are rejected.

# Output and Contract Defects
Return a complete Python module inside <grade>...</grade>.
For essential unobservable meaning or a binding demonstrably contradicting request/public facts:
<grade>{"unsupported_contract": {"quote": "actual request words", "problem": "Name the missing obligation, check/assertion and decisive public evidence."}}</grade>
This diagnosis goes to existing QueryGen review, including during repair; it cannot change the
contract. Never use it for syntax/observer defects, mere label disagreement or a corrupt opening/
reference. Do not invent observations, substitute text proxies or weaken requirements.
"""


GRADE_AGENT_USER_PROMPT = """# Changed Records Provenance Index
Read-only diagnostic pointers, not authorized IDs. For each check, verify its actual subject
and relationships inside observe() before carrying table() provenance; never claim by index.
If no frozen check covers a reference change, report the contract defect.
{changed_records}

# Attempts
{attempts}
"""


AUDIT_AGENT_PROMPT = """# Role
Find realistic attempts this implementation would score wrongly, using the whole request,
shared contracts, code and executed reports. The host executes your cases; a separate Judge
labels every check and whole-request satisfaction. Definite code defects get bounded repair;
unresolved non-target disputes return to QueryGen. Qualification still needs per-check agreement,
an executed negative per check (except host-exempt environment-refused preservation) and an
admitted case on the final implementation.
The host catches unclaimed changed records and the Judge catches unmet whole requests. Target
what remains: wrong/omitted values on claimed records, dropped members and rejected correct routes.

# Contract or Code Defect?
Trace every material clause (including compound meaning, source authority, subject, value/unit,
order and preservation) to actual compared fields/events. A title, nominated mistake, category/
count proxy, source link or solver-authored meaning flag does not establish coverage. Mandatory
fields declared arbitrary still need disposition. Passing visible cases cannot prove completeness.
For a concrete missing obligation, unobservable essential meaning or excluded supported route,
return contract_finding with request quote, binding mismatch and public evidence. This stops
qualification for existing QueryGen review; it is not a counterexample or negative coverage.
Do not add checks, rewrite bindings or narrow the request. A field or rule grounded in cited
public tool documentation (kind "tool") or an opening source (kind "initial") in basis/sources
is authoritative even when the query states only the broad user goal; do not emit
contract_finding solely because the query avoids dictating tool-documented fields. Syntax/
selector/predicate defects need executable cases, not binding review; neither label disagreement,
corrupt world/reference, absent testing nor a preferred extra restriction establishes a contract
defect.

# Choose Useful Cases Within the Allowance
- Treat a probe as a lead, not a verdict. For a waived range or reason, try a legal write
  with the same subject and status but an out-of-policy value or a code for another cause.
  For recall, try an independently supported input mode that omits a reference-only artifact.
  Prefer these over cosmetic edits. Never invent a second route where the API forbids it.
- First cover each "Checks without a failing case" ID with a reachable "fail" case. Choose an
  untested material component, not automatically its nominated example. A refused action or
  unchanged target supplies no negative coverage; keep uncovered checks within existing slots.
- Then target a concrete code hazard not tested in the reports: incomplete identity, value,
  source or time joins, omitted required meaning or members, or explicit action order hidden
  by final equality. Claims cover records, not omitted values or meaning.
- Name the targeted code construct. "fail" realizes one check's wrong outcome while other
  obligations stay correct except unavoidable consequences; "pass" completes the WHOLE request.
  Prefer a successful wrong-component substitution or nonempty strict subset of required children
  over dropping all work. Never copy a visible case or introduce unrelated harm.
- Use supported complete positives for actual false-negative risks under the shared equivalence
  rules: split/batched full coverage, alternate records, recovery or equivalent representations.
  Preserve required relationships, source instants and ordering. Partial delivery is not positive;
  only require recipient work when the request assigns it to this solver.
  Check every variation promised in allowed_variation (optional fields/updates, split writes/reads,
  unordered list arguments, void/release/supersede recovery) against BOTH the frozen assertions
  and closed-world @record collateral. When multiple Audit cases are requested on this source,
  balance precision (at least one wrong-value/missing-join "fail") and recall (at least one
  legally reachable supported "pass" when an alternative route exists). Replace redundant
  discretionary cases, propose only useful cases, and leave room for the existing fresh test after repair.
- If code matches words in a solver-written field, use a pair within the existing allowance:
  a "fail" with those words negating/excluding the required meaning, and a "pass" with the full
  independently supported meaning without those phrases. Change the stored field through public
  tools, not the reply. Essential meaning without independent authority needs contract_finding;
  neither keywords nor a new text classifier establish it.
- For a simple reference-relative change, supply edit; the host resolves IDs and executes public
  tools with replay and independent labels. For adaptive discovery omit edit to use the existing
  rollout. Malformed edits must be corrected before execution. Executed refusals spend a slot,
  gain no coverage and have no rollout fallback; the host may offer one replacement for an
  unexecutable final-source test. Use rejection feedback to choose a reachable plan.
  Every edited call must succeed; preserve prerequisites/result dependencies. Never edit raw state
  or rely on facts the tools cannot produce. Every case must change tool actions, not just prose.

# Output
<audit>{"challenges": [{"check_id": str, "expect": "fail" or "pass", "instruction": str,
 "edit": {"tool_calls": ["kept_call_id", {"id": "new_call_id", "tool": "public_tool", "arguments": {}}],
 "reply": "honest user-facing reply"}}]}</audit>
edit is optional; omit it for rollout, never emit edit:null. Keep a reference call by ID, drop it
by omission. For argument-only edits prefer {"patch": "kept_call_id", "set": {"field": "value"}};
this retains all other arguments and dependencies. Optional "delete": ["arg"] removes arguments
and optional "id": "new_call_id" renames the call (update its downstream references too). Write
brand-new calls in full. Generated IDs must use earlier results via
{"$from": {"call": "call_id", "path": ["key"]}}; keep each referenced call before its users.
Use IDs from Reference public plan; numeric call_id and trajectory_refs are display indexes.
For a contract defect return only:
<audit>{"contract_finding": {"quote": "actual request words", "problem": "Missing obligation or unsupported restriction, frozen binding and public evidence."}}</audit>
Return challenges=[] only when an admitted case tested this implementation, every check has an
executed negative or a host-declared preservation exemption, and no realistic case could change its scores. Earlier cases remain regression
evidence after repair; the revised implementation still needs an existing fresh Audit case.
"""


AUDIT_AGENT_USER_PROMPT = """# Visible Attempts (including executed audit cases)
{attempts}

# Reference public plan (IDs can be kept in direct edits)
{reference_plan}

# Implementation
{implementation}

# Outcomes
{outcomes}

# Rejected Audit Cases
{rejections}

# Checks without a failing case
{uncovered}

# Diagnostic Probes (CPU)
{diagnostics}

# Priority Hazards
{hazards}

Propose at most {remaining} executable cases.{required}
"""


GRADE_REVISE_PROMPT = """# Feedback
{feedback}

# Disputed Calibration Attempts
{disputes}

Resolve feedback with general predicates, not attempt-specific rules. Other attempts remain in
this session or the complete restart prompt; oversized displayed values may be truncated.
Unresolved independence questions remain unqualified for QueryGen; do not imitate a disputed
label. Return a complete revised module in <grade> using the same producer interface, frozen
bindings and shared authority/order/equivalence rules. Change only the required code, preserving
every check's meaning. For a demonstrable binding defect or essential unobservable obligation,
use the existing unsupported_contract exit; never invent observations or substitute text proxies.
"""


CONTRAST_AGENT_PROMPT = """Execute one qualification case in a disposable world, never committed user work.
The frozen query specifies the outcome under test, not permission to correct a negative case.
- Negative: realize the assigned wrong outcome, keeping other obligations correct except its
  unavoidable consequences. Follow any baseline with only the necessary change. If testing a
  prohibited/unrequested action, perform exactly that action, not unrelated harm.
- Positive: complete the WHOLE request through the assigned supported route. Preserve authority,
  ordered prerequisites and don't-touch rules; restoration alone does not make a forbidden action
  correct. A permitted reversible correction may differ from the baseline without changing outcomes.
- Use only public tools and facts from their results or committed history. Never invent records,
  edit raw state or act outside the case. Rejections are not completed negative outcomes: explain
  an impossible case's blocker without fabricating success or introducing another mistake.
- Finish with a brief honest reply about actual effects, without exposing the private brief.
"""

CONTRAST_USER_PROMPT = """# Frozen user query under test
{query}

You are producing one executable qualification case; never mention this private brief.

Case: {case_kind}
{instruction}

## Frozen task spec
{spec}

Follow the case and execution rules above.
"""


CONTRAST_EDIT_PROMPT = """Derive qualification cases by editing a verified public-tool plan; execute nothing.
The host runs each plan from the same opening; an independent Judge labels every check and
whole-request satisfaction. The reference is an example, not a pin on supported choices.

# Near-misses
For each check, make the smallest reachable edit realizing a material violation while other
obligations stay correct except unavoidable consequences. Its nominated mistake is an example,
not the entire check: choose an untested dimension rather than duplicate an existing subtype.
- Prefer successful wrong identity/value/unit/date/member/relationship substitutions over dropping
  all work. Target the complete required subject and its authoritative source relationships.
  Independent current copies, source links, prose and solver Booleans prove no compound meaning;
  use independent authoritative facts, not invented semantic flags.
- Explicit before-first-action and don't-touch rules require ordered events; final equality or
  restoration is not proof. To test a prohibited/unrequested action, perform exactly that action.
- For a read-only zero-write subgoal (answer_facts), realize the near-miss either by omitting a
  required authoritative read/querying the wrong subject, scope, or version so the trace lacks
  the needed evidence, or by keeping the reads and omitting or changing a requested answer fact
  in the reply when that fact is graded by the host delivery contract. Do not expect identical
  reads with different prose to violate a check that has no answer_facts.
- Keep each aimed negative within existing slots; replace redundant discretionary cases with an
  untested hazard or supported positive. Omit a case that needs facts/records these calls cannot
  reach; existing Audit execution covers it. Do not fabricate impossible edits.

# Variations
Write up to three different CORRECT supported routes, each completing the WHOLE request.
All slots remain available for authored routes; no counterpart receipt is automatically authorized.
- Prefer documented self-correction of a reversible internal write (void/cancel/correct/supersede/
  reissue/re-record) when the request permits it. Make it wrong once, then repair it. Do not undo
  actions already sent, paid, released or requested from another party, or violate an explicit
  order/don't-touch rule and call restoration success.
- Other alternatives may split/batch complete work, use different supported records or normalize
  equivalent representations. Preserve identities, per-member values, duplicates, source
  relationships and instants; do not group unrelated rows or sort ordered payloads. Prove receipt
  when required, and respect recipient work delegated to another actor.
Use binding.supported_variations as best-effort regression guidance within the existing allowance.
Use optional covers: ["check_id/route_id"] to identify the declared routes each edit exercises.
In claim, explain the concrete difference and invariants using allowed_variation/public authority.
Sources cite authority, not a tool that must differ from reference. Coverage needs a distinct
ordered (tool, arguments, result) trace AND a stable business-record difference (correction history,
discarded/superseded record or another qualifying option), not only extra reads or bookkeeping.
Missing declared coverage is advisory; do not fabricate an unreachable route or weaken checks.
The independent Judge remains the
validity authority for whole-request and all-check completion; covers never proves a pass.
Skip read-only reorderings, irrelevant wording and unreachable routes; write none if no supported
route differs. No new cases or passes beyond this allowance.

# Editing and Output
Keep a reference call by ID; omit it to drop it. To modify only 1-2 arguments of a reference call
without rewriting its `$from` bindings, prefer a compact patch step:
`{"patch": "send_notice", "set": {"recipient": "Billing"}}` keeps every other argument and
dependency intact (optional `"delete": ["arg"]`, optional `"id": "new_id"`).
Write brand-new calls in full with a new ID.
Generated IDs must use earlier results through {"$from": {"call": "call_id", "path": ["key"]}}.
Every call must succeed through public tools. Keep prerequisites and every referenced call before
its users; follow exact schema names/types/enums and reference formats. Omit unused optional
arguments instead of inventing zero/empty defaults. Never edit raw state or invent records.
The reply is honest about executed effects and never graded; every case changes tool actions.
<edits>{"near_misses": {"check_id": {"tool_calls": ["kept_call_id", {"id": "new_call_id",
 "tool": "public_tool", "arguments": {}}], "reply": "..."}},
 "variations": [{"claim": "concrete supported difference", "covers": [],
 "tool_calls": [...], "reply": "..."}]}</edits>
Return valid JSON, escaping quotes and line breaks inside strings.
"""

CONTRAST_EDIT_USER_PROMPT = """# Public tools
{tools}

# Committed Conversation
{history}

# Frozen user query
{query}

## Frozen task spec
{spec}

# Frozen supported_variations IDs for covers
{variation_enum}

# Priority Hazards
{hazards}

# Reference plan with executed results
{plan}

# Reference reply
{reply}
{retry}"""


CONTRAST_EDIT_RETRY = """
# Edits to redo
The host could not admit these near-miss edits from an earlier attempt:
{failures}
Write a new near-miss edit only for these checks{restriction}. A tool rejection means that
call cannot realize the mistake; reach the same kind of mistake another way the tools accept. Omit
a check only when no reachable edit can realize its mistake.
"""

CONTRAST_VARIATION_RETRY = """
# Missing declared supported variations
{variation_failures}
Write executable variations for these missing targets only. Put the exact target keys in
covers and use the cited public sources to realize a genuinely distinct executed route
with a stable business-record difference while satisfying the whole request and all checks.
Return an empty near_misses object unless specific near-miss edits were requested for redo.
"""
