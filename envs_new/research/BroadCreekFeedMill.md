1. **Direction**
BroadCreekFeedMill — the feed-mill supervisor console for Broad Creek Feed Mill (MILL-DE-04) in Nanticoke Poultry's Nanticoke Complex: it receives versioned ration orders from live production, issues corrected/voided delivery tickets to Willow Bend Farm, and publishes weekly delivered-tonnage plus medication-withdrawal-clearance evidence, owning no flock, bird custody or settlement.

2. **Overview**
The operator is the mill supervisor at MILL-DE-04, who works two connected workflows: (a) accepting a versioned `feed_order` from NanticokePoultry for flock FLK-2026-0142 at GROWER-0142, then loading and issuing `feed_delivery_ticket` versions to the grower, and (b) closing a week by exporting a `feed_delivery_report` (delivery count, week and cumulative tons, latest medication code and derived withdrawal-clear date) back to live production. There is no vendor API to reproduce: this is an ecosystem-internal handoff contract, and its wire shapes, keys and units are fixed by the supplied brief. The mill is the *dispatch evidence* side of feed custody — feed passes to the grower only when the grower records bin receipt — and it is deliberately silent on bird counts, mortality, feed conversion, settlement and plant results.

Regulatory basis for the record content (United States, federal medicated-feed law; not a vendor API):
- Bulk medicated feed must be accompanied by complete labeling supplied to the consignee **at delivery**, which may be "a placard or other labels attached to the invoice or delivery ticket" — i.e. the delivery ticket is a legitimate labeling/record carrier ([21 CFR 225.80(b)(3)](https://www.law.cornell.edu/cfr/text/21/225.80)).
- Each shipment's distribution record carries date of shipment, purchaser name/address, quantity shipped and feed name, with a lot/control number or date of manufacture, retained ≥1 year ([21 CFR 225.110](https://www.law.cornell.edu/cfr/text/21/225.110)).
- Medicated-feed drugs are Category I/II; Type C medicated feed is the complete feed form; withdrawal at lowest use level is what distinguishes Category II ([21 CFR 558.3](https://www.law.cornell.edu/cfr/text/21/558.3)).
- Oxytetracycline in chickens is approved with label-specific withdrawal periods that range from zero days up to 5 days depending on the approved level/combination ([21 CFR 558.450(e)(1)](https://www.law.cornell.edu/cfr/text/21/558.450)) — so `withdrawal_days` is a label-derived attribute of the ration, never a mill estimate.

Scope exclusions stated once: no chick custody, no live-bird catch/haul, no inspection dispositions, no processing yield, no grower payment. The console holds only its own order intake, its own ticket/report versions, mill reference rows and unsent drafts.

3. **Entities**

- **MillReference (reference rows, local)**
  Purpose: the mill's own copy of shared identifiers needed to validate and populate wires. Holds mill_id `MILL-DE-04`, complex_id `NTK-04`, grower row `GROWER-0142` (Willow Bend Farm, Sussex County, Delaware), houses `HOUSE-1`…`HOUSE-4`, plant establishment `P-0142` (Broadkill Processing, not used on mill wires but shared), breed `ROSS-708`, time zone `America/New_York`, and the mill's ration-code and medication-code lookups. These rows never create eligibility; a grower_id or flock_id appearing on a future wire does not by itself create a reference row (the flock row for FLK-2026-0142 exists because the opening facts state it).

- **FeedOrder (received, peer-owned, immutable)**
  Purpose: NanticokePoultry's ration order version; authority for ration, quantity, delivery window, medication and withdrawal days. Preserve every received field verbatim: `order_id`, `order_version` (int), `status` (ISSUED, CORRECTED, CANCELLED), `supersedes_version` (null = no predecessor), `flock_id`, `grower_id`, `ration_code`, `quantity_tons` (decimal US short tons), `delivery_window_start`/`delivery_window_end` (calendar dates, America/New_York), `medication_code` (null = non-medicated), `withdrawal_days` (int, 0 when `medication_code` is null), `delivery_instruction` (free text), `issued_at` (date-time). Current version = highest non-CANCELLED version; CANCELLED is terminal. Mill-local processing state (received / accepted-scheduled / closed) is local metadata and never rewrites the wire.
  Opening presence: `FDO-2026-0501` v1 processed; `FDO-2026-0518` v1 received but not yet processed.

- **FeedDeliveryTicket (mill-produced, versioned)**
  Purpose: the mill's dispatch/labeling evidence for one load to specific houses. Fields exactly as contracted: `ticket_id`, `ticket_version`, `status` (DELIVERED, CORRECTED, VOID), `supersedes_version`, `replaces_ticket_id`, `void_reason`, `order_id`, `order_version`, `flock_id`, `grower_id`, `house_ids`, `ration_code`, `quantity_tons` (decimal US short tons), `medication_code`, `withdrawal_days`, `delivery_date` (date), `delivered_at` (date-time), `truck_id`, `driver_id`, `issued_at`. The ticket cites the **exact order version** and its `ration_code`, `medication_code` and `withdrawal_days` must equal that order version's values. Current ticket = highest version not VOID.
  Opening presence: `FDT-2026-1181` v1 (DELIVERED, order FDO-2026-0501 v1, 12.50 tons, non-medicated, 2026-09-01).

- **FeedDeliveryReport (mill-produced, versioned, weekly)**
  Purpose: the mill's weekly evidence to live production. Fields: `report_id`, `report_version`, `status` (FINAL, CORRECTED, VOID), `supersedes_version`, `flock_id`, `grower_id`, `week_ending_date`, `delivery_count` (int), `week_tons`, `cumulative_tons_to_date` (decimal US short tons), `latest_medication_code` (null when no medicated feed delivered to date), `latest_withdrawal_clear_date` (date; null when no medicated delivery), `issued_at`. It is tonnage-withdrawal evidence only: it never carries bird counts, readiness or a release decision.
  Opening presence: unsent draft `FDR-2026-0142-01`, week ending 2026-09-05, one delivery, 12.50 tons, no medication.

- **FeedDeliveryReportDraft (local, unsent)** — working row pinning `report_id`, `flock_id`, `week_ending_date` before export; discardable without consuming a wire version (this is how a wrong week or wrong flock is fixed, per the brief's "unsent drafts may be corrected or discarded locally").

- **Received placement copy (context only, peer-owned)** — the mill needs flock identity (flock_id, grower_id, house_ids, breed, placement date, bird count target) to populate tickets, but it makes no placement decision and cannot correct a placement. The brief states the placement PLC-2026-0142 v1 is held "by both sides"; preserve it verbatim if Draft stores it, and never derive ticket values from it beyond identifiers/houses.

4. **Tools** (capabilities; local names, signatures and envelopes are Draft's)

Import / receive:
- Receive a complete `feed_order` wire (fixed handoff keys, flat `payload_path: []`) and store it immutably; an exact duplicate `(order_id, order_version)` import must return a native error with no write. Refuse nothing else on receipt — an order version arriving out of sequence, or a CANCELLED version, is still stored, because the mill's job is to keep what it received; it simply cannot be cited by a ticket.
- Read received orders by order_id / flock_id with all versions and a current flag.

Mill processing and dispatch:
- Mark a received order version locally accepted/scheduled (local state only; no wire). Refuse to schedule a version whose status is CANCELLED or that is not the current non-CANCELLED version.
- Record mill loading against an accepted order version (optional local load record: date, truck, driver, tons loaded, house split) — this is the precursor to a ticket, and it is where a truck/driver pair is chosen.
- Issue a `feed_delivery_ticket`: requires an accepted, current, non-CANCELLED order version on file; copies `ration_code`, `medication_code`, `withdrawal_days`, `flock_id`, `grower_id` from that version; takes `house_ids`, actual `quantity_tons`, `delivery_date`, `delivered_at`, `truck_id`, `driver_id`. Refusal conditions: cited order version unknown/cancelled; medication or withdrawal not equal to the order version; `medication_code` null while `withdrawal_days` non-zero (or vice versa); delivery outside the order's `delivery_window_start`…`delivery_window_end` (a documented brief window — the mill may still record a late load only via a corrected order, since the window is the order's term; Draft may instead treat out-of-window dispatch as a refusal on the ticket); house_ids not on the received placement.
- Correct a ticket: new `ticket_version` with `status: CORRECTED`, `supersedes_version` = prior version, for changes to `quantity_tons`, ration, medication or withdrawal; must preserve `delivery_date` and `delivered_at` and the same `ticket_id`.
- Void a ticket: `status: VOID` with `void_reason`, then issue a **new `ticket_id`** whose `replaces_ticket_id` names the voided ticket — the only path for a wrong farm, house set or delivery date.
- Read tickets by ticket_id / flock_id / week with every version, predecessor/replacement links and current flag.

Weekly reporting:
- Export the weekly `feed_delivery_report` from the draft: FINAL for a new report, CORRECTED (preserving `week_ending_date`) or terminal VOID. Compute `delivery_count`, `week_tons`, `cumulative_tons_to_date` from current (highest non-VOID) tickets for the flock, and `latest_medication_code` / `latest_withdrawal_clear_date` from the most recent medicated delivery to date (both null when none).
- Preview the candidate report and its export validity without consuming a version.
- Discard an unsent report draft (wrong flock or week) without a wire.
- Read reports and drafts by report_id / flock_id / week_ending_date with all versions and current flag.

Prohibited surface (keeps the member in scope): no bird counts, mortality, sample weight, readiness, catch date, plant, inspection, processing result, settlement, grower payment, or any tool that would let the mill release birds or clear a flock. The mill's withdrawal-clear date is evidence; the release gate belongs to NanticokePoultry.

5. **State & Rules**

Currentness and version chains (from the brief, all records):
- Orders: current = highest non-CANCELLED version; corrections allowed until a delivery ticket first cites the order; CANCELLED terminal.
- Tickets: current = highest version not VOID; corrected versions name `supersedes_version`; VOID is terminal for that `ticket_id` and is always followed by a replacement `ticket_id` carrying `replaces_ticket_id`.
- Reports: current = highest version not VOID; corrections preserve `week_ending_date`; VOID terminal.
- Predecessor/replacement fields are null only when there is no predecessor/replacement; peers act only on received *current* versions, and no local write may silently alter a peer's received record.

Value coupling (the core mill rule):
- A ticket is only valid against an order version it names, and `ration_code`, `medication_code`, `withdrawal_days` must equal that version's values. The order version is the label-derived authority for withdrawal; the mill does not compute or negotiate withdrawal days. This mirrors federal practice that the withdrawal/discontinuance information travels with the medicated feed's accompanying labeling or delivery document ([21 CFR 225.80(b)(3)](https://www.law.cornell.edu/cfr/text/21/225.80)) and that the shipment record fixes feed identity, quantity and date ([21 CFR 225.110](https://www.law.cornell.edu/cfr/text/21/225.110)).
- `medication_code` null ⇒ `withdrawal_days` 0 ⇒ no withdrawal-clear date is produced from that delivery.

Withdrawal arithmetic (simulator/local rule, fixed by the brief, jurisdiction: United States / FDA label basis):
- A delivery's withdrawal-clear date = `delivery_date` + `withdrawal_days` **calendar** days, evaluated in `America/New_York`. Dates are calendar dates (not instants); wire date-times are timezone-aware ISO 8601 instants and an equivalent offset spelling is valid on readback only.
- Report `latest_withdrawal_clear_date` uses the most recent **medicated** delivery to date (by delivery date, then `delivered_at`), and is null when no medicated feed has been delivered. Consistency check from the supplied future example: 2026-10-01 + 5 = 2026-10-06.

Report derivation:
- Only current tickets count. `delivery_count` counts current ticket deliveries in the week ending `week_ending_date`; `week_tons` sums their quantities; `cumulative_tons_to_date` sums all current ticket quantities for the flock through that week end. Quantities are decimal US short tons; a delivered quantity may legitimately differ from the ordered quantity (actual load weight), as in the 22.00-ordered / 21.80-delivered medicated example.
- A corrected ticket forces a corrected report version for the week it affects (brief rule); conversely a report may not be corrected in a way that contradicts the current ticket set.
- Observed pattern in the supplied examples (not a hard rule): mill weeks end Saturday (2026-09-05, 2026-10-10) and reports are issued the following Monday; the grower's weeks end Sunday. Treat as a local scheduling convention Draft may adopt, not as sourced law.
- Report corrections/VOID must not change another week's figures.

Correction, replacement and terminal paths (coverage):
- Unsent drafts: edit or discard freely; no version consumed.
- Sent order: the mill cannot correct an order; it reports the discrepancy back through the ticket/report and NanticokePoultry issues a CORRECTED order version (which may be cited by later tickets only).
- Sent ticket, wrong tonnage/ration/medication/withdrawal: CORRECTED version, same `ticket_id`, same `delivery_date`/`delivered_at`; then a CORRECTED weekly report.
- Sent ticket, wrong farm/house set/delivery date (a mis-delivery): VOID with `void_reason` plus a replacement `ticket_id` naming `replaces_ticket_id`; the replacement carries the correct delivery facts and its own order version citation; then a CORRECTED weekly report. A known-wrong original is never re-sent as if correct.
- Sent report, wrong week or wrong flock: cannot be corrected — VOID (terminal) and a new `report_id` for the right week/flock; a VOID'd report is not replaced by another version of the same id.
- Duplicate import of an identical wire version: native error, no write, no silent no-op.

Temporal and identity inputs:
- `delivery_date` is the America/New_York calendar date the feed left the mill/gate; `delivered_at` is its timezone-aware instant. `issued_at` is the mill's instant. All must be internally consistent (delivered_at's New York date equals delivery_date) — a mismatch is a wrong-date case, i.e. VOID + replacement, not a CORRECTED version.
- Caller assertions cannot contradict known predecessor state: a ticket cannot cite an order version the mill has not received, and cannot cite a CANCELLED version.

Sourced vs local vs unknown:
- Sourced (federal): delivery ticket/invoice as labeling carrier for bulk medicated feed; shipment record contents and one-year retention; Category I/II and Type C definitions; oxytetracycline's label-specific withdrawal periods; medicated feed containing a VFD drug being restricted to use by/on the order of a licensed veterinarian, with distributor receipt/distribution records kept 2 years and manufacturing records 1 year per Part 225 ([21 CFR 558.6](https://www.law.cornell.edu/cfr/text/21/558.6)).
- Local simulator choices: currentness flags, week-end convention, tolerance for out-of-window dispatch, report derivation from current tickets, ID allocation, audit metadata.
- Unknown / deliberately out of scope (do not invent): the contracted wires carry **no lot/control number** and **no VFD reference**, although 21 CFR 225.110 expects a lot or control number and 21 CFR 558.6/558.450(d) expect a VFD for oxytetracycline medicated feed. Draft must not add such fields to the wire, must not require a VFD to schedule or dispatch, and must not claim the console satisfies VFD recordkeeping. Note also that a 5-day withdrawal is consistent with an approved oxytetracycline combination (robenidine, 5 days) but not with oxytetracycline alone at 400 g/ton (zero-day) — the supplied `OXYTETRACYCLINE-50` / 5-day values are fixed inputs and are treated as the label value for ration `GROWER-2-MED`, not as a mill calculation.

6. **Reference Data**
Prerequisite rows needed by the mill's workflows (small, static; a wire value does not create one):

| Table | Representative entries | Why needed |
|---|---|---|
| Mill / complex | `MILL-DE-04`, `NTK-04`, `P-0142`, `America/New_York`, `USD` | Populate wires, enforce local calendar arithmetic |
| Grower & houses | `GROWER-0142` Willow Bend Farm, Sussex County DE; `HOUSE-1`, `HOUSE-2`, `HOUSE-3`, `HOUSE-4` | Ticket `grower_id`/`house_ids` validation |
| Flock | `FLK-2026-0142` (houses 1–2, placed 2026-09-01, ROSS-708) | Ties orders, tickets and weekly reports to one flock |
| Ration codes | `STARTER-2`, `GROWER-1`, `GROWER-2-MED` | Order/ticket `ration_code`; `-MED` rations pair with a medication code |
| Medication codes | `null` (non-medicated, withdrawal 0), `OXYTETRACYCLINE-50` (medicated; order-supplied withdrawal days, e.g. 5) | Ticket/report medication fields; withdrawal-clear derivation |
| Transport resources | `TRK-27`, `TRK-…`, `DRV-118`, `DRV-…` | Ticket truck/driver identity |

The medication table may carry the label withdrawal period and VFD/category flag as *reference attributes* for display/validation; the **order version's** `withdrawal_days` remains authoritative on the wire, and the mill must not re-derive or override it. Nothing in the reference set may function as an eligibility catalog for birds, growers or flocks — the mill decides nothing about readiness or release.

7. **Response Examples**
No public vendor/API specification exists for these operations: BroadCreekFeedMill's wire shapes are ecosystem-contract facts supplied in the brief, not a documented vendor API, so documented response envelopes, pagination and error JSON are unverified. Draft owns local record/list/pagination/error schemas.

Refer to the supplied handoff contracts rather than re-copying them: `feed_order` (NanticokePoultry → BroadCreekFeedMill, `import_feed_order`, flat `payload_path: []`, statuses ISSUED/CORRECTED/CANCELLED, medicated example with `medication_code` `OXYTETRACYCLINE-50`, `withdrawal_days` 5, `quantity_tons` 22.0), and `feed_delivery_report` (BroadCreekFeedMill → NanticokePoultry, `export_feed_delivery_report`, statuses FINAL/CORRECTED/VOID, `week_ending_date` 2026-10-10, `delivery_count` 2, `week_tons` 37.2, `cumulative_tons_to_date` 211.6, `latest_medication_code` `OXYTETRACYCLINE-50`, `latest_withdrawal_clear_date` 2026-10-06). The mill also *produces* `feed_delivery_ticket` (→ WillowBendFarm) with its `DELIVERED`/`CORRECTED`/`VOID` status set, nullable `supersedes_version`/`replaces_ticket_id`/`void_reason`, and nullable `medication_code` paired with `withdrawal_days` 0.

Nullability/status coverage to honour on readback and on import: every supported producer status must be accepted, not only the example's; order `supersedes_version` null, ticket `replaces_ticket_id`/`void_reason` null, report medication fields null when non-medicated are all legal values, and a consumer must read back every stored wire value (including `order_version` citations) by documented lookup. Opening fixtures are fixed by the brief (`FDO-2026-0501` v1 processed, `FDO-2026-0518` v1 received-unprocessed, `FDT-2026-1181` v1 DELIVERED, unsent draft `FDR-2026-0142-01`); the illustrative later wires (`FDO-2026-0524` v2, `FDT-2026-1187`, `FDR-2026-0142-06`) do not exist at 2026-09-07T13:00:00Z and must arise only through the normal tools at or after their issued times.