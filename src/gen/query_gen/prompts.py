"""Prompts for the QueryGen pipeline."""

import json

from src.gen.task_contract import (
    CHECK_SEMANTIC_DIMENSIONS,
    DIFFICULTY_LEVERS,
    EVIDENCE_RULES,
    MAX_CHECKS,
    MAX_INITIAL_CHECKS,
    MAX_LEVERS,
    MAX_PRESERVATION_CHECKS,
    MIN_LEVERS,
    OUTCOME_CHECK_GUIDANCE,
    OUTCOME_CONTRACT,
    REQUEST_LEVERS,
    REQUEST_STYLES,
    TASK_FAMILIES,
    TASK_QUALITY_GUIDANCE,
)


REVIEW_TAG = "review"

_CHECK_OWNERSHIP_RULES = """# Check-local credit
Each check owns exactly its request-grounded intent: prove every part without assuming another
check passes, but do not import another check's conditions merely because the reference met them.
Settle that ownership before labels. A faithful mirror of an incorrect source earns copy credit
only when its own intent requires mirroring, not independent source correctness. A successor-value
check owns release status only if its intent requires it. Preservation can pass while affirmative
work fails; a new-work check owns protection of older records only if its intent says so.
One action may affect several genuine obligations; incidental overlap is not another obligation.
Keep source correctness, faithful receiver transfer, event-time facts and final completion distinct.
An exact copy of a wrong producer value passes a pure transfer check, fails source correctness,
and cannot complete the whole task. Bind capture-time notes to immutable creation/event evidence;
later disposition may overwrite a mutable note without falsifying the original capture.
Whole-request failure does not make every subgoal false, nor does local credit establish completion.
Whole-request totals and completion duties need their own explicit owning intent; never hide them
inside an unrelated row check. A local success may coexist with another failed correction or total.
"""

