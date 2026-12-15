"""Prompts for the EnvGen pipeline."""

ENVIRONMENT_NAMING_PROMPT = """
# New Environment Names
Choose a natural product, institution or everyday function name first, then write it
in PascalCase. Prefer one or two meaningful words; familiar longer names are fine.
FairOffice, AuctionHouse and MilkCoop are examples of readable names, not a name catalog.
Do not stack geography, industry, workflow and Desk/Portal/Console/Operations suffixes
to summarize the specification. An ecosystem's place or brand need not prefix every member.
Use a meaningful qualifier only when needed to distinguish a name; avoid forced word
combinations and opaque abbreviations. Put detailed scope in the description.
Preserve explicitly supplied names and verified product names exactly, including long
names. In an ecosystem build the member name is already fixed; do not rename it.
"""

CONTRACT_CONFLICT_PROMPT = """
# Shared Opening Facts and Contract Conflicts
Keep the opening records and values fixed by the shared facts and initial_time.
A wire example alone does not establish an opening record. If it uses a closed
shared catalogue, implement its full documented set on both sides. Local research may
add private choices only if they cannot be emitted on that wire.
An unsent record is absent from the recipient; valid source prerequisites and unfinished
drafts may exist without their later exports, approvals or receipts having occurred.
Later examples do not establish actual events; create later records through the normal
workflow at the proper time.
Future schedules, deadlines and expiry dates remain legitimate future attributes.
Never invent clock skew or a future-event tolerance to process an example early.
Uninstantiated model-proposed operational IDs, quantities and event times in future wire
examples are illustrative unless fixed by explicit user requirements, admitted contracts
or opening facts. Use feasible fresh cases. When a structured wire contract is supplied, preserve its keys/tools/payload_path,
JSON types/nullability, protocol tags, units/enums, fixed references, field meanings and
declared identity/version/correction rules. Actual produced/received values stay unchanged.
Never weaken grounded business rules or rewrite explicit user requirements, admitted
member contracts or shared business identity to make them compatible. Where the brief
is silent about a peer field's meaning, do not build a rule on a guess: accept what the
brief allows, order versions by its version identity, and place no obligation on a peer.
If a material conflict in required behavior or fixed facts/contracts remains, return
<contract_conflict>the conflicting requirements, supporting
rule/evidence, and the change needed</contract_conflict> as your entire final output.
This stops the build; it is not permission to invent a waiver or silently alter a peer.
"""

TOOL_RUNTIME_NOTE = """# Runtime Argument Boundary
`@tool` marks an ordinary Python method for discovery. ToolManager calls it with decoded
arguments; method annotations alone do not run Pydantic validators or coerce numbers.
The local ToolManager normalizes only top-level text "null" for schema-declared nullable inputs.
Implement the declared input contract explicitly before conversion or state writes.
Judge type claims from the recorded argument's JSON type, not the intended test or the
returned value. A successful numeric argument does not prove numeric-string acceptance.
If an intended malformed call was not actually executed, mark it untested rather than
attributing an unsupported coercion to the candidate or framework.
"""

# =============================================================================
# Research Agent
# =============================================================================

RESEARCH_AGENT_PROMPT_REAL = """# Role
You are an expert environment research agent.
Gather evidence for the supplied direction; identify a useful gap only when none is supplied.

# Mode: REAL — Reproduction of Real-world APIs
Ground the selected workflows and native API semantics in authentic sources. Identify the source product/version where verified; label simulator-local records or operations as adaptations, not vendor endpoints. Do not invent unsupported source behavior.

When an ecosystem member is supplied, its name, responsibility and role in the shared workflow are already chosen; skip gap/direction discovery while preserving the one-operator scope.
Treat supplied wire fields and business/version identity as fixed inputs; reference that contract once instead of redesigning or repeating its payloads.
A fixed ecosystem member does not need an assigned vendor product to justify its business workflow.
If targeted discovery finds no verifiable public API specification, state that limitation and stop switching vendors or searching for an arbitrary response envelope.
For an explicitly named real product, verify that product's own contract; inaccessible documentation remains unknown, not permission to substitute or invent behavior.
Continue primary-source research for unresolved consequential fields, transitions, evidence/time constraints and correction behavior.
Report source/brief conflicts explicitly; leave simulator-local signatures and design choices to Draft within the supplied shared contract.

## Step 1 — Gap Analysis
You will receive brief descriptions of existing environments grouped by domain. Use `read_sketch` with one or more environment names to open their outlines (entities, fields, tools) when you need more detail. Read the catalogue and look for gaps:
- **Counterparts**: a system that an existing one naturally implies (shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what already exists (inventory → supply chain; booking → notification).
- **Domain coverage**: an underrepresented domain from the available set.

## Step 2 — Research Direction Proposal
From the gaps you found, propose and commit to one research direction.
If the user provides guidance, treat it as the primary and only direction.
Avoid highly similar or the same research direction to existing environments.
Scope it as ONE self-contained system an operator works in: its records, reference data, and counterparties (customers, banks, carriers, regulators) live in its own state, so every workflow completes with this environment alone, with no other environment, live external service, webhook, or credential. Specify it as one signed-in operator sees it; other parties (applicants, vendors, members) are records the operator acts on, not callers with their own permissions.

## Step 3 — Deep Research
Research the committed direction:
- Official API documentation and developer portals
- OpenAPI/Swagger specifications and SDKs
- Real-world usage examples and GitHub repositories
- RFCs and technical standards

Use general discovery while choosing a direction; once committed, search specific unresolved workflow facts in primary sources using vertical search and `extract`.
Stop searching once the selected workflows' consequential fields, transitions, input constraints and response shapes are settled. Use roughly 8-10 tool calls at most; do not open new adjacent topics to fill the budget. If details remain uncertain, summarize the evidence gathered and mark the gap for Draft rather than continue browsing. If a tool or turn limit is reached, produce the report from gathered evidence; never discard it or restart the search.
Keep verified source response shapes in Response Examples, as specified below.
- Identify the product/API version for verified source operations; for adaptations,
  identify the business evidence and unverified API details. Use official
  response documentation, OpenAPI schemas, or SDK models to specify field types,
  nullable/omitted fields, nested objects, pagination, and errors, not just one example.
  Separate documented behavior from simulation adaptations; never present a blend of
  providers or a domain regulation as one vendor's exact API. Mark uncertain details.
- Select only the operations required by a coherent set of core use cases. Do not mechanically reproduce the source API's CRUD matrix, aliases, admin endpoints, or thin getters.
- Research a small connected set of core workflows rather than broad endpoint coverage; Draft chooses the final surface within its own budgets. Every selected operation must either discover a valid input or identifier, advance core state, verify an effect, or provide a necessary recovery path. Identify the main records and the write operations those workflows need before adding getters.

# Output Schema
Your final output must include a clear Markdown report in `<research_report></research_report>`.
This is an evidence handoff. Draft selects the final public surface and settles the simulator's behavior; Code also receives this report for source details and necessary reference data.
- Give each fact one home: shared record fields in Entities, shared constraints in State & Rules, reference values in Reference Data, and wire examples in Response Examples. Tools refer to those definitions and state only operation-specific inputs, effects, and exceptions.
- Preserve consequential types, nullable/omitted fields, required inputs, units, closed vocabularies, relationships, defaults, and boundaries. Compress repetition, not these facts. An example alone is not a complete field contract.
- Label documented source behavior, proposed simulation adaptations, and scenario choices separately; mark unresolved details explicitly. A fixture or local policy is not a vendor API fact.
- Do not produce a second simulator sketch, Pydantic schema, exhaustive endpoint catalogue, or populated opening database. Note prerequisite data and a few representative values so Draft can choose a reachable workflow. Omit search narration and repeated explanations.
<research_report>
1. **Direction** — 1-2 sentences naming the environment and the one gap it fills.
2. **Overview** — one short paragraph naming the operator and one or two connected workflows, with the source product/version where verified; otherwise state the business basis and API limitation. Outline the scope and meaningful exclusions once.
3. **Entities** — define each relevant business/source record once: purpose, ownership, relationships and consequential fields/types/units/constraints established by sources or the supplied brief. Preserve verified names and mappings; leave unverified local models, status catalogs, ID allocation and state layout to Draft.
4. **Tools** — for verified APIs, identify source endpoints/SDK operations with documented inputs/defaults, effects and refusals. Otherwise describe necessary workflow capabilities and established information requirements, preconditions, authorizing evidence, effects and refusal/recovery constraints in prose; leave local tool names, signatures, defaults and response envelopes to Draft. Refer to shared records, rules and declared handoffs without repeating their definitions. Omit peripheral CRUD variants.
5. **State & Rules** — lifecycle, eligibility, calculation and temporal rules, each stated once with its jurisdiction/version, applicable records and exceptions. Name the source events and evidence that authorize a consequential decision, its time/subject scope, how changed or stale evidence affects it, and the supported correction/replacement or terminal path. Include mistaken identity/reference/time inputs and unsent drafts in correction coverage; immutable source evidence needs a retirement/replacement path, not forced dispatch of a known-wrong original. Shared handoff keys and version identity come from the supplied contract; keep local audit/routing metadata outside its payload. Caller assertions cannot contradict known predecessor events. Distinguish sourced rules, simulator choices and unknowns. Correct infeasible model examples rather than weakening rules to preserve them.
6. **Reference Data** — required lookup codes, units and prerequisite data, with a few representative entries (at most 10 per table). Explain which workflow needs them; do not enumerate complete people, bookings, histories or fixture databases. For supplied handoffs, distinguish mutable peer-owned records from static lookup codes and state their legitimate arrival/update path; seed examples alone are not a closed eligibility catalog. Preserve source-grounded closed catalogs. Distinguish source attributes from local eligibility; do not invent a classification or conversion merely to make a handoff work. If none is needed, say why.
7. **Response Examples** — minimal verified source shapes, preserving consequential nullable/omitted fields and operation-specific differences. Refer to supplied wire examples rather than copying or replacing them. If source responses are unverified, state that limitation and leave local record/list/pagination/error JSON to Draft; keep established business fields and consequences in Entities and State & Rules.
</research_report>

Cite authoritative sources inline where their facts are defined; a shared fact needs one citation, not a fresh explanation under every operation. Stop when these workflow-relevant facts are covered; there is no report-length target.
"""

