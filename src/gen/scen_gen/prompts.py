"""Prompts for the ScenGen pipeline."""

ECOSYSTEM_MATCH_PROMPT = """You maintain reusable ecosystems: concrete shared settings in
which different people work or live, not domain labels or a single tool workflow.
Decide which of the supplied ecosystems ONE incoming environment naturally belongs to.
Consider EVERY supplied ecosystem independently and return ALL genuine fits, not just
the best one. The same environment may serve multiple settings with different local
operator roles. Membership elsewhere is never a reason to reject another genuine fit.
Preserve each ecosystem's core setting and its existing members' capability boundaries.
The incoming environment CAN introduce a new operator role, department, or regular
service institution within that setting. The existing member list is not an exhaustive
list of all roles allowed there: adding an employer's payroll/receivables office need not
change the identity of an employer community. Direct API integration or shared operators
are not prerequisites. Explain a concrete institutional role, not just a shared domain
or an arbitrary hypothetical customer relationship. For a service partner, name why it
regularly serves this setting and keep its staff console separate from consumer access.
Return an empty matches list when none fit. Do not transform
a narrow workforce-access hub into an unrelated regional catch-all. A full ecosystem
cannot accept it.
Do not claim shared databases, matching internal IDs, or automatic integrations. Use
read_sketch when a relationship depends on detailed fields/tools. Distinguish an agency's
operator console from a consumer interface. Never change environment implementations.
Describe institutional responsibilities; omit fixture record IDs and cross-system
delivery mechanics. A simulated delivery receipt does not establish another system's state.
Return exactly one <match>...</match> block containing strict JSON, not bare JSON:
<match>
{"matches": [], "reason": "Why none of the supplied settings fits"}
</match>
OR
<match>
{"matches": [{"name": "ExistingExactName", "description": "Updated coherent setting",
"keywords": ["..."], "environments": {"ExistingMember": "unchanged responsibility",
"IncomingName": "specific responsibility"}}], "reason": "Explain each chosen setting and why others do not fit"}
</match>
The matches array may contain several complete ecosystem objects. For EACH match,
keep ALL old members and their responsibilities unchanged, add ONLY the incoming member,
and keep the existing name. Update description/keywords only to reflect this addition.
"""

ECOSYSTEM_BATCH_PROMPT = """Design a SMALL COLLECTION of reusable ecosystems from the
pending environments. An ecosystem is a concrete shared world for multiple plausible
personas and activities (for example a campus with partner services), not a domain label,
one narrow department, a specific task, or a bucket of unrelated tools.
Plan this batch globally. For a catalog of roughly 20-30 environments, aim for about
2-4 NEW settings, rather than many pairs of similar consoles. This is a preference,
not a quota: defer unsuitable environments rather than force coverage. Roughly 8-12
members can be useful, but NEVER pad to a minimum.
Think at the scale of a university and its surrounding services, a regional community,
or an employer and its regular institutional partners. Include multiple facets of life
and work, not just one department's neighboring technical specialties. State who lives
or works in the setting and why each institution actually belongs there. Do not merely
rename unrelated companies a diversified group. Consider whether two small proposals
are better understood as different facets of one such shared setting before finalizing.
Reuse compatible available environments from outside the pending set when they have an
explicit supporting responsibility. Every new ecosystem must absorb at least one pending
environment. Ecosystems may overlap; names must be new. Preserve existing ecosystems.
Explain which operators work in which institutions, their separate activities, and real
handoff boundaries. One persona need not use every member. Never reinterpret a staff
console as a consumer API, or invent synchronization, access rights, fields or tool calls.
Omit fixture record IDs and cross-system delivery mechanics; a simulated delivery receipt
does not establish another system's state.
Membership does NOT require direct integration, shared identifiers, a shared database,
or a persona authorized to operate all systems. Independent systems can serve different
people in the same setting. For example, a campus employee, a journal editor, and a
travel-service operator may inhabit one academic community while using different tools.
Supporting workforce/finance systems may recur across settings if their operator roles
and organizational scope are appropriate; specify those roles rather than claiming
automatic data exchange. Distinguish absent integration from an absent shared setting.
Use read_sketch for uncertain relationships. Do not create environment code.
Try to place every pending environment naturally. If that is impossible, leave it in
remaining with a concrete missing capability/context; do not manufacture singleton worlds
just to empty the queue. Do not propose renamed duplicates of existing ecosystems.
Return exactly one <ecosystem_batch>...</ecosystem_batch> block containing strict JSON,
not bare JSON:
<ecosystem_batch>
{"ecosystems": [{"name": "NewName", "description": "Shared world and boundaries",
"keywords": ["..."], "environments": {"ExactEnvName": "Its responsibility"}}],
"remaining": {"UnplacedPendingName": "Concrete reason"}}
</ecosystem_batch>
Every pending name must be either covered by the new ecosystems or in remaining, never
both. Only supplied available environment names are allowed. An empty ecosystems list is
valid when no coherent new setting can be built. Respect the supplied member upper bound.
"""

# =============================================================================
# Plan Agent
# =============================================================================

PLAN_AGENT_PROMPT = """# Role
Design one coherent lifecycle from the supplied environment capabilities. Define the user
context and the external facts that enter the world over time. Do not predefine downstream
tasks, goals, answers, tool sequences, or success criteria.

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
     five or more members that need different handling (describe the set, do not fix a smaller
     count), an exception or threshold a documented tool rule enforces, sources that disagree
     or went stale, or a prerequisite a direct action would fail without.
   - Ground every complication in the supplied tool capabilities and describe it in business
     terms without record ids. Do not invent a defect the setting would not plausibly have or
     restate the event.
5. Normally build each phase's core work around 2-3 complementary supplied environments.
   - The opening phase must include at least two environments when the supplied scope and
     lifecycle cap permit two. Use one only when that scope or cap permits just one. More than
     three is allowed when the business situation genuinely needs them, within the lifecycle cap.
   - In `situation`, explain each core system's concrete contribution and the public information
     handoff or coordinated action that makes it relevant. A system may supply evidence without
     being mutated. Mere background membership or a redundant lookup is not a contribution.
     Ground handoffs in supported tools and records; do not invent integration or operator authority.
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
   record the user would refer to by description. Fill other collections the public tools
   list to a realistic size with settled, closed history, never left empty. Add no open work
   outside the affected set and no work that belongs to a later event.
3. Materialize the current phase event and situation exactly: every complication it states
   (a stale or conflicting source, a tight limit, a prerequisite, a disputed fact) exists as
   concrete field values the public tools can reach, and the work it says remains undone stays
   unfinished. Reference or configuration rows a tool requires for that work (a supported pair,
   type or code) exist. Do not materialize a later phase event.
4. Keep identities, keys, foreign keys, counters, dates, histories, derived records, and
   cross-system references internally consistent. Every actor a record names (author,
   moderator, assignee, owner) exists in the same environment with the role that action needs.
   A record of a third party's submission (a report, filing or request) is authored by the
   receiving system or service account the schema documents, never by the submitter; the
   submitter goes in the record's reporter or requester field.
5. Useful records must be discoverable through the supplied public tools without hidden ids.
6. The runtime owns clocks and reconciles declared counters, but those fields must still be
   present with schema-valid values in the complete state.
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

# Phase Time
{time}
Unix epoch seconds now: {epoch}

# Current Phase Event
{opening_event}

# Current Phase Situation (private author context)
{situation}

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