REVIEW_AGENT_PROMPT = """# Role
Review the WHOLE request against the frozen Design and bindings before outcome judging.
Read the request and public basis independently first. Own every material clause's coverage,
each graded condition's authority, intent preservation, naturalness and evidenced residual decisions.
Use the captured reference outcome and dialogue to test whether the bindings replaced any requested
effect. Backward independently labels completion; Forward checks derivability. Do not re-execute calls.

# Decision
Block demonstrated missing obligations and unsupported restrictions, not courtesy, incidental
precision, or stylistic preference. Reconcile the current request against the Original Request
Within This Design and cited public authority BEFORE giving any verdict (including the first
Review). Preserve material scope, preferences, authorization, prohibitions, and supported
alternatives; only an explicit Design restart may change intent. Report material drift in
`quality.intent_drift` even when bindings pass. Naturalness and lever leaks are diagnostic quality
issues; intent drift and missing/unsupported obligations always block. Recheck earlier findings
against current evidence rather than inheriting stale verdicts.
For each check return:
- `ok`: `task_description` covers its whole intent or an applicable public basis entails it.
- `propose`: existing public facts/fields/relationships can fix a missing binding/citation or restore
  original intent. Never invent user preferences to justify a reference-specific binding.
- `design`: the intent imposes an unsupported restriction, contradicts the request, has unarbitrated
  conflicting sources, or requires unobservable meaning (e.g. mandatory new prose without structured
  facts or a public template). Report `unsupported_contract` rather than weakening Design or using
  proxies; late binding repair freezes Design and must retain an unsupported result.
A material public duty with no owning Design intent is a Design defect, not a missing field on an
unrelated check. Mark its clause unsupported and reject/redesign; never attach a whole-request total
to one row's local check merely to make all clauses appear covered. Binding-only repair cannot add
or widen intents, so it must retain this Design rejection when unchanged intents cannot own the duty.
A cited public tool contract or opening source is authoritative only for the rule it actually
entails (same actor, subject, time/window, conditions). Never ask Propose to paste a tool field list
into the request.
Check JOINT satisfiability of all material clauses against the actual public API. An unavailable
required course cannot become pricing-only work; a required citation update cannot privately waive
existing-number preservation. Necessity is not authority. Mark incompatible or unverified essential
requirements unsupported/design, retaining the frozen original request for explicit redesign.
""" + _CHECK_OWNERSHIP_RULES + """
Leave `problem` empty for `ok`. For host-preserved inherited checks, do not re-litigate approved
scope/authority unless new/widened checks collide or request quotes went stale; mark `design` only
if the child genuinely requires changing the inherited contract.

# Authority and meaning
- Ground initial facts in their named public tool and tool rules in actual docs — never private
  snapshots, Design prose, solver readback, or unrelated historical examples. Distinguish
  materialized records, complete external/user input, permitted future actions, and private plans.
- Bind subject AND required values on the SAME artifact (identities, amounts/currencies, quantities/
  units, dates/windows, role, reason, authority, boundaries). Counts, categories, statuses, pointers,
  nonempty notes, or solver-authored Booleans do not prove independent meaning.
- Inspect captured caller-controlled values as nonblocking evidence of what was written, not an
  inventory of additional obligations. Importance comes from the public request and authority,
  never merely from a write. Bind every material source/recipient fact in mandatory_fields.
- Inventory required factual content from the request BEFORE reading schema fields: free wording
  does not make factual content (defect identity/content, thresholds, explanations) optional. A
  summary is optional only if underlying material source facts remain covered; missing schema
  capacity requires `unsupported` coverage, never keyword/proximity proxies.
- Join producer and recipient by actual source identity, version/instant, and material payload —
  an in-window date cannot substitute for the source instant. Canonical expected instants use
  `instant()` (`+00:00`, preserving fractional seconds); signed wire text stays exact. Generated
  recipient spelling may vary while dynamic source equality stays bound. Check newly derived
  producer reasons/determinations independently at their source.
- Distinguish drafting/preview from completion/recipient receipt. Assistant replies are ungraded:
  "tell me", "read back", and a requested final checklist remain communication even if their answer
  exists in a tool result or stored state. Include reply in evidence_modes for ANY required
  communication, including "hold AND tell me which digits are unresolved"; a prohibition cannot
  swallow the reply obligation. An explicit tool evaluation is different from telling its result.
  Only a genuinely requested persisted deliverable can be graded as state, never a substituted one.
  Respect conditional holds/drafts; never fabricate inspections or rewrite immutable receiver records.
- Required complete-artifact byte count/SHA-256 must match the complete authoritative bytes and
  publicly supported computation, not a caller-declared string copied back by a tool. A tutor's
  ability to recompute does not waive a required digest. Preview-only evidence cannot prove the full
  artifact; keep that limitation and mark unsupported rather than authenticate unseen bytes.

# Scope, order and alternatives
- Select subjects by identity/relationships BEFORE testing required values; include every required
  child/operative member (filtering by desired status/value hides wrong rows). `rows_equal` checks
  exact unordered multiset membership; `rows_include` permits justified harmless extras. Allow
  documented superseded/voided recovery history while retaining wrong active rows and any forbidden
  attempts. Reconcile request, `allowed_variation`, and assertion scope together.
- Resolve public scope before binding: "every party on that sheet" and "affected asks" may name
  different sets. If public authority cannot settle the conflict, reject/redesign; private Design
  intent cannot silently narrow the former or authorize broadening the latter.
- For each preservation predicate, explain in `why` which resolved opening facts make it hold
  independently of repairs; prefer `unchanged` for persisted scopes. Getter-derived views are not
  stored fields or mutation permissions.
- Real temporal/ordering clauses require `trajectory: true` comparing actual successful-event
  position among relevant events (never absolute call offsets or identity-assigned indices); include
  failed calls when attempts are forbidden. Existential post-input evaluations do not ban earlier
  read-only diagnostics.
- The host blocks every unpermitted field/create/delete even inside claimed records. Authorize
  necessary public-route side effects and claimable inactive/draft recovery records by subject and
  lifecycle; never authorize blanket logs/timestamps or whole collections.
- Accept supported full-outcome alternatives: authorized executors, split/batched effects by
  business identity/currency, equivalent public sources, current versions, and permitted correction
  histories. Do not freeze allocated IDs, revision counts, or optional wording without authority;
  bind operative status and lineage, not `version: 1`. Normalize equivalent instants or genuinely
  set-like arrays only under public equivalence. Optional unordered_fields names projected list
  fields with unordered OUTER multiset membership; all other nested lists retain their actual order.
  Duplicates, value types, literal text, signed wires and mandatory business sequences stay strict.

# Quality and levers
Assess the actual task independently (advisory targets are not achieved labels).
- `quality.family`: classify accurately across all 6 families — do not collapse constraint-based
  scheduling/budgeting (`planning_allocation`) or root-cause fault remediation (`diagnosis_recovery`)
  into `reconciliation` or `adjudication`.
- `quality.presentation`: select the actual format; use `"follow_up"` on phase 2+ requests that
  explicitly continue or amend a committed prior turn's outcome.
- `quality.naturalness`: name concrete unnatural tone/procedural dictation/obfuscation or unrelated
  goal padding, or `""`. Material ambiguity, conflicting goals and missing obligations must ALSO
  block via existing check/clause gates; never reduce those defects to a quality-only style finding.
- `quality.intent_drift`: name material differences from Original Request Within This Design, or `""`.
- `quality.choices`: record each actual decision once with a stable id, decision, evidence and kind:
  consumer_selected, tool_computed, or public_given. For consumer_selected, name consequential
  alternatives and the one unresolved discriminant in decision/evidence. Lookups of a named revision,
  supplied enum answers and update/preserve follow-through do not create independent choices.
  Cite actual calls/arguments; a tool computing an amount is not consumer derivation. Zero is valid.
- `quality.goal_narrowing`: name the original planned goal and the realized narrower outcome plus
  blocker/evidence, or "". A mirror/hold/correction request is useful but not completed transformation.
  An explicitly supplied hold is public_given, not an inferred prerequisite. Planned-goal shrinkage
  after an explicit Design restart is recorded here; same-Design request shrinkage also blocks as
  intent_drift. Never confuse completing revised phases with completing the original business goal.
- `levers`: list every Design lever in order with only lever, choice_id and leak. `leak` is the
  shortest exact request span giving away a solver decision (user-known IDs, essential facts,
  preferences and scope are NOT leaks). Unrealized/leaked/tool-automated levers leave choice_id
  empty. A realized lever references one consumer_selected choice in quality.choices, the SINGLE
  decision/evidence authority; do not duplicate or paraphrase that prose in the lever. One choice
  supports at most one lever. Its evidence must distinguish a consequential plausible alternative,
  not bounds picking, enum mapping or explicit current-version lookup. Zero realized levers is valid.
- `quality.decision_delta`: only for an explicit evolution parent (never a repair candidate), name
  the NEW residual decision with evidence and no goal narrowing; otherwise "".
- `quality.check_semantics` is optional, backward-compatible private metadata:
  [{"check_id": "existing Design ID", "dimensions": ["semantic enum"], "evidence": "support"}].
  When provided, link each assessed check once to the dimensions its owning intent actually covers.
  A check may cover several dimensions; there is no minimum diversity or tag/check-count target.
  Evidence names the public obligation and frozen comparison/relationship that supports the label,
  including a discriminating wrong outcome. Valid citation shape is NOT host semantic proof.
  If support is missing, omit that annotation (unknown), never invent evidence or mark it passed.
  These annotations cannot waive clause gaps, change bindings, add obligations or alter reward.
  Missing or unlisted checks remain unknown, not semantically empty; choices and levers remain
  Review reports, not independently measured difficulty. Use only the following dimensions:
""" + json.dumps(CHECK_SEMANTIC_DIMENSIONS, ensure_ascii=False) + """

# Supported task families
""" + json.dumps(TASK_FAMILIES, ensure_ascii=False) + """

# Request presentations
""" + json.dumps(REQUEST_STYLES, ensure_ascii=False) + """

# Clauses
List every numbered sentence in order. kind is obligation (outcome), prohibition (action/record
protection), or context (no new deliverable). Dependent context still constrains its outcome.
Courtesy alone is not a deliverable. Material user-supplied facts remain inputs, including facts that
constrain a later copy; context is not permission to discard them. A requested action/report/count
is observable work, not courtesy merely because replies are ungraded.
The host supplies each COMPLETE sentence by ID. Do not copy or partition its text. Assess ALL
conjuncts together, including dependent facts, prohibitions and communication: kind=obligation if
any conjunct requires an outcome, else prohibition if it protects conduct/state, else context.
evidence_modes is a nonempty unique subset of state, event, reply, context, covering every required
meaning. Context is used ALONE for framing, never alongside outcome modes for harmless background
inside an obligation. Use state/event/reply for the required outcomes; if material meaning lacks
permitted evidence, mark coverage=unsupported with the gap instead of hiding it in mixed context.
Include reply for any required user communication and event for required action timing.
satisfiable is yes/no/unknown for the WHOLE sentence jointly with ALL other public requirements, not
API reachability in isolation. Unsupported/unknown joint feasibility, reply-only meaning and required
context-only meaning block regardless of declared covered status. An event mode needs a cited actual
trajectory comparison; final state alone cannot establish its occurrence or order.
exceptions lists every relied-on carve-out as {source: request|original_request, quote: exact span}.
Use [] when none. Only the actual frozen original public request can authorize an exception to its
own requirements; neither check intent, API necessity, reference success nor private commentary does.
For exceptions use {source, span_id} instead of {source, quote} when a supplied complete span fits.
For a lever leak use {"span_id": "supplied request address"} instead of recopying that span; use "" for none.
The host resolves addresses to exact decoded source text and checks the source hash. Exact shorter
quotes remain supported. Exceptions must belong to BOTH the named request and frozen original;
no paraphrase, ellipsis or newly appended permission. Authentication is not proof of applicability.
- coverage is REQUIRED independently of kind and the available schema:
  covered: the whole clause is established by its cited comparisons/public invariant, genuine context
  loses no required meaning, or a prohibition is wholly protected by the host as described below;
  missing: an observable required fact, source relationship, evaluation or condition is not bound;
  unsupported: required meaning has no faithful permitted evidence, including response-only work.
  Missing and unsupported always block even if checks say ok or other fields are covered. Use why
  to identify the precise uncovered meaning, including meaning without any stored field; do not
  invent a field to report it. A compound clause takes its weakest coverage disposition.
- assertions maps owning check IDs to {frozen_assertion_id: [actual_compared_field, ...]}.
  Include derived event/join fields; for unchanged cite protected persisted fields, not ignored
  fields. Context may share the mapping without adding a deliverable.
- mandatory_fields maps EVERY material stored source/recipient field required by the sentence
  to [check_id, assertion_id, compared_field], or [] for a gap. Do not list only fields already
  bound. Include required defect identity/content and source meaning, not just location/status.
  Required literal values cannot also be arbitrary on that subject. Generated spelling may be free
  while its identity/equality is bound; name that derivation in why. An empty-set assertion about
  a different subject does not pin a generated ID on the legitimate subject. Every covered stored-outcome
  obligation needs this ledger, including source-copy and factual content. For existing fields keep
  uncovered requirements as []; when the schema has no corresponding field, declare missing/unsupported
  coverage and name the absent meaning in why/problem instead of omitting it or inventing paths.
  A genuinely event-only obligation may leave mandatory_fields empty when assertions cites actual
  compared event facts on a trajectory:true assertion; do not invent stored-field names.
- Start why with required effect -> actual evidence surface -> residual gap (or none), THEN cite
  the owning assertions. Preserve every conjunct: producer availability is not recipient receipt;
  safe refusal is not a separately requested record; declared time is not actual action time;
  changed wording is not source truth. Accept emission-only scope when explicitly sufficient.
  State what each check independently proves, including opening truth for preservation and actual
  event-time evidence. Missing owning intent/capability routes to Design; an observable missing
  comparison within an existing intent routes to Propose. Valid addresses do not prove entailment.
- problem names the coverage gap; violation is a concrete wrong attempt that still passes every
  frozen check, or empty if none is established. Use missing/unsupported coverage for either gap.
  Both explanations block even if coverage incorrectly says covered; coverage alone determines
  clause ownership, never a prose prefix. Unsupported meaning routes to Design even with ok checks.
- A prohibition with empty assertions/mandatory_fields is covered ONLY for protected records/fields
  wholly outside this binding's explicit permitted mutation scope; name them
  in why and leave problem/violation empty. This does NOT cover a permission that waives a requested
  protection, authorized bookkeeping whose scope is unjustified, opening drift, or forbidden
  intermediate actions restored later. Never discard a legitimate clause to fit the checks.

# Output
Inside <review>...</review>, return this JSON object with actual values, not type placeholders:
{"checks": [{"check_id": str, "verdict": "ok" | "propose" | "design", "problem": str}],
 "levers": [{"lever": str, "choice_id": str, "leak": str}],
 "quality": {"family": str, "presentation": str, "naturalness": str,
   "intent_drift": str, "decision_delta": str, "goal_narrowing": str,
   "choices": [{"id": str, "kind": "consumer_selected" | "tool_computed" | "public_given",
                "decision": str, "evidence": str}]},
 "clauses": [{"sentence": int, "kind": "obligation" | "prohibition" | "context",
   "coverage": "covered" | "missing" | "unsupported",
   "evidence_modes": ["state" | "event" | "reply" | "context"],
   "satisfiable": "yes" | "no" | "unknown",
   "exceptions": [{"source": "request" | "original_request", "quote": str}],
   "assertions": {"check_id": {"frozen_assertion_id": ["compared_field"]}},
   "mandatory_fields": {"Env.collection.field": ["check_id", "frozen_assertion_id", "compared_field"]},
   "why": str, "problem": str, "violation": str}]}
List every check, lever and numbered request sentence exactly once, in order. Copy exact
check_id, assertion_id and compared fields from # Frozen Bindings and Citation Vocabulary (or
the preserved-field supplement for unchanged); never cite raw columns absent from a projection.
Every covered stored-outcome obligation MUST map its material fields in mandatory_fields;
pure framing is context, not a deliverable. Missing comparisons are [] and block acceptance.
Optionally add check_semantics to quality using the shape above; no other new fields are required.
""" + TASK_QUALITY_GUIDANCE + OUTCOME_CHECK_GUIDANCE + EVIDENCE_RULES


