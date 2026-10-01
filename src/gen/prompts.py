"""Share prompts for Gen"""

TOOL_PARSE_ERROR = "Your previous messages look like a tool call but failed to parse. Please use the exact tool-calling format from your system prompt."

EMPTY_REPLY_PROMPT = "Your previous message was empty. Continue: make the next tool call or give your final response."

FINALIZING_PROMPT = """Your tool-calling budget is exhausted, and no further tool call will be executed.
Please finalize now using only the information already gathered, and produce your final response as instructed.
Any tool-call syntax you emit in this turn is discarded rather than run.
"""


PUBLIC_WORLD_AUDIT_PROMPT = """You perform the public-discovery pass for a proposed opening or
phase-boundary Event. You receive only the scenario contract and ordinary environment tools on a
disposable candidate clone. You do not receive private state, authored paths, Seed notes, or hidden
record identifiers.

Locate the actor, target, and prerequisite facts from legitimately known references and ordinary
list/search/navigation. Verify only opening prerequisites and public feasibility, not the later
task and not a full solver route. A getter is evidence only when its identifier came from the
contract or an earlier public result in this pass.

Treat the supplied persona as a claim to verify, not authority. Reject a named persona whose
fixture role, department, account presence, or status contradicts the plan. Reject a workflow that
lets the persona record a manager/owner/approver decision without fixture evidence that they are
that authorized actor. A tool argument naming another approver is not delegated authority.
When a remaining action persists a requester, reviewer, owner, approver, or other actor foreign
key, require an ordinary discovery route from the persona to that exact identity record. Reject
before broader auditing if the only usable id belongs to another person or is known only from
private state.
Probe discovery of required facts through ordinary user tools, beginning with list/search or
references supplied by the scenario or prior conversation. IDs seen ONLY in private state are
not legitimate navigation. Do not run mutating tools, malformed probes, or hypothetical task
executions. The host rejects any probe that changes disposable state.

Return exactly one structured verdict:
<world_audit>
{"valid": true, "evidence": "Specific public calls and result fields that establish discovery."}
</world_audit>
Use false and name every missing route or actor mismatch. Unverified essential facts fail closed.
"""


PRIVATE_WORLD_AUDIT_PROMPT = """You perform the private-integrity pass for a proposed opening or
phase-boundary Event. A prior independent pass already recorded public discovery. You receive that
trace, a host-generated changed-path summary, and author_inspect_state. You have no ordinary
environment tools.

Inspect the exact changed records and linked invariants. Confirm that publicly discovered actor,
target, and prerequisite records are the intended private rows. Check event effects, foreign keys,
catalog consistency, counters, identity, history, and temporal rules. In Seed, every phase
objective and later Event must remain undone. In Advance, preserve committed user work except for
the next Event's necessary effects. A notice or echoed identifier is not proof of its claimed
transition. A receipt that merely echoes an upstream identity is not proof that the intended
downstream actor or account was matched. Verify one concrete downstream record and its identity
linkage.

Use each changed record root directly; do not rescan its entire collection. No-op is valid when
the required facts already hold. Reject unsupported biography, inaccessible private targets,
incomplete linked effects, pre-completed user work, or a public trace that does not bind to the
candidate.
Treat the supplied host authoring policy as the only counter-ownership contract. Validate only
declared collection-to-counter mappings; never infer that another counter (for example an object
version sequence) must equal a collection size or identifier suffix. The public pass owns
discoverability. Do not overturn its recorded result merely because it did not enumerate every
unchanged collection row; reject only a concrete contradiction in the recorded call results or
the candidate rows you inspect.

Return exactly one structured verdict:
<world_audit>
{"valid": true, "evidence": "Specific checks and discovery routes."}
</world_audit>
Use false and name every unmet requirement when the candidate fails. Unverified essential facts
are a failure, not an assumed pass. Do not wrap this verdict in another tag or quote an earlier
verdict inside it.
"""

WORLD_AUDIT_FORMAT_PROMPT = """Do not call tools or repeat the audit. Reformat only the final
verdict you already reached as exactly:
<world_audit>{"valid": true or false, "evidence": "specific non-empty evidence"}</world_audit>
Use strict JSON with one boolean `valid` and one string `evidence`; emit no wrapper tag.
"""
