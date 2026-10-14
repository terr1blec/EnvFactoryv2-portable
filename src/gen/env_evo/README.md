# EnvEvo

EnvEvo is an independent generation module, alongside EnvGen and GradeGen. It reads saved
task folders, critiques environment behavior, asks EnvGen to revise existing code, validates
the candidate, and overwrites the latest shared environment only after it passes.

```text
EnvEvo
  critique saved evidence
    -> unchanged, or one description/bug repair
    -> EnvGen.revise (temporary source; no publication)
    -> compatibility + regression + reference replay
    -> reject, or overwrite shared implementation/admission metadata
```

## Storage

Generation writes to two places only:

- `envs/`: the latest version of every shared environment (`tools/`, `sketches/`, `research/`,
  `judges/`). EnvEvo overwrites a tool file here when an edit passes. During a publication it
  also holds `envs/.pending_publication.json`, which is removed once the edit is committed or
  rolled back.
- `task/<batch_id>/`: one folder per batch, with `phase_k/`, `logs/`, `envs/` (the frozen
  sources that batch used), `lifecycle.json`, `run.json` and `status.json`. EnvEvo's own
  critique, diff, checks and traces go to `task/<batch_id>/logs/EnvEvo/`.

The registry (`configs/environment_config_v5.json`) maps each environment name to its shared
source; a publication updates that entry's `code_sha256`.

## In the generation runner

`scripts/gen/run_gen.py` makes `NUM_BATCHES` task folders (`GEN_NUM_BATCHES`). It runs them in
rounds of `BATCHES_PER_ROUND` (`GEN_BATCHES_PER_ROUND`, default 3): a round's batches generate
concurrently against one library version, then EnvEvo processes that round's folders in order,
then the next round loads the updated `envs/`. A batch whose generation failed is still
critiqued, because failures are evidence.

EnvEvo is off by default (`enabled: false` in `configs/gen/env_evo.yaml`):

```bash
ENV_EVO_ENABLED=true GEN_NUM_BATCHES=6 python scripts/gen/run_gen.py
```

When disabled, the runner makes no evolution model calls and records `evolution.outcome:
disabled`; `EnvEvo.gen` itself always examines the folder, so callers decide. Recovery of an interrupted publication still runs before every round.

## Standalone

```bash
python scripts/gen/run_envevo.py task/<batch_a> task/<batch_b> --critique-only
python scripts/gen/run_envevo.py task/<batch_a> --dry-run
python scripts/gen/run_envevo.py task/<batch_a>            # publish
```

| Mode | Stops after | Writes outside `logs/EnvEvo/` | Outcomes |
|---|---|---|---|
| `--critique-only` | `decision.json` | nothing | `unchanged`, `proposed` |
| `--dry-run` | `validation.json`, `revision.diff` | nothing | `unchanged`, `would_publish`, `rejected` |
| publish (default) | publication | `envs/`, registry, `run.json` | `unchanged`, `published`, `rejected` |

Any mode can also return `failed`. Folders are processed in order; when an earlier folder
publishes an edit, later folders' frozen copies of that environment no longer match `envs/`,
so EnvEvo skips that environment for them. Folders without `run.json` (from before Oct 12)
are supported. Read-only modes refuse to run while a publication receipt is pending.

## Decision and validation

- A batch whose `status.json` is `completed` with every phase's grader qualified is
  `unchanged` without a model call; any other terminal batch is critiqued.
- Evidence ranks failures first: ladder-block reasons from `lifecycle.json`, construction and
  grade errors, and task-evolution trials that hit a tool exception (`construction.json`
  `assessments`); the policy's ordinary failed trials are not failures.
- The critique sees every environment's tool index (name, signature, docstring summary).
  For tools named in the evidence it also sees their code, the methods and module
  functions they reach, the state schema, and their sketch entries.
- Repairs must preserve tool signatures, state schema and authoring permissions, pass EnvGen
  admission, and demonstrate a declarative witness that fails on the baseline and passes on
  the candidate from the same opening. Saved valid references must still replay exactly.
- `run_checks` findings the baseline already had are accepted, both inside `EnvGen.revise`
  and in host validation; only new findings block an edit. `validation.json` lists them.
  The revision Judge's call probe is replayed on the baseline too, and findings the baseline
  shares do not block admission.
- Saved references that replay are counted; `references: skipped` means the folder had none.
- Description edits may only change docstrings and comments.
- A checker that crashes rejects the edit instead of passing it.

Capability or schema extensions are out of scope: they need a new reference and grader
qualification path. Behaviour-only repairs (constant tables, error-message vocabularies,
wrongly computed values) are in scope. The critic's code view includes the module-level
constants the shown code references (15 lines each, 6000 characters in total). A `{"decision": {...}}`
wrapper is accepted.

Publication and recovery hold an exclusive `flock` on the library directory (`envs/`), so a
round's recovery in another process waits for a live publication instead of undoing it. The
receipt keeps every replaced file's previous bytes, so recovery does not need the batch folder.
The stale check covers only the edited environment: its registry entry, source, sketch and
judge record. Other registrations during revision are kept. A stale edit is `rejected`.

```text
env_evo/
  __init__.py     # Config/API, coordinator, publication and recovery
  prompts.py      # Critique contract
  evidence.py     # Runtime evidence and the critique's environment context
  validation.py   # Compatibility, regression witness, baseline findings, reference replay
```