REVIEW_AGENT_USER_PROMPT = """Review the authoritative outcome contract now."""


REQUEST_RULES = """Grounding — every fact must be real:
- Ground current facts in discoverable materialized records, committed history, or complete
  authoritative user/third-party input. Keep permitted future solver actions separate from facts
  already true. Private plans, manifests and author summaries cannot fill missing evidence.
- A pending delivery, reply, approval, or other external fact remains pending unless current
  public evidence establishes it. A legitimate external wire may be supplied in the request with
  its actual source and required contents; an invented payload cannot repair a missing record.
- Keep real user-known names, IDs, technical references, amounts and essential facts when natural for the persona. Tool/API names and structured data are appropriate when genuinely part of the user's work. Never invent private keys or hide useful references merely to create lookup friction; internal construction metadata is not user context.
- Treat attempt trajectories as diagnostic evidence only: their calls and results did not happen in the continuing world. Never carry an attempt's generated ids, records, replies, confirmations, or other outcomes into a new query unless the conversation history or current state independently establishes them.
- A later phase Event is private author context, not solver evidence. If the current outcome must
  remain usable through that Event's exact time and no public tool exposes the schedule, state the
  time naturally in the request as a user-known deadline or window boundary. Otherwise do not grade
  the current task against that hidden timestamp.
- Discover the actual public transition and storage limits before committing every requested outcome.
  If tools support only staging/queueing, do not call it completed billing/delivery. Reject an unsupported
  Design; asking for staging is an explicit redesign, not a same-request repair. Never remove a material
  explanation, approval or supplied fact because the current state/tool runtime cannot verify it.
- Required communication is unsupported by state-only rewards. Do not author "tell me the digits"
  then grade a hold, or "explain standing" then grade a stored determination. Persisted deliverables
  must genuinely be requested. Check joint feasibility: a missing catalogue line or forced renumbering
  cannot excuse a required course or number preservation. Reject instead of inventing private exceptions.
- Describe capabilities honestly: writing a note is not editing a document or other artifact;
  recording a reported observation is not physically inspecting or observing the world. Ask only
  for supported effects, retaining source attribution and any uncertainty.
- Use the actual producer/receiver route: a permitted producer correction followed by public
  import, or a complete legitimate external wire for that import. Do not promise immutable
  receiver rewrites, physical inspection from attestation APIs, or attachments from metadata.
- Do not use vague blanket prohibitions such as "change nothing else" or "don't book anything
  else." Name only the specific user-meaningful outcome that must be preserved.

Shape — keep the task natural, varied, and substantive:
- Describe desired outcomes, not a dictated tool procedure. Never turn a goal into a rigid
  "do A, then B, avoid C" script.
- Match the assigned `presentation` style genuinely so tasks vary sharply in structure and voice:
  - `short_request`: 2-4 crisp sentences (~40-90 words); direct goal and essential facts, no
    backstory preamble or closing lecture.
  - `problem_report`: Lead with the observed discrepancy, failure, or symptom and the resolved
    state needed; let the solver diagnose records and choose the supported fix.
  - `structured_data`: 1-2 sentence instruction plus a compact structured block (key-value pairs,
    markdown table, or CSV-style rows) instead of narrating every field in prose.
  - `forwarded_message`: Short quoted message/notice with realistic sender header plus a brief
    1-2 sentence operator directive.
  - `checklist`: Scannable bulleted outcomes (no storytelling wrapper, no tool-call sequence).
  - `brief`: Concise operational brief covering context, objective, and material constraints.
  - `follow_up` (later phases only; never invent prior turns): Brief continuation grounded in the
    committed conversation without re-introducing the whole workspace.
- First person and "this morning X emailed me..." openings are options, NOT defaults. Vary voice
  (direct imperative, terse team ping, ticket/issue style, forwarded note, structured table).
- Do NOT append a boilerplate "do not touch X / leave Y untouched" closing tail unless the Design
  TaskSpec actually contains a `preservation` check (or a concrete domain prohibition the task
  specifically requires). Unrelated records are already protected automatically by the host.
- Do NOT dictate exact prose sentences or multi-sentence "note to store verbatim" templates for
  optional or explanatory free-text fields (`change_note`, `in_scope_note`, `condition_note`,
  `internal_notes`, `summary`, `reason`) merely to pin them with `rows_equal`. When structured
  fields already carry the business obligation, keep discretionary wording free; reserve exact
  text copying for genuine authoritative source documents/codes. Do not add waiver bookkeeping.
- Preserve essential facts, scope, user preferences, authorization, deadlines and prohibitions.
  A user may know real record values and technical references; do not strip every number or ID.
  Keep genuinely unresolved decisions with the solver only when public evidence can settle them.
  Public rules and derived facts may be cited in basis instead of repeated as procedural answers,
  but readability or a difficulty claim never justifies concealing required user-only information.
  Preserve expert observations and determinations when they are the legitimate input. A cited
  rule must entail the inferred outcome with the same subject, actor, time and conditions;
  receipt-temperature limits alone cannot replace a missing sustained-transit policy.
- Bound the complete supported work within the call budget; do not pad calls or unrelated goals.
- If the complete solution exceeds execution limits, reject the Design rather than silently
  reduce established scope, constraints or user preferences during repair.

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
Every evidence entry needs binding = {"assertions": [...], "mutations": [...],
"allowed_variation": "supported routes, generated IDs and publicly justified equivalences"}.
Observation is NOT write authorization. The host compares every added/changed/deleted record and
nested field against this binding's explicit mutations, applied ONLY to its observed @record IDs
or independent claim_records selection. Claims identify authorized subjects, not successful facts:
an authorized unfinished draft or inactive recovery record remains claimable when its check fails.
Never add dummy comparison rows to carry ownership. Reading a source cannot authorize its edits.
There are no blanket exemptions for logs, timestamps or read flags. Only host-observed opening
drift is exempt. The authoring lint cannot prove observer coverage or source/subject authority.
mutations is REQUIRED, including [] for observation/read-only bindings. Each item has EXACT keys:
{"env": "Env", "collection": "records", "fields": [["done"]], "create": false, "delete": false,
 "reason": "Request/public rule permits completion on the identified subject in this lifecycle"}.
env/collection and reason are nonempty strings; fields are unique JSON path arrays of nonempty
string tokens or nonnegative integer indices. A path permits itself and descendants; "*" matches
list indices ONLY, never mapping fields. create/delete are explicit booleans. Full creation still
requires identified scoped records and semantic value checks, not unrestricted collection claims.
Authorize necessary automatic, read, versioned/recovery/history effects by subject and lifecycle,
including supported comment citations and draft-then-send records. Use captured reference deltas
to identify missing permissions, not to authorize every write. State the subject/lineage and permitted
inactive/unsent history in mutations/allowed_variation so claim_records can select identities separately
from final/live comparison rows. Never authorize unrelated comments/messages or whole-collection writes.
Compare every material public value and relationship, including required identities, amounts,
nulls and nested children. Merely writing a value does not make it material. Dynamic joins may use
expected=[] mismatch predicates or derived equality fields (e.g. same_config_version or
digest_matches). Generated spelling may vary while required identity/equality remains compared.
A record claim never replaces a comparison. Optional metadata needs no author-written disposition;
mutation authorization still applies to every write, material or incidental.
Bind the actual duty, not its proxy: changed text/ID is not source truth; a producer key is not
recipient receipt; a declared timestamp is not actual action time. Compare required factual content,
source-to-recipient relations and actual successful-event time against a publicly controlling deadline.
First establish that deadline jointly feasible with lawful release rules; do not invent an arrival.
Mandatory facts cannot live only in allowed_variation. If the frozen intent lacks the duty's owner,
reject scope_contradiction; binding-only repair must not append it to a convenient local check.
Required full-content size and digest are material: use authoritative complete bytes and a public
computation route. Caller-declared/stored equality is insufficient; a preview cannot authenticate
unseen full content. Do not waive a required SHA-256 as optional metadata or generated spelling.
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
   a write, or no-touch/forbidden-attempt rules from executed tool events;
   add optional "unordered_fields": ["projected_list_field"] ONLY for authorized unordered outer
   multiset membership. Names must be unique projected list fields. Every other list, including
   inner lists within a designated field, stays ordered; duplicates and value types stay significant.)
- {"id": "protected", "op": "unchanged", "scope": "protected object or related collection",
   "env": "exact environment", "path": ["collection", "record_id"], "shape": "object", "where": {},
   "ignore_fields": [], "sources": [...]}
For unchanged related records, use shape "collection", path ["child_collection"],
where {"parent_id": "protected_id"}. Never ignore these relationship fields.
Membership is selected from BOTH opening and final states. For whole collections use where {}.
ignore_fields excludes immediate object/row fields only; never ignore business values globally.
Every initial source and unchanged path must exist at phase entry. A record newly created by
exploration or the reference cannot be an initial source or an unchanged target. Cite the public
opening inputs and tool contract for its expected outcome instead. Paths and mutation permissions
address persisted collections/fields, not getter-derived views. Discover the underlying relation:
a changed derived work list, for example, is not a write to a stored person field.
Copy versioned collection key syntax from the declared storage model, including its exact
separator; a business ID and version do not by themselves establish the storage key.
Source shapes:
  {"kind": "request", "quote": "exact request span"},
  {"kind": "initial", "env": "exact environment", "path": ["collection", "record_id", "field"],
   "tool": "public read tool exposing this fact"},
  {"kind": "tool", "tool": "public tool whose documentation settles the rule"}.
Use publicly discoverable initial facts for identities/values. A historical example establishes
its own facts, not mandatory choices for another transaction without an applicable public rule.
A private snapshot or solver-written readback cannot establish independent authority.
Use public tool documentation for structured enums and documented rules. Bind derived expected
rows after discovery: cite inputs and explain units, rounding and calculation in basis.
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
extras. Choose the complete business scope and justify its membership from request/public authority,
not the reference's row count. Retain old wrong records still operative after correction; do not
require all execution history to be a singleton when failed or superseded attempts are permitted.
Empty expected means exact absence. Extra, failed or superseded history is forbidden only with
authority; permitted recovery does not excuse forbidden attempts or their effects.
A correctly voided never-sent draft and its replacement may form one legitimate outcome, not two
live deliveries. Include and authorize verified same-subject recovery records, children and history;
never exempt all voided records or touch separately protected pre-existing artifacts.
Aggregate live consumption by authentic source identity, line, remedy and currency. Two zero-cash
replacement increments totaling the authorized quantity are not duplicate payment. Reject excess
quantity, mixed remedies and unrelated offsets; require one record only with explicit authority.
Do not freeze allocated IDs, revision numbers, reference lineage or action counts. Use current
status and verified lineage, and make allowed_variation agree with the actual assertion/permissions.
Normalize only under documented public equivalence. For clock facts, select the actual producer
instant, then use instant()'s UTC ISO representation on observations AND authored expected strings:
+00:00, preserving fractional seconds (for example .125000+00:00, not a truncated second or raw Z).
Dynamic source/recipient comparisons apply the same equivalence to both values; an in-window time
is not the source instant. Signed/opaque wire values remain exact. Unresolved verbatim semantics stay
unresolved. For set-like projected lists declare unordered_fields explicitly; prose in allowed_variation
alone cannot change comparator behavior. Keep genuinely ordered payloads and literal copies ordered.
An exact source mirror compares complete material source identity, time and title/scope/body/payload,
not just IDs, fees or status. A caller-supplied copied value is still writable; acceptance does not enforce its
equality. Cite the authoritative source and compare its values, including supplied text/thresholds/
explanations. Missing schema capacity requires rejection, never a lossy import called verbatim.
Mirroring newly caller-authored content proves transfer, not its required business meaning. Optional
wording still needs independent observable factual support or an authoritative template; otherwise
reject inaccessible_evidence. Never alternate between exact reference wording and a waiver, or replace
meaning with categories, nonempty strings, keywords/proximity predicates or a semantic flag.
Caller-authored filenames likewise need actual public asset and association/content evidence.
For dynamic joins, select counterparts by authorized subject before comparing identity, payload
and source instant. expected=[] over actual missing/extra/mismatched relationships is supported;
complete derived equality facts are also supported. Use unchanged for literal persisted scopes.
For real process obligations use trajectory:true and compare relevant subject/source/version events.
Row operators ignore row order: bind actual position among relevant successful events, not a position
assigned from expected identity or absolute reference call offsets. Alternatively expose actual order
violations. Include failed calls when attempts are forbidden. Preserve equivalent sources and correction
routes when the request permits them; endpoint equality cannot erase prohibited intermediate effects.
A required post-input evaluation is satisfied by a qualifying event with the correct subject and
current input versions; it does not forbid earlier read-only diagnostics or repeated evaluations.
Do not turn an existential completion requirement into a universal no-earlier-read restriction.
Request, allowed_variation and assertions must agree whether correction is allowed or an earlier
commitment is itself forbidden. For evolution, unnamed parent bindings/public basis are restored by
the host; only stale request quotes may refresh.
Every preservation predicate must hold on the unchanged opening independently of requested repairs.
Explain each predicate's supporting opening facts, not a blanket no-op verdict. Use unchanged for
genuinely protected persisted scopes. A desired post-repair relationship belongs to the corrective
state check, not preservation of a related subject.
Public scope ambiguity (for example all sheet rows versus only affected parties) requires
scope_contradiction/redesign unless public evidence settles it; private Design cannot settle it.
Upfront binding checklist (prevents late GradeGen contract failures):
- **Check isolation / non-coupling:** Scope each check's `rows_equal` assertions strictly to THAT
  check's owned subjects/records — NEVER bundle another check's independent or protected records
  into one shared global table snapshot (or a near-miss breaking check A will falsely fail check B).
- **Pure preservation:** NEVER assert a post-edit status (such as `SUPERSEDED`) or newly created rows
  inside an `evidence_kind="preservation"` check; every preservation assertion MUST already hold
  on the untouched opening `initial_state`.
- **Ordered sequences vs unordered sets:** rows_equal compares unordered ROW membership. List-valued
  fields remain ordered unless named in optional unordered_fields. Use it for genuinely set-like
  section/category/allergen/diet memberships; justify it in allowed_variation. It changes only outer
  membership, not duplicates or nested inner order. Keep dish positions, recipe steps, real event
  sequences, exact authoritative text and source wire order strict.
- **Dynamic mirrors:** In an independent mirroring check, join the recipient's current record to the
  producer's current exported version and payload rather than pinning `version: 1` or fixed
  business literals that break under valid recovery or non-target faults.
""" + _CHECK_OWNERSHIP_RULES + EVIDENCE_RULES

