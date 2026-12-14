1. **Direction**
   StudyRegistry — Marston Library's public study registry desk at Calder University, Ashbury, Wisconsin: the registry of record that answers for one registered study's registration identifier, registration date, lead sponsor, current protocol version and results-posting standing (including postings that supersede earlier ones), cited separately from the DOI, ISBN and full-text locator. It fills the ecosystem gap left by the five other Marston members, none of which owns registration-identifier facts.

2. **Overview**
   The signed-in operator is the public study registry officer. Two connected workflows run here: (a) **register/amend** — record a study registration (identifier, registration date, lead sponsor and class, study type, protocol version 1), then record numbered protocol versions as amendments arrive, each with an effective date and change reason; (b) **answer/standing** — resolve an identifier exactly as the reference librarian holds it, report recorded facts and any disagreement with the held title/year/sponsor, and state whether a results posting exists, which posting is current, whether a later posting supersedes it, and whether the registration itself has been superseded by a duplicate — all "as of" a verification instant, before anything is issued into a bibliography.
   Source grounding is split. **Read semantics** are modelled on the ClinicalTrials.gov **API v2** public reference (`GET /api/v2/studies/{nctId}`, `GET /api/v2/studies`, `GET /api/v2/stats/size`), which documents the identification, status, sponsor-collaborators, design and document modules and the top-level `hasResults` flag. **Write semantics are an adaptation**: registration and results submission at ClinicalTrials.gov happen through the credentialed Protocol Registration and Results System (PRS), which has no public write API, and no documented public REST contract for the ISRCTN registry or the WHO ICTRP portal is available to me in this run, so protocol-version numbering, supersession links and record corrections are simulator-local. Scope exclusions, stated once: no DOI, ISBN, citation-text or file-checksum facts (ScholarIndex, TitleIndex, FullTextShelf own those); no manuscript/abstract record; no eligibility adjudication, no finance, no reader-facing surface (ReadingRoom owns that).

3. **Entities**

   - **StudyRegistration** — the durable registry record for one study, and the only thing this desk cites. Consequential fields:
     `registration_identifier` (registry-code prefix plus serial, e.g. `NCT04000165`, `ISRCTN12345678`); `registry_code` (closed catalogue, §6); `registration_date` (calendar date, no time) with `registration_date_basis`; `first_submitted_date` and `first_posted_date` (present only where the source registry publishes both — ClinicalTrials.gov documents `studyFirstSubmitDate` and `studyFirstPostDateStruct` separately in `statusModule`); `last_update_posted_date`; `title_as_registered`; `official_title`; `acronym`; `study_type`; `overall_status` and `status_verified_date`; `lead_sponsor {name, class}` plus `collaborators[]` (ClinicalTrials.gov `sponsorCollaboratorsModule.leadSponsor` / `collaborators`); `secondary_identifiers[]` (sponsor protocol number, other-registry cross-references — recorded for linkage, never substituted for the registration identifier); `enrollment {count, type}`; derived `has_results`; `results_first_posted_date` (historical, set once by the first posting); `supersedes_registration_identifier` / `superseded_by_registration_identifier`; `record_status` (ACTIVE / SUPERSEDED / WITHDRAWN_BEFORE_ENROLLMENT / RETIRED); `revision_number` and append-only revision list; created/updated instants.
     The record carries **no DOI and no ISBN field** (§5, R1).

   - **ProtocolVersion** — one numbered version of the registered protocol, the fact the bibliography states as "protocol version N effective YYYY-MM-DD". Fields: `protocol_version` (integer ≥ 1), `effective_date`, `version_label`, `change_reason_code`, `change_summary`, `primary_outcome_summary`, `target_enrollment`, optional `protocol_document {filename, upload_date, document_type_code}` (mirrors ClinicalTrials.gov `documentSection.largeDocumentModule.largeDocs[].filename / uploadDate`), `status` (CURRENT / SUPERSEDED / VOIDED), `supersedes_protocol_version`, `recorded_at`, and a retained prior-value block on correction. No checksum: file identity is FullTextShelf's fact.

   - **ResultsPosting** — one posting of results against the registration. Fields: `results_posting_id`, `registration_identifier`, `posting_version` (integer), `posted_date`, `posting_content[]` (module codes, §6), `posting_type` (SUMMARY / TABLES / DOCUMENT), `is_current`, `supersedes_posting_id`, `superseded_by_posting_id`, withdrawal block (`withdrawn_at`, `reason_code`, `note`), `recorded_at`.

   - **RegistrationEvent** — append-only audit: `event_id`, `event_type`, `registration_identifier`, `protocol_version`, `results_posting_id`, `at`, `actor`, `reason_code`, `note`, `changed_fields`.

   - **RegistrationDraft** — unsent registration state so a mistyped identifier, date or sponsor is discarded before any identifier is consumed; invisible to search, resolution and standing reads.

   Ownership/relationships: one registration owns many protocol versions and many results postings; the audit trail spans all three. Nothing here joins to a reader case — the case key travelling out is `registration_identifier` plus the `as_of` instant.

