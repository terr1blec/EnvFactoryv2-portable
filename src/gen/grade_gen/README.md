# GradeGen

GradeGen implements and qualifies an executable reward function for an accepted
task. Design's frozen `TaskSpec` supplies the shared check IDs and intents; the
user request remains authoritative. GradeGen uses three agents and the existing
public execution and Backward Judge path from QueryGen.

## Agents and qualification

New QueryGen proposals bind every check in `construction.evidence[check_id].binding` before
Review. The small strict contract has three operations: `rows_equal` (exact unordered typed
multiset), `rows_include` (required rows, extras allowed), and `unchanged` (complete protected
object/collection, optionally selected by relationship equality). Expected rows include complete
identity/value components and cite request spans, publicly exposed opening facts, or tool rules.
Review owns source authority, full clause coverage, exactness and supported alternatives. Its
clause ledger links each covered check to real frozen assertion IDs; a material coverage problem
blocks acceptance even without an invented counterexample. Context that determines the outcome
must retain its meaning, not be waived as an arbitrary field.
Malformed ledger containers remain output errors. Duplicate field listings are deduplicated;
missing/misowned projections, ignored mandatory fields and scope mismatches become blocking
Propose repair findings, not infrastructure aborts. Common namespace/index spelling cannot waive
coverage or cause a paid Review retry loop.


For bound tasks GradeAgent defines
`observe(check_id, assertion_id, trajectory, initial_state, final_state) -> list[dict]`.
The host injects `evaluate`, the frozen comparisons and per-check conjunction. Generated
observations cannot change expected rows or omit a declared field from comparison. Scoped
preservation runs in host code, using both snapshots to retain reparented members. Missing
captures and malformed producer containers are evaluator errors; missing business fields fail.
No derivation interface, rule language, extra agent or additional case allowance is introduced.
Selectors and derived decision facts remain generated Python and require semantic challenges.
Every observed row about a stored record carries that record's `"@record"` claim
(`table()` rows carry it). Selected values compare with exact JSON equality: strings keep case,
spacing and punctuation, Boolean values are not numbers, and equal finite numeric representations
are equivalent. Normalize only explicitly supported representations in the observer. Flatten a
declared unordered stable-ID collection into complete child rows; ordered wire payloads stay ordered.
Each binding may declare optional `unbound_fields` (`"Env.collection.field": reason`). Propose's
field-disposition lint includes supplied identities, nulls and nested business values. Review
must relate each required value to its actual subject, projection or independently derived
predicate; an unrelated field comparison or waiver cannot establish semantic coverage.
Runtime does not infer field coverage from observed output: correct dynamic mismatch predicates
return no rows, and such inference wrongly rejected valid generated-ID/version/time joins.
Generated unchosen fields are not automatic obligations; required values cannot be waived.

### Faithful counterpart receipt

Faithfully receiving a wire exported successfully in the same trajectory through the
counterpart's public import or receive tool is an accepted completion route. The request
may override this rule by reserving the counterpart to another actor or forbidding its
modification. Changed content, extra snapshot publication, reopened cases and counterpart
business decisions remain unauthorized.

Contrast automatically nominates a receipt challenge even when `allowed_variation` did
not list it. It matches cross-member export/report and import/receive tools by subject,
requires an unambiguous receiver whose full flat parameter set matches the exported wire,
and passes every field through a reference-result dependency. The challenge occupies one
of the existing three variation slots. A displaced authored variation is recorded, and
existing declared-route coverage requirements still apply. Ambiguous tools and unsupported
wire shapes receive no inferred permission. Already-received reference exports are skipped.

The existing public executor and replay run the challenge. Its isolated Backward Judge
receives the receipt policy but still evaluates public authority and every frozen check.
A whole-request-valid route rejected by frozen checks reaches existing contract-gap repair.
A prohibited, refused or unverified route remains rejected. GradeAgent must verify exact
wire provenance and the receiver's documented final effects before claiming receipt records.
No runtime tool-name whitelist, whole-member exemption, or change to collateral helpers is
introduced. New qualification changes; frozen reward source is not migrated or rewritten.

