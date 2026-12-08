# ScenGen

ScenGen creates personas, phase plans, and initial states within an available ecosystem.
[EcoGen](../eco_gen/README.md) owns ecosystem design, member construction and binding;
ScenGen calls its model-free selection interface.

## Execution flow

1. **Admission** — load the environment and ecosystem registries and check environment authoring compatibility. An eligible ecosystem must contain only available environments and fit the ecosystem member cap.
2. **Selection / Scheduling** — select one existing usable ecosystem for the whole batch. An explicit `ecosystem_name` selects that entry; otherwise sample ecosystems proportionally to current member count, then sample a target environment uniformly within the selected ecosystem. Previous scheduling attempts do not affect selection weights.
3. **Plan** — reserve an advisory task-family/presentation target in `plan.json` before model work, then generate the strict `persona/scenario/phases` packet. The target environment must participate in the opening work, but a coherent single-environment task is welcome. Add systems only for necessary information or coordinated outcomes. `envs` stays cumulative: later phases retain earlier environments and may add zero or one member of the same ecosystem. Each external event changes the situation, not necessarily the amount of work or its difficulty. The private situation distinguishes materialized facts from remaining work and public-evidence-grounded decisions; it cannot fabricate observations or grant another actor's authority. Unsupported family/style hints are advisory gaps, not quota failures.
4. **Seed** — construct complete states from the public schemas, tools, persona, event and situation. Create only the affected records and meaningful alternatives the work needs, without minimum row counts, mandatory treatment classes or filler complications. Make every claimed complication concrete, leave remaining work unfinished, and return a `<manifest>` with paths the host resolves; dropped claims remain in the receipt. `materialize_seed_states()` validates the proposal. Advance follows the same principle within its existing permissions.
5. **QueryGen / Advance** — hand each successfully seeded lifecycle to QueryGen for task construction, execution, grading, and phase progression. When a later phase introduces environments, QueryGen calls ScenGen's Seed provider for their complete states; Advance handles changes to existing environments.
6. **Persistence** — preserve committed turns, dump stage logs, and write the batch summary, including failed or interrupted lifecycles. QueryGen owns task persistence and eligible SFT/RL exports.

`__init__.py` coordinates one lifecycle per batch. The production runner schedules
independent batches concurrently. Each lifecycle uses a subset of one ecosystem,
even when an environment belongs to several ecosystems.

Task-family and presentation allocation reuses the existing seed, batch ID and saved plans, without
consuming ecosystem-selection randomness. Family and presentation marginals take priority over
unused pairs; the target is not an exhaustive Cartesian quota. Ties are deterministic for fixed
history; synchronous reservation before the next await makes concurrent lifecycles in the runner
see one another's targets. Existing reservations are reused on retry/resume. Interrupted batches
release pending coverage until resumed; their saved target is retained. Historical plans need no
new fields.

Sampling distinguishes all planned hints, pending reservations, actual Review-assessed counts and
the grader-qualified subset. Only the latest 32 compact `run.json.quality` summaries supply actual
and qualified coverage; large task/construction files are not scanned. Missing legacy qualification
is unknown, not success. The advisory allocation still balances actual coverage and reservations,
not quotas or claimed difficulty. QueryGen writes bounded selected-goal examples using explicit
`consumer_selected` choices, alongside tool-computed/public-given counts and `goal_narrowing`.
Only consumer choices with concrete decisions and evidence are shown as residual work. Routine
goals remain useful without them. Recent storyline guidance reads at most 32 plans,
prefers shared ecosystem capabilities for cross-target examples, and labels planned situations,
requested hints, realized work and qualification separately. A Review label or grader qualification
does not establish independently usable coverage or measured semantic diversity.

Targets seek different supported business decisions, including ranked eligibility, identity/source
reconciliation and revision after new evidence, rather than renamed intake or call padding. Design's
earlier-task context uses reviewed decisions with concrete evidence and their qualification status,
not proposed lever names; missing Review evidence stays unknown. Supplied diagnoses and native
preview answers remain routine, and revision notes do not establish visual editing. Response-only
deliverables and unsupported full-fidelity/media claims require explicit redesign, not a state proxy.
Naturalness preserves necessary user facts and authority. Realized and qualified work, not planned
labels, must support diversity claims. Plan/Seed guidance does not enable hardening or environment
evolution. Describe each residual choice once with feasible alternatives and a public discriminant;
lookup/update/preserve follow-through is not several independent choices. Zero residual choices and
honest routine work remain valid regardless of the hint; no candidate-count or treatment-class quota
applies. Decision-delta, legal-replay and qualified-parent fallback requirements are unchanged.

