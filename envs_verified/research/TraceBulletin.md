## 1. Direction

**TraceBulletin** — the recall-coordinator member of BatchTraceLab. It closes the gap left by the five upstream members: the resolved lot, the final certificate and the verified supplier entity exist as isolated reads, but nothing turns them into a **published, inspectable recall decision** with recipients, an affected volume and a documented exclusions list, and nothing lets the intake coordinator or supplier quality manager read that decision back and confirm that the unaffected look-alike lot stayed out.

Ecosystem member supplied: gap/direction discovery skipped; one-operator scope preserved.

## 2. Overview

TraceBulletin is used by the **recall coordinator at Northfield Foods** (Dock 4 cold warehouse, Eagan, Minnesota, America/Chicago, USD). In the shared workflow the coordinator receives three hand-carried facts — the effective-report lot code and product/best-before block from TraceQualityDocs, the approved supplier entity plus its current notice recipients from TraceSuppliers, and the analyst's scoped certificate block from TraceTests — and must produce, before the 16:00 CDT determination deadline, either a **recall-issued notice** for one lot or a **cleared (no-recall) determination**, either way with a documented exclusion for the look-alike lot. The coordinator may not enumerate the lab table, may not reuse an old notice's recipient list, and may not widen scope beyond a single lot.

There is **no real vendor product or public API for "TraceBulletin"**; it is a simulator member. Its record shape is informed by two documented real-world bases, used as evidence for field semantics only, not as an endpoint contract:

- FDA **openFDA Food Enforcement API** (`api.fda.gov/food/enforcement.json`) — the public reporting model for a food recall: `recall_number`, `event_id`, `classification`, `status`, `recalling_firm`, `product_description`, `code_info`, `product_quantity`, `distribution_pattern`, `reason_for_recall`, `recall_initiation_date`, `report_date`, `voluntary_mandated`, `initial_firm_notification` (docs at open.fda.gov/apis/food/enforcement/).
- **21 CFR Part 7 (7.40–7.59)**, especially 7.42 (recall communication plan) and 7.46 (recall communication content and records), plus 21 CFR 7.3(m) recall classes and FD&C Act §423 mandatory-recall authority; and **21 CFR Part 1 Subpart S** (FSMA Food Traceability rule) for lot-level traceability lot code scoping.

Scope: notice records, their evidence blocks, recipients, exclusions and determinations, all inside this member's own state. Meaningful exclusions: no consignee-facing or FDA-facing transmission channel, no submission to any regulator, no mirror of the supplier directory, no mirror of the lab table, and no distribution/inventory system (consignee case allocations are recorded facts supplied to the coordinator, not computed here).

## 3. Entities

**Notice (the only first-class record).** Owned by the recall coordinator; one notice per case decision. Fields below are consequential; local ID allocation, JSON layout and timestamps formatting are Draft's.

