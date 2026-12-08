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
- The final reply and other assistant messages are unavailable. Stored text may be compared exactly
  to an authoritative source payload; arbitrary prose must not be interpreted as proof of meaning.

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
  [env, collection, record_id], or a list of such references under the SAME "@record" key for a join.
  "@records" is not a provenance channel. These identities are NOT record-wide permission;
  frozen mutations apply only to that binding's observed IDs or its explicit claim_records selection.
  For payload-level lookups env=None is usable only when that collection/id has one environment
  owner; use table(whole_state, name, env=...) when an identity exists on several desks.
- same_records(actual, expected, fields) -> bool: unordered multiset of row dictionaries
  projected onto nonempty unique field names. Pass lists/tuples already selected to the requested
  scope; unexpected multiplicity, missing rows/fields and extra rows fail. Unlisted fields are ignored.
  String values are exact, including case, punctuation and spacing; equal finite numeric
  representations compare by value, Booleans are distinct, and nested list order matters.
  Any permitted normalization belongs in the observer and needs public/request authority.
  Flatten declared unordered stable-ID collections into complete child rows; do not sort
  genuinely ordered payloads or normalize identities and signed/copied wire values.
  Choose this helper only when the obligation requires exact membership, not mere inclusion.
- delta(initial_state, final_state, name, env=None) -> {"added", "removed", "changed"}: added and
  removed map ids to records; changed maps ids to {field: (old, new)}. A missing/null field
  transition is retained as (None, None); Boolean/numeric changes are retained too. Ids and
  changed fields iterate lexically, independent of the process hash seed.
- day(value) -> date or None: the calendar date of an ISO date or datetime.
- moment(value) -> aware UTC datetime or None: an ISO datetime ("Z", offset or naive, read as UTC).
  Use it for instant arithmetic/comparison, day() for calendar rules.
- instant(value) -> canonical UTC ISO string or None: moment(value).isoformat(), preserving all
  microseconds. Use this for normalized JSON clock facts; equivalent offsets match, distinct
  fractional seconds do not. Do not hand-format instants with lossy strftime or slicing.
- inactive_claims(rows, *, status_field, allowed, check=None) -> [claim_ref, ...]: select records
  with the specified current inactive status and check(row) subject/lifecycle predicate. Only the
  last stored version establishes inactivity. Return these through claim_records for permitted
  recovery/history; the helper grants no writes and does not verify past commitment/send events.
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


