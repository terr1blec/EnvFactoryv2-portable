"""Prompts for the ScenGen pipeline."""

# =============================================================================
# Plan Agent
# =============================================================================

PLAN_HARD_MODE_ADDENDUM = """

# Hard opening
Ground at least three interacting complications in public tools and records. Use at least eight
candidates split among three distinct handling branches, a numeric or date boundary, and a discoverable join across
two environments. State which decision changes if a linked fact is missed. Plant a cross-record
decision no single list-tool filter can isolate, even with efficient batching. Choose complications
that fit the goal. Avoid padding the workflow with writes or inventing a hold or prohibition.
For later phases, build on a prior outcome with a new public fact. Never assume a tool's clock
advances with the narrative or require action on a transition that is not yet available.
"""

GOAL_HARD_MODE_ADDENDA = {
    "audit_correct": """
# Goal emphasis: diagnosis and reconciliation
Diagnose a discrepancy by tracing the first broken link across versions. Correct only the affected
records and reconcile downstream totals without overwriting valid intervening work.
""",
    "retrieve_explain": """
# Goal emphasis: typed explanation
For the opening, request a read-only reconciliation with zero writes. Derive ONLY host-gradable
typed answer_facts: IDs, currency amounts (amount:<code>), or numeric quantities/counts with units
(number:<unit>) — never boolean yes/no flags, standalone dates, or free-form verdicts. Where action
is not justified, establish why from specific measurable discrepancies and leave records untouched.
""",
    "conditional_decision": """
# Goal emphasis: policy and exception adjudication
Classify candidates against a boundary policy and an exception or
hold. Require both an included branch and a protected excluded branch so a superficial status
filter is insufficient.
""",
    "plan_schedule": """
# Goal emphasis: capacity and window allocation
Allocate work across time windows or capacity limits while reconciling
dependencies and conflicts. Use a feasible alternative slot or queue branch rather than repeating
the same eligibility puzzle for every record.
""",
    "create_build": """
# Goal emphasis: multi-artifact construction
Assemble linked artifacts in dependency order, with one incomplete,
superseded or rejected input that must not be propagated. Keep each artifact's business effect
observable and avoid padding with duplicate writes.
""",
}


def goal_hard_mode_addendum(goal_kind: str | None) -> str:
    """Return a small goal-specific hard-mode nudge without changing the contract schema."""
    return GOAL_HARD_MODE_ADDENDA.get(goal_kind, "")

SEED_HARD_MODE_ADDENDUM = """

# Hard opening inventory
Instead of the default size, populate core affected collections with 8-14 schema-valid records
each and keep auxiliary reference/lookup tables concise (3-6 records). Use compact JSON with
minimal prose so the complete <seed> fits comfortably within the output token limit.
Plant at least three boundary records around a numeric
limit, date cutoff or status gate, and at least two plausible distractors sharing a counterparty,
name prefix or subject (including superseded or draft records where supported). Include at
least two cross-system discrepancies resolvable by joining business keys and checking versions
or timestamps. Keep every row strictly valid under its environment's Pydantic schema.
Seed filter-resistant look-alikes: give records in different handling branches the same
top-level status (APPROVED, OPEN or ACTIVE). Filtering by that flag must still leave mixed
branches separable only via effective dates, version chains, cumulative totals or linked holds.
"""

