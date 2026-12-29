## 1. Direction

**SupplyAlerts** — the supplier nonconformance alert desk of a fictional aerospace structures manufacturer (Kestrel Aerostructures, Wichita KS). It fills the *intake* gap of the SupplyChainTrace ecosystem: the only member that holds a supplier nonconformance report (NCR) with its receiving site, dated intake, severity/containment status, measured out-of-tolerance value and the case/change references recorded against it, and the only one through which an operator can discover the alert identifier that every downstream desk keys on.

## 2. Overview

The operator is a supplier quality engineer on the containment desk of Kestrel's Wichita receiving quality office, working one fictional case on Monday 2026-07-20 09:00 CDT (14:00 UTC). Two connected workflows run here: **(a) bounded queue triage** — find the alerts received at one receiving site inside a short date window, open the critical one, and lift the exact identifier set (alert id, item, lot, dimension, supplier site, case ref, change ref) that the change desk consumes verbatim; and **(b) decoy containment** — prove that a stale revision lead ("2204-4412-01 Rev B" in the alert's free text) belongs to a *closed 2025 alert* and not to the current case, and prove that the namesake legal entity has nothing in the case window. Both complete with this environment alone.

**Source basis and limitation.** Kestrel, its sites and its NCR/ECN/SUP identifiers are fictional; **no vendor product or public API specification exists for this operator**, and none is claimed. The record content and the triage/containment semantics are grounded in civil-aviation quality practice: SAE **AS9100D** (2016) clause 8.7 *Control of nonconforming outputs* (nonconforming product is identified, segregated/quarantined, dispositioned and its containment recorded), clause 10.2 *Nonconformity and corrective action*, and clause 8.5.6 *Control of changes* (changes reviewed, authorised and their effectivity recorded); SAE **AS9131** *Nonconformance Data Definition and Documentation*, which defines the standard nonconformance dataset (part number, batch/lot, quantity, serials, nonconformance description, disposition); industry **8D** practice (step D3 containment) for the open/contained/closed containment state; and the quality-notification practice familiar from SAP QM (supplier notification type Q3 alongside customer Q1 / internal Q2), where a notification has a header, an item/defect line and a status lifecycle. Units follow SI (1 mm = 1000 µm); dates are ISO 8601 and local times are America/Chicago (CDT = UTC−5, per the IANA tz database). Everything at the wire level — field names, response envelopes, error shapes, tool signatures — is a **simulator-local adaptation**, so Response Examples below are marked as local shapes, not vendor payloads.

**Scope / exclusions.** This member implements only: bounded alert-queue query, exact alert read, exact item+lot alert history read, and alert containment-status recording. It holds **no** engineering-change data, no inspection readings in µm, no where-used structure, no mailbox, no receipt register, and no approval status for supplier sites; it never enumerates its queue and never validates a `change_ref` against the change desk (isolated memory).

## 3. Entities

**SupplierAlert (NCR record)** — the member's only business record. Purpose: intake and triage of one supplier nonconformance, and the authoritative source of the `alert_id` and the identifier set carried downstream. Fields and constraints (types fixed; the shared handoff projection is the supplied contract and is referenced, not redesigned):

| Field | Type / unit | Constraint |
|---|---|---|
| `alert_id` | string, pattern `NCR-YY-NNNN` | unique; exact-match key (`NCR-26-0118`) |
| `receiving_site` | string code from the receiving-site table | required on intake; `WIC-01` is the only site in fixtures |
| `received_on` | ISO date, **local (CDT) receiving date** | required; never in the future relative to `current_time` |
| `severity` | enum `minor` \| `major` \| `critical` | required; intake judgement by the quality engineer |
| `status` | enum `open` \| `contained` \| `closed` | required; lifecycle in State & Rules |
| `item_number` | string, exact (`2204-4412-03`) | required; no revision embedded |
| `lot_code` | string, exact (`MC-24-0618`) | required; the `24` is Meridian's cell code, **not a year** |
| `supplier_site` | string code (`S-10392`) | required; recorded at intake, display only — carries **no** approval status |
| `supplier_name` | string, intake-time display snapshot (`Meridian Castings LLC`) | optional; not a lookup into any source-approval list |
| `defective_dimension` | string code from the dimension table (`DIM-07`) | required when the alert is dimensional |
| `measured_value` | decimal **mm**, 3 dp (`12.482`) | mm only — never µm; alerts and change notices quote mm |
| `nominal` / `lower_limit` / `upper_limit` | decimal mm (`12.500` / `12.490` / `12.510`) | copied from the dimension table at intake; display only, the alert desk does not adjudicate conformance |
| `serial_from`, `serial_to` | integers, inclusive (`1042`, `1057`) | `serial_to >= serial_from`; the ecosystem's `serials` string (`"1042-1057"`) is a *projection* of these |
| `suspect_configuration` | free text (nullable) | **opaque historical text; never parsed, never used as a join key, never surfaced as a `revision` field** |
| `defect_description` | free text | required |
| `case_ref` | string (`CASE-26-0074`) | nullable at intake; recorded once a containment case exists |
| `change_ref` | string (`ECN-2418`) | nullable; recorded against the alert as a *reference only* — existence/effectivity is unverified here |
| `contained_on`, `closed_on` | ISO date, nullable | set only by the containment transition |