#### Offline receipt audit

Run the read-only audit against trusted local environment snapshots:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python tests/audit_gradegen_receipts.py /path/to/audit
```

The script replays calls in order against in-memory copies of the original environments,
checks returned results, and accepts only complete final business records explained by
faithful receipt transitions. Calls rejected before execution for nonexistent tools or
signature-invalid arguments are verified at that boundary and grant no receipt claim. It applies the executor's documented nullable-string transport
rule using the public schemas. Earlier unrelated changes and later same-record business
changes prevent a claim. It does not regenerate a grader or change original constraints.
The task-0004 reservation of TripDesk and FleetWatch is an explicit corpus-specific exclusion,
not a runtime request-text heuristic. Raw inputs and detailed output stay local.

Local audit results on the supplied 78 DS failures:

| Original family | Count | Receipt-adjusted result |
| --- | ---: | --- |
| Eight faithful-receipt tasks | 53 | All original unclaimed receipt changes explained |
| Explicit overreach | 24 | All retain business changes not explained by receipt; none becomes acceptable |
| task-0004, sample 3 | 1 | Additional AssistLine dispatch versions remain unclaimed |

The 24 overreach attempts have a historical reporting exception. Eight already list
unclaimed collateral. The other 16 have no original collateral entry and fail frozen
constraints instead (task-0031: 5, task-0736: 4, task-0934: 7). The audit reports these as
`no_original_collateral`, not as successful claims. All 24 retain receipt-only unclaimed
business changes, but that diagnostic does not replace a full grader's authorized source-side
claims. Original failing constraints remain unchanged. The script also checks all 105
original DS/Qwen successes across these 13 tasks; their original collateral remains passing.
All 78 selected failures replay without result divergence. No model or HPC call is made.

The offline regression in
[test_gradegen_receipts.py](../../../tests/test_gradegen_receipts.py) reproduces the
missing automatic challenge at baseline `07dbaff`, exercises the real host collateral
comparison on a reduced task-0236 shape, and rejects tampered receipts, extra counterpart
cases and explicitly reserved counterpart records. Judge labels in qualification tests are
stubbed; this is not a paid end-to-end generation run or a claim that old frozen rewards changed.

### Supported correction and representation routes

Authoring instructions request `supported_variations`, with an empty list when no concrete
public alternative is feasible. Each entry has
an `id`, a `kind` (`recovery` or `representation`), a `description`, and authoritative `sources`
using the same request, initial-state, or tool source shapes as assertions. For example:

```json
"supported_variations": [{
  "id": "discard_and_rebuild",
  "kind": "recovery",
  "description": "Discard an unpublished same-subject draft, then publish a correct replacement.",
  "sources": [{"kind": "tool", "tool": "desk_discard_draft"}]
}]
```

Contrast links an alternative to these declarations with `covers`, such as
`["standing/discard_and_rebuild"]`. Declared routes need different executed public-tool
behavior, a stable stored correction or representation difference, and an independent
whole-request verdict with every check passing. A claim, extra
read, rejected edit, duplicate, or unverified alternative does not establish coverage.
Missing coverage blocks qualification within the existing three-variation allowance.

These declarations do not change runtime comparisons. A correct binding compares effective
standing rather than counting harmless unpublished discarded drafts, verifies the final
business relationship without pinning every repair-history row, and leaves genuinely optional
presentation fields unbound. It still checks adverse history, exact business values and joins,
protected records, and explicit ordering or ever-sent or ever-published restrictions.
A supported route rejected by frozen checks remains a contract defect, not permission to
silently widen those checks.

The field remains optional in validation because evolution reuses frozen parent bindings
through the same proposal parser. Absence is preserved, not replaced with a new empty list.
Existing frozen reward source and receipts are not migrated, rewritten, or requalified.
Only subsequent qualification uses the new policy; declared routes require coverage.
The offline synthetic regressions are in
[test_gradegen_solution_shapes.py](../../../tests/test_gradegen_solution_shapes.py).
LegalClinic discarded drafts and CityMuseum optional presentation reproduce overstrict
projections. The supported BoxOffice household-only correction route already passes its
historical projection; it is a non-reproduction, not a reason to weaken correction checks.

1. **ContrastAgent** writes one development near-miss per check as an edit of the reference's
   call plan (keep, drop, change or add calls, plus the reply that follows), all in one response,
   executed by the host's plan executor (`execute_calls`). An edit that fails to execute, misses
   its target or is missing is redone once in a second edit response that names each failure; a
   check still without a near-miss is left to Audit. The same response writes up to three
   variation edits, each realizing a route a check's `allowed_variation` permits. A verified
   complete alternative is retained even when frozen checks reject it: its true false-check
   labels and actual failing targets reach the existing QueryGen contract-gap repair, rather
   than disappearing into `variation_rejections`. It supplies no legitimate negative coverage.
   Incomplete, unverified, refused or duplicate alternatives remain rejected, without another
   model call or case allowance. Every case replays and receives complete Boolean check
   labels from the Backward Judge, which sees the checks without `mistake`s and the frozen
   evidence bindings; an intended negative must fail overall and on its target check.
   ContrastAgent runs and is logged on QueryGen; its implementation is in GradeGen.
   QueryGen's `agent_settings.contrast` selects its model and execution settings.
   `contrast_edit` overrides the edit-packet settings; its model defaults to Contrast's.
   Older packets may also hold a paraphrase and a heldout negative; Contrast no longer builds
   them. Every case is visible: older packets' `heldout_*` cases count as visible evidence.
   An independently valid/check-negative case stops qualification before Grade authoring;
   the existing validated contract feedback goes to QueryGen without generating a module or
   spending Audit cases for an already established binding contradiction.
2. **GradeAgent** writes Python implementing the requested outcomes. It sees the checks, the
   request quote and public basis per check, the reference, the variations and the near-misses (tool use and
   state only). Graders read structured values only: final state and the tool calls. The
   final reply never reaches `evaluate()`, so there are no report checks (a stored packet with
   one is refused) and an edit that only changes the reply cannot be a negative. Requested
   answer facts are graded by the host, outside generated code (below). The host injects
   standard-library helpers ([helpers.py](helpers.py)) into every module: `calls` (decoded tool
   events, successful only by default), `table`, `same_records`, `delta`, `day`, `moment` and `verdict`. A module that
   redefines a helper or imports a text-matching module (`re`, `regex`, `fnmatch`, `difflib`) is
   rejected as an output-contract error.
   Each check derives independently sourced expected facts, selects observed facts and compares
   them. `same_records(rows, expected, fields)` compares an exact multiset of selected identity/value
   rows without losing duplicates; scope, source selection, ranges and permitted variation remain
   ordinary task-specific Python. Use inclusion instead when extras are permitted. `delta` retains
   missing/null and Boolean/numeric changes; executed tool errors may also have changed state.
   `table` indexes list rows by ID, or by position when IDs are missing or repeat.
   `delta` emits deterministic record/field order across workers. A payload-only `table`
   claim (`env=None`) resolves only when the collection/ID has one environment owner across
   both snapshots. `inactive_claims` checks the latest version and its current subject;
   an inactive historical version cannot authorize an active current record.
3. **Deterministic validation** compiles the code, validates the fixed check contract,
   and runs it on the visible evidence and the no-op attempt. A module that fails to
   compile, breaks the contract or crashes on visible evidence is returned to GradeAgent
   as an output-contract retry in the same session; it spends no repair. Check and no-op
   disagreements with the accepted labels go to bounded repair. Every check is compared on every
   case, since every subgoal contributes to reward. Definite defects are repaired first.
   If only negative-case non-target subgoal disagreements (`label_dispute`) remain,
   qualification stops with QueryGen-owned feedback without another Python repair;
   automatic adjudication is not added. The judged reference must pass the closed-world check:
   a module whose observed rows leave a reference change unclaimed is an output-contract retry.
   A Judge-accepted case the closed world rejects is a `collateral_mismatch` for repair.
   Repairs remain bounded by `max_repairs`; a repeated Boolean disagreement alone is not proof
   of no progress, so it no longer ends repair before that cap.
4. **AuditAgent** checks the contract and proposes executable tests. Once the code agrees
   with all visible evidence, it reads the implementation (without the injected helpers) and
   proposes executable challenges, each with `expect: fail` (a realistic wrong solution the code
   may pass) or `expect: pass` (a correct alternative it may fail), kept on the case as
   `audit_expect`. It can instead report a request-quoted `contract_finding`, which stops
   qualification for QueryGen contract review without changing frozen bindings or counting
   as an executed case. The budget is three cases per task, plus one for each check Contrast left
   without a near-miss (replacing the old rollout fallback). Audit is told which checks still lack
   an executed negative and covers those first; it is asked again until an admitted case has tested
   the current implementation and every check has an executed negative, or the budget is spent. Empty answers
   without this evidence are output-contract retries. Audit may supply a direct reference-plan
   edit using kept call IDs, changed public calls and `$from` dependencies. The existing executor
   runs and replays it before independent Judge labels; no extra edit-author model runs. The whole
   edit packet is checked for public tools, canonical plan IDs, argument shape and ordered result
   dependencies before any case executes. Malformed packets use the existing output retry and
   spend no execution attempts; omitting all calls remains a valid negative edit. Omit the edit
   for an adaptive rollout. Executed invalid or refused cases spend budget without coverage.
   If a direct plan fails before judging and exhausts the allowance without testing the current
   bound implementation, it may receive one replacement for that implementation. The rejected
   attempt remains counted; repeated failures cannot add replacements. Replay failures,
   duplicates and missed negative targets receive none. A case without complete labels, or duplicating the actual events/state of
   an earlier case, is recorded in `audit_rejections`. Transport IDs and final replies cannot make
   duplicate evidence fresh; exact JSON comparison keeps Boolean and numeric mutations distinct.
   The host records the bound grader hash in each Audit case. Old cases remain
   regression evidence after repair. Every permitted implementation repair retains at least
   one remaining fresh Audit opportunity, including the final repair; `max_repairs` and the single
   pre-Judge replacement per bound implementation bound growth.
   Evidence for an identical bound source can be reused without another Audit call.
5. **Final qualification** requires full per-check agreement, an executed Judge-labeled negative
   aimed at every check, and an admitted Audit case against the final bound grader hash.
   Refused or unrealized attacks never waive negative coverage. Budget exhaustion without
   final-source evidence leaves the task unqualified. Variation cases are visible from the first
   implementation; a post-repair Audit is fresh to that version, not an independent held-out
   benchmark or proof of semantic correctness.

The configured implementation repair budget is three. Output-contract retries
are a separate mechanism: producers keep their session, while auditors and judges
restart with the task and rejection feedback.
Grade's unsupported exit is `<grade>{"unsupported_contract": {"quote": "actual request words",
"problem": "concrete frozen-binding defect and public evidence"}}</grade>`. Audit uses the same
quote/problem under `contract_finding`. Both preserve QueryGen-owned structured feedback; neither
changes the request/reference or grants negative coverage. Syntax/observer defects and corrupt
world/reference data are not binding repairs.


Tool events reach graders normalized as `{call_id, name, arguments, result, ok}`, with the final
reply removed; `ok` is the host's success verdict (`src/utils/tool_result.is_tool_error`), the same at generation and RL time.

## Reliability boundaries

### Why did validation let problematic graders survive?

Compilation, hashes and one negative per check established agreement with a frozen contract,
not that the contract covered every requested dimension. Propose could mark required meaning
unbound, Review could accept a broad check title or downgrade its own missing-predicate finding,
and Audit could test an already-covered dimension. A replay can also reproduce corrupt gold.
Assertion-linked Review, blocking material findings and independent whole-request verdicts now
address those gaps; Audit targets untested fields, joins, source/order and valid alternatives.

### Why were the implemented graders unreliable?

Host text folding weakened exact signatures/identities and copies. Ordered nested-list equality
could penalize valid stable-ID permutations. Generated selectors and derived predicates can still
omit a required subject, source or order even when the module compiles. Exact value semantics and
child-row observations address comparison errors; authentic positive/negative cases challenge the
generated predicate. QueryGen reviews contract gaps when a grader accepts an unmet request or
frozen check labels exclude an independently whole-request-correct route. Ordinary per-check
code/label disagreements remain implementation or label repairs.

The retained gates are execution/replay, no-op labels, full Boolean vectors, aimed negatives,
collateral protection and final-source Audit. Finite passing evidence is not universal fidelity
certification. No runtime NLP, predicate DSL, extra agent or expanded case/repair budget is added.

Qualification also checks repeated existing inputs, reference → negative → reference, and
one fresh compilation against complete vectors, scalar reward and collateral outcome. Healthy
qualification uses at most `4N + 3` evaluations for `N` existing no-op/admitted inputs, including
their baseline evaluations; it stops at the first replay defect. This is offline CPU work,
not additional model cases or rollout workers. `verdict()` requires literal Boolean flags.


## Requested answer facts

Some requests ask to be told facts: a worksheet of order references with gross amounts and
states, or the instant a read was taken. A correct state with a reply that omits them used to
earn full credit. Such a binding now adds an optional `answer_facts` list. Each item names a
`rows_equal`/`rows_include` assertion of the same binding that has literal expected rows, quotes
the request words asking to be told, names the `key` field identifying each row (`null` only
for a one-row summary with no `id` field), and types each requested field as `id`, `status`, `instant` or
`amount:<ISO code>`:

```json
"answer_facts": [{"assertion": "worksheet_rows",
                  "quote": "each attributed order reference with its gross USD and its current order state",
                  "key": "order_reference",
                  "fields": {"order_reference": "id", "total_usd": "amount:USD", "status": "status"}}]