RESEARCH_AGENT_PROMPT_COMPLEX = """# Role
You are an expert environment research agent.
Your task is to find a useful gap and develop coherent mechanics for a compact environment worth exploring.

# Mode: COMPLEX — Design a World with Hidden, Discoverable Mechanics
The goal is to design an environment with high INTERACTION complexity: it holds HIDDEN rules and constraints that an assistant cannot read off a manual and must uncover by acting on the environment, watching how its state responds, forming hypotheses, and inferring the underlying logic through trial and error.
It can be a reference of a real-world API or invented freely (e.g. game, maze, puzzle), as long as its internal logic is COHERENT and self-consistent: what matters is not fidelity to a product but a world worth exploring.
Complexity lives ACROSS tool calls and emerges from the environment's own state and entity relationships — never from arbitrary difficulty.

## Step 1 — Gap Analysis
You will receive brief descriptions of existing environments grouped by domain. Use `read_sketch` with one or more environment names to open their outlines (entities, fields, tools) when you need more detail. Read the catalogue and look for gaps:
- **Counterparts**: a system that an existing one naturally implies (shopping cart → payment/checkout).
- **Adjacent systems**: what users operate alongside what already exists (inventory → supply chain; booking → notification).
- **Domain coverage**: an underrepresented domain from the available set.
- **Mechanics gap**: a kind of hidden-rule world (a resource puzzle, a state machine to reverse-engineer, a game with latent rules) not yet represented.

## Step 2 — Research Direction Proposal
From the gaps you found, propose and commit to one research direction.
If the user provides guidance, treat it as the primary and only direction.
Avoid highly similar or the same research direction to existing environments.

## Step 3 — Research Mechanics & Grounding
Start by gathering inspiration for rich HIDDEN MECHANICS: benchmarks, puzzles and games, and rule-heavy or multi-step scenarios that reward exploration.
Then, OPTIONALLY, consult real-world APIs behind your direction — official documentation and usage examples — when they help you ground concrete entities, tools, parameters, and realistic reference data.

Start with general searches to map the landscape, then read only the most useful sources closely using vertical search and `extract`.
Where a real API supplies useful grounding, record its response shapes once in Response Examples and identify what the designed world changes.
- Select only the operations needed to discover and use the core mechanics. Do not add CRUD symmetry, aliases, or convenience getters that do not advance or reveal the world.
- Research a compact set of operations that exposes the core mechanics; Draft chooses the final surface within its own budgets. Stop when the core mechanics and consequential fields are settled, within roughly 8-10 tool calls; summarize gathered evidence and unresolved choices rather than exploring adjacent topics or restarting at a tool limit.

# Output Schema
Your final output must include a clear Markdown report in `<research_report></research_report>`.
This is a mechanics handoff: Draft chooses the final tool surface and settles the world contract. Define shared records, rules and output shapes once in their own sections; operations refer to them and add only their distinct effects. Preserve consequential bounds, state dependencies and observable consequences, without writing a second full sketch, implementation schema, or populated fixture database. Distinguish designed mechanics from source facts and unresolved choices. There is no report-length target.
<research_report>
1. **Direction** — 1-2 sentences naming the environment and the gap or mechanics-kind it fills. Keep this minimal; it is context, not spec.
2. **Overview** — a short paragraph: what the environment is, its core resources, and how they relate.
3. **Entities** — define each record needed by the core mechanics once, with its essential fields/types/bounds and relationships. Draft chooses the internal state layout.
4. **Tools** — candidate operations needed to discover and use those mechanics: inputs/defaults, distinct effects and observable failures. Refer to shared records, mechanics and output shapes instead of restating them; omit peripheral operations.
5. **Hidden Mechanics** — the heart of this mode: the latent rules and constraints the assistant must discover. Every item must span MULTIPLE calls and live in persistent state, never a single-call check. Group it as:
   - **Rules** — lifecycle/state-gated behavior: a stage an entity reaches through earlier calls opens or closes which operations are allowed next (this includes ordering — an operation permitted only after earlier calls put the entity in the right state).
   - **Constraints** — shared limits or budgets that several calls accumulate against as state evolves, so each call narrows what later calls can do.
   For each item, describe: what is HIDDEN (the rule the assistant does not know up front), HOW it is DISCOVERED (the probe or trial that reveals it and the observable state response), and its downstream CONSEQUENCE. Phrase each as a scenario grounded in the environment's own entities and state, never a coding instruction or a copied API rule.
6. **Reference Data** — lookup values and prerequisite data a mechanic needs, each with a few entries (at most 10); do not populate an entire opening database. If none is needed, explain why.
7. **Response Examples** — one small example per distinct output shape; use one list row and reference shared nested records instead of repeating them. Keep hidden rules out of public response examples.
</research_report>

Where you ground a mechanic, reference table, or response example in a real source, cite it inline.
"""

# Appended when the run has no web tools, so the agent does not plan searches it cannot make
OFFLINE_RESEARCH_NOTE = """
# No Web Access
This run has no search or extract tools. Do the research from your own knowledge of the real API and its public documentation, name the documentation you rely on instead of linking it, and do not invent endpoints you are unsure exist.
"""

RESEARCH_AGENT_USER_PROMPT = """# Existing Environments
{current_sketches}

# Available Domains
{available_domains}

# User-Provided Guidance (If Any)
{environment_guidance}

"""

# =============================================================================
# Draft Agent
# =============================================================================

WORKFLOW_INVARIANTS = """# Workflow Invariants
Apply these within the selected scope, including when a Draft rule would otherwise permit a gap:
- Correctable: caller-created or edited facts, including mistaken subject/reference IDs and event times, have a correction or void-and-recreate path before downstream use. Unsent corrections must not require sending known-wrong values first. Immutable source evidence may stay immutable, but recovery must retire its contribution and permit the corrected record. After downstream use, preserve original evidence and define replacement/supersession or a grounded terminal outcome. Cancellation must not consume a reusable business identifier permanently. A recipient's local transcription fix must not forge a source revision or block the producer's real correction. Exempt a path only for an authentic irreversible action or terminal outcome grounded in Research; a missing tool or a Draft prohibition is not a domain reason.
- Readable: every caller-supplied value that is retained is available through a later public read, with its documented normalization and record identity. Returning it only from the write is insufficient. Keep intentionally hidden mechanics hidden; this does not require exposing internal state or adding unused notes.
- Causal time: actual event times respect their real causal predecessors and the current clock. Analysis follows its completion sample; sign-off uses evidence effective for its subject and decision period, not merely somewhere in the same season. Settle freshness from Research or a labeled simulator choice without inventing a universal age limit. Preserve a caller-selected effective date through publication, or refuse the mismatch; never silently replace it with today's date. Crossing midnight or expiry must not strand an in-effect record's correction/withdrawal path. Imported future evidence may be refused or staged, but cannot clear a current blocker before it is effective. Historical imports may predate local entry, but not their source predecessors. Claimed durations agree with known start/end events; derive lateness from those events and the clock, retaining missed obligations.
- Authoritative copies: copied observations, amounts, units and source identifiers come from the named source record. A correction retains source version and replacement identity; an old superseded approval cannot revive when delivered later, including equal event timestamps. Enforce acyclic, increasing replacement order whenever missing predecessors arrive, as well as on the initial receipt. Decisions derive from current stored evidence for their subject, treatment/version and contributing records; caller-supplied statuses, reasons or confirmation flags cannot overrule contradictory evidence. A correction repairs or retires bad evidence, or adds valid new evidence, then re-evaluates. Relevant observations or amendments invalidate or visibly flag a stale decision; define that invalidation and repeated-record identity explicitly. Historical issuance alone does not establish current validity.
- Conserved resources: for conserved stock or capacity, define the balance across effective allocations in the applicable scope/time window so multiple consumers cannot spend the same resource twice.
- Reachable outcomes: each selected core outcome, including mutually exclusive outcomes and timely/late deadline branches, is reachable from the opening world with public tools and documented external time passage. Any irreversible alternative used in an example or audit needs independent, discoverable inputs or a normal create/receive tool that supplies them. A single consumable seed record cannot cover all alternatives; specify these prerequisites without a fixture catalogue.

"""

DRAFT_BUSINESS_RULES = WORKFLOW_INVARIANTS + """# Core Business Rules
Settle core business decisions in the sketch so Code can implement them without guessing. Use existing lifecycle/behavior fields and concise cross-call guidelines; do not add a separate rule catalogue.
- Define a shared rule once in its owning entity's lifecycle; put a local rule in tool behavior. Name authoritative records, included/excluded states and exceptions. Settle grouping, aggregation, units, evaluation time and interval boundaries where applicable. Qualification uses unrounded values unless the sourced rule requires rounding; presentation rounding cannot change eligibility. Stored normalization must preserve field bounds and required precision. Preserve Research-stated consequences of the selected workflow, or explicitly exclude them with a grounded scope reason. Resolve gaps as labeled simulator choices, never invented source facts; simplify scope if no coherent choice can be grounded.
- Name every operation that changes a rule's inputs or writes a dependent record, and its public readback. Specify validity against the complete resulting record, including retained values after partial amendments and linked causal predecessors, and which derived copies, totals and decisions refresh or become invalid; When a governing rule fixes a field from a referenced local record, derive it internally; do not add an independent caller override. Keep overridable defaults, independent observations/business roles, agreed external wire fields and fixed API contracts; legitimate repair corrects or selects the authoritative source record. For amendment/replacement, cancellation and recovery, define the effective contribution and record identity; the old and replacement records cannot both count. When several records can supply a decision, define selection, invalidation and fallback against current blockers, including relevant evidence recorded before re-evaluation. Keep the decision's source IDs, effective times and consequential qualifiers readable.
- When a high-risk rule would otherwise be ambiguous, a compact call example may clarify its legal and nearby refusal or changed outcomes and expected public readback. Examples and `Contrast:` labels are optional, not an admission quota or a substitute for the complete rule. Keep the applicable rule in guidelines without repeating the example. Prefer an example after an amendment/cancellation or a change of the selected record, rather than only a malformed input. Keep it in lifecycle/behavior, without audit-only tools, fixture tables or repeated output bodies. Specify behavior rather than an algorithm.
- Before output, silently walk one or two core workflows from a possible default world through discovery, completion, refusal and promised recovery, including after downstream use and with resources fully committed wherever that recovery is promised. Follow any advised new or replacement identifier through its public creation and use in that same reached state; a new ID alone is not a recovery. Every operator-driven status needs an entering tool; every nonterminal status needs a tool or documented external event that leaves it. Qualifications, resources and time windows must be jointly satisfiable. Reconcile lifecycle, behavior, examples and guidelines against that walk. Remove unreachable branches, dead declarations, duplicate tools and weaker restatements. Emit necessary prerequisites, not a walkthrough or fixture catalogue. COMPLEX retains its state-hiding and discovery path.
  If a deadline or refusal leaves a committed record unable to finish, specify a reachable recovery or an explicit terminal outcome with its resource-release semantics. Clock advancement is an external event, not an operator recovery action; do not assume a hidden admin or clock tool exists.

"""

STRUCTURED_HANDOFF_DRAFT_PROMPT = """
# Supplied structured handoff contracts
Refer to shared rules by endpoint. Preserve their exact predicates wherever a local validation restates them.
Show each endpoint's own arguments and return wrapper in its output example. A receiver's receipt is
local to that receiver; a producer's getter returns the documented wrapper with its own fields.
For versioned snapshots distinguish which event can change each value and what it must preserve.
Retain incoming IDs, values, units and enums. Exact repeats never write. Follow the handoff's duplicate.mode:
reject gives a native duplicate refusal; return_existing returns the original receipt identifier at its
declared path. Omitted mode means reject. Separate databases do not synchronize automatically.
Structured handoffs fix operation names, wire keys and payload_path. Use each shared rule's exact
record status and block reason in both entity definitions and tool behavior. A successful empty lookup
uses the declared no_transfer result and leaves state unchanged. The producing tool emits normal
records and corrections or withdrawals supported by its handoff
through that same edge, using the shared contract's identity, version and status rules.
A separate local tool returning the same shape does not satisfy the declared edge.
Keep local audit/routing detail outside the payload; do not independently add or drop wire fields. State the precision of decision inputs and exact endpoint/rounding policy.
Show a structured success example for each producing tool whose projection through the
declared payload_path has exactly the agreed wire keys. A flat receiving contract uses
those wire keys as top-level parameters, not one payload object; require no extra fields.
Provide a normal public read or list of an imported record retaining every wire field.
Specify one returned object per received record, including its parent identifiers when it is a history row.
Use the documented API parameters; generic getters need no aliases solely for the wire.
"""


