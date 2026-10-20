# Patent Prosecution Desk

## 1. Direction
A US patent-prosecution docketing and post-grant maintenance desk for a single IP practice, reproducing the USPTO patentpro / PAIR application model and the statutory clocks under 35 U.S.C. and 37 CFR Part 1. It fills the single-largest *counterpart* gap in the catalogue: the `ip` domain contains only trademark prosecution, but the USPTO runs two parallel prosecution tracks, and patent practice is the natural, much-deeper twin (provisional↔nonprovisional, continuing-application chains, RCE, PTAB appeals, and maintenance fees).

## 2. Overview
The desk is a prosecution practice's system of record over one client's patent applications. The **Application** is the root aggregate in a *priority chain* (provisional → nonprovisional, and nonprovisional → continuation/divisional/CIP), each with its own **PriorityClaim** to an ancestor. Inbound **OfficeActions** open statutory response clocks (default 3 months, extendable to 6). The practice answers them, files continuations or **RCE**, and, on final rejection, may open an **AppealProceeding** before the PTAB (notice of appeal, appeal brief, examiner's answer, reply brief). On a Notice of Allowance the issue fee is paid within 3 months and the application issues to a patent, which then carries **MaintenanceObligations** due at 3.5/7.5/11.5 years. Every transmission is an append-only **FilingRecord**; every examiner/board document is a **FileWrapperEvent**. A derived **Deadline** inventory (computed against `PracticeProfile.today`) drives each state advance.

Primary sources relied on (documentation referenced by name, not link): the USPTO patentpro / Open Data Portal API reference and sample JSON, the PAIR/TSDR case-status document codes, MPEP Chapters 700 (examination of applications), 1200 (appeal), 2500 (maintenance fees), 2100 (patentability), 35 U.S.C. §§ 111, 119, 120, 121, 132, 133, 134, 41, and 37 CFR Part 1 (in particular §§ 1.53, 1.114, 1.121, 1.134, 1.136, 1.311, 1.550, 1.19, and the fee schedule).

## 3. Entities

### PracticeProfile
The seed identity and temporal anchor; every deadline, fee tier and status bucket derives from it.
- `practice_id` (str) — firm handle.
- `firm_name` (str).
- `customer_number` (str) — USPTO Customer Number used on every filing.
- `correspondence_address` (str).
- `docketing_email` (str).
- `attorneys_of_record` (list[{name, registration_number}]).
- `entity_size_default` (enum: LARGE|SMALL|MICRO) — default fee tier for new applications.
- `fee_schedule` (map) — loaded USPTO fee schedule keyed by fee code + entity size.
- `policy_windows` (map) — the statutory/administrative windows this desk enforces (see State & Rules).
- `today` (date) — simulated current date driving all derivations.

### Application
Root aggregate: one provisional/nonprovisional/design/plant/national-stage/reissue application and the unit every claim, priority, office action, appeal, and maintenance obligation hangs off (per patentpro API "application" object and PAIR case-status model).
- `application_id` (str) — internal id.
- `application_number` (str) — 8-digit patentpro-style number, e.g. `17234567`.
- `application_number_text` (str) — display form `17/234,567`.
- `confirmation_number` (str).
- `application_type` (enum, see Reference Data).
- `internal_docket_number` (str) — practice docket no.
- `filing_date` (date).
- `title_of_invention` (str).
- `first_named_inventor` (map {name, residence_country_code}).
- `inventor_list` (list[str]).
- `applicants_owners` (list[map {name, type(customer|assignee|applicant), country}]).
- `entity_size_status` (enum: LARGE|SMALL|MICRO) — fee tier, changeable.
- `foreign_filing_license` (map {required, status}) — 35 U.S.C. § 184.
- `prosecution_status` (enum: PENDING|ALLOWED|ABANDONED|PATENTED|EXPIRED) — derived from status code.
- `status_code` (str) — Patent Center status code.
- `status_description` (str) — e.g. "DOCKETED NEW CASE - READY FOR EXAMINATION".
- `status_date` (date).
- `earliest_priority_date` (date, derived) — foundation of § 102/103 reference dates.
- `parent_applications` (list[str]) — ancestor application ids.
- `child_applications` (list[str]) — descendant application ids.
- `publication_date` (date?, Gatekeeper/Red Book).
- `publication_number` (str?).
- `allowance_notice_date` (date?).
- `issue_fee_due` (date?) — 3 months after allowance notice (§ 1.311).
- `patent_number` (str?) — set at issuance.
- `issue_date` (date?).
- `patent_term_adjustment_days` (int?) — § 154(b) PTA, displayed but not auto-computed.
- `deemed_expiration_date` (date?) — derived 20 years from earliest effective filing date + PTA.
- `created_at`, `updated_at` (datetime).

### ClaimSet
The claims as amended, and the fee-relevant counts (per 37 CFR 1.16 and excess-claim fee rules).
- `claim_set_id` (str).
- `application_id` (str).
- `version` (int) — incremented on each amendment.
- `total_claims` (int) — drives excess-claim fees (>20).
- `independent_claims` (int) — drives excess-independent fees (>3).
- `status` (enum: AS_FILED|AMENDED|CANCELLED).
- `amended_at` (date?).

### PriorityClaim
A claim of benefit/priority to an earlier application (35 U.S.C. §§ 119, 120, 365; 37 CFR 1.53/1.55/1.78).
- `priority_claim_id` (str).
- `application_id` (str).
- `claim_type` (enum: FOREIGN_119, DOMESTIC_120, PCT_NATIONAL_365).
- `relation` (enum: nonprovisional_of_provisional, continuation, divisional, continuation_in_part, national_stage).
- `priority_application_number` (str).
- `priority_filing_date` (date).
- `certified_copy_required` (bool).
- `status` (enum: RECORDED|VERIFIED|LAPSED).
- `lapsed_reason` (str?).

### OfficeAction
An inbound examiner document that opens a response clock (per PAIR document codes, e.g. `CTNF`, `CTFR`).
- `office_action_id` (str).
- `application_id` (str).
- `document_code` (str) — e.g. `CTNF` (non-final), `CTFR` (final), `NTCAL` (allowance), `NTC.NONCOMPLIANT`, `REQ.RESTRICTION` (restriction).
- `action_type` (enum, see Reference Data).
- `mail_date` (date) — day 0 of the response window.
- `default_response_window_months` (int) — usually 3 (§ 1.134).
- `response_due_date` (date) — mail_date + window.
- `extended_due_date` (date?) — cap at mail_date + 6 (§ 1.136(a)).
- `extension_months_used` (int, default 0).
- `examiner` (str).
- `rejections` (list[map {ground, cited_references}]) — 35 U.S.C. §§ 102/103/112 citations.
- `restriction_requirement` (map? {groups, election_due_date}).
- `response_filed_id` (str?) — link to the FilingRecord that discharges it.
- `response_received_date` (date?).
- `status` (enum: OPEN|EXTENDED|RESPONDED|STALE).

### FilingRecord
The outbound ledger: every transmission the practice sends to USPTO/the Board (response, RCE, continuation, appeal, issue fee, amendment). Analogue of the trademark FilingRecord.
- `filing_id` (str).
- `application_id` (str).
- `filing_type` (enum, see Reference Data).
- `submission_method` (enum: PATENT_CENTER, EFS_WEB, PAPER).
- `filed_date` (date).
- `fee_codes` (list[str]) — fee schedule codes.
- `fee_total` (map {amount, currency}) — computed from entity size.
- `document_codes` (list[str]) — documents transmitted.
- `amended_claim_status` (ClaimSet snapshot?).
- `references_to_ids` (list[str]) — IDS citations.
- `received_by_uspto` (bool).
- `status` (enum: CREATED|TRANSMITTED|RECEIVED|REJECTED).
- `rejection_errors` (str?).

### AppealProceeding
The PTAB appeal state machine opened after a final rejection (MPEP Ch. 1200; 35 U.S.C. § 134; 37 CFR 1.191, 1.192).
- `appeal_id` (str).
- `application_id` (str).
- `proceeding_number` (str) — PTAB docket.
- `status` (enum, see State & Rules).
- `notice_of_appeal_date` (date) — due within 3 mo of final rejection.
- `appeal_brief_due_date` (date) — 2 mo after appeal docketing.
- `appeal_brief_filed_date` (date?).
- `examiner_answer_date` (date?).
- `reply_brief_due_date` (date) — 2 mo after examiner's answer.
- `reply_brief_filed_date` (date?).
- `board_decision_date` (date?).
- `board_decision` (enum? ALLOWED|AFFIRMED|AFFIRMED_IN_PART|REVERSED|NEW_GROUND) — displayed.

### MaintenanceObligation
Post-grant fee due at 3.5/7.5/11.5 years from issue, with a 6-month grace and surcharge (35 U.S.C. § 41(b); MPEP Ch. 2500).
- `maintenance_id` (str).
- `patent_number` (str).
- `application_id` (str).
- `stage` (enum: FEE_1|FEE_2|FEE_3) — 3.5/7.5/11.5-yr.
- `fee_due_date` (date) — issue + 3.5/7.5/11.5 years.
- `fee_window_opens` (date) — fee_due_date − 6 months.
- `grace_period_end` (date) — fee_due_date + 6 months.
- `base_fee` (map) — entity-size fee.
- `grace_surcharge` (map) — applies on late payment.
- `payment_date` (date?).
- `surrogate_filing` (bool) — whether a surrogate/agent paid on the owner's behalf.
- `status` (enum: OPEN|PAID|LATE_PAID|EXPIRED).

### AssignmentRecord
Recorded ownership transfer in the chain of title (PATENT ASSIGNMENT search / assignment center model).
- `assignment_id` (str).
- `reel_frame` (str) — e.g. `12345-0678`.
- `conveyance_type` (enum, see Reference Data).
- `execution_date` (date).
- `recorded_date` (date).
- `assignors` (list[str]), `assignees` (list[str]).
- `property_numbers` (list[str]) — application or patent numbers covered.
- `status` (enum: RECORDED|PENDING|REJECTED).

### FileWrapperEvent
Append-only prosecution-history projection (PAIR/TSDR document feed shape) proving a filing or examiner action landed.
- `event_id` (str).
- `application_id` (str).
- `event_date` (date).
- `document_code` (str), `document_description` (str).
- `category` (str) — e.g. "Office Actions", "Correspondence", "Preliminary Classifications".
- `source` (str) — e.g. "EXAMINER", "APPLICANT", "BOARD".
- `filing_id` (str?) — the outbound record that produced it.

### Deadline
Derived (never stored) dated-obligation inventory row computed against `PracticeProfile.today`.
- `deadline_id`, `application_id`.
- `category` (enum: priority, office_action_response, issue_fee, appeal_notice, appeal_brief, reply_brief, maintenance_fee, RCE_window, continuation_window).
- `obligation` (str), `regulation` (str).
- `basis_date` (date), `due_date` (date).
- `grace_end_date` (date?), `days_remaining` (int), `status` (future|due_soon|overdue), `consequence` (str).

### ReferenceTable
Shipped controlled vocabularies and the fee schedule used to validate inputs and derive compliance.
- `table`, `code`, `description`, `attributes`, `is_terminal` fields.

## 4. Tools
Each tool serves a core lifecycle; discovery reads return the ids needed downstream. Representative excluded source endpoints (redundant/peripheral vs. the core prosecutorial workflows): per-document binary retrieval, PTAB decision transcripts, customer-number contact editing, bulk global docket feeds, and USPTO admin/configuration endpoints.

- **get_practice_profile** — UC-all precondition. Returns the seed, `policy_windows`, `fee_schedule`, and the simulated `today` that every clock reads.
- **get_reference_data** (`table`, `query`, `limit`) — Ships application types, office-action types with doc codes/windows, appeal codes, continuing relations, conveyance types, submission methods, Patent-Center statuses, and the fee schedule to validate inputs.
- **list_applications** (`status`, `application_type`, `docket_number_contains`, `due_before`, `overdue_only`, `page_size`, `page_token`) — The dated docket queue; discovers `application_id`.
- **get_application** (`application_id`) — Full aggregate: claims, priority chain (parent/child), open office actions, appeal, maintenance, and derived deadlines, with nested ids for every step tool.
- **create_application** (`application_type`, `title_of_invention`, `internal_docket_number`, `filing_date`, `first_named_inventor`, `inventor_list`, `applicants_owners`, `entity_size_status`, `initial_claim_set`, `foreign_filing_license_required`, `parent_application_id`?, `relation`?) — UC-A opener: dockets the application and allocates `application_number`. If a `parent_application_id` is given with a valid relation while the parent is pending, it also writes the PriorityClaim.
- **claim_priority** (`application_id`, `claim_type`, `relation`, `priority_application_number`, `priority_filing_date`, `certified_copy_required`) — UC-A: records a § 119/§ 120/§ 365 benefit claim; sets the derived `earliest_priority_date`.
- **record_office_action** (`application_id`, `document_code`, `action_type`, `mail_date`, `examiner`, `rejections`, `restriction_requirement`, `default_response_window_months`) — UC-B inbound: dockets the examiner letter, sets status, opens the response clock (default 3 months, cap 6).
- **list_office_actions** (`application_id`, `status`, `awaiting_response_only`) — UC-B discovery of `office_action_id`.
- **file_office_action_response** (`office_action_id`, `filed_date`, `submission_method`, `amended_claim_set`?, `references_to_ids`, `fee_codes`) — UC-B core advance: transmits the response, updates the claim set, discharges the clock, appends the FilingRecord + FileWrapperEvent.
- **extend_response_period** (`office_action_id`, `requested_date`, `extension_fee`) — UC-B recovery: grants per-month extensions under § 1.136(a) up to the 6-month cap, charging the escalating extension fee.
- **file_continuation** (`parent_application_id`, `kind` (continuation|divisional|continuation_in_part), `title_of_invention`, `filing_date`, ...) — UC-C: opens a child nonprovisional while the parent is pending, building the priority chain (enforces CIP new-matter rule and divisional-restriction rule).
- **file_rce** (`application_id`, `filed_date`, `submission`, `fee_codes`, `amended_claim_set`?) — UC-C: Request for Continued Examination under § 1.114 removes the application from final/abandonment-pending state and reopens prosecution within the 6-month window.
- **docket_allowance** (`application_id`, `notice_date`, `issue_fee`) — UC-D: records the Notice of Allowance (`NTCAL`), sets status ALLOWED, opens the 3-month issue-fee clock.
- **pay_issue_fee** (`application_id`, `filed_date`, `fee_total`, `submission_method`) — UC-D: pays the issue fee within 3 months, discharging the clock.
- **record_issuance** (`application_id`, `patent_number`, `issue_date`, `patent_term_adjustment_days`) — UC-D→F bridge: issues the patent, opens the three MaintenanceObligations and derives the term.
- **file_notice_of_appeal** (`application_id`, `filed_date`, `fee_total`) — UC-E: files the Notice of Appeal within 3 months (extendable to 6) of a final rejection; opens AppealProceeding and the 2-month brief clock.
- **file_appeal_brief** (`appeal_id`, `filed_date`, `arguments`, `fee_total`) — UC-E: files the brief within 2 months of docketing; records boxed grounds.
- **record_examiner_answer** (`appeal_id`, `answer_date`, `new_grounds` bool) — UC-E inbound: the examiner's answer; opens the 2-month reply-brief clock (or a new-grounds remand).
- **file_reply_brief** (`appeal_id`, `filed_date`, `arguments`) — UC-E: files the reply brief within 2 months, leaving the matter with the Board.
- **abandon_application** (`application_id`, `abandonment_date`, `reason` (express|failure_to_respond), `express_filing` bool) — Terminal/recovery: abandons pending prosecution, cancels open clocks, closes the chain to further continuations.
- **record_assignment** (`application_id`, `conveyance_type`, `execution_date`, `assignors`, `assignees`, `property_numbers`) — UC-F ownership: records a conveyance, allocates a reel/frame, updates `applicants_owners`.
- **list_maintenance_obligations** (`patent_number`, `status`, `due_before`) — UC-F discovery of `maintenance_id`.
- **pay_maintenance_fee** (`maintenance_id`, `payment_date`, `fee_total`, `grace_surcharge_paid` bool, `surrogate_filing` bool) — UC-F: pays within the window/grace, flagging late-payment surcharge.
- **list_deadlines** (`application_id`, `category`, `horizon_days`, `include_overdue`) — The derived obligation inventory across every clock, prioritized.
- **check_compliance** (`application_id`, `horizon_days`) — Audit gate: sweeps all clocks, checks pendency-consistency of the priority chain, entity-size fee correctness, and returns each violation with its regulation.

## 5. State & Rules
**Application lifecycle.** DRAFT→(pending)→ALLOWED→PATENTED; PENDING may go ABANDONED (express or failure-to-respond); ALLOWED reverts to PENDING only via RCE before issue; PATENTED leads to EXPIRED on maintenance non-payment or term end. A nonprovisional must be filed within 12 months to claim a provisional's priority (35 U.S.C. § 119(e)); otherwise the provisional lapses at 12 months. A provisional is never examined (35 U.S.C. § 111(b)(5)). Case-status descriptions follow Patent Center/PAIR codes.

**Office-action response clock (UC-B).** Default response due 3 months from mail date (37 CFR 1.134). It may be extended monthly up to a hard 6-month cap (37 CFR 1.136(a)) with an escalating extension fee. Failure to respond → abandonment. A response must clear the `extended_due_date` or the office action goes STALE and the matter is at risk.

**Continuing practice (UC-C).** A continuation/divisional/CIP (§ 120) may be filed only while the parent is pending (not abandoned). A CIP adds new matter and dates its priority accordingly; a divisional requires a prior restriction requirement (§ 121). An RCE (§ 1.114) must be filed within the 6-month response window of a final rejection and requires a submission meeting § 1.114 burdens; it forestalls abandonment.

**Allowance & issue (UC-D).** Issue fee due within 3 months of the Notice of Allowance (§ 1.311); non-payment abandons. Issuance creates the three MaintenanceObligations.

**PTAB appeal (UC-E).** Notice of Appeal within 3 months of final rejection (extendable 3, § 1.134/1.191). Appeal brief within 2 months of the Board docketing the appeal (§ 1.192). Examiner's Answer arrives inbound; reply brief within 2 months (extendable 2, § 1.192). New grounds in the answer trigger a remand-to-examiner branch.

**Maintenance fees (UC-F).** Due at 3.5/7.5/11.5 years from issue (35 U.S.C. § 41(b)). Window opens 6 months before the due date; payment in the following 6 months carries a surcharge; after 12 months the patent expires. Entity size (LARGE/SMALL/MICRO, multipliers 1.0/0.5/0.25) is read at payment time and locks the fee.

**Cross-entity rules.** The priority chain must stay pending for continuity; a child cannot outlive an abandoned parent (§ 120 persists benefit claims but the child proceeds on its own pendency). `entity_size_status` must stay consistent across the chain for fee correctness. A patent can carry maintenance obligations only after `record_issuance`. An appeal can open only from a final rejection or § 1.191 grounds. Recorded assignment becomes the owner of record for fee notice.

**Temporal rules.** Every `due_date`, `days_remaining`, and status bucket is derived on demand against `PracticeProfile.today`; `list_deadlines`/`check_compliance` recompute all clocks, so no deadline is ever stored.

## 6. Reference Data
Ship these tables (10–20 realistic rows each where applicable):

- **application_types**: `utility` (nonprovisional, examined), `provisional` (not examined), `design`, `plant`, `national_stage` (PCT § 371/365), `reissue`.
- **entity_sizes**: LARGE (×1.00), SMALL (×0.50), MICRO (×0.25).
- **office_action_types** (with PAIR doc codes + default windows): `CTNF` non-final rejection (3 mo), `CTFR` final rejection (3 mo), `NTC.NONCOMPLIANT` notice of non-compliant amendment (2 mo), `REQ.RESTRICTION` restriction requirement (2 mo / 6 mo with traverse extension), `NTCAL` notice of allowance (set by docket_allowance), `EX.QAYLE` ex parte Quayle action (2 mo), `NTC.INCOMPLETE` notice of incomplete/non-fully-paid application (2 mo), `CTMAIL`? treat as admin.
- **filing_types**: PROVISIONAL_FILING, NONPROVISIONAL_FILING, OFFICE_ACTION_RESPONSE, AMENDMENT, REQUEST_FOR_CONTINUED_EXAMINATION, CONTINUATION_FILING, DIVISIONAL_FILING, CONTINUATION_IN_PART_FILING, ISSUE_FEE_PAYMENT, NOTICE_OF_APPEAL, APPEAL_BRIEF, REPLY_BRIEF, INFORMATION_DISCLOSURE_STATEMENT, PETITION.
- **appeal states**: `APPEAL_PENDING` (NOA filed), `BRIEF_DUE`, `BRIEF_FILED` (awaiting examiner), `EXAMINER_ANSWER`, `REPLY_BRIEF_DUE`, `READY_FOR_BOARD`, `DECIDED`.
- **continuing relations**: nonprovisional_of_provisional, continuation, divisional, continuation_in_part, national_stage.
- **conveyance_types**: assignment/transfer of full interest, assignment of Part interest, security agreement, license, name change/correction, government interest.
- **submission_methods**: PATENT_CENTER (electronic), EFS_WEB (legacy electronic), PAPER.
- **prosecution_statuses** (Patent Center): PENDING (DOCKETED NEW CASE), PENDING (AWAITING EXAMINER), ALLOWED, APPLICATION DISPATCHED FROM EXAMINER, NOTICE OF ALLOWANCE MAILED, ABANDONED (FAILURE TO RESPOND), ABANDONED (EXPRESS), PATENTED CASE, EXPIRED.
- **fee_codes** (illustrative): UTILITY_FILING, UTILITY_SEARCH, UTILITY_EXAMINATION, EXCESS_CLAIM_PER_CLAIM, INDEPENDENT_CLAIM_OVER3, RCE, EXTENSION_1MONTH.._3MONTH, ISSUE_FEE, NOTICE_OF_APPEAL, APPEAL_FORWARDING, MAINTENANCE_1/2/3, MAINTENANCE_SURCHARGE — each with LARGE/SMALL/MICRO amounts.

## 7. Response Examples
Response bodies follow the USPTO patentpro/PAIR JSON conventions (camelCase). Success, list, and error envelopes:

**get_application (success)** — UC-A/B verification read:
```json
{
  "applicationNumber": "17234567",
  "applicationNumberText": "17/234,567",
  "applicationConfirmationNumber": "1234",
  "applicationType": "utility",
  "filingDate": "2026-03-02",
  "titleOfInvention": "Battery thermal management system",
  "firstNamedInventor": { "name": "Ada Lovelace", "residenceCountryCode": "US" },
  "customerNumber": "98765",
  "docketNumber": "A-1223-US",
  "entitySizeStatus": "SMALL",
  "prosecutionStatus": "PENDING",
  "statusCode": "PG05",
  "statusDescription": "DOCKETED NEW CASE - READY FOR EXAMINATION",
  "earliestPriorityDate": "2026-03-02",
  "parentApplications": [],
  "childApplications": ["17234567C1"],
  "claimSet": { "totalClaims": 18, "independentClaims": 2 },
  "openOfficeActions": [],
  "priorityClaims": [
    { "priorityClaimId": "pc_001", "claimType": "DOMESTIC_120",
      "relation": "nonprovisional_of_provisional",
      "priorityApplicationNumber": "63234567", "status": "RECORDED" }
  ],
  "deadlines": []
}
```

**list_applications (paginated envelope)** — docket queue:
```json
{
  "totalRecords": 24,
  "startIndex": 0,
  "pageSize": 10,
  "records": [
    {
      "applicationNumber": "17234567",
      "applicationNumberText": "17/234,567",
      "applicationType": "utility",
      "filingDate": "2026-03-02",
      "titleOfInvention": "Battery thermal management system",
      "prosecutionStatus": "PENDING",
      "statusDescription": "AWAITING EXAMINER",
      "nextDeadline": { "category": "office_action_response", "dueDate": null }
    }
  ]
}
```

**record_office_action (opens the clock)**:
```json
{
  "officeActionId": "oa_00123",
  "applicationNumber": "17234567",
  "documentCode": "CTNF",
  "documentDescription": "Non-Final Rejection",
  "actionType": "non_final_rejection",
  "mailDate": "2026-07-10",
  "responseDueDate": "2026-10-10",
  "extendedDueDate": "2026-12-10",
  "extensionMonthsUsed": 0,
  "examiner": "J. Examinerson",
  "rejections": [ { "ground": "103", "citedReferences": ["US 11,234,567 B1"] } ],
  "status": "OPEN"
}
```

**file_office_action_response (success)**:
```json
{
  "filingId": "fr_00452",
  "applicationNumber": "17234567",
  "filingType": "OFFICE_ACTION_RESPONSE",
  "submissionMethod": "PATENT_CENTER",
  "filedDate": "2026-10-02",
  "feeTotal": { "amount": 0, "currency": "USD" },
  "status": "RECEIVED",
  "officeActionId": "oa_00123",
  "amendedClaimSet": { "totalClaims": 20, "independentClaims": 3 }
}
```

**file_notice_of_appeal (opens the PTAB clock)**:
```json
{
  "appealId": "ap_00910",
  "applicationNumber": "17234567",
  "proceedingNumber": "APPEAL 2027-001234",
  "noticeOfAppealDate": "2026-12-05",
  "status": "BRIEF_DUE",
  "appealBriefDueDate": "2027-02-10"
}
```

**list_deadlines (the obligation inventory)**:
```json
{
  "asOf": "2026-07-14",
  "totalOverdue": 0,
  "deadlines": [
    {
      "deadlineId": "dl_8801",
      "applicationNumber": "17234567",
      "category": "office_action_response",
      "obligation": "Response to Non-Final Rejection (CTNF)",
      "regulation": "37 CFR 1.134/1.136",
      "basisDate": "2026-07-10",
      "dueDate": "2026-10-10",
      "graceEndDate": "2026-12-10",
      "daysRemaining": 88,
      "status": "open",
      "consequence": "Abandonment on failure to respond"
    }
  ]
}
```

**Error envelope** (USPTO Open Data / patentpro error convention):
```json
{
  "errors": [
    {
      "status": "409",
      "title": "Conflict",
      "detail": "Application 17234567 is ALLOWED and cannot receive a Request for Continued Examination after the issue fee has been paid.",
      "source": { "pointer": "/rce" }
    }
  ]
}
```

## Sources
This design is grounded in the following public USPTO documentation, referenced by name (the run has no link access): *USPTO patentpro / Open Data Portal API reference and sample payloads*, *PAIR/TSDR document-code and case-status conventions*, *MPEP Chapters 700 (examination), 1200 (appeal), 2500 (maintenance fees), 2100 (patentability)*, *35 U.S.C. §§ 111, 119, 120, 121, 132, 133, 134, 41, 184*, and *37 CFR Part 1* (§§ 1.53, 1.114, 1.121, 1.134, 1.136, 1.191, 1.192, 1.311, and the fee schedule). Every entity, tool, rule, fee, deadline, and response-body field above traces to these sources.