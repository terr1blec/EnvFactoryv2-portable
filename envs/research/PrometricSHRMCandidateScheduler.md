# Prometric SHRM-CP Candidate Scheduler (State College, PA)

## 1. Direction
A candidate-side reproduction of Prometric's online appointment scheduler for the SHRM-CP exam (program site `prometric.com/shrm`), where Ralph Bennett books an in-person seat at the State College, Pennsylvania Prometric test center. It fills the gap of a *second exam-vendor scheduling environment*: the sibling `CaliforniaEcuPearsonVueScheduler` covers Pearson VUE/CPS HR, while this environment covers Prometric/SHRM — and it begins exactly where a hypothetical SHRM application/eligibility portal (predecessor, like `DLSEElectricianCertificationPortal`) would end: the inbound Authorization-to-Test (ATT) email.

## 2. Overview
SHRM approves Ralph's SHRM-CP exam application and emails an **Authorization to Test (ATT) letter** containing his **Eligibility ID** and his **testing-window dates** (Dec. 1, 2026 – Feb. 15, 2027); the letter instructs him to schedule at `prometric.com/shrm` or by phone at 888.736.0134 [SHRM KB "How to schedule an in-person certification exam"; SHRM Certification FAQ; 2026 SHRM Certification Handbook]. Ralph then uses the scheduler: he verifies eligibility with the Eligibility ID plus the first four letters of his last name, locates an authorized Prometric test center near State College, browses live appointment-slot availability inside his window, places a hold on an open seat, and completes the appointment. The environment persists his **CandidateProfile**, the **AuthorizationToTest (ATT)** record, the **TestCenter**, seeded **AppointmentSlot** availability, his confirmed **Appointment** (with a 16-digit Prometric confirmation number), and **EmailMessage** records (the inbound SHRM ATT letter plus outbound Prometric confirmations). Core resources and their relation: *AuthorizationToTest* (gates what may be booked and when) → *AppointmentSlot* (seats owned by the *TestCenter*) → *Appointment* (the confirmed booking that consumes a slot and an authorization).

## 3. Entities

### CandidateProfile
Purpose: the seeded identity record of the single candidate (Ralph Bennett); Prometric requires the name used at scheduling to match the ID presented on test day and the name on the ATT/Eligibility record [Prometric SHRM page]. No tool creates or mutates it.

| field | type | constraints | default | description |
|---|---|---|---|---|
| profile_id | string | fixed `PROF-RB-001` | — | Internal candidate key. |
| first_name | string | exact; must match ATT | `Ralph` | First name as on the ATT letter and ID. |
| last_name | string | exact; first 4 letters used for login | `Bennett` | Last name as on the ATT letter and ID. |
| email | string | mailbox owner | `ralph.bennett@example.com` | Email that received the ATT and receives Prometric confirmations. |
| phone | string | — | `(814) 555-0167` | Contact phone captured in the Prometric profile. |
| created_at | string | ISO datetime | seeded | Profile creation time (pre-scenario). |

### AuthorizationToTest
Purpose: mirrors the ATT letter contents — Eligibility ID, exam, and window dates — and gates every scheduling operation. Only an `active` authorization whose window contains the appointment date can be booked [SHRM FAQ; SHRM KB schedule article; Prometric SHRM page "Your Eligibility ID is still required to schedule your exam"].

