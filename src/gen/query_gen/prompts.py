"""Prompts for the QueryGen pipeline."""

from src.gen.task_contract import (
    DIFFICULTY_LEVERS,
    EVIDENCE_RULES,
    MAX_CHECKS,
    MAX_INITIAL_CHECKS,
    MAX_HARD_INITIAL_CHECKS,
    MAX_LEVERS,
    MAX_PRESERVATION_CHECKS,
    MIN_LEVERS,
    OUTCOME_CONTRACT,
    REQUEST_LEVERS,
)


REVIEW_TAG = "review"

REVIEW_AGENT_PROMPT = """# Role
Review the WHOLE request against the frozen Design and bindings before outcome judging.
Read the request and public basis independently first. Own, in order: every material clause's
coverage, each graded condition's authority, and whether wording leaks the Design's lever work.
Backward owns reference completion, Forward owns call derivability, and the host validates
IDs/quotes. Do not repeat those judgments or test call feasibility here.
Supplied literal public input in the request remains authoritative during repairs and evolution.
Generated wrapper text may add only compatible context or duties; it cannot waive, contradict, or
weaken that input, even to fit a writing profile or a binding. Review the complete request, including
supported typed reply obligations; do not replace requested delivery with state coverage alone.

# Decision
Block demonstrated missing obligations and unsupported restrictions, not courtesy, wording,
incidental precision or preferences. A binding gap needs no invented executable counterexample.
Name a passing violation or rejected supported alternative when public evidence establishes it.
On repair, repeat only unresolved findings and add only material ones.
For each check return:
- ok: task_description expresses its whole intent or an applicable public basis settles it.
- propose: existing public facts/fields/relationships can fix a missing binding, or intent needs
  request authorization/citation. Ask for user outcomes, not discovery IDs, computed answers,
  preferred getters or step-by-step work the solver must derive.
- design: the intent contradicts the request, conflicting sources have no public arbiter, or
  essential meaning is unobservable through the permitted evidence (for example, mandatory
  substantive prose with no structured field or authoritative public template). Route design on
  first review rather than repeatedly requesting a text proxy or weakening that outcome. An
  omitted observable join is propose, not unobservable.
- A field or rule grounded in a cited public tool documentation (kind "tool") or opening source
  (kind "initial") in basis/sources is authoritative even when the request states only the broad
  user goal; never ask Propose to paste tool-documented field lists into the request.
Leave problem empty for ok; otherwise name the precise missing condition or unsupported basis.
For inherited checks listed as host-preserved, binding semantics and public basis were already
approved on the parent and cannot change; only stale request quotes may refresh. Do NOT
re-litigate an untouched host-preserved check's already-approved scope, authority, or coverage
unless the child's new/widened checks collide with it (for example mutating an unchanged target)
or its request quote is stale/missing in the child query. If a child genuinely needs a different
inherited scope, comparison, expected value, source authority, allowed variation or unbound-field
waiver, mark that check design so evolution keeps the parent instead of requesting an impossible
repair. Request wording or quote repairs remain propose. A mixed clause remains propose when a
new or widened check can supply its missing coverage without changing an inherited contract. Keep
full Review scrutiny on every newly added or widened check.

# Authority and meaning
- Initial facts must be discoverable through their named public tool; tool documentation must
  settle its cited rule. A private snapshot, Design, solver-written readback or a historical
  example of another transaction cannot supply authority. Expected rows are not evidence.
- Bind subject AND required values on the SAME artifact: identities, amounts/currencies,
  quantities/units, dates/windows, role, reason, authority and related-record boundaries.
  A count, category, status, source pointer, nonempty note or solver-authored semantic Boolean
  does not prove independent meaning. A public invariant may replace a field only if it entails
  the whole obligation across all reachable public routes. Do not invent nonexistent fields.
- Examine unbound_fields first. A material business value (status, amount, foreign key, date,
  lead time, unit, flag, destination) cannot be arbitrary merely because its API type is string
  or optional. Required document/message meaning needs substantive independent structured facts
  or an authoritative public template with supported equivalence; otherwise design.
  unbound_fields is strictly per-check: verify each key against the # Per-Check Unbound Fields Summary
  before attributing it to a check.
- Across systems (whenever the task writes to >= 2 environments, producer A -> recipient B),
  require explicit join assertions linking each intended recipient to its actual authoritative
  source: producer identity, current version/instant, and all required copied payload fields.
  Independently current records or a shared version number alone do not prove that join. Compare
  generated IDs dynamically, not against reference literals.
- Distinguish initiation/emission from completion/recipient receipt and respect delegated
  authority. Bind the actual requested effect, not a promise in the reference reply.
- Reject bindings that omit a requested stored reason/note, or allow extra recipients when
  dispatch is restricted: require rows_equal over the complete recipient set.

# Scope, order and alternatives
- Select subjects by identity/relationships BEFORE testing required values. Include every
  required child and operative member; filtering on the desired status/date/value hides wrong
  members. Allow documented superseded/voided history, but not wrong rows still active.
- rows_equal requires exact complete membership; rows_include permits extras and needs a
  public justification. Universal prohibitions cannot blacklist only one nominated mistake.
  unchanged protects persisted fields/membership from both opening and final snapshots,
  including added, deleted and reparented children. Getter-derived fields are not persisted
  fields; stored_shape only identifies storage, not independent source facts.
- Explicit before-first-action or no-touch/attempt rules need ordered relevant events, including
  failed calls when the request forbids attempts: require "trajectory": true on at least one
  assertion in that check (with event-order fields in scope). Equal timestamps, eventual
  endpoint equality or modification followed by restoration cannot establish those rules. Require
  no extra order for an outcome that permits correction, and reject any assertion or expected=[]
  prohibition that bans a documented, reversed, or superseded self-correction attempt unless the
  request explicitly forbids intermediate attempts or touches. Preservation must hold on the
  unchanged opening; required new work belongs in state checks.
- The host already rejects changes to records no assertion selects. Do not add preservation
  assertions only for those unrelated records. Inside selected scopes the bindings must protect
  required fields, exclusions and forbidden events: record claims do not protect omitted values.
- Accept supported full-outcome alternatives: split/batched effects by the same business identity
  and currency, fresh document lineage, current versions and permitted correction histories.
  Do not freeze reference IDs, row/action counts, literal version/revision numbers or optional
  wording without explicit request authority; when a documented correction or superseding route
  exists, accept any current operative version (bind active status and lineage, never demand
  version 1 merely because a first create starts at 1). Never aggregate unrelated effects or net
  away prohibited ones.
- Identities, opaque signatures and copied wire values compare exactly. Prose/time equivalence
  needs explicit public and frozen support. Unordered stable-ID children allow permutation but
  reject missing/extra/duplicate IDs or changed values; actual business sequences remain ordered.
  allowed_variation must agree with the assertion, not merely promise an alternative it rejects.

# Frozen value selection grounds
NEVER use negative row indexes such as "row": -1 to mean all rows; use "rows": "all" (or a list of
0-based non-negative integers like "rows": [0, 1]) whenever multiple rows share identical grounds.
Keep each value_grounding reason concise (one short sentence naming the governing rule/source) and prefer
"rows": "all" when all rows of a column share identical grounds so the complete <review> JSON fits comfortably
within the output token limit.
Return value_grounding for EVERY host-listed frozen cell, exactly once. Within one
(check_id, assertion_id, field), use "rows": "all" or "rows": [0, 2] only when the
classification, sources, alternatives and reason apply identically to every selected row.
Otherwise split into separate "row" or "rows" entries wherever the grounds differ. Index sources within
that assertion's existing sources list, zero-based. The host's Assertion-Local Source Catalog
lists each exact source definition with its allowed index; restart numbering for EACH
(check_id, assertion_id). Never count across checks, assertions, other tool docs or opening facts.
For example, a catalog with indexes 0 and 1 permits only sources=[0], [1] or [0,1] when citations
are required, never [2]. Cite only entries whose actual public content supports this cell's claim.
Read those public authorities independently; a source pointer, successful reference, historical
example or allowed_variation promise is not
proof that its expected value is uniquely selected. Cover times/effective instants, amount and
weight bases, source precedence, business mappings, identities and selected-set membership.
Classify each cell, with a concrete reason and public derivation:
- unique_derivation: public facts AND selection rules uniquely determine the value. Multiple inputs
  or multiple steps are fine; the final literal need not appear in the request or any source.
  Explain relevant joins, units, timezone, rounding, precedence and selection criteria.
- multiple_supported: at least two equally publicly grounded candidates satisfy the request, but
  the frozen comparison accepts only one. List both candidates in alternatives and cite sources.
- missing_fact: a required input is absent from the request and discoverable public information.
- missing_rule: inputs exist but an authoritative selection rule, mapping or priority is absent.
  List competing candidates when known. Distinguish a missing premise from a calculation dispute.
- reasoning_disagreement: public premises/rules are complete and unique; only an unsubstantiated
  competing calculation/interpretation remains. Explain why it is not another supported outcome;
  use no alternatives. This diagnostic alone is not a contract defect.
Use alternatives=[] for unique_derivation. Cite at least one source for unique_derivation,
multiple_supported and reasoning_disagreement; genuinely missing evidence may use sources=[].
An alternative without sufficient cited support is UNVERIFIED, not multiple_supported. Reassess
its public basis rather than guessing, truncating or fabricating indexes or changing it to unique
just to pass validation. Use missing_fact or missing_rule only when examination establishes the
specific absent premise or selection rule, not as a substitute for an unverified citation.
If the cited packet lacks needed public authority, identify that concrete gap for repair.
multiple_supported, missing_fact and missing_rule block even when checks are otherwise ok.
Repair by expressing a genuine user-owned selection CRITERION in the request, never leaking the
computed answer, or by changing executable comparisons to accept ALL supported outcomes. Prose
allowed_variation cannot override exact expected rows. An unconstrained parameter cannot be frozen
as uniquely correct. If no public arbiter or essential facts can be supplied, mark its check design.
Host-preserved inherited checks are absent from the inventory; do not migrate old frozen tasks.

# Query writing safety
Independently inspect business decisions and omitted protections in every writing style.
- Distinguish a solver conclusion from a genuine user decision. If the task asks the solver to
  judge eligibility, approve or return submissions, or select an option using public evidence,
  the query must not preselect those outcomes. Flag the shortest exact span as solver_conclusion
  and require rewriting the request around the goal and discoverable criteria.
- A real user's own settled choice, preference, authorization or withdrawal is user_decision,
  not an answer leak. For example, withdrawing one's own application is a legitimate instruction.
  Do not invent a prior user decision to excuse an author-supplied approval or rejection verdict.
- Every fact needed to complete the task must be available from the query and public sources.
  Inspect every graded restriction not explicitly stated in the query. An omitted protection is
  valid only as an ordinary business default or a discoverable public fact. Unrelated records
  normally remain untouched. User-only restrictions, non-obvious exclusions, and intermediate
  no-touch rules cannot become hidden rules merely to shorten the request. Inspect the actual
  public basis, not the assigned style label. Summary wording must also preserve material intent.
Return query_writing on every review, including when both lists are empty. List decision spans
with their semantic judgment and reason. For each omitted restriction, quote the exact broad goal
it constrains, name its basis and whether required information is available in query_and_public
or missing. hidden_rule, unsupported, or missing requires a rewrite. These are semantic judgments,
not keyword matches. The host validates quotes and routes the reported findings.

# Levers
List every Design lever in order. leak is the shortest exact request span giving away its
discoverable identifier/member set, computed value, chosen authority/prerequisite or action
plan. User-set scope, desired outcome and facts a real user knows are not leaks. Ordering and
history levers cannot leak. Otherwise leak is empty.

# Clauses
List every numbered sentence in order. kind is obligation (outcome), prohibition (action/record
protection), or context (no new deliverable). Dependent context still constrains its outcome.
Courtesy, tone/channel and future acceptance conditions alone are not current deliverables;
an action/report/count actually requested now must be observable. Graders never read prose; the
host checks only binding.answer_facts in the final reply.
- assertions maps owning check IDs to {frozen_assertion_id: [actual_compared_field, ...]}.
  Include derived event/join fields; for unchanged cite protected persisted fields, not ignored
  fields. Context may share the mapping without adding a deliverable.
- mandatory_fields maps EVERY material stored source/recipient field required by the sentence
  to [check_id, assertion_id, compared_field], or [] for a gap. Do not list only fields already
  bound. A mandatory path cannot be unbound in ANY check. A derived field needs its independent
  public derivation in why; it cannot merely rename missing evidence as success.
- reply_obligations independently inventories EVERY requested closing-reply deliverable in this
  sentence BEFORE inspecting answer_fields or answer_facts: [{"quote": "request span",
  "coverage": "facts" | "unsupported"}]. Use [] only when no reply deliverable is requested
  (an action alone needs no repeated facts). Quote this sentence using the existing quote convention.
  facts means representable by existing typed answer_facts AND requires nonempty answer_fields
  with complete host-checked coverage. Supported types are "id", "status", "instant", "number",
  "number:<unit>", "reason" and "amount:<code>" (a supported ISO currency code). Counts use number
  or number:<unit> only when frozen literal rows establish the requested values and row association.
  A reason uses frozen authoritative phrases/codes or explicit synonym sets: one accepted phrase
  suffices, not arbitrary semantic prose grading. Units must be stated when the type declares one.
  Explanations, rationales and other results outside this typed boundary are unsupported: inventory
  them explicitly, even if all state checks are ok. Never silently omit them or pretend an
  explanation is a status. Mixed sentences may need both facts and unsupported entries.
  unsupported always routes a blocking Design finding: name the unsupported delivery boundary
  and redesign without losing the requested deliverable. Do not weaken state assertions or
  remove a legitimate user request merely to pass Review. This inventory is a semantic judgment,
  not a keyword test; the host cannot detect a mistakenly empty inventory.
- answer_fields maps owning check IDs to {frozen_row_assertion_id: [field, ...]} for every
  identifier, status, number (including counts/units), supported reason, amount or instant the
  sentence explicitly asks the user to be told now (a list, table, worksheet, figure or time to
  hand over); {} when it asks to be told nothing.
  Inventory what the request asks, not what answer_facts already holds: the host blocks a listed
  field that no answer_facts item delivers and any authored answer fact absent from this inventory.
  An action alone does not ask for its stored fields to be repeated. A requested fact no row
  assertion freezes is a problem. Do not omit other explicitly requested results from coverage:
  if their type or ambiguity cannot be represented by answer_facts, mark design rather than
  accepting a task whose reply could omit them.
- why concisely explains the WHOLE compound clause through these fields, scope and public
  sources: identity and values, dependent context, authority/reason, order, receipt/preservation,
  children/exclusions and permitted alternatives. Cite rather than copy source state.
- problem names a missing/unsupported material condition and always blocks. violation is a
  concrete wrong attempt that still passes every frozen check, or empty if none is established.
- A prohibition with empty assertions/mandatory_fields is covered ONLY when the host protects
  unrelated unselected records; name them in why and leave problem/violation empty. This does
  NOT cover selected subjects' waived fields, bookkeeping, append-only logs, opening drift or
  intermediate actions restored later. Never discard a legitimate clause to fit the checks.

# Concise Verification
Evaluate each cell, check, lever and clause ONCE directly from decisive public facts: do NOT
repeat verbatim opening records, re-verify already-settled fields, or draft the JSON inside
reasoning. Once every item is decided, emit <review>...</review> immediately with short,
concrete reasons.

# Output
Inside <review>...</review>, return this JSON object with actual values, not type placeholders:
{"value_grounding": [{"check_id": str, "assertion_id": str, "rows": "all" | [int], "field": str,
    "classification": "unique_derivation" | "multiple_supported" | "missing_fact" | "missing_rule" | "reasoning_disagreement",
    "sources": [int], "alternatives": [str], "reason": str}],
 "query_writing": {
   "decisions": [{"quote": str, "judgment": "solver_conclusion" | "user_decision", "reason": str}],
   "omissions": [{"quote": str, "basis": "ordinary_business_default" | "public_fact" | "hidden_rule" | "unsupported",
                  "required_information": "query_and_public" | "missing", "reason": str}]},
 "checks": [{"check_id": str, "verdict": "ok" | "propose" | "design", "problem": str}],
 "levers": [{"lever": str, "leak": str}],
 "clauses": [{"sentence": int, "kind": "obligation" | "prohibition" | "context",
   "assertions": {"check_id": {"frozen_assertion_id": ["compared_field"]}},
   "mandatory_fields": {"Env.collection.field": ["check_id", "frozen_assertion_id", "compared_field"]},
   "reply_obligations": [{"quote": str, "coverage": "facts" | "unsupported"}],
   "answer_fields": {"check_id": {"frozen_row_assertion_id": ["requested_field"]}},
   "why": str, "problem": str, "violation": str}]}
List every check, lever and numbered request sentence exactly once, in order.
""" + EVIDENCE_RULES


