# Role Mapping
QWEN3_ROLE_MAPPING = {
    "user": "user",
    "assistant": "assistant",
    "tool_call": "assistant",
    "tool_response": "user",
}

QWEN35_ROLE_MAPPING = {
    "user": "user",
    "assistant": "assistant",
    "tool_call": "assistant",
    "tool_response": "user",
}

# Provider Mapping
PROVIDER_MAPPING = {
    "claude": ("CLAUDE_MODEL", "CLAUDE_API_KEY", "CLAUDE_BASE_URL"),
    "deepseek": ("DEEPSEEK_MODEL", "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL"),
    "deepseek-pro": ("DEEPSEEK_PRO_MODEL", "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL"),
    "gemini": ("GEMINI_MODEL", "GEMINI_API_KEY", "GEMINI_BASE_URL"),
    "glm": ("GLM_MODEL", "GLM_API_KEY", "GLM_BASE_URL"),
    "kimi": ("KIMI_MODEL", "KIMI_API_KEY", "KIMI_BASE_URL"),
    "mimo": ("MIMO_MODEL", "MIMO_API_KEY", "MIMO_BASE_URL"),
    "mimo-pro": ("MIMO_PRO_MODEL", "MIMO_API_KEY", "MIMO_BASE_URL"),
    "minimax": ("MINIMAX_MODEL", "MINIMAX_API_KEY", "MINIMAX_BASE_URL"),
    "openai": ("OPENAI_MODEL", "OPENAI_API_KEY", "OPENAI_BASE_URL"),
    "qwen": ("QWEN_MODEL", "QWEN_API_KEY", "QWEN_BASE_URL"),
    "vllm": ("VLLM_MODEL", "VLLM_API_KEY", "VLLM_BASE_URL"),
    "sglang": ("SGLANG_MODEL", "SGLANG_API_KEY", "SGLANG_BASE_URL"),
}

# Domain Mapping — canonical domain taxonomy. Mirrors the AnySearch MCP `domain`
# enum; used for both AnySearch vertical routing and env_gen sketch `domain` fields.
AVAILABLE_DOMAINS = [
    "general", "resource", "social_media", "finance", "academic", "legal",
    "health", "business", "security", "ip", "code", "energy", "environment",
    "agriculture", "travel", "film", "gaming",
]