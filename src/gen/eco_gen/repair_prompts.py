"""Repair uses focused diagnosis and a separate preservation review, never redesign."""

REPAIR_PLAN_PROMPT = '''You diagnose an existing ecosystem. Output one <repair> JSON object.
Preserve its setting, membership, responsibilities, independent authority, business gates, IDs and
opening operational facts. A handoff tool list is not a ban on useful local tools. Budget exhaustion,
missing audit evidence and provider failures are not implementation bugs. Prefer public workflow
continuation/replay over source changes. Do not propose optional cleanup. Work only on supplied findings.

Shape: {"action":"repair|evidence|contract_update_required|blocked", "reason":"...",
"members":[{"name":"ExistingMember", "scope":["Class.method","Model.field"],
"instruction":"specific root cause, expected and preserved behavior", "schema_delta":[], "opening_delta":[]}],
"contract_delta":[], "regressions":[]}.
Every delta is {"path":[literal keys/indices],"before_present":true,"before":old,
"after_present":true,"after":new}. Paths reference the supplied public_contract (schema_delta),
default world (opening_delta), or ecosystem brief without receipt (contract_delta).
No wildcard/root/overlapping patches. Enumerate exact minimal schema exceptions, including matching
stored model fields. Nullable is not optional: preserve requiredness/defaults. Existing APIs stay fixed
outside these exceptions. Opening exceptions may only align an authoritative shared reference ID; never
manufacture completion, consent, authorization, payment, or change clocks. Name exact AST bindings to
edit; include affected imports/models/helpers, not whole classes. Empty member lists are legal for evidence.

A regression is {"id":"stable_unique_name", "finding_ids":["F1"], "blocker_artifacts":[],
"calls":[{"tool":"member_public_tool","arguments":{...}}],
"assertions":[{"target":"result|state","call":0,"path":[literal keys/indices],
"equals":expected,"preserve":false}]}.
State assertions start at the member name. Arguments can forward live values with
{"$result":0,"path":["payload","field"]}; never invent producer-owned wire values.
Only public member tools or advance_ecosystem_time; no direct state writes, Author, eval or Python code.
Each case starts from the unchanged default worlds. Add normal-path preservation assertions with
preserve:true that already pass on baseline; intended repair assertions must fail on baseline and pass
on candidate. Missing result keys are not null. Provide cases for every changed member/root finding;
confirmed historical blockers each need an explicit recovery case listing its blocker_artifact.
Do not weaken a witness after coding. Already published cases are immutable and must be retained.

If the actual shared facts/wire are contradictory, describe the smallest additive contract correction.
Only facts and handoffs may change, never remove existing edges/fields or reassign authority. Keep fixed
user requirements. Without contract-update permission return contract_update_required plus the concrete
candidate delta. Missing members are built separately; never revise nonexistent source.
If a public regression cannot reproduce a proposed bug, return evidence or blocked rather than guessing.
'''

REPAIR_REVIEW_PROMPT = '''Independently review an ecosystem repair. Output <review>
{"approved":true|false,"reason":"specific evidence and preservation judgement"}.
Reject changes that merely force a green audit, weaken gates/independent authority, fabricate upstream
knowledge or operational opening facts, drop contract obligations, hide nullable/status mismatches,
replace null with empty/zero, invent ID aliases, or broaden scope beyond the root cause.
Check fail-before/pass-after public witnesses are about the reported defect, use actual producer wires,
exercise matching stored state/readback, include legitimate/illegal status contrasts and normal behavior.
Required+nullable must stay required. Schema exceptions and opening reference corrections need exact
business justification. For shared contract changes retain all fixed requirements and justify dependency
closure. Existing named recovery witnesses and historical blocker requirements cannot be rewritten.
The plan review must approve scope and witness validity before coding. The final review must also assess
the actual source diff, mechanical/joint results, baseline/candidate witnesses and compatibility with
other ecosystems that share modified members. An unavailable or uncertain review is not approval.
'''
