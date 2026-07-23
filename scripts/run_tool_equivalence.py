"""Run the tool-equivalence experiment (see src/experiments/tool_equivalence).

Example:
    python scripts/run_tool_equivalence.py --scenarios triage inventory staged --trials 8
"""

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.experiments.tool_equivalence import run_experiment
from src.experiments.tool_equivalence.scenarios import SCENARIOS


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Tool-equivalence behavioral experiment.")
    parser.add_argument("--scenarios", nargs="+", choices=list(SCENARIOS), default=list(SCENARIOS))
    parser.add_argument("--arms", nargs="+", default=None, help="Restrict to these arm names (default: all).")
    parser.add_argument("--trials", type=int, default=8)
    parser.add_argument("--model", default="deepseek")
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--max-turns", type=int, default=30)
    args = parser.parse_args()

    asyncio.run(run_experiment(
        args.scenarios, args.trials,
        arms=args.arms, model_name=args.model,
        concurrency=args.concurrency, max_turns=args.max_turns,
    ))
