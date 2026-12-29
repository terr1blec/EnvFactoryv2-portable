## 1. Direction

**CampaignLimits** — the dated June 2026 rules register the media finance lead maintains for Fieldnote Media's Wren & Loom paid-media close: the policy revisions that define scope, grouping, the return formula, zero-versus-missing spend handling, cap variance and the permitted return statuses, plus the dated channel budget caps and the exact return-routing rows (recipient address, subject tag, required body fields). It fills the "where do the rules and the exact wire strings come from" gap that CampaignSpend, CampaignGrid and CampaignMail all read from and none of them may invent.

## 2. Overview

The signed-in operator is the media finance lead at Fieldnote Media (Philadelphia; business dates and register timestamps in America/New_York, EDT = UTC−4 at the 2026-07-20T14:00:00Z opening; all money USD). Two connected read workflows: *read the in-force revision as of a business date* to learn scope, grouping, formula, rounding, cap-variance sign, status vocabulary and required return fields; and *read the dated caps and routing rows* to get each channel's monthly spend cap and the exact recipient/subject tag for the message a given return status implies. Nothing in this member computes a group total, validates a message, or rewrites history — it supplies rules and strings so the downstream members' outputs can be judged.

**Source basis and limitation.** No vendor publishes a "client attribution policy register" API; this member has no public API specification to reproduce, so its record shapes are simulator-local (left to Draft) and are explicitly *not* presented as any vendor's endpoints. The field semantics that *are* verified come from the ad platforms whose money and status vocabulary the register governs:

- Google Ads API, `CampaignBudget` resource (v17 documentation): `amountMicros` (int64, micros of the account currency, serialized as a JSON string in REST), `period` (`DAILY`, `CUSTOM_PERIOD`), `explicitlyShared`, `status`; campaign `status` enum values `ENABLED`, `PAUSED`, `REMOVED` (newer versions add read-only `primaryStatus`/`primaryStatusReasons`). Cost and conversion value are reported as `metrics.costMicros` and `metrics.conversionsValue` per `segments.date`.
- Meta Marketing API, `Ad Account /adsets` edge (Graph API v20 documentation): `dailyBudget`/`lifetimeBudget` and `spendCap` are returned as **strings in minor units** of the ad account currency, `"0"` meaning no cap, with `status` and read-only `effectiveStatus` (`ACTIVE`, `PAUSED`, `CAMPAIGN_PAUSED`, `DELETED`, `ARCHIVED`, `IN_PROCESS`, `WITH_ISSUES`, …).
- TikTok Business (Marketing) API v1.3 `adgroup/get/`: ad-group objects carry `budget` and `budgetMode` (day/total modes) in account-currency units, with an operation-status enum such as delete/disable.
- RFC 5322 §3.4.1 for the exact `addr-spec` form of a routing recipient, and ISO 8601 / America/New_York for dated effective windows.

**Adaptations, labelled.** (a) The agency-level *channel budget cap* is a local commercial limit layered over platform budgets; it is not a Google/Meta/TikTok field, and the simulator's cap is expressed as USD with two decimals, normalizing away the micros-vs-minor-units split above. (b) `TEST` and `VOIDED` in the shared ad-group status set have no direct vendor enum; they are local lifecycle labels standing in for platform test/removed/archived states, and the June revision excludes them explicitly rather than relying on a platform enum. (c) The dated revision list is modelled on ad platforms' dated version/sunset registers (e.g. Google Ads API version sunset schedule, Graph API versioned releases) but is a local document model.

**Scope and exclusions.** In scope: the `WL-ATTRIBUTION-POLICY` revision list (May and June 2026), the three channel terms with caps, the routing rows for return / hold / correction messages, and the closed code sets with in-scope flags. Out of scope: computing totals, checking whether a written row or a sent message complies, sending mail, editing workbook cells, mutating spend — and any mid-close amendment workflow (the register is append-only and stable for the duration of the close; see §5).

## 3. Entities

