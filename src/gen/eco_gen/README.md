# EcoGen

See the [shared artifact layout](../README.md#environment-library-artifacts) for
storage paths and legacy compatibility.

EcoGen owns ecosystem design, member construction, binding, and selection. It uses
EnvGen to implement missing environments. ScenGen calls `EcoGen.select()` to select
an available ecosystem before Plan → Seed → QueryGen.

## Commands

Run from the repository root:

```bash
# Design one ecosystem and build its environments.
python scripts/gen/run_ecogen.py \
  --ecosystem-guidance "A university and its regular partner institutions" \
  --environment-guidance "Keep each department's records and permissions separate"

# Resume missing member builds, or create this exact ecosystem name.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --no-enable-envs-extension --max-env-retries 1

# Let Design optionally add systems that close gaps in a saved ecosystem's workflow.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --enable-envs-extension

# Design several ecosystems sequentially; a failed one does not stop the rest.
python scripts/gen/run_ecogen.py --count 20

# Reassess an existing ecosystem without extending or building it.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --grade

# Bind all currently unbound environments; create settings for those that do not fit.
python scripts/gen/bind_eco_env.py

# Limit binding to selected environments.
python scripts/gen/bind_eco_env.py --environments PayrollDesk \
  --ecosystem-guidance "An employer and its regular service partners"
```

`run_ecogen` creates one ecosystem by default; `--count N` designs and builds N
sequentially and reports a failed batch if any ecosystem fails. Each design sees the
briefs already saved by earlier iterations. Member builds retain their configured
concurrency and share the generator's request gate; there is no second ecosystem
worker pool or consecutive-failure breaker. Completed results remain recorded if a
later iteration is interrupted. Saved unfinished briefs reserve new member names;
only admitted capabilities may be reused by another design. Library scans run off
the event loop. The EnvGen config is read once per run. `--ecosystem NAME` loads its
saved brief and optionally extends it according to
`enable_envs_extension`. Registered members must be loadable, lifecycle-compatible and
have readable capability sketches, using the same checks as binding. Broken members
are reported rather than rebuilt. Missing members are built in parallel with
`concurrency` from configuration. The canonical configuration uses member concurrency 5,
a shared request cap of 5 and two additional full EnvGen retries, without guidance.

`--enable-envs-extension` (configuration: `enable_envs_extension`, default true) lets
the same Design agent assess the saved `--ecosystem NAME` before construction. It may
add useful compatible members, or return the ecosystem unchanged; no addition is required.
The saved name, existing responsibilities, opening instant and handoffs stay fixed.
Facts stay verbatim, with additional facts appended after a blank line. Added members
must connect to the existing workflow through declared handoffs. Admitted members are
reused, so new handoffs must fit their actual public APIs and wire formats.
Extension Design receives the admitted members' public schemas, exact default opening
worlds and source-bound audit examples, including legacy members whose saved brief has
no facts. Proposed wires from reused producers must match their passing audit's actual
output keys and payload_path before the expanded brief is saved or construction begins.
The expanded brief is saved before builds, invalidating the old handoff receipt; all
handoffs are then validated together before the ecosystem becomes ready again.
A failed build retains the expanded brief and admitted members. Resume with
`--no-enable-envs-extension` to finish its missing builds without another design pass,
including when the YAML enables extension. Without a saved named ecosystem, generation
still designs a new ecosystem. `run_gen.py` also invokes this design/build flow for
a sampled reused ecosystem when extension is enabled; standalone ScenGen selection
and binding do not initiate extensions. Reuse weights usable ecosystems by their
current environment counts and chooses the target role uniformly, without attempt counts.
Concurrent changes to the saved brief cause the stale extension to be rejected.
If no member is missing and the saved handoff receipt still matches the unchanged
contract and every current source hash, resume keeps that receipt and does not
start another audit. A changed contract, missing member, or stale/failed receipt
still requires joint validation.


`max_env_retries` counts additional full EnvGen attempts: 1 means at most two attempts
per missing member; 0 disables retries. Exceptions, no admitted result, and unexpected
names are failures, and the build report records EnvGen's reason. Every attempt uses a
fresh EnvGen with the same expected name, ecosystem brief and guidance; a retry drafts
again from the previous report when it yielded a valid Draft; otherwise Research runs
again, preserving its offline provenance. An explicit unresolved contract conflict
stops that member's attempts and is retained in the build report; an unchanged brief
is not retried as if the conflict were a transient generation error. Cancellation propagates.
A member that still fails makes the ecosystem build fail. The complete proposed brief
and admitted members are retained: rerunning with `--ecosystem NAME` retries only the
missing members, without redesigning the ecosystem or discarding completed work.

Without guidance, design picks a setting in a domain no existing ecosystem covers. Design
sees a catalog capped at 12,000 characters from the live registry plus `catalog_paths`:
keywords, place, members and workflow shapes, with aggregate cues when details exceed
the cap. Full-catalog name collision validation still applies. A
design that adopts more than `max(2, members // 3)` members of one existing ecosystem is
rejected and redesigned. The brief's `facts` (place, IANA time zone, dates, currency)
reach every member build.
New multi-member designs must be connected by declared handoffs, ignoring direction.
Shared theme or reference data alone is insufficient. Design feedback asks to remove
peripheral members before inventing extra transfers. This check does not apply to
historical registry entries or binding, and adds no member-count limit.

Design may also return an optional `research_guidance` map. Keys are exact member
names; values are non-empty source targets and research questions. For example:

```json
{"research_guidance": {"SalesWorkspace": "Inspect AutomationBench's Salesforce state models, tool implementations and tests for lead conversion, opportunity updates and readback; identify simulator-local adaptations."}}
```

The map is validated and saved with the brief, so resume and member retries retain
the same targets. Each missing member receives only its own entry, appended to any
`research_guidance` in the EnvGen YAML. Existing member implementations are not rebuilt.
Extensions preserve saved targets and may add targets for added members. Binding keeps
existing targets. This is research metadata, excluded from business handoff fingerprints
and runtime ecosystem rendering; changing a source suggestion alone does not invalidate
a handoff receipt. It is not a verified API specification or permission to alter fixed
shared contracts. Research distinguishes simulator behavior from vendor guarantees and
passes its findings to Draft in the ordinary report; raw source-search instructions
are not added to Draft/Code/Judge prompts.

Pass a name and direction through the existing command; no direction-specific YAML is needed:

```bash
python scripts/gen/run_ecogen.py --config configs/gen/eco_gen_new.yaml \
  --ecosystem CedarSales \
  --ecosystem-guidance "Explore a concrete B2B sales and customer-operations setting. AutomationBench (https://github.com/zapier/AutomationBench) is one optional reference. Choose the institutions, members, workflows and sources that best fit; Research may independently search and compare other primary sources."
```

Suggested complementary directions are sales/customer operations, customer support and
engineering, digital marketing, recruiting/employee lifecycle, company finance, and
internal project/vendor operations. Start from their business needs and existing-library
gaps. Design chooses the concrete setting, members and useful workflows; any per-member
research guidance suggests sources and questions while preserving Research's freedom
to search and choose better evidence. Design also has search/extract when web tools
are configured, alongside read_sketch for existing capabilities. AutomationBench is a reference, with copying or
reproducing a specific application required only by an explicit user instruction.

New multi-member designs also provide `handoffs`: producer, recipient, producing and
receiving tool names, one complete literal `payload`, and `payload_path` (an object-key
array; `[]` means the producer's whole response). This defines the wire separately
from native response envelopes and local routing/audit metadata. Corrections retain
source version and replacement identity in the same wire shape. Facts state what both
members must read identically: units, enums and null meaning; that version identity alone
orders records (unrelated measurement corrections retain the source-event time).
For each versioned wire, facts settle what the ID identifies, which wire identity fields
stay fixed under it, which corrections change it,
what the version counter orders and which prior ID/version a predecessor names.
Members follow the same native correction policy; preserving received IDs does not
imply one universal stable-ID revision model. Facts explain any supported composition
of reissue and later revision, without prescribing artificial correction fixtures.
Facts also name relevant stable shared parties, sites and lookup codes with their IDs
and names. The receiving
tool accepts every later producer record, including corrections, and refuses duplicate
imports atomically; acknowledging a preloaded record is insufficient. Every new member
receives these requirements (`HANDOFF_BUILD_RULES`). Facts specify which example records
exist at `initial_time` and whether they have been sent. Existing records retain their
shared values, while unsent records are absent from recipients. Later wire examples do
not create completed opening events; source prerequisites and unfinished drafts may
exist, as may future schedules, deadlines and expiry dates. Research, Draft and Code
must not invent clock skew or future-event tolerances to process an example early.
For already shared opening records, facts define the complete wire values once per
business ID/version and identify their holders. Private state may differ. Fresh designs
prefer a coherent minimal opening while preserving required workflows and fixed facts;
only relevant stable references are seeded, and future business IDs do not become
closed lookup catalogs merely because they appear in a wire example.
Wrong identity or time entries need correction
or retirement/reissue; an unsent correction never requires dispatching known-wrong data.
Facts distinguish each response's own version from the upstream record/version it
authorizes, the receiver's own current prerequisites and the exact handoff or physical
event that changes ownership/custody. Peer-owned prerequisites use actually received
records; ongoing peer-currentness requires a declared update handoff. A promised post-send correction needs a native
peer path; otherwise its scope is an unsent draft or a Research-grounded terminal
outcome. A reservation does not establish physical completion.

After member admission, EcoGen retains the static check of actual producer wire shapes
from the latest passing, source-matched member audits. It then runs one joint native
workflow smoke using the configured ecosystem model and the shared request gate,
bounded to `min(max_interaction_steps, max(40, 6 * handoffs))` tool rounds. Members have separate worlds; the auditor prepares
legitimate local prerequisites through public APIs, including the receiver's own prior
request/order. An explicit shared-clock control permits real external time passage.
Its committed or rolled-back transitions also enter each member's execution ledger,
so later receipts retain state-hash continuity without treating clock controls as
business-tool evidence. Observed producer wire values are checked against the loaded
receiver's primitive JSON types/nullability; enum, format and business refusals stay
outside this check. Validation protocol 4 invalidates older handoff receipts.
There are no hidden world edits, fabricated peer payloads, field aliases or argument maps.

Each declared edge needs at least one fresh successful transfer. The controller links
an actual earlier producer output through the declared `payload_path` verbatim to a
fresh receiver state change, a nonmutating public read retaining every typed wire
value, and native duplicate refusal without writes in the original accepting state.
The controller makes that exact repeat immediately after a fresh receipt, records the
native result, and never recursively probes it again. Public readback may follow other
writes through a continuous hash chain; an expiry refusal later cannot prove duplicate
safety. Only schema-declared date-time readbacks may normalize the same instant's offset
spelling. Source forwarding and exact-repeat arguments stay exact. Ordinary public
getter/list arguments are valid; they need not repeat wire field names. An already-held
opening duplicate is not fresh proof. Every additional observed mutating receipt also
needs a complete witness. Counts report both fresh and completed receipts.

Duplicate classification uses the shared state-continuous evidence scanner, not an
unbounded history of matching arguments. A legitimate native state change can permit
the same wire to be received again; its new receipt still needs readback and duplicate
proof. No-op acknowledgments, crashes, partial writes and incompatible observed wire
types cannot be hidden by earlier successful witnesses. Controller-blocked fabricated
calls never establish native duplicate safety.

Where correction or withdrawal is promised, the auditor exercises that real path and
checks that the old contribution is no longer actionable. Unresolved business blockers
prevent success even when mechanical receipt evidence is complete. The auditor must
read the last tool results and give a later tool-free final assessment. Complete evidence
on the last tool round gets one bounded assessment outside that tool budget. This is a
bounded joint smoke, not certification of every business rule
or arrival order. Per-member Judge supplies its own producing and receiving evidence.

Failure remains in the operation's `build.json` and prevents `Ecosystem ready`; admitted members stay
saved. A controller-owned `handoff_validation` receipt binds protocol version 4, shared
scope/facts/wire and the actually loaded member source hashes. It remains necessary for
model-free selection across runs; no receipt counts or duplicate derived closure state
are persisted in the registry. Existing fully evidenced two-transfer audits remain valid.
Pending, failed, stale or older-protocol receipts are unavailable to ScenGen selection
and binding. Models cannot issue passing receipts. Briefs without `handoffs` remain
valid descriptive memberships and retain their existing admission policy.
New designs also specify a timezone-aware `initial_time`:
each member's default `current_time` must represent that instant, with opening fixtures
and deadlines aligned to it. Equivalent offsets are accepted. A mismatch is repaired
before Judge; incompatible reused members are rejected before saving the proposal.
Legacy briefs without this field remain valid. EnvGen's stage output retries and
code/Judge iterations remain separate budgets.
Design labels explicit user requirements and admitted-member contracts as fixed.
Model-proposed examples remain subject to Research feasibility checks; prefer an
unfinished opening handoff over prescribing an unsupported future approval.
Uninstantiated future business IDs, quantities and times are illustrative unless fixed
by user requirements, admitted contracts or opening facts. Use feasible fresh cases with
the same wire structure, types, protocol tags, units/enums, fixed references and business
meaning; preserve declared identity/correction rules and actual transferred values.
Material fixed-contract changes still require a shared brief update. Never weaken
grounded rules to reproduce an impossible future example. Member Research remains
independent; the pipeline does not yet exchange peer reports or settle their joint
unknowns automatically.
ScenGen also passes the setting's facts and member responsibilities directly to Seed,
so re-authored worlds preserve relevant shared formats and source values. Seed uses
the scenario phase time and includes the literal example only when relevant; the
ecosystem's default opening instant does not override the lifecycle clock.

Binding existing members validates any proposed shared opening instant against their
actual defaults. If a saved setting or opening instant changes during matching, the
stale proposal is discarded instead of merged into the changed setting.

The ecosystem brief is saved before construction. If builds fail, rerun with the name
printed in the logs or listed in the registry. Already registered members are reused.
Build reports record each member's attempts under
`<library>/reports/ecosystem/<name>/<operation_id>/build.json`.
If publication succeeded before a logging error, EcoGen verifies and reuses the
registered member. Cancellation stops sibling builds and waits for started registry
transactions to settle before returning.

## Independent grading

`--grade` requires an existing `--ecosystem NAME` and `--count 1`. It ignores
`enable_envs_extension`: no Design, member build, or member code changes occur.
`await gen.grade(name="HarborCloud")` returns the same structured report as the CLI.
An explicit grade always reassesses the current snapshot, even with a passing receipt.
Normal generation retains its existing receipt cache.

Grading freezes the shared brief, member registry entries, source bytes, sketches and
admission metadata. It checks loadability, authoring, opening clocks and current
admission, then checks observed producer wires against receiver schemas and runs the
existing bounded joint audit in private worlds. An evolved member with current admission
but no matching historical Judge ledger can collect fresh public outputs; old-source
ledgers cannot certify it. A proven type incompatibility stops before model calls.
Descriptive memberships without handoffs use member preflight alone.

Reports are written as `<library>/reports/ecosystem/<name>/<operation_id>/grade.json`. They
include hashes, protocol/scope, findings with owners and repair routes, joint evidence references
and reported model usage (null if unavailable). Results are `passed`, `failed` for
confirmed defects, or `incomplete` for missing members/admission, exhausted budgets,
provider failures, unresolved historical blockers or concurrent edits. CLI exit codes
are 0, 1 and 2 respectively. Each fresh receive still requires public readback and an
immediate atomic duplicate refusal. This is a bounded workflow assessment, not exhaustive
business-rule coverage; the existing handoff receipt protocol remains version 4.

A same-source business blocker in prior joint-audit logs is retained as a pending
regression requirement even when a simpler new run has green edges. The configured
log folder, legacy EcoGen log folders and versioned `handoff.json` reports are searched. Legacy reports are
treated conservatively as evidence to revisit, not as confirmed implementation defects.
Repair can discharge a blocker with a reviewed executable recovery case; future grades rerun the published case.

After checking that the captured brief, registry and metadata are still current under
library/ecosystem locks, grade publishes the compact source-bound receipt. Failed or
incomplete assessments publish `passed: false`; a stale snapshot publishes no receipt.
Environment source, sketches and admission metadata are never rewritten. Interrupted
library publications must be recovered through the existing library entry points before
grading. See the repair interface below for staged recovery and group publication.

## Binding

Binding derives unbound environments from the current environment and ecosystem
registries. It skips environments already covered by a usable ecosystem.

For each unbound environment, match against existing settings with capacity and no
structured handoffs; a match may add that environment to several ecosystems. Preserve
existing responsibilities. Already-bound members of validated handoff ecosystems stay
bound. Automatic binding preserves those ecosystems' membership and execution receipts.
When no setting fits, plan descriptive ecosystems for all unmatched environments together,
reusing admitted environments when useful. Binding cannot introduce new handoffs or
execution receipts: unvalidated wire proposals are rejected before the registry write.
Use ecosystem design/build for new contracts. A one-member setting is permitted when
there is no natural companion.

There is no ecosystem maintenance queue, threshold, or flush operation. Registry commits
make completed bindings resumable. A failed model operation raises and writes a binding report; rerunning
discovers the still-unbound environments. Atomic writes and the ecosystem registry lock
protect registry updates. Reports live in `log_v5/EcoGen/bindings_*.json`.

The shared environment library retains its automatic transaction rollback receipt.
EcoGen recovers interrupted publications before admitting or reusing members; this
receipt does not track binding work.

Only loadable, lifecycle-compatible environments with readable sketches participate.
The binding CLI processes admitted environments, reports excluded ones, and exits with
an error if exclusions remain. It never creates environment implementations.

## Configuration and API

Settings live in [eco_gen.yaml](../../../configs/gen/eco_gen.yaml), sharing model and
transport defaults from `gen.yaml`. `agent_settings.ecosystem` controls the design,
matching and binding agents. Environment settings and default library paths come from
[env_gen.yaml](../../../configs/gen/env_gen.yaml); `--env-config` selects another file.
Explicit EcoGen registry/sketch paths override the corresponding EnvGen paths.

`run_gen.py --env-config` selects the same library across generation and evolution;
`--eco-config` selects EcoGen settings for creation and post-evolution binding.
The binding command also accepts `--env-config`.

| Setting | Meaning |
|---|---|
| `ecosystem_guidance` | Short description of the desired shared setting |
| `environment_guidance` | Short description applied to member construction; omitted values inherit EnvGen config |
| `enable_envs_extension` | Let Design optionally add members to a saved named ecosystem; default true |
| `max_env_retries` | Additional attempts per missing environment; shipped YAML: 2 |
| `concurrency` | Parallel member builds; shipped YAML: 5 |
| `max_concurrent_agent_runs` | Shared agent-run limit for EcoGen and its builders; shipped YAML: 5 |
| `max_ecosystem_envs` | Maximum members per ecosystem; default 16 |
| `catalog_paths` | Glob patterns of earlier ecosystem registries Design must not repeat; default none |
| `environment_config_path` | Canonical environment registry |
| `ecosystem_config_path` | Ecosystem briefs and membership |
| `env_gen_config_path` | EnvGen configuration used for member builds |

```python
from src.gen import Gen
from src.gen.eco_gen import EcoGen, EcoGenConfig

config = Gen.load_config(EcoGenConfig, "configs/gen/eco_gen.yaml",
                         ecosystem_guidance="A university community")
gen = EcoGen(config)
ecosystem = await gen.gen()                    # Design and build
config.enable_envs_extension = False
ecosystem = await gen.gen(name=ecosystem["name"])  # Resume missing builds
config.enable_envs_extension = True
ecosystem = await gen.gen(name=ecosystem["name"])  # Optionally extend, then build/validate
report = await gen.bind()                      # Bind unbound admitted environments
report = await gen.grade(name=ecosystem["name"]) # Fresh assessment, no design/build
```

The registry contract is `description`, `keywords`, optional `facts` and `initial_time`, and an
`environments` mapping of names to responsibilities. Membership may overlap and does not imply
shared state, automatic API integration, or authorization to use every member.
ScenGen selection makes no model requests and never implicitly builds environments.

## Repair an existing ecosystem

```bash
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --repair --dry-run
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --repair
# Only when shared facts/wires themselves need a scoped correction:
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --repair --allow-contract-update
```

API: `await gen.repair(name="UniversityCommunity", dry_run=True, allow_contract_update=False)`.
Grade and repair are mutually exclusive, require one existing name and never run
Design/extension. `--dry-run` and `--allow-contract-update` are repair-only flags.
Use the existing configuration; no additional launch YAML is needed.

Repair first captures a private source/metadata snapshot. An eligible source-bound
old joint trajectory is actually reexecuted with immediate duplicate probes; drift
falls back to a fresh audit. Historical business blockers still require explicit
public recovery regressions. Evidence-only repairs preserve source bytes. Provider,
metadata and budget failures do not authorize speculative Code changes.

For implementation defects, a planner proposes exact AST bindings and baseline-bound
JSON schema exceptions. An independent review approves the scope and public witnesses
before Code runs. Intended assertions must fail on baseline; normal preservation
assertions must already pass. Requiredness/defaults stay fixed for nullable repairs.
Existing opening facts stay fixed except explicitly reviewed authoritative reference
ID alignment; an approved contract addition may introduce empty state, never fabricated
operational events. Code candidates receive deterministic, authoring, schema and
opening checks, then full joint grade, fixed regressions and an independent final review.
The plan and witnesses are not rewritten in response to a failing candidate.

Missing members use normal EnvGen admission entirely in the private library, reusing
saved research when available. Prior `contract_conflict` attempts receive focused
triage; local handoff endpoints are not a local-tool allowlist. A genuine shared
contract change produces `contract_update_required` with `plan.json` unless
`--allow-contract-update` was supplied. Such changes are limited to facts/handoffs,
retain members, responsibilities, clocks, existing edges and wire fields, and require
preservation review and whole-group verification. Missing members and changed existing
members are published together, never one at a time to the live library.

Publication checks all captured bytes/registry entries under library→ecosystem locks.
Source, sketches, current admissions, revision history, ecosystem contract/receipt,
regression suite and publication report share the crash-recoverable library commit.
Other ecosystems sharing modified members lose their old receipt; its historical
value is retained in the repair report. The ecosystem registry must be inside the
library or share the environment registry directory so rollback can validate targets.
An interrupted group publication is restored with both locks in the same order.

The operation report is `reports/ecosystem/<name>/<operation_id>/repair.json`.
`status` is `passed`, `failed` or `incomplete`; `outcome` distinguishes `published`,
`dry_run`, `contract_update_required`, `candidate_rejected`, `evidence_incomplete`,
`stale_snapshot`, `refused`, `error` and `cancelled`. It links baseline/candidate grades,
review results, retained source diffs and raw agent logs. Unknown aggregate model usage
is null rather than an understated count. A dry run adds diagnostics/candidates but
changes no current library source, metadata or receipt. Successful recovery cases are
published once as `regression_suite.json` and rerun by subsequent grade/repair operations,
even after a source revision; green edges alone cannot supersede them.

This is bounded repair, not a guarantee that every historical ecosystem will become
usable in one run. Unreproduced defects, invalid witnesses, rejected review and failed
candidate grades remain unpublished. Internal Code corrections use existing EnvGen
limits; a missing member uses `max_env_retries`. Live-library rollout and model costs
are separate from offline implementation verification.
