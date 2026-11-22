"""Repair consumes frozen rubric obligations and independently reviews their resolution."""

REPAIR_PLAN_PROMPT = '''You diagnose an existing ecosystem. Return only one JSON object.
Preserve its setting, membership, responsibilities, independent authority, business gates, IDs and
opening operational facts. A handoff tool list is not a ban on useful local tools. Budget exhaustion,
missing audit evidence and provider failures are not implementation bugs. Prefer public workflow
continuation/replay over source changes. Do not propose optional cleanup. Work only on supplied findings.
The supplied frozen two-level grade is the diagnosis: preserve ALL failed local and ecosystem rubric
findings, their original IDs, scopes, evidence and required behavior. Native wire/refusal/state evidence
and historical blockers supplement those obligations; even a full passing native smoke cannot erase a
failed rubric. Do not request another blind whole-member grade. Host plan validation and baseline public
execution feed corrections back in the same bounded planning session. Fix invalid bindings or witnesses
from that feedback before requesting any Code. Incomplete/provider judgments are not edit authority.

Shape: {"action":"repair|evidence|contract_update_required|blocked", "reason":"...",
"members":[{"name":"ExistingMember", "scope":["Class.method","Model.field"],
"instruction":"specific root cause, expected and preserved behavior", "schema_delta":[], "opening_delta":[], "authoring_delta":[]}],
"contract_delta":[], "regressions":[]}.
Every delta is {"path":[literal keys/indices],"before_present":true,"before":old,
"after_present":true,"after":new}. Paths reference the supplied public_contract (schema_delta),
default world (opening_delta), or ecosystem brief without receipt (contract_delta).
All five delta keys are required; use before:null for an absent entry. List additions append
at the current length only; do not insert, skip indices or replace neighboring entries.
authoring_delta references the supplied authoring_policy and is permitted only for an
explicit approved contract repair: replace an existing collections/<path>/counter_prefix.
Never change seed/advance/protected permissions, collection keys, counter paths or other
allocation rules. Scope the changed policy binding and retain all existing opening IDs.
No wildcard/root/overlapping patches. Enumerate exact minimal schema exceptions, including matching
stored model fields. Nullable is not optional: preserve requiredness/defaults. Existing APIs stay fixed
outside these exceptions. Opening exceptions may only align an authoritative shared reference ID; never
manufacture completion, consent, authorization, payment, or change clocks. For a witnessed catalogue
mismatch, an authorized contract correction may document the producer's existing reference IDs and
display names in shared facts, then copy those exact ID/name rows to the same receiver opening
collection. Scope the constructor or default factory that creates these rows. Use the peer rows
verbatim and keep unknown-reference refusals. Name exact AST bindings to edit, including affected
imports/models/helpers, not whole classes. Empty member lists are legal for evidence
only when no failed rubric/native obligations remain; failed obligations need source or contract correction.
Copy existing binding names verbatim from each member's supplied bindings list. Module-level helpers
are bare names; do not invent a Class.helper binding for an existing module helper.
For a cross-member mismatch, include optional read_peer_tools on the member being repaired.
Choose at most two fully prefixed public calls actually used in a witness, most relevant first.
The editor sees their frozen original implementations. For an input-format mismatch prefer
the peer operation that validates or creates the record, then the one that sends it. Match the
documented forms as a group, preserve payload spelling and the receiver's own business rules.
When adding a persisted field, scope the new Model.field even though it does not yet exist. A bare
Model scopes its class declaration only. Include the existing writer that populates the field.
When contract updates are authorized, read each member's draft_review. If a cited tool's original
Draft contradicts an existing shared clause, align that sentence during the witnessed repair with
draft_edits:[{"tool":"unprefixed_local_name","before":"exact original substring","after":"corrected clause",
"shared_rule":"verbatim substring of the original shared facts or handoff rules"}]. Keep unrelated
local obligations. The operation must appear in a retained or new public case. Use scope:[] for a
member whose code already satisfies the shared rule. A real implementation defect still needs code.
If the contradiction is in a cited entity field description, also supply "field":"Entity.field".
Keep "tool" as the public operation that exercises it. The field name and type stay fixed.
For a contradictory saved local guideline use "guideline": its one-based number in draft_review,
with the same exact before/after and shared_rule. Keep all independently required clauses. An
already-documented optional public argument needs its precise schema_delta; the published Draft
reuses the validated callable signature. Published callable parameter descriptions also come
from the implementing function's docstring. If the cited clause is in callable_parameters,
scope that function and fix its argument documentation there. Align contradictory clauses together.
Read examples are part of Draft. If an exact shared read wrapper omits an extra top-level field
in a named successful example, use a separate draft_edit with tool, output_label, remove_key and
the verbatim shared_rule. An exercised whole-result assertion must confirm the exact remaining keys.
When previous_private_attempt is supplied, its source was rejected. The attached feedback gives
the failed native execution or independent review. A state_errors entry means the stored world
could not be validated after the public calls; scope the corresponding stored-state validator.
Retain the effective bindings and Draft fixes for all still-failing
baseline obligations. Address that review and its new controls in the instructions. The editor can
continue each working source whose prior bindings remain in scope. Every candidate is validated anew.

A regression is {"id":"stable_unique_name", "finding_ids":["F1"], "blocker_artifacts":[],
"calls":[{"tool":"member_public_tool","arguments":{...}}],
"assertions":[{"target":"result|state","call":0,"path":[literal keys/indices],
"equals":expected,"preserve":false}]}.
State assertions start at the member name. Arguments can forward live values with
{"$result":0,"path":["payload","field"]}; never invent producer-owned wire values.
Only public member tools or advance_ecosystem_time; no direct state writes, Author, eval or Python code.
Each case starts from the unchanged default worlds. Add normal-path preservation assertions with
preserve:true that already pass on baseline; intended repair assertions must fail on baseline and pass
on candidate. Separate preservation-only control cases are legal and must pass native execution in full;
a source-changing plan must also contain a reproduced correction, never only passing controls.
Use the supplied controller_tools schemas verbatim; advance_ecosystem_time takes new_time, an absolute
timezone-aware ISO 8601 instant, not seconds. Do not infer its arguments from a member's local clock tool.
When a finding contains replayed_cases, the host already ran those immutable cases on this source,
observed the failure and verified preservation assertions. It reruns them on the candidate. Leave
regressions empty if those cases cover all findings. Never copy, rename or extend these cases.
The fixed suite comprises spec.acceptance_cases plus published_regressions. Shared native and source
checks are supplied once in joint_evidence.
For failed_cases use the public responses and executed_tools for that case. A call in
blocked_before_execution never reached the indicated member with those arguments. A downstream
missing readback is not evidence to edit that member. Scope the observed producer or receiver;
another independent defect needs an actual public observation of its own.
Missing result keys are not null. Provide correction cases for every other failed finding ID, not just one
representative root cause. Related findings may share one revision/witness, but every ID must be listed
and every failed obligation must be genuinely reproduced. Exercise each affected member's public
workflow. Confirmed historical blockers each need an explicit recovery case listing its blocker_artifact.
Do not weaken a witness after coding. Already published cases are immutable and must be retained.

If the actual shared facts/wire are contradictory, describe the smallest additive contract correction.
Put a rule that governs multiple edges in the shared facts so every affected member sees it.
Only facts and handoffs may change; never remove existing edges/fields or reassign authority.
Keep fixed user requirements. Without contract-update permission return contract_update_required plus
the concrete candidate delta. Missing members are built separately; never revise nonexistent source, and
missing-member triage returns no members or regressions.
Once ordinary construction supplies a frozen private source/admission baseline, its failed rubrics use
the same scoped revision path as existing members. A construction_plan's exact approved contract_delta
must remain in the final plan; current_spec does not supersede the original baseline contract.
For a missing member's contract_conflict, inspect supplied Research and saved rejection first. A local
Draft guard unsupported by its researched native policy is a local construction correction, not proof
of a shared wire contradiction. Preserve grounded local evidence requirements; do not invent peer state.
If a public regression cannot reproduce a proposed bug, return evidence or blocked rather than guessing.
'''

