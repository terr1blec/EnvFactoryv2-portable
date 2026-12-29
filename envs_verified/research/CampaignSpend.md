1. **Direction**
CampaignSpend is the ad-group spend ledger for Fieldnote Media's June 2026 close of Wren & Loom: it holds every ad group in the `WL-01` / `CMP-SR26` scope with a stable key, a registered channel code, one of four lifecycle statuses, and dated spend entries in which an absent spend value is never the same thing as `0.00`. It fills the ledger gap in CampaignLedger (no member currently owns ad-group spend provenance, correction history or the absent-vs-zero distinction that later forces a channel hold).

2. **Overview**
The operator is Fieldnote Media's media operations analyst. Two connected workflows run here: (a) **scoping** — list the June 2026 ad groups for `WL-01` / `CMP-SR26`, see that `TEST`, `VOIDED` and `PAUSED` rows and an identically named other-client row exist beside eligible `FINAL` rows, and confirm that only the stable `ad_group_key` can be joined downstream; (b) **posting/correcting spend** — append a spend value (or a corrected value with a reason) to one ad group so its effective June spend becomes present, most importantly the TikTok group whose spend is genuinely absent, which is what lets CampaignGrid's `HOLD_MISSING_SPEND` row later become publishable.

Source basis: the ledger models the ad-group/ad-set reporting objects of three real platforms that Fieldnote's agency actually buys on — the **Google Ads API** (v17/v18) `ad_group` resource and `metrics.cost_micros`, the **Meta Marketing API** (Graph API v21.0) Ad Set object and Insights `spend`, and the **TikTok Business (Marketing) API v1.3** Report `AUCTION_ADGROUP` level and Ad Group `operation_status`. No public API of an agency-side consolidated ledger exists, so this member's own record model, statuses, keys and write operations are a **simulator adaptation**, not a vendor endpoint; each adaptation is labelled below. Scope exclusions: no campaign creation, no bidding/budget editing, no creative or audience data, no platform auth, no cross-client portfolio reporting, no attribution revenue (CampaignGrid owns that).

3. **Entities**

**AdGroup** (one reporting row per platform ad group within a client/campaign scope; agency-owned projection, adapted)
- `ad_group_key` — stable agency key, format such as `AG-2606-101`; the **only** join key downstream (CampaignSpend → CampaignGrid, and CampaignGrid → CampaignMail figures). Never join on display name.
- `display_name` — the platform ad-group/ad-set name. Verified platform behaviour that makes this unsafe as a key: Meta ad set names carry no uniqueness constraint (Ad Set reference, Graph API v21.0), TikTok ad group names carry no uniqueness constraint (Ad Group `adgroup/get/`), and Google Ads enforces ad-group-name uniqueness **only within a campaign** (AdGroup resource docs), never across customers. Because Fieldnote's ledger spans multiple client codes in one table, an identical display name can appear under another client — a real consequence of the agency-side consolidation, not of one platform account.
- `client_code` (e.g. `WL-01`; decoy rows carry a different client code) and `client_name`.
- `campaign_code` (`CMP-SR26`) and `campaign_name` ("Summer Refresh 2026").
- `platform_ref` — the source identifier per channel: Google `customers/{customer_id}/adGroups/{ad_group_id}`, Meta `adset_id` (numeric string), TikTok `adgroup_id` (numeric string). Adapted: platform IDs differ in granularity/naming, so the ledger normalizes to `ad_group_key` plus this reference.
- `channel_code` — one of `META`, `GOOG`, `TIKT` (the shared closed set; validated against the CampaignLimits register — CampaignSpend does not own or extend this catalogue).
- `status` — one of `FINAL`, `TEST`, `VOIDED`, `PAUSED` (shared closed set, fixed). Adaptation mapping from verified platform vocabularies, to be applied only by the ledger/seed, not re-derived downstream: Google Ads `ad_group.status` = `ENABLED | PAUSED | REMOVED | UNKNOWN`; Meta Ad Set `effective_status` includes `ACTIVE | PAUSED | DELETED | ARCHIVED | CAMPAIGN_PAUSED | IN_PROCESS | WITH_ISSUES` with `configured_status` = `ACTIVE | PAUSED | DELETED | ARCHIVED`; TikTok Ad Group `operation_status` = `ENABLE | DISABLE | DELETE` plus a delivery sub-status (`secondary_status`, e.g. `ADGROUP_STATUS_DELIVERY_OK`, `ADGROUP_STATUS_DISABLE`, `ADGROUP_STATUS_DELETE`, audit states). Simulator mapping: `FINAL` = a settled, delivered, in-scope reporting row (agency close decision, not a platform status); `PAUSED` = paused/live-but-stopped; `VOIDED` = removed/deleted/archived on the platform; `TEST` = an internal test ad group. The exact platform→ledger matrix is a local choice; keep the four codes exhaustive.
- `spend_usd` — the **effective** June 2026 spend, nullable. `null` means *absent* (not reported by the platform sync); `"0.00"` is a real, valid value. Amounts are USD with two decimals, carried as strings to match platform money typing; the shared facts fix USD as the only currency, so no FX step is needed.
- `spend_state` — derived, one of `PRESENT`, `ZERO`, `ABSENT` (adaptation added so absence is first-class; the downstream rule that absent spend blocks the channel ratio lives in CampaignLimits and is not restated here).
- `spend_entry_count`, `version` (increments on every appended entry), `last_updated_at`, and optionally `first_delivery_date` / `last_delivery_date` within the window.

