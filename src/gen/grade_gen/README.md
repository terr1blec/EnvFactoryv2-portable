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
Malformed actual citations retry Review, not Propose. Caller-controlled values are bounded
observations, not proof of mandatory meaning. Empty-set and preservation assertions do not pin
unrelated generated values; required literal values and relationships still need real comparisons.


For bound tasks GradeAgent defines
`observe(check_id, assertion_id, trajectory, initial_state, final_state) -> list[dict]`.
The host injects `evaluate`, the frozen comparisons and per-check conjunction. Generated
observations cannot change expected rows or omit a declared field from comparison. Scoped
preservation runs in host code, using both snapshots to retain reparented members. Missing
captures and malformed producer containers are evaluator errors; missing business fields fail.
No derivation interface, rule language, extra agent or additional case allowance is introduced.
Selectors and derived decision facts remain generated Python and require semantic challenges.
Every observed row about a stored record carries that record's source `"@record"` provenance
(`table()` rows carry it). Selected values compare with exact JSON equality: strings keep case,
spacing and punctuation, Boolean values are not numbers, and equal finite numeric representations
are equivalent. Normalize only explicitly supported representations in the observer. Row
assertions may declare `unordered_fields: [field, ...]` for list-valued projected fields whose
membership, not order, is required. Only those lists' outer membership is unordered; multiplicity,
Boolean/numeric distinctions, nested ordering and all other ordered payloads remain strict.
The field names must be unique projected fields, and their expected values must be lists.
New bindings do not author `unbound_fields`, and Review does not repeat waiver classifications.
The removed name/value/join heuristic could not prove coverage and pushed generated IDs and
incidental timestamps into literal pins. Review's mandatory-field ledger instead links each
required public value or relationship to its actual comparison, or explicitly records a gap.
Historical metadata remains inert: it grants no write permission, waives no required meaning,
and no longer suppresses sensitivity inspection. Cross-check subject overlap still requires
semantic judgment; a field merely being supplied by the reference does not make it mandatory.
Runtime does not infer field coverage from observed output: correct dynamic mismatch predicates
return no rows, and such inference wrongly rejected valid generated-ID/version/time joins.
Generated unchosen fields are not automatic obligations; required values cannot be waived.
Authoritative source-copy title/scope/body text is compared exactly when the request requires it;
this is not arbitrary prose interpretation. A writable argument is not a tool-enforced source copy.
Required new prose meaning, evidence relevance or recorded factual content with no independent
observable representation remains unsupported, not silently waived or checked with keywords.