```

- **Authoring.** [bindings.py](bindings.py) validates the shape, the quote and every frozen
  value (finite amounts, instants with an explicit zone, unique keys). It also refuses facts a
  reply could not tell apart: two amounts in one currency, two statuses or two instants for the
  same rows, or identifiers whose values overlap, whether in one item, two items, or items of
  two checks (`validate_binding_paths` checks the whole packet). A `null` key reads the whole
  reply, so its types may not appear in any other item. Review lists the facts
  each sentence asks for in `answer_fields`; a listed field without an `answer_facts` item
  blocks, as does an authored answer fact absent from that inventory. New Review responses also
  inventory each requested reply obligation in `reply_obligations`, independently of the mapped
  fields. An obligation classified as `facts` needs nonempty `answer_fields`. An obligation
  classified as `unsupported` blocks the task at Design even when every state assertion passes.
  Explanations, reasons, counts, and other untyped deliverables are unsupported, not implicitly
  covered by a state check. An action alone cannot require the reply to repeat its stored fields.
  Propose's reference reply must state the requested facts: the host checks the executed reply before
  Review, and GradeGen's `validate_context` refuses a reference reply that omits them.
- **Frozen artifact.** `bind_grade_spec` injects the projected expected rows as the host literal
  `_gg_delivery`. The runtime reads that literal from the source text, not from module state, and
  a generated module cannot define `_gg_*` names. The observer never receives the reply, even
  for independent evaluation with `include_final_reply=True`.
- **Scoring.** `GradeFCN.evaluate` takes the final reply from the trajectory it already
  receives and records `GradeReport.delivery`. Delivery is one more unit of credit:
  `reward = (passed subgoals + delivered) / (subgoals + 1)`, success needs it, and constraints
  and collateral still zero the reward. A missing reply fails delivery. Slime now appends the
  completed rollout's visible closing message (reasoning removed) to `executed_trajectory`;
  toolagent evaluation already supplies `final_reply`. Qualification compares Judge labels with
  `GradeReport.state_success`, so check vectors and probes keep their state meaning.
- **Matching.** Wording, order and layout are free; facts are associated per row. A line with
  one row key is that row's scope. A list item holding only the key also takes the more indented
  lines below it, up to a blank line or another row key. On a line with several row keys, the
  row's scope is the sentence, semicolon clause or comma clause holding only its key, so facts
  may come before or after the key (`$190 open ORD-7101, $75 open ORD-7103`); a field that
  clause leaves unstated is read from the key up to the clause of the next key. A nearer scope
  stating a value decides that field; continuation lines never override it. A scope stating two
  values for one field fails, and every mention of a row must agree, so listing a row twice
  with different values fails. Identifiers match case-insensitively at token boundaries
  (`ORD-71050` and `ORD-7105-B` do not match `ORD-7105`); a numeric identifier inside a
  currency-marked amount (`$190`) is the amount, not the key. Statuses ignore case and
  `_`/`-`/space differences; a status right after `not`, `no longer`, `never` or `n't` counts as
  denied. Amounts compare as signed decimals in the frozen currency: the value or its markdown
  table header must carry the currency mark and no other, `$` means USD, commas group
  thousands, and only an attached minus is a sign. Instants need a date, a time and a zone
  (`Z`, `UTC`, offsets or US zone abbreviations) and compare as UTC instants. Inline `**bold**`,
  `*italic*` and `` `code` `` marks are dropped before matching.
