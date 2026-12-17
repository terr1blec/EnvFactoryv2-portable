## 1. Direction

**MechanicsParameterFit** — the identification member of the MechanicsLab ecosystem: it ingests one published excitation trace from Bench 1, solves the two-unknown linear least-squares problem for stiffness and damping (residual r = (F − m·a) − c·v − k·x), and publishes either an `identified` coefficient record with residual and rank/conditioning diagnostics or a `rejected_insufficient_excitation` record with no coefficients.

## 2. Overview

The operator is the identification engineer at MechanicsLab (Bench 1, Boulder, Colorado; campaign window 2026-07-20 08:00 MDT – 2026-07-24 17:00 MDT; default current time 2026-07-20T14:00:00+00:00 = 08:00 MDT). The engineer receives the bench technician's excitation trace for **Module 4 / Vantage Suspension** — per-sample pre-step `x` (m), `v` (m/s), `a` (m/s²) and applied force `F` (N), plus `dt` (s) and moving mass `m` (kg) — fits `k̂` (N/m) and `ĉ` (N·s/m) by a small, auditable standard-library least-squares procedure, and publishes the result for the verification engineer and the commissioning record. A second, connected workflow is the recovery path: an uninformative or degenerate trace produces a published rejection with a diagnostic and no coefficients, and a corrected trace supersedes an earlier fit as a new revision rather than silently overwriting it.

