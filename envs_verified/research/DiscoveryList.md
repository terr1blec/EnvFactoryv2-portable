## 1. Direction

**DiscoveryList** — the disclosure register console for Harlow & Finch LLP's disclosure register clerk, the fourth member of LegalDiscoveryHub. It fills the ecosystem's gap for a **register of record**: the one place where a revision-aware disclosure decision for cycle SUPP-2026-07 is recorded as *selected* or *excluded* candidates with surviving reason codes, cross-console source references and a vault-verification reference, then sealed and re-read as an immutable, independently inspectable register — without copying DiscoveryVault's restricted exhibit table.

## 2. Overview

The operator is the disclosure register clerk at Harlow & Finch LLP, Boston, Massachusetts, working at 10:00 EDT on Monday 20 July 2026 (shared `initial_time` 2026-07-20T14:00:00+00:00). Two connected workflows run in one console: (a) **record** — the clerk opens cycle SUPP-2026-07 for matter 2026-CV-04187 by the exact composite of matter number and cycle code, records the selected exhibit that DiscoveryTree's effective 16 July attachment revealed and DiscoveryVault verified for OUTSIDE-COUNSEL, and records the rejected candidates (the 9 July voided schedule candidate as SUPERSEDED, the 2025 retired reference as NO-MATCH if still relevant) each with its own reason and source references; (b) **seal and inspect** — the clerk runs an independent completeness check, seals the cycle, and re-reads the sealed register; later correction of a wrong entry goes through a voided entry (pre-seal) or a successor action (post-seal), never by editing history.

Scope is deliberately narrow: the register stores **disclosure metadata only** — matter/cycle identity, candidate references, document version and execution date, one audience, one confidentiality code, the vault verification reference plus its outcome token, and dated source references. It does **not** hold exhibit content, titles as authority, permitted-audience arrays, vault check details, custodian notes, or any enumeration/search/export surface; no `list_all`, wildcard, blank or fuzzy lookup exists. Excluded from scope: receiving mail, resolving folders, opening exhibits, lodging verifications, and creating cycles on the fly.

**Source grounding and limitation.** No public vendor API exposes a law-firm disclosure register, and the Massachusetts Trial Court's e-filing channel (Odyssey File & Serve, Tyler Technologies) is not a public API for register records — so this member has **no verified vendor contract**. Its business rules are grounded in Massachusetts civil practice: a party withholding or producing documents must describe them in a way that lets the other side assess the claim *without revealing protected content* (Mass. R. Civ. P. 26(b)(5), mirroring the federal privilege-log rule), a continuing duty to supplement or correct earlier responses (Mass. R. Civ. P. 26(e)), and court-ordered impoundment/sealing under the Massachusetts **Trial Court Rule VIII, Uniform Rules on Impoundment Procedure**. Those sources support the metadata-only field set, the "correction, never delete" rule and the distinct, auditable seal step; the register's `seal` is a local register action, **not** a court impoundment order. Local wire shapes, enums and envelopes are simulator choices for Draft. Note also that the shared docket number `2026-CV-04187` is a stylized format preserved as a fixed shared fact (real Suffolk Superior Court civil docket numbers in MassCourts carry a county-code form such as `2384CVnnnnn`); do not "correct" it.

## 3. Entities

### DisclosureCycle (register cycle) — owned by DiscoveryList
The register's unit of work and the target of every exact lookup. Public identity is the **composite** `(matter_number, cycle_code)` — never a cycle code alone (matter 2026-CV-04178 also uses a supplemental cycle code in the fixture set), never a local register key.

- `matter_number` — string, exact, e.g. `2026-CV-04187`. Fixed shared fact; no fuzzy match, no suggestion of similar matters in errors.
- `matter_caption` — `Tessellate Systems, Inc. v. North Quarry Logistics LLC`; `court_name` — `Suffolk Superior Court`; `jurisdiction` — `Boston, Massachusetts, USA`; `time_zone` — `America/New_York`.
- `cycle_code` — `SUPP-2026-07`.
- `correspondence_window` — `{from: 2026-07-06, to: 2026-07-17}`, both dates inclusive; the admissibility window for cited counsel sources.
- `production_due_date` — `2026-07-22` (date only, no time; a legitimate future attribute).
- `state` — local enum `OPEN | SEALED`.
- `revision` — monotonic integer, incremented on every accepted write and on seal; used as the concurrency guard.
- `opened_at`, `opened_by` (clerk), `sealed_at`, `sealed_by`, `seal_note`.
- `supplement_status` — derived local flag `READY | ON_HOLD`; `ON_HOLD` whenever the cycle is sealed with zero ACTIVE selected entries (the "supplement remains on hold" outcome).
- `entries` — the selected and excluded entries below, returned together for the one cycle requested.
- Cap entries per cycle at a small bound (e.g. 200) so a "register read" can never become a bulk export.

