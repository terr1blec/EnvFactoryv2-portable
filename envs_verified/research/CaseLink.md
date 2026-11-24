## 1. Direction

**CaseLink** — the missing identity-and-referral system of record for the Millbrook Community Advice advice line: it turns a repeat caller's stated name and number into a stable person and household reference, and owns whether a referral is active enough for the appointment desk to book against. It fills the gap every other AdviceLine member already cites but none supplies.

## 2. Overview

The operator is the **case coordinator** at Millbrook Community Advice, working during the afternoon shift on 20 July 2026 (opening instant `2026-07-20T14:00:00+00:00` = 15:00 BST). Two connected workflows: (a) **identity resolution** — a handling adviser passes a call reference plus the caller's *stated* name and number, and the coordinator either matches that to an existing person/household or creates a person only when no safe match exists; (b) **referral eligibility** — the coordinator opens or updates a referral and sets its status, and downstream members read one authoritative eligibility answer by referral reference (only `active` is bookable).

**Business basis and API limitation.** The real-world referent is UK community-advice case management (the sector's systems — Citizens Advice's Casebook, provided by Lasa, and AdvicePro — model a *client/person*, a *household*, and *cases/referrals* per person). Those products do not publish a public API specification, and this run has no web access, so **no verifiable vendor contract exists for the member's wire surface**. I have therefore grounded the *semantics* in a documented CRM pattern — the Salesforce REST API Developer Guide (sObject create/update, SOQL Query resource, Duplicate Management with matching/duplicate rules and the `DUPLICATES_DETECTED` error, and the Merge resource) plus the Nonprofit Success Pack Household Account model — and labelled those as pattern-level evidence, not as CaseLink's own contract. CaseLink's record shapes, reference formats, status catalogs and JSON are **simulator-local**.

**Scope and exclusions (once).** CaseLink owns identity links, households, referrals and referral status. It does **not** own: consent state or call records (CallDesk), note content or semantic search (CaseNotes), preference keys/versions (PreferenceBook), slot inventory, bookings, reschedules or cancellations (AppointmentDesk), verified contact channels, message threads or delivery receipts (ContactHub), or handover text (ShiftLog). It records those peers only as opaque references. No appointment may be inferred, created or cancelled here.

## 3. Entities

**Person** — a resolved human the coordinator has linked to a stable reference. Fields: `person_reference` (stable, minted once, never reused, e.g. `PER-000123`); `display_name` (the name as *stated*, unverified); `name_variants[]` (each with first-recorded instant — repeat callers spell names differently); `date_of_birth` (date, **nullable**, only if stated); `stated_contact_numbers[]` (each `{number, label?, first_recorded_at, source_call_reference}` — explicitly **unverified**; ContactHub owns verification); `postcode` (nullable, from the stated address); `household_reference` (current link, nullable only while a person is created without an address); `record_status` ∈ {`active`, `merged`, `retired`}; `merged_into` (person_reference, nullable); `created_at`, `updated_at` (ISO 8601 instants carrying the local offset, `+01:00` on 2026-07-20). Corrections are append-only value history, not overwrites. *(Simulator-local model; the person/contact split and the stated-vs-verified distinction follow the CRM person-record pattern, not a verified advice-sector schema.)*

**Household** — the address-level grouping a referral is normally raised against. Fields: `household_reference` (e.g. `HH-000045`); `address_line1`, `address_line2` (nullable), `town` (default `Millbrook`), `postcode`; `member_references[]`; `created_at`, `updated_at`. A person has at most one *current* household link; the link history is retained. *(Household Account pattern — Salesforce NPSP; local shape.)*