| field | type | constraints | default | description |
|---|---|---|---|---|
| authorization_id | string | fixed `ATT-SHRMCP-037642` | — | Internal ATT record key. |
| eligibility_id | string | format `SHRMAPP` + 6 digits | `SHRMAPP037642` | Eligibility ID printed at the top of the ATT letter; required by Prometric to schedule [SHRM KB special accommodations: "Eligibility ID format is SHRMAPP000000"; 2026 Handbook]. |
| candidate_profile_id | string | FK → CandidateProfile | `PROF-RB-001` | Owner of the authorization. |
| exam_code | string | `SHRMCP` (scenario) | `SHRMCP` | Exam authorized (SHRM-CP; sibling code `SHRMSCP` exists on the same Prometric program page). |
| exam_name | string | — | `SHRM Certified Professional (SHRM-CP)` | Display name. |
| testing_window_label | string | — | `December 1, 2026 – February 15, 2027 Testing Window` | Published window label shown in the ATT [SHRM Exam Options & Fees]. |
| valid_from | string | ISO date | `2026-12-01` | Window open date; earliest schedulable date. |
| expires_at | string | ISO datetime | `2027-02-15T23:59:59-05:00` | Window close; no appointment can end after this. |
| att_issued_at | string | ISO datetime | `2026-11-24T10:02:00-05:00` | When SHRM emailed the ATT (≈ within 10 business days of approval [2026 Handbook]). |
| status | string | `active` \| `expired` | `active` | Becomes `expired` after `expires_at`, blocking scheduling. |

### TestCenter
Purpose: the physical Prometric center that owns the appointment calendar and enforces operating days/hours on slot start times. Seeded as the real State College, PA Prometric site [Prometric locator / DSST listing / Waze/BBB listing].

| field | type | constraints | default | description |
|---|---|---|---|---|
| test_center_id | string | fixed | `PTC-STATE-COLLEGE-PA` | Stable center identifier. |
| name | string | — | `Prometric Test Center` | Display name. |
| facility_name | string | — | `Calder Square II` | Building name used in directions. |
| address_1 | string | — | `204 E Calder Way, Suite 206 A&B` | Street address. |
| city | string | — | `State College` | City. |
| state | string | — | `PA` | State. |
| postal_code | string | — | `16801` | ZIP. |
| phone | string | — | `(814) 996-4109` | Center phone. |
| timezone | string | — | `America/New_York` | All times rendered in this zone. |
| operating_days | list | Mon–Sat | `["Mon","Tue","Wed","Thu","Fri","Sat"]` | Days seats are offered. |
| operating_hours | dict | open/close | `{"open":"08:00","close":"18:00"}` | A slot's start plus `duration_minutes` must fit inside. |

### AppointmentSlot
Purpose: an open, held, confirmed, or unavailable seat on the center's SHRM-CP calendar; state transitions enforce that one seat serves one appointment.

| field | type | constraints | default | description |
|---|---|---|---|---|
| slot_id | string | — | generated | Slot key returned by `view_available_appointments`. |
| test_center_id | string | FK → TestCenter | `PTC-STATE-COLLEGE-PA` | Owning center. |
| exam_code | string | `SHRMCP` | `SHRMCP` | Exam served by the seat. |
| appointment_date | string | ISO date; inside ATT window to be bookable | — | Seat date. |
| start_time | string | local `HH:MM`; on operating day; start+240m ≤ 18:00 | — | Local start time. |
| duration_minutes | integer | 240 | `240` | Appointment length — SHRM-CP is "four hours in length (including 3 hours and 40 minutes of testing time)" [SHRM-CP page]. |
| status | string | `open` \| `held` \| `confirmed` \| `unavailable` | seeded | Seat lifecycle. |

### Appointment
Purpose: the confirmed booking — the output of the workflow — carrying the 16-digit Prometric confirmation number and driving outbound Prometric email [SHRM KB cancel article: confirmation number "will be a 16-digit number (for example 0123456789123456)"].

