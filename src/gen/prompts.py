"""Share prompts for Gen"""

TOOL_PARSE_ERROR = "Tool-call text was not executed. Request the tool through the native tools interface, not XML or JSON call markup in your message."

MISSING_TAG_PROMPT = "Your reply has no {tags} block, so nothing was submitted. Reply now with only the complete block your instructions require."

EMPTY_REPLY_PROMPT = "Your previous message was empty. Continue: make the next tool call or give your final response."

FINALIZING_PROMPT = """Your tool-calling budget is exhausted, and no further tool call will be executed.
Please finalize now using only the information already gathered, and produce your final response as instructed.
Any tool-call syntax you emit in this turn is discarded rather than run.
"""