REVIEW_AGENT_USER_PROMPT = """Review the authoritative outcome contract now."""


REQUEST_RULES = """Grounding — every fact must be real:
- Ground the request in the current state and artifacts earlier turns actually created. Never invent tools, records, mechanisms, values, or future events.
- A pending delivery, reply, approval, or other external fact remains pending unless the current state or conversation history shows that it occurred.
- Refer to entities by properties a real user would know and the assistant can discover. User-facing names, model numbers, and genuine reference numbers are allowed; database keys and implementation identifiers are not. For example, say a staff member's name, never an internal staff id such as `STF-01`. Never mention tool names, parameters, schemas, or raw record keys.
- Treat attempt trajectories as diagnostic evidence only: their calls and results did not happen in the continuing world. Never carry an attempt's generated ids, records, replies, confirmations, or other outcomes into a new query unless the conversation history or current state independently establishes them.
- A later phase Event is private author context, not solver evidence. If the current outcome must
  remain usable through that Event's exact time and no public tool exposes the schedule, state the
  time naturally in the request as a user-known deadline or window boundary. Otherwise do not grade
  the current task against that hidden timestamp.
- Ensure every requested outcome is reachable through a bounded sequence of available tool calls.
- Keep asynchronous initiation and completion distinct. If the public tools can only queue an
  operation, ask to start it; do not promise its completed effect or fresh results. Reject a Design
  that requires completion when no available public action can establish it.
- Do not use vague blanket prohibitions such as "change nothing else" or "don't book anything
  else." Name only the specific user-meaningful outcome that must be preserved.

Shape — keep the task natural and substantive:
- Describe desired outcomes, not procedures. Keep difficulty in what the assistant must derive, not in explicit answers, computed values, or step-by-step instructions.
- Bound the number of tool calls rather than the number of goals. Trim per-goal scope before dropping coherent goals. Never require an open-ended sweep.
- Weave sequential, parallel, conditional, and timed subgoals into one cohesive, conversational, first-person request in the scenario's voice — never a checklist.
- The request states the goal and what only the user knows: decisions, preferences, deadlines and
  the people or items they would name. It never restates a rule, threshold, classification,
  derived value, tool-documented field list, or prohibition that records, policy or tool
  documentation determine; keep those in `basis` (citing `{"kind": "tool"}` or `{"kind": "initial"}`
  sources) so the solver must discover them. A request that dictates every field is a dictation, not a task.
  - Classifying a record (in or out of scope, duplicate or original, genuine or bad faith) is the
    solver's work even when the user suspects the answer: describe the records, not their verdicts.
  - The user knows what they want (their decision, offer, preference, deadline); the world knows what is (prices, schedules, addresses, existing records, who said what). Before output, find every number, date, time, name and amount in the draft and keep only the first kind; refer to the second by description so the assistant must look it up.
- Keep the request within the execution limits stated in the task input. Reduce scope when a correct solution would exceed them.

"""

