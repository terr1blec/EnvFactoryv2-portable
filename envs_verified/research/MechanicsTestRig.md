## 1. Direction

**MechanicsTestRig** — the bench-technician half of MechanicsLab: the instrument that physically drives Bench 1's calibrated 1-D mass-spring-damper, integrates its hidden dynamics at a fixed 1 kHz timestep, and publishes immutable excitation and held-out runs (per-sample pre-step `x`, `v`, `a`, applied `F`, plus `dt` and the known mass) without ever exposing the hidden `k` and `c`. It fills the "measurement source" gap in the Lab: peers can identify and verify only because this rig emits authentic, reproducible, bounded stimulus–response data.

## 2. Overview

The **bench technician** mounts a client's module on Bench 1's known 2.0 kg carriage, chooses a bounded force profile and an explicit initial state, runs it for a fixed number of steps at `dt = 0.001 s`, and gets back a recorded trace. Two run kinds are published for the opening case (Module 4 / Vantage Suspension): a rich *excitation* run that the identification engineer consumes, and a *held-out* run (double pulse, different shape and timing) that the verification engineer replays the fitted coefficients over. The technician can void a bad run and record a replacement, but never edits a published result.

**Source/version position.** There is no vendor product behind this member: the rig is an instrument, not an HTTP API, and no public specification exists for a "mass-spring-damper trace service." Its behaviour is therefore grounded in (a) the classical 1-D force balance `f = m·a + c·v + k·x`, (b) semi-implicit (symplectic) Euler as documented in Hairer, Lubich & Wanner, *Geometric Numerical Integration* (velocity update before position update, force evaluated at the pre-step state), (c) ScienceWorld (`allenai/ScienceWorld`, README/EMNLP-2022 paper) as the model for a *repeatable interactive experiment loop*: deterministic, seeded, procedurally generated episodes; `load` / `reset` / `step`-style driver; identical action sequences reproduce identical observations; (d) SciPy's `scipy.optimize.least_squares` documentation for residual/identifiability design — `x_scale` (unknowns of very different magnitude; `'jac'` scaling), `method='trf'` vs `'lm'` (Levenberg–Marquardt requires ≥ as many residuals as unknowns, `m ≥ n`), `result.cost = 0.5·sum(f²)`, termination `status` codes −1/0/1/2/3/4, and `result.success`/`optimality`, plus `scipy.linalg.lstsq`'s `rank`/`rcond`/`singular values` for the rank diagnostic. Those SciPy facts constrain the *fit*, not the rig; the rig's obligation is that its published rows satisfy the residual definition exactly and that degenerate stimuli are published faithfully rather than silently filtered.

**Scope.** One bench, one mounted module at a time, bounded deterministic profiles, no measurement noise (deterministic finite sensor resolution only), no leakage of hidden coefficients, no autonomous cross-member integration. **Excluded:** the least-squares fit, the rollout, and the pass/fail verdict (other members); multi-axis or rotating rigs; closed-loop control; hardware calibration procedures.

## 3. Entities

