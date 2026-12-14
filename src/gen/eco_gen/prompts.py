"""Ecosystem design and membership prompts."""

SETTING_RULES = """An ecosystem is a concrete shared setting for plausible people and
activities: an employer with regular partner institutions, a campus, or a community.
Explain why each institution belongs and which operators use its systems. Preserve
the boundaries of supplied capabilities. Membership does not imply a shared database,
automatic integration, identical internal IDs, or access to every system by one persona.
Do not reinterpret staff consoles as consumer APIs. Omit fixture inventories and task
solutions. Honor ecosystem guidance when supplied. Never generate code here.

For new names, first choose a natural name people would actually use for the setting
or member institution/system, then write it in PascalCase. Prefer one or two meaningful
words; a familiar longer phrase is fine. For example, CedarFair, FairOffice and
AuctionHouse read naturally. Do not mechanically stack place, industry, workflow and
generic suffixes into names like CedarCountyLivestockShowcase or RegionalLivestockAuctionOperations.
Members need not repeat the ecosystem's place or brand prefix. Add a meaningful qualifier
only when needed to distinguish a name; do not invent awkward compounds or opaque
abbreviations to make it short. Put detailed scope in the description and responsibilities.
Keep supplied and existing names exactly. Give a concise description of the setting,
operators and connecting activity; put each member's specific responsibility in
environments rather than repeating the member list or generic simulation rules."""

ECOSYSTEM_MATCH_PROMPT = SETTING_RULES + """
Decide which existing ecosystems ONE incoming environment naturally belongs to.
Consider each independently and return all genuine fits; an environment may belong
to several settings. Return no matches if none fit. A new department or operator role
is allowed when it preserves the core setting; a shared domain alone is insufficient.
Use read_sketch to inspect uncertain capability relationships.
Each match must retain its exact name, every old member and responsibility unchanged,
and preserve supplied facts and initial_time unchanged. Add only the incoming environment. Respect the member cap. Update description and
keywords only to explain the addition.
Return exactly one strict JSON block:
<match>
{"matches": [{"name": "ExistingName", "description": "Concrete setting",
"keywords": ["..."], "environments": {"OldMember": "unchanged role",
"IncomingName": "specific responsibility"}}], "reason": "Why each matches, or why none fit"}
</match>
"""

ECOSYSTEM_DESIGN_PROMPT = """Design one coherent ecosystem. Start with an operator's goal. Write the English
Markdown collaboration guide in the workflow field first, following the supplied template.
Describe an actual sequence of work across the named members: who owns the upstream
fact, how an operator obtains it, what the next member can do with it, and where the
effect can be observed. Give a consequential alternate outcome when the business has one.
Use the exact member names in the guide. Include only relationships needed for the work.
An operator may read a public result and translate field names, pick out a value or convert
documented units. Identity, authorization, units and decision ownership must stay clear.
Anchor the main workflow around one concrete opening case in workflow and facts—naming the primary
client, member, site or record, core date window, and any shared domain categories or code sets
that multiple members rely on—so independently built members align their opening worlds on the
same case. Members design their own tools and internal models. Leave tool signatures, JSON
payloads, exact argument names, internal ID formats and executable tests to the implementation.
Use the template's structure, replacing its example with the requested setting.

Respect the requested name, member cap and available capabilities. For a new ecosystem, typically design 5 to 7 core systems with substantial responsibilities rather than splitting single tables into many tiny services. Select a distinct
setting unless requested otherwise. Reuse an admitted member only if its existing
public tools and opening state fit. Keep shared facts concise (place, time zone,
dates and currency where relevant) and give a single timezone-aware initial_time.
Use read_sketch to check existing systems and web research selectively. Specify each
member's operator and independent responsibility. Optional research_guidance maps a
member to concrete research questions or sources. For an extension, retain the saved
members, responsibilities, opening facts and time. Keep the existing workflow intact;
when a useful new member fits, append how it cooperates. Otherwise return the saved design.

Return one <ecosystem> block containing a JSON object (escape Markdown newlines for JSON):
{"workflow": "...completed English Markdown...", "name": "RequestedName",
"description": "Setting and operators", "facts": "Shared opening facts",
"initial_time": "2026-07-20T14:00:00Z", "keywords": ["..."],
"environments": {"MemberName": "Operator and responsibility"}}
Do not return handoffs or acceptance_cases. The Markdown is the only cooperation guide.
"""