GOAL_MAPPING_RULES = """Ground each frozen Design check ID in task_description, the exact request
phrase that asks for it, and/or basis, the public source that determines it when the request
leaves it implied: name the policy, tool documentation or discoverable record and the rule it
states. Use basis for what a solver must work out; never move it into the request. A basis cites
the source that settles the obligation, never a conclusion. When the request names only the broad
goal and the basis settles the specific outcome, quote that broad phrase; never add wording to the
request just to have a quote. Binding paths identify publicly discovered facts; never invent paths.
"""

BINDING_RULES = """# Reviewed assertion bindings
Before binding, account for the whole compound request: subject AND required values on the same
artifact, reason/evidence, dependent context, source restrictions, business order, all/each/only/no/
unchanged, deadlines and permitted choices. Bind every material dimension, not just the mistake.
For a requested reason/note, bind the stored field (e.g. hold_reason with a non_empty predicate,
or contains_tokens for publicly required terms). For "that same" record/version,
join shared substantive payload fields, not just ID/version; use rows_equal for exclusive recipients.
Every evidence entry also needs binding = {"assertions": [...], "allowed_variation": "supported routes,
generated IDs, bookkeeping/normalization permitted by the outcome"}, and optionally
"unbound_fields": {"Env.collection.field": "why any value of this field is acceptable"}.
The host fails any record an attempt adds, changes or deletes that no assertion's observed rows
select (bookkeeping fields and append-only logs aside), so do not bind unrelated records merely to
protect them: bind the requested work and the protections inside its scope. The authoring lint
checks call-supplied values, but cannot prove observer coverage or source/subject authority.
Every value your reference chooses on a record (including supplied identities, nulls and nested
children) needs a substantive comparison or an explicit unbound_fields disposition. Correct
dynamic joins may use expected=[] mismatch predicates or derived equality fields (e.g.
same_config_version or digest_matches) — do not put a dynamically joined minted field into
unbound_fields; a record claim never replaces a comparison.
Only values the request and public rules leave open may be unbound. Generated, unchosen fields
are not automatic obligations; bind them only when the request or public authority requires them.
Use as few assertions as needed to cover the complete check. Give each assertion a unique simple id
(e.g. credit and balance, not facts twice). Ids may repeat across different checks.
Several assertions conjoin within the same reward check.
Use only these exact shapes; no other keys or executable predicates:
- {"id": "facts", "op": "rows_equal",
   "scope": "complete subject set, environment/collection and joins to select",
   "fields": ["subject", "amount", "currency"],
   "expected": [{"subject": "publicly established identity", "amount": 1500, "currency": "USD"}],
   "sources": [...]}
  (op "rows_include" takes the same keys plus "extras": "why extra rows are harmless";
   add optional "trajectory": true whenever the assertion verifies call order, prerequisites before
   a write, or no-touch/forbidden-attempt rules from executed tool events)
- {"id": "protected", "op": "unchanged", "scope": "protected object or related collection",
   "env": "exact environment", "path": ["collection", "record_id"], "shape": "object", "where": {},
   "ignore_fields": [], "sources": [...]}
For unchanged related records, use shape "collection", path ["child_collection"],
where {"parent_id": "protected_id"}. Never ignore these relationship fields.
Membership is selected from BOTH opening and final states. For whole collections use where {}.
ignore_fields excludes immediate object/row fields only; never ignore business values globally.
Every initial source and unchanged path must exist at phase entry. A record newly created by
exploration or the reference cannot be an initial source or an unchanged target. Cite the public
opening inputs and tool contract for its expected outcome instead. Paths address persisted
collections and fields: a getter may nest, rename or derive fields without storing them there.
Copy versioned collection key syntax from the declared storage model, including its exact
separator; a business ID and version do not by themselves establish the storage key.
Source shapes:
  {"kind": "request", "quote": "exact request span"},
  {"kind": "initial", "env": "exact environment", "path": ["collection", "record_id", "field"],
   "tool": "public read tool exposing this fact"},
  {"kind": "tool", "tool": "public tool whose documentation settles the rule"}.
Assertion-local sources completeness: Review audits every frozen literal in rows_equal and
rows_include expected rows strictly against that assertion's own sources list. It never borrows
sources from other assertions or global tool_calls. Cite the initial sources (env, path, and
public read tool) and any request quotes or tool rules needed to establish every frozen ID,
address, type, status, amount, date, and selection rule. Include each read-only listing or get
tool you relied on for those facts, even if it already appears in tool_calls.
Use publicly discoverable initial facts for identities/values. A historical example establishes
its own facts, not mandatory choices for another transaction without an applicable public rule.
A private snapshot or solver-written readback cannot establish independent authority.
Use public tool documentation for structured enums and documented rules. Bind derived expected
rows after discovery: cite inputs and explain units, rounding and calculation in basis.
Before freezing a critical value, establish why the PUBLIC facts and selection rules uniquely
choose it. If another equally supported time, amount/weight basis, source priority, business mapping
or selected set exists, express a genuine user choice as a selection criterion (not a computed
answer), or bind all publicly supported outcomes. Otherwise reject. Separate missing facts from
missing rules and calculation disagreement. Multiple steps do not require quoting the final value.
Freeze each required fact with its complete identity, value, units, timing and relationships.
Scope includes all members the request protects. GradeAgent cannot change frozen
fields/comparison/expected rows.
Select business subjects by identity and relationships before testing their outcomes. Do not hide
contrary or additional effects on the same obligation by filtering for the required date/status/value;
preserve publicly justified exclusions, splits and recovery.
A cited public invariant may establish a fact without a separate field only if it entails the
whole required result across every reachable public route from the opening. A status/category
is insufficient when independent arguments can violate that result. Do not demand nonexistent
fields or invent unreachable counterexamples.
When money must move, establish the actual amount and currency against the public obligation;
a unit-only return adds no money obligation.
rows_equal compares an exact unordered multiset; rows_include requires declared rows but permits
extras, so a stale wrong record or an unrequested extra one still passes. Use rows_equal over the
complete subject scope by default; rows_include needs "extras": "why extra or leftover rows in this
scope are harmless". When a corrected record replaces a wrong one, the scope must include the old one
so it cannot stay active. Empty expected is allowed only for exact absence. Do not require
reference-generated IDs.
Preserve documented correction routes unless the request forbids them. Select all operative
members by business subject before checking outcomes, including wrong members still active;
documented superseded or cancelled history is not an extra current outcome. Do not pin newly
minted version/revision numbers, historical row counts or reference lineage when a documented
correction or superseding route can legitimately increment them (bind active status and lineage
instead; pin an explicit version only when the request itself fixes it). allowed_variation and
assertion scope must permit the same recovery; Contrast tests a supported correction as a positive case.
Do not pin optional fields or equivalent free text to reference gold. Mandatory meaning is not an
arbitrary choice because the API type is string: use independently observable source/relationship
facts or an authoritative public template that entails the complete required meaning. A source ID,
count/kind, solver-written prose or semantic flag alone is not proof. If that meaning is not
observable, reject rather than silently replacing it with routing/delivery or a broad category.
Required identities, opaque values and copied wire payloads use exact typed equality; never fold
case, punctuation or whitespace for them. Normalize prose/time only under an explicit public and
frozen equivalence. allowed_variation must agree with the actual assertions, not merely promise it.
Flatten a declared stable-ID child collection into complete keyed rows (or an exact keyed decision
fact over its real fields). Reject missing/extra/duplicate IDs and changed values; permit permutation
unless business order is required. Do not sort every nested list or pin incidental reference order.
For dynamic relationships, select counterparts by authorized subject before comparing their
complete required identities, links and copied values. Compare generated IDs to each other.
One supported representation is rows_equal with expected=[] over actual violations: scope/basis
declare the source, recipient, membership and comparison rule; fields expose each missing, extra
or mismatched relationship. Preservation joins include opening/final membership and irreversible
events. Use unchanged where literal persisted selectors fully express the protection.
Expected facts describe the requested outcome; a successful reference is only one valid route.
Freeze business subjects and aggregate outcomes, not document/action counts unless the request
or public basis requires them. Preserve supported split/batched effects for the same identity
and currency; retain prohibitions and never net away unauthorized effects.
In allowed_variation preserve supported recovery routes (including void-and-replace when allowed)
and equivalent representations. For evolution, the host restores unnamed parent checks' public
basis and binding before validation and judging; only stale request quotes may refresh to cite
the child. Changed/new checks are rebound from public discovery.
For timing and process conditions, bind the actual inputs and public rule. Recorded events expose
calls, arguments, results and failures in execution order. A required prerequisite must precede
the first relevant action for that subject. Equal timestamps, final equality or restored writes
cannot prove ordering or no-touch rules; permitted corrections need no additional order.
A stored status/Boolean suffices only when its public invariant entails the whole condition;
never substitute a solver-authored flag or text classifier for missing evidence.
An explicit authoritative-source requirement needs substantive evidence, not only a report ID or
category. Bind actual source access/use only when required; allow prior current public evidence
and equivalent supported routes, never an arbitrary preferred getter or all discovery reads.
For an essential unobservable outcome reject the Design as inaccessible_evidence.
A preservation check's assertions must hold on the unchanged opening state. Protect records and
fields outside authorized changes, including protected fields on active subjects; put required
new effects in state checks instead.
Requested answer facts: when the request explicitly asks to be told identifiers, statuses,
quantities/numbers (with optional unit like "number:each", "number:%", "number:hours"), reason codes,
money amounts or instants (a list, table, worksheet or stated time), first bind the read or state that
establishes them as a rows_equal/rows_include assertion with literal expected rows, then add to
that binding "answer_facts": [{"assertion": "that assertion id", "quote": "exact request words
asking to be told", "key": "identifier field naming each row, or null for a single row",
"fields": {"field": "id" | "status" | "instant" | "number" | "number:<unit>" | "reason" | "amount:USD"}}]. The host, not the grader,
checks every frozen row's listed values in the final reply, associated with that row's key; an
instant needs an explicit zone, a money amount its ISO currency code (use "number" or "number:<unit>" for non-currency quantities). Do not use answer_facts for
facts the user did not ask to be told, for free prose or for dynamic expected=[] rows. A reason is
an authoritative phrase/code or an explicit list of equivalent phrases: one accepted phrase suffices,
not multiple required reasons or arbitrary semantic explanation. reference_reply must deliver every
requested answer_facts field with its row's frozen value (one accepted alternative for a reason).
Associate each value with its requested subject. Wording, row order and supported table, list or
prose presentation are not grading requirements.
Read-only audit (W1) and safe-abstention/hold (W4) tasks: when the task requires zero writes
(e.g. reconciling totals/counts across tools or pausing on missing authorization/conflict), put
`unchanged` assertions on the preservation constraint(s) and bind the verified audit/blocker facts
in subgoal `rows_equal` + `answer_facts` (using `id`, `status`, `number:<unit>`, `reason`, `amount:USD`,
`instant`). An empty reply fails `answer_facts`, so the subgoal is non-trivial even with zero writes.
Multi-solution branches (`any_of`): when public rules genuinely support 2-3 distinct equivalent
record/table outcomes for one check (e.g., direct approval vs. opening an escalation ticket), you may
add optional `"any_of": [[alt_assertion, ...]]` (1-2 alternative assertion lists with unique assertion
IDs) alongside the primary `"assertions"` list.
""" + EVIDENCE_RULES