GRADE_AGENT_RULES = """# Authoring order
For each frozen assertion identify authority -> subject/joins -> lifecycle scope -> actual field/event
-> comparison. Does that chain witness the duty? Changed wording is not factual truth; a producer
reference is not recipient receipt; a declared timestamp is not actual action time. If the binding
cannot witness the duty, use unsupported_contract, not a proxy or invented observation.
Otherwise return complete actual facts/identities, then select authorized intermediate records
separately through claim_records. Reuse ordinary Python and host helpers, not another rule engine;
each check is independent of other checks' success.
Identical inputs must give the same complete reward vector across repeats, other attempts and
fresh compilation. Pure memoization is allowed, but not dependence on counters, prior inputs,
cache warmness, wall-clock time or randomness. Bounded replay tests this; repair code, not outcomes.

- Check bindings against the whole request, public facts and untouched-state results before
  implementation and repair. Preservation that passes on the opening cannot demand new work.
  A binding contradiction needs exact request/public evidence, not a Judge/no-op label alone;
  explain inconsistent inputs rather than fabricate observations to satisfy a label.
- Observer truth is independent of semantic labels. For a direct stored-row projection, return
  actual identities/nulls even if an accepted case then fails the frozen comparison. A proven
  source/observation discrepancy is GradeGen-owned implementation feedback, not permission to
  fit labels. A binding excluding a legitimate route instead needs unsupported_contract.
  A live version 2 is still version 2: never substitute the expected version 1 or drop history
  when the frozen scope compares all versions. Preservation/cardinality coupling belongs to QueryGen
  rebinding: never hide a legitimate second row or deduplicate it to fit a singleton. Even a Judge-
  accepted correction cannot authorize fabricated observations.
  Derived/aliased fields must reflect their real source relation; @record is a claim, not proof
  that every output field is copied from that row. Bounded synthetic diagnostics alone are not
  independently judged request counterexamples.
  Independent common-setting credit may pass for two runs using the same model; report both
  actual identities (or omit identity when outside that assertion), never substitute a missing arm.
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
  Aggregate live quantity/money by authentic source identity and remedy, not record count: two
  authorized replacement increments of 2 and 4 can consume six without requiring one adjustment.
  Still reject overconsumption, mixed remedies and wrong joins; retain per-member values, duplicates,
  units and rounding. Require singleton membership only with request/public authority. Use day()
  for calendar rules, moment() for instant arithmetic and instant() for canonical JSON clock facts.
  Compare effective/latest corrected values, preserving authorized history separately. For row
  assertions, optional unordered_fields names only projected list fields with publicly unordered
  membership (multiset: duplicates still count). Return actual lists; the host compares only those
  fields without outer order. All other lists, nested payloads, required event order and text remain ordered/exact.
  Canonical clock observations and the frozen expected strings must use the same instant()
  representation, including fractional seconds. If the frozen side instead uses another spelling,
  diagnose the binding; never adjust comparisons or copy the expected spelling into observations.
  For required partial order, observe actual dependency-pair violations with call positions;
  do not pin every action's absolute position or order unrelated work to match the reference.
- Final state proves persisted outcomes; independent tool results may prove unpersisted facts.
  If any assertion sets trajectory=true, observe() must inspect trajectory or calls(trajectory, ...)
  to verify that assertion's actual events; state alone cannot prove tool execution or order.
  Queuing is not completion; closing a finding is not remediation. Inspect successful read
  coverage only when inspection itself is required; a valid empty result can prove absence.
  A source-linked read timestamp is the actual producer read event's instant, not any instant
  satisfying an ordering window. Compare complete required source facts, not a lossy category/summary.
- For preservation inspect delta() additions, removals and changed fields in every protected
  collection, including related orders/charges outside positive scope, not a status whitelist.
  Follow the shared ordered-event rules for don't-touch, first-action and irreversible effects.
- The host scopes frozen mutations to that binding's observed @record IDs and claim_records output.
  Keep facts and mutation ownership separate: select permitted unfinished/intermediate/recovery
  records through claim_records even when comparison rows are empty or the check fails. Verify
  actual subject, lineage, current lifecycle state and linked automatic effects; no whole-collection
  or inactive-status exemption. Claims preserve permitted partial work, never earn completion.
  A same-subject unsent draft -> cancelled/voided draft -> linked replacement may be permitted;
  current correction cannot erase a forbidden real send, commitment or payment. Preserve explicit
  never-attempted prohibitions using all relevant calls. If frozen mutations exclude a supported
  route, diagnose the binding rather than invent observations or suppress collateral.
  For a stored {record_id: [versions]} collection, mutation paths begin with a version-list
  index or '*' before the field name; ordinary object records have no implicit index prefix.
- Accept supported full-outcome choices, batching and recovery; do not pin reference choices.
- Cases/no-op outcomes are regression evidence, not exhaustive semantics. Repair the general
  predicate, never an attempt-specific rule. Missing decisive facts fail the relevant check.
  Do not import re, regex, fnmatch or difflib: compare structured values, not text patterns.
  Bare except, except Exception and except BaseException are rejected, including inside tuples.
  Catch only narrow expected parsing exceptions; never hide implementation errors.

# Output and Contract Defects
Return a complete Python module inside <grade>...</grade>.
For essential unobservable meaning or a binding demonstrably contradicting request/public facts:
<grade>{"unsupported_contract": {"quote": "actual request words", "problem": "Name the missing obligation, check/assertion and decisive public evidence."}}</grade>
This diagnosis goes to existing QueryGen review, including during repair; it cannot change the
contract. Never use it for syntax/observer defects, mere label disagreement or a corrupt opening/
reference. Do not invent observations, substitute text proxies or weaken requirements.
"""


GRADE_AGENT_USER_PROMPT = """# Changed Records (including partial attempts; inventory is NOT authorization)
{changed_records}
Establish public permission separately for each subject/field/lifecycle and ordered effect before
claim_records selects it. Failed completion does not forbid every draft; an identity, Boolean
vector, current inactive status or permissive API does not authorize one. Unknown authority stays
unresolved; never auto-claim this inventory or exempt all drafts.

# Attempts
{attempts}
"""


