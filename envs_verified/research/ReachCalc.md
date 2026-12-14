1. **Direction**
ReachCalc is the quantitative attribution and creator-royalty desk for CreatorShield’s launch campaign `CMP-2026-Q3-LUMEN`. It fills the missing measurement/calculation role: turning fraud-filtered campaign windows into exact `Decimal` statistics and immutable, versioned USD royalty statements for Maya Lin under `LIC-2026-044`.

2. **Overview**
**Domain:** `social_media`. The operator is Harborlight Media & Creator Studio’s social attribution and creator royalty analyst. The selected workflows are: (1) discover the campaign, inspect and pin the opening attribution window, and record evidence-backed late corrections; (2) compute fraud-filtered CTR/CVR/percentiles, preview Maya Lin’s `LIC-2026-044` payout, save the royalty statement, and supersede or void it through a preserved version chain. At `2026-07-20T13:00:00Z` no royalty statement exists, and the opening window is not yet pinned.

No public vendor API specification exists for this staff-side calculation console, so this is a simulator-local business workflow, not a claimed vendor endpoint set. The arithmetic and safety semantics are grounded in the Python `decimal` and `ast` documentation and the IBM General Decimal Arithmetic Specification; CPM and invalid-traffic concepts are grounded in IAB media-buying terms and MRC IVT guidance. The surface excludes security clearance, quarantine/release, legal takedown filing, evidence-file editing, and social publishing. Every operation is performed by the one signed-in analyst; no login, session, token, password, or `acting_as` parameter exists.

All counts are whole integers; all money and rates are decimal strings, never JSON binary floats; USD is the only currency. Timestamps are stored in UTC and displayed in `America/New_York` (EDT, UTC−4 on the opening date).

3. **Entities**

- **Campaign** — Read-only shared reference for the launch. Fields: `campaign_id` (`CMP-2026-Q3-LUMEN`), `name`, `brand_handles` (`@harborlight_hq`, `@lumen_audio`), `hero_asset_id` (`ASSET-VID-0304`), `copyright_registration_id` (`IP-REG-2026-019`), `master_sha256_prefix` (`9f86d081884c`), `creator_id` (`CRT-2026-088`), `license_id` (`LIC-2026-044`), `currency` (`USD`), `timezone` (`America/New_York`), `opened_at`, `status`. ReachCalc does not amend this record; it uses it to scope windows and statements.

- **CreatorLicense** — Read-only shared rate reference; ReachCalc snapshots the terms onto each statement but does not amend the license. Fields: `license_id`, `creator_id`, `campaign_ids`, `royalty_rate` (`0.125`, displayed as `12.5%`), `cpm_rate_usd` (`18.00`), `cpm_basis_impressions` (`1000`), `excluded_categories`, `currency` (`USD`), `status`. The shared facts give no expiry for `LIC-2026-044`; Draft should not invent an expiry that blocks the fixed workflow.

- **AttributionWindow** — The measurement period for a campaign. Fields: `window_id`, `campaign_id`, `label`, `starts_at`, `ends_at`, `timezone`, `revision` (integer), `status` (open/pinned business state), `pinned_at`, `sample_count`, `adjustment_ids`, `evidence_refs`, and a snapshot of gross, flagged, reversed and derived verified totals. A window revision is immutable; the current revision pointer advances only through `record_attribution_adjustment`. Gross impressions, clicks, conversions and gross sales are fixed telemetry; adjustments may change only the excluded/reversed side. Pin does not prevent later evidence-backed adjustments.

- **MetricSample** — Immutable base observation supporting statistics and reconciliation. Fields: `sample_id`, `window_id`, `platform`, `account_ref`, `post_ref`, `observed_from`, `observed_to`, `source_class` (e.g. authentic, impersonator, bot, mixed), `gross_impressions`, `flagged_impressions`, `gross_clicks`, `flagged_clicks`, `gross_conversions`, `reversed_conversions`, `gross_sales_usd`, `reversed_sales_usd`, `evidence_ref`. Base rows are never edited. Effective sample values are the base row plus append-only adjustment deltas; window totals are the sum of effective sample values, which keeps sample-level percentiles and window totals reconcilable after corrections.

