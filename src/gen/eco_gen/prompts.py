"""Ecosystem design and membership prompts."""

SETTING_RULES = """An ecosystem is a concrete shared setting for plausible people and
activities: an employer with regular partner institutions, a campus, or a community.
Explain why each institution belongs and which operators use its systems. Preserve
the boundaries of supplied capabilities. Membership does not imply a shared database,
automatic integration, identical internal IDs, or access to every system by one persona.
Do not reinterpret staff consoles as consumer APIs. Omit fixture records and task
solutions. Honor ecosystem guidance when supplied. Never generate code here."""

ECOSYSTEM_MATCH_PROMPT = SETTING_RULES + """
Decide which existing ecosystems ONE incoming environment naturally belongs to.
Consider each independently and return all genuine fits; an environment may belong
to several settings. Return no matches if none fit. A new department or operator role
is allowed when it preserves the core setting; a shared domain alone is insufficient.
Use read_sketch to inspect uncertain capability relationships.
Each match must retain its exact name, every old member and responsibility unchanged,
and add only the incoming environment. Respect the member cap. Update description and
keywords only to explain the addition.
Return exactly one strict JSON block:
<match>
{"matches": [{"name": "ExistingName", "description": "Concrete setting",
"keywords": ["..."], "environments": {"OldMember": "unchanged role",
"IncomingName": "specific responsibility"}}], "reason": "Why each matches, or why none fit"}
</match>
"""

ECOSYSTEM_DESIGN_PROMPT = SETTING_RULES + """
Follow the supplied operation mode. In OPTIONAL EXTENSION mode, assess the saved
named ecosystem for useful missing capabilities. You may add environments, or return
it unchanged when no compatible addition fits. Keep its exact name, every existing
member and responsibility, and its shared setting. Update description and keywords
only to explain additions. Existing implementations are reused without code changes;
do not invent capabilities for them or imply automatic integration. Reuse compatible
available environments, or propose new names for missing capabilities. Never remove
or rename existing members, and respect the member cap.

In NEW DESIGN mode, design ONE new ecosystem from the requested direction. Reuse available environments
when their actual capabilities fit. Propose new environment names and responsibilities
for missing capabilities; those will be built separately by EnvGen.
New environment names start with a letter and contain letters/digits only. Do not
rename an existing environment or claim it has capabilities absent from its sketch.
Use read_sketch when needed. In NEW DESIGN mode, choose a new ecosystem name unless
a requested name is provided, in which case use it exactly. In OPTIONAL EXTENSION
mode, keep the saved name. Respect the member cap; do not pad to a minimum.
Return exactly one strict JSON block:
<ecosystem>
{"name": "NewName", "description": "Shared setting and ownership boundaries",
"keywords": ["..."], "environments": {"EnvironmentName": "Its responsibility"}}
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
Return exactly one strict JSON block; account for EVERY unbound environment:
<ecosystem_batch>
{"ecosystems": [{"name": "NewName", "description": "Concrete setting",
"keywords": ["..."], "environments": {"ExactEnvironmentName": "Its responsibility"}}]}
</ecosystem_batch>
"""
