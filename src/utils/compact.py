COMPACT_TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "compact",
        "description": (
            "Compact your context history so far with your own summary. After this call, your context holds only the system prompt, original user task, compacted summary, and this turn's tool responses. "
            "Compact when: (1) a sub-task/sub-goal is completed and its intermediate steps are now dead weight; (2) a noisy stretch has resolved (e.g. repeated failures followed by a success) and only the final working approach matters; (3) bulky tool outputs are already distilled into conclusions. "
            "Never compact while: partial results are mid-derivation and not yet written down anywhere durable, or you are stuck with no progress to summarize (the failure evidence prevents retrying dead ends)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "The compacted content that replace your context history so far.",
                }
            },
            "required": ["summary"],
        },
    },
}
