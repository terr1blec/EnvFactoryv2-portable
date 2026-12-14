## 1. Direction

**ClauseDiffBench** — the regulatory-and-environmental-counsel console for case `MON-2026-0824`: a metadata-only two-stage regulatory index, renumbering-aware structural clause diffing, and a versioned statutory deadline/stipulation engine that must land on the **controlling** threshold (`SUPP-2026-OR-04` §5.1 → `1.20 ug/L`, effective `2026-07-01`) rather than the superseded `DEC-2024-OR-11` §4.2 → `3.00 ug/L`. It fills the "who decides the legal threshold and the filing clock" gap: the hydrologist owns `1.60 ug/L`, the IP gate owns privilege, the docket owns filing — this member owns the citation, the supersession chain, and the deadline.

## 2. Overview

One signed-in regulatory/environmental counsel at the Willamette Basin Water Authority works two connected workflows on Monday 24 Aug 2026 (opening instant `2026-08-24T15:00:00Z` / `08:00` `America/Los_Angeles`, PDT `UTC-7`):

1. **Threshold determination.** Counsel is handed a cited cross-member assessment reference (case `MON-2026-0824`, projected intake concentration `1.60 ug/L` at `INTAKE-SALEM-02`, arrival `2026-08-24 14:00` local), searches the regulatory index, fetches the full sections, structurally diffs the 2024 consent decree against the 2026 supplemental order while ignoring section renumbering, and establishes that `1.60 ug/L > 1.20 ug/L` ⇒ **intake bypass + 24-hour DEQ notice both mandatory**. It does not compute transport and must not accept the drift-fouled `9.60 ug/L` reading of `SNS-UP-04A`.
2. **Deadline + stipulation.** Counsel computes the controlling 24-hour filing deadline from an explicit trigger instant under Oregon/federal time rules and Oregon's legal-holiday calendar, then drafts, numbers and (on the all-clear path) supersedes a **compliance stipulation** citing the assessment reference, the controlling section, the superseded comparison, the diff report and the deadline.

**Scope boundaries (once):** no valve/SCADA state, no file redaction, no privilege unlock, no docket filing, no public advisory — those belong to the sibling members, which receive this member's determination only as a cited reference. Out of scope: full-text legal research across databases, brief drafting, client billing, and any non-deterministic (LLM-judgement) legal ranking.

**Source basis and limitation.** There is **no single public vendor API** for this surface. The two-stage "metadata index → full-section fetch" pattern is documented by real government APIs (Federal Register API v1 `documents` search returning metadata only, then `raw_text_url`/`json_url`; eCFR API v1 `versioner/structure` for tables of contents and `renderer/v1/content/enhanced/{date}/title-40?part=&section=` for section text; GovInfo `CFR` collection). The "snippet-less / structural-diff / SOP-gate" tool conventions come from **benchmark tool-call specs (BFCL-v4, Toolathlon, tau3-bench), which define function schemas, not HTTP contracts** — so ClauseDiffBench's own request/response envelopes, ids and pagination are simulator-local and must be specified by Draft. `DEC-2024-OR-11` and `SUPP-2026-OR-04` are scenario-local instruments modeled on the real EPA/DOJ Consent Decree Library and Oregon DEQ enforcement instruments; their section text is fixture content, not a real published order. Real-world grounding used below: FRCP 6(a), ORS 174.120 and ORCP 10 (time computation), 5 U.S.C. § 6103 and ORS 187.010 (legal holidays), 40 CFR Part 141 Subpart Q and SDWA public-notification/emergency-authority concepts, and *Rufo v. Inmates of Suffolk County Jail*, 502 U.S. 367 (1992) (modification of consent decrees — why a later supplemental order controls).

## 3. Entities

Relationships are citation-based, per the shared setting: cross-member facts arrive **as cited references (opaque strings with case id, record id and version)**, not via a shared database. Only fixed values are stated; id allocation, status catalogs and record layout are Draft's.