Each newly authored binding also freezes `mutations`: a list of
`{env, collection, fields, create, delete, reason}` objects, or `[]` for observation-only checks.
`fields` contains unique JSON path arrays, for example `[["header", "appointment_time"]]`.
A path permits its descendants; `"*"` matches list indices only, not dictionary fields.
The host applies permissions only to record IDs selected by **that binding**. Observed `@record`
provenance selects contributing records. For permitted mutations without comparison facts, define
the optional `claim_records(check_id, trajectory, initial_state, final_state) -> list[record_ref]`,
where each reference is `[env, collection, record_id]` from `table()`. Define it once at module
scope without rebinding. The host invokes it once per check, independently of assertion success;
no dummy fact or extra comparison row is needed. Each invocation receives isolated input copies.
Both claim channels are deduplicated per check before applying frozen permissions. This
supports empty mismatch sets, unfinished drafts retaining earned partial credit, cancelled staging
and pre-issue voided history without turning any of them into completion. The selector must verify
actual subject/lifecycle/lineage and linked events. It cannot excuse forbidden real commitment/send
history or explicit never-attempted prohibitions. Nonexistent identities authorize no mutation.
Hook identities are mutation selections, not independently authenticated source facts: they are
not added to the fact report's `records` or its source-fidelity diagnostics. Existing observed
`@record` evidence remains unchanged and does not itself prove a field's source relationship.
For joined facts, `@record` may contain a list of record references; `@records` is not a supported
provenance channel. Do not mistake unrecognized extra row metadata for authenticated provenance.
Both channels use the same frozen field/create/delete permissions; neither grants record-wide
access. Read-only checks still permit no writes. Automatic revision/log/read effects need explicit
scoped permission too; there is no blanket inactive/history exemption. Only measured opening drift
is exempt. New bindings always enable collateral validation, even without an opening-drift map.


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
   labels from the Backward Judge, which sees request-grounded check intents, the authoritative
   request, opening state and executed evidence—not frozen bindings, expected rows or a preferred route.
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
   one is refused) and an edit that only changes the reply cannot be a negative. The host injects
   standard-library helpers ([helpers.py](helpers.py)) into every module: `calls` (decoded tool
   events, successful only by default), `table`, `same_records`, `delta`, `day`, `moment`, `instant`, `inactive_claims` and `verdict`. A module that
   redefines a helper or imports a text-matching module (`re`, `regex`, `fnmatch`, `difflib`) is
   rejected as an output-contract error.
   Each check derives independently sourced expected facts, selects observed facts and compares
   them. `same_records(rows, expected, fields, *, unordered_fields=())` compares an exact multiset of selected identity/value
   rows without losing duplicates; scope, source selection, ranges and permitted variation remain
   ordinary task-specific Python. Use inclusion instead when extras are permitted. `delta` retains
   missing/null and Boolean/numeric changes; executed tool errors may also have changed state.
   `table` indexes list rows by ID, or by position when IDs are missing or repeat.
   `delta` emits deterministic record/field order across workers. A payload-only `table`
   claim (`env=None`) resolves only when the collection/ID has one environment owner across
   both snapshots. `inactive_claims` checks the latest version and its current subject;
   an inactive historical version cannot authorize an active current record.
   `moment` retains microseconds; `instant` serializes it with UTC `isoformat()` for canonical JSON
   comparisons without lossy `strftime`. Equivalent offsets compare equal; fractional changes do
   not. Source-linked read times still require the actual producer event, not an arbitrary time
   within a permissible interval. Source selection and recovery legality remain authored semantics.
   Derived native views must match their producer's actual filtering/equivalence rules, not an
   approximate reimplementation. Join a recipient's explicit source ID/version, never its own
   revision as the source revision. Preserve source publication/read instants as source facts.
3. **Deterministic validation** compiles the code, validates the fixed check contract,
   and runs it on the visible evidence and the no-op attempt. A module that fails to
   compile, breaks the contract or crashes on visible evidence is returned to GradeAgent
   as an output-contract retry in the same session; it spends no repair. Every check is compared
   on every case, since every subgoal contributes to reward. Crashes, reproducibility failures
   and authenticated observation defects remain implementation repairs. A bound semantic
   disagreement is not itself proof of broken Python: it first reaches the bounded ownership
   diagnosis below. Resolved negative-case non-target subgoal disagreements (`label_dispute`)
   first receive the existing final-source Audit's opportunity to identify overcoupled bindings,
   within the unchanged case budget. A current-source admitted Audit or exhausted case budget
   ends that opportunity. Remaining label disputes retain QueryGen's saved-execution adjudication,
   without rebinding or rebuilding Contrast. Unresolved ownership with authenticated public evidence
   reaches bounded independent adjudication; unknown authority and unexplained conflicting verdicts
   remain blocked. No repair flips labels automatically or changes a truthful observer to fit a bad label.
   The judged reference must pass the closed-world check: a module whose observed rows leave
   a reference change unclaimed is an output-contract retry. A Judge-accepted case the closed
   world rejects is a `collateral_mismatch`. All implementation repairs remain bounded.
   The first executable opening/reference reports also check frozen preservation contradictions.
   A host `unchanged` failure on a positive control cannot be repaired by the observer. A no-op
   row comparison with the same stored identities and authenticated raw observed fields but
   incompatible expected values also reaches QueryGen as `contract_defect`, with `check_id`,
   assertion, expected and observed evidence. Empty selections, aliases and uncertain derivations
   do not prove this contradiction. The preflight runs before reference collateral retries;
   deterministic evaluation reuses the same finding function rather than a second interpreter.
   Implementation feedback retains its typed `kind` and `owner: grade_gen`.
