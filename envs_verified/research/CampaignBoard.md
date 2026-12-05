## 1. Direction

**CampaignBoard** — the account manager's campaign-plan-and-report desk at Camino Media. It fills the gap left by the agency-side ad-buying ecosystem: no existing environment owns a versioned media plan (flight window, USD allocation per channel code, source-code mapping, attribution window, allowed conversion types, pinned audience snapshot) or the numbered campaign reports that aggregate a buyer's channel spend beside a tracking desk's accepted conversions.

## 2. Overview

One signed-in operator — Camino Media's account manager — works two connected workflows: (a) publish numbered, immutable **campaign plan versions** for a client campaign, each pinning an AudienceBook snapshot version and a closed mapping from tracking source codes to channel codes; and (b) issue numbered **campaign report versions** for a local calendar date that cite the plan version in effect, aggregate MediaDesk's channel spend read and ConversionDesk's accepted-conversion ledger, and keep every earlier version (including a spend-with-zero-conversions version) readable.

Source grounding: the plan's shape maps to the Google Ads API campaign/budget resources (campaign `start_date`/`end_date`, `campaign_budget.amount_micros`, `tracking_url_template`/`url_custom_parameters`, conversion-action click-through window) and its reporting to Google Ads `GoogleAdsService.SearchStream` metrics and the Meta Marketing API `insights` edge. Documentation relied on, from knowledge (no web access this run): Google Ads API reference for `Campaign`, `CampaignBudget`, `ConversionAction`, `ConversionUploadService`, `GoogleAdsService`/GAQL and the change-event resource; Google Ads API reporting-freshness/restatement notes; Meta Marketing API `Campaign` and `Insights` reference. **Two documented limits are consequential and are carried as scope exclusions:** no vendor exposes numbered, immutable *report* versions (Google Ads returns live aggregate rows that are restated for recent days; change history is a separate `change_event` log), and no single vendor owns a cross-account, cross-channel 30-day last-touch attribution rule — the three channel codes sit in three separate accounts. Both are agency policy in the shared contract, implemented locally; they are not vendor endpoints. Simulated money only; no bidding, no creative, no invoicing here.

## 3. Entities

**CampaignPlanVersion** (CampaignBoard-owned; the record the buyer and audience desks read).
- `campaign_code` — client-facing plan code, `RGO-TRAIL26`; `client_organization` = Rio Grande Outfitters. Distinct from any vendor campaign id, which MediaDesk owns per account.
- `flight_window` — `start_date` 2026-07-20, `end_date` 2026-08-16, **both inclusive**, expressed as local calendar dates in `America/Denver`. Grounded in Google Ads `campaign.start_date` / `campaign.end_date`, which are inclusive `yyyy-mm-dd` dates interpreted in the customer's `time_zone`; a campaign with `end_date` set stops serving at the end of that date.
- `allocation[]` — one line per channel code from the closed set, with `usd_amount` at 2 decimals (store integer minor units or the micros analogue; Google Ads money fields are `int64` `amount_micros`, so USD 18,000 = 18,000,000,000 micros). Whole-flight USD 18,000 split across `PAID_SEARCH`, `PAID_SOCIAL`, `LOCAL_RADIO`. **Adaptation:** Google Ads budgets are per-campaign amounts (`campaign_budget.amount_micros`, `period = DAILY`, with a limited `total_amount_micros`/`CUSTOM_PERIOD` form), not a flight lump sum apportioned across accounts; the per-channel split is an agency construct.
- `source_code_map[]` — `source_code` → `channel_code`, e.g. `TRAIL-SEARCH` → `PAID_SEARCH`, `TRAIL-SOCIAL` → `PAID_SOCIAL`, `TRAIL-RADIO` → `LOCAL_RADIO`. Grounded in Google Ads URL-tagging surfaces (`campaign.tracking_url_template`, `final_url_suffix`, `url_custom_parameters` keys); the one-code-per-channel-code binding is agency policy.
- `attribution_window_days` = 30, model = last-touch. Grounded in `ConversionAction.click_through_conversion_window_days` (0–90, default 30) and the last-click attribution model; Google Ads also defaults `view_through_conversion_window_days` to 1, which this plan does not use. **Adaptation:** one 30-day last-touch rule spanning all three channel codes is not any single vendor's setting — Meta's documented windows under unified attribution are shorter (7-day click / 1-day view).
- `allowed_conversion_type_codes` — closed set `{LEAD_SUBMIT, PURCHASE}`; each maps to a vendor conversion action in the owning account (`conversionActions/{id}`), whose `counting_type` (`ONE_PER_CLICK` / `MANY_PER_CLICK`) governs per-click counting but does **not** dedupe orders.
- `pinned_audience_snapshot` — peer-owned reference to one AudienceBook snapshot version: snapshot reference, issue date 2026-07-15, version number, and the member count plus per-channel contactable counts read at pin time. Source analogue for those counts: Google Ads `user_list.size_for_search` / `size_for_display`, Meta `custom_audiences.approximate_count_lower_bound`; numbering the snapshot is AudienceBook's, not a vendor's.
- `version_number`, `status` (draft / published / superseded / withdrawn), `issued_at` (America/Denver, UTC-06:00 in July), `reason` for supersession or withdrawal.

