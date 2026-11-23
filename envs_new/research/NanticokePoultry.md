## 1. Direction

**NanticokePoultry** — the live-production manager console of an integrated broiler company's Nanticoke Complex (NTK-04) on Delaware's Delmarva Peninsula, covering the fall 2026 flock cycle: chick placements, ration orders, live-haul release gated on received flock-status and feed-withdrawal evidence, and grower settlement. It completes every workflow inside its own state (flock program, own wire-out records, verbatim received peer wires, and its own reference rows), with no other console, live service or credential.

## 2. Overview

The operator is Nanticoke Poultry's live-production manager. Two connected workflows dominate: (a) **place and feed a flock** — issue a versioned chick placement to contract grower Willow Bend Farm (GROWER-0142, HOUSE-1…HOUSE-4) and versioned ration orders to Broad Creek Feed Mill (MILL-DE-04), then read the mill's weekly feed-delivery report and the grower's weekly flock-status report; and (b) **release, verify and settle** — issue a versioned live-haul request to Delmarva Live Haul only when the received current status report is `ON_TARGET`/`READY` and the received current feed report shows withdrawal clearance null or on/before the requested catch date, pin both basis versions, then import the hauler's delivery confirmation and the plant's processing result and issue the grower's versioned settlement statement.

**Source basis and limitation.** There is no vendor API for an integrator live-production console; no public specification, OpenAPI document or SDK describes placement, feed-order, live-haul or settlement records. This is therefore a **business-grounded simulator**, with the delivered-record shapes fixed by the supplied shared contract, and the regulatory/industry semantics grounded as follows:

- **Poultry slaughter inspection (USDA FSIS, 9 CFR Part 381)** — post-mortem inspection and disposition subpart, ante-mortem requirements, condemnation of adulterated carcasses, and FSIS Directive 6100.3 for ante-mortem/post-mortem procedures, DOA handling and forms. These govern the *plant and inspection desk* members; NanticokePoultry consumes their output only as pinned `processing_result` evidence.
- **Feed-medication withdrawal** — FDA-approved Type A medicated article conditions of use (21 CFR 558.450; oxytetracycline FOI summary) set the withdrawal days the integrator must carry on feed orders and feed evidence.
- **Contract-grower economics** — USDA ERS description of integrator/grower division of responsibility and "tournament" fee setting (base fee per live pound plus premium/deduction), plus the Delmarva Chicken Association's description of the Peninsula's grower/integrator split.
- **Pre-slaughter feed withdrawal** — 8–12 hours spanning catching, transport and lairage (USDA FSIS *Guideline for Controlling Campylobacter in Raw Poultry*; Virginia Tech Extension APSC-209). This is **distinct** from the label withdrawal period carried in the wire's `withdrawal_days`.

**Scope and exclusions.** In scope: flock program records, placement versions, feed-order versions, received weekly feed and flock-status reports, received delivery confirmations and processing results, live-haul release versions, settlement versions, and NanticokeComplex reference rows. Out of scope: the hatchery (internal to the integrator and not a member, so no chick-order or chick-shipment wire exists); the grower's own mortality/sample-weighing, bin and litter records; mill ticketing; catching and hauling custody; kill lots, inspection dispositions and product; grower acceptance of settlement.

## 3. Entities

Record shapes are fixed by the supplied contract; types, units and nullability below are the consequential parts. Internal row IDs, status catalogs beyond the fixed enums, and state layout are left to Draft.

### 3.1 Placement order (`placement_order`) — outbound to WillowBendFarm
Purpose: the integrator's authorization to place a defined chick population in named houses of one grower for one grow-out. Ownership: NanticokePoultry authors and versions it; the grower holds the received copy and passes custody of chicks when it records the placement (shared facts).