### PolicyRevision — the rule text for one dated window
Immutable once published; a change is a new revision that supersedes its predecessor.
- `revision_id` (e.g. `WL-POL-2026-06-r2`), `policy_family` = `WL-ATTRIBUTION-POLICY`, `title`, `revision_number`
- `published_at`, `effective_from`, `effective_to` (nullable; `null` = still open), `status` ∈ `IN_FORCE | SUPERSEDED | SCHEDULED`, `supersedes_revision_id` (nullable), `approved_by` (media finance lead role string), `change_summary`
- `rule_body` (single object, values fixed by this revision — never merged across revisions):
  - `scope`: `client_code` `WL-01`, `campaign_code` `CMP-SR26`, `period_start` `2026-06-01`, `period_end` `2026-06-30` (America/New_York date boundaries), `period_label` `Jun-2026`
  - `in_scope_ad_group_statuses` `[FINAL]`; `excluded_ad_group_statuses` `[TEST, VOIDED, PAUSED]`
  - `in_scope_attribution_statuses` `[FINAL]`; `excluded_attribution_statuses` `[PENDING, CANCELLED]`
  - `join_key` `ad_group_key` (with the explicit statement that display name is never a join or grouping key, because display names repeat across clients and campaigns)
  - `grouping_dimension` `channel_code`
  - `excluded_before_grouping`: test and voided ad groups, and their attributed revenue, are removed **before** any grouping or summation
  - `ratio_formula` (literal, see §5), `ratio_rounding` `HALF_UP`, `ratio_decimals` `2`, `ratio_scale` `RATIO` (a multiple, *not* a percentage)
  - `zero_spend_rule`, `missing_spend_rule` (see §5)
  - `cap_variance_formula` (literal, see §5), `cap_comparison_rule`
  - `permitted_return_statuses`: ordered entries, each with `implied_message_kind` (`FINAL` → `RETURN`, `FINAL_OVER_CAP` → `RETURN`, `HOLD_MISSING_SPEND` → `HOLD`), plus `exactly_one_status_per_channel_row` = true
  - `required_fields` per message kind: ordered key list (see §6) and `time_zone_for_prepared_at` `-04:00`
  - `eligible_group_count_rule` (see §5)

### ChannelTerm — one channel's monthly cap for the client/campaign
- `term_id`, `term_version`, `channel_code` (closed set `META | GOOG | TIKT`), `channel_name`
- `client_code`, `campaign_code`
- `cap_amount_usd` (decimal string, 2 dp, e.g. `"15000.00"`), `currency` `USD`, `cap_period` `MONTHLY`, `cap_basis` `GROSS_SCOPE_SPEND` (i.e. measured against the same `total_spend` the group totals produce — gross spend, before any credit/rebate, unrounded)
- `effective_from`, `effective_to` (nullable), `over_cap_behavior` `PUBLISH_WITH_OVER_CAP_STATUS` (an over-cap channel is still published, as `FINAL_OVER_CAP`; the cap is a reporting flag, not a hard block)
- `notes` (e.g. the same-window rule so a cap is never prorated within the close month)

### RoutingRule — the exact wire strings for one channel and message kind
- `routing_id`, `register_revision_id`, `channel_code`, `message_kind` ∈ `RETURN | HOLD | CORRECTION`
- `recipient` — one exact RFC 5322 `addr-spec` string, no display name, no group alias
- `subject_tag` — the exact literal, used verbatim: no added `Re:`, `Fwd:`, prefix, suffix, square-bracket reformatting or case change
- `required_body_fields` — ordered key list for that message kind (see §6)
- `effective_from`, `effective_to` (nullable), `status` (`ACTIVE | SUPERSEDED`), `register_notes` (e.g. "June rows replace the personal addresses used on the May thread")

### CodeSetEntry — closed vocabulary with close-specific eligibility
- `code_set` ∈ `channel_code | ad_group_status | attribution_status | return_status`
- `code`, `label`, `in_scope_for_june_2026_close` (boolean for ad-group/attribution statuses; meaningful only there), `sort_order` (also fixes the Channel Summary row order: META, GOOG, TIKT), `implied_message_kind` (return-status set only), `notes`
- The full documented sets are carried on both sides of the wire: `channel_code` = META, GOOG, TIKT; `ad_group_status` = FINAL, TEST, VOIDED, PAUSED; `attribution_status` = FINAL, PENDING, CANCELLED; `return_status` = FINAL, FINAL_OVER_CAP, HOLD_MISSING_SPEND.

