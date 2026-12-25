"""Task-quality filtering, independent of task generation and solver evaluation."""

TASK_GRADE_VERSION = 5

# Daily task-grade judge model. Pinned here because grading has its own model
# cadence independent of the shared DEEPSEEK_MODEL used by other pipelines.
DEFAULT_TASK_GRADE_MODEL = "deepseek_v41_flash_1214_B200_32card"

# One fixed judge configuration for daily use: DeepSeek V4.1 Flash at high
# reasoning. The effort is validated per provider, so an effort the gateway
# refuses fails before any paid request is sent.
DEFAULT_REASONING_EFFORT = "high"
DEFAULT_MAX_OUTPUT_TOKENS = 131072
DEFAULT_MAX_INPUT_CHARS = 2_000_000
REASONING_EFFORT_CHOICES = ("none", "low", "medium", "high", "xhigh", "max")


async def grade_paths(paths, **kwargs):
    """Judge committed task phases from one or more bundle folders."""
    from .report import grade_paths as run_grading

    return await run_grading(paths, **kwargs)
