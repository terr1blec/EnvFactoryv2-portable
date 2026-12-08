"""Prompts for the ScenGen pipeline."""

# =============================================================================
# Plan Agent
# =============================================================================

PLAN_AGENT_PROMPT = """# Role
Design one coherent lifecycle from the supplied environment capabilities. Define the user
context and the external facts that enter over time. Do not prescribe solver plans,
computed answers or success criteria; authentic incoming user input may state business needs.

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
- The host's family/archetype/presentation target is soft selection guidance, not a quota,
  acceptance gate or measured difficulty. Use recent selected goals and evidenced residual decisions
  to vary supported decision topology: coupled scheduling, conditional allocation, evidence-changing
  recovery, or body/version/lineage reasoning, as well as honest routine work. Different business
  names, formats or more rows do not make a new topology; qualification does not prove diversity.
  Prefer a supported underrepresented structure, but never force a family or add artificial ambiguity.
  Keep the hint out of plan JSON; presentation does not change world facts or user authority.
  `eligible`, `excluded` and `unknown` describe candidate capabilities, not an observed problem:
  never promote unknown or a suggestive tool name to supported diagnosis, authority or allocation.
  The `target_pool` is generation intent only. Standard RL preserves useful routine work and
  learnable partial progress; Hard-Teacher prefers supported consequential choices, not more rows,
  calls, checks or tokens. A routine fallback is honest and does not grant a missing capability.
  `check_semantics_focus` asks for a meaningful business relation when naturally applicable; it
  is advisory, not a minimum check count or mandatory dimension. Its recent coverage is
  Review-reported, not independently proven. Never add an optimization objective the user did not ask for.
- Supported work families (choose by the decisions and outcomes the tools actually support):
  {task_families}
- Situation archetypes (rotate away from repetitive "incoming email/wire arrived this morning" plots):
  {situation_archetypes}
- Request presentations available downstream (fit the persona/channel, not a rigid template):
  {request_styles}
- Capability honesty: before freezing new `public_input`, align EVERY mandatory duty with the
  CURRENT phase's active capabilities, not merely a later environment or private situation:
  - Recipient delivery needs an active recipient endpoint and a public route to its receipt/ingestion;
    a producer key, exported file or stored answer is not communication or recipient receipt.
  - Source truth needs a publicly reachable complete body or an authoritative determination sufficient
    for the requested work, with matching subject/version and authority. Changed text, metadata,
    digests or filenames alone do not establish content truth or uploaded bytes. Preserve essential
    recipes, policies and observations; categorical fields cannot replace omitted certificate details.
  - Timing needs a public controlling deadline jointly feasible with lawful action/release windows
    at the phase clock. A declared timestamp is not actual action time; a recorded attestation cannot
    prove an unobserved physical act. Do not invent arrival, inspection or approval evidence.
  Redesign unsupported NEW openings upstream before freezing, within supplied capabilities; never
  silently narrow an already-frozen request or invent evidence to make it pass. Preserve separate
  recording/notification duties even when safe refusal is appropriate. Final replies and clarification
  conversations are not graded: do not author required response-only deliverables such as "tell me
  which" or "send back the reference". Incidental courtesy is not an extra obligation.

# Planning Rules
1. Write a short scenario background around one business thread, without prescribing a user task.
   Keep the persona's authority within its actual operator role; another office's system can
   supply context or a handoff without granting this persona permission to operate it.
{phase_rule}
3. Every phase has one external `event` that is already true when that phase begins. Vary the
   trigger to match the requested `archetype` — do NOT repeat "At HH:MM Person X emailed/posted
   Document Y" across lifecycles. Good triggers include: a scheduled exception/audit sweep surfacing
   mismatches, a capacity/resource crunch or equipment red-tag forcing re-allocation, a batch of
   competing applications/claims waiting for policy triage, a newly discovered metric or compliance
   anomaly, a policy threshold update affecting open records, or a cross-desk handoff. Seed/Advance
   materializes a persisted event only at its permitted owner. For an incoming message,
   document or wire that is supplied by the user rather than stored in an environment, put its
   COMPLETE literal text in `public_input`, including all necessary values. The host delivers
   it in the next public request; Advance does not process it or edit existing records.
   Leave `public_input` empty for a persisted world event. Never use the input channel to
   pretend an inaccessible approval, stored record or completed action exists.
4. Every phase also has a private `situation`: your account of the world at that moment, which
   Seed or Advance materializes and task design builds on. The solver never sees it.
   - For persisted events, state which owner records changed and which work remains undone.
     For public-input events, describe the world BEFORE processing that input; an organizer's
     changed headcount/contact is a new request, not an already-corrected or rebooked reservation.
     Do not assume an earlier request is still pending or already confirmed. Discover the actual
     result later and leave cancellation/rebooking, allocation and other user work to the solver.
   - Include the concrete facts needed for the work. Where supported, use consequential alternatives:
     competing schedules/resources, conditional allocation, conflicting sources resolved by a public
     authority rule, or recovery changed by new evidence. Materialize their real constraints and
     discriminants, not mandatory candidate counts or treatment classes. Honest routine transformation
     or execution is also useful, regardless of the family hint. Use structured facts (keys, statuses,
     amounts, dates), not prose-only contradictions. Revision metadata is not visual editing.
   - In the existing situation rationale, distinguish user-supplied answers, publicly discoverable
     facts, native-tool computations and any residual agent choice. Existing public records and
     authoritative external/user observations supply current facts; future actions must be reachable
     and private plans are neither evidence nor extra solver scope. Preserve expert observations,
     diagnoses, measurements and preferences when they are the actual input, but do not give away
     a solver-derivable choice by pasting the winner into catalog comments or the event.
     Describe each residual choice once: feasible alternatives and the public discriminant left for
     the solver. Several mappings or lookup/update/preserve steps can implement ONE decision; tool
     computations and user-supplied answers are not extra choices. Zero residual choices is valid.
     Do not hide essential facts, source bodies or rules, add chores, or harden tasks to inflate difficulty.
     A real alternative differs on a consequential public attribute, not just its ID or spelling.
     For coupling, explain how choosing for one subject changes another subject's feasible options
     (shared capacity, time overlap, version compatibility or a live obligation); independent repeated
     actions are not coupling. For heterogeneous triage, materialize attributes on different sides of
     an applicable public rule, not arbitrary status labels. For authority/lineage, preserve the actual
     source body, effective scope and predecessor relation; newest timestamp alone is not authority.
   - Ground every complication in the supplied tool capabilities and describe it in business
     terms without record ids. Do not invent an implausible defect or merely restate the event.
   - Plant a correctable discrepancy only in fields/lifecycle states with a supported repair or
     replacement route in the CURRENT phase. A writable amount does not make a pinned fleet/order
     identity editable. Check the tools' guards before freezing a request to correct every error;
     do not defer a required owner to a later phase or privately exempt an irreparable member.
5. Choose the environment subset the situation genuinely needs. When the ecosystem has 2 or more
   complementary members with a documented handoff or shared workflow, prefer using 2-3 environments
   for a genuine cross-system read/decision/handoff rather than collapsing every lifecycle into a
   single isolated desk. Single-environment phases remain valid for focused single-desk problems;
   do not pad with unused background systems.
   - In `situation`, explain each core system's concrete contribution and the public information
     handoff or coordinated action that makes it relevant. Use a coupled cross-system write
     dependency only when the business thread requires one (for example, an export linked to
     a downstream receipt by public business keys and values). Read-only evidence is enough
     when that is the system's actual contribution; do not manufacture a second write.
     Mere background membership or a redundant lookup is not a contribution.
     Ground handoffs in supported tools and records; never invent integration or authority.
     An import tool does not expose its source. Include a permitted producer read/export route
     or a complete legitimate external wire supplied publicly to the user task. Do not rewrite
     an immutable receiver snapshot to impersonate its producer's corrected version.
   - For later phases, the external fact must create real supported follow-up work. Any state
     change it makes must fit the existing environments' later-event change scope (or a newly
     added environment). Public input must supply genuinely new information, not a time-only
     no-op; it may create new work without changing stored state. Never assume a prior action.
     At materialization, use actual publicly readable commitments, never a planned success story.
     New evidence should change a real decision where supported: which commitment stays valid,
     which must be withdrawn/replaced, or how a changed resource affects the remaining feasible plan.
     Preserve still-valid obligations. A confirmation-only epilogue is not real replanning, and a
     new phase never resets existing history. Public-input events retain their deterministic bypass;
     neither Seed nor Advance may process the incoming request on the solver's behalf.
   - `envs` is the cumulative available set, not a requirement to repeat work in every old system.
     Each later phase retains every earlier environment and may add zero or one new environment
     when its new event needs that capability. Do not add systems merely to make adjacent lists differ.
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
   Verify both permitted paths and keyed-upsert declarations before planning a producer correction
   or new receipt. If neither a permitted producer route nor a legitimate external input works,
   use the existing environment-entry mechanism when supported, or redesign/reject the phase.
   If the target environment has no later-event write scope but the next change is an incoming
   user request, use `public_input` instead of requesting privileged database edits. Include
   exact source data rather than saying an unseen email or phone number exists. Never widen
   permissions or pre-complete the requested correction to make the boundary possible.
   A citation must entail the rule at issue: a receipt-temperature limit is not a sustained-transit
   policy. Supply the actual policy or preserve the expert's determination; never invent authority.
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
   unchanged. Vary the kind of work purposefully when the business thread supports it; phases
   need not become monotonically harder. Avoid renamed copies, artificial escalation, or
   unrelated news added just to fill the phase cap."""

