# HarborCloud restoration diagnosis

HarborCloud remains quarantined. This change supplies offline evidence and an isolated candidate repair, not ecosystem admission.

## Current source identities

The [publication manifest](../../envs_new/publication_manifest.json) records `receipt_passed=false` and `source_matches=false` for HarborCloud. All five published member files nevertheless match both the [environment registry](../../configs/environment_config.json) and their saved member Judges. The missing ecosystem proof cannot be inferred from member admission alone.

| Member | SHA-256 |
| --- | --- |
| HarborDesk | `4a040a0015be1ba02d7b38dbbce63bc85407a4811db6701b97cc6848e8a54946` |
| Shipyard | `6e6ffa521058c9c5425a2b57b7044b595f97635e7f3404389166c3674348df0f` |
| Watchtower | `eb6b0b405de35b2c36f21077a99565dcc430133d8afa915c6fbb09b4e44a71dc` |
| Covenant | `b65f88e6467531bce8345da7f7c77d138fb0c2477161a6535be7a412b7845775` |
| Ledgerline | `30369fb8cf5c2dd788c7dfeb280ae99494465efdfe5ed3b899657191abeab01e` |

The saved Judge trajectories contain identical original shared scope in all five reports. The replay reconstructs responsibilities, opening facts, and nine directed handoffs from that scope. It preserves all six original handoff fields without adding requirements or changing the registry validator.

## Reproduce offline

