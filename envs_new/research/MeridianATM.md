1. **Direction**

MeridianATM — the ATM-operations member of the SaginawValleyCash ecosystem. It fills the downstream gap between the bank's ATM funding decision and the machine: the operator asks Saginaw Commerce Bank for a cash replenishment, receives the bank's versioned allocation and the armored carrier's versioned delivery confirmation, and records local cassette receipt and discrepancies. Building it completes the ATM leg of the cycle that currently stops at SaginawCommerce's allocation.

2. **Overview**

The signed-in operator is the ATM operations coordinator for Meridian ATM Services, responsible for two ATM sites in the Saginaw Valley (ATM-0142 Saginaw Main, ATM-0207 Bay City Plaza). Two connected workflows are in scope: (a) request → bank allocation → carrier delivery → local cassette receipt; and (b) correction/withdrawal of the operator's own request versions, plus correction/void of local receipt versions when a carrier confirmation is later corrected, voided or contradicted by the physical count.

No verifiable public API specification exists for commercial ATM replenishment ordering, bank allocation and armored-carrier delivery in the shape of the fixed shared contract. Armored carriers do offer ATM replenishment as a standard cash-in-transit service ([D&B industry analysis](https://www.dnb.com/business-directory/industry-analysis.armored-vehicle-services.html)), and the practice is well described operationally — multi-cassette configurations and CIT visit cadence ([Diebold Nixdorf](https://www.dieboldnixdorf.com/en-us/banking/insights/blog/get-your-cassettes-in-a-row-part-two/)), forecast fill levels per ATM ([KBSI ATM CashMiner](https://www.kbsi.com/atm-cashminer/)), and sealed full-cassette swaps with seal verification and residual purging ([Exspeedite CIT/ATM model](https://exspeedite.com/cit-atm-cash-replenishment-float-recon-model), a vendor-published operational model, not a standard). The closest authoritative ordering analog is a depository institution ordering currency and coin by denomination and delivery date through FedCash Services via FedLine Web ([Federal Reserve Financial Services](https://www.frbservices.org/financial-services/cash/fedline-web)). The wire formats, IDs, versions and statuses in this environment are therefore **simulator-local adaptations fixed by the supplied shared contract**; they must not be presented as any vendor's endpoint.

Scope exclusions: MeridianATM does not issue currency, hold a vault, order cash from the cash center, assign armored trucks or guards, record carrier custody events, process branch deposits, or own bank allocations. It holds no ATM dispense telemetry or transaction journal; a local "site cash level" is not part of the shared contract (see §5, unresolved).

3. **Entities**

**AtmSiteReference** (read-only shared reference) — `atm_site_id` and `name`. Only ATM-0142 and ATM-0207 are in MeridianATM's operational scope; both are valid destinations for requests and receipts. Branches are not used by this member (it never owns branch cash); vault, trucks and guards belong to peers.

**DenominationReference** (read-only shared reference) — `denomination_code`, `value_cents` (integer USD cents), `unit_type`. Used solely to value cassette-count lines. The shared set is `USD_20_NOTE` (2000), `USD_10_NOTE` (1000), `USD_QUARTER_ROLL` (1000). No per-cassette capacity or denomination mapping is supplied, so the console must not claim to validate a fill against cassette capacity.

**ReplenishmentRequest** (MeridianATM-owned, exported) — the operator's ask to Saginaw Commerce Bank. Fixed wire fields: `request_id` (exact string, immutable business ID), `version` (integer ≥ 1), `predecessor_version` (integer, null only for version 1), `atm_site_id`, `requested_amount_cents` (integer USD cents), `currency` (`USD`), `requested_delivery_date` (calendar date in America/Detroit, not a timestamp), `status` (`SUBMITTED` | `WITHDRAWN`). One business ID carries all versions; currentness is the highest version. Local audit fields (creation/export instants, draft provenance) stay outside the payload.

**ReplenishmentRequestDraft** (MeridianATM-local, unsent) — an editable, unversioned staging record keyed to a `request_id`, with an intended action (new request, correction of the current version, or withdrawal). Discarding it has no wire effect. The opening request was already exported, so it has no unsent draft.

**AtmAllocation** (received from SaginawCommerce, read-only) — the bank's versioned answer to a pinned request version. Fields: `allocation_id`, `version`, `predecessor_version` (nullable), `request_id`, `request_version` (pins the exact answered request version), `atm_site_id`, `approved_amount_cents` (integer ≥ 0), `currency`, `expected_delivery_date` (date), `status` (`APPROVED` | `PARTIAL` | `DENIED`). Every received version is retained verbatim; currentness is the highest version per `allocation_id`. A later version carrying `DENIED` is a legal producer record and must not be rejected.

**DeliveryConfirmation** (received from SentinelArmored, read-only) — the carrier's versioned record of physical custody at the ATM. Fields: `confirmation_id`, `version`, `predecessor_version` (nullable), `dispatch_id`, `dispatch_version`, `order_id`, `order_version`, `destination_type` (`ATM` for this member), `destination_id` (ATM site ID), `delivered_amount_cents` (integer ≥ 0), `currency`, `seal_number` (exact string), `delivered_at` (timezone-aware instant, UTC), `discrepancy_amount_cents` (signed integer; carrier's own counted-vs-dispatched variance), `status` (`DELIVERED` | `CORRECTED` | `VOID`). It is custody evidence, not ATM acceptance and not proof that MeridianATM counted the cassettes.

**CassetteReceipt** (MeridianATM-local, versioned) — the operator's own acceptance and count. Suggested consequential fields: `receipt_id`, `version`, `predecessor_version` (nullable), snapshots `confirmation_id`/`confirmation_version`/`dispatch_id`/`dispatch_version`/`order_id`/`order_version`, nullable `allocation_id`/`allocation_version`, `atm_site_id`, `currency`, `seal_number_observed`, `lines` (ordered `{denomination_code, quantity}` with integer counts), `counted_amount_cents` (computed from shared denomination values), `expected_delivered_amount_cents` (snapshot of the confirmation's `delivered_amount_cents`), `discrepancy_amount_cents` = counted − expected (signed), `allocation_variance_cents` = expected delivered − approved (nullable, informational), `counted_at` (instant), local `status` (`RECORDED` | `CORRECTED` | `VOID`), and exception flags (stale confirmation, seal mismatch, no current approval, carrier variance, allocation variance). Local status names, ID format and the exact flag set are Draft decisions.

