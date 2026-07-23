"""Run the tool-framing experiment (see src/experiments/tool_framing).

Example:
    python scripts/run_tool_framing.py --scenario code --arms write_only write_edit --trials 4
"""

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.experiments.tool_framing import ARMS, SCENARIOS, run_experiment


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Tool-framing behavioral experiment.")
    parser.add_argument("--scenarios", nargs="+", choices=list(SCENARIOS), default=["code"])
    parser.add_argument("--arms", nargs="+", choices=list(ARMS), default=list(ARMS))
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--model", default="deepseek")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--max-turns", type=int, default=24)
    args = parser.parse_args()

    asyncio.run(run_experiment(
        args.scenarios, args.arms, args.trials,
        model_name=args.model, concurrency=args.concurrency, max_turns=args.max_turns,
    ))