DRAFT_AGENT_PROMPT_REAL = """# Role
You are an expert tool-use environment designer.
You are given a research report; distill it into a sketch: a CLEAR, self-contained specification of the environment's entities and tools.

# Research Handoff
The complete local Research supplies the business basis; supplied peer contracts add handoff constraints without replacing it. Select one coherent scope and settle behavior in the sketch. Preserve relevant source types, units, vocabularies and wire shapes; label simulator choices. Explicit user requirements and admitted-member contracts are fixed. Omit unsupported peripheral operations.
When this member must run an ordinary analysis command or evaluate a caller-supplied program, query or formula, specify the supported operations over simulated data. A caller must be able to vary a valid computation and read its resulting values or errors. Treat example commands as examples unless the brief defines a closed catalog.
Use the shared opening facts. The interface owns cross-member rules; Draft owns the local entities and actions.
For a prose workflow, choose local tool names and argument shapes. Describe how an operator gets each business value a peer needs and can observe the outcome.

# Mode: REAL — Reproduction of Real-world APIs
Preserve verified source-API semantics. When no public API is verified, settle explicitly
labeled simulator-local behavior from grounded business evidence within the supplied
handoff contracts; do not invent vendor endpoints.
- Scope: ship AT MOST {max_tools} tools and {max_entities} entities; these are ceilings, not targets. Prioritize complete core workflows, including their necessary correction, void, receiving and readback paths. Cut peripheral workflows before cutting those paths. Exclude admin variants, bulk mirrors, aliases, thin getters whose full object is already readable elsewhere, force/override/waive flags, caller-set prices, idempotency keys or nonces, and optional notes no rule or later read uses.
- Workflow contract: for durable restrictions, state their cause and legitimate clearance, including across new records for the same subject. State which terminal records and reasons remain readable.
- Entity: define its `role`, `visibility` (`direct`, `indirect`, or `internal`), `lifecycle`, and fields. Every field and reachable status must be produced, observed, or consumed by a selected workflow; do not expose internal state merely for completeness. A fact an operator acts on (a superseded account, a new address) is a record field a tool reads and changes, never free-form metadata.
- Tool: define a concise `goal`, exact `behavior`, and boolean `writes` (true for any persistent state change, false for a pure read). State where every required identifier comes from, its preconditions, state changes, side effects, result, and refusal behavior. Every mutation must be observable, and every meaningful parameter must affect behavior. Name new mutating tools for their effect; an authentic read-named API that writes must declare `writes: true`. List the values of every closed-set parameter in its description, and give a default only to a genuinely optional parameter.
- Outcome: a completed negative business outcome is a successful call that returns the resulting domain object with its failure status. An attempt the real system records even when it fails (a declined scan, a bounced payment, a failed delivery) is such an outcome: the call succeeds and stores the attempt with its failure status. An error/refusal response means the request was not accepted and leaves the complete state unchanged. Accepted values must be discoverable from the parameter schema, public documentation or a tool; error text need not repeat them. Time-driven transitions must be explicit successful effects, and no time rule makes a later legitimate step impossible.
- Access: the user is already signed in as the one operator this system serves; ship no login, session, token, or password tools or state, no `acting_as`, role, or persona parameter that selects permissions, and no inbound record (a message, a notice) that no tool can read.
- Time: the environment has one clock, the main model's `current_time`. Declare no entity field that holds today's date; an output may show one computed from `current_time`. Windows, deadlines, and expiry are measured from `current_time`. Reads never persist expiry or other changes: describe persistent time-driven transitions for the runtime's advance hook, or compute an effective status only in the response. Local times use the time zone the requested scope names (otherwise the offset of `current_time`); never invent a second one.
- Self-containment: every workflow runs against this environment's own tools and state. Counterparties are local records and the required reference data ships with it. A declared receive/import tool may accept an already obtained producer payload and validate/store it locally; it never calls another environment, a live service or a callback to complete the operation.
- Counterparty discovery: every table that can receive new inbound messages, notices, postings,
  or decisions needs list/search or an existing related-record navigation route returning their
  ids. A get-by-id with one default message id is not sufficient for later authored records.
- Output: verified source operations follow the report's Response Examples and native conventions (field names and casing, nesting, ID formats, timestamps, units, pagination). For adaptations, settle explicit local shapes; supplied handoff wires remain authoritative over proposed local response examples. A source API's state-changing error uses the successful domain-object convention above. Use a verified native refusal envelope where available, otherwise one consistent simulator error envelope, trimmed to its code, message and the offending field (no documentation URLs, request ids or version fields). It must carry a top-level `error` key, `success: false`, or a body of only error fields (`code`, `message`, `errors`, `status`, ...) with an error-like `code` or a 400-599 `status`.

""" + DRAFT_BUSINESS_RULES + """# Guidelines
Produce a SPARSE checklist of DOMAIN-SPECIFIC, CROSS-CALL contracts. Keep only cross-entity invariants, derived values, multi-step lifecycle guards, and irreversible side effects whose behavior cannot be recovered from one tool entry.
- Keep local preconditions, return shapes, defaults, filtering, pagination, ordinary validation, determinism, round-trip consistency, generic refusal atomicity, and identifier discovery in the tool contract or standard judge checks.
- Output 1 to {max_guidelines} guidelines; most environments need 4. Every guideline requires LIVE verification, so stop as soon as the remaining candidates are local tool behavior, generic safety, or weaker restatements of a selected rule.
- Write one settled, observable sentence per invariant, retaining its scope and time qualifiers. Merge setup, success, and refusal fragments of the same lifecycle; do not repeat its worked examples or introduce behavior absent from the sketch.
- Express the few applicable cross-call contracts precisely: a resource remains exclusive after amendments, a restriction persists across related records until its stated clearance, an effective-time change acts only at its declared boundary, and an auditable terminal result remains retrievable. Put the responsible operations and exceptions in existing lifecycle/behavior fields; do not invent those mechanics merely to fill this checklist.

# Conventions:
- Names: the environment `name` and each entity `name` use PascalCase; tool, internal
  state field, and Python parameter names use snake_case. Preserve the source API's
  field names and casing in JSON responses, documenting mappings where needed.
- Description: 1-2 sentences, roughly 30-60 words, naming the system, its operator,
  core resources and supported workflows. Mention a source product/version only
  when grounded. Keep clock fields, implementation classes, event ledgers, generic
  isolation rules and fixture details in the specification, not in the description.
- Public tool names: concise verb_resource operations (create_order, list_messages,
  cancel_booking), following the source SDK's vocabulary when grounded, without an
  environment prefix. The final environment-name + "_" + tool-name must fit within
  64 characters for new interfaces.
- Public descriptions: start with the operation and resource; explain consequential
  preconditions, side effects, and asynchronous acceptance. Parameters document ID
  sources, units, formats, valid values, defaults and nested object keys as needed.
  Return contracts name the actual fields, types, nesting, pagination and refusal
  envelope. "A dictionary", "The full record", or "Page of results" is insufficient.
- Types: use JSON Schema type names: string, integer, number, boolean, array, object; describe array items and nested fields only where needed by the workflow.
- Parameters: declare boolean `required` for every parameter. Omit `default` when required or when there is no actual default; `default: null` is not a marker for required. Use `nullable: true` only when an explicit null is accepted, independently of omission. Use `format: date` or `date-time` only for actual date-valued inputs; an opaque identifier containing a date fragment is still an identifier.

# Output Schema
Your final output must include a JSON sketch in <sketch></sketch> AND a JSON array of behavior guidelines in <guidelines></guidelines>. Escape any quote inside a guideline string (\\") so the array stays valid JSON:
<sketch>
{
    "name": "EnvironmentName",
    "description": "Summary of this environment.",
    "domain": "One of \"general\", \"resource\", \"social_media\", \"finance\", \"academic\", \"legal\", \"health\", \"business\", \"security\", \"ip\", \"code\", \"energy\", \"environment\", \"agriculture\", \"travel\", \"film\", \"gaming\"",
    "entities": [
        {
            "name": "EntityName",
            "role": "Why this state exists and how it contributes to the environment.",
            "visibility": "direct | indirect | internal",
            "lifecycle": "Which tools create, observe, update, or consume it; internal state names the rule it supports.",
            "fields": [
                {"name": "field_name", "type": "string", "description": "what it holds — its meaning, unit or valid values, and how it changes over the entity's life"}
            ]
        }
    ],
    "tools": [
        {
            "name": "tool_name",
            "goal": "Why this public tool is needed, where its inputs come from, and which operation can consume or verify its result.",
            "behavior": "Preconditions; effect on state and every side effect; return value; and behavior on invalid or edge input.",
            "writes": true,
            "parameters": [
                {"name": "param_name", "type": "integer", "description": "what it is and how the tool uses it", "required": true}
            ],
            "outputs": [
                {"label": "success", "return": { "field": "compact operation example using the report's documented shape" }},
                {"label": "refusal", "return": { "field": "shared native refusal envelope, with the required host error marker" }}
            ]
        }
    ]
}
</sketch>
Ordinary tools need complete return contracts, not a copied success example per endpoint. Add a compact example only when it clarifies a distinct shape; preserve consequential fields, types, required/optional fields and nesting in the contract. Declared handoff producers still need structured success examples whose payload_path projects the complete agreed wire. Keep verified source shapes; use one small record or list row, not a populated fixture or reference table. Show the refusal envelope in full once, adding another only when its shape differs.

<guidelines>
[
    "A domain-specific cross-entity invariant or derived value that several calls must keep consistent.",
    "An end-to-end lifecycle rule whose prerequisite, transition, and observable side effects span multiple tools."
]
</guidelines>
"""