**CampaignReportVersion** (CampaignBoard-owned; the aggregation record).
- `report_date` — local calendar date, `2026-07-20`; `campaign_code`; `plan_version_cited`; `issued_at`; `version_number` monotonic per (campaign_code, report_date); `status`.
- `channel_lines[]` — per channel code: `account_reference` and `usd_spend` copied from MediaDesk's channel read for that date (never re-entered by the account manager), plus `accepted_lead_submit_count`, `accepted_purchase_count`, `accepted_conversion_usd`, and `voided_conversion_references[]`.
- `conversion_lines[]` — per counted conversion: ConversionDesk conversion reference, conversion type code, USD value, attributed channel code, attributed campaign code, pinned audience snapshot reference, acceptance receipt reference. No customer email or order reference is needed on the report; those stay at the matching boundary.
- Totals across channel lines: USD spend, accepted conversion count, accepted conversion USD. Zero-conversion is a legitimate stored state, not an absent field.

**Peer references mirrored read-only:** channel account read (account reference, tracking source code, day's USD spend), accepted-conversion ledger entries (accepted / duplicate / rejected receipt with channel account), and the audience snapshot read. These are facts CampaignBoard cites; it does not own or edit them.

## 4. Tools

Capabilities needed (local names, signatures and envelopes are Draft's):

**Plan side.** Read one plan version and list plan versions for a campaign code, including the currently effective version. Create/revise a draft plan with flight window, allocation lines, source-code map, attribution window, allowed type codes and pinned snapshot reference; publishing issues the next numbered immutable version and supersedes the prior one (prior stays readable). Withdraw a published version that was created in error. Refusals: allocation lines must cover exactly the closed channel set with a total of USD 18,000.00 and no negative line; `end_date` must not precede `start_date`; every source code maps to exactly one channel code in the set; allowed type codes must be a subset of the closed set; the pinned snapshot must be a snapshot version the audience desk actually issued (a pending draft or an unknown reference is refused); a draft cannot be published while its pinned snapshot is not issuable.

**Report side.** Read a report version by campaign code + report date + version number, list report versions for a date, and read the effective plan version for a date. Issue a report version for a report date: pull the channel read for each channel code in the plan and the accepted-conversion ledger for the campaign and date, compute channel lines and totals, and store a new numbered version citing the plan version. Void a report version issued for the wrong campaign or wrong report date, with a stated reason. Refusals: report date outside the cited plan version's inclusive flight window; no published plan version effective for that date; a channel code in the plan with no channel read for that date (report readiness failure — issue nothing rather than a partial report); a second issue for the same date that would reuse a version number; a request to edit an issued version instead of issuing a new one.

Deliberately out of scope: budget pacing or bidding changes, channel-account funding (MediaDesk), form authoring (LeadForms), submission of conversions (ConversionDesk), audience membership edits (AudienceBook).

## 5. State & Rules

- **Effective plan version.** For a report date, the effective plan version is the highest-numbered *published* version whose inclusive flight window covers that date and that has not been withdrawn. A report must cite that version; a later plan version does not retroactively change an already issued report.
- **Immutability and numbering.** Published plan versions and issued report versions are never edited. Every change — allocation, mapping, window, pin, spend figure, attribution — is a new numbered version with a stated reason; the superseded version remains readable. Google Ads itself mutates campaign/budget resources in place and keeps a separate `change_event` log, so this versioning is a local guarantee, not a vendor behaviour.
- **One conversion counted once.** Only ConversionDesk **accepted** receipts are counted. A `duplicate` or `rejected` receipt adds nothing; a re-submission of the same client order and type code never becomes a second report line. Google Ads grounds this at the upload layer: `ConversionUploadService.UploadClickConversions` accepts an `order_id` per conversion and returns `ConversionUploadError.DUPLICATE_ORDER_ID` for a repeat, with `partial_failure` letting successful operations return results while failed ones return per-operation errors.
- **Zero-conversion standing.** A report issued before any accepted conversion exists keeps `accepted_conversion_count = 0` and remains readable after a later refresh. Refresh is the normal path for today's date, because current-day vendor metrics are provisional and restated (Google Ads reporting freshness window), so the same report date may legitimately be reissued more than once.
- **Voided conversion.** If ConversionDesk voids an accepted conversion, the next report version for that date drops it from the counted totals and lists its reference under the channel line's voided set; the earlier version keeps showing what it counted. The report never silently deletes a line.
- **Attribution window arithmetic.** Matching and window enforcement belong to ConversionDesk; CampaignBoard only carries the plan's 30-day last-touch window and records, per counted conversion, the channel code and pinned snapshot that ConversionDesk attributed. CampaignBoard does not re-derive attribution from email or event time. Opening case timestamps: submission 08:12 MDT = 2026-07-20T14:12:00Z, purchase 08:47 MDT = 2026-07-20T14:47:00Z — same local day, well inside 30 days.
- **Audience snapshot pinning is forward-only.** An opt-out recorded after a snapshot was issued (the 17 July `PAID_SOCIAL` opt-out against the 15 July snapshot) never alters an issued report or an already published plan version. AudienceBook issues a new snapshot version; the account manager pins it on the **next** plan version; reports citing the earlier plan version keep citing the earlier snapshot. A snapshot that is later withdrawn makes the plan version citing it non-current for future reports, requiring a new plan version — not a rewrite.
- **Correction coverage (all paths end in a new version or a void, never an edit).** Wrong report date or wrong campaign on an issued report → void with reason. Wrong plan version cited → void plus reissue citing the correct effective version. Mis-keyed spend → reissue after MediaDesk corrects its channel read, citing the corrected read. Wrong channel attribution on a counted conversion → reissue after ConversionDesk corrects attribution. Mis-keyed allocation or mapping in a plan version → new plan version with reason. Plan version created for the wrong client campaign → withdraw if no issued report cites it; otherwise it stays readable as a superseded citation.
- **Caller assertions cannot override predecessors.** A report issue request that names a channel spend figure differing from the MediaDesk read, or a conversion not present as accepted in the ledger, is refused; the operator must obtain the corrected predecessor read first.
- **Time and units.** All stored instants are America/Denver with the -06:00 July offset; all money is USD with 2 decimals (integer minor units internally), matching `currency_code = USD` on each channel account. Flight dates are dates, not instants.
- **Unknowns left to Draft:** whether a withdrawn plan version can be reinstated, whether a report version may be voided when a later version already exists for the same date (I recommend yes, with the highest non-voided version standing as current), and whether per-channel daily caps are part of the allocation line.

## 6. Reference Data

| Table | Entries (representative) | Needed by |
|---|---|---|
| Channel codes (closed, shared contract) | `PAID_SEARCH`, `PAID_SOCIAL`, `LOCAL_RADIO` | plan allocation lines, source-code map, report channel lines; the report must cover exactly these three |
| Conversion type codes (closed, shared contract) | `LEAD_SUBMIT`, `PURCHASE` | plan's `allowed_conversion_type_codes`; report counts per type |
| Source codes → channel codes | `TRAIL-SEARCH`→`PAID_SEARCH`; `TRAIL-SOCIAL`→`PAID_SOCIAL`; `TRAIL-RADIO`→`LOCAL_RADIO` | plan map; a conversion whose source code is not in the map cannot be attributed |
| Client | Rio Grande Outfitters, Santa Fe, New Mexico | plan header, report header |
| Campaign | `RGO-TRAIL26`, flight 2026-07-20…2026-08-16, USD 18,000.00 total, 30-day last-touch | plan and report keys |
| Time / money policy | `America/Denver` (MDT, UTC-06:00 in July), `USD` | all instants and amounts |
| Agency hours | 08:30–17:30 local; opening instant 2026-07-20T15:00:00Z = 09:00 local | issuance timestamps |

Mutable peer-owned records (audience snapshot versions, channel account reads, accepted-conversion ledger) arrive through their owning desks' normal paths; the seed references above are not a closed eligibility catalogue, and CampaignBoard must accept any snapshot version or receipt that AudienceBook / MediaDesk / ConversionDesk legitimately issued later. `LOCAL_RADIO` has no first-party ad-platform analogue; it is a shared-contract channel code carried through the same plan and report lines (the "other channel" case).

## 7. Response Examples

Documented source shapes only; local report/plan JSON, pagination and error envelopes are Draft's.

**(a) Google Ads API — campaign + budget, `GoogleAdsService.SearchStream` (v18-era field names).** Money and count fields are 64-bit ints serialized as strings; `conversions` is a double and may be fractional; dates are `yyyy-mm-dd` in the account time zone.
```json
{
  "results": [{
    "campaign": {
      "resourceName": "customers/1234567890/campaigns/111222333",
      "id": "111222333",
      "name": "Trail Days 2026 - Search",
      "status": "ENABLED",
      "advertisingChannelType": "SEARCH",
      "startDate": "2026-07-20",
      "endDate": "2026-08-16",
      "campaignBudget": "customers/1234567890/campaignBudgets/987654321",
      "trackingUrlTemplate": "https://riograndeoutfitters.example/?utm_source=google&utm_campaign=RGO-TRAIL26&utm_content={creative}",
      "urlCustomParameters": [{ "key": "src", "value": "TRAIL-SEARCH" }]
    },
    "campaignBudget": { "resourceName": "customers/1234567890/campaignBudgets/987654321", "amountMicros": "1500000000", "deliveryMethod": "STANDARD", "period": "DAILY", "explicitlyShared": false },
    "metrics": { "costMicros": "182450000", "conversions": 0.0, "conversionsValue": 0.0, "clicks": "37", "impressions": "1204" },
    "segments": { "date": "2026-07-20" }
  }],
  "fieldMask": "campaign.resource_name,campaign.start_date,campaign.end_date,campaignBudget.amount_micros,metrics.cost_micros,metrics.conversions,segments.date",
  "requestId": "..."
}
```
Queries are per customer; an MCC needs one request per child account, which is why the three-channel report is assembled locally. Current-day rows are restated within the documented freshness window.

**(b) Google Ads API — `ConversionUploadService.UploadClickConversions`, accepted.**
```json
{ "customerId": "1234567890",
  "conversions": [{
    "gclid": "EAIaIQobChMI...",
    "conversionAction": "customers/1234567890/conversionActions/555",
    "conversionDateTime": "2026-07-20 08:47:00-06:00",
    "conversionValue": 214.60,
    "currencyCode": "USD",
    "orderId": "RGO-ORD-10042",
    "consent": { "adUserData": "GRANTED", "adPersonalization": "GRANTED" }
  }],
  "partialFailure": true }
```
```json
{ "results": [{ "gclid": "EAIaIQobChMI...", "conversionAction": "customers/1234567890/conversionActions/555", "conversionDateTime": "2026-07-20 08:47:00-06:00" }],
  "partialFailureError": null }
```

**(c) Google Ads API — duplicate order id under `partialFailure`.** The failed operation has **no** entry in `results`; successful ones still do.
```json
{ "partialFailureError": {
    "code": 3,
    "message": "Partial failure errors: The order ID has already been used.",
    "details": [{
      "@type": "type.googleapis.com/google.ads.googleads.v18.errors.GoogleAdsFailure",
      "errors": [{
        "errorCode": { "conversionUploadError": "DUPLICATE_ORDER_ID" },
        "message": "The order ID in the request has already been used in a previous conversion upload.",
        "location": { "fieldPathElements": [{ "fieldName": "conversions", "index": 0 }] }
      }]
    }] } }
```
(`validateOnly: true` on the request gives a dry run without recording; the exact enum name should be re-confirmed against the current `ConversionUploadError` reference before Code hard-codes it.)

**(d) Meta Marketing API — `/{campaign-id}/insights` for the social channel (the shape MediaDesk reads; CampaignBoard only cites the buyer's figure).** `spend` is a **string** in the account currency; budgets are minor units (`daily_budget: "150000"` = USD 1,500.00); action values are strings.
```json
{ "data": [{
    "campaign_name": "Trail Days 2026 - Social",
    "spend": "182.45",
    "date_start": "2026-07-20",
    "date_stop": "2026-07-20",
    "actions": [{ "action_type": "offsite_conversion.fb_pixel_purchase", "value": "1" }],
    "action_values": [{ "action_type": "offsite_conversion.fb_pixel_purchase", "value": "214.60" }]
  }],
  "paging": { "cursors": { "before": "...", "after": "..." } } }
```

**Unverified / left to Draft:** whether Google Ads `total_amount_micros` with `period = CUSTOM_PERIOD` is available for the campaign types implied here (I believe it is restricted, so treat the flight lump sum as agency-local); the precise current `ConversionUploadError` enum spelling for duplicates; and every local plan/report/list/error JSON shape.