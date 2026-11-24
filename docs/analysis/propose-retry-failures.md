# Repeated Propose failures in the tasks_xhy capture

The goal is to lower repeated hard-block costs without stopping repairable proposals. The capture supports narrow context retention, but does not establish token savings for an exact-repeat guard. It contains no repeated explicit rejection with the same reason and whitespace-normalized evidence within a phase.

## Evidence and reproduction

The [analyzer](<../../scripts/analysis/propose_retry_analysis.py>) reads only JSON logs and the existing [usage appendix](</tmp/envfactoryv2-tasks-xhy-analysis/usage.csv>). It imports no environment, grader, generator, or model client. It makes no network calls.

```bash
python scripts/analysis/propose_retry_analysis.py \
  --root /tmp/tasks_xhy \
  --usage /tmp/envfactoryv2-tasks-xhy-analysis/usage.csv \
  --output /tmp/propose-retry-analysis/report.json
```

The local [machine-readable report](</tmp/propose-retry-analysis/report.json>) includes per-entry source paths, bucket names, token counts, correction edges, and repeated-reason sequences. The [earlier corpus analysis](</tmp/envfactoryv2-tasks-xhy-analysis.md#L90-L116>) explains the capture's billing and snapshot limits. The current [QueryGen contract](<../../src/gen/query_gen/README.md#L21-L25>) distinguishes construction budgets from output retries; the historical capture predates current changes.

The data shape is one finalized log, containing agent buckets, containing output entries. Each entry has aggregated usage and may contain many requests. The analyzer keeps entries, bucket-last outputs, and correction edges separate.

## Denominators

| Quantity | Observed count |
|---|---:|
| Finalized QueryGen files with Propose entries | 92 |
| Propose buckets | 751 |
| Propose output entries | 1,431 |
| Recorded requests inside Propose usage | 11,118 |
| Within-bucket successor entries with correction feedback | 680 |
| Explicit rejection entries | 69 |
| All finalized tokens, every stage | 1,089,335,144 |
| Finalized QueryGen tokens | 992,622,602 |
| Finalized Propose tokens | 712,459,345 |

The analyzer checks exact equality of finalized Propose token totals and of path/bucket/entry keys against the appendix. Propose is 65.40% of all finalized tokens. Input plus output defines total tokens; reasoning is already part of output.

The analyzer separately observes 200 Propose entries in 17 in-progress files with Propose usage. Their raw token sum is 129,587,950. These snapshots are excluded because overlap with finalized logs and other snapshots is unresolved. A QueryGen snapshot without Propose entries is not counted in that 17. These are capture states, not proof that a remote process is still running.

There is no request identity suitable for billing deduplication, no complete SDK retry ledger, and no usable price. Requests are not rejected outputs. Neither repeated output entries nor repeated tool refusals measure transport retries. Costs below are tokens, not money.

## Explicit rejection classes

These are the model's structured `rejection.reason` values, not inferred diagnoses. Every explicit rejection in this capture is the last entry of its bucket. The table attributes only that entry's usage.

| Reason | Entries | Tokens | Share of Propose tokens | Share of all finalized tokens |
|---|---:|---:|---:|---:|
| unsupported_transition | 41 | 36,241,698 | 5.09% | 3.33% |
| scope_contradiction | 14 | 11,179,342 | 1.57% | 1.03% |
| inaccessible_evidence | 9 | 6,178,342 | 0.87% | 0.57% |
| no_eligible_option | 4 | 1,593,552 | 0.22% | 0.15% |
| non_derivable_plan | 1 | 507,735 | 0.07% | 0.05% |
| Total | 69 | 55,700,669 | 7.82% | 5.11% |

A reason alone is not a stable blocker identity. For example, unsupported_transition includes an absent same-area delivery option, an empty signing-envelope shell, and a malformed approval instant. Those are different contracts and repair routes.

The local parser also sees 1,069 non-rejection JSON packets and 293 unparseable outputs. A non-rejection packet is not evidence of host acceptance or a qualified task. Unparseable means the recorded output does not parse under the script's strict proposal-tag extraction and JSON decoder. It does not independently prove the host's final classification. Trailing provider markup occurs in real samples.

## The largest repair feedback classes

For each successor entry in a bucket, its input contains host correction feedback about the preceding output. The table attributes the preceding entry's usage to that feedback class. It does not attribute the successor's tokens or prove that all preceding exploration was wasted.

| Feedback class | Correction edges | Preceding-entry tokens | Share of Propose tokens |
|---|---:|---:|---:|
| Written fields not compared or declared unbound | 302 | 149,683,717 | 21.01% |
| Missing Design check IDs in evidence | 117 | 89,476,766 | 12.56% |
| Invalid opening source or preservation paths | 106 | 73,107,905 | 10.26% |
| Request quote mismatch | 40 | 26,630,532 | 3.74% |
| Invalid JSON reported by host | 35 | 20,634,395 | 2.90% |
| Malformed unbound_fields map | 34 | 19,595,328 | 2.75% |
| Duplicate or invalid assertion IDs | 19 | 16,103,160 | 2.26% |
| Other contract corrections | 17 | 14,056,342 | 1.97% |
| Malformed unchanged assertion | 10 | 5,572,311 | 0.78% |

These are repairable contract or output failures. The classes are reproducible prefix classifications of feedback, not semantic equivalence of failures. A bucket can contain several classes. A single output can have several issues, but only the next recorded feedback is classified.

The same feedback class recurs beyond its first occurrence inside a bucket for 70 correction edges. Written-field coverage accounts for 38, missing check IDs for 18, invalid JSON for 6, opening bindings for 5, and request quotes for 3. Their preceding-entry tokens sum to 7,091,097, or 1.00% of Propose tokens. These totals are not measured avoidable tokens. Later feedback can identify a different field or check in the same class.

The first exploration entry can be large while later format corrections are small. Counting whole-bucket tokens against each correction would overcount and inflate the apparent opportunity. The separate bucket-last table in the machine-readable report attributes a bucket's entire usage once, by its final recorded output, and makes no causal claim.

## Repeated explicit rejection sequences

There are only two folder/phase/reason groups with more than one explicit rejection. Each has three entries. The counts below exclude the first entry and attribute only later rejected Propose entries.

| First-batch folder suffix | Phase index | Reason | Buckets | Beyond-first entries | Beyond-first tokens |
|---|---:|---|---|---:|---:|
| 0007 | 1 | no_eligible_option | 1:0, 1:1, 1:2 | 2 | 684,781 |
| 0056 | 1 | unsupported_transition | 1:0, 1:3, 1:5 | 2 | 1,203,064 |

Together these four entries account for 1,887,845 tokens, or 0.265% of finalized Propose tokens. This is descriptive repeated-reason attribution, not savings. Design, successful candidates, judges, evolution, and downstream costs between these rejections are not included.

The release-team sequence in folder 0007 concerns different proposed work whose obligations are already satisfied at opening. It does not contain repeated identical rejection evidence.

### PortfolioBook route reintroduced by evolution

The [0056 finalized log](</tmp/tasks_xhy/20261123_deepseek_v41_flash_1017_H100_64card_164643_f8fe7617_0056/logs/QueryGen/20261124_032305_design_deepseek_propose_deepseek.json>) contains the strongest repeated unsupported-route sequence. Source paths are also recorded verbatim in the report.

1. ProposeAgent:1:0 rejects applying a settlement to PortfolioBook. Reads and writes fail with `invalid_instant`, field `valid_until`.
2. DesignAgent:1:1 explicitly removes the book-of-record application. Propose produces a non-rejection settlement-only packet. That packet alone is not a qualification claim.
3. DesignAgent:1:3:evolve adds `book_of_record_settlement_application`. ProposeAgent:1:3 rejects the PortfolioBook leg again.
4. DesignAgent:1:4:evolve_r1 keeps PortfolioBook out of scope while widening supported SettlementDesk work.
5. DesignAgent:1:5:evolve reintroduces PortfolioBook. ProposeAgent:1:5 rejects it again.
6. DesignAgent:1:6:evolve_r1 returns no_change and explicitly cites prior PortfolioBook refusals.

The repeated public error shape is `invalid_instant` on `valid_until` when PortfolioBook traverses the approval chain. This is stronger evidence of the same route than the reason enum alone. However, the full specs and rejection explanations differ. The later explanation also identifies a specific date-only approval value. The analyzer does not execute the environment to independently verify that claimed cause.

### One unsupported obligation can be repaired

In the [0037 finalized log](</tmp/tasks_xhy/20261123_deepseek_v41_flash_1017_H100_64card_164643_f8fe7617_0037/logs/QueryGen/20261124_005943_design_deepseek_propose_deepseek.json>), ProposeAgent:1:0 rejects the required clean same-area address confirmation. Its evidence includes `outside_delivery_area` and the absence of a supported area-table entry. DesignAgent:1:1 revises the design and ProposeAgent:1:1 emits a non-rejection packet. Later entries perform output and binding repairs. A phase-wide stop on the initial reason would discard this observed repair path.

## Conservative stable identities

For the current construct_task invocation, an exact memory key can contain:

- A digest of the complete canonical `asdict(TaskSpec)` value, including check intents and preservation constraints.
- The explicit rejection reason enum.
- The complete evidence string, with whitespace normalization only.

All three must match. Do not strip record IDs, dates, statuses, tool names, error fields, or obligations. Do not treat paraphrases as equal. Do not merge malformed JSON, missing binding fields, quote corrections, execution failures, infrastructure errors, or SDK retries into explicit rejection memory. A newly revised spec must get its own budget.

Across all 69 explicit rejection entries, the analyzer finds zero duplicate folder/phase/reason/normalized-evidence identities. Therefore adding full-spec identity cannot produce a historical exact match either. This result is an upper bound on exact-match coverage and does not depend on reproducing historical TaskSpec deserialization. There is no evidence here of a historical third Propose that this exact guard would suppress.

A future structured blocker protocol could preserve more information than free prose. A candidate identity would need the frozen opening/input identity, bound check intent, environment and public tool, typed refusal code and field, and the constrained record/transition plus relevant prerequisites. A contract contradiction additionally needs the conflicting required effect and preservation projection. These fields are suggestions for future explicit evidence, not heuristics to recover automatically from the current explanations. An exploratory refusal after earlier writes does not prove impossibility from opening. A matching error code alone is insufficient.

Carrying a compact structured record of previous explicit rejections into later Propose calls can preserve context without declaring paraphrased evidence equal. That intervention's benefit remains unmeasured. Successful recovery, retained quality, and incremental token cost require a separately authorized evaluation.

## Sanitized historical fixture

The committed [historical fixture](<../../tests/fixtures/query_gen/hard_block_history.json>) contains the actual three PortfolioBook rejection packets paired with their full logged Design specs. It replaces the operator name and record identifiers consistently. It preserves public tool names, error codes, dates, business quantities, and the difference between the three specs. No environment source or full tool conversation is included.

Each entry has `expected_exact_memory_match_to_previous=false`. The file verifies that its three original logged-spec digests and three sanitized evidence strings are distinct. Its source metadata identifies folder 0056 and buckets 1:0, 1:3, and 1:5. The logged-spec digest is not asserted equal to the current runtime's canonical asdict digest.

This real sequence is suitable for a non-suppression regression. A positive exact-repeat regression must be a separate synthetic case, labeled synthetic, which repeats the same spec and exact rejection twice and asserts that a third identical invocation is skipped. It must not be described as a replay of an observed duplicate.

## Runtime behavior and offline replay

`construct_task` keeps a local map keyed by the full Design digest, explicit hard reason, and whitespace-normalized evidence. The second identical observation closes that exact Design. A later identical Design consumes its Design budget but sends no third Propose request. A different Design remains eligible. Memory does not cross separate construction calls, turns, or evolution children.

`propose` has a new optional `blocked_routes=""` keyword. The host sends JSON with a `hard_blocks` array separately from current-Design repair feedback. Each record contains category, Design digest and goal, evidence, candidate indices, count, and action. Prompt evidence uses the configured evidence-character limit. Identity and persisted construction metadata retain full evidence. Format errors and propose-owned judge findings retain their existing repair budgets.

Each closure, skipped closed Design, and existing repeated-world-crash stop writes an `early_route_stop` JSON log and candidate construction record. Fields identify category, reason, candidate, Design digest, count, scope, and action. The closure action is `close_exact_design`; an actual avoided Propose is `skip_closed_design`. The existing phase-level discard reasons remain unchanged.

The [offline comparison](<../../scripts/analysis/replay_propose_retries.py>) uses the real Propose prompt builder and rejection parser with one mocked model request per invocation. It compares the actual baseline coordinator with the changed coordinator. It imports no captured environments or graders and calls no model service.

```bash
git show 55c5e7fda1a69f191793fa560e4e0a45b0354c84:src/gen/query_gen/run.py > /tmp/propose-main-run.py
.venv/bin/python scripts/analysis/replay_propose_retries.py --baseline-run /tmp/propose-main-run.py
.venv/bin/python -m pytest tests/test_query_gen_hard_blocks.py tests/test_query_gen_construction.py
```

| Sequence | Main mock requests | Changed mock requests | Design calls on each side |
|---|---:|---:|---:|
| Three sanitized historical distinct rejections | 3 | 3 | 3 |
| Three synthetic identical rejections | 3 | 2 | 3 |

The historical fixture combines three nonadjacent failures, including two evolved Designs, into one simplified construction replay. It is not a replay of the original full lifecycle. The exact positive case is synthetic, not an observed duplicate. These are deterministic request counts, not timing, SDK request totals, token savings, or evidence of quality noninferiority. The captured historical sequence still requires a richer validated route identity to suppress repeats across paraphrases and different evolution children.

## Verification and limits

The report is deterministic for fixed input bytes. Verification checks appendix identity and token reconciliation, repeated-run output equality, outcome parsing, correction classification, and snapshot exclusion using isolated synthetic JSON. No raw environment or grader is imported or executed. No model API is called. Only the new analyzer, this document, and local scratch outputs are written.

The README CPU suite under Python 3.12.10 passes on clean main `55c5e7f` with 4,372 passed and 24 optional upstream-adapter skips. The changed run has 4,395 passed and the same 24 skips. JUnit node comparison shows every baseline outcome unchanged and all 23 added cases passing. Both runs have 166 warnings and zero failures or collection errors. Both use the same interpreter, requirements, and pinned Slime `269f46ad`. An initial archive-only baseline lacked Git metadata and is excluded from the comparison. Tests that read committed source need a Git checkout, not only exported files.

The capture does not prove recoverability or hardness of every rejection. Model-written explanations are evidence claims, not independent environment replay. It does not measure actual dollars, omitted provider requests, savings, quality noninferiority, or a new run's success rate. Fewer tokens alone are not success. Quality noninferiority requires a controlled comparison in the next generation batch.
