"""BFCL v3 multi-turn eval constants."""

from __future__ import annotations

BFCL_EVAL_NAME = "bfcl_v3"
DEFAULT_EVAL_CATEGORIES = [
    "multi_turn_base",
    "multi_turn_miss_func",
    "multi_turn_miss_param",
    "multi_turn_long_context",
]
DEFAULT_EVAL_DATA_DIR = "data/bfcl_v3"
DEFAULT_EVAL_RATIO = 0.1
DEFAULT_EVAL_SAMPLES = None
DEFAULT_EVAL_SEED = 0

ANNOUNCEMENT = "I have updated some more functions you can choose from. What about now?"
SYSTEM_PROMPT = (
    "You are a helpful assistant fulfilling the user's request in a tool-use environment.\n"
    "At each step, you will receive either the user's request/reply or the tool call results.\n"
    "- If you can proceed with the current information, select proper tools from the tool set and provide complete, valid parameters.\n"
    "- When you believe the task is completed, provide a direct and concise response to the user's original request.\n"
)
TASK_FILE_NAMES = (
    "{category}.json",
    "BFCL_v3_multi_turn_{category}.json",
    "BFCL_v4_multi_turn_{category}.json",
)