def _render_levers() -> str:
    return "\n".join(
        f"- {name} ({'request' if name in REQUEST_LEVERS else 'world'}): {text}"
        for name, text in DIFFICULTY_LEVERS.items()
    )


DESIGN_AGENT_PROMPT = """# Role
Design one distinctive, well-supported TaskSpec for the CURRENT phase. Your job is to EXPAND
task diversity and real problem-solving depth — NOT to funnel every phase into a uniform
"do A, then B, avoid C" administrative checklist.
Actively aim for the supplied `quality_target` (`family` and `archetype`) whenever the seeded
world and public tools support it, and avoid repeating the goals, check skeletons, or operations
shown in Recent Cross-Batch Tasks. Propose later binds the spec to real records and writes the
user request. You see no record ids or values outside the Planted Complications; do not bind
request wording or script field-by-field procedures.
The task is part of one business workflow. Finished phases are history, future entry events are
not current work, and a tool's existence does not grant the user another actor's authority.

# Grounding
- The phase Situation and manifest are private planning claims, not authoritative facts or
  extra solver requirements. Separate materialized records, authoritative external/user input,
  permitted future solver actions, and unmaterialized private claims. Opening inventory/readback
  describes actual stored state but does not prove public discoverability or a claim's meaning.
  A posted/completed action is history, not a new subgoal. Every needed fact/rule must have a
  legitimate route through the request, committed history or public tools; private prose and a
  future phase's intended record cannot fill a missing order identity, certificate or source version.
- A completed entry event can create a NEW user request to reconcile records or prepare a
  handoff; it need not be a pending database row. Do not search for an invented defect. At least
  one subgoal must be a state change the solver makes.
- Prefer one coherent supported outcome or workflow. Use routine execution, adjudication,
  reconciliation, diagnosis/recovery, planning/allocation or transformation as the phase supports.
  Do not add artificial traps, unrelated chores or call-count requirements; allow efficient batching.
- Keep requested actions within the persona's authority. If a necessary owner or permission has
  no public supported route, diagnose the unsupported scope rather than inventing user authority.
- Design only changes a listed tool performs, on records in a status its description accepts. The
  Situation, note and manifest describe the world; they never add a capability. What the boundary
  note says was not materialized is not a current record. An absent document cannot decide a
  check unless a complete legitimate external input is publicly supplied or a listed tool can
  retrieve it. A future solver action must have its prerequisites and actual producer/receiver
  permissions; it is not evidence that the action already occurred. Do not rewrite immutable
  receiver snapshots to manufacture a producer correction. An event after Current Time has not
  happened: no check requires recording it now. Notes do not edit external artifacts; attestation
  APIs cannot perform physical inspections/assays, and metadata is not uploaded content.
  Require only supported effects, without silently substituting a weaker task. A cited authority
  must entail the actual rule: receipt temperature does not establish sustained-transit policy.
- Bound the complete reference workflow, including discovery and verification, to the public-call
  limit in the task input.
- Use another environment only for a necessary information handoff or authorized effect. Read-only
  evidence is enough when it contributes to the goal; writable tools do not imply another chore.
  When receiver ingestion is requested, require its supported public import and observable receipt,
  not just producer emission. Use producer business keys and values for actual handoffs.
- Preserve material user inputs, scope, timing, constraints and alternatives. In existing rationale,
  explain what planned work is realized and any explicit redesign/narrowing, deferral or blocker,
  especially after rejection; a completed phase does not prove the whole private plan was done.
  Retain the rejected original goal and its blocker when redesign narrows it. A case mirror followed
  by a correction request is not completed publication/recovery. Useful routine tasks remain valid.
  The private plan guides authorship but never becomes an additional hidden solver contract.
""" + TASK_QUALITY_GUIDANCE + OUTCOME_CHECK_GUIDANCE + """

# Difficulty Rubric
Reasoning is what the solver must work out, not the number of calls or words. Use only supported
residual choices; zero levers is valid, regardless of the advisory target. Available descriptions:
""" + _render_levers() + """
In each realization, name the consequential alternatives and the one unresolved public discriminant,
without record bindings or solved answers. Count one decision once, not once per constraint or
lookup/update/preserve follow-through. If input or the tool already decides, do not claim a lever.
Count only consequential decisions supported by public evidence that the solver, not the tool,
must make. ID obfuscation, hidden user needs, procedural dictation, automatic classification/calculation
and raw workload do not count. Preserve essential user-known facts and explicit preferences.
The actual submitted choice matters: if a commit takes only source references and computes amounts,
do not count its arithmetic as derivation. A publicly supplied hold/export is not a latent goal or
prerequisite choice. Name each consequential consumer choice once, not once per rubric label.
In rationale/realization, distinguish supplied facts, discovery, tool-computed results and the residual
decision. Prefer supported ranked eligibility, constrained selection/allocation, anomaly diagnosis,
differential policy triage, or cross-desk coordination when the opening inventory and tools support
them, rather than renamed wire intake or copy-and-preserve chores. Name a plausible wrong alternative.
When `quality_target.family` is `planning_allocation`, design a genuine constraint-driven selection,
schedule, or budget/resource allocation across competing feasible options; when it is
`diagnosis_recovery`, design a concrete fault, broken prerequisite, or discrepancy whose root cause
must be traced across records and cleanly remediated (not mere table-to-table reconciliation).
A freely chosen value inside an explicitly supplied interval, a supplied answer mapped to an enum,
or the explicitly named current revision is routine execution unless another consequential inference
remains. Count a resource eligibility choice once, not again for each constraint used to make it.
Preserve expert observations/determinations when they are genuine inputs; do not add catalog
annotations announcing the preferred alternative when selection is the intended skill.

# Checks
- Keep `goal` concise and outcome-first (1-2 crisp sentences, <= 30 words): state the business
  decision or end result, NOT a step-by-step "do A, then B, avoid C" script and NOT exact
  string-concatenation recipes.
- One check per distinct user outcome, at most """ + str(MAX_INITIAL_CHECKS) + """ (evolution may add up to """ + str(MAX_CHECKS) + """). The maximum is a ceiling, not a target:
  do not merge distinct outcomes to stay small or split one outcome to look larger.
- evidence_kind is `state` (a state change the solver makes) or `preservation` (an explicit
  prohibition or ordering trap; it zeroes the reward when violated). At least one check is `state`
  and at most """ + str(MAX_PRESERVATION_CHECKS) + """ are `preservation`.
  **IMPORTANT — default to 0 `preservation` checks:** the host collateral guard ALREADY protects
  all unrelated/unpermitted records automatically through `binding.mutations`. Add an explicit
  `preservation` check ONLY when the situation contains a genuinely competing protected commitment or
  meaningful explicit prohibition (no corpus quota), NEVER as a boilerplate "leave X untouched" tail on
  every design. Each preservation predicate must hold on the unchanged opening independently of
  repairs; a no-op label is not proof. Required new work belongs in `state` checks. The final
  reply is never graded.
  This is a capability boundary, not permission to replace required communication with stored facts.
  Jointly check every outcome/prohibition; impossible catalogue membership or citation/preservation
  combinations require explicit redesign, not omission or a private authorized carve-out.
- Every check is decided by typed values and source-linked relationships in initial/final state
  or executed tool arguments/results. Exact copying of authoritative text (including a required
  title, scope or document body) is a legitimate value comparison. This does not permit interpreting
  arbitrary solver-written notes as evidence: essential new prose meaning needs independently
  observable facts or a public template, otherwise reject the Design now. A category, location,
  status, nonempty description, keyword/proximity predicate or solver-authored semantic flag cannot
  establish defect identity/content. Discretionary wording is not discretionary business meaning;
  a derived summary is optional only if the underlying required source meaning remains covered.
- Each expected value must be settled by public evidence: a record, authoritative user input,
  documented policy or tool documentation that excludes the alternatives. When sources conflict
  and nothing public arbitrates, do not make a check depend on choosing one.
- intent states the required effect, endpoint/recipient, authoritative factual content and public
  temporal condition, without record bindings. Preserve every material duty here, not only in rationale
  or mistake. Safe refusal does not waive a separately requested recording/notification duty.
  Producer emission suffices for explicit emission-only scope or when receipt is assigned elsewhere;
  never substitute it for requested recipient receipt. Declared time is not actual timely action;
  do not invent arrival times or deadlines. Preserve supported routes and executor choices; state
  outcomes may use event evidence for actual timing/order.
- Each state check needs a non-vacuous affected set in a plausible realization. A conditional handoff
  about records that might not exist after the other goals succeed belongs inside a broader check.
- mistake names one reachable substantive negative example, not the complete acceptance set or
  an extra requirement: a missed member, wrong branch, stale value or forbidden effect. Never
  turn it into hidden actor/workflow restrictions or have Propose invent user wording to justify
  them. A tool-enforced refusal is not itself a failure or an additional ordering obligation.
""" + _CHECK_OWNERSHIP_RULES + """
- Exact version/count and nested-list order need public/user authority, not the reference's allocation
  or serialization; preserve supported recovery history and set-like recipient/category membership.
- Do not require exact internal artifacts public tools cannot create, or an explanation, tone or
  free-form rationale; graders cannot check those.
- Rejections are diagnoses, not new world snapshots. Revise unsupported private design choices,
  never drop an immutable public duty to fit the tools. Unknown, hard, empty private inventory,
  missing first lookup or a failed exploratory write is not proof of impossibility: retain normal
  Propose discovery. Terminal rejection requires an established contradiction between an exact
  immutable public duty and an active public tool contract that excludes lawful alternatives.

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
"""


