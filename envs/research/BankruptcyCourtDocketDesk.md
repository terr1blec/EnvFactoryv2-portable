# Bankruptcy Court Docketing Desk (CM/ECF Bankruptcy Clerk)

## 1. Direction
A self-contained **bankruptcy court clerk's docketing and administration desk** reproducing the **PACER/CM-ECF bankruptcy `bk` case model**, the **Bankruptcy Code (11 U.S.C.)**, the **Federal Rules of Bankruptcy Procedure (FRBP)**, and the **Official Bankruptcy Forms (B101, B309, B410, B318)**. It administers one filing district's bankruptcy docket across the full case lifecycle — voluntary petition intake, the §362 automatic stay, schedules and the creditors' matrix, the §341(a) meeting of creditors, the claims register with bar-date clocks, the discharge and dischargeability objection windows (FRBP 4004/4007), Chapter 11/13 plan filing and confirmation, relief-from-stay and other motions, trustee administration (FRBP 5009), discharge, and case closing — with every dated obligation derived on demand against a simulated court calendar (CourtProfile.today) under FRBP 9006(a)/(b) counting. It fills the **procedural-adjacent gap** to the existing FederalCivilLitigationDocketDesk: the same CM/ECF court-filing system but a distinct Code and case lifecycle the catalogue does not model.

## 2. Overview
The desk's central resource is the **BankruptcyCase**, keyed by a CM/ECF-style case number (`{division}:{yy}-bk-{seq}`) and filed under Chapter 7, 11, 12, or 13. Opening a case places the debtor under the §362 automatic stay, assigns a judge and a panel trustee, and seeds the statutory clocks (schedules due 14 days, §341 first set, claims bar date, Chapter 13 plan filing, Chapter 11 exclusivity), then starts the CM/ECF docket. Creditors in the creditors' matrix file **ProofOfClaim** records (Form B410) into the claims register against the bar date. The §341 meeting and the 60-day discharge/dischargeability objection windows gate discharge. **ReorganizationPlan** records are filed and confirmed. **Motions** (relief from stay, dismissal, conversion, extension, discharge objection) are docketed and ruled. A no-asset Chapter 7 closes as trustee report → discharge → final decree → closed. **DocketEntry** rows form the public docket; **Deadline** rows are never stored but derived against CourtProfile.today. Debtors, creditors, judges and trustees are records in desk state; creditor claims and trustee reports arrive as updated records, so every workflow completes self-contained.