**Source basis and limitation.** This member is computational, not a call to a vendor service; there is no public OpenAPI/Swagger specification to verify, and this run had no web access. The arithmetic and diagnostic semantics are grounded in: the documented NumPy `numpy.linalg.lstsq` contract (returns `x, residuals, rank, s`; `rank` is the effective rank derived from the singular values against `rcond`; `residuals` is returned only for over-determined full-rank systems; the solve is LAPACK-SVD-based, and the docs warn that rank-deficient systems raise/report ambiguity), the documented `scipy.optimize.least_squares` contract (residual vector convention, `cost = 0.5·sum(f²)`, `optimality`, termination `status` codes −1/0/1/2/3/4 for improper input, max evaluations, gtol, ftol, xtol, both, defaults xtol = ftol = gtol = 1e-8, `jac='2-point'`), textbook identifiability/persistent-excitation conditions (Ljung, *System Identification*: the regressor matrix must have full column rank), standard numerical advice that normal equations square the condition number (Golub & Van Loan, *Matrix Computations*) — hence an explicit scaled conditioning test — and the ScienceWorld repository (https://github.com/allenai/ScienceWorld) as the model for a repeatable experiment loop (act → observe → analyse → score) that the lab mirrors as excite → measure → identify → verify. All wire shapes, IDs, thresholds and revision numbers below are **simulator-local**, not vendor API facts.

**Scope / exclusions.** In scope: trace ingestion and validation, identifiability diagnostics, the 2×2 least-squares solve, publication/revision of the fit record, discovery of fits. Out of scope: applying forces, stepping or integrating the bench (rig-owned), rolling a model forward and comparing to a held-out run (verifier-owned), and the hidden coefficients themselves, which this member can only estimate from data. The member never fabricates traces, never re-simulates, and never ingests held-out actuals.

## 3. Entities

**ExcitationSubmission (draft trace, member-owned).** One submitted run: `run_label` (string, rig-assigned, opaque), `bench` (e.g. "Bench 1"), `module` (e.g. "Module 4"), `run_role` (`excitation` | `held_out`), `dt_s` (s), `mass_kg` (kg), and `samples`: an ordered list of rows `{index: int (from the run's first sample), x_m, v_m_per_s, a_m_per_s2, force_n}` — all floats in SI. Invariants: contiguous monotone indices starting at 0; all values finite; every row's state is the pre-step sample that produced that row's acceleration; positive displacement and force share one axis. Stored as an immutable revision with a canonical digest; a draft is "unsent" until a fit consumes it. Row/sample bounds are local plausibility guards (Table 2). One draft belongs to exactly one run identity; the fit holds no reference to rig internals.

**FitRecord (published identification revision, member-owned).** The member's public result: local `fit_id` and integer `revision`; run identity copied from the submission (`run_label`, `bench`, `module`, `sample_count`); `mass_kg`, `dt_s` (provenance only — see §5); `status` ∈ {`identified`, `rejected_insufficient_excitation`}; `k_hat_N_per_m` and `c_hat_N_per_s_per_m` (floats, **null** when rejected); `residual_rms_n` (N, null when rejected — no model exists); `diagnostics` (see below); `method_version`; `fitted_at` (member clock, first value 2026-07-20T14:00:00+00:00); `lifecycle` ∈ {`current`, `superseded`}; `supersedes` (prior `fit_id`/`revision`, null for revision 1); `correction_reason` (string, required only when superseding an `identified` record).

**IdentifiabilityDiagnostic (embedded in every FitRecord, identified or rejected).** `sample_count`; per-column excitation measures `max_abs_x_m`, `max_abs_v_m_per_s`, `rms_x_m`, `rms_v_m_per_s`; design-matrix conditioning after column equilibration — `singular_value_max`, `singular_value_min`, `condition_number` (ratio, `Infinity` when exactly rank-deficient); `numerical_rank` (0/1/2); `determinant_of_gram` (2×2 Gram determinant, N²·s²/m² units, raw); and a closed `reason_code` (Table 3) that is null when identified. For identified records also `max_abs_residual_n` and `relative_residual` (residual RMS ÷ RMS of the response vector `F − m·a`), which let a reader judge whether the linear model actually explains the data.

**BenchReference (static calibration lookup).** Bench 1: moving mass 2.0 kg, fixed timestep 0.001 s, horizontal axis, module starts at rest (x = 0, v = 0). Not editable through this member's tools; used only to refuse submissions whose declared mass or dt cannot belong to Bench 1.

**Relationships.** One run identity → one or more FitRecords (revisions, at most one `current`); each FitRecord → exactly one draft digest; drafts never migrate between run identities. Downstream consumers key on the fit's published `fit_id`/`revision`, or on the tuple (`run_label`, `bench`, `module`, `sample_count`); there is no shared database and no shared internal ID.

## 4. Tools

Names and signatures are Draft's choice; these are the capabilities and their established inputs/effects.

- **Ingest an excitation trace** (`submission` as above). Validates structure and bounds, refuses held-out roles, stores an immutable draft with a digest, and returns the draft reference, `sample_count`, index span and a validation summary. **No coefficients and no fit record are produced here.** This mirrors the rig's published trace exactly as an operator would paste it; it is the only way data enters the member (ScienceWorld-style: the experiment's observation is an input artifact, not something the analyst invents).
- **Fit parameters** (`draft_id`, optional `correction_reason`). Forms `A` (rows `[x_i, v_i]`) and `b_i = F_i − m·a_i`, runs the identifiability test, solves for `(k, c)`, publishes a FitRecord revision, and returns the record. Publishes `status = rejected_insufficient_excitation` with the diagnostic and null coefficients when the test fails — a business outcome, not an error. Refuses (`correction_reason_required`) if it would supersede an `identified` record without a stated reason.
- **Get fit** (by `fit_id`, or by run identity with optional `revision`). Returns the published FitRecord; `not_found` error otherwise. This is how the verifier and the commissioning engineer read k̂, ĉ, status, residual RMS and diagnostics.
- **List fits** (optional `status`, `run_label`, `bench`, `module`, `include_superseded`). Deterministic ordering, so the operator can find a case without knowing internal IDs.
- **Discard draft trace** (`draft_id`). Deletes an un-fitted draft (mistyped mass, truncated paste). Refuses with `draft_already_fitted` once a FitRecord exists; correction of a fitted trace goes through a new revision instead.
- **Get identification method** (no arguments). Returns the procedure text, thresholds, status/reason catalogue and `method_version` — the audit card a verifier can cite. Optional but cheap; it keeps the arithmetic inspectable rather than oracle-like.

## 5. State & Rules

**Model and estimator (sourced physics, local numerics).** Residual per sample `r_i = (F_i − m·a_i) − c·v_i − k·x_i` (N); least squares minimises `Σ r_i²`, reported as `residual_rms_n = sqrt(mean(r_i²))`. The solve is a 2×2 system: scale each column of `A = [[x_i, v_i]]` by its Euclidean norm, form the Gram matrix of the scaled columns, test rank/conditioning analytically from its eigenvalues `λ± = (s_xx+s_vv)/2 ± sqrt(((s_xx−s_vv)/2)² + s_xv²)`, then solve and unscale. Normal equations are chosen deliberately for auditability with two unknowns, and the explicit conditioning test is the mitigation for their squared condition number (Golub & Van Loan). Thresholds in Table 2 are simulator policy, documented in the method card.

