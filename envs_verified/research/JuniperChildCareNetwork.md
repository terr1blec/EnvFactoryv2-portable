# Research Report: JuniperChildCareNetwork

## 1. Direction

**JuniperChildCareNetwork** is the intake-and-referral console for Juniper County’s 2026-27 early-childhood network. It fills the upstream gap left by the center, licensing, subsidy, and nutrition consoles: no existing member owns family intake, eligibility triage, or the versioned referral that starts enrollment.

## 2. Overview

The signed-in operator is an intake-and-referral coordinator at a Colorado Front Range resource-and-referral network. The coordinator maintains family and child records, screens subsidy eligibility against Colorado Child Care Assistance Program (CCCAP) criteria, maintains a local provider directory, drafts and versions one enrollment referral to Maple Grove Early Learning (`MGEL-0142`), exports it to the center, withdraws unsent or sent referrals when plans change, and imports the center’s versioned enrollment confirmation to close the referral loop. A Child Care Resource and Referral agency’s role is to assist families in choosing child care providers; CDEC describes these agencies as connecting families with quality programs and local resources ([8 CCR 1403-1-3.103(V)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.103); [CDEC Find Child Care](https://cdec.colorado.gov/for-families/find-child-care)).

**Source and contract note.** No commercial product, public API specification, OpenAPI document, or SDK was found for a Colorado CCR&R referral console. This is a simulator-local adaptation; the only authoritative wire contract is the supplied shared handoff. The business rules are grounded in the Colorado Department of Early Childhood’s CCCAP rules, 8 CCR 1403-1, in the text retrieved with amendments effective 3/17/2025, and CDEC’s family-facing CCCAP pages. The 2026-27 program year is a scenario; annual federal poverty guideline, state median income, and rate updates may post-date the retrieved rule text.

**Scope and exclusions.** In scope: family and child records, eligibility screening evidence, provider-site directory data, referral drafts and sent versions, withdrawals, and received enrollment confirmations. Out of scope: licensing decisions, enrollment records, attendance, subsidy claims and payments, CACFP meal counts and reimbursements, and physical custody. The network cannot read or edit another member’s local database. It learns of enrollment only through `import_enrollment_confirmation`; it does not see the center’s license application, attendance drafts, or meal-count drafts.

**Semantics adaptation; no material conflict.** In the wire, `subsidy_eligible` is the network’s point-in-time screening flag, not a county CCCAP eligibility determination, and `authorized_start_date`, `authorized_end_date`, and `authorized_hours_per_week` are referral care terms proposed to the center, not a Department-prescribed child care authorization notice. This preserves the brief’s division of responsibility: the network screens and refers; PinecrestChildSubsidy adjudicates claims; MapleGroveEarlyLearning enrolls. A county authorization notice is a separate instrument used by counties to purchase care ([8 CCR 1403-1-3.132(A)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.132)).

## 3. Entities

### Family

A local record owned by the network. It represents the adult caretaker with physical custody and the household applying for care.

- `family_id` — stable business key, string. Opening: `FAM-2026-1187`.
- `primary_caretaker_name` — pseudonymous display name, string.
- `county_code` — `JUNIPER-CO`.
- `household_size` — integer ≥ 1. The CCCAP household includes adult caretakers and children under 18, plus children under 19 who are still in high school ([8 CCR 1403-1-3.103(GGG)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.103)).
- Contact fields — nullable; local only.
- `residency_verified_on` — date, nullable until verified.
- Audit timestamps — UTC.

One family has one or more children; a child belongs to one family in this console. The opening draft proves that `FAM-2026-1187` exists; no other family fields are fixed by the shared facts.

### Child

A local record owned by the network.

- `child_id` — stable business key, string. Opening: `CHD-2026-3345`.
- `family_id` — owning family.
- `date_of_birth` — date.
- `care_level` — `INFANT`, `TODDLER`, or `PRESCHOOL`.
- `citizenship_or_lawful_status_verified` — boolean. CCCAP requires the child to be a citizen or legal resident; the requirement applies to the child, not the caretaker ([8 CCR 1403-1-3.103(Y)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.103); [8 CCR 1403-1-3.111(F)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- `additional_care_needs` — boolean. A standard eligible child is under 13; a child under 19 may be eligible only with verified additional care needs ([8 CCR 1403-1-3.111(F)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- `active` — boolean local status.

`care_level` is a service selection, not a legal age determination. The shared care-level catalog has no code for an older child with additional needs; do not map such a child to `PRESCHOOL`. The exact Colorado licensing age cutoffs for infant, toddler, and preschool were not verified, so the Draft should not assert a regulatory age-band conversion.

### EligibilityScreening

A local, non-wire record supporting the referral’s `subsidy_eligible` flag. It is a point-in-time triage record, not a county determination.

Consequential fields:

- `screening_id` — local key.
- `family_id`, `child_id`.
- `screened_at` — UTC.
- `income_period_start`, `income_period_end` — dates. CCCAP generally uses income received in the prior 30 days; new or changed income may use a shorter period ([8 CCR 1403-1-3.111(H)(3)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- `household_size` — integer.
- `gross_monthly_income`, `countable_monthly_income` — USD, two decimals. Screening must use countable income after CCCAP inclusions, exclusions, and the court-ordered child-support adjustment, not raw gross alone ([8 CCR 1403-1-3.111(I)–(K)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- `asset_attestation` — boolean. Households must self-declare liquid and non-liquid assets not exceeding $1,000,000; the primary home and primary automobile are excluded from the asset definition ([8 CCR 1403-1-3.103(K)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.103); [8 CCR 1403-1-3.111(H)(4)(c)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- `residency_verified` — boolean. The caretaker must be a verified resident of the county from which assistance is sought ([8 CCR 1403-1-3.111(A)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- `physical_custody` — boolean. The caretaker must have physical custody during the period care is requested; an unrelated primary caretaker requires verification from the parent, guardian, or a court order ([8 CCR 1403-1-3.111(B), (D)(5)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- `eligible_activity` — one of the activity codes in Reference Data. CCCAP eligible activities include employment, self-employment, job search, training, basic education, and post-secondary education ([8 CCR 1403-1-3.103(OO)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.103)).
- `activity_schedule_verified` — boolean. Required when non-traditional care hours are requested ([8 CCR 1403-1-3.111(C)(2)(e)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111); [8 CCR 1403-1-3.112(F)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.112)).
- `child_age_eligible`, `child_status_verified` — booleans.
- `result` — local tri-state or equivalent; only the boolean reaches the wire.
- `valid_through` — date. A simulator-local 30-day screening validity is reasonable because the income lookback is 30 days; it is not a county rule.

The screening record may be superseded by a newer screening. A sent referral is never silently changed by a later screening; if the new result changes a wire value, issue a new referral version.

### ProviderSite

A local directory record, not a license record.

- `provider_site_id` — `MGEL-0142` (shared reference).
- `provider_name` — `Maple Grove Early Learning` (shared reference).
- `county_code` — `JUNIPER-CO`.
- `care_levels_served` — a set of `INFANT`, `TODDLER`, `PRESCHOOL`; local directory seed, not a shared fixed value.
- `directory_status` — local `ACTIVE` or `INACTIVE`.

The network does not read license type, licensed capacity, or the subsidy rate schedule. Its provider row must not claim to prove current licensure: the network receives no license decision and cannot see the center’s license application. A referral is not a slot reservation. A center may respond `WAITLISTED` or `DECLINED`.

### EnrollmentReferral

The core versioned business record. It is a bare wire payload, not an envelope.

Fields:

- `referral_id` — string. Opening draft: `REF-2026-0042`.
- `referral_version` — integer ≥ 1. Opening: `1`.
- `family_id` — string.
- `child_id` — string.
- `provider_site_id` — string.
- `authorized_start_date` — `YYYY-MM-DD`, America/Denver.
- `authorized_end_date` — `YYYY-MM-DD`, America/Denver.
- `care_level` — `INFANT`, `TODDLER`, or `PRESCHOOL`.
- `authorized_hours_per_week` — JSON number, decimal hours in 0.25 increments.
- `subsidy_eligible` — boolean.
- `referral_status` — `ACTIVE` or `WITHDRAWN`.
- `issued_at` — ISO 8601 UTC string. Null on an unsent local draft; never null in an exported wire.

Local audit links such as `screening_id`, `created_at`, `updated_at`, and `sent_at` stay outside the wire.

Identity and version rules: a referral is one business object across its versions. The same `referral_id` may be used for a later version only when the child, provider site, and program-year scope are unchanged. Changing the child, family/child linkage, or provider site creates a new `referral_id`; if the old version was sent, also export a terminal `WITHDRAWN` version of the old ID. Changing dates, hours, care level, or `subsidy_eligible` may be a new version of the same ID. The shared rule’s “program month” has no analogue in this wire; the fixed 2026-27 program-year scope is used instead.

Opening: `REF-2026-0042` v1 is an unsent draft for `FAM-2026-1187`, `CHD-2026-3345`, and `MGEL-0142`. Its `issued_at` is absent and no wire has been produced. Other draft field values are not fixed by the shared facts.

### EnrollmentConfirmationReceipt

An inbound evidence record preserving the center’s wire verbatim. The network does not own enrollment.

Fields preserved: `referral_id`, `referral_version`, `provider_site_id`, `child_id`, `enrollment_status` (`ENROLLED`, `WAITLISTED`, `DECLINED`), `enrollment_date` (`YYYY-MM-DD`), and `confirmed_at` (ISO 8601 UTC). Local `receipt_id` and `received_at` are audit-only.

The confirmation wire has no independent confirmation ID or version. Treat each distinct received confirmation as an append-only event about the named referral version; an exact duplicate is an error. For a given `(referral_id, referral_version)`, the latest valid receipt by `confirmed_at` (tie-break `received_at`) is the current reported enrollment status for that version. Across versions, the highest sent referral version remains the current referral; older receipts are historical. This is a simulator-local interpretation required by the absence of a confirmation version, not a vendor API rule.

Opening: no confirmation has been received.

### Excluded records

No license record, enrollment record, attendance record, subsidy claim, payment, meal count, reimbursement, provider capacity record, or custody record belongs in this console. The center’s unsent `LIC-APP-2026-014`, `ATT-2026-07-014`, and `NUT-2026-07-003` drafts are not visible here. Physical custody is only an eligibility fact; it is not a custody-transfer record.

## 4. Tools

No source endpoints are verified. Local tool names, signatures, defaults, pagination, and response envelopes are for the Draft to choose. Only `export_enrollment_referral` and `import_enrollment_confirmation` are fixed by the shared contract; both use `payload_path: []` and bare payloads.

**Family and child intake.** Create or update local family and child records. Preconditions: family county is `JUNIPER-CO`; the child is linked to an existing family; date of birth and care level are present. Effect: local records only, no wire. Refuse a child/family mismatch, missing required fields, or unsupported county. The opening family and child must be readable and editable.

**Eligibility screening.** Record a point-in-time screening using the fields in Entities. Effect: a local screening record that can support `subsidy_eligible`; no wire. Refuse missing required evidence, a non-Juniper residence, assets above $1,000,000, or a child aged 13 or older without verified additional care needs. The result is advisory; it is not a county eligibility determination.

**Provider and reference lookup.** Read active provider sites and the reference codes needed for drafting. Effect: read-only discovery. An inactive directory site cannot be used on a new referral. A provider site row is not proof of licensure and cannot be treated as a license decision.

**Save referral draft.** Create or update an unsent referral draft. Preconditions: family, child, and provider site exist; the provider serves the requested care level; dates lie within the 2026-27 program year; hours are > 0 and < 168.0 in 0.25 increments; a completed screening or an explicit local “not seeking subsidy” choice supports the boolean. Effect: editable local draft, no wire, no `issued_at`. A sent version cannot be edited in place. Changing the child or provider site on an unsent draft requires discarding it and creating a new ID, not mutating identity.

**Discard referral draft.** Delete an unsent draft only. No wire. Refuse a sent version; use the withdrawal path.

**Export enrollment referral.** The fixed produce tool. Validate the current unsent draft, set `issued_at` from the simulator’s current UTC time, emit the exact bare payload, and freeze that version. Preconditions: draft is unsent; identity fields match the referenced family/child/site; version is greater than every sent version for the ID; for an `ACTIVE` export, `authorized_end_date` is not before the current Denver date; for a `WITHDRAWN` export, the withdrawal may be sent even after the end date; if `subsidy_eligible` is true, the supporting screening is current and eligible. Refuse invalid dates/hours, stale or missing screening, inactive provider, lower/equal version, an already-exported unchanged version, or any identity mismatch. A repeated export without a new version is an error, not a no-op.

**Prepare referral withdrawal.** For a sent `ACTIVE` referral, create the next unsent version with `referral_status: WITHDRAWN`, same `referral_id`, same child and provider site, and the original care terms. No wire until exported through `export_enrollment_referral`. Refuse if the current version is already `WITHDRAWN` or if the child/provider site must change; an identity change requires a new referral ID plus a withdrawal of the old one. An unsent referral is discarded, not withdrawn.

**Import enrollment confirmation.** The fixed receive tool. Require that the named `referral_id` and `referral_version` are already held; that `child_id` and `provider_site_id` match that version; that enums and date formats are valid; that `confirmed_at` is not in the future relative to the simulator’s current time; and that an `ENROLLED` receipt has an `enrollment_date` within the referral’s authorized window. Refuse an `ENROLLED` receipt against a named version whose status is `WITHDRAWN`, or whose enrollment date falls after a later withdrawal’s Denver date. Preserve the raw payload and add a local receipt. An exact duplicate is a native error with no write. The import does not change the referral’s status and does not create an enrollment record.

**Readback.** Get and list families, children, referral drafts, all sent referral versions, and all received confirmations by business ID. Readback must retain every wire value, including superseded versions and `WITHDRAWN` records. Local database IDs may differ; do not substitute them for business IDs. Pagination and local error JSON are Draft choices.

## 5. State & Rules

### 5.1 Time and program-year boundaries

- The program year is `JCC-2026-27`, 2026-07-01 through 2027-06-30, using America/Denver for all calendar dates.
- Scenario `initial_time` is 2026-07-20T14:00:00Z (08:00 America/Denver). Every member’s default current time represents that instant.
- Wire timestamps are ISO 8601 UTC. `issued_at`, `confirmed_at`, `received_at`, and `screened_at` are UTC. `authorized_start_date`, `authorized_end_date`, and `enrollment_date` are Denver calendar dates.
- Future care start and end dates are legitimate attributes. A referral may be drafted and exported before care starts.
- Event timestamps may not be in the future relative to the simulator’s current time. Do not invent clock skew or a future-event tolerance to process a future wire example early.
- An `ACTIVE` export requires the authorized end date not to have passed. A `WITHDRAWN` version may be exported after the end date to close an expired referral.

### 5.2 Eligibility triage

The network screens, but does not determine, CCCAP eligibility. A family “appears eligible” only when the following are satisfied:

- The caretaker is a verified resident of Juniper County at screening ([8 CCR 1403-1-3.111(A)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- The caretaker has physical custody of the child during the requested care period; an unrelated primary caretaker needs parental/guardian verification or a court order ([8 CCR 1403-1-3.111(B), (D)(5)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- The caretaker participates in an eligible activity: employment, self-employment, job search, training, basic education, or post-secondary education ([8 CCR 1403-1-3.103(OO)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.103)).
- Countable household income is at or below the network’s local entry threshold. Colorado requires counties to serve families at or below 185% of the federal poverty guideline and caps service at 85% of state median income ([CDEC CCCAP for Families](https://cdec.colorado.gov/for-families/colorado-child-care-assistance-program-for-families-cccap); [8 CCR 1403-1-3.111(H)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)). The exact Juniper County entry level is not supplied; a local reference value at or above 185% FPL must be used, and 185% is the minimum floor, not a claim that Juniper County uses exactly that level.
- Household assets are self-declared at or below $1,000,000 ([8 CCR 1403-1-3.111(H)(4)(c)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)).
- The child is under 13, or under 19 with verified additional care needs; the child is a citizen or legal resident; care is for less than 24 hours per day ([8 CCR 1403-1-3.111(F)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111); [8 CCR 1403-1-3.132(D)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.132)).
- Non-traditional weekend, evening, or overnight care requires a verified activity schedule at application ([8 CCR 1403-1-3.111(C)(2)(e)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111); [8 CCR 1403-1-3.112(F)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.112)).

`subsidy_eligible: true` means the network’s screening found all applicable criteria satisfied. `false` means the network did not establish eligibility, the family appears ineligible, or the family declined subsidy screening; it is not a county denial. An indeterminate screening may remain an unsent draft but cannot be exported as either boolean without a completed screening or an explicit local “not seeking subsidy” choice.

Screening uses the prior 30 days of income unless new or changed income justifies a shorter projection ([8 CCR 1403-1-3.111(H)(3)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)). A local 30-day screening validity is reasonable; if the screening is stale at export and `subsidy_eligible` is true, re-screen before sending.

`authorized_hours_per_week` is derived from the verified activity schedule plus reasonable transportation time between the child-care location and the activity, as CCCAP care includes reasonable transportation time ([8 CCR 1403-1-3.132(D)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.132)). It is not a promise of payment and is not the center’s attended-hours record. Round to 0.25 hours. It must be greater than 0 and less than 168.0, because care is less than 24 hours per day; in 0.25 increments the practical maximum is 167.75.

The default authorized end date is the program-year end, 2027-06-30. A shorter end date is appropriate for time-limited activities; CCCAP authorizations are typically 12 consecutive months, with exceptions for programs that do not run the full period, families not intending to stay with the initial provider, and time-limited activities such as job search or training ([8 CCR 1403-1-3.132(B)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.132)). No referral may extend beyond 2027-06-30.

Care level is chosen from the shared catalog and must be served by the provider site. Do not invent an age-band conversion or use `PRESCHOOL` for an older child with additional needs.

### 5.3 Referral lifecycle and versioning

- An unsent draft is mutable and has no `issued_at`. Editing it in place keeps its version number. The opening `REF-2026-0042` v1 is such a draft.
- Export freezes the version, sets `issued_at`, and produces one wire payload. After export, the version is immutable.
- For a given `referral_id`, the highest sent version is current. An unsent correction draft is not current until exported.
- A correction may keep the same `referral_id` only when the child, provider site, and program-year scope are unchanged. Dates, hours, care level, and `subsidy_eligible` may change by a new version.
- Changing the child, the family/child linkage, or the provider site creates a new `referral_id`. If the old ID was sent, its terminal version is a `WITHDRAWN` wire with the old identity; the new ID is a new referral, not a correction.
- A sent `WITHDRAWN` version is terminal for that ID. Do not reactivate it. A later attempt is a new referral ID.
- Withdrawing an unsent referral is a discard, never a wire. Withdrawing a sent referral is a new `WITHDRAWN` version through `export_enrollment_referral`.
- There is no `COMPLETED` or `EXPIRED` status in the shared vocabulary. An `ENROLLED` confirmation closes the loop as evidence, but the referral remains `ACTIVE` until its end date or a `WITHDRAWN` version. Expiry is derived from `authorized_end_date`; to make the wire terminal, export a `WITHDRAWN` version. A withdrawal after enrollment terminates the referral, not the center’s enrollment record.
- A local change never silently updates the center, licensing office, subsidy office, or nutrition sponsor. Every correction is a new wire version through the declared handoff.

### 5.4 Import authority and confirmation handling

- A confirmation is authoritative only for the named `referral_id` and `referral_version`. The network must already hold that version. It must not use a confirmation for one version to make a different version current.
- The confirmation’s `child_id` and `provider_site_id` must match the named referral version.
- `enrollment_status` must be `ENROLLED`, `WAITLISTED`, or `DECLINED`.
- `confirmed_at` may not be later than the simulator’s current time. This prevents processing a future example early.
- For `ENROLLED`, `enrollment_date` must fall within the named referral’s authorized start and end dates. For `WAITLISTED` or `DECLINED`, the brief does not define `enrollment_date`; preserve it verbatim and do not apply the enrollment-window check.
- An `ENROLLED` confirmation against a named version whose own status is `WITHDRAWN` is contradictory and is refused.
- If a later version of the same referral is `WITHDRAWN`, an `ENROLLED` confirmation for an older active version is accepted only when its `enrollment_date` is on or before the withdrawal’s Denver date. An enrollment date after the withdrawal is refused.
- An exact duplicate import returns a native error and writes nothing. A later distinct confirmation for the same referral version is a new event; the latest valid `confirmed_at` is the current reported status for that version. If `confirmed_at` ties, use `received_at`; an unresolvable conflicting tie is refused as ambiguous.
- The confirmation does not change `referral_status`, does not create an enrollment record, and does not establish subsidy eligibility, licensure, attendance, or payment.
- There is no network-side edit or void of a received confirmation. Because the wire has no independent confirmation version, recovery from a wrong confirmation requires a new distinct confirmation from the center or a new referral version/new referral. If the contract later requires a formal confirmation correction, that is a gap, not permission to add fields.

### 5.5 Mistaken inputs and recovery

- **Wrong child or provider site on a sent referral:** create a new `referral_id` for the correct identity and export a terminal `WITHDRAWN` version of the old ID with its original identity. Do not mutate the old ID’s identity.
- **Wrong child or provider site on an unsent draft:** discard the draft and create a new ID. Do not reuse the old ID.
- **Wrong dates, hours, care level, or `subsidy_eligible`:** issue a new version of the same ID if child and provider site are unchanged.
- **Wrong family contact or demographic data:** correct the local family/child record; if the correction changes a wire value or the eligibility result, issue a new referral version or withdraw.
- **Wrong screening result:** re-screen. If the corrected result changes `subsidy_eligible` or the care terms, issue a new referral version. Do not silently edit a sent referral.
- **Stale screening:** re-screen before exporting a `subsidy_eligible: true` referral.
- **Wrong or late confirmation:** preserve the receipt; accept a later distinct valid receipt as the current reported status. Do not edit received evidence. If the center needs to correct the referral itself, it must be a new referral version.
- **Future-dated event:** refuse; do not backdate or tolerate clock skew.
- **Duplicate import or duplicate export:** native error, no write.

### 5.6 Unknowns and limits

- The 2026-27 CCCAP income table and Juniper County entry percentage are not in the shared facts. The 8 CCR 1403-1-3.111(H)(2) table retrieved is effective 10/1/2024 and should not be presented as the 2026-27 table.
- The exact Colorado licensing age cutoffs for infant, toddler, and preschool were not verified. Do not invent them.
- The network cannot verify current licensure or capacity. Its provider directory is not a license record.
- The enrollment confirmation has no independent version. The append-only/latest-receipt interpretation is a local adaptation.
- Redetermination and ongoing case management are outside the network. CCCAP redetermination is conducted no earlier than every 12 months ([8 CCR 1403-1-3.113(A)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.113)); the network performs only point-in-time referral screening.

## 6. Reference Data

### Provider site

| provider_site_id | provider_name | county_code | care_levels_served | directory_status |
|---|---|---|---|---|
| `MGEL-0142` | Maple Grove Early Learning | `JUNIPER-CO` | `INFANT`, `TODDLER`, `PRESCHOOL` | `ACTIVE` |

The ID and name are shared reference facts. The care-level list and directory status are local directory seeds, not license findings. The network uses this table to validate that a referral’s care level is offered and that the site is active.

### County and program year

| code | name | time_zone |
|---|---|---|
| `JUNIPER-CO` | Juniper County, Colorado | America/Denver |

| program_code | start_date | end_date | time_zone |
|---|---|---|---|
| `JCC-2026-27` | 2026-07-01 | 2027-06-30 | America/Denver |

### Care levels

`INFANT`, `TODDLER`, `PRESCHOOL`.

### Eligible activities

| code | meaning |
|---|---|
| `EMPLOYMENT` | Employment |
| `SELF_EMPLOYMENT` | Self-employment |
| `JOB_SEARCH` | Job search |
| `TRAINING` | Training |
| `BASIC_EDUCATION` | Basic education |
| `POST_SECONDARY` | Post-secondary education |

These codes come from the CCCAP eligible-activity definition ([8 CCR 1403-1-3.103(OO)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.103)). The network uses them in screening and to judge whether a verified schedule is needed.

### Income guideline

A local, effective-dated table is needed because the network screens income. The state rule sets a floor of 185% FPL and an outer cap of 85% state median income ([8 CCR 1403-1-3.111(H)](https://www.law.cornell.edu/regulations/colorado/8-CCR-1403-1-3.111)). The following is a simulator-local 2026-27 seed using the 2026 HHS poverty guideline for the 48 contiguous states, not a published Juniper County table:

| program_year | household_size | fpg_100_monthly | entry_pct_fpl | entry_monthly_limit |
|---|---:|---:|---:|---:|
| `JCC-2026-27` | 1 | 1,330.00 | 185.0 | 2,460.50 |
| `JCC-2026-27` | 4 | 2,750.00 | 185.0 | 5,087.50 |
| `JCC-2026-27` | 8 | 4,643.33 | 185.0 | 8,590.17 |

The 2026 HHS guideline is $15,960 for one person and $33,000 for a family of four per year; monthly figures and 185% amounts are computed ([ASPE 2026 Poverty Guidelines](https://aspe.hhs.gov/sites/default/files/documents/b1bfa16b20ae9b89d525bc35de7c1643/detailed-guidelines-2026.pdf)). Draft may replace `entry_pct_fpl` with a documented Juniper County entry level at or above 185%; it must not present the seed as the county’s legal maximum.

The 8 CCR 1403-1-3.111(H)(2) table effective 10/1/2024 gives the rule’s structure: for a household of four, 100% FPG was $2,600.00 per month and 85% SMI was $9,215.70 per month. Those are not 2026-27 values.

### Status vocabularies

| vocabulary | values |
|---|---|
| `referral_status` | `ACTIVE`, `WITHDRAWN` |
| `enrollment_status` | `ENROLLED`, `WAITLISTED`, `DECLINED` |

### Not needed in this member

`CENTER-LICENSED`, `CCDF-CO-2026`, `CACFP-CO-2026`, meal-type codes, claim statuses, claim types, and remittance reason codes are outside the network’s read/produce scope. The center and licensing office read license type; the center and subsidy office read the rate schedule; the center and nutrition sponsor read the food program and meal types. Adding those catalogs or fields to this console would silently expand the shared scope.

## 7. Response Examples

No public API or vendor response shape was verified. The only canonical wire shapes are the supplied shared examples for `export_enrollment_referral` and `import_enrollment_confirmation`; use those keys, types, nullability, and `payload_path: []` exactly, and do not copy their future illustrative IDs into opening fixtures.

The referral payload’s consequential types are: `referral_id` string; `referral_version` integer; `family_id`, `child_id`, and `provider_site_id` strings; `authorized_start_date` and `authorized_end_date` `YYYY-MM-DD`; `care_level` enum; `authorized_hours_per_week` JSON number in 0.25-hour increments; `subsidy_eligible` boolean; `referral_status` enum; `issued_at` ISO 8601 UTC string. None of these fields is nullable in the exported wire; `issued_at` is absent only on the local unsent draft.

The confirmation payload’s types are: `referral_id` string; `referral_version` integer; `provider_site_id` and `child_id` strings; `enrollment_status` enum; `enrollment_date` `YYYY-MM-DD`; `confirmed_at` ISO 8601 UTC string. None is nullable.

Do not add local `screening_id`, `receipt_id`, `received_at`, `license_id`, `enrollment_id`, `claim_id`, or `reason_code` to these wires. Local list, get, pagination, and error JSON are Draft choices. An exact duplicate import must return a native error with no write; a successful no-op acknowledgment is not a refusal. The illustrative `REF-2026-0043` and `CHD-2026-3346` values are future cases, not opening records; the opening world contains only unsent `REF-2026-0042` v1 and no inbound confirmation.