## 3. Entities
- **CourtProfile** — court identity + clock and rule/fee/roster configuration. Fields: `court_id`, `court_name`, `division`, `clerk_name`, `federal_holidays`, `chapters`, `judges[{judge_id,name}]`, `trustees[{trustee_id,name,chapter,contact}]`, `rule_table`, `fee_schedule`, `today`.
- **BankruptcyCase** — root aggregate. Fields: `case_number` (`{d}:{yy}-bk-{seq}`), `chapter`, `case_type="bk"`, `petition_date`, `debtor_id`, `co_debtor_id`, `judge_id`, `trustee_id`, `status`, `stay_status`, `matrix_creditor_ids`, `schedules_status`, `schedules_deadline`, `claims_bar_date`, `plan`, `discharge`, `closed_at`, `reopened_at`, `created_at`, `updated_at`.
- **Debtor** — principal (or co) debtor. Fields: `debtor_id`, `name`, `is_individual`, `ssn_ein_last_four` (masked), `address`, `attorney`, `is_co_debtor`.
- **Creditor** — matrix counterparty. Fields: `creditor_id`, `name`, `address`, `type`, `claim_count`, `bar_date_noticed`, `status`.
- **SchedulesRecord** — `schedules_id`, `case_number`, `filed_at`, `deadline`, `deadline_extended_to`, `status`, `assets_total_usd`, `liabilities_total_usd`, `creditors_count`, `prior_bankruptcies_count`.
- **MeetingOfCreditors** — `meeting_id`, `case_number`, `first_set_date`, `status`, `last_held_date`, `next_date`, `continuances`, `trustee_notes`.
- **ProofOfClaim** — `claim_id` (`clm-{n}`), `case_number`, `creditor_id`, `filed_at`, `amount_usd`, `claim_classification`, `priority_class`, `basis`, `reference_no`, `bar_date_compliant`, `status`.
- **ClaimObjection** — `objection_id`, `claim_id`, `filed_by`, `filed_at`, `ground`, `status`, `ruled_at`, `notes`.
- **Motion** — `motion_id`, `case_number`, `motion_type`, `filed_by`, `filed_at`, `relief_requested`, `status`, `hearing_date`, `ruled_at`, `disposition`.
- **ReorganizationPlan** — `plan_id`, `case_number`, `chapter`, `filed_at`, `filing_deadline`, `plan_type`, `status`, `confirmation_date`, `term_months`, `cramdown`, `modification_count`.
- **DischargeOrder** — `discharge_id`, `case_number`, `chapter`, `type`, `entry_date`, `objection_window_end`, `status`, `revoked_at`, `revocation_reason`.
- **AdversaryProceeding** — `ap_number` (`{d}:{yy}-ap-{seq}`), `case_number`, `ap_type`, `plaintiff`, `defendant`, `filed_at`, `limitation_end` (2 yr §546(a)), `status`.
- **TrusteeReport** — `report_id`, `case_number`, `type`, `filed_at`, `distribution_total_usd`, `expenses_usd`, `status`.
- **DocketEntry** — `entry_id`, `case_number`, `seq`, `event_type`, `date_filed`, `short_description`, `docket_text`, `filed_by`, `restricted`.
- **Deadline** — derived row: `deadline_id`, `kind`, `case_number`, `subject_type`, `subject_id`, `basis_date`, `due_date`, `days_remaining`, `status`, `rule`, `consequence`.
- **ReferenceTable** — shipped controlled vocabularies (section 6).