**Referral** — the shared case key other members cite. Fields: `referral_reference` (e.g. `REF-000789`; immutable, never reused, survives withdrawal and correction); `person_reference`; `household_reference`; `advice_area` (code from the closed catalog); `subject` (short free text, ≤200 chars); `status` ∈ {`unresolved`, `active`, `withdrawn`, `closed`}; `status_reason_code` (required for `withdrawn`/`closed`/reopen); `status_effective_at` (instant, local offset); `status_sequence` (monotonic integer, starts at 1); `status_history[]` (append-only entries `{sequence, from_status, to_status, reason_code, note, effective_at, recorded_at, recorded_by, corrected}`); `replaced_by_referral_reference` (nullable; required when the reason is a duplicate referral); `source_call_reference` (nullable, opaque CallDesk reference); `opened_at`, `updated_at`. The referral reference — not the caller's name — is what AppointmentDesk and ShiftLog follow. *(Status catalog and transition rules are simulator choices constrained by the shared workflow; Salesforce's `Status`/`IsClosed` pair is the pattern analogue, not a contract.)*

**IdentityMatch** — the record that binds one call to one person, and the audit of *why*. Fields: `match_reference`; `call_reference` (opaque peer reference); `person_reference`; `household_reference` (resolved at match time); `matched_keys[]` (from the closed match-key catalog); `candidates_considered[]` (`{person_reference, matched_keys[]}` — never dropped, even when overridden); `decision` ∈ {`matched_existing`, `created_new`}; `distinct_person_justification` (nullable free text, required only on the override path); `record_status` ∈ {`current`, `superseded`, `void`}; `superseded_by` (match_reference, nullable); `recorded_at`. *(Salesforce duplicate-rule semantics — a save is blocked on a match and may be overridden with recorded reason — adapted to an explicit match record.)*

**MergeRecord** — the manifest that makes a duplicate-person merge auditable and reversible. Fields: `merge_reference`; `master_person_reference`; `merged_person_references[]`; `moved_referral_references[]`; `previous_household_links[]`; `merged_at`; `record_status` ∈ {`current`, `split`}; `split_at`, `split_reason` (nullable). *(Merge is documented for Account/Contact/Lead in the Salesforce REST Merge resource; case/referral merge is **not** used here — the referral keeps its own reference and is re-pointed.)*

## 4. Tools

Local names and signatures are Draft's to settle; below is the workflow capability set (17 operations) and the consequential inputs, effects and refusals.

**Discovery and readback**

- **`search_people`** — the mandatory pre-resolution discovery step. Inputs: a name fragment (≥2 chars), plus optional phone and postcode, and an `include_merged` flag. Returns candidate persons with reference, display name and variants, stated numbers, postcode, current household, record status, and **which match keys each candidate matched**, so the coordinator can see whether a match is safe. Merged persons are hidden by default but readable.
- **`get_person`** — person readback: current household, referral references with statuses, identity-match history, `merged_into` if merged, and the append-only value history.
- **`get_household`** — address, member references, and open referral references; this is how the coordinator "checks household links".
- **`get_referral`** — full referral incl. `status_sequence`, the complete `status_history` with correction markers, and any `replaced_by` pointer.
- **`get_referral_eligibility`** — the single downstream read AppointmentDesk, ContactHub and ShiftLog use: `referral_reference`, `person_reference`, `household_reference`, `status`, `status_sequence`, `status_effective_at`, `status_reason_code`, and a derived `bookable` boolean that is true only for `active`. It must never return a stale or superseded status.
- **`get_reference_data`** — the catalogs in §6.

**Identity writes**

- **`record_identity_match`** — inputs: `call_reference`, `person_reference`, `matched_keys[]`, optional note. Effect: creates a `current` IdentityMatch with `decision = matched_existing`, capturing the candidate list as considered. Refuses when the person is `merged` (the master must be used), when fewer than two independent keys are supplied, or when a `current` match already exists for that `call_reference`.
- **`create_person`** — inputs: stated full name, optional DOB, stated phone(s), postcode, and either an existing `household_reference` or new address lines; plus `no_safe_match_confirmed` and the search terms actually used. Effect: mints `person_reference` (and a household if an address was given), and records an IdentityMatch with `decision = created_new`. **Refuses** when any active person matches on two or more keys unless the coordinator supplies `distinct_person_justification`, which is stored verbatim and never removes the candidate from the audit.
- **`correct_person_details`** — append-only correction of display name, DOB, stated number or postcode, with a stated reason; refuses an empty change set.
- **`move_person_to_household`** — relinks a person to another household (existing reference or new address); records link history; refuses a no-op move or a merged person.
- **`merge_people`** — inputs: `master_person_reference`, `merged_person_references[]`, reason. Effect: merged records become `merged` with `merged_into`; their referrals and household links are re-pointed to the master; a MergeRecord manifest is written. Refuses self-merge and merging an already-merged person.
- **`split_merged_person`** — correction for a mistaken merge: restores the merged person's pre-merge household link and the referrals recorded as moved at merge time; referrals opened *after* the merge stay with the master (they were raised against it). Refuses a merge already split.
- **`correct_identity_match`** — correction for a mistaken match: marks the prior match `superseded` or `void` and records a replacement (or none) with reason; the call reference then resolves to the corrected person. Referrals may be re-pointed only when their `source_call_reference` equals this call's reference. Refuses re-pointing any other referral.