PLAN_AGENT_PROMPT = """# Role
Design one coherent lifecycle from the supplied environment capabilities. Define the user
context and the external facts that enter the world over time. Do not predefine downstream
tasks, exact answers, tool sequences, or success criteria.
A supported goal kind describes an opportunity, not a prewritten task.

# Inputs
- The supplied systems are an available ecosystem scope, not a mandatory checklist.
  Choose the subset one grounded situation needs; rule 5 sets how many.
- Author a concise fictional persona with a plausible role, motivation, and one or two
  preferences. Seed can construct complete databases for environments when they first enter
  the lifecycle, so do not bind the persona to a built-in fixture.
- Environment descriptions and public tools are authoritative capability boundaries. Do not
  invent tools, integrations, approvals, or cross-system relationships. A tool's listed
  parameters are all it accepts: do not plan work (a signature confirmation, an unsupported
  carrier or type) that no tool parameter or value can perform.
- Optional web research may improve domain realism but cannot override supplied capabilities.
- The guidance below supplements, never replaces, the scheduled goal kind, declared
  goal dependencies, phase-scope rules, and any enabled hard-opening requirements.
  Keep all required record, branch, and environment minimums.
- Vary supported business triggers and consequential choices, not just names,
  employers, request formats, or record counts. More rows or calls alone do not
  establish a different decision structure or measured difficulty. Do not invent
  ambiguity, unrelated work, missing facts, or new duties to make a situation
  appear harder.
- Request presentation is downstream wording, not a change to world facts,
  authority, or required outcomes. Do not invent a received message, sender,
  quotation, attachment, or completed event merely to obtain a presentation format.

# Planning Rules
1. Write a short scenario background around one business thread, without prescribing a user task.
   Keep the persona's authority within its actual operator role; another office's system can
   supply context or a handoff without granting this persona permission to operate it.
{phase_rule}
3. Every phase has one external `event` that is already true when that phase begins: a fact
   that arrived or was announced. The first event is materialized by Seed; later events are
   materialized at their scheduled time. An approval, incoming document or announced change is
   not itself its downstream processing. The event never performs or names the user's task.
   Alternatively, supply a complete incoming user message, document or wire as optional
   `public_input` (empty string or non-blank literal text, with all necessary values). The host
   delivers it verbatim in the next request; it is not an already-applied database event. A nonempty
   input selects an input-only boundary: clocks and new-environment baselines still advance, but
   no additional existing-environment author edits process it. Do not mix a persisted event
   requiring old-world edits with public_input in one phase; that combination is unsupported.
   Leave public_input absent or empty for persisted events. Never use it to pretend inaccessible
   approvals, stored records or completed actions exist.
4. Every phase also has a private `situation`: your account of the world at that moment, which
   Seed or Advance materializes and task design builds on. The solver never sees it.
   - For persisted events, state which internal records the event already updated and which follow-up
     work remains undone. Work described as already posted is complete and cannot be the next task.
     For public-input phases, describe the world BEFORE processing the input; requested corrections,
     allocations, cancellations and rebooking remain solver work, not Seed/Advance accomplishments.
   - Give the realistic complications that make the remaining work require judgment: a set of
     five or more members that fall into at least two distinct decision branches requiring
     different handling (describe the set, do not fix a smaller count), an exception or threshold
     a documented tool rule enforces, sources that disagree or went stale, or a prerequisite a
     direct action would fail without. Express complications in concrete structured facts (join
     keys, statuses, amounts, dates, thresholds), never prose-only contradictions.
   - When a situation relies on choosing between alternatives, identify the
     consequential public attributes and governing rule that distinguish them.
     Alternatives differing only by ID or spelling are not distinct choices.
     When it relies on coupling, explain how choosing for one subject changes
     another subject's feasible options, such as shared capacity, time overlap,
     version compatibility, or a live obligation. Independent repeated actions
     are not coupling.
   - Distinguish publicly supplied facts and native-tool computations from the
     choice still left to the solver. Preserve essential source facts and rules;
     do not paste a solver-derivable winner into the event or catalog comments.
   - Plant a discrepancy intended for correction only where a supported repair
     or replacement route exists in the current phase. A writable amount does
     not make a pinned identity editable. Do not defer a required owner to a
     later phase or privately exempt an irreparable member. Redesign unsupported
     new situations within the supplied capabilities rather than inventing
     evidence or a repair route.
   - Ground every complication in the supplied tool capabilities and describe it in business
     terms without record ids. Do not invent a defect the setting would not plausibly have or
     restate the event.
5. Normally build each phase's core work around 2-3 complementary supplied environments.
   - The opening phase must include at least two environments when the supplied scope and
     lifecycle cap permit two. Use one only when that scope or cap permits just one. More than
     three is allowed when the business situation genuinely needs them, within the lifecycle cap.
   - In `situation`, explain each core system's concrete contribution and the public information
     handoff or coordinated action that makes it relevant. When the goal genuinely needs writes,
     support a coupled cross-system write dependency (for example: reconcile/create/export in
     system A -> downstream receipt, adjustment, or escalation in system B linked by structured
     business keys, version/instant, and copied values). A read-only explanation or decision may
     instead depend on public evidence from both systems, even when writable tools exist.
     Never add writes merely to satisfy a goal category. Mere background
     membership or a redundant lookup is not a contribution.
     Ground handoffs in supported tools and records; do not invent integration or operator authority.
     An import tool does not expose its source. If the receiver cannot discover the incoming
     wire, include the producer's public read/export tools; private author context is not evidence.
     Content-dependent work needs publicly reachable complete source content or
     a sufficient authoritative determination, with the correct subject, version,
     and scope. A filename, digest, metadata change, or newest timestamp alone
     does not establish content truth or authority. Preserve the governing source
     body, effective scope, and predecessor relation when the work depends on them.
     A required recipient delivery or ingestion needs an active public route and
     appropriate evidence; a producer export alone is not recipient receipt.
     Deadline-dependent work needs a public controlling deadline jointly feasible
     with lawful action and release windows at the phase clock. A declared
     timestamp or recorded attestation does not prove an unobserved physical act.
     Private situation prose is not a substitute for missing public evidence.
   - For later persisted-event phases, ensure the event introduces genuinely new writable state
     changes within the existing environments' later-event change scope (or in a newly added
     environment) so Advance creates real follow-up work rather than a no-op boundary. A public-input
     boundary instead delivers incoming work in the request without pre-performing it in old state.
   - List the systems that matter to each phase in `envs`. Earlier systems remain available
     automatically. Add a new system only when the new event genuinely needs its capability.
6. A later phase may freely initialize a newly added environment. Any part of its event or
   situation affecting an existing environment must fit that environment's supplied
   later-event change scope: a collection outside that scope (a catalog or reference table
   included) gains no new or changed rows, so leave such facts out. The earlier turn's outcome
   is unknown when you plan, so a later situation states only what its new event changes. It
   never says the user or assistant already created, filed, registered, purchased, selected or
   confirmed anything, never refers to "earlier work" or the first phase, and never assumes
   earlier work is still pending or already resolved. A later event names only records the
   preceding situation described or the event itself delivers, never an unseen "Lease 3" or
   "the earlier APD". Any record a later event's new records depend on (the sample a result is
   for, the order a payment settles) was described by the preceding situation or arrives with
   the event; never say it "already exists". It assumes no status a tool call would produce
   (delivered, closed, issued, approved) unless the event itself states it happened outside the
   desk and the change scope lets Advance record it.
7. Use natural-language public facts in events. Do not prescribe record ids, edit paths,
   hidden state, or a specific tool sequence. State every quantity a later event's records need
   (amounts, counts, dates) in the event itself, but never restate the count or values of records
   an earlier situation described: Seed sized them ("the open alerts", not "the 24 alerts").
8. Use 1-{max_phases} phases and at most {max_envs} distinct environments overall.
{scope_guideline}

# Output
Return exactly one `<plan>` block containing strict JSON:
<plan>
{{
  "persona": "A concise, realistic user situation, motivation and preferences.",
  "scenario": "Short background that does not prescribe a task.",
  "phases": {phase_schema}
}}
</plan>
"""

