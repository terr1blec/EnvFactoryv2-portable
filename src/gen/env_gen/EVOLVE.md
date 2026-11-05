# Environment evolution (part of EnvGen)

EnvGen builds environments and also evolves them. Building runs Research → Draft → Code → Judge
and commits a new environment. Evolution reads one saved task batch, critiques it once, and runs the
critique's independent actions (at most one per environment) in parallel. Each action revises one
environment with the same CodeAgent and checks, validates it against the batch, has the edit reviewed,
and publishes it through its own library transaction.

```text
EnvGen.for_evolution(config).evolve(batch_folder)
  failing batch  -> critique (defects mode)    -> repair | clarify | extend | request | unchanged
  qualified batch -> critique (complexity mode) -> decompose | unchanged, or repair | extend when
                     its Propose sessions met env tool refusals or exceptions; phases the soft
                     deadline skipped do not count against a batch
  timed-out batch -> unchanged: unfinished work is no environment evidence
  edits          -> in parallel, each: EnvGen.revise (private runtime, frozen interface) -> validate -> review
                    -> library.commit
```

| File | Role |
|---|---|
| `evolve.py` | Decision contract, critique, revise-and-validate, edit review, publication (`EnvEvolution` mixin on `EnvGen`) |
| `library.py` | `commit` and `recover_pending_publication`: one flock + receipt transaction for admissions and revisions |
| `evidence.py` | Failure evidence (`build_evidence`), the batch's blocks (`batch_blocks`), reference trajectories (`reference_evidence`), env tool refusals and exceptions Propose met (`tool_refusals`), the critique's code view |
| `validation.py` | Interface, runtime checks, fail/pass witness, decompose chain, saved-reference replay, behavior diff |

## Storage

The shared library keeps current source, sketches, research and admission metadata.
Published revisions also have a compact index under
`<library>/reports/environments/<env>/<edit_id>/evolve.json`.

Each invocation writes task-specific evidence to
`<batch>/reports/environments/<operation_id>/`, with action and attempt subdirectories.
Raw agent traces use `<batch>/logs/environments/<operation_id>/` in the CLI. Detailed
validation and diffs exist only at the actual attempt level; summaries reference them.
Attempts preserve complete baseline/candidate source, candidate sketch and admission.
Single-action/no-retry configurations omit the corresponding subdirectory levels.
Re-running a batch creates a new operation ID instead of replacing its older reports.
All modes save diagnostics; only publish mode merges the outcome into `run.json`.
Read-only modes preserve current library files, and the published library index shares
the source rollback transaction.