### SelectedEntry — a candidate cleared for disclosure
- `entry_key` — local register key (opaque, e.g. `SEL-0001`); unique within the cycle; not a lookup key anywhere else.
- `exhibit_reference` — opaque discovered token from DiscoveryTree's `read_attachment_descriptor` / DiscoveryVault; do not print a real value in descriptions, fixtures or initial requests.
- `document_version` — the vault's version identifier for the chosen version (opaque).
- `document_type` — e.g. `Master Services Agreement`; `execution_date` — `2024-11-12` (grounded: the executed MSA dated 12 November 2024).
- `audience` — one value from the shared closed set (here `OUTSIDE-COUNSEL`).
- `confidentiality_code` — one value from the shared closed set, as reported by the vault verification (e.g. `CONF-ATT`).
- `vault_verification` — `{verification_reference, outcome, verified_at}` where `verification_reference` is DiscoveryVault's `DisclosureVerification.verification_reference` and `outcome` is the vault's own outcome token stored **verbatim**; `verified_at` is the vault's `as_of`/request timestamp, not the clerk's clock.
- `sources` — array of at least two dated, typed references, e.g. `{kind: MAIL-MESSAGE, reference: <16 July message_ref>, dated: 2026-07-16}`, `{kind: MAIL-THREAD, reference: <thread_ref>, dated: 2026-07-16}`, `{kind: FOLDER-FILE-VERSION, reference: <file_key/version_id>, dated: 2026-07-16}`. `kind` is a local enum `MAIL-MESSAGE | MAIL-THREAD | FOLDER-FILE-VERSION | FOLDER-POINTER | VAULT-VERIFICATION`.
- `status` — shared set, `ACTIVE | VOID` for a register entry (never deleted).
- `recorded_at`, `recorded_by`, `voided_at`, `voided_by`, `void_reason_code`, `void_note`.

**Anti-mirror constraint:** a SelectedEntry must not carry the exhibit title, document body, `permitted_audiences` array, vault `checks` detail, custodian identity, designation history or vault audit rows. One audience and one confidentiality code state what was cleared; the verification reference is the pointer back to the restricted record. Do not add `permitted_audiences: [...]`.

### ExcludedEntry — a candidate rejected, with a surviving reason
- `entry_key` — e.g. `EXC-0001`.
- `candidate_reference` + `candidate_kind` — local enum `FOLDER-FILE-VERSION | FOLDER-POINTER | MAIL-MESSAGE | EXHIBIT-REFERENCE`; the reference is the exact upstream key the clerk read (a voided version id, the 9 July message ref, the 2025 message ref, or an exhibit reference/version that failed a vault check).
- `reason_code` — shared closed set: `SUPERSEDED | AUDIENCE-MISMATCH | NO-MATCH`. Required; free-text reasons refused.
- `observed_status` — nullable, shared status set `ACTIVE | VOID | WITHDRAWN`, as reported by the source console (folder version governance status or exhibit version status) when one was observed.
- `vault_verification` — nullable `{verification_reference, outcome, verified_at}`; required for `AUDIENCE-MISMATCH`.
- `sources` — dated typed references as above; for `SUPERSEDED` must include **both** the superseded candidate source and the later superseding source.
- `note` — bounded clerk text (short length cap), must not restate restricted content; `status`/`recorded_*`/`void_*` as for selected entries.

