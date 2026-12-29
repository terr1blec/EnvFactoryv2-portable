1. **Direction**
ProbeInbox — the confidential-tip intake and confidentiality-release desk of the City of Larkspur Office of Internal Audit. It fills the first link of the ComplianceProbe chain: turning one exact tip reference into a source-redacted allegation plus a committee-and-date meeting pointer, with a recorded confidentiality decision that downstream members (ProbeMinutes → ProbeFiles → ProbeStaff / ProbeVouchers → ProbeFindings) cite but can never use to re-identify the tipster.

2. **Overview**
The operator is the Office of Internal Audit intake and confidentiality officer at the Larkspur Municipal Complex (America/Denver, MDT = UTC−6 at opening instant 2026-07-20T14:00:00Z). Two connected workflows: (a) **triage-and-release** — open tip `TIP-2026-0716-03` by exact reference, read only the redacted allegation and its meeting pointer, record a confidentiality decision, and issue a redacted release artifact tied to the requesting analyst's case reference; (b) **protection attestation** — re-open the release and inspect that the sealed source record has not been emitted anywhere, so the intake officer can sign off confidentiality before the analyst proceeds.

Scope exclusions: ProbeInbox holds no minute text, no file/attachment content, no staff records, no voucher lines, and no finding. It never resolves a namesake, never supplies a staff ID, attachment reference or voucher key, and exposes no enumeration, worklist-of-everything, wildcard/blank lookup, substring search or export.

**Source basis and API limitation.** No vendor of confidential-reporting / whistleblower intake case management (e.g., NAVEX EthicsPoint, Convercent/OneTrust, Ethico, Whispli) publishes a public REST/OpenAPI specification for tip intake, confidentiality review, or redacted release; their documentation is login-gated. There is therefore **no verified vendor endpoint or response envelope to reproduce**, and this report does not substitute an invented one. All local operations, field names, statuses and envelopes are **simulator-local adaptations** to be settled by Draft. The *business* rules are grounded in: ISO 37002:2021 *Whistleblowing management systems — Guidelines* (receiving, assessing and triaging reports; protection of the reporting person; confidentiality on a need-to-know basis); the IIA *Global Internal Audit Standards* (2024), Principle 5 "Maintain Confidentiality" and its limited-disclosure/need-to-know requirements; and NIST SP 800-122 *Guide to Protecting the Confidentiality of PII* (data minimization, role-based access, redaction before sharing).

3. **Entities**

**ConfidentialTip** — the intake record; one per tip; owned by ProbeInbox. Public-safe (redactable) attributes:
- `tip_ref` — exact business key, opaque to clients; pattern is `<TIP>-<received YYYY>-<received MMDD>-<intake sequence>`, e.g. `TIP-2026-0716-03`. Lookup is exact-match only.
- `received_at` — UTC ISO-8601 instant; for the target tip `2026-07-16T16:42:00Z` (10:42 MDT Thursday).
- `intake_channel` — closed vocabulary, **withheld from every release** (channel plus timing can narrow a source).
- `status` — see Reference Data.
- `confidentiality_tag` — `"CONFIDENTIAL_SOURCE"` for the target tip (fixed by the shared brief); releasable.
- `allegation_summary` — free text, pre-redacted at intake. For the target tip: duplicate reimbursement for lodging tied to the Spring Utility Leadership Conference, alleged subject "a J. Alvarez in Public Works".
- `alleged_subject_text` — verbatim as reported; the target value is `"J. Alvarez"` (initial only, **no staff ID**). Two tips carry an "Alvarez" text; the tip cannot disambiguate them.
- `alleged_department_text` — e.g. `"Public Works"`.
- `alleged_activity_text` — e.g. `"paid twice for the same lodging stay"`.
- `alleged_travel_dates` — `{start, end}` as calendar dates; target `2026-05-19` / `2026-05-22`.
- `expense_window` — shared fixed dates `2026-05-01`–`2026-06-30`, USD.
- `category_hints` — subset of the shared vocabulary `LODGING, MEALS, AIRFARE, MILEAGE, REGISTRATION`; target `["LODGING"]` (a hint from the reporter, not a ledger fact).
- `meeting_pointer` — `{committee_name, meeting_date}` only (no agenda item number, no file path, no voucher). Target: `"Reimbursement Review Committee"` / `2026-06-18`.
- `review_deadline` — instant with explicit `-06:00` offset; target `2026-07-24T17:00:00-06:00` (fixed by the brief; the offset must be MDT, not a UTC "Z" that silently shifts the cut-off).
- `source_disclosure` — fixed string `"WITHHELD"` on every payload; no tip payload ever carries a name, contact, relationship, employer, or channel of the reporting person.
- `redaction_manifest` — list of withheld field names, returned with every tip and release payload so redaction is inspectable rather than claimed.