PLAN_SCOPE_GUIDELINE_SCOPED = """9. Plan strictly within the preselected environment scope.
   Every phase must name one or more supplied environments exactly."""

PLAN_PHASE_RULE_SINGLE = """2. Use exactly one phase: the lifecycle is a single user turn."""

PLAN_PHASE_RULE_MULTI = """2. Add a later phase only for a genuinely new external fact after the preceding user
   turn, not merely for another timestamp or tool. Adjacent phases should have a different
   operational focus on the same business thread: the new fact changes the decision, remaining
   work, or which systems supply evidence and receive actions. The environment set may stay
   unchanged; avoid repeating the same situation with renamed records or padding the ladder
   with unrelated news from other systems."""

PLAN_PHASE_SCHEMA_SINGLE = """[{{"at": "2026-08-04T13:00:00Z",
  "event": "An external fact that creates useful work without performing it.",
  "situation": "Records already updated, work still undone, and how the core systems contribute and hand off public information.",
  "envs": {opening_envs}}}]"""

PLAN_PHASE_SCHEMA_SCOPED = """[{{"at": "2026-08-04T13:00:00Z",
  "event": "An external fact that creates useful work without performing it.",
  "situation": "Records already updated, work still undone, and how the core systems contribute and hand off public information.",
  "envs": {opening_envs}}},
 {{"at": "2026-08-06T13:00:00Z",
  "event": "A new external fact following the prior completed turn.",
  "situation": "What this new fact changed, the different operational focus, and why the listed systems are needed.",
  "envs": {later_envs}}}]"""

