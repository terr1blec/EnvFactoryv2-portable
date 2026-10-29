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
