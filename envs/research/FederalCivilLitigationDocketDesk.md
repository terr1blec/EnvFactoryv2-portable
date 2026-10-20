## 1. Direction
**FederalCivilLitigationDocketDesk** — the premiere US federal district-court clerk's civil-case docketing and filings desk, modelled on the CM/ECF electronic filing system and the PACER public docket-report conventions, with every service, pleading, motion, default, judgment and appeal clock driven by the Federal Rules of Civil Procedure (FRCP) and Federal Rules of Appellate Procedure (FRAP). This fills the legal-domain gap: the cabinet has only one legal environment (the court-annexed ADR CommunityMediationPortal), and nothing operates the court's own civil docket — the "counterpart" system that referrals, filings and orders flow through.

## 2. Overview
The desk is a single US district court's civil clerk's office. Its operator dockets a new civil action (COMPLAINT) as a `CivilCase`, issues `Summons` and records `ReturnOfService`, dockets every subsequent lawyer-filed document (`DocketEntry`), records court-ordered `Deadline` and `SchedulingOrder` obligations, and administers the terminal states — `Default` for unresponsive defendants and `Judgment` for resolutions — before moving the case laterally to the appellate docket via `NoticeOfAppeal` and `AppealRecord`. The core resources are `CivilCase` (the docket root), `DocketEntry` (every line of the docket), `Summons`/`ReturnOfService`, `Order` (the court's rulings and its deadline-setting), `Judgment`, and the derived `Deadline` inventory. All dates are computed against `CourtProfile.today` using FRCP 6(a) time-computation (intermediate Saturdays, Sundays and Federal holidays excluded from short periods) and FRCP 6(d) (+3 days for service by mail/electronic/third-party commercial carrier). Source documentation relied on: the Federal Rules of Civil Procedure as maintained by the Judicial Conference's Committee on Rules of Practice and Procedure, the Federal Rules of Appellate Procedure, and the CM/ECF / PACER electronic-docketing and public-access report conventions.

## 3. Entities
**CourtProfile** — The desk's own identity, rule set and simulated clock. (CM/ECF court configuration; FRCP 6.)
- `court_id` (string) — e.g. `"CAED"`; the desk's district.
- `court_name` (string) — e.g. `"U.S. District Court for the Eastern District of California"`.
- `division` (string, default `"Sacramento"`) — the filing division.
- `clerk_name` (string) — clerk of court.
- `federal_holidays` (list[date]) — FRCP 6(a) legal holidays.
- `answer_days` (int, default `21`) — FRCP 12(a)(1)(A)(i).
- `summons_days` (int, default `90`) — FRCP 4(m).
- `service_response_days` (int, default `14`) — FRCP 6(c)(2).
- `summary_judgment_response_days` (int, default `21`) — FRCP 6(c)(1)(B).
- `motion_tolling_days` (int, default `28`) — FRCP 59(e)/FRAP 4(a)(4).
- `appeal_days` (int, default `30`, `60` when US is a party) — FRAP 4(a)(1).
- `electronic_service_extra_days` (int, default `3`) — FRCP 6(d).
- `filing_fee` (decimal, default `402.00`) — the district-court civil filing fee.
- `local_rules_version` (string) — for the docket header.
- `today` (date) — the simulated current date that every derivation reads.

**CivilCase** — The case docket root (CM/ECF case; PACER case header).
- `case_number` (string, read-only) — PACER style `"1:23-cv-00589"` (division:year:case-type:sequence).
- `case_name` (string) — `"DOE v. MERIDIAN LOGISTICS CORP."`.
- `date_filed` (date) — the filing date; starts FRCP 4(m).
- `nature_of_suit` (string) — a PACER 4-digit nature-of-suit code (see Reference Data).
- `cause_action` (string) — the jurisdictional statute, e.g. `"29:621 ADEA"`.
- `jurisdiction` (string) — federal question (28 U.S.C. 1331) / diversity (1332).
- `assigned_judge` (string) — district judge.
- `referred_magistrate` (string?) — magistrate judge, if referred (28 U.S.C. 636).
- `filing_fee_status` (string, default `"paid"`) — `paid|waived|ifp`.
- `service_status` (string) — `pending|in_progress|served|unserved`.
- `status` (string) — `opened|pending_service|at_issue|discovery|motion_pending|ready_for_trial|judgment_entered|appeal_pending|closed`.
- `answer_clock` (list) — pending answer due-dates per defendant.
- `judgment` (Judgment?) — the final judgment, when entered.
- `appellate` (AppealRecord?) — the appeal linkage, when opened.

**Party** — A case party and its representation (CM/ECF Party/Attorney).
- `party_id` (string) — `"pt-..."`.
- `case_number` (string) — owning case.
- `name` (string) — party name.
- `role` (string) — `plaintiff|defendant|third_party_plaintiff|third_party_defendant|intervenor|garnishee`.
- `party_type` (string) — `individual|corporation|government|other`.
- `pro_se` (boolean, default `false`) — self-represented.
- `attorney_ids` (list[string]) — counsel of record.
- `answer_due` (date?) — set on service; the FRCP 12(a)(1)(A) response clock.
- `answered` (boolean, default `false`).
- `default_entered` (boolean, default `false`) — FRCP 55(a).

**Counsel** — An attorney of record (CM/ECF filer record).
- `attorney_id` (string) — `"at-..."`.
- `name` (string) — attorney name.
- `firm` (string) — firm.
- `bar_state` + `bar_number` (string) — for the ECF filer block.
- `contact_email` (string) — ECF service address.
- `appears_for` (list[party_id]) — client representation.

**Summons** — The issued summons and its service (FRCP 4).
- `summons_id` (string) — `"sm-..."`.
- `case_number` (string).
- `defendant_party_id` (string) — the party to be served.
- `issued_at` (date) — issuance date.
- `expires_at` (date, = issued_at + 90 days) — FRCP 4(m).
- `status` (string) — `issued|served|return_undelivered|reissued|expired`.
- `returns` (list[ReturnOfService]).

**ReturnOfService** — Proof of service (FRCP 4(l)).
- `return_id` (string) — `"rs-..."`.
- `summons_id` (string).
- `method` (string) — see Reference Data service_method.
- `served_at` (date) — the served date; starts the answer clock.
- `server` (string) — marshal/process server/filer.
- `recipient` (string) — person served.
- `within_4m` (boolean) — computed: served_at <= summons.expires_at.

**DocketEntry** — One line of the docket, the CM/ECF building block and the heart of the desk.
- `entry_id` (string) — `"de-..."`.
- `case_number` (string).
- `seq` (int, monotonic per case) — PACER sequence number.
- `document_number` (int?) — the CM/ECF document number (when a PDF is attached).
- `date_filed` (date).
- `short_description` (string) — e.g. `"ANSWER TO COMPLAINT"`.
- `docket_text` (string) — the free-text docket text.
- `document_type` (string) — `complaint|summons|answer|motion|brief|order|judgment|notice|other` (see Reference).
- `filed_by` (string) — the filing attorney, or `"court"`.
- `attachments` (int, default `0`) — attached PDF count.
- `restricted` (boolean, default `false`) — sealed/restricted-to-case-participants (CM/ECF "restricted" flag).
- `linked_entry` (entry_id?) — the entry it responds to / proposes (for motions).

**Order** — A court ruling that sets a deadline or resolves a matter (CM/ECF order).
- `order_id` (string) — `"od-..."`.
- `case_number` (string).
- `docket_entry_id` (string) — the docket entry carrying the order.
- `ruling` (string) — `grant|deny|grant_in_part|set_deadline|set_hearing|other`.
- `text` (string) — order text.
- `sets_hearing` (string?) — hearing type and date.
- `referred_to_adr` (boolean, default `false`) — referral to mediation (link to the ADR portal's intake).

**Default** — Entry of default for a non-appearing defendant (FRCP 55(a) and (c)).
- `default_id` (string) — `"df-..."`.
- `case_number` (string).
- `defendant_party_id` (string).
- `basis` (string) — e.g. `"No answer filed within FRCP 12(a)(1)(A)"`.
- `affidavit_status` (boolean) — that the clerk verified a lack of appearance before entering (FRCP 55(a)).
- `entered_at` (date).
- `status` (string) — `entered|set_aside`.
- `set_aside_at`/`set_aside_reason` (date/string) — FRCP 55(c) good cause.

**Judgment** — The final judgment (Rule 54 / Rule 58).
- `judgment_id` (string) — `"jg-..."`.
- `case_number` (string).
- `type` (string) — `default_judgment|consent|stipulated_dismissal|voluntary_dismissal|judgment_on_pleadings|summary_judgment|verdict|dismissal_with_prejudice`.
- `in_favor_of` (string) — prevailing party.
- `amount` (decimal?) — monetary relief.
- `relief` (string) — the order text.
- `entered_at` (date) — entry date; starts the FRAP 4(a) appeal clock by default but is a separate judgment document under Rule 58.
- `within_30` (boolean) — whether a notice of appeal must be filed by entered_at+30 (or 60).

**SchedulingOrder** — FRCP 16 case-management deadlines.
- `scheduling_id` (string).
- `case_number` (string).
- `initial_disclosures_due` (date) — FRCP 26(a)(1).
- `discovery_cutoff` (date).
- `motion_cutoff` (date).
- `settlement_conference` (date?).
- `pretrial_conference` (date?).
- `trial_date` (date?).

**NoticeOfAppeal** — The appeal filed with the district clerk (FRAP 3, 4).
- `notice_id` (string).
- `case_number` (string).
- `appellant` (string) — appealing party.
- `filed_at` (date).
- `due_at` (date) — computed from judgment entered_at (30 or 60 days; FRAP 4(a)(1)).
- `timely` (boolean) — computed.
- `cross_appeal` (boolean, default `false`).

**AppealRecord** — The record transmitted to the appellate court (FRAP 11).
- `record_id` (string).
- `notice_id` (string).
- `transcript_status` (string) — `not_ordered|ordered|transmitted`.
- `transmitted_at` (date?).
- `items` (int) — number of docket entries/PDFs transmitted.

**Deadline** — The derived obligation inventory (derived on demand, never stored).
- `deadline_id` (string).
- `kind` (string) — see Reference `deadline_kind`.
- `case_number` (string).
- `subject_type` + `subject_id` (string) — the entity carrying the clock.
- `due_at` (date) — computed via FRCP 6(a)/6(d).
- `basis` (string) — the rule citation, e.g. `"FRCP 4(m)"`.
- `status` (string) — `open|due_today|overdue|met`.
- `days_late` (int) — only when overdue.

## 4. Tools
The desk is worked by a court clerk/docketing deputy. Tools map to core workflows; representative CM/ECF/PACER operations excluded as peripheral (per the scope rule) are: bankruptcy docketing, MDL/JPML transfer automation, pro hac vice admissions, jury-panel services, transcript procurement, and docket statistics/reporting queries.

**Discovery & configuration**
1. `get_court_profile` — Return CourtProfile (today, clock set, holidays) that parameterizes every derivation. (CM/ECF court-config screen.)
2. `get_reference_data` — Resolve controlled vocabularies: `nature_of_suit`, `cause_action`, `service_method`, `party_role`, `document_type`, `deadline_kind`, `judgment_type`, `filing_fee`. (CM/ECF lookups.)
3. `list_cases` — Queue of civil cases by status/service_status/judge/nature_of_suit/date-filed window; discovers `case_number` for every downstream tool. (PACER case-search.)
4. `get_case` — Read the full docket root: parties, counsel, service status, pending deadlines, judgment, appeal linkage. (PACER case header + summary.)

**UC1 — Intake and service (FRCP 3, 4)**
5. `open_case` — Params: `case_name`, `date_filed`, `nature_of_suit`, `cause_action`, `jurisdiction`, `assigned_judge`, `filing_fee_status`. Creates the CivilCase (assigns the PACER-style case number), posts DocketEntry 1 ("COMPLAINT"), and opens the FRCP 4(m) 90-day summons clock. Returns the case. (CM/ECF "Create/Docket Case".)
6. `add_party` — Params: `case_number`, `name`, `role`, `party_type`, `pro_se`, `attorney_id?`. Registers a party and its counsel of record. (CM/ECF party/attorney entry.)
7. `issue_summons` — Params: `case_number`, `defendant_party_id`. Issues a Summons, setting `expires_at = issued_at + 90 days` (FRCP 4(m)), posts the SUMMONS docket entry. Errors if the party already has an active unexpired summons. (CM/ECF "Issue Summons".)
8. `record_return_of_service` — Params: `summons_id`, `method`, `served_at`, `server`, `recipient`. Records proof of service (FRCP 4(l)), marks the summons served, sets the defendant's `answer_due` (= served_at + answer_days, + 3 for mail/electronic per FRCP 6(d)), and flips case to `at_issue` once every defendant is served. Warnings when served past the FRCP 4(m) 90-day window.
9. `set_service_dismissal_order` — Params: `case_number`, `defendant_party_id`, `dismissal_date`. The clerk's recovery path for a defendant never served within FRCP 4(m): enters an Order dismissing that defendant without prejudice and closes its clock. (FRCP 4(m) second sentence.)
10. `list_summons` — Params: `case_number`, `status`. Verifies which defendants are served and which summonses risk FRCP 4(m) expiry.

**UC2 — Plead and litigate (FRCP 5, 6, 7, 12, 15, 16, 26)**
11. `docket_filing` — Params: `case_number`, `document_type`, `short_description`, `docket_text`, `filed_by`, `date_filed`, `linked_entry?`, `restricted?`. Appends a DocketEntry, auto-assigning seq and document_number. For a first ANSWER, marks that defendant `answered`. For a MOTION, auto-creates the response deadline row (14 days; 21 for summary judgment; both +3 if served electronically). Verifies the entry does not contradict the case's service/default state. (CM/ECF "Docket/Document Filing".)
12. `get_docket_entry` / `list_docket_entries` — Params: `case_number`, `seq`, `document_type`, `from_seq`. Read a single line or the full docket report with pagination.
13. `set_order_deadline` — Params: `case_number`, `deadline_kind`, `due_at`, `basis`, `linked_entry?`. The court fixes a deadline (extension under FRCP 6(b)(1), discovery cutoff, hearings, amended-pleading date, etc.), recorded as an Order and a Deadline row. (CM/ECF "Enter Order".)
14. `set_scheduling_order` — Params: `case_number`, `initial_disclosures_due`, `discovery_cutoff`, `motion_cutoff`, `settlement_conference`, `pretrial_conference`, `trial_date`. Enters the FRCP 16 case-management order and its deadline rows. (CM/ECF "Scheduling Order".)
15. `answer_deadline_window` — Params: `case_number`, `defendant_party_id`. Local helper returning the computed FRCP 12(a)/6(d) answer deadline for verification. (Pure derivation.)

**UC3 — Default and judgment (FRCP 55, 54, 58, 41)**
16. `enter_default` — Params: `case_number`, `defendant_party_id`, `basis`, `affidavit_status`. Enters default against a served defendant who filed no responsive pleading (FRCP 55(a)); flips case state; opens the basis for a default-judgment motion. Errors if the defendant answered or was never served.
17. `set_aside_default` — Params: `default_id`, `reason`, `date`. Sets aside a default for good cause (FRCP 55(c)); the recovery path that reopens the defendant's answer clock.
18. `enter_judgment` — Params: `case_number`, `type`, `in_favor_of`, `amount`, `relief`, `entered_at`. Enters the judgment as its own-document docket entry (Rule 58), sets case to `judgment_entered`, and opens the FRAP 4(a) appeal clock (30 days, 60 if the US is a party). (CM/ECF "Enter Judgment".)

**UC4 — Appeal (FRAP 3, 4, 11)**
19. `docket_notice_of_appeal` — Params: `case_number`, `appellant`, `filed_at`, `cross_appeal?`. Files the Notice of Appeal, computes `timely` (FRAP 4(a)(1); tolled if a timely FRCP 59(e)/60 motion is pending under FRAP 4(a)(4)), and starts the appeal record.
20. `transmit_appeal_record` — Params: `notice_id`, `transcript_status`, `transmitted_at`, `items`. Records the transmittal of the docket and filings to the appellate clerk (FRAP 11(b)).

**UC5 — Work the clock and audit**
21. `list_deadlines` — Params: `case_number`, `kind`, `due_from`, `due_to`, `status`, `horizon_days`, `include_overdue`. The derived obligation inventory — one row per open clock (answer, summons expiry, response, discovery, motion tolling, judgment, appeal), each with its rule citation and days-late.
22. `check_compliance` — The audit sweep: recomputes all deadlines against `CourtProfile.today`, flags overdue obligations (a miss on a 30-day appeal clock is the costliest exposure), confirms service dates are within FRCP 4(m), and reconciles the case status with its service/answer/default/judgment state, returning violations and warnings with their rule citations. (CM/ECF "Audit/Query" against the docket.)

## 5. State & Rules
- **Case lifecycle:** `opened` → `pending_service` → (once all defendants served) `at_issue` → `discovery`/`motion_pending` → `ready_for_trial` → `judgment_entered` → (on a notice of appeal) `appeal_pending` → `closed`. Cases progress only through the legal gates above.
- **Summons expiry (FRCP 4(m)):** a summons must be served within 90 days of filing; on expiry without service the clerk issues a to-show-cause and the recovery path is `set_service_dismissal_order` (dismiss without prejudice) with leave to reissue. Dismissal is a *prejudice* decision only when the rules require.
- **Answer clock (FRCP 12(a)(1)(A)(i)):** a defendant must answer within 21 days after being served. Any failure by the 22nd day leaves the defendant in default (→ `enter_default`). A motion filed instead of an answer (FRCP 12(b)) is itself an `appearance` staying default until resolved.
- **Time computation (FRCP 6(a)):** for durations of 11 days or more, intermediate Saturdays, Sundays and Federal holidays are *counted*; when a period ends on a non-day the period runs to the next day that is not a Saturday/Sunday/legal holiday. For shorter periods they are *excluded*. All deadlines are computed this way.
- **Service by mail/electronic (FRCP 6(d)):** +3 days added to the response period when service is by mail, electronic means, or third-party commercial carrier — affecting every answer and motion-response deadline.
- **Motion responses (FRCP 6(c)):** default 14 days to respond to a motion; 21 days for a motion for summary judgment; both computed from service and +3 when served electronically.
- **Post-trial/appeal tolling (FRCP 59(e), FRAP 4(a)(4)):** a motion to alter/amend the judgment under Rule 59(e), for a new trial under 59(b), or to set aside under 60, must be filed within 28 days of the judgment's entry and *tolls* the appeal clock until the motion is disposed of. The desk must not recommend filing a notice of appeal during a pending tolling motion.
- **Appeal window (FRAP 4(a)(1)):** 30 days after entry of judgment, or 60 days when the US or its officer/agency is a party; the notice runs from the clerk's separate entry of the judgment document (Rule 58).
- **Default (FRCP 55):** entry of default requires proof the defendant "has failed to plead or otherwise defend" and an affidavit of the fact (55(a)); it may be set aside for good cause (55(c)). A default judgment (a `Judgment`) is a separate, later step.
- **Temporal basis:** every Deadline and every status bucket is derived on demand against `CourtProfile.today` and `CourtProfile.federal_holidays`; the environment enforces these derivations, never storing a stale value.

## 6. Reference Data
- **nature_of_suit** (PACER 4-digit codes): `110` Insurance; `140` Negotiable Instrument; `190` Contract: Other; `195` Contract Product Liability; `350` Motor Vehicle; `360` P.I.: Other; `367` Health Care/Pharmaceutical Torts; `440` Civil Rights: Other; `441` Civil Rights: Voting; `442` Civil Rights: Employment; `555` Prison Condition; `790` Labor: Other; `791` ERISA; `830` Patent; `840` Trademark; `850` Securities/Commodities/Exchange; `890` Statutory Actions: Other; `893` Environmental Matters; `896` Arbitration; `899` Administrative Procedure Act/Review of Agency Decision.
- **cause_action**: `28:1331`; `28:1332`; `42:1983`; `42:2000e` (Title VII); `42:12101` (ADA); `29:621` (ADEA); `29:1001` (ERISA); `15:1125` (Lanham); `35:271` (Patent).
- **service_method** (FRCP 4(c),(e),(f),(h),(j)): `personal` (4(e)(2)(A)); `abode` (4(e)(2)(B)); `agent` (4(e)(2)(C)/4(h)(1)(B)); `corporation_officer` (4(h)(1)(B)); `mail_acknowledgment` (4(d)); `mail_state_follow` (4(e)(1)); `certified_mail` (4(e)(1)); `foreign_means` (4(f)).
- **party_role**: `plaintiff`; `defendant`; `third_party_plaintiff`; `third_party_defendant`; `intervenor`; `garnishee`.
- **document_type**: `complaint`; `summons`; `return_of_service`; `answer`; `motion`; `brief`; `order`; `judgment`; `notice` (incl. notice of appeal); `other`.
- **judgment_type**: `default_judgment`; `consent`; `stipulated_dismissal`; `voluntary_dismissal_no_prejudice`; `judgment_on_pleadings`; `summary_judgment`; `verdict`; `dismissal_with_prejudice`.
- **deadline_kind**: `answer_due` (FRCP 12(a)); `summons_expire` (FRCP 4(m)); `motion_response_due` (FRCP 6(c)); `amended_pleading` (FRCP 15); `initial_disclosures` (FRCP 26(a)(1)); `discovery_cutoff` (FRCP 16/26); `post_trial_motion` (FRCP 59/60, 28 days); `notice_of_appeal_due` (FRAP 4(a)); `appeal_record_transmittal` (FRAP 11).
- **filing_fee**: `402.00` USD district-court civil filing fee (28 U.S.C. 1914).

## 7. Response Examples
All responses follow the CM/ECF–PACER conventions in JSON.

**Success — `open_case` returns the new docket root** (`CivilCase`):
```json
{
  "case_number": "1:27-cv-00311",
  "case_name": "DOE v. MERIDIAN LOGISTICS CORP.",
  "date_filed": "2027-03-02",
  "nature_of_suit": "792 Labor: Other",
  "cause_action": "29:621 Age Discrimination in Employment Act",
  "jurisdiction": "Federal question (28 U.S.C. 1331)",
  "assigned_judge": "Hon. A. Ramirez",
  "referred_magistrate": null,
  "filing_fee_status": "paid",
  "filing_fee": 402.00,
  "service_status": "pending",
  "status": "pending_service",
  "docket_entries": [
    {
      "seq": 1,
      "document_number": 1,
      "date_filed": "2027-03-02",
      "short_description": "COMPLAINT against Meridian Logistics Corp.",
      "docket_text": "Receipt #CAED-100024 in the amount of $402.00. Plaintiff(s) served summons on N/A. (stp)",
      "filed_by": "Jos. T. Okafor, Esq.",
      "attachments": 1,
      "restricted": false
    }
  ]
}
```

**List / pagination — PACER-style docket report** (`list_docket_entries`):
```json
{
  "case_number": "1:27-cv-00311",
  "page": 1,
  "page_size": 25,
  "total_entries": 4,
  "docket_entries": [
    { "seq": 1, "document_number": 1, "date_filed": "2027-03-02", "short_description": "COMPLAINT" },
    { "seq": 2, "document_number": 2, "date_filed": "2027-03-02", "short_description": "SUMMONS Issued as to Meridian Logistics Corp." },
    { "seq": 3, "document_number": 3, "date_filed": "2027-03-10", "short_description": "RETURN OF SERVICE EXECUTED ... served 3/5/2027" },
    { "seq": 4, "document_number": 4, "date_filed": "2027-03-26", "short_description": "ANSWER to Complaint by Meridian Logistics Corp." }
  ]
}
```

**Error envelope — a clocked failure returned by `enter_default` when the defendant answered**:
```json
{
  "error": {
    "code": "DEFAULT_BARRED",
    "message": "Default may not be entered: defendant Meridian Logistics Corp. has filed a responsive pleading (Doc. 4, ANSWER). FRCP 55(a) requires that the party 'has failed to plead or otherwise defend.'",
    "citation": "FRCP 55(a)",
    "case_number": "1:27-cv-00311",
    "defendant_party_id": "pt-d1"
  }
}
```

**Derived obligation inventory — `list_deadlines` excerpt**:
```json
{
  "case_number": "1:27-cv-00311",
  "as_of": "2027-03-27",
  "deadlines": [
    { "kind": "answer_due", "subject_type": "party", "subject_id": "pt-d1", "due_at": "2027-03-26", "basis": "FRCP 12(a)(1)(A)(i)", "status": "met" },
    { "kind": "summons_expire", "subject_type": "summons", "subject_id": "sm-4", "due_at": "2027-05-31", "basis": "FRCP 4(m)", "status": "open", "days_remaining": 65 },
    { "kind": "notice_of_appeal_due", "subject_type": "case", "subject_id": "1:27-cv-00311", "due_at": null, "basis": "FRAP 4(a)(1)", "status": "open", "days_remaining": null }
  ]
}
```