Relationships: a `PolicyRevision` names its scope codes; `ChannelTerm` and `RoutingRule` rows are dated and versioned alongside it and are resolved by the same as-of business date, so a reader can obtain the June caps and June routing from the same instant they used to pick the revision.

## 4. Tools

Read-only discovery surface (5 focused operations; no state-advancing write in the June close). The register must be obtainable, resolvable by date, and precise; it must not compute, validate or send.

1. **`list_policy_revisions`** — inputs: optional `policy_family`, optional `as_of` (ISO date/datetime, America/New_York business date by default `2026-07-20`), optional `include_superseded` (default true). Effect: returns revision stubs (id, number, published_at, effective window, status, one-line `change_summary`, `supersedes_revision_id`) so the analyst sees that a June revision exists and which of r1/r2 is in force. Refusal: unknown `policy_family` → typed not-found.
2. **`get_policy_revision`** — inputs: `revision_id` **or** `as_of` (exactly one; `as_of` resolves the single revision whose `[effective_from, effective_to]` contains that instant). Effect: full `rule_body` above. Refusal: `as_of` before the earliest revision or after the last `effective_to` closes → typed not-found with the covered range, never a silent fallback to the latest revision; both inputs supplied → argument error.
3. **`list_channel_terms`** — inputs: optional `as_of`, optional `channel_code` filter, optional `client_code`/`campaign_code`. Effect: the three channel terms with `cap_amount_usd`, `cap_period`, `cap_basis`, effective window and `over_cap_behavior`. Refusal: `channel_code` outside the closed set → typed invalid-code listing the set.
4. **`list_return_routing`** — inputs: optional `channel_code`, optional `message_kind`, optional `as_of`, optional `include_superseded` (default false). Effect: routing rows with `recipient`, `subject_tag` (returned as one opaque literal, not split or trimmed), `required_body_fields`, and the register revision that published them. This is the only authoritative source of June addresses/tags; the May rows remain readable when `include_superseded=true`, which is exactly how the personal-address failure becomes diagnosable.
5. **`list_code_sets`** — inputs: optional `code_set`, optional `in_scope_only` (default false). Effect: closed codes with labels, `in_scope_for_june_2026_close`, `sort_order` and, for `return_status`, `implied_message_kind`.

Deliberately omitted: any "resolve my summary row" or "check this return" tool (that would collapse the read-back discipline the workflow depends on), any cap calculation, any getter alias for a single channel term, and any revision-write endpoint.

## 5. State & Rules

All rules below are the simulator's June 2026 policy content, published by CampaignLimits as the local register; they are not any vendor's API behavior. Citations mark the only sourced elements (money/status semantics), everything else is an adaptation or a scenario choice consistent with the supplied workflow.

**As-of resolution.** Every dated record is resolved by effective window, not by "latest": a read at a June business instant must return the revision, cap and routing rows whose window contains that instant, and a read at a May instant must return the May ones. Overlapping effective windows within one family are a data error the register must refuse to publish, not something the reader disambiguates. Simulator choice; modelled on dated API version/sunset registers.

**Eligibility, in order.** Scope is `WL-01` + `CMP-SR26` + business dates `2026-06-01..2026-06-30` (New York). Only ad groups with `status = FINAL` may count; `TEST`, `VOIDED` and `PAUSED` are removed — together with their attributed revenue — *before* grouping. Only attribution rows with `attribution_status = FINAL` may contribute revenue; `PENDING` and `CANCELLED` never do. Rows are matched and grouped only on `ad_group_key` and the register `channel_code`; a same-name ad group of another client carries a different key and can never enter a total. `FINAL` and `VOIDED` etc. are local lifecycle labels standing in for platform test/removed/archived states (see §2 adaptation b).

