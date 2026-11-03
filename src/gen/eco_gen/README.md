# EcoGen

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

# Optionally extend a saved ecosystem, or create this exact name.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity

# Resume only missing builds without redesigning.
python scripts/gen/run_ecogen.py --ecosystem UniversityCommunity --no-enable-envs-extension

# Bind all currently unbound environments; create settings for those that do not fit.
python scripts/gen/bind_eco_env.py

# Limit binding to selected environments.
python scripts/gen/bind_eco_env.py --environments PayrollDesk \
  --ecosystem-guidance "An employer and its regular service partners"
```

`run_ecogen` creates one ecosystem per invocation. For a saved `--ecosystem NAME`,
`enable_envs_extension` defaults to true: Design may add useful members or leave the
brief unchanged. It preserves the name and every existing member responsibility.
CLI flags override YAML; `--no-enable-envs-extension` resumes missing builds without
redesigning. Registered members must be loadable, lifecycle-compatible and
have readable capability sketches, using the same checks as binding. Broken members
are reported rather than rebuilt. Missing members are built in parallel with
`concurrency` (shipped YAML: 5). Member builders share EcoGen's
`max_concurrent_agent_runs` limit (shipped YAML: 5).

`max_env_retries` counts additional full EnvGen attempts: 1 means at most two attempts
per missing member; 0 disables retries. Exceptions, no admitted result, and unexpected
names are failures. Every attempt uses a fresh EnvGen with the same expected name,
ecosystem brief and guidance. Cancellation propagates. EnvGen's stage output retries
and code/Judge iterations remain separate budgets.

The ecosystem brief is saved before construction. If builds fail, rerun with the name
printed in the logs or listed in the registry and `--no-enable-envs-extension`. Already registered members are reused.
Build reports record each member's attempts under `log/EcoGen/build_*.json`.
If publication succeeded before a logging error, EcoGen verifies and reuses the
registered member. Cancellation stops sibling builds and waits for started registry
transactions to settle before returning.

For a custom library, pass `--env-config path/to/env_gen.yaml`. Its environment
registry, sketches and ecosystem registry are inherited unless explicitly overridden.
`run_gen.py --env-config` selects the same library across generation and evolution;
`--eco-config` selects EcoGen settings for creation and post-evolution binding.
The binding command also accepts `--env-config`.

## Binding

Binding derives unbound environments from the current environment and ecosystem
registries. It skips environments already covered by a usable ecosystem.

For each unbound environment, match against existing settings with capacity; a match
may add that environment to several ecosystems. Preserve existing responsibilities.
When no setting fits, plan new ecosystems for all unmatched environments together,
reusing other admitted environments when useful. A concrete setting with one member
is permitted when there is no natural companion.

There is no ecosystem maintenance queue, threshold, or flush operation. Registry commits
make completed bindings resumable. A failed model operation raises and writes a binding report; rerunning
discovers the still-unbound environments. Atomic writes and the ecosystem registry lock
protect registry updates. Reports live in `log/EcoGen/bindings_*.json`.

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

| Setting | Meaning |
|---|---|
| `ecosystem_guidance` | Short description of the desired shared setting |
| `environment_guidance` | Short description applied to member construction; omitted values inherit EnvGen config |
| `enable_envs_extension` | Optionally extend saved named ecosystems; default true |
| `max_env_retries` | Additional attempts per missing environment; shipped YAML: 2 |
| `concurrency` | Parallel member builds; shipped YAML: 5 |
| `max_concurrent_agent_runs` | Shared agent-run limit for EcoGen and its builders; shipped YAML: 5 |
| `max_ecosystem_envs` | Maximum members per ecosystem; default 16 |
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
ecosystem = await gen.gen(name=ecosystem["name"])  # Optionally extend, then build
config.enable_envs_extension = False
ecosystem = await gen.gen(name=ecosystem["name"])  # Resume only missing builds
report = await gen.bind()                      # Bind unbound admitted environments
```

The registry contract remains `description`, `keywords`, and an `environments`
mapping of names to responsibilities. Membership may overlap and does not imply
shared state, automatic API integration, or authorization to use every member.
ScenGen selection makes no model requests and never implicitly builds environments.