AUDIT_AGENT_PROMPT = """# Role
Find realistic attempts this implementation would score wrongly, using the whole request,
shared contracts, code and executed reports. The host executes your cases; a separate Judge
labels every check and whole-request satisfaction. Definite code defects get bounded repair;
unresolved non-target disputes return to QueryGen. Qualification still needs per-check agreement,
an executed negative per check and an admitted case on the final implementation.
The host catches changes outside explicit binding mutations, including unpermitted fields on observed
records; the independent binding-blind Judge catches unmet whole requests. Target missing substantive
value/join/preservation checks, unauthorized scoped effects and rejected supported full-outcome routes.

# Contract or Code Defect?
First ask: what could violate the original request while every projected field still matches?
Trace public fact/source -> subject -> actual event/recipient -> result; then inspect the current
code for the missing relation. Changed text is not source truth, declared time is not action time,
and a producer key is not recipient receipt. Missing duties need contract_finding (check_ids=[]
when uncovered), not an invented local target. Do not pin reference choices or erase authorized
partial credit; final/live outcomes, preserved history and forbidden acts are separate duties.
When `# Non-target per-check disagreements` appears (Judge=True, Grader=False on a non-target check),
inspect whether that check's frozen assertion bundles another check's independent records/fields
(e.g. an entire shared table snapshot); if so, return `contract_finding` naming the over-coupled check
rather than ignoring the disagreement and spending audit slots.
A title, source link, category/count proxy or solver-authored flag is not coverage. Fields declared
arbitrary still need disposition; passing visible cases cannot prove completeness.
Free wording is not arbitrary meaning. A reason may vary in phrasing while still needing to state
the request-grounded cause. A waiver that permits an unrelated nonempty reason has dropped that
obligation; exact producer/receiver mirroring alone cannot restore the missing meaning. If the
meaning lacks an independent structured authority, diagnose that limitation rather than add keywords.
For a concrete missing obligation, unobservable essential meaning or excluded supported route,
return contract_finding with request quote, binding mismatch and public evidence. This stops
qualification for existing QueryGen review; it is not a counterexample or negative coverage.
Do not add checks, rewrite bindings or narrow the request. A field or rule grounded in cited
public tool documentation (kind "tool") or an opening source (kind "initial") in basis/sources
is authoritative even when the query states only the broad user goal; do not emit
contract_finding solely because the query avoids dictating tool-documented fields. Syntax/
selector/predicate defects need executable cases or the authenticated observation diagnosis below,
not binding review; neither label disagreement, corrupt world/reference, absent testing nor a
preferred extra restriction establishes a contract defect.

# Ownership diagnosis (only when the host requests diagnostic mode)
Reconcile the supplied original assertion/scope, opening facts, allowed variation and semantic rationale.
Use the existing quoted contract_finding for contradictory bindings or unsupported meaning.
Otherwise return either {"diagnosis": {"owner": "unresolved", "problem": "why ownership is unknown"}}
or {"diagnosis": {"owner": "implementation", "findings": [{"diagnostic_id": "supplied id",
"assertion_id": "frozen assertion", "source_quote": "exact faulty source construct",
"evidence_quote": "exact supplied original fact", "explanation": "why this code violates the coherent binding"}]}}.
Diagnose every supplied conflict; no challenges or case credit. If captured public facts suggest a
label error rather than a selector/contract defect, supply unresolved adjudication entries with
diagnostic_id, request_quote (exact controlling request) and evidence_quote (exact immutable attempt
facts from supplied spans). A prose-only diagnosis cannot authorize re-adjudication. Distinguish a
mirror's actual producer time from a stale predecessor time, but first establish public authority
for that relationship; private expected values alone are not authority. This permits one bounded
independent review, never an automatic relabel. Unknown permission/authority stays unresolved
without adjudication. A correct observer must not be rebound to fit a false-positive label.
An agreed Boolean does not settle scope; no text classifiers. For partial_collateral_dispute,
the host has NOT established permission or an expected scalar. Return unresolved with exact
controlling request/captured fact citations for bounded independent review, or contract_finding
for a demonstrated binding defect. Do not declare implementation ownership from identity, a
completion vector, a mutation field allowance or API acceptance: none proves subject/lifecycle
permission. Without independent authorization evidence this deliberately remains unqualified.

# Observation truth during normal Audit
Selected observation_review entries are suspected real-source differences, not proved bugs.
Before qualification, account for EVERY supplied candidate exactly once in diagnostic_dispositions,
using its host ID AND an explicit `"owner"` field (`"supported"`, `"implementation"`, `"contract"`,
or `"unresolved"` — NEVER omit `"owner"` on an observation_review disposition!):
- `"owner": "supported"`: `{"diagnostic_id": ..., "owner": "supported", "assertion_id": ...,
  "source_quote": "<exact Python line from # Implementation>", "evidence_quote": "<exact compact JSON from captured source facts>",
  "public_quote": "<exact request, opening or tool rule>", "explanation": "..."}`.
  The reference expectation, a matching Boolean or the word "derived" is not authority.
  Supported differences may close on unchanged code, without an extra native case.
- `"owner": "implementation"`: include `assertion_id`, `source_quote` (from Python `# Implementation`),
  `evidence_quote`, `explanation` and `direct_copy` (`true` only for a required raw copy; `false` for a faulty derivation).
  Promotes the discrepancy to `observer_source_mismatch` for bounded repair plus fresh native Audit.
- `"owner": "contract"`: include `contract_finding` with actual request quote, public-evidence problem and the
  affected `check_ids`. Returns to QueryGen; does not repair the request.
- `"owner": "unresolved"`: include `problem`. Qualification stops; never turn missing evidence into success.
Missing, duplicate or foreign IDs are output defects. Batch candidates with the normal Audit
packet, never one agent call per field. If any ownership decision is not supported, return no
challenges. Inspect scope separately: reporting actual live v2 does not justify omitting v1 when
the assertion requires every version. Final/live rules and required history are separate duties.
For other material observations, inspect actual claimed records/successful calls and current code
even when Booleans agree. Raw differences do not establish bugs. A demonstrated invented fact
outside the selected packet can use the existing diagnosis branch, without challenges:
{"diagnosis": {"owner": "implementation", "findings": [{"trial_id": "visible attempt",
"check_id": "owning check", "assertion_id": "owning assertion", "row": 0, "field": "observed field",
"record": ["Env", "collection", "id"], "source_path": ["configuration", "actual_field"], "direct_copy": true,
"source_quote": "exact faulty current observer construct", "evidence_quote": "exact captured source fact",
"explanation": "why this material value is fabricated, not a supported derivation or normalization"}]}}.
Cite one actual claimed record, or replace record with call_id and a path into that successful event.
Set direct_copy=true only when the frozen assertion requires the actual raw source value. Use false
for a demonstrated faulty derivation/normalization and explain the public derivation authority;
raw lexical inequality alone is not evidence of such a defect. Successful-call facts are JSON-decoded.
The host authenticates the difference and attaches identities; never invent hashes or failing labels.
If this evidenced discrepancy remains ambiguous, use owner=unresolved with the same factual findings.
Diagnosis is not an executable case or negative coverage. Repair still needs a normal final-source
Audit case exercising this fact and a disposition proving the retained observation is truthful.
Do not turn an already demonstrated fabricated fact into only an expected-negative challenge.
For example, replacing a stored live version 2 with observed version 1 violates a raw version
assertion even if a separate Judge accepts the correction route. Diagnose the factual substitution
first; if truthful values exclude a supported route, that separate frozen-contract conflict must
return to QueryGen instead of being concealed by a passing semantic label.

# Proved or semantic discrepancies on final-source Audit
For retained conflicts other than observation_review, reconsider each under the CURRENT
binding/source, including reviewed rebinding. Add diagnostic_dispositions to the challenge
packet: [{"diagnostic_id": "supplied id", "assertion_id": "current assertion",
"source_quote": "exact Python line from # Implementation (never binding JSON)",
"evidence_quote": "exact current assertion/source fact",
"explanation": "why the original scope/meaning conflict is now resolved without hiding rows"}].
`source_quote` MUST ALWAYS be copied verbatim from the Python `# Implementation` code block
(even when reviewed rebinding fixed the conflict). For `evidence_quote`, use the exact text in
Current assertions or Current opening/source facts (compact JSON without spaces after ':' or ','),
not original evidence or the JSON wrapper around a packet. Preserve punctuation, backslashes and
whitespace exactly; only escape your quote as needed to encode your response JSON. A bare
resolved=true is not a disposition.
Instead of recopying current facts, you may replace evidence_quote with the displayed evidence_ref
object (address, sha256, grade_fcn_sha256), optionally adding path as JSON keys/list indices to a
smaller decisive value. The host resolves exact canonical fact bytes; do not count Unicode offsets.
Do not cite truncated displays. Original ownership diagnosis still quotes its original evidence.
Handles grant no authority and never relax current-source/attempt identity or business-string bytes.
For a repaired derivation, quote the actual current derivation and authoritative facts and explain
its validity; the host authenticates those citations, not arbitrary Python semantics. If reviewed
rebinding removed the old assertion, name its current replacement. Fresh native witnesses use their
own claimed records/successful calls, not earlier generated IDs, call positions or row order.
This does not replace executable Audit or negative coverage. If still unsupported, use contract_finding.

# Choose Useful Cases Within the Allowance
- First cover each "Checks without a failing case" ID with a reachable "fail" case. Choose an
  untested material component, not automatically its nominated example. A refused action or
  unchanged target supplies no negative coverage; keep uncovered checks within existing slots.
  When fewer than 2 distinct negative cases exist overall (e.g. a single-check task with only one
  near-miss), include at least one distinct "fail" challenge testing another failure mode.
- Then spend the remaining allowance on the highest-value missing relation, using Prior exercised
  dimensions as captured planning hints, NOT semantic coverage or authorization. Prefer factual
  contradiction with unchanged required action, actual late export with legal declared time,
  wrong recipient/source/version with valid IDs, or lossy copied payload with matching category.
  Keep other duties intact; another dropout of the same work adds little discrimination.
  Exact source copying is mechanical, not NLP. Meaning without independent structured authority
  needs contract_finding, not a waiver or keyword test. Also target forbidden intermediate effects
  hidden by restoration; claims establish neither authorization nor semantic correctness.
- Name the targeted code construct. "fail" realizes one check's wrong outcome while other
  obligations stay correct except unavoidable consequences; "pass" completes the WHOLE request.
  Prefer a successful wrong-component substitution or nonempty strict subset of required children
  over dropping all work. For incomplete delivery, retain permitted draft/contact/thread/event work
  to test earned partial credit and ownership independently of completion. Never copy a visible case
  or introduce unrelated harm.
- Use complete positives for concrete false-negative risks: publicly permitted cancelled staging
  or pre-issue voided evidence followed by a linked correct replacement, including recipient/events;
  or split consumption by the same genuine source and remedy. Preserve joins and totals. Never
  erase forbidden real commitment/send/payment history or explicit never-attempted prohibitions.
  Target concrete representation risks too: publicly set-like allergen/diet memberships while
  retaining dish/recipe order; native provider-filter normalization while retaining the same selected
  rows; source-version joins where the recipient's own revision differs. Equivalent offsets and
  current corrected records are not reference pins. Use existing slots, cite public support, and
  pair with a material wrong value, source instant or action order rather than another dropout.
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
  Check `# Visible Attempts` before proposing a challenge: never duplicate an existing trial's
  executed actions/final state, and escape every double-quote inside JSON string values cleanly.


# Output
<audit>{"challenges": [{"check_id": str, "expect": "fail" or "pass", "instruction": str,
 "edit": {"tool_calls": ["kept_call_id", {"id": "new_call_id", "tool": "public_tool", "arguments": {}}],
 "reply": "honest user-facing reply"}}]}</audit>
edit is optional; omit it for rollout, never emit edit:null. Keep a reference call by ID, drop it
by omission and write changed/new calls in full. Generated IDs must use earlier results via
{"$from": {"call": "call_id", "path": ["key"]}}; keep each referenced call before its users.
Use IDs from Reference public plan; numeric call_id and trajectory_refs are display indexes.
A global contract defect may instead stop qualification immediately, leaving all selected candidates
unresolved in the repair bank for reconsideration after QueryGen rebinding. It returns:
<audit>{"contract_finding": {"quote": "actual request words", "problem": "Missing obligation or unsupported restriction, frozen binding and public evidence.", "check_ids": ["affected frozen check"]}}</audit>
Name every affected check, including inherited checks with unsupported restrictions. Use check_ids=[]
only for a missing obligation not covered by any existing check; never invent a check or rewrite Design.
In ownership-diagnosis mode the host already associates the supplied conflicts with their checks.
Return challenges=[] only after an admitted final-source test and complete negative coverage.
Earlier cases remain regressions after repair; the revised implementation still needs its own
admitted Audit case.
"""


