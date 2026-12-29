"""CLI: python -m src.grade <task folders...> [--summary-path summary.json]."""
import argparse
import asyncio

from . import (
    DEFAULT_MAX_INPUT_CHARS,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_REASONING_EFFORT,
    REASONING_EFFORT_CHOICES,
    grade_paths,
)
from src.utils.mapping import PROVIDER_MAPPING


class _GradeParser(argparse.ArgumentParser):
    def parse_args(self, *args, **kwargs):
        options = super().parse_args(*args, **kwargs)
        if options.reasoning_effort is None and options.provider in ('deepseek', 'deepseek-pro'):
            options.reasoning_effort = DEFAULT_REASONING_EFFORT
        return options


def build_parser():
    parser = _GradeParser(
        description="Grade committed task phases in-place, saving tasks/<id>/<phase>/grade.json."
    )
    parser.add_argument("paths", nargs="+", help="Task roots, cohort folders, batches, or committed phases.")
    parser.add_argument("--output-dir", default=None,
                        help="Optional external cohort reports/cache; input bundles stay unchanged in this mode.")
    parser.add_argument("--summary-path", default=None,
                        help="Optional cohort summary JSON; grade.json is in-place unless --output-dir is set.")
    parser.add_argument("--provider", choices=PROVIDER_MAPPING, default="deepseek")
    parser.add_argument("--model", help="Literal model ID; overrides the provider's environment setting.")
    parser.add_argument("--endpoint", help="OpenAI-compatible base URL.")
    parser.add_argument("--api-key-env", help="Environment variable containing the API key.")
    parser.add_argument("--reasoning-effort", choices=REASONING_EFFORT_CHOICES,
                        default=None,
                        help="Default high for DeepSeek V4.1 Flash; 'none' omits the parameter. "
                             "Values the provider gateway refuses are rejected before any request.")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--max-input-chars", type=int, default=DEFAULT_MAX_INPUT_CHARS,
                        help="Character budget for the evidence packet and for the confirmation pass; "
                             "oversized evidence is incomplete, never silently truncated.")
    parser.add_argument("--max-output-tokens", type=int, default=DEFAULT_MAX_OUTPUT_TOKENS,
                        help="Completion budget, including model reasoning tokens.")
    parser.add_argument("--max-per-template", type=int, default=10,
                        help="Maximum tasks retained per identical (env_group, workflow, task_family) template in RL set.")
    parser.add_argument("--timeout", type=float, default=600, help="API request timeout in seconds.")
    parser.add_argument("--precheck-only", action="store_true", help="Check bundles without an API key or LLM calls.")
    parser.add_argument("--force", action="store_true", help="Ignore saved LLM judgments.")
    parser.add_argument("--retry-review", action="store_true", help="Re-evaluate tasks whose saved self_decision is review.")
    parser.add_argument("--skip-dependencies", action="store_true",
                        help="Only judge the explicitly named phase targets; keep their ancestors as read-only context.")
    parser.add_argument("--summarize-only", action="store_true",
                        help="Summarize existing grade.json files without API calls or mutation.")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if (args.concurrency < 1 or args.max_input_chars < 1 or args.max_output_tokens < 1
            or args.max_per_template < 1 or args.timeout <= 0):
        parser.error("concurrency, input/output/template budgets, and timeout must be positive")
    try:
        summary = asyncio.run(grade_paths(**vars(args)))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    extra = (f"; {summary['rejected_malformed_bundles']} malformed bundle(s) skipped"
             if summary.get("rejected_malformed_bundles") else "")
    print(f"{summary['selected']} selected; {summary['eval_eligible']} eval-eligible (passed); "
          f"{summary['rl_eligible']} RL-tier; {summary['sft_eligible']} SFT-safe; "
          f"{summary['excluded_low_quality']} low-quality excluded; "
          f"{summary['invalid_inputs']} invalid; {summary['review_needed']} review; "
          f"{summary['cached']} cached{extra}")
    if summary.get("output_dir"):
        print(f"Reports: {summary['output_dir']}; {summary['rl_training']['selected_count']} diverse RL tasks")
    if args.summary_path:
        print(f"Summary: {args.summary_path}")
    if args.summarize_only:
        print(f"Unavailable saved grades: {summary['unavailable_counts']}")
    raise SystemExit(1 if summary.get("corrupt_inputs", summary["invalid_inputs"]) else 0)


if __name__ == "__main__":
    main()
