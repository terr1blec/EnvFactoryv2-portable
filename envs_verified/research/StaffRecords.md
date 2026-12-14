1. **Direction**
StaffRecords — the Cedar Bench Kitchen HR/onboarding operator's employee-record desk for HiringOffice in Boise, Idaho: it is the only downstream consumer of PlacementDesk's released placement, turning an active release into one employee record with dated orientation and pre-start checks, and cancelling that onboarding (never deleting it) when the placement is withdrawn.

2. **Overview**
One signed-in employer HR/onboarding operator works a small set of connected workflows: (a) receive and acknowledge a versioned placement release from PlacementDesk for the evening line-cook placement `PLC-903`, open employee record `EMP-4416` with the placement's own start date, USD 22.50/hour evening-shift terms and food-handler pre-start condition, and schedule first-day orientation plus the pre-start verification tasks; (b) verify the employment-eligibility, tax-withholding and food-handler evidence against fixed due-date rules, record first-day attendance, and expose an `onboarding_started`/`started`/`cancelled` readback keyed by placement reference; (c) when PlacementDesk issues a withdrawal notice (the alternate path: candidate changes preferences on 2026-07-30 and the evening offer is withdrawn before the 2026-08-17 start), cancel the employee record and every open onboarding task while keeping the record, its tasks and the withdrawal evidence inspectable.

**Scope and exclusions (stated once):** StaffRecords owns the employee record, its onboarding tasks, its document/verification checks and its onboarding status. It does **not** own offer terms (pay rate, pay unit, currency, shift, start date, pre-start conditions), screening, panel decisions, placement or start confirmation — those are read from the release and never edited here. No payroll calculation, time capture, benefits enrolment, tax filing or I-9 retention destruction is modelled.

**Source status / API limitation:** there is no public vendor API specification for this desk; the responsibility comes from the supplied HiringOffice brief. Real-world grounding is therefore regulatory and documentary rather than a product contract: USCIS Form I-9 instructions (M-274) for employment-eligibility verification timing, IRS Form W-4 and the Idaho State Tax Commission Form W-4 for withholding elections, the FLSA overtime rule for why an hourly rate and unit are recorded at all, and the FDA-model Idaho Food Code / Central District Health food-handler card practice for the pre-start certification. No web access was available in this run, so those are cited from documentation knowledge, not linked; anything below about the desk's own records, status catalogs, IDs and JSON is a simulation adaptation and is marked as such.

3. **Entities**

**PlacementReleaseReceipt** — the operator's own copy of PlacementDesk's versioned handoff; the only legitimate arrival path for a case (an explicit business read, not automatic integration). Keyed by `release_reference` plus `placement_reference`; never merged into a shared database or a shared ID.
- From the peer contract (fixed, do not redesign): `release_reference`, `placement_reference`, `version`, `released_at`, `supersedes_release_reference`, `change_reason`, `candidate_reference`, `employer_name`, `start_date`, `pay_rate`, `pay_unit`, `currency`, `shift`, `pre_start_conditions` (list of PlacementDesk-owned codes), `status`, `acknowledged_by_staff_records`.
- Local additions: `received_at`, `local_status` (received / acknowledged / superseded / withdrawn), `current_version`, `employee_reference` once opened, `unmapped_condition_codes`.
- Consequential gap to note for Draft: the release carries `employer_name` but **no** employer reference, job title, candidate name, phone or email. StaffRecords must therefore key everything on `placement_reference` / `candidate_reference`, and must not require a job title or contact details from the release. If a position label is wanted on the employee record it is an HR-entered local attribute sourced from the new hire's own paperwork (see DocumentCheck), not a peer field.

**WithdrawalNoticeReceipt** — the operator's copy of PlacementDesk's notice that an offer/placement no longer stands. Peer fields: `withdrawal_reference`, `placement_reference`, `offer_reference`, `application_reference`, `reason_code`, `withdrawn_by`, `withdrawn_on`, `effective_on`, `noticed_at`, `evidence_notice_reference`. Local: `received_at`, `action_taken`, `cancelled_task_references`, `conflict_flag`.

