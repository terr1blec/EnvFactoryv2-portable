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