- **AttributionAdjustment** — Append-only correction header. Fields: `adjustment_id`, `window_id`, `from_revision`, `to_revision`, `reason`, `evidence_ref`, `created_at`, and `lines` containing `{sample_id, type, count_delta, amount_delta_usd?}`. Supported types: `flag_impressions`, `restore_impressions`, `flag_clicks`, `restore_clicks`, `reverse_orders`, `restore_orders`. A mistaken adjustment is never edited or deleted; it is offset by an opposite adjustment citing evidence. This is the correction path for a mistaken sweep, a late scam-referral chargeback batch, or an over-reversal.

- **RoyaltyStatement** — Immutable saved payout record. Fields: `statement_id`, `campaign_id`, `creator_id`, `license_id`, `window_refs` (window IDs plus exact revisions), `period_start`, `period_end`, `verified_impressions`, `verified_net_sales_usd`, `royalty_rate`, `royalty_amount_usd`, `cpm_rate_usd`, `cpm_basis_impressions`, `cpm_bonus_usd`, `total_usd`, `currency`, `version`, `status` (current/superseded/void), `supersedes_statement_id`, `superseded_by_statement_id`, `void_reason`, `correction_reason`, `computed_at`, `created_at`. Status changes and correction reasons are append-only events on the record. One current statement exists per `(campaign_id, creator_id, license_id)`; prior versions remain readable.

4. **Tools**

Local tool names and signatures are proposed; no vendor endpoint is claimed.

| Tool | Inputs | Effect and refusals |
|---|---|---|
| `list_campaigns` | optional `status` | Lists campaign summaries with creator/license references and window/statement counts. Read-only. |
| `get_campaign` | `campaign_id` | Returns campaign, read-only license terms, current window summaries, current statement summary, and a `source_windows_changed` flag when a current statement’s window revisions no longer match live revisions. Refuses unknown campaign. |
| `list_attribution_windows` | `campaign_id`, optional `status` | Lists current window revisions. Read-only. Refuses unknown campaign. |
| `get_attribution_window` | `window_id`, optional `revision` (default current) | Returns totals, derived verified figures, pin state, sample count, adjustment history and evidence refs. Refuses unknown window/revision. |
| `list_metric_samples` | `window_id`, optional `revision`, `limit`, `cursor` | Returns effective sample rows at the requested revision: base counts plus adjustment deltas, verified figures, account/post refs and evidence refs. Read-only; pagination is local. |
| `pin_attribution_window` | `window_id`, `expected_revision` | Moves an ended, reconciled window from open to pinned and records `pinned_at` from current time. Refuses future/unended windows, stale revision, unreconciled samples, or already-pinned state. |
| `record_attribution_adjustment` | `window_id`, `expected_revision`, `lines[]`, `evidence_ref`, `reason` | Appends adjustment lines, creates a new immutable window revision, and returns the new revision plus any current statements that are now stale. Refuses missing evidence/reason, empty lines, stale revision, or any resulting negative total, flagged count greater than gross, or reversed count/amount greater than gross. |
| `evaluate_media_formula` | `expression`, optional `variables` | Pure safe-AST `Decimal` evaluation. Allows numeric literals, named variables, parentheses, `+ - * / // % **`, unary `+/-`, and allowlisted `abs`, `min`, `max`, `round`. Numeric literals must be constructed from the original source text with `Decimal`, never from an AST float. Rejects attributes, subscripts, strings, booleans, comparisons, comprehensions, lambdas, walrus, unsupported calls, unknown variables, division by zero, non-finite results, and expressions over the local limits (2,000 characters, 200 AST nodes, exponent range −12…12). |
| `compute_engagement_statistics` | `window_id`, optional `revision` | Computes from effective samples: gross/flagged/verified impressions, clicks and conversions; `ctr = verified_clicks / verified_impressions`; `cvr = verified_conversions / verified_clicks`; mean, p50 and p95 of verified impressions per sample. Zero denominators return `null` with a warning, not zero. Refuses unknown window or no samples. |
| `convert_media_units` | `value`, `from_unit`, `to_unit` | Exact `Decimal` conversion for `impressions ↔ thousands`, `bps ↔ percent`, `seconds ↔ minutes`, and `usd_per_cpm ↔ usd_per_impression`. Refuses cross-dimension requests such as impressions directly to CPM, invalid decimals, and negative counts/durations/rates. |
| `calculate_creator_payout` | `campaign_id`, `creator_id`, `license_id`, `window_ids[]` | Read-only payout preview from current window revisions. Validates license/campaign/creator match, at least one pinned window, no duplicate or overlapping windows, and current revisions. Returns verified impressions, verified net sales, `royalty_amount_usd`, `cpm_bonus_usd`, `total_usd`, CPM block equivalent and window refs. Does not persist a statement. |
| `save_royalty_statement` | `campaign_id`, `creator_id`, `license_id`, `window_ids[]`, optional `reason`, `evidence_refs`, `expected_total_usd` | Recomputes from current pinned windows and saves immutable version 1 as current. Refuses if a current statement already exists (use supersede), license/scope mismatch, unpinned/overlapping windows, or an `expected_total_usd` mismatch. `computed_at` is current time; caller cannot supply it. |
| `supersede_royalty_statement` | `statement_id`, `window_ids[]`, `reason`, optional `evidence_refs`, `expected_total_usd` | Requires the prior statement to be current and the same campaign/creator/license. Recomputes from new current window revisions, creates version `prior.version + 1`, marks the prior superseded, and preserves both. Refuses unchanged source revisions/figures, missing reason, invalid windows, or total mismatch. |
| `void_royalty_statement` | `statement_id`, `reason` | Marks a current statement void and terminal; no replacement is created. Refuses non-current statements or missing reason. The record remains readable with its void reason. Use void only when the statement should not exist under that subject/contract key; use supersede for corrected figures under the same key. |
| `get_royalty_statement` | `statement_id` | Returns the full statement, its component lines, status, version chain and correction reasons. Read-only. |
| `list_royalty_statements` | optional `campaign_id`, `creator_id`, `status` | Lists statement summaries and version chains, including current and historical versions. Read-only. |

