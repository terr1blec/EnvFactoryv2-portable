# QueryGen

QueryGen constructs one task for each lifecycle phase. Design authors a record-independent `TaskSpec` from the phase situation, opening inventory and host-checked complications. ScenGen's `plan.quality_target` supplies an advisory task family and presentation; it is not evidence that the resulting task realizes either. Propose discovers records through public tools, builds a replayable reference, and grounds each check in the request or an applicable public basis. Requests state meaningful outcomes, user-known facts and authorization without prescribing discoverable answers. Short requests, problem reports, briefs, forwarded messages, structured data, follow-ups and genuine checklists are supported. Routine work needs no artificial reasoning levers. The final reply remains ungraded: metadata notes, asserted physical observations and unsupported communication outcomes cannot substitute for actual supported work.

Review checks request/check coverage, public authority, supported alternatives, intent drift, naturalness and realized reasoning.
Backward Judge labels the executed outcomes; Forward Judge checks that material calls and arguments
follow from public evidence, including selection among discovered records.
Review and Forward run together first. Backward verifies the reference only if Forward passes
and Review accepts or reports only naturalness/lever-leak findings. A skipped Backward is recorded
as `status: skipped` with no verdict or check labels, never as a proposal defect; quality-only
candidates still receive full reference and no-op judging. Provider failure kinds and cancellation propagate
without being recast as backward findings.
Cancellation and programming errors cancel and join the other staged judge immediately;
an unrelated pending provider call cannot delay propagation.

Once these leave only presentation/lever diagnostics or no findings, Backward also labels a do-nothing attempt.
Already-satisfied subgoals become preservation constraints when other work remains; if every
subgoal already holds, the task returns to Design. A preservation constraint labelled false on
the untouched opening returns to Propose for contract/label reconciliation. GradeGen reuses the labels.

Each phase gets `max_designs` Design drafts, each with one Propose and `max_repairs` repairs,
plus one extra repair for a Propose-fixable execution or judge finding. Propose's final packet
counts even when the futility fuse forced it, because the host re-executes `tool_calls`.
Exhausted verifier output leaves the candidate unverified and routes as infrastructure;
it does not establish a proposal defect.

Propose passes `max_propose_steps` explicitly before the SDK agent is cloned and its tools
are bound. The effective limit is the smaller of that cap and `max_interaction_steps`;
the default Propose cap is 24 tool-loop rounds. Exhaustion may add one tool-free final
response, not another tool round. Saved `execution` metadata separates tool rounds,
interaction rounds, usage-bearing SDK requests, the limit and immutable capture identity.

Before judging, the host checks discoverability of keyed record identifiers. An identifier must
appear in the request, conversation, public tool documentation or an earlier plan result.
The host can insert an already-explored public read; otherwise, repair feedback names the missing
discovery. The three verdicts and replayable reference supply GradeGen's construction evidence.

The construction contracts share the same Design check IDs:

- **Design:** `{goal, rationale, levers: [{lever, realization}], checks: [{id, intent, evidence_kind, mistake}]}` with 1–5 initial checks, up to 7 after evolution, and 0–4 distinct levers. Checks use `state` or `preservation`; at least one state outcome is required, with at most two authored preservation checks (a child may retain a parent's no-op-relabeled ones). The final reply is not graded. `kind` is derived, while historical kinds and legacy evidence load without becoming new authoring obligations. This is the sole design artifact; Propose cannot edit it. A claimed lever must leave a public-evidence-grounded decision for the agent rather than merely supply more work or copy a tool's answer.
- **Propose:** `{task: {request, reference_reply}, tool_calls: [{id, tool, arguments}], evidence: {check_id: {task_description?, basis?, binding: {assertions, mutations, allowed_variation}}}}`. Each entry needs a request quote, a public basis, or both, plus a binding. `task_description` quotes `request` (whitespace and case ignored; `...` may join ordered spans); `basis` identifies public authority. Bindings freeze scope, sources, comparison, supported variation and field/lifecycle permissions before Review. `mutations: []` grants no write permission; each mutation declares environment, collection, JSON field paths, explicit create/delete permissions and public justification. Tool arguments may refer to earlier results with `$from`.
- **Review:** `{checks, levers, clauses, quality}`. Each lever contains only `lever`, `choice_id` and `leak`; `quality.choices` is the single decision/evidence record and classifies results as `consumer_selected`, `tool_computed` or `public_given`. A realized lever references one consumer choice; one choice cannot inflate several levers. No duplicate decision prose, copied-span partition or waiver list is authored. Quality also records actual family/presentation, naturalness, intent drift, decision delta and goal narrowing. These remain model assessments, not calibrated measurements. Clauses link exact frozen assertions and mandatory fields to `[check_id, assertion_id, compared_field]`, or `[]` for a gap.
  Each clause has required `coverage: covered | missing | unsupported`, independent of its kind and
  schema fields. `missing` routes to Propose; `unsupported` routes to Design even with `ok` checks,
  empty problem text, or some correctly bound fields. Unsupported routing no longer depends on a
  prose prefix. A schema-absent obligation is described in `why`/`problem`, not an invented field path.
  Each numbered clause assesses its complete host-supplied sentence, including every conjunct.
  `evidence_modes` is a nonempty unique subset of `state`, `event`, `reply`, `context`;
  `context` must appear alone. Mixed framing/outcome modes are a Review-format correction,
  not evidence that the Design is impossible. `satisfiable` records joint public feasibility as
  `yes`, `no` or `unknown`. Required reply/context-only meaning and unsatisfiable/unknown outcomes
  still route to Design; events require trajectory comparisons and state duties retain their ledger.
  Exceptions quote literal authority from the frozen original public request, never a private
  feasibility argument. Semantic classification and entailment remain Review responsibilities.
  A leak-citation-only retry retains compact choice classifications and lever mappings, including
  family/presentation; it cannot silently promote public-given or tool-computed answers to consumer
  choices. The temporary guard stores no duplicate decision prose and clears on accepted output.
- **Backward Judge:** `<decision>`, `<evidence>`, `<check_results>` containing one Boolean per Design check ID, and mandatory `<request_satisfied>true|false|unknown</request_satisfied>` (with `<request_gap>` when every check passes but the request does not). Missing/malformed semantic tags retry the existing Judge on the same execution; explicit unknown remains unresolved without a format retry. No business rollout is repeated. The Judge receives request-grounded intents, authoritative opening state and executed evidence—not frozen bindings, expected rows or a preferred reference path.
- **Forward Judge:** `<decision>` and `<evidence>` for whether material calls and arguments are derivable from public information.

The host requires every Design check to appear in Propose evidence and Backward Judge results, with the Backward decision equal to the conjunction of those results. Review and both Judges must accept before GradeGen begins. The task request remains authoritative: neither Design nor evidence mapping can add a hidden requirement, and a successful final state does not erase an explicit ordering violation.

Design's existing intents carry material scope boundaries: the protected subject is not the
subject being repaired, a beneficiary is not necessarily the executor, and a final outcome is
not one preferred workflow. `mistake` gives one negative example, not another requirement.
Propose discovers concrete fields and joins; API-derived views are not assumed to be stored fields.
Review explains why every preservation predicate holds on the opening independently of repairs,
why an exact set excludes recovery history, and which event evidence proves a temporal clause.
Equivalent public reads and permitted corrections remain valid. These explanations use the
existing mandatory-clause ledger, not a second review stage or field-waiver catalogue.

Review receives bounded opening/changed records and dialogue, plus every captured call's success/position.
Dialogue shares its text budget across messages, retaining actual positions and marking omitted content
unverified; oversized metadata is explicitly omitted, never reported as no communication. Plan call IDs
are attached only when the full captured tool sequence aligns; extra executed events are never zip-dropped.
Backward receives original scope and current wording without bindings; original-only request gaps remain valid.
Tool previews do not prove user-facing explanations; an ungraded final reply cannot satisfy requested
readback, checklists or pending explanations. Such response-only obligations reject/redesign through
the existing Design boundary, not extra tool calls or state-as-communication substitutions. Explicit
conditional drafts/holds remain supported when their conditions and outcome are bound. Detected gaps
and missing required comparisons block through existing routing. Semantic identification of the gap remains model
Review's responsibility: a falsely declared `covered` clause is not automatically refuted by the parser.
Truncated facts and missing raw dialogue remain unverified; this is not arbitrary-language proof.
For required sequences, compare actual relevant successful-event positions using existing row operators,
which otherwise ignore row order. Normalize representation only under public equivalence rules; scope
necessary comment/draft/correction side effects without authorizing unrelated records.

Repairs retain the first authored request within a Design, including proposals whose bindings or
format failed validation, across saved repairs and no-op relabeling. A genuine Design restart
starts a new intent comparison. Review receives the persona and scenario to assess naturalness and
compares material scope, preferences, authorization and alternatives against that request. Binding
repair must fix the verifier rather than invent a user preference. Intent drift is always material.
Review also receives deduplicated findings from earlier candidates within that same Design.
The existing construction metadata records `design_origin`, the first candidate index for that
Design within its turn. Ordinary Propose retries, no-op spec replacement and binding repairs retain
it across save/load; actual Design restarts and evolution get a fresh origin even for equal specs.
Original-request lookup uses the same identity. No object-identity or parent-chain inference is needed;
unmarked historical candidates do not establish earlier lineage. A repair must preserve required
meaning while removing unsupported exact wording. History remains advisory evidence for fresh Review,
not an automatic verdict.
Literal phase `public_input` is host-owned: an exact copy anywhere in the authored request is kept
without another appendix; otherwise the complete original is appended before citation validation.
No normalization or paraphrase can replace that literal source. A Review-declared reply duty quoted
from immutable input stops with `unsupported_public_input`, retaining the rejected candidate and
original duty rather than repeating Designs that cannot remove it. A reply invented only by Propose
still permits ordinary redesign. An evolved child stops without discarding its accepted parent.

Naturalness/leak-only findings use the existing construction or binding-repair allowance and may
remain diagnostic afterward, with the original Review retained under
`construction.judges.review.items`; they are not duplicated into a second quality store. Evolution
Review also receives the explicit parent's request, checks, executed calls and Review for comparison.
Design's earlier-task context includes only nonblank, non-leaked reviewed decisions and preserves
`grade_trustworthy: null` as unknown rather than failed qualification; absent Review is unassessed.

`run.json.quality` separates the requested target from compact actual Review counts for committed
phases, qualified counts and unassessed historical phases. Rejected candidates do not count as
realized coverage. Up to eight recent selected-task examples retain a bounded goal and at most two
non-leaked decisions with public-evidence explanations, together with qualification status. Planning
can compare supported work rather than just family names; these remain Review assessments, not
independent semantic certification. RL export carries Review quality under `metadata.metrics.quality`,
with `source: review`, `calibration: unmeasured` and non-leaked, evidenced `realized_levers`.

Propose validates opening source/preservation paths before executing and replaying the reference
for field disposition, retaining a successful attempt for construction. Path failures report all
bad stored keys together within the existing output retry. Rejected output retries start from the same opening world;
failed plans still follow the ordinary execution-diagnostic repair path. Review may leave a
prohibition's assertion and mandatory-field maps empty only when its explanation grounds full
coverage in the host's closed-world protection and it reports no gap or passing violation.
Requested outcomes still need assertions; host exemptions and undone intermediate actions are not such protection.
Field-disposition checks cannot establish semantic entailment. Review must identify actual fields
or independently derived event/join facts for mandatory meaning, source restrictions, order and
complete relationships. Generated metadata does not create a new obligation. Exact signatures and copied payloads
stay exact. Supported splits, fresh drafts, current-version recovery and declared unordered
stable-ID collections remain valid without reference-layout or allocated-ordinal pins.
Propose no longer authors `unbound_fields` or passes a heuristic name/value disposition test.
Review sees a bounded sample of actual caller-controlled values with omitted counts, not an
assertion that every written value matters. It must cover every genuine public obligation with
the mandatory-field ledger. Existing inert metadata is readable but cannot waive meaning or
permissions. Bad paths, undeclared mutations and failed native executions still reject.
Exact copying of authoritative title/scope/body text is a legitimate deterministic comparison,
not interpretation of newly authored prose. A caller-supplied writer argument is not proof that
the tool enforces its source equality. Required evidence relevance and factual note content must
have independent observable support or block qualification; broad categories and nonempty text
do not discharge them. Split consumption is checked by authentic source/remedy/quantity/money,
not an incidental one-adjustment count. Recovery permissions remain subject- and lifecycle-scoped.
Source mirrors bind actual source identity, instant and complete material payload, not arbitrary
in-window timestamps. Canonical JSON clock comparisons author expected strings in the same `instant()`
UTC ISO representation as observations (`+00:00`, retaining fractional seconds); signed/opaque payloads
stay exact. This is authoring guidance, not automatic global normalization. A missing schema field cannot
waive a supplied threshold or explanation from a verbatim import. Caller-authored filenames cannot
establish requested media backing. Request, allowed variation and assertions must agree about allowed
corrections versus forbidden earlier commitments; a correct endpoint cannot erase a forbidden event.

Review's citation inventory includes which assertions read trajectory events. A reviewer that names
valid assertions but omits an otherwise complete stored-outcome field ledger corrects its own output;
it does not send the valid candidate back to Propose. Generated spelling is reserved for required
identity relationships. Unconstrained tool-generated event IDs, counters, timestamps and statistics
are optional metadata, not reasons to invent mandatory joins. This is an obligation-specific judgment,
never a blanket bookkeeping exemption. Clause explanations cite decisive facts concisely instead of
reciting inapplicable dimensions or copying supplied records.
Optional phrasing does not make required business content optional. Review must cover the actual
defect/observation and may waive a derived summary only when its material source meaning is covered.
Each check's comparisons must match its own full intent, not rely on another check passing. Review
addresses original/current request drift before accepting lever cleanup; it must not defer a missing
obligation until frozen binding repair. These are semantic Review responsibilities, not new NLP heuristics.
The check-local ownership guidance is shared by Design, Propose, Review and Backward: a true mirror
of a wrong source can earn credit only if its own intent requires copying rather than independently
correct source values. Release status and preservation likewise belong only to their actual owning
intents. This settles credit before labels without turning every whole-request failure into zero local credit.
Mutation guidance uses the existing `claim_records` interface as well as observed `@record` identities.
Authorized unfinished drafts and verified inactive recovery history need no successful fact or dummy row
to retain scoped ownership. Compare the effective outcome separately; unrelated records/fields and
forbidden intermediate actions remain protected. Captured reference changes identify permissions to
review, never automatically grant them. Existing claim/permission and event-order regressions remain controls.
These instructions and decision-provenance rationale remain model-dependent; they do not establish
historical-case repair, independently useful coverage, or a semantic guarantee for falsely covered clauses.

Check-passing whole-request rejection requires a concrete nonempty problem and a quote from the
unchanged request. Missing/malformed/foreign-quote gaps retry adjudication on the same execution;
genuine unknown evidence stays unresolved. Backward publishes valid labels only after the complete
verdict and read-only verification both succeed. Exhaustion retains the verification transcript and
evidence with unverified status, empty check labels and unknown whole-request completion.

When native reference execution fails during disposition checking, Propose hands the existing Attempt
and exact execution error to construction. The normal repair route consumes that capture without
executing the identical failing plan again merely to recover diagnostics.

Repair feedback includes complete captured reference facts with capture/input provenance,
within an 8,000-character fact-record budget. Oversized results are omitted with their event
addresses, not clipped into apparent evidence. Observed non-mutating prefix results are marked
`opening_read`; this is not proof of tool purity. Results after writes or unknown effects remain
`captured_execution` and do not establish the reset world's state. Refresh missing, disputed or
write-dependent facts rather than rediscovering the entire immutable opening.

For an evolving child, Review sees which parent bindings the host preserves. A repair requiring
changes to their scopes, comparisons or authority is a Design rejection and retains
the parent. Request wording and stale request quotes may still be repaired; mixed clauses may
gain missing coverage through the operator's changed checks. Review owns this semantic routing;
the host does not infer it from error text or weaken inherited bindings.


An output that breaks its contract is retried by `@retry`. Producers (Design, Propose, Grade) keep their session, so the rejected output and its error stay in their context; a Propose retry is also told its disposable world was reset. A Contrast case whose judged labels miss its target, or that never finishes, is repaired once the same way. Judges and auditors (Review, both Judges, Audit) restart in a fresh session with the error and the full task, so a verdict is formed again rather than anchored on the rejected one.

After acceptance, GradeGen constructs executed near-misses and permitted variations, then audits a grader.
Grade's `unsupported_contract` and Audit's `contract_finding` both use a validated request quote and
concrete problem, preserving QueryGen-owned `contract_defect` feedback. The same `max_repairs`
allowance also consumes QueryGen-owned `label_dispute` findings. Label-only repair leaves the accepted
bindings, reference and no-op labels unchanged, and uses the existing Backward Judge only on disputed
saved captures (including retained Audit aliases). The same call focuses on the disputed check IDs and
every clause of their unchanged intents; ordinary relabeling receives no prior labels, grader
answers or binding authority. Explicit ownership adjudication may receive immutable prior
semantic/check reviews and public facts, but never grader or binding answers. It neither
proposes bindings nor rebuilds Contrast. Unresolved partial-credit attribution stays blocking.
The current final-source Audit gate still applies. The host keeps the request, reference reply and reference calls exactly fixed.
Binding-only Propose returns only `{"evidence": ...}` or an explicit rejection; full task/call packets
are invalid in that mode. It preserves the complete Design spec and unnamed inherited bindings,
and requires the retained reference for mutation-permission validation rather than executing it again.
Earlier exploratory writes are not carried into a reset world. Executable `$from` objects belong in
tool-call arguments, never literal binding comparisons; generated identities use relationship assertions.
Each changed binding passes Review and the applicable reference/no-op validity gates. Binding-only
and label-only repairs reuse authenticated native Contrast captures when request, check intents,
world, tools, history and reference plan are unchanged. Every retained valid/failed witness is
evaluated on the new source; a fresh final-source Audit remains mandatory. Repair feedback includes
actual disputed/recovery captures and bounded reference-to-witness differences, not just a preferred
reference plus prose. A changed binding alone does not justify regenerating the entire Contrast bank.
Undisputed labels are reused only when request, check intents, world, public tools and execution
remain unchanged. Every semantic review and its supporting evidence stays in history. A bounded
correction names the erroneous review hashes, correcting verdict, immutable attempt/scope and
authenticated request/public-fact quotes. Unexplained true/false conflicts and unknown authority
remain disputed; there is no majority vote or newest-verdict rule. Old snapshots cannot roll
back a resolution, and corrected labels still require a current final-source Audit disposition.
Passing abstract checks on an independently invalid attempt never instruct Python to accept it.
Disputes, stale scopes and reopened witnesses block qualification. Fresh Contrast cannot replace
the bank; rejected repairs retain their judgments, and implementation/provider errors are not bindings.
Bound ambiguous grader/label disagreements first receive one bounded ownership diagnosis through
GradeGen's existing Audit agent. Original discrepancies and their resolutions stay in the same
repair bank as separate diagnostics, never as invented executed negatives. A changed binding
requires a current final-source Audit disposition; fitting the old labels does not resolve it.
An unsupported Design restriction cannot be silently weakened by late binding-only repair.
Infrastructure failures during a binding repair stop that repair attempt; provider failure kinds
remain attached to the selected task rather than spending another proposal or triggering evolution fallback.
`construction.grade_repair_stop` records the accepted-best error separately from the last
rejected repair, including its candidate identity and rejection. A later rejected repair is
never relabeled as the saved best task.
Typed contract findings identifying an inherited frozen check bypass child rebinding and invalidate
that child's witness. Fallback qualifies and repairs the parent against its own request and retained
cases under the existing allowance; a child cannot silently loosen inherited predicates. Unscoped
semantic findings are not attributed to a parent by matching free-form error text.
Explicit before/after and no-touch requirements can bind actual violation rows from ordered
tool events, including relevant failed calls; equal final state or restoration does not prove
compliance. Dynamic source/recipient joins likewise expose actual mismatches, rather than
invented success flags. Supported complete Contrast alternatives rejected by frozen checks
retain their real labels and reach the same bounded binding repair, without counting as
negative coverage or requiring another case. Rejected repairs retain the model's reason.
QueryGen commits the judged reference's final state whether grading qualifies or fails, recording
any remaining grading failure as diagnostic evidence. Advance then materializes the next phase's
external event; when every existing environment's Advance policy covers only clocks the runtime
already moves, no Advance agent runs. The reference is also the gold tool trajectory used by data
export; there is no separate Solve stage.

Design and Propose share the boundary's target phase, effective time and private materialization
summary. Backward uses the request, clock, dialogue and actual world evidence instead. Private
provenance is never solver evidence or permission; public readback settles actual outcomes.
Empty author edits remain valid when no additional boundary event writes are needed.

## Saved tasks

`save_folder` is the task root (production: `tasks`; older runs live in `task`). `run_gen.py` allocates one direct
folder per batch before constructing generators, named `<date>_<model_name>_<run_id>_<batch_index>`.
Each batch has one scenario and may have several phase tasks. Ten batches produce ten
folders, without an outer run folder or a `batches/` layer. The full lifecycle id stays
in `lifecycle.json`, logs and explicitly exported training rows.

```text
tasks/<batch_id>/
├── run.json             # Local provenance, batch summary and optional evolution result
├── status.json          # Progress and failure information, including early Plan failures
├── plan.json            # PlanAgent outcome (persona, scenario, phases), never rewritten by later stages
├── lifecycle.json       # Resume state: id, status/outcome, persona, envs, phase statuses, Seed receipt,
│                        #   opening state, current turn, metrics, judge prompts, environment bindings
├── envs/<Env>.py        # The environment code this lifecycle ran on, built-ins included
├── logs/<Stage>/        # ScenGen, QueryGen and GradeGen agent logs; in_progress/ while running
└── phase_<k>/           # One committed plan phase
    ├── task.md          # The user request
    ├── reward.py        # The qualified grader; reward_draft.py instead when the grader did not qualify
    ├── state.json       # init_state, final_state, next_state
    ├── task.json        # task_id, phase, previous_phase, times, Advance record, selected task
    │                    #   (spec, reference, grade spec and qualification)
    └── construction.json  # Diagnostics: the selected task's construction record and rejected candidates
```

ScenGen binds the preallocated folder before Plan and freezes the loaded environment
source before execution. Early failure logs stay in that folder. QueryGen rewrites the
phases and `lifecycle.json` (last, so it never names a missing phase) at every commit and
at termination. Generation does not export training rows automatically; run the separate
data conversion CLI when a training export is needed. Batch summaries live in `run.json`.

`lifecycle.json` doubles as the task's environment registry: ToolManager resolves its
bindings to `envs/`, so a copied task replays, regrades and trains on the code it was built
with. ToolManager captures source bytes and the original source path at registration, so the
input-identity check still detects a changed implementation. Saving refuses to overwrite a
snapshot whose code changed within a lifecycle. Optional EnvGen evolution runs between batches,
publishing validated edits to the configured shared library. The next batch reloads it, while
evaluation and resume of an old task continue using that task's own frozen files.

`load_query_sample()` reads a task folder (the whole lifecycle), a phase folder (the lifecycle
as it stood when that phase committed, exporting only that phase) or a raw sample JSON from
before task folders. `query_sample_paths()` finds each task once under a root and skips
folders that hold only a Plan. Resuming a task folder (`QueryGen.gen(ckpt_path=...)`,
`run_gen.py --resume PATH`) continues it in place under the same id; resuming a phase folder
starts a new task branched from that phase. Data conversion, reference replay and ToolAgent
Evaluation accept these paths, and the conversion CLIs default to `tasks`. Train/validation
splitting keeps all phases of one task together.
Loaded folder turns retain their filesystem `phase` identity independently of the planned
phase IDs in `best_task.covered`. Curation exclusions use that saved identity; checkpoint
deserialization still restores the authored `Turn` fields, ignoring transport metadata.


The later phase keeps the frozen reference dialogue and the opening state after Advance;
a Solver running a whole lifecycle would instead carry its own messages and world state.
The folder layout is not a process or container sandbox. Private material and logs never
enter the Solver prompt.

`execute.execute_plan()` and `execute.replay_public_calls()` are the deterministic public-tool boundary. `scripts/gen/run_rollout.py` can replay saved reference calls without changing the lifecycle. Contrast case generation, evidence shaping, grader implementation, and grader audit live under `src/gen/grade_gen/`. Contrast writes one near-miss per Design check as an edit of the reference plan, each counting as negative coverage only for the check it targets, plus up to three variation edits realizing routes the bindings' `allowed_variation` permits; cases run concurrently.

[GradeGen](../grade_gen/README.md) keeps the frozen TaskSpec and documents Contrast, executable Audit challenges and qualification.

Each check assesses its own requested outcome; one check's failure does not propagate to the others.

## Task evolution

Once the three judges pass, GradeGen grades the solvable task. QueryGen commits its reference and
advances the lifecycle even if grading fails; only qualified graders are eligible for trusted export.
An interrupted Advance keeps the completed task and skips the remaining phases. No solver runs during generation.

**Structural workload.** `complexity.reference_profile` uses only host-observed per-call `state_changed`,
never tool-name prefixes. It distinguishes observed writes, observed no-ops and unknown effects;
a no-op does not prove a call was a pure read. State changes include bookkeeping and do not
establish agent reasoning. Calls and capped argument-value
counts remain workload diagnostics. `workload_level` retains easy/medium/hard structural buckets;
missing effects produce `unassessed`. Profiles declare `source: structure` and
`calibration: unmeasured`. Export retains these under `metadata.difficulty`; the field is not an
empirical difficulty claim. Historical trajectories are not rewritten or silently classified by name.

**Evolution** (`max_task_evolve`, default 2, 0 disables; `task_evolve_levels`, default `[easy, medium, unassessed]`)
runs between the judges and GradeGen (`evolve.py`). Each round evolves the last accepted child; a
round that keeps its parent ends evolution. Medium-workload parents are capped at one round.

1. Intentionally routine parents are preserved. A workload outside `task_evolve_levels` is
   kept without a model call, including unassessed tasks when explicitly excluded. Unknown effects
   are eligible by default. Call/check caps still apply, but adding reasoning at the same call count is allowed.
2. Design (`design.evolve_design`) sees the parent spec, request, executed calls, headroom and the
   planted complications marked used/unused, and answers one operator or `<no_change>`:
   `depth` adds a check whose write needs a value the parent's work produced; `breadth` widens a
   parent check to more records, one needing different handling. The host keeps every parent
   check and rejects changes outside the named checks.
3. `construct_task(spec=..., start_plan=..., preserved_evidence=...)` builds the child like a parent
   (same repairs and leak acceptance), but with no Design call; failure returns `None` instead of
   discarding the turn. Before proposal parsing, reference execution, Review or judging, the host
   deep-copies unnamed checks' evidence, basis, assertions, scope, targets, allowed variation and
   source authority from the parent. Stale task/request-source quotes must be refreshed to actual
   child request spans, preserving assertion IDs and request-source order; Review still vets their
   authority. Named changes receive ordinary validation and judging. Reauthored unnamed prose or
   semantics cannot override the parent, and no late `unchanged_binding_drift` prose gate remains.
4. Require Review's supported `decision_delta` plus at least one non-leaked, evidenced child decision.
   More writes, duplicated rows or altered prose alone are not a hardening witness; the former W3
   workload-growth gate is removed. W2 executes the parent's calls once under the child request:
   replay finishes, every unnamed check passes, a named check fails and the independent whole-request
   verdict is explicitly false. A correct or unknown parent is not a harder-child witness. This
   uses the existing Backward adjudication budget without a disagreement rerun.
5. Task-level acceptance records `witness_passed`; only final qualification records `qualified_child`.
   If a child cannot qualify, fallback walks its actual ancestry until a parent qualifies or the
   original task is reached (`child_not_qualified`). An unqualified intermediate child cannot hide
   an earlier usable parent. Provider failures stop fallback without redundant grading. A workload
   exclusion records `ineligible_workload`; a soft-deadline bypass records `skipped_soft_deadline`.
   `construction.evolution` retains purpose, role, workload profile/level, headroom, operator,
   parent, round and witnesses. Every child candidate is tagged, so EnvGen skips child-only evidence.
   No empirical difficulty gain is claimed without independent solver calibration.
The independently judged parent execution remains a retained-only child-request regression witness;
it consumes neither fresh Contrast nor Audit slots and must gate the exact final child grader.
A qualified binding repair requires the current Review to retain the evidenced decision delta,
then regrades that saved attempt and preserves its explicit semantic-false verdict. Missing,
withdrawn, unfinished or contradictory witness evidence retains the prior selection; the witness
records the grader's hash without another public replay.

**Older folders.** Batches from Oct 12–16 may hold `construction.json` `assessments` (solver
trial runs) and `assessment_review` (`{verdict: keep|drop, note, at, grade_fcn_sha256?}`; with the hash, a
regrade voids the review). Export still honors them:
a parent whose current grader has a disputed trial is quarantined (`assessment_disputed`) unless
a review kept it, and `drop` excludes it (`assessment_drop`). Their saved probe and assessment
results stay under `metrics`, not the difficulty level.

```text
query_gen/
├── run.py           # Construction, feedback routing, lifecycle commit, persistence
├── design.py        # State-independent TaskSpec and its evolved child
├── evolve.py        # Evolution rounds before GradeGen and their parent-solution witness
├── propose.py       # Public exploration and task/call/goal mapping
├── review.py        # Request-vs-Design review: coverage, lever leaks, unchecked asks
├── execute.py       # Public execution, replay, Forward and Backward Judges
├── query.py         # Task, Attempt, Turn, Scenario, and strict checkpoint loaders
├── prompts.py       # QueryGen prompt contracts
├── instructions.py  # Agent instruction builders
└── complexity.py    # Argument canonicalization, tool-call counts and effect-aware workload profiling
```

## Public-input events

`Event.public_input` optionally holds the exact incoming user text. The host appends it to the
public task request before proposal/source-quote validation and original-request freezing; an
exact echoed appendix is not duplicated and its bytes survive parser whitespace trimming.
The input is visible to the solver and Judges, unlike private event narration or situation prose.

For this explicit event mode, Advance changes clocks and may seed a genuinely entering environment's
baseline, but makes no author writes or business decisions. It retains normal replay/receipt checks,
an empty call list and an honest handoff summary. It is not a fallback from a blocked persisted-state
event and never enlarges write permissions. The next solver must discover the actual prior outcome
and perform the new requested work through public tools.

