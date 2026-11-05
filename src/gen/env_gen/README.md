# EnvGen

See the [shared artifact layout](../README.md#environment-library-artifacts) for
storage paths, per-operation reports and legacy compatibility.

EnvGen researches, drafts, implements, checks and judges one environment, then admits
it to the shared library. Settings live in
[env_gen.yaml](../../../configs/gen/env_gen.yaml).

Canonical generation settings use the configured DeepSeek Native model, request cap 5,
Draft ceilings of 20 tools / 10 entities / 10 guidelines, and four Judge rounds with
80 interaction steps per round. Code does not reapply the Draft surface ceilings.
The shared lifecycle configuration retains evolution; construction entrypoints disable
it locally, while explicit evolution keeps its existing scope and publication checks.

```bash
python scripts/gen/run_envgen.py \
  --environment-guidance "A payroll office with settlement and reconciliation" \
  --num-envs 1 --concurrency 1
```

`environment_guidance` is a short description of the desired environment. It remains
visible during research, drafting, coding and judging. It is optional; `null` lets
Research choose a gap in the available library. A CLI value overrides YAML; an empty
string explicitly clears configured guidance. `--config`, `--environment-config`,
and `--mode real|complex` select configuration, registry and construction style.

```python
from src.gen import Gen
from src.gen.env_gen import EnvGen, EnvGenConfig

config = Gen.load_config(EnvGenConfig, "configs/gen/env_gen.yaml",
                         environment_guidance="A payroll office")
name = await EnvGen(config).gen()  # Admitted name, or None if construction failed
```

## Research and Draft handoff

`research_guidance` (or `run_envgen.py --research-guidance`) optionally supplies source
URLs, reference environments and questions to Research only. EcoGen can supply a
different target for each member through its saved brief's `research_guidance` map.
Omitting it preserves ordinary discovery. Benchmark simulations can be reproduction
targets, with their observed behavior distinguished from vendor guarantees and needed
local adaptations. Research checks the selected environment's models, implementations
and tests within its existing retrieval budget; its findings reach later stages in the
normal research report, without repeating raw research directions in each stage.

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
Structured ecosystem handoffs fix the operation names, wire keys, envelope extraction
and replacement identity. Research and Draft cannot independently add wire metadata.
Opening presence follows the shared facts and `initial_time`, not the presence of a
literal wire example. Preserve stated existing records; an unsent record is absent
from its recipient. Valid source prerequisites and drafts may exist without their
later exports, approvals or receipts having occurred. Future schedules and expiry
dates are allowed; they do not justify a clock-skew or future-event waiver. The shared
opening/conflict instruction is used by Research, Draft and Code; incompatible fixed
facts still use the existing `contract_conflict` exit.
Producer Judge audits must exercise the named operation on an in-scope record reached
through public tools, using a new subject when the opening record is consumed or terminal,
and correct it when corrections exist. After each tool batch, successful producer outputs
use the same exact-path/key/finite-JSON check as EcoGen's source check. A definite violation
preserves partial evidence and routes to the existing Code repair path before another
Judge request. Refused prerequisites and tools outside the declared handoffs are unaffected.
The normal post-repair Judge path and round limits remain; no checklist or admission is
fabricated from the partial audit. Recipient audits require
fresh receipt, public readback and native atomic duplicate refusal; a generic getter
with documented arguments is valid. A refusal the shared facts do not authorize fails
even when the Draft prescribes it. After construction, EcoGen separately prepares one
bounded joint native workflow in separate member worlds, with legitimate local
prerequisites and one fresh actual transfer per declared edge. This replaces replaying
all independently prepared Judge payloads into an unprepared receiver default; it does
not replace per-member semantic review. Where the brief is silent about a peer field's
meaning, no stage may build a rule on a guess or place an obligation on the peer.

Before installing a Draft, declared producer/receiver tools, flat receiving parameters,
literal wire JSON types/nullability and structured producer example projections are
checked against the handoff. Optional extra receiver parameters are allowed; extra
required parameters, wrappers or dropped wire keys are not. This checks the shared
boundary without comparing new record values with the literal example or adding Code caps.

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
research is not relabeled on retry.

At admission, the published sketch's callable names and input parameters come from the
registered tools. Matching Draft business descriptions stay intact; the Judge artifact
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
Declared handoff producers still require structured examples with the agreed wire projection.
The guidelines block must be present and non-empty. Draft is installed only after all
structural checks pass; a failed Draft cannot make its report eligible for reuse.
Fresh environment names use the shared routing grammar and cannot shadow host environments.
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

The EnvGen config also carries `ecosystem_config_path`. Versioned YAML files pair the
registries explicitly, so `run_gen` inherits both from `ENV_GEN_CONFIG`; an explicit
`ECOSYSTEM_CONFIG_PATH` still wins for scenario selection and evolution binding.

## Budgets and checks

| Setting | Default | Meaning |
|---|---|---|
| `max_tools` | 20 | Draft-only ceiling on sketched public tools |
| `max_entities` | 10 | Draft-only ceiling on sketch entities |
| `max_guidelines` | 6 | Draft-only ceiling on guidelines; most environments need about 4 |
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

The Judge receives the complete current sketch and saved Research alongside the code.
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
Ecosystem builds pass their relevant shared handoffs internally as `handoff_contracts`.
Every admitted audit, including a rejudge, needs fresh producer calls or a recipient's
fresh receipt, full public readback and native atomic duplicate refusal in the original
accepting state. Readback may follow other writes through a continuous hash chain;
later expiry/prerequisite refusals never establish duplicate safety. Only explicitly
schema-declared date-time fields may normalize offset spelling while preserving the
instant and its full fractional-second precision. Source forwarding, other wire fields
and exact repeat arguments stay exact.
Repeated PASS claims missing this evidence get at most two correction prompts, then
finalization; unresolved omissions leave an incomplete audit rather than blaming Code.
A partial audit with a concrete failure routes that failure immediately, retaining only
validated items as the next rejudge baseline. Missing-call PASS claims are removed;
an audit with no live calls cannot lend any fresh live or guideline PASS.
An executed exact-repeat success, crash or write anchored to a fresh receipt fails S1
and returns to Code; only a Judge-identified defective Draft rule or omission triggers
Draft revision. Missing or inconsistent state hashes remain evidence gaps. Other
failures and the full ledger are preserved, with bounded representative feedback.
Declared optional receiver hints may accompany the wire. They remain part of the exact
repeat arguments; producer provenance and public readback compare the complete wire.
The controller immediately repeats each fresh receiving call before any other mutation,
records the real native result as `duplicate_probe`, and tells the Judge its outcome.
The Judge supplies public readback without repeating that probe for coverage. Missing
evidence feedback identifies incomplete receipts and components; valid current-audit
evidence survives a correction prompt. Dict and list tool results both serialize as JSON.
PASS evidence stays concise and shared sequences are cited once; FAIL reproduction,
expected behavior and repair details remain complete.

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

Existing evolution entry points remain available:

```bash
python scripts/gen/run_envgen.py --evolve tasks/<batch> --dry-run
python scripts/gen/run_envgen.py --requests tasks
```

`--evolve` and `--requests` are mutually exclusive. `--dry-run` and `--critique-only`
require `--evolve`. See [EVOLVE.md](EVOLVE.md) for revision, validation and publication.
