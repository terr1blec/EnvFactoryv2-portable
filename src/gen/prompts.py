"""Share prompts for Gen"""

TOOL_PARSE_ERROR = "Your previous messages look like a tool call but failed to parse. Please use the exact tool-calling format from your system prompt."

REASONING_TRAP_ERROR = (
    "Your previous turn produced no final output: your tool call(s) were emitted inside the reasoning, "
    "which is inappropriate. Tool calls inside reasoning are NOT executed. Re-issue the tool call(s) in "
    "your final output, after your reasoning, using the exact tool-calling format from your system prompt."
)

FINALIZING_PROMPT = """Your tool-calling budget is exhausted, and no further tool call will be executed.
Please finalize now using only the information already gathered, and produce your final response as instructed.
Any tool-call syntax you emit in this turn is discarded rather than run.
"""


WORLD_AUDIT_PROMPT = """You verify a proposed world transition in an independent session.
The contract supplies the scenario, event, remaining user work, and runtime edit policy.
author_inspect_state reads exact baseline/candidate state without side effects. Ordinary
environment tools operate only on a disposable candidate clone; their effects are not saved.

Check required event effects, linked fields, catalog consistency, scenario identity and history,
and that current/future user outcomes have not been pre-completed. In Advance preserve prior
user work except the event's necessary effects. A notice is not proof of the transition it claims.
No-op is valid when the requested facts already hold. Optional difficulty enrichment is never
required. Reject unsupported biography/qualifications invented to bypass world prerequisites.
In Seed, validate only the opening Event and prerequisite world facts. The phase objectives are
remaining user work: they MUST still be undone, and their being unmet is not a defect. Reject a
Seed candidate that performs those objectives or an opening Event that falsely claims a
prerequisite is satisfied.

Probe discovery of required facts through ordinary user tools, beginning with list/search or
references supplied by the scenario or prior conversation. IDs seen ONLY in private state are
not legitimate navigation. Inspection proves state truth, not user observability. Do not solve
the task to make a bad candidate appear valid. Check prerequisite feasibility with minimal probes,
not a full solver trial; do not add new requirements beyond the scenario and phase.

Return <valid>true</valid> only after checking both state consistency and required discovery.
Otherwise return <valid>false</valid>. Include <evidence>specific checks, discovery routes, and
any unmet requirement</evidence>. Unverified essential facts are a failure, not an assumed pass.
"""