**No re-simulation.** The fit consumes the rig's `a` as measured; it does not integrate, differentiate, filter or interpolate. Consequently `dt` **cannot be detected numerically** — it is provenance and identity only, which is exactly why the bench-reference mass/dt check exists. This mirrors the least-squares contract (a residual evaluated at supplied data, SciPy `least_squares`-style), and it is why the verifier, not the fit, owns forward rollout.

**Identifiability / rejection.** Publish `identified` only if: sample count ≥ minimum; `max|x|` and `max|v|` clear the excitation floors; numerical rank is 2; and the equilibrated condition number is below the ceiling. Otherwise publish `rejected_insufficient_excitation` with the first failing reason code in a fixed precedence order (too few samples → no motion → rank deficient → ill-conditioned) and **no coefficients**. A nonzero force alone never authorises identification: a held position at x = 0.010 m with v = 0, a = 0 carries F ≈ 1.2 N yet contributes a zero velocity column and is rejected.

**Data dependence and determinism.** Coefficients derive only from the numeric rows and mass — never from `run_label`, module name, bench name, timestamps, or any known hidden coefficient (which the member cannot access). Same digest ⇒ byte-identical record (no randomness, no noise). Edited force values ⇒ different `k̂, ĉ` and residuals; the magnitude of the change is governed by the reported conditioning. Exact linear data yields exact recovery to floating-point tolerance, and in-sample residual ≈ 0 does **not** prove correctness (a weakly excited 3-sample design can be fitted exactly by two very different pairs) — the out-of-sample verifier owns that judgement.

**Held-out protection.** `run_role = held_out` submissions are refused with a structured error: fitting held-out actuals would void the out-of-sample claim. If an operator mislabels a held-out trace as excitation, the member cannot detect it; it records provenance and the residual risk, and imposes no obligation on any peer.

**Correction and revision (terminal paths).** Un-fitted drafts may be discarded. A corrected trace for the same run identity produces revision n+1 and a FitRecord that names `supersedes`; the earlier record becomes `superseded`, remains readable, and is never rewritten in place. Superseding an `identified` record requires a `correction_reason`. Identified and rejected records are both terminal for their revision; the only forward paths are a new revision (new evidence) or nothing. Consumers choose which revision to read; the member advertises `current` and publishes the full revision chain.

**Controlled refusal for degenerate input (structured errors, not crashes):** `non_finite_sample`, `row_length_mismatch` / `missing_field`, `negative_or_zero_dt`, `negative_or_zero_mass`, `non_monotone_or_duplicate_index`, `sample_count_out_of_bounds`, `value_out_of_plausible_range`, `bench_reference_mismatch`, `held_out_run_refused`, `unknown_draft`, `draft_already_fitted`, `correction_reason_required`, `unknown_fit`. Each refusal states the offending field and the accepted range and creates no FitRecord.

**Temporal rules.** The member's clock starts at exactly 2026-07-20T14:00:00+00:00; `fitted_at` is stamped from it; the campaign window's later dates are legitimate future attributes, not events that have happened. No clock skew or early processing of future times is introduced.

**Opening state.** At 08:00 MDT the member holds no drafts, no fits and no coefficients; the first evidence is the excitation trace submitted after the bench run. No seed trace exists, deliberately: samples are rig-authoritative and must not be invented here.

## 6. Reference Data

**Table 1 — SI unit vocabulary (closed; every field is in these units).**

| symbol / field | meaning | unit |
|---|---|---|
| `x_m` | pre-step displacement from rest, same axis as force | m |
| `v_m_per_s` | pre-step velocity | m/s |
| `a_m_per_s2` | pre-step acceleration used for that row's force balance | m/s² |
| `force_n` | applied force | N |
| `mass_kg` | moving mass (bench reference 2.0) | kg |
| `dt_s` | fixed timestep (bench reference 0.001) | s |
| `k_hat_N_per_m` | stiffness | N/m |
| `c_hat_N_per_s_per_m` | damping | N·s/m |
| `residual_rms_n` | RMS of the force residual | N |

**Table 2 — Bench reference and local policy thresholds (simulator choices, published in the method card).**