Plan and Seed use the shared output-retry decorator with the configured retry budget. Both keep their producer session, so rejected output and validation feedback remain available for correction. Seed corrects a rejected state with a `<fix>` edit list against its last parsed `<seed>`, or resends a complete `<seed>`; the host repairs a comma lost at a line break and missing closing brackets before rejecting a seed as invalid JSON.

Seed's read-only `hash_seed_json` computes SHA-256 over the invariant's exact JSON content
projection, with sorted keys, compact separators and explicit `ensure_ascii`. `hash_seed_text`
returns the exact input text, UTF-8 byte size and SHA-256 without trimming or normalization.
Neither tool modifies state, silently repairs business counts or relaxes validation.
Materialization aggregates independent environment/collection/schema errors into path-addressed
feedback while respecting schema, clock, counter/reference and domain prerequisites. Invalid
candidates remain private; no partially valid world is published. Opaque domain validators still
report only what their own validation interface exposes. Seed includes settled history only when
discovery, comparisons or lifecycle prerequisites need it; unrelated collections need no filler.
Large dangling-reference failures show the total count and eight exact examples instead of
hundreds of repeated paths. All missing references still reject the transaction; fixing only
the displayed examples cannot make an invalid world pass.

Seed receives every phase's event, situation, environments and progress, not only the current
opening. It prepares stable prerequisite identities and reference data needed by later events
without materializing those events, downstream work or hypothetical earlier user actions.
When seeding a newly entering environment, actual existing lifecycle state grounds its links.
Planner capability notes distinguish replacement of existing paths/subtrees from keyed upserts
at declared writable collections, including collections beneath broad prefixes. Broad object
replacement is not automatically rejected or advertised as undeclared upsert; protected paths,
schema and domain invariants still apply. Boundary summaries remain private provenance shared by
Design and Propose, with materialized readback settling narrative discrepancies. Backward judges
public request/history and actual world evidence, not private boundary summaries.

Plan phases may additionally supply `public_input`: the complete literal message/document/wire
the next user task receives. Empty means an ordinary persisted-world event. Nonempty means the
input is new user evidence, not an already-applied database correction. The host publishes it in
the task request, and Advance performs no author writes or solver work for that event. Normal
clock progression and needed new-environment baseline seeding remain; permission failures for
ordinary state events still block. This supports an organizer changing a party size without
pretending that a booked table, request or slot was already altered by Advance.
Before freezing fictional public input, Plan must check the complete text for supported state/event
outcomes, not author an obligatory reply/reference handback the grader cannot observe. This changes
new authoring, never waives a duty already supplied. Planned discrepancies also need a repair or
replacement route with the required owner available in the current phase; a writable amount does
not make a pinned fleet/order identity editable. Unsupported immutable inputs remain blocked.

New openings must align mandatory delivery with an active recipient endpoint and a supported
receipt/ingestion route, source-truth work with a reachable complete body or sufficient authoritative
determination, and timing duties with a public deadline jointly feasible with lawful action/release
windows at the phase clock. Producer references, changed text/digests and declared timestamps are
not recipient receipt, content truth or actual action time. Preserve separate recording/notification
duties when refusal is appropriate. Redesign unsupported new input upstream before freezing; never
rewrite frozen input or invent observations to rescue it.

Seed materializes those prerequisites with consistent signed-in identities, subjects, versions and
exact complete-byte metadata, while leaving solver work undone and other subjects' private data
hidden. Existing native schema/domain admission remains the only deterministic Seed gate: no broad
semantic preflight judge or universal-private-visibility check is added. Targeted native API controls
cover configured HandInBox ownership/readback and distinguish draft content from submission receipts
and lawful submission windows from on-time completion. Prompt/structural regressions do not certify
model adherence or general opening feasibility.


Later situations must not assume an earlier ask stayed pending or became confirmed. Plan
against supported public operations and let the next task inspect the actual committed state.
Private Design or Seed narratives cannot overrule a published pricing formula or settle an
ambiguity between public all-record and affected-record scope.

Authoring distinguishes materialized records, authoritative public external input, permitted future
solver actions and private planning claims. Private plans/manifests never replace missing source
identities, release lineage or policy. A path resolution checks storage, not the claim's meaning or
public discoverability; invalid or ambiguous pointers are not evidence of absence. Design refreshes
manifest values against the current opening instead of trusting saved readback, and argument-ID
matches in evolution are only mention hints, not proof that a complication was resolved.

Producer corrections must fit the existing path/upsert policy and invariants. Use the permitted
producer route and public receiver import, or supply a complete legitimate external wire as public
input; do not rewrite immutable receiver snapshots or assume outside news fills missing facts.
Unsupported boundaries remain blocked/redesigned without weakening business guards. Policy citations
must entail the actual rule and its conditions: receipt temperature is not a transit policy. Preserve
expert observations for routine recording rather than manufacturing unsupported uncertainty, and do
not confuse attestation/metadata APIs with physical inspection, uploaded content or recipient receipt.
Design records explicit realization, redesign/narrowing, deferral or blockers in its existing rationale
and rejection artifacts; the private scenario is not an extra hidden solver contract.