- **Limits.** Values before their keys joined by `and` on one clause, rows split across lines
  without the list layout, an amount wrapped in parentheses (accounting negative or aside),
  other negation wording, `_underscore_` emphasis, non-USD `$`, bare numbers outside a
  currency-headed table, times without a date or zone, and extra rows the reply adds are not
  supported or not detected; unsupported shapes fail rather than guess. A row mentioned with
  an unrelated second amount, status or instant of the same kind (`$190, refunded $75`) also
  fails; a total outside the row's scope does not.
  Answer facts copy literal expected rows, so dynamic `expected=[]` assertions and values a
  supported route may change cannot be delivered facts. Only plain identifiers, statuses,
  amounts and instants are typed; counts and other quantities are not.
  Review's inventory and classification remain semantic model judgments. The host enforces the
  declared inventory, not natural-language entailment, so an incorrectly empty inventory can
  still miss a reply requirement. Offline tests establish rejection of declared unsupported
  obligations and delivery scoring for typed facts, not universal detection of every explanation.
- **Compatibility.** Bindings without `answer_facts` bind and score as before, and saved
  graders, receipts and identities are not regenerated. The contract applies only to tasks
  generated after this change, recorded under GradeGen policy 13; its real effect on reward quality needs a next-generation
  comparison, not this offline evidence.

