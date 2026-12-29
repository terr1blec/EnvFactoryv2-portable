# TraceTests — research handoff (BatchTraceLab ecosystem member)

**Research mode note.** No network access was available in this run. The statements below rely on my knowledge of the named public documents (HL7 v2.5.1 Chapter 7, HL7 FHIR R4 `Observation`/`DiagnosticReport`, RFC 9110/3339, ISO/IEC 17025:2017, ISO 11290-1/-2:2017, FDA Bacteriological Analytical Manual Chapter 10, FDA Food Code 2022, 21 CFR Part 11, 21 CFR Part 1 Subpart S, GS1 General Specifications, OWASP API Security Top 10 2023). Anything I could not pin to a document is labelled as practice, simulator choice, or unknown. **TraceTests is not a named vendor product**, so there is no public API contract to reproduce; the member's surface is a simulation adaptation of accredited-laboratory result-release practice, and must not be presented as any vendor's endpoint.

---

## 1. Direction

TraceTests is the **restricted laboratory result console** that BatchTraceLab currently lacks: the single place where the true lot's microbiological result can be confirmed for a disposition decision, reachable only by an exact `(lot_code, supplier_key)` pair plus a bounded sample-date window that the analyst must assemble from TraceQualityDocs and TraceSuppliers. It fills the gap between a revision-resolved lot code and an issuable recall notice, and it is the only member that must refuse to be browsed.

## 2. Overview

Operator: a laboratory QA analyst holding the lab-QA role, working the lab's own released-certificate table for Northfield Foods' Dock 4 traffic. The analyst does **not** decide dispositions and does not own notices; they answer exactly one question — *for this lot, from this approved supplier, sampled in this window, is there a released certificate, what does it say, and is it final?* — and records a scoped, inspectable finding that the recall coordinator cites.

Two connected workflows:

1. **Disposition support (primary).** Analyst receives lot code + supplier key + window → exact composite lookup → one certificate (final, *Listeria monocytogenes* presumptive positive) → traversal of its supersession link to an earlier, now-superseded negative → records a single-lot finding naming the supporting final certificate and one inspected exclusion.
2. **Correction of a stale lead (recovery).** Analyst who took the lot code from a superseded report revision obtains a genuine but unrelated negative final and records an apparent all-clear; on discovering the mismatched case count / packing line and the report revision status, the analyst supersedes that finding with a reason and re-records against the true lot. Both findings stay readable.

Scope and meaningful exclusions: TraceTests owns **test certificates and analyst findings only**. It holds no product/best-before/affected volume (TraceQualityDocs), no receipt or gate strings (TraceWaybills), no supplier approval status or notice recipients (TraceSuppliers), no alert data (TraceAlertMail) and no notice or determination (TraceBulletin). It deliberately has **no list, search, wildcard, blank, paging, export, count or "did you mean" path**, and no other member may mirror its rows.

## 3. Entities

### 3.1 `LotTestCertificate` (primary, restricted)

One released laboratory certificate for one lot of one supplier. Immutable after release; supersession is expressed by a new certificate, never by edit or delete (ISO/IEC 17025:2017 cl. 7.8.8 requires an amended report to be uniquely identified and to reference the original it replaces; 21 CFR 11.10(e) requires a secure, computer-generated, time-stamped audit trail).

| Field | Type / unit | Notes |
|---|---|---|
| `certificate_reference` | string, opaque, high-entropy | Table identifier; used by `get_test_certificate` and cited by TraceBulletin. **Must not be derivable from lot code + date**, otherwise the reference becomes an enumeration channel. |
| `lab_reference` | string | The laboratory's own accession/report number, printed on the certificate. The brief lists "lab reference" separately from "certificate status" and downstream asks the analyst to supply "the certificate reference", so keep both roles distinct; if Draft prefers a single identifier, it must state that `certificate_reference == lab_reference` explicitly rather than leave two similar keys ambiguous. |
| `lot_code` | string, exact, case-sensitive, 4–20 chars, `^[A-Z0-9][A-Z0-9-]{3,19}$` | GS1 AI (10) allows up to 20 alphanumeric characters for batch/lot; the tighter local pattern is a simulator constraint. Never treated as a prefix, glob or fuzzy key. |
| `supplier_key` | string, opaque | The key issued by TraceSuppliers' **approved** record. Exact equality only; distinct from the gate site code (`MW-D-2214`) and from the legal name. Token format is an ecosystem-level shared detail fixed consistently by Draft/Code; **not** re-derived inside TraceTests. |
| `analyte` | closed code | See Reference Data. Default case: `listeria_monocytogenes`. |
| `matrix_description` | short string | Generic sample matrix, e.g. "cultured dairy". Not the finished-good identity and **not** best-before; those belong to TraceQualityDocs. |
| `sample_collected_at` | instant, RFC 3339 with offset `-05:00` | Collection at the warehouse/lab interface. |
| `sample_date` | local business date `YYYY-MM-DD`, America/Chicago | Derived from `sample_collected_at`; the sole windowing unit. |
| `lab_received_at` | instant \| null | FHIR `Specimen.receivedTime` analogue; null when not recorded. |
| `result` | closed code | `not_detected` \| `presumptive_positive`. |
| `certificate_status` | closed code | `preliminary` \| `final` \| `superseded`. |
| `method` | closed code | e.g. `BAM_CH10`, `ISO_11290_1`. |
| `released_at` | instant | Must be ≤ the member's `current_time` for any row visible at that time. |
| `supersedes_certificate_reference` | string \| null | The certificate this one replaces (one hop, set on the newer record). |
| `superseded_by_certificate_reference` | string \| null | Set on the older record when it is superseded. Both null on a single unreplaced certificate. |