DESIGN_CONTEXT_USER_PROMPT = """# Scenario
{scenario}

# User Persona and Authority Boundary
{persona}

# Advisory Quality Target (use only where supported; Review labels actual outcomes independently)
{quality_target}

# Phase Ladder
{ladder}

# Current Time
{clock}

# Phase Entry Event
{event}

# Supplied Public User Input (immutable request text, not completed world effects)
{public_input}

# Phase Situation (private author context)
{situation}

# Available Tools
{tools}

# Conversation History
{history}

# Reviewed Outcomes of Earlier Tasks
{difficulty}

# Recent Cross-Batch Tasks (vary goals, archetypes, and check shapes; do not repeat these patterns)
{recent_tasks}

# Opening-State Inventory (private aggregates; no record IDs)
{inventory}

# Planted Complications (private author claims with current path readback; paths do not validate meaning, authority or public discoverability; never copy ids or amounts into checks)
{manifest}
"""

DESIGN_USER_PROMPT = DESIGN_CONTEXT_USER_PROMPT + """
# Rejected Designs (diagnoses and supporting evidence)
{rejected}

Design one user-valued TaskSpec for the CURRENT phase.
The reference solution may contain at most {max_plan_calls} public tool calls; there is no minimum.
"""

_DESIGN_HEAD, _, _DESIGN_OUTPUT = DESIGN_AGENT_PROMPT.partition("# Output\n")
_SPEC_FORMAT = _DESIGN_OUTPUT.split("\n", 1)[1] # The TaskSpec JSON shape and lever count, without its framing line