**Group totals and formula.** For each `channel_code`, over the eligible rows only:
- `eligible_group_count` = count of distinct in-scope `ad_group_key` values with `FINAL` attribution, *independent of whether spend is present* — a channel held for missing spend still reports its count (scenario choice, chosen so the TikTok hold row can carry revenue and count while spend and ratio stay blank).
- `total_spend` = sum of effective `spend_usd` over those rows; a present `0.00` is a real value and is included in the sum. An **absent** value is not zero and is never coerced: if any eligible row's spend is absent, `total_spend` and `return_ratio` are left **blank** (omitted/null) and the channel is `HOLD_MISSING_SPEND` — the revenue total is still recorded.
- `total_revenue` = sum of attributed revenue over the same eligible keys.
- `return_ratio = ROUND_HALF_UP(total_revenue / total_spend, 2)`, computed on **unrounded group totals**, never as the mean of row-level ratios, and expressed as a multiple (`1.25` = $1.25 attributed revenue per $1.00 spend; never multiplied by 100). `HALF_UP` is the fixed rounding mode so a `.xx5` boundary is deterministic.
- Boundary left to Draft to encode in the revision text: a group whose total spend is a real `0.00` makes the ratio arithmetically undefined; the register must state the outcome rather than leave the reader to guess (recommended: totals kept, ratio blank, status `HOLD_MISSING_SPEND` is *not* semantically right for a present zero — the revision should name a zero-total rule explicitly). The opening fixtures are not affected because the WL-01 groups have positive spend alongside the single `0.00` row.

**Cap and variance sign.** `cap_variance_usd = total_spend − cap_amount_usd`: positive means over the cap, negative means under, zero means exactly at cap. Comparison on unrounded totals; spend **equal** to the cap is within cap (`FINAL`); any amount above it, to the cent, is `FINAL_OVER_CAP`. The cap is gross scope spend over the same June window; it is never prorated, and it never blocks publication. (Caps are a local commercial limit layered over platform budgets; platform budget fields — Google `amountMicros`, Meta `dailyBudget`/`spendCap`, TikTok `budget` — are the sourced analogue of "a money limit in account currency", not this field.)

**Return status vocabulary.** Exactly one of `FINAL`, `FINAL_OVER_CAP`, `HOLD_MISSING_SPEND` per channel row; no other string is permitted in the Channel Summary `return_status` cell. Each status implies a message kind (`FINAL`/`FINAL_OVER_CAP` → `RETURN`, `HOLD_MISSING_SPEND` → `HOLD`), and that implication is what tells the operator which routing row to read.

**Routing exactness.** A published return must use the recipient `addr-spec` and `subject_tag` literal from the `ACTIVE` June routing row for that channel and message kind. The register deliberately preserves the superseded May rows, whose recipients are individual staff addresses, so that a June message sent to a May address is detectable by comparing the message with the register — the register does not and cannot detect it at send time, and neither can CampaignMail. A correction is a new message under the `CORRECTION` row (its own tag and the register recipient); the mis-sent original stays readable and is never edited — mirrors the immutability of mail once sent.

**Correction and retirement of register evidence.** Revisions are append-only: an error in a published revision is corrected by publishing a successor with a later `effective_from`, `supersedes_revision_id` pointing at the old one, and a `change_summary`; the old revision remains readable as `SUPERSEDED`. Nothing is edited in place or deleted, so evidence read at 10:00 EDT can be re-read after the close. A revision published *after* the close start does not retroactively change figures already computed under the revision in force at the time; re-running the close under the new revision is an explicit re-close, out of scope here. No revision, cap, routing or code-set mutation occurs during the close: CampaignLimits has no write tool, and that absence is the guarantee that the close evidence is stable.

**Anti-authority rule.** The register never asserts a business fact about the June close (it contains no totals, no statuses actually achieved, no sent-message ids). Its rules and strings are the only thing the operator may take downstream; no receipt from CampaignLimits can stand in for a CampaignGrid read-back or a CampaignMail read-back.

## 6. Reference Data

Fictional fixtures, consistent across the ecosystem; USD and America/New_York throughout. Exact counts/amounts are the register's own data; the *cap* values are scenario choices and must be checked for feasibility against CampaignSpend's opening spend — the brief requires the GOOG June spend total to be **above** its cap so the row publishes as `FINAL_OVER_CAP`, so the seeded GOOG eligible spend must exceed `12000.00`.

**Policy revisions** (needed by step 1 of the close; distinguishes "the June policy" from the May one and from the June r1 that r2 supersedes):