# 已保存的精确契约仍按原格式扩展，避免改变历史生态的验收语义。
LEGACY_EXTENSION_PROMPT = """
Assess the supplied saved ecosystem for missing systems
needed to close its actual business workflows. You MAY propose additional environments;
adding any is not required. If no useful compatible addition fits, return the supplied
ecosystem unchanged. Preserve its exact name, every existing member and responsibility,
initial_time, and every existing handoff unchanged and in order. Preserve its full facts
verbatim; additional facts may only be appended after a blank line, without contradicting
existing facts, opening records or admitted contracts. Update description and keywords
only to explain additions. Connect each added member to the existing workflow through
declared handoffs, possibly via other additions; do not add peripheral systems or return
edges just for symmetry. Existing members will be reused without code changes: any new
handoff involving an admitted member must use its already supported public tools,
wire format and payload_path. Inspect its sketch before proposing that handoff. If
closing a gap requires changing an existing implementation or fixed contract, leave
that addition out. Reuse compatible available capabilities or propose new names for
missing ones. For a legacy ecosystem without initial_time, choose a common opening
instant only if its existing member defaults support it. Never relocate existing members.
The supplied admitted-member evidence fixes their actual public schemas, reference IDs,
enum/range/null meanings and default opening records even when the old brief lacks facts.
Include every key in the actual producing response, including status; do not infer a
smaller wire from input parameters or a capability outline. Source-bound audit examples
are later workflows, not default records. Only the supplied default_world establishes
which existing records have already been created or sent at the opening.
Public schemas and audit events use prefixed tool names; handoff produce_tool and
receive_tool use the member's local tool name with that lowercase environment prefix removed.
Give `facts`, concise shared facts: the place, its IANA time zone, the dates or season
of the shared activity, the currency, and a common institution identifier when the
member workflows rely on one.
For each handoff, add one `handoffs` entry naming producer, recipient, produce_tool,
receive_tool, payload_path and ONE literal wire example with every key and
actual values appropriate to the setting (for example, member M-0142, delivery
SAP-2026-0001, 41.5 gal). payload_path is [] when the producer returns the wire directly,
otherwise the object keys locating it in a native response envelope. The recipient
accepts the payload as its tool arguments, for later producer records too; acknowledging
one preloaded record is not a receiving path. Routing hints and local audit detail stay
outside the wire; no member may add wire fields. Choose a system with a plausible native
receiving operation, not an invented vendor endpoint; a reused member must already
support the format and receiving tool, otherwise propose a new member.
Give each new handoff a short `rules` string: which party supplies each consequential value,
the receiving prerequisites, what is updated and how the receiver publicly reads it back.
Specify the result of the important alternate branch (partial fulfillment, amendment,
cancellation or refusal, as appropriate). Check each resulting status and block reason against shared invariants.
If a successful lookup can return no matches without issuing anything, set `no_transfer` to that
exact literal response, with null at the nested payload_path. Both the empty result and its lack of
writes are part of the interface. All other successes must return the agreed wire.
On every new handoff declare duplicate as {"mode":"reject"} for native duplicate refusal, or
{"mode":"return_existing","receipt_path":["receipt_id"]} for idempotent success. Use the actual stable
identifier path returned by both calls and exposed with the original wire by a public reader.
Both modes leave state unchanged on an exact repeat. Keep rules, opening facts and cases consistent.
Put ordering, clock and identity rules shared by several edges in facts; each edge's rules describe its own exceptions.
Extend the saved `acceptance_cases` with a real transfer and recipient readback on a new handoff. Each starts independently from the shared opening facts.
If superseded records stay publishable, include a lagging receiver that must apply two real revisions in order.
Use the shortest public call sequence that exercises each business outcome, including its
prerequisites and readback. State required opening records in facts. Specify public input names and returned
fields for setup and read tools that the independently built members must provide.
Calls use lowercase member prefixes and exact tool names. Forward the producer's wire
directly as the receiver's entire arguments using {"$result":0,"path":[]} (zero-based
earlier call index and the actual payload_path). Query the recipient afterward and assert
its business value. Example case format (illustrative names, amounts and opening):
{"id":"partial","calls":[{"tool":"paydesk_post","arguments":{"id":"B1","amount":240}},
{"tool":"bills_receive","arguments":{"$result":0,"path":["wire"]}},
{"tool":"bills_get","arguments":{"id":"B1"}}],
"assertions":[{"target":"result","call":2,"path":["balance"],"equals":620}]}.
Use distinct case IDs. If cancellation is final per ID and a replacement can also close, extend that branch:
once both have closed, redeliver the original active wire and query the recipient to confirm both IDs stay closed.
Preserve saved cases when extending an ecosystem and add a case exercising the new interface.
For a wire carrying an explicitly irreversible lifecycle transition, declare terminal_replay on that handoff:
{"field":"status","value":"closed","read_tool":"get_menu","read_args":{"shop_id":"shop_id"},
"read_path":["shop","status"]}. Choose the actual terminal value and read-only recipient endpoint.
read_args maps its argument names to wire fields that identify the same record across revisions.
Omit this rule for reversible states and event feeds without such a transition.
Choose a minimal coherent opening while preserving required workflows, explicit user
requirements and existing admitted-member facts. State in facts which records exist
at initial_time, their holders, and whether each handoff is unsent, sent/unprocessed,
or processed. For every opening record already shared between members, define its
complete wire values once for its business ID and version where applicable; every
holder preserves those values, though local database IDs may differ. Unsent records
remain with their owner. Later wire examples do not establish opening records or
completed events. Static reference catalogs and legitimate local opening records,
source prerequisites or unfinished drafts may exist; other future operational records
arise through normal public creation. Future schedules and expiry dates may exist
without their events having occurred.
Define each business rule once. Use facts for opening data and invariants shared across handoffs.
In each handoff's rules, state its prerequisites and public readback. Where several events share
one versioned wire, give each event's allowed field changes and the values it must carry forward.
This lets the receiver check whether a revision skipped a required event. Apply this split to:
- Units, enum scope and null meaning of each wire field across all supported statuses,
  not just the literal example (e.g. an arrival observation may be null before delivery);
  date-time fields denote timezone-aware instants, allowing equivalent offset spelling
  on readback when declared as `format: date-time`; IDs and ordinary strings remain exact.
  Date windows such as a season
  or deadline are evaluated in the facts' time zone.
- Correction: choose the business's actual amendment, replacement or withdrawal model. Add shared
  revisions when a published record's later replacement matters to a peer. For a versioned wire, define what
  identifies the business object and version, what a predecessor names, which corrections
  change that identity, and how currentness is ordered. Preserve event time when correcting
  a measurement; repairing a wrong event time, subject or location must preserve the audit
  trail and retire the old contribution. Never require sending known-wrong unsent data.
- Authority: distinguish a response's version from the upstream object/version it
  authorizes. State the receiver's local prerequisites and what transfer or physical event
  changes ownership/custody. Peer prerequisites must use actually received records; ongoing
  peer-currentness and promised post-send corrections need a native update handoff.
  Otherwise scope corrections to unsent drafts or a grounded terminal outcome. A local
  change never silently updates a peer, and approval is not physical completion.
  When approval requires evidence, use an existing case to try approval before receipt and again
  after receipt on the same subject. State how later terms change an existing approval. For approvals bound to several
  identifiers, specify the full matching key even when another approval shares one field.
- Shared reference records: when the receiver validates a code against a closed local
  catalogue, list the allowed IDs and display names once for both members. Every code the
  sender can publish must be receivable. Mutable business records use native create/receive.
Each emitted wire must be receivable. Distinguish a requested preference from a commitment.
Agree on the source of event times, so an allowed correction preserves the next delivery.
Match ranges and units through the next action, including zero when charges must be positive.
Label explicit user requirements and existing admitted-member contracts as fixed. Other
model-proposed facts and example values are provisional: Research checks their
feasibility. Prefer an unfinished opening handoff over a future approval whose
prerequisites are not established. Keep related examples feasible. Uninstantiated
model-proposed operational IDs, quantities and event times in future examples are
illustrative unless fixed by user requirements, admitted contracts or opening facts.
Fresh cases preserve the wire keys/tools/payload_path, JSON types/nullability, protocol
tags, units/enums, fixed references, field meanings and identity/version/correction rules;
opening and actual transferred values stay unchanged. A material change to required
behavior or fixed shared facts/contracts needs an updated brief for all members.
Never weaken a grounded business rule to preserve an example.
Give `initial_time`, one timezone-aware ISO 8601 timestamp for the shared opening
instant (for example, 2026-07-20T14:00:00Z). Every member starts at that same
instant, with opening fixtures and deadlines aligned to it. Choose it consistently
with the activity dates and time zone in facts. Reused members must already have
a compatible opening instant; do not relocate an existing environment by description.
New environment names start with a letter and contain letters/digits only. Do not
rename an existing environment or claim it has capabilities absent from its sketch.
You may optionally add `research_guidance`, an object mapping member names to concise
research instructions. Use it when a member needs a particular source, repository or
reference environment explored: suggest relevant URLs/paths and questions about
state, tools, business rules, corrections and readback. Omit members needing no extra
direction. Guidance is a research target, not verified evidence or an API contract;
Research independently searches, compares sources and checks feasibility within the
fixed member responsibility and shared facts. Reference benchmarks such as AutomationBench
are starting points for design and research; choose useful workflows and boundaries
for this setting rather than copying their application roster or task structure.
Research may inspect relevant models, implementations and tests, and pursue better
primary sources or different supported designs. A particular reproduction target is
binding only when explicitly required by the user. Keep source suggestions concise
and specific to the member, outside facts and responsibilities.
In OPTIONAL EXTENSION mode, preserve saved member research guidance; additions may
carry their own guidance. Do not put other members' research into a member's entry.
Use read_sketch to inspect existing capabilities. When web search and extraction tools
are available, explore promising workflows and primary sources independently before
committing to member boundaries. Resolve consequential design questions selectively;
detailed implementation research belongs to each member's Research agent.
Keep the supplied ecosystem name. Respect the member cap; do not pad to a minimum.
Return exactly one strict JSON block:
<ecosystem>
{"name": "NewName", "description": "Shared setting and ownership boundaries",
"facts": "Place, IANA time zone, dates or season, currency; shared units/enums, version order and reference records",
"initial_time": "2026-07-20T14:00:00Z",
"handoffs": [{"producer": "ProducerName", "recipient": "RecipientName",
"produce_tool": "export_record", "receive_tool": "import_record", "payload_path": [],
"payload": {"record_id": "REC-0142", "subject_id": "SUB-0014", "quantity": 41.5, "unit": "gal"},
"duplicate": {"mode": "return_existing", "receipt_path": ["receipt_id"]},
"rules":"State the owner, recipient effect, alternate branch and public readback."}],
"acceptance_cases": ["replace with complete case objects as above"],
"research_guidance": {"EnvironmentName": "Optional: inspect SOURCE_URL state models, tools and tests for the assigned workflow; establish update/readback and correction semantics."},
"keywords": ["..."], "environments": {"EnvironmentName": "Its operator and responsibility"}}
</ecosystem>
"""