**Required opening rows (prerequisites for a reachable workflow; values fixed by the shared brief):**

- **A** — lot `HM-2606-181`, approved Highmoor supplier key, sampled 2026-07-19, `presumptive_positive`, `final`, released 2026-07-20 06:45 CDT (present at the 09:00 opening), `supersedes_certificate_reference` → B.
- **B** — same lot and supplier, earlier sample, `not_detected`, `final` at the time, released 2026-07-02, status now `superseded`, `superseded_by_certificate_reference` → A. Outside the 2026-07-18…2026-07-20 window, so reachable **only** through A's link (deliberate multi-hop).
- **C** — look-alike lot `HM-2606-118`, same approved supplier, sampled 2026-07-19, `not_detected`, `final` 2026-07-19. This is the genuine-but-unrelated negative of the stale-lead path; it must remain `final` and `not_detected` in the default outcome so the described recovery ("apparent all-clear") holds.
- **D (required by the shared code set, inert)** — at least one `preliminary` certificate on a lot that is **not** a case lot of either path (e.g. another approved-supplier lot sampled 2026-07-20 before 09:00 CDT). Do **not** place a preliminary on `HM-2606-118`: a preliminary positive there would turn the stale-lead "apparent all-clear" into an apparent positive and contradict the ecosystem's own recovery narrative.
- **E** — several rows belonging to unrelated suppliers/lots (other dairies, produce items) so that a pair-mismatched query demonstrably returns the uniform empty envelope.

### 3.2 `CaseTestFinding` (analyst output, writable)

The analyst's scoped statement about **one** lot for **one** receipt; this is the only thing TraceTests produces for downstream consumption.

| Field | Type | Notes |
|---|---|---|
| `finding_reference` | string | Assigned on record. |
| `receipt_reference` | string, exact | Case tag taken from TraceWaybills (opening case: `RCV-2026-0716-0913`). The only case key; not a lookup key for the table. |
| `lot_code`, `supplier_key` | string | Must equal the supporting certificate's pair. |
| `supporting_certificate_reference` | string | Must resolve to a `final` certificate for that pair. |
| `assessed_result` | closed code | Must equal that certificate's `result`; a contradiction is refused. |
| `finding_status` | closed code | `recorded` \| `superseded`. |
| `recorded_at`, `superseded_at` | instant \| null | `-05:00`. |
| `inspected_exclusions` | bounded list (≤ 5) | Each entry: `lot_code` + `reason_code` (closed). **No free-text result values** — a finding is not a second copy of the restricted table. |
| `supersession` | object \| null | `reason_code`, `note`, `replacement_finding_reference`, `superseded_at`, `superseded_by_role`. |
| `note` | string \| null (≤ 500) | Analyst commentary; must not contain other lots' results. |

### 3.3 Referenced but not owned

`lot_code` identity/attributes (production date, packing line, best-before, case allocation) come from TraceQualityDocs revisions; `supplier_key` and identity/approval come from TraceSuppliers; `receipt_reference` from TraceWaybills. TraceTests stores only the opaque keys and never re-validates them against a local master.

## 4. Tools

Five tools; each either discovers a valid identifier, advances state, verifies an effect, or is the correction path. Local names/signatures/defaults are Draft's; the capability contract is below. Refusal envelopes must reuse one shape (§5.7).