**EmployeeRecord** — the HR record of one hire, created only from a current, active release; the object PlacementDesk reads back as `employee_reference` + `onboarding_status`.
- Placement-owned (copied, immutable here): `placement_reference`, `current_release_reference`, `release_version`, `candidate_reference`, `employer_name`, `start_date` (date, America/Boise), `pay_rate` (decimal USD/hour, e.g. 22.50), `pay_unit` (`hour`), `currency` (`USD`), `shift` (e.g. `15:00-23:00` evening), `pre_start_conditions`.
- HR-owned: `employee_reference` (local allocation, e.g. `EMP-4416`), `legal_name`, `preferred_name`, `contact_email`, `contact_phone`, `emergency_contact`, `hr_owner`, `created_at`.
- Lifecycle: `onboarding_status` (closed catalog below), `status_changed_at`, `first_day` (attendance record), `cancellation` (`reason_code`, `note`, `effective_on`, `withdrawal_reference`, `cancelled_at`), `completion` (all-required-checks-met timestamp).

**OnboardingTask** — a dated, cancellable obligation on the employee record. `task_reference`, `employee_reference`, `task_code` (closed catalog), `title`, `owner_type` (`hr_operator` / `new_hire` / `external_verifier`), `due_date` (date) or `scheduled_at` (local datetime + UTC instant), `due_rule` (which catalog rule produced it), `location_detail`, `status` (`open` / `completed` / `cancelled`), `completion` (`completed_at`, `evidence_check_reference`, `note`), `cancellation` (`reason_code`, `note`, `cancelled_at`), `corrections` (append-only list of prior values with reason), `derived_from_release_version`.

**DocumentCheck** — verification evidence for one pre-start or first-day requirement. `check_reference`, `employee_reference`, `task_reference`, `document_code` (closed catalog), `document_reference` (e.g. food-handler card number, I-9 document title), `issued_on`, `expires_on` (nullable), `result` (`verified` / `rejected` / `expired` / `not_presented`), `checked_at`, `checked_by`, `note`. A `verified` result is the only thing that can complete the matching task; a card whose `expires_on` is on or before `start_date` is `expired`, not `verified` (local rule).

**OnboardingEvent** — append-only trail (`event_reference`, `employee_reference`, `placement_reference`, `event_type`, `at`, `local_time`, `actor`, `reason`, `changed_fields`, `peer_reference`) so a correction, reschedule, cancellation or supersession is reconstructable and nothing is overwritten.