ECOSYSTEM_BIND_PROMPT = SETTING_RULES + """
Design a small collection of NEW ecosystems covering every supplied unbound environment.
Reuse other available environments as supporting institutions when they fit. Ecosystems
may overlap. Preserve existing ecosystems and avoid renamed duplicates. Only supplied
available environment names are allowed; this operation cannot generate implementations.
Every new ecosystem must cover at least one unbound environment. Never force unrelated
systems into one setting. A focused setting containing one environment is valid when no
natural companion exists; describe a concrete institution rather than a technical label.
Respect the member cap. Use read_sketch when relationships are uncertain.
If supplying shared facts or initial_time, describe the existing member defaults;
binding cannot retime or rewrite them. Omit initial_time if no common opening instant exists.
Binding defines descriptive membership only; do not propose handoffs or execution receipts.
Use ecosystem design/build when a new wire contract needs joint validation.
Return exactly one strict JSON block; account for EVERY unbound environment:
<ecosystem_batch>
{"ecosystems": [{"name": "NewName", "description": "Concrete setting",
"keywords": ["..."], "environments": {"ExactEnvironmentName": "Its responsibility"}}]}
</ecosystem_batch>
"""

HANDOFF_BUILD_RULES = """Shared handoffs: facts determine which records exist at the opening; wire examples
do not imply that their future events already occurred. Preserve shared business keys,
values and units for the stated existing records; internal database IDs may differ.
Use the stated IDs and names for shared reference records relevant to this member,
and preserve complete wire values for opening records it already holds. Future business
IDs are not automatically reference rows. Use the exact wire keys, producing/receiving tools and payload_path of the
structured handoffs; routing hints and local audit detail stay outside the wire.
Both sides follow the facts' chosen object, ID, version and predecessor policy. A recipient
accepts legal later producer records and corrections in the declared wire format,
preserves each received wire ID and value, and uses that policy for currentness.
For a corrected observation, order revisions by the wire's revision or predecessor.
Validate the replacement time against the actual business events that bound it; a
later revision may correct the observed instant to an earlier time.
Producer lifecycle versions and receiver receipt counts are different origins: the first
export may legally be version > 1 after local transitions. Facts must settle whether its
predecessor denotes a local lifecycle version or an earlier exported wire. Do not require
an unseen local predecessor to have been received. Accept a legal first exported baseline
at its actual version (including > 1), then apply the declared supersession/currentness
policy to subsequent receipts; never renumber the producer wire to receiver version 1.
For conserved holds/reservations, release only the remaining unreleased amount after
fills/consumption and earlier effective releases, not the original total. Emitting a wire
is not proof of peer acceptance: a rejected release must remain correctable/re-emittable
through the declared normal workflow. Preserve the declared repeat behavior and conservation;
do not silently update a peer or spend/release the same remainder twice.
Declare date-time inputs with `format: date-time` in the public schema; only these
temporal readbacks may normalize offset spelling while preserving the instant.
Align explicit nullability only for fields whose declared producer status branches permit
null. State which statuses permit or require null and which require a value; receivers
accept those legal null branches and still refuse null on value-required branches.
The happy-path literal alone does not define every branch. Do not make every wire field nullable.
An exact repeat never writes. Follow this handoff's duplicate.mode: reject gives a native duplicate
refusal; return_existing returns the first receipt's identifier at receipt_path. Omitted mode means reject.
In Draft, show one successful nonmutating lookup returning the complete original wire in one record.
If a request updates derived state, keep its original fields together on the existing record and expose
them on the lookup; for example, the requested time and the applied time can both be meaningful.
Do not require a peer field to behave in a way the facts do not state.
Do not add a fixture-only tool, assume another member's write updates this world,
or silently extend the shared wire."""