### CompletenessReport — the independent check artifact
`evaluated_at`, `cycle_reference {matter_number, cycle_code}`, `revision_evaluated`, `overall` `PASS | FAIL`, `counts {selected_active, excluded_active, voided}`, and `findings[]` of `{entry_key|null, code, field|null, message}` where `code` is a closed local catalog (e.g. `NO-CANDIDATES`, `MISSING-VERIFICATION`, `VERIFICATION-NOT-CLEARING`, `VERIFICATION-MATTER-MISMATCH`, `VERIFICATION-AUDIENCE-MISMATCH`, `CONFIDENTIALITY-CODE-UNKNOWN`, `EXCLUSION-REASON-MISSING`, `EXCLUSION-SOURCE-MISSING`, `SUPERSESSION-SOURCE-MISSING`, `SUPERSESSION-ORDER-INVALID`, `SOURCE-OUTSIDE-WINDOW`, `SOURCE-IN-FUTURE`, `DUPLICATE-SELECTION`, `VERIFICATION-REUSE`, `ENTRY-MATTER-MISMATCH`). Findings name the failing condition and the entry key only — never the correct exhibit, folder or pointer.

## 4. Tools

Six focused operations; no list-all, no search, no export, no report-download, no cross-member mirror. Every operation takes the `(matter_number, cycle_code)` composite for the subject cycle; blank, wildcard (`*`, `%`, `_`), prefix-only or pattern values are refused for both parts, and an unknown composite returns a single non-suggesting error (it must not disclose that a similarly numbered matter or a sibling cycle exists).

1. **`open_disclosure_register`** — the exact-cycle inspection. Inputs: `matter_number`, `cycle_code`. Effect: read-only; returns cycle header, `state`, `revision`, `seal` block, `supplement_status`, and the cycle's selected and excluded entries each with `status`, `reason_code`, `sources` and `vault_verification`; idempotent. Refusals: `BLANK-KEY`, `WILDCARD-NOT-PERMITTED`, `CYCLE-NOT-FOUND`. This is how the sealed register and the unaffected earlier cycle / similar matter are checked independently.
2. **`record_selected_exhibit`** — records one cleared candidate as an ACTIVE selected entry and increments `revision`. Inputs: `matter_number`, `cycle_code`, `exhibit_reference`, `document_version`, `document_type`, `execution_date`, `audience`, `confidentiality_code`, `vault_verification {verification_reference, outcome, verified_at}`, `sources[]`. Refusals name only the failed condition: cycle `SEALED`; blank or pattern exhibit reference/version; `audience` not in the shared set; verification outcome not the vault's clearing token (`VERIFICATION-NOT-CLEARING`); `verified_at` in the future, before the cycle's `opened_at`, or after the current instant; verification cited by another ACTIVE selected entry in this cycle (`VERIFICATION-REUSE`); duplicate active `(exhibit_reference, document_version, audience)` in the cycle (`DUPLICATE-SELECTION`); any source dated outside the correspondence window or after the current instant. It does not and cannot re-read DiscoveryVault; it validates internal consistency of the supplied verification and its time bounds.
3. **`record_excluded_candidate`** — records one rejected candidate as an ACTIVE excluded entry and increments `revision`. Inputs: `matter_number`, `cycle_code`, `candidate_kind`, `candidate_reference`, `reason_code`, `observed_status?`, `vault_verification?`, `sources[]`, `note?`. Refusals: cycle `SEALED`; `reason_code` outside the closed set; `AUDIENCE-MISMATCH` without a vault verification whose outcome indicates the audience check failed (`REASON-REQUIRES-VERIFICATION`); `SUPERSEDED` without a later-dated superseding source (`SUPERSESSION-SOURCE-MISSING`) or with the superseding source dated on/before the candidate (`SUPERSESSION-ORDER-INVALID`); `observed_status` outside `ACTIVE|VOID|WITHDRAWN`; any source outside the window or in the future; duplicate active exclusion for the same `(candidate_reference, reason_code)`.
4. **`void_register_entry`** — the pre-seal correction path for a mistaken reference, version, audience or a retracted verification. Inputs: `matter_number`, `cycle_code`, `entry_key`, `void_reason_code` (local set: `MISTAKEN-REFERENCE | WRONG-VERSION | WRONG-AUDIENCE | VERIFICATION-RETRACTED | SUPERSEDED-BY-CORRECTION`), `void_note` (required). Effect: entry `status` ACTIVE→VOID, retained and visible in every subsequent register read, excluded from completeness; `revision` incremented; idempotent on an already-VOID entry (returns unchanged, no new revision). Refusals: `CYCLE-SEALED` (post-seal immutability), `ENTRY-NOT-FOUND`, unknown void reason code. No delete operation exists.
5. **`check_register_completeness`** — the independent, read-only completeness evaluation, callable before and after sealing. Inputs: `matter_number`, `cycle_code`. Effect: evaluates the rules in §5 against ACTIVE entries only and returns a CompletenessReport; it mutates nothing (it may record `evaluated_at` for the log but must not change `revision` or entry state). Refusals: `CYCLE-NOT-FOUND`, blank/pattern keys. Must be usable by an auditor with no prior call in the session, and must produce identical findings for the same sealed register.
6. **`seal_disclosure_cycle`** — the terminal transition. Inputs: `matter_number`, `cycle_code`, `expected_revision`, `seal_note` (required when the cycle has zero ACTIVE selected entries, and recommended otherwise). Effect: on success sets `state = SEALED`, `sealed_at` (current instant, America/New_York), `sealed_by`, `supplement_status` (`READY` with ≥1 active selection, `ON_HOLD` with none), increments `revision`; after sealing every write operation refuses with `CYCLE-SEALED`. Refusals: completeness `FAIL` (`COMPLETENESS-FAILED`, returning the failing finding codes only); no ACTIVE candidates at all (`NO-CANDIDATES`); `expected_revision` stale (`REVISION-CONFLICT`, current revision returned; the clerk re-reads the register). A repeat seal whose `expected_revision` equals the sealed revision returns the sealed register unchanged (idempotent, no second seal event).