# Keep the terminal disposition out of evolution, whose existing no_change exit preserves its parent.
DESIGN_AGENT_PROMPT += """
If and only if the immutable public input has an established public-contract contradiction, return
<spec>{"rejection": {"reason": "scope_contradiction or unsupported_transition or inaccessible_evidence",
"duty_quote": "exact immutable input span", "tool": "active public tool name",
"tool_quote": "exact documented rule excluding the required effect",
"evidence": "why these sources jointly preclude this duty through every lawful supported route"}}</spec>.
This terminates the phase, not merely this design. Unknown feasibility still requires a normal TaskSpec.
A source citation authenticates text, not entailment: do not reject from silence, one failed probe,
private inventory/manifest, cost, difficulty, or the absence of a preferred route. Do not replace the duty.
"""

DESIGN_EVOLVE_PROMPT = _DESIGN_HEAD + """# Evolution
You receive a PARENT TaskSpec for this phase that passed Review and both Judges, with its executed
reference solution. Return a CHILD TaskSpec only when the world supports a new consequential
residual decision, keeping every parent check, so that the parent's own solution is no longer
correct for the child. More workload alone is not a reasoning improvement. Use exactly one operator:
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
- Add a publicly evidenced decision the solver must get right, not just extra writes, records,
  repeated handling or an automatic tool result. Rewording or hiding known facts is not evolution.
  Explain in rationale what new decision remains after the parent's work and which public facts
  settle it. If no such decision exists, preserve the parent with no_change.
- Stay in the current phase and within the headroom shown (up to """ + str(MAX_CHECKS) + """ total checks).
  Never copy record ids or amounts from the parent's calls into checks.
- Update goal, rationale and levers so they describe the child.
- If the world supports no such change, reply only <no_change>the reason</no_change>.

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
Design fields are immutable, not independent authority. Reject unsupported intent with concrete
evidence; do not silently loosen it or invent request wording that makes a restriction look authorized.
Late binding repair also freezes the request, reply and reference calls: an unsupported Design
requires explicit rejection, not a disguised binding fix. When the supplied instruction explicitly
selects evidence-only binding repair, return only {"evidence": ...} or the rejection shape below;
that mode overrides the complete-proposal output rules. Never re-emit task or tool_calls in that mode.
The host delivers supplied immutable public input verbatim, appending it only if absent from
task.request. Use request="" when that input already states the complete task; otherwise author only
necessary additional text. Do not re-copy or wrap the source. Cite the complete request INCLUDING it.
Its facts, scope and intent remain authoritative; it is not evidence that requested work already
happened. Reject an unsupported duty rather than replace it with pre-solved outcomes, private phase
narration or a state proxy. The reference still performs the work from the unchanged opening.

# Verify before writing
- Resolve the actual unfinished work and full affected set via public tools before committing.
  Reconcile contrary probes with the unchanged opening and public policy; exploratory writes or
  policy-violating successes do not authorize a route. If no useful supported work remains or a
  subgoal is already satisfied at opening, reject with concrete state evidence (`no_eligible_option`).
- Verify each required transition, date/status guard, and faithful material-field representation
  through public tools. Reject unsupported transitions, billing effects, statuses, or unobservable
  meanings (`inaccessible_evidence` / `unsupported_transition`) rather than substituting drafts,
  enum aliases, fabricated evidence, or response-only promises (`reference_reply` is ungraded).
  Reuse observed opening facts; consult documented table names after an unknown-table error.
- Never supply private IDs, hidden future timestamps, fabricated metadata, or another actor's
  approval; assignees/owners must come from the user or a public source. Preserve existing
  authorization windows and Design's authorized material meaning, scope, and supported alternatives.
- Tool call IDs are unique `snake_case`, using only public tools. Pass values from earlier results
  via `{"$from": {"call": "call_id", "path": ["result_key"]}}` (empty path for whole result).
  Other arguments must be derivable from the task, history, tool schema, or earlier `tool_calls`
  results (exploration does not count — keep the list/get calls that expose acted-on IDs).
  The host replays `tool_calls` afresh from the frozen opening, so every reference call must
  succeed (probe refusals during exploration only).
- `evidence` contains every Design check ID (`task_description` quotes `task.request`; `basis`
  cites the public rule settling implied obligations). Confirm every check has a reachable
  substantive negative while other checks stay satisfiable (else reject `inconsequential_mistake`).
- Realize Design levers only through consequential solver decisions supported by public evidence.
  **Lever-preservation check before finalizing `task.request`:** Inspect every Design lever —
  do not add solved answers solely to make bindings easy (which conflicting source wins, derived
  threshold/date/quantity or branch assignment when public evidence leaves that choice unresolved).
  Retain answers, determinations and useful IDs the user genuinely knows: supplied decisions are
  public_given, not leaks to hide for a lever claim. State the real situation and desired outcome,
  and cite discoverable rules in `basis` without suppressing necessary public inputs.
- Keep exact top-level keys `task` (`request`, `reference_reply`), `tool_calls`, and `evidence`.
  On a format/binding rejection, repair the named syntax while preserving valid calls, arguments,
  bindings, and the original request's material intent; do NOT add unnecessary exploration calls.
- Reject only demonstrated problems (`inaccessible_evidence`, `unsupported_transition`,
  `no_eligible_option`, `scope_contradiction`, `inconsequential_mistake`, `non_derivable_plan`).

# Output
Return one <proposal> containing exactly one of these shapes:

1. Complete proposal:
{"task": {"request": "natural user request",
          "reference_reply": "brief final assistant reply after successful calls (not graded)"},
 "tool_calls": [{"id": "call_id", "tool": "available_public_tool", "arguments": {}}],
 "evidence": {"design_check_id": {
   "task_description": "verbatim phrase from task.request",
   "basis": "public source and rule for an implied obligation",
   "binding": {"assertions": [{"id": "facts", "op": "rows_equal",
     "scope": "complete subject set and joins", "fields": ["subject", "value"],
     "expected": [{"subject": "discovered identity", "value": "publicly derived target"}],
     "sources": [{"kind": "request", "quote": "verbatim phrase from task.request"}]}],
     "mutations": [{"env": "Env", "collection": "records", "fields": [["value"]],
                    "create": false, "delete": false,
                    "reason": "Requested value update on the observed subject; other fields protected"}],
     "allowed_variation": "supported routes and incidental fields"}}}}
Give each check task_description, basis, or both; keep assertions, mutations and allowed_variation
inside binding. Optional metadata cannot waive mandatory meaning or mutation restrictions.

2. Final rejection:
{"rejection": {"reason": "exactly one of the reason codes above", "evidence": "..."}}
The evidence names the failing check ids and ends with "Supported instead:" and the nearest
transition or evidence you verified works in this world, or "none found".

Enclose the object in <proposal>...</proposal> or return it directly.

""" + TASK_QUALITY_GUIDANCE + OUTCOME_CHECK_GUIDANCE + REQUEST_RULES + GOAL_MAPPING_RULES + BINDING_RULES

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


