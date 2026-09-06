# Pearson VUE Candidate Portal — California ECU (Electrician Certification) Exam Scheduling

## 1. Direction
A faithful reproduction of the **Pearson VUE test-taker scheduling portal** (client code `CPSHR`) used by candidates of the California **Electrician Certification Unit (ECU)** — Division of Labor Standards Enforcement (DLSE) / Department of Industrial Relations (DIR) — to schedule **General Electrician** certification exams at the **Pearson Professional Center – Fresno (7555 N. Palm Avenue, Suite 205)**. It fills the "government licensing exam scheduling" gap by reproducing a real high-stakes exam-booking system whose inputs are a DLSE eligibility release, a Pearson VUE **Authorization to Test (ATT)** email, and an open test-center appointment calendar, and whose outputs are confirmed appointments plus vendor confirmation email records.

## 2. Overview
The environment models Mario's side of the ECU exam pipeline after the state has approved his application and **released eligibility**:
1. **DLSE/DIR** approves his electrician certification application and mails the eligibility notice — this starts a strict **one-year window** (DIR test-info page).
2. **CPS HR Consulting** (the program administrator) forwards his record to Pearson VUE; within 1–2 business days **Pearson VUE releases the ATT email** to Mario from `PearsonVUEConfirmation@e.pearson.com`, containing his **Client Candidate ID** and instructions to create a Pearson VUE web account and schedule (Pearson ECU page; DIR test-info page; CIB).
3. Mario signs up for a **Pearson VUE candidate profile** (exact First/Last name as on his ID), signs in, finds the Fresno **Pearson Professional Center**, browses **open appointment slots** for the **General Electrician** exam (100 questions, 4 h 30 min, 70% to pass) that fall inside his one-year ATT validity window, selects a slot, and **confirms the booking** — which creates the Appointment record and drops a **Pearson VUE Appointment Confirmation** email into his mailbox as a record.

Core resources: `candidate_profile`, `authorization` (ATT/eligibility), `test_center`, `appointment_slot`, `appointment`, and `email_message` (mailbox records: the inbound ATT and outbound confirmations).

## 3. Entities

### 3.1 `candidate_profile` — Pearson VUE web account
Created by the candidate via the portal's *Create account* flow before scheduling is possible ("All candidates must create a Pearson VUE web account, username, and password to schedule an examination" — [DIR ECU test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm); [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)). Name rule: "The First Name and Last Name that you use to create your account must match EXACTLY the First Name and Last Name on the ID that is presented on test day" ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)).

