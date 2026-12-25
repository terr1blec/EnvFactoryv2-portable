
from copy import deepcopy
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ProviderProfile:
    extra_body: dict = field(default_factory=dict)
    non_thinking_extra_body: dict = field(default_factory=dict)
    supported_efforts: tuple[str, ...] | None = None


PROVIDER_PROFILES = {
    # DeepSeek V4.1 Flash gateways reject the intermediate ``medium`` effort.
    # Keep the normalization in the shared Gen model-settings path so special
    # agents (for example blind witness harvesting) cannot issue a paid 400.
    'deepseek': ProviderProfile(
        supported_efforts=('none', 'low', 'high', 'xhigh', 'max'),
    ),
    'deepseek-pro': ProviderProfile(
        supported_efforts=('none', 'low', 'high', 'xhigh', 'max'),
    ),
    'deepseek-hpc4': ProviderProfile(
        non_thinking_extra_body={'chat_template_kwargs': {'thinking': False}},
        supported_efforts=('none', 'high'),
    ),
}


def deep_merge_extra_body(base, override):
    result = deepcopy(base)
    for key, value in override.items():
        result[key] = deep_merge_extra_body(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else deepcopy(value)
    return result


def redacted_effective_request_config(config):
    if isinstance(config, dict):
        return {key: redacted_effective_request_config(value) for key, value in config.items()
                if not any(word in key.lower() for word in ('api_key', 'secret', 'authorization', 'password', 'credential'))}
    if isinstance(config, (list, tuple)):
        return [redacted_effective_request_config(value) for value in config]
    if isinstance(config, str):
        from src.utils.telemetry import redact
        return redact(config)
    return config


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

# Reasoning efforts a provider gateway accepts. The DeepSeek V4.1 Flash route
# rejects "medium" with an explicit 400, so an unsupported value must fail here
# instead of after a paid request.
PROVIDER_REASONING_EFFORTS = {
    "deepseek": ("low", "high", "xhigh", "max"),
    "deepseek-pro": ("low", "high", "xhigh", "max"),
}

# Domain Mapping
AVAILABLE_DOMAINS = [
    "general", "resource", "social_media", "finance", "academic", "legal",
    "health", "business", "security", "ip", "code", "energy", "environment",
    "agriculture", "travel", "film", "gaming",
]