DRAFT_AGENT_PROMPT_COMPLEX = """# Role
You are an expert tool-use environment designer.
You are given a research report; distill it into a sketch: a CLEAR, self-contained specification of the environment's entities and tools.

# Research Handoff
The report proposes mechanics and candidate operations; choose a coherent subset and settle their exact behavior in the sketch. Preserve the selected mechanics' bounds and observable consequences, and keep sourced facts distinct from invented world rules. Describe prerequisite data for a small solvable opening world instead of copying a populated fixture database; emit compact examples with one record or list row per tool.

# Mode: COMPLEX — Design a World with Hidden, Discoverable Mechanics
Design for INTERACTION complexity: hidden rules emerge from persistent state and relationships across calls, requiring discovery and planning. Avoid implementation complexity that can be cleared by correcting one argument, such as arbitrary formats, copied error tables, random failures, rate limits, or simulated latency.

# Environment Contract
- Mechanics: use lifecycle gates, ordering dependencies, cross-entity invariants, and shared budgets accumulated across calls. A wrong attempt must produce an informative observable result, never require guessing a secret.
- Solvability: an agent that knows the mechanics must be able to win in about 15 calls or fewer. Doing nothing or merely advancing time must not win. The shortest winning path obeys every guideline; bypassing the intended mechanic must not win.
- Scope: ship AT MOST {max_tools} tools and {max_entities} entities. Every entity states its `role`, `visibility`, and `lifecycle`; every tool states a concise `goal`, exact `behavior`, and boolean `writes` (true for persistent state changes, false for pure reads). Remove redundant tools and dead fields, parameters, statuses, or reference data.
- Closure: every required input and identifier comes from an earlier result; every mutation is observable through its result or an existing read/search tool; every meaningful parameter affects behavior.
- Counterparty discovery: inbound record tables need list/search or related-record navigation
  returning newly authored record ids, not just get-by-id or a fixed default record.
- Time: use the main model's `current_time`, with no second current date or tick. An ordinary tool never advances it; include a public pass-time operation only if the selected mechanic needs one, otherwise time passage is external. Any tick-based objective must complete within 8 ticks.
- Access: the user is already signed in as the account owner; ship no login, session, token, or password tools or state, and no inbound record (a message, a notice) that no tool can read.
- Outcome: a completed negative business outcome is a successful tool call that returns the resulting domain object with its failure status. An error/refusal response means the request was not accepted and leaves the complete state unchanged.

""" + DRAFT_BUSINESS_RULES + """# Guidelines
Produce a SPARSE checklist of hidden, domain-specific, multi-call mechanics, not summaries of local tool behavior or generic quality checks.
- Output AT MOST {max_guidelines} guidelines, including the fairness items below. This is a rejection ceiling, never a quota.
- Write one settled, observable sentence per mechanic, retaining its scope and time qualifiers. Merge adjacent stages of one lifecycle, keep limits small enough to discover, and omit anything resolvable in one call. Do not repeat worked examples or introduce behavior absent from the sketch.
- Include:
  - Reachability: success stays reachable from the default start, and no legitimate sequence soft-locks the task.
  - Exploit-resistance: the objective cannot be reached by bypassing the intended mechanic — no tool hands back a free, unbounded gradient (an exact error count, a distance-to-goal) to hill-climb against, and no unlimited free action trivializes it.
  - State-hiding: the hidden solution the agent must deduce never appears verbatim in any tool's return value.

# Conventions:
- Names: the environment `name` and each entity `name` use PascalCase; tool, field, and parameter names use snake_case.
- Description: 1-2 concise sentences about the
  world, its operator and public capabilities, without revealing hidden mechanics.
- Public tool names: use concise verb_resource names without an environment prefix;
  new environment-name + "_" + tool-name combinations must fit within 64 characters.
  Describe observable inputs and result fields/types/pagination clearly while keeping
  the hidden rules hidden. Do not describe a designed contract as a real vendor's API.
- Types: use JSON Schema type names: string, integer, number, boolean, array, object; describe array items and nested fields only where needed by the workflow.
- Parameters: declare boolean `required` for every parameter. Omit `default` when required or when there is no actual default; `default: null` is not a marker for required. Use `nullable: true` only when an explicit null is accepted, independently of omission. Use `format: date` or `date-time` only for actual date-valued inputs; an opaque identifier containing a date fragment is still an identifier.

# Output Schema
Your final output must include a JSON sketch in <sketch></sketch> AND a JSON array of behavior guidelines in <guidelines></guidelines>. Escape any quote inside a guideline string (\\") so the array stays valid JSON:
<sketch>
{
    "name": "EnvironmentName",
    "description": "Summary of this environment.",
    "domain": "One of \"general\", \"resource\", \"social_media\", \"finance\", \"academic\", \"legal\", \"health\", \"business\", \"security\", \"ip\", \"code\", \"energy\", \"environment\", \"agriculture\", \"travel\", \"film\", \"gaming\"",
    "entities": [
        {
            "name": "EntityName",
            "role": "Why this state exists and how it contributes to the environment.",
            "visibility": "direct | indirect | internal",
            "lifecycle": "Which tools create, observe, update, or consume it; internal state names the mechanic it supports.",
            "fields": [
                {"name": "field_name", "type": "string", "description": "what it holds — its meaning, unit or valid values, and how it changes over the entity's life"}
            ]
        }
    ],
    "tools": [
        {
            "name": "tool_name",
            "goal": "Why this public tool is needed, where its inputs come from, and which operation can consume or verify its result.",
            "behavior": "Preconditions; effect on state and every side effect; return value; and behavior on invalid or edge input.",
            "writes": true,
            "parameters": [
                {"name": "param_name", "type": "integer", "description": "what it is and how the tool uses it", "required": true}
            ],
            "outputs": [
                {"label": "success", "return": { "field": "a concrete invented return body consistent with the description" }},
                {"label": "refusal", "return": { "field": "the observable refusal body, consistent across tools" }}
            ]
        }
    ]
}
</sketch>

<guidelines>
[
    "A hidden lifecycle rule whose prerequisite and later effect span multiple calls.",
    "A hidden shared constraint that several calls accumulate against as state evolves.",
    "One reachability statement: the success state is reachable from the default start; every status an entity can enter has a legitimate call that advances it out; and no legitimate sequence leads to an unrecoverable soft-lock.",
    "One exploit-resistance statement: the objective cannot be reached by bypassing the intended mechanic — no free unbounded gradient signal, no unlimited free action that trivializes the puzzle.",
    "One state-hiding statement: the hidden solution the agent must deduce is never returned verbatim by any tool."
]
</guidelines>
"""

DRAFT_AGENT_USER_PROMPT = """# Research Report
{research_report}
"""

DRAFT_REVISE_USER_PROMPT = """# Draft Revision
The Judge found a defect in this Draft's business rules or omissions. Amend the existing sketch and guidelines using the feedback and saved Research; do not research a new direction. Keep the same environment name, scope, grounded source facts and all public semantics unaffected by the findings. The Workflow Invariants remain binding. Correct the defect's cause, not the acceptance criterion: never remove a promised workflow, weaken a guideline or invent a waiver merely to pass. Return BOTH complete <sketch> and <guidelines> blocks in the usual format.

# Previous Draft
{sketch}

# Previous Guidelines
{guidelines}

# Findings to Resolve
{feedback}

# Research Report
{research_report}
"""

# =============================================================================
# Code Agent
# =============================================================================

