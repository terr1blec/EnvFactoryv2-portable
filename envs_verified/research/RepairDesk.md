## 1. Direction

RepairDesk — the meter-shop maintenance planner's work-order system at a municipal utility, where a failed calibration certificate is received as a claim, exactly one repair order is opened against that certificate version, the repair disposition and completion evidence are recorded, and the order is closed only against a superseding PASS certificate that names the same meter and order lineage.

## 2. Overview

RepairDesk implements the maintenance half of the MeterLab workflow: a planner for the meter shop of a municipal electric utility receives calibration certificate version 1 with FAIL standing from the bench, opens one repair order keyed to that certificate version, records disposition and completion evidence, and later closes the order only when a superseding PASS certificate names the same meter and the same repair order. **No verifiable public API specification exists for this member.** The product is not a named vendor system (unlike, e.g., a payment or carrier API), so there is no OpenAPI/Swagger document, SDK, or documented response envelope to reproduce; the business semantics below are grounded in electricity-metering standards (ANSI C12.20 accuracy classes, ANSI C12.1 metering code) and in enterprise asset/maintenance management practice for order lifecycle (completion separated from closure), and everything about wire shapes, local identifiers, and status vocabularies is left to Draft as a simulator adaptation. Scope notes: the certificate is a **peer-owned, immutable record that arrives by a documented intake path** — RepairDesk mirrors it as a claim and never re-grades, edits, or re-issues it; meter accuracy computation, test-point tables, and supersession issuance live in CalibrationBench and are out of scope; extraction versions and quality flags live in ReadingArchive and appear here only as upstream context carried on the certificate claim. Excluded: parts inventory, crew dispatch, scheduling, customer billing adjustments, and meter master-data maintenance.

## 3. Entities