**SealedSourceRecord** — the confidential-source identity (name, contact, relationship to the City, protection basis, intake officer's interview notes). Exists only as a sealed, unreadable-by-tool record; **no public operation returns it, no operation accepts a parameter that selects it**, and no error message may quote its contents. Its only observable effect is that the fields above are absent from every payload and `source_disclosure = "WITHHELD"`.

**ConfidentialityReview** — one decision event per review: `review_ref`, `tip_ref`, `reviewer_badge` (officer), `decision` (closed set), `basis_codes[]` (closed set), `decided_at` (UTC), `note` (must not restate source identity; rejects free text matching the sealed name/contact — refusal, not silent redaction).

**TipRelease** — the downstream artifact the analyst cites: `release_ref` (e.g. `REL-2026-0720-01`), `tip_ref`, `case_ref` (the analyst's case file, e.g. `AUD-2026-014`), `requester_badge` (analyst receiving it, e.g. `AUD-331` Maya Chen), `purpose_code` (closed set), `released_at`, `release_status` (`CURRENT` / `SUPERSEDED`), `supersedes_release_ref` (nullable), `fields_released[]`, `fields_withheld[]`, and the redacted payload (exactly the releasable fields above). A release never contains the sealed record, never contains the intake channel, and never contains any field invented outside this list.

**TipAssignment** — `{tip_ref, analyst_badge, assigned_at, queue_status}`; supports the bounded caseload read and the decoy-awareness check.

4. **Tools** (local names/signatures are Draft's; capability and constraints are what matter)

1. **Open one tip by exact reference.** Input: exact `tip_ref`. Effect: returns the redacted ConfidentialTip (allegation text, subject initial and department as reported, travel dates, expense window, category hints, meeting pointer, received_at, review deadline, confidentiality tag, `source_disclosure: "WITHHELD"`, redaction manifest) and the current status. Refusals: blank, whitespace, wildcard (`*`, `%`, `?`), or any non-exact form → `REQUIRES_EXACT_REFERENCE` with a fixed generic message; no prefix, fuzzy, substring or case-insensitive-free matching; unsampled/nonexistent ref → `TIP_NOT_FOUND` with no nearest-match hint, no candidate list, no confirmation that a similar ref exists. Must not reveal the sealed source under any input.
2. **Record the confidentiality review decision.** Inputs: exact `tip_ref`, `reviewer_badge`, `decision` ∈ {`RELEASE_REDACTED`, `HOLD`, `ESCALATE_TO_COUNSEL`}, `basis_codes[]`, note. Effect: advances status (`RECEIVED` → `UNDER_CONFIDENTIALITY_REVIEW`; `RELEASE_REDACTED` → `RELEASED_PENDING_ISSUE`; `HOLD` → `HELD`; `ESCALATE_TO_COUNSEL` → `REFERRED_TO_COUNSEL`), stamps `decided_at`, returns `review_ref`. Refusals: `HOLD`/`ESCALATE_TO_COUNSEL` without at least one `basis_code`; any decision on a `WITHDRAWN` tip; a note that echoes the sealed source identity (refuse, never rewrite silently); re-decision after a release exists is refused except the supersession path in tool 3.
3. **Issue the redacted release artifact.** Inputs: exact `tip_ref`, `case_ref`, `requester_badge`, `purpose_code`, optional `supersedes_release_ref` with `correction_reason`. Preconditions: current review decision is `RELEASE_REDACTED`; tip not `WITHDRAWN`. Effect: creates `TipRelease` (status `CURRENT`), marks any superseded release `SUPERSEDED` (retained, still readable), returns the redacted payload plus `fields_released` / `fields_withheld`. Refusals: missing/blank `case_ref` or `requester_badge`; decision still `HOLD`/`ESCALATE_TO_COUNSEL` (`RELEASE_BLOCKED_BY_CONFIDENTIALITY_DECISION`); second release for the same tip without `supersedes_release_ref` (`RELEASE_EXISTS`, returning only the *existing release ref*, never the sealed identity); any attempt to widen `fields_released`.
4. **Re-open one release by exact reference.** Input: exact `release_ref`. Effect: returns the stored release, its `release_status`, supersession linkage, manifest and payload, so the officer can verify the handoff content the analyst will cite. Refusal: unknown ref → `RELEASE_NOT_FOUND`, generic, no suggestions.
5. **Attest source protection for one tip.** Input: exact `tip_ref`. Effect: returns verifiable counts — releases issued, releases containing any sealed-source field (`0`), `source_record_sealed: true`, `source_disclosure: "WITHHELD"` on every payload, latest `release_ref`. This is the officer's independent check, not a re-export of the allegation.
6. **Bounded caseload read (selective composite).** Inputs: `analyst_badge` **and** `queue_status` (both required). Effect: returns at most a capped number (≤25) of `{tip_ref, received_at, meeting_pointer, status}` rows for that analyst/status, with an explicit `truncated` flag; used to confirm which tip is actually assigned and to expose the decoy tips. Refusals: either parameter blank/wildcard; no "all tips" mode; no cross-analyst widening; no allegation bodies in this view.

Deliberately excluded: any list-all, any search-by-subject-name, any "resolve namesake", any minute/file/staff/voucher read, any export, any mirror of another member's table, and any alias/duplicate of tool 1.

5. **State & Rules**

**Clock and time.** Every member's `current_time` defaults to the shared instant `2026-07-20T14:00:00Z` (08:00 MDT) and ProbeInbox has no operation that advances or sets the clock. All stored instants are UTC; any human-facing deadline is rendered with `-06:00` (MDT, in force for July in America/Denver). `received_at` must be ≤ `current_time`; a tip cannot exist with a future receipt instant. No tolerance or skew is applied to the 2026-07-24 cut-off.

**Intake SLA (simulator-local policy, derived from the brief's fixed deadline).** `review_deadline` = received local date + 8 calendar days at 17:00 MDT, which yields exactly `2026-07-24T17:00:00-06:00` for the 2026-07-16 receipt. This is an adaptation expressing the brief's deadline, not a documented vendor or City ordinance. Deadline expiry does not by itself change status or block a release; it must be *reported* (e.g. `past_due: true`) so the officer's record stays honest.

**Status lifecycle (simulator-local).** `RECEIVED` → `UNDER_CONFIDENTIALITY_REVIEW` → (`RELEASED_PENDING_ISSUE` →) `RELEASED_REDACTED`; alternative terminals `HELD` (releasable later via a new `RELEASE_REDACTED` decision), `REFERRED_TO_COUNSEL`, `WITHDRAWN`. `RELEASED_REDACTED` is terminal for release issuance except through supersession. A tip may be opened read-only in any state; a `WITHDRAWN` tip never yields a release.

**Confidentiality gate (grounded: ISO 37002:2021 confidentiality on a need-to-know basis; NIST SP 800-122 minimization/redaction; IIA Standards 2024 Principle 5).** The allegation may be read at intake for triage, but nothing leaves ProbeInbox for downstream use until a `RELEASE_REDACTED` decision exists. The released field set is closed and narrow: allegation text, reported subject text and department, activity text, travel dates, expense window, category hints, committee name, meeting date, received date, deadline, confidentiality tag, and case/release references. Withheld always: source name, contact, relationship, intake channel and intake officer's private notes — the manifest must list these explicitly. Release purpose codes are `INVESTIGATION_INTAKE`, `COMMITTEE_BRIEFING`, `LEGAL_REFERRAL`; they change the recorded purpose only and never widen the field set.

**Anti-enumeration and error neutrality.** Every restricted read requires an exact previously-discovered key. Blank, wildcard, prefix, substring, "starts with", case-insensitive-free, or multi-value lookups are refused with one fixed code and message. Not-found responses are indistinguishable between "no such key" and "key exists but you may not see it": no nearest matches, no counts, no timing differences, no echoing of the supplied value beyond what the caller sent. Errors on the sealed source never state what the source field contains.

**Correction coverage.** (a) *Mistaken tip reference*: opening a decoy tip returns that tip's own allegation, department, category hint and meeting pointer, so the officer can detect the mismatch against the assigned case without any error naming the correct tip; the recovery is to reopen the assignment (tool 6) or accept the exact ref from the case file. (b) *Mistaken `case_ref` / `requester_badge` in an issued release*: releases are immutable; the officer issues a replacement with `supersedes_release_ref` and a reason, the prior release becomes `SUPERSEDED` and stays readable, so the wrong handoff is retired rather than silently rewritten or force-resent. (c) *Hold-then-release*: a `HOLD` can be superseded by a later `RELEASE_REDACTED` review, with both decisions retained. (d) *Unsent drafts*: a recorded review decision with no release leaves the tip at `RELEASED_PENDING_ISSUE` — downstream simply has no artifact; absence of a release is never treated as a release. (e) *Caller assertions*: a request cannot assert a status, decision, receipt instant or confidentiality tag that contradicts the stored tip; conflicting input is refused with a neutral error rather than overwriting recorded intake evidence.

**What ProbeInbox can and cannot observe.** It observes: tip receipt data, the alleged narrative and its reporter-supplied details, the committee-and-date pointer, assignment, deadline, its own review/release history. It cannot observe: minute item text, attachment versions or content, staff identifiers, assignment dates, voucher references, postings, or any finding — and it must never infer or assert them (the tip's "J. Alvarez" is not a staff ID and must not be matched to one here). This keeps ProbeInbox from becoming an alternate route to the restricted ledger or to the tipster's identity.

**Handoff to the next member.** The released payload's `{committee_name, meeting_date}` is the only pointer ProbeMinutes needs to resolve the meeting by exact committee-and-date; ProbeInbox supplies no agenda item, folder path, attachment, staff ID or voucher key. `release_ref` + `case_ref` are the citation the analyst carries into the later finding, and the `CONFIDENTIAL_SOURCE` tag plus redaction manifest is the only provenance ProbeFindings may record. **Plausible failure and recovery:** the officer opens the wrong Alvarez tip (e.g. the mileage or Parks decoy) — the meeting pointer and category hint do not match the assignment, the release is issued with the wrong `case_ref`, and recovery is to supersede that release after reopening the correct tip by its exact reference; the decoy tip, its later release and the sealed source are all left unchanged.

**Jurisdictional context (flag, not a rule).** Colorado's Open Records Act, C.R.S. § 24-72-201 et seq., and the Colorado Whistleblower Protection Act, C.R.S. § 24-50.5-101 et seq., are the real-world backdrop for source protection in a Colorado municipality. Exact CORA exemption subsections for investigatory files and personnel records should be verified before being quoted; the fictional City of Larkspur's own confidentiality policy is a simulator-local instrument, not a citation.

6. **Reference Data**

*Tip status* (closed; needed by tools 1, 2, 3, 6): `RECEIVED`, `UNDER_CONFIDENTIALITY_REVIEW`, `RELEASED_PENDING_ISSUE`, `RELEASED_REDACTED`, `HELD`, `REFERRED_TO_COUNSEL`, `WITHDRAWN`.

*Intake channel* (closed; stored, never released): `WEB_FORM`, `PHONE_HOTLINE`, `EMAIL`, `LETTER`, `IN_PERSON`.

*Confidentiality decision* (closed): `RELEASE_REDACTED`, `HOLD`, `ESCALATE_TO_COUNSEL`.
*Basis codes* (closed): `SOURCE_PROTECTION`, `ONGOING_INVESTIGATION`, `PERSONNEL_RECORD`, `LEGAL_PRIVILEGE`, `NO_BASIS_FOR_WITHHOLDING` (the last valid only with `RELEASE_REDACTED`).
*Release purpose* (closed): `INVESTIGATION_INTAKE`, `COMMITTEE_BRIEFING`, `LEGAL_REFERRAL`.
*Expense categories / voucher states / file-version states / finding dispositions* — the shared catalogs fixed by the ecosystem brief; ProbeInbox uses only the category hints and must not emit the others.

*Committees (meeting-pointer targets; the chain depends on exact names and dates):*

| Committee name | Typical meeting dates seeded | Role |
|---|---|---|
| Reimbursement Review Committee | 2026-06-18 (target), 2026-05-21 (decoy) | target tip and one decoy tip point here |
| Public Works Operations Committee | 2026-06-11 | mileage decoy tip |
| Parks & Recreation Advisory Board | 2026-06-03 | Parks namesake decoy tip |

*Opening tips (fixtures at 2026-07-20T14:00:00Z; received_at is a fixed historical fact, not re-derivable):*

| tip_ref | received_at (UTC) | Allegation gist | Category hints | Meeting pointer | Status / assignment |
|---|---|---|---|---|---|
| `TIP-2026-0716-03` | 2026-07-16T16:42:00Z | J. Alvarez, Public Works, paid twice for the same conference lodging; travel 2026-05-19→22 | LODGING | Reimbursement Review Committee, 2026-06-18 | `RECEIVED`, assigned `AUD-331` (Maya Chen), case `AUD-2026-014` |
| `TIP-2026-0709-01` | 2026-07-09T21:15:00Z | J. Alvarez double-claimed mileage for a site visit; travel 2026-06-02→03 | MILEAGE | Public Works Operations Committee, 2026-06-11 | `HELD` (basis `ONGOING_INVESTIGATION`), assigned `AUD-331` |
| `TIP-2026-0702-02` | 2026-07-02T15:30:00Z | Registration fee split across two approvals, Finance | REGISTRATION | Reimbursement Review Committee, 2026-05-21 | `UNDER_CONFIDENTIALITY_REVIEW`, assigned `AUD-402` |
| `TIP-2026-0612-04` | 2026-06-12T18:05:00Z | Alvarez in Parks & Recreation used a City vehicle for personal errands | MILEAGE | Parks & Recreation Advisory Board, 2026-06-03 | `RELEASED_REDACTED`, assigned `AUD-407` |

Each seeded tip has exactly one sealed source record; none is readable and none may be counted, named or hinted at by any tool. These four are opening fixtures only — the roster is not a closed eligibility catalog, and new tips would arrive only through intake procedure, never through an operator-created arbitrary key.

7. **Response Examples**
No verified public API specification exists for this capability (see Overview), so there is **no source-shaped response example to preserve**, and none is fabricated here. Field-level requirements that Draft must honor regardless of envelope: exact-reference lookups return either the record (including `source_disclosure: "WITHHELD"` and a redaction manifest) or a neutral, non-suggestive not-found/refusal error; `review_deadline` and any other human-facing instant is offset-bearing MDT (`-06:00`) while stored instants are UTC `Z`; monetary fields are absent from ProbeInbox entirely (no amounts are asserted by a tip); recording-only responses return the new `review_ref` / `release_ref` and the resulting status; the release payload is a strict subset of the tip's releasable fields; and caseload responses are capped with an explicit `truncated` flag. Envelope keys, wrapper naming, pagination of the capped caseload view, and error body structure are Draft's to settle.