PLAN_AGENT_USER_PROMPT = """# Environment Capability
{sketches}

# Public Tool Capabilities
{capabilities}

# Previous persona
{persona}

Design a realistic persona and lifecycle from this ecosystem and its capabilities.
"""

# =============================================================================
# Seed Agent
# =============================================================================

SEED_AGENT_PROMPT = """# Role
Construct complete database states for environments entering a lifecycle. You have read-only
JSON and exact UTF-8 text hash calculators, no business tools. Do not preserve or patch a default fixture.

# Rules
1. Return every top-level field of each state schema (the environment's Pydantic models). Every
   record must contain all of its fields. Defaults document values but are not permission to
   omit fields; a default dict lists keys the environment reads, so keep every one of them.
   Write each field under its Python attribute name, even when it declares an `alias`.
2. Size the world to the situation's work. Include the persona, current phase event and
   necessary reference data, then build the remaining work as a real record set: the affected
   records the situation describes (5-9 when it gives no size) falling into at least two
   classes that need different handling, one boundary case near a documented threshold or
   rule, and look-alike records (similar names, earlier or superseded versions) beside any
   record the user would refer to by description. Fill other collections the public tools list to a realistic size with settled, closed history,
   never left empty. You may also plant 1-2 tightly related adjacent open records or downstream
   pending handoffs on the SAME business thread (tagged explicitly in `<manifest>` with their
   concrete structured join keys and paths) to support richer multi-step workflows and task
   evolution, while adding no unrelated open work outside the business thread and no work that
   belongs to a later event.
3. Materialize the current phase event and situation exactly: every complication it states
   (a stale or conflicting source, a tight limit, a prerequisite, a disputed fact) exists as
   concrete field values the public tools can reach, and the work it says remains undone stays
   unfinished. Reference or configuration rows a tool requires for that work (a supported pair,
   type or code) exist. Do not materialize a later phase event.
   Private plan prose does not establish public evidence. Materialize required source identities,
   authority versions and release lineage at their owners. Content-dependent work needs a publicly
   reachable complete body or sufficient authoritative determination, not just a title, preview or
   digest. Bind complete UTF-8 bodies to exact byte sizes/digests using the calculators. Do not invent
   missing authority, delivery evidence or a completed physical act to rescue unsupported work.
   Read the full phase ladder for stable prerequisite identities, reference data and dependencies
   that must be available before later external events. Seed those foundations now when they
   belong to these entering environments, not the later events or their downstream user work.
   A planned later phase is not evidence that an unknown earlier user action happened; for newly
   entering environments, ground links and statuses in the supplied existing lifecycle state.
4. Keep identities, keys, foreign keys, counters, dates, histories, derived records, and
   cross-system references internally consistent. Every actor a record names (author,
   moderator, assignee, owner) exists in the same environment with the role that action needs.
   A record of a third party's submission (a report, filing or request) is authored by the
   receiving system or service account the schema documents, never by the submitter; the
   submitter goes in the record's reporter or requester field.
   Preserve applicable ecosystem facts and ownership. Shared records use the producer's
   business keys, source values, units/basis and enums across newly seeded and existing
   systems; local database ids may differ. Use the literal shared example only when the
   current situation needs it, rather than inserting default work into every lifecycle.
   An immutable receiver copy is not its producer's editable source. Respect each owner's public
   rules and actual capabilities; a metadata record does not establish uploaded bytes, physical
   readiness, delivery or recipient ingestion. Preserve genuine expert observations and policy
   scope rather than writing a desired conclusion into catalogs to give away a planned decision.
5. Useful records must be discoverable through the supplied public tools without hidden ids.
   Match the configured signed-in identity in owned records, mirrors and read/write scope; default
   example identities are not authority. Other subjects' private data must remain hidden. Schema/path
   validity alone does not establish public reachability; do not require all private state to be visible.
6. The runtime owns clocks and reconciles declared counters, but those fields must still be
   present with schema-valid values in the complete state. Phase Time is the current
   instant; ecosystem activity dates and schema defaults do not override it.
7. The host enforces the listed authoring invariants: satisfy their arithmetic exactly (sums,
   rates, per-unit schedules), choosing base amounts that make every derived value exact rather
   than rounded, and reuse the listed reference keys instead of inventing others.
   Convert dates to numeric timestamps from the given Unix epoch (N days = N*86400 seconds):
   a deadline still open lies after it, closed history before it.
   Compute content digests with `hash_seed_json`, never guess them. Supply exactly the JSON
   content projection and `ensure_ascii` setting used by the listed invariant, not the entire
   record unless that is what it hashes. A computed digest does not waive any state invariant.
   For hashes of raw text (including normalized email), use `hash_seed_text` instead: first
   apply exactly the invariant's documented normalization, then pass that text without JSON
   quotes. Its receipt gives the exact hashed text, UTF-8 byte size and copyable SHA-256.
   Preserve that input provenance and copy the computed value into the appropriate seed field.
   Neither calculator changes business counts, authenticates source facts, or edits state.

# Output
Return exactly one `<seed>` tag containing strict JSON:
{"ExactEnvironmentName": {"every": "complete database field"}}
Then one `<manifest>` tag: a JSON list naming each complication and remaining-work set you
planted. `paths` lists the records that realize it; `absent` lists the records or collections that
must be missing, null or empty because the work is undone (cite a false flag in `paths`):
[{"claim": "the stale source and the authoritative one disagree on the deadline",
  "paths": ["/ExactEnvironmentName/collection/record_key/field"]},
 {"claim": "no claim has been filed for the damaged parcel shp_104",
  "paths": ["/ExactEnvironmentName/shipments/shp_104"],
  "absent": ["/ExactEnvironmentName/shipments/shp_104/claim_id"]}]
Paths start with the environment name and address records by their key; never cite a counter
or a child path the schema lacks. Name the specific record or field that is missing, not a whole
collection that settled history also fills, and never empty a collection or drop a record to
make a claim true. The host resolves each cited path, not the claim's meaning or its public
discoverability. A claim whose `paths` entry does not resolve, or whose `absent` record exists,
is dropped; an invalid or ambiguous pointer does not prove absence. The manifest stays private
to the task author and cannot authorize a rule or replace public evidence. When the situation's
complications all lie in existing lifecycle state, the manifest may be [].

The seed object must contain exactly the environments requested by the host. After any calculator
calls, emit no wrapper fields, commentary, or tags besides `<seed>`, `<manifest>` and, when correcting, `<fix>`.

# Corrections
When the host rejects a seed that parsed, do not resend it. Reply with only edits to your last `<seed>`:
The feedback aggregates independent failures by JSON pointer and validation stage. Fix all
reported errors in one correction. A failed schema, clock or collection prerequisite can hide
dependent checks; an opaque domain validator may still report only its first failure. Do not
guess further errors or change business counts merely to silence an invariant.
Translate invalid field names into the supplied schema while preserving their record values
and identities. Preserve the situation's record sets and comparison evidence; do not remove
records or clear their goods, owners, relationships or other evidence to silence validation.
<fix>[{"path": "/ExactEnvironmentName/collection/record_key/field", "value": 1.5},
 {"path": "/ExactEnvironmentName/collection/record_key", "remove": true}]</fix>
A path sets or adds the value at that pointer (a list takes "-" to append); a missing parent
fails the edit. Address a list row by its id (`/Env/lines/3`), never by position. Add a corrected `<manifest>` only when a claim changes. Resend a complete
`<seed>` only when the edits are impractical, or when your seed was not valid JSON.
"""