### Bench (rig facility record, owned by the rig)
- `bench_label`: fixed `"Bench 1"`; facility MechanicsLab, Boulder, Colorado, USA; timezone `America/Denver` (UTC−6 in July).
- Axis convention: horizontal, one-dimensional; **positive force and positive displacement on the same axis**; `x = 0` is the rest position of the carriage.
- `dt_s = 0.001` (fixed 1 kHz) — a bench constant, not per-run tunable.
- `known_mass_kg = 2.0` — the moving mass, publicly known (the module's spring/damper are the unknowns).
- `sensor_resolution`: per-channel decimal resolution for published `x`, `v`, `a`, `F` (see State & Rules; simulator choice).
- `state`: `at_rest` (`x=0, v=0`) or the post-step state left by the last run; plus the currently mounted module.

### MountedModule (bench-module record of the current occupant)
- Public projection only: `module_label` (`"Module 4"`), `client` (`"Vantage Suspension"`), `mounted_at` (2026-07-20 08:00 MDT), `bench_label`.
- Hidden, internal, never emitted by any tool: `k` (N/m) and `c` (N·s/m) for the mounted unit, and any hidden non-linear terms the test campaign uses to stage the "module is not linear" scenario (Coulomb friction force, quadratic damping, hardening spring). Plausible bench scales from the brief: `k` order 10–200 N/m, `c` order 0.5–20 N·s/m; with `m = 2.0 kg`, `ω_n = √(k/m)` is 2.2–10 rad/s and `ζ = c/(2√(km))` spans ≈0.06–2.2, so both under- and overdamped units are reachable and `ω_n·dt ≤ 0.01 ≪ 2`, i.e. the fixed step is comfortably inside the symplectic-Euler stability limit for the whole plausible range.

### ForceProfile (stimulus actually applied, published with the run)
- Either an explicit ordered list of per-sample forces, or a deterministic generator invocation (named template + numeric parameters) that is expanded to a concrete force array *before* stepping. In both cases the expanded array is what is stored and published; a generator is a convenience, never a hidden input.
- `sample_count` (integer, = number of applied force values = number of published samples), `dt_s`, `min_force_n`, `max_force_n`, and the full `force_n[]` array.
- Bounds are validated at submit time (see State & Rules); out-of-bounds input is refused, never clamped silently.

### Run (published experiment; immutable once completed)
- Identity for peers: `run_label` (unique, caller-chosen), `bench_label`, `module_label`, `client`, `kind` ∈ {`excitation`, `held_out`}.
- Reproducibility block: `dt_s`, `known_mass_kg`, `sample_count`, `initial_x_m`, `initial_v_m` (explicit initial conditions, default 0/0 = rest), `created_at` (offset-aware timestamp in America/Denver), `status` ∈ {`completed`, `voided`}, and (when voided) `void_reason`, `voided_at`, optional `replaced_by_run_label`.
- Data block: one row per sample index `n = 0 … N−1` with `sample_index`, `t_s = n·dt_s`, `x_m`, `v_m_per_s`, `a_m_per_s2`, `force_n` — all **pre-step**: the state that produced that row's acceleration. Plus a clearly-labelled `post_step_state` (`x`, `v` after the final update) which is *not* a sample.
- Neutral kinematics (`x` min/max, `v` min/max, `a` min/max, force extremes) for operator sanity — computed from the published rows only, never from `k`/`c`.
- No field anywhere is a coefficient, a ratio such as `F_ss/x_ss`, a resonant frequency, or a damping ratio.

### TraceSample (row shape)
One row per index; units are part of the field name/contract: metres, metres per second, metres per second squared, newtons; `dt` in seconds; mass in kilograms. Index counts from the run's first sample (0-based).

## 4. Tools

No vendor endpoints exist; the capabilities below are the necessary workflow surface, stated as obligations. Local names, signatures, defaults and envelopes are Draft's choice.

- **Bench status / discovery.** Returns bench identity, location and timezone, axis convention, `dt_s`, `known_mass_kg`, sensor resolution, current carriage state, and the mounted module's public projection (label, client), plus a capability hint of which run kinds can be published. Must not return `k`, `c`, or any derived diagnostic of them. This is the operator's and both peers' entry point for identifying "Bench 1 / Module 4".
- **Run an experiment (the core write).** Inputs: `run_label`; `kind` (`excitation` | `held_out`); a force profile (explicit array **or** template + parameters); optional `initial_x_m`, `initial_v_m` (defaults 0/0, i.e. new-trial reset to the shared rest state). Effects: validates bounds, resets the carriage to the stated initial conditions, executes exactly `sample_count` steps, records and publishes the run immutably. Preconditions/refusals: duplicate `run_label` (no overwrite — use a new label for an edited profile); sample count, force magnitude or initial conditions out of bounds; unknown template name or non-finite value; a run already in progress. Same label never means different numbers: identical inputs reproduce identical output arrays.
- **Read run summary.** By `run_label` (peers also confirm `bench_label` + `module_label` + `sample_count` line up with what they were handed): reproducibility block, `status`, kinematics diagnostics, `created_at`. Returns the run even when `voided` (with the flag and reason) so audit is possible; it must not silently vanish.
- **Read trace window.** By `run_label` with an index window (`from_index`, `count`) and echoed `dt_s`/`sample_count`, returning rows in index order plus a "more available / next index" indication. Full traces are order 10³–10⁴ rows, so paging is required. Voided runs remain readable but carry the flag.
- **List runs (optional, discovery).** Filter by `kind`/`status` to let the operator see which labels exist before picking one; returns labels and summaries, not coefficients.
- **Void a run (retirement path).** By `run_label` + required `reason` (+ optional `replaced_by_run_label`); sets `status = voided`, does not delete rows, does not modify any value. This is the only in-place mutation permitted, and it is a status transition, not an overwrite. Only this member performs it; peers must treat voided runs as unusable, and cannot publish or amend the rig's records.

Deliberately omitted: any steady-state/parameter-report tool, any "recommended profile" that would encode the hidden coefficients, and any endpoint that returns `k`, `c` in rounded, scaled or indirect form.

## 5. State & Rules

**Dynamics (source-grounded model; rig-side, hidden coefficients).** For sample `n` with pre-step state (`x_n`, `v_n`) and applied force `F_n`:
`a_n = (F_n − c·v_n − k·x_n) / m`; then `v_{n+1} = v_n + a_n·dt`; then `x_{n+1} = x_n + v_{n+1}·dt`. The published row `n` contains `x_n, v_n, a_n, F_n` and `t = n·dt`. The pre-step convention is what makes each row satisfy `F_n = m·a_n + c·v_n + k·x_n` exactly, which is precisely the residual the fit forms; a post-step (implicit) acceleration convention would bias the identification, so it is excluded (Hairer/Lubich/Wanner for the scheme; the brief fixes this convention).
- Sample `0` therefore reads `a_0 = (F_0 − c·v_0 − k·x_0)/m`; from rest with `x_0=v_0=0` it is `F_0/m` regardless of the hidden coefficients.
- The final post-step state is published separately and labelled; it is never counted as an extra sample (keeps the verifier's replay window exactly `0 … N−1` aligned with `dt`).

**Determinism.** Fixed `dt`, integer step count, IEEE-double arithmetic in a fixed evaluation order, no randomness, no wall-clock dependence in the numbers. Re-issuing a run with the same profile, initial conditions and mounted module yields bit-identical published arrays (`initial_time` 2026-07-20T14:00:00+00:00 = 08:00 MDT is the clock origin for `created_at` only, not for the physics).

**Sensor model (simulator choice; "controlled error for degenerate observations").** No stochastic noise in the initial tasks. Each channel is quantized to a fixed decimal resolution before publication — representative: `x` 1×10⁻⁶ m, `v` 1×10⁻⁶ m/s, `a` 1×10⁻⁶ m/s², `F` 1×10⁻⁶ N, rounding to nearest multiple with ties resolved deterministically. Consequences to keep: (i) a motion smaller than the resolution reads as exact zeros, which makes a no-excitation run *exactly* rank-deficient rather than merely ill-conditioned; (ii) quantization residual is ~10⁻⁶ against displacement scales of ~10⁻² m, so coefficient error stays ~10⁻⁵ relative — three orders below the shared 1.0 mm / 0.5 mm tolerance, i.e. the linear module still passes. Internal integration is full-precision; only published values are quantized, and the resolution is stated in run metadata so peers can account for it.

**Bounds (finite, explicit, validated at submit).** `1 ≤ sample_count ≤ 20000` (campaign profiles run order 10³–10⁴); every force finite and `|F| ≤` a bench-scale ceiling; initial conditions finite with `|x_0|` and `|v_0|` within bench travel/velocity limits; `dt` and `m` not caller-settable (bench constants/case identity). Draft picks the numeric ceiling together with the hidden `k`, `c` and the reference profiles so that every canned profile stays inside the bench travel limit for the seeded module — the ceiling must be a fixed bench property, not adjusted per module and not derived from `k`, so no tool output depends on the hidden coefficients.

**Rank/identifiability facts the rig must respect by construction** (the *decision* is the fit's, but the physics constrains the outcomes):
- Because `a_n` is computed from the hidden model, for a **linear** module the fit's residual is zero at the true `(k, c)` up to quantization — identifiability is governed purely by the geometry of the regressor columns `[x_n, v_n]`.
- A **zero-force run** from rest produces `x = v = a = 0` for all rows: both columns are identically zero, numerical rank 0, `k` and `c` wholly unidentifiable.
- A **steady constant-force hold** drives `v → 0` and `x → F/k`; most rows then have a near-zero velocity column and a near-constant position column, so the damping term loses excitation and the design is rank-1 in practice (worse at low `c`, where the transient decays over seconds: `τ = 2m/c`).
- A **very short or very weak push** gives `x ∝ t²`, `v ∝ t`, nearly collinear columns (and, at very small amplitude, both fall under the 10⁻⁶ resolution); the scaled condition number blows up. Note that in a *linear* module, simply scaling a profile's amplitude down is not what degrades conditioning (rows scale together) — the window length relative to `1/ω_n` and the sensor floor are what do — so thresholds must be dimensionless/relative (column-normalized Gram condition or `rcond`, plus per-unknown excitation evidence such as the `v` span), not amplitude heuristics, and coefficients themselves must never enter a threshold.
- A **mixed step-and-sweep** excitation spanning several periods of `ω_n` and containing both a displacement-rich and a velocity-rich phase gives a well-conditioned 2-column design.

**Run lifecycle.** `submit → validate → reset to initial conditions → step N times → publish (completed) → [voided]`. Published runs are immutable: no editing, no re-running onto the same label, no deleting rows. Corrections go through void + new label (with `replaced_by_run_label` used by the fit/verifier to pick the current run); an unwanted draft profile that was never published simply never becomes a run.

**Time.** `created_at`/`voided_at` are offset-aware (`-06:00` in July) and inside the campaign window 2026-07-20 08:00 MDT → 2026-07-24 17:00 MDT; the opening instant is exactly 08:00 MDT and the opening rig holds a rest state with **no published runs** (both runs in the narrative are created by the operator after 08:00, so no run fixture may be pre-seeded).

**Leakage rule (hard).** No tool, debug field, error message, diagnostic or timestamp encodes `k`, `c`, `ω_n`, `ζ`, `c_crit`, or a ratio of force to steady-state displacement. Peers learn the coefficients only by fitting the published rows, which is the intended identification path — published data is legitimate evidence; tool metadata is not.

**Scenario boundary (brief vs. staging).** The brief's canonical case is a linear Module 4 that must pass; the "module is not linear" case is the staged alternate. The rig therefore carries the hidden non-linear terms as an internal, default-off part of the mounted module so the reviewer can stage the failing unit without changing any public tool, defaults or bounds. Nothing in the public surface hints at which variant is mounted.

## 6. Reference Data

Only three small, static tables; anything else (runs, traces, coefficients) is produced by the workflow.

**Bench 1 (static asset record).** `bench_label = "Bench 1"`; MechanicsLab, Boulder, Colorado, USA; `America/Denver` (UTC−6 in July); horizontal, positive-`F`/positive-`x` same axis; `dt_s = 0.001`; `known_mass_kg = 2.0`; sensor resolutions as above; carriage travel/force ceilings.

**Mounted module (opening record, public projection).** `module_label = "Module 4"`, `client = "Vantage Suspension"`, `bench_label = "Bench 1"`, `mounted_at = 2026-07-20 08:00 MDT`, carriage at rest (`x = 0`, `v = 0`). Hidden `k`, `c` live in the rig's private config only; seeded from a plausible bench range (e.g. `k` ≈ 80 N/m, `c` ≈ 4 N·s/m — Draft's choice, never emitted).

**Deterministic profile templates** (needed so the operator can reach a rich excitation, a genuinely different held-out profile, and the degenerate alternates without hand-typing 3 000 floats; each expands to an explicit stored array and each parameter is a plain number that changes the published forces and therefore the downstream fit):
1. `mixed_step_sweep` (kind `excitation`): e.g. 2.5 N step for 0.4 s superimposed on a 0.5→3 Hz linear chirp of 4 N amplitude, 3000 samples (3 s).
2. `double_pulse` (kind `held_out`): e.g. two 5 N half-sine pulses of 0.12 s separated by 0.25 s of zero force, 1500 samples (1.5 s) — different shape *and* timing from the sweep, from the same rest state, not a rescaling of it.
3. `zero_force` (degenerate): all zeros, 2000 samples → exact rank deficiency.
4. `short_weak_kick` (degenerate): ~2 N for ~5 samples, or a sub-resolution amplitude → badly conditioned / resolution-limited.
Explicit force arrays must be accepted as well, since the reviewer must be able to edit the excitation trace and observe a different `k̂, ĉ`.

**Units (closed vocabulary for field meanings).** N, m, m/s, m/s², kg, s, N/m, N·s/m — carried in field names or metadata; no imperial or per-millisecond variants anywhere.

**Timestamp vocabulary.** Serialize offset-aware local time with `-06:00` (`2026-07-20T08:00:00-06:00` ≡ `2026-07-20T14:00:00+00:00`).

## 7. Response Examples

**Limitation, stated plainly:** this member has no vendor API and therefore no verifiable vendor response shapes; per the brief the rig is a simulator-local instrument, and its JSON envelopes, list/pagination shape, error objects and ID formatting are **Draft's** to design and must not be presented as a product's contract. What is established here and must appear on the wire (field semantics, units and consequences above all else):

- *Run summary*: `run_label`, `bench_label`, `module_label`, `client`, `kind`, `status`, `created_at` (+ `void_reason`, `replaced_by_run_label` when voided), `dt_s`, `known_mass_kg`, `sample_count`, `initial_x_m`, `initial_v_m`, kinematics min/max, `post_step_state`, and the run's force extremes.
- *Trace window*: the identifying/reproducibility block echoed, `from_index`, rows of `{sample_index, t_s, x_m, v_m_per_s, a_m_per_s2, force_n}`, and a next-window indicator; rows strictly in index order.
- *Refusal*: a documented, stable reason for each refused call — duplicate label, out-of-bounds count/force/initial condition, unknown template, non-finite input, run-in-progress — with no echo of hidden coefficients.

Unresolved for Draft (mark as local choices, not source facts): exact force/travel ceilings, sensor resolution digits, template formulas and sample counts, the seeded hidden `(k, c)` (and the staged non-linear variant), pagination page size, and whether trace paging is offset- or cursor-based. One alignment note worth keeping: the shared pass tolerance (max ≤ 1.0 mm, RMS ≤ 0.5 mm) is roughly three orders looser than the rig's noise/quantization floor, so on the linear module a correct fit passes comfortably while a coefficient error of even a few percent produces millimetre-to-centimetre held-out deviations and fails — the rig's numbers must be precise enough (and its `dt`/mass published) for that distinction to be real rather than accidental.