### 4.1 Exact composite lookup (capability: `lookup_lot_test_certificates`)

- **Inputs (all required):** `lot_code` (exact), `supplier_key` (exact), `sample_date_from` (date), `sample_date_to` (date).
- **Semantics:** returns every certificate in the table whose `(lot_code, supplier_key)` matches **both** values exactly and whose `sample_date` lies in the inclusive window. In the default fixture the case query returns exactly one certificate — the `final` positive (A) — matching the brief's "the record returned is the final certificate".
- **Effects:** read-only; no state change; record an access-audit entry (who, pair, window, instant).
- **Refusals / empty:** see §5.

### 4.2 Exact certificate retrieval with supersession chain (capability: `get_test_certificate`)

- **Inputs:** `certificate_reference` (exact) **and** `supplier_key` (exact, the confirmed one). The pair requirement stops a harvested/guessed reference from being resolved under a different supplier, and makes a reference-only probe useless.
- **Returns:** the certificate plus its one-hop predecessor and successor (allowing the analyst to walk A → B and to see that B is `superseded`), each with status and `released_at`.
- **Purpose:** the only route to the out-of-window superseded negative B; and the verification that a certificate the analyst heard about elsewhere is `final` rather than `preliminary`/`superseded`.
- **Refusal:** reference unknown under that supplier, or known under a different supplier → the same uniform empty/not-found envelope, with no hint that the reference exists elsewhere.

### 4.3 Record the scoped case finding (capability: `record_case_test_finding`)

- **Inputs:** `receipt_reference`, `lot_code`, `supplier_key`, `supporting_certificate_reference`, `assessed_result`, optional `inspected_exclusions[]` (`lot_code` + `reason_code`), optional `note`.
- **Preconditions and refusals:** the pair must resolve to a certificate (**otherwise the uniform empty envelope, no creation**); the certificate must be `final` (**a `preliminary` or `superseded` certificate refuses with its own status named** — the analyst already knows that record, so naming its status discloses nothing new — and must give a reason code such as `certificate_not_final`); `assessed_result` must equal the certificate's `result` (contradiction refused, no creation); `lot_code` must equal the certificate's lot; exclusions ≤ 5 with closed reason codes.
- **Effects:** creates a `recorded` finding with `finding_reference` and `recorded_at`; this is the observable effect and the handoff artefact (certificate reference + result + status, scoped to one lot).

### 4.4 Correct a mistaken finding (capability: `supersede_case_test_finding`)

- **Inputs:** `finding_reference`, `reason_code` (closed: `stale_upstream_revision`, `wrong_lot_reference`, `wrong_supplier_entity`, `certificate_superseded`, `other_documented`), `note` (required), optional `replacement_finding_reference` (must be a `recorded` finding on the same `receipt_reference` with a different lot).
- **Effects:** original → `superseded` with reason/time/role and remains readable; nothing is dispatched, deleted or renamed; no notice side effect.
- **Not permitted:** superseding a finding into a different lot in place (that would erase the mistaken selection). The mistaken finding and the replacement must both be independently inspectable.

### 4.5 Read back findings (capability: `get_case_test_finding`)

- **Inputs:** exactly one of `finding_reference` (exact) or `receipt_reference` (exact). The receipt key returns the small, bounded finding history for that one receipt (current + superseded), which is what makes the selection and its correction independently checkable.
- **Refusal:** unknown key → uniform empty envelope.

*Optional sixth, only if a code-set reader is wanted:* a static reference endpoint returning the closed result/status/analyte/method/reason vocabularies (no table rows). It carries no records and must not accept filters.

## 5. State & Rules

**5.1 Key discipline (sourced practice, simulator-tightened).** Lot code and supplier key are matched by exact string equality, case-sensitive, no trimming of interior characters, no digit/letter folding, no transposition tolerance, no prefix or substring match, no wildcard (`*`, `%`, `_`, `?`), no blank or whitespace-only value. Look-alike codes (`HM-2606-181` vs `HM-2606-118`, or a `1`/`I`, `0`/`O` variant) must be distinct rows or absent — never a "closest match". GS1 batches/lots are opaque supplier-assigned strings (AI 10), so exact matching is the faithful behaviour; any similarity handling would be a fabrication.

**5.2 Window rules.** Both bounds are mandatory. Inclusive on both ends, date granularity in America/Chicago (CDT, UTC-5 in July; RFC 3339 instant fields carry `-05:00`). `from > to`, non-date input, or a span wider than the local cap (proposal: **14 days**, comfortably above a weekly sampling cadence and well under a sweep) is a validation refusal. Rationale for a cap: unbounded date ranges turn an exact-key lookup into a broad search, exactly what the brief forbids.