| field | type | constraints | default | description |
|---|---|---|---|---|
| appointment_id | string | — | generated | Appointment key. |
| confirmation_number | string | 16 numeric digits | — | Unique Prometric confirmation number, e.g. `7819204655318847`. |
| candidate_profile_id | string | FK | — | Booked candidate. |
| authorization_id | string | FK → ATT | — | Eligibility used to book. |
| exam_code | string | `SHRMCP` | — | Exam booked. |
| test_center_id | string | FK → TestCenter | — | Test location. |
| appointment_date | string | ISO date in window | — | Booked date. |
| start_time | string | local `HH:MM` | — | Booked start. |
| duration_minutes | integer | 240 | 240 | Booked block. |
| status | string | `confirmed` \| `rescheduled` \| `cancelled` \| `completed` | `confirmed` | Appointment lifecycle. |
| confirmed_at | string | ISO datetime | — | Booking completion time. |
| confirmation_email_sent_at | string | ISO datetime | = confirmed_at | When Prometric auto-emailed confirmation [USGBC Prometric docs; CFE FAQ]. |

### EmailMessage
Purpose: mailbox records — the seeded **inbound** ATT letter from SHRM and **outbound** Prometric auto-emails on confirm/reschedule/cancel.

| field | type | constraints | default | description |
|---|---|---|---|---|
| message_id | string | — | generated | Mail record key. |
| mailbox_owner | string | = candidate email | `ralph.bennett@example.com` | Owning mailbox. |
| direction | string | `inbound` \| `outbound` | — | ATT is inbound; Prometric messages are outbound. |
| from_name | string | — | inbound `SHRM Certification`; outbound `Prometric` | Display sender. |
| from_address | string | — | inbound: SHRM system sender on `shrm.org` (render as `noreply@shrm.org`); outbound `donotreply@prometric.com` [documented Prometric sender, e.g. USGBC support]. | Sender address. |
| to | string | = mailbox owner | — | Recipient. |
| subject | string | — | inbound ATT subject; outbound confirm/reschedule `Appointment Confirmation` [Prometric-documented subject line]; cancel `Appointment Cancellation`. | Subject. |
| body | string | — | Full composed letter/email (see Response Examples). | Body. |
| sent_at | string | ISO datetime | = att_issued_at / confirmed_at / change time | Send time. |

## 4. Tools
All tools operate on the single seeded Ralph case; scheduling tools require a session opened by `begin_scheduling_session`, mirroring Prometric's requirement to enter the Eligibility ID before choosing a location/time [Prometric SHRM page; Prometric scheduling guidance].