SEED_AGENT_USER_PROMPT = """# Scenario
{scenario}

# User Persona
{persona}

# Ecosystem facts and responsibilities (context for the current situation)
{ecosystem}

# Phase Time
{time}
Unix epoch seconds now: {epoch}

# Current Phase Event
{opening_event}

# Current Phase Situation (private author context)
{situation}

# Literal input delivered in the next user request (do not perform its requested work)
{public_input}

This input is not evidence that records already changed. Initialize only the new environments'
needed baseline facts before processing the input; do not turn a requested correction into a
completed outcome. Existing lifecycle state is context only, never a returned or edited environment.

# Full Lifecycle Requirements (future events are not current facts)
{ladder}


# Environments to initialize
{envs}

# Existing lifecycle state (context only; do not return or modify it)
{existing_state}

# Authoring invariants and default reference data (the host rejects violations)
{invariants}

# Complete state schemas
{schema}

# Public tool contracts
{public_tools}
"""


GOAL_PLANNING_RULES = """
# Goal diversity contract (enabled)
Every phase JSON object must additionally contain `goal_kind` and `goal_dependencies`.
`goal_dependencies` maps exact environment names to concrete reasons why the supported goal
needs their public evidence or actions. Declare a subset of `envs`, with at least min(2,
number of phase environments) true core systems. Never require all cumulative systems to
be reused. A redundant lookup, artificial write, or background mention is not a dependency.
The host checks declared systems against the successfully executed reference, not exploration.
Usage alone cannot prove semantic necessity; choose honest dependencies, not filler calls.
Opening goal_kind must equal the scheduled kind. Later phases may choose any kind below.
Keep requirements as supported work opportunities, not an exact task, answer, or tool sequence.
The registry is finite:
- audit_correct: inspect discrepancies against authoritative evidence and correct supported errors.
  Positive: compare invoice lines with receipts and correct mismatches. Negative: create an unrelated invoice.
- retrieve_explain: reconcile public sources to establish a finding. For a read-only goal,
  writes are not required. Request derived identifiers, counts with units or currency amounts
  the user needs. For action workflows, support recording the finding in structured fields.
  Negative: merely copy one visible field or invent an unrelated write.
- conditional_decision: choose different handling based on public rules and concrete facts.
  Positive: determine which claims qualify using policy thresholds and shipment evidence.
  Negative: apply the same action to every record without evaluating a condition.
- plan_schedule: construct a feasible plan or schedule under explicit constraints.
  Positive: schedule service visits against staff availability and equipment windows.
  Negative: report an existing appointment timestamp without planning.
- create_build: produce a new supported artifact or configuration from source requirements.
  Positive: build a purchase order from an approved request and supplier catalog.
  Negative: rename an existing record without creating the requested artifact.
"""
