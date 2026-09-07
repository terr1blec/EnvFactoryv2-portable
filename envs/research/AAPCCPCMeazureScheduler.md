# Proctored-Exam Scheduler for the AAPC CPC (Certified Professional Coder) Program — Meazure Learning Testing-Center Scheduling

1. **Direction**
   Reproduce the candidate-side exam scheduler used by the CPC program for in-person proctored testing: Abegail Okafor schedules her AAPC **Certified Professional Coder (CPC®)** exam at an approved Meazure Learning test center in the Houston/Galveston area during the spring 2026 window she selects. This fills the **health-domain gap** in a set that only covers California electrician (Pearson VUE), SHRM-CP (SHRM portal + Prometric): it reproduces the AAPC/Meazure Learning scheduling platform with its own instruments (redeemed electronic exam voucher = eligibility, test-center network, $25 reschedule fee band, 2-day cutoff, voucher forfeiture rules) [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams), [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs), [https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam](https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam). Domain: **health**. Name: `AAPCCPCMeazureScheduler`.

2. **Overview**
   After Abegail (a graduate of the Galveston College Medical Administration program, an official AAPC education partner in the Houston/Galveston area) purchases and redeems her AAPC CPC exam voucher, AAPC's scheduling partner **Meazure Learning** emails her a **Notice to Schedule** containing the scheduling link and login details [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams), [https://intercom.help/aapc-cf9f479c5207/en/articles/15851536-what-is-the-notice-to-schedule-email](https://intercom.help/aapc-cf9f479c5207/en/articles/15851536-what-is-the-notice-to-schedule-email). She opens the email, starts a scheduling session with her voucher/order (eligibility) number, views the approved Meazure Learning test center in the Houston/Galveston area, enters her preferred date range (March 1 – May 31, 2026, the "spring 2026 testing window"), browses live 4-hour CPC appointment sessions, holds and confirms a seat, receives a Meazure confirmation email, and can review, reschedule, or cancel the booking under AAPC's test-center cancellation policy. Core resources: CandidateProfile, ExamAuthorization (the redeemed 2-attempt electronic exam voucher), TestCenter (approved Meazure Learning proctoring site), AppointmentSession (open/holdable/booked seats), Appointment (confirmed booking), and EmailMessage (Notice to Schedule + Meazure confirmations). The scheduler clock starts when the Notice to Schedule arrives in late February 2026, with the March–May 2026 session inventory already live.

3. **Entities**

- **CandidateProfile** *(indirect; pre-seeded)* — identity record for Abegail Okafor whose name must exactly match her AAPC account and her government-issued photo ID on exam day [https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day](https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day).
  - `profile_id` string — internal key `PROF-AO-001`.
  - `aapc_member_id` string — AAPC member number shown on profile (seed `A9B3-48-217`; AAPC credentials are the account layer the voucher attaches to) [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs).
  - `first_name`, `last_name` string — `Abegail`, `Okafor`; must match the exam confirmation on test day.
  - `email` string — mailbox owner `abegail.okafor@example.com`; the Notice to Schedule and all Meazure confirmations are addressed here; also the Meazure login email in the notice.
  - `phone`, `address_1`, `city`, `state`, `postal_code` string — contact/address, city `Galveston`, state `TX`.
  - `book_format` string enum `print`|`ebook` — saved book selection made at voucher redemption; `print` for this scenario (print candidates bring approved code books; eBook candidates use current-year eBooks inside the testing platform) [https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day](https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day).
  - `created_at` datetime — when the AAPC account was created.

