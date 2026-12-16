#!/usr/bin/env bash
# Lightweight standalone SGLang runtime setup for Qwen3.5 AutomationBench evaluation.
# Avoids installing the full Slime/Megatron RL stack on SFT+Eval GPU machines.
#
# Usage:
#   conda create -n sglang-eval python=3.12 -y
#   conda activate sglang-eval
#   bash scripts/eval/setup_sglang_eval.sh
set -euo pipefail
export PS1="${PS1:-}"

SGLANG_SPEC=${SGLANG_SPEC:-sglang[all]>=0.5.15}

echo "=== [1/3] Installing SGLang ($SGLANG_SPEC) + eval client deps ==="
pip install --upgrade pip
pip install "$SGLANG_SPEC" "openai>=1.60" "jsonschema>=4,<5" huggingface_hub hf_transfer

echo "=== [2/3] Verifying SGLang Qwen3.5 reasoning & tool-call parsers ==="
python - <<'PY'
import sglang
import torch
import transformers
from sglang.srt.function_call.function_call_parser import FunctionCallParser
from sglang.srt.reasoning_parser import ReasoningParser

print("sglang      :", sglang.__version__)
print("torch       :", torch.__version__, "| cuda:", torch.version.cuda)
print("transformers:", transformers.__version__)
assert "qwen3_coder" in FunctionCallParser.ToolCallParserEnum, (
    f"qwen3_coder parser missing; available={list(FunctionCallParser.ToolCallParserEnum)}"
)
assert "qwen3" in ReasoningParser.DetectorMap, (
    f"qwen3 reasoning parser missing; available={list(ReasoningParser.DetectorMap)}"
)
print("OK: qwen3_coder tool parser + qwen3 reasoning parser verified.")
PY

echo "=== [3/3] SGLang eval environment ready ==="