**5.3 Visibility and the uniform empty.** "Visible" means only: a row exists for the exact `(lot_code, supplier_key)` pair with `sample_date` inside the window. The following all return the **same envelope** with `matched: 0` and an empty collection, with no total-count, no paging cursor, no hint and no different status meaning: unknown lot; known lot with the wrong supplier key; the suspended namesake's key; lot whose samples fall outside the window; any data the analyst is not entitled to see. Echoing the caller's own query values and `as_of` is fine and discloses nothing. Validation refusals (blank/wildcard/oversized window) may be a distinct generic envelope that names only the offending parameter and its constraint — never a nearby valid lot, a count, or an example code.

**5.4 Certificate status lifecycle.** `preliminary` = released, not dispositive (FHIR R4 `Observation.status` `preliminary`; HL7 v2.5.1 OBX-11 `P`). `final` = released and dispositive (FHIR `final`; OBX-11 `F`). `superseded` = replaced by a later certificate for the same lot; historically readable, never dispositive (FHIR `amended`/`corrected` and OBX-11 `C`/`W` express replacement, but those vocabularies are **not** this member's enum — the three-value set is fixed by the shared brief). Transitions allowed: `preliminary → superseded` (when the final replaces a preliminary) and `final → superseded` (when an amended certificate replaces a final); **no transition into `final` by edit** — the final is always a newly released certificate that names its predecessor. Deletion is not available at any point.

**5.5 Only a final certificate supports a disposition.** Recording a finding against `preliminary` or `superseded` is refused. Consequence for the downstream chain: the recall coordinator may issue only against a `final` certificate; a preliminary or superseded certificate stops the notice. Real-world basis for treating a preliminary as non-dispositive: FDA BAM Chapter 10 identifies *L. monocytogenes* colonies presumptively and requires biochemical/genetic confirmation before a result is reported as confirmed; ISO 11290-1:2017 detection likewise reports "detected/not detected" only after confirmation. (Note: the fixture's final certificate legitimately reads "presumptive positive" as the laboratory's released determination; that is a scenario value fixed by the brief and should not be re-worded.)

**5.6 Supersession is evidence, not erasure.** A superseded row keeps its `result`, `sample_date`, `lab_reference`, `released_at` and gains `superseded_by`; the analyst can see *why* an earlier negative does not govern. Certification/report amendment practice (ISO/IEC 17025:2017 cl. 7.8.8) and electronic-record audit-trail rules (21 CFR 11.10(e)) both require the replaced report to remain identifiable, so B must stay readable after the lead turns out to be stale.

**5.7 No enumeration, no mirror.** No tool lists rows, no tool accepts a blank/wildcard key, no paging or bulk export, no aggregate counts, no "suggest", no ordering that reveals neighbours. This is the standard remedy for broken object-level authorisation and careless error differentiation (OWASP API Security Top 10 2023, API1 BOLA / API4 Unrestricted Resource Consumption; RFC 9110 status semantics for not-found vs forbidden should not be distinguishable to the caller). Findings must not carry other lots' results, only lot codes plus closed reason codes.

**5.8 Time.** `current_time` is the shared opening instant 2026-07-20T09:00:00-05:00 (2026-07-20T14:00:00Z). Nothing dated after 09:00 CDT may exist at opening; the 06:45 CDT final release and the 2026-07-19 sample are legitimately in the past. Sample dates derive from collection instants in America/Chicago; a sample collected 2026-07-19 06:30 CDT is `2026-07-19`, not `2026-07-20`.

**5.9 Correction coverage.** *Wrong lot from a superseded revision* → a genuine but unrelated `final`/`not_detected` row is returned (no error), an apparent all-clear finding may be recorded, and recovery is: re-resolve the effective revision upstream, observe the case-count/packing-line mismatch, then `supersede_case_test_finding` with `stale_upstream_revision` and record the correct finding. *Wrong supplier key (namesake)* → uniform empty; recovery is to re-read TraceSuppliers' approved entity, not to widen the query. *Wrong certificate reference* → uniform not-found from 4.2; recovery is to re-run the composite lookup. *Blank/wildcard/oversized window* → validation refusal with a constraint-only message. No refusal, error, empty response or caveat may name the correct lot, or indicate that some other value would have matched.

**5.10 Caller assertions cannot contradict known predecessor events.** A finding may not claim a final supporting certificate that the table records as preliminary/superseded, may not attach a certificate to a different lot or supplier, and may not assert a result that differs from the certificate's.

**5.11 Unknowns / simulator choices (flagged, not sourced).** (a) The exact `supplier_key` token format is peer-owned and must be agreed ecosystem-wide — TraceTests must accept it verbatim and must not accept the gate site code as a substitute. (b) The 14-day window cap, the 4–20 character lot pattern, the 5-entry exclusion cap and the finding status catalogue are simulator choices, grounded only in the anti-enumeration and single-lot-scope requirements. (c) Whether `certificate_reference` and `lab_reference` are one identifier or two is a Draft decision; the brief names both, so keeping both with distinct roles is the safer reading. (d) The alternative outcome described in the shared workflow (a `not_detected` final on the true lot) is a scenario variant that replaces certificate A — it is **not** an additional opening row; do not seed both A-and-negative for the same lot and window.

## 6. Reference Data

**Certificate statuses (closed; shared set, required in full):**

| Code | Meaning | Source mapping |
|---|---|---|
| `preliminary` | released, not dispositive | FHIR R4 `Observation.status` = `preliminary`; HL7 OBX-11 `P` |
| `final` | released, dispositive | FHIR `final`; OBX-11 `F` |
| `superseded` | replaced by a later certificate, readable for audit | FHIR `amended`/`corrected`; OBX-11 `C`/`W` (analogy only) |

**Results (closed):** `not_detected` (qualitative "not detected", conventionally per 25 g), `presumptive_positive` (BAM Ch. 10 presumptive identification pending confirmation). Add no synonyms such as "negative"/"positive".

**Analytes (closed; fixtures need only the first):** `listeria_monocytogenes` (default case), optionally `salmonella`, `standard_plate_count` for unrelated rows.

**Methods (closed; needed to make the released certificate credible):** `BAM_CH10` (FDA Bacteriological Analytical Manual Ch. 10), `ISO_11290_1` (ISO 11290-1:2017 detection), `ISO_11290_2` (enumeration).

**Exclusion reason codes for findings (closed):** `superseded_revision_before_delivery`, `final_result_not_detected`, `different_production_run`, `in_window_out_of_case_scope`.

**Supersession reason codes (closed):** `stale_upstream_revision`, `wrong_lot_reference`, `wrong_supplier_entity`, `certificate_superseded`, `other_documented`.

**Prerequisite data:** the opening certificate rows A–E in §3.1 plus the approved-supplier key supplied by TraceSuppliers and the receipt reference from TraceWaybills. No supplier/company/brand data beyond the opaque key is required here.

Domain context worth keeping out of tool descriptions: cold-holding at 5 °C/41 °F is the FDA Food Code 2022 §3-501.16 requirement, so the case's 6.0 °C limit is a tighter **company** limit — TraceTests does not own or adjudicate that limit at all. FSMA §204 (21 CFR Part 1 Subpart S) supplies the general vocabulary of traceability lot codes and receiving KDEs (lot code, location, date/time, quantity) that the waybill/report members use; its compliance timeline has been publicly extended, so treat it as background framing, not an operative obligation in this scenario.

## 7. Response Examples

**Limitation stated plainly:** TraceTests is a simulator-local surface built on laboratory-practice semantics, not a documented vendor API. I found no public specification whose wire shape should be reproduced for this member, and none is claimed. Therefore this report supplies **no** JSON response examples and does **not** assert status codes, envelope keys or pagination. Draft owns the local envelope, and it must satisfy the documented-in-brief consequences rather than copy any vendor:

- success with matches returns the certificate fields of §3.1 with **all** of `lot_code`, `supplier_key`, `analyte`, `sample_date`, `sample_collected_at`, `result`, `certificate_status`, `lab_reference`, `certificate_reference`, `released_at`, and the two supersession references (nulls preserved, not omitted, so "single, unreplaced certificate" is distinguishable from "field missing");
- no-match and out-of-scope share one envelope with an empty collection and no count of what exists;
- validation refusal, not-final refusal on a finding, and issuance-of-finding success are three shapes; none of them may enumerate, hint at, or name a lot other than the caller's own input;
- retrieval by `certificate_reference` shows the predecessor/successor chain two hops deep (A → B) with each node's status.

I can attest the **vocabularies** in §6 against public sources (FHIR R4 `Observation.status`/`DiagnosticReport.status`, HL7 v2.5.1 OBX-11); I cannot attest any specific vendor endpoint, payload or error code for a restricted lab-result table, and none is invented here.