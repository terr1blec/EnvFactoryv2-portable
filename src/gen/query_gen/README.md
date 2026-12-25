# QueryGen

QueryGen constructs one task for each lifecycle phase. Design owns difficulty: it authors one record-independent `TaskSpec` built on the phase's private situation, choosing difficulty levers from a fixed rubric (request levers such as implicit reference or an implied constraint; world levers such as an affected set needing different treatment, derivation or reconciliation) and giving every check a plausible mistake. It sees the situation, the claims of Seed's host-checked manifest of planted complications (not their record paths) (or, after a boundary, Advance's own summary of what it materialized), and bounded collection counts and outcome flags from the opening state, but must leave record identities and values for Propose, which owns solvability, to discover through public tools. Propose explores those tools on a disposable copy of the opening state and returns `task`, `tool_calls`, and `evidence`. Each evidence entry grounds a Design check in a verbatim phrase of the request (`task_description`), in the public `basis` that determines it when the request leaves it implied (a policy, tool document or discoverable record), or in both. The request states the goal and what only the user decides; rules, thresholds, classifications and prohibitions the world determines stay implied so the solver must find them. Propose sees only the goal, levers and check intents, never the `mistake`s. The host executes the calls afresh to produce the reference trajectory.

Review checks request/check coverage, public authority, supported alternatives and difficulty leaks.
Backward Judge labels the executed outcomes; Forward Judge checks that material calls and arguments
follow from public evidence, including selection among discovered records.
Review runs first. Only an accepted contract reaches Forward, followed by Backward and no-op
judging. A skipped judge has no verdict or labels; skipping does not establish a proposal defect.
No lever-only waiver can admit a rejected Review. Cancellation and programming errors propagate.

Once all three judges accept, Backward also labels a do-nothing attempt.
Already-satisfied subgoals become preservation constraints when other work remains; if every
subgoal already holds, the task returns to Design. A preservation constraint labelled false on
the untouched opening returns to Propose for contract/label reconciliation. GradeGen reuses the labels.

Each phase gets `max_designs` Design drafts, each with one Propose and `max_repairs` repairs,
plus one extra repair for a Propose-fixable execution or judge finding. Propose's final packet
counts even when the futility fuse forced it, because the host re-executes `tool_calls`.
Exhausted verifier output leaves the candidate unverified with `judge_output_failure`;
provider failures use `judge_infrastructure_failure`. Neither establishes a proposal defect.

Before judging, the host checks discoverability of keyed record identifiers. An identifier must
appear in the request, conversation, public tool documentation or an earlier plan result.
The host can insert an already-explored public read; otherwise, repair feedback names the missing
discovery. The three verdicts and replayable reference supply GradeGen's construction evidence.

The construction contracts share the same Design check IDs:

- **Design:** `{goal, rationale, levers: [{lever, realization}], checks: [{id, intent, evidence_kind, mistake}]}` with at most five initial checks (four in hard mode; seven after evolution) of kind `state` or `preservation` (these checks grade no reply prose; host answer-fact grading is separate; stored `report` checks load but are not gradable), at least one state check and at most two preservation checks (an evolved child may keep a parent's noop-relabeled ones), and 2-4 distinct levers (stored specs are not re-bounded). `kind` is derived: a preservation check is a constraint, every other check a subgoal; stored specs keep their `kind`, and a stored `depends_on` is dropped on load; a stored `required_evidence` loads but is never authored or read. This is the sole design artifact; Propose cannot edit it, but must realize every lever or reject naming it.
- **Propose:** `{task: {request, reference_reply}, tool_calls: [{id, tool, arguments}], evidence: {check_id: {task_description?, basis?, binding: {assertions, allowed_variation}}}}`. Each entry needs a request quote, a public basis, or both, plus a binding. A binding may add `answer_facts` for facts the user explicitly asks to be told; the host rejects a reference whose executed `reference_reply` omits them before Review (see [requested answer facts](../grade_gen/README.md#requested-answer-facts)). `task_description` quotes `request` (whitespace and case ignored; `...` may join ordered spans); `basis` identifies public authority. Bindings freeze the scope, sources, fields, comparison and supported variation before Review. Stored packets with `tool_calls_proof` still load for regrading. Tool arguments may refer to earlier results with `$from`.
- **Review:** `{checks: [{check_id, verdict: ok|propose|design, problem}], request_gaps: [{quote, kind: ungraded_ask|premature_solution|unsupported_reply, owner: propose|design, problem}]}`. Every Design check appears once, in order; `ok` has an empty problem. Only demonstrated material defects enter `request_gaps`. Review owns public authority, complete scope, supported alternatives, expected-value grounding, and whole-request coverage; the host validates IDs, quotes and packet shape. A casual Propose-added unsupported reply duty returns to Propose; an essential unsupported Design/user outcome returns to Design. Tagged or complete bare JSON is accepted, but duplicate keys and truncated or ambiguous packets are rejected. Stored older reviews remain diagnostic evidence, not new runtime output contracts.
- **Backward Judge:** `<decision>`, `<evidence>`, `<check_results>` containing one Boolean for every Design check ID, and `<request_satisfied>` (with `<request_gap>` when every check passes but the request does not). A rejected reference goes back to Propose; a check-passing unknown whole-request verdict is unverified infrastructure, not success or an added retry. The Judge sees frozen bindings but separately checks the entire request.
- **Forward Judge:** `<decision>` and `<evidence>` for whether material calls and arguments are derivable from public information.

The host requires every Design check to appear in Propose evidence and Backward Judge results, with the Backward decision equal to the conjunction of those results. Review and both Judges must accept before GradeGen begins. The task request remains authoritative: neither Design nor evidence mapping can add a hidden requirement, and a successful final state does not erase an explicit ordering violation.

Propose validates opening source/preservation paths before executing and replaying the reference
for field disposition, retaining a successful attempt for construction. Path failures report all
bad stored keys within Propose's bounded tool-free binding repair. Missing goal dependencies can
reopen discovery within the same retry budget, except on a frozen contract repair. A new attempt
on the same Design receives the rejected draft when available and revalidates it from the opening
world. The draft never becomes an accepted reference on its own. Review does not demand
extra preservation assertions for unrelated records already protected by the host's closed-world
policy. Requested outcomes and protections inside selected scopes still need complete bindings.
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


Design and Grade retry invalid output through `@retry`, retaining their session. Propose owns one
linear packet history with bounded repairs; it has no nested outer retry or packet
hash protocol. SDK turn exhaustion after a prompt was sent becomes a candidate output failure,
not an unexplained lifecycle crash. A Contrast case whose labels miss its target is repaired once.
Judges and auditors restart in a fresh session with the error and full task.

After acceptance, GradeGen constructs executed near-misses and permitted variations, then audits a grader.
Grade's `unsupported_contract` and Audit's `contract_finding` both use a validated request quote and
concrete problem, preserving QueryGen-owned `contract_defect` feedback for at most
`max_contract_repairs` binding repairs. The host keeps the request, reference reply and reference
calls exactly fixed. Binding-only repair preserves the Design obligations and unnamed inherited
bindings; only host-recorded no-op preservation relabels are allowed. It reuses exact parent
execution and Forward approval, but reruns field disposition, Review, Backward and the no-op gate
before fresh Contrast and GradeGen qualification. QueryGen requires `grade_gen.audit_mode: always`
up front: qualification needs an independent Audit case for the final grader. The original
candidate and audit findings remain in construction diagnostics. A rejected rebinding passes its latest judge findings to the next attempt within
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

Review checks each frozen literal against that assertion's own public sources, including subject
membership, relationships, selection rules, units, rounding, timezone and source precedence.
Missing facts or rules, or excluded equally supported outcomes, produce a concrete check finding.
A reference choice is not authority; a competing calculation without supported alternative
premises alone is not a defect.

Propose can state a genuine user-owned selection criterion without leaking the answer, or repair
bindings to accept supported alternatives. `allowed_variation` prose cannot relax an exact
comparison. Essential inaccessible outcomes return to Design; Forward separately checks call
derivability. These semantic duties remain in Review, without the retired per-cell source-index
ledger. Historical `value_grounding` records and offline helper fixtures are not new admission
receipts or evidence of measured model recall. Frozen tasks are not migrated.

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
and the `scen_gen` section of [configs/gen/gen.yaml](<../../../configs/gen/gen.yaml>). CLI overrides are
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

`execute.execute_plan()` and `execute.replay_public_calls()` are the deterministic public-tool boundary. `scripts/gen/run_rollout.py` can replay saved reference calls without changing the lifecycle. Contrast case generation, evidence shaping, grader implementation, and grader audit live under `src/gen/grade_gen/`. Contrast writes one near-miss per Design check as an edit of the reference plan, each counting as negative coverage only for the check it targets, plus up to three variation edits realizing routes the bindings' `allowed_variation` permits; on hard runs, the blind rollout (`blind_collision_samples=1`) can additionally supply adjudicated external witnesses and hard negatives, which Contrast replays and independently judges; cases run concurrently.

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

**Evolution** (`max_task_evolve`; shipped canonical YAML is 0, hard `run_gen.py` runs override it to 1,
and the direct omitted-config `QueryGenConfig` fallback is 2 for standard / 1 for hard; 0 disables;
`task_evolve_levels` defaults to `[easy, medium]`)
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