## 4. Tools
- **Discovery / read (12):** `get_court_profile`, `get_reference_data`, `list_cases`, `get_case`, `list_docket_entries`, `list_creditors`, `list_claims`, `get_claim`, `list_341_meetings`, `list_motions`, `list_deadlines`, `check_compliance`.
- **Core lifecycle (18):** `open_case` (file voluntary petition, assign `bk` case number, open §362 stay, seed schedules/341/claims-bar/plan/exclusivity deadlines, post "Voluntary Petition" entry), `file_schedules` (clears FRBP 1007(c) deadline), `schedule_341_meeting` (set/continue §341 within FRBP 2003 window; `first_set` anchors the 60-day objection clock), `record_341_meeting_held` (held/continued per 2003(e); anchor unchanged), `file_proof_of_claim` (Form B410 into register; checks bar date), `file_claim_objection`, `rule_on_claim_objection`, `file_stay_relief_motion` (opens §362(e)(1) 30-day hearing clock), `rule_on_motion` (grant/deny/withdraw/moot; grant of convert or extend re-seeds affected clock; grant of stay relief lifts the stay), `file_reorganization_plan` (ch13 ≤14 days FRBP 3015(b); ch11 within exclusivity; term 36/60-month caps), `confirm_reorganization_plan` (ch13 within 45 days of §341 per §1324(b); ch11 after disclosure/voting), `file_discharge_objection` (within 60 days of first §341 set date, FRBP 4004(a)/4007(c); granted objection blocks discharge), `enter_discharge` (after 60-day window + ch7 trustee report per FRBP 4004(c)), `record_trustee_report` (no-distribution/final account, FRBP 5009), `convert_case`, `reopen_case`, `close_case` (final decree + close), `file_adversary_proceeding` (linked `ap` case; avoidance limitation 2 yr §546(a)).
- **Excluded as redundant/peripheral:** full CM/ECF CRUD (no document deletion/amendment wizard), each separate Official Form intake (B1030 fee-waiver, B122 means-test, B240 reaffirmation modelled as fields/flags), a standalone notices module (notices derived and posted as docket entries), debtor-side filing workflows (this is the clerk's desk), district-court/BAP appeals (kept as a closed disposition), and a per-form CRUD matrix.

## 5. State & Rules
**Case lifecycle:** `active` → `discharged` → `closed` → `reopened` → `active`; `pending_dismissal` on granted dismissal; chapter `converted` re-seeds chapter clocks.
- **Schedules gate (FRBP 1007(c)):** schedules + SOFA due 14 days after petition; extendable via granted motion; non-filing flags debtor-default dismissal risk.
- **§341 meeting (FRBP 2003):** first set within 20–40 days (ch7/11) or 20–50 (ch12/13) of the order for relief, ≥5 days' notice; continuations (2003(e)) do not move the 60-day objection anchor.
- **Claims bar (FRBP 3002/3003):** ch7/13 proofs of claim due 70 days after order for relief; governmental units 180 days (§502(b)(9)); ch11 court-set. `file_proof_of_claim` rejects after the bar date.
- **Discharge/dischargeability objection (FRBP 4004(a)/4007(c)):** within 60 days after the first §341 set date; granted objection blocks discharge.
- **Ch7 discharge (FRBP 4004(c)):** entered once the 60-day window passes and the trustee's no-asset/final report (FRBP 5009) is filed; then final decree + close.
- **Ch13 plan (FRBP 3015(b); §1322(d)):** plan ≤14 days after petition; term ≤60 months, ≤36 unless cause; confirmation hearing within 45 days of §341 (§1324(b)); discharge after plan completion.
- **Ch11 exclusivity (§1121(b)-(c)):** plan 120 days, acceptances 180 days; extensions via granted motion; confirmation after disclosure approval/voting.
- **Stay relief (§362(e)(1)):** initial hearing within 30 days of request; grant lifts/modifies the stay.
- **Avoidance actions (§546(a)):** brought within 2 years after the order for relief.
- **Temporal (FRBP 9006(a)/(b)):** periods <11 days exclude weekends + the shipped federal holidays; all deadlines derived on demand against CourtProfile.today (never stored); overdues carry a consequence.

## 6. Reference Data
Tables via `get_reference_data` (10–20 entries each):
- `chapters`: 7, 11, 12, 13, 15. • `case_statuses`: active, pending_dismissal, converted, discharged, closed, reopened.
- `claim_classifications`: secured, priority_unsecured, unsecured_nonpriority, equity_security, other.
- `priority_classes` (§507): 1–10 (domestic support arrears; administrative; employee wages; benefit contributions; grain/fish producer; consumer deposits; domestic-support non-arrears; tax deposits; other taxes; injury claims).
- `motion_types`: relief_from_stay, dismiss, convert, extend_time, object_discharge, object_dischargeability, other.
- `disposition_codes`: granted, denied, withdrawn, moot, partially_granted, continued.
- `objection_grounds`: duplicate, classified_wrong, amount_disputed, not_owing, priority_invalid.
- `claim_bases`: goods_sold, services_rendered, loan, tort, contract, tax, domestic_support, rent, other.
- `docket_event_types`: voluntary_petition, meeting_of_creditors_341, schedules_filed, proof_of_claim, claim_objection, relief_from_stay, motion_to_convert, plan_filed, confirmation_order, discharge_of_debtor, trustees_report, final_decree, case_closed, case_reopened, adversary_complaint.
- `341_meeting_statuses`: scheduled, held, continued, completed.
- `deadline_rules` (days + citation): schedules 14 (1007(c)); 341 20–40 ch7/11, 20–50 ch12/13 (2003); claims bar 70 (3002(c)); govt 180 (502(b)(9)); discharge/dischargeability objection 60 (4004(a)/4007(c)); ch13 plan 14 (3015(b)); ch13 confirm 45 (1324(b)); ch11 exclusivity 120/180 (1121); avoidance 730 (546(a)); stay hearing 30 (362(e)(1)).
- `federal_holidays`: New Year, MLK, Washington's Birthday, Memorial Day, Juneteenth, Independence, Labor, Columbus, Veterans, Thanksgiving, Christmas.

## 7. Response Examples
Tools return CM/ECF-style JSON (camelCase, per the NextGen eBND REST conventions).

**get_case success:**
```json
{"caseNumber":"1:24-bk-10567","chapter":7,"caseType":"bk","petitionDate":"2024-10-01","status":"active","stayStatus":"in_effect",
 "judge":{"judgeId":"J-01","name":"Hon. A. Kim"},"trustee":{"trusteeId":"T-04","name":"V. Osei","chapter":7},
 "schedules":{"status":"filed","deadline":"2024-10-15","assetsUsd":182500.00,"liabilitiesUsd":411000.00},
 "meeting341":{"firstSetDate":"2024-10-28","status":"held","dischargeObjectionWindowEnd":"2024-12-27"},
 "claimsBarDate":"2024-12-10","claims":{"count":43,"totalUsd":402310.55},"plan":null,
 "discharge":{"status":"not_entered","objectionWindowEnd":"2024-12-27"},
 "deadlines":[{"kind":"claims_bar_date","dueAt":"2024-12-10","daysRemaining":38,"status":"pending"},
              {"kind":"discharge_objection","dueAt":"2024-12-27","daysRemaining":55,"status":"pending"}]}
```

**list_docket_entries (list/pagination envelope):**
```json
{"caseNumber":"1:24-bk-10567","meta":{"total":12,"page":1,"pageSize":25,"offset":0},
 "entries":[{"seq":12,"eventType":"proof_of_claim","dateFiled":"2024-10-09","shortDescription":"Proof of Claim filed",
             "docketText":"Creditor First Bank; secured; $120,000.00","filedBy":"First Bank","restricted":false},
            {"seq":1,"eventType":"voluntary_petition","dateFiled":"2024-10-01",
             "shortDescription":"Voluntary Petition (Chapter 7)","docketText":"Petition filed; §362 stay in effect",
             "filedBy":"Debtor","restricted":false}]}
```

**list_claims (claims register envelope):**
```json
{"caseNumber":"1:24-bk-10567","meta":{"total":43,"page":1,"pageSize":25},"claimsBarDate":"2024-12-10",
 "registerTotalUsd":402310.55,
 "claims":[{"claimId":"clm-1","creditorName":"First Bank","filedAt":"2024-10-09","amountUsd":120000.00,
            "classification":"secured","priorityClass":null,"barDateCompliant":true,"status":"filed"},
           {"claimId":"clm-2","creditorName":"IRS","filedAt":"2024-11-02","amountUsd":45500.00,
            "classification":"priority_unsecured","priorityClass":9,"barDateCompliant":true,"status":"filed"}]}
```

**file_proof_of_claim success:**
```json
{"claimId":"clm-44","caseNumber":"1:24-bk-10567","creditorId":"cr-12","creditorName":"First Bank",
 "filedAt":"2024-10-09","amountUsd":120000.00,"claimClassification":"secured","priorityClass":null,
 "basis":"loan","referenceNo":"LN-2019-4591","barDateCompliant":true,"status":"filed",
 "createdAt":"2024-10-09T14:03:22Z"}
```

**list_deadlines envelope:**
```json
{"asOf":"2024-10-10","total":5,
 "deadlines":[{"deadlineId":"dl-5081","kind":"schedules_deadline","caseNumber":"1:24-bk-10567",
               "subjectType":"case","subjectId":"1:24-bk-10567","basisDate":"2024-10-01","dueAt":"2024-10-15",
               "daysRemaining":5,"status":"pending","rule":"FRBP 1007(c)","consequence":"Debtor-default dismissal risk"},
              {"deadlineId":"dl-5092","kind":"claims_bar_date","caseNumber":"1:24-bk-10567",
               "subjectType":"case","subjectId":"1:24-bk-10567","basisDate":"2024-10-01","dueAt":"2024-12-10",
               "daysRemaining":61,"status":"pending","rule":"FRBP 3002(c)","consequence":"Late claims barred"}]}
```

**error envelope (CM/ECF-style):**
```json
{"error":{"code":"bar_date_passed","status":400,
  "message":"Proof of claim filed after the claims bar date (2024-12-10) for this chapter 7 case.",
  "requestId":"req-7f3c9a"}}
```

*All numbered obligations and rule-day constants above are sourced from the Bankruptcy Code (11 U.S.C.) and the Federal Rules of Bankruptcy Procedure (FRBP); case/docket/claims shapes follow PACER CM/ECF bankruptcy ("bk"/"ap") case conventions, the Official Bankruptcy Forms, and the NextGen eBND REST JSON conventions.*