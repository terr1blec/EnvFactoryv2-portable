# EnvGen

EnvGen researches, drafts, implements, checks and judges one environment, then admits
it to the shared library. Settings live in
[env_gen.yaml](../../../configs/gen/env_gen.yaml).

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

## Research and Draft contracts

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

Draft may use a compact call example to disambiguate a high-risk rule; examples and
`Contrast:` labels are optional, not an admission quota or proof of correctness.
For example, capacity must hold at every instant: with capacity 4 and no buffers,
two separate 3-unit bookings allow a spanning 1-unit booking but refuse a 2-unit one.
Summing all intersecting bookings would wrongly refuse the legal case. Draft walks
the selected workflows silently from a possible default world, checking that
qualifications, reference data and time windows can be satisfied together. Missing
core decisions become grounded simulator choices or a simpler scope, not guesses by Code.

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
`None` and records `contract_conflict` and `failure_reason`. Reuse a saved report with

New Draft tools declare `writes: true/false`; parameters declare `required` separately
from any real `default` and explicit `nullable` semantics, using JSON Schema type names.
Actual defaults must match their declared JSON type and explicit nullability; a
contradictory default is rejected before replacing the accepted Draft context.
Ordinary tools need complete return contracts, not a copied success example per tool.
Declared handoff producers still require structured examples with the agreed wire projection.
The guidelines block must be present and non-empty. Draft is installed only after all
structural checks pass; a failed Draft cannot make its report eligible for reuse.

## Code admission checks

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