| field | type | constraints / default | description |
|---|---|---|---|
| `profile_id` | string (UUID) | PK, generated | Internal Pearson account id. |
| `client_candidate_id` | string | required on sign-up if ATT already released | The Client Candidate ID read from the ATT email; used to attach the DLSE/CPS HR eligibility record to the account ("have your Client Candidate ID, as listed in your Authorization to Test email, ready" — [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html), Contact us). |
| `first_name` | string | required; immutable after creation; must match ID exactly | Profile first name ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html); support: "You cannot change your First name, Last name, or Username" — [Pearson Support](https://support.pearson.com/languages/s/article/Update-personal-information)). |
| `last_name` | string | required; immutable | Same exact-match rule. |
| `email` | string (email) | required; must equal address the ATT was sent to | Receives all Pearson VUE correspondence; "keep your email address up to date… and don't forget to list us as an approved sender" ([Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)). |
| `date_of_birth` | date | required; used with name to match the record supplied by CPS HR | Application instructions require DOB and driver's-license number on the state form ([DIR application instructions](https://www.dir.ca.gov/dlse/ecu/ElectricianApplicationInstructions.html)). |
| `username` | string | required, unique | Portal login username ("create a Pearson VUE web account, username, and password" — [DIR CIB](https://www.dir.ca.gov/dlse/ecu/CandidateInfoBulletin.htm)). |
| `password_hash` | string | required | Password stored hashed. |
| `security_question_id` | int | required | Chosen from Pearson's security-question list (see Reference Data) ([Zscaler Pearson VUE Account Creation Guide](https://www.zscaler.com/resources/brochures/zscaler-pearson-vue-account-creation-guide.pdf): "Create a Username, Password, and answer the Security Question"). |
| `security_answer` | string | required | Answer. |
| `address_1`, `city`, `state`, `postal_code`, `country` | string | required for profile completeness | Standard profile/address fields captured at sign-up (Pearson Registration-Manager profile fields: First Name, Last Name, Email, Country, Address 1, City, State, Postal Code — [Pearson VUE Create a candidate account guide](https://testcenterguides.pearsonvue.com/ENU_TCInstallGuide/Create_a_Candidate_Account.htm)). |
| `created_at` | datetime | generated | Account creation time. |
| `status` | enum | `active` | `active` for this phase. |

### 3.2 `authorization` — DLSE eligibility / Pearson ATT record
Represents the one-year authorization behind "released eligibility." Grounding: "Your examination(s) must be taken within one year from the date of your eligibility notice" ([DIR ECU test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)); "Eligible candidates will receive an **Authorization to Test email**… with instructions on how to create an online account and how to schedule an exam appointment" ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)); "our website will prevent you from scheduling outside of your eligibility window" ([Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)).

| field | type | constraints / default | description |
|---|---|---|---|
| `authorization_id` | string (UUID) | PK | Internal id. |
| `client_candidate_id` | string | matches ATT | Key linking to candidate profile. |
| `candidate_profile_id` | FK | nullable until account created | Set when the account is created with matching name/DOB/email. |
| `exam_code` | enum | `GE` for Mario | Certification classification authorized (see Reference Data). |
| `eligibility_notice_date` | date | required | Date on the DLSE eligibility notice; starts the one-year clock ([DIR ECU test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)). |
| `att_released_at` | datetime | seed: eligibility_notice_date + 1–2 business days | Pearson releases the ATT 1–2 business days after the DLSE notice ([DIR ECU test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)). |
| `valid_from` | date | = eligibility_notice_date | Window start. |
| `expires_at` | datetime | = eligibility_notice_date + 1 year | Window end; portal blocks scheduling after this ([Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)). |
| `status` | enum | `released` → `active` after account link | State machine in §6. |
| `languages` | string[] | default `["English","Spanish"]` | "The test is also available in Spanish" ([ECU FAQ](https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm)). |

### 3.3 `test_center` — Pearson Professional Center, Fresno
The appointment calendar host. Authentic record: "Pearson Professional Center, 7555 N. Palm Avenue, Suite 205, Fresno, CA 93711", phone **(559) 449-0986** ([MapQuest listing](https://www.mapquest.com/us/california/pearson-professional-center-351699134); [Apple Maps](https://maps.apple.com/place?place-id=I8B236CF919641B2B); [EasyNCLEX center list](https://www.easynclex.com/locations/test-centers-in-california.html); [CA Peer Certification exam locations](https://www.capeercertification.org/exam-locations/)). Hours from public listing: weekdays ~9:00–18:00 (MapQuest: "Sun Closed Mon 9 am - 6 pm Tue 9 am - 6 pm…"). Pearson test centers are also authorized for ECU exams: "Exams are administered at Pearson test centers" ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)).

| field | type | constraints / default | description |
|---|---|---|---|
| `test_center_id` | string | PK, generated | e.g., `PPC-FRESNO-CA`. |
| `name` | string | `Pearson Professional Center – Fresno` | Center display name. |
| `address_1` | string | `7555 N. Palm Avenue, Suite 205` | Street (see listing sources above). |
| `city` | string | `Fresno` | |
| `state` | string | `CA` | |
| `postal_code` | string | `93711` | |
| `phone` | string | `(559) 449-0986` | Center phone. |
| `timezone` | string | `America/Los_Angeles` | All appointment times expressed in this zone. |
| `operating_days` | enum[] | seed, e.g., Mon–Sat | Days the center books exams (seed calendar; consistent with ~9–6 weekday listing). |
| `operating_hours` | {open, close} | seed `09:00`–`18:00` | Appointments must end by close (a 4 h 30 min General Electrician exam therefore only starts ≤ 13:30 unless the center's day extends later). |

### 3.4 `appointment_slot` — open seat on the Fresno calendar
Represents what the scheduler shows as available ("The Pearson VUE scheduling system shows all available appointment times for the test center" — [ABFAS Exam Scheduling Guide](https://www.abfas.org/docs/default-source/abfas-documents/exam-scheduling-instructions.pdf)). Seed data only — no public API publishes the live Fresno ECU calendar, so the environment generates a realistic open calendar.

| field | type | constraints / default | description |
|---|---|---|---|
| `slot_id` | string (UUID) | PK | |
| `test_center_id` | FK | Fresno | |
| `exam_code` | enum | `GE` | Slots are per exam classification (a center delivers the program's exams — [Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html): "Test centers vary in terms of the days and times they're open and the exams they deliver"). |
| `appointment_date` | date | > today; ≤ today + horizon (seed ~30 days) | Calendar date. |
| `start_time` | time | start such that start + exam duration fits operating hours | Local time of the appointment. |
| `duration_minutes` | int | exam default (General Electrician = 270) | From exam classification table ([DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)). |
| `status` | enum | `open` / `held` / `confirmed` / `unavailable` | Lifecycle in §6. |

### 3.5 `appointment` — confirmed booking
Result of the confirm step; verified under "Upcoming Appointments"; drives the confirmation email. Grounding for the existence of this artifact: "Select the exam you'd like to reschedule or cancel from **Upcoming Appointments**. You will receive an email confirming any changes to your appointment… Don't forget to click **Confirm Reschedule** on the final screen" ([Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)).

| field | type | constraints / default | description |
|---|---|---|---|
| `appointment_id` | string (UUID) | PK | |
| `confirmation_number` | string | generated; unique; numeric | Pearson-style appointment/confirmation number shown in the portal and confirmation email. |
| `candidate_profile_id` | FK | | Account holder. |
| `authorization_id` | FK | | The ATT used to book. |
| `exam_code` | enum | `GE` | Exam booked. |
| `test_center_id` | FK | Fresno PPC | |
| `appointment_date` | date | within authorization window | Portal blocks outside-window scheduling ([Pearson FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)). |
| `start_time` | time | | |
| `duration_minutes` | int | 270 | |
| `status` | enum | `confirmed` / `rescheduled` / `cancelled` / `completed` | Lifecycle §6. |
| `confirmed_at` | datetime | generated | |
| `confirmation_email_sent_at` | datetime | = confirmed_at | Confirmation email is sent at booking. |

### 3.6 `email_message` — mailbox records (vendor messages)
Messages that "arrive as records": the inbound **ATT email** (seeded at environment start) and the outbound **Appointment Confirmation** email (created on confirm/reschedule/cancel). Fields follow the generic mailbox record shape used by the suite.

| field | type | constraints / default | description |
|---|---|---|---|
| `message_id` | string (UUID) | PK | |
| `mailbox_owner` | string | Mario's email | |
| `from_address` | string | `PearsonVUEConfirmation@e.pearson.com` | Official sender of the ATT and confirmations: "Eligible candidates will receive an Authorization to Test email from PearsonVUEConfirmation@e.pearson.com" ([DIR CIB](https://www.dir.ca.gov/dlse/ecu/CandidateInfoBulletin.htm); [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html) shows `PearsonVUEConfirmation@pearson.com`). |
| `from_name` | string | `Pearson VUE` | Display name. |
| `subject` | string | seeded / generated | ATT: e.g., "Authorization to Test – California Electrician Certification (General Electrician)". Confirmation: e.g., "Pearson VUE Appointment Confirmation". |
| `body` | text | seeded / generated | Full message text (see Response Examples). |
| `sent_at` | datetime | seed: att_released_at / generated at confirm | |
| `direction` | enum | `inbound` / `outbound` | ATT is inbound to Mario's mailbox; confirmations are sent by Pearson. |

## 4. Tools

All tools emulate portal actions in the Pearson VUE web scheduler for program client `CPSHR` (portal base `wsr.pearsonvue.com/testtaker`, per the ECU "Create an account"/"Log in" links on the [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)). Tool surface = 11 tools (≤ 30). Excluded as redundant/peripheral to the phase's core use cases: phone scheduling (866-302-9666 is a telephone path, not a web tool — [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)), password/username recovery, account merge, "My Receipts"/payments (ECU exam fees are paid to DIR, not at the Pearson portal — [ECU FAQ](https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm)), profile editing, and candidate self-service score/print (post-exam).

### 4.1 `create_candidate_profile`
- **Core use case:** create Mario's Pearson VUE candidate profile (first step — account is prerequisite to scheduling).
- **Parameters:** `first_name` (str, required), `last_name` (str, required), `date_of_birth` (date, required), `email` (str, required — must match the email the ATT was sent to), `client_candidate_id` (str, required — from ATT email), `username` (str, required), `password` (str, required, min 8 chars), `security_question_id` (int, required), `security_answer` (str, required), `country` (str, default `United States`), `address_1` (str), `city` (str), `state` (str), `postal_code` (str).
- **Behavior:** Validates first/last name against the pending `authorization` record (same `client_candidate_id`, name, DOB, email). If matched, creates `candidate_profile` and flips the authorization to `active`, linking `candidate_profile_id`. If the name differs from the DLSE/CPS HR record, the portal cannot attach the ATT → error. Mirrors: "All candidates must create a Pearson VUE web account… to schedule an examination" ([DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)) and name-exact-match rule ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)).
- **Returns:** created profile summary + the now-linked authorization (exam, validity window).
- **Errors:** `E_EMAIL_MISMATCH` (email not on the ATT authorization), `E_NAME_MISMATCH` ("name must match your identification exactly"), `E_USERNAME_TAKEN`, `E_CANDIDATE_NOT_FOUND` (no released authorization for this Client Candidate ID).

### 4.2 `log_in`
- **Core use case:** sign in to the portal to schedule.
- **Parameters:** `username`, `password`.
- **Behavior:** Validates credentials; returns session token + dashboard snapshot.
- **Returns:** session + `view_dashboard` payload.
- **Errors:** `E_BAD_CREDENTIALS`.

### 4.3 `view_dashboard`
- **Core use case / verify:** shows "Upcoming Appointments" and the authorized exam — portal analog of the candidate home page.
- **Parameters:** none (uses session).
- **Behavior:** Lists profile, active authorizations (exam, eligibility/expiry dates), and confirmed/cancelled appointments with confirmation numbers.
- **Returns:** dashboard object (see Response Examples).
- **Errors:** `E_NOT_AUTHENTICATED`.

### 4.4 `view_authorization`
- **Core use case / verify:** confirm the ATT validity window before picking a date; ensures booking lands inside the one-year window.
- **Parameters:** `authorization_id` optional (defaults to the active one).
- **Behavior:** Returns the ATT/eligibility detail: exam code/name, `eligibility_notice_date`, `valid_from`, `expires_at`, languages, and note "exams must be taken within one year from the date of your eligibility notice" ([DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)).
- **Errors:** `E_AUTHORIZATION_NOT_ACTIVE`.

### 4.5 `find_test_centers`
- **Core use case:** the portal's *Find a test center* step (portal link "Find a test center" — [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)).
- **Parameters:** `city` (str, default `Fresno`), `state` (str, default `CA`), `country` (str, default `United States`), `exam_code` (enum, default `GE`).
- **Behavior:** Returns test centers delivering `exam_code` in the area (environment seeds the Fresno PPC). Candidates "can select up to three test centers to compare appointment availability" ([Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)) — modeled by accepting an optional `test_center_ids[]` later; the scenario uses the single Fresno center.
- **Returns:** list of `test_center` summaries.
- **Errors:** `E_NO_CENTERS` (none deliver the exam in that area).

### 4.6 `view_available_appointments`
- **Core use case:** "view available General Electrician exam seats."
- **Parameters:** `exam_code` (enum, default `GE`), `test_center_id` (FK, default Fresno), `from_date` (date, default tomorrow), `to_date` (date, default +30 days), `language` (enum, default `English`).
- **Behavior:** Clamps the requested range to the intersection of [from_date, to_date] and the authorization's `valid_from`..`expires_at` — "our website will prevent you from scheduling outside of your eligibility window" ([Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)). Returns only `open` slots on center operating days whose start+duration fit center hours, grouped by date with available start times.
- **Returns:** `{center, exam, date_ranges_shown, slots: [{slot_id, appointment_date, start_time, duration_minutes, status}]}`.
- **Errors:** `E_NO_ACTIVE_AUTHORIZATION`, `E_OUTSIDE_WINDOW` (from/to entirely outside eligibility), `E_NO_SLOTS`.

### 4.7 `select_appointment`
- **Core use case:** "select an appointment within his one-year eligibility window."
- **Parameters:** `slot_id` (FK, required), `language` (enum, default `English`).
- **Behavior:** Validates slot is `open`, belongs to the authorized exam at an allowed center, starts no earlier than the eligibility window. Transitions slot `open → held` and returns a **review screen** with the appointment details plus required test-day information (two original unexpired IDs, names must match, arrive at least 30 minutes early, 30-minute grace period, no personal items — [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)) and the 48-hour reschedule/cancel notice.
- **Returns:** `appointment_review` object with `hold_id`, exam, center, date/time, duration, policies.
- **Errors:** `E_SLOT_TAKEN` (open→held race or already held/confirmed), `E_OUTSIDE_WINDOW`.

### 4.8 `confirm_appointment`
- **Core use case:** "confirm the booking."
- **Parameters:** `hold_id` (FK, required).
- **Behavior:** Finalizes the hold: creates `appointment` (status `confirmed`), issues `confirmation_number`, flips slot `held → confirmed`, and writes an outbound `email_message` — the **Pearson VUE Appointment Confirmation** (mirrors: "You will receive an email confirming any changes to your appointment… click **Confirm…** on the final screen to ensure your changes have been saved" — [Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)). Appointment date/time are locked in; the slot is no longer available to others.
- **Returns:** appointment record + `confirmation_number`.
- **Errors:** `E_HOLD_EXPIRED` (hold timed out → slot released), `E_ALREADY_CONFIRMED`.

### 4.9 `view_appointments`
- **Core use case / verify effect:** read the confirmed booking back.
- **Parameters:** `status` (enum filter, default `confirmed`).
- **Behavior:** Lists the candidate's appointments under "Upcoming Appointments" with confirmation number, exam, date/time, center, status.
- **Returns:** array of `appointment`.
- **Errors:** `E_NOT_AUTHENTICATED`.

### 4.10 `reschedule_appointment`
- **Core use case:** recovery path (candidate may need to move a confirmed seat).
- **Parameters:** `appointment_id`, `new_slot_id`.
- **Behavior:** Only allowed when the new slot is `open` and the appointment start is **≥ 48 hours away**: "You must reschedule or cancel your appointment at least 48 hours prior to your scheduled exam time to avoid forfeiting your exam fees" ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)); inside 48 hours the option disappears. Cancels the old appointment (status `rescheduled`), releases the old slot to `open`, creates a new appointment at the new slot, and emails a change confirmation ([Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)).
- **Returns:** new appointment record.
- **Errors:** `E_WINDOW_48H` ("reschedule/cancel must occur at least 48 hours prior to the scheduled exam time"), `E_SLOT_TAKEN`, `E_OUTSIDE_WINDOW`.

### 4.11 `cancel_appointment`
- **Core use case:** recovery path.
- **Parameters:** `appointment_id`.
- **Behavior:** Allowed ≥ 48 hours before start per the same rule; sets appointment `cancelled`, slot back to `open`, email confirmation of cancellation. Inside 48 hours → `E_WINDOW_48H` and note that no-show forfeits fees ("Late arrivals may not be admitted and may forfeit exam fees" — [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html); no-show forfeits all paid fees per [ECU FAQ](https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm)).
- **Errors:** `E_WINDOW_48H`, `E_NOT_FOUND`.

## 5. State & Rules

### 5.1 Lifecycles
**Authorization:** `released` (seeded — ATT email present, no account) → `active` (profile created and linked) → `expired` (past `expires_at`, one year after the DLSE eligibility notice — [DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)). A passed exam or lapse requires a new application and full $175 fee ([ECU FAQ](https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm)); out of scope for the phase but must block further booking once `expired`.

**Appointment slot:** `open` → `held` (via `select_appointment`, hold auto-expires e.g. after 15 min) → `confirmed` (via `confirm_appointment`); `held`/`confirmed` revert to `open` on hold-expiry / cancel / reschedule-release; `unavailable` for slots whose start falls inside another candidate's confirmed appointment (capacity model: one confirmed booking per slot).

**Appointment:** created `confirmed` → `cancelled` | `rescheduled` (superseded by a new appointment) → `completed` once the exam date/time has passed (no result handling in this phase; results and cards are DIR/CPS HR-side — [DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)).

### 5.2 Cross-entity rules
- **Account-to-Authorization matching:** ATT records are attached to profiles by `client_candidate_id` + exact first/last name + DOB + email. Mismatch blocks scheduling (name rule: [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html); DLSE application names must match the driver's license — [DIR application instructions](https://www.dir.ca.gov/dlse/ecu/ElectricianApplicationInstructions.html)).
- **Authorization gates scheduling:** every slot browse/book must reference an `active` authorization for that `exam_code`. A candidate books only exams he is authorized for ([Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html): "our website will prevent you from scheduling outside of your eligibility window").
- **One active appointment per slot:** a slot can be confirmed by only one candidate.
- **One confirmed appointment per authorization at a time** for this phase (Mario holds a single GE authorization).

### 5.3 Temporal rules
- **One-year window:** appointment date must be on or before `eligibility_notice_date + 1 year` ([DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)); the scheduler clamps/refuses outside it ([Pearson FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)).
- **ATT release cadence (seed):** `att_released_at` = eligibility notice + 1–2 business days ([DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)).
- **48-hour rule:** reschedule/cancel permitted only when now ≤ appointment start − 48 h ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html)).
- **Same-day arrival:** 30-minute grace period for late arrivals; late arrivals may not be admitted and may forfeit fees ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html); candidates are asked to arrive ~30 min early).
- **Slot-fit rule:** a slot is only schedulable if start + exam duration fits the center's operating day for `exam_code`.

## 6. Reference Data

### 6.1 ECU exam classifications (the exam the calendar serves)
Source: [DIR ECU test-info — "Number of questions and time for each category"](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm); pass score 70% ([DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm); [ECU FAQ](https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm)).

| exam_code | name | questions | time | pass |
|---|---|---|---|---|
| `GE` | General Electrician | 100 | 4 h 30 min | 70% |
| `RE` | Residential Electrician | 80 | 3 h 30 min | 70% |
| `FLS` | Fire/Life Safety Technician | 50 | 2 h 15 min | 70% |
| `VDV` | Voice, Data, Video Technician | 50 | 2 h 15 min | 70% |
| `NRLT` | Non-Residential Lighting Technician | 50 | 2 h 15 min | 70% |

Exams are computer-based, multiple choice, available in English and Spanish ([ECU FAQ](https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm)). Open-book with references supplied at the site / on screen (NEC 2023, NFPA 70E 2024, Cal/OSHA Pocket Guide for the Construction Industry 2022 for General Electrician — per the CIB-linked exam guides and candidate reporting on the 2026 format). These belong to the exam record (not exposed as a tool) so the confirm/review screens can show the correct duration and format.

### 6.2 Program fees (contextual reference; not charged in the portal)
Source: [ECU FAQ](https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm) and [DIR application instructions](https://www.dir.ca.gov/dlse/ecu/ElectricianApplicationInstructions.html): $175 = $75 administration + $100 exam fee (one exam), $275 (two), $375 (three); retest $100 after a 60-day wait; no-show forfeits fees; none refundable or transferable. Useful as immutable copy in messages/errors.

### 6.3 Test centers (seed: Fresno PPC as the sole deliverable center in the scenario)
Sources: [MapQuest](https://www.mapquest.com/us/california/pearson-professional-center-351699134), [Apple Maps](https://maps.apple.com/place?place-id=I8B236CF919641B2B), [EasyNCLEX](https://www.easynclex.com/locations/test-centers-in-california.html), [CA Peer Certification](https://www.capeercertification.org/exam-locations/). One canonical row:

| test_center_id | name | address | phone | timezone | operating_days | hours |
|---|---|---|---|---|---|---|
| `PPC-FRESNO-CA` | Pearson Professional Center – Fresno | 7555 N. Palm Avenue, Suite 205, Fresno, CA 93711 | (559) 449-0986 | America/Los_Angeles | Mon–Sat (seed; Mon–Fri 9–6 per listing) | 09:00–18:00 |

Seed open calendar: for each operating day across the next ~30 days, generate `open` slots for `GE` at start times consistent with the 4 h 30 min length fitting the day (e.g., 09:00 and 12:30 — representative, implementer-configurable); mark a realistic handful as already `confirmed`/`unavailable` (other candidates) so seat availability varies by date.

### 6.4 ID and test-day policy copy (shown on review/confirm and in the confirmation email)
Source: [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html) (Identification; Arrival time; Personal items): two forms of original, valid ID — primary government-issued with name/photo/signature, secondary with name+signature or name+recent photo; registered name must match ID exactly; 30-minute grace; no personal items (bags, notes, phones, watches, hats, coats, wallets, smart glasses).

### 6.5 Pearson security questions (dropdown at account creation)
Realistic Pearson-style list for `security_question_id` seeds: "What is your mother's maiden name?", "What was the name of your first pet?", "What is the name of the street you grew up on?", "What was the make and model of your first car?", "What is the name of your favorite teacher?", "What city were you born in?" (pattern attested in Pearson VUE account-creation guides, e.g., [Zscaler guide](https://www.zscaler.com/resources/brochures/zscaler-pearson-vue-account-creation-guide.pdf)).

### 6.6 Program contacts (copy for messages/footers)
Sources: [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html) / [DIR CIB](https://www.dir.ca.gov/dlse/ecu/CandidateInfoBulletin.htm): scheduling phone 866-302-9666 (Mon–Fri 7:00 a.m.–7:00 p.m. CT), program administrator CPS HR Consulting 855-298-4917 / ECUExams@cpshr.us, DLSE ECU (510) 286-3900 / ECUINFO@dir.ca.gov.

## 7. Response Examples

> Note: Pearson VUE's web scheduler is a JavaScript application with no public REST/OpenAPI contract, and the live Fresno ECU calendar is not published, so the API-shape examples below are **representative portal responses** built strictly from the documented copy, fields, and email sender/identity facts cited inline. Email text that is verbatim-eligible (sender, subject conventions, policy statements) quotes the source language.

### 7.1 Seed mailbox record — the ATT email (already delivered at environment start)
Grounding: sender `PearsonVUEConfirmation@e.pearson.com` ([DIR CIB](https://www.dir.ca.gov/dlse/ecu/CandidateInfoBulletin.htm)), content = instructions to create an account and schedule, Client Candidate ID present ([Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html), Contact us), eligibility one-year rule ([DIR test-info](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm)).

```json
{
  "message_id": "msg_att_8f3c1a",
  "mailbox_owner": "mario.ramirez@example.com",
  "direction": "inbound",
  "from_name": "Pearson VUE",
  "from_address": "PearsonVUEConfirmation@e.pearson.com",
  "to": "mario.ramirez@example.com",
  "subject": "Authorization to Test – California Electrician Certification (General Electrician)",
  "sent_at": "2026-10-20T09:12:00-07:00",
  "body": "Dear Mario Ramirez,\n\nYou are authorized to test for the California Electrician Certification examination. Your eligibility was approved by the Division of Labor Standards Enforcement (DLSE), Electrician Certification Unit (ECU). Your examination must be taken within one year from the date of your eligibility notice.\n\nYour Client Candidate ID is: 102948375\n\nTo schedule your exam appointment:\n1. Create a Pearson VUE web account at wsr.pearsonvue.com/testtaker (client code CPSHR) using the First Name and Last Name that match your ID EXACTLY, or log in if you already have an account.\n2. Schedule your General Electrician examination online, 24 hours a day.\n\nIf you need assistance, call 866-302-9666 (Monday–Friday, 7:00 a.m.–7:00 p.m. CT).\n\nSincerely,\nPearson VUE"
}
```

### 7.2 `create_candidate_profile` → response
```json
{
  "candidate_profile": {
    "profile_id": "prof_01J2K…",
    "client_candidate_id": "102948375",
    "first_name": "Mario",
    "last_name": "Ramirez",
    "email": "mario.ramirez@example.com",
    "username": "mario.ramirez.ge",
    "created_at": "2026-10-21T18:04:00-07:00",
    "status": "active"
  },
  "linked_authorization": {
    "authorization_id": "auth_GE_9d41",
    "exam_code": "GE",
    "exam_name": "General Electrician",
    "eligibility_notice_date": "2026-10-16",
    "valid_from": "2026-10-16",
    "expires_at": "2027-10-16T23:59:59-07:00",
    "status": "active",
    "languages": ["English", "Spanish"]
  }
}
```

### 7.3 `view_available_appointments` → response (seats for General Electrician at Fresno)
```json
{
  "exam_code": "GE",
  "exam_name": "General Electrician",
  "duration_minutes": 270,
  "test_center": {
    "test_center_id": "PPC-FRESNO-CA",
    "name": "Pearson Professional Center – Fresno",
    "address_1": "7555 N. Palm Avenue, Suite 205",
    "city": "Fresno", "state": "CA", "postal_code": "93711",
    "phone": "(559) 449-0986",
    "timezone": "America/Los_Angeles"
  },
  "authorization_window": { "valid_from": "2026-10-16", "expires_at": "2027-10-16T23:59:59-07:00" },
  "slots": [
    { "slot_id": "slot_0a1", "appointment_date": "2026-10-26", "start_time": "09:00", "duration_minutes": 270, "status": "open" },
    { "slot_id": "slot_0a2", "appointment_date": "2026-10-26", "start_time": "12:30", "duration_minutes": 270, "status": "open" },
    { "slot_id": "slot_0a3", "appointment_date": "2026-10-27", "start_time": "09:00", "duration_minutes": 270, "status": "unavailable" },
    { "slot_id": "slot_0a4", "appointment_date": "2026-11-02", "start_time": "09:00", "duration_minutes": 270, "status": "open" },
    { "slot_id": "slot_0a5", "appointment_date": "2026-11-02", "start_time": "12:30", "duration_minutes": 270, "status": "open" }
  ]
}
```

### 7.4 `select_appointment` → review screen (policy copy verbatim from [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html))
```json
{
  "hold_id": "hold_5f77",
  "review": {
    "exam": "General Electrician",
    "date": "2026-11-02",
    "start_time": "09:00",
    "duration": "4 hours 30 minutes",
    "test_center": "Pearson Professional Center – Fresno, 7555 N. Palm Avenue, Suite 205, Fresno, CA 93711",
    "language": "English",
    "important_reminders": [
      "You are required to present two forms of original (no photocopies), valid (unexpired) IDs; one form as a primary ID (government issued with name, photo, and signature) and one form as a secondary ID (with name and signature, or name and recent recognizable photo).",
      "The first and last name used to register must match exactly the first and last name on the IDs that are presented on test day.",
      "Please arrive early for your exam appointment. Pearson only allows a 30-minute grace period for late arrivals. Late arrivals may not be admitted and may forfeit exam fees.",
      "No personal items may be taken into the testing room.",
      "You must reschedule or cancel your appointment at least 48 hours prior to your scheduled exam time to avoid forfeiting your exam fees."
    ]
  }
}
```

### 7.5 `confirm_appointment` → confirmed booking + mailbox record
```json
{
  "appointment": {
    "appointment_id": "apt_7e1c",
    "confirmation_number": "7700 2841 5562 9104",
    "exam_code": "GE",
    "exam_name": "General Electrician",
    "appointment_date": "2026-11-02",
    "start_time": "09:00",
    "duration_minutes": 270,
    "test_center": {
      "name": "Pearson Professional Center – Fresno",
      "address_1": "7555 N. Palm Avenue, Suite 205",
      "city": "Fresno", "state": "CA", "postal_code": "93711"
    },
    "status": "confirmed",
    "confirmed_at": "2026-10-21T18:22:00-07:00"
  },
  "email": {
    "message_id": "msg_conf_7e1c",
    "direction": "outbound",
    "from_name": "Pearson VUE",
    "from_address": "PearsonVUEConfirmation@e.pearson.com",
    "subject": "Pearson VUE Appointment Confirmation",
    "sent_at": "2026-10-21T18:22:00-07:00"
  }
}
```

Confirmation email body (composed from the documented policy items; sender/subject conventions from [Pearson ECU page](https://www.pearsonvue.com/us/en/ecu.html) and [Pearson customer service FAQ](https://www.pearsonvue.com/us/en/test-takers/customer-service.html)):
```
Subject: Pearson VUE Appointment Confirmation

Dear Mario Ramirez,

Your appointment for the California Electrician Certification examination is confirmed.

Examination: General Electrician
Date: November 2, 2026
Time: 9:00 AM (arrive at least 30 minutes early)
Test Center: Pearson Professional Center – Fresno
             7555 N. Palm Avenue, Suite 205
             Fresno, CA 93711
             (559) 449-0986
Appointment Confirmation Number: 7700 2841 5562 9104

To be admitted you must present two forms of original, valid (unexpired) identification; one primary (government issued with name, photo, and signature) and one secondary (name and signature, or name and recent photo). The first and last name used to register must match exactly the first and last name on the IDs presented on test day.

Reschedule or cancel at least 48 hours before your scheduled exam time to avoid forfeiting your exam fees. If you have questions, call 866-302-9666 (Monday–Friday, 7:00 a.m.–7:00 p.m. CT).

Sincerely,
Pearson VUE
```

### 7.6 `view_dashboard` → candidate home
```json
{
  "candidate": { "profile_id": "prof_01J2K…", "first_name": "Mario", "last_name": "Ramirez", "email": "mario.ramirez@example.com" },
  "authorizations": [
    { "authorization_id": "auth_GE_9d41", "exam_code": "GE", "exam_name": "General Electrician",
      "expires_at": "2027-10-16T23:59:59-07:00", "status": "active" }
  ],
  "upcoming_appointments": [
    { "appointment_id": "apt_7e1c", "confirmation_number": "7700 2841 5562 9104", "exam_name": "General Electrician",
      "appointment_date": "2026-11-02", "start_time": "09:00",
      "test_center": "Pearson Professional Center – Fresno", "status": "confirmed" }
  ]
}
```

### 7.7 Error examples
```json
{ "error": { "code": "E_OUTSIDE_WINDOW",
  "message": "You may not schedule outside your eligibility window. Your authorization expires 2027-10-16." } }

{ "error": { "code": "E_WINDOW_48H",
  "message": "You must reschedule or cancel your appointment at least 48 hours prior to your scheduled exam time to avoid forfeiting your exam fees." } }

{ "error": { "code": "E_NAME_MISMATCH",
  "message": "The first and last name you use to create your account must match EXACTLY the first and last name on the ID that is presented on test day." } }
```

## Sources (authoritative basis)
- Pearson VUE ECU Certification Examinations page — [pearsonvue.com/us/en/ecu.html](https://www.pearsonvue.com/us/en/ecu.html) (ATT email, Client Candidate ID, name-exact-match, two-ID policy, 30-minute grace, 48-hour reschedule/cancel, personal items, 866-302-9666, test center delivery).
- DIR/DLSE ECU Test Taking Information — [dir.ca.gov/dlse/ecu/ecu_testinfo.htm](https://www.dir.ca.gov/dlse/ecu/ecu_testinfo.htm) (one-year rule, ATT sender, account creation, 24-hour online scheduling, 70% pass, exam question counts/times, content outline).
- DIR/DLSE Candidate Information Bulletin page — [dir.ca.gov/dlse/ecu/CandidateInfoBulletin.htm](https://www.dir.ca.gov/dlse/ecu/CandidateInfoBulletin.htm).
- DIR/DLSE Electrician Certification FAQ — [dir.ca.gov/dlse/ecu/ecu_faq.htm](https://www.dir.ca.gov/dlse/ecu/ecu_faq.htm) (fees $175/$275/$375, retest $100/60-day, ID, Spanish, computer-based multiple choice).
- DIR/DLSE Application instructions — [ElectricianApplicationInstructions.html](https://www.dir.ca.gov/dlse/ecu/ElectricianApplicationInstructions.html) (name/DOB on application, fee schedule, forfeiture rules).
- Pearson VUE Customer Service FAQ — [pearsonvue.com/us/en/test-takers/customer-service.html](https://www.pearsonvue.com/us/en/test-takers/customer-service.html) (scheduling/upcoming appointments/confirm-reschedule, eligibility window blocking, email confirmations, up-to-three-center comparison).
- Fresno Pearson Professional Center listings — [MapQuest](https://www.mapquest.com/us/california/pearson-professional-center-351699134), [Apple Maps](https://maps.apple.com/place?place-id=I8B236CF919641B2B), [EasyNCLEX](https://www.easynclex.com/locations/test-centers-in-california.html), [CA Peer Certification](https://www.capeercertification.org/exam-locations/) (7555 N. Palm Avenue, Suite 205, Fresno, CA 93711; (559) 449-0986; ~9:00–18:00 weekdays).
- Pearson account creation/profile guidance — [Zscaler Pearson VUE Account Creation Guide](https://www.zscaler.com/resources/brochures/zscaler-pearson-vue-account-creation-guide.pdf); [Pearson VUE Create a candidate account](https://testcenterguides.pearsonvue.com/ENU_TCInstallGuide/Create_a_Candidate_Account.htm); [Pearson Support — Update personal information](https://support.pearson.com/languages/s/article/Update-personal-information).
- Candidate-facing 2026 exam guide corroborating the Pearson VUE/CPS HR transition, format (100 questions, 4h30, 70%), on-screen NEC 2023/NFPA 70E/Cal-OSHA references, two-ID and 48-hour rules — [ultimateelectriciansguide.com](https://www.ultimateelectriciansguide.com/california-journeyman-electrician-exam/).