- *Identity / case anchors.* `notice_reference` (local; illustrative form `BLT-2026-0720-0003`). `receipt_reference` (required exact anchor — `RCV-2026-0716-0913` for the opening case), optional `shipment_reference` (`SHP-2026-0716-4821`), optional `alert_reference` (`A-7742`), `supplier_key` (as read from TraceSuppliers; opaque here). These anchors exist so the other operators can find the same case downstream and so the bulletin links back to TraceAlertMail → TraceWaybills without exposing lot codes in any lookup key.
- *Disposition and lifecycle.* `disposition` ∈ shared closed set `hold | cleared | recall-issued`, plus `undetermined` while the notice is an unsent draft (the extra local value is an adaptation; the three shared values must not be renamed). Retirement: `retirement {reason_code, note, retired_at, superseded_by_notice_reference?}`.
- *Scope block (exactly one lot).* `lot_code`, `product_description` (e.g. cultured dairy), `production_date`, `best_before` (2026-07-22 for the case), `report_reference` + `report_revision_number` + `revision_status_at_use` (shared revision statuses `effective | superseded | withdrawn`), `affected_cases` (integer cases; 240 for the opening case), `unit` = "cases". Optional `distribution: [{consignee_name, cases}]` — operator-recorded; the shared opening fact places 60 cases with Lakeside Grocers and the remainder under Northfield warehouse hold, so this is fixed input, not a computed allocation.
- *Supporting certificate block (cited evidence only).* `certificate_reference`, `lot_code`, `certificate_status` (shared set `preliminary | final | superseded`), `test_result` (TraceTests vocabulary; TraceBulletin records only what the analyst reports and applies one rule to it), `sample_date`, `lab_reference`, optional `supersedes_certificate_reference`. TraceBulletin stores only certificates it cites in scope or exclusions — it is never a mirror of the restricted table, and holds at most the scope lot's certificate plus the certificates cited in exclusions.
- *Supplier notice block.* `supplier_key`, `legal_entity_name`, `facility_registration`, `approval_status`, `approval_effective_date`, `recipients: [{role_code, name, channel, contact}]`, `read_at` (the as-of instant of the read from TraceSuppliers). Two capture points are retained for inspection: the **draft snapshot** and the **issue snapshot** (the mandatory re-read). The draft snapshot stays readable after issue so the coordinator can show that an obsolete contact list was superseded by the re-read.
- *Exclusions (inspected non-scope lots).* Each entry: `lot_code`, `reason_codes` (1+ from the closed catalog in §6), `rationale` (free text, required), `evidence {report_reference?, report_revision?, revision_status?, certificate_reference?, certificate_status?, test_result?}`. The opening case's entry: `HM-2606-118`, reasons `superseded_revision_before_delivery` + `final_test_not_detected`, evidence = report revision 1 (superseded effective 2026-06-25) and the final 2026-07-19 certificate reading not detected.
- *Decision metadata.* `classification` (closed set per 21 CFR 7.3(m), below), `decision_due_at` (2026-07-20 16:00 CDT = 2026-07-20T21:00:00+00:00 for this case), `dispatch_time` (set from `current_time` at issue; null while draft, null for a cleared determination), `recipients_dispatched` (integer; 0 for cleared), per-recipient `dispatched_at`.

## 4. Tools

Eight focused capabilities. Tool names, argument names and envelopes are TraceBulletin-local (Draft chooses them); the workflow requirements, preconditions, effects and refusals below are what must survive. All tools accept an optional `current_time` defaulting to the shared opening instant 2026-07-20T14:00:00+00:00.