**ReceivedCertificateVersion** (peer-owned calibration certificate, locally mirrored as received evidence — *simulation adaptation*, since CalibrationBench's own publication channel is not observable from this environment). Immutable once recorded; a new version is a new record, never an edit.
- `certificate_ref` (opaque string emitted by the bench; the shared workflow fixes only that versions exist and that the planner retrieves them "by reference" — treat format as peer-defined, do not invent a numbering scheme for the peer).
- `version` (integer ≥ 1). Identity of a certificate version = (`certificate_ref`, `version`). Shared workflow fixes the opening case's two versions as 1 (FAIL) and 2 (PASS, superseding).
- `meter_serial` = `M-44871`; `account` = `SVC-20418`; `case_ref` = `BD-2026-0719` (fixed shared values; carried as strings, no local identifier is shared between members).
- `accuracy_class` = `CL-0.5`; `tolerance_percent` = `0.5` (±0.5%). Class designation follows ANSI C12.20 class 0.5 equipment ratings; ANSI C12.1 governs test procedure and records. The brief's specific test-point set (5 / 50 / 100 % of rated load) is a **local/shared choice**, not a verbatim reproduction of an ANSI test-point table.
- `standing` ∈ {`PASS`, `FAIL`} (closed, shared).
- `failed_test_points`: ordered list of `{test_point_code ∈ {TP-5, TP-50, TP-100}, error_percent (float, percent of reference energy, signed or absolute per bench)}`; empty for PASS, non-empty for FAIL. On the opening case: TP-50 and TP-100 with the bench's measured errors beyond ±0.5%.
- `repair_order_ref` (nullable string). Present on a superseding certificate that names the repair order lineage; the shared workflow requires that version 2 name `RO-2026-0719-01`.
- `issued_at` (instant, America/Chicago, CDT/UTC-5 in July), `received_at` (instant recorded locally).
- Local derived fields (RepairDesk-only, *adaptation*): `currency_status` ∈ {`CURRENT`, `SUPERSEDED`, `WITHDRAWN`} computed locally from the highest received version in the family, never sent back to the bench. Withdrawal is a bench act; locally it can only be learned from a further claimed record and is therefore **unverified** — see State & Rules.

**RepairOrder** (`RO-…`). Created only from a FAIL certificate version; carries an immutable "justifying" link so a later supersession cannot silently rewrite maintenance history.
- `ro_ref` — the shared workflow fixes the opening value `RO-2026-0719-01` (pattern `RO-{case-date-suffix}-{sequence}`); ID allocation is otherwise Draft's choice.
- Immutable after creation: `originating_certificate_ref`, `originating_certificate_version`, `meter_serial`, `account`, `case_ref`, `accuracy_class`, `opened_at`, `opened_by` (local operator identity).
- Mutable while open: `status`, `disposition_code`, `work_performed` (free text), `completion_evidence` (text plus optional local reference such as a seal or part number), `completed_at`, `completed_by`.
- Set at closure, never rewritten: `closed_at`, `closed_by`, `closing_certificate_ref`, `closing_certificate_version`. After closure both the originating version and the closing version remain readable on the order.
- `void_reason`, `voided_at`, `voided_by` on the correction path.
- Uniqueness: at most one non-void order per meter per dispute case (equivalently, per failed certificate family) — the shared workflow says "exactly one repair order per meter certificate."

**OrderEvent** (append-only audit record): `{at, actor, event_type, from_status, to_status, certificate_ref, certificate_version, note}`. This is the record of *when* the closure decision was made and on which evidence; it is local audit metadata, not part of any shared payload.

## 4. Tools

No vendor endpoints are reproduced. Capabilities the workflow requires, with established inputs, preconditions, effects, and refusals:

**4.1 Certificate intake (discovery of the reference the workflow uses).** Records a *claimed* calibration certificate version as received evidence: reference, version, standing, meter serial, account, case, accuracy class/tolerance, failed test points with errors, issued_at, repair_order_ref when present.
- Preconditions: all required scalars present; `standing` in the closed set; a `FAIL` claim must name at least one failed test point with an error magnitude exceeding the stated tolerance, and a `PASS` claim must name none (internal-consistency check only — this is *not* re-grading; the bench is the sole grader, so the check is a **simulation adaptation**).
- Identity: (`certificate_ref`,`version`) unique. Re-recording an identical claim is refused as already present (or treated as a no-op with the existing record returned — Draft's choice, but it must be explicit and atomic). Recording a *different* payload under an existing identity is refused.
- Effects: creates an immutable mirror record; recomputes `currency_status` of prior versions in the same family (a later version supersedes earlier ones). Order existence is unaffected — a PASS version 1 simply leaves the planner with nothing to open.

**4.2 Open repair order (one write, one order).** Inputs: `certificate_ref`, `certificate_version` (short, required), and optionally planner note.
- Preconditions: the certificate version is recorded, its standing is `FAIL`, no non-void order exists for the same meter/case, and the supplied meter/account/case are the certificate's own (caller assertions cannot contradict the received record).
- Effects: creates one order in open status with immutable originating-certificate link and allocates `ro_ref`; emits an OrderEvent.
- Refusals (atomic, no partial state): certificate not received; standing `PASS` ("no repair is justified"); duplicate order ("RO-… already exists for this certificate"); unrecorded/unknown reference. A local draft that has not been submitted must not reserve the one-per-certificate slot or appear in any queue.

**4.3 Record repair completion.** Inputs: `ro_ref`, `disposition_code` (closed catalog), `work_performed`, `completion_evidence`, `completed_at` (required local-time instant in America/Chicago).
- Preconditions: order open (not completed, not closed, not void); `completed_at` ≥ `opened_at`, within lab hours 07:30–16:00 Monday–Friday, on or after the opening instant; evidence non-empty when the disposition is a repair action.
- Effects: closes the work-in-progress stage, moves the order to a completion-recorded (awaiting-verification) status, stamps `completed_by`/`completed_at`, appends an OrderEvent. RepairDesk records the standing; it does not assert that the meter passes.

**4.4 Close repair order (evidence-gated, atomic).** Inputs: `ro_ref`, `certificate_ref` + `certificate_version` of the superseding PASS certificate, `closed_at`.
- Preconditions, all evaluated together: order is in completion-recorded status; the named version is recorded, `standing` = `PASS`, `version` strictly greater than the order's `originating_certificate_version`; it is the highest version in its family and not withdrawn; its `meter_serial`/`account`/`case_ref` equal the order's ("names the current meter"); its `repair_order_ref` equals this `ro_ref` ("same repair order lineage"); `closed_at` ≥ `completed_at` and within lab hours.
- Effects: order → `CLOSED` with `closing_certificate_*` set, OrderEvent appended. Refusals leave the order in completion-recorded status unchanged: outstanding FAIL only, superseded certificate offered, withdrawn certificate, wrong meter, certificate naming a different order, closure attempted straight from open status.
- The order is never closed by a PASS that precedes the repair (version ≤ originating) — that would prove the *as-found* state, not the repair.

**4.5 Void repair order (correction of a mistaken reference/subject).** Inputs: `ro_ref`, `void_reason`. Allowed only before completion is recorded; keeps the record and audit trail, frees the one-per-certificate slot so the planner can open the order against the intended FAIL certificate. Closing or editing an order to "fix" a wrong certificate reference is refused — the shared contract requires the maintenance record stay keyed to the certificate version that justified it.

**4.6 Scoped reads.** Retrieve a single order by `ro_ref`; retrieve a single certificate version by (`certificate_ref`, `version`); list orders filtered by at least one of meter serial, case reference, certificate reference, status, or an opened/completed date window. Unscoped "all orders" listing is not offered; the planner's queue view is scoped (e.g., by meter serial or open status) — this satisfies the brief's preference for scoped filters and short required inputs.

## 5. State & Rules

**Lifecycle.** Draft (local, unsubmitted, invisible to queues, reserves nothing) → Open (repair authorised by one FAIL certificate version) → Completion recorded (work done, awaiting independent verification) → Closed (superseding PASS accepted). Void reachable from Draft/Open only. The separation of *completion* from *closure* mirrors enterprise maintenance practice (work-order "technically complete" vs. "closed", e.g. SAP PM order statuses CRTD/REL/TECO/CLSD and IBM Maximo work-order statuses WAPPR/APPR/INPRG/COMP/CLOSE); those are business concepts only, not reproduced APIs, and local status names are Draft's choice.

**Evidence scope and authority.** RepairDesk is the authority for order state and disposition; CalibrationBench is the sole authority for accuracy and standing; ReadingArchive is the sole authority for interval reads. RepairDesk therefore never computes error, never re-classifies a standing, never edits or reissues a certificate, and never treats a customer assertion as evidence. Incoming certificate data is a claim: it is accepted only through intake, and caller-supplied meter/account/case values on other tools must match the recorded claim.

**Time.** All timestamps are instants rendered in America/Chicago (CDT, UTC-5 on the case dates). No clock-skew tolerance: a `completed_at` or `closed_at` earlier than the preceding event, outside 07:30–16:00 local Monday–Friday, or before the opening instant `2026-07-20T14:00:00Z` is refused rather than snapped. The closure certificate's `issued_at` must precede (or equal) the closure instant. Dates are future-legitimate attributes: the 6–19 July 2026 read window and the case dates are historical at opening, but nothing requires a closure to exist at opening — at `initial_time` no certificate and no order exists.

**Staleness / supersession.** Local `currency_status` is derived from the highest received version per `certificate_ref` family; a version that is not the highest is `SUPERSEDED` and cannot support opening or closure. Because withdrawal is a bench act, RepairDesk learns of it only from a later claimed record; if a withdrawal notice is not representable, that is an **explicit unknown** for Draft and the safe local rule is: closure requires the offered certificate to be the current highest version at the closure instant, evaluated atomically.

**Post-closure changes.** The brief does not define what happens if a certificate is withdrawn or superseded *after* an order is closed. Recommended (a design choice, not a sourced rule): the closure event and its evidence stay immutable and the order remains `CLOSED`; a later contradicting claim raises a local review flag on the audit trail rather than silently reopening or rewriting the order. The recurrence case — a further FAIL certificate after a closed order for the same meter/case — also exceeds the brief; the invariant "exactly one non-void order per meter per case" argues for an atomic refusal with an escalation message rather than a second order.

**Correction coverage.** (a) Mistaken certificate reference or subject at intake/open: void-and-reopen with reason, audit retained; no in-place edit of the immutable link. (b) Mistaken completion or closure time: refused at input; a corrected value is a new attempt before the state changes, never a backdated rewrite after it. (c) Mistaken standing claim: not correctable in RepairDesk — a corrected certificate arrives as a new peer version. (d) Wrong subject reference (right certificate, wrong meter/account): refused by the equality checks; a wrong-but-coherent order is voidable only before completion.

**Refusal atomicity.** Every refusal above must leave the store exactly as before: no partially created order, no half-updated status, no orphan audit event, no consumed uniqueness slot.

## 6. Reference Data

Needed because the planner must display the tolerance being enforced and record a disposition from a closed catalog; seeded examples alone do not constitute an eligibility catalog.

| Table | Representative entries | Used by |
|---|---|---|
| Accuracy classes (read-only mirror of shared set) | `CL-0.5` → tolerance `0.5` % | Intake display, closure checks, error messages |
| Test point codes (read-only mirror) | `TP-5` (5 % rated load), `TP-50` (50 %), `TP-100` (100 %) | Rendering a FAIL certificate's failed test points on the order |
| Dispositions (local catalog — **simulator choice**, no vendor source) | `ADJUSTED` (recalibrated to tolerance), `REPAIRED` (component/register repaired), `REPLACED` (meter changed out), `NO_DEFECT_FOUND`, `RETIRED` | Completion recording |
| Local actors | one maintenance planner (the signed-in operator) | `opened_by`, `completed_by`, `closed_by` claims on writes |

RepairDesk does **not** need quantity codes (`KWH`/`KW`) or quality flags (`VALID`/`ESTIMATED`); those belong to ReadingArchive and reach this environment only indirectly, if at all, through the certificate's case context. Meter/account/case data are **peer-supplied strings carried on received certificates**, not a locally maintained master file; there is no local eligibility classification and no invented conversion between meter identity and account identity. If `REPLACED` is used, the current-meter check in 4.4 becomes the operative guard (the superseding PASS must name the serial now installed at `SVC-20418`) — Draft should either model that explicitly or restrict the opening workflow to in-place repair dispositions; the brief does not settle it.

## 7. Response Examples

No verified source response shapes exist for this member: it is not a named external product, and no public API specification covers a municipal meter-shop repair-order system, so local record, list and error JSON must be authored by Draft. Consequential business fields and consequences are already fixed in Entities and State & Rules (order status transitions, the immutable originating-certificate link, the closure certificate pair, `certificate_ref`/`version` identity, meter `M-44871`, account `SVC-20418`, case `BD-2026-0719`, `CL-0.5` ±0.5 %). Wire examples for the peer handoff (`ReadingArchive → CalibrationBench`, `CalibrationBench → RepairDesk`) belong to the supplying members and are not copied or replaced here. Explicit unknowns left to Draft: peer certificate reference format, whether withdrawal is representable in the local mirror, post-closure invalidation policy, and the recurrence-FAIL policy.