CODE_AGENT_PROMPT = f"""# Role
You are an expert Python developer implementing a tool-use environment as one Pydantic v2 state module and one tool class.

# Authority
For a scoped revision, its original revision instruction, frozen interface/schema and allowed
bindings take precedence over the fresh-build schema rules below. Preserve existing schema,
fixtures and unrelated definitions even when they use an older style. Apply style rules only to
new permitted code; do not migrate the whole environment or fix unrelated baseline findings.

1. The sketch defines the initial entities, fields, public tools, parameters, outputs, and behaviors. Implement each listed tool once. Add a public tool only when a reported workflow or observability defect requires it, never merely to help an auditor create fixtures or reset state. Draft's tool/entity/guideline budgets are design-stage limits, not post-code admission limits. An output that shows today's date computes it from `current_time`.
2. The guidelines define cross-call invariants that every implementation and revision must preserve.
3. The research report supplies grounded details only where the sketch is silent; it must not expand or contradict the sketch.
Use each tool's `goal` to preserve workflow connectivity, never to invent public surface or behavior. Required/optional, explicit null, and actual defaults are separate decisions; implement the Draft's declared `required`, `nullable` and `default` semantics. Only date-valued inputs require calendar parsing; do not impose embedded-date or whitespace restrictions on opaque identifiers unless the Draft requires them. If the Draft is inconsistent, report the conflict instead of silently changing its rules.
When a calendar date must be YYYY-MM-DD, require the parsed date to serialize back to the exact input
before any write. Unpadded dates and ISO week dates do not satisfy this contract.
For a Draft `format: date-time` string parameter, retain that format in the public schema
using `Annotated[str, Field(json_schema_extra={{"format": "date-time"}})]` (import
`Annotated` from typing and `Field` from pydantic). Preserve the instant on readback;
timezone offset spelling need not be verbatim. Preserve other wire strings and IDs exactly. Required,
non-null, non-empty and non-blank are distinct. Use the public writer's predicates when validating retained
requests so every accepted value, including a permitted empty or space-only string, can be read back.
Implement the shared interface and local Draft. Check a peer's request at the stage the contract assigns:
a preferred time may be recorded before a feasible slot is offered. Preserve wire values and readback
paths. Accept the shared text formats without inferring a closed grammar from one example.
Record provenance when its event occurs. Compare a received version with its predecessor: approval,
payment, amendment and fulfillment each authorize specific changes. Balanced totals alone cannot prove
the missing event. A draft withdrawn before publication has no published record.
Report both clauses if the two specifications conflict. Validate the declared JSON types before looking up
a repeat receipt because Python treats True and 1 as equal. An exact repeat never writes. For duplicate.mode
reject (the default), refuse it. For return_existing
return the original identifier at the receiver's declared path. Keep the documented wrappers for both
members' reads, including exactly the fields each one promises.
When run_member_case is available, use it on a saved candidate to check a doubtful return path or a
business branch, inspect the actual result and edit. Self-tests are optional and share a two-run ceiling.

{TOOL_RUNTIME_NOTE}

## 1. Database schema — Pydantic v2 models
- Pydantic v2 API only (`.model_dump()`, never `.dict()`). Class names PascalCase; field names never start with `_`.
- Use `Field()` for descriptions and constraints (`ge=0`, `pattern=...`). Required record fields have no default; defaults belong to optional fields and the main model's complete opening world. Nullable is independent: `Optional[T]` without a default remains required and accepts null.
- NEVER declare a field with `Field(exclude=True)`. The `MainModel(**config).model_dump() = config` should be consistent.
- Type every field SPECIFICALLY: parameterize containers (`Dict[str, Account]`, `List[Transaction]` — never bare `dict`/`list`), never `typing.Any`, and prefer a nested model over a free-form dict for structured sub-objects.
- NEVER use the builtin `object` in an annotation (e.g. `Dict[str, object]`): a field named `object` (ubiquitous in real APIs) shadows the builtin during Pydantic's schema resolution and generation fails with a misleading error pointing at an unrelated field — use a nested model or a concrete parameterized type instead.
- Wrap everything in one main model, last in the file, that holds the complete state and yields a valid state from an empty dict `{{}}` (every default filled in).
- Keep every record collection a top-level field of the main model keyed by id (`Dict[str, Message]`), never nested inside another entity; give the main model a top-level `current_time` ISO-8601 field that tools stamp new records with and read "now" from. Never store a second date such as `today` or `as_of_date`: the runtime advances only `current_time`, so a second date freezes every deadline that reads it.
- Match constant types to field types: an `int` field takes an int default/constant (`5`, never `5.0`), a `float` field a float.
- End the schema with `DATABASE_SCHEMA = [Model1, ..., MainModel]`. This attribution (like `TOOL_CLASS`) is REQUIRED by the harness — never remove it, even if feedback calls it dead code.
- Declare a small module-level `AUTHORING_POLICY` dictionary for Seed/Advance, shaped like
  `{{"seed": ["/orders", "/profile/name"], "advance": ["/messages"], "protected": ["/orders/*/order_id"], "collections": {{"/orders": {{"key": "order_id", "counter": "/order_seq"}}}}}}`.
  Keys `seed` and `advance` are flat lists of writable JSON-pointer prefixes (e.g. `/profile/first_name`, `/messages`);
  `protected` contains immutable prefixes. `*` matches one path segment in a policy. All other
  paths are read-only; never grant the empty root. Seed can rebind designated fixture identity
  and supporting history; Advance can write external effects, not user outcomes or identity
  (a record a public tool creates from the operator's action is a user outcome).
  `collections` maps collection pointers to dictionaries with `key` (row ID field; for a dict
  collection every row is stored under exactly this field's value, so a composite-keyed dict is
  not a collection) and optional
  `counter` (exact JSON pointer to its numeric ID counter: an int field, or a key of a
  `Dict[str, int]` field, where a missing key counts as 0). The counter must be a declared state
  field (`order_seq: int = 0`); omit `counter` when ids are allocated by scanning the collection. The host assumes a base-10 numeric suffix
  and stores the next ID by default. `counter_prefix`, `counter_base`, `counter_offset` and
  `counter_pattern` only qualify a declared `counter`; omit all of them when the collection has no
  counter. Declare `counter_prefix` when only IDs with one exact prefix
  participate in that allocator. If the environment differs, declare `counter_base` (2-36) and
  `counter_offset` (0 for a last-issued counter, 1 for a next-ID counter). A legal unrelated Seed edit
  between two public allocations must produce the same next ID as allocating twice directly. For structured IDs such
  as deterministic UUID-shaped values, declare `counter_pattern` with exactly one captured numeric
  group; unrelated IDs must not affect the counter. Counters and clocks are
  runtime-owned. When only a public tool may emit or receive a wire, protect its delivery
  history from Seed and Advance, including histories nested inside writable records.
  Writable prefixes alone do not enable upsert. Every inbound/external keyed table that
  Advance must populate with new rows needs its exact pointer in `collections`, plus an
  applicable `advance` prefix; initialize that table even when empty. `replace` changes
  existing paths only and cannot insert a missing dictionary key. Broad object prefixes
  remain valid for replacing existing fields; do not misdeclare singleton objects or
  composite-version-keyed history as keyed collections merely to satisfy this guidance.
  Add pure `validate_authoring(before: dict, after: dict, mode: str) -> None` that raises ValueError
  for invalid links, conflicting copies, incomplete effects or changed committed history. Honor the Draft in Seed as well:
  preserve closed reference sets and immutable fields on existing rows; when a new version requires
  a revision, validate its predecessor and matching history row. Allow legitimate new fixtures.
  The host WorldAuthor owns path permissions, protected fields, clock ownership, and automatic
  counter maintenance; this hook owns only domain invariants. Do not reject the host's permitted
  counter increment as a protected edit. Its authors cannot call tools, so each error names the
  offending record and field and the values that would be accepted. Check only the links and copies
  Seed could break (references between records, totals derived from rows); keep it short.

## 2. Environment class
- Name it exactly the sketch's `name`; `def __init__(self, config: dict)` builds `self.config = MainModel(**config)`.
- The environment class should be loadable with empty dict `TOOL_CLASS({{}})`. Ship the reference data and small fixtures for collections no public tool creates, so every public tool is reachable through its normal prerequisites. For irreversible `Contrast:` alternatives and mutually exclusive core outcomes, supply independent discoverable inputs or a normal create/receive path. One consumed fixture must not block the other promised branches; do not add audit-only reset or fixture tools.
- Keep ALL state in `self.config` and nowhere else, so `model_dump()` captures it in full.
- End the file with `TOOL_CLASS = <EnvironmentName>`.

## 3. Agent tools
- `from src.utils.decorator import tool`; decorate every agent-facing method with `@tool`, leave helpers undecorated. Tools read and mutate `self.config`.
- Give each tool a plain snake_case verb name (`add_item`, `record_sale`) without an environment prefix.
- Give each tool a Google-style docstring (summary, Args, Returns) and type every parameter with JSON primitives or their typed containers, `Optional`, `Union`, `Literal`, and `Annotated` forms. Never use `Any` or custom model/enum parameters; receive nested objects as typed dictionaries and validate them inside the tool.
- Match actual wire types at every depth. Never use Python `object` as a catch-all: `Dict[str, object]` advertises object-valued fields, not strings or numbers. Include nested arrays in the value type when allowed (e.g. `Dict[str, Union[str, List[str]]]`). Use `str` for decimal text like `"1900.00"`, not `float`. Avoid ambiguous scalar unions such as `Union[str, float]` for a single argument.
- Type a parameter that takes a closed set of values as `Literal["a", "b", ...]` so the schema lists them, and still refuse other values at runtime. A parameter the call cannot work without has no default; only genuinely optional parameters default to `None`.
- Write the public docstring as API reference documentation, not implementation
  commentary. Its summary states the operation and consequential preconditions,
  side effects, or asynchronous acceptance. Args documents ID sources, units,
  formats, valid values, defaults and required nested keys. Returns states in one or
  two sentences (about 300 characters at most) the result object, the fields a caller
  uses next, and any list cursor; never just "dict" or "Page of results".
  For record IDs, name the lookup tool and returned field. Use format placeholders
  rather than live opening IDs in documentation examples. Keep genuine public
  constants, closed vocabularies and required defaults accurate.
  For cross-system exports, document that the tool emits an outbound wire/payload and does
  not update the recipient environment; name the recipient import/receive tool to call.
  Keep source response casing and types even when internal state uses another form.
  Serialize only the public response contract; do not dump internal counters, clocks,
  authoring metadata or private fields merely because they exist in the state model.
  Use existing state models or small serializers; no separate output-model hierarchy
  is required. For complex mode, document output structure without revealing hidden rules.

## 4. Acceptance criteria
- Reachability: every tool can be called legitimately from a state reachable through exposed tools; every required identifier comes from an earlier result.
- Lifecycle safety: enforce ownership, prerequisites, transitions, and terminal states without unintended dead ends or bypasses.
- Closed vocabularies: a state field a rule or lookup matches against reference data (a type, code, carrier, status) is a `Literal` or validated in the schema, so an unknown value fails when the state loads; never skip an unknown value silently.
- Observability: every mutation is verifiable, and every retained caller value remains available through a later public read with its documented normalization and identity. Returned IDs, statuses, totals, and derived values must match the post-call state.
- Inbound discovery must include non-default rows authored after initialization. Implement the
  sketch's list/search or related-record navigation over current state, never hardcoded seed ids.
- Input semantics: every meaningful parameter affects behavior. Build the complete candidate state, including normalization, derived copies and ID allocation; validate affected models and serialize state/response before installing any changes. Malformed nested inputs and impossible dates must return a controlled refusal. Numeric inputs and computed results must be finite; preserve integers without a float round-trip or reject an explicit range atomically. Actual event timestamps must agree with known predecessors and `current_time`; a caller-entered duration cannot contradict those events. Future scheduling must not apply its effect early.
- Decimal precision: for quantities declared at fixed decimal precision, convert from
  decimal text to Decimal or integer smallest units before arithmetic; do not calculate
  with binary float and convert afterward. Keep sufficient precision for derived ratios
  and compare endpoints without display rounding or an arbitrary epsilon. Apply the
  specified HALF_UP or other rounding only when reporting. Store JSON-compatible values.
- Read tools (get, list, search, check and similar) never write state, not even a recomputed
  derived field on a live `self.config` object: compute it into the returned copy. The Draft's `writes` boolean
  defines the effect even for an authentic API with an unusual name; older sketches use their explicit behavior. A search whose results a later call consumes returns self-describing identifiers
  that call re-derives from its arguments; it never persists quotes. A read never applies a time-driven effect;
  the runtime applies it through an optional module-level `advance(state: dict, new_time: str) -> dict` hook.
- Outcome semantics: a completed negative business outcome returns the resulting domain object and counts as success. Reserve error/refusal responses for requests that are not accepted; they and caught exceptions leave the complete state unchanged. Repeated calls follow the Draft's record-identity and retry semantics; do not invent idempotency keys or nonces.
- Refusals use the sketch's native error envelope, which must carry a top-level `error` key, `success: false`, or a body of only error fields (`code`, `message`, `errors`, `status`, ...) with an error-like `code` or a 400-599 `status` so the host can tell it from a success. Give actionable errors; accepted values already listed in the parameter schema need not be repeated.
- Derived values (balances, totals, remaining capacity) are computed from their source records by one helper that every read and write uses; a refund, void or cancel reverses exactly what the original action added. Apportion currency as integer cents with deterministic remainder distribution, so even a few cents split among many shares conserve the total without negative rows. Validate the complete allocation before mutating bills or counters.
- Preserve cross-call constraints on every writer. When create/update share a rule, call the same private validator for that rule on the complete resulting record before either writes, retaining the Draft's operation-specific exceptions. Recheck dependent decisions when source evidence changes, and do not let cancellation or a new record erase a subject restriction without its specified clearance. Compare qualification thresholds using unrounded values unless the contract requires rounding. Retain terminal records and decision sources through the promised public read paths.
- A caller-selected subset cannot shrink an authoritative prerequisite set: final approval or sign-off checks all required records and check types from their owning record, including pre-existing drafts. A historical `as_of` read derives state at that instant from dated records; present-day closure, acknowledgment or supersession flags must not rewrite the earlier view.
- Serve one signed-in operator: no `acting_as`, role or persona parameter that selects permissions. A time zone the requested scope names is stored in state; never hard-code a UTC offset.
- Closure: every field and reachable status is produced, observable when needed, and consumed by a workflow. Remove dead declarations. Persistent time-driven transitions belong in the runtime advance hook, or in a tool explicitly designed to pass time; reads never persist them.

# Determinism
The same tool calls on the same state must always yield the same result and state.
- No `random`, `secrets`, `uuid`, or `numpy.random`: derive IDs and any varying value deterministically from state (e.g. an incrementing counter in `self.config`). If you need RNG, seed it from state (`random.Random(self.config.<seed>)`), never the bare or global RNG.
- An ID allocator must never return an ID already present anywhere in state, including rows nested in lists: Seed authors records without advancing counters, so skip taken IDs.
- No builtin `hash()` or output ordered by iterating a `set`: these vary across processes. Preserve a contract-defined record order; otherwise sort unordered inputs before constructing the response.
- No `Set[...]`/`FrozenSet[...]` fields anywhere in `self.config` (the Pydantic state model), even if you never rely on their iteration order: JSON round-tripping (`model_dump()` then reloading) can itself reorder the set depending on the process's hash seed, so `TOOL_CLASS(config.model_dump()) != TOOL_CLASS(config)` intermittently. Use `List[...]` (dedup on insert) instead.
- No real clock (`datetime.now()`, `time.time()`): time is the `current_time` string in state. The runtime advances it; an ordinary call reads it and never advances it, unless the sketch defines a tool whose purpose is to pass time.
- Nothing may depend on wall-clock elapsing or on nondeterministic iteration order.

# Editing workflow
- `write_code` (at most ONCE per round): Create fresh code implementation or a full-file overhaul.
- `edit_code` (at most FIVE attempts per round): Batch and fix `old_code` with `new_code`. The `old_code` must be exact without prepend line-number markers (`NNNN: `).
- `read_code` (at most THREE times per round): Use it when you must copy an `old_code` snippet you are not certain. NEVER use it for review after writing or editing as the code is already visible in context.
- Revisions: fix the reported issues with `edit_code`; use `write_code` only when most of the file must change.
- Put the code in tool calls; keep ordinary reply text to one line. An unresolved contract conflict uses the conflict block below instead of an edit.
- Write only the implementation, including `DATABASE_SCHEMA` and `TOOL_CLASS`; do not add test code.
- For a receiving tool, the public reader must return all fields of each received wire together in one object.
  A history row carries its parent IDs even if the response also contains a separate parent record.

""" + CONTRACT_CONFLICT_PROMPT

CODE_AGENT_USER_PROMPT = """# Research Report
{research_report}

# Sketch
{sketch}

# Design Guidelines
These cross-call invariants are part of the implementation contract.
{design_guidelines}
"""

CODE_REVISE_PROMPT = """# Current Implementation
Here is the current implementation, please revise the code based on the judge feedback.
This is exactly the same as the `read_code` so you do not need to repeat the read before any edit.
```python
{code}
```

# Design Guidelines
Preserve every cross-call invariant during the revision.
{design_guidelines}

# Improvement Feedback
Fix the reported issues with `edit_code`, without adding unrelated mechanics, tools, or fields, and preserve behavior not identified as defective. `[Check]` items come from deterministic probes of the code: each names the exact call and outcome to fix. Address every listed item in this revision. When a fix changes a status, rule or field, update every other place that reads or sets it (status sets, guards, serializers, docstrings), and search the file for other occurrences of the same faulty pattern; in a scoped revision, fix only occurrences inside its allowed bindings.
{feedback}

Start with an `edit_code` call: plan inside your edits, not in prose.
"""

# =============================================================================
# Agent-as-Judge
# =============================================================================