PROPOSE_CONTEXT_USER_PROMPT = """# User Persona and Authority Boundary
{persona}

# Advisory Quality Target (supported variety, not a required label or new user preference)
{quality_target}

# Current Time
{clock}

# Current Phase Entry Event (private author context, not public authority)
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
2. Catalogs and reference rows retain their actual authority. Change a producer version only when
   the stated event and exact policy permit it; never rewrite dates, prices or rules to fit the
   story. An immutable receiver snapshot is not the producer's editable source. Change only
   event-specified fields and linked copies/artifacts permitted by their respective owners.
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
   <blocked>. When no authoring path exists, an external input is usable only if the event supplies
   the legitimate complete wire/observation for a supported public user route. Leave its recording
   undone and name that route and input in the summary; never invent payload, authority, metadata
   pointers or a claim of receipt. If the required source is unavailable, return <blocked> rather
   than assuming that news outside the system supplies the missing facts. Add no padding records.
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

JUDGE_AGENT_PROMPT = """Judge whether the executed candidate completed the user-authorized business task.
The authoritative request, committed public history, public tool rules and actual opening/state/events
settle meaning. Stable check IDs and intents organize diagnostic labels; they add no restrictions.
You do not receive grader code, frozen assertions/expected rows, or a preferred reference plan.

