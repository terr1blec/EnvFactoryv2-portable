## 1. Direction

**DiscoveryVault** — the restricted exhibit registry for Harlow & Finch LLP's evidence vault custodian, filling the ecosystem gap between the case-folder library (DiscoveryTree) and the disclosure register (DiscoveryList): it is the only member that can confirm, for one exact exhibit reference, matter number and document version, whether the disclosed case, the executed document version and the proposed audience are all valid.

## 2. Overview

One operator works in DiscoveryVault: the evidence vault custodian at Harlow & Finch LLP in Boston, Massachusetts, at 10:00 EDT on 20 July 2026 (`current_time` = `2026-07-20T14:00:00+00:00`). The custodian receives an exhibit reference, document type, execution date and document version that DiscoveryTree published from the effective 16 July 2026 folder attachment (DiscoveryTree's `read_attachment_descriptor` already hands off "document type, execution date, document version and vault exhibit reference"), opens that exact exhibit under matter `2026-CV-04187` and the disclosed version, and then lodges a disclosure verification for cycle `SUPP-2026-07` at audience `OUTSIDE-COUNSEL`. The verification reference and its outcome are the vault's output; DiscoveryList records them as the basis of a selected or excluded register entry and never receives a copy of the exhibit table. Scope is read-plus-governance: the vault reads exhibit records and version history, issues and retracts verifications, and changes version **status** and **permitted audiences** only. It does not register new documents, store document bodies, resolve folder pointers, or own disclosure cycles — those stay with DiscoveryTree and DiscoveryList.

**Source status and limitation (important).** No public vendor API specification exists for "a law firm's restricted contract-exhibit registry", and this run has no search or extract tools, so no source product/version could be verified. The vault is therefore a **simulator-local adaptation** with a real business basis, not a reproduction of any vendor endpoint:

- Business basis for revision-aware, designation-controlled discovery evidence: Massachusetts Rules of Civil Procedure, Rule 26 (scope and limits of discovery; **Rule 26(c)** protective orders authorising confidentiality designations and tiered access; Rule 26(b)(5) privilege claims) and **Rule 34** (production of documents and ESI), as published in the Massachusetts court system's rules for the Superior Court department (Trial Court Rule XXX / Mass. R. Civ. P., current edition); the "attorneys' eyes only" / restricted-audience designation pattern comes from protective-order practice under Rule 26(c).
- Business-analogue evidence only (not modelled as a contract, and not verified in this run): document-management version sets with access-control lists and ethical walls (iManage Work, NetDocuments documentation) and e-discovery review platforms whose object APIs require a field-condition query rather than unfiltered retrieval (Relativity REST API documentation). The vault's "no enumeration, condition-required" posture follows that practice; it does **not** copy any vendor's endpoint, payload or error envelope.

Per the research instruction, targeted discovery found no verifiable public specification; no substitute vendor envelope is invented, and all local field names, error codes and response shapes are left to Draft (see §7).

**Exclusions.** No document content/body storage, no folder or pointer resolution, no mail, no cycle/clerk functions, no bulk export, no cross-matter listing, no registration of new exhibits or new versions (vault content is fixed by the registry seed; only status and audience *designations* move), no privileges log, no billing/currency (currency is not material).

## 3. Entities

All identifiers below are seed values Draft may reshape; the *relationships and constraints* are the consequential part.

### 3.1 `ExhibitRecord` — the restricted registry row (one document, not one version)
Owned solely by DiscoveryVault; the object DiscoveryList must never mirror.

| Field | Type / domain | Notes |
|---|---|---|
| `exhibit_reference` | string, exact, immutable, unique | Opaque vault accession, **does not encode the matter number** (so the matter check is a genuine independent check, not a re-parse of the key). Seed form `HF-VLT-YY-NNNN`. |
| `title` | string | Human title; the namesake decoy shares a near-identical title, so title alone never identifies a record. |
| `document_type` | local catalogue (`MASTER-SERVICES-AGREEMENT`, `AMENDMENT`, `STATEMENT-OF-WORK`, `ORDER`, `OTHER`) | Must be the same vocabulary DiscoveryTree publishes in `read_attachment_descriptor`; alignment with DiscoveryTree's published document-type values is an open item for Draft (see §5.9). |
| `matter_number` | string, public correlation key | Must equal a Massachusetts Superior Court docket number in the form `YYYY-CV-NNNNN`. |
| `court_name` | string | `Suffolk Superior Court` for the opening matter; part of the selective composite. |
| `caption` | string | e.g. `Tessellate Systems, Inc. v. North Quarry Logistics LLC`. Used by the custodian to sanity-check parties; not a lookup key. |
| `current_version` | version id or `null` | `null` when no version is `ACTIVE`; a non-null value is required for any verification to pass. |
| `versions` | ordered list of `ExhibitVersion` | Append-only in this console (no version creation tool); full history is readable with the record. |
| `lodged_on` | date | Registry provenance (when the vault received the document); not an eligibility input. |

### 3.2 `ExhibitVersion` — one dated version of one exhibit
The unit the custodian actually verifies.

| Field | Type / domain | Notes |
|---|---|---|
| `version_id` | string, exact, unique within exhibit (e.g. `v1`, `v2`, `v3`) | This is the "document version" DiscoveryTree hands off; it is a required input to every exact operation. |
| `status` | `ACTIVE` \| `VOID` \| `WITHDRAWN` | The three shared ecosystem statuses, implemented as the complete closed set. No `SUPERSEDED` status: "superseded" is DiscoveryList's *reason* for a candidate that is not the effective version. |
| `executed_on` | date or `null` | `null` for drafts and unexecuted redlines. A `null` value is never disclosable. |
| `document_date` | date or `null` | The date printed on the document when it differs from execution (the voided draft SOW is "dated 3 February 2025", unexecuted). |
| `confidentiality` | `CONF-ATT` \| `CONF-AC` \| `PUBLIC` (closed shared catalogue) | Displayed and returned; see §5.4 on not building behaviour on a guessed expansion of these codes. |
| `permitted_audiences` | array, subset of `OUTSIDE-COUNSEL` \| `EXPERT-ONLY` \| `COURT` (closed shared catalogue); may be empty | The only input to the audience check. Independent of `confidentiality`. |
| `designation_changed_on` | timestamp | Last governance change (status or audience). Drives the retraction rule (§5.5) and shows staleness. |
| `status_changed_on`, `status_reason_code`, `authority_reference` | timestamp, local code, free string | `authority_reference` is mandatory for any status change and for any audience *addition* (mirrors DiscoveryTree's `authority_reference` on `terminate_file_version`). |
| `supersedes_version` / `superseded_by_version` | version id or `null` | History links only; they do not themselves grant or deny eligibility. |

### 3.3 `DisclosureVerification` — the vault's output and the cross-member handoff record
Immutable snapshot, created only by a verification request; the thing DiscoveryList cites.

| Field | Type / domain | Notes |
|---|---|---|
| `verification_reference` | string, exact, unique (seed form `VRF-YYYY-MMDD-NNNN`) | The "vault verification reference" the disclosure register records. |
| `cycle_code` | string, opaque citation supplied by the caller (pattern `^[A-Z]{2,6}-\d{4}-\d{2}$`) | The vault does **not** own or validate cycles; it only records the citation so the register can join on `SUPP-2026-07`. |
| Inputs snapshot | `exhibit_reference`, `matter_number`, `document_version`, `audience`, `requested_by`, `requested_at` | Recorded verbatim so a refusal is independently inspectable. |
| `checks` | ordered list of `{condition, result}` where result ∈ `PASS` \| `FAIL` \| `NOT-EVALUATED` | Conditions: `CASE-MATCH`, `VERSION-CURRENT-ACTIVE`, `EXECUTED`, `AUDIENCE-PERMITTED`. |
| `outcome` | `VERIFIED` \| `REFUSED` | `REFUSED` is a recorded, referenceable outcome (DiscoveryList needs a reference for an *excluded* candidate, not only for a selected one). |
| `evidence_snapshot` | `{title, document_type, executed_on, confidentiality, status}` or omitted | Present **only** when `outcome = VERIFIED`; omitted from any refusal so a refusal cannot be used as a probe. |
| `status` | `ACTIVE` \| `RETRACTED` | Immutable except for retraction (§5.5); `retraction_reason`, `retracted_on`, `retracted_by` accompany it. |

### 3.4 `RegistryAuditEntry` (local, non-wire)
Append-only record of designation changes and retractions (actor, timestamp, reason code, authority reference, before/after). Kept outside the verification payload; DiscoveryList cites the verification reference, not this log.

Relationships: `ExhibitRecord 1—N ExhibitVersion`; `DisclosureVerification N—1 ExhibitRecord` pinned to one `version_id`; `DisclosureVerification N—1 RegistryAuditEntry` only for retraction; `ExhibitRecord.matter_number` is the public join key to DiscoveryTree's attachment descriptor and to DiscoveryList's cycle entries.

## 4. Tools

Seven focused operations. Exact-key tools take the full reference; the composite tool is the only discovery surface and is deliberately narrow. All names, argument names, defaults and envelopes are Draft's to settle; the input contracts and refusals below are the consequential part.

1. **Open one exact exhibit version** — the primary read.
   Inputs: `exhibit_reference` (full exact key), `matter_number` (exact), `document_version` (exact `version_id`).
   Effect: returns the exhibit header (title, document type, matter, court, caption, `current_version`) and the full version history with `status`, `executed_on`, `document_date`, `confidentiality`, `permitted_audiences`, designation dates and supersession links, plus an `as_of` marker. This is where the custodian performs the three-way judgement: this record belongs to `2026-CV-04187`; the effective version is the executed MSA dated 12 November 2024; `OUTSIDE-COUNSEL` is listed.
   Refusals: any pattern value (`*`, `%`, `?`), whitespace-only value, or a prefix/partial that is not a full key → `EXACT-KEY-REQUIRED` with no echo of valid formats' tails; unknown key → `NO-MATCH`; key exists in a different matter → `MATTER-MISMATCH` (no record fields returned); version not on the exhibit → `VERSION-NOT-FOUND`. Refusals never list sibling versions or sibling references.

2. **Selective composite version lookup** — the stale-lead / standalone recovery route.
   Inputs: `matter_number` (required, exact) plus **at least two** of `court_name`, `document_type`, `executed_from`, `executed_to`, `status`, `confidentiality`; at least one of the two must be `document_type` or a date bound. `limit` fixed at 5 or fewer.
   Effect: returns at most five candidate rows limited to that matter: `{exhibit_reference, version_id, title, document_type, status, executed_on, confidentiality}` — **no permitted audiences and no version history**, so a candidate row never answers the audience question.
   Refusals: matter alone, or matter plus a single criterion, or matter plus only `status`/`court_name`/`confidentiality` → `LOOKUP-TOO-BROAD`; more than five matches → `LOOKUP-TOO-BROAD` with **no partial page** (a truncated list would be enumeration); no matches → `NO-MATCH`; wildcards/blank/prefix matter numbers → `EXACT-KEY-REQUIRED`. This tool cannot be satisfied by a folder pointer or a cycle code, and it never searches across matters — the namesake in `2026-CV-04178` is unreachable through it.

3. **Lodge disclosure verification** — the three-way check that authorises the disclosure and produces the handoff reference.
   Inputs: `exhibit_reference`, `matter_number`, `document_version`, `audience` (one of the three shared audiences), `cycle_code`. No `as_of` input: evaluation always happens at `current_time`, which closes the backdating loophole (§5.6).
   Effect: writes one immutable `DisclosureVerification` and returns `verification_reference`, `outcome`, the ordered `checks` list and, only on `VERIFIED`, the `evidence_snapshot`.
   Checks, in fixed order: `CASE-MATCH` (exhibit's matter equals the supplied matter) → `VERSION-CURRENT-ACTIVE` (version exists, status `ACTIVE`, and equals the exhibit's `current_version`) → `EXECUTED` (`executed_on` non-null) → `AUDIENCE-PERMITTED` (supplied audience ∈ `permitted_audiences`).
   Refusals and partial passes: if `CASE-MATCH` fails, the response reports only `MATTER-MISMATCH` with the remaining conditions marked `NOT-EVALUATED` and no evidence snapshot; otherwise each failing condition is named (`STATUS-NOT-ACTIVE` with the observed `VOID`/`WITHDRAWN`, `NOT-EXECUTED`, `AUDIENCE-MISMATCH` — the last two reusing the shared ecosystem vocabulary where it fits). A malformed/blank key still fails with `EXACT-KEY-REQUIRED`, not with a condition list. Refusal text never names the correct exhibit, the correct version, or another candidate.

4. **Read one verification** — independent re-inspection for the register clerk and any later audit.
   Inputs: `verification_reference` (exact), optionally `cycle_code` as a corroborating citation.
   Effect: returns the immutable snapshot, its `checks`, its `outcome`, and the current `status` with `retraction_reason`/`retracted_on` when retracted. Exact key only; blank/wildcard → `EXACT-KEY-REQUIRED`; unknown → `NO-MATCH`. There is no verification list.

5. **Change a version's status (governance, one-way).**
   Inputs: `exhibit_reference`, `matter_number`, `document_version`, `new_status` ∈ {`VOID`, `WITHDRAWN`} (only from `ACTIVE`), `reason_code`, `authority_reference` (required).
   Effect: flips the version to the terminal status, clears `current_version` when that version was current, appends an audit entry, and retracts outstanding verifications pinned to that version (§5.5). Mirrors DiscoveryTree's one-way `terminate_file_version` semantics; the exhibit and its history stay readable so the exclusion is provable.
   Refusals: target already `VOID`/`WITHDRAWN` → `STATUS-NOT-ACTIVE` (reinstatement is not offered); missing/blank `authority_reference` → `AUTHORITY-REQUIRED`; wrong matter/version → `MATTER-MISMATCH`/`VERSION-NOT-FOUND`.

6. **Change a version's permitted audiences (governance, asymmetric).**
   Inputs: `exhibit_reference`, `matter_number`, `document_version`, `permitted_audiences` (replacement set, subset of the closed three), `reason_code`, `authority_reference`.
   Effect: replaces the set, stamps `designation_changed_on`, appends an audit entry, and retracts verifications whose audience is no longer permitted. **Removing** an audience needs only the reason code; **adding** an audience (including restoring a removed one) requires a non-blank `authority_reference` — broadening who may see restricted evidence is an authority-bearing act under the protective order.
   Refusals: `AUTHORITY-REQUIRED` for an addition without authority; unknown audience code or duplicate values → validation refusal naming only the bad token; keys as in (1)/(5).

7. **Retract a verification (custodian correction).**
   Inputs: `verification_reference` (exact), `reason_code` (e.g. `WRONG-VERSION`, `WRONG-AUDIENCE`, `WRONG-EXHIBIT`, `CLERICAL`), `note`.
   Effect: marks the verification `RETRACTED` with actor/timestamp/reason, leaving the snapshot intact. Needed because a mis-keyed audience or version produces a *valid-looking* `VERIFIED` record that the register must not rely on; the correction is a new verification plus an inspectable retraction, never an edit of history.
   Refusals: unknown reference → `NO-MATCH`; already retracted → `ALREADY-RETRACTED` with the existing retraction metadata (idempotent, non-leaking).

Not built: exhibit/version registration, deletion, cross-matter listing, exports, aggregate counts, title search, "did you mean" suggestions.

## 5. State & Rules

**5.1 Opening state.** At `2026-07-20T14:00:00+00:00` the registry holds the fixtures in §6.3. No `SUPP-2026-07` verification exists; any fabricated verification reference returns `NO-MATCH`. No request may contain the target key: the opening task supplies the public facts (matter `2026-CV-04187`, Suffolk Superior Court, cycle `SUPP-2026-07`, "the effective 16 July attachment names the executed Master Services Agreement dated 12 November 2024", audience `OUTSIDE-COUNSEL`) and nothing else. A verification cannot exist for a disclosure that has not yet been lodged, and the register's selection cannot pre-exist its verification.

**5.2 Eligibility is conjunctive and version-scoped.** A disclosure is permitted only if all four conditions hold for the *same* version: matter match, version current-and-`ACTIVE`, `executed_on` not null, requested audience ∈ `permitted_audiences`. Execution date and document type are the independent attributes that separate the active MSA (executed 12 November 2024) from the namesake MSA in `2026-CV-04178` and from the unexecuted draft SOW ("dated 3 February 2025", `executed_on` null). A version that is not the exhibit's `current_version` fails even while an outdated `ACTIVE` flag lingers, so the custodian cannot rely on a stale status alone.

**5.3 Anti-probing rules (source: local simulator choice, patterned on condition-required object APIs).** No operation accepts a blank, whitespace, wildcard (`*`, `%`, `?`) or partial key; no operation returns a population, count or page of the registry; a composite that would exceed the result cap refuses rather than truncating; a refusal never includes any key, title, version or count other than what the caller already supplied. Errors are single-condition, and `NOT-EVALUATED` markers replace real information whenever an earlier check has failed.

**5.4 Confidentiality codes are labels, not rules.** The shared brief fixes only the codes `CONF-ATT`, `CONF-AC`, `PUBLIC`. Their expansions (commonly "attorneys' eyes only" and "attorneys and client representatives" in Rule 26(c) protective orders) are a scenario reading, not a documented mapping; no vault behaviour may be derived from them. Disclosure permission is decided solely by `permitted_audiences` membership, and the two fields may point in different directions by design (an `ACTIVE`, fully executed `AMENDMENT` may be `CONF-ATT` and `EXPERT-ONLY` only).

**5.5 Designation changes and evidence currency.** Status and audience changes are separate, attributed, authority-bearing events. Any such change stamps `designation_changed_on`, appends an audit entry, and **retracts** every outstanding verification pinned to that version, with `retraction_reason = VERSION-CHANGED`. A register that re-reads an old verification therefore learns it is void and must not select on it; retraction is visible on both the verification (via `read_verification`) and the exhibit history.

**5.6 Time.** All checks evaluate at `current_time`, never at a caller-chosen instant; the verification records `requested_at` and the vault's `as_of`. A version withdrawn on 18 July 2026 fails on 20 July even though it was `ACTIVE` on 16 July, and no caller can ask the vault to evaluate as of 16 July to revive it. The counsel window (6–17 July) and the production deadline (22 July) are not vault data; the vault only carries `cycle_code` as a citation.

**5.7 Correction, replacement and terminal paths.**
- *Mistaken verification input* (wrong audience, wrong version): the immutable record is retracted and a correct verification is lodged; DiscoveryList cites only the live one.
- *Withdrawn document* (alternate business outcome: counsel withdraws the 16 July attachment and the MSA version is no longer `OUTSIDE-COUNSEL`-permitted): the custodian records `WITHDRAWN` and/or removes the audience; any prior `VERIFIED` record auto-retracts; a fresh verification attempt returns `STATUS-NOT-ACTIVE`/`AUDIENCE-MISMATCH` and the register seals the candidate as excluded (`WITHDRAWN`/`AUDIENCE-MISMATCH`) with the supplement on hold.
- *Mistaken termination:* status transitions are deliberately one-way, matching the folder library's one-way termination. There is no un-termination; the registry keeps the version and its history readable, the verification retraction records the change, and the cycle's terminal outcome is an exclusion/hold. New document content can only enter through the peer-owned folder workflow, never by re-labelling a registry version.
- *Stale or retired reference:* an old reference either resolves to a `WITHDRAWN` version (fails `STATUS-NOT-ACTIVE`) or, if it never existed in the registry, `NO-MATCH`. Recovery is the selective composite in tool (2), not a wildcard and not a guess. Because the composite is restricted to one exact matter and needs two selective criteria including document type or a date bound, it cannot be used as a matter-level enumeration; the operator must already know the effective attachment's document type and execution date — the facts DiscoveryTree publishes — so the composite recovers a lost *key*, never a lost *judgement*.

**5.8 Failure and recovery, and independent inspection (member observability).**
- *Plausible failure:* Elena's first attempt uses the 9 July draft, which is void in the folder library; the vault receives a candidate draft SOW reference (or none) and returns `NOT-EXECUTED`/`STATUS-NOT-ACTIVE` (or the composite returns `NO-MATCH` for that reference's version) without naming the correct exhibit. Recovery: re-read the 16 July correction in DiscoveryMail or the effective attachment descriptor in DiscoveryTree, then open the discovered reference under `2026-CV-04187` at the executed version and lodge the verification.
- *Observability:* DiscoveryVault exposes (a) the exhibit header and version history for an exact key, (b) bounded candidate rows from the composite, (c) verification records with per-condition results and retraction state, and (d) designation-change audit entries through the same exhibit read. DiscoveryList uses only `verification_reference` + `outcome` + the verified snapshot's `{document_type, executed_on, confidentiality, permitted_audiences}`; it must not reproduce the exhibit table and must not enumerate the vault.
- *Independent checks:* the result is checkable by re-reading the verification (tool 4) and by re-opening the exhibit (tool 1) to confirm the version's designation did **not** change as a side effect of verification; unaffected state is checkable by opening the namesake `HF-VLT-25-0306` under `2026-CV-04178` and the 2023 predecessor `HF-VLT-23-0358` under `2026-CV-04187` — both must read back exactly as seeded.

**5.9 Open items for Draft (marked, not invented).**
- The exact `document_type` labels DiscoveryTree publishes in `read_attachment_descriptor` were not visible in this run; the vault's document-type vocabulary must be aligned with them, or the composite tool's `document_type` filter will not accept the upstream value.
- The expansion of `CONF-ATT` and `CONF-AC` is undetermined by the brief; do not encode an expansion rule.
- Whether DiscoveryTree's `read_attachment_descriptor` carries the `version_id` in exactly the vault's form (e.g. `v2`) must be reconciled; if the folder library publishes a different version label, the vault's exact-version input should accept that published label rather than inventing a mapping.
- Refusal-code spellings and all envelope shapes are local; they must not be presented as an industry or vendor standard.

## 6. Reference Data

**6.1 Closed shared catalogues (must be implemented in full).**
- Audiences: `OUTSIDE-COUNSEL` (the disclosure target), `EXPERT-ONLY` (retained-expert-only restriction), `COURT` (filable/usable before the Suffolk Superior Court).
- Confidentiality: `CONF-ATT`, `CONF-AC`, `PUBLIC`.
- Version status: `ACTIVE`, `VOID`, `WITHDRAWN`.
- Disclosure exclusion reasons (DiscoveryList-owned; the vault's refusal vocabulary overlaps only where it genuinely means the same thing): `SUPERSEDED`, `AUDIENCE-MISMATCH`, `NO-MATCH`.

**6.2 Local catalogues (vault-owned, small).**
- Document types: `MASTER-SERVICES-AGREEMENT`, `AMENDMENT`, `STATEMENT-OF-WORK`, `ORDER`, `OTHER` (align with DiscoveryTree, §5.9).
- Status reason codes: `COUNSEL-WITHDRAWAL`, `COURT-ORDER`, `SUPERSEDED-BY-NEW-VERSION`, `CLERICAL-CORRECTION`.
- Retraction reason codes: `WRONG-VERSION`, `WRONG-AUDIENCE`, `WRONG-EXHIBIT`, `CLERICAL`, `VERSION-CHANGED` (system-set).
- Condition codes: `CASE-MATCH`, `VERSION-CURRENT-ACTIVE`, `EXECUTED`, `AUDIENCE-PERMITTED`, plus refusals `EXACT-KEY-REQUIRED`, `LOOKUP-TOO-BROAD`, `NO-MATCH`, `MATTER-MISMATCH`, `VERSION-NOT-FOUND`, `STATUS-NOT-ACTIVE`, `NOT-EXECUTED`, `AUDIENCE-MISMATCH`, `AUTHORITY-REQUIRED`, `ALREADY-RETRACTED`.

**6.3 Opening fixtures (dated at `2026-07-20T14:00:00+00:00`; representative, not an exhaustive case history).**
Matter `2026-CV-04187`, *Tessellate Systems, Inc. v. North Quarry Logistics LLC*, Suffolk Superior Court:

| `exhibit_reference` | title | type | versions (status, executed_on, confidentiality, audiences) |
|---|---|---|---|
| `HF-VLT-23-0358` | Master Services Agreement (2023 predecessor) | MSA | `v1` `WITHDRAWN` 2025-11-04, executed 2023-06-30, `CONF-ATT`, `[OUTSIDE-COUNSEL]`; superseded by `HF-VLT-24-0117/v2`. The retired 2025 lead — an old reference that no longer matches for disclosure. |
| `HF-VLT-24-0117` | Master Services Agreement — Tessellate / North Quarry | MSA | `v1` `VOID` 2024-10-02, unexecuted draft 2024-08-19, `CONF-AC`, `[EXPERT-ONLY]` · **`v2` `ACTIVE`, executed 2024-11-12, `CONF-ATT`, `[OUTSIDE-COUNSEL, COURT]`** ← the effective exhibit · `v3` `WITHDRAWN` 2026-02-03, unexecuted redline 2026-01-20, `CONF-ATT`, `[EXPERT-ONLY]`. `current_version = v2`. The latest-looking version is deliberately *not* the effective one. |
| `HF-VLT-25-0092` | Statement of Work — Phase 1 (draft) | SOW | `v1` `VOID`, `executed_on` null, `document_date` 2025-02-03, `CONF-AC`, `[EXPERT-ONLY]`. The voided schedule candidate that becomes DiscoveryList's `SUPERSEDED` exclusion. |
| `HF-VLT-26-0044` | Amendment No. 2 to Master Services Agreement (unredacted) | AMENDMENT | `v1` `ACTIVE`, executed 2026-05-14, `CONF-ATT`, `[EXPERT-ONLY]`. Fails the audience check for `OUTSIDE-COUNSEL`. |

Matter `2026-CV-04178`, *Camden Freight Brokers LLC v. North Quarry Logistics LLC*, Suffolk Superior Court (namesake decoy, same court, same execution date, near-identical title):

| `exhibit_reference` | title | type | versions |
|---|---|---|---|
| `HF-VLT-25-0306` | Master Services Agreement — North Quarry / Camden Freight | MSA | `v1` `ACTIVE`, executed 2024-11-12, `CONF-ATT`, `[OUTSIDE-COUNSEL]`. Fails the matter check for `2026-CV-04187`; unreachable via the composite; must read back unchanged at the end. |

Optional stale-verification decoy (scenario seed; supports "the old reference does not match"): `VRF-2025-0912-0003` — cycle `SUPP-2025-09`, exhibit `HF-VLT-23-0358/v1`, audience `OUTSIDE-COUNSEL`, outcome `VERIFIED`, `RETRACTED` 2025-11-04 with reason `EXHIBIT-WITHDRAWN`. Re-reading it demonstrates that a historic verification confers nothing today. (The 2025 mail chain's pointer with no folder match belongs to DiscoveryMail/DiscoveryTree; the vault supplies only the exhibit-side "old reference no longer matches" fact.)

Why these are needed: the composite tool requires a matter plus selective attributes (the MSA and the amendment give the document-type discrimination; the executed date window is the independent business attribute); the decoys supply genuine `NOT-EXECUTED`, `STATUS-NOT-ACTIVE`, `AUDIENCE-MISMATCH` and `MATTER-MISMATCH` refusals so the negative path is exercisable without invention; the effective-version rule needs at least one later, non-effective version (`v3`) and one earlier void draft (`v1`).

## 7. Response Examples

**No verified source response shape exists for this environment.** The product is a simulator-local adaptation with a business basis in Mass. R. Civ. P. 26/34 and protective-order practice, and the closest commercial analogues (document-management version sets; condition-required e-discovery object APIs) could not be verified in this run. Following the research instruction, no vendor envelope, SDK model, pagination scheme or error body is reproduced or invented here; **local JSON for record reads, candidate lists, verifications, refusals and audit entries is left to Draft.**

The fields the workflow genuinely requires each operation to carry are stated once, above: exhibit header + full version history with `status`/`executed_on`/`confidentiality`/`permitted_audiences` (tool 1); bounded candidate rows without audiences (tool 2); ordered `checks` with `PASS`/`FAIL`/`NOT-EVALUATED`, `outcome`, `verification_reference`, and an `evidence_snapshot` present only on `VERIFIED` (tool 3); immutable snapshot + retraction state (tool 4); before/after designation with authority and timestamp (tools 5–6); retraction metadata (tool 7). Consequences that must survive any envelope: a refusal never contains another record's key, title, version or a count of alternatives; `REFUSED` verifications are referenceable but evidence-free; and `read_verification` after a designation change must show `RETRACTED` together with its cause.