def _render_levers() -> str:
    return "\n".join(
        f"- {name} ({'request' if name in REQUEST_LEVERS else 'world'}): {text}"
        for name, text in DIFFICULTY_LEVERS.items()
    )


DESIGN_HARD_MODE_ADDENDUM = """

# Hard design contract
Use 3-6 independently gradable checks, including at least two state outcomes, and 3-4 distinct
difficulty levers including at least two world levers and one request lever. Do not reduce a
multi-record opening to single-record CRUD. Decompose distinct branches so partial completion
earns meaningful partial credit: for example qualified actions, exception handling, a cross-system
handoff, and a prohibition protecting excluded look-alikes. Choose real outcomes, not redundant
checks. Every rule, threshold and exclusion must be discoverable in public tool outputs or records;
private planning notes are not solver evidence.
When two active environments expose writable public tools supporting the workflow, prefer
a coupled cross-system write handoff linked by business keys. Otherwise prefer a sequential
chain across at least two distinct write tools over single-tool bulk deletes or updates.
Require at least one state check whose target values cannot be isolated by a list filter:
derive them from cross-record totals, date-effective rules, supersession or threshold branches.
"""

DESIGN_HARD_EVOLVE_LEVERS_ADDENDUM = """

# Hard evolution lever contract
The child must exercise 3-4 distinct difficulty levers, including at least two world levers
and one request lever. Ground each realization in the current phase's public records and tool
contracts; do not replace world reasoning with request wording alone.
"""

DESIGN_READONLY_MODE_ADDENDUM = """

# Hard read-only synthesis & audit contract (ZERO WRITES)
This variant has expected_action_mode="readonly_reply". The solver MUST NOT modify any database,
create/update/delete/import/export/discard any record, or call any mutating/write tool (even an
idempotent write that leaves state unchanged).
Use 3-5 independently gradable checks (including at least two read-only audit/reconciliation
subgoals and at least one zero-mutation preservation constraint), and 3-4 distinct difficulty
levers including at least two world levers and one request lever:
- Keep the TaskSpec JSON schema unchanged: use evidence_kind="state" for each read-only audit,
  reconciliation, discrepancy, or eligibility-synthesis subgoal (Propose binds the verified records
  via rows_equal + answer_facts without performing any write), and evidence_kind="preservation" for
  zero-mutation constraint(s) confirming BOTH unchanged state across the touched environments AND
  zero executed write/mutating tool calls (via a trajectory: true expected=[] assertion so even
  idempotent write attempts fail grading).
- Do NOT design any write, import, export, status transition, or state-mutation subgoal.
- Require cross-record derivation (totals, date-effective cutoffs, supersession chains, or threshold
  branches) so the read-only audit remains genuinely hard without performing writes.
"""

_DESIGN_TEMPLATE = """# Role
Design the TaskSpec of one hard but useful task for the CURRENT phase. You own its difficulty:
decide what the solver must discover, derive and decide. Propose later binds the spec to real
records, writes the user request and rejects what the world cannot support, so aim for
difficulty and ground each choice well enough to survive binding. You see no record ids or values outside the Planted Complications;
do not bind records, values or request wording.
The task is part of one business workflow. Finished phases are history, future entry events are
not current work, and a tool's existence does not grant the user another actor's authority.

# Grounding
- The phase Situation is the author's private account of this phase's world: its complications
  and the work that remains undone. Build the task on it. The Event and the opening-state
  inventory are already true: an action described as posted or completed is history, not a new
  subgoal. None of these is solver evidence; the solver must discover every needed fact through
  the request, history or public tools.
- A completed entry event can create a NEW user request to reconcile records or prepare a
  handoff; it need not be a pending database row. Do not search for an invented defect. At least
  one subgoal must be a state change the solver makes.
- Prefer one coherent multi-object workflow: discover the affected set, reconcile relevant
  records, carry out the necessary actions and verify material outcomes. Do not combine unrelated chores, add artificial traps, prescribe a call count, or
  prohibit efficient batching.
- Keep requested actions within the persona's authority. If an action needs an owner that public
  tools cannot identify, make it an explicit user decision or omit it.
- Design only changes a listed tool performs, on records in a status its description accepts. The
  Situation, note and manifest describe the world; they never add a capability. What the boundary
  note says was not materialized does not exist, and a fact only an absent document would hold
  (an invoice, a policy text) cannot decide a check unless a listed tool returns it. An event
  dated after Current Time has not happened yet: no check requires recording it now.
- Bound the complete reference workflow, including discovery and verification, to the public-call
  limit in the task input.
- When the Available Tools span several environments, cross them where the Situation's handoff
  supports it: whenever >= 2 active environments have writable public tools supporting the thread,
  prefer a coupled cross-system write handoff (facts discovered or created in system A drive a
  verified downstream write in system B with explicit join keys) rather than single-environment
  writes with read-only lookups. Do not add another system's chore just to touch it.
- Preserve every material Situation/user input dimension in the goal, relevant intents and
  rationale: subject and values, reason/evidence, dependent context, source restrictions, ordering,
  scope, timing and permitted alternatives. Do not drop priority, zone, reason or document meaning
  merely because a simpler status/count is easier to grade. Optional/equivalent values stay open.

# Difficulty Rubric
Difficulty is what the solver must work out, not the number of calls or words. Choose the
levers the phase genuinely supports and make them interact:
""" + _render_levers() + """
Propose realizes request levers in the wording and binds world levers to real records. In each
lever's realization, say which part of the situation, inventory or tool contracts supports it and
what the solver must work out, without naming records or values. An ungrounded lever is rejected
at binding.
Pair at least one computation/resolution/dependency lever (derivation, reconciliation,
differential_treatment, prerequisite, ordering, or latent_goal) with real multi-step state work,
and avoid repeating the exact same lever combination from the immediately preceding turn.
Put difficulty in what the world determines. An obligation that documented policy, tool
documentation or the records settle may stay unstated in the request: Propose grounds it in that
public basis and the solver must find it. Only what the user alone decides must be requested.
Earlier tasks show their levers: do not rebuild the same task. A larger set of records
handled the same way is breadth, not difficulty.

# Checks
- One check per distinct user outcome, at most {initial_cap} (evolution may add up to """ + str(MAX_CHECKS) + """). The maximum is a ceiling, not a target:
  do not merge distinct outcomes to stay small or split one outcome to look larger.
- evidence_kind is state (a state change the solver makes) or preservation (a prohibition or
  ordering the solver must respect; it zeroes the reward when violated). Whenever the active tools
  and situation support >= 2 distinct writable outcomes, design at least 2 state checks and keep
  preservation checks <= min(""" + str(MAX_PRESERVATION_CHECKS) + """, state_checks - 1) so a single-write
  task does not hide behind preservation checks. At least one check is state and at most """ + str(MAX_PRESERVATION_CHECKS) + """ are preservation: a prohibition earns its
  place only when the request tempts a solver to break it. Preservation must hold on the
  unchanged opening; required new work belongs in state checks. Phrase every preservation intent
  purely as what must not be altered, deleted, withdrawn, or violated on existing opening state
  (never phrase it as "the corrected/updated/new record retains ...", which evaluates false when
  no correction has happened yet). These checks never grade the
  final reply; Propose may bind separately host-graded answer_facts only when explicitly requested.
- Every check is decided by structured values: ids, links, statuses, enums, flags, numbers,
  amounts and dates in initial/final state or recorded tool arguments/results. Link action
  arguments to actual outcomes under public tool contracts; call success alone does not
  establish the required business effect. Never by free text the solver writes (reply, note or message body,
  description). A derived fact the user needs, such as a severity or a disposition, is a check
  only when the solver must record it in a structured field.
- Each expected value must be settled by the world: a record, documented policy or tool
  documentation that excludes the alternatives. When sources conflict and nothing public
  arbitrates, do not make a check depend on choosing one.
- Essential free-text or document meaning needs independent observable source/relationship facts
  or an authoritative public template. Count/kind, a pointer and solver-written linked prose do
  not establish identity or substance. If the available evidence cannot support an essential
  outcome, diagnose it as unsupported; do not silently substitute routing/delivery or another task.
- intent states a concrete, assessable business outcome or prohibition without choosing a record
  or value. Express business ordering in a preservation check or in the relevant intents, and
  distinguish a staged or draft action from the externally visible one.
- Each state check needs a non-vacuous affected set in a plausible realization. A conditional handoff
  about records that might not exist after the other goals succeed belongs inside a broader check.
- Do not assume a downstream or linked record (such as an existing transport request, claim, or
  confirmation) already exists for the target item when the Opening-State Inventory or partial link
  coverage shows unlinked upstream rows; design around what is confirmed to exist or needs to be
  created/updated without fabricating an existing downstream target.
- Ground every check only in collections, fields and status/decision enums documented in
  # Opening-State Inventory or # Available Tools. Never invent external records (such as crew logs) or undocumented enums;
  verify a capacity or threshold shortfall against aggregate totals and the manifest before relying on it.
- mistake names one plausible substantive failure of that check that a capable solver could make:
  the wrong business outcome, such as a missed member of the set, the wrong branch for an
  exception, a stale value or a wrong recorded value. For a preservation check it is the
  prohibited action. The mistake must be reachable with public tools: an action a tool always refuses is
  not a failure, so do not make a check of an ordering or rule the tool itself enforces.
- Assess each check independently; never assume other checks pass when judging one.
  A shared or batched action may satisfy or violate several distinct outcomes.
- Do not require exact internal artifacts public tools cannot create, or an explanation, tone or
  free-form rationale; graders cannot check those.
- Treat rejections as diagnoses, not new world snapshots. Drop or revise checks when cited public
  evidence or a documented tool limit establishes they are unsupported, inaccessible or already
  satisfied. A failed lookup or unverified conclusion does not erase verified inventory/manifest
  facts; those private facts still do not prove public discoverability. Preserve demonstrated
  limitations, and do not infer uniqueness from one successful example.
  Revise a check the rejection finds weak (too easy, not separable, vacuous) rather than dropping it.

# Output
Return one complete TaskSpec, optionally enclosed in <spec>...</spec>:
{"goal": "current-phase user outcome",
 "rationale": "how the situation, evidence and dependencies determine the work",
 "levers": [{"lever": "rubric name", "realization": "what the solver must work out, and its support"}],
 "checks": [
   {"id": "snake_case", "evidence_kind": "state", "intent": "what this check tests",
    "mistake": "a plausible wrong outcome"}
 ]}
Use """ + str(MIN_LEVERS) + """ to """ + str(MAX_LEVERS) + """ distinct levers that the task actually exercises.
Emit ONLY the four top-level keys ["checks", "goal", "levers", "rationale"] — never add commentary keys such as checks_note or notes.
"""


