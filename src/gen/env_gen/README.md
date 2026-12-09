# EnvGen

See the [shared artifact layout](../README.md#environment-library-artifacts) for
storage paths, per-operation reports and legacy compatibility.

EnvGen researches, drafts, implements, checks and judges one environment, then admits
it to the shared library. Settings live in the `env_gen`, `library`, and `shared`
sections of [run.yaml](../../../configs/gen/run.yaml).

Canonical generation settings use `model: deepseek` with `api_mode: chat_completions`
and structured SDK tools (`responses` is also supported), agent-run cap 4,
Draft ceilings of 30 tools / 10 entities / 8 guidelines, and four Judge rounds with
80 interaction steps per round. Code does not reapply the Draft surface ceilings.
Code may call `run_member_case(calls, assertions)` while writing. It runs the saved member
from an isolated default world, with up to six public calls and 1,200 characters of feedback.
`member_case_limit` defaults to two invocations per member build across coding rounds and
construction retries. Each result gives the remaining allowance. Zero disables this tool.
The submitted candidate still goes through Judge.

The curated profile disables automatic evolution; set `env_gen.evolve: true` in YAML
to enable it after each task lifecycle.
Source and admission artifacts commit before optional raw-log attachment. A later log I/O
failure is reported but does not turn a durable admission into a failed requested build.

```bash
python scripts/gen/run_envgen.py --config path/to/experiment.yaml
```

`env_gen.environment_guidance` is a short description of the desired environment. It
remains visible during research, drafting, coding and judging; `null` lets Research
choose a gap in the available library. `env_gen.mode` (`real` | `complex`),
`env_gen.num_envs`, `env_gen.concurrency`, `library.*`, and `shared.*` all live in the
same `run.yaml` file (`--config PATH` selects an experiment file). `env_gen.concurrency`
bounds parallel environment construction and requested builds, whereas
`shared.max_concurrent_agent_runs` bounds agent runs within a generator. API keys,
concrete provider model identifiers and base URLs remain connection settings in `.env`.

`research_guidance` is consumed only by Research; Draft surface ceilings apply only
when drafting; admission/Judge budgets apply when their validation runs. Evolution
policy is separate and needs an enabled evolution path. EcoGen supplies member
identity, opening time and the workflow brief in code as internal build bindings;
user YAML files must not set `expected_name` or `expected_initial_time`. Self-test allowance is component policy,
not permission to bypass required admission.

`run_envgen.py` accepts only `--config PATH`, `--requests ROOT`, `--evolve FOLDER...`,
`--critique-only` and `--dry-run`. Construction count, concurrency, guidance and budgets
stay in YAML. The last two flags require `--evolve` and are mutually exclusive;
`--requests` and `--evolve` are mutually exclusive. There is no standalone grade or
repair command; `repair` remains an action of batch-driven evolution.

```python
from src.gen import Gen
from src.gen.env_gen import EnvGen, EnvGenConfig

config = Gen.load_config(EnvGenConfig, "configs/gen/run.yaml",
                         environment_guidance="A payroll office")
name = await EnvGen(config).gen()  # Admitted name, or None if construction failed
```

WorldAuthor preflight preserves valid broad object prefixes. Root inspection
explains writable prefixes and declared keyed collections: `replace` only targets existing
paths, while new keyed rows require an exact
`collections` declaration plus applicable permissions. Protected descendants still apply.
Code instructions require declarations for externally populated inbound keyed tables,
without misclassifying singleton objects or composite-keyed history.

## Research and Draft handoff

`env_gen.research_guidance` in `run.yaml` optionally supplies source URLs, reference
environments and questions to Research only. EcoGen can supply a different target
for each member through its saved brief's `research_guidance` map.
Omitting it preserves ordinary discovery. Benchmark simulations can be reproduction
targets, with their observed behavior distinguished from vendor guarantees and needed
local adaptations. Research checks the selected environment's models, implementations
and tests within its existing retrieval budget; its findings reach later stages in the
normal research report, without repeating raw research directions in each stage.

Set the guidance in a copy of `configs/gen/run.yaml`, preserving the other run settings:

```yaml
env_gen:
  research_guidance: >-
    Inspect primary payroll documentation and comparable simulator implementations;
    identify settlement, reconciliation and correction workflows and their constraints.
```

```bash
python scripts/gen/run_envgen.py --config path/to/experiment.yaml
```

When guidance asks for caller-supplied calculations or analysis commands, the real-mode
Draft defines the operations supported on simulated data. Judge uses a legal input
outside the examples to check whether its result follows from the computation.

Research supplies source facts and candidate workflows; Draft selects the public surface
and settles the simulator's behavior. The seven report sections stay compatible in both
modes. Shared fields, rules, reference values and response shapes are defined once, with
operation-specific differences alongside each operation. Reports preserve source types,
units, defaults, nullable fields and constraints, and distinguish source behavior from
simulation adaptations or scenario choices. They describe necessary fixture prerequisites
instead of populating a second opening database.
For unverified APIs, Research keeps established business facts and constraints while
Draft chooses local models, signatures and JSON responses. Mutable peer records need
an arrival/update path; seed examples alone do not define a closed eligibility catalog.
The complete local report remains Draft's business basis. Explicit user requirements
and admitted-member contracts are fixed. Uninstantiated model-proposed future business
IDs, quantities and event times are illustrative; use feasible fresh cases instead of
weakening a grounded rule to reproduce an impossible example. Wire structure, protocol
tags, units/enums, fixed references, meanings and identity/correction rules stay fixed;
opening and actual transferred values remain unchanged. Material fixed-contract conflicts
still stop the build.
Research identifies consequential source events and evidence, their applicability,
and uncertainties in the existing sections.


After Code repairs a judged candidate, the existing deterministic replay checks run the
previous Judge's actual calls against the new implementation and its current default
world before another model audit. This catches regressions in reached states that an
empty default probe cannot exercise; it adds no model request or Judge round. Obsolete
call signatures are not invented business failures, and checker failures remain unassessed.

Draft defines each shared business rule once in the owning entity's `lifecycle`; local
rules belong in tool `behavior`. Definitions settle the relevant records/statuses, time
boundaries, aggregation and exceptions, and name the operations and readbacks that must
preserve them. Tool entries add operation-specific effects; guidelines retain the same
scope and time qualifiers without repeating worked examples.
Decisions use unrounded values unless the governing rule requires rounding. Relevant
new observations or source amendments can invalidate historical approvals before
re-evaluation. Corrections define which derived values refresh; replacements preserve
history while retiring the original contribution. Decision sources and consequential
qualifiers remain available through public readback.
For declared fixed-decimal inputs, Code uses Decimal or integer smallest units before
arithmetic, with sufficient precision for derived ratios and exact endpoint policy.
Display rounding and arbitrary epsilons cannot redefine qualification. Judge tests
the endpoint and both sides, plus equivalent measurement representations where useful.
Replacement evidence cannot become obsolete solely because an older record arrived
later, including equal timestamps; future evidence cannot clear current blockers early.

Draft may use a compact call example to disambiguate a high-risk rule; examples and
`Contrast:` labels are optional, not an admission quota or proof of correctness.
For example, capacity must hold at every instant: with capacity 4 and no buffers,
two separate 3-unit bookings allow a spanning 1-unit booking but refuse a 2-unit one.
Summing all intersecting bookings would wrongly refuse the legal case. Draft walks
the selected workflows silently from a possible default world, checking that
qualifications, reference data and time windows can be satisfied together. Missing
core decisions become grounded simulator choices or a simpler scope, not guesses by Code.
Selection/fallback across several records and edits that change the selected record must
re-check dependencies; cancelling a non-contributor must not change other results.
Copied or repeated observations must identify their source of truth and permitted corrections.
New local tool designs derive contract-fixed fields from referenced local records instead
of adding redundant caller overrides. Independent observations/business roles, overridable
defaults, agreed external receive/import fields and fixed API contracts remain supported;
legitimate repair corrects or selects the authoritative source.
Deadline failures need a public recovery or explicit terminal outcome with resource release;
late recovery retains any missed obligation the contract tracks.
The shared Draft/Judge instructions require correctable records, later readback of retained
caller values, causal event times, authoritative source copies, conserved-resource balances
and reachable core outcomes.
Scope prioritizes complete workflows within the Draft ceilings, including necessary correction,
void and receiving paths. Irreversible contrast alternatives need independent discoverable inputs
or a normal create/receive path; a single consumable fixture is insufficient. Judge
also tests supported repeat replacement, corrections received after a dependent physical
event while preserving its true event time, and new upstream identities/cross-ID predecessors
where selected workflows support them. Unavailable audit input is not a tested leg; a
missing promised prerequisite path is a failure.

These are design instructions, not a host proof of business correctness. Business rules
stay in lifecycle/behavior text, which reaches both Code and Judge. Code reuses a private
validator for a rule shared by create/update, checking the complete resulting record
before writing and preserving Draft-specific exceptions; structural metadata
for tool effects and parameters is described below.
Research and Draft examples use small representative records rather than repeating full
fixtures. Research admission requires content under each section, with no minimum
character count; this is a structural
check, not a claim that its business rules are correct. Code still receives the complete
report, sketch and guidelines, so the handoff does not discard needed reference data.
An opened Research wrapper missing its final close is recovered before requesting a resend;
XML inside the report remains content and the same section checks still apply.
Research, Draft and Code may return a non-empty `<contract_conflict>` block explaining
an unresolved material conflict and the required change. The controller stops without
nudging normal output, retrying Code, judging or admitting that candidate. Malformed
conflict output remains subject to normal output retries. Standalone `gen()` returns
`None` and records `contract_conflict` and `failure_reason`; EcoGen also stops local
retries against the unchanged brief. Reuse a saved report with
`gen(research_report=report, offline_research=previous.offline_research)` so model-only
research retains its original provenance. On the native HPC4 route, an explicitly named, guided
member can save complete entity and tool definitions from its first Draft request. The assembled
sketch must pass the wire, schema and business checks. Code writes the initial module in
syntactically valid portions using the existing write/edit tools. An interrupted initial Draft
or Code request can also use this protocol on its fresh-session retry. Each stage uses its own
model setting. A named member interrupted by HTTP 502 before writing any code can recover its
settled Draft on the next invocation. Recovery matches the full member prompt and revalidates the Draft.
For a recorded Research turn it also verifies the original research scope. If the caller supplied the
study, the same text and its declared offline status can be passed again. The new admission records
the originating Draft and runs its own Judge.
For native handoffs, the full received payload identifies an immediate repeat. Draft and Judge follow
`duplicate.mode`. The default `reject` requires native refusal. `return_existing` requires the original
receipt ID at the declared path. Both require unchanged recipient state.
A scoped source correction supplied for the latest Judge-round-limit rejection can reuse that
proposal's Draft. The corrected module passes the usual source checks and starts a fresh Judge
without any prior verdict credit.

At admission, the published sketch's callable names and input parameters come from the
registered tools. Decorated tools expose the parameters in their public Python signature. Matching Draft business descriptions stay intact; the Judge artifact
retains `draft_sketch` and added/removed names in `tool_catalog_changes`. Catalog alignment
does not certify a removed capability or replace the original business contract.
The same reconciliation is applied to an admitted evolution revision and published
atomically with its source. Original Draft business text is preserved, rather than
rewritten from Code's documentation.

New Draft tools declare `writes: true/false`; parameters declare `required` separately
from any real `default` and explicit `nullable` semantics, using JSON Schema type names.
Actual defaults must match their declared JSON type and explicit nullability; a
contradictory default is rejected before replacing the accepted Draft context.
Ordinary tools need complete return contracts, not a copied success example per tool.
The guidelines block must be present and non-empty. Draft is installed only after all
structural checks pass; a failed Draft cannot make its report eligible for reuse.
Fresh environment names use the shared routing grammar and cannot shadow host environments.
Draft output examples may declare `writes: true` alongside `return` for a recorded negative business
outcome. A native refusal cannot write, even to an audit log. The marker stays in the sketch.
Judge receives the complete current Draft, including entity fields and output examples,
and fresh-build Code repair prompts retain that contract across session restarts.
An ordinary implementation repair cannot redefine it. A failed Judge item may explicitly
set `target: "draft"` when the contract itself causes the defect. Fresh generation then
reuses Draft with the previous contract, all failure feedback and saved Research; it keeps
the name and validates the replacement before installing it. The next audit starts afresh,
with no old PASS evidence or extra Judge budget. Admission artifacts retain the original
Draft and revision diffs in `draft_revisions`. Published scoped revisions never redraft.
Fresh admissions cannot replace an existing library entry; deliberate changes use evolution.
Existing sketches remain readable; mechanical checks
use legacy name/prose inference only when a `writes` declaration is absent.

The `library` section of `configs/gen/run.yaml` carries both registry paths and the curated
library folders; `run_gen --config PATH` selects a custom `run.yaml` across generation,
evolution, and binding.

## Budgets and checks

| Setting | Default | Meaning |
|---|---|---|
| `max_tools` | 30 | Draft-only ceiling on sketched public tools |
| `max_entities` | 10 | Draft-only ceiling on sketch entities |
| `max_guidelines` | 8 | Draft-only ceiling on guidelines; most environments need about 4 |
| `max_iterations` | 20 | Code and Judge stages; research and draft spend only their own output retries |
| `max_judge_rounds` | 4 | Started Judge audits per attempt, including incomplete/provider-failed audits; exhausting it rejects the attempt |
| `max_interaction_steps` | 80 | Tool rounds per Judge audit; the Judge is told when 4 remain |
| `expected_initial_time` | None | Optional ecosystem opening instant; default-world mismatch returns to Code repair |

The three surface ceilings apply only when validating Draft output. Code repairs may
add a necessary discovery or recovery tool; there is no post-Code tool-count, schema-size,
or default-world-size rejection. Existing revisions still preserve their frozen interface.
Enum parameters are probed with an unlisted value: it must be refused without changing
state. The schema already exposes accepted values; errors need not repeat them.
Dates are detected from temporal name endings, unambiguous calendar prefixes, or schema
`format: date/date-time`, never
from descriptive prose. An opaque identifier mentioning an auto-generated date does not
therefore acquire calendar validation; `time_zone`, `day_of_week` and `on_behalf_of` do not
match. A domain record whose status is `error` remains a completed outcome; error-only
envelopes and explicit refusal markers remain refusals.

Admission checks also exercise small legal numeric boundaries and non-finite inputs, and verify that successful
writes leave strict JSON which round-trips through the state schema and passes the
state-only domain invariant hook. Judge-call replay
checks every write and samples several reachable pre-states per tool. These checks do
not apply Seed/Advance editing permissions to public transactions. A checker that cannot
run leaves the candidate unassessed and blocks admission instead of silently returning
no findings.
Read purity is checked on successful baseline and probed calls alike. A successful
read that changes a counter, record or other state is a defect; probe worlds are isolated.
A successful mutating baseline may also receive one `Z`/`+00:00` UTC spelling probe,
preserving fractional digits and existing date-name/schema detection. Acceptance is not
required: only the existing state-validity and refusal-atomicity checks apply. Sampling
and caps are unchanged; this does not infer chronology rules from timestamp-looking IDs.
Non-finite probes target `number` parameters, including omitted optional ones; non-finite
floats are outside an `integer` parameter's declared type. Numeric-text probes require
explicit numeric documentation and a successful finite baseline; numeric-looking identifiers
are insufficient. Readback and causal chronology remain semantic
Judge checks: a missing string in sampled output or acceptance of a historical date alone
does not prove a defect.

For members generated from a workflow guide, Judge receives the role, shared guidance, local Draft, guidelines and candidate code. It checks public reads and writes, local prerequisites, visible results and invalid inputs. Eco Grade assesses cooperation with the other members. The default Judge effort for a workflow member is `low`; `agent_settings.judge.effort` takes precedence. Research remains available to the author.

On a workflow rejudge the host replays the previous call sequence in a separate fresh world, comparing each result and state transition. A changed result stops reuse at that step. Only an earlier directly tested PASS with fully reproduced evidence is eligible for item reuse after diff review. For partial L1 coverage, matching calls to unchanged tools may be combined with fresh calls to the remaining tools. A changed Draft, earlier failure or untested obligation needs a fresh check. A workflow Judge can mark an item `decision: null` when the required call is still missing. That keeps the audit incomplete; only concrete failures are sent for repair.

Standalone Judges receive the complete current sketch and saved Research alongside the code.
The Draft defines scope and specific rules, but cannot waive the workflow invariants.
Research-stated consequences of selected workflows remain expected unless explicitly excluded
with a grounded scope reason. It tests applicable amendments, recovery across records, effective-time boundaries,
and terminal readback with positive controls. It must execute Draft contrasts and one
nearby variant per contrast, and distinguish Observed, Inferred and Not tested evidence.
Its hidden clock control tests an external event, not a recovery available to the operator.
These executed cases strengthen coverage;
they do not certify every business rule or replace independent regression fixtures.
Once a tool crashes inside its own code, the controller leaves the audit 3 more tool
rounds to report the blocker rather than spending its budget around it. A re-verification
must include every checklist item. An explicit `Reused:` PASS reviews the unchanged
source/diff; omitted items never inherit evidence. `Fresh+Reused:` L1 may combine fresh
tool calls with previously successful coverage of unchanged methods and their helpers,
only after an L1 PASS and with the same default-world hash. Changes to models, module
code, construction or dynamic dispatch conservatively invalidate mixed reuse. The Judge
still reviews indirect business effects; aliases, indirect method references and repeated
method definitions also fall back to fresh coverage. Mixed L1 never exempts fresh L3/L5 probes.
Host-preverified reads may supplement operability coverage, but mixed L1 still requires
a successful public call by the current Judge. A fresh overflow finalizer receives complete
calls, results and state hashes; evidence that cannot fit its existing budget leaves the
audit incomplete and cannot publish a source.
The Judge reads tool documentation from the tool schemas, so its copy of the source
omits tool docstrings, and it sees at most 4,000 characters of a tool result (its
ledger keeps the whole result). The audit control `advance_time` (through the
environment's `advance` hook) lets it test date rules live without new environment
tools; it is replayed by the post-Judge probes and never counts as evidence.

A gateway content rejection (`unauthorized_access_rejected`) refuses the same payload
every time: Research then restarts once without web tools, and other stages abort
instead of resending it.

Use [EcoGen](../eco_gen/README.md) to design an ecosystem and build its missing members
with bounded retries. `run_envgen` generates independent environments; it does not
select or bind ecosystems.

## Evolution

EnvGen builds environments and also evolves them. Building runs Research → Draft → Code → Judge
and commits a new environment. Evolution reads one saved task batch, critiques it once, and runs the
critique's independent actions (at most one per environment) in parallel. Each action revises one
environment with the same CodeAgent and checks, validates it against the batch, has the edit reviewed,
and publishes it through its own library transaction.
The revision baseline must match its published source hash. Shared business briefs are frozen
for the edit and rechecked under the publication locks (and before a dry-run reports success),
so an ecosystem change during coding or review rejects the stale candidate.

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
A clean batch needs at least one assessed phase; an empty or entirely deadline-skipped phase list
does not establish qualification for complexity mode.


| File | Role |
|---|---|
| `evolve.py` | Decision contract, critique, revise-and-validate, edit review, publication (`EnvEvolution` mixin on `EnvGen`) |
| [`environment_library.py`](../../tools/environment_library.py) | Shared source capture, `commit` and recovery: one flock + receipt protocol for readers, admissions and revisions |
| `evidence.py` | Failure evidence (`build_evidence`), the batch's blocks (`batch_blocks`), reference trajectories (`reference_evidence`), env tool refusals and exceptions Propose met (`tool_refusals`), the critique's code view |
| `validation.py` | Interface, runtime checks, fail/pass witness, decompose chain, saved-reference replay, behavior diff |

### Evolution storage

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

Publication validates every resolved destination before writing files or a rollback receipt.
Only the library root, configured environment/ecosystem registries and the triggering batch's
`run.json` are recoverable destinations; symlinks cannot make an external report publishable.
Keep transaction-bound reports inside the library even when other diagnostics use an external root.
The standalone evolution CLI returns a nonzero exit status for failed or incomplete validation,
while preserving completed actions and candidate evidence.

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
of observed Propose refusals and exceptions, grouped by tool and error code with counts and message context.
There is no separate per-log group cutoff: the critique's shared character budget bounds the digest, with
explicit omission markers. Native responses are paired with their call by `call_id`; XML logs are supported too.
Evidence files up to 256 MiB are read. An unreadable log produces both a warning and a critique-visible
unavailable-evidence diagnostic; it is not treated as refusal-free.

Block-identified definitions and a correction's exact repair-scope bindings are supplied in full as
`bindings`, using the current edit baseline; they are not lost inside a general code excerpt.
An `unchanged` decision needs only `action` and a concrete `reason`, plus the wrapper's block verdicts
when requested; it does not repeat edit-only evidence, preservation or regression fields.

Every shared environment of the batch is offered, each with its current shared source as the edit
baseline. One revised by another batch after this batch ran is marked `changed_since_batch`: the
critique sees the current code and its prior publications, the witness preflight and validation run
on it. A saved reference the baseline cannot reproduce is skipped (`baseline_drift`) only when the
candidate preserves the baseline's complete replay outcomes and final state.
Excluding such environments hid them from 50 of 98 critiques in run 224521.

### Evolution configuration

Evolution overrides live in the `env_gen` section of `configs/gen/run.yaml`; common
settings come from `shared` and omitted controls use their Python defaults.

All five actions are enabled by default: `repair`, `clarify`, `extend`, `request`, and
`decompose`. Each batch still exposes only the actions eligible for its evidence and mode.
In publish mode, `request` builds a missing system through normal EnvGen admission. Read-only
modes propose it without building. `run_gen` delegates binding to EcoGen, which creates a new
ecosystem when no existing setting fits or has capacity. Failed binding preserves the admitted
system; rerunning binding discovers unfinished work from the registries. Existing task snapshots
stay frozen. There is no maintenance queue, threshold, or flush operation.

| Key | Meaning |
|---|---|
| `evolve` | `run_gen` evolves after each lifecycle when `env_gen.evolve: true` |
| `evolve_actions` | allowed subset of repair, clarify, extend, request, decompose |
| `evolve_mode` | `publish`, `dry_run` (validate, never publish) or `critique_only` |
| `max_evolve_actions` | at most 3 parallel actions from one critique, one per environment, by default |
| `max_evolve_repairs` | at most 1 correction after failed action validation by default |
| `agent_settings.critique` | critique agent model, effort and token overrides; otherwise inherits common settings |
| `evolve_review` | a ReviewAgent judges each validated edit before publication (default true) |
| `agent_settings.review` | reviewer model overrides; a different provider decorrelates it from the critique |
| `max_evidence_chars` | evidence plus code-view budget for the critique |

### Evolution entry points

```bash
python scripts/gen/run_gen.py --config path/to/experiment.yaml   # set env_gen.evolve: true in YAML
python scripts/gen/run_envgen.py --evolve tasks/<a> tasks/<b> --dry-run
python scripts/gen/run_envgen.py --requests tasks                # build envs evolution requested
```

`--evolve` processes folders in order. After an earlier folder publishes, later folders critique that
environment on its current source (`changed_since_batch`, see below). Pass `--config PATH` to
either entry point to select a custom `run.yaml` (including `library.environment_config_path`).

`--evolve` and `--requests` are mutually exclusive. `--dry-run` and `--critique-only`
require `--evolve`.

### Evolution actions

| Action | When | What may change | Witness |
|---|---|---|---|
| repair | wrong behavior on schema-valid input | exact declared tool/helper/constant bindings; no schema change | fails before, passes after |
| clarify | misleading documentation | docstrings only; imports, annotations, schemas and executable code stay unchanged (AST-checked) | none |
| extend | tasks need state no tool reads, or a step the real system supports that no tool performs | new read or write tools over existing state fields | fails before, passes after (calls the new tool) |
| request | a whole system is missing | builds a new environment through full EnvGen checks and Judge admission | normal EnvGen admission |
| decompose | every phase qualified and read tools embed a related record the reference used | those tools return the record's id, through definitions no other tool reaches; a resolver read tool may be added | explicit field projections checked on the saved worlds (below) |

Private helpers reached by module lifecycle or authoring hooks remain preserved dependencies;
they are not dead code or exclusively owned by a decomposed public read.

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

### Evolution validation

- **Admission.** The candidate must pass EnvGen admission: a frozen interface, and `run_checks`
  findings beyond those the baseline already had.
- **Contract.** Authoring permissions are unchanged. Decompose may add read tools only.
- **Edit scope.** Extend and decompose preserve existing module/class import bindings, class bases,
  class decorators and definitions outside their allowed scope. New helpers and fresh import
  bindings are allowed; rebinding an existing name is not a new definition. Clarify uses the
  same interface check as repair and cannot narrow input acceptance through annotations.
- **Revision feedback.** Every CodeAgent prompt (first, bounce or fresh-session restart) carries
  the original instruction and witness, the host scope, the research report and, after an edit,
  a diff against the frozen baseline, plus the latest findings or error. The initial baseline appears
  once rather than again inside feedback. Scope is AST-checked before a candidate is
  imported or run.
- **Witness.** Repair and extend: the declarative regression runs on both sources from the same
  opening (default worlds, the batch's latest saved world `"saved"`, or a written state), during
  final candidate validation. Baseline assertions marked `"preserve": true` must already pass,
  and at least one correction assertion must fail, or baseline execution must violate a world
  invariant. For repair, a constructor exception on a schema-valid canonical opening can also
  establish baseline failure; the candidate must initialize that same opening without changing it.
  On an extension's baseline, calls to missing tools of the member being extended
  produce the normal unknown-tool result, so the witness can demonstrate the missing
  capability. Invalid openings and missing tools from other members still reject;
  candidate execution continues to require registered tools.
  The candidate must pass every assertion and world check, and an extension must successfully
  call a tool it added. On the baseline, that same member-local call runs through the public
  dispatcher and returns its native unknown-tool refusal. An unknown member is never substituted.
  Decompose uses the reference-derived checks above.
  An explicit member opening replaces that member's state; it is not an overlay on the saved world.
  Omitted fields use schema defaults, so copying batch records without their referenced directory
  rows is invalid. Prefer `"saved"` for batch records, or defaults plus public setup calls. Neither
  form bypasses opening-state validation, and invalid openings return precise feedback before Code.
- **References.** Every saved valid reference must replay on the candidate. On divergence, complete
  baseline and candidate executions are compared, including later calls and final state, while retaining
  the intentional decomposition result exemptions. Only matching executions qualify as `baseline_drift`;
  matching error locations or diagnostic prefixes is insufficient. JSON comparisons keep booleans distinct
  from numbers. A new divergence or incomplete replay rejects the edit. No usable references means
  `skipped`; a checker crash rejects, with evidence retained in `validation.json`.
- **Witness reach.** The critique-time preflight also traces the baseline: a repair witness whose calls
  never run a line of the scoped definitions (or a function line naming a scoped constant) fails for
  another reason, so it goes back to the critique before Code runs (0043, 0046 in run 235040).
- **Published preservation.** Successful member-local public witnesses are retained in evolution history and
  replayed on every later revision, with duplicate cases
  checked once through the same baseline-opening witness runner. Calls, opening states and state assertion roots must all
  belong to that member; cross-member cases stay in the triggering batch rather than becoming an
  unusable standalone regression. A failed replay blocks the candidate.
  Decomposition's reconstruction checks do not waive retained witnesses: a split that breaks a prior
  public assertion is rejected rather than leaving the library incompatible with its regression history.
  New assertion paths use literal JSON arrays; legacy pointers remain readable, with the same rule
  that a missing key never equals JSON null.
- **Behavior diff.** After the references pass, every call the batch recorded to the environment
  (XML and native tool calls from Propose sessions, construction attempts and references) runs alone
  on each saved world (default, seeded openings, phase worlds) against the baseline and the candidate.
  Recorded calls matching witness parameters still run on these worlds: the witness covers only its own opening.
  `validation.json` keeps `behavior`: `newly_accepted` (old refused, new accepts: a loosened guard),
  `newly_refused`, `changed`, and `unexecuted`, the changed candidate statements no witness, reference
  or probe executed. These are facts for review, never a rejection by themselves.
- **Review.** A ReviewAgent (`evolve_review`) reads the decision, the batch evidence it cites, the
  complete original implementation, sketch and research, prior publications, the complete diff,
  witness observations, behavior diff and decomposition counts. Each finding is marked `blocking`; any blocking finding
  rejects the edit (the verdict is derived, so a defect cannot publish as a note, as 0026 and 0076 did in
  run 224521). A reject names its owner (critique or code); it becomes `failure_stage: "review"` and takes
  the correction path below. An interrupted review with no verdict can resume using its saved action
  directory. The repair caller checks the original guidance and contract. The revision worker checks
  the baseline and admitted candidate, repeats validation, and requests a fresh independent verdict
  before publishing. Non-blocking findings publish with the revision as `review_notes`, and later
  critiques see them in `prior_publications`. The checks prove
  an edit meets its own witness; the review asks whether the diagnosis and semantics are right, which
  no check can (run 235040 published 5 harmful edits among 33 that every check passed).
  Original code and diff are not excerpted: unchanged consumers and schema constraints are needed to
  judge the edit. Evidence excerpts use `max_evidence_chars`; cited artifacts absent from the critique's
  packet are read from the batch. Candidate validation and diff are saved before review; reviewer errors
  or interruption keep the edit unpublished and retain the evidence with `failure_stage: "review"`.
  Missing critique/review output is `incomplete`, distinct from a demonstrated rejected edit. A review
  must explicitly include `findings` (possibly `[]`); an omitted list cannot approve publication.
- **Correction.** A failed validation is returned as feedback within `max_evolve_repairs`.
  Code can correct its implementation; Critique can correct authentic witness prerequisites,
  parameters or an assertion's path, move a call index only to follow the same call past an inserted
  prerequisite, and append preserve assertions, while keeping the same action,
  environment, intended behavior, expected JSON values/types and preservation obligations. Answering a review
  rejection, it may also add the sibling definitions a partial finding names to the repair scope.
  Completeness means the declared rule, not all gaps in the same tool: a merge-reason repair does not
  also require expanding unchanged ISBN acceptance. Unrelated unchanged gaps are non-blocking notes;
  another branch violating the declared rule remains blocking even outside the initial edit scope.
  If resolving a blocking finding would change the frozen behavioral target or expected value, Critique
  must withdraw with `unchanged`, not repeatedly request a correction the guard forbids. No fresh target
  is started inside that correction budget. The withdrawal decision and reason are saved in its attempt;
  the action retains the original validation rejection and diagnostics, and no candidate is published.
  A correction keeps the original diagnosis as the published reason. Correction must not
  weaken assertions to make a bad candidate pass. Exhausted actions retain their failure evidence;
  parallel actions are unaffected. Stale publications and
  failed builds are not corrected.
- **Publication.** A commit holds an exclusive directory `flock` on the library and writes a receipt
  holding every replaced file's previous bytes and the publishing registry path. A crash receipt is
  restored under that lock before the next commit or mutable registry source capture.
  Ordinary registry readers use the same lock/recovery protocol, check published hashes when present,
  and capture source bytes before releasing the lock; module execution happens afterward. Loading a
  missing library does not create directories. Frozen bundles and builtin loading keep their own paths.
  run_gen also locks every shared environment in the lifecycle's frozen scope during evolution;
  overlapping scopes serialize, while disjoint scopes can evolve concurrently.
- **Stale check.** Recheck the edited source/metadata and affected peer sources, briefs,
  receipts and newly added dependencies under library→ecosystem locks. Frozen shared business
  contracts include every shared scope and an initially empty set; adding any shared scope during
  repair therefore requires a new review. Receipt-only changes on descriptive scopes are not
  business-contract changes. Independent writers remain mergeable; conflicting edits are
  rejected without publishing their candidates. Resolved source, metadata and registry destinations
  are frozen too: identical bytes at a retargeted symlink do not authorize writing its new target.
- **History.** A publication keeps the original Judge admission/current validation in
  `envs/judges/<env>.json` and appends to `revisions` in `envs/evolution/<env>.json`. Each revision
  records the action and reason, publication timestamp, triggering batch name/path, before/after code
  hashes, edit/run IDs, validation summary, reusable local regression and any non-blocking `review_notes`.
  Existing judge revisions move to the history on the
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