The later-phase growth limit applies to newly generated Plans; saved tasks retain their scopes.
Opening scope has no minimum beyond one supported environment. Meaningful cross-system work is
appropriate when required by the goal, not as automatic complexity padding. Actual tool traces
and Review assessments remain separate from planning hints; no model quality pilot has been run.

## Ecosystem preparation

Use `run_ecogen.py` to design an ecosystem and build missing members (or `EcoGen.bind()`
to place unbound admitted environments in existing or newly created settings). These use
the independent `EcoGenConfig`. No queue file, threshold or flush option is required.
See [EcoGen](../eco_gen/README.md) for guidance, retries, binding and reports.

## Generation interface

Run from the repository root after configuring model credentials:

```bash
# Design an ecosystem and build its missing members (configure guidance in run.yaml).
python scripts/gen/run_ecogen.py

# Run Plan -> Seed -> QueryGen using maintained ecosystems and run.yaml settings.
python scripts/gen/run_gen.py

# Run with an isolated experiment YAML.
python scripts/gen/run_gen.py --config path/to/experiment.yaml
```

All scheduling, selection, library, model/runtime, and component settings live in
[`configs/gen/run.yaml`](../../../configs/gen/run.yaml); `run_gen.py` only takes
`--config` and `--resume PATH...`. A requested `scen_gen.ecosystem_name` that is
absent, too large, or contains unavailable members fails selection. New batches always
reuse existing ecosystems; `eco_gen.enable_envs_extension: true` opts into EcoGen's
assessment and missing-member construction (disabled by default, and never creates a
new ecosystem). Current workflow Grade admission still applies. Create new ecosystems
separately with `run_ecogen.py`.
Without `--resume`, `run_gen.py` starts with ScenGen and continues through QueryGen and
GradeGen. `--resume PATH...` runs serially, loads saved tasks or branches from saved phases,
and uses frozen bindings without ecosystem preparation or environment evolution.

Model, budget cap, timeout, retry, `max_concurrent_agent_runs`, `disable_web_tools`,
and `run_id` settings are configured in `shared` (or per-stage sections) of `run.yaml`;
provider keys, concrete model identifiers and base URLs remain in `.env`. Plan/Seed
An explicit `shared.run_id` must be a single filename component (no slash, backslash,
or NUL); it is preserved in initial batch status, plan, admissions, and evolution
records. Omitting it keeps one generated identifier for the process, independently
of any explicitly named runs. Resuming with a different configured id retains the
previous invocation in `run.json`'s `attempts`.
`agent_settings` live under `scen_gen` in `run.yaml`. The
[component inventory](../README.md#parameter-inventory-by-component) documents runner
bindings and conditional component policy separately from shared tuning.

Programmatic callers supply all three stage configurations:

```python
from pathlib import Path

from src.gen.scen_gen import ScenGen

gen = ScenGen(scen_config, query_config, grade_config, batch_folder=Path("tasks/<batch_id>"))
chains = await gen.gen()  # List[QueryGenContext], including failed chains
summary = gen.last_batch_summary
```

Settings live in `scen_gen`, `library`, and `shared` of [run.yaml](../../../configs/gen/run.yaml).
A batch folder holds exactly one lifecycle; the shipped configuration allows at most 3 phases,
with separate caps of 16 members per ecosystem and 8 distinct environments per lifecycle. These caps
do not require every member to participate. `agent_settings.plan` and
`agent_settings.seed` control production agents; ecosystem agents belong to `eco_gen`.

The batch summary is merged into the batch folder's `run.json`; the same folder ([layout](../query_gen/README.md#saved-tasks)) holds the Plan, status, environment snapshots and every stage's logs, including for a lifecycle that fails before its Plan is accepted. The summary saves target environments, chain outcomes, errors, and artifact paths. Scheduling attempts are recorded before model work, so failed attempts count too; they are not evidence of successful tool use. Inspect `lifecycles_completed`, `valid_tasks`, and `qualified_graders` separately. Task folders and exports follow QueryGen's configuration.

## File structure

```text
scen_gen/
├── __init__.py       # ScenGen, config/context, selection, Plan, Seed, and batch persistence
└── prompts.py        # Plan and Seed prompt templates
```

Seed validation is implemented in `src/tools/world_author.py`. Later task execution and phase progression are coordinated by `src/gen/query_gen/run.py`; see the [QueryGen module guide](../query_gen/README.md).