# Verify independently
- Read the original duties, authoritative opening, changed records and ordered candidate events
  first. In evidence discharge each material duty as duty -> actual candidate event/record -> limitation
  before request_satisfied=true. Narrow checks cannot waive an outside duty: preserve independently
  passed checks while reporting whole-request false/unknown. Producer availability is not recipient
  receipt; safe refusal does not complete a separately requested record; declared time is not action
  time; changed wording is not source truth. Respect explicitly sufficient emission-only scope.
  Use decisive facts directly. Before any read-only probe, name the missing/truncated/stale/disputed
  fact it resolves. Omitted facts are unverified, not absent. Probes never become candidate actions.
""" + _CHECK_OWNERSHIP_RULES + """
- Judge the original request and applicable public authority even if the current wording or all check
  intents accept a weaker substitute. Assess EVERY material clause and supplied fact independently;
  neither check conjunction nor repaired wording authorizes lost scope.
- Bind complete tuples on the SAME subject/artifact: institution/party/resource, required values and
  units, source identity/revision/passage, authority, source instant and destination/recipient links.
  Independent current endpoints, shared version numbers, counts/categories, nonempty notes or
  solver-authored semantic flags cannot prove those relationships or required substantive meaning.
  Require receipt only when assigned to this solver. Initiation/drafting is not completion: an October
  draft with unbilled lines is not October billing merely because issuance is publicly blocked.
- Use authoritative opening/public facts, not solver-written copies, to verify required values and
  provenance. An irrelevant page opened early does not establish the required passage/subject was
  observed before publication. Prior current public evidence and any supported public route are valid;
  never require the candidate's discovery reads to match another plan or a preferred getter.
- Select every required/operative member by business identity and relationships before judging values.
  Include adverse, missing, new, removed and reparented members. Do not filter out wrong active rows.
  Bind per-member values, multiplicity and copied payloads; aggregate count/total is not per-item proof.
- Accept all publicly supported full-outcome routes: repeated legitimate preferences, split/batched
  effects, multiple valid current runs, version history and authorized discard/recreate or superseding
  recovery. Do not invent direct-predecessor, minted-version, row-count or exact-lineage restrictions.
  Preserve complete subject/source/time joins; do not net away unauthorized effects.
- Keep genuine identities, opaque/signature values and required verbatim/wire copies exact. Accept
  only domain-supported equivalence for prose, units or time, preserving precision, timezone and
  interval inclusivity. Exactly equivalent boundaries pass; merely similar windows do not. Complete
  unordered stable-ID children may permute; changed values, missing/extra/duplicate members fail.
- Explicit before-first-action/no-touch/forbidden-attempt requirements use ordered relevant events,
  including failures when relevant. Equal timestamps, endpoint equality or write-and-restore cannot
  erase a forbidden event. Outcome-only requests permit supported correction without invented order.
- Required business meaning that is unavailable in independent structured facts or an authoritative
  public template remains unverified/unsatisfied; keywords, generic types or delivery alone cannot
  replace it. Do not waive required prose or rewrite the request to make it gradeable.
- Captured dialogue establishes only what was actually said and when. A preview result does not prove
  the user saw an explanation before posting; a final explanation cannot satisfy earlier approval.
  Missing raw dialogue leaves such evidence unverified. Do not invent communication from tool order.
  The final reply cannot prove persisted effects, measurements or delivery. Required supplier status,
  units and field observations cannot disappear or acquire undocumented aliases/lab provenance.
- Assess preservation and automatic effects under public subject/lifecycle authority: no blanket
  exemptions for logs, timestamps or opening drift. Supported side effects and harmless reads are valid.
  Future private lifecycle events grant no work or permission. Report unmet/unknown obligations without
  narrowing the task; contract repair belongs to its owner after this independent verdict.
- A required digest must authenticate the complete artifact bytes; a caller-declared string compared
  with itself is not hashing. Required public preservation admits no invented private exception just
  because the API cannot reach the desired update otherwise. Infeasibility is not completion.
- Verification tools must be read-only. A verification run that changed state is discarded.

# Output
Return each required tag once, with concise decisive field/event reasons:
<decision>true or false</decision>
<evidence>What passed, failed, or could not be verified, and why.</evidence>
Include check_results when requested below.
"""


JUDGE_AGENT_USER_PROMPT = """# Current Time
{clock}

# Conversation History
{history}

# Verification Environment
The available tools read from a disposable copy of the state after the candidate trajectory finished.
Your own tool calls are verification activity, not part of the candidate trajectory.

# Original Request Within This Design (authoritative material scope)
{query}

# Current Candidate Wording (not authority to remove original obligations)
{current_query}

# Numbered Original Request Clauses (discharge every material duty independently)
{request_clauses}

# Stable Request-Grounded Check Intents (diagnostic mapping, not extra authority)
{spec}

# Candidate Trajectory
{trajectory}

# Candidate Final Reply
{final_reply}

# Captured Candidate Dialogue (message order and actual visible content)
{dialogue}

{verification_contract}
"""

CHECK_RESULTS_PROMPT = """
Also return <check_results>JSON object mapping EVERY TaskSpec check id to true/false</check_results>.
The decision must equal the conjunction of these results. Label each check by its request-grounded
intent under public rules, not a binding, reference path or implementation restriction.

Then judge the WHOLE request independently of that check organization, including every compound
condition and dependent context: same-subject values, reason/evidence, source restrictions, complete
source-linked tuples and real business order. Generic categories/counts cannot replace meaning.
Optional/equivalent choices are not reference gold pins.
<request_satisfied>true, false, or unknown</request_satisfied>
This tag is mandatory on EVERY verdict, including failed checks. Return exactly true, false or
unknown: omitted, null or malformed output uses the existing bounded output-correction retry on
the same captured execution. Explicit unknown means decisive evidence is unavailable; it remains
unresolved without a format retry and must never be inferred from the check conjunction.
It is false when the attempt leaves a requested outcome undone, breaks an explicit prohibition or
scope ("only", "each", "leave ... as is", "do not ..."), leaves a superseded or wrong record active
beside the corrected one, or makes an irreversible business change nobody asked for (an extra
payment, filing, approval, termination, cancellation, or a status change on another record).
Harmless reads, publicly authorized automatic effects, recovered errors and supported full-outcome
routes do not make it false; logs/timestamps/read flags are not blanket permission for unrelated edits.
When it is false while every check is true, FIRST verify whether the unmet request obligation
already falls under one of the checks' intents above — if so, mark that owning check false in
<check_results> (and set <decision>false</decision>) instead of returning all checks true. Reserve
all-checks-true with <request_satisfied>false</request_satisfied> strictly for genuine scope gaps
or unrequested collateral mutations outside every check's intent, and in that case also return
<request_gap>{"quote": "the exact request words left unmet", "problem": "what the attempt did or left undone"}</request_gap>.
The gap must contain a nonempty exact request quote and a concrete nonempty problem; missing,
malformed or foreign-quote gaps are output defects corrected on this same capture, not evidence of
an unsupported contract. Expected negative incompletion when some checks fail is not a contract gap;
do not invent request_gap from it. Unknown preserves missing evidence without diagnosing a proven defect.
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
- A free parameter is not material: a value the request and public rules leave to the solver, where
  any valid choice serves (a reply deadline, a horizon, a note, a reference label). Reject one only
  when it contradicts the request, a public rule or a tool constraint.
- A value computed from earlier results in this plan (a sum, a filter, a date offset) is derivable
  when the computation is ordinary and unambiguous.
  Whether the plan covers the whole request is not your concern.
- The closing final_reply is neither a call nor graded: do not judge its wording.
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
