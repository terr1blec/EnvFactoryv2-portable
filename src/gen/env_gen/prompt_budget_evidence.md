# EnvGen prompt and correction evidence

This comparison measures prompt characters and offline controller behavior, not model
quality, token usage, latency, or provider billing. Actual quality and cost benefits
need a controlled comparison in the next batch of real generations. No model API was
called and no environment was generated for this change.

## Prompt characters

The baseline is `e630e5c7fdbfe6eb651b604eddf8a6ad253c01e7`. The changed side is
this PR. Both use the same 257 saved canonical environments, their saved Draft
sketches where available, research reports, and guidelines. This follows the audit's
p04 method, but captures the actual Research and Code stage builders instead of
reconstructing their prompt templates. The capture stops before agent execution.

| Prompt | Before, characters | After, characters |
| --- | ---: | ---: |
| Research, standalone | 179,489 | 179,489 |
| Research, assigned `Example` member without extra guidance | 179,489 | 162 |
| Initial Code, median across 257 environments | 83,663 | 69,466 |
| Initial Code, p90 | 109,308 | 89,200 |
| Initial Code, maximum | 151,789 | 122,565 |
| Initial Code, sum across 257 environments | 21,759,934 | 18,028,008 |

Member scope, shared contracts, and research guidance remain additional content on
both sides. The minimal member row isolates removal of the catalog. Tests verify
that supplied guidance survives and that the member builder never loads the catalog.
Standalone gap analysis is unchanged. Code retains every sketch value, with JSON
indentation removed. The Judge's complete sketch oracle is unchanged.

Run from either revision's repository root with the same utility:

```bash
python3 -m scripts.analysis.measure_envgen_prompt_sizes
```

The utility is added by this PR. To measure the baseline, copy the utility into a
separate checkout of the baseline before running it there. It reads saved library
artifacts and invokes stage builders with an agent-call capture. It does not initialize
a generator or send model requests. Character counts are deterministic;
these are not timing benchmarks or tokenizer estimates.

## Draft count tradeoff

`git log -S 'Aim for roughly' -- src/gen/env_gen/instructions.py` identifies
`edb420ba4d740ac1e9cc2e05e142bd7375c6f035`, which intentionally targeted 12 to 18
tools and shortened Draft and Code output chunks to avoid high-reasoning timeouts.
This PR removes only the numeric target in favor of business needs. It retains the
chunking instructions, configured ceilings, and the extra capacity for mandatory
handoff endpoints. There is no evidence that the recent target caused the existing
library's tool-count distribution, and removing it does not prove future diversity.

## Malformed Judge output

The audit p07b scenario uses twelve interaction steps and repeatedly returns no
usable results. The unmodified controller produced fourteen mocked requests and
eleven interactive correction prompts. The changed controller allows the initial
request and at most two format corrections across interactive rounds and finalization.
Exhaustion records an explicit format-budget error and an incomplete, non-PASS audit.

The regression suite also mixes missing blocks, invalid result arrays, and invalid
reuse claims. Missing live evidence keeps its existing separate allowance. A valid
failure is still a failure, rather than a format error or a discarded finding.

## Test environment

Tests run with Python 3.13.5, Pydantic 2.13.4, and openai-agents 0.18.2. README
recommends Python 3.12. The full README command is run under the audit's macOS
network-denial sandbox to prevent model calls. This sandbox also prevents the
visualization test from binding its loopback HTTP server. The Slime submodule is
uninitialized in this worktree.

Baseline `python3 -m pytest tests/ -ra` produced 3,758 passed, 12 failed, 24 skipped,
and 73 setup errors. Nine failures are existing Grade test doubles rejected by the
installed SDK. Two failures and all 73 errors need the absent Slime submodule. One
failure is the sandbox's loopback restriction. These are not a green full-suite run.
The changed run produced 3,781 passed, 12 failed, 24 skipped, and 73 setup errors.
Comparing the sorted `FAILED` and `ERROR` test IDs yields the same 85 IDs, with no
added or removed failures. The focused prompt-budget, default-state, and pipeline-contract
suites passed all 329 tests under the same network-denial sandbox.