Concurrency guard on seal mirrors standard HTTP conditional-request semantics (RFC 9110 §8.8.3 ETag / §13.1.1 If-Match): the register's `revision` is the local equivalent.

## 5. State & Rules

**Lifecycle.** Cycle `OPEN → SEALED` only (no reopen; a later correction is a successor action, e.g. a fresh supplemental cycle that cites the sealed entries by key). Entry `ACTIVE → VOID` only. Nothing is ever deleted, and a voided entry stays in the register read so the correction is independently inspectable (Mass. R. Civ. P. 26(e) supplementation/correction logic; Mass. R. Civ. P. 26(b)(5) metadata-not-content logic).

**Completeness rules (evaluated over ACTIVE entries only).**
1. At least one ACTIVE candidate exists (`NO-CANDIDATES`).
2. Every ACTIVE selected entry has a `vault_verification` (`MISSING-VERIFICATION`), whose `outcome` is the vault's clearing token (`VERIFICATION-NOT-CLEARING`), whose `verified_at` is ≤ the current instant and ≥ `opened_at`, and whose verification is not cited by another ACTIVE selected entry in the cycle (`VERIFICATION-REUSE`).
3. Every ACTIVE selected entry's `audience` is in the shared audience set and its `confidentiality_code` in the shared confidentiality set (`CONFIDENTIALITY-CODE-UNKNOWN`).
4. Every ACTIVE excluded entry has a `reason_code` from the closed set (`EXCLUSION-REASON-MISSING`) and at least one source (`EXCLUSION-SOURCE-MISSING`); `AUDIENCE-MISMATCH` entries must cite a verification (`REASON-REQUIRES-VERIFICATION` reframed as a finding); `SUPERSEDED` entries must cite both the superseded and the later superseding source in ascending date order (`SUPERSESSION-SOURCE-MISSING` / `SUPERSESSION-ORDER-INVALID`).
5. Every cited source date lies within 2026-07-06…2026-07-17 and not after the current instant (`SOURCE-OUTSIDE-WINDOW` / `SOURCE-IN-FUTURE`).
6. No duplicate ACTIVE selection of the same `(exhibit_reference, document_version, audience)` (`DUPLICATE-SELECTION`); every entry's matter matches the cycle matter (`ENTRY-MATTER-MISMATCH`).
7. Zero ACTIVE selections is a *technical* PASS: the cycle can still be sealed, but `supplement_status` becomes `ON_HOLD` and the seal note must say so.

