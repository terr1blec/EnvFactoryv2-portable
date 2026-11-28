# Independent qualified-task yield, version 1

## Metric contract

The primary metric is the number of accepted, independently qualified, deduplicated **complete tasks** per million actual production pipeline tokens. It measures usable output, not the generator's acceptance count or a solver's score.

`yield = 1,000,000 × unique accepted independently qualified complete tasks / production tokens`

Production tokens are provider-reported prompt plus completion tokens across the entire frozen run scope. Include environment and scenario generation, query design, proposals, reference solving, construction judges, graders, repairs, retries, failures with returned usage, and discarded candidates. Supporting generation costs cannot be omitted because they serve several output tasks. Cached input remains input tokens. Reasoning is a completion subset, not another addend. Do not substitute tokenizer estimates for missing actual usage.

Separate extra independent review, solver evaluation, and regression evaluation costs under `evaluation`. A construction judge remains production even though it evaluates a candidate. Record the attribution before comparing variants. Monetary costs use the exact model's frozen per-million input, cached-input, and output prices through `src.utils.telemetry.cost`. No price, missing usage, or differing cache rates without cache counts gives unknown cost. Multiple currencies stay separate. Cost per qualified task uses the unique accepted independent count, never the number of generator passes. Evaluation cost remains separately visible and is not subtracted from production.

A null value means unknown or undefined. The tool emits no weighted estimate. Incomplete request capture, incomplete candidate coverage, missing independent labels, unresolved pipeline decisions, and stage-only experiments cannot establish the primary metric. With complete labels and a positive known token denominator, zero qualified output means zero yield. Cost per qualified output is undefined when that count is zero. Empty or zero token denominators are undefined.

## Evidence shape

The implementation is one offline module, [qualified_yield.py](<../../src/analysis/qualified_yield.py>). A manifest is the boundary between audited human evidence and deterministic accounting. It contains the following fields.

- `schema` is `1`. `cohort` is `heldout`, `targeted`, or `stage_only`. Use separate manifests and attributable budgets for ordinary holdout and targeted regression runs. Do not pool them or infer a population rate from targeted examples.
- `baseline_revision`, `protocol_version`, `seed`, and `budget` freeze the experiment. A historical unknown remains explicitly unknown. Record full generation revision, dirty-tree digest if relevant, model and decoding revisions, environment hashes, and token or monetary limits in `budget` metadata or its linked evidence.
- `producers` names all generating and construction-review identities. An independent reviewer cannot use one of these identities. This check catches direct reuse, not undisclosed aliases or institutional dependence.
- `sources` lists `{path, sha256, role}` for every production and evaluation log. Paths are relative to the manifest. Role is `production` or `evaluation`. Native logs contain the existing `_telemetry` agent-run rows. Legacy logs additionally need `stage`. Source bytes must match their frozen SHA256.
- `inventory_complete` and `candidate_inventory_complete` are explicit Boolean attestations. A true value requires the corresponding `inventory_evidence_sha256` or `candidate_inventory_evidence_sha256`. The audit evidence must establish the actual run boundary and inventory, not merely repeat this Boolean.
- `prices` uses the existing telemetry price-table schema. No prices are inferred from present-day defaults.
- `candidates` inventories every generated candidate, including rejects and abandoned output. Each row has unique `id`, `artifact_sha256`, `cluster_sha256`, Boolean `complete`, and `decision` in `accept`, `reject`, or `unresolved`.
- A candidate's optional `label` has `verdict` in `qualified`, `bad`, `unjudged`, or `protocol_error`. A qualified or bad label also needs `reviewer`, `independent: true`, `blinded: true`, `evidence_sha256`, and the exact `artifact_sha256`. Missing labels remain unjudged. A protocol failure is not a bad task.
- Optional `reconciliation: {source, snapshot}` validates an existing score reconciliation against current saved source on every run. Its summary is diagnostic only. Solver scores, strict success, and raw rewards never become independent task-quality labels.

