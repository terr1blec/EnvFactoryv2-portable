# QueryGen

QueryGen constructs one task for each lifecycle phase. Design owns difficulty: it authors one record-independent `TaskSpec` built on the phase's private situation, choosing difficulty levers from a fixed rubric (request levers such as implicit reference or an implied constraint; world levers such as an affected set needing different treatment, derivation or reconciliation) and giving every check a plausible mistake. It sees the situation, the claims of Seed's host-checked manifest of planted complications (not their record paths) (or, after a boundary, Advance's own summary of what it materialized), and bounded collection counts and outcome flags from the opening state, but must leave record identities and values for Propose, which owns solvability, to discover through public tools. Propose explores those tools on a disposable copy of the opening state and returns `task`, `tool_calls`, and `evidence`. Each evidence entry grounds a Design check in a verbatim phrase of the request (`task_description`), in the public `basis` that determines it when the request leaves it implied (a policy, tool document or discoverable record), or in both. The request states the goal and what only the user decides; rules, thresholds, classifications and prohibitions the world determines stay implied so the solver must find them. Propose sees only the goal, levers and check intents, never the `mistake`s. The host executes the calls afresh to produce the reference trajectory.

Review checks request/check coverage, public authority, supported alternatives and difficulty leaks.
Backward Judge labels the executed outcomes; Forward Judge checks that material calls and arguments
follow from public evidence, including selection among discovered records.
Review and Forward run together first. Backward verifies the reference only if Forward passes
and Review accepts or reports only lever leaks. A skipped Backward is recorded as `status: skipped`
with no verdict or check labels, never as a proposal defect; accepted and leaks-only candidates
still receive full reference and no-op judging. Provider failure kinds and cancellation propagate
without being recast as backward findings.
Cancellation and programming errors cancel and join the other staged judge immediately;
an unrelated pending provider call cannot delay propagation.

Once these leave only lever leaks or no findings, Backward also labels a do-nothing attempt.
Already-satisfied subgoals become preservation constraints when other work remains; if every
subgoal already holds, the task returns to Design. A preservation constraint labelled false on
the untouched opening returns to Propose for contract/label reconciliation. GradeGen reuses the labels.

Each phase gets `max_designs` Design drafts, each with one Propose and `max_repairs` repairs,
plus one extra repair for a Propose-fixable execution or judge finding. Propose's final packet
counts even when the futility fuse forced it, because the host re-executes `tool_calls`.
Exhausted verifier output leaves the candidate unverified and routes as infrastructure;
it does not establish a proposal defect.

Before judging, the host checks discoverability of keyed record identifiers. An identifier must
appear in the request, conversation, public tool documentation or an earlier plan result.
The host can insert an already-explored public read; otherwise, repair feedback names the missing
discovery. The three verdicts and replayable reference supply GradeGen's construction evidence.

The construction contracts share the same Design check IDs:

- **Design:** `{goal, rationale, levers: [{lever, realization}], checks: [{id, intent, evidence_kind, mistake}]}` with 1-6 checks of kind `state` or `preservation` (these checks grade no reply prose; host answer-fact grading is separate; stored `report` checks load but are not gradable), at least one state check and at most two preservation checks (an evolved child may keep a parent's noop-relabeled ones), and 2-4 distinct levers (stored specs are not re-bounded). `kind` is derived: a preservation check is a constraint, every other check a subgoal; stored specs keep their `kind`, and a stored `depends_on` is dropped on load; a stored `required_evidence` loads but is never authored or read. This is the sole design artifact; Propose cannot edit it, but must realize every lever or reject naming it.
- **Propose:** `{task: {request, reference_reply}, tool_calls: [{id, tool, arguments}], evidence: {check_id: {task_description?, basis?, binding: {assertions, allowed_variation}}}}`. Each entry needs a request quote, a public basis, or both, plus a binding. A binding may add `answer_facts` for facts the user explicitly asks to be told; the host rejects a reference whose executed `reference_reply` omits them before Review (see [requested answer facts](../grade_gen/README.md#requested-answer-facts)). `task_description` quotes `request` (whitespace and case ignored; `...` may join ordered spans); `basis` identifies public authority. Bindings freeze the scope, sources, fields, comparison and supported variation before Review. Stored packets with `tool_calls_proof` still load for regrading. Tool arguments may refer to earlier results with `$from`.
- **Review:** `{checks: [{check_id, verdict: ok|propose|design, problem}], levers: [{lever, leak}], clauses: [{sentence, kind, assertions, mandatory_fields, answer_fields, reply_obligations, why, problem, violation}]}`, one entry per check, lever and numbered request sentence. `assertions` maps check IDs to `{frozen_assertion_id: [compared_fields]}`; `mandatory_fields` maps material `Env.collection.field` paths to `[check_id, assertion_id, compared_field]`, or `[]` for an uncovered requirement. The host validates projections and blocks declared mandatory/unbound conflicts across checks, including nested paths. It checks declared consistency, not natural-language entailment. `answer_fields` inventories, per sentence, the frozen row-assertion fields the request asks the user to be told (`{}` when none); a listed field that no `binding.answer_facts` item delivers blocks the candidate. New runtime clauses also require `reply_obligations: [{quote, coverage: facts|unsupported}]`, independently inventorying every requested reply deliverable. `facts` needs nonempty `answer_fields`; `unsupported` blocks at Design, including explanations or reasons outside the host's typed fact contract. An empty list means no requested reply obligation. Stored reviews can retain the older shape. This is an enforced semantic inventory, not host inference from request wording. The redundant clause check list is removed; old authored Review shapes are rejected. Material gaps block without a supplied wrong attempt. Leak quotes remain exact request spans. Once repairs run out, a candidate whose only findings are leaks is accepted with `construction.lever_leaks`.
- **Backward Judge:** `<decision>`, `<evidence>`, `<check_results>` containing one Boolean for every Design check ID, and `<request_satisfied>` (with `<request_gap>` when every check passes but the request does not). A rejected reference goes back to Propose; a check-passing unknown whole-request verdict is unverified infrastructure, not success or an added retry. The Judge sees frozen bindings but separately checks the entire request.
- **Forward Judge:** `<decision>` and `<evidence>` for whether material calls and arguments are derivable from public information.

The host requires every Design check to appear in Propose evidence and Backward Judge results, with the Backward decision equal to the conjunction of those results. Review and both Judges must accept before GradeGen begins. The task request remains authoritative: neither Design nor evidence mapping can add a hidden requirement, and a successful final state does not erase an explicit ordering violation.

Propose validates opening source/preservation paths before executing and replaying the reference
for field disposition, retaining a successful attempt for construction. Path failures report all
bad stored keys together within the existing output retry. Rejected output retries start from the same opening world;
failed plans still follow the ordinary execution-diagnostic repair path. Review may leave a
prohibition's assertion and mandatory-field maps empty only when its explanation grounds full
coverage in the host's closed-world protection and it reports no gap or passing violation.
Requested outcomes still need assertions; host exemptions and undone intermediate actions are not such protection.
Field-disposition checks cannot establish semantic entailment. Review must identify actual fields
or independently derived event/join facts for mandatory meaning, source restrictions, order and
complete relationships; `unbound_fields` cannot waive them. Exact signatures and copied payloads
stay exact. Supported splits, fresh drafts, current-version recovery and declared unordered
stable-ID collections remain valid without reference-layout or allocated-ordinal pins.

For an evolving child, Review sees which parent bindings the host preserves. A repair requiring
changes to their scopes, comparisons, authority or waivers is a Design rejection and retains
the parent. Request wording and stale request quotes may still be repaired; mixed clauses may
gain missing coverage through the operator's changed checks. Review owns this semantic routing;
the host does not infer it from error text or weaken inherited bindings.


An output that breaks its contract is retried by `@retry`. Producers (Design, Propose, Grade) keep their session, so the rejected output and its error stay in their context; a Propose retry is also told its disposable world was reset. A Contrast case whose judged labels miss its target, or that never finishes, is repaired once the same way. Judges and auditors (Review, both Judges, Audit) restart in a fresh session with the error and the full task, so a verdict is formed again rather than anchored on the rejected one.

After acceptance, GradeGen constructs executed near-misses and permitted variations, then audits a grader.
Grade's `unsupported_contract` and Audit's `contract_finding` both use a validated request quote and
concrete problem, preserving QueryGen-owned `contract_defect` feedback for at most `max_repairs`
binding repairs. The host keeps the request, reference reply and reference calls exactly fixed.
Binding-only repair also preserves the complete Design spec and unnamed inherited bindings.
It reuses the accepted execution while rerunning field disposition and candidate judges;
earlier exploratory writes are not carried into a reset world.
Each changed binding must pass Review, both Judges and the no-op gate again before fresh Contrast
and GradeGen qualification. The original candidate and audit findings remain in construction
diagnostics. A rejected rebinding passes its latest judge findings to the next attempt within
the same budget; saved rejections also inform a later resume. Infrastructure failures and
implementation defects do not trigger binding repairs.
Infrastructure failures during a binding repair stop that repair attempt; provider failure kinds
remain attached to the selected task rather than spending another proposal or triggering evolution fallback.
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

Design, Propose and Backward share the boundary's target phase, effective time and materialization
summary. This is private provenance, not solver evidence or permission: materialized records and
public readback resolve differences from the planned event. Empty author edits remain valid when
the boundary needs no additional event writes; there is no blanket no-op Advance rejection.

## Frozen value selection grounds

New runtime Review responses require `value_grounding`, with one entry for every host-listed
`(check_id, assertion_id, row, field)` in nonempty `rows_equal` and `rows_include` expected rows.
Entries contain `classification`, zero-based `sources` indexes into that assertion's public
sources, concrete `alternatives`, and a derivation or defect `reason`. The host rejects incomplete,
duplicate, unknown, or malformed inventories as Review output errors. It does not count dates or
amounts in prose to infer ambiguity. Multiple inputs can support one unique multistep result.

Review receives an explicit source catalog for each assertion, with indexes starting at zero and
the original source definitions. Catalogs never combine or renumber sources across assertions.
Citation failures report all safely identifiable bad cells together, including their supplied
indexes, legal local indexes, and the affected catalogs. The existing fresh-session output retry
receives that diagnostic without a larger retry budget. Invalid citations never produce a partial
candidate verdict or a business finding. An uncited `multiple_supported` allegation remains
unverified; it cannot be accepted, relabeled as a unique result, or automatically turned into
`missing_fact` or `missing_rule`. Those findings require an established missing premise or rule.

Review classifies each frozen cell as follows.

- `unique_derivation` cites public facts and selection rules that determine the result, even when
  the final literal never appears in the request. Identity joins, units, rounding, timezone and
  source priority belong in the explanation when relevant.
- `multiple_supported` identifies at least two equally grounded candidates that the frozen
  comparison does not all accept. This blocks admission independently of an `ok` check verdict.
- `missing_fact` and `missing_rule` separately block unavailable inputs and unavailable selection
  criteria. A reference choice, historical example, or mere source citation is not a public rule.
- `reasoning_disagreement` records a competing calculation without an established alternative or
  missing premise. It does not alone block admission and cannot list supported alternatives.

Propose repairs a blocked cell by publicly stating a genuine user-owned selection criterion,
without leaking the answer, or changing executable bindings to accept every publicly grounded
candidate. `allowed_variation` prose cannot relax an exact comparison. Essential inaccessible
facts or conflicting public authorities without an arbiter return to Design through the existing
Review check verdict. Forward separately checks argument derivability and distinguishes these
missing premises from calculation disagreements. No new agent or paid call is added.

`unchanged` and empty expected predicates have no frozen literal cells; existing scope and clause
review still governs them. Host-preserved inherited checks retain their parent approval and are
excluded from the inventory. Stored reviews without this field remain readable. Old frozen tasks
are not migrated. Supplied inventories are validated even in legacy parser mode.

The host proves coverage and citation index integrity, not semantic entailment. Offline fixtures
for task-1249, task-0037, and task-0284 exercise blocking from supplied judgments. Controls from
task-0304 and task-0244 preserve unique multistep derivations. These are minimized reconstructions,
not model evaluations or re-admission of the original tasks. No deterministic ambiguity detector
is claimed, so these tests do not estimate recall or false-positive rates on the 123-task corpus.

## Writing diversity

Writing diversity is enabled by default. The host assigns an optional `Phase.writing_style`
object, independently of goal selection, with four axes:

| Axis | Values and default weights |
| --- | --- |
| `length` | `short` 40, `medium` 40, `detailed` 20 |
| `form` | `casual` 30, `ticket` 25, `bullets` 25, `forwarded` 20 |
| `organization` | `goal_first` 40, `background_first` 30, `distributed` 30 |
| `protection` | `explicit` 35, `summary` 35, `omitted` 30 |

The defaults favor short and medium requests to reduce dense prose for the intended
Qwen3.5-4B learner, while retaining detailed requests. All four forms remain common.
Organization weights keep the goal easy to locate in 40 percent of assignments without
forcing it first everywhere. Protection weights split explicit wording, one-sentence
summaries, and ordinary-default omissions without making omission the dominant style.
These are starting choices, not measured training gains. Actual diversity improvement
requires a paired comparison on the next generated batch.

`writing_diversity_enabled`, `writing_seed`, and `writing_weights` belong to `ScenGenConfig`
and the `scen_gen` section of [configs/gen/run.yaml](<../../../configs/gen/run.yaml>). CLI overrides are
`--no-writing-diversity`, `--writing-seed INTEGER`, and `--writing-weights JSON`.
The weight object must contain exactly the four axes and every registered value. Each
weight must be an integer from 0 through 100, with each axis summing to 1 through 100.
Zero-weight values receive no assignments. Weights are relative, not necessarily percentages.
The writing seed is independent of `seed`; when omitted, one random integer is resolved
once per CLI run and recorded in each batch's schedule. Set both seeds to reproduce both
writing assignments and the existing goal/ecosystem selection. Direct `ScenGen` use resolves
and records its own single-opening schedule without changing its existing goal RNG.

For each axis, largest-remainder allocation gives exact rounded marginal quotas, with
SHA256-derived independent RNG streams for tie-breaking and shuffling. Changing one axis's
weights does not perturb the others. There is no joint-profile quota. Opening-phase quotas
use the number of scheduled batches as their denominator, before any batch starts. Once a
plan is accepted, its actual later-phase count receives a separate suffix allocation under
that batch index's namespace. Suffix quotas apply per lifecycle, not across the whole run.
Rejected plans do not change the opening assignment. Plan, seed, proposal, grading and
advance losses, interruption, and filtering can change the committed distribution. These
quotas describe assigned opportunities, not a guarantee about committed or exported tasks.

Labels are host annotations added only after parsing the original PlanAgent schema. They
are stored on the phases, in the saved plan's `phases` and `writing_schedule`, and copied
into `Task.construction.writing_style` before proposal. Repairs resolve the task's covered
phase, including already committed phases, rather than borrowing the next pending phase.
Old checkpoints load missing labels as `None` and are never relabeled on resume. Labeled
checkpoints retain their saved assignment on resume. The off switch applies to new runs;
disabled and historical unlabeled phases use the original system and user prompts unchanged.

For labeled phases, the real Propose instructions callback replaces only the original
Shape writing sentence. It does not append a conflicting user instruction or edit static
prompts. Short, medium and detailed target 2-4, 5-8 and 9-12 sentences respectively;
completeness takes precedence. All required information and genuine user decisions must
survive. Summary uses one sentence. Summary and omission apply only to ordinary business-default preservation, such
as unrelated objects and ordinary no-collateral expectations. User-only restrictions,
irreversible no-touch/history requirements, non-obvious exclusions, and material restrictions
must not be hidden or removed. Public rules may remain implied only when publicly
discoverable; writing style cannot create graded hidden conditions. Forwarded form must
not fabricate a received message or fact. No form may leak tool syntax or internal checks.

### Writing safety review

New runtime Review responses additionally require `query_writing` with two lists:

- `decisions` items contain `quote`, `judgment` (`solver_conclusion` or `user_decision`), and `reason`.
- `omissions` items contain `quote`, `basis` (`ordinary_business_default`, `public_fact`,
  `hidden_rule`, or `unsupported`), `required_information` (`query_and_public` or `missing`), and `reason`.

Quotes must be nonempty exact request spans. For an omitted restriction, the quote anchors
the broad goal it constrains. Review judges these meanings from the request and public basis,
not from keywords or the assigned style. The host routes solver conclusions, hidden or
unsupported restrictions, and missing information to Propose for rewriting. A genuine user
choice, such as withdrawing their own application, does not block. Both lists may be empty.
Malformed or missing structured output retries Review rather than blaming the proposal.
Stored old Review items remain readable. Offline fixtures prove parsing and routing, not
live semantic judgment accuracy.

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

**Difficulty.** `complexity.reference_profile` measures the judged reference's work (calls, write
calls, substantive write-argument values). `difficulty_level` scores that work 0 (≤5 calls or ≤6
write values), 2 (≥21 write values) or 1, adds a point for 3 or more checks, and maps a score of at
most 1 to `easy`, 3 to `hard` and 2 to `medium`, fitted on the Oct 15 ToolAgent evaluation outcomes.
Declared levers are recorded but not scored: adding them made the order less stable. Export writes
this level for every folder (`source: "structure"`).

**Evolution** (`max_task_evolve`, default 1, 0 disables; `task_evolve_levels`, default `[easy, medium]`)
runs between the judges and GradeGen (`evolve.py`). Each round evolves the last accepted child; a
round that keeps its parent ends evolution:

1. A parent outside `task_evolve_levels`, or with no call headroom, is kept without a model call.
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
4. Witness, cheapest first: W3 more capped write work, more state checks, or at least two
   extra calls plus a material change in resolved write arguments. Merely spelling a
   literal as `$from`, or padding JSON above a per-write cap, earns no witness. W2 executes
   the parent's calls once under the child request: every unnamed check passes and a named
   check fails, using one Backward Judge call without a disagreement rerun.
5. The child is selected only if every witness holds; otherwise, or on any error, the parent is
   graded. A selected child GradeGen cannot qualify (other than a provider failure) falls back to grading
   the parent (`child_not_qualified`). Past the batch's soft deadline evolution is skipped and the parent
   records `skipped_soft_deadline`. `construction.evolution` records role, profile and level; a parent its outcome,
   headroom and `child_operator`; a child its parent, round, operator and witness. Every child
   candidate is tagged, so EnvGen's evidence skips them.
A qualified binding repair of an evolved child regrades the saved parent attempt against
the exact final child grader. Missing, incomplete or contradictory labels retain the prior
selection; the witness records that grader's hash without another model call or public replay.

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
└── complexity.py    # Argument canonicalization, tool-call counts and the difficulty profile
```