**Reason ↔ evidence mapping.** The register does not re-derive the vault's decision; it records the vault's verbatim outcome token and refuses an entry whose asserted reason contradicts the cited verification (a caller assertion cannot override known predecessor evidence). Concretely: a selected entry requires the clearing outcome for the stated audience; `AUDIENCE-MISMATCH` requires the audience-failure outcome; a candidate whose observed status is `VOID` or `WITHDRAWN` is recorded as `SUPERSEDED` with `observed_status` set, and must never be recorded as selected; a 2025 reference that never resolved to a current folder in DiscoveryTree is recorded as `NO-MATCH` with no verification. **Reconciliation flagged (brief-internal tension):** the shared code list makes `WITHDRAWN` a *status* and restricts exclusion reasons to `SUPERSEDED | AUDIENCE-MISMATCH | NO-MATCH`, while the alternate-outcome text says the clerk records "AUDIENCE-MISMATCH or WITHDRAWN as the exclusion reason." Resolution adopted here: keep the three-value closed reason catalog untouched and carry `WITHDRAWN` in `observed_status` on a `SUPERSEDED` (or `AUDIENCE-MISMATCH`, if the audience also fails) exclusion. This preserves the fixed shared catalog and expresses both behaviors; drafting an extra `WITHDRAWN` reason value would alter a fixed shared enum and should be avoided.

**Temporal rules.** All timestamps are America/New_York; the default `current_time` is exactly 2026-07-20T14:00:00+00:00 (10:00 EDT). No entry, seal or verification timestamp may be in the future; a cited source dated 2026-07-21 is refused rather than tolerated; the 2026-07-22 production due date is a future attribute, not a blocker for sealing on 20 July. Do not introduce clock skew.

**Correction coverage.** Mistaken identity: a selected entry built from the retired 2025 pointer or the 2026-CV-04178 namesake is refused at record time (pattern/blank checks) or must be voided pre-seal with `MISTAKEN-REFERENCE`/`WRONG-VERSION` and replaced; the evidence from the 9 July draft path is recorded as a `SUPERSEDED` exclusion, not a selection. Mistaken time: window and future checks above. Mistaken audience: `audience` outside the set is refused; a wrong-but-legal audience is corrected by void + re-record, not by edit. Retracted verification: if DiscoveryVault's `read_verification` shows the cited verification RETRACTED, the clerk voids the selected entry pre-seal (`VERIFICATION-RETRACTED`) and either records an exclusion with the matching reason or records a new selection on a fresh verification. Post-seal, a wrong entry is **not** editable or force-dispatched: the sealed register keeps it (visible, with any pre-seal void flags), and the correction is recorded in a successor action that cites the sealed entry key and is itself inspectable. Unsent drafts: nothing appears in the register until an explicit record call; the seeded cycle opens with zero entries and `supplement_status` unset.

**Evidence-scope limit (state honestly in the simulator).** DiscoveryList holds no shared internal key with the peer consoles and cannot re-verify DiscoveryVault, DiscoveryTree or DiscoveryMail. It validates the *internal consistency and time bounds* of the references the clerk copies in — not their truth. Its guarantees are: nothing is selected without a cited clearing verification, nothing is excluded without a reason, nothing silently disappears, and nothing changes after seal. Do not simulate a cross-console call to "confirm" a reference.

**Non-leakage invariant.** Every refusal names only the failed condition, the offending field and (where applicable) the local entry key. No error, finding or description may name the effective folder, the correct exhibit reference, the correct document version, the superseding message ref, or the existence/shape of the similarly numbered matter.

## 6. Reference Data

Closed catalogs below are shared, fixed facts; local enums are simulator choices.

| Table | Values (representative) | Needed by |
|---|---|---|
| Audiences (shared) | `OUTSIDE-COUNSEL`, `EXPERT-ONLY`, `COURT` | `record_selected_exhibit`, completeness rule 3 |
| Confidentiality codes (shared) | `CONF-ATT`, `CONF-AC`, `PUBLIC` (codes only; do not over-specify privilege semantics) | selected-entry validation |
| Evidence / entry statuses (shared) | `ACTIVE`, `VOID`, `WITHDRAWN` | `observed_status`, entry `status` |
| Exclusion reasons (shared, closed) | `SUPERSEDED`, `AUDIENCE-MISMATCH`, `NO-MATCH` | `record_excluded_candidate`, completeness rule 4 |
| Candidate kinds (local) | `FOLDER-FILE-VERSION`, `FOLDER-POINTER`, `MAIL-MESSAGE`, `EXHIBIT-REFERENCE` | exclusion recording |
| Source kinds (local) | `MAIL-MESSAGE`, `MAIL-THREAD`, `FOLDER-FILE-VERSION`, `FOLDER-POINTER`, `VAULT-VERIFICATION` | `sources[]` on both entry types |
| Void reason codes (local, closed) | `MISTAKEN-REFERENCE`, `WRONG-VERSION`, `WRONG-AUDIENCE`, `VERIFICATION-RETRACTED`, `SUPERSEDED-BY-CORRECTION` | `void_register_entry` |
| Cycle state (local) | `OPEN`, `SEALED` | cycle lifecycle |
| Supplement status (local, derived) | `READY`, `ON-HOLD` | seal output |