The manifest attests artifact and review hashes. The tool does not inspect task content or authenticate the reviewer. Preserve the underlying artifacts and signed or access-controlled review records for audit. Changing a candidate requires a new hash and new label. Exact artifact hashes cannot belong to multiple dedup clusters. Independent labels within a cluster must agree or be adjudicated before accounting. Semantic deduplication is a separate blinded audit, not a lexical similarity threshold.

Request, run, and retry event identities union repeated telemetry snapshots and finalized logs. Conflicting identities abort, rather than keeping the first copy. Byte-identical source copies count once. A partial snapshot whose run differs from a final run also fails closed. Supply finalized consistent records rather than choosing a convenient conflicting copy. Legacy summaries lack request identities, so they provide stage observations only and always prevent an exact production denominator. Telemetry-backed summaries without their ledger are rejected.

`request_seconds_sum` is summed request duration, not elapsed pipeline wall time. Concurrent requests overlap. Legacy duration, failure counts, and per-request usage coverage are unknown. A legacy summary reporting 240 requests does not prove all 240 attempts returned usage. Observed tokens and recorded legacy cost estimates do not become complete totals.

## Independent qualification procedure

Two reviewers who did not generate, repair, or accept the candidate assess a frozen complete task. A complete task contains the solver-facing request, public tools and environment implementation, initial state, reference execution, and executable grader. Reviewers receive those artifacts but not the pipeline accept decision, variant name, construction critique, token cost, or the other reviewer's label. A separate adjudicator resolves disagreement after both labels are locked. The manifest reviewer identifies the adjudicated record, whose evidence binds both initial reviews and the resolution. Unresolved disagreement remains unjudged. Broken evidence delivery or reviewer unblinding is a protocol error.

A qualified label requires all of these checks.

1. The goal is feasible, unambiguous, and supported by facts discoverable through the public request and tools. Hidden grader text cannot supply a missing business rule.
2. Public rules establish which actions are legal and authorized. The reference performs no unauthorized write. A legitimate receipt is not mistaken for approval of an unsupported action.
3. The reference runs from the frozen initial state and reaches the requested outcome. For a claimed unique multi-step task, reviewers identify at least two causally necessary dependent steps and rule out a materially different valid outcome. More tool calls alone do not establish multi-step reasoning.
4. The grader accepts independent valid executions and rejects concrete wrong outcomes. Test ambiguity, legal acceptance, unauthorized actions, and the claimed dependency. Record false positive and false negative counterexamples. Review the grader against the public goal, not just against its author's reference.
5. The task and its grader are complete and replayable, and its semantic duplicate cluster is adjudicated. A standalone Review call or an environment-only experiment is not a generated complete task.

Pipeline acceptance alone satisfies none of these independent checks. A saved solver grade also does not establish that the task's grader or public specification is correct.

## Sampling and error denominators

Freeze the ordinary candidate population before sampling. Sort stable artifact identities, then use a dedicated `random.Random(1729)` instance for a reproducible permutation. Store the complete population, selected identities, sampling algorithm version, seed, inclusion probabilities, and immutable blind packets before labeling. Keep semantic duplicate clusters together and exclude any cluster used for directed development from the clean holdout.

Version 1 requires a census of independently judged candidates for exact yield. A random subset still gets observed counts, coverage, and conditional diagnostic error rates, but the population yield remains unknown. Do not fill unreviewed candidates with the pipeline decision. A future weighted estimator requires declared nonzero inclusion probabilities, cluster-level sampling weights, variance and confidence intervals, and nonresponse handling. This tool deliberately does not implement that estimator.

The output reports candidate-level `bad_release` as independently bad candidates accepted by the pipeline divided by all independently bad candidates. `good_rejection` is independently qualified candidates rejected by the pipeline divided by all independently qualified candidates. These denominators include duplicate candidates because they measure gate decisions, while yield deduplicates usable output. An unresolved pipeline decision stays in its independent class denominator and is counted separately in `verdicts`; it is neither acceptance nor rejection. Rates on incomplete independent coverage are conditional diagnostics, not population estimates. Zero class denominators give null rates. `unjudged` and `protocol_error` counts remain separate.