5. **State & Rules**

**Arithmetic and rounding.** All money and rate arithmetic uses `Decimal`; binary floats are never used for inputs, intermediates or outputs. The local context is `prec=28` with `ROUND_HALF_UP`; money components are quantized to `Decimal("0.01")` at the component level, and the total is the exact sum of the quantized components. Python’s `decimal` module documents exact decimal representation, context precision and rounding modes, and is based on the IBM General Decimal Arithmetic Specification. JSON decimal values should be accepted as strings or integers; JSON floating-point values should be rejected or converted only from their exact source text, never via binary float.

The consequential identities are:

```text
verified_impressions   = gross_impressions - flagged_impressions
verified_clicks        = gross_clicks - flagged_clicks
verified_conversions   = gross_conversions - reversed_conversions
verified_net_sales_usd = gross_sales_usd - reversed_sales_usd

ctr = verified_clicks / verified_impressions
cvr = verified_conversions / verified_clicks

royalty_amount_usd = (verified_net_sales_usd * 0.125).quantize(0.01, ROUND_HALF_UP)
cpm_bonus_usd      = ((verified_impressions * 18.00) / 1000).quantize(0.01, ROUND_HALF_UP)
total_usd          = royalty_amount_usd + cpm_bonus_usd
```

`CPM` is a rate: “cost per thousand impressions” per IAB media-buying terminology. It is not a count. The license prices per 1,000 verified authentic impressions, so partial thousands are prorated rather than rounded down to whole blocks; for the fixed opening figure the quotient is exactly 650 blocks. The guidance phrase “impressions ↔ thousands/CPM” is therefore implemented dimensionally as `impressions ↔ thousands` and `usd_per_cpm ↔ usd_per_impression`; an impression count is never converted directly into a CPM rate.

The opening window at revision 1 must reconcile exactly to the shared telemetry: 840,000 gross impressions, 190,000 flagged impersonator/bot impressions, 650,000 verified impressions; $42,000.00 gross attributed orders, $6,400.00 reversed scam-referral orders, $35,600.00 verified net sales. The fixed payout is therefore $35,600.00 × 0.125 = $4,450.00 plus 650 × $18.00 = $11,700.00, total **$16,150.00**.