### begin_scheduling_session
**Use case:** start Prometric online scheduling by verifying the ATT eligibility (Eligibility ID + first four letters of last name), the same credentials other Prometric self-service flows demand [CBIC/CFP Prometric scheduling instructions].
**Parameters:** `eligibility_id` (string), `first_four_last_name` (string — "the first four letters of your last name as it appears on your ATT letter").
**Behavior:** resolves the Eligibility ID to an `active` AuthorizationToTest and checks `first_four_last_name` (uppercased) equals the first four letters of the ATT `last_name`. On success opens a 60-minute scheduling session and returns the session token plus the authorization summary (exam, testing window, expiry). On failure returns `E_ELIGIBILITY_NOT_FOUND` (unknown ID) or `E_NAME_MISMATCH` (letters don't match), or `E_AUTHORIZATION_EXPIRED` when past `expires_at`; no session opens.
**Return:** session + authorization summary (see Response Examples).
**Errors:** `E_ELIGIBILITY_NOT_FOUND`, `E_NAME_MISMATCH`, `E_AUTHORIZATION_EXPIRED`.

### view_att_email
**Use case:** read the inbound SHRM ATT email so Ralph can obtain the Eligibility ID and window dates before scheduling.
**Parameters:** none (optionally `message_id`; defaults to the inbound ATT).
**Behavior:** returns the seeded inbound `EmailMessage` from SHRM Certification with the full ATT letter body containing the Eligibility ID (`SHRMAPP037642`), exam, window dates, scheduling instructions (`prometric.com/shrm` / 888.736.0134), and ID policy. Marks the message read.
**Return:** EmailMessage object.
**Errors:** `E_MESSAGE_NOT_FOUND`.

### find_test_centers
**Use case:** locate authorized Prometric test centers that deliver SHRM-CP near the chosen location (State College, PA).
**Parameters:** `city` (default `State College`), `state` (default `PA`), `country` (default `United States`), `exam_code` (default `SHRMCP`).
**Behavior:** requires an open session. Returns the seeded center(s) delivering that exam for the location. Only the State College center is seeded; other searches return `E_NO_CENTERS`.
**Return:** test center summaries (name, facility, address, phone, timezone).
**Errors:** `E_SESSION_REQUIRED`, `E_NO_CENTERS`.

### view_available_appointments
**Use case:** show live open seats at the State College center inside Ralph's testing window so he can pick a slot.
**Parameters:** `exam_code` (default `SHRMCP`), `test_center_id` (default `PTC-STATE-COLLEGE-PA`), `from_date` (default tomorrow), `to_date` (default tomorrow + 60 days), both clamped to `[valid_from, expires_at]`.
**Behavior:** requires an active session and an active authorization for `exam_code`. Intersects the requested range with the ATT window; a fully out-of-window request returns `E_OUTSIDE_WINDOW`. Returns only future slots on center operating days whose start time plus 240 minutes fits operating hours, each with `status`; only `open` slots are selectable (a few seeded `unavailable` rows may appear, mimicking occupied seats). No intersection → `E_NO_SLOTS`.
**Return:** exam + center + authorization window + slot list.
**Errors:** `E_SESSION_REQUIRED`, `E_OUTSIDE_WINDOW`, `E_NO_SLOTS`, `E_AUTHORIZATION_NOT_ACTIVE`.

### select_appointment
**Use case:** place a temporary hold on a chosen open slot and show the review screen (exam facts, center address, test-day reminders) before the final "Complete Appointment" step.
**Parameters:** `slot_id`.
**Behavior:** requires an active session, an `open` slot at the center for `SHRMCP`, an appointment date inside the ATT window, and **no current confirmed appointment for the authorization** (else `E_ALREADY_SCHEDULED`). Transitions the slot `open → held` and returns a `hold_id` plus a review object: exam name/length, date/time, center, and Prometric test-day reminders (valid non-expired government-issued ID in Latin characters with current photo and signature; name must match; arrive at least 30 minutes before the appointment; no-show forfeits all exam fees) [Prometric SHRM page; Prometric FAQ; CFP scheduling page]. Race on an occupied slot → `E_SLOT_TAKEN`; no state change on refusal.
**Return:** hold + review object.
**Errors:** `E_SESSION_REQUIRED`, `E_SLOT_TAKEN`, `E_OUTSIDE_WINDOW`, `E_ALREADY_SCHEDULED`, `E_AUTHORIZATION_NOT_ACTIVE`.

### confirm_appointment
**Use case:** complete the appointment (the "Complete Appointment" button) — create the confirmed booking, issue the 16-digit confirmation number, and generate the Prometric confirmation email [CFP Prometric instructions; Prometric auto-email behavior].
**Parameters:** `hold_id`.
**Behavior:** requires a valid, unexpired `hold_id`. Creates the Appointment with status `confirmed`, issues a unique 16-digit `confirmation_number`, moves the slot `held → confirmed`, and writes an outbound EmailMessage from `donotreply@prometric.com` with subject `Appointment Confirmation` and `sent_at = confirmed_at`. Returns the confirmed appointment and email summary. Expired hold releases the slot to `open` and returns `E_HOLD_EXPIRED`; re-use of a consumed hold returns `E_ALREADY_CONFIRMED`.
**Return:** appointment + email summary.
**Errors:** `E_HOLD_EXPIRED`, `E_HOLD_NOT_FOUND`, `E_ALREADY_CONFIRMED`.

### view_appointments
**Use case:** verify the confirmed booking (also the functional equivalent of Prometric's "Confirm" lookup, which accepts a 16-digit confirmation number + first four letters of last name [SHRM KB "How can I confirm my scheduled exam appointment with Prometric?"]).
**Parameters:** `status` (default `confirmed`).
**Behavior:** requires an active session; returns the candidate's appointments matching the filter, each with the 16-digit confirmation number, exam, date, time, center, and status. Past appointments are reported as `completed`.
**Return:** list of Appointment records.
**Errors:** `E_SESSION_REQUIRED`.

### reschedule_appointment
**Use case:** move a confirmed appointment to a different open slot inside the same testing window (Prometric "Reschedule/Cancel My Test"; a new confirmation email with subject "Appointment Confirmation" is issued) [Prometric SHRM page reschedule rules; GBCI Prometric doc on subject line].
**Parameters:** `appointment_id`, `new_slot_id`.
**Behavior:** requires an existing `confirmed` appointment whose start is at least 5 calendar days in the future (Prometric: "Rescheduling appointments less than 5 days prior to your original appointment is not permitted") and a `new_slot_id` that is `open`, at an allowed center, and inside the ATT window. Success: original appointment → `rescheduled`, its slot released to `open`, new Appointment created `confirmed` with a **new** 16-digit confirmation number, new slot → `confirmed`, outbound `Appointment Confirmation` email sent. Refusals: `E_NOT_FOUND`, `E_WINDOW_5DAY`, `E_SLOT_TAKEN`, `E_OUTSIDE_WINDOW`; no state changes on refusal.
**Return:** new appointment + email summary.
**Errors:** `E_NOT_FOUND`, `E_WINDOW_5DAY`, `E_SLOT_TAKEN`, `E_OUTSIDE_WINDOW`.

### cancel_appointment
**Use case:** cancel a confirmed appointment and release its seat, applying Prometric's cancellation-fee schedule in the returned notice ($45.00 if more than 30 days prior; $60.00 if 30 days or fewer, but still more than 5 days) [Prometric SHRM page; SHRM KB cancel article; SHRM KB transfer article].
**Parameters:** `appointment_id`.
**Behavior:** requires a `confirmed` appointment whose start is more than 5 calendar days away; otherwise `E_WINDOW_5DAY` (inside 5 days the only outcome is a no-show, which forfeits all exam fees [Prometric SHRM page]). Success: appointment → `cancelled`, slot released to `open`, outbound cancellation email written. Returns the cancelled appointment with the applicable fee notice. Unknown id → `E_NOT_FOUND`.
**Return:** cancelled appointment + fee notice + email summary.
**Errors:** `E_NOT_FOUND`, `E_WINDOW_5DAY`.

**Excluded as redundant/peripheral** (representative source operations *not* implemented): the SHRM application/approval/audit workflow (pre-scheduling predecessor); SHRM-side one-time transfer-to-next-window ($150.00 to SHRM, then Prometric cancellation fees — [SHRM KB transfer article]) because it is not a Prometric scheduling action; phone scheduling at 888.736.0134; remote-proctored appointment booking; Prometric exam preview/test-drive marketing content; and the standalone "Confirm" lookup portal (merged into `view_appointments`).

## 5. State & Rules
- **ATT window rule:** an appointment date must satisfy `AuthorizationToTest.valid_from ≤ date ≤ expires_at` (2026-12-01 through 2027-02-15). Requests entirely outside the window are refused with `E_OUTSIDE_WINDOW` [SHRM exam schedule: second testing window Dec. 1, 2026 – Feb. 15, 2027].
- **One-active-booking rule:** an authorization may have at most one current confirmed appointment; `select_appointment` refuses with `E_ALREADY_SCHEDULED` while one exists.
- **Slot state machine:** `open → held → confirmed`; `held` slots return to `open` after hold expiry (15 minutes) or on failed/abandoned confirmation; `confirmed` slots return to `open` on cancel or reschedule release; `unavailable` slots are never selectable. A seat can be held/confirmed by only one candidate (race → `E_SLOT_TAKEN`).
- **Reschedule/cancel timing rule:** changes are permitted only when the original start is **more than 5 calendar days** away (Prometric forbids changes <5 days before the appointment [Prometric SHRM page]); refusal code `E_WINDOW_5DAY`.
- **Cancellation fee rule:** cancellation >30 days prior = $45.00; ≤30 days and >5 days = $60.00, charged by Prometric and reported as a notice (no payment entity in scope) [Prometric SHRM page; SHRM KB]. Less than 5 days, cancellation is impossible and a no-show forfeits all exam fees [Prometric SHRM page].
- **Reschedule identity rule:** a reschedule creates a new Appointment with a **new** confirmation number and supersedes the old one (status `rescheduled`), preserving the same authorization.
- **Center capacity rule:** slots exist only on operating days (Mon–Sat) and only for `start_time` where `start_time + 240 minutes ≤ 18:00` local (America/New_York).
- **Completion rule:** an Appointment whose `appointment_date`/`start_time` has passed is presented with status `completed`.
- **Email rule:** the ATT EmailMessage is seeded inbound before scenario start; `confirm_appointment` and `reschedule_appointment` each create an outbound email with subject `Appointment Confirmation` and `sent_at` equal to the change time; `cancel_appointment` creates an outbound cancellation email.

## 6. Reference Data

**Testing window and exam constants (single row of key constants; not a large table).**

| constant | value | source |
|---|---|---|
| Second testing window 2026 | 2026-12-01 → 2027-02-15 | SHRM Exam Options & Fees; 2026 Handbook ("second testing window … December through February of the next year") |
| SHRM-CP length | 4 hours total; 3h40m testing in two 110-minute sections | SHRM-CP page; Exam Options & Fees |
| SHRM-CP items | 134 questions (80 knowledge + 54 situational-judgment; 24 pretest/unscored) | SHRM-CP page |
| Prometric phone | 888.736.0134 | SHRM support; Prometric SHRM page |

**Seeded appointment-slot calendar at `PTC-STATE-COLLEGE-PA`** (18 rows; all dates are 2026-12-01…2027-02-15 window; `status` as seeded; `duration_minutes` 240; times America/New_York).

| appointment_date | start_time | status | | appointment_date | start_time | status |
|---|---|---|---|---|---|---|
| 2026-12-05 (Sat) | 09:00 | open | | 2026-12-15 (Tue) | 09:00 | unavailable |
| 2026-12-05 (Sat) | 13:00 | open | | 2026-12-16 (Wed) | 09:00 | open |
| 2026-12-07 (Mon) | 09:00 | open | | 2026-12-19 (Sat) | 09:00 | open |
| 2026-12-07 (Mon) | 13:00 | unavailable | | 2027-01-04 (Mon) | 09:00 | open |
| 2026-12-08 (Tue) | 09:00 | open | | 2027-01-05 (Tue) | 13:00 | open |
| 2026-12-09 (Wed) | 09:00 | open | | 2027-01-11 (Mon) | 09:00 | open |
| 2026-12-09 (Wed) | 13:00 | open | | 2027-01-18 (Mon) | 09:00 | open |
| 2026-12-12 (Sat) | 09:00 | open | | 2027-02-01 (Mon) | 09:00 | open |
| 2026-12-14 (Mon) | 09:00 | **open (scenario pick)** | | 2027-02-01 (Mon) | 13:00 | open |
| 2026-12-14 (Mon) | 13:00 | open | | | | |

**Test-day reminders shown on the review screen** (10 items; grounded in Prometric/SHRM test-day policy).

| reminder |
|---|
| Bring a valid, non-expired government-issued ID in Latin characters with a current photo and signature. |
| The name on your ID must exactly match the name on your ATT letter and scheduling record. |
| Arrive at least 30 minutes before your scheduled appointment time for check-in. |
| No personal items (phones, notes, bags) are permitted in the testing room; lockers are provided. |
| The SHRM-CP exam is four hours in length, including 3 hours and 40 minutes of testing time in two 110-minute sections. |
| You must schedule and take your exam within your testing window: December 1, 2026 – February 15, 2027. |
| Rescheduling less than 5 days before your original appointment is not permitted. |
| If you cannot make your appointment and do not reschedule or cancel in time, you will be considered a "No-Show" and all examination fees will be forfeited. |
| Cancellation by Prometric charges $45.00 more than 30 days before the appointment and $60.00 within 30 days. |
| Schedule online at prometric.com/shrm or call 888.736.0134 for assistance. |

## 7. Response Examples
Output contracts are rendered by the environment; field labels and content track the authoritative Prometric/SHRM portal copy above.

**view_att_email — inbound SHRM ATT letter** (abridged body):
```json
{
  "message": {
    "message_id": "msg_att_037642",
    "direction": "inbound",
    "from_name": "SHRM Certification",
    "from_address": "noreply@shrm.org",
    "to": "ralph.bennett@example.com",
    "subject": "Authorization to Test (ATT) — SHRM-CP Certification Exam",
    "sent_at": "2026-11-24T10:02:00-05:00",
    "read": true,
    "body": "Congratulations, Ralph Bennett. Your application for the SHRM Certified Professional (SHRM-CP) exam has been approved. Your Eligibility ID is SHRMAPP037642. You are authorized to test during the December 1, 2026 – February 15, 2027 testing window. To schedule your in-person exam, go to prometric.com/shrm or call 888.736.0134. You will need your Eligibility ID and the first four letters of your last name. On test day, present a valid, non-expired government-issued ID with your photo and signature; the name must match the name on this letter."
  }
}
```

**begin_scheduling_session — success:**
```json
{
  "session": { "token": "sess_9c41f2", "expires_at": "2026-12-04T10:00:00-05:00" },
  "authorization": {
    "authorization_id": "ATT-SHRMCP-037642",
    "eligibility_id": "SHRMAPP037642",
    "exam_code": "SHRMCP",
    "exam_name": "SHRM Certified Professional (SHRM-CP)",
    "testing_window_label": "December 1, 2026 – February 15, 2027 Testing Window",
    "valid_from": "2026-12-01",
    "expires_at": "2027-02-15T23:59:59-05:00",
    "candidate_name": "Ralph Bennett",
    "status": "active"
  }
}
```

**find_test_centers — success:**
```json
{
  "test_centers": [
    {
      "test_center_id": "PTC-STATE-COLLEGE-PA",
      "name": "Prometric Test Center",
      "facility_name": "Calder Square II",
      "address_1": "204 E Calder Way, Suite 206 A&B",
      "city": "State College",
      "state": "PA",
      "postal_code": "16801",
      "phone": "(814) 996-4109",
      "timezone": "America/New_York",
      "exam_code": "SHRMCP"
    }
  ]
}
```

**view_available_appointments — success** (subset of seeded calendar):
```json
{
  "exam_code": "SHRMCP",
  "exam_name": "SHRM Certified Professional (SHRM-CP)",
  "duration_minutes": 240,
  "test_center": {
    "test_center_id": "PTC-STATE-COLLEGE-PA",
    "name": "Prometric Test Center",
    "address_1": "204 E Calder Way, Suite 206 A&B",
    "city": "State College",
    "state": "PA",
    "postal_code": "16801"
  },
  "authorization_window": { "valid_from": "2026-12-01", "expires_at": "2027-02-15T23:59:59-05:00" },
  "slots": [
    { "slot_id": "slot_d01", "appointment_date": "2026-12-07", "start_time": "09:00", "duration_minutes": 240, "status": "open" },
    { "slot_id": "slot_d02", "appointment_date": "2026-12-08", "start_time": "09:00", "duration_minutes": 240, "status": "open" },
    { "slot_id": "slot_d03", "appointment_date": "2026-12-12", "start_time": "09:00", "duration_minutes": 240, "status": "open" },
    { "slot_id": "slot_d04", "appointment_date": "2026-12-14", "start_time": "09:00", "duration_minutes": 240, "status": "open" },
    { "slot_id": "slot_d05", "appointment_date": "2026-12-15", "start_time": "09:00", "duration_minutes": 240, "status": "unavailable" }
  ]
}
```

**select_appointment — success (review screen):**
```json
{
  "hold_id": "hold_5f7a2c",
  "review": {
    "candidate_name": "Ralph Bennett",
    "exam": "SHRM Certified Professional (SHRM-CP)",
    "appointment_date": "2026-12-14",
    "start_time": "09:00",
    "duration": "4 hours (3 hours 40 minutes of testing time)",
    "test_center": "Prometric Test Center, Calder Square II, 204 E Calder Way, Suite 206 A&B, State College, PA 16801",
    "timezone": "America/New_York",
    "testing_window": "December 1, 2026 – February 15, 2027",
    "test_day_reminders": [
      "Bring a valid, non-expired government-issued ID in Latin characters with a current photo and signature.",
      "The name on your ID must match the name on your ATT letter and scheduling record.",
      "Arrive at least 30 minutes before your scheduled appointment time.",
      "No-show or cancellation inside 5 days forfeits all examination fees."
    ]
  }
}
```

**confirm_appointment — success (complete appointment):**
```json
{
  "appointment": {
    "appointment_id": "apt_20261214",
    "confirmation_number": "7819204655318847",
    "exam_code": "SHRMCP",
    "exam_name": "SHRM Certified Professional (SHRM-CP)",
    "appointment_date": "2026-12-14",
    "start_time": "09:00",
    "duration_minutes": 240,
    "test_center": {
      "name": "Prometric Test Center",
      "address_1": "204 E Calder Way, Suite 206 A&B",
      "city": "State College",
      "state": "PA",
      "postal_code": "16801"
    },
    "status": "confirmed",
    "confirmed_at": "2026-12-04T09:12:00-05:00"
  },
  "email": {
    "message_id": "msg_conf_20261214",
    "direction": "outbound",
    "from_name": "Prometric",
    "from_address": "donotreply@prometric.com",
    "subject": "Appointment Confirmation",
    "sent_at": "2026-12-04T09:12:00-05:00"
  }
}
```

**view_appointments — success (verify booking):**
```json
{
  "appointments": [
    {
      "appointment_id": "apt_20261214",
      "confirmation_number": "7819204655318847",
      "exam_code": "SHRMCP",
      "exam_name": "SHRM Certified Professional (SHRM-CP)",
      "appointment_date": "2026-12-14",
      "start_time": "09:00",
      "duration_minutes": 240,
      "test_center": "Prometric Test Center, 204 E Calder Way, Suite 206 A&B, State College, PA 16801",
      "status": "confirmed"
    }
  ]
}
```

**Refusal envelope (shared shape):**
```json
{ "error": { "code": "E_SLOT_TAKEN", "message": "This appointment time is no longer available. Please select another seat." } }
```

**Source base:** Prometric SHRM program page (`prometric.com/exams/shrm/`); SHRM Certification FAQ, Exam Options & Fees, and SHRM-CP credential pages (`shrm.org`); 2026 SHRM Certification Handbook PDF; SHRM knowledge-base articles "How to schedule an in-person certification exam," "How can I confirm my scheduled exam appointment with Prometric?," "How to cancel a Certification Exam Appointment with Prometric," "How can I transfer my exam to the next window?," and "How do I view my special accommodations?"; Prometric scheduling instructions published by CFP Board, CBIC, and USGBC; public listings for the State College, PA Prometric center (Calder Square II, 204 E Calder Way, Suite 206 A&B, State College, PA 16801, (814) 996-4109).