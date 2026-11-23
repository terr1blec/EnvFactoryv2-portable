"""BFCL v3 multi-turn eval constants."""

from __future__ import annotations

from pathlib import Path

BFCL_EVAL_NAME = "bfcl_v3"
DEFAULT_EVAL_CATEGORIES = [
    "multi_turn_base",
    "multi_turn_miss_func",
    "multi_turn_miss_param",
    "multi_turn_long_context",
]
DEFAULT_EVAL_DATA_DIR = str(Path(__file__).with_name("assets"))
DEFAULT_EVAL_RATIO = 0.1
DEFAULT_EVAL_SAMPLES = None
DEFAULT_EVAL_SEED = 0

# Upstream BFCL (bfcl_eval/constants/default_prompts.py and utils.py). Qwen's FC
# handler adds no system prompt; its multi-turn loop announces held-out
# functions with the prompting template below.
MAXIMUM_STEP_LIMIT = 20
ANNOUNCEMENT = "{functions}\nI have updated some more functions you can choose from. What about now?"
LANGUAGE_HINT = " Note that the provided function is in Python 3 syntax."
TASK_FILE_NAMES = (
    "{category}.json",
    "BFCL_v3_multi_turn_{category}.json",
    "BFCL_v4_multi_turn_{category}.json",
)