**CassetteDiscrepancy** (MeridianATM-local review record) — opened by local policy when a receipt has a non-zero count variance or an exception flag; records `receipt_id`/`receipt_version`, kind, signed amount where applicable, `OPEN`/`RESOLVED`, review note and resolution instant. Purely local; never exported and never changes a peer record.

4. **Tools**

*Request authoring and export.* Create or replace an unsent draft for an ATM site, amount, currency and requested delivery date; discard it without effect. Export the draft as the next wire version: version 1 `SUBMITTED` for a new `request_id`, a later `SUBMITTED` version for a correction (same `request_id`, `predecessor_version` naming the replaced version), or a later `WITHDRAWN` version. Exporting must reject an unknown/invalid ATM site, non-USD currency, a non-positive or non-integer `requested_amount_cents`, a delivery date outside the activity window or before the current America/Detroit date, a correction/withdrawal with no predecessor, and re-export of an already-exported version. No allocation or confirmation is touched by any request operation.

*Receiving bank allocations.* Import the ten allocation fields. Validate that `request_id` and `request_version` are known, that `atm_site_id` equals that request version's site, that currency is USD and amount is a non-negative integer, and that version numbers are sane. Preserve every received version and value. An exact duplicate (same ID and version, same values) and a version collision with different values are native errors with no write. Accept versions that arrive out of order and allocations answering a superseded or withdrawn request version; surface them as non-current or exception-flagged for review rather than refusing a legal producer record.