**Referral writes**

- **`open_referral`** — inputs: `person_reference`, `advice_area`, `subject`, optional `source_call_reference`. Effect: mints `referral_reference` at `unresolved`, `status_sequence = 1`. Refuses for a merged/retired person, or when the person has no household link.
- **`update_referral`** — revises `subject`, `advice_area` or a short summary as a recorded revision; cannot change person or household (that is a correction or a new referral).
- **`set_referral_status`** — inputs: `referral_reference`, target status, `reason_code` (required for `withdrawn`, `closed` and reopen), optional `effective_at` (defaults to the current instant), note, and `replaced_by_referral_reference` when the reason is a duplicate. Effect: appends a history entry, increments `status_sequence`, and changes what `get_referral_eligibility` returns. Refuses an illegal transition, a missing/unknown reason code, a future `effective_at`, or any transition out of `closed`.
- **`correct_referral_status`** — corrects the reason code and/or effective instant of a recorded status entry (including a mis-keyed time), with a stated reason. Effect: appends a correction entry and flags the original `corrected`; the original values stay readable and the eligibility read reflects the corrected instant.

## 5. State & Rules

**R1 — Identity needs two keys, never a name.** A person is matched or created only when at least two independent keys agree, and a surname must be one of them: keys are `surname`, `first_name`, `phone`, `postcode`, `date_of_birth`. A name alone is not identity. *(Pattern: Salesforce matching rules use named match keys with exact/fuzzy methods; the two-key threshold and the key catalog are simulator choices.)*