AUDIT_AGENT_USER_PROMPT = """# Visible Attempts (including executed audit cases)
{attempts}

# Prior exercised dimensions (captured differences, not a coverage oracle)
{exercised}

# Reference public plan (IDs can be kept in direct edits)
{reference_plan}

# Implementation
{implementation}

# Outcomes
{outcomes}

# Highest-risk material observation and captured provenance
{observation}

# Retained original discrepancies requiring evidenced disposition
{discrepancies}

# Rejected Audit Cases
{rejections}

# Checks without a failing case
{uncovered}

# Diagnostic Probes (CPU; synthetic diagnostics, not independent public counterexamples)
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
obligations stay correct except unavoidable consequences. Follow public fact/source -> subject ->
actual event/recipient -> result and isolate a missing relation, not merely a projected field. The
nominated mistake and Prior exercised dimensions are planning hints, not truth or coverage proofs.
- Prefer factual contradiction while retaining the required action, late actual export with legal
  declared time, wrong subject/source/version/recipient, or lossy payload with matching IDs/category
  over another whole-work dropout. Use only relations public tools can reach; no invented authority.
  A delivery negative can retain permitted unfinished drafts and linked events, exposing wrongful
  collateral loss of earned partial credit without claiming completion. Valid endpoints or solver
  Booleans cannot prove a required join or substitute for complete authoritative source facts.
- Explicit before-first-action and don't-touch rules require ordered events; final equality or
  restoration is not proof. To test a prohibited/unrequested action, perform exactly that action.
- Keep each aimed negative within existing slots; replace redundant discretionary cases with an
  untested hazard or supported positive. Omit a case that needs facts/records these calls cannot
  reach; existing Audit execution covers it. Do not fabricate impossible edits.

# Variations
Write up to three different CORRECT supported routes, each completing the WHOLE request. Use
fewer when no material lawful alternative exists. A partial attempt belongs among near-misses,
not full-outcome positives. Choose the credible false-negative boundary: permitted representation,
documented recovery, or source/identity/version equivalence; API permissiveness is not permission.
- Prioritize declared recovery and aggregate-consumption routes over reference reorderings.
  For recovery, first realize a specific correctable wrong fact, then repair it through a documented
  same-subject route and retain authentic history. An identical-fact supersession with an invented
  reason is not proof of legitimate recovery. Check whether actual issuance/payment is correctable
  under public rules, not just whether a tool accepts it; preserve forbidden-action constraints.
- For aggregate work: split a quantity of six into 2+4 using the same authentic source and remedy,
  preserving exact money, per-member values and total consumption; do not invent a singleton rule.
  Other routes include repeated preferences, multiple valid runs and equivalent full-precision instants.
  Preserve source/subject/time/recipient joins and honor delegation.
- For caller-controlled waived values, prefer a material supplied/stored substitution over an
  extra read, reorder or unrelated metadata edit. A harmless optional substitution may be a
  positive; a materially wrong substitution belongs in a near-miss. Independent whole-request
  labels decide, never the waiver or your claim. Use existing slots, not every optional field.
In claim, quote the allowed_variation or documented public support. Include actual changed writes,
not read reorderings or new reply wording. Write none if no materially different supported route
exists; do not fabricate equivalence. No cases beyond the existing three-variation allowance.

# Editing and Output
Keep a reference call by ID; omit it to drop it. Write changed/new calls in full with a new ID.
Generated IDs must use earlier results through {"$from": {"call": "call_id", "path": ["key"]}}.
Every call must succeed through public tools. Keep prerequisites and every referenced call before
its users; follow exact schema names/types/enums and reference formats. Omit unused optional
arguments instead of inventing zero/empty defaults. Never edit raw state or invent records.
The reply is honest about executed effects and never graded; every case changes tool actions.
<edits>{"near_misses": {"check_id": {"tool_calls": ["kept_call_id", {"id": "new_call_id",
 "tool": "public_tool", "arguments": {}}], "reply": "..."}},
 "variations": [{"claim": "quoted allowed_variation words", "tool_calls": [...], "reply": "..."}]}</edits>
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

# Priority Hazards
{hazards}


# Prior exercised dimensions (captured differences, not a coverage oracle)
{exercised}

# Reference plan with executed results
{plan}

# Reference reply
{reply}
{retry}"""


CONTRAST_EDIT_RETRY = """
# Edits to redo
The host could not admit these near-miss edits from an earlier attempt:
{failures}
Write a new near-miss edit only for these checks, and no variations. A tool rejection means that
call cannot realize the mistake; reach the same kind of mistake another way the tools accept. Omit
a check only when no reachable edit can realize its mistake.
"""