**SpendEntry** (append-only; the "history" of the ledger)
- `entry_id`, `ad_group_key`, `effective_date` (the reporting date the spend belongs to, America/New_York, inside the open June 2026 period 2026-06-01…2026-06-30 inclusive), `spend_usd` (USD, two decimals, ≥ 0.00), `value_state` (`PRESENT | ZERO` for operator entries), `source` (`PLATFORM_SYNC | OPERATOR_CORRECTION`), `reason_code` (required for `OPERATOR_CORRECTION`), `note` (free text, optional but strongly suggested for the TikTok sync-gap case), `supersedes_entry_id` (null on first posting), `posted_at` (UTC), and the `posted_by` operator label. Entries are never updated or deleted; the effective value is the latest entry for the key.
- Annual/period granularity alternative (one June entry per ad group instead of daily rows) is acceptable if Draft prefers; the invariant is the same — append-only, latest-wins, original always readable.

**StatusChange / SyncEvent** (optional, small): `ad_group_key`, `from_status`, `to_status`, `occurred_at`, `detail` — lets the operator see that a row was paused or voided and that an absent spend value is a sync gap rather than an unmade decision (the brief's "visible with its reason in the ad-group history"). Grounded in real platform lifecycle vocabularies above; local shape is Draft's.

4. **Tools**

Capabilities (local names, argument names and envelopes are Draft's choice; documented platform endpoints are named for provenance only — this member exposes no vendor endpoint):

- **List in-scope ad groups.** Inputs: `client_code`, `campaign_code`, inclusive `start_date`/`end_date` (reporting dates in America/New_York). Returns every ad group in that scope and window with key, display name, client/campaign, `channel_code`, `status`, `spend_state`, `spend_usd` (nullable), `version`, `last_updated_at`. **Never pre-filters by eligibility**: `TEST`, `VOIDED`, `PAUSED` rows appear with their status, because the analyst's job is to drop them per policy, not to be handed a filtered total. A status filter parameter is acceptable but must be opt-in so the mixed state stays observable. Provenance: Google Ads `ad_group` search with `segments.date` and `metrics.cost_micros`; Meta Insights at `level=adset` with `time_range`; TikTok Report `data_level=AUCTION_ADGROUP` with `dimensions=["adgroup_id"]`.
- **Search ad groups by display name.** Input: name fragment (case-insensitive substring), optional client/campaign narrowing. Returns matches across **all** clients and campaigns with their keys, client codes and statuses. This is the discovery path that proves a repeated display name belongs to another client, so the capability is required even though a plain list exists.
- **Get one ad group by key.** Input: `ad_group_key`. Returns the full record plus current entries, so the operator can verify spend presence (including `ABSENT`) before computing a group total or after posting a correction.
- **List spend entries for one key** (history read). Input: `ad_group_key`, optional date range. Returns all entries newest-first with `source`, `reason_code`, `note`, `effective_date`, `posted_at`, `supersedes_entry_id`. This is the independent readback that a correction landed on the intended ad group and with the intended value.
- **Record a spend entry** (append a value or a correction). Inputs: `ad_group_key`, `effective_date`, `spend_usd` (string, two decimals, non-negative), `reason_code` (required when the key already has an effective value for that date, i.e. it is a correction; optional/`PLATFORM_SYNC_GAP`-style for first posting of an absent value), `note`, optional `expected_current_spend` guard. Effects: appends one entry, sets `supersedes_entry_id` to the currently effective entry (if any), makes the new value effective, increments `version`, records `posted_at` and the operator, and returns the new entry plus the previous effective value. **Invariants:** it does not change `status`, does not promote a `TEST`/`VOIDED`/`PAUSED` row, does not aggregate, and does not "fix" what was typed — the value is stored exactly as submitted (no rounding, snapping or autocorrection beyond format validation). Refusals: unknown `ad_group_key`; malformed or negative amount; missing `reason_code` on a correction; `effective_date` outside the open June 2026 period; more than two decimals. Anything else — including a correction aimed at the wrong but *existing* key (e.g. the other-client decoy), a wrong-but-valid June date, or a correction to a `TEST` row — is accepted and persisted, because the failure must be detectable by readback, not by the write status.
- **Reference read of the status/reason vocabularies** (optional, one small getter): returns the four ad-group statuses and the ledger's correction `reason_code` list so the operator does not guess. Do not add a channel-total or group-export tool: grouping spend and revenue on group totals is deliberately the analyst's work in CampaignGrid, and a totals endpoint would be a one-call substitute for it.

5. **State & Rules**

- **Scope and eligibility.** Spend inputs are ad groups in client `WL-01`, campaign `CMP-SR26`, reporting dates 2026-06-01…2026-06-30 (inclusive, America/New_York, matching the platform accounts' reporting timezone convention: Google Ads `segments.date` in customer timezone, Meta `time_range` in ad-account timezone, TikTok report timezone). Only `status = FINAL` rows may count toward a channel group total; `TEST`, `VOIDED`, `PAUSED` and other-client rows must never enter one. The status filter itself is CampaignLimits' policy; the ledger's obligation is to expose status truthfully and never to present a pre-cleaned total.
- **Grouping key.** `channel_code` is the grouping dimension. Display-name matching is never valid; the same display name may exist under another client code.
- **Zero vs missing.** `0.00` is a real spend value and stays in a group total. An absent spend value is represented as null/`ABSENT`, never coerced to `0.00`, because a zero would silently publish a wrong ratio; the consequence (channel ratio blank, `HOLD_MISSING_SPEND`, revenue still recorded) is fixed by CampaignLimits and the shared workflow, not re-implemented here. Real-platform grounding for the distinction: the three platforms do not agree on how no-delivery is expressed — Meta Insights can simply omit a metric (or return it as an empty/zero string) rather than return an explicit zero, Google Ads reports `metrics.cost_micros` as an int64 that is `"0"` when nothing was billed, TikTok returns `spend` as a decimal string — so the agency ledger must model "reported zero" separately from "not reported". *(Marked uncertain: exact omission behaviour varies by version, field set and date range; the simulator should not claim a specific platform rule, only keep the two states distinct.)*
- **Units and conversion.** Google `cost_micros` → USD divides by 1,000,000; Meta `amount_spent` / Insights money is in cents of the account currency (divide by 100); TikTok `spend` is already a currency-unit decimal string. The ledger stores normalized USD strings with exactly two decimals.
- **Corrections.** The ledger is append-only: no in-place edits, no deletes, no silent overwrite. Every correction carries a required `reason_code` and supersedes the previously effective entry; the original stays readable in the history. Effective June spend for a key = latest entry. Suggested closed `reason_code` set (simulator-local, grounded in real ad-platform restatement practice — retroactive billing adjustments, invalid-traffic credits, late/incomplete reporting sync): `PLATFORM_SYNC_GAP`, `PLATFORM_RESTATEMENT`, `INVOICE_RECONCILIATION`, `DATA_ENTRY_ERROR`, `DUPLICATE_REMOVAL`. Keep it small and exhaustive for the opening state. An entry may set `PRESENT` or `ZERO` only; `ABSENT` is an initial sync state that a posting resolves — a posted value is never re-absented (local choice, stated so Draft does not have to guess).
- **Correction coverage (mistaken inputs).** A wrong-but-existing key (the other-client decoy, another ad group in the same channel), a mistyped but valid June date, or a value typed into an out-of-scope `TEST`/`VOIDED` row all produce a successful append. Recovery is always another appended entry that supersedes the wrong one (for a wrong date, the superseded entry remains in history as evidence) plus re-reading the group's entries and the ledger list. Because entries are immutable, the workflow never needs to "dispatch" a known-wrong original; the wrong entry is retired by supersession rather than edited.
- **Versioning and staleness.** Every append bumps `version` and `last_updated_at`. Totals already typed into CampaignGrid or sent through CampaignMail are not retroactively changed by a ledger correction; the analyst must re-read the ad group, recompute, rewrite the summary row and send a corrected return. The earlier hold note and the earlier workbook row version remain readable as superseded history.
- **Time.** Opening is 2026-07-20T14:00:00Z (10:00 EDT); no seeded entry may be posted after that instant, and all June platform entries are already in the past. `posted_at` is UTC; reporting/`effective_date` values are America/New_York business dates. `effective_date` must fall inside the open June 2026 period; a date outside it is refused (input constraint), while a valid June date that is simply wrong is accepted and correctable.
- **Caller assertions.** A posting cannot assert status, channel code or client/campaign; those come from the ledger record. The ledger is the authority for spend and status, CampaignLimits for eligibility/channel catalog/routing, CampaignGrid for attribution revenue and the summary block, CampaignMail for sent correspondence.
- **Independent verification.** Observable here: the in-scope ad-group list with statuses and spend states, name-search collisions, the per-key entry history, and the effective value after a posting. Proof of business correctness = re-reading the target key's entries and the unchanged status/client/channel of every row that should not have been touched (decoys, `TEST`/`VOIDED`/`PAUSED` rows, unaffected channels) — not the write's success status.
- **Known gap for Draft:** campaign-level budget caps and the routing/return rules are CampaignLimits' facts and are not modelled here; seed spend values must be chosen together with those caps so that one publishable channel stays under its cap and another exceeds it, and so the TikTok absent-spend group is the only blocker.

6. **Reference Data**

- **`channel_code`** (closed, owned by CampaignLimits, mirrored for validation only): `META` (paid social), `GOOG` (paid search), `TIKT` (short video). Needed to label each ad group and to keep grouping on the register's channel, not on names.
- **Ad-group `status`** (closed, shared): `FINAL`, `TEST`, `VOIDED`, `PAUSED`. Needed for the eligibility drop step.
- **`spend_state`** (derived): `PRESENT`, `ZERO`, `ABSENT`. Needed to keep 0.00 spend counting and absent spend blocking.
- **Correction `reason_code`**: the five values listed in §5.
- **Prerequisite ad-group records** (illustrative shapes only; Draft/Code fix the actual numbers so the cross-member case holds; do not treat these as prescribed opening data): roughly 9–10 rows in scope, of which ~5–6 are `FINAL` across the three channels, including one `FINAL` META group with `spend_usd = "0.00"` and one `FINAL` TIKT group with `spend_usd = null` / `ABSENT` (sync gap, reason visible in its history); plus at least one `TEST`, one `VOIDED` and one `PAUSED` row in the same client/campaign; plus one decoy row under a different client code (e.g. `HP-02`, Harbor & Pine — fictional) carrying the identical display name of an eligible `WL-01` group with its own distinct `ad_group_key`. Keys follow `AG-2606-1xx`; no key is reused for two rows.
- **Not needed here:** attribution revenue rows, workbook cell addresses, cap figures, recipient addresses and subject tags — all owned by other members.

7. **Response Examples**

Documented source shapes the ledger's fields normalize from (these are **source** shapes, not this member's wire format):

Google Ads API, `GoogleAdsService.SearchStream` result (v17/v18, JSON REST form) — `metrics.cost_micros` is an int64 string in micros, `adGroup.status` is the platform enum:
```json
{
  "results": [
    {
      "adGroup": {
        "resourceName": "customers/1234567890/adGroups/9876543210",
        "id": "9876543210",
        "name": "SR26_Search_Brand_Exact",
        "status": "ENABLED",
        "campaign": "customers/1234567890/campaigns/1111111111",
        "type": "SEARCH_STANDARD"
      },
      "campaign": { "id": "1111111111", "name": "Summer Refresh 2026" },
      "metrics": { "costMicros": "1843250000", "impressions": "23456", "clicks": "1234" },
      "segments": { "date": "2026-06-30" }
    }
  ],
  "fieldMask": "adGroup.resourceName,adGroup.id,adGroup.name,adGroup.status,campaign.id,campaign.name,metrics.costMicros,segments.date"
}
```
(Note the field-mask requirement and the micros unit; `customer.currency_code` supplies the currency — USD here.)

Meta Marketing API v21.0, `GET /v21.0/act_<id>/insights?level=adset&time_range=...` — money fields are strings in account currency; `paging.cursors` present:
```json
{
  "data": [
    {
      "adset_id": "23851234567890123",
      "adset_name": "SR26_Social_Prospecting_Broad",
      "campaign_id": "23851999999990123",
      "campaign_name": "Summer Refresh 2026",
      "spend": "1843.25",
      "impressions": "152340",
      "date_start": "2026-06-01",
      "date_stop": "2026-06-30"
    }
  ],
  "paging": { "cursors": { "before": "MAZDZD", "after": "MjQZD" }, "next": "https://graph.facebook.com/v21.0/act_1234567890/insights?..." }
}
```
(Ad Set objects also expose `configured_status` and `effective_status`; the ad-account `timezone_name` governs the reporting day.)

TikTok Business API v1.3, `GET /open_api/v1.3/report/integrated/get/` with `data_level=AUCTION_ADGROUP`, `dimensions=["adgroup_id"]`, `metrics=["spend","impressions"]`:
```json
{
  "code": 0,
  "message": "OK",
  "request_id": "20260720000000000000000000000001",
  "data": {
    "list": [
      {
        "dimensions": { "adgroup_id": "1790000000000000001" },
        "metrics": { "spend": "966.40", "impressions": "88410" }
      }
    ],
    "page_info": { "page": 1, "page_size": 10, "total_number": 1, "total_page": 1 }
  }
}
```
**Limitation:** no public specification exists for an agency-side consolidated spend ledger with `ad_group_key`, `FINAL/TEST/VOIDED/PAUSED` and append-only correction entries; those are simulator adaptations. Local list/detail/entry/pagination/error JSON and any HTTP-style status envelopes are therefore left to Draft, with the established business content (key, channel code, status, nullable spend with its zero/absent distinction, reason-coded immutable entries, version) preserved per §3–§5. The TikTok Ad Group `adgroup/get/` response (using `operation_status` / `secondary_status`) is the provenance for status mapping and is not reproduced here.