- **ExamAuthorization** *(direct; the "eligibility authorization record")* — AAPC's **electronic exam voucher** after redemption; carries the program-issued eligibility ID and gates scheduling. Real anchor: a redeemed AAPC exam voucher is valid **one year from purchase**, grants **1 or 2 attempts** (CPC $425 one attempt / $499 two attempts), and only **one attempt can be scheduled at a time**; the second attempt becomes available only after first-attempt results release [https://www.aapc.com/support/certification-exams/how-long-is-my-exam-voucher-valid](https://www.aapc.com/support/certification-exams/how-long-is-my-exam-voucher-valid), [https://www.aapc.com/support/testing-center-electronic-exams/how-will-i-schedule-my-exam-at-the-testing-center](https://www.aapc.com/support/testing-center-electronic-exams/how-will-i-schedule-my-exam-at-the-testing-center), [https://www.aapc.com/certifications/cpc/taking-the-cpc-exam](https://www.aapc.com/certifications/cpc/taking-the-cpc-exam).
  - `authorization_id` string — internal key `AUTH-CPC-2026-4831`.
  - `eligibility_id` string — program-issued eligibility/voucher number printed in the Notice to Schedule and required by `begin_scheduling_session`; seed `AAPC-CPC-2026-4831`.
  - `candidate_profile_id` string — FK to CandidateProfile.
  - `exam_code` string — `CPC`.
  - `exam_name` string — `Certified Professional Coder (CPC)`.
  - `attempt` integer — the attempt this voucher row represents, `1` (of 2).
  - `attempts_total`, `attempts_used` int — `2`, `0`.
  - `book_format` string — copies the profile book selection.
  - `purchased_at`, `redeemed_at` datetime — `2025-09-02` and `2026-02-25` (scenario).
  - `valid_until` datetime — purchase date + 365 days (`2026-09-02`); booking outside it is refused [https://www.aapc.com/support/certification-exams/how-long-is-my-exam-voucher-valid](https://www.aapc.com/support/certification-exams/how-long-is-my-exam-voucher-valid).
  - `notice_sent_at` datetime — when the Notice to Schedule email was sent (`2026-02-26`, i.e. within one hour of redemption+book selection) [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams).
  - `status` string — effective lifecycle `available` → `scheduled` (while a confirmed appointment exists) → `used`/`expired`; `cancelled` if the voucher is forfeited (no-show). A `scheduled` or `expired` authorization cannot open a new booking.

- **TestCenter** *(direct; the approved proctoring site)* — the real **Galveston College Testing Center**, 4015 Avenue Q, Galveston, TX 77550, which proctors Meazure Learning exams for the community, is an official AAPC education-partner campus, and publishes its own test-center rules [https://gc.edu/students/testing-center/index.php](https://gc.edu/students/testing-center/index.php), [https://clep.collegeboard.org/test-center/galveston-college](https://clep.collegeboard.org/test-center/galveston-college), [https://gc.edu/news/galveston-college-medical-administration-program-is-official-education-partner-of-aapc/index.php](https://gc.edu/news/galveston-college-medical-administration-program-is-official-education-partner-of-aapc/index.php). AAPC in-person exams are hosted at Meazure Learning testing centers where all computer equipment is provided [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams).
  - `test_center_id` string — `MZC-GALVESTON-TX`.
  - `name` string — `Galveston College Testing Center`.
  - `network` string — `Meazure Learning Test Center Network` (1,400+ secure sites, 110 countries) [https://www.meazurelearning.com/exam-proctoring/test-center-proctoring](https://www.meazurelearning.com/exam-proctoring/test-center-proctoring).
  - `address_1` `4015 Avenue Q`; `city` `Galveston`; `state` `TX`; `postal_code` `77550`.
  - `phone` string — `(409) 944-1290`.
  - `timezone` string — `America/Chicago`; all session times are Central.
  - `operating_schedule` dict — per-day open/close from Galveston College: Monday–Tuesday 08:00–19:00; Wednesday–Friday 08:00–17:00; Saturday 08:00–12:00 on first and third Saturdays only [https://gc.edu/students/testing-center/index.php](https://gc.edu/students/testing-center/index.php).
  - `rules` list — local proctoring rules reproduced in review output: current valid photo ID required for all testing; cell phones/smart watches/electronics not permitted; coats/hats/food/drink not allowed; no test begins later than one hour before closing [https://gc.edu/students/testing-center/index.php](https://gc.edu/students/testing-center/index.php).

- **AppointmentSession** *(direct; live session inventory)* — a 4-hour CPC seat on the center's calendar; state transitions guarantee one seat serves one candidate.
  - `session_id` string — `sess_...` returned by `view_available_sessions`.
  - `test_center_id` string — FK to TestCenter.
  - `exam_code` string — `CPC`.
  - `appointment_date` string — YYYY-MM-DD within Mar 1 – May 31, 2026 (the candidate's preferred range) and inside voucher `valid_until`.
  - `start_time` string — local HH:MM; seeded only on operating days such that start is not later than close − 60 minutes and start + 240 minutes ≤ close [https://gc.edu/students/testing-center/index.php](https://gc.edu/students/testing-center/index.php).
  - `duration_minutes` integer — `240` (CPC: 100 questions in four hours) [https://www.aapc.com/certifications/cpc/taking-the-cpc-exam](https://www.aapc.com/certifications/cpc/taking-the-cpc-exam).
  - `status` string — `open`|`held`|`booked`|`unavailable`. Only `open` is selectable; `unavailable`/`booked` rows represent seats occupied by other candidates.

- **Appointment** *(direct; confirmed booking)* — output of the workflow; its confirmation notice must be printed and brought, and its recorded name must exactly match the candidate's photo ID [https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day](https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day).
  - `appointment_id` string; `confirmation_number` string — Meazure confirmation number seed, e.g. `ML-8842-1937` (new number on every reschedule).
  - `candidate_profile_id`, `authorization_id` strings — FKs.
  - `exam_code`, `exam_name` string — `CPC`, `Certified Professional Coder (CPC)`.
  - `test_center_id` string; `appointment_date` string; `start_time` string; `duration_minutes` int `240`; `book_format` string.
  - `status` string — `confirmed`|`rescheduled`|`cancelled`|`completed` (past confirmed date renders `completed`).
  - `confirmed_at` datetime; `confirmation_email_sent_at` datetime — Meazure sends a confirmation notice by email after registering [https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day](https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day).

- **EmailMessage** *(direct; scheduling emails)* — the program office's emails: one seeded inbound Notice to Schedule; `confirm_appointment`, `reschedule_appointment`, and `cancel_appointment` each create one outbound Meazure message.
  - `message_id`, `mailbox_owner`, `direction` (`inbound`|`outbound`), `from_name`, `from_address`, `to`, `subject`, `body`, `sent_at`, `read` bool. The Notice contains scheduling instructions, platform access information, testing-partner login details, and exam scheduling links, with credentials separate from the AAPC account [https://intercom.help/aapc-cf9f479c5207/en/articles/15851536-what-is-the-notice-to-schedule-email](https://intercom.help/aapc-cf9f479c5207/en/articles/15851536-what-is-the-notice-to-schedule-email).

4. **Tools** (9 tools; all grounded in the AAPC/Meazure flow "log in to AAPC → Purchases → locate exam purchase → registration → continue to the scheduling platform → select testing option and appointment" [https://intercom.help/aapc-cf9f479c5207/en/articles/15851532-how-do-i-schedule-my-aapc-certification-exam](https://intercom.help/aapc-cf9f479c5207/en/articles/15851532-how-do-i-schedule-my-aapc-certification-exam) and "enter the date range … choose a testing center location … select the available date/time option" [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams)).

- `view_notice_to_schedule_email` — **discover**. Read the seeded inbound Notice to Schedule (no `message_id`), or any scheduling email by `message_id`. Returns the full email (eligibility/voucher number, exam, book format, Meazure login email, scheduling link, voucher validity) and marks it read. Unknown id → `E_MESSAGE_NOT_FOUND`. (Mirrors AAPC guidance: "Use the link and login details provided in the email to schedule your exam." [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams))
- `begin_scheduling_session` — **gate/advance**. Params `eligibility_id` (voucher number from the Notice) and `email_address` (Meazure login email from the Notice). Resolves to an ExamAuthorization; unknown → `E_ELIGIBILITY_NOT_FOUND`; email mismatch → `E_NAME_MISMATCH`; past `valid_until` or not `available` → `E_AUTHORIZATION_EXPIRED`/`E_AUTHORIZATION_NOT_ACTIVE`. Success opens a 60-minute scheduling session and returns the voucher summary with candidate name and voucher validity. (Analogous to Meazure portal sign-in; the credentials in the Notice are separate from AAPC credentials [https://intercom.help/aapc-cf9f479c5207/en/articles/15851536-what-is-the-notice-to-schedule-email](https://intercom.help/aapc-cf9f479c5207/en/articles/15851536-what-is-the-notice-to-schedule-email).)
- `view_approved_test_sites` — **discover**. Requires a session. Given `location` (default `Galveston, TX`), `state` (`TX`), `exam_code` (`CPC`), `radius_miles` (default 60), returns approved Meazure Learning test centers that deliver CPC in the Houston/Galveston area (the seeded Galveston College site). No match → `E_NO_CENTERS`. No state change. (AAPC "Locate a testing center … enter your location, preferred exam date, and the distance you're willing to travel." [https://www.aapc.com/certifications/exams/locate](https://www.aapc.com/certifications/exams/locate))
- `view_available_sessions` — **discover**. Requires a session and an active voucher. Params `exam_code` (`CPC`), `test_center_id`, `from_date`/`to_date` (defaults: next calendar day → +90 days), which are clamped to the candidate's preferred spring 2026 range and the voucher `valid_until`; entirely outside → `E_OUTSIDE_WINDOW`. Returns only future sessions on operating days whose 240-minute block fits the center's closing rule; status per seat; none → `E_NO_SESSIONS`. No state change.
- `select_session` — **advance (hold) + review**. Requires session, active voucher, and an `open` session at the authorized center for CPC inside the voucher validity. If a confirmed appointment already exists for this voucher/attempt → `E_ALREADY_SCHEDULED` (only one attempt at a time [https://www.aapc.com/support/testing-center-electronic-exams/how-will-i-schedule-my-exam-at-the-testing-center](https://www.aapc.com/support/testing-center-electronic-exams/how-will-i-schedule-my-exam-at-the-testing-center)). Changes `open`→`held` (15-min hold), returns `hold_id` + review screen: exam, date/time, duration, center address, and AAPC test-day requirements — valid government-issued photo ID (driver's license, passport, state-issued ID; temporary/copies/paper/digital not permitted; name must exactly match the confirmation), approved code books, print-your-confirmation, arrive at least 30 minutes early, no electronics [https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day](https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day), [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs). Taken/occupied session → `E_SLOT_TAKEN`.
- `confirm_appointment` — **advance core state + verify**. Consumes `hold_id`; missing → `E_HOLD_NOT_FOUND`; consumed → `E_ALREADY_CONFIRMED`; expired → releases seat to `open`, `E_HOLD_EXPIRED`. Creates Appointment `confirmed` with a new `confirmation_number`, marks the session `booked`, writes the outbound Meazure Appointment Confirmation email (subject e.g. "AAPC Exam Confirmation"), sets voucher status `scheduled`. Returns appointment + email summary.
- `view_appointments` — **verify/review**. Requires session. Returns the candidate's Appointment records filtered by `status` (default `confirmed`). Past confirmed appointments appear `completed`. This is the "review the booking" step (AAPC: scheduled exam shows in the My AAPC app [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs)).
- `reschedule_appointment` — **recovery path**. Params `appointment_id`, `new_session_id`. Looks up the current confirmed appointment; none → `E_NOT_FOUND`. **Test-center reschedule/cancel policy**: free when the change is made more than 10 days before the scheduled date; **$25 fee, paid online to Meazure Learning**, when made between 9 and 2 days before; cannot reschedule or cancel less than 2 days before → `E_WINDOW_2DAY` [https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam](https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam). Target session must be `open`, CPC, inside voucher validity (`E_SLOT_TAKEN`/`E_OUTSIDE_WINDOW`). Success marks old appointment `rescheduled` and releases its seat, creates a new confirmed appointment with a new `confirmation_number`, and writes a fresh confirmation email; returns new appointment + fee notice.
- `cancel_appointment` — **recovery path**. Param `appointment_id`. Same cutoff/fee ladder as reschedule. Success marks the appointment `cancelled`, releases the seat to `open`, sets voucher status back to `available`, writes a Meazure cancellation email, returns cancelled appointment + fee notice. Inside 2 days → `E_WINDOW_2DAY` (candidate is told the only remaining outcome would be a no-show, which cancels the voucher) [https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam](https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam).

Representative source operations excluded as redundant/peripheral: buying/redeeming the voucher, AAPC membership renewal, eBook-vs-print book selection, ADA accommodation request, at-home Live Remote Proctor format scheduling, My AAPC results/areas-of-study, Practicode/apprenticeship, and AAPC Support contact [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams), [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs).

5. **State & Rules**
- **Voucher lifecycle (ExamAuthorization)**: `available` → `scheduled` when a confirmed Appointment exists for attempt 1 → `used` after the exam date passes (attempt consumed) → `expired` at `valid_until` (purchase + 365 days). Only `available`, unexpired vouchers may open a session and book; only one attempt may be scheduled at a time; the second attempt auto-becomes available only after first-attempt results release (out of scenario scope) [https://www.aapc.com/support/certification-exams/how-long-is-my-exam-voucher-valid](https://www.aapc.com/support/certification-exams/how-long-is-my-exam-voucher-valid), [https://www.aapc.com/support/testing-center-electronic-exams/how-will-i-schedule-my-exam-at-the-testing-center](https://www.aapc.com/support/testing-center-electronic-exams/how-will-i-schedule-my-exam-at-the-testing-center).
- **Session lifecycle (AppointmentSession)**: `open` → `held` (15-minute hold from `select_session`) → `booked` (`confirm_appointment`). Expired/refused holds release back to `open`; `unavailable` seats (other candidates' bookings) are never selectable.
- **Appointment lifecycle**: `confirmed` → `rescheduled` (superseded by a successor) or `cancelled` (voucher returns to `available`); a confirmed appointment whose date has passed and was never changed reports `completed`. Every change issues a new confirmation number and a Meazure email.
- **Reschedule/cancel ladder** (testing-center electronic exams, calendar-day basis): change requested >10 days before the original appointment → no fee; 9–2 days before → **$25 fee paid to Meazure Learning**; <2 days before → blocked (`E_WINDOW_2DAY`), because the remaining outcome would be a no-show, which cancels the voucher [https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam](https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam).
- **Window rules**: appointments must fall inside the candidate's preferred spring range (Mar 1 – May 31, 2026), which is itself clamped to voucher `valid_until` (2026-09-02); no booking after the voucher expires.
- **Center rules**: sessions exist only on center operating days and start times such that the 240-minute CPC block ends by closing and begins no later than one hour before closing [https://gc.edu/students/testing-center/index.php](https://gc.edu/students/testing-center/index.php). Session inventory is generated/verified live: a seat held by the candidate cannot be double-booked; previously booked seats read `unavailable`.
- **Clock seeding**: environment "now" = the Notice-to-Schedule arrival moment in late February 2026 (e.g., 2026-02-26). The March–May 2026 session inventory must already be present and browsable (only future sessions are returned). ID name-matching is test-day policy, reproduced in review text: name on the photo ID must exactly match the exam confirmation [https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day](https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day).

6. **Reference Data**
- **CPC exam composition** (18 rows; used to render exam facts on review screens and confirm AAPC's exam shape): Medical terminology 4, Anatomy 4, Compliance & regulatory 3, Coding guidelines 7, ICD-10-CM 5, HCPCS Level II 3, CPT 10000 6, 20000 6, 30000 6, 40000 6, 50000 6, 60000 6, Radiology 6, Pathology & lab 6, Medicine 6, E/M 6, Anesthesia 4, Cases 10 — total **100 questions**, **4 hours**, pass ≥ **70%** [https://www.aapc.com/certifications/cpc/taking-the-cpc-exam](https://www.aapc.com/certifications/cpc/taking-the-cpc-exam), [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs).
- **Approved code books & materials** (3 rows + rules): AMA CPT® Professional Edition (only allowed CPT; current year strongly recommended, preceding year permitted, one copy), ICD-10-CM (any publisher), HCPCS Level II (any publisher); handwritten notes only if they pertain to daily coding, tabs allowed for earmarking, one copy of each book [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs), [https://www.aapc.com/certifications/cpc/taking-the-cpc-exam](https://www.aapc.com/certifications/cpc/taking-the-cpc-exam).
- **Test-day requirements** (≈10 reminders; used in `select_session` review and confirmation emails): valid government-issued photo ID (driver's license, passport, state-issued ID; temporary/copies/paper/digital not permitted); first and last name on the ID must exactly match the exam confirmation; bring/print your confirmation notice; arrive at the location at least 30 minutes before start (late entrance not allowed); all computer equipment provided at the Meazure Learning center; cell phones/smart watches/electronic devices with an on/off switch prohibited; personal items/food/drink not allowed in the exam room; current-year code books strongly recommended; eBook selections must be finalized in the AAPC account at least 48 hours before the exam [https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day](https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day), [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs), [https://gc.edu/students/testing-center/index.php](https://gc.edu/students/testing-center/index.php).
- **Session inventory seed** (sample slots; implementer seeds `open`/`unavailable` rows across operating days in Mar–May 2026, Central time, 240 minutes, start + 240 ≤ close): 2026-03-02 Mon 08:30 open; 2026-03-02 Mon 12:30 open; 2026-03-03 Tue 08:30 open; 2026-03-03 Tue 12:30 unavailable; 2026-03-07 Sat 08:00 open (first Saturday); 2026-03-09 Mon 08:30 open; 2026-03-10 Tue 12:30 open; 2026-03-13 Fri 08:30 unavailable; 2026-03-21 Sat 08:00 open (third Saturday); 2026-04-06 Mon 08:30 open; 2026-04-13 Mon 12:30 open; 2026-04-20 Mon 08:30 open; 2026-05-04 Mon 08:30 unavailable; 2026-05-15 Fri 08:30 open; 2026-05-29 Fri 08:30 open. Voucher validity clamp 2026-09-02 [https://gc.edu/students/testing-center/index.php](https://gc.edu/students/testing-center/index.php).

7. **Response Examples**
- **`view_notice_to_schedule_email`** (success; composed from AAPC/Meazure Notice-to-Schedule wording [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams), [https://intercom.help/aapc-cf9f479c5207/en/articles/15851536-what-is-the-notice-to-schedule-email](https://intercom.help/aapc-cf9f479c5207/en/articles/15851536-what-is-the-notice-to-schedule-email)):
```json
{ "message": {
    "message_id": "msg_nts_4831",
    "direction": "inbound",
    "from_name": "Meazure Learning (on behalf of AAPC)",
    "from_address": "notices@meazurelearning.com",
    "to": "abegail.okafor@example.com",
    "subject": "Notice to Schedule – AAPC Certified Professional Coder (CPC) Exam",
    "sent_at": "2026-02-26T09:02:00-06:00",
    "read": true,
    "body": "Dear Abegail Okafor,\n\nYour electronic exam voucher for the AAPC Certified Professional Coder (CPC) exam has been redeemed and applied to your AAPC account. Voucher number: AAPC-CPC-2026-4831. Exam format: Testing center. Book selection: Print books.\n\nUse the link and login details below to schedule your exam through Meazure Learning. These login credentials are separate from your AAPC account credentials.\n  Scheduling link: https://schedule.meazurelearning.com/aapc\n  Login email: abegail.okafor@example.com\n\nYour exam voucher is valid for one year from the purchase date. You may schedule one exam attempt at a time. When scheduling a testing-center exam, enter the date range of when you would like to take your exam, choose a testing center location near you, and select the available date/time option you prefer.\n\nIf you do not receive your Notice to Schedule, contact AAPC Support." } }
```
- **`begin_scheduling_session`** (success):
```json
{ "session": { "token": "sess_2f7a91", "expires_at": "2026-02-26T10:10:00-06:00" },
  "authorization": {
    "authorization_id": "AUTH-CPC-2026-4831",
    "eligibility_id": "AAPC-CPC-2026-4831",
    "exam_code": "CPC",
    "exam_name": "Certified Professional Coder (CPC)",
    "candidate_name": "Abegail Okafor",
    "book_format": "print",
    "attempt": "1 of 2",
    "valid_until": "2026-09-02T23:59:59-05:00",
    "status": "available" } }
```
- **`view_approved_test_sites`** (success):
```json
{ "exam_code": "CPC",
  "test_centers": [ {
    "test_center_id": "MZC-GALVESTON-TX",
    "name": "Galveston College Testing Center",
    "network": "Meazure Learning Test Center Network",
    "address_1": "4015 Avenue Q",
    "city": "Galveston", "state": "TX", "postal_code": "77550",
    "phone": "(409) 944-1290",
    "timezone": "America/Chicago" } ] }
```
- **`view_available_sessions`** (success; spring 2026 window [https://www.aapc.com/certifications/exams](https://www.aapc.com/certifications/exams)):
```json
{ "exam_code": "CPC", "duration_minutes": 240,
  "test_center": { "name": "Galveston College Testing Center", "address_1": "4015 Avenue Q", "city": "Galveston", "state": "TX", "postal_code": "77550" },
  "authorization_window": { "preferred_from": "2026-03-01", "preferred_to": "2026-05-31", "valid_until": "2026-09-02T23:59:59-05:00" },
  "sessions": [
    { "session_id": "sess_0302a", "appointment_date": "2026-03-02", "start_time": "08:30", "duration_minutes": 240, "status": "open" },
    { "session_id": "sess_0302b", "appointment_date": "2026-03-02", "start_time": "12:30", "duration_minutes": 240, "status": "open" },
    { "session_id": "sess_0303a", "appointment_date": "2026-03-03", "start_time": "08:30", "duration_minutes": 240, "status": "open" },
    { "session_id": "sess_0307a", "appointment_date": "2026-03-07", "start_time": "08:00", "duration_minutes": 240, "status": "open" },
    { "session_id": "sess_0310b", "appointment_date": "2026-03-10", "start_time": "12:30", "duration_minutes": 240, "status": "unavailable" } ] }
```
- **`select_session`** (success; review carries AAPC exam-day reminders [https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day](https://www.aapc.com/certifications/exams/what-to-expect-on-exam-day), [https://www.aapc.com/resources/cpc-exam-faqs](https://www.aapc.com/resources/cpc-exam-faqs)):
```json
{ "hold_id": "hold_6c4d02",
  "review": {
    "candidate_name": "Abegail Okafor",
    "exam": "Certified Professional Coder (CPC)",
    "appointment_date": "2026-03-02", "start_time": "08:30",
    "duration": "4 hours (100 multiple-choice questions)",
    "book_format": "print",
    "test_center": "Galveston College Testing Center, 4015 Avenue Q, Galveston, TX 77550",
    "timezone": "America/Chicago",
    "test_day_reminders": [
      "Bring a valid, non-expired government-issued photo ID (driver's license, passport, or state-issued ID). Temporary, copies, paper, or digital IDs are not permitted.",
      "The first and last name on your ID must exactly match your exam confirmation.",
      "Print your confirmation notice and bring it with you.",
      "Arrive at least 30 minutes before your appointment; late entrance is not allowed.",
      "Approved code books: AMA CPT Professional Edition, your choice of ICD-10-CM, and HCPCS Level II (one copy each).",
      "Electronic devices with an on/off switch (phones, smart watches, tablets) are not permitted in the exam room.",
      "All computer equipment is provided at the Meazure Learning testing center." ] } }
```
- **`confirm_appointment`** (success):
```json
{ "appointment": {
    "appointment_id": "apt_20260302",
    "confirmation_number": "ML-8842-1937",
    "exam_code": "CPC", "exam_name": "Certified Professional Coder (CPC)",
    "appointment_date": "2026-03-02", "start_time": "08:30", "duration_minutes": 240,
    "book_format": "print",
    "test_center": { "name": "Galveston College Testing Center", "address_1": "4015 Avenue Q", "city": "Galveston", "state": "TX", "postal_code": "77550" },
    "status": "confirmed", "confirmed_at": "2026-02-26T09:12:00-06:00" },
  "email": { "message_id": "msg_conf_20260302", "direction": "outbound", "from_name": "Meazure Learning", "from_address": "notices@meazurelearning.com", "subject": "AAPC Exam Confirmation", "sent_at": "2026-02-26T09:12:00-06:00" } }
```
- **`reschedule_appointment`** (success, >10 days → no fee; new confirmation):
```json
{ "appointment": {
    "appointment_id": "apt_20260406",
    "confirmation_number": "ML-5520-8714",
    "exam_code": "CPC", "exam_name": "Certified Professional Coder (CPC)",
    "appointment_date": "2026-04-06", "start_time": "08:30", "duration_minutes": 240,
    "test_center": { "name": "Galveston College Testing Center", "address_1": "4015 Avenue Q", "city": "Galveston", "state": "TX", "postal_code": "77550" },
    "status": "confirmed", "confirmed_at": "2026-02-26T09:30:00-06:00" },
  "fee_notice": { "reschedule_fee_usd": 0, "description": "No fee applies because this change was made more than 10 days before the original appointment." },
  "email": { "message_id": "msg_resched_20260406", "direction": "outbound", "from_name": "Meazure Learning", "subject": "AAPC Exam Confirmation", "sent_at": "2026-02-26T09:30:00-06:00" } }
```
- **`cancel_appointment`** refusal inside the 2-day cutoff (policy quoted from AAPC [https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam](https://www.aapc.com/certifications/exams/reschedule-or-cancel-an-exam)):
```json
{ "error": { "code": "E_WINDOW_2DAY",
  "message": "Electronic exams taken at a testing center cannot be rescheduled or canceled less than 2 days in advance. If you do not attend, the exam is recorded as a no-show and your exam voucher will be canceled." } }
```