**AlertReferenceEntry** — append-only audit child of an alert: `ref_type` (`case` \| `change`), `ref`, `recorded_on` (ISO date), optional `note`, optional `supersedes_ref`. The *current* `case_ref`/`change_ref` is the latest non-superseded entry, so a mistaken or superseded reference is **retired, not deleted** (AS9100D 8.7 / 10.2 evidence retention).

**AlertStatusEvent** — append-only child: `status`, `changed_on` (ISO date), `note`. Holds the intake event (`open`, 2026-07-16) and any containment/closure events; it is the record's containment evidence.

**Portable handoff (producer side, supplied contract).** The alert read must expose `alert_id`, `item_number`, `lot_code`, `defective_dimension`, `supplier_site`, `case_ref`, `change_ref` as plain strings so the operator can lift the brief's fixed payload `{"alert_id":"NCR-26-0118","item_number":"2204-4412-03","lot_code":"MC-24-0618","defective_dimension":"DIM-07","supplier_site":"S-10392","case_ref":"CASE-26-0074","change_ref":"ECN-2418"}` verbatim to the change desk. `serial_from/serial_to` are the local model; `serials` as a dashed string is emitted only where the ecosystem contract asks for it (BOM/receipts), never invented here.

## 4. Tools

No source endpoints exist to reproduce; the capabilities below are stated as workflow requirements with their preconditions, effects and refusals. Local names, signatures, defaults, pagination and envelopes are Draft's.

1. **Bounded queue query.** Inputs: `receiving_site` (required, exact code from the receiving-site table), `received_from` and `received_to` (required ISO dates, window rule below), optional `supplier_site` (exact code filter). Effect: returns bounded summary rows — `alert_id`, `received_on`, `severity`, `status`, `item_number`, `lot_code`, `supplier_site`, `case_ref` — for alerts whose `received_on` falls in the window at that site, filtered by supplier site when supplied. Refusals: missing/blank site; unknown site code; `received_to < received_from`; window wider than 14 calendar days; wildcard characters in any string argument — all with **one generic validation message that never hints whether adjacent records exist**. Zero matches is a **success with an empty list**, not an error (this is how the namesake is proven absent). No "all alerts" form, no unfiltered form, no page-through-the-universe form.
2. **Exact alert read.** Input: `alert_id` (exact). Returns the full record of §3 with `suspect_configuration`, `measured_value`, serials, reference history and status history. Unknown id → generic not-found. This is the operation that yields the downstream identifier set.
3. **Exact item + lot alert history read.** Inputs: **both** `item_number` and `lot_code`, exact; no wildcard, no blank, no single-field form. Returns up to a small cap of summary rows for *all* intake dates, including closed records. Purpose: the stale-lead and exclusion check — `2204-4412-01` + `MC-24-0577` returns the closed 2025 alert; `2204-4412-03` + `CP-25-0314` returns an empty list. Refusals are identical for "malformed" and "would also be about the real case", so a near key learns nothing.
4. **Containment status transition.** Inputs: `alert_id`, target `status`, `occurred_on` (ISO local date), `note` (required for `contained` and `closed`). Preconditions/effects per State & Rules; identical re-submission is an idempotent success; illegal transition → refusal naming the current status only (which the operator already saw).
5. *(Optional, only if Draft wants a reference-correction path)* **Record/supersede a case or change reference** on an alert: append a new `AlertReferenceEntry` with a mandatory note when it differs from the current value; identical re-record is idempotent. Not required by the shared workflow — `change_ref` was already recorded on 2026-07-17 before opening, so the operator only reads it. Do **not** add general update/delete tooling for the alert.

## 5. State & Rules

**Clock and time.** Opening `current_time` = 2026-07-20T14:00:00Z = 09:00 CDT; every member's default clock is that instant. `received_on` and all `changed_on`/`contained_on`/`closed_on` values are **local CDT dates** (America/Chicago, UTC−5, per IANA tzdb); do not render or compare them as UTC instants. No date may be later than the local date of `current_time`, and no event date may precede the alert's `received_on`. No clock skew, no "process-early" tolerance.

**Window rule.** `received_to − received_from` must be ≥ 0 and ≤ 13 days, i.e. at most 14 calendar dates inclusive (the workflow's 2026-07-13 → 2026-07-17 is 5 dates). The filter is on local `received_on` of the alert's own intake.

**Status lifecycle (containment, 8D D3 analogue; AS9100D 8.7).** `open → contained → closed`. `contained` requires a `case_ref` and a note; `closed` requires prior `contained`, a closure note, and `contained_on ≤ closed_on ≤ today`. `closed` is terminal in `SupplyAlerts` (no reopen tool); a wrong closure is corrected by appending a corrective status event only if Draft decides the escape is exercised — otherwise leave it out and let the record stand as evidence. Setting the status it already has is a no-op success. **Seed:** NCR-26-0118 `open`; NCR-25-0442 `closed` (closed 2025-09-19).

**Revision is not an alert fact.** The alert desk holds no authoritative revision; the only revision-like text is `suspect_configuration`, which for NCR-26-0118 is the stale `"2204-4412-01 Rev B"` (last year's wording). Rule: the alert read must not expose a `revision` or `approved_source` field, must not validate or "fix" that text, and must not resolve it. The operator retires the lead at the change desk; the alert only proves the text existed at intake.

**Units.** Alerts and change notices quote **mm** with 3 decimals; `SupplyInspections` stores **µm** (1 mm = 1000 µm, SI). DIM-07 limits: nominal 12.500 mm, LSL 12.490 mm = 12490 µm, USL 12.510 mm = 12510 µm. No member converts; only the operator does.

**Reference recording is not verification.** `change_ref`/`case_ref` are strings recorded against the alert (ECN-2418 recorded 2026-07-17, the day it was published). `SupplyAlerts` never confirms that the change or case exists, never reads another member, and must refuse to claim it did. The operator's authority for "this is the current revision" comes only from the change desk.

**Isolation and refusal ethics.** One memory; no peer reads; no `list_all`, no wildcard/blank lookups, no bulk export, no cross-member mirror. Empty results are silent successes. Validation refusals are verbatim-identical regardless of whether the rejected key is near a real record, so the near-match (`2204-4412-03` at S-20771, lot CP-25-0314), the namesake (`S-11902`) and the plating site (`S-45011`) cannot be probed into existence.

**Correction coverage.** (i) Mistaken case/change reference recorded on an alert → superseded by a new `AlertReferenceEntry` with a note, old entry retained, `recorded_on` preserved. (ii) Mistaken receiving date or site typed into intake → an alert exists only once accepted; a queued-but-unsent intake draft does not exist in memory and is not returned by any query (an unsent triage note is absent, not silently fabricated). (iii) Stale free text → markable as superseded by note only, never rewritten and never used downstream. (iv) Wrong status date → refused, not clamped.

**Brief conflict (reported explicitly).** The ecosystem workflow's step 1 states that one query for alerts received at WIC-01 between 2026-07-13 and 2026-07-17 returns *two* records — NCR-26-0118 and the closed 2025 alert NCR-25-0442. The fixed exclusion table dates NCR-25-0442's closure to 2025-09-19, so no July-2026 received-date window can contain it. **Resolution used here:** both fixtures and the ≤14-day window rule are kept exactly; the July window returns only NCR-26-0118, and NCR-25-0442 (obsolete substitute, lot MC-24-0577, closed 2025-09-19) is reached through the exact item+lot read — tool 3 — which is the natural stale-lead check anyway. If the single-query-two-row reading is mandatory, either the 14-day window rule or the 2025 date must change; this report does not weaken either.

## 6. Reference Data

Only what the alert desk needs to bind its own inputs. All values are simulation-local fixtures at the shared opening instant; nothing here is an eligibility or approval judgement.

**Receiving sites** (satisfies the mandatory `receiving_site` argument)
| Code | Name | Location |
|---|---|---|
| WIC-01 | Kestrel Wichita receiving dock | Wichita, KS |

**Supplier sites observed at intake** (display names only — explicitly *not* an approved-source register)
| Code | Name | Note |
|---|---|---|
| S-10392 | Meridian Castings LLC | Wichita KS; supplier site on NCR-26-0118 |
| S-30418 | Apex Heat Treat | Tulsa OK; recorded downstream, no alert of its own |
| S-20771 | Calder Precision | Newton KS; second source — near-match only |
| S-11902 | Meridian Castings Ltd. | Springfield MO; **namesake legal entity** — no alert in the case window |
| S-45011 | Northline Plating | Wichita KS; unaffected process site |

**Dimension reference** (needed so `measured_value` is read against real limits, mm)
| Code | Description | Nominal | LSL | USL | Unit |
|---|---|---|---|---|---|
| DIM-07 | Pin shank diameter | 12.500 | 12.490 | 12.510 | mm (12490/12510 µm in the inspection lab) |

**Enums** — `severity`: minor / major / critical (NCR-26-0118 = critical). `status`: open / contained / closed.

**Seed alerts** (2 rows; opening state only — neither acknowledgment nor downstream event is pre-seeded)
| alert_id | received_on | receiving_site | severity | status | item_number | lot_code | supplier_site | defective_dimension | measured mm | serials | case_ref | change_ref | suspect_configuration |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| NCR-26-0118 | 2026-07-16 | WIC-01 | critical | open | 2204-4412-03 | MC-24-0618 | S-10392 | DIM-07 | 12.482 | 1042-1057 | CASE-26-0074 (recorded 2026-07-16) | ECN-2418 (recorded 2026-07-17) | "2204-4412-01 Rev B" (stale) |
| NCR-25-0442 | not fixed by the brief — choose a 2025-09 date ≤ 2025-09-19 | WIC-01 | Draft choice (not fixed) | closed, closed 2025-09-19 | 2204-4412-01 | MC-24-0577 | S-10392 | DIM-07 (Draft choice) | conforming as recorded (Draft choice) | Draft choice | Draft choice / null | null | Rev-B-era wording (Draft choice) |

Unverified/locally chosen: NCR-25-0442's receiving date, severity, case reference, serial range and measured value are **not** fixed by the brief; keep any choice consistent with "closed 2025-09-19, obsolete substitute, would have shown conforming". No alerts exist for S-11902, S-20771 or S-45011 in the 2026-07-13…17 window (fixture fact used for independent exclusion checks).

## 7. Response Examples

**Limitation:** there is no published vendor specification for this fictional operator, so no source response shapes can be reproduced. The shapes below are **simulator-local proposals** for Draft to accept or replace; only the business fields, enums, units and dates above are binding, and the downstream payload is the brief's fixed contract (referenced in §3, not restated).

Alert read (local proposal) — note omitted-not-null discipline: `contained_on`/`closed_on` are `null` until the event occurs; `suspect_configuration` is free text and is the only revision-like value.

```json
{
  "alert_id": "NCR-26-0118",
  "receiving_site": "WIC-01",
  "received_on": "2026-07-16",
  "severity": "critical",
  "status": "open",
  "item_number": "2204-4412-03",
  "lot_code": "MC-24-0618",
  "supplier_site": "S-10392",
  "supplier_name": "Meridian Castings LLC",
  "defective_dimension": "DIM-07",
  "measured_value": {"value": 12.482, "unit": "mm", "nominal": 12.5, "lower_limit": 12.49, "upper_limit": 12.51},
  "serial_from": 1042,
  "serial_to": 1057,
  "quantity": 16,
  "suspect_configuration": "2204-4412-01 Rev B",
  "defect_description": "Pin shank diameter below lower limit on all sampled parts.",
  "case_ref": "CASE-26-0074",
  "change_ref": "ECN-2418",
  "references": [
    {"ref_type": "case", "ref": "CASE-26-0074", "recorded_on": "2026-07-16", "supersedes_ref": null},
    {"ref_type": "change", "ref": "ECN-2418", "recorded_on": "2026-07-17", "supersedes_ref": null}
  ],
  "contained_on": null,
  "closed_on": null,
  "status_history": [{"status": "open", "changed_on": "2026-07-16", "note": "intake from receiving inspection"}]
}
```

Bounded queue row (compact projection, no free text in summaries):

```json
[{"alert_id": "NCR-26-0118", "received_on": "2026-07-16", "severity": "critical", "status": "open",
  "item_number": "2204-4412-03", "lot_code": "MC-24-0618", "supplier_site": "S-10392", "case_ref": "CASE-26-0074"}]
```

Refusal / empty behaviour (shape for Draft): the window query `WIC-01, 2026-07-13…2026-07-17, supplier_site=S-11902` returns `[]` with success; the exact item+lot read `2204-4412-01 / MC-24-0577` returns the single closed 2025 summary; a malformed, blank, wildcard or oversized-window request returns one generic validation error that is byte-identical for near and far keys and discloses nothing about which records exist.