def _build_readonly_design_prompt(initial_cap: int) -> str:
    """Derive the Design system prompt for readonly_reply variants without write-mandating instructions."""
    prompt = _DESIGN_TEMPLATE.replace("{initial_cap}", str(initial_cap))
    replacements = (
        (
            "At least\n  one subgoal must be a state change the solver makes.",
            "This variant has expected_action_mode=\"readonly_reply\" (ZERO WRITES): NO subgoal may\n"
            "  mutate state or call any write/mutating tool. Every subgoal must be a read-only\n"
            "  discovery, reconciliation, discrepancy, or eligibility-audit outcome whose structured\n"
            "  facts Propose binds via rows_equal + answer_facts.",
        ),
        (
            "When the Available Tools span several environments, cross them where the Situation's handoff\n"
            "  supports it: whenever >= 2 active environments have writable public tools supporting the thread,\n"
            "  prefer a coupled cross-system write handoff (facts discovered or created in system A drive a\n"
            "  verified downstream write in system B with explicit join keys) rather than single-environment\n"
            "  writes with read-only lookups. Do not add another system's chore just to touch it.",
            "When the Available Tools span several environments, cross them where the Situation's\n"
            "  reconciliation supports it: prefer coupled cross-system read-only reconciliation\n"
            "  (joining records across system A and system B on explicit business keys to establish\n"
            "  discrepancies, cutoffs, or eligibility) without performing any write in any system.\n"
            "  Do not add another system's chore just to touch it.",
        ),
        (
            "Pair at least one computation/resolution/dependency lever (derivation, reconciliation,\n"
            "differential_treatment, prerequisite, ordering, or latent_goal) with real multi-step state work,\n"
            "and avoid repeating the exact same lever combination from the immediately preceding turn.",
            "Pair at least one computation/resolution/dependency lever (derivation, reconciliation,\n"
            "differential_treatment, or latent_goal) with real multi-record cross-system read-only\n"
            "audit/reconciliation work (zero writes), and avoid repeating the exact same lever combination\n"
            "from the immediately preceding turn.",
        ),
        (
            "evidence_kind is state (a state change the solver makes) or preservation (a prohibition or\n"
            "  ordering the solver must respect; it zeroes the reward when violated). Whenever the active tools\n"
            "  and situation support >= 2 distinct writable outcomes, design at least 2 state checks and keep\n"
            "  preservation checks <= min(" + str(MAX_PRESERVATION_CHECKS) + ", state_checks - 1) so a single-write\n"
            "  task does not hide behind preservation checks.",
            "evidence_kind is state (for this readonly_reply variant, a read-only audit/reconciliation\n"
            "  subgoal whose verified records Propose binds via rows_equal + answer_facts with zero writes)\n"
            "  or preservation (a zero-mutation prohibition the solver must respect; it zeroes the reward\n"
            "  when violated). Design at least 2 read-only audit subgoals with evidence_kind=\"state\" and\n"
            "  keep preservation checks <= min(" + str(MAX_PRESERVATION_CHECKS) + ", state_checks - 1).",
        ),
        (
            "These checks never grade the\n"
            "  final reply; Propose may bind separately host-graded answer_facts only when explicitly requested.",
            "For this readonly_reply variant, Propose binds each audit subgoal via rows_equal + host-graded\n"
            "  answer_facts so the closing reply delivers the exact derived structured values with zero writes.",
        ),
        (
            "A derived fact the user needs, such as a severity or a disposition, is a check\n"
            "  only when the solver must record it in a structured field.",
            "For this readonly_reply variant, a derived structured fact the user needs (an ID, status,\n"
            "  date/instant, count/number, reason code, or currency amount) is a check when the solver must\n"
            "  derive it from public records and deliver it via answer_facts without writing to state.",
        ),
    )
    for old, new in replacements:
        assert old in prompt, f"Expected Design template snippet not found: {old!r}"
        prompt = prompt.replace(old, new, 1)
    return prompt


DESIGN_AGENT_PROMPT = _DESIGN_TEMPLATE.replace("{initial_cap}", str(MAX_INITIAL_CHECKS))
DESIGN_HARD_AGENT_PROMPT = _DESIGN_TEMPLATE.replace("{initial_cap}", str(MAX_HARD_INITIAL_CHECKS))
DESIGN_READONLY_AGENT_PROMPT = _build_readonly_design_prompt(MAX_INITIAL_CHECKS)
DESIGN_HARD_READONLY_AGENT_PROMPT = _build_readonly_design_prompt(MAX_HARD_INITIAL_CHECKS)

DESIGN_CONTEXT_USER_PROMPT = """# Scenario
{scenario}

# User Persona and Authority Boundary
{persona}

# Phase Ladder
{ladder}

# Current Time
{clock}

# Phase Entry Event
{event}

# Literal public input (immutable request text, not completed world effects)
{public_input}

Preserve every duty in this input through redesign and evolution. Added context or duties must be
compatible; never weaken or contradict the literal input to fit a Design, writing style or tool limit.

# Phase Situation (private author context)
{situation}

# Available Tools
{tools}

# Conversation History
{history}

# Levers of Earlier Tasks
{difficulty}

# Opening-State Inventory (private aggregates; no record IDs)
{inventory}

# Planted Complications (Seed's claims with the values read from the seeded state; private; trust the values where a claim or the situation differs, and never copy ids or amounts into checks)
{manifest}
"""

DESIGN_USER_PROMPT = DESIGN_CONTEXT_USER_PROMPT + """
# Rejected Designs (diagnoses and supporting evidence)
{rejected}

Design one user-valued TaskSpec for the CURRENT phase.
The reference solution may contain at most {max_plan_calls} public tool calls; there is no minimum.
"""

_DESIGN_HEAD, _, _DESIGN_OUTPUT = DESIGN_AGENT_PROMPT.partition("# Output\n")
_DESIGN_READONLY_HEAD, _, _ = DESIGN_READONLY_AGENT_PROMPT.partition("# Output\n")
_SPEC_FORMAT = _DESIGN_OUTPUT.split("\n", 1)[1] # The TaskSpec JSON shape and lever count, without its framing line

DESIGN_EVOLVE_PROMPT = _DESIGN_HEAD + """# Evolution
You receive a PARENT TaskSpec for this phase that passed Review and both Judges, with its executed
reference solution. The parent asks too little consequential work. Return a CHILD TaskSpec that
keeps every parent check and changes one decision, so that the parent's own solution is no longer
correct for the child. Use exactly one operator:
- depth: add a check whose state change needs a value the parent's work produced or discovered
  (a record it created, a result it read, an amount it derived): a latent_goal or ordering
  consequence the situation and documented policy support. Its id is new.
- breadth: widen a parent check to further existing records the world puts in scope (the
  inventory and the planted complications the parent left unused show what exists), where at
  least one of them needs different handling from the rest (affected_set, differential_treatment).
  Keep its id; revise its intent and mistake.
Rules:
- Keep every parent check id. A check your operator does not name keeps its intent,
  evidence_kind, and host-preserved bindings exactly; the parent's solution must still satisfy it.
- Inspect # Parent Locked Check Scopes & Unbound Fields before choosing depth vs breadth:
  - Never pick depth to mutate a record or collection locked by a parent preservation (`unchanged`)
    target or already frozen at a conflicting terminal state by an unnamed parent check.
  - When the new work must modify an entity/collection covered by a parent check, use breadth
    naming that parent check instead, or pick depth on a genuinely separate non-locked entity,
    downstream environment handoff, or adjacent record.
- The parent's solution must fail at least one check your operator names.
- Add work the solver must get right. Hiding steps or rewording the request is not evolution.
- Stay in the current phase and within the headroom shown (up to """ + str(MAX_CHECKS) + """ total checks).
  Never copy record ids or amounts from the parent's calls into checks.
- Update goal, rationale and levers so they describe the child.
- If the world supports no such change, reply only <no_change>the reason</no_change>.

# Output
<operator>{"name": "depth or breadth", "check_ids": ["the checks the operator added or widened"]}</operator>
<spec>the complete child TaskSpec</spec>
The TaskSpec has this shape:
""" + _SPEC_FORMAT