PLAN_PHASE_SCHEMA_SINGLE = """[{{"at": "2026-08-04T13:00:00Z",
  "event": "An external fact that creates useful work without performing it.",
  "situation": "Records already updated, work still undone, and how the core systems contribute and hand off public information.",
  "public_input": "",
  "envs": {opening_envs}}}]"""

PLAN_PHASE_SCHEMA_SCOPED = """[{{"at": "2026-08-04T13:00:00Z",
  "event": "An external fact that creates useful work without performing it.",
  "situation": "Records already updated, work still undone, and how the core systems contribute and hand off public information.",
  "public_input": "",
  "envs": {opening_envs}}},
 {{"at": "2026-08-06T13:00:00Z",
  "event": "A new external fact following the prior completed turn.",
  "situation": "What this new fact changed, the different operational focus, and why an optional new system is needed.",
  "public_input": "",
  "envs": {later_envs}}}]"""

PLAN_AGENT_USER_PROMPT = """# Environment Capability
{sketches}

# Public Tool Capabilities
{capabilities}

# Advisory coverage target
{quality_target}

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
   record must contain all of its fields. Preserve required fixed reference-catalog keys, not
   every business row from a default example. Declared keyed business collections need only
   lifecycle-relevant records and their genuine reference dependencies. Do not invent hundreds
   of placeholder history rows to match an unused summary count; never drop required evidence.
   Write each field under its Python attribute name, even when it declares an `alias`.
2. Size the world to the situation's work. Include the persona, current phase event, affected
   records and necessary reference data. Materialize supported alternatives and public discriminants
   for scheduling, allocation, source/lineage reasoning or evidence-changing recovery where the plan
   needs them, without candidate-count quotas or mandatory treatment classes. Keep routine work compact;
   zero residual choices is valid. Multiple lookup/update/preserve steps for one decision are not extra
   choices. Preserve essential source bodies, rules and observations; never hide facts, add distractors
   or harden tasks to simulate difficulty. Include settled history only where comparisons or lifecycle
   prerequisites need it; unrelated collections may be empty.
   You may also plant 1-2 tightly related adjacent open records or downstream pending handoffs
   on the SAME business thread when naturally supported, tagged in `<manifest>` with their
   structured join keys and paths. Do not add unrelated work, automatic difficulty padding,
   or work that belongs to a later event.
   For a coupled problem, one subject's selection must consume or constrain a shared resource,
   time window or compatible version needed by another; unrelated per-row choices are not coupling.
   For heterogeneous cases, seed real public attributes that justify different lawful treatments.
   For authority/lineage work, preserve full source content, effective scope and actual predecessor
   links; conflicting labels or a newer timestamp alone do not establish a governing source.
   Include plausible unchosen options with useful discriminants, not decoy duplicates. Preserve a
   feasible authorized solution; no number of records, calls or checks is a minimum or a Hard label.
3. Materialize the current phase event and situation exactly: every complication it states
   (a stale or conflicting source, a tight limit, a prerequisite, a disputed fact) exists as
   concrete field values the public tools can reach, and the work it says remains undone stays
   unfinished. Reference or configuration rows a tool requires for that work (a supported pair,
   type or code) exist. Do not materialize a later phase event.
   Private plan prose and future records do not establish current evidence. Materialize required
   source identities, authority versions and release lineage at their owners. Content-dependent work
   needs a publicly reachable complete body or sufficient authoritative determination, not just a title,
   preview or digest. Bind complete UTF-8 bodies to exact byte sizes/digests using the calculators.
   A complete attributed external input is valid only through the supported public route; never invent
   missing authority, delivery evidence or a completed physical act. Mandatory delivery requires the
   active recipient endpoint and supported receipt/ingestion route, not only a producer reference.
   Public deadlines and lawful action/release windows must be jointly feasible at Phase Time; declared
   timestamps cannot substitute for actual action time. Source versions must satisfy public validity
   rules. Do not rewrite frozen public input or pre-complete solver work to repair an unsupported plan.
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
5. Promised records must be discoverable through the supplied public tools without hidden ids.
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
is dropped. The manifest stays private to the task author and cannot authorize a rule or replace
public evidence. When complications all lie in existing lifecycle state, the manifest may be [].

When the host enables problem witness, a manifest item may additionally carry `problem_witness`:
{"claim": "public source values that make the remaining choice consequential",
 "paths": ["/ExactEnvironmentName/records/key/capacity"],
 "problem_witness": {"facts": [{"path": "/ExactEnvironmentName/records/key/capacity", "value": 3,
   "public_read": {"calls": [{"tool": "exact_public_tool_name", "arguments": {}}],
                   "result_path": "/records/key/capacity"}}],
   "public_rule": "Where the public governing rule can be read; this text is an unverified claim."}}
Use at most four witness-bearing claims, eight facts and eight read calls in total. These are upper
bounds, never minimums. Facts cite exact materialized values; include the relevant alternatives,
shared constraint, discriminant or public rule where present. Calls form a concrete read-only public
discovery trace, not a solver plan: later arguments must come from earlier public results, declared
schema enum/default values, or literal public input. Do not guess a private record key into a getter.
No writes, authorization escalation, clock changes or private helpers are allowed. Use only the
supplied public tools. Unknown read-only behavior is unresolved and cannot be called host-verified.
The host checks cited paths, values and supported isolated public readback; it does NOT prove the
claim's meaning, public rule authority, joint feasibility, residual choices or measured difficulty.
Missing legacy witnesses remain unknown. Raw keys/values stay private; downstream task authors must
rediscover every needed fact publicly and cannot copy this receipt as new user authorization.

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

# Literal input delivered to the next user task (do not perform its requested work)
{public_input}

This input is not a claim that database records already changed. Initialize only the
environment's needed baseline facts; do not turn the requested correction into a completed outcome.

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

# Advisory structure target (not a difficulty verdict or user authority)
{quality_target}

# Optional private problem witness
{problem_witness}

# Bounded pre-freeze problem feedback
{problem_feedback}
"""