*Receiving carrier confirmations.* Import the fifteen confirmation fields; require `destination_type = ATM` and `destination_id` equal to a known ATM site (a BRANCH confirmation is outside this operator's scope and is refused), USD currency, non-negative delivered amount and enum status; preserve each version. Duplicate/collision behavior as above. `delivered_at` later than the console's current time is refused as a future event rather than tolerated.

*Recording cassette receipt.* Record a local count against a current, non-`VOID` `DELIVERED`/`CORRECTED` confirmation for the same ATM site, with denomination lines valued from the shared reference, the observed seal, `counted_at` not earlier than the cited confirmation's `delivered_at` and not later than current time, and the allocation version being fulfilled. The local discrepancy is counted minus the confirmation's delivered amount, per the contract's sign convention; the carrier's own `discrepancy_amount_cents` and the allocation variance are also surfaced for review. A second receipt against the same confirmation version is refused; use correction. If cash has physically arrived but the allocation is missing, non-current, `DENIED` or answers a different request version, record the custody fact and flag the exception rather than refusing to record received cash.

*Correction and recovery.* Correct a local receipt by a new version naming its predecessor, re-citing the current confirmation version, re-entering or confirming counted lines and giving a reason; void a receipt terminally with a reason when it was recorded against a mistaken reference or the count cannot be substantiated. Both preserve prior versions and change no peer record. After a confirmation is corrected or voided, prior receipts become stale (flagged) and are corrected against the new version, replaced, or voided. Resolve or annotate discrepancy reviews.

*Readback.* List/read ATM sites and denomination references, requests (including drafts, all versions, exact status), allocations, delivery confirmations and cassette receipts, filtered by business ID, exact version, site, status, currentness and received date, with `limit`/`offset`. Every received wire field is returned exactly; date-time readbacks may normalize offset spelling but must preserve the instant, and `requested_delivery_date`/`expected_delivery_date` remain calendar dates.

5. **State & Rules**

*Identity, versions, currentness.* Every exported business wire has its own business ID and an integer version starting at 1; `predecessor_version` is null at version 1 and otherwise names the replaced version. Currentness is the highest version per business ID. Corrections keep the ID and are sent through the same declared handoff; withdrawals/voids are new versions with `WITHDRAWN`/`VOID` and preserve all prior versions. Unsent drafts are editable and discardable; sent records are never edited in place. **Simulator choice:** a `WITHDRAWN` request is terminal for that `request_id`; a new need uses a fresh ID.

*Pinning.* `request_version` on an allocation and `order_version`/`dispatch_version` on a confirmation pin the exact upstream version. A later request or allocation version never retroactively authorizes an earlier one: a receipt citing an allocation whose `request_version` is not the current request version, or a receipt citing a superseded confirmation version, is flagged stale/exception rather than treated as authorized. MeridianATM cannot see cash orders or dispatches, so it must not claim to verify `dispatch_version` currency; it records the pinned values from the confirmation it received.

*Request lifecycle and correction.* Draft → exported `SUBMITTED` v1 → later `SUBMITTED` correction or `WITHDRAWN` version. Corrections may change amount and/or requested delivery date; withdrawal repeats the identifying values so the audit record is complete. **Simulator choice:** corrections and withdrawals remain possible after an allocation has been approved, because the bank's allocation is pinned to the earlier version and is not silently updated; the console flags "allocation already approved / cash may still arrive". A `DENIED` allocation invites a corrected request version. Withdrawing or correcting a request never cancels, edits or invalidates a received allocation or delivery confirmation, and does not authorize a new amount against the old allocation.

*Allocation lifecycle.* `APPROVED` (full), `PARTIAL` (less than requested) and `DENIED`. Current allocation for a site may be any of the three; a receipt must not treat a `DENIED` or superseded allocation as approval, but the physical arrival of cash is still recorded and flagged. No allocation acknowledgment or response is exported.

*Delivery confirmation lifecycle.* `DELIVERED` → `CORRECTED` (new version, same ID, predecessor named) or `VOID` (terminal). `VOID` removes the confirmation as a basis for a *new* receipt but does not erase prior receipts; those receipts are flagged stale and may be corrected or voided. Receipt requires the confirmation to be current and non-void at the time of recording.

*Counting, discrepancy and evidence.* Cash quantities are integer note/roll counts; amounts are integer USD cents; `counted_amount_cents` must equal the sum of line quantities times the shared denomination values. Local `discrepancy_amount_cents` = counted − expected delivered, and may be negative, zero or positive. A non-zero count variance, a carrier-reported variance, a seal-number mismatch, or an allocation mismatch opens a local discrepancy review requiring a note and resolution. The observed seal must be recorded even when it differs from the confirmation's `seal_number`; a mismatch is an exception, not a reason to lose the custody record. Physical cash receipt is never blocked solely by a paperwork contradiction — record the fact, flag the exception.

*Time.* Current time opens at `2026-09-14T13:00:00Z` (America/Detroit). Timestamps are timezone-aware ISO 8601 instants in UTC; date fields are America/Detroit calendar dates. New/corrected `requested_delivery_date` must fall inside 2026-09-08…2026-11-25 and not precede the current local date (**simulator policy**; the opening request's 2026-09-16 satisfies it). `delivered_at` cannot be in the future; `counted_at` cannot precede `delivered_at` or follow current time. No clock-skew or future-event tolerance is introduced.

*Amount and site constraints.* `requested_amount_cents` is a positive integer; `approved_amount_cents` and `delivered_amount_cents` are non-negative integers on import (negative values are structurally invalid). All values are USD. **Unresolved / Draft choice:** no source or shared fact supplies a divisibility rule (e.g. multiple of the $20 note or of 1000 cents), a cassette-capacity ceiling, or a maximum request; do not invent one. The opening $6,000,000 request is divisible by both shared note values, so any sensible choice admits it.

*Local cash levels.* The responsibility mentions ATM site cash levels, but the shared contract carries no cash-level field and no dispense/transaction telemetry to derive one. **Unresolved:** if Draft models a local position (e.g. operator-maintained estimate and as-of time), it must be manually maintained, must not be seeded with invented values, must not gate imports, and must never alter wire values. Omitting it is acceptable; the opening request can be read and answered without a level.

*Correction of mistaken inputs.* Mistaken site, amount, date or seal on an unsent draft is fixed in the draft. A wrong sent request is corrected by a new version (or withdrawn). A wrong local receipt is corrected by a new version citing the current confirmation, or voided; a receipt recorded against the wrong confirmation is voided rather than silently redirected. Copying a peer value into a local record never rewrites the peer's record.

6. **Reference Data**

| Reference | Values needed | Used for |
|---|---|---|
| ATM sites | `ATM-0142` "Saginaw Main ATM"; `ATM-0207` "Bay City Plaza ATM" | Request target, allocation site, confirmation destination, receipt site |
| Denomination codes | `USD_20_NOTE` = 2000 cents; `USD_10_NOTE` = 1000 cents; `USD_QUARTER_ROLL` = 1000 cents | Valuing cassette-count lines |
| Currency | `USD` | Every amount field |
| Calendar/time | America/Detroit; activity window 2026-09-08…2026-11-25; opening 2026-09-14T13:00:00Z | Date validation, timestamps |

Branches BR-0142/BR-0187/BR-0210, vault VLT-SAG-01, trucks TRK-208/TRK-311 and guards GRD-041/GRD-058 are shared ecosystem references but are not operational inputs for MeridianATM; branches appear only as out-of-scope confirmation destinations, and the vault/trucks/guards never appear in this member's wires. Prerequisite data: the two ATM sites, the three denomination values, and the opening received/exported request `ATMREQ-2026-09-14-0142` v1 (`ATM-0142`, 6,000,000 cents, USD, delivery 2026-09-16, `SUBMITTED`, predecessor null), held with exactly those values and no allocation, confirmation, receipt or draft. A request for ATM-0207 is a legitimate fresh case.

7. **Response Examples**

No public vendor API or OpenAPI schema was located for this workflow, so no verified source response shape can be cited; all wire envelopes are simulator-local and fixed by the supplied contract. Refer to the shared payloads for `ATMREQ-2026-09-14-0142` v1, `ATMALLOC-2026-09-14-0142` v1 and `DEL-2026-09-16-0043` v1 rather than treating any example here as a vendor response. Field-level contract to preserve:

| Wire | Field | Type / nullability |
|---|---|---|
| Request | `request_id` | string, exact |
| | `version` / `predecessor_version` | integer ≥1 / integer or null (null only v1) |
| | `atm_site_id` | string |
| | `requested_amount_cents` | integer cents |
| | `currency` | `"USD"` |
| | `requested_delivery_date` | date (`YYYY-MM-DD`), not a timestamp |
| | `status` | `SUBMITTED` \| `WITHDRAWN` |
| Allocation | `allocation_id`, `request_id`, `atm_site_id` | string, exact |
| | `version` / `predecessor_version` | integer ≥1 / integer or null |
| | `request_version` | integer ≥1, pinned |
| | `approved_amount_cents` | integer cents (0 for `DENIED`) |
| | `expected_delivery_date` | date |
| | `status` | `APPROVED` \| `PARTIAL` \| `DENIED` |
| Confirmation | `confirmation_id`, `dispatch_id`, `order_id`, `seal_number` | string, exact |
| | `version` / `predecessor_version` / `dispatch_version` / `order_version` | integers; `predecessor_version` nullable |
| | `destination_type` / `destination_id` | `ATM` / ATM site ID for this member |
| | `delivered_amount_cents` | integer cents |
| | `delivered_at` | timezone-aware ISO 8601 instant |
| | `discrepancy_amount_cents` | signed integer |
| | `status` | `DELIVERED` \| `CORRECTED` \| `VOID` |

Local receipt, list, pagination and error envelopes remain Draft's design; they must return every received wire field unchanged, expose currentness/version history and exception flags, and use native errors (no write) for duplicate imports, unknown request versions, out-of-scope destinations and failed preconditions.