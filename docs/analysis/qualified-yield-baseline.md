# Reproducible qualified-yield baseline

## A real stage-cost baseline is available; independent full-task yield is unknown

Five saved historical generation logs provide 69 legacy usage summaries reporting 240 requests and **8,147,553 observed tokens**. They do not provide a complete request ledger or independent task-quality labels. This is a traceable stage-cost observation, not a complete-task yield baseline. No model, grader, environment, or training process was launched to produce these findings.

The accounting baseline is fork/main `49b672806db4f608e92dbf1e731f25b97dca6ac3`, after the score-reconciliation interface merged. The historical generation revision, budget, retry inventory, elapsed time, independent label version, and request-usage coverage are unknown. The currently checked-out revision of an artifact's host repository does not establish its historical generation revision. Seed 1729 and protocol `independent-task-quality-v1` are frozen for future comparisons, not retroactively attributed to this historical run.

## Recalculate the stage observations

```bash
python3 -m src.analysis.qualified_yield tests/fixtures/qualified_yield/historical.manifest.json
```

The [historical manifest](<../../tests/fixtures/qualified_yield/historical.manifest.json>) pins five usage-only projections by byte hash. Each projection also carries its private original's SHA256. No original prompts, trajectories, task names, or content-bearing paths are published. A holder of the original can reproduce the projection with the command in [the protocol](<qualified-yield-protocol.md#reproduce-without-model-calls>) and compare bytes. Public reproduction verifies the projections and arithmetic, not private-source authenticity or capture completeness.

| Stage | Reported requests | Observed input | Observed output | Reasoning subset | Observed input + output | Recorded cost estimate, currency not encoded |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ScenGen | 3 | 43,601 | 92,026 | 62,409 | 135,627 | 0.060043494 |
| QueryGen | 227 | 6,012,754 | 795,507 | 701,182 | 6,808,261 | 0.649777428 |
| GradeGen | 10 | 906,695 | 296,970 | 261,690 | 1,203,665 | 0.226127370 |
| Total observed | 240 | 6,963,050 | 1,184,503 | 1,025,281 | 8,147,553 | 0.935948292 |

Reasoning is already in output. Adding it again would incorrectly produce 9,172,834 tokens. Recorded cache hits total 5,572,864 and misses total 1,390,186. They partition input, not additional spend. The cost column preserves historical numeric estimates; the legacy rows do not encode currency or a price snapshot, so the tool does not promote them into a priced production total or infer billing from current defaults.

All 69 saved summaries have numeric usage fields. There are zero request-ID telemetry records. Missing-usage coverage per request, failures, retries, total run cost, and durations remain unknown, not zero. Unreturned errors, hard kills, discarded output outside these five files, and other supporting runs cannot be ruled out. The instrumented `cost.production.requests` value of zero describes the absent modern ledger, not zero historical model requests. Use `legacy_stage_observations` for these historical observations.

### QueryGen Review is a stage, not a complete output

The saved ReviewAgent summaries report three calls, with token totals **33,431**, **70,103**, and **74,557**, totaling 178,091. Their combined input is 156,703 and output is 21,388. Their reasoning subset is 21,337. These are individual construction-review observations, not three independently qualified generated tasks.

The request mentioned a task-0236 single Review observation of 27,215 tokens. That original was not present in the available historical sources. **27,215 is an unverified reference, not a reproduced measurement in this report.** Even if its original becomes available, a single Review measurement cannot establish full-pipeline production cost or complete-task yield. The available five actual logs supply the required traceable stage baseline instead.

### Independent metrics remain unavailable

| Metric | Result | Missing evidence |
| --- | --- | --- |
| Exact actual production token denominator | Unknown | Complete attempt inventory and usage, including failures and discarded work |
| Unique independently qualified complete accepted tasks | Unknown | Frozen complete candidate inventory, semantic dedup adjudication, and independent blind labels |
| Qualified tasks per million production tokens | Unknown | Both preceding inputs |
| Bad-task release rate | Unknown, denominator 0 independently bad labels observed | Independent bad labels bound to pipeline decisions |
| Good-task rejection rate | Unknown, denominator 0 independently qualified labels observed | Independent qualified labels bound to pipeline decisions |
| Production cost per independently qualified output | Unknown | Complete priced production ledger and qualified count |
| Extra independent evaluation cost | Unknown | Separate review and evaluation ledger |
| Unjudged and protocol-error population counts | Unknown | Candidate inventory and review records; absent inventory is not a census of zero |

Internal generation acceptance and saved evaluation success do not replace any of these inputs. The report intentionally publishes no self-qualified yield proxy.

## Recalculate the synthetic hand example

```bash
python3 -m src.analysis.qualified_yield tests/fixtures/qualified_yield/synthetic/manifest.json
python3 -m unittest discover -s tests -p test_qualified_yield.py -v
```

The [synthetic manifest](<../../tests/fixtures/qualified_yield/synthetic/manifest.json>) contains no historical measurements. Five production attempts spend 120 + 50 + 80 + 150 + 100 = **500 tokens**. The 50-token attempt fails, the next retries, the 150-token attempt is discarded, and the final attempt represents supporting work. They all stay in the denominator. A snapshot repeats the first request and counts once. Separate evaluation spends 200 tokens and does not enter the production denominator. The 50 reasoning tokens are already within completion tokens.

Five independently labeled candidate decisions are synthetic attestations for arithmetic testing.

| Candidate | Independent label | Pipeline decision | Dedup cluster |
| --- | --- | --- | --- |
| A | Qualified | Accept | a |
| B | Qualified | Accept | a |
| C | Bad | Accept | b |
| D | Qualified | Reject | c |
| E | Bad | Reject | d |

The unique usable count is **1**, because A and B are duplicates and D was rejected. Yield is `1 × 1,000,000 / 500 = 2,000`. Bad release is `1 / 2 = 50%`. Good rejection is `1 / 3`, a candidate-level rate. With synthetic prices of one TEST currency unit per million input and output tokens, production costs 0.0005 TEST per usable unique output. Evaluation costs 0.0002 TEST separately. TEST is not a real invoice or price claim.

Removing the failed attempt's usage leaves 450 observed tokens but makes the exact denominator and yield unknown. Conflicting duplicate logs abort. An all-bad census produces known zero yield with a positive token denominator, but cost per qualified output is undefined. Zero token denominators produce null yield. Missing labels and protocol errors retain their own counts and cannot be silently treated as bad tasks. Tests also reject a stale source hash, stale label binding, pipeline-producer review identity, incomplete qualified artifact, split dedup identity for identical bytes, and stale score reconciliation.

## Next collection boundary

Use the [minimum collection list](<qualified-yield-protocol.md#minimum-collection-needed-for-a-full-baseline>) before collecting a full baseline. Ordinary holdout and targeted ambiguity, legitimate-receipt, authorization, and unique-multistep cases have separate frozen manifests and budgets. Neither the synthetic hand example nor the directed examples are empirical evidence about ordinary task quality. No model run is authorized merely to fill the unknown cells above.