**Attribution, exclusions and eligibility.** “Verified” is ReachCalc’s local label for the post-filtration count; MRC’s Invalid Traffic Detection and Filtration Guidelines Addendum describes general and sophisticated invalid traffic and supports filtering invalid traffic before measurement. The local exclusion categories are `impersonator`, `bot` and `scam_referral_reversal`. The license’s exclusion of reversed scam-referral orders is contractual, not an MRC rule. ReachCalc records evidence references supplied by the operator but does not itself verify TrustGate clearance, AssetBox evidence, or RightsVault filing state.

Gross telemetry is fixed for a window. An operator cannot set `verified_impressions` or `verified_net_sales_usd` directly, cannot reduce flagged counts below zero, cannot flag more impressions than gross, and cannot reverse more orders or dollars than gross. A correction must be a sample-scoped adjustment with a reason and evidence reference. Sample rows are immutable; adjustment lines are append-only and are never edited or deleted. A mistaken adjustment is offset by an opposite adjustment.

A payout requires at least one pinned window, current window revisions, no duplicate or overlapping windows, and an active license covering the campaign and creator. Zero verified impressions or zero verified sales may produce a zero component, but negative verified values are refused. CTR/CVR use verified clicks and impressions; a zero denominator yields `null` plus a warning, never an invented zero.

**Statistics and units.** Percentiles are computed over the effective per-sample verified impression counts. The local p50/p95 convention is linear interpolation between closest ranks, with sorted ascending values and index `(n − 1) × p / 100`; this is a simulator choice, not a source-mandated method. Interpolated percentiles may be fractional even though impressions are whole counts. Mean is the arithmetic mean of effective verified impressions per sample. Ratios are computed with the Decimal context and serialized as decimal strings; no intermediate float is used.

Unit factors are exact powers of ten or 60: `impressions / 1000 = thousands`, `bps / 100 = percent`, `seconds / 60 = minutes`, `usd_per_cpm / 1000 = usd_per_impression`, and the inverse operations. Terminating results are exact; repeating results are context-rounded to 28 significant digits and must not be represented as binary floats. `1 bp = 0.01 percentage point = 0.0001` as a fraction.

**Temporal rules.** All timestamps are stored in UTC and displayed in `America/New_York`; the IANA time-zone database places New York on EDT (UTC−4) on 2026-07-20. The analyst cannot supply `computed_at` or backdate a decision. A window can be pinned only after `ends_at` and before any statement uses it. A statement is computed at the current time and its period is derived from its window references; windows ending after the current time cannot be pinned or used. An adjustment after a statement is allowed if it has evidence, but it creates a new window revision and makes the existing statement’s source references stale. The old statement remains readable and current until the analyst supersedes it; it is never silently rewritten.

**Versioning and correction.** Saved statements are immutable. A current statement can be superseded only by a new version under the same campaign/creator/license key; the prior version becomes `superseded` and remains readable with a `superseded_by` reference. A current statement can be voided only when the statement should not exist under that key; void is terminal, leaves no current statement, and does not delete the record. A statement that was saved with the wrong creator or license key should be voided and a new statement saved under the correct key; a statement with correct subject/key but wrong figures should be superseded. A superseded or void statement cannot be superseded or voided again. There is no in-place edit and no reuse of statement IDs.

Illustrative late-correction path, not an opening event: a `reverse_orders` adjustment adding $1,000.00 reversed sales changes verified net sales from $35,600.00 to $34,600.00; the royalty becomes $4,325.00, CPM remains $11,700.00, and the superseding total becomes $16,025.00. The prior $16,150.00 statement remains readable but is no longer current.

**Guidelines (4).**