- `placement_id` string (business key, stable across versions); `placement_version` integer ≥ 1; `status` ∈ {`ISSUED`,`CORRECTED`,`WITHDRAWN`}; `supersedes_version` integer|null (null on v1); `withdrawal_reason` string|null (null unless `WITHDRAWN`).
- `flock_id`, `grower_id` strings; `house_ids` non-empty array of house identifiers belonging to that grower (opening: `["HOUSE-1","HOUSE-2"]`).
- `placement_date` **date** (chick delivery day; America/New_York calendar day), `bird_count` integer head (46,800), `breed_code` (`ROSS-708`, an Aviagen breed), `sex` ∈ {`MALE`,`FEMALE`,`MIXED`}, `hatch_date` date, `target_age_days` integer (49), `target_live_weight_lb` decimal lb (6.80), `issued_at` date-time instant.

The integrator, not the grower, determines the marketing age and weight at which birds are caught — integrators are responsible for chick placement, feed provision and live hauling, with "weights and age to be determined by the integrators" ([Goodwin et al., *J. Appl. Poult. Res.* 14:106](https://doi.org/10.1093/japr/14.1.106)). The Delmarva split is the same: growers own houses and equipment and provide daily care, while the company supplies chicks, feed, bedding, propane, health care and technical assistance ([Delmarva Chicken Association](https://www.DCachicken.com/)). A placement never carries feed, medication, catch or price terms.

### 3.2 Flock program record (local)
The console's own join of one grow-out: `flock_id` (e.g. `FLK-2026-0142`), complex `NTK-04`, `grower_id`, current `house_ids`, `breed_code`, `sex`, `hatch_date`, `placement_date`, and the current placement's `target_age_days`/`target_live_weight_lb`. It is not a wire record and carries no peer-asserted fields beyond what the current placement states; received reports and results are linked to it by `flock_id`, never merged into it. A flock exists once its first placement version is issued.

### 3.3 Feed order (`feed_order`) — outbound to BroadCreekFeedMill
Purpose: order a ration quantity, delivery window, medication status and delivery instruction for one flock. Ownership: NanticokePoultry.

- `order_id`; `order_version`; `status` ∈ {`ISSUED`,`CORRECTED`,`CANCELLED`}; `supersedes_version`|null; `flock_id`; `grower_id`; `ration_code` (from the ration catalog, e.g. `STARTER-2`, `GROWER-1`, `GROWER-2-MED`); `quantity_tons` decimal US short tons (12.50, 18.50, 22.0); `delivery_window_start`/`delivery_window_end` **dates** in America/New_York (inclusive; a same-day window is legal, as in opening order FDO-2026-0501); `medication_code` string|null; `withdrawal_days` integer ≥ 0; `delivery_instruction` free text; `issued_at` instant.
- **`medication_code` null ⇒ `withdrawal_days` = 0** (shared facts). When medicated, `withdrawal_days` must be the label withdrawal period for that drug and indication, e.g. **5 days** for oxytetracycline in chickens under 21 CFR 558.450 ([eCFR 558.450](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-E/part-558/subpart-B/section-558.450); the FDA FOI summary for [Oxytetracycline Type A Medicated Article](https://www.fda.gov/AnimalVeterinary/Products/ApprovedAnimalDrugProducts/FOIADrugSummaries/ucm049492.htm) shows indication-specific warnings, including a zero-day withdrawal at 400 g/t with a 3-day withdrawal when fed in low-calcium feeds).

### 3.4 Received feed delivery report (`feed_delivery_report`) — inbound from BroadCreekFeedMill
The mill's weekly evidence of feed delivered to one flock. Held verbatim as a received wire version.

- `report_id`; `report_version`; `status` ∈ {`FINAL`,`CORRECTED`,`VOID`}; `supersedes_version`|null; `flock_id`; `grower_id`; `week_ending_date` **date**; `delivery_count` integer; `week_tons`; `cumulative_tons_to_date`; `latest_medication_code`|null; `latest_withdrawal_clear_date` **date**|null; `issued_at`.
- `latest_medication_code` and `latest_withdrawal_clear_date` reflect the most recent **medicated** delivery to date and are **both null when no medicated feed has been delivered** (shared facts). In the supplied future example the clear date is the delivery date plus withdrawal days (`2026-10-01` + 5 = `2026-10-06`).

### 3.5 Received flock status report (`flock_status_report`) — inbound from WillowBendFarm
The grower's weekly production evidence. Held verbatim.

- `report_id`; `report_version`; `status` ∈ {`FINAL`,`CORRECTED`,`VOID`}; `supersedes_version`|null; `flock_id`; `grower_id`; `week_ending_date`; `age_days` integer; `placed_bird_count`; `mortality_to_date`; `live_bird_count`; `average_sample_weight_lb`; `feed_consumed_tons_to_date`; `feed_in_bin_tons`; `last_medicated_feed_date` **date**|null; `litter_condition_code` ∈ {`DRY`,`WET`}; `readiness` ∈ {`NOT_READY`,`ON_TARGET`,`READY`}; `projected_live_weight_lb`; `reported_at` instant.
- `last_medicated_feed_date` is null before any medicated feed. `readiness` is the grower's weight-and-health assessment only and **never asserts feed-withdrawal clearance**; the escalation rule is documented: `NOT_READY` when projected weight is more than 0.25 lb below the placement target *or* there is a health hold, `ON_TARGET` within 0.25 lb, `READY` at or above target with no health hold (shared facts; a simulator-local band, not a regulatory threshold).
- Derived convention: ages reconcile with days since `placement_date`, not `hatch_date` (future example: `age_days` 40 at week ending 2026-10-11 against placement 2026-09-01).

### 3.6 Live-haul request (`live_haul_request`) — outbound to DelmarvaLiveHaul
Purpose: the integrator's release of a bird population to the hauler for one catch date, at one establishment, carrying the withdrawal evidence the release rests on. This is the console's gating record.

- `request_id`; `request_version`; `status` ∈ {`OPEN`,`CANCELLED`}; `supersedes_version`|null; `flock_id`; `grower_id`; `house_ids`; `plant_establishment` (`P-0142`); `requested_catch_date` **date**; `catch_window_start`/`catch_window_end` date-time instants (future example 2026-10-19T08:00:00Z–14:00:00Z, i.e. 04:00–10:00 America/New_York — early-morning catching); `bird_count` integer head; `projected_live_weight_lb` decimal lb; `withdrawal_clear_date` **date**|null; `basis_status_report_id`/`basis_status_report_version`; `basis_feed_report_id`/`basis_feed_report_version`; `trailer_type`; `issued_at`.

### 3.7 Received delivery confirmation (`delivery_confirmation`) — inbound from DelmarvaLiveHaul
Catching and plant-scale receipt evidence. Held verbatim; it is the integrator's only evidence that pickup occurred.

- `confirmation_id`; `confirmation_version`; `status` ∈ {`DELIVERED`,`CORRECTED`,`VOID`}; `supersedes_version`|null; `replaces_confirmation_id`|null; `void_reason`|null; `request_id`/`request_version` (the authorizing request version pinned at pickup); `flock_id`; `grower_id`; `plant_establishment`; `catch_date`; `birds_loaded`; `birds_delivered`; `doa_count`; `live_weight_lb`; `scale_ticket_number`; `trailer_id`; `seal_number`; `arrived_at`; `issued_at`.
- **`doa_count` must equal `birds_loaded` − `birds_delivered`**; `live_weight_lb` is the plant's certified-scale reading at arrival, not the integrator's projection. This mirrors FSIS reporting practice: birds dead on arrival are identified, counted and weighed, and reported on the Poultry Condemnation Certificate (FSIS Form 9061-2), with DOA weight provided by the establishment on FSIS Form 6510-7, Poultry Lot Information ([FSIS Directive 6100.3, Rev. 2](https://www.fsis.usda.gov/policy/fsis-directives/6100.3); the form split is described in FSIS Poultry Disposition Reporting notice coverage — secondary source, flagged).

### 3.8 Received processing result (`processing_result`) — inbound from BroadkillProcessing
The plant's kill-lot outcome and the settlement's performance basis.

- `result_id`; `result_version`; `status` ∈ {`FINAL`,`CORRECTED`,`VOID`}; `supersedes_version`|null; `lot_id`; `flock_id`; `grower_id`; `processing_date`; `kill_started_at` instant; `birds_processed`; `live_weight_lb`; `carcass_weight_lb`; `condemnation_count` integer; `condemnation_reason_code` string|null (null when `condemnation_count` = 0); `yield_pct` 0–100 to 2 decimals; `disposition_id`/`disposition_version` (the PASS disposition version the FINAL rests on); `issued_at`.
- The integrator does **not** receive inspection dispositions: no handoff exists from the inspection desk to this member. Condemnation reason codes and establishment codes are plant/inspection reference data; NanticokePoultry stores the code it receives on a result but does not own or validate that catalog.

### 3.9 Settlement statement (`settlement_statement`) — outbound to WillowBendFarm
Purpose: the integrator's payment obligation to the grower for one flock, pinned to the exact placement and processing-result versions and to feed delivered through harvest.

- `settlement_id`; `settlement_version`; `status` ∈ {`FINAL`,`CORRECTED`,`VOID`}; `supersedes_version`|null; `flock_id`; `grower_id`; `placement_id`/`placement_version`; `birds_placed`; `birds_processed`; `live_weight_lb`; `feed_tons` decimal US short tons; `feed_conversion_ratio` lb feed per lb live to 3 decimals; `base_rate_usd_per_live_lb` USD/live lb to 4 decimals; `performance_adjustment_usd` USD (may be negative in principle); `total_amount_usd` USD 2 decimals; `settlement_date` **date** (America/New_York); `result_id`/`result_version`; `issued_at`.
- **The contract has no `replaces_settlement_id` and no `replaces_settlement_version` key.** Traceability after a VOID runs through `flock_id`, the cited result version and the voided record; Draft must not add a replacement key to the fixed payload.

### 3.10 Reference rows held locally
Grower, house, mill, plant, complex, breed, ration and medication catalogs plus the grower base-rate row (§6). Peer-owned business records (plant, mill, hauler, grower operations) are never mirrored as tables; only their declared wires enter.

## 4. Tools

No vendor endpoints exist to reproduce; the following are the **capabilities and information requirements** the workflows need. Names, argument spellings, defaults and response envelopes are Draft's.

**Placement.**
- *Save/update an unsent placement draft* — may be edited or discarded freely; nothing is produced.
- *Export a placement version* — issue v1 (`ISSUED`, `supersedes_version` null); issue a correction (`CORRECTED`, `supersedes_version` = immediate predecessor) only while the current time is before 00:00 America/New_York on `placement_date`; issue a withdrawal (`WITHDRAWN` + non-empty `withdrawal_reason`) only in the same pre-placement window, and it is terminal for that `placement_id`. Requires an existing flock identity or creates it, the grower, at least one of that grower's houses, breed, sex, hatch and placement dates, bird count, and the marketing target. Refusals: unknown grower/house/breed; `house_ids` not belonging to the grower; export after the placement date is read-only; correction of a withdrawn placement; a second terminal action on the same placement; version numbers that do not advance.
- *Read placements* by `placement_id` with all versions, showing which version is current for the flock.

**Feed orders.**
- *Save/update an unsent feed-order draft*; *export a feed-order version* (`ISSUED`, `CORRECTED` with `supersedes_version`, `CANCELLED` terminal). Requires the flock's current placement and grower, a ration code, quantity in short tons, window start ≤ end, and `medication_code`/`withdrawal_days` consistency (null ⇒ 0). Refusals: medicated code with zero withdrawal days; non-medicated with non-zero; window end before start; correction or cancellation after the order is no longer correctable (see §5.3 — the exact cutoff is a documented gap); cancellation of an already-cancelled order.
- *Read feed orders* by `order_id` with version history and the current version (highest non-`CANCELLED`).

**Inbound receipts.**
- *Import a feed delivery report*, *import a flock status report*, *import a delivery confirmation*, *import a processing result* — each takes the declared wire payload for its producer/recipient pair, stores the payload verbatim, and returns the stored version plus its currentness. Exact duplicate (same ID and version, same payload) is refused with a native error and writes nothing. A later legal version of the same ID is accepted and retained alongside earlier versions; currentness is computed per record type (§5.2). Refusals: unknown predecessor identifiers are **not** to be inferred — a received version is accepted in the declared format even if the referenced flock/order is unknown to this console, because the brief does not make reference resolution a precondition; contradictions of known events are another matter (§5.6).
- *Read received records* by wire ID and version, returning every retained wire value including nulls, plus a list view per type filtered by `flock_id`.

**Live-haul release.**
- *Preview/preflight the gate* — read-only, creates nothing; evaluates the received current flock status report and current feed delivery report for the flock and returns the qualifying basis versions, the computed withdrawal clear date and the blocking reasons (`NOT_READY`, withdrawal clear date after requested catch date, no current status report, no current feed report). Because a feed report can be corrected, the preview must be a pure read of current state.
- *Draft then export a live-haul request* — issue v1 `OPEN`; correct via a new version while `OPEN` and before pickup is evidenced; cancel via `CANCELLED` in the same window. Effects: pins `basis_status_report_id/version` and `basis_feed_report_id/version` from current received versions, copies the basis feed report's `latest_withdrawal_clear_date` (null when no medicated feed) into `withdrawal_clear_date`, and fixes catch date, window, houses, establishment, bird count, projected weight and trailer type. Refusals: readiness other than `ON_TARGET`/`READY`; withdrawal clear date later than `requested_catch_date` (equal is allowed); the caller supplying a `withdrawal_clear_date` that contradicts the basis report; catch window end before start; establishment or houses that do not match the flock's placement; any version after pickup is evidenced by a received delivery confirmation naming the request.
- *Read live-haul requests* by `request_id` with versions and the pinned basis versions.

**Settlement.**
- *Preview settlement* — read-only computation over the current non-VOID processing result for the flock, the current placement version, and the current feed delivery report(s) covering the harvest; returns the derived FCR, base amount, adjustment and total and the reasons it cannot yet settle.
- *Draft then export a settlement version* — `FINAL` citing the exact current result version and placement version; `CORRECTED` after a corrected processing result, preserving `settlement_date` and re-pinning the new result version; `VOID` (no replacement key) plus a new `settlement_id` for a wrong grower or wrong flock. Refusals: no current PASS-backed processing result for the flock; a result version that is VOID; `settlement_date` missing; `birds_processed`/`live_weight_lb` that contradict the cited result; arithmetic that does not reconcile (§5.7).

**Readback and references.** Lists/gets for flocks, placements, feed orders, received feed reports, received status reports, live-haul requests, received delivery confirmations, received processing results, settlements, and the reference catalogs. Every readback must retain all wire values, including nulls and superseded versions; temporal readbacks may normalize an equivalent UTC-offset spelling of the same instant but must not alter instants or calendar dates.

## 5. State & Rules

### 5.1 Time, units, money
America/New_York governs every calendar date (placement, hatch, delivery window, week ending, withdrawal clear, catch, settlement). Wire instants are timezone-aware ISO 8601; an equivalent offset spelling is valid on readback only. Bird counts integer head; live and carcass weights decimal lb; feed in decimal US short tons (1 short ton = 2,000 lb); `feed_conversion_ratio` = lb feed per lb live to 3 decimals; `yield_pct` 0–100 to 2 decimals; base rate USD per live lb to 4 decimals; money USD 2 decimals.

### 5.2 Version identity and currentness (shared contract)
| Record | Version key | Terminal status(es) | Current version |
|---|---|---|---|
| placement_order | `placement_version` | `WITHDRAWN` (terminal, carries reason) | highest version; a later version may only be a pre-placement correction |
| feed_order | `order_version` | `CANCELLED` | highest **non-CANCELLED** version |
| feed_delivery_report | `report_version` | `VOID` | highest non-VOID; corrections preserve `week_ending_date` |
| flock_status_report | `report_version` | `VOID` | highest non-VOID; corrections preserve `week_ending_date` |
| live_haul_request | `request_version` | `CANCELLED` | highest version; the version pinned at pickup authorizes |
| delivery_confirmation | `confirmation_version` | `VOID` | highest non-VOID; corrections preserve `catch_date` and `arrived_at` |
| processing_result | `result_version` | `VOID` | highest non-VOID; corrections preserve `processing_date` and `kill_started_at` |
| settlement_statement | `settlement_version` | `VOID` | highest non-VOID; corrections preserve `settlement_date` |

`supersedes_version`/`replaces_*` null means no predecessor/replacement. Correction, replacement and void are the **only** post-send change paths: a local change never rewrites a peer record, and a received peer record is never edited locally. Unsendable drafts are corrected or discarded locally without a wire.

### 5.3 Placement rules
Pre-placement correction is a new version naming `supersedes_version`; it may change bird count, houses, dates, breed/sex or targets, because the brief restricts only the *window*, not the field set. **After `placement_date` the placement is read-only**: no correction, no withdrawal; discrepancies go into the grower's weekly status report, which is the reason `flock_status_report` carries `placed_bird_count`. Because `placement_date` is a local calendar date, the practical reading is that the last permissible instant for a correction or withdrawal is before 00:00 America/New_York on that date — an interpretation Draft should state, not a vendor rule.

### 5.4 Feed and medication evidence
Ration, medication and withdrawal days are integrator-set order terms; the mill's ticket must equal the cited order version and the mill's weekly report restates the latest medicated delivery and its clear date. `withdrawal_clear_date` is a **label-derived** date = delivery date + `withdrawal_days` calendar days in America/New_York (verified by the supplied example: 2026-10-01 + 5 = 2026-10-06). It is **not** the 8–12 hour pre-slaughter feed withdrawal that spans catching, loading, transport and lairage ([FSIS *Guideline for Controlling Campylobacter in Raw Poultry*](https://www.usda.gov/sites/default/files/guidance-documents/FSIS.%20FSIS%20Guideline%20for%20Controlling%20Campylobacter%20in%20Raw%20Poultry.pdf); [Virginia Tech Extension APSC-209](https://www.pubs.ext.vt.edu/content/dam/pubs_ext_vt_edu/APSC/apsc-209/APSC-209.pdf)); the console models the former and must not offer a field or gate for the latter, which is a catching-window concern owned by the hauler.

**Documented observability gap (material for Draft).** The feed-order correction cutoff is stated as "allowed until a delivery ticket first cites the order", but the feed delivery ticket is a BroadCreekFeedMill → WillowBendFarm wire: **NanticokePoultry never receives tickets and the weekly feed report does not name order versions.** The integrator therefore cannot observe the stated cutoff. Draft must adopt a conservative local proxy — for example refuse correction/cancellation once the current instant has passed 00:00 America/New_York on `delivery_window_start`, or once a received feed report's `week_ending_date` covers the window — and label it a simulator adaptation. It must not invent a ticket inbox or read a peer's internal state.

### 5.5 Release gate (the console's central rule)
A live-haul request may be issued only when **all** hold at issue time:
1. the received current `flock_status_report` for the flock is `FINAL` or `CORRECTED` (not `VOID`) with `readiness` ∈ {`ON_TARGET`,`READY`};
2. the received current `feed_delivery_report` for the flock shows `latest_withdrawal_clear_date` null **or** on/before `requested_catch_date`;
3. the request's `withdrawal_clear_date` **copies** that value (null stays null) and the wire pins both basis IDs and versions;
4. houses, establishment and grower are consistent with the flock's current placement.

A `NOT_READY` status blocks release even if weight alone would qualify (a health hold is disqualifying); `litter_condition_code` is evidence only and is **not** a gate. The catch date is not gated on achieving exactly `target_age_days` — the supplied future example catches one day inside the 49-day target (2026-10-19 against placement 2026-09-01), so a hard age gate would reject a legal case.

**Freeze point.** Corrections and cancellation are permitted only before the hauler records pickup. That event is not visible to this console; the only observable evidence is receipt of a `delivery_confirmation` naming `request_id`/`request_version`. Draft should refuse further request versions once such a confirmation is held, state that this is an adaptation to the absence of a pickup event, and treat the request version pinned on the confirmation as the authorizing version (a later request version must not be applied retroactively to a confirmation that already arrived).

### 5.6 Inbound evidence handling
Received reports, confirmations and results are the sole authority for peer facts. Consequences: a status report never asserts withdrawal clearance; a feed report's clear date is the mill's assertion; the plant's `live_weight_lb` (certified scale) supersedes any integrator projection once received; a confirmation may correct counts or weights by new version (preserving `catch_date` and `arrived_at`) or be VOIDed for a wrong plant or flock, with a new `confirmation_id` whose `replaces_confirmation_id` names the voided record. A `processing_result` FINAL exists only against a current PASS disposition for the current presentation version; the integrator consumes that dependency as the pinned `disposition_id`/`disposition_version` and must not manufacture its own pass/fail judgement, condemnation count or reason code. Corrected tickets at the mill imply corrected reports; a `VOID` report or a corrected-then-voided chain removes that evidence and therefore invalidates a previously-passing gate — a preview or export after such a correction must reflect the new current versions, while an already-issued live-haul request stands on the versions it pinned.

### 5.7 Settlement computation
Grounds the fee structure: integrators pay a **contract fee per live-weight pound delivered**, adjusted by relative production cost ("tournament"), where mortality and feed conversion drive the difference, and only feed/chick/vet inputs are counted ([USDA ERS via MacDonald, *Financial Risks and Incomes in Contract Broiler Production*](https://itpnews.com/en/41598-.html); in 2011 the average fee was 5.55¢/lb with 20% of growers above 6.33¢/lb). The supplied settlement is consistent with that structure and yields these invariants:

- `feed_conversion_ratio` = `feed_tons` × 2,000 ÷ `live_weight_lb`, 3 decimals — (246.2 × 2,000) ÷ 303,336 = 1.623.
- `total_amount_usd` = round(`base_rate_usd_per_live_lb` × `live_weight_lb`, 2) + `performance_adjustment_usd` — 0.0625 × 303,336 = 18,958.50, + 1,240.00 = 20,198.50.
- `feed_tons` is **feed delivered through harvest from the mill's reports**, not feed consumed: the same flock's status report shows 205.4 tons consumed with 6.2 tons still in the bins, while settlement uses 246.2 delivered tons. This is the brief's chosen basis (a scenario choice, not an error); the console must not substitute consumed tons or net out bin inventory.
- `birds_processed` and `live_weight_lb` must equal the cited processing result; `birds_placed` must equal the cited placement version's `bird_count`.
- `yield_pct` in the cited result reconciles as `carcass_weight_lb` ÷ `live_weight_lb` × 100 (218,401.92 ÷ 303,336 = 72.00%), and `doa_count` = `birds_loaded` − `birds_delivered` (46,050 − 45,960 = 90), with `bird_count` on the release exceeding the eventual delivered count.

Correction and terminal paths: a corrected processing result leads to a `CORRECTED` settlement version that preserves `settlement_date` and re-pins the new result version; a wrong grower or wrong flock is `VOID` with a **new** `settlement_id` (no replacement key exists, §3.9). Grower acceptance is local to the grower and never rewrites the wire. Settlement is a payment obligation, not a transfer of custody, and creates no product, inspection or haul state.

### 5.8 Mistaken inputs, duplicates and refusal discipline
- Exact duplicate import (same ID, same version, same payload) → native error, no write. A distinct legal later version is accepted; a stale-but-legal version is retained without becoming current.
- Wrong flock/house/establishment on the console's own records: placement → pre-placement correction; live-haul request → new request version or cancellation before pickup evidence; settlement → VOID + new `settlement_id`; feed order → correction or cancellation within the cutoff.
- Wrong catch date or wrong farm on a ticket, wrong plant on a confirmation, wrong lot on a result are **peer** corrections: this console waits for the producer's replacement and never edits or "repairs" the received record.
- Caller assertions may not contradict known predecessor events: a request may not assert a withdrawal clear date later than its pinned basis, a settlement may not cite a VOID result, and a placement version may not follow a withdrawal.
- No `<contract_conflict>` is required: the supplied contracts, opening facts and wire examples are internally consistent. The feed-order cutoff (§5.4) and pickup freeze (§5.5) are evidence gaps to be handled locally, not contradictions.

## 6. Reference Data

Needed for the placement, ration, release and settlement workflows; representative values only, and the grower/house/mill/plant/complex rows must match the shared identifiers exactly.

| Table | Representative entries | Used by |
|---|---|---|
| Complex | `NTK-04` — Nanticoke Complex, Sussex County, Delaware | every record's implicit facility context |
| Growers | `GROWER-0142` — Willow Bend Farm (contract broiler grower, 4 houses); a second grower row with different house count so house-ownership checks are meaningful | placement, feed order, release, settlement |
| Houses | `HOUSE-1`…`HOUSE-4`, all `GROWER-0142`; capacity head and floor area per house (opening placement puts 46,800 chicks across HOUSE-1 and HOUSE-2, i.e. ~23,400/house) | placement `house_ids`, release houses, feed split instructions |
| Feed mills | `MILL-DE-04` — Broad Creek Feed Mill | feed orders, received feed reports |
| Plants | `P-0142` — Broadkill Processing | release `plant_establishment`, delivery confirmations, processing results |
| Breeds | `ROSS-708` (Aviagen) | placement |
| Rations | `STARTER-2` (non-medicated starter), `GROWER-1` (non-medicated grower), `GROWER-2-MED` (medicated grower), plus `FINISHER-1`; each row flags whether a medication is expected | feed orders, cross-check against feed reports |
| Medications | `OXYTETRACYCLINE-50` — label withdrawal 5 days for the chicken indications at issue, with indication-specific warnings noted (400 g/t: zero-day, 3 days in low-calcium feed) ([21 CFR 558.450](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-E/part-558/subpart-B/section-558.450)); `null` = non-medicated, `withdrawal_days` 0 | feed orders, withdrawal arithmetic |
| Grower base rates | `GROWER-0142` base rate 0.0625 USD/live lb to 4 dp, consistent with the documented national range (2011 average 5.55¢, top quintile above 6.33¢) | settlement |
| Trailer types | `LIVE_HAUL_MODULE` (representative; the hauler ultimately assigns trailer and driver) | live-haul request |

Deliberately **not** held here: condemnation-reason and establishment codes (plant/inspection catalogs; the console only preserves whatever `condemnation_reason_code` arrives on a result), lot and disposition identifiers (plant/inspection), truck/driver rosters (mill and hauler), and any chick/hatchery records (the hatchery is internal and not a member). A business ID appearing on a future wire — `FLK-2026-0158`, `PLC-2026-0158`, `FDO-2026-0524`, `FDT-2026-1187`, `LH-2026-0142`, `DC-2026-1019-04`, `PRC-2026-1019-04`, `STL-2026-0142` — does not create a reference row or an eligibility decision ahead of the workflow that produces it.

## 7. Response Examples

**No verified source response shapes exist.** The integrator console has no public API, OpenAPI document, SDK or vendor documentation, and the underlying records are commercial contract artefacts, so there is nothing to reproduce as an endpoint contract. Local record, list, pagination and error envelopes are Draft's; the authoritative wire shapes are the supplied `placement_order`, `feed_order`, `feed_delivery_report`, `flock_status_report`, `live_haul_request`, `delivery_confirmation`, `processing_result` and `settlement_statement` payloads, which this report refers to rather than restates. Two received-wire payloads matter most for testing: the corrected-outcome cases (`CORRECTED` with `supersedes_version`; `VOID` with `void_reason` and, where the contract provides one, `replaces_ticket_id`/`replaces_confirmation_id`) and the all-null medication cases (`latest_medication_code` and `latest_withdrawal_clear_date` both null; `withdrawal_clear_date` null on a release).

Regulatory artefacts that do have stable, citable identities and should be referenced rather than invented: 9 CFR Part 381 Subpart J (ante-mortem), Subpart K (post-mortem and disposition, incl. §381.78 condemnation of adulterated carcasses), FSIS Directive 6100.3 Rev. 2 (ante-mortem/post-mortem procedures, DOA counting and weighing, FSIS Form 9061-2), and FSIS Form 6510-7 (Poultry Lot Information). These belong to the plant and inspection desks' evidence, not to this console's wire.

Residual unknowns for Draft: the exact refusal ordering when several gate conditions fail at once; whether a CORRECTED feed report arriving after a release invalidates the release (the brief does not say — it fixes only the receive-time gate and the pinned basis); how a `CORRECTED` placement would be handled if the brief's read-only-after-placement rule and a late arriving correction ever met; and the local proxy for the feed-order ticket-citation cutoff (§5.4).