4. **Tools** (capabilities; names, signatures and envelopes are Draft's choice)

*Discovery and readback*
- **get_reference_data** — return the closed catalogs (onboarding statuses, task codes with due-date rules, document codes, cancellation/refusal reason codes, owner types) so no write guesses a value.
- **list_placement_releases** — find received releases by `placement_reference`, `candidate_reference`, `employer_name`, local status, acknowledgement state, `start_date` window, `released_from`/`released_to`; the operator's way to locate `PLC-903` before opening a record.
- **get_placement_release** — read one handoff in full: every version, `supersedes_release_reference`, the current version, withdrawal notices and the employee record it produced. This is how the operator confirms a release is the *current* one before acting.
- **get_employee_record** — read the record with its reflected placement terms, all tasks (open, completed, cancelled), document checks, corrections and onboarding status.
- **list_employee_records** — find records by employer name, onboarding status, start-date window, `candidate_reference` or `placement_reference`.
- **get_onboarding_status** — the peer-facing readback keyed by `placement_reference`: `employee_reference`, `onboarding_status`, `status_changed_at`, `open_task_count`, `cancelled_reason`. This is exactly the fact PlacementDesk's employee-record readback consumes; it must be answerable before a record exists (returns "no employee record").
- **list_onboarding_events** — the append-only trail for a record or placement, filtered by event type and date window.

*Core lifecycle writes*
- **record_placement_release** — record a release received from PlacementDesk (the explicit business read). Stores the peer fields verbatim, allocates a local receipt, and refuses a `release_reference` already recorded or a `version` older than the one already held for that placement (versions are ordered by PlacementDesk's own `version`, never inferred from timestamps).
- **record_superseding_release** — record a later release version for a placement already received (start-date change = a new notice, not a silent edit). Requires `supersedes_release_reference`; updates the reflected start date and reschedules only date-derived, still-open tasks; preserves completed evidence; refused when the record is already cancelled.
- **record_withdrawal_notice** — record PlacementDesk's withdrawal notice and, when an employee record exists and the hire has not started, cancel the record and all open tasks with the notice's reason; when no record exists, mark the release withdrawn so no record can later be created.
- **create_employee_record** — open the employee record from a received, current, active, un-withdrawn release: copy the placement-owned terms, capture HR identity fields, generate the default onboarding plan from the pre-start conditions and the start date. Refused when the release is superseded, `status` is not active, a withdrawal notice is recorded, or a record already exists for that placement.
- **correct_employee_record** — correct HR-owned fields only (legal/preferred name, contact details, emergency contact, HR owner) with a mandatory reason. Refuses any attempt to change `pay_rate`, `pay_unit`, `currency`, `shift`, `start_date`, `employer_name` or the pre-start conditions and points the operator to PlacementDesk, which owns them.
- **schedule_onboarding_task** — add a task from the task catalog (or from an unmapped pre-start condition code) with its due date derived by the catalog rule or an explicit `due_date`/`scheduled_at`, owner type and location; due dates are validated against `start_date` and the America/Boise calendar.
- **correct_onboarding_task** — fix a mis-keyed due date, scheduled time, owner or location on a still-open task with a reason, appending the prior value to `corrections`.
- **complete_onboarding_task** — close a task against recorded evidence (a `verified` document check where the task requires one, or an explicit note where it does not); refused when the task is cancelled, the record is cancelled, or the required check is missing/rejected/expired.
- **cancel_onboarding_task** — cancel an open task with a coded reason (e.g. not applicable to this hire), keeping it readable.
- **record_document_check** — record one verification attempt with document code, reference, issue/expiry dates and result; supplies the evidence `complete_onboarding_task` consumes and the source of the new hire's legal name for the employee record.
- **record_first_day_attendance** — record whether the hire reported on `start_date` (reported / no-show / deferred) with the local time; `reported` moves `onboarding_status` to `started` and gives the evidence PlacementDesk/RequisitionDesk use for start confirmation; `no-show` cancels the remaining onboarding with a coded reason.

Omitted deliberately: payroll, time-keeping, benefits, tax filing, retention destruction, and any getter that only re-serves a field already on `get_employee_record`.

5. **State & Rules**

**Creation gate.** An employee record may be created only from a release that StaffRecords has itself recorded, that is the placement's current version, whose peer `status` is active, and for which no withdrawal notice has been received. The brief's rule ("StaffRecords creates an employee record only from an active placement") is the authority; a superseded release version, a voided placement or an un-received placement reference must be refused, not reconstructed from memory. No employee record, placement release or task exists at `2026-07-20T14:00:00+00:00`; the first release can only arrive after the offer is accepted and the placement released.

**Terms are not HR's to change.** `pay_rate`, `pay_unit`, `currency`, `shift`, `start_date`, `employer_name` and `pre_start_conditions` are mirrored from the current release. A changed start date or rate arrives as a new release version; HR records it and re-derives affected task dates rather than editing the record. HR correcting the record's own identity/contact fields is allowed; HR editing a mirrored term is refused.

**Onboarding status catalog (local, proposed).** `onboarding_started` → set when the record is opened and the plan scheduled (this is the label the recruiter must see on `PLC-903`). `started` → set when first-day attendance is recorded as reported. `cancelled` → set by a pre-start withdrawal notice, a no-show, or an HR cancellation with a coded reason. Records are never deleted and never silently revert from `cancelled`.

**Due-date rules (America/Boise local dates).**
- Orientation: scheduled on `start_date`, before the shift start (for the modelled case, on 2026-08-17 ahead of the 15:00 evening start); owner `hr_operator`.
- Food-handler verification (the offer's pre-start condition): due on or before `start_date`; must be `verified` before the record can be marked checks-complete; a card expiring on or before `start_date` is `expired`.
- Form I-9 Section 1 (employee): due on `start_date` — the employee's first day of work for pay (USCIS Form I-9 instructions, M-274).
- Form I-9 Section 2 (employer examination): due within **3 business days** of the first day of work for pay — for a 2026-08-17 Monday start, through Thursday 2026-08-20 (USCIS M-274). Whether remote examination under the DHS alternative procedure applies depends on E-Verify participation; this desk does not model that choice — unresolved, left to Draft.
- Federal Form W-4 and Idaho Form W-4: due by `start_date` (IRS Form W-4; Idaho State Tax Commission Form W-4). The desk stores receipt/verification only; it performs no withholding calculation.
- Pay rate and unit are recorded because the hire is hourly and non-exempt under the FLSA (overtime above 40 hours at 1.5× the regular rate); StaffRecords does not compute pay.

**Pre-start condition mapping.** `pre_start_conditions` codes are PlacementDesk-owned values. Recognised codes map to catalog tasks; an unrecognised code is preserved verbatim as `unmapped_condition_codes`, surfaced as an explicit open task with no invented due-date rule, and blocks "checks complete" until the operator resolves it. For `PLC-903` the single condition is the food-handler card.

**Withdrawal and cancellation.** A withdrawal notice dated before the recorded first day cancels the employee record and every open task, retains completed tasks and their evidence, stores `withdrawal_reference`/`reason_code`/`effective_on`, and makes `get_onboarding_status` return `cancelled` with the reason — the exact fact PlacementDesk mirrors and the recruiter observes. A withdrawal notice received *after* first-day attendance has been recorded as reported is recorded but must not un-start the record; the case is flagged as a conflict for PlacementDesk to resolve (simulator choice, since the brief only specifies the pre-start case).

**Corrections and mistaken references.** Mis-keyed candidate or placement references are handled by refusing the record and voiding the local receipt with a reason, then recording the correct release; a release keyed to the wrong placement is never re-labelled in place. Mis-keyed task dates, times and owners are corrected with a reason and the prior value retained. Completed checks are superseded by a new `DocumentCheck` rather than edited; a rejected check can be replaced by a later verified one. Unscheduled drafts (a received release with no record yet) are legitimate and produce no employee record until `create_employee_record` is called.

**Clock and identity discipline.** Every local time is America/Boise (MDT, UTC−6 on the shared date); store both the instant and the local rendering. Order release versions by PlacementDesk's `version`, not by `released_at`. Never invent clock skew or a tolerance to process an early or late notice: a notice whose `noticed_at` is after the shared current time is rejected as future-dated.

6. **Reference Data**

Lookup catalogs needed by the workflows (representative entries, closed):

*Task catalog (task_code → title, owner_type, due rule)* — 7 entries:
| task_code | owner_type | due rule |
|---|---|---|
| `ORIENTATION` | hr_operator | on `start_date`, before shift start |
| `FOOD_HANDLER_VERIFY` | hr_operator | on or before `start_date`; requires verified DocumentCheck |
| `I9_SECTION1` | new_hire | on `start_date` |
| `I9_SECTION2` | hr_operator | within 3 business days of `start_date` |
| `W4_FEDERAL` | new_hire | on or before `start_date` |
| `W4_IDAHO` | new_hire | on or before `start_date` |
| `EMERGENCY_CONTACT` | new_hire | on or before `start_date` |

*Document codes* — `form_i9`, `form_w4_federal`, `form_w4_idaho`, `food_handler_card`, `photo_id`. Only `food_handler_card` carries a mandatory `expires_on` in the modelled case.

*Onboarding statuses* — `onboarding_started`, `started`, `cancelled`.

*Cancellation / refusal reason codes* — `offer_withdrawn`, `placement_voided`, `no_show`, `start_deferred`, `condition_not_applicable`, `duplicate_record`, `mis_keyed_placement`, `mis_keyed_candidate`, `future_dated_notice`.

*Prerequisite data at opening:* none of these records exist yet. The only prerequisites the operator needs are the peer facts carried by the release (placement `PLC-903`, candidate reference, employer `Cedar Bench Kitchen`, `start_date` 2026-08-17, USD 22.50/hour, shift 15:00–23:00, condition "food-handler card") — supplied through `record_placement_release`, not seeded as an employee record. Mutable peer records (releases, withdrawal notices) arrive only by the explicit record tools; the catalogs above are static lookup codes and are not an eligibility catalog for any candidate.

7. **Response Examples**

No verified vendor response shape exists for this desk, so none is reproduced: the supplier of facts is the HiringOffice brief, not a product API, and inventing an "official" envelope would misrepresent it. The peer payload that matters is PlacementDesk's release (`release_reference`, `placement_reference`, `version`, `released_at`, `supersedes_release_reference`, `change_reason`, `candidate_reference`, `employer_name`, `start_date`, `pay_rate`, `pay_unit`, `currency`, `shift`, `pre_start_conditions`, `status`, `acknowledged_by_staff_records`) and its withdrawal notice; refer to that contract once rather than restating it. StaffRecords' own record, list, task, pagination and error JSON — including what `get_onboarding_status` returns for `onboarding_started` versus `cancelled` — is left to Draft, which must keep `employee_reference`, `onboarding_status` and `cancelled_reason` addressable by `placement_reference` because that is the only readback PlacementDesk and RequisitionDesk consume.

**Open items for Draft:** (1) the position/job-title field is absent from the release — decide whether the employee record carries one and where it comes from; (2) whether the I-9 alternative remote examination applies (E-Verify dependent) is out of scope; (3) post-start withdrawal handling is a simulator choice flagged above; (4) the exact food-handler requirement authority (Idaho Food Code as administered by Central District Health for Ada County) is business practice rather than a fetched citation and should not be presented as a vendor or federal rule.