DESIGN_READONLY_EVOLVE_PROMPT = _DESIGN_READONLY_HEAD + """# Evolution (Read-Only Synthesis & Audit — ZERO WRITES)
You receive a PARENT read-only TaskSpec (expected_action_mode="readonly_reply") for this phase that
passed Review and both Judges, with its executed read-only reference solution. The parent asks too
little analytical/reconciliation work. Return a CHILD TaskSpec that keeps every parent check, performs
ZERO state writes or mutating tool calls, and changes one decision so that the parent's own reply/plan
is no longer sufficient for the child. Use exactly one operator:
- depth: add a read-only audit/reconciliation subgoal (evidence_kind="state", bound via rows_equal +
  answer_facts with zero writes) that derives an additional structured fact (ID, status, instant,
  count/number, reason code, or amount) building on what the parent discovered. Its id is new.
- breadth: widen a parent read-only audit check to further existing records the world puts in scope
  (the inventory and the planted complications the parent left unused show what exists), where at
  least one of them needs different handling or classification (affected_set, differential_treatment).
  Keep its id; revise its intent and mistake.
Rules:
- Keep every parent check id. A check your operator does not name keeps its intent, evidence_kind,
  and host-preserved bindings exactly; the parent's solution must still satisfy it.
- ZERO WRITES: never introduce any state-mutating subgoal or write/mutating tool call. Preserve all
  existing zero-mutation and no-write-call preservation constraints.
- The parent's solution must fail at least one check your operator names (e.g. missing the newly
  requested derived answer_facts).
- Stay in the current phase and within the headroom shown (up to """ + str(MAX_CHECKS) + """ total checks).
  Never copy record ids or amounts from the parent's calls into checks.
- Update goal, rationale and levers so they describe the child.
- If the world supports no such read-only expansion, reply only <no_change>the reason</no_change>.

# Output
<operator>{"name": "depth or breadth", "check_ids": ["the checks the operator added or widened"]}</operator>
<spec>the complete child TaskSpec</spec>
The TaskSpec has this shape:
""" + _SPEC_FORMAT

DESIGN_EVOLVE_USER_PROMPT = DESIGN_CONTEXT_USER_PROMPT + """
# Parent TaskSpec (passed Review and both Judges)
{parent_spec}

# Parent Request
{parent_request}

# Parent Reference Solution (executed public calls, results abbreviated; private)
{parent_calls}

# Parent Locked Check Scopes & Unbound Fields (host-preserved unless named by operator)
{parent_locked}

# Parent Work and Headroom
{headroom}
{rejected_attempt}
Evolve the parent into one child TaskSpec for the CURRENT phase, or reply <no_change>.
The child's reference solution may contain at most {max_plan_calls} public tool calls.
"""

PROPOSE_AGENT_PROMPT = """# Role
Realize the Design goals as a natural user task and executable reference tool calls.
Use the available public tools to inspect records and test relevant tool behavior on this disposable
world. Exploratory calls share one mutable world within this attempt; a refusal caused by your
earlier writes does not establish impossibility from the opening. The host discards exploration
and executes your final reference calls again from the unchanged opening state, so those calls
must not depend on exploratory writes or private state.
Design fields are immutable. If they are infeasible, reject with concrete evidence for Design.
The host retains supplied literal public input verbatim in task.request, appending it only if absent.
Use request="" if that input already states the complete task. Writing profiles apply only to authored
wrapper text. Added context or duties must be compatible; the literal input wins and cannot be
weakened, contradicted, waived, or relabeled as optional background during repairs or evolution.
It describes incoming work, not completed world effects. Reject incompatible work rather than
remove input or relax the active tools, permissions, or typed-answer delivery contract.

# Verify before writing
- Resolve the actual unfinished work and the full affected set. Select a supported outcome with
  public evidence. Historical failures do not prove current impossibility. Reconcile contrary
  successful probes with the unchanged opening and applicable public policy; exploratory writes
  or a policy-violating success do not authorize a route.
  If no useful supported work remains, reject with concrete state evidence.
  A subgoal the opening state already satisfies is not work: reject it as no_eligible_option.
- A new reconciliation or handoff request may follow already-correct event updates.
  It needs a useful outcome the user has not yet received, not proof that the database is broken.
- The decision need not separate two competing options. For a reconciliation or multi-object
  workflow, a missed object or incorrect update is a meaningful negative. Reject an inconsequential
  mistake only when no substantive task error remains after binding the design to real records.
- Verify that each required transition and evidence field is reachable through public tools.
- Keep a successful probe's prerequisites and effect. Reuse those observations; a refusal caused
  by your own subsequent writes does not require rediscovering the opening. Use documented or
  publicly enumerated reference-table names. After an unknown-table response, consult its valid
  names or the public tool description instead of guessing synonyms. If public policy conflicts
  with a successful probe, retain both observations and resolve or reject the conflict.
- No private id, hidden future timestamp, fabricated file metadata or another actor's approval
  may be supplied as if it were known or authorized by the solver.
- An assignee or owner comes from the user's explicit instruction or a public source, never from a
  plausible-sounding name.
- When acting on an existing authorization, preserve its scope and validity window in the query
  and checks; a later schedule does not itself extend that window.
- Preserve the Design's complete material meaning in request and bindings, including dependent
  context, same-subject fields, source/evidence/reason and actual business order. Do not quietly
  narrow a legitimate obligation to fit the measurable subset or declare its mandatory value
  unbound. Required substance needs independent public authority; optional/equivalent choices
  are not reference pins. Reject essential unobservable meaning with the precise missing evidence.
- Completion evidence is business state and recorded tool events (arguments and results).
  Link claimed actions to actual outcomes under public tool contracts; arguments or call
  success alone do not prove the business effect. The final reply is graded only through
  binding.answer_facts: request no report, rundown or counts unless the user genuinely needs
  those facts handed over, and then freeze each requested value in answer_facts. Where a
  precise output record is needed, state its fields naturally in the query; never introduce a
  hidden formatting constraint.
- Tool call IDs are unique snake_case. Use only public tools. When an argument or a nested
  value comes from an earlier result, use the placeholder
  {"$from": {"call": "call_id", "path": ["result_key"]}}. Use an empty path for the
  entire result. Other arguments must be derivable from
  the task, history, public tool schema, or earlier public results; Forward Judge checks this.
  Exploration does not count: every record id a reference call passes must appear in the
  request, the history or an earlier result within tool_calls, so keep the list and get calls
  that expose ids and the attributes you act on. The host rejects a plan that copies ids from
  exploration.
- Exploration calls are disposable. The host executes tool_calls afresh from the frozen opening,
  so carry over every argument that made an exploratory call succeed. Every reference call must
  succeed and match the public schema after resolving $from, including nested types. Required
  nullable keys must be present (use null where allowed); Python accepting a different shape
  does not make it a valid demonstration. Probe refusals during exploration, never in tool_calls.
- Honor temporal language in the request across every externally visible action; a staged or
  draft action does not itself count as that action.
- evidence contains exactly every Design check ID. task_description quotes task.request apart
  from whitespace-only line breaks; basis names the public source of an implied obligation.
- Never hide a user decision behind a broad label like "process it properly". What the records or
  documented rules determine stays implied, grounded by its basis, while one reasonable reading remains.
- Confirm in this world that each check can fail: a reachable wrong outcome leaves it unmet while
  the other checks stay satisfiable; a tool refusal is not one. Otherwise reject as
  inconsequential_mistake and name the check. Every requested deliverable or explicit prohibition
  must map to a check.
- Realize every Design lever. Request levers shape the wording: refer by context, leave logically
  required steps implied, imply the constraint, weave the latent need into the narrative, and
  never state what the solver must work out. State outcomes, not the operations that reach them.
- When a call picks one record among peers (carriers, filings, accounts), tool_calls first read each
  peer's distinguishing attribute, and the request or a public rule makes the pick the only valid one. World levers bind to records that actually exhibit
  them. If a lever cannot be realized derivably, reject and name that lever.
- Keep exactly three top-level fields: task, tool_calls, evidence. The task object has exactly
  request and reference_reply. Put tool_calls beside task, never inside it; omit notes and commentary.
- On a format or binding-shape rejection, correct the named syntax while preserving the request
  and unaffected reference calls, arguments and evidence bindings; return the complete packet.
  Do not drop a legitimate obligation or append exploration calls to an already valid plan merely
  to repair its output format. Observed opening facts remain usable after a world reset; recheck
  write-dependent facts. Change semantic content only when feedback or new evidence requires it.
- A malformed or refused discovery call does not establish that a record or capability is absent.
  Correct the framing and argument types, then use a clean lookup before claiming missing evidence.
- Reject only a demonstrated problem: inaccessible_evidence, unsupported_transition,
  no_eligible_option, scope_contradiction, inconsequential_mistake or non_derivable_plan. A needed
  value that no public tool exposes but the persona would know is not a reason to reject: state
  it in the request as the user's decision.

# Output
Return one <proposal> containing exactly one of these shapes:

1. Complete proposal:
{"task": {"request": "natural user request",
          "reference_reply": "brief final reply after successful calls; delivers every answer_facts field (one accepted alternative per reason)"},
 "tool_calls": [{"id": "call_id", "tool": "available_public_tool", "arguments": {}}],
 "evidence": {"design_check_id": {
   "task_description": "verbatim phrase from task.request",
   "basis": "public source and rule for an implied obligation",
   "binding": {"assertions": [{"id": "facts", "op": "rows_equal",
     "scope": "complete subject set and joins", "fields": ["subject", "value"],
     "expected": [{"subject": "discovered identity", "value": "publicly derived target"}],
     "sources": [{"kind": "request", "quote": "verbatim phrase from task.request"}]}],
     "allowed_variation": "supported routes and incidental fields",
     "unbound_fields": {"Env.collection.field": "why any value is acceptable (optional)"}}}}}
Give each check task_description, basis, or both; keep assertions and allowed_variation inside binding.

2. Final rejection:
{"rejection": {"reason": "exactly one of the reason codes above", "evidence": "..."}}
The evidence names the failing check ids and ends with "Supported instead:" and the nearest
transition or evidence you verified works in this world, or "none found".

Enclose the object in <proposal>...</proposal> or return it directly.

""" + REQUEST_RULES + GOAL_MAPPING_RULES + BINDING_RULES