## Evidence and integration

[evidence.py](evidence.py) adapts QueryGen's accepted candidate, attaches the public
audit runner, and persists construction evidence. Contrast cases, `audit_cases`, grader reports, final feedback, validation findings
and qualification identities are retained for review. Evidence digests protect the
qualification record, including executed audit cases and the no-op rationale;
`audit_rejections` retains rejection diagnostics, not the full rejected state captures.
Error-returning calls retain their environment state in the fixed evidence scope. Audit captures
must be complete; changed state outside that scope is rejected rather than silently removed.
Unchanged outside state may be narrowed while retaining the full tool trajectory.

New bound qualifications use `policy_version: 13`; unbound regeneration uses version 5.
Version 13 adds requested answer-fact delivery to reproducibility, exact comparisons, semantic
case uniqueness, field-linked Review, whole-request verdicts and the bounded bulk-claim probe.
Existing embedded helpers and receipts are not retagged or silently repaired:
- **Closed world.** Any record an attempt adds, changes or removes must be claimed by an observed
  row of some `rows_*` assertion (its `"@record"`); otherwise it fails the attempt like a violated
  constraint (`GradeReport.collateral`). Bookkeeping fields, append-only logs and `_gg_drift`, what
  the environments change merely on opening, are exempt. List collections without unique IDs are
  keyed by position. Version 8 instead learned an allowlist from accepted cases and let new records
  through in any collection an accepted case also added to.