4. **AuditAgent** diagnoses ambiguous bound disagreements and proposes executable tests.
   At most one diagnostic round per frozen binding consumes one unit of `max_repairs`, not
   an execution slot. It reports an existing request-quoted `contract_finding`, a concrete
   implementation violation, or an unresolved outcome. Contract defects go to QueryGen;
   unresolved outcomes stop unqualified rather than retrying a semantic opinion. Diagnostic
   responses are handled before executable-challenge requirements and cannot grant coverage
   or activate an implementation-repair case allowance. No new agent or configuration is added.
   When code agrees with visible evidence, Audit reads the implementation (without injected
   helpers) and proposes challenges with `expect: fail` (a realistic wrong solution the code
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
   Selected real-source differences become `observation_review` entries in the existing repair
   bank, not negative cases or proved bugs. Normal Audit must disposition every selected ID in
   one packet: supported normalization/derivation, implementation defect, quoted contract defect,
   or unresolved. Missing/duplicate/foreign IDs retry output atomically; unresolved stops. The
   host authenticates captured record/version locators, source values and code/fact quotations.
   Supported differences additionally cite an actual public request, opening or tool rule and may close on
   unchanged code. This authenticates evidence, not arbitrary derivation semantics. Contract
   defects return to QueryGen; proved defects retain repair, retained-case truth and fresh native
   final-source Audit. Matching labels or a new source hash cannot close a proved defect.
   Normal Audit can still diagnose additional captured record/event defects. Neither route grants
   negative coverage, changes labels, or adds a diagnostic executor, stage or case allowance.
   Focus display shares the existing observation/source allowances. Oversized records are marked
   as excerpts and later claims retain display space; omitted records are counted explicitly.
   Authentication and persisted quotation domains remain canonical and untruncated. Closure reads
   structured observations without serializing unrelated successful calls.
   Discretionary cases prioritize wrong producer instants (including fractional changes), lossy
   stored-source facts, permitted unfinished work retaining partial credit, supported recovery and
   aggregate consumption within the same allowance. These replace redundant cases, not add budgets
   or coverage gates. Whole-request-positive routes remain distinct from legitimate partial work;
   actual native cases and independent labels remain the qualification evidence.
   Recovery cases must distinguish an actual corrected wrong fact from gratuitous identical-fact
   supersession. One bad recovery example does not authorize banning all retired history. Existing
   slots also target concrete membership permutations and native-filter equivalence; no automatic
   global sorting/string folding or new case allowance is introduced.
5. **Final qualification** requires agreement with applicable independent evidence, an executed
   Judge-labeled negative aimed at every check and an admitted Audit case against the final bound
   grader hash, and resolution of retained semantic/implementation disputes. Refused/unrealized
   attacks never waive negative coverage. Exhaustion without required evidence leaves the task unqualified.
   Variations are visible from the first implementation; a post-repair Audit is fresh to that
   version, not an independent held-out benchmark or proof of semantic correctness.

The configured repair allowance is three, shared by implementation repairs and the optional
ownership-diagnosis round. Output-contract retries remain separate: producers keep their
session, while auditors and judges restart with the task and rejection feedback.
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
frozen check labels exclude an independently whole-request-correct route. Bound ambiguous
disagreements need evidence-backed ownership, not another attempt to fit the same labels.

The retained gates are execution/replay, no-op labels, full Boolean vectors, aimed negatives,
collateral protection and final-source Audit. Finite passing evidence is not universal fidelity
certification. No runtime NLP, predicate DSL, extra agent or expanded case/repair budget is added.

Qualification also checks repeated existing inputs, reference → negative → reference, and
one fresh compilation against complete vectors, scalar reward and collateral outcome. Reproducibility
checks use at most `4N + 3` evaluations for `N` existing no-op/admitted inputs, including their baseline
evaluations, and stop at the first replay defect. Observer probes have the separate shared allowance
below. This is offline CPU work, not additional model cases or rollout workers. `verdict()` requires literal Boolean flags.


## Evidence and integration

[evidence.py](evidence.py) adapts QueryGen's accepted candidate, attaches the public
audit runner, and persists construction evidence. Contrast cases, `audit_cases`, grader reports, final feedback, validation findings
and qualification identities are retained for review. Evidence digests protect the
qualification record, including executed audit cases and the no-op rationale;
`audit_rejections` retains rejection diagnostics and complete produced captures in the durable repair bank.
Error-returning calls retain their environment state in the fixed evidence scope. Audit captures
must be complete; changed state outside that scope is rejected rather than silently removed.
Unchanged outside state may be narrowed while retaining the full tool trajectory.
Narrowed states are rebuilt from the complete native capture when the evidence scope expands;
each supplied projection must equal that capture. Same-request inheritance recomputes inputs
using the predecessor's identity format and retains completed re-adjudications even if a later
provider call fails. Same-task context recreation restores the existing diagnostic probe allowance.

Normal Audit contract findings name every affected frozen `check_id` through `check_ids`, including
inherited checks; an empty list means a missing obligation with no existing check. Diagnostic-mode
findings retain their host-associated check IDs. Invalid IDs are rejected before ownership changes.
Same-binding diagnostics cannot reuse another input identity or a disappeared faulty code quote
to authorize speculative repair. An independently valid retained execution can close its diagnostic
without an invented check vector, but only with the existing evidenced final-source Audit disposition.
Current-fact quotations match the decoded `assertions` or `opening_sources` text shown in Audit,
not its JSON serialization wrapper. Live validation, recorded resolutions and receipt/export checks
use the same matcher; original evidence and implementation-source quotations remain exact.
Wrong-domain, stale or malformed quotations still block closure. The bounded packet puts compared
values before verbose field/waiver metadata; no larger diagnostic allowance or extra Audit case is added.


Bound qualifications use `policy_version: 25`; unbound regeneration remains at version 8.
Native Contrast and Audit captures freeze provenance before admission; retained and active evidence
must match the execution hash, frozen scope and current adjudication input. Independent semantic
verdicts and evidence-backed unknown resolution remain mandatory; decorative route/waiver attestations do not.
Existing embedded helpers and receipts are not retagged or silently repaired:
- **Closed world.** Every changed nested record path, creation and deletion must fit a frozen
  mutation permission activated by that binding's observed or explicitly selected identities; otherwise the attempt
  fails like a violated constraint (`GradeReport.collateral`). Protected sibling fields and
  parent shapes remain protected. Opening drift exempts exact changed paths and exact captured
  added rows, never all siblings or future additions in the same collection. List collections
  without unique IDs are keyed by position; version histories require explicit path/lifecycle scope.
  Authoring rejects demonstrably unindexed mutation paths on known version-list records before
  paid review. Explicit list indices/wildcards and future fields remain allowed; absent, empty or
  mixed collections do not establish a shape. This does not broaden runtime permissions.
- **Chosen fields.** The authoring lint includes call-supplied nulls, identities and nested
  values, but field ownership and dynamic source predicates still require semantic Review and
  native challenges. No heuristic runtime field-inference gate or automatic draft/history
  exemption is introduced. Supported alternatives must fit the actual binding.
- **Observer source fidelity.** Comparison reports retain row `@record` claims beside their
  projected values. Every reference, no-op, active Audit and retained positive/negative case is
  inspected independently of semantic labels. A uniquely resolved source plus an otherwise
  matching same-name row projection that fabricates a null identity over a live non-null value
  is a blocking `observer_source_mismatch`; available bounded response probes disambiguate
  responsive derivations before blocking. This catches the executed vendor-tagged accounting case; it is
  not a proof of arbitrary Python semantics. `@record` alone is not a field mapping. Aliases,
  aggregation, blank identities and normalized instants are not forced to equal a raw row.
  At most three distinct unambiguous compared-field discrepancies are selected into the repair
  bank across the task's existing Audit lifecycle, prioritizing identities, versions, sources
  and times. Repeated occurrences share one candidate; its native attempt and original source
  identity remain intact. Ambiguous locators and candidates outside the bounded packet stay
  explicitly uninspected. Boolean differences remain eligible: factual flags and supported
  Boolean derivations require the same evidenced Audit distinction as other selected values.
  Same-request rebinding retains original facts; every closure binds the current input, binding
  and implementation. Shared `diagnostic_blockers` enforces the same live and receipt/export
  semantics. Old receipts are not retagged or universally excluded by the new policy number.
  Source comparisons inspect supplied compared rows; the field listing caps at 64 with omitted
  counts. Response/sensitivity probes retain the shared 16-field CPU allowance across reruns.
  Their exhaustion never erases proved null-identity defects or already selected candidates.
  Missing final-source evidence remains incomplete, never success by omission. These bounded
  mechanisms do not establish complete source, selector-history or semantic coverage.

- **Whole-request gaps.** The Backward Judge returns `request_satisfied` beside the check vector. A
  reference with a gap goes back to Propose; a check-passing reference/case with a missing or malformed
  whole-request verdict is unverified. An admitted case whose actual grader succeeds while the request
  is unmet is a `contract_gap`, which stops qualification for QueryGen contract review.
  An independently whole-request-correct case rejected by the frozen check vector is also a
  `contract_gap`, even if the grader agrees with that vector. Qualification stops before further
  Audit or implementation repair; QueryGen reviews scope and allowed variation within the existing
  binding-repair cap.

Same-request binding repair keeps executed Contrast and Audit witnesses, deduplicated by actual
tool events and final state rather than replies or transport IDs. The bank freezes the request,
opening world and public tool identity. Uncontested semantic/check labels can be reused only under
the same immutable request, intents, world, tools and execution. A disputed review is not reusable.
Binding-only repairs reuse the authenticated native Contrast bank instead of constructing a new
bank for unchanged public inputs. Valid alternatives and failed attempts remain regressions on the
new grader; input/scope authentication and the fresh final-source Audit gate are not bypassed.
Every prior review remains in history. An explicit correction names the erroneous review hashes,
correcting review, attempt/scope, and exact request/public-fact quotations in `semantic_resolutions`.
Authentic quotations establish provenance, not semantic entailment; the independent Judge must
explain the controlling evidence. Unknown authority and unexplained true/false conflicts stay
blocked. Old snapshots cannot roll back resolutions, and stale scopes or reopened failures block
final-source qualification. Evolution's replayed parent
attempt is retained under the child request as a negative witness, without spending current Audit slots.
Every applicable retained case is evaluated; a binding edit cannot erase its diagnosed witness.
Active Contrast/Audit lists alone determine current admission and execution allowance. A historical
Audit origin in the durable bank cannot promote that witness back into the active Audit list during
binding repair; it still gates the final source as retained regression evidence.
The same bank retains compact `diagnostics` separately from executed `cases`. Original
assertion/source facts, input/binding/source identities, diagnosis and subsequent resolutions
survive checkpoints and same-request repair. Matching labels cannot erase a dispute. Normal
final-source Audit must give a concrete disposition grounded in current assertions and source,
with an admitted executable Audit on that source; a bare approval is insufficient. A changed
binding/source cannot reuse the old disposition. Receipt validation enforces the same closure
before RL export. Diagnostics never count as executed negatives or consume native case slots.
Observer-truth diagnostics additionally retain the actual differing values. Closure must show the
diagnosed fact truthfully in the retained attempt and in an admitted native Audit on the repaired
source; unchanged faulty source, matching Booleans, unrelated Audit and stale dispositions cannot
close it. Source-backed common-setting partial credit remains valid without inventing a missing
model arm. Correction history, documented unordered representations and equivalent instants are
accepted only under their existing binding authority; action order remains an explicit compared
event position, and automatic recovery effects still need narrow mutation permissions.
Raw equality is enforced only for Audit's explicitly established `direct_copy` diagnoses. A
supported derivation or normalization instead needs changed material observations plus the
existing exact current-source/fact citations and explanation; this authenticates evidence, not
arbitrary Python semantics. Unchanged fabricated values and cosmetic source edits cannot close
either category. Reviewed rebinding may replace the original assertion entirely. Successful-call
evidence uses the existing JSON-decoding helper, and fresh witnesses use actual current claims
and the cited public tool/source path rather than prior call or row positions. These finite
controls are not a general provenance/relationship proof or a semantic correctness certificate.
True task evolution uses its existing applicability and parent-fails rules, not whole-request
equivalence with its parent.

Qualification feedback includes an evidence-derived quality profile: labeled positives/negatives,
unresolved labels, observed false accepts/rejects and hard-constraint leakage. These are counts on
the admitted development evidence, not an independently sampled population error estimate.
Backward's supplemental opening/change records are bounded. Omitted facts are unverified, not
absent; final-world reads cannot reconstruct a changed opening fact. A decisive missing fact must
yield an unknown whole-request verdict and block qualification unless executed/history evidence
independently establishes it. This is an adjudication requirement, not a blanket truncation veto.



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
The bundled [grade quarantine](../../data/grade_quarantine.json) blocks audited exact grader hashes,
not whole ecosystems or lifecycle IDs. Round 4 adds the captured CSV-digest defect, private number-
preservation exception, two unobservable communication obligations and section-order overconstraint.
Incorrect audited references are excluded from gold/SFT and dependent training history, including
the six-lifecycle pilot's incomplete July reconciliation. Replacement source/reference hashes are
not automatically excluded. No saved task or receipt is rewritten; external exclusions add to,
never remove, this baseline.
Exported metadata and the manifest preserve identity and curation.

Standalone callers must provide `GradeGenContext.audit_case_runner` using a verified
public execution path. QueryGen supplies that runner while building fresh Contrast
evidence and qualifying each task. Contract repairs revalidate their bindings and final source
while retaining authenticated same-request executions; unchanged captures are not re-created.

[QueryGen](../query_gen/README.md) commits the accepted reference state even if grading
fails, preserving a diagnostic task. Export verifies saved qualification identity without
rerunning model qualification. Keep validity, qualification and independently demonstrated
reward fidelity separate; identity checks alone cannot establish semantic correctness.

## Focused implementation verification

The new host boundary was exercised against saved native B0031 appointment-header and B0016
order-pricing captures. Both scoped valid controls passed; both recorded violations failed
collateral with reward zero and no evaluator errors. This verifies the affected record boundary,
not full-task requalification of the historical observers. Original graders were not rerun or
rewritten. The eight source exclusions and exact broken-reference exclusion were also checked
against the retained audit evidence. That initial verification preceded the model pilots; the
[post-audit pilot report](../../../docs/2026-11-24/analysis/qualityfix_pilot.md) records the later negative
quality results and containment. Finite regressions and development counts are not population guarantees.
Focused pytest verification covered mutation permissions, helper/runtime behavior, bindings,
repair banks, Contrast/Audit qualification, QueryGen construction and export quarantine.
The first batch passed 635 cases; all ten remaining contract-fixture failures were corrected
and passed in a targeted 23-case rerun. No runtime fix was replaced by a weakened regression.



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