4. **Tools**
   Verified read mapping (ClinicalTrials.gov API v2 reference): study read ↔ `GET /api/v2/studies/{nctId}`; discovery ↔ `GET /api/v2/studies` with `query.term`, `query.cond`, `query.spons`, `filter.overallStatus`, `fields`, `pageSize`, `pageToken`, `countTotal`; result count ↔ `GET /api/v2/stats/size`. All writes below are adaptations (§2).

   - **Discovery.** Free-text/fielded search across registrations by title, condition, sponsor, registry code, overall status and results-posted flag, returning identifier plus summary — the path when the librarian has a title but no identifier. Full registration readback by identifier: identifiers, dates, sponsor(s), status, every protocol version with its effective date and current flag, every results posting with current/superseded/withdrawn standing, and events.
   - **Identifier resolution (handoff-quality).** Resolve an identifier exactly as held, optionally with held title/year/sponsor, returning the recorded facts plus a mismatch list. Must parse the registry code, validate format, and refuse non-registration schemes (§5 R1). Where the format is valid but no record exists, return an explicit not-registered/unverifiable outcome with a discovery path — never a guessed nearest match, and never a "verified" label.
   - **Reference read.** Closed catalogues the officer must choose from before any write, plus the registry's reference date and the current local verification instant.
   - **Drafting.** Save/revise an unsent registration draft; discard a draft with a reason (consumes no identifier, mints no record).
   - **Register.** Create the registration from an approved draft: registry code, identifier (minted in that registry's format or recorded from the registrar), registration date and basis, title, study type, overall status, lead sponsor and class, collaborators, secondary identifiers; creates protocol version 1. Refuses a duplicate identifier, a malformed identifier, a future date, or a DOI/ISBN.
   - **Protocol versions.** Record a new protocol version (reason code, effective date, change summary, optional document reference) which supersedes the prior current version; correct a version's date/summary append-only with prior values retained; void a version recorded in error.
   - **Results postings.** Record a results posting (posted date, content modules, type, optional `supersedes_posting_id`); supersede an earlier posting with a later one; withdraw a posting recorded in error; list a registration's postings with standing.
   - **Registration corrections.** Correct registration facts (title as registered, sponsor and class, registration date, study type) append-only with a reason code; record an overall-status transition with date; retire a registration, or mark it superseded by a surviving duplicate identifier.
   - **Standing (the output the librarian carries).** Return, for one identifier: registry code, registration identifier, registration date and basis, lead sponsor name and class, current protocol version and effective date, results-posting standing (NONE / POSTED with version and posted date / SUPERSEDED / WITHDRAWN), registration supersession and correction standing, `as_of` verification instant in America/Chicago, and the mismatch list. Refuses (a) malformed or foreign-scheme identifiers, (b) unknown identifiers, (c) retired or registration-withdrawn records — in each case stating "unverifiable at this desk" rather than returning a partial verified answer.
   - **Audit read.** Events for one registration, filtered by event type and instant range.

   Omit: reader-facing views, DOI/ISBN validation, citation formatting, file checksums, bulk exports, per-field thin getters.

5. **State & Rules**

   - **R1 — Identifier schemes never substitute.** Accepted registration identifiers: `NCT` + 8 digits, `ISRCTN` + 8 digits, `EUCTR{YYYY}-{6d}-{2d}-{CC}`, `ACTRN` + 14 digits, `DRKS` + 8 digits, `ChiCTR` + 10 digits, `CTRI/{YYYY}/{MM}/{6d}`, `UMIN` + 9 digits (ClinicalTrials.gov's own `nctId` format is documented; the other patterns are the local catalogue and must be confirmed against the issuing registry before a new code is added). A DOI (`10.` prefix) is refused and referred to ScholarIndex; an ISBN-13 is refused and referred to TitleIndex. Note a real boundary case: ISRCTN mints a DOI of the form `10.1186/ISRCTN########` for its registration records; per the shared separation of DOI from registration identifier, this desk neither stores nor emits that DOI — a caller holding it is referred to the DOI-owning desk, and the registration identifier is still answered from `ISRCTN########`. *(Source convention; boundary decision local.)*
   - **R2 — Registration date.** `registration_date` is date-only. It may not be later than `first_posted_date` when both are recorded, may not be later than the registry's reference date, and may not precede the study's start date. Where a registry publishes submission and posting dates separately, `registration_date_basis` must state which basis is cited (REGISTRY_REGISTRATION / FIRST_SUBMITTED / FIRST_POSTED); the bibliography must carry the basis, because "registered 2019" is not one fact across registries. A held publication year that disagrees with the registry's date is **reported as a disagreement**, never adopted or silently reconciled — the registry answers with its recorded date and flags the mismatch.
   - **R3 — Protocol versions.** Version 1 is created with the registration. Each new version is `max + 1`, requires a `change_reason_code`, has `effective_date ≥ registration_date` and `≤ today`; exactly one version is CURRENT; recording a new version marks the previous SUPERSEDED. A correction fixes a version's date, label or summary append-only (prior values retained, `revision_number` advances) and can never renumber; a version that was never effective is VOIDED rather than deleted. The protocol version cited downstream is always the CURRENT one at the `as_of` instant, and a standing read taken before an amendment must not be represented as covering the amended protocol.
   - **R4 — Results postings and supersession.** The first non-withdrawn posting sets `has_results = true` and sets `results_first_posted_date` **once**; later postings, revisions and supersessions update only `last_update_posted_date` (this matches ClinicalTrials.gov, where "Results First Posted" is stable while the record's last-update date moves). A successor posting's `posted_date` must be ≥ the predecessor's; back-dating a successor to appear earlier is refused. A superseded posting stays readable but is not citable as current results; the standing read names the current posting and its supersession chain. Withdrawal is only for a posting recorded in error (wrong registration, duplicate, never actually posted): it retains the posting with `withdrawn_at` and reason, recomputes `has_results` over non-withdrawn postings, and keeps `results_first_posted_date` as a historical attribute whose standing is stated — the date is not erased. *(ClinicalTrials.gov does not un-post results in production; this withdrawal path is a simulator correction path, labelled as adaptation.)*
   - **R5 — Superseding registrations.** A duplicate registration is handled by recording `superseded_by_registration_identifier` on the losing record with reason `DUPLICATE_REGISTRATION` and an effective date. Self-supersession, cycles, and supersession by a non-ACTIVE or non-existent identifier are refused. A superseded record remains readable and its identifier stays format-valid, but the standing read answers "cite `<survivor>`" and marks the held identifier superseded.
   - **R6 — Standing read scope and refusal.** The standing answer is scoped to one identifier and one `as_of` instant and covers only this desk's facts (identifier, registration date + basis, sponsor, protocol version, results posting, registration supersession/correction standing). It must not answer for the DOI, the edition, the full-text locator or the correction notice — those are reported by their own desks and assembled by RequestDesk. Caller assertions cannot override recorded facts: if the librarian asserts a sponsor or year, it becomes a mismatch entry, never an input to the record.
   - **R7 — Time.** All registry dates are date-only America/Chicago calendar dates; audit and `as_of` instants are America/Chicago local. Registry reference date at open is 2026-07-20 and current local instant is 2026-07-20T10:00:00-05:00 (shared `2026-07-20T15:00:00+00:00`). Future registration, effective and posted dates are refused; there is no clock-skew or future-event tolerance. Same-day recording is valid.
   - **R8 — Immutability and correction paths.** A minted identifier is never reused or renumbered. Pre-issue errors are handled by discarding the draft. Post-issue errors are handled append-only: correct the fact with a reason code and retained prior values; retire a record created in error; or retire-and-reissue a registration whose identifier itself was wrong, linking old to new via supersession so a bibliography built on the old identifier can be superseded rather than silently corrected.
   - **R9 — Unverifiable outcomes.** Where no record exists, where the record is retired, or where the identifier's scheme belongs to another desk, the desk says so explicitly and the librarian's entry must carry an "unverifiable" note; absence of a results posting is stated as `NONE`, never as "no results exist".

6. **Reference Data**
   All tables are closed catalogues read before writes; the officer picks from them rather than inventing values.
   - `registry_codes` (8 entries): `NCT` ClinicalTrials.gov (US NLM); `ISRCTN` ISRCTN registry; `EUCTR` EU Clinical Trials Register; `ACTRN` ANZCTR; `DRKS` German Clinical Trials Register; `ChiCTR` Chinese Clinical Trial Registry; `CTRI` Clinical Trials Registry – India; `UMIN` UMIN-CTR (Japan). Each row carries the identifier pattern and whether the registry publishes submission and posting dates separately. Needed by every registration, resolution and standing read.
   - `overall_status` (ClinicalTrials.gov `overallStatus` enum): `ACTIVE_NOT_RECRUITING`, `COMPLETED`, `ENROLLING_BY_INVITATION`, `NOT_YET_RECRUITING`, `RECRUITING`, `SUSPENDED`, `TERMINATED`, `UNKNOWN`, `WITHDRAWN`.
   - `sponsor_class` (ClinicalTrials.gov `leadSponsor.class` enum): `NIH`, `FED`, `OTHER_GOV`, `INDIV`, `INDUSTRY`, `NETWORK`, `AMBIG`, `OTHER`.
   - `study_type`: `INTERVENTIONAL`, `OBSERVATIONAL`, `EXPANDED_ACCESS`.
   - `results_content_codes` (ClinicalTrials.gov `resultsSection` modules): `participant_flow`, `baseline_characteristics`, `outcome_measures`, `adverse_events`, `more_info`.
   - `registration_date_basis`: `REGISTRY_REGISTRATION`, `FIRST_SUBMITTED`, `FIRST_POSTED`.
   - `protocol_change_reason`: `AMENDMENT`, `PROTOCOL_CLARIFICATION`, `SAMPLE_SIZE_CHANGE`, `OUTCOME_CHANGE`, `ELIGIBILITY_CHANGE`, `ADMINISTRATIVE`. *(Local catalogue.)*
   - `correction_reason`: `TYPO`, `WRONG_DATE`, `WRONG_SPONSOR`, `WRONG_IDENTIFIER`, `DUPLICATE_REGISTRATION`, `RECORDED_IN_ERROR`, `SUPERSEDED_BY`. *(Local catalogue.)*
   - `record_status`: `ACTIVE`, `SUPERSEDED`, `WITHDRAWN_BEFORE_ENROLLMENT`, `RETIRED`.
   - Prerequisite/representative data: a small pre-existing registry population recorded before 2026-07-20 is legitimate opening content (these are the registry's own records, not handoff events) — e.g. one interventional registration with two protocol versions and one current results posting; one whose second posting supersedes the first; one superseded by a duplicate identifier; one with `NONE` results. Every date must be ≤ 2026-07-20 and every record must be reachable by the normal read tools. No reader case, bibliography or DOI lives here.

7. **Response Examples**
   Verified source shape (ClinicalTrials.gov API v2, trimmed; field names as documented):
   ```json
   {
     "protocolSection": {
       "identificationModule": {
         "nctId": "NCT04000165",
         "orgStudyIdInfo": {"id": "PROT-2019-014"},
         "organization": {"fullName": "Example University", "class": "OTHER"},
         "briefTitle": "…",
         "officialTitle": "…"
       },
       "statusModule": {
         "statusVerifiedDate": "2024-03",
         "overallStatus": "COMPLETED",
         "studyFirstSubmitDate": "2019-06-14",
         "studyFirstPostDateStruct": {"date": "2019-07-01", "type": "ACTUAL"},
         "lastUpdatePostDateStruct": {"date": "2024-04-02", "type": "ACTUAL"},
         "resultsFirstSubmitDate": "2022-11-08",
         "resultsFirstPostDateStruct": {"date": "2023-01-10", "type": "ACTUAL"}
       },
       "sponsorCollaboratorsModule": {
         "leadSponsor": {"name": "Example University", "class": "OTHER"},
         "collaborators": [{"name": "Example Foundation", "class": "NETWORK"}]
       },
       "designModule": {"studyType": "INTERVENTIONAL", "phases": ["PHASE2"],
                        "enrollmentInfo": {"count": 120, "type": "ACTUAL"}},
       "documentSection": {"largeDocumentModule": {"largeDocs": [
         {"filename": "Prot_SAP_000.pdf", "typeAbbrev": "Prot_SAP_000",
          "hasProtocol": true, "hasSap": true, "hasIcf": false,
          "uploadDate": "2019-06-20"}]}}
     },
     "hasResults": true
   }
   ```
   List/search shape: `{"studies": [ … ], "nextPageToken": "…"}`; total count from `GET /api/v2/stats/size` as `{"totalCount": 1234}`. Exact non-2xx error bodies for a missing `nctId` are not verified here.
   Limitations: no documented public REST contract for ISRCTN or the WHO ICTRP portal is available to me in this run, and ClinicalTrials.gov exposes no public per-version record-history endpoint (record history is a web feature), so **protocol-version numbering, effective dates, results-posting version numbers and supersession links are simulator-local adaptations**, grounded only in the existence of registry amendments and separate first-posted / last-update-posted / results-first-posted dates. Local record, list, pagination and error JSON, plus the standing-read envelope, are left to Draft; the business fields and consequences above are the contract.