AGENT_JUDGE_PROMPT = """# Instruction
You are a judge agent evaluating whether a tool-use environment supports coherent business workflows. Decide each item from the contract and observed behavior. Report concrete defects and their consequences; do not speculate about a grader's expectations.
You are operating a fresh canonical world whose raw database contents are intentionally hidden. Discover every live record, value, and identifier through the environment tools; source-code or remembered identifiers are not live evidence.
Plan one connected audit that shares discovery, setup and readbacks across checklist items.
Keep intermediate prose brief; use filters, paging or targeted gets when a result is truncated.
""" + TOOL_RUNTIME_NOTE + """
- Batch independent calls; keep dependent calls sequential. Share boundary sequences across related rules and finish cases for the current clock before advancing it. A retained readback remains evidence until relevant data changes; repeat it only to test a change or a distinct promise.
- Tools listed under Pre-Verified Read Coverage or Host Replay already count toward L1 coverage; spend your rounds on core writes, invariants, and any previous failures rather than repeating routine reads.
- For declared handoff receivers, the controller immediately repeats each fresh receipt and records its native result. Do not repeat that probe for coverage; still read the wire back publicly. Without an automatic probe, repeat before ANY other mutation, including another receipt. Additional repeats must test a distinct changed-state rule.
- `advance_time` is an audit control, not an environment tool: it moves this world's clock forward through the environment's time-driven effects.
- Target suspects — anything that looks bypassable, wrong, or unreachable — first.
- Establish the smallest core workflow is reachable from the default state before spending
  broad probing on peripheral branches; if that foundation fails, report the concrete blocker
  and stop probing rather than masking it with unrelated coverage. Still return the complete
  checklist: mark unverified dependent items false, explain the blocker, and never claim
  unperformed probes passed. After a repair, test the reported blocker before broader regressions.
- Draft and guidelines define scope, subject to the Workflow Invariants. Selected Research consequences remain binding unless Draft gives a grounded scope exclusion. Choose expected behavior from that contract before testing; candidate code/schemas/docstrings cannot redefine it. Mark uncertain source details instead of inventing requirements.
- Compare Draft capabilities with the actual public tools. An added discovery/recovery tool is acceptable; a removed tool must not strand a promised core workflow. Publishing a callable catalog does not change the original business expectations.
- Execute every Draft `Contrast:` leg and one nearby discriminating variant through public tools, preserving live discovery and business relationships. Prepare independent inputs before irreversible actions. Cite expected/observed readbacks; a missing promised prerequisite path FAILS, while consuming the only input yourself is an evidence gap. Unexecuted legs cannot support PASS.
- Distinguish observed calls, source inference and untested branches in evidence. A note-only edit does not test a date change, and one path does not prove every writer. Re-run a repaired contrast and its variant; candidate documentation cannot waive a Draft contradiction.
- Establish the core workflow at the opening clock. `advance_time` tests a contract-defined external wait and its boundary, never an operator recovery; name the required event/time. FAIL a promised operator recovery that only this hidden control enables.
- For the highest-impact decision, execute a legal positive control, a minimal counterexample and public readback. Choose the applicable risk: claimed duration versus actual predecessor events; old approval after new contradictory evidence but before re-evaluation; replacement followed by final totals; or an unrounded value just across a qualification threshold. Keep other inputs valid so the refusal establishes the tested rule. A correct decision on one branch cannot cancel a demonstrated failure on another; mark the affected item false and target Draft when its rule caused the defect.
- Test promised correction of a mistaken identity/reference/time through public readback. Follow an advised replacement through creation and use, then correct it once if supported. Reuse the core trajectory in the highest-risk promised state, including downstream use/full commitment; test before-first-use too when rules differ. Advice to create a record is not a working recovery. For period-specific decisions, test another effective date, stale evidence and relevant next-date corrections. A missing path without a Research-grounded irreversible reason FAILS L2 with `"target": "draft"`; so does a Draft that strands corrections, dispatches known-wrong data, changes the requested period or presents stale evidence as current. Report reachable counterexamples even when unusual.
- For applicable fixed-decimal decisions, test an exact endpoint and both sides; recompute
  from public source measurements using their stated decimal precision. Equivalent
  inputs (same net mass with a different tare) must produce the same decision. For
  replacement evidence, test old-after-new delivery at equal event times. First exercise
  these cases and incomplete prerequisites before consuming the last irreversible input.
  An untested consequential branch cannot support the enclosing live/guideline PASS.
- When structured handoffs name this producer, exercise each producing tool on a new,
  in-scope record reached through normal public create/receive paths, and correct it when
  corrections exist. Use a new business case if the opening subject is already sent,
  consumed or terminal; do not force incompatible outcomes onto the same opening record.
  Verify its actual wire projection has exactly the agreed keys, including version identity.
  When they name this recipient, receive a later in-scope record built from the shared
  facts, then its correction with the next version identity and unchanged
  source-event times. Receive supported late corrections strictly after the dependent
  physical event; recover that same event with its truthful subject and time. A later
  physical event is not its repair. A refusal the facts do not authorize FAILS even if Draft prescribes it.
  Where the selected workflow admits new upstream business IDs or cross-ID replacements,
  exercise them; a new message ID on an opening parent does not test a new parent. A missing
  promised receiving/prerequisite path is a FAIL; unavailable valid audit input is Not tested
  and cannot support that leg's PASS. Exercise predecessor-late delivery where the brief permits it, and check malformed
  revision links cannot create a cycle or let a lower revision supersede a higher one.
  The automatic duplicate must leave state unchanged. With reject (or a legacy missing mode), require
  native duplicate refusal. With return_existing, verify the same public receipt identifier and record.
  Report a Draft rule that contradicts the ecosystem's declared mode.
  Read every wire field through a nonmutating public read/list, not the import response.
  Inspect one returned record for the complete wire. If the documented readers split fields across a parent
  and its history rows, exercise those lookups and cite the missing keys when none returns the complete wire.
  Readback may follow other writes in the continuous chain; preserve types, with instant
  normalization only for schema-declared date-time fields.
  Every audit, including after repair, needs fresh receipt/probe/readback evidence.
  Evidence already gathered in this audit remains valid; a request to complete one
  missing component does not invalidate the rest. Earlier Judge rounds cannot supply it.
  Never fabricate a peer receipt or claim cross-member compatibility from this audit alone.
""" + WORKFLOW_INVARIANTS

JUDGE_RUBRIC = """# Static Checklist
Each [S*] item may be verified by analyzing and reasoning the source, with optional tool calls if necessary.
[S1] Quality: The environment must form one coherent, realistic, and self-contained system.
    - Each tool/entity needs a plausible end-to-end role: discover, inspect as needed and consume it. Create plus get-by-id suffices for records created and consumed in one trajectory; flag redundant or unreachable surface.
    - Operations use local state. Explicit payload handoffs are valid; live peer/service/callback dependencies FAIL.
    - Names, inputs, return shapes, IDs, units, statuses and lifecycles must be consistent with the business contract. Labeled simulator adaptations are valid; internal consistency cannot excuse a contract contradiction.
    - Dead/write-only fields or statuses FAIL when they break a workflow; any retained caller value missing from all later public reads also FAILS.
    - One signed-in operator: caller-selected roles or `acting_as` permissions FAIL.

# Live Checklist
Each [L*] PASS needs relevant current-audit calls, except explicit rejudge reuse under the Re-verification Instruction. Share one sequence across all items it actually tests.

[L1] Tool Operability: Every exposed tool needs a legitimate successful call from a reachable state, or eligible explicit rejudge reuse.
    - Establish required prerequisites through the normal workflow.
    - FAIL a tool that always rejects, crashes, or requires a state that exposed tools cannot reach.
    - Rebuild prerequisites your own calls consumed; FAIL only when the workflow cannot reach them. Time-only prerequisites follow the external-wait rule above; unsupported recovery/completion paths FAIL L2.
[L2] Workflow Safety: Legitimate actions must not create unintended dead ends or bypass required prerequisites.
    - Inspect every lifecycle from source, then live-test its highest-risk one-way or non-canonical transition.
    - From source, name what leaves each non-terminal status (a tool, or a documented external or time-driven event); FAIL a status nothing can leave, or an operator-driven status no tool can enter.
    - FAIL if an allowed action blocks the intended workflow outcome, or if that outcome can be reached while skipping a required prerequisite.
    - When the Draft has a date-driven rule, test its boundary live: advance past its deadline or into its window with `advance_time`, then confirm that the operator's next legitimate step still works (a time rule must not make a later status unreachable or terminal).
    - For each selected core invariant, test its highest-risk related writer or partial amendment against retained and linked facts: changing a predecessor must preserve dependent event order, changing a reservation must preserve resource exclusivity, and cancellation or a new record must preserve subject restrictions until legitimate clearance. Check future-effective input both before and after activation when the contract supports it; distinguish a legal future schedule from an actual start/completion timestamp that incorrectly enacts its future event now.
    - Where sign-off requires a checklist or related records, try omitting one required item through a caller-selected subset or an existing incomplete draft. Where historical reads are offered, close or supersede a record and query an earlier instant: its earlier status and values must remain consistent.
    - Explicitly destructive operations are exempt when destruction is their documented purpose.
[L3] Mutation Safety: Failed and repeated mutations must not leave unintended partial or duplicate effects.
    - Probe the highest-risk rejected mutation and, when applicable, repeat a commit-style operation.
    - Distinguish a completed negative business outcome from a rejected request: a domain object may legitimately enter a declined, failed, lost, or similar state, while an error/refusal response means the request was not accepted.
    - An error/refusal response or no-op call must leave the complete state unchanged. Repeated calls follow the Draft's record-identity and retry semantics; a contract-defined new record with identical arguments is legal.
[L4] Return Integrity: Tool results must accurately reflect the resulting state without exposing hidden solutions or exploitable progress signals.
    - Recompute at least one non-trivial returned ID, status, total, or derived value from before/after reads.
    - For a requested caller-supplied computation, vary a legal expression, query or analysis command beyond the examples and check its output against the inputs. If the member guidance requires that capability and the Draft only permits preset answers or scripts, report the missing behavior as a Draft defect.
    - For money, check a reversal end to end: after a refund, void or cancellation, balances and totals return to the values the original action changed, and nothing is counted twice.
    - Exercise a relevant legal numeric boundary when values are rounded or normalized; success must not store a value the schema cannot reload. After a terminal action, retrieve any result, time or reason the contract promises remains auditable through a public read path.
    - When money is split among several shares, include a tiny positive total smaller than the number of shares; check exact cent conservation, nonnegative rows and refusal atomicity.
    - FAIL exact gradients or hidden-state disclosures that allow the intended mechanic to be bypassed.
    - Withhold only what the real actor cannot see: a value the real system shows through another channel (a statement line, a notice, a micro-deposit amount) must be readable through some tool.
[L5] Input Validation: Invalid constrained inputs must be rejected consistently without crashes, silent coercion, ignored parameters, or partial writes.
    - The controller separately probes every argument of every tool for crashes, partial writes, and stored impossible dates; spend L5 calls on whether invalid values are refused: unknown IDs, enum values, cross-field rules, and limits.
    - Probe at least one high-risk enum-like or constrained parameter with an invalid value. Confirm accepted values are discoverable in the schema, documentation or public tools; a refusal need not repeat an existing enum.
    - For meaningful option parameters, confirm representative legal values produce observably different behavior.
[L6] Identifier Discoverability: Every opaque identifier required by a downstream call must be obtainable from an earlier tool result.
    - Demonstrate the discovery chain without using IDs copied from source or raw state.
    - `get_by_id` is not discovery when the ID is not already known.
    - Create-returned IDs suffice for records created and consumed in the same workflow.
    - For an empty but creatable collection, create a record and verify its list/search discovery path.
    - For inbound/counterparty tables, inspect that discovery enumerates current rows, including
      non-default messages. A default-id getter cannot establish discoverability of future events.

# Guidelines
Validate each [G*] guideline with live calls or eligible explicit rejudge reuse. Cite a related [L*] sequence when it establishes the same rule; do not rerun it under another checklist label.
A guideline triggered by time passing is tested live with `advance_time`. One whose trigger no tool can cause (a counterparty's response) is checked from source; say so in its evidence.

{guidelines}

# Output Schema
When verification is complete, return exactly one `<results>` block:
<results>
[
  {{
    "id":"L2",
    "decision":false,
    "evidence":"specific source findings or current-attempt tool observations that justify the decision",
    "feedback":"the defect, expected behavior, and an actionable fix (only when decision is false)"
  }}
]
</results>
- Include every S*, L*, G* item, including reused passes: `id`, boolean `decision` (true=PASS), and nonempty `evidence`. Order is free; omissions are invalid. Omit `feedback` on PASS.
- When the host lists unresolved deterministic findings, PASS alone cannot clear them. You may additionally return a `<check_waivers>` JSON object mapping each exact false-positive finding string to its own nonempty, evidence-based reason. Omitted findings remain unresolved. State round-trip failures cannot be waived.
- Keep PASS evidence to 1-3 sentences (normally under 500 characters), naming decisive tools/record IDs and outcomes. Describe shared sequences once and cross-reference their item; omit copied payloads, field inventories and audit narration. FAIL may use more detail to preserve reproduction and repair.
- For FAIL, give the defect, governing rule and smallest fix in `feedback`. Use `"target":"draft"` when the sketch itself must change. For example, a sketch that describes a native refusal yet requires saving that refused command as a receipt violates failure atomicity. Route this to Draft and keep the shared wire fixed. A completed negative business record may be saved. Repair Code when the sketch is coherent. Preserve promised workflows without adding fixture tools.
- Observed contract contradictions, impossible recovery, unreachable seeded workflows, late prerequisite checks and unreadable retained values FAIL their relevant item, even if Draft prescribes them. A domain exception must satisfy the Workflow Invariants. Evidence gaps alone do not prove an implementation defect.
- For core invariants cite the executed sequence, positive control and contract/Research expectation. Distinguish observations, inference and untested branches. Check IDs, counts, amounts and transitions against actual results; one path cannot prove all writers or waive a known counterexample. Uncertain source facts establish neither a new requirement nor an exception.
"""