Run from the repository root with the Python 3.12 environment described in the [root README](../../README.md#L272-L295). Choose a fresh output folder on each run.

```bash
PYTHON_DOTENV_DISABLED=1 python3 scripts/analysis/replay_harborcloud.py \
  --output-folder "$(mktemp -d /tmp/harborcloud.XXXXXX)"
```

The current command exits with code 1 because its source-compatibility checks find two incompatible credit-decision receivers. All 14 declared regression cases pass. The summary reports these two facts separately. Exit code 2 indicates an operational failure, an attempted network or model execution, or a publication-state change. Wrong working directories and reused artifact paths are refused before writing evidence.

The generated summary and native report retain source checks, actual public arguments, outputs, state hashes, receiver readbacks, and native duplicate probes. Publication-file hashes before and after the run verify nonmutation. These reports are not publication receipts.

The command disables dotenv loading and blocks Python TCP connections, DNS lookups, and `socket.sendto` calls. It constructs no model client. It uses the existing native `EcoGen.audit_handoffs` regression driver. Each scenario starts with fresh default worlds and advances all clocks together. Normal transfers forward actual producer outputs through `$result`. Invalid-version imports and stale redelivery explicitly require native refusal and preserve receiver state.

## The actual admission blocker is a nullable credit field

A normal `build_environments` attempt in a private temporary library ran the declared cases, then attempted strict native replay through `_recover_handoffs`. Its source-compatibility gate refused publication before model execution.

The current, source-bound [Covenant Judge](../../envs_new/judges/Covenant.json) contains a successful `covenant_export_credit_decision` at ledger event 44. It emits a `DENIED`, `OUT_OF_SCOPE` correction with `sla_target_minutes=null`, `actual_minutes=100`, and `credit_amount=0.0`. Covenant's [decision model](../../envs_new/tools/Covenant.py#L277) explicitly permits the null target.

Both [HarborDesk](../../envs_new/tools/HarborDesk.py#L2563-L2626) and [Ledgerline](../../envs_new/tools/Ledgerline.py#L550-L617) advertise `sla_target_minutes` as an integer and require an integer in their stored models and runtime guards. Their schemas cannot accept that genuine producer output. Seven source compatibility checks pass. The two Covenant decision edges fail on this field. Removing the null producer observation, weakening the source checks, or declaring success from the passing regression cases would bypass admission.

The isolated [candidate patch](../../tests/fixtures/harborcloud/nullable_minutes.patch) changes only those receivers' nullable-target representation and validation. It does not make `actual_minutes` nullable. Candidate tests apply the patch to private source copies, not the published library. Fresh source-bound member Judges are still required before either changed source can replace its admitted version. The candidate test's Covenant replay uses saved peer-request inputs and prepared receiver prerequisites. It is a per-member regression, not fresh joint proof that HarborDesk produces every saved upstream request. Fresh targetless-case attempts are also tested and correctly retain Covenant's `MISSING_SEVERITY_TARGET` refusal.

## Existing business rules are preserved

An early diagnostic treated post-decision `SUBMITTED` review correction as a defect. Review found that this was an interpretation, not an explicit shared requirement. HarborDesk's settled Draft, [public documentation and implementation](../../envs_new/tools/HarborDesk.py#L2077-L2126), and accepted member Judge all refuse it. The explicitly supported post-decision version is withdrawal, followed by Covenant's denial and Ledgerline's void.

The final cases assert the documented refusal and retain that actual output. They do not change the existing business rule. Normal pre-decision corrections and post-decision withdrawals are tested separately.

The first diagnostic also used integer-index terminal paths that the registry validator rejects. The final specification does not use that augmentation. Instead, declared acceptance cases replay old producer outputs after retirement, require native refusal, and read back the unchanged terminal status and version. These cases are accepted by the unmodified registry validator and remain mandatory for publication.

## Coverage and limits

All 14 regression cases pass. They include three lifecycles, nine malformed-version refusal cases, the documented post-decision refusal, and one combined 80-call scenario. The combined scenario completes 25 native receipt/readback/duplicate witnesses across all nine edges. Individual lifecycle cases additionally prove nine stale-delivery refusals and terminal readbacks. No controller refusal is counted as member evidence.

The cases do not exhaust every engineering status, partial-credit amount, incident recurrence, identity-replacement path, or concurrent delivery order. They do not measure task quality or training benefit. The independent source-compatibility checks still block admission on the nullable field described above.

## Selection and diversity are unchanged

Neither registry, the publication manifest, published member sources, nor saved Judges are changed by this PR. The normal publication attempt used a disposable private registry, not the canonical library. No receipt was forged or edited.

On baseline `5564ca1`, the production saved-ecosystem filter returns 22 ecosystems and 109 members. HarborCloud is absent. Using the original audit's agriculture classification, agriculture remains 10/22 ecosystems and 52/109 members, or 47.7% of members. The classification's ten named ecosystems sum to 52 members in the current registry. A successful addition of HarborCloud would make the member share 52/114, or 45.6%. That is a projection, not an achieved improvement.

## Verification record

The full README test command, run with Python 3.12 and the pinned Slime source, reports `4036 passed, 24 skipped` with no failures. The unchanged baseline reports `4008 passed, 24 skipped`. The 28 added tests comprise nine replay checks and 19 isolated candidate checks. The 24 skips require the optional external AutomationBench installation.

The final offline diagnostic exits 1 with `status=invalid_sources` and `native_regression_status=passed`. All 14 cases pass, all nine handoffs have completed native witnesses, both execution-attempt counters are zero, and publication hashes are unchanged. The two incompatible source checks remain visible rather than disappearing behind a passing regression subset.

An earlier system Python 3.13 run lacked the pinned submodule and used incompatible dependency versions. Switching to the README's Python 3.12 environment resolved those test failures without changing tests or adding skips.

## Model approval needed before admission

The next paid steps are contract alignment and fresh member Judges for HarborDesk and Ledgerline after applying the tested candidate repair. Propose one Judge round per changed member. Preserve the other three members. Then rerun every declared case and strict joint replay under the normal guarded publication path. Stop rather than falling back to a model-driven ecosystem audit if offline joint evidence remains insufficient. Task generation is not part of this proposed batch.

The proposed route is the `deepseek` provider alias with `DEEPSEEK_MODEL=deepseek-v4-flash`, if the operator confirms that model is available. Run locally in this isolated worktree. Inject this project's `DEEPSEEK_MODEL`, `DEEPSEEK_API_KEY`, and `DEEPSEEK_BASE_URL` into the authorized process. Do not copy another project's credentials or send keys in chat. HPC4 requires an explicitly supplied route and execution environment instead.

The proposed first batch explicitly overrides both members' requalification configurations. It does not use the default four Judge audits per EnvGen attempt. Set `LITELLM_LOCAL_MODEL_COST_MAP=True` before importing the generation package to prevent an unrelated cost-map fetch.

```python
from src.gen import Gen
from src.gen.env_gen import EnvGenConfig

one_audit = Gen.load_config(
    EnvGenConfig, "configs/gen/env_gen.yaml",
    max_judge_rounds=1,
    max_iterations=1,
    max_interaction_steps=80,
    output_max_retries=0,
    connection_max_retries=0,
)
```

Use that configuration for one Judge audit per changed member, starting at `EnvGenState.Judging` with the tested source already prepared. Do not start in Research or Coding, invoke `grade()` as a substitute, or run full generation or automatic EcoGen repair. Allow at most one contract-alignment call per member before preparing that state. A failure ends this first batch; further Judge rounds require another decision. Earlier admission took three Judge rounds and six iterations for HarborDesk, and two rounds and four iterations for Ledgerline. One round each may therefore be insufficient.

Estimate 60–200 model requests for this bounded first attempt and contract alignment, with 2–15 million cumulative input tokens and 60,000–300,000 output tokens. This is a planning estimate, not a hard request bound. The 80 tool rounds apply per Judge audit, not per member across default retries. The unchanged `max_sdk_turns=15` permits internal SDK turns, so even two audits can exceed the request estimate. The operator-enforced cost ceiling below must cover that uncertainty. For scale, the five members expose 57 public tools with 84,216 serialized schema characters. There is no measured prior API usage for these proposed runs.

The [repository rates](../../src/utils/pricing.py#L7) estimate uncached `deepseek-v4-flash` input at $0.15 per million tokens and output at $0.60 per million. That yields approximately $0.34–$2.43 before gateway markup or additional rounds. Request an operator-enforced $5 first-batch ceiling. Stop for a new decision if another model route or further repair rounds are needed. These are repository estimates, not a provider quote. No paid project-model call has been made.
