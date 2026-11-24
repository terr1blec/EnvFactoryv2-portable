
# Provider Mapping
PROVIDER_MAPPING = {
    "claude": ("CLAUDE_MODEL", "CLAUDE_API_KEY", "CLAUDE_BASE_URL"),
    "deepseek": ("DEEPSEEK_MODEL", "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL"),
    "deepseek-hpc4": ("HPC4_DEEPSEEK_MODEL", "DS_API_KEY", "HPC4_DEEPSEEK_BASE_URL"),
    "deepseek-pro": ("DEEPSEEK_PRO_MODEL", "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL"),
    "gemini": ("GEMINI_MODEL", "GEMINI_API_KEY", "GEMINI_BASE_URL"),
    "glm": ("GLM_MODEL", "GLM_API_KEY", "GLM_BASE_URL"),
    "kimi": ("KIMI_MODEL", "KIMI_API_KEY", "KIMI_BASE_URL"),
    "mimo": ("MIMO_MODEL", "MIMO_API_KEY", "MIMO_BASE_URL"),
    "mimo-pro": ("MIMO_PRO_MODEL", "MIMO_API_KEY", "MIMO_BASE_URL"),
    "minimax": ("MINIMAX_MODEL", "MINIMAX_API_KEY", "MINIMAX_BASE_URL"),
    "openai": ("OPENAI_MODEL", "OPENAI_API_KEY", "OPENAI_BASE_URL"),
    "internal": ("INTERNAL_MODEL", "INTERNAL_API_KEY", "INTERNAL_BASE_URL"),
    "qwen": ("QWEN_MODEL", "QWEN_API_KEY", "QWEN_BASE_URL"),
    "vllm": ("VLLM_MODEL", "VLLM_API_KEY", "VLLM_BASE_URL"),
    "sglang": ("SGLANG_MODEL", "SGLANG_API_KEY", "SGLANG_BASE_URL"),
}

# Output token caps for individual gateway profiles.
PROVIDER_MAX_TOKENS = {"deepseek-hpc4": 131072}

# Domain Mapping
AVAILABLE_DOMAINS = [
    "general", "resource", "social_media", "finance", "academic", "legal",
    "health", "business", "security", "ip", "code", "energy", "environment",
    "agriculture", "travel", "film", "gaming",
]