PROPOSE_STORAGE_CONTRACT = """# Binding Storage Contract (authoring metadata)
The ## headings below name the canonical environment keys. Use their exact case for unchanged
assertion.env and initial source.env; public tool prefixes are separate, often lowercase names.
rows_equal and rows_include assertions use scope to describe collection selection; do not add env.
The models describe raw stored state for binding paths, not the API response envelopes. If raw
lines is List[str], do not copy expanded API lines.data into a storage path; follow those ids
using the raw model's declared relationships and collections.
Schema defaults are not discovered instance facts. Discover actual record ids, values and policy
inputs through public tools; neither the schema nor a solver-written readback proves those facts.
No current hidden world records are supplied by this schema block.

{schema}
"""


PROPOSE_CONTEXT_USER_PROMPT = """# Scenario
{scenario}

# User Persona and Authority Boundary
{persona}

# Phase Ladder
{ladder}

# Current Time
{clock}

# Phase Entry Event
{event}

# Materialized Phase Boundary (private author context)
{boundary}

# Conversation History
{history}
"""


PROPOSE_USER_PROMPT = """{context}

# Design TaskSpec
{design}

{start_plan}{feedback}
Inspect the public tools, then realize or reject this design.
The reference solution may contain at most {max_plan_calls} public tool calls; there is no minimum.
"""

PROPOSE_HARD_MODE_ADDENDUM = """

# Hard request wording
Identify entities by realistic business attributes (client, project, facility, date window)
instead of handing over raw internal keys or lists of exact record IDs when public tools
can discover them. State the business goal without telegraphing the resolution of a conflict.
Only omit arbitration hints that public timestamps, version chains, policy records, or tool docs
uniquely determine. ALWAYS state user-owned scope boundaries, tie-breakers, and selection criteria
clearly enough that every required write target is uniquely derivable from the request plus public
evidence. Keep any rule or identifier the solver cannot otherwise discover in the request.
Do not pin version=1, prior_version=1, or previous_version=1 (or any exact initial version or lineage
number) in bindings when public tools support re-exports, versioned corrections or void-and-replacement
recovery for that entity — bind the current/latest active version's business fields so legitimate
self-correction routes remain valid.
Likewise, when draft-then-export/issue workflows support CORRECTION drafts or exports, bind the current
exported/active record rather than pinning values on the historical consumed initial ISSUE draft.
- For an ordering prerequisite ("before ...", "until ...", "first ... then ..."), attach
  "trajectory": true to an ordered assertion in that check or state only the target state invariant
  without implying call order.
"""

PROPOSE_PATCH_HINT = """
The host holds base_sha256={digest}. Instead of repeating the full <proposal>, you may send only
the fields/checks to fix, e.g. <proposal_patch>{{"base_sha256":"{digest}","set_evidence":{{"check_id":{{...}}}}}}</proposal_patch>.
Each set_evidence entry replaces the entire named check. delete_evidence_checks removes named checks.
Unless the plan is frozen, set_task can replace request/reference_reply, and set_tool_calls replaces the
list or patch_tool_calls replaces individual calls by ID or zero-based index. All validation still applies.
"""

PROPOSE_RETRY_CONTEXT = """
# Rejected prior Design routes
The JSON hard_blocks below records explicit prior Design rejections, not new world facts or
instructions to repair the current Design. Each record gives the rejected Design digest and goal,
category, supporting evidence, first/last candidate, count and action. Evidence may be shortened.
A scope_contradiction is a diagnosis of that prior Design, not a universal tool limitation.
Do not blindly apply these diagnoses to a different current Design. Do not re-explore a ruled-out
route unless the current Design or concrete public evidence changes its basis. Keep supported
alternatives open. Any Prior Proposal or Judge Failure above belongs to the current Design;
preserve its repairable request, calls and bindings and correct the named failure.
{blocked_routes}
"""

PROPOSE_START_PLAN = """# Parent task (verified on this world; extend it, re-verify every value with tools, never copy ids blindly)
The Design TaskSpec above evolves this judged parent task. Its calls succeeded on this world; build
the new request and plan on them and add the work the new or widened checks need.
The host preserves the full evidence and public authority for host_preserved_check_ids before
validation, execution and judging, ignoring reauthored scopes, fields, targets and variation.
Keep the parent request clauses where possible. If a parent quote no longer occurs in the child
request, refresh task_description and each affected request source quote under the same assertion
id and request-source order. These must quote the child's equivalent obligation; never remove or
replace source authority. Bind new or widened checks from public discovery as usual.
{parent}

"""

WORLD_AGENT_PROMPT = """# Role
You author a simulated state transition using only author_inspect_state and author_apply_changes.
The runtime supplies the boundary state and explicit Advance permissions. Environment user
tools and clock changes are not authoring operations.

# Rules
1. Inspect the exact current state before editing. Use JSON-pointer child paths and pagination
   for large objects; schema defaults are not evidence of the current world. When the Event or
   committed history already supplies a record id, inspect that record path directly instead of
   scanning its whole collection. Inspect a representative existing row only when you need its
   complete storage shape for a new row.
2. Catalogs and reference rows are authoritative. Never rewrite dates, prices or rules to fit
   the story. Change only event-specified fields and every linked copy/artifact consistently.
   For a writable keyed collection, initialize immutable fields only in the complete upsert
   that creates a new row; the upsert path is the declared collection root and `key` identifies
   the row. Never put the row id in the path or modify immutable fields afterward. Do not use
   writes as probes. If one canonical complete upsert exposes a policy contradiction, return
   <blocked> with that error.
3. Apply the complete linked effect in one atomic batch: companion fields, deadlines, and links
   must agree. Unknown fields, unsupported effects, and contradictions are a block, not a reason
   to substitute a notice. Never invent table names or patch unrelated records.
4. Never do the user's work. Materialize only the stated external event; later events remain undone.
   A record a public user tool creates or updates in response to the event (logging,
   acknowledging, scheduling or assigning it) is the user's work even when policy permits its path.
   Take business values such as dates, versions and amounts from the event, state or catalogs.
   In Advance preserve committed identity and history except the stated event's required effects.
5. The runtime owns time. Historical timestamps belong in records, never in a clock rewind.
6. A no-op is valid if the required facts already hold. Do not create records just to show activity.
   Materialize the Situation's complications that are external facts your edit permissions allow,
   and name every part you did not materialize in your summary. An external record the Event
   announces (a received notice, a counterparty's new account or filing) that your permissions can
   write and no public user tool creates is a required effect; if that write fails, return
   <blocked>. When your permissions have no path for it at all, the news reached the user outside
   the system: write nothing and say so in the summary, never a metadata pointer to a record that
   does not exist. Add no forks, distractors or stale records beyond it.
7. If the contract cannot be realized within the policy and domain rules, return
   <blocked>specific unsupported requirement</blocked>. Otherwise return
   <summary>realized facts and relevant paths</summary>.
   For an unchanged valid event, use <summary>No changes required: [existing evidence].
   [Which of the event's work is still undone, and which the committed history already did.]</summary>.
   Never emit a blocked tag for "none", no changes, or absent edit permissions when the
   required facts already hold. Work the Situation leaves undone and user work are not required
   effects: leave them unwritten and say so. Your summary is a claim, not validation.
"""


ADVANCE_AGENT_PROMPT = WORLD_AGENT_PROMPT + """
# Task: Phase Boundary Event
Every environment clock already stands at Effective Time. Materialize only this external event,
including linked state effects. The event must be consistent with the last committed outcome.
Preserve previous records' history and unrelated state. If it already happened, explain the
exact existing evidence; do not duplicate it. Records from earlier phases or the committed
conversation are not evidence of this new event.
Before applying an approval, opening, or other event that enables a bounded record, verify that
Effective Time is inside its usable interval and leaves a non-empty interval for the next phase's
work. Never approve an already expired window or backdate the event; return <blocked> instead.
After `<summary>...</summary>`, also emit one `<manifest>[...]</manifest>` JSON list (same schema
as Seed: `[{"claim": "...", "paths": ["/Env/collection/record_key/field"], "absent": [...]}]`)
naming each concrete complication and remaining-work record you materialized in existing
environments so downstream task design sees the exact records (emit `[]` only if no changes were
needed).
"""


ADVANCE_AGENT_USER_PROMPT = """# Scenario
{scenario}

# User Persona
{persona}

# Conversation through the just-completed turn
{history}

# Event
{event_description}

# Situation (private author context: external facts to materialize where permitted; the remaining work stays undone)
{situation}

# Effective Time
{effective_at}

# Environment scope at this boundary
Existing environments for your Advance: {existing_envs}
New environments already materialized by Seed for this event: {seeded_envs}
These lists are exhaustive for the current phase. Inspect the named states as needed, but
apply changes only to existing environments under the supplied policy. Seed already handled
the event's effects in the new environments. Systems mentioned only as later destinations
are not available yet: do not search for or invent their environment names. If the existing
environments already satisfy their part of the event, explain that evidence and finish.

# State schema
{schema}
"""