ECOSYSTEM_HANDOFF_PROMPT = """You are auditing the declared handoffs of one ecosystem through its native public APIs.
Each member has its own separate world. Act as the normal staff operator of the API you
are exercising; do not assume one member's writes update another. You receive the shared
brief, member sketches and public tool schemas, not candidate source code or hidden state.
The controller validates the observed calls; your PASS wording cannot establish success.

Prepare a small reachable workflow through public create, revise, receive and other
normal operations. Create the receiver's legitimate local prerequisites too: a response
may require its own earlier request or order. Discover live IDs and retain their business
relationships. Do not invent a peer payload, inject a world, invent a fixture-only tool,
or bypass a real prerequisite to make a handoff pass.

For EVERY declared handoff, demonstrate a fresh successful transfer:
1. Call the declared producer operation. Extract only the exact object located by the
   declared payload_path ([] means the complete response), with the agreed wire keys.
2. Pass that actual object's wire fields verbatim to the declared receiver, adding only
   documented optional local receiver hints outside the wire when needed. Preserve
   identifiers, values, units, JSON types and all fields; do not drop fields, rename or
   alias keys, wrap the payload, or substitute the brief's literal example.
3. Read the retained record back through a normal public getter or list operation. A
   generic lookup with its documented arguments is valid; the response must retain every
   wire value (schema-declared date-time instants may use an equivalent offset spelling).
   The read must not change state.
4. The controller immediately repeats every fresh successful receiving call with its
   exact arguments, before another write, to check this handoff's duplicate.mode without writes.
   For return_existing, publicly read back the same identifier and wire together. This
   actual native probe is recorded in the ledger; you need not spend a round repeating it.
Every fresh mutating receipt still needs its own full public readback. Reads may follow
other writes in a continuous recipient execution chain. Pending receipt event numbers
in controller feedback identify the records you still need to read.

For each terminal_replay, deliver an active record and then its real terminal update, with the same identity.
The controller replays the older receipt on a private copy and checks the declared public readback.
Use the producer's actual creation or correction paths; reimporting an already held
opening fixture is not fresh proof. Where correction or withdrawal is promised, exercise
that native path too. After receiving newer contradictory evidence, try the next
authorizing write BEFORE local re-evaluation: an old approval or admitted version must
not authorize new work when the contract requires current evidence. Preserve historical
records and legitimate corrections. Exercise materially different legal wire statuses,
including conditional-null fields, through actual producers rather than invented wires.
A remaining identity/version incompatibility after legitimate receiver prerequisites
are prepared is a blocker, not something unrelated first issues can cover. Do not force
reversibility where the settled business contract makes an action terminal.

Opening presence follows the shared facts and initial_time; literal wire examples do
not assert that their future events already happened. Source prerequisites and unfinished
drafts may exist while downstream receipt or approval is still absent. Use the explicit
shared-clock control for legitimate external time passage before later events; schedules,
deadlines and expiry dates may be in the future. Never invent clock skew or weaken a
business rule to consume an example early. Clock passage alone is not a physical event.

Batch independent discovery and preparation calls. Preserve order where a later call
needs an earlier result. The controller supplies this audit's bounded round budget; leave room to finish the
transfers rather than exhaustively retesting every member. If a genuine blocker prevents
the workflow, return <blocked>the affected handoff, actual call/result, missing prerequisite
or conflicting rule, and smallest needed fix</blocked>. Otherwise finish with a concise
summary of the paths exercised. This bounded smoke does not certify all business rules,
all arrival orders or all independent member Judge records.
"""