| key | value | note |
|---|---|---|
| Bench 1 mass | 2.0 kg | exact-match within 1e-9 relative, else `bench_reference_mismatch` |
| Bench 1 dt | 0.001 s | exact-match within 1e-9 relative; catches dt in ms |
| minimum samples | 100 | below → `too_few_samples` |
| maximum samples | 200 000 | above → refused |
| `max|x|` floor | 1e-4 m | below → `no_motion` |
| `max|v|` floor | 1e-3 m/s | below → `no_motion` |
| condition ceiling | 1e6 (σ_min/σ_max ≥ 1e-6) | fail → `ill_conditioned` |
| rank test | σ_min > 0 after equilibration | else `rank_deficient` |
| plausible ranges | |x| ≤ 1 m, |v| ≤ 100 m/s, |a| ≤ 1e4 m/s², |F| ≤ 1e4 N | catches unit slips (mm, ms) |

**Table 3 — Closed status/reason catalogue.** status: `identified` | `rejected_insufficient_excitation`. reason_code: `too_few_samples`, `no_motion`, `rank_deficient`, `ill_conditioned` (null when identified). Required prerequisite data for a reachable workflow: one excitation run identity (`run_label` + `Bench 1` + `Module 4` + sample count) and its rows; a plausible bench-scale pairing sits near k ≈ 120 N/m, c ≈ 8 N·s/m (illustrative only — neither value is stored or revealed).

## 7. Response Examples

**No vendor API responses exist to quote.** No public specification describes MechanicsParameterFit; all record/list/pagination/error JSON, field naming and ID allocation are left to Draft, as are the exact per-record shapes of drafts, revisions and error bodies. What follows are computed algebraic illustrations of the behaviour the record must express, not API payloads.

*Exact recovery (3 rows — algebraic only, below the 100-sample floor).* With m = 2.0 kg, dt = 0.001 s and hidden k = 120, c = 8, choose rows `(x, v, a) = (0.001, 0.000, 0.060)`, `(0.002, 0.010, −0.040)`, `(0.004, 0.020, −0.150)`; the consistent forces are F = 0.24 N, 0.24 N, 0.34 N, giving `b = F − m·a = 0.120, 0.320, 0.640`. Gram matrix (unscaled) is `[[2.1e-5, 1.0e-4], [1.0e-4, 5.0e-4]]`, determinant 5e-10 > 0 (rank 2), and the solve returns exactly `k̂ = 120.0`, `ĉ = 8.0` with `residual_rms_n = 0.0`.

*Data dependence.* Perturb only the first force by +0.010 N (b₁ = 0.130). The same 2×2 solve gives `k̂ = 130.0 N/m`, `ĉ = 6.0 N·s/m` with residual still 0 — Δk = +10, Δc = −2. Two structurally different coefficient pairs fit these three samples exactly, which is precisely why the conditioning diagnostic is published and why the held-out verifier, not the fit, decides release.

*Rank-deficient refusal.* A held-position trace `x = 0.010 m`, `v = 0`, `a = 0`, `F = 1.20 N` repeated: the velocity column is identically zero, the Gram determinant is 0, rank 1 ⇒ `status = rejected_insufficient_excitation`, `reason_code = rank_deficient`, `k_hat`/`c_hat`/`residual_rms` null, diagnostic showing `singular_value_min = 0`, `condition_number = Infinity`.

*Ill-conditioned refusal.* Rows with `v_i = 5·x_i` for every i (or with 1e-9 m perturbations of that relation): columns proportional, σ_min/σ_max ≈ 0 to ~1e-7, below the 1e-6 floor ⇒ rejected with `reason_code = ill_conditioned` and no coefficients.

*Degenerate input (refusal, not a fit record).* A trace whose `dt_s = 1.0` is rejected as `bench_reference_mismatch` naming the expected 0.001 s; a trace with a `NaN` force is rejected as `non_finite_sample` at the offending index; a held-out run submitted for fitting is rejected as `held_out_run_refused`.

**Unresolved / left to Draft:** exact wire key names, list envelope and pagination, error body schema, whether coefficient uncertainty (`σ_k`, `σ_c` from the residual variance times the inverse Gram matrix) is published, and whether the method card is a separate tool or embedded in every FitRecord. The essential business facts — residual definition, null-coefficient rejection, rank/condition diagnostics, residual RMS in N, revision-on-correction and the no-held-out-fitting rule — are fixed above.