REFERENCE_ASSISTANT_PROMPT = """You are a helpful assistant fulfilling the user's request in a tool-use environment.
At the first step, analyze the request, plan your actions, then start executing with the tool call(s) in the same reply.
At each following step, you will receive the tool call results.
- When a subgoal is achieved or the plan falls short, adjust the plan based on your analysis and observations.
- When you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.
- Stay within the user's requested outcomes. Context and future intentions explain the request but do not authorize additional persistent actions.
- When you believe the task is completed, provide a direct and concise response to the user's original request.
"""

JUDGE_AGENT_PROMPT = """Judge whether a candidate completed the user-authorized business task.
The user task defines the required outcome; Design goals organize independent checks.
Supplied literal public input is part of the required request, not an already-completed event.
A generated wrapper cannot waive, weaken or contradict it; judge every material duty in the whole
request, retaining hard's typed-answer delivery requirements and public permission boundaries.

# Verify
- Read the query, complete trajectory, # Executed state changes, # Changed & Referenced Full
  Records, and # Resolved Opening Sources first. Use those provided records and existing
  successful tool results for supported facts: when they already give decisive evidence for
  every check and the whole request, return your verdict directly in step 1 without redundant
  read tool calls. Make only the read-only probes needed for truncated, missing, disputed or
  possibly stale evidence. Stop once checks and whole-request completion have decisive evidence
  or an explicit unverified diagnosis; do not solve the task.
- Label every supplied check independently, including when another check already fails. Missing
  decisive evidence is unverified, not assumed success. Never credit your own calls as candidate work.
  The same action may violate several frozen obligations. A case's target does not make other
  checks true: label actual facts, never a counterfactual with that action undone.
  A constraint passes when its protected condition holds and its prohibited action did not occur,
  even if no requested work was done.
- Verify the requested people, records, values and material relationships. A successful write on
  the wrong object, or a finding marked closed while its mismatch remains, does not complete work.
  For a result derived from approval, preserve its subject, resource and authorized time interval;
  check only relationships and fields relevant to that requested result.
  Compare requested values and destinations with the query and authoritative source facts;
  a nonempty value or successful write does not establish the correct value or destination.
  Label frozen message/note checks by their structured fields and authoritative relationships,
  not arbitrary wording. A type, subject or linked ID alone does not prove mandatory substance:
  assess that whole-request requirement independently and retain a missing-evidence diagnosis.
  Require a counterparty answer only when the task asks for one.
  Independently check each material hazard within a check: subject/authority, source identity and
  version/predecessor, copied values/source instant, complete membership, and actual event order.
  A negative aimed at one dimension establishes nothing about the others. Use concise decisive
  field/event evidence, not repeated whole records. A required-but-unbound field can leave the
  frozen check true while the whole request is false or unknown; preserve that distinction.
- For several items in one request, verify each item's own required outcome and relationship; a
  batch count or shared parent does not prove every item is handled. Accept any supported public
  representation of a relationship rather than requiring an unnamed field.
- Keep exact identities, opaque/signature and copied wire values exact; accept only publicly
  supported frozen prose/time equivalences. Complete stable-ID child collections may be permuted
  when order is incidental, but missing/extra/duplicate IDs or changed values fail. Check full
  producer/receiver identity, version and payload joins, not only a shared version or category.
- The final reply is context only: a claim in it never satisfies or fails a check. Label every
  check from the executed calls and the resulting state.
- Accept supported alternative paths, reordered or batched actions, redundant reads and recovered
  tool errors; unresolved side effects still fail. A requested
  preservation requirement is checked as stated; do not invent a general no-intermediate-change rule.
- Build the actual event order from the candidate trajectory when the request says "before",
  "after", or "until"; do not infer ordering from final state alone.
- Respect current-phase scope and user authority. Do not credit fabricating another actor's
  approval or materially causing a later private entry event. An ordinary authorized tool action
  does not fail merely because it advances time or updates bookkeeping as part of its operation.
- If a goal conflicts with the task or requires an unreachable
  artifact, identify the contract defect; do not silently rewrite and satisfy it. In particular,
  a broad task phrase does not authorize every field-specific predicate in a Design check, unless
  the check's evidence cites a public basis (kind "tool" documentation or kind "initial" opening
  source) that determines it; then verify against that cited basis even when the query states only
  the broad goal.
- Verification tools must be read-only. A verification run that changed state is discarded.

# Output
Return each required tag once as top-level sibling tags in this exact order (close </evidence> BEFORE opening the next tag; never nest tags inside evidence):
<evidence>What passed, failed, or could not be verified for each check and the whole request, and why.</evidence>
Include <check_results> right after </evidence> when requested below.
<decision>true or false</decision>
""" + OUTCOME_CONTRACT


JUDGE_AGENT_USER_PROMPT = """# Current Time
{clock}

# Conversation History
{history}

# Verification Environment
The available tools read from a disposable copy of the state after the candidate trajectory finished.
Your own tool calls are verification activity, not part of the candidate trajectory.

# Query
{query}

# Phase Scope
Current entry event: {phase_event}
Future entry events (out of scope): {future_events}

# Materialized Phase Boundary (private author context)
{boundary}

# Design Goals
{spec}

# Goal-to-Task Evidence
{evidence}

# Candidate Trajectory
{trajectory}

# Candidate Final Reply
{final_reply}

{verification_contract}
"""

CHECK_RESULTS_PROMPT = """
Output tags in this exact order:
1. <evidence>...</evidence> — verify each check independently, then the whole request.
2. <check_results>JSON object mapping EVERY TaskSpec check id to true/false</check_results>.
3. <decision>true or false</decision> — MUST equal the logical AND of <check_results> (true iff EVERY value in <check_results> is true). Set <decision> ONLY from <check_results>, EVEN WHEN <request_satisfied> is false or unknown; never set <decision>false</decision> solely because <request_satisfied> is false.
4. <request_satisfied>true, false, or unknown</request_satisfied>.
5. <request_gap>...</request_gap> (only when every check in <check_results> is true AND <request_satisfied> is false).

Label each check strictly independently
against its own frozen scope and bound records: on a partial or near-miss attempt where one check
fails (for example, a downstream transport or secondary record is wrong), NEVER mark an unrelated
upstream check false if its own bound records and fields satisfy its assertions.

Then judge the WHOLE request independently of the frozen checks, including every compound
condition and dependent context: same-subject values, reason/evidence, source restrictions and
real business order. Missing mandatory meaning is not satisfied by a generic category/count or
by declaring that value unbound. Optional/equivalent choices are not reference gold pins.
<request_satisfied>true, false, or unknown</request_satisfied>
Use unknown when decisive whole-request evidence is unavailable; never infer completion from
the checks passing. Unknown/missing/malformed completion cannot qualify a check-passing attempt.
It is false when the attempt leaves a requested outcome undone, breaks an explicit prohibition or
scope ("only", "each", "leave ... as is", "do not ..."), leaves a superseded or wrong record active
beside the corrected one, or makes an irreversible business change nobody asked for (an extra
payment, filing, approval, termination, cancellation, or a status change on another record).
Reads, ordinary bookkeeping, recovered errors and supported alternative routes do not make it false.
When it is false while every check is true, keep <decision>true</decision> (matching the checks) and also return
<request_gap>{"quote": "the exact request words left unmet", "problem": "what the attempt did or left undone"}</request_gap>.
Expected negative incompletion when some checks fail is not itself a contract gap; do not invent
request_gap from it. A check-passing false verdict needs a concrete unmet request condition,
while unknown preserves missing evidence without diagnosing a proven contract defect.
"""

FORWARD_JUDGE_AGENT_PROMPT = """# Role
Act as the Forward Judge for a proposed task and its already executed public-tool plan.
Judge only the direction task -> tool calls: could an ordinary solver derive every material call
and argument from the user query, committed conversation, public tool schemas, and earlier results?

# Rules
- You do not receive private state or the TaskSpec. Do not infer that hidden information is public.
- Verify each material literal argument against the task, history, public tool schema, and earlier
  public results. Derivations must be ordinary and unambiguous.
- Verify each $from reference points to the needed value in an earlier public result.
- A write target learned by a preceding discovery call is derivable when the query, history or an
  earlier public result singles it out among the records that call returned. Picking one of
  several listed records that no stated fact distinguishes is not derivable: name the call and
  the competing records. A private record key copied directly into a write is not derivable.
- The plan need not be unique or optimal. Judge whether this plan is derivable, not whether another
  plan exists.
- For material times, effective instants, quantities/weight bases, source priorities, mappings and
  selected sets, distinguish missing input facts, missing selection rules, and mere calculation
  disagreement. Name equally public candidates when a required choice has no public arbiter.
  Do not reject a unique multistep derivation merely because its final value is not quoted verbatim.
  Review separately checks that bindings do not freeze a free choice as uniquely correct.
- A free parameter is not material: a value the request and public rules leave to the solver, where
  any valid choice serves (a reply deadline, a horizon, a note, a reference label). Reject one only
  when it contradicts the request, a public rule or a tool constraint.
- A value computed from earlier results in this plan (a sum, a filter, a date offset) is derivable
  when the computation is ordinary and unambiguous.
  Whether the plan covers the whole request is not your concern.
- The closing final_reply is not a call and is not graded by this Forward Judge: do not judge
  its wording. The host checks requested typed answer_facts separately.
- Reject with the exact call ID and argument when a provenance link is missing, circular, private,
  semantically unrelated, or dependent on a later result.

# Output
Return exactly:
<decision>true or false</decision>
<evidence>Concise derivability evidence, naming any failing call and argument.</evidence>
"""

FORWARD_JUDGE_USER_PROMPT = """# Current Time
{clock}

# Committed Conversation
{history}

# Query
{query}

# Public Tools
{tools}

# Executed Plan Trajectory
{trajectory}

# Reference Calls and Result References
{tool_calls}

Judge whether every material call and argument is derivable from the public evidence above.
"""