| revision_id | published_at | effective_from | effective_to | status | change_summary |
|---|---|---|---|---|---|
| `WL-POL-2026-05-r2` | 2026-05-06 | 2026-05-01 | 2026-05-31 | SUPERSEDED | May close rules; routing to individual channel owners |
| `WL-POL-2026-06-r1` | 2026-06-01 | 2026-06-01 | 2026-06-11 | SUPERSEDED | June rules published; ratio wording ambiguous about row-mean |
| `WL-POL-2026-06-r2` | 2026-06-12 | 2026-06-12 | null | IN_FORCE | Ratio computed on unrounded group totals; cap-variance sign fixed as spend − cap; `HOLD_MISSING_SPEND` added; registered shared return addresses replace personal ones |

r2's `rule_body` is the rule set in §5. r1 and r2 share the same caps, so no mid-month proration question arises.

**Channel terms** (caps for `WL-01` / `CMP-SR26`, effective 2026-06-01, open-ended):

| term_id | channel_code | channel_name | cap_amount_usd | cap_period | cap_basis |
|---|---|---|---|---|---|
| `TERM-WL-26-META-v1` | META | Paid social | `"15000.00"` | MONTHLY | GROSS_SCOPE_SPEND |
| `TERM-WL-26-GOOG-v1` | GOOG | Paid search | `"12000.00"` | MONTHLY | GROSS_SCOPE_SPEND |
| `TERM-WL-26-TIKT-v1` | TIKT | Short video | `"6000.00"` | MONTHLY | GROSS_SCOPE_SPEND |

**Return routing** (June `ACTIVE` rows; `.example` TLD to keep the addresses unmistakably fictional while still realistic in shape; the May `SUPERSEDED` rows hold the personal addresses copied in the failure case):

| routing_id | channel_code | message_kind | recipient | subject_tag | status |
|---|---|---|---|---|---|
| `RTE-26-META-RET` | META | RETURN | `paidsocial.returns@fieldnotemedia.example` | `[WL-SR26][JUN-2026][META] Channel return` | ACTIVE |
| `RTE-26-GOOG-RET` | GOOG | RETURN | `paidsearch.returns@fieldnotemedia.example` | `[WL-SR26][JUN-2026][GOOG] Channel return` | ACTIVE |
| `RTE-26-TIKT-RET` | TIKT | RETURN | `shortvideo.returns@fieldnotemedia.example` | `[WL-SR26][JUN-2026][TIKT] Channel return` | ACTIVE |
| `RTE-26-TIKT-HOLD` | TIKT | HOLD | `shortvideo.returns@fieldnotemedia.example` | `[WL-SR26][JUN-2026][TIKT] HOLD - missing spend` | ACTIVE |
| `RTE-26-META-COR` | META | CORRECTION | `paidsocial.returns@fieldnotemedia.example` | `[WL-SR26][JUN-2026][META] CORRECTION` | ACTIVE |
| `RTE-26-GOOG-COR` | GOOG | CORRECTION | `paidsearch.returns@fieldnotemedia.example` | `[WL-SR26][JUN-2026][GOOG] CORRECTION` | ACTIVE |
| `RTE-26-TIKT-COR` | TIKT | CORRECTION | `shortvideo.returns@fieldnotemedia.example` | `[WL-SR26][JUN-2026][TIKT] CORRECTION` | ACTIVE |
| `RTE-26-05-META-RET` | META | RETURN | `j.moreau@fieldnotemedia.example` | `[WL-SR26][MAY-2026][META] Return` | SUPERSEDED |
| `RTE-26-05-GOOG-RET` | GOOG | RETURN | `d.reyes@fieldnotemedia.example` | `[WL-SR26][MAY-2026][GOOG] Return` | SUPERSEDED |
| `RTE-26-05-TIKT-RET` | TIKT | RETURN | `s.lindqvist@fieldnotemedia.example` | `[WL-SR26][MAY-2026][TIKT] Return` | SUPERSEDED |