**R2 — Creation is gated on the search.** `create_person` requires a completed `search_people` and an explicit `no_safe_match_confirmed`. If a candidate matches on ≥2 keys, creation is refused unless a distinct-person justification is recorded; the candidate list is preserved either way. *(Pattern: duplicate rule with `allowSave=false` returning `DUPLICATES_DETECTED`; the override-with-reason path is the UI's "save anyway".)*

**R3 — One current household per person.** Historical links are retained; a merged person is read-only apart from split.

**R4 — Referral lifecycle.**
`unresolved → active` requires a linked person *and* household, an `advice_area` and a `subject`.
`unresolved → withdrawn`, `active → withdrawn`, `active → closed` are permitted; `closed` is terminal (a returning caller gets a new referral).
`withdrawn → active` (reopen) is permitted with a reason and a new sequence; downstream members must re-read eligibility rather than cache it.
Only `active` is bookable. `unresolved` and `withdrawn` are not. *(Simulator choice implementing the shared workflow's "accepts only an active current referral"; no vendor status model is claimed.)*

**R5 — Reasons are closed and mandatory.** Withdrawal and closure require a catalog reason; the duplicate-referral reason additionally requires `replaced_by_referral_reference`, so a superseded referral points at its successor rather than silently vanishing.

**R6 — Time.** All instants are recorded in Europe/London with the offset in force (`+01:00` on 2026-07-20, BST). `status_effective_at` defaults to the current instant, may not be later than the current instant (no future-dated status), and may not precede `opened_at`. CaseLink imposes **no** business-hours gate — the 09:00–17:00 line hours and the 17:00 shift end belong to CallDesk and ShiftLog; a mis-keyed time is fixed through `correct_referral_status`, not by editing history.

**R7 — Corrections never erase.** Status entries, person details and identity matches are corrected by appending a correction/replacement and flagging the original; references are immutable and never reused, so a downstream member holding `REF-…` always lands on the same case.

**R8 — Withdrawal is an outcome, not a deletion.** A withdrawn referral stays readable with its reason and effective instant; `get_referral_eligibility` reports `withdrawn`/`bookable: false`. CaseLink records no appointment, so it neither creates nor cancels one — the shared workflow's "no appointment is recorded" outcome is observed in AppointmentDesk against this read.

**R9 — Caller assertions cannot contradict predecessor events.** A referral cannot be activated for a person who is `merged` (resolve to the master), and an identity match cannot be recorded for a person already merged or for a call reference that already carries a `current` match — the correction path is `correct_identity_match`. CaseLink does not validate the caller's consent (CallDesk owns consent); it stores the `call_reference` as an opaque peer key.

**R10 — Merge is auditable and reversible.** Merging re-points links and referrals and writes a manifest; splitting restores only what the manifest recorded. Referrals created after a merge remain with the master. *(Merge semantics follow the documented CRM merge pattern; the manifest and split are simulator design choices.)*

**Unresolved / left to Draft:** the exact person and referral reference formats, whether `retired` persons are reachable at all, list caps and pagination, and the error envelope. No vendor contract exists to settle these.

## 6. Reference Data

Needed because every write above is validated against a closed catalog; free-text status or reason values would let a downstream member mis-read eligibility.

| Catalog | Entries (representative) | Used by |
|---|---|---|
| `referral_status` | `unresolved` (bookable: false), `active` (bookable: **true**), `withdrawn` (false), `closed` (false) | open/set status, eligibility read |
| `status_reason` — withdrawal | `caller_declined`, `duplicate_referral`, `outside_service_scope`, `referred_elsewhere`, `no_contact`, `advice_not_required` | `set_referral_status` |
| `status_reason` — closure | `advice_given`, `case_completed`, `transferred` | `set_referral_status` |
| `status_reason` — reopen | `caller_returned`, `referred_again` | `set_referral_status` |
| `advice_area` | `housing`, `welfare_benefits`, `debt`, `employment`, `consumer`, `family`, `immigration` | `open_referral`, `update_referral` |
| `match_key` | `surname`, `first_name`, `phone`, `postcode`, `date_of_birth` | `search_people`, `record_identity_match`, `create_person` |

`advice_area` follows the UK advice sector's standard advice categories (the classification Citizens Advice bureaux record against). All status and reason codes are **simulator-local**; no source catalog is claimed.

**Prerequisite/opening data.** The workflow needs at least one *already-known* repeat caller, since the caller "has no reliable view of the caller's history". Representative, not exhaustive: household `HH-000045` at a Millbrook postcode with two active members; one person with an `active` `housing` referral and one with an `unresolved` referral; one previously `withdrawn` referral for the same person (so the "superseded/withdrawn" read is demonstrable); one merged pair to exercise the merged-read path. Opening fixtures must align with `2026-07-20T14:00:00+00:00` — no status effective instant later than that, and no `closed` referral the workflow still needs.

## 7. Response Examples

**No verified source response shapes are available.** CaseLink is not a named vendor product, the real advice-sector systems (Casebook/Lasa, AdvicePro) publish no public API specification, and this run had no search or extract access to re-verify any third-party documentation. I therefore provide **no JSON here** and leave record, list, pagination and error envelopes to Draft.

Pattern-level semantics I relied on, recalled from the Salesforce REST API Developer Guide and **not re-verified in this run** — treat as orientation only, not as CaseLink's contract: a create returns the new record id with a success flag and an errors array; an update returns an empty success response; a duplicate-rule block surfaces an error code of `DUPLICATES_DETECTED` carrying the matched records; a query returns a total size, a done flag and a records array; merge is documented for Account, Contact and Lead. None of these should be copied into CaseLink's wire format, and the referral-status gating described in §5 is a simulator rule, not vendor behaviour.