**E1 `RegulatoryDocument`** (regulatory instrument; owned here)
- `doc_id` (`DEC-2024-OR-11`, `SUPP-2026-OR-04` fixed by the brief), `citation` (public-facing, e.g. `SUPP-2026-OR-04 §5.1`), `title`, `doc_type` (closed set: `consent_decree` | `supplemental_order` | `administrative_rule` | `statute`), `issuing_authority` (`OR-DEQ` | `US-EPA` | `court`), `jurisdiction` (`OR` | `US-EPA` | `US-FED`), `effective_date` (date, ISO `YYYY-MM-DD`; `SUPP-2026-OR-04` = `2026-07-01`), optional `docket_number`, `supersedes` / `superseded_by` / `amends` document references, `source_note` (authentic CFR-style amendment/source note convention, e.g. eCFR's `[81 FR …]` citations).
- Relation: 1 document → many `RegulationSection`; supersession is recorded on **both** the document and the affected section so the trap is discoverable from either entry point.

**E2 `RegulationSection`** (unit of fetch, diff and citation)
- `doc_id`, `section_id` (human numbering, `4.2` / `5.1`; a **label, not an identity**), `heading`, `body` (structured paragraphs: `(a)`, `(i)` list shape preserved per eCFR/GovInfo rendering conventions), `ordinal` (position in the document), `effective_date` inherited from document, `source_note`, and a supersession/amendment annotation: `DEC-2024-OR-11 §4.2` carries `superseded_by = {doc_id: SUPP-2026-OR-04, section_id: 5.1, effective_date: 2026-07-01}`.
- Consequential content of the pair (fixture): §4.2 sets the mandatory intake-bypass + 24-hour DEQ-notice threshold at **`3.00 ug/L`**; §5.1 replaces it at **`1.20 ug/L`** with the same 24-hour notice window; the rest of both clauses is substantively identical (same obligation trigger, same bypass/notice duties) — only the operand and the number differ. That is what makes the diff consequential rather than cosmetic.

**E3 `ContractDocument`** (supplier indemnity agreements; second diff target — the brief assigns these to this member)
- `contract_id`, `version` (monotonic integer), `counterparty`, `title`, `effective_date`, `currency` (`USD`), and an ordered set of clauses `{clause_label, heading, text}`. Clause labels are mutable across versions (documents get renumbered on re-execution); clause text carries monetary caps in `USD` and durations in days.

**E4 `ClauseDiffReport`** (persisted comparison result; cited downstream by id)
- `diff_id`, `left` = `{doc_id|contract_id, version}`, `right` = same, `baseline` (`left|right`), `matcher_version`, and rows: `outcome` ∈ {`unchanged_renumbered` | `modified` | `added` | `removed`}, `left_label`, `right_label`, `similarity` (0.000–1.000), `operand_changes` (list of `{kind: numeric|duration|unit|text, left: "3.00 ug/L", right: "1.20 ug/L"}`), optional `note` (e.g. `renumbered_only`).

**E5 `ComplianceStipulation`** (versioned counsel determination; the artifact the docket cites)
- `stipulation_id`, `version` (1..n), `status` (`draft` | `final` | `superseded`), `case_ref` (`MON-2026-0824`), `assessment_ref` (opaque cited reference from HydroPlumeCalc incl. its version; carries `projected_concentration = 1.60 ug/L` and `projected_arrival = 2026-08-24T14:00:00-07:00` — **restated, never recomputed**), `controlling` = `{doc_id, section_id, effective_date}`, `superseded_comparison` = `{doc_id, section_id, threshold}`, `diff_ref`, `deadline_ref`, `threshold` `{value: 1.20, unit: "ug/L"}`, `measured` `{value: 1.60, unit: "ug/L"}`, `comparison_operator` (`>` or `>=`, taken from the fetched section's own wording), `exceedance` (bool), `obligations` (subset of `intake_bypass`, `deq_notice_24h`), `rationale`, `supersedes_stipulation_id`, `superseded_by_stipulation_id`, `created_at`.
- Saved versions are **immutable**; correction = `supersede_compliance_stipulation` producing `version n+1` and flipping the old one to `superseded` (retrievable, per the shared "superseded advisory / amended notice" observability requirement).

**E6 `LegalDeadline`** (computed record, cited by DocketDispatch)
- `deadline_id`, `trigger` `{instant (ISO 8601 with offset), event_type}`, `duration` `{value: 24, unit: "hours" | "days"}`, `jurisdiction`, `ruleset_version`, `calendar_version`, `raw_due_instant`, `final_due_instant`, `adjustment` `{applied: bool, reason, holiday_code}`, `holiday_hits` (list, empty for 2026-08-24/25), `citing_section`.

*(Statutory calendars and closed vocabularies are reference data — §6.)*

## 4. Tools

Required by the supplied brief (names preserved). Every tool is deterministic; there is no login/session/token/`acting_as` parameter. Operator inputs are validated; refusals are structured errors that name the corrective step.

**Stage 1 — `search_regulatory_index`**
Inputs: `query` (citation-like `SUPP-2026-OR-04` **or** subject terms, e.g. `1,4-dioxane intake bypass threshold`), optional `jurisdiction`, `doc_type`, `effective_on_or_before` (date; defaults to current instant in `America/Los_Angeles`), `limit` (small, deterministic order: `effective_date` desc, then `doc_id` asc).
Effect: returns **metadata only** — `doc_id`, `citation`, `effective_date` (+ title). Deliberately **snippet-less**: no section numbers, thresholds, quoted text or body excerpts in the result set (the real analogue is FR API search results whose record exposes metadata and a `raw_text_url` rather than the text, and eCFR's structure endpoint which returns hierarchy only).
Refusals: empty/whitespace query; unknown enum value; `limit` out of range.

**Stage 2 — `fetch_regulation_section`**
Inputs: `doc_id`, `section_id`.
Effect: returns heading, structured body paragraphs, `effective_date`, `source_note`, and the `superseded_by` / `amends` annotation. This is where the `4.2 → 5.1` supersession and both numeric thresholds become visible.
Refusals: unknown `doc_id` or `section_id` (error names the available `section_id` list or points to `list_regulation_sections`); `section_id` present but reserved/empty.

**Supporting reads (workflow-critical, not CRUD):**
- `list_regulation_sections(doc_id)` — table of contents with section ids/headings only (no bodies); lets counsel discover that the 2026 order carries a `5.1` and that `4.2` no longer exists in it. Analogue: eCFR `versioner/structure`.
- `get_regulatory_document(doc_id)` — metadata + supersession/amendment graph across the document pair.
- `get_clause_diff_report(diff_id)` / `get_compliance_stipulation(stipulation_id or "current")` — retrieve persisted evidence so downstream members can cite ids.
- `list_contract_versions(contract_id)` — pick legal left/right sides for the indemnity-contract diff.

**`diff_contract_clauses`**
Inputs: `left` and `right` document refs (`{contract_id, version}` for contracts, or `{doc_id}` for regulations; optional `section_ids`/`clause_labels` subset filter), optional `similarity_threshold` (deterministic default, e.g. `0.90`, exposed as a parameter and echoed in the report).
Effect: **structural, label-independent** alignment. Build a match fingerprint by masking tokens that are *labels* (leading/`Section X.Y` numbering, enumerators) and tokens that are *operands* (numbers, units); match remaining skeleton with one-to-one best-match assignment (highest similarity, ties broken by left ordinal). Then compare operands separately. Returns a persisted `ClauseDiffReport`. For `DEC §4.2 ↔ SUPP §5.1` the expected row is `modified`, similarity high, `operand_changes = [{kind: "numeric", left: "3.00 ug/L", right: "1.20 ug/L"}]`, `note: "renumbered 4.2 -> 5.1 (label change only)"`. A clause whose skeleton and operands are identical but whose label changed is `unchanged_renumbered` — **never** `modified`.
Refusals: same document/version on both sides; unknown refs; no matchable clauses after filtering; ambiguous non-one-to-one pairing is reported as an explicit `ambiguous` diagnostic rather than being silently merged.

**`compute_statutory_deadline`**
Inputs: `trigger_instant` (ISO 8601 **with explicit offset**, e.g. `2026-08-24T14:00:00-07:00`), `duration` `{value, unit: hours|days}`, `jurisdiction` (`OR` | `US-FED` | `US-EPA`), optional `citing_section`, optional `ruleset_version`/`calendar_version`.
Effect: returns `raw_due_instant`, `final_due_instant`, `adjustment`, `holiday_hits`, `day_of_week`, plus the rule labels applied. For `24 hours` from `2026-08-24T14:00:00-07:00`: raw = final = `2026-08-25T14:00:00-07:00` (`2026-08-25T21:00:00Z`), a Tuesday, `holiday_hits: []`, `adjustment.applied: false`. From the `08:00` determination instant: `2026-08-25T08:00:00-07:00`.
Refusals: unknown unit/jurisdiction; non-positive duration; ambiguous or naive `trigger_instant` (offset required — DST-safe); trigger in the future relative to current time (this member does not process future events early). *(Which trigger governs is a scenario choice for Draft — record the trigger `event_type`; the brief's mention of both 2026-08-24 and 2026-08-25 is consistent with either.)*

**`draft_compliance_stipulation`**
Inputs: `case_ref`, `assessment_ref` (required, echo-through), `controlling: {doc_id, section_id}`, optional `superseded_comparison: {doc_id, section_id}`, `diff_ref`, `deadline_ref`, described `measured` (concentration + unit) **or** the assessment's restated value, `obligations`, `rationale`.
Effect: re-reads the controlling section, normalizes units to a common base (`1 mg/L = 1000 ug/L`), compares with `Decimal` at a fixed scale (two decimals for `ug/L`), sets `exceedance` (`1.60 > 1.20` ⇒ `true`) and `obligations = ["intake_bypass", "deq_notice_24h"]`, writes `status: "draft"`, `version: 1` with all cited refs.
Refusals: missing `assessment_ref` (a bare concentration with no assessment citation is not evidence — this is also how the fouled `9.60 ug/L` reading is kept out: it has no saved assessment behind it); controlling section not found or whose `effective_date` is **after** the case instant; naming `DEC-2024-OR-11 §4.2` as `controlling` while `SUPP-2026-OR-04` is in force → refusal that cites `superseded_by`; unit not in the supported set; operand not parseable as an exact decimal.

**`supersede_compliance_stipulation`**
Inputs: `stipulation_id`, `reason` (required, non-empty), changed basis (e.g. new `measured` from an SMP-BTL-0824 lab readback `< 0.40 ug/L`, new `assessment_ref` version, or a newly fetched controlling section), `obligations` after the change.
Effect: prior version → `superseded` (immutable, retrievable), new `version n+1` with `supersedes_stipulation_id`; on the all-clear path the new version records the clearance basis and the discharged obligation while still preserving the original determination.
Refusals: superseding an already-superseded record; missing reason; no changed input reference (pure re-save is not a supersession).

*(≈12 public capabilities; Draft selects the final 13–17 surface within its budget, adding at most small reads such as `list_statutory_holidays(jurisdiction, year)` if the calendar needs independent verification. Omit generic delete/rename/admin variants.)*

## 5. State & Rules

**R1 — Currency/supersession (sourced business rule, scenario instruments).** The controlling requirement at any instant is the one in force at that instant. `SUPP-2026-OR-04` (effective `2026-07-01`) supersedes `DEC-2024-OR-11 §4.2` and restates the obligation at §5.1 with the threshold lowered `3.00 ug/L → 1.20 ug/L`. A stipulation that cites `3.00 ug/L` as controlling on `2026-08-24` is **wrong on its face** even though it produces a "no obligation" answer for `1.60 ug/L`; the tool must refuse it and point to `superseded_by`. Real-world basis for later-order control over a decree: *Rufo*, 502 U.S. at 384–87 (modification where changed circumstances warrant). Version identity for peer handoffs stays as the shared contract defines it; this member's `diff_id`, `deadline_id`, `stipulation_id`/`version` are local audit/routing metadata.

**R2 — Comparison and boundary (calculation rule).** Exceedance is decided by exact decimal comparison **after unit normalization**, never by string or float comparison. The comparison operator (`>` vs `>=`) must be read from the fetched controlling section's own wording and stored on the stipulation; the scenario's operative fact is `1.60 > 1.20` ⇒ bypass + 24-hour notice. `1.60 ug/L` is restated from the cited assessment reference; this member does not re-derive it from sensor data and does not accept raw probe readings, so `SNS-UP-04A`'s drift-fouled `9.60 ug/L` (calibration log: `+5.80 ug/L` optical fouling) can never enter a stipulation.

**R3 — Evidence must be fetched, not assumed.** A stipulation may only cite a section this member returned via `fetch_regulation_section` (doc + section verified to exist, `effective_date <= case instant`). Index metadata alone (citation + effective_date, no body) cannot support a threshold statement — this is the point of the snippet-less stage 1. Caller assertions cannot contradict known document state: naming a section that the successor order removed, or asserting an effective date that conflicts with the document record, is refused rather than recorded.

**R4 — Structural diff semantics (simulator design choice, grounded in legal compare-tool categories).** Alignment is by content skeleton, not by label; outcomes are `unchanged_renumbered` / `modified` / `added` / `removed` (the categories commercial redline tools such as Litera/Workshare Compare present as moved/changed/inserted/deleted). Label-only change ⇒ `unchanged_renumbered`; identical skeleton with changed numeric/unit operand ⇒ `modified` with an explicit operand delta; unmatched ⇒ `added`/`removed`. One-to-one assignment only; ambiguous pairings are surfaced, never silently merged. Matching threshold is an explicit, echoed parameter (default is a local choice, not a vendor fact).

**R5 — Deadline computation (sourced rules, jurisdiction-scoped).**
- Exclude the triggering day for day-unit periods and include the last day; if the last day is a Saturday, Sunday or legal holiday, the period runs to the next day that is neither — this is the rule in FRCP 6(a)(1) (federal) and in Oregon's ORS 174.120 / ORCP 10 (state).
- "Legal holiday" means a day so designated by federal law (5 U.S.C. § 6103) or by the law of the state where the relevant office sits (FRCP 6(a)(4)); for Salem, Oregon that is the ORS 187.010 list, including the Saturday→preceding-Friday / Sunday→following-Monday observation convention. Oregon's day-after-Thanksgiving is a state-employee holiday by practice, **not** a legal holiday under ORS 187.010 — do not add it without verifying the statute.
- Hour-unit periods (the operative "24 hours") are absolute clocks; the day-based rollover in FRCP 6(a) is written for "a period stated in days or a longer unit", so no rollover applies — the tool should still report `holiday_hits` and the next business day for information. On `2026-08-24`/`2026-08-25` (Monday/Tuesday) no Oregon or federal holiday occurs, so the answer is the same under either reading and there is **no brief conflict**; Draft must keep the two behaviors distinguishable rather than hard-coding "no adjustment".
- All instants are emitted with offsets in `America/Los_Angeles` (`-07:00` while PDT).

**R6 — Versioning and correction (simulator design choice).** Drafts are numbered; a `draft` may be revised before it becomes `final`; once saved/final it is immutable and correction happens by supersession with a reason and at least one changed input reference (new assessment version, new measured value, new controlling section). The superseded version stays retrievable so a reader can see the original `1.20 vs 1.60` determination and the later clearance basis. Withdrawal/amendment of the actual DEQ notice is DocketDispatch's; this member only supplies the superseding stipulation id.

**R7 — Operator guidelines (4 crisp policy rules for this member).**
1. Quote the section you actually fetched; never state a threshold from the index result alone.
2. Never call a clause changed because its number changed — and never call it unchanged when an operand moved.
3. Every deadline names its trigger instant, duration, jurisdiction and calendar/ruleset version; no bare dates, no hard-coded holiday lists.
4. Cite the case and assessment reference verbatim as received (`MON-2026-0824`, the HydroPlumeCalc assessment id/version); never recompute transport, never operate valves, never redact, never file.

**Unresolved / for Draft.** Exact wording of §4.2 and §5.1 bodies; the `>` vs `>=` boundary language; which trigger instant governs the 24-hour clock (determination at `08:00` vs projected arrival at `14:00`); the similarity default; whether `draft` allows in-place revision or strictly version-bumps; and all local ids/envelopes/pagination. None of these is fixed by a vendor API — the source-verified facts are only the time-computation and holiday rules and the two-stage index pattern.

## 6. Reference Data

Required lookups, kept small; counts and extra distractor documents are Draft's fixture choice.

**Regulatory documents (fixture; brief-fixed rows marked ★).** Needed by `search_regulatory_index`, `get_regulatory_document`, `diff_contract_clauses`.

| doc_id | doc_type | jurisdiction | effective_date | supersession |
|---|---|---|---|---|
| ★ `DEC-2024-OR-11` | consent_decree | OR (OR-DEQ / court) | 2024 (fixture) | superseded in part by `SUPP-2026-OR-04` §5.1 |
| ★ `SUPP-2026-OR-04` | supplemental_order | OR | `2026-07-01` | supersedes `DEC-2024-OR-11` §4.2 |
| fixture distractor, e.g. a 2025 nitrate/bacteria order | administrative_rule | OR | 2025 | — |

**Regulation sections.** ★ `DEC-2024-OR-11 §4.2` — mandatory intake bypass + 24-hour DEQ notice, threshold `3.00 ug/L`, `superseded_by SUPP-2026-OR-04 §5.1`. ★ `SUPP-2026-OR-04 §5.1` — same obligation restated, threshold `1.20 ug/L`, effective `2026-07-01`. Other sections (headings/`ordinal`/`source_note`) are fixture.

**Supplier indemnity contracts (diff target).** One `contract_id` with two `version`s whose clause labels shift between versions while one clause's indemnity cap changes in `USD` — this exercises the label-independent matcher outside the regulation pair.

**Statutory calendars (closed catalog; needed by `compute_statutory_deadline`).** `OR` per ORS 187.010 and `US-FED` per 5 U.S.C. § 6103, `calendar_version = "2026"`; observation convention Saturday→Friday, Sunday→Monday. 2026 entries (≤10 shown):

| code | OR 2026 | US-FED 2026 |
|---|---|---|
| NEW_YEAR | Jan 1 | Jan 1 |
| MLK | Jan 19 | Jan 19 |
| PRESIDENTS | Feb 16 | Feb 16 |
| MEMORIAL | May 25 | May 25 |
| JUNETEENTH | Jun 19 | Jun 19 |
| INDEPENDENCE | Jul 4 (Sat → Jul 3 observed) | Jul 4 (Sat → Jul 3) |
| LABOR | Sep 7 | Sep 7 |
| COLUMBUS / INDIGENOUS | — (not an Oregon legal holiday) | Oct 12 |
| VETERANS | Nov 11 | Nov 11 |
| THANKSGIVING | Nov 26 | Nov 26 |

August 2026 has no entries on either list — the fact the workflow relies on.

**Closed vocabularies / units.** `doc_type`, `jurisdiction`, `outcome`, `status`, `obligation` codes as in §3; concentration units `ug/L` (base) and `mg/L` (`1 mg/L = 1000 ug/L`); `hours`/`days`; `USD` appears only as a contract clause operand — no monetary workflow exists here, so no payment instruments or FX are needed.

**Cross-member references this member consumes/produces (not lookup tables).** Consumes: the HydroPlumeCalc assessment reference for `MON-2026-0824` (`1.60 ug/L`, arrival `2026-08-24T14:00:00-07:00`) and, in the alternate path, a later readback below `0.40 ug/L`. Produces for DocketDispatch: `stipulation_id`/`version`, controlling citation `SUPP-2026-OR-04 §5.1` with the superseded `DEC-2024-OR-11 §4.2` comparison, `diff_id`, `deadline_id` and the final due instant. These arrive as caller-supplied citations; there is no shared store, so a seeded example is not an eligibility catalog and a stub assertion cannot override the stored document state.

## 7. Response Examples

**Limitation stated plainly:** ClauseDiffBench has **no verified vendor API**; its tool envelopes, ids, pagination and error JSON are simulator-local and left to Draft (BFCL/Toolathlon/tau3-bench define function schemas, not HTTP responses). The only source-verified *shapes* are the government-API analogues for the two stages, offered as reference for the metadata-vs-body split — field sets below follow the Federal Register API v1 and eCFR API v1 documentation from memory of those docs and may omit optional keys:

Stage-1 analogue (Federal Register API `GET /documents.json?conditions[term]=…`) — metadata + envelope, **no body**:
```
{ "count": 1, "description": "Documents matching …", "total_pages": 1,
  "next_page_url": null,
  "results": [ { "document_number": "2026-XXXXX", "type": "Rule",
                 "title": "…", "publication_date": "2026-06-24",
                 "citation": "91 FR …", "effective_on": "2026-07-01",
                 "raw_text_url": "https://…", "html_url": "https://…" } ] }
```
Stage-2 analogue (eCFR API content fetch) — body + source notes for one section:
```
GET /api/renderer/v1/content/enhanced/2026-08-24/title-40?part=141&section=141.1
→ { "identifier": "141.1", "name": "…", "label": "…",
    "content": "<DIV>…section text…</DIV>", "source_note": "[81 FR …]" }
```
Its structure endpoint (`/api/versioner/v1/structure/{date}/title-40.json`) is the analogue for a table-of-contents read.

ClauseDiffBench's own shapes to be designed locally, with these guaranteed semantics: stage-1 rows carry `doc_id`/`citation`/`effective_date` and **must not** carry body text, snippets or thresholds; `fetch_regulation_section` must expose heading + structured body + `effective_date` + `source_note` + `superseded_by`; `diff_contract_clauses` rows must expose both labels, `outcome`, `similarity` and `operand_changes` (so `3.00 ug/L → 1.20 ug/L` is visible and `4.2 → 5.1` is labeled renumbering); `compute_statutory_deadline` must expose `raw_due_instant`, `final_due_instant`, `adjustment`, `holiday_hits`, `ruleset_version` (expected `2026-08-25T14:00:00-07:00` / `2026-08-25T21:00:00Z` with no adjustment); stipulations must expose version, status, cited refs and `exceedance: true` with `obligations: ["intake_bypass","deq_notice_24h"]` for the opening case.