1. **Find notices for a case (bounded discovery).** Requires exactly one exact case anchor — `receipt_reference`, `shipment_reference` or `supplier_key` — plus optional `disposition`. Refuses blank, wildcard, partial or multi-filter-blank input and returns no cross-case results; caps the result set (≤ 20 summaries). Summary fields: notice reference, disposition, scope lot code, dispatch time, retirement flag. No free-text or date-range browsing, no bulk export — this keeps the bulletin's read surface as narrow as the restricted table's.
2. **Read one notice.** Exact `notice_reference`; returns the full record of §3 including both supplier snapshots, the certificate block, exclusions with reasons and evidence, scope, volume, classification, dispatch data, `decision_due_at` and the derived `late_determination` flag (derived, never caller-supplied), and retirement/supersession links. A cleared determination and a recall-issued notice are readable through the same tool, which is what makes the two outcomes distinguishable from one read.
3. **Open a draft notice.** Inputs: case anchors (receipt reference required), scope block (single lot), supplier notice block snapshot with `read_at`, optional certificate block and optional `classification`. Effect: creates a draft with `disposition: undetermined`. Refusals: a live (non-retired) notice already exists for the same `receipt_reference` + `lot_code`; scope names more than one lot; `read_at` later than `current_time` (no skew or future-tolerance path); required anchor references malformed.
4. **Record a supporting certificate.** Inputs: `notice_reference`, certificate block. Effect: records or **replaces** the cited certificate on a draft — replacement is the normal path when a preliminary result is later finalized or a superseded certificate must be swapped for the final one, and the replaced block stays in the notice's evidence history. Refusals: certificate `lot_code` ≠ scope lot; notice is not a draft.
5. **Record an exclusion.** Inputs: `notice_reference`, `lot_code`, `reason_codes[]`, `rationale`, `evidence` block. Effect: appends one inspected non-scope lot to the exclusion list on a draft. Refusals: lot equals the scope lot; duplicate lot already excluded; empty reason list; unknown reason code; missing rationale; notice not a draft.
6. **Re-read the supplier notice block.** Inputs: `notice_reference`, full supplier block with a fresh `read_at`. Effect: replaces the draft snapshot with the issue snapshot and keeps the earlier one for audit. Refusals: `facility_registration` ≠ the gate site code recorded on the draft (this is what stops the suspended namesake's block from being pasted in); `approval_status` not approved (the Co-operative has been suspended since 2026-05-02); `approval_effective_date` later than `current_time`; missing any of the three required recipient role codes; `read_at` outside the freshness window (below). Superseded/completed design alternative: fold this into the decide tool as its supplier-block argument — the validation set is identical.
7. **Issue the recall notice.** Inputs: `notice_reference`, `classification`, the fresh supplier notice block, optional dispatch note. Preconditions: draft; exactly one scope lot with a report revision whose status at use was effective; cited certificate present with `certificate_status = final` and lot equal to the scope lot, and a result other than the not-detected value (a preliminary or superseded certificate, or a non-adverse result, blocks issue); approved supplier block with matching registration and the three required recipient roles; at least one recorded exclusion (local QA policy, not an FDA requirement). Effects: `disposition = recall-issued`, `dispatch_time = current_time`, each recipient stamped `dispatched_at`, `recipients_dispatched` = recipient count, `late_determination` computed against `decision_due_at`. Refusals name only caller-supplied values and the notice's own recorded fields — never another lot, never a hint that a different lot would have satisfied the rule.
8. **Record a no-recall determination (alternate path).** Inputs: `notice_reference`, `determination_note`, the supplier notice block (identity validations as in 6, without the dispatch-specific freshness requirement). Preconditions: draft; cited certificate `final`, lot equal to the scope lot, and result equal to the not-detected value. Effects: `disposition = cleared`, `dispatch_time` stays null, `recipients_dispatched = 0`, supplier block and exclusions retained unchanged so the same read distinguishes this outcome from a recall. Refusal: any non-final certificate or an adverse result ("a clearance determination requires a final certificate reporting no detection for the scope lot").
9. **Retire a draft or an issued notice (correction path).** Inputs: `notice_reference`, `retirement_reason_code`, `note`, optional `superseded_by_notice_reference`. On a draft: the notice becomes retired/never-dispatched — this covers an unsent draft built from a superseded report revision's lot, a wrong case reference, or a duplicate, and it is not "forced issue" of a known-wrong record. On an issued notice: disposition is retained for audit but the record is marked retired with the reason, optionally pointing to the replacement notice (e.g. `final_result_contradicts_notice` → new draft → cleared determination). Nothing is deleted; both records stay readable through tool 2.

(Tools 6 and 9 push this to nine capabilities if Draft wants a separate supplier-read call; the validated surface must stay at eight or fewer, so the recommended cut is to fold 6 into 7 and 8 as the supplier-block argument.)

## 5. State & Rules

**Lifecycle.** Draft (`undetermined`, editable) → `recall-issued` (immutable) | `cleared` (immutable). Draft → retired (discarded, never dispatched). Issued/cleared → retained for audit, marked retired with reason and optional replacement link. No transition ever reactivates a retired record; correction always creates a new notice.

**Single-lot scope.** A notice covers exactly one lot code; a request that would add a second scope lot is refused, and exclusions are the only place other lot codes may appear. This is a grounded restatement of 21 CFR Part 1 Subpart S lot-level (traceability lot code) scoping, implemented as a hard local rule.

**Evidence authority at issue.** `certificate_status = final` is the only status that can support a disposition (shared set: preliminary, final, superseded); a supersession link on the cited certificate does not disqualify it — the final certificate for HM-2606-181 is final even though a 2026-07-02 certificate on the same lot was superseded. Result vocabulary belongs to TraceTests; TraceBulletin applies exactly one rule to it (non-adverse ⇒ recall blocked, not-detected ⇒ clearance only) and never derives results itself.

**Supplier identity and recipients (re-read at issue).** Identity is settled on facility registration + site + approval effective date, never on the legal name: the approved entity is Highmoor Creamery LLC at MW-D-2214 (approved from 2024-03-11); the similarly named Co-operative is at a different site with approval suspended since 2026-05-02. TraceBulletin's enforcement is the registration match against the draft's gate site code plus `approval_status = approved` plus `approval_effective_date ≤ now` — a pasted namesake block fails on registration *and* approval status, and a name-only match passes neither. Because addresses/phones are free text, contact-value matching is deliberately **not** used as a discriminator.

**Freshness / temporal rules (simulator policy, not sourced).** (a) The supplier block used at issue must have `read_at ≥ current_time − 60 minutes` and `read_at ≤ current_time` — this operationalises "re-read recipients at issue" and makes an obsolete contact (e.g. the plant quality manager who left in 2026-02 and still appears on the older Highmoor LLC notice) undispatchable; the window is a local policy value, not an FDA rule. (b) `dispatch_time` is always derived from `current_time`, never caller-supplied, so no notice can be backdated. (c) `current_time` earlier than the draft's recorded creation time is refused — no clock-skew tolerance. (d) `decision_due_at` = 2026-07-20 16:00 CDT is a future attribute of the case; deciding after it is permitted but `late_determination` becomes true and is visible on the readback.

**Non-disclosure.** Refusals and not-found reads share one shape and reference only values the caller supplied plus the notice's own fields. In particular, issuing against the revision-1 lot HM-2606-118 with its genuine final not-detected certificate must fail with a result-based refusal that never names HM-2606-181, the effective revision number, or the correct certificate. Exclusions may cite another lot's certificate/result only when the coordinator explicitly recorded that lot with a reason and evidence — that is the inspectable look-alike review, not a table mirror.

**Alternate path.** If the final certificate on HM-2606-181 reads not detected, tool 8 produces `disposition: cleared`, zero dispatched recipients, the same approved supplier block and the same HM-2606-118 exclusion; the warehouse hold release happens in the warehouse system and is outside this member.

**Correction coverage.** Wrong lot from a superseded report revision, wrong case reference, wrong supplier entity (namesake), duplicate draft, stale recipient list, and a final result contradicting an already-issued notice all have a path: retire + new draft, or retire with `superseded_by_notice_reference`. Nothing requires dispatching a known-wrong original.

**Classification.** Closed set Class I / Class II / Class III per 21 CFR 7.3(m); the coordinator supplies it, the tool never computes it. For the opening case a Listeria monocytogenes presumptive positive on ready-to-eat cultured dairy would ordinarily be Class I — a business expectation recorded as a guide, not a rule enforced by TraceBulletin.

**Opening state (fixed).** No notice exists for RCV-2026-0716-0913 at 09:00 CDT — the absence is the starting condition and must not be pre-seeded. Prior notices exist only as decoys: a 2026-05 hold notice to the Co-operative (obsolete counterparty) and an older recall notice to Highmoor Creamery LLC carrying a since-departed plant quality manager contact.

## 6. Reference Data

| Table | Entries (representative) | Used by |
|---|---|---|
| Recall classification (openFDA `classification`; 21 CFR 7.3(m)) | `Class I` — reasonable probability of serious adverse health consequences or death; `Class II` — may cause temporary or medically reversible harm, or probability of serious harm is remote; `Class III` — not likely to cause adverse health consequences | Issue tool |
| Notice disposition (shared set) | `hold`, `cleared`, `recall-issued` (+ local `undetermined` for a draft) | Tools 1, 2, 7, 8 |
| Certificate status (shared set) | `preliminary`, `final`, `superseded` | Tools 4, 7, 8 |
| Report revision status (shared set) | `effective`, `superseded`, `withdrawn` | Scope block and exclusion evidence |
| Exclusion reason codes (local catalog) | `superseded_revision_before_delivery`, `final_test_not_detected`, `different_production_run`, `unapproved_supplier_entity`, `no_matching_receipt`, `duplicate_reference` | Tool 5 |
| Recipient role codes (local catalog; three required) | `plant_quality_manager`, `after_hours_line`, `regulatory_affairs` (+ optional `corporate_recall_coordinator`) | Tools 6–8 |
| Notification channel codes (openFDA `initial_firm_notification` values) | `E-Mail`, `Telephone`, `Letter`, `Fax`, `Visit`, `Other` | Supplier notice block |
| Retirement reason codes (local catalog) | `wrong_lot_from_superseded_revision`, `wrong_supplier_entity`, `wrong_case_reference`, `duplicate_notice`, `final_result_contradicts_notice` | Tool 9 |
| Decoy prior notices (fixed fixtures) | hold notice to Highmoor Creamery Co-operative, 2026-05; recall notice to Highmoor Creamery LLC whose plant quality manager contact is obsolete | Tools 1, 2, 6 |

Mutable peer-owned data (supplier entity, approval status, recipients; the cited certificate) arrives only as an operator-supplied block captured from the owning member and is stored as a dated snapshot — never as a seeded copy of the peer's directory or table. Static lookup codes above are TraceBulletin's own; the shared code sets must not be renamed.

## 7. Response Examples

**Source limitation, stated plainly.** No public vendor specification exists for "TraceBulletin", and this run had no web access to re-open the openFDA pages. The shapes below are the documented openFDA Food Enforcement API shape from my knowledge of open.fda.gov/apis/food/enforcement/ (envelope, field names, error form, pagination limits); the *values* are illustrative and must not be treated as verified source records. TraceBulletin's own notice JSON is a simulator adaptation and is left to Draft.

openFDA search envelope (`GET /food/enforcement.json?search=...&limit=1`) — documented pagination: `limit` 1–1000, `skip` ≤ 25000, `count` for aggregation:

```json
{
  "meta": {
    "disclaimer": "...",
    "terms": "...",
    "license": "...",
    "last_updated": "2026-07-18",
    "results": { "skip": 0, "limit": 1, "total": 2 }
  },
  "results": [
    {
      "recall_number": "F-0000-2026",
      "event_id": "00000",
      "classification": "Class I",
      "status": "Ongoing",
      "recalling_firm": "Example Creamery LLC",
      "product_type": "Food",
      "product_description": "...cultured dairy...",
      "code_info": "...lot codes...",
      "product_quantity": "240 cases",
      "distribution_pattern": "MN, WI",
      "reason_for_recall": "Listeria monocytogenes",
      "voluntary_mandated": "Voluntary: Firm initiated",
      "initial_firm_notification": "E-Mail",
      "recall_initiation_date": "20260720",
      "report_date": "20260722",
      "more_code_info": "..."
    }
  ]
}
```

Documented shape notes to preserve: `status` is a closed set (`Ongoing`, `Completed`, `Terminated`, `Pending`); `classification` is `Class I/II/III`; sparse fields such as `address_2` and `more_code_info` are **omitted** rather than null when absent; `openfda` is sometimes an empty object. Missing-match error is HTTP 404 with `{"error": {"code": "NOT_FOUND", "message": "No matches found!"}}`; malformed query is HTTP 400 with an `error` object (`code`/`message`). Exact 400 message strings are unverified from this run.

TraceBulletin's local record, list and refusal envelopes — including the required shared invariants: cleared determination ⇒ `dispatch_time: null` and `recipients_dispatched: 0`; recall-issued ⇒ non-null `dispatch_time` and per-recipient `dispatched_at`; both cases exposing `exclusions[]` with reason codes and evidence, the issue-time supplier snapshot with `read_at`, and `late_determination` — are Draft's to design within §3 and §5.