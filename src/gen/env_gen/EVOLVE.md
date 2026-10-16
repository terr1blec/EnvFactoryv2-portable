# Environment evolution (part of EnvGen)

EnvGen builds environments and also evolves them. Building runs Research → Draft → Code → Judge
and commits a new environment. Evolution reads one saved task batch, critiques it, revises one
existing environment with the same CodeAgent and checks, validates the candidate against the
batch, and commits it through the same library transaction.

```text
EnvGen.for_evolution(config).evolve(batch_folder)
  failing batch  -> critique (defects mode)    -> repair | description | extend | request_env | unchanged
  qualified batch -> critique (complexity mode) -> decompose | unchanged
  edit           -> EnvGen.revise (private runtime, frozen interface) -> validate -> library.commit
```

| File | Role |
|---|---|
| `evolve.py` | Decision contract, critique, revise-and-validate, publication (`EnvEvolution` mixin on `EnvGen`) |
| `library.py` | `commit` and `recover_pending_publication`: one flock + receipt transaction for admissions and revisions |
| `evidence.py` | Failure evidence (`build_evidence`), reference trajectories (`reference_evidence`), the critique's code view |
| `validation.py` | Interface, runtime checks, fail/pass witness, decompose chain, saved-reference replay |

## Storage

Generation writes two places only:
- `envs/`: the latest shared environments (`tools/`, `sketches/`, `research/`, `judges/`). During
  a commit it also holds `envs/.pending_publication.json`, removed when the commit finishes or rolls back.
- `tasks/<batch_id>/`: one folder per batch. Evolution's critique, diff, validation and traces go
  to `tasks/<batch_id>/logs/EnvEvo/`; the outcome goes to `run.json` under `evolution`. An offline
  `--dry-run` or `--critique-only` audit writes `logs/EnvEvo/<mode>/` instead, so it never replaces
  the in-run record.

## Configuration

All settings are in `configs/gen/env_gen.yaml`:

| Key | Meaning |
|---|---|
| `evolve` | run_gen evolves after each lifecycle (`ENV_EVO_ENABLED` overrides) |
| `evolve_actions` | allowed subset of repair, description, extend, request_env, decompose |
| `evolve_mode` | `publish`, `dry_run` (validate, never publish) or `critique_only` |
| `critique_model`, `agent_settings.critique` | the critique agent |
| `max_evidence_chars` | evidence plus code-view budget for the critique |

## Entry points

```bash
GEN_NUM_BATCHES=6 python scripts/gen/run_gen.py                  # evolves after each lifecycle
python scripts/gen/run_envgen.py --evolve tasks/<a> tasks/<b> --dry-run
python scripts/gen/run_envgen.py --requests tasks               # build envs evolution requested
```

`--evolve` processes folders in order. After an earlier folder publishes, later folders' frozen
copies of that environment no longer match `envs/`, so evolution skips it for them. Like run_gen, it
evolves against `ENVIRONMENT_CONFIG_PATH` when set (the launchers point it at an ecosystem's registry).

## Actions

| Action | When | What may change | Witness |
|---|---|---|---|
| repair | wrong behavior on schema-valid input | tool bodies | fails before, passes after |
| description | misleading docstring or type hint | docstrings and hints only (AST-checked) | none |
| extend | needed state has no reader | new read tools | fails before, passes after (calls the new tool) |
| request_env | a whole system is missing | nothing; recorded as `requested` for `run_envgen.py --requests` | none |
| decompose | every phase qualified and one read tool embeds a related record the reference used | that tool's result returns the reference id, through definitions no other tool reaches; a resolving read tool may be added | `calls` invoke only that tool and pass before, fail after; `chain` calls it and the resolver and reaches every value the shortcut lost |

**Decompose** turns a one-hop lookup (A→C) into a reference hop (A→B, B→C). Tasks built on the
evolved environment then have to follow the reference.
- Parameters, write tools and the state schema never change, so saved worlds stay valid.
- Saved references replay with result comparison skipped for the decomposed tool only, which must
  still succeed where it succeeded. The final state must still match, because read results never
  change state.
- A helper that another tool also reaches stays unchanged: the published AirCargo decompose
  (evo439_0002) changed `_shipment_summary`, which also shaped `create_shipment`'s result.

Write-side splits were left out on purpose: changed parameters would break every saved
reference's replay. So were new business rules: they change outcomes of old trajectories.

## Validation

- **Admission.** The candidate must pass EnvGen admission: a frozen interface, and `run_checks`
  findings beyond those the baseline already had.
- **Contract.** Authoring permissions are unchanged. Added tools must be read tools.
- **Witness.** The declarative regression runs on both sources from the same opening. That opening
  is the default worlds, the batch's latest saved world (`"saved"`) or a written state.
- **References.** Every saved valid reference must replay. A checker crash rejects the edit.
- **Publication.** A commit holds an exclusive `flock` on `envs/` and writes a receipt holding every
  replaced file's previous bytes. A receipt left by a crash is restored by the next commit (under the
  lock it can only be a dead committer's) or the next run_gen round.
- **Stale check.** It covers only the edited environment (registry entry, source, sketch, judge
  record). A stale edit is `rejected`.
- **History.** A publication keeps the original Judge admission and appends to `revisions` in
  `envs/judges/<env>.json`.
