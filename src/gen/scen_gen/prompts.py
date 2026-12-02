"""Prompts for the ScenGen pipeline."""

# =============================================================================
# Plan Agent
# =============================================================================

PLAN_HARD_MODE_ADDENDUM = """

# Hard opening
Ground at least three interacting complications in the actual public tool capabilities:
plant an authority conflict (a stale version, draft or overridden rule competing with the
authoritative one); at least eight candidates split among three distinct handling branches
with explicit numeric or date boundaries; and a cross-system exclusion. Some candidates
that look eligible in one system must be rerouted or left untouched because another system
documents a hold, expiry, settlement or dependency. Touching an excluded record breaks a
prohibition. Choose branches that make sense together in this workflow, not unrelated puzzles.
When two or more active environments expose writable public tools, couple the workflow so it
requires state mutations in at least two environments, joined by business keys. If only one
environment is writable, build a sequential chain of at least five substantive writes across
at least two distinct write tools, not repetitive deletes. Plant a cross-record decision no
single list-tool filter can isolate: for example, reconcile effective rates across dates or
split or hold work when a cumulative total crosses a policy cap.
"""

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

# Planning Rules
1. Write a short scenario background around one business thread, without prescribing a user task.
   Keep the persona's authority within its actual operator role; another office's system can
   supply context or a handoff without granting this persona permission to operate it.
{phase_rule}
3. Every phase has one external `event` that is already true when that phase begins: a fact
   that arrived or was announced. The first event is materialized by Seed; later events are
   materialized at their scheduled time. An approval, incoming document or announced change is
   not itself its downstream processing. The event never performs or names the user's task.
4. Every phase also has a private `situation`: your account of the world at that moment, which
   Seed or Advance materializes and task design builds on. The solver never sees it.
   - State which internal records the event already updated and which follow-up work remains
     undone. Work described as already posted is complete and cannot be the next task.
   - Give the realistic complications that make the remaining work require judgment: a set of
     five or more members that fall into at least two distinct decision branches requiring
     different handling (describe the set, do not fix a smaller count), an exception or threshold
     a documented tool rule enforces, sources that disagree or went stale, or a prerequisite a
     direct action would fail without. Express complications in concrete structured facts (join
     keys, statuses, amounts, dates, thresholds), never prose-only contradictions.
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
   - For later phases, ensure the event introduces genuinely new writable state changes within
     the existing environments' later-event change scope (or in a newly added environment) so
     Advance creates real follow-up work rather than a no-op boundary.
   - `envs` is the cumulative available set, not a requirement to repeat work in every old system.
     Each later phase retains every earlier environment and may add zero or one new environment
     when its new event needs that capability. Do not add systems merely to make adjacent lists differ.
     Later phases still normally focus on 2-3 systems, even if their cumulative set is larger.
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
  "situation": "What this new fact changed, the different operational focus, and why an optional new system is needed.",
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
Construct complete database states for environments entering a lifecycle. You have no tools,
do not describe edits, and do not preserve or patch a default fixture.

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
5. Useful records must be discoverable through the supplied public tools without hidden ids.
6. The runtime owns clocks and reconciles declared counters, but those fields must still be
   present with schema-valid values in the complete state. Phase Time is the current
   instant; ecosystem activity dates and schema defaults do not override it.
7. The host enforces the listed authoring invariants: satisfy their arithmetic exactly (sums,
   rates, per-unit schedules), choosing base amounts that make every derived value exact rather
   than rounded, and reuse the listed reference keys instead of inventing others.
   Convert dates to numeric timestamps from the given Unix epoch (N days = N*86400 seconds):
   a deadline still open lies after it, closed history before it.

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
make a claim true. The host reads each cited path from your state and shows the task author
"claim - path = value", so a claim must match the values. A claim whose `paths` entry does not
resolve, or whose `absent` record exists, is dropped. The manifest stays private to the task
author. When the situation's complications all lie in existing lifecycle state, the manifest may be [].

The seed object must contain exactly the environments requested by the host. Emit no tool
calls, wrapper fields, commentary, or tags besides `<seed>`, `<manifest>` and, when correcting, `<fix>`.

# Corrections
When the host rejects a seed that parsed, do not resend it. Reply with only edits to your last `<seed>`:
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
- retrieve_explain: retrieve and synthesize evidence to explain a finding; writes are not required.
  Positive: explain a shipment delay using dispatch and incident records. Negative: merely copy one visible field.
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