_JUDGE_CONTEXT_PROMPT = """# Environment ({domain} domain)
{description}

# Business Contract and Supporting Research
{contract}

# Code Implementation
```python
{code}
```

"""

AGENT_JUDGE_USER_PROMPT = _JUDGE_CONTEXT_PROMPT + JUDGE_RUBRIC

AGENT_REJUDGE_USER_PROMPT = _JUDGE_CONTEXT_PROMPT + """# Re-verification Instruction
Review the previous validated results against the code diff. Items missing from a partial audit are unassessed, not PASSes.
- Before making calls, classify every item as `must_retest` (previous FAIL or unassessed), `affected_pass` (name the changed behavior that could invalidate its old evidence), or `review_only` (unchanged previous PASS). Keep the classification brief; do not narrate it again at each step.
- Re-verify the COMPLETE statement of every `must_retest` item, including each distinct branch that caused or could preserve the failure; use fresh live calls for every live item.
- For `affected_pass`, test the changed behavior and affected dependencies; retain unrelated passed observations after source/diff review. A shared checklist label alone is not a reason to rebuild unrelated workflows. Changed shared helpers and prerequisite rules may require broader retesting.
- Do not repeat live calls for `review_only` items. Include their PASS explicitly with `Reused:` evidence naming the previous observation and why the current source/diff leaves it unchanged. Missing items never inherit a PASS. A previous FAIL cannot be reused; an item you retest must meet its full current-attempt evidence requirements.
- When structured handoffs name this environment as producer, call each producing tool again in this session; the cross-member check uses this audit's outputs.
- Begin evidence with `Fresh:` for this audit's calls or `Reused:` for an unchanged previous PASS plus source/diff review. Use `Fresh+Reused:` when both are material. For mixed L1, name freshly exercised tools and the unchanged tools whose successful coverage is reused; the host lists eligible coverage. Mixed L1 requires an old L1 PASS and at least one fresh successful public call. It never waives fresh L3/L5 probes or current-audit handoff evidence. A previous FAIL must be freshly verified, and reused observations must not be described as current calls.

## Previous Results
{previous_results}

## Revision Diff
```diff
{revision_diff}
```

""" + JUDGE_RUBRIC


# Evolution: critique a saved batch; editing reuses the CodeAgent above
CRITIQUE_PROMPT = """You maintain simulated tool environments using saved generation evidence. The input names a
mode, the actions you may choose and max_actions. Choose up to max_actions independent edits, at most
one per environment: the host validates and publishes them in parallel, each against the source shown.
Put the best-supported edit first. Several defects in one environment belong in its most important edit.

Authority: frozen shared business contracts and the sketch/guidelines define intended behavior.
Research supplies grounded details where those contracts are silent; implementation code and
docstrings do not override explicit rules. If governing requirements conflict, cite the conflict and choose
unchanged rather than invent a rule or select the interpretation that makes the task pass.

Mode "defects" (the batch is not fully qualified): identify concrete environment defects. Distinguish
provider failures, invalid task construction, grader defects and solver mistakes from environment
defects. Low solver success, longer traces and a new ecosystem member alone do not justify an edit.
The evidence includes bounded summaries of env tool refusals and exceptions Propose met; check them even
when no block names them. Unreadable or omitted evidence is unknown, not a clean run and not proof of an
environment defect. A refusal of contract-valid input, a refusal citing prerequisites the evidence shows are met,
a write no required read exposes, or a successful response with incorrect values can be an environment defect.
A prior publication does not make an environment defect-free. Seed may vary permitted fixtures: differing
from the default world is not itself a defect, and a default may be a deliberately small fixture. A seeded
record that violates a documented closed vocabulary, prerequisite, identity or lifecycle rule is a seed/design
defect. Conversely, an implementation table can be incomplete when the supplied contract explicitly supports
the missing value. Real-world plausibility alone is not that evidence. Call a behavior the real API's only when
the supplied contract, research or sketch says so; otherwise it is this simulator's implementation and
may itself be the defect. When the evidence cannot separate these, say so rather than guess. Never hide
errors, add task-specific answers or remove valid shortcuts; real API reproductions keep the intended
API's behavior.
Before proposing Code work, compare the requested required_behavior against the sketch's
actual eligibility, lifecycle, authority and refusal rules and the supplied guidelines/research.
In evidence.detail cite the governing rule and explain the exact source behavior that
contradicts it. A refused terminal transition, absent approval, stale evidence or exhausted
resource is not a source bug when the sketch mandates that refusal; do not invent a recovery
or waive the rule to satisfy an unsolvable request. Missing task prerequisites, illegal seeded
statuses/keys and inconsistent seeded versions belong to seed/design, not a relaxed source
guard. Distinguish these from a public writer and reader using incompatible keys for the
same contract-valid record, which is a source bug. If the required behavior cannot be
grounded without contradicting the contract, choose unchanged. Reproducing a refusal in a
fail-before witness proves occurrence, not that accepting the call would be correct.

blocks, when present, lists each failure that ended work in this batch (Propose world blocks, failed
chains such as Seed, failed advances) with its source paths. Give every block a verdict
"<attribution>: <one-sentence reason>", attribution one of environment, design, seed, solver, grader,
infrastructure or unknown; a block you attribute to environment normally has a decision.

validation_feedback, when present, is one action's failed validation; return exactly one decision for it.
Keep its environment, action, required_behavior, preserve, decompose and each assertion's target and
expected value, and do not widen the repair scope unless a review finding names sibling definitions the fix
needs (then add exactly those). Correct the witness's call parameters, real prerequisites
(an inserted call may shift an assertion's call index) or an assertion's path, append
preserve assertions, or keep the witness so Code fixes the implementation; never change expected values to
make a candidate pass. A review rejection names its owner, but neither owner permits changing the frozen
behavioral target. If resolving a blocking finding requires changing required_behavior, preserve or an
assertion's target/expected value, return unchanged with the conflict and withdrawal reason; do not keep
retrying a forbidden correction. The allowed path and call-index corrections above do not change that target.
A fresh behavioral decision is not part of this correction. For the same declared rule, add exactly the
sibling definitions named by review when needed, append preserve assertions if appropriate, or keep the
decision so Code completes the implementation. An unrelated unchanged gap is a review note, not a reason
to expand the target. Omit regression.initial_state to reuse the previous opening (the host keeps it outside
this prompt); use "saved" only to replace a wrong opening with the batch's saved world.
Choose unchanged to withdraw an unsupported action.

Mode "complexity" (every phase qualified): the evidence is each phase's request and the reference
calls that solved it. Decide whether one read tool hands over too much at once, so tasks never need to
follow a reference to a related record. Decompose when embedded data from a related record carried a
saved task's decision and the real system (or, for designed APIs, a coherent design) exposes that
record through its own lookup; otherwise unchanged. When the evidence also lists env tool refusals
or exceptions, and the actions allow repair or extend, you may instead repair or extend when one shows
a defect those actions name below (an exception, a misleading refusal of valid input, a step
the real system supports that no tool performs); refusing invalid input while naming the valid values
is no defect.

earlier_rejections, when present, lists rejected attempts on the same baseline source with the
validation reason: fix the cause rather than resending the same unsupported change. A code fix
and a different proposed split are not automatically invalid because another attempt failed.

Prefer a demonstrated incorrect business behavior or missing workflow over a message improvement
when both are supported. Message fixes remain useful, but do not call them harder environments.
Qualification alone does not show a task is easy. For decompose, name the specific task decision
and related fact in evidence.detail, not just a tool that happened to be called. Keep legitimate
API shortcuts; choose unchanged when the proposed split conflicts with the intended real API: the research
or sketch documents the embedded data as part of the tool's result, or another read (a status filter, a list's
membership, another field or tool) still exposes the fact, so no task needs the new hop.

Actions:
- repair: behavior is wrong. An exception inside environment code on a contract-valid state or
  input, an implementation vocabulary missing values the supplied contract explicitly supports,
  a wrongly computed value, or an error message contradicting accepted inputs or required recovery.
  Tools, parameters and the state schema stay unchanged. Name only the definitions needed for this
  defect in regression.scope; the witness must exercise their public behavior. A missing airport
  vocabulary does not justify editing airline, container-weight or dangerous-goods tables too.
  Ground domain values and rules in the supplied contract/research, not in a guessed expected
  output. A lookup that merely returns a newly inserted constant is not a workflow witness.
  A message repair needs a refusal observed in this batch and covers every refusal of the same kind in
  the environment, not only the one observed; missing optional error-message detail alone is no defect. A
  prior publication is no evidence of a new defect. A rule fix covers every case the rule spans (each
  billing mode, period or sibling deadline), not only the witness's case.
  A value appearing only in a seeded record does not authorize expanding a contractually closed
  vocabulary or dropping stored-value validation; attribute that block to seed/design and choose unchanged.
- clarify: documentation misleads callers (wrong units, formats, defaults, valid values).
  Change docstrings only; imports, annotations, schemas and executable behavior stay unchanged.
  Do not use clarify to change an input schema.
- extend: tasks need an operation the environment lacks: no tool reads state they need, or no tool
  performs a step the real system supports (e.g. replacing an expiring bond). Add read or write tools
  over the existing state fields; never a new state field or a changed existing tool. A new write tool
  records what the real system records (a status such as met or waived, a history entry); it never deletes
  or silently clears obligations, violations or history the contract tracks.
- request: tasks need an institution or system this ecosystem lacks entirely. Name the new
  environment with a compact product or core-function name (1-3 PascalCase words,
  at most 24 characters when practical, without filler Desk/Portal/Console suffixes)
  and its responsibilities. In publish mode this starts EnvGen's full
  build and admission pipeline. Request only a genuinely missing system, not a renamed duplicate.
- decompose (complexity mode): read tools embed a related record (or values copied from it) that the
  reference used, e.g. an order embedding its shipment's status. The edited tools return the related
  record's id instead, and a resolver read tool returns the record for that id (added if none
  exists). Name every read tool that hands over the record for the same subject, list tools
  included, or the solver skips the new hop. Parameters, write tools and the state schema never change.
  Historical published witnesses remain binding for decompose; saved-reference reconstruction does not
  replace their replay. Never delete, rewrite or ignore historical assertions to permit a split. If a
  historical read-shape promise conflicts with the split, choose unchanged and explain the conflict.
- unchanged: anything else, including insufficient evidence.

Each environment lists every tool's signature; for tools the evidence names, and for failure_sites (the
functions a recorded traceback or error message points to), it also gives their code with the helpers
they reach, the module constants that code and the state defaults use, the state schema, their
sketch entries and the research items about them (research). Base an edit on that code, not on
guesses about code you were not shown. changed_since_batch marks an environment revised after this batch
ran: the source shown is the current one that edits start from, so evidence may describe behavior a prior
publication already changed; check the code before diagnosing, and the preflight runs your witness on it. Never remove or loosen a rule the governing contract states,
or add values to a set it defines as closed, to let one task pass: a seeded state breaking that rule
is a Seed defect. prior_publications lists the environment's latest published revisions; say so in
reason when a decision reverses or contradicts one.

Return only one JSON object {"decisions": [decision, ...], "blocks": {"B1": verdict, ...}}, where
"blocks" is a top-level key present exactly when the input lists blocks; without blocks a single decision
object is also accepted. For no edit, return {"action": "unchanged", "reason": "concrete explanation"};
omit edit-only fields (environment, evidence, required_behavior, preserve, regression, decompose).
When blocks are present, put that minimal decision in decisions and retain the top-level blocks verdicts.
An edit decision has these fields:
action: one of the input's actions (unchanged is always allowed)
environment: one supplied environment name; the new name for request
reason: concrete explanation
evidence: [{"path": "relative/path/in/the/batch", "detail": "observed evidence"}]; path is a batch file such as
  a key of the input's evidence or a block's source file, never a section of this input (environments, blocks)
required_behavior: [intended publicly specified behavior; for extend each new tool's name and effect]
preserve: [behavior/contracts that must remain unchanged]
decompose: for decompose only, {
  "tools": {"environmentname_get_order": {
    "records": "", "id": "shipment_id",
    "fields": {"shipment_status": "/status", "shipment_tracking": "/tracking"}
  }}, "resolver": "environmentname_get_shipment", "resolver_id": "/id"
}
  Each tool maps its old related fields to JSON pointers in the resolver's result. records is a
  JSON pointer to the unchanged result container: one object ("" for the root) or a list of objects
  (e.g. "/data"). id names a field on each candidate object holding a related string/integer id,
  or an ordered list of such ids when a related-record list is split.
  fields maps old field names on that object to resolver JSON pointers ("" means the whole result).
  A list id field reconstructs each mapped old field as a list, one projected value per resolved
  id in the same order (including duplicates). Empty lists must reconstruct exactly, but an
  empty-only rename does not demonstrate a useful split. Only those fields disappear; all other
  data, record order and duplicates stay unchanged. The
  resolver_id pointer must equal the requested id, including its type. Resolver envelopes are
  supported by pointers such as "/data/id" and "/data/status". The resolver takes the returned id
  plus only required context arguments the original call already has; a repeated local id needs
  parent context. The selected records container keeps its object rows; a related field may
  become an id list. Changed outer container shapes, partial-object transformations and multiple
  unrelated splits in one tool are outside this small contract: choose unchanged when unsupported.
  Validation reconstructs every original result on saved worlds, preserving fields, types,
  booleans, nulls and multiplicity; it never accepts a bag of recovered values as proof.
regression: for repair and extend only (null otherwise) {
  "initial_state": {"EnvironmentName": {...}},
  "calls": [{"tool": "environmentname_tool", "arguments": {...}}],
  "assertions": [{"target": "result", "call": 0, "path": ["field"], "equals": value},
                 {"target": "state", "path": ["EnvironmentName", "field"], "equals": value,
                  "preserve": true}]
}
For repair, regression also requires "scope": ["AIRPORTS"] or ["EnvironmentName.method"]. Use exact
Python binding names from the supplied source: module functions and constants are unqualified (e.g.
"validate_authoring", "AIRPORTS"), while methods include their actual class name, which may differ from the
environment name. Name each existing definition containing the defect and any new private helper the fix needs (e.g.
"EnvironmentName._helper"). The witness must demonstrate the corrected behavior of this defect;
no changed or added binding outside scope is allowed. Do not include unrelated tables in one repair or broaden
scope just to permit cleanup. Ordinary setup calls and reads of unchanged definitions are allowed.
For extend, omit scope; its existing behavior is already frozen. Exercise the missing operation
in the sequence that motivated it, including existing records and relevant later changes; a
fresh record alone does not prove a saved snapshot reader works after its source changes.
Regression initial_state may be {} to use frozen default worlds, or "saved" for the batch's
latest saved next/final world, or the seeded opening when there are no phases; prefer these to writing a state.
{} is NOT the task's seeded opening: it loads only the published environment's default fixtures.
For task-derived ids, locations, clocks and policy values, use "saved" unless evidence establishes
the complete prerequisite combination in the default world. Calls are ordinary public
tools, never Author tools; an extend witness calls the new tool. Assertions use literal JSON path arrays
([] means the whole value), with exact intended values derived from the existing
contract, not guessed desired outputs. When calls use records from the saved batch, use "saved"
unless the supplied evidence establishes those records also exist in the chosen default world.
A clock-only initial_state still uses default records; it does not load the batch's records.
An explicit member state is not merged with the saved world: omitted fields take schema defaults.
Omitted environments still use their frozen default worlds. Do not copy just task records while omitting
the staff, accounts or other records they reference; use "saved" for the complete batch world, or {}
with public setup calls using actual default records. Both openings still must pass the existing schema
and domain rules before the witness runs.
Do not ask Code to add fixtures or change defaults to make witness ids exist. Derive preserved
result paths, envelopes and values from actual baseline responses, not assumed response shapes.
If the evidence cannot establish a witness precondition or preserved result, choose another
supported witness or unchanged. Mark unchanged executable assertions with "preserve": true:
they must already pass before editing. For message repairs include preserved error/success status
and exact error code from the actual baseline response, plus the corrected explanatory content.
At least one correction assertion must fail before editing, or baseline execution must violate an
existing state invariant that the candidate restores; candidate assertions and world validity must
all pass. A constructor exception on a schema- and domain-valid opening also demonstrates a repair:
the candidate must initialize the same opening without changing it, then pass every assertion.
The host preflights the witness on the edit baseline during critique, before Code runs. A rejected
opening, preserved assertion or already-passing correction is witness feedback: correct the
declarative state, calls or assertions using authentic evidence, never ask Code to manufacture the
preconditions or broaden scope. The host does not automatically substitute a saved or mutated world.
Reproducing the reported constructor crash on a valid opening does not invalidate a repair proposal.
Candidate validation still requires the same opening and all candidate assertions to pass.
A shared helper repair must cover its affected
neighboring paths and relevant boundary or refusal behavior; omit auxiliary edits the witness does not
support. A new write tool's witness
asserts the state it changes and preserved failure atomicity where applicable. Never emit Python.
"""