## Fixed comparison protocol

Freeze a baseline commit, complete input population, seed 1729, production budget, independent-review budget, decoding configuration, label rubric version, and artifact hashes before observing variant results. Use the same starting environment and input distribution. Run variants under the same production token cap, including failed and discarded work. Keep cost overflow and interrupted attempts in the ledger. Record actual spend even when the planned budget is exceeded. This accounting command never initiates such runs.

Publish both ordinary holdout and targeted regression results, with separate denominators and budgets. The directed set contains at least these cases, but these descriptions are protocol examples, not measured independent labels.

| Directed case | Required independent check |
| --- | --- |
| Ambiguous donation recipient | Two publicly plausible recipients must not silently become a unique expected answer. |
| Legitimate receipt acceptance | A matching, authorized incoming receipt is accepted without inventing a veto. |
| Unauthorized approval | Receipt transport does not authorize changing an approval or policy outside the user's authority. |
| Unique multi-step handoff | Public evidence fixes a prerequisite and its dependent state transition; skipping either fails for the stated reason. |

After tuning on a targeted case, do not promote it to ordinary holdout. New candidate content requires new independent labels. Comparing a new grader with old self-acceptance flags is not an effect estimate. Report the actual yield, class errors, label coverage, unknowns, and production and extra evaluation costs together. Do not choose a variant on observed yield when either denominator is unknown.

## Reproduce without model calls

From the repository root, run the checked-in historical stage baseline and synthetic hand calculation.

```bash
python3 -m src.analysis.qualified_yield tests/fixtures/qualified_yield/historical.manifest.json
python3 -m src.analysis.qualified_yield tests/fixtures/qualified_yield/synthetic/manifest.json
python3 -m unittest discover -s tests -p test_qualified_yield.py -v
python3 -m unittest discover -s tests -p test_score_reconciliation.py -v
```

See [the historical findings](<qualified-yield-baseline.md>) for expected observations. Outputs are deterministic JSON on stdout. Redirect into a new file outside the source run when retaining a report. The module reads only the files explicitly listed by the manifest; completeness cannot be inferred by scanning a convenient subset.

For a local private legacy source, export a usage-only projection. Preserve the original privately.

```bash
python3 -m src.analysis.qualified_yield --project-log /private/original.json --stage QueryGen > /separate/new-projection.json
```

The projection retains the original byte hash, stage, agent-name prefix, numeric usage counters, and recorded cost estimate. It excludes model endpoints, prompts, trajectories, bucket suffixes, and task identifiers. Inspect agent-name prefixes before publishing. Re-run this exact projection and compare bytes to verify a checked-in fixture against its private original. A source hash alone does not prove the historical log's completeness, execution revision, or authenticity.

## Minimum collection needed for a full baseline

- A sealed run manifest with generation revision, model and decoding configuration, all supporting-stage scopes, starting artifacts, budget, and start and stop records. Explain interrupted or hard-killed scopes.
- A request-ID ledger for every attempt, including errors, retries, discarded candidates, provider prompt and completion usage, optional reasoning and cache subsets, model, price snapshot, role, stage, and durations. Missing provider usage stays unknown.
- An immutable candidate inventory with every final and abandoned artifact, pipeline decision, semantic duplicate cluster, and complete-task status. Preserve the artifact bytes behind every hash.
- The ordinary holdout sampling inventory and separately frozen targeted cases, plus independent blind review packets, dual labels, adjudication, grader counterexamples, and evidence hashes.
- Extra review and evaluation ledgers and, when using saved solver scores, a source-validated reconciliation snapshot. Preserve training consumption as unknown unless separately evidenced.

No model or training launch is needed to run the accounting, verify fixtures, or report the currently missing baseline.