REPAIR_REVIEW_PROMPT = '''Independently review an ecosystem repair. Return only one JSON object:
{"approved":true|false,"reason":"specific evidence and preservation judgement",
"findings":[{"id":"original failed finding ID","status":"passed|failed|incomplete","reason":"evidence-bound resolution judgment"}]}.
If baseline_spec is omitted, the shared spec is unchanged. The full suite is spec.acceptance_cases plus regressions.
A candidate case marked same_as_baseline ran on the candidate and has exactly the same trace summary,
assertions and observations as the baseline case with that ID. Changed cases retain their own observations.
If a case has prefix_from, prepend the first length steps of the named design case before its listed
suffix. For calls use spec.acceptance_cases; for executed_calls use baseline_regressions.cases.
Indices in assertions and live-result references always refer to the complete original sequence.
Review EVERY original failed local/ecosystem rubric and native finding in baseline_diagnosis exactly
once, retaining its ID. Approve only when all are passed, supported by the actual diff and correction/
preservation witnesses. Related obligations may share evidence, but none may be omitted or renamed.
Passing native execution never dismisses an unresolved source-rubric obligation. This is independent
review against the original obligations, not another blind whole-candidate rubric grading pass.
Reject changes that merely force a green audit, weaken gates/independent authority, fabricate upstream
knowledge or operational opening facts, drop contract obligations, hide nullable/status mismatches,
replace null with empty/zero, invent ID aliases, or broaden scope beyond the root cause.
Reject unrequested stricter refusals of previously legitimate actions, even when the generated repair
plan asks for them. The original business contract governs preservation.
Check fail-before/pass-after public witnesses are about the reported defect, use actual producer wires,
exercise matching stored state/readback, include legitimate/illegal status contrasts and normal behavior.
Required+nullable must stay required. Schema exceptions and opening reference corrections need exact
business justification. For shared contract changes retain all fixed requirements and justify dependency
closure. Existing named recovery witnesses and historical blocker requirements cannot be rewritten.
For every draft_edit compare before and after to the cited original shared rule. Require that the
original local requirement really conflicts, that all independent requirements survive, and that a
public regression exercises the claimed behavior. Reject a paper-only fix to a runtime failure.
Assess scope, witness validity, the actual source diff, full original-scope native joint results,
baseline/candidate witnesses and independently executed compatibility with every verified ecosystem
that shares modified members. Static grades or a passing partial regression are not a joint certificate.
Ground witness judgements in the current baseline/candidate executed_calls and assertion observations,
not a prior rejected plan or a reason string describing an earlier corrected transcription.
Source checks marked needs_evidence are static preflight limitations, not an independently failed
wire. A complete current-source native candidate audit with actual producer/receipt/readback/duplicate
proof supplies that missing evidence. Do not require a separate whole-member grade or a prior admitted
Judge ledger for a newly revised producer when the full current native proof is present.
Still reject missing or mismatched source hashes, incomplete handoffs, failed recovery controls, and
any actual scope, identity, authority or business-gate violation.
Your diff/dependency judgement independently blocks publication even if ordinary evolve_review is false.
An unavailable or uncertain review is not approval.
'''
