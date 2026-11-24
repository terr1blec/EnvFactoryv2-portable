# HarborCloud restoration

HarborCloud is re-admitted on this branch. The saved-ecosystem selector can choose its five support operators. No other quarantined chain is changed.

## Source identities

All five source hashes match the [environment registry](../../configs/environment_config.json), current member Judges, and [native joint proof](../../envs_new/verification/ecosystem/HarborCloud/802df6fabc744acd8748285605e1eafe/replay.json).

| Member | Current SHA-256 |
| --- | --- |
| HarborDesk | `a382040956331cb3abf9ae477d9b603ce82f11b2e5c2b1c1ef552aee291d9041` |
| Shipyard | `6e6ffa521058c9c5425a2b57b7044b595f97635e7f3404389166c3674348df0f` |
| Watchtower | `eb6b0b405de35b2c36f21077a99565dcc430133d8afa915c6fbb09b4e44a71dc` |
| Covenant | `b65f88e6467531bce8345da7f7c77d138fb0c2477161a6535be7a412b7845775` |
| Ledgerline | `eaf62697ad14fbe1e68c9d8e30917451b47540e7dc6c68b7d3b8459a1614b108` |

HarborDesk previously had hash `4a040a0015be1ba02d7b38dbbce63bc85407a4811db6701b97cc6848e8a54946`. Ledgerline previously had `30369fb8cf5c2dd788c7dfeb280ae99494465efdfe5ed3b899657191abeab01e`. The other three members are unchanged.

## What blocked admission

The original quarantine recorded no passing source-current ecosystem proof. An initial normal build in a private library ran all 14 cases successfully, then the independent source-compatibility gate refused strict admission.

The existing [Covenant Judge](../../envs_new/judges/Covenant.json) contains a successful export at ledger event 44 with `outcome=DENIED`, `reason_code=OUT_OF_SCOPE`, `sla_target_minutes=null`, `actual_minutes=100`, and `credit_amount=0.0`. Covenant's [decision model](../../envs_new/tools/Covenant.py#L277) permits that null target. The old receiver schemas, stored models, and runtime guards required an integer.