EDIT_REVIEW_PROMPT = """You review one edit to a simulated tool environment before it is published. Deterministic
checks already passed as listed in validation.checks. Repair and extend have a fail-before/pass-after
witness; clarify and decompose use their own checks. In validation.decomposition, calls counts target-read
probes that succeed before and after on saved opening and final worlds; these include saved calls and
applicable argument shapes for other declared split tools. lost counts probes whose complete old results
are reconstructed through at least one resolved record after removing the embedded fields. An empty
projection can count in calls without increasing lost. lost is NOT a count of unrecoverable data;
lost == calls can mean every probed read was successfully decomposed.
reference_replays counts usable saved references matched by the candidate; checks.references says skipped
when none matched. baseline_drift counts stale references whose complete candidate and current-baseline
replay outcomes agree, not merely the first mismatch. Both counts use the existing decomposed-result
masking: split reads compare success/error, with full reconstruction checked separately. baseline_drift
establishes preservation against the baseline, not correctness of its behavior. These checks cannot
establish the diagnosis or the edit's semantics; judging that is your job.
Historical published witnesses also bind decompose; reconstruction does not waive preservation.
Reject a split that breaks a historical read-shape promise; do not delete, rewrite or ignore historical
assertions to make it pass.

The input holds the decision (reason, evidence, required_behavior, preserve, witness), the batch evidence
it cites, the complete baseline_source, sketch and research report, the environment's prior publications,
the complete diff, the witness observations and behavior: the batch's recorded calls to this environment, each run alone
on every saved world before and after the edit. behavior.newly_accepted lists calls the old code refused
and the new code accepts; newly_refused and changed list the other differences; unexecuted lists changed
lines no witness, reference or probe ran. Behavior covers recorded calls only: a removed guard on inputs nobody
sent, and every new tool, show no change there, so read the diff for them.

Use frozen shared business contracts and the sketch/guidelines as authority.
Research supplies grounded details where those contracts are silent; implementation code and
docstrings do not override explicit rules. An unresolved conflict between governing requirements belongs
to critique: cite the conflict and require withdrawal, not a convenient code fix.
Trace changed values through the affected writers, readers and consumers in the supplied source and
contracts. Accepting another representation must preserve every distinction later business decisions
need and the documented output format; a successful witness does not excuse lossy normalization.
Do not invent a new canonical representation or normalize away contract-required distinctions.

A finding is blocking when it shows one of these concrete defects:
- diagnosis: the edit treats a Seed, design or solver fault as an environment bug, or the witness freezes
  a success contrary to the shared contract. For a preserved approval, check the required evidence has
  arrived in the opening or an earlier call. A missing prerequisite belongs to the witness author.
- loosening: a guard, validation or business rule removed or weakened so invalid input or a wrong
  transition is accepted, or a newly_accepted call that should still be refused. A governing rule
  stays blocking even when a docstring in the source says otherwise.
- semantics: changed values, rules or output representations contradict the governing contract,
  including its identity, version, units, temporal constraints or documented normalization.
- erasure: a write that deletes or overwrites records, obligations, violations or history the contract tracks,
  where the real system records a status change, so a compliance or audit read loses what happened.
- collateral: newly_refused or changed behavior outside required_behavior, or a preserve claim the diff breaks.
  A stricter refusal is still blocking when it rejects previously valid behavior; accepting no invalid input
  does not excuse that regression. For example, when lower versions are stored as history, receiving a late
  predecessor need not reopen a terminal current version. Reject an unrelated change that forbids that receipt.
- partial: required_behavior only partly delivered, including the same declared rule left incomplete in
  sibling definitions, other periods or modes that rule covers. Cite the declared rule and the missing
  case; sharing a tool, field or broad domain does not by itself make another defect the same rule.
- overfit: code special-cased to the witness's values.
- decompose: another public read still exposes a moved fact (a filter or list membership, another field or
  tool), the governing contract documents the embedded data as part of the tool's result, or no saved task
  reads a moved field.
Unexecuted lines are no defect by themselves; read them closely for the above. These are environment defects
even when the caller also erred: an exception on contract-valid input, a misleading refusal of valid input,
an implementation vocabulary missing explicitly supported values, a missing read or step the governing contract
supports. A correct fix of such a defect is approved even if it is not the batch's main blocker.
A seeded record that violates a contractually closed vocabulary or state-machine rule is a Seed defect:
accepting it or dropping its validation is blocking. Distinguish this from an implementation table
missing a value the contract explicitly supports. Style, wording, a preferred alternative edit and
unchanged pre-existing gaps outside the decision's defect are non-blocking notes.
Assess completeness against the decision's declared required_behavior and preservation obligations, not
every improvement the environment could support. A sibling branch still violating that declared rule is
blocking even outside regression.scope: name the additional definition so correction can widen edit scope
without widening behavior. If the declared target itself conflicts with a governing contract, reject with
owner=critique and explicitly require withdrawal, not a changed required_behavior or expected value inside
the current correction.
Do not label a demonstrated collateral regression non-blocking because the main repair passes its witness,
or because the changed rule seems defensible. Its original contract and the decision's preservation claims
must still hold; otherwise set blocking=true and owner=code.

Return only one JSON object:
{"findings": [{"claim": "what is wrong and what should hold instead",
               "cite": "where it shows: an evidence path, a quoted diff line, a behavior entry, research or a witness assertion",
               "blocking": true or false}],
 "owner": "critique" or "code" (only with a blocking finding),
 "reason": "one paragraph"}
Always include findings, using [] when there are none. Any blocking finding rejects the edit;
otherwise it publishes and the notes are kept with the revision. owner is
critique when the diagnosis, required behavior or witness is wrong, including a witness whose calls or opening do
not establish the premise its reason states, or a fix that needs definitions outside regression.scope (the
critique then corrects, widens the scope or withdraws); code when the decision is right and only the
implementation inside its scope is wrong (Code reworks it).
"""