Publication histories carry batch-relative references to the exact attempt, and the
viewer supports both these reports and legacy `logs/EnvEvo` paths. See the
[shared artifact layout](../README.md#environment-library-artifacts).

The aggregate `evolution.actions` retains each action's outcome, including failures after
an earlier successful publication. Single-action results keep their top-level fields.

In defects mode the critique also receives the batch's blocks: Propose world blocks, failed chains
(such as Seed) and failed advances, read untruncated from `construction.json`, `run.json` and
`lifecycle.json`. It must attribute each (`environment`, `design`, `seed`, `solver`, `grader`,
`infrastructure` or `unknown`); `evolution.blocks` keeps those verdicts. The check covers every
block, not whether a verdict is right. The code view covers the tools the evidence calls and the
functions a block's traceback frames or raise messages point to (`failure_sites`), with the module
constants they and the state defaults use, the research report's items about those tools, and the
environment's latest publications (`prior_publications`), so a decision does not loosen a researched
rule or silently contradict an earlier edit. In both modes the evidence carries `tool_refusals`, a digest
of every refusal and exception env tools returned to Propose (code, message and the valid values beside it,
counted per tool), beside the failure excerpt; in run 134116 the excerpt alone missed 82 of 222 refusals of
failed batches. Native results are paired with their call by `call_id`. `tool_refusals` reads both XML and native tool-call logs;
evidence files up to 256 MiB are read (Propose logs reach ~100 MB; the former 32 MiB cap silently hid
39% of refusals in run 224521), and a log that still cannot be read is logged, never treated as clean.

Every shared environment of the batch is offered, each with its current shared source as the edit
baseline. One revised by another batch after this batch ran is marked `changed_since_batch`: the
critique sees the current code and its prior publications, the witness preflight and validation run
on it, and saved references the new baseline cannot reproduce are skipped (`baseline_drift`).
Excluding such environments hid them from 50 of 98 critiques in run 224521.

## Configuration

Evolution overrides are in `configs/gen/env_gen.yaml`; common settings come from
the sibling `gen.yaml` and omitted controls use their Python defaults.

All five actions are enabled by default: `repair`, `clarify`, `extend`, `request`, and
`decompose`. Each batch still exposes only the actions eligible for its evidence and mode.
In publish mode, `request` builds a missing system through normal EnvGen admission. Read-only
modes propose it without building. `run_gen` delegates binding to EcoGen, which creates a new
ecosystem when no existing setting fits or has capacity. Failed binding preserves the admitted
system; rerunning binding discovers unfinished work from the registries. Existing task snapshots
stay frozen. There is no maintenance queue, threshold, or flush operation.

| Key | Meaning |
|---|---|
| `evolve` | run_gen evolves after each lifecycle (`--evolve` / `--no-evolve` override) |
| `evolve_actions` | allowed subset of repair, clarify, extend, request, decompose |
| `evolve_mode` | `publish`, `dry_run` (validate, never publish) or `critique_only` |
| `max_evolve_actions` | at most 3 parallel actions from one critique, one per environment, by default |
| `max_evolve_repairs` | at most 1 correction after failed action validation by default |
| `agent_settings.critique` | critique agent model, effort and token overrides; otherwise inherits common settings |
| `evolve_review` | a ReviewAgent judges each validated edit before publication (default true) |
| `agent_settings.review` | reviewer model overrides; a different provider decorrelates it from the critique |
| `max_evidence_chars` | evidence plus code-view budget for the critique |

## Entry points

```bash
python scripts/gen/run_gen.py --num-batches 6 --evolve          # evolves after each lifecycle
python scripts/gen/run_envgen.py --evolve tasks/<a> tasks/<b> --dry-run
python scripts/gen/run_envgen.py --requests tasks               # build envs evolution requested
```

`--evolve` processes folders in order. After an earlier folder publishes, later folders critique that
environment on its current source (`changed_since_batch`, see below). Both entry points accept
`--environment-config PATH` to select the shared environment registry. Use `run_gen --env-config`
or `run_envgen --config` to select another EnvGen YAML.

## Actions

| Action | When | What may change | Witness |
|---|---|---|---|
| repair | wrong behavior on schema-valid input | exact declared tool/helper/constant bindings; no schema change | fails before, passes after |
| clarify | misleading documentation | docstrings only; imports, annotations, schemas and executable code stay unchanged (AST-checked) | none |
| extend | tasks need state no tool reads, or a step the real system supports that no tool performs | new read or write tools over existing state fields | fails before, passes after (calls the new tool) |
| request | a whole system is missing | builds a new environment through full EnvGen checks and Judge admission | normal EnvGen admission |
| decompose | every phase qualified and read tools embed a related record the reference used | those tools return the record's id, through definitions no other tool reaches; a resolver read tool may be added | explicit field projections checked on the saved worlds (below) |

**Decompose** replaces embedded related data with a reference hop (A→B, B→C); whether later
tasks need the hop is a separate measurement. Critique validates the decision structure,
evidence paths and edit scope without executing a runtime witness. Final candidate validation
checks baseline applicability and probes the saved target reads on each reference's opening
and final world, comparing the baseline and candidate:
- **Lost.** Every named tool must demonstrate a split on a successful saved-world probe. Projected
  fields disappear from each result object; leaving a named shortcut unchanged cannot exempt it
  from bypass checks. Uncalled tools are probed with saved arguments or no arguments when supported.
- **Hop.** The resolver takes an id the tool now returns, plus only arguments the tool already
  takes. A "chain" that re-reads the subject by its own argument is no hop (UCC evo444).
- **Reach.** Reconstruct the complete old JSON result using the declared field mapping, one record
  at a time. Values, JSON types, nulls, booleans, row order, duplicates and all unmapped data must
  match. The resolver's declared identity must equal the requested string/integer id, with parent
  context when needed. Returning the right bag of values on the wrong fields/parents fails.
  Related ID lists resolve in their original order, including duplicates; each projected field
  reconstructs a list. Empty lists are checked but cannot alone demonstrate a split.
  Every required record is checked; more than 200 distinct resolutions per call rejects as incomplete.
- **Known bypasses.** Other reads (called with saved arguments, no arguments, or the target's
  required arguments) must not return a projected fact for the same subject: the parent's field
  under its name, or the related record's field under that record's id. Statuses, booleans, nulls
  and small numbers count; an equal value on an unrelated record does not. The shortcut must link
  the parent through its arguments or the same result record; a roster of related records without
  that link is an alternative lookup, not a bypass. Name demonstrated shortcuts in `tools` too, or
  choose unchanged when a split would remove legitimate API behavior.
- An environment is decomposed at most once per run (`run_id` in its evolution history).
- Parameters, write tools and the state schema never change, so saved worlds stay valid.
- Saved references replay with result comparison skipped for the decomposed tool only, which must
  still succeed where it succeeded. The final state must still match, because read results never
  change state.
- A helper that another tool also reaches stays unchanged: the published AirCargo decompose
  (evo439_0002) changed `_shipment_summary`, which also shaped `create_shipment`'s result.
- Every decomposition probe checks that its read leaves the opened world unchanged, including
  resolver and alternate-read calls that return errors. Default-world probes alone do not cover
  these reads on nonempty saved worlds.

The critique declares the small projection contract before CodeAgent revises the environment:

```json
{
  "tools": {
    "orders_get_order": {
      "records": "",
      "id": "shipment_id",
      "fields": {"shipment_status": "/status", "shipment_tracking": "/tracking"}
    }
  },
  "resolver": "orders_get_shipment",
  "resolver_id": "/id"
}
```

`records` points to the same result object or list of objects before/after (e.g. `/data`). `id`
is a direct field on each candidate object holding one ID or an ordered ID list. `fields` maps each removed field to a JSON pointer
in the resolver result; `""` can copy a whole embedded object. Envelopes use pointers such as
`/data/id` and `/data/status`. For a grant returning `assignment_ids`, use
`"fields": {"assignments": ""}` and resolve each ID to its full assignment record. Empty lists
remain valid when another saved-world probe demonstrates a nonempty split.
The selected records container keeps its object rows; related fields may become ID lists. Changed
outer container shapes, partial-object transformations and multiple unrelated splits per tool
are outside this bounded contract.
The tool map replaces the former name list; old decision shapes are rejected, with no legacy branch.

Exact reconstruction establishes preservation on the probed worlds, not general semantic identity
when records are indistinguishable in every observed field. Bypass checks see only executed
arguments and observable field/record identity: renamed or computed equivalents go undetected, and
no check proves every solver needs the hop.

Write-side splits were left out on purpose: changed parameters would break every saved
reference's replay. So were new business rules: they change outcomes of old trajectories.

## Validation

- **Admission.** The candidate must pass EnvGen admission: a frozen interface, and `run_checks`
  findings beyond those the baseline already had.
- **Contract.** Authoring permissions are unchanged. Decompose may add read tools only.
- **Edit scope.** Extend and decompose preserve existing module/class import bindings, class bases,
  class decorators and definitions outside their allowed scope. New helpers and fresh import
  bindings are allowed; rebinding an existing name is not a new definition. Clarify uses the
  same interface check as repair and cannot narrow input acceptance through annotations.
- **Revision feedback.** Every CodeAgent prompt (first, bounce or fresh-session restart) carries
  the original instruction and witness, the host scope, the research report and a diff against the
  frozen baseline, plus the latest findings or error. Scope is AST-checked before a candidate is
  imported or run.
- **Witness.** Repair and extend: the declarative regression runs on both sources from the same
  opening (default worlds, the batch's latest saved world `"saved"`, or a written state), during
  final candidate validation. Baseline assertions marked `"preserve": true` must already pass,
  and at least one correction assertion must fail, or baseline execution must violate a world
  invariant. For repair, a constructor exception on a schema-valid canonical opening can also
  establish baseline failure; the candidate must initialize that same opening without changing it.
  The candidate must pass every assertion and world check, and an extension must successfully
  call a tool it added. Decompose uses the reference-derived checks above.
- **References.** Every saved valid reference must replay on the candidate. When one does not, the
  baseline replays it too; a reference the baseline diverges from at the same point (the same call,
  or the final state; a revision published since the batch ran, nondeterministic code) is skipped and
  counted in `baseline_drift` rather than blamed on the candidate. An earlier or different candidate
  divergence rejects, and the reason names the result keys or state that changed. No usable references means `skipped`. A checker crash rejects the edit; the evidence stays in `validation.json`.
- **Witness reach.** The critique-time preflight also traces the baseline: a repair witness whose calls
  never run a line of the scoped definitions (or a function line naming a scoped constant) fails for
  another reason, so it goes back to the critique before Code runs (0043, 0046 in run 235040).
- **Behavior diff.** After the references pass, every call the batch recorded to the environment
  (XML and native tool calls from Propose sessions, construction attempts and references) runs alone
  on each saved world (default, seeded openings, phase worlds) against the baseline and the candidate.
  Recorded calls matching witness parameters still run on these worlds: the witness covers only its own opening.
  `validation.json` keeps `behavior`: `newly_accepted` (old refused, new accepts: a loosened guard),
  `newly_refused`, `changed`, and `unexecuted`, the changed candidate statements no witness, reference
  or probe executed. These are facts for review, never a rejection by themselves.
- **Review.** A ReviewAgent (`evolve_review`) reads the decision, the batch evidence it cites, the
  complete original implementation, sketch and research, prior publications, the complete diff, the witness observations and
  the behavior diff and the decomposition counts. Each finding is marked `blocking`; any blocking finding
  rejects the edit (the verdict is derived, so a defect cannot publish as a note, as 0026 and 0076 did in
  run 224521). A reject names its owner (critique or code); it becomes `failure_stage: "review"` and takes
  the correction path below. Non-blocking findings publish with the revision as `review_notes`, and later
  critiques see them in `prior_publications`. The checks prove
  an edit meets its own witness; the review asks whether the diagnosis and semantics are right, which
  no check can (run 235040 published 5 harmful edits among 33 that every check passed).
  Original code and diff are not excerpted: unchanged consumers and schema constraints are needed to
  judge the edit. Evidence excerpts use `max_evidence_chars`; cited artifacts absent from the critique's
  packet are read from the batch. Candidate validation and diff are saved before review; reviewer errors
  or interruption keep the edit unpublished and retain the evidence with `failure_stage: "review"`.
- **Correction.** A failed validation is returned as feedback within `max_evolve_repairs`.
  Code can correct its implementation; Critique can correct authentic witness prerequisites,
  parameters or an assertion's path, move a call index only to follow the same call past an inserted
  prerequisite, and append preserve assertions, while keeping the same action,
  environment, intended behavior, expected values and preservation obligations. Answering a review
  rejection, it may also add the sibling definitions a partial finding names to the repair scope.
  A correction keeps the original diagnosis as the published reason. Correction must not
  weaken assertions to make a bad candidate pass. Exhausted actions retain their failure evidence;
  parallel actions are unaffected. Stale publications and
  failed builds are not corrected.
- **Publication.** A commit holds an exclusive `flock` on `envs/` and writes a receipt holding every
  replaced file's previous bytes. A receipt left by a crash is restored by the next commit (under the
  lock it can only be a dead committer's) or the next run_gen start. run_gen locks every shared
  environment in the lifecycle's frozen scope during evolution; overlapping scopes serialize,
  while disjoint scopes can evolve concurrently.
- **Stale check.** It covers only the edited environment (registry entry, source, sketch, judge
  record and evolution history). A stale edit is `rejected`.
- **History.** A publication keeps the original Judge admission/current validation in
  `envs/judges/<env>.json` and appends to `revisions` in `envs/evolution/<env>.json`. Each revision
  records the action and reason, publication timestamp, triggering batch name/path, before/after code
  hashes, edit/run IDs, validation summary and any non-blocking `review_notes`. Existing judge revisions move to the history on the
  first successful publication. Source, history, judge, registry and batch outcome share the rollback
  receipt; dry runs and rejected changes add no published history. This is a change record, not an
  complete source archive by itself: versioned attempt folders preserve baseline/candidate
  bytes, and historical tasks retain their frozen `tasks/<batch>/envs/` code.
  Recovery of an interrupted later publication preserves previously committed actions and records
  the rolled-back edit separately as `recovered_edit_id`.
  Rejections stay in their batch (`run.json` `evolution.actions` and each action's logs);
  the critique sees the newest three on the same baseline source (`earlier_rejections`), and the
  revise agent sees those of the same action and overlapping tools/bindings first. The same reader
  counts the decomposition failure cap.