**Prerequisite fixtures (dates and identities fixed by the shared brief; entry contents are Draft's choice, seeded without pre-empting the day's task):**

- Cycle `2026-CV-04187` / `SUPP-2026-07`: OPEN, zero entries, `revision` 1, window 2026-07-06…2026-07-17, due 2026-07-22, opened on or before 2026-07-20 by the clerk. Caption/court as above. This is the only cycle the day's work touches.
- One **earlier sealed cycle for 2026-CV-04187** (e.g. `SUPP-2026-03`, sealed May 2026) with its own selected/excluded entries referencing *different* documents — never the executed MSA dated 2024-11-12, so the earlier register is a legitimate decoy and an unaffected-state check.
- One cycle for the **similar matter `2026-CV-04178`** reusing a supplemental cycle code (same cycle code, different matter) so the composite — not the cycle code — is the discriminator; sealed, with its own entry, untouched by today's work. Its exhibit records belong to DiscoveryVault, not here.
- Reference values fixed by the brief for this cycle: executed `Master Services Agreement` dated `2024-11-12` (document type and execution date are the independent attributes); the superseded candidate is the 9 July folder version whose draft SOW is dated `2025-02-03`; the retired 2025 counsel chain resolves to no current folder in DiscoveryTree.
- Opaque tokens (`exhibit_reference`, `document_version`, `verification_reference`, folder pointers, message refs, thread refs) must be discovered upstream at runtime and must not appear in descriptions, tool names, seeds of the *disabled* answer path, or errors. Use RFC 2606 `.example` domains for any fictional counsel domain fixture.
- No currency data is needed; no client/person directories are needed here.

## 7. Response Examples

No verified public specification exists for this console: no vendor publishes a litigation disclosure-register API, and the Massachusetts Trial Court e-filing channel is not a public contract. Consequently there is **no verified source response shape to reproduce**, and the register's record, list, seal and error JSON is left to Draft. The verified anchors to preserve instead are the rule-based field set and constraints cited above:

- Mass. R. Civ. P. 26(b)(5): withholding/claim descriptions must let the other party assess the claim **without revealing the protected information** — basis for storing references and one audience/confidentiality code rather than exhibit content or permitted-audience arrays.
- Mass. R. Civ. P. 26(e): duty to supplement/correct — basis for `void_register_entry`, successor-action corrections after seal, and the visible retention of superseded material.
- Massachusetts Trial Court Rule VIII (Uniform Rules on Impoundment Procedure): basis for treating `seal` as a distinct, recorded, auditable terminal step with a note, and for keeping the register metadata readable after sealing. Register sealing is a **local practice**, not an impoundment order.
- RFC 9110 §8.8.3 / §13.1.1 (ETag / If-Match): basis for the `revision`-guarded seal refusal `REVISION-CONFLICT`.
- Cross-member handoff keys are the peers' public tokens: `verification_reference` + `cycle_code` (DiscoveryVault `lodge_disclosure_verification` / `read_verification`), attachment descriptor fields `document_type` / `execution_date` / `document_version` / `exhibit_reference` (DiscoveryTree `read_attachment_descriptor`), and `message_ref` / `thread_ref` / pointer declaration (DiscoveryMail). Store them verbatim; do not rename, re-derive or mirror the peers' payloads.

### Open items for Draft
1. Align the selected-entry `outcome` token with DiscoveryVault's actual outcome vocabulary (store verbatim; treat only the clearing value as selectable) — the register validates consistency, not truth.
2. Adopt the reconciliation in §5 for `WITHDRAWN` (status, not exclusion reason) rather than extending the fixed three-value reason catalog.
3. Keep the real exhibit/folder/verification keys out of descriptions, seeds, and every error or completeness finding.