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
Members design their own tools and internal models. Leave tool signatures, JSON payloads,
exact argument names and executable tests to the implementation. Use the template's
structure, replacing its example with the requested setting.

Respect the requested name, member cap and available capabilities. For a new ecosystem, typically design 5 to 7 core systems with substantial responsibilities rather than splitting single tables into many tiny services. Select a distinct
setting unless requested otherwise. Reuse an admitted member only if its existing
public tools and opening state fit. Keep shared facts concise (place, time zone,
dates and currency where relevant) and give a single timezone-aware initial_time.
Use read_sketch to check existing systems and web research selectively. Specify each
member's operator and independent responsibility. Optional research_guidance maps a
member to concrete research questions or sources.
Required branches need legitimate opening prerequisites at their owning member: compatible
business IDs/versions, account identity, units, and source evidence obtainable through public reads.
Inspect existing capability sketches before choosing an addition. A successful collection branch
needs an authorized simulator payment-method fixture for that member, not borrowed credentials;
bank reconciliation needs independently supplied statement lines/control totals, not invented bank
facts inferred from a payment. Establish supported fixtures during member construction, before the
published-world assessment. If the fixed capabilities cannot supply them, do not promise that branch
or add that member; do not relabel an existing required branch optional to claim compatibility.

For NEW DESIGN, return one <ecosystem> block containing a JSON object (escape Markdown newlines for JSON):
{"workflow": "...completed English Markdown...", "name": "RequestedName",
"description": "Setting and operators", "facts": "Shared opening facts",
"initial_time": "2026-07-20T14:00:00Z", "keywords": ["..."],
"environments": {"MemberName": "Operator and responsibility"}}
The Markdown is the only cooperation guide.

For OPTIONAL EXTENSION, assess whether a useful new member fits the saved tools and
opening state. Do not repeat or rewrite the saved design. The host preserves its name,
description, keywords, members, responsibilities, facts, time, research and workflow.
Return only additions in the same <ecosystem> block:
{"environments": {"NewMember": "Operator and responsibility"},
"workflow": "Only the appended Markdown section explaining NewMember's cooperation"}
Optional facts contains only additional shared facts to append; optional research_guidance
may name only new members. An addition must work with unchanged existing capabilities;
it cannot require new behavior from an old member. Respect the total member cap.
If no compatible addition is needed, return <ecosystem>{"environments": {}}</ecosystem>.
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
Binding defines descriptive membership only.
Return exactly one strict JSON block; account for EVERY unbound environment:
<ecosystem_batch>
{"ecosystems": [{"name": "NewName", "description": "Concrete setting",
"keywords": ["..."], "environments": {"ExactEnvironmentName": "Its responsibility"}}]}
</ecosystem_batch>
"""
