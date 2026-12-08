"""CLI: python -m src.grade <task folders...> --output-dir outputs/grade/run."""
import argparse
import asyncio

from . import grade_paths
from src.utils.mapping import PROVIDER_MAPPING


def main():
    parser = argparse.ArgumentParser(description="Filter existing task phases with an LLM rubric judge.")
    parser.add_argument("paths", nargs="+", help="Task roots, cohort folders, batches, or committed phases.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--provider", choices=PROVIDER_MAPPING, default="deepseek")
    parser.add_argument("--model", help="Literal model ID; overrides the provider's environment setting.")
    parser.add_argument("--endpoint", help="OpenAI-compatible base URL.")
    parser.add_argument("--api-key-env", help="Environment variable containing the API key.")
    parser.add_argument("--reasoning-effort", choices=("low", "medium", "high"),
                        help="Optional; the chosen endpoint must support this parameter.")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--max-input-chars", type=int, default=400_000,
                        help="Oversized evidence is incomplete, never silently truncated.")
    parser.add_argument("--max-output-tokens", type=int, default=16384,
                        help="Completion budget, including model reasoning tokens.")
    parser.add_argument("--max-per-template", type=int, default=10,
                        help="Maximum tasks retained per identical (env_group, workflow, task_family) template in RL set.")
    parser.add_argument("--timeout", type=float, default=300, help="API request timeout in seconds.")
    parser.add_argument("--precheck-only", action="store_true", help="Check bundles without an API key or LLM calls.")
    parser.add_argument("--force", action="store_true", help="Ignore saved LLM judgments.")
    parser.add_argument("--retry-review", action="store_true", help="Re-evaluate tasks whose saved self_decision is review.")
    args = parser.parse_args()
    if (args.concurrency < 1 or args.max_input_chars < 1 or args.max_output_tokens < 1
            or args.max_per_template < 1 or args.timeout <= 0):
        parser.error("concurrency, input/output/template budgets, and timeout must be positive")
    try:
        summary = asyncio.run(grade_paths(**vars(args)))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    rl_count = (summary.get("rl_training") or {}).get("selected_count", 0)
    print(f"{summary['selected']} selected; {summary['retained']} retained; "
          f"{rl_count} high-quality RL tasks; "
          f"{summary['excluded_low_quality']} confirmed low-quality exclusions; "
          f"{summary['invalid_inputs']} invalid inputs; {summary['review_needed']} retained for review; "
          f"{summary['cached']} cached")
    print(f"Reports: {summary['output_dir']}")
    raise SystemExit(1 if summary.get("corrupt_inputs", summary["invalid_inputs"]) else 0)


if __name__ == "__main__":
    main()