[HarborDesk](../../envs_new/tools/HarborDesk.py#L2563-L2629) and [Ledgerline](../../envs_new/tools/Ledgerline.py#L550-L625) now accept and preserve a null target. Non-null targets remain nonnegative integers. `actual_minutes` remains a nonnegative integer. The [exact repair patch](../../tests/fixtures/harborcloud/nullable_minutes.patch) is also used to reconstruct the old versions privately in regression tests. No canonical source is reverse-patched by a test.

## Genuine admission, not a registry shortcut

After explicit model authorization, each changed member received one fresh EnvGen Judge audit in a private library. Both passed with no incomplete verdict or unresolved check finding. They started at Judging with the prepared source, one iteration, `max_judge_rounds=1`, 80 interaction steps, zero output or connection retries, and a 16,384-token response cap. No Research, Code, model-driven ecosystem repair, or extra contract-alignment call was run.

EnvGen's normal `terminate` generated the new source-bound Judge artifacts. Full live ledgers were retained privately before the current publication boundary shortened diagnostics. All 97 HarborDesk calls and 83 Ledgerline calls were then re-executed offline with exact result and before/after-state-hash comparisons. Both fresh audits include an actual successful null-target import, public readback, and held-state duplicate refusal. The bounded selected [execution witnesses and paid usage](../../envs_new/verification/ecosystem/HarborCloud/802df6fabc744acd8748285605e1eafe/paid-validation.json) preserve those observations without editing admission decisions. They also record the first successful event and state/result hashes for every public tool, covering all 18 HarborDesk tools and all 10 Ledgerline tools.

The two member updates used the shared library's locked, crash-recoverable `commit`, with captured consumer state and consumer validation. They had no other verified ecosystem consumers. Generated source, sketch, and Judge bytes were copied without changing the Judge decisions. Their registry entries retain canonical relative source paths.

The ecosystem definition was restored through `EcoGen._save_new` and `build_environments`. The latter required every declared case, froze current sources, performed strict native replay, and published its receipt through `_record_handoff_validation` and the normal guarded commit. No receipt was fabricated, retagged, or manually amended. Relative artifact paths are preserved so the proof remains usable in another checkout.

The [publication manifest](../../envs_new/publication_manifest.json) now lists HarborCloud with its genuine proof and removes only its old withheld entry. A restoration record preserves that prior quarantine status. Published member diagnostic call counts distinguish retained calls from omitted calls and the independently replayed full ledgers.

## Actual handoff evidence

The generated [build report](../../envs_new/verification/ecosystem/HarborCloud/802df6fabc744acd8748285605e1eafe/build.json), [regressions](../../envs_new/verification/ecosystem/HarborCloud/802df6fabc744acd8748285605e1eafe/regressions.json), and [strict replay](../../envs_new/verification/ecosystem/HarborCloud/802df6fabc744acd8748285605e1eafe/replay.json) contain actual public arguments, outputs, state hashes, source bindings, and duplicate observations.

All 14 mandatory cases pass. They cover three lifecycles, malformed-version refusal on each of the nine edges, documented post-decision refusal, and an 80-call combined scenario. The combined strict replay completes 25 receipt/readback/duplicate witnesses across all nine edges. The separate lifecycle cases also replay earlier actual outputs after retirement, require native refusal, and read back unchanged terminal status and version on all nine edges. Controller refusals are not counted as member evidence.

Every case starts in fresh default worlds and uses shared-clock advancement. Normal imports forward actual producer outputs through `$result`. Integer-index reads occur only in the supported acceptance-case format, not an unregistrable terminal-contract extension. The original six handoff fields and settled business rules remain unchanged.

HarborDesk still refuses another `SUBMITTED` review after receiving a decision. This is its documented existing contract, not a defect to remove. A post-decision withdrawal instead leads to Covenant's denial and Ledgerline's void. Those paths remain tested.

## Selection and diversity

The [reachability proof](../../envs_new/verification/ecosystem/HarborCloud/802df6fabc744acd8748285605e1eafe/reachability.json) runs the production saved-ecosystem filter and `EcoGen.select`, which ScenGen uses. All five HarborCloud targets are observed in deterministic named-selection trials. It makes no model calls.

| Measure | Before | After |
| --- | --- | --- |
| Usable saved ecosystems | 22 | 23 |
| Reachable members | 109 | 114 |
| Agriculture members | 52 | 52 |
| Agriculture member share | 47.7% | 45.6% |
| Agriculture ecosystems | 10/22 | 10/23 |

The agricultural classification keeps the audit's original ten named ecosystems. Their membership sums to 52 under the current registry. This is a saved-selector diversity change, not a measured task-generation or training benefit.

## Paid usage and limits

The official model ID is `deepseek-flash`. The local LiteLLM route was `deepseek/deepseek-flash` with the `deepseek` provider alias. The proposed `deepseek-v4-flash` ID was not available and was not used.

| Actual model usage | Count |
| --- | --- |
| Route probe requests | 1 |
| HarborDesk Judge requests | 41 |
| Ledgerline Judge requests | 30 |
| Total completion requests | 72 |
| Input tokens | 5,113,050 |
| Output tokens | 60,133 |
| Total tokens | 5,173,183 |
| Observed official-account debit | CNY 0.47 |
| Native joint replay model requests | 0 |

The debit is the observed official balance difference at the post-audit check, with CNY 0.01 precision. It is not a repository-price estimate or a per-request invoice. The total includes this ticket's nine-token route probe. It excludes the operator's earlier connectivity test.

The authorization ceiling was the lower of $5 and available account funds. Requests were serialized under a durable spend guard with before-request balance checks, conservative response reservations, a near-ceiling stop, and a request-count cap. The completed batch stayed far below the authorized ceiling. Credentials were loaded only in ticket-workspace processes. No secret was committed, printed, or written into artifacts. The original project checkout's working files were not modified.

## Reproduce without model calls

Run from the repository root with the Python 3.12 environment in the [root README](../../README.md#L272-L295). Use a fresh output folder.

```bash
PYTHON_DOTENV_DISABLED=1 python3 scripts/analysis/replay_harborcloud.py \
  --output-folder "$(mktemp -d /tmp/harborcloud.XXXXXX)"
PYTHON_DOTENV_DISABLED=1 LITELLM_LOCAL_MODEL_COST_MAP=True python3 -m pytest tests/ -ra
```

The replay exits 0 with all 14 cases passing, zero model or network attempts, and unchanged publication hashes. Its source-hint checks distinguish a compatible observed wire from a missing example in compact Judge diagnostics. The saved strict native proof independently covers all nine current-source edges. The script never publishes a receipt or replaces a missing observation with a claimed PASS.

Wrong working directories, reused output artifacts, incomplete evidence, attempted network/model execution, or changed publication files return exit code 2. A concrete source incompatibility or failed case returns 1. Current source/Judge hash mismatches fail before evidence execution.

## Verification limits

The full README suite reports `4056 passed, 24 skipped`, with no failures. Before publication, the rebased branch reported `4055 passed, 24 skipped`; the additional test checks portable, name-free native publication. The same 24 optional upstream AutomationBench tests remain skipped. No test was removed or newly skipped.

The tests cover the old null refusal, current null preservation, duplicate atomicity, invalid-value rejection, compact-Judge scope recovery, source bindings, portable native proof paths, and unchanged-registry replay. Published Judge diagnostics follow the current bounded-history policy. Their retained call counts are not presented as complete live audit transcripts.

The cases do not exhaust every engineering status, partial-credit amount, recurrence, identity-replacement path, or concurrent delivery order. No task-quality, solver-success, or training-benefit claim is made.