1. **Decimal-only money and rates.** Use `Decimal`, `prec=28`, `ROUND_HALF_UP`; quantize money components to cents; reject binary-float inputs; preserve decimal strings on the wire.
2. **Filter first, then measure.** Exclude flagged impersonator/bot impressions and reversed scam-referral orders before CTR/CVR/payout; never accept caller-asserted verified totals; require sample-scoped, evidence-backed adjustments and preserve gross telemetry.
3. **Use explicit statistical and unit conventions.** CTR is verified clicks ÷ verified impressions; CVR is verified conversions ÷ verified clicks; p50/p95 use linear interpolation over effective sample verified impressions; CPM is USD per 1,000 impressions and never a count.
4. **Preserve versions and correction history.** Saved statements are immutable; one current statement per campaign/creator/license; supersede for corrected figures, void for an invalid subject/key; prior versions remain readable; stale source revisions must be surfaced, not silently overwritten.

6. **Reference Data**

**Campaign and shared references.** These are read-only shared facts; ReachCalc seeds a local mirror but does not own or amend them.

| Key | Value | Used by |
|---|---|---|
| `campaign_id` | `CMP-2026-Q3-LUMEN` | windows and statements |
| `brand_handles` | `@harborlight_hq`, `@lumen_audio` | sample account context |
| `hero_asset_id` | `ASSET-VID-0304` | campaign context |
| `copyright_registration_id` | `IP-REG-2026-019` | campaign context |
| `master_sha256_prefix` | `9f86d081884c` | campaign context |
| `creator_id` | `CRT-2026-088` | license and payee |
| `license_id` | `LIC-2026-044` | rate card |
| `currency` | `USD` | all money |
| `timezone` | `America/New_York` | display and date interpretation |
| `opening_instant` | `2026-07-20T13:00:00Z` | default current time |

**License rate card.**

| License | Creator | Campaign | Royalty rate | CPM rate | CPM basis | Excluded categories |
|---|---|---|---|---|---|---|
| `LIC-2026-044` | `CRT-2026-088` | `CMP-2026-Q3-LUMEN` | `0.125` (12.5%) | `18.00 USD` | `1,000` verified impressions | `impersonator`, `bot`, `scam_referral_reversal` |

**Classification catalog.** This is the simulator’s closed calculation vocabulary; new upstream categories require an explicit mapping rather than inference.

| Category | Meaning | Calculation effect |
|---|---|---|
| `authentic` | Human, non-impersonating traffic/order | Included in verified counts |
| `impersonator` | Lookalike account traffic | Flagged impression/clicks; excluded |
| `bot` | Automated/invalid traffic, including GIVT/SIVT-style traffic | Flagged impression/clicks; excluded |
| `scam_referral_reversal` | Order reversed as fraudulent scam-referral business | Reversed sales/conversions; excluded |
| `mixed` | Sample contains both authentic and flagged activity | Split through flagged counts; not a payout category |

**Unit conversions.**

| From | To | Operation |
|---|---|---|
| `impressions` | `thousands` | divide by 1000 |
| `thousands` | `impressions` | multiply by 1000 |
| `bps` | `percent` | divide by 100 |
| `percent` | `bps` | multiply by 100 |
| `seconds` | `minutes` | divide by 60 |
| `minutes` | `seconds` | multiply by 60 |
| `usd_per_cpm` | `usd_per_impression` | divide by 1000 |
| `usd_per_impression` | `usd_per_cpm` | multiply by 1000 |

**Opening prerequisite data.** Seed `CMP-2026-Q3-LUMEN`, `CRT-2026-088`, `LIC-2026-044`, one open attribution window whose revision-1 effective samples sum to 840,000 gross impressions / 190,000 flagged impressions / 650,000 verified impressions and $42,000.00 gross sales / $6,400.00 reversed sales / $35,600.00 verified net sales. No statements or adjustments exist at the opening instant. Click and conversion counts are not fixed by the shared facts; if seeded, use internally consistent local values such as 25,200 gross clicks / 5,700 flagged clicks and 1,680 gross conversions / 256 reversed conversions, and label them as scenario choices rather than shared facts.

7. **Response Examples**

No public vendor API specification or verified source response envelope exists for ReachCalc; it is a local staff console. No vendor wire shape, pagination convention, error schema, or response field name is claimed. The fixed, source-grounded business results are the arithmetic identities and opening payout in §5. Local JSON shapes for campaign/window/sample lists, statistics, payout previews, statement version chains and structured errors are left to Draft.