- **Chosen fields.** The authoring lint includes call-supplied nulls, identities and nested
  values, but field ownership and dynamic source predicates still require semantic Review and
  native challenges. No heuristic runtime field-inference gate or automatic draft/history
  exemption is introduced. Supported alternatives must fit the actual binding.

- **Whole-request gaps.** The Backward Judge returns `request_satisfied` beside the check vector. A
  reference with a gap goes back to Propose; a check-passing reference/case with a missing or malformed
  whole-request verdict is unverified. An admitted case whose actual grader succeeds while the request
  is unmet is a `contract_gap`, which stops qualification for QueryGen contract review.
  An independently whole-request-correct case rejected by the frozen check vector is also a
  `contract_gap`, even if the grader agrees with that vector. Qualification stops before further
  Audit or implementation repair; QueryGen reviews scope and allowed variation within the existing
  binding-repair cap.

RL export requires the literal trusted flag, valid judged reference and matching source,
contract, grade specification, evidence and input receipts. Frozen candidate inputs are
recomputed once per selected eligible turn after environment path/hash verification. Current
or ambiguous material negative assessments block admission; an unbound or stale review cannot
certify a replacement source. Policy versions are provenance, not a version whitelist.
A hash-valid receipt cannot certify checks that reject an admitted whole-request-correct case
(`overrestrictive_contract`). Both Contrast and Audit evidence are checked offline; this adds no
reward-time inference or policy-version whitelist.
Tool schemas are part of the frozen input identity. A host schema-generation change can
invalidate historical export receipts even when their sources still replay and grade
identically; those receipts require fresh qualification, not a hash waiver.
Pass `--source_exclusions_path` to consume a source-bound quarantine report; original task and
reward files remain unchanged. Exported metadata and the manifest preserve identity and curation.

Standalone callers must provide `GradeGenContext.audit_case_runner` using a verified
public execution path. QueryGen supplies that runner while building fresh Contrast
evidence and qualifying each task; contract binding repairs repeat candidate judging
and the full qualification path.

[QueryGen](../query_gen/README.md) commits the accepted reference state even if grading
fails, preserving a diagnostic task. Export verifies saved qualification identity without
rerunning model qualification. Keep validity, qualification and independently demonstrated
reward fidelity separate; identity checks alone cannot establish semantic correctness.

## Files

| File | Responsibility |
|---|---|
| [__init__.py](__init__.py) | Config/context, agent setup, implementation, Audit, and qualification loop |
| [contrast.py](contrast.py) | Near-miss and variation plan edits with one near-miss redo, Audit rollouts, and admission |
| [evidence.py](evidence.py) | QueryGen adapter, executable Audit callback, persistence, and identities |
| [grade.py](grade.py) | Grader specification, helper injection, compilation, and evaluation |
| [bindings.py](bindings.py) | Strict compact assertion parameters and opening-path validation |
| [helpers.py](helpers.py) | Standard-library helpers injected verbatim into every grade module |
| [state.py](state.py) | Parsing, coverage, evaluation, and case admission |
| [prompts.py](prompts.py) | Agent contracts and refinement instructions |