**Required body fields** (ordered keys per message kind, referenced by policy `required_fields` and routing `required_body_fields`):
- `RETURN`: `client_code`, `client_name`, `campaign_code`, `campaign_name`, `period_start`, `period_end`, `channel_code`, `eligible_group_count`, `total_spend_usd`, `total_attributed_revenue_usd`, `return_ratio`, `budget_cap_usd`, `cap_variance_usd`, `return_status`, `prepared_by`, `prepared_at`
- `HOLD`: same list minus `total_spend_usd` and `return_ratio`, plus `hold_reason` (`MISSING_SPEND`), `blocking_ad_group_key`, `revenue_recorded_usd`, `resolution_owner`
- `CORRECTION`: same as `RETURN` plus `supersedes_note` (a line identifying it as the corrected return) — required because the original cannot be edited.

**Code sets** (closed; needed so the analyst drops the right statuses and uses the right row order):

| code_set | codes (sort order) | in-scope for June close |
|---|---|---|
| `channel_code` | META, GOOG, TIKT | n/a (all three publishable) |
| `ad_group_status` | FINAL, TEST, VOIDED, PAUSED | only FINAL |
| `attribution_status` | FINAL, PENDING, CANCELLED | only FINAL |
| `return_status` | FINAL, FINAL_OVER_CAP, HOLD_MISSING_SPEND | n/a (all permitted; one per row) |

No other lookup tables are required: the register deliberately holds no ad-group, spend, workbook or message data, and no vendor catalogue is being converted here (the platform status/money vocabulary in §2 documents semantics only; it is not seeded as eligibility data).

## 7. Response Examples

**Limitation.** CampaignLimits responses (revision, channel term, routing row, code-set lists; pagination and error envelopes) have no verifiable public source shape and are simulator-local — Draft defines them. They must preserve the semantics above: `cap_amount_usd` and money fields as 2-dp USD strings or numbers consistently, `effective_to` nullable, `subject_tag` and `recipient` as opaque exact strings, `required_body_fields` ordered, and typed not-found errors that carry the covered date range instead of defaulting to the latest revision.

Verified source shapes that ground the *field semantics* the register's money/status rules rely on (lightly trimmed; not the register's own wire format):

Google Ads API v17, `CampaignBudget` (REST; int64 micros serialized as a string):
```json
{ "resourceName": "customers/1234567890/campaignBudgets/987654321",
  "amountMicros": "15000000000", "period": "CUSTOM_PERIOD",
  "explicitlyShared": false, "status": "ENABLED" }
```

Meta Marketing API v20.0, `/act_<id>/adsets?fields=id,name,status,effective_status,daily_budget,lifetime_budget,spend_cap,campaign{id,name}` (money as minor-unit strings; `"0"` = no cap):
```json
{ "data": [ { "id": "120210000000000001", "name": "SR26_Prospecting_Broad",
    "status": "PAUSED", "effective_status": "PAUSED",
    "daily_budget": "25000", "lifetime_budget": "0", "spend_cap": "0",
    "campaign": { "id": "120210000000000009", "name": "Summer Refresh 2026" } } ],
  "paging": { "cursors": { "before": "…", "after": "…" } } }
```

TikTok Marketing API v1.3, `adgroup/get/` (account-currency units; enum spellings to be re-verified before use):
```json
{ "code": 0, "message": "OK", "request_id": "20260720…",
  "data": { "list": [ { "adgroup_id": "1780000000000000001",
      "adgroup_name": "SR26_ShortVideo_Spark", "operation_status": "ADGROUP_STATUS_DISABLE",
      "budget": 6000.00, "budget_mode": "BUDGET_MODE_TOTAL",
      "campaign_id": "1780000000000000002", "campaign_name": "Summer Refresh 2026" } ],
    "page_info": { "page": 1, "total_number": 1, "total_page": 1 } } }
```

These three shapes explain why the simulator normalizes to 2-dp USD and why an absent spend value must be `null`/omitted rather than `0` (platform money fields are always numeric; absence is a missing field or a sync gap, never a zero) — but they are *not* CampaignLimits endpoints and must not be presented as such.

**Open items for Draft.** (a) exact revision/term/routing/local-register JSON, pagination and error bodies; (b) the zero-total-spend boundary rule text in r2; (c) confirming the seeded GOOG eligible spend exceeds `12000.00` and TIKT's missing value sits on an in-scope `FINAL` group so re-reading after `record_spend_entry` can complete the TIKT row.