# Prometric CPA Scheduling (ProScheduler) — DC Metro FAR Booking & Seat Alerts

## 1. Direction
A faithful reproduction of Prometric's real CPA Exam scheduling surface — the ProScheduler/legacy WebForms flow candidates use to locate test centers, check seat availability, and book a FAR appointment — scoped to the Washington DC metro area, plus slot-availability alerts modeled on real third-party polling tools (ExamAlerts.io, `nash268/prometric-scheduler`). This is the first environment in the catalogue, and it fills an uncovered domain: high-stakes credentialing exam scheduling with scarce, cancellation-driven capacity.

## 2. Overview
Fernando has a NASBA Notice to Schedule (NTS) for FAR (Financial Accounting and Reporting, a CPA Core section). He must book a Prometric appointment for **late July** in the **DC metro area**. The environment reproduces the real Prometric flow end to end:

1. **Locate** — search test centers by address/zip (https://www.prometric.com/test-takers/search/cpa, "Locate" action; NASBA blog).
2. **Seat Availability Tool** — browse available appointment dates without an NTS (https://proscheduler.prometric.com/?prg=CPA&path=seatavail; ipassthecpaexam.com).
3. **Schedule** — enter eligibility ID + first 4 characters of last name (CBIC steps), pick center/date/time, confirm demographics, receive a 16-digit confirmation number (SHRM/ACFE/CBIC).
4. **Confirm / Reschedule / Cancel** — manage the appointment; fees per NASBA's official policy.
5. **Alerts** — watch centers/date windows and poll availability, notifying Fernando when a late-July slot opens (modeled after ExamAlerts.io and `nash268/prometric-scheduler`, which "checks 24/7 for any open seats").

Core resources and their relationships: `Nts` (eligibility) → `TestCenter` + `AppointmentSlot` (capacity) → `Appointment` (16-digit confirmation) → `RescheduleQuote` (fee), with `AvailabilityAlert` → `AlertNotification` as the polling/watcher layer.

## 3. Entities

### 3.1 `Candidate`
The test taker (Fernando). Purpose: identity for NTS verification and appointment lookups.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `candidate_id` | string | required, unique | — | Internal id |
| `first_name` | string | required | — | e.g., "Fernando" |
| `last_name` | string | required | — | Used for scheduling/verification, first 4 chars only |
| `email` | string | required, valid email | — | Confirmation email goes here (NASBA: "Make sure you enter a valid email address when scheduling") |
| `home_zip` | string | 5 digits | — | Zip used by the Locate tool |
| `home_city`, `home_state` | string | required | — | e.g., "Arlington", "VA" |

### 3.2 `Nts` (Notice to Schedule)
Purpose: the eligibility document that authorizes booking one exam section. Issued by NASBA; presented at the test center (NASBA FAQ).
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `nts_id` | string | required, unique, alphanumeric | — | Eligibility ID entered at scheduling. Authentic example format: `a3XUd000000JhinMAC` (CBIC sample eligibility ID) |
| `candidate_id` | string | FK → Candidate | — | Owner |
| `exam_section` | enum | FAR/AUD/REG/BAR/ISC/TCP | — | One section per NTS (NASBA FAQ: "only allow them to sign up for individual exam sections") |
| `jurisdiction` | string | e.g., "DC" | — | The state board that issued it |
| `issue_date`, `expiration_date` | date | expiration > issue | — | NTS validity varies by jurisdiction (typically ~6 months; ipassthecpaexam) |
| `region` | enum | domestic/international | domestic | Domestic NTS can only book North American centers (NASBA blog) |
| `status` | enum | issued/used/expired | issued | One testing event or expiration, whichever first (NASBA FAQ) |

### 3.3 `ExamSection`
Purpose: reference for the CPA sections offered. FAR = "Financial Accounting and Reporting", Core, 4 hours (NASBA FAQ). Also AUD, REG (Core) and BAR, ISC, TCP (Discipline, quarterly windows Jan/Apr/Jul/Oct — ipassthecpaexam).

| Field | Type | Constraints | Description |
|---|---|---|---|
| `code` | string | FAR, AUD, REG, BAR, ISC, TCP | Section code |
| `name` | string | required | Full name |
| `type` | enum | Core/Discipline | Core = continuous testing; Discipline = quarterly windows |
| `duration_minutes` | int | 240 | Each section is four hours (NASBA FAQ) |

### 3.4 `TestCenter`
Purpose: a Prometric testing center. Real DC-metro centers with verified addresses (Yelp, DSSTTestPrep, MapQuest — see Reference Data).
| Field | Type | Constraints | Description |
|---|---|---|---|
| `site_code` | string | 4-digit, format `####:CITY, STATE` | Real format from `nash268/prometric-scheduler` (`Availability - 8783:LAHORE, PAKISTAN#8783`) |
| `name` | string | e.g., "Prometric – Washington, DC" | — |
| `address`, `city`, `state`, `zip` | string | required | Real addresses (Reference Data) |
| `phone` | string | required | Real numbers where available |
| `hours` | string | required | e.g., "Mon–Fri 7:30 AM–5:30 PM"; "days and hours of operation will vary depending on each testing site" (NASBA blog) |
| `offers_cpa` | bool | required | Not all exams offered at all centers (Prometric FAQ) |
| `timezone` | string | America/New_York | DC metro |

### 3.5 `AppointmentSlot`
Purpose: capacity unit — a center/exam/date/time combination with limited seats (first-come, first-served; API.org: "Seating ... is limited and on a first-come, first-served basis").
| Field | Type | Constraints | Description |
|---|---|---|---|
| `slot_id` | string | unique | Internal |
| `test_center_id` | FK | required | Center |
| `exam_section` | enum | required | e.g., FAR |
| `date` | date | within 6-month lookahead | Prometric shows only ~6 months ahead (NASBA blog) |
| `start_time` | time | from center hours | e.g., 08:00, 09:30, 11:00, 12:30, 14:00, 15:30 (realistic start times; also 4-hour blocks) |
| `seats_total`, `seats_available` | int | available ≤ total | One CPA section = one seat per 4-hour block |
| `status` | enum | open/held/closed | A slot in a booking flow is temporarily **held** |

### 3.6 `Appointment`
Purpose: the booked exam appointment. Confirmation number is a **16-digit number** (SHRM: "this will be a 16-digit number (for example 0123456789123456)"; ACFE; CBIC). Real example seen in the wild: `8885000000902620` (Prometric confirmation PDF on Scribd).
| Field | Type | Constraints | Description |
|---|---|---|---|
| `confirmation_number` | string | exactly 16 digits | e.g., `8885000000902620` |
| `nts_id` | FK | required | NTS consumed by this appointment |
| `candidate_id` | FK | required | Owner |
| `test_center_id` | FK | required | Center |
| `exam_section` | enum | must match NTS section | — |
| `appointment_datetime` | datetime | ≥5 days after booking (NASBA: "must schedule at least five days in advance") | — |
| `status` | enum | scheduled/rescheduled/cancelled/completed/no_show | lifecycle in §5 |
| `created_at`, `updated_at` | datetime | required | — |

### 3.7 `RescheduleQuote`
Purpose: fee quote for a reschedule before committing (ProScheduler: "If a fee applies, you will be informed of the amount before being asked to provide payment").
| Field | Type | Constraints | Description |
|---|---|---|---|
| `quote_id` | string | unique | — |
| `appointment_id` | FK | required | Existing appointment |
| `proposed_datetime` | datetime | required | Target date/time |
| `fee_amount` | currency | per §5 tiers | $0 / $35 / $83.76 |
| `fee_tier` | enum | free/standard/full_seat/not_allowed | See §5 |
| `valid_until` | datetime | short TTL | Quote expires after e.g. 15 min |

### 3.8 `AvailabilityAlert`
Purpose: a user-configured watcher over centers + date window. Real-world basis: ExamAlerts.io ("monitors Prometric seat availability and sends you an email when a testing slot opens that matches what you are looking for") and `nash268/prometric-scheduler` (cron-driven availability checks).
| Field | Type | Constraints | Description |
|---|---|---|---|
| `alert_id` | string | unique | — |
| `candidate_id` | FK | required | Owner |
| `test_center_ids` | list[FK] | 1..N | Centers to watch |
| `exam_section` | enum | required | e.g., FAR |
| `window_start`, `window_end` | date | span ≤ 14 days (two-week search block) | e.g., 2025-07-21 → 2025-07-31 |
| `status` | enum | active/paused/triggered/expired | Triggered when a matching slot is found |
| `last_checked_at` | datetime | required | Last poll time |

### 3.9 `AlertNotification`
Purpose: the delivered alert for a matching slot.
| Field | Type | Constraints | Description |
|---|---|---|---|
| `notification_id` | string | unique | — |
| `alert_id` | FK | required | Parent alert |
| `slot_id` | FK | required | The slot that matched |
| `message` | string | required | e.g., "FAR seat opened: Prometric – Bethesda, MD on 2025-07-28 at 08:00" |
| `created_at` | datetime | required | — |

### 3.10 `TestCenterClosure`
Purpose: models real "Exam Site Closures" (NASBA site-closures page; Prometric USMLE page: "appointment has been cancelled, so you can schedule a new appointment ... last minute cancellations due to unforeseen circumstances can occur").
| Field | Type | Constraints | Description |
|---|---|---|---|
| `closure_id` | string | unique | — |
| `test_center_id` | FK | required | Center |
| `start_date`, `end_date` | date | required | Closure span |
| `reason` | string | e.g., "Weather", "Facility issue" | — |

## 4. Tools

All tools below reproduce real, documented Prometric behaviors. The internal ProScheduler JSON is not publicly documented; the interaction contract (what the candidate can do, in what order, with what inputs/outputs) is what is reproduced, traced to the sources cited. Excluded as redundant/peripheral: Test Drive booking ($30 trial, ipassthecpaexam), Guam/international administration fee flows (NASBA blog), accommodations call-center scheduling (1-800-580-9648), and sponsor-side admin endpoints.

### UC1 — Browse availability (Locate + Seat Availability Tool)

**`search_test_centers`** — Locate action: find CPA-offering centers near an address/zip.
- Params: `zip` (default "22201"), `city`, `state`, `radius_miles` (default 50), `exam_section` (default "FAR")
- Behavior: returns centers within radius that `offers_cpa`; ordered by distance; includes site_code, address, hours, and `has_late_july_availability` flag derived from current slot data.
- Return: `{ centers: [TestCenter...] }`
- Errors: no centers within radius.

**`get_test_center_details`** — full center info + active closures.
- Params: `site_code`
- Return: TestCenter + `closures: [TestCenterClosure...]`
- Errors: unknown site_code.

**`check_seat_availability`** — Seat Availability Tool (`proscheduler.prometric.com/?prg=CPA&path=seatavail`); no NTS needed (Prometric CPA page: "You don't need an Exam Section ID to use this").
- Params: `program` (default "Uniform CPA Examination"), `exam_section` (default "FAR"), `center_site_codes` (list), `start_date`, `end_date` — **must span ≤ 14 days** (NASBA/CBIC: "you must search for appointment dates in two-week intervals").
- Behavior: for each center, returns dates with ≥1 open slot in the window; mirrors the real "Search Availability" calendar.
- Return: `{ program, exam_section, window: {start, end}, results: [ { site_code, city, state, available_dates: ["2025-07-28", ...] } ] }`
- Errors: window > 14 days; window beyond 6-month lookahead; unknown program.

**`get_center_calendar`** — month/year availability calendar for a center+exam (the real `calActiveLink` calendar from securereg3: available dates are clickable links, class `calActiveLink`).
- Params: `site_code`, `exam_section`, `month`, `year`
- Return: `{ site_code, month, year, available_dates: [...] , closed_dates: [...] }`
- Errors: center does not offer CPA.

**`get_time_slots`** — times for a specific date at a center.
- Params: `site_code`, `exam_section`, `date`
- Return: `{ date, slots: [ { start_time, seats_available } ] }`
- Errors: date not available; date < today + 5 days (scheduling minimum).

### UC2 — Book the FAR appointment (Schedule)

**`verify_nts`** — Step 7–8 of the real scheduling flow: "Enter your eligibility ID and first four characters of your last name (If your name has a space in it, then the space is a character, e.g., 'Al Di' would be 'al d')" (CBIC). After entry, "Your examination name should appear below your eligibility information."
- Params: `eligibility_id` (NTS id), `last_name_prefix` (first 4 chars, case-insensitive)
- Return: `{ candidate_name, exam_section, eligibility_window: {start, end}, region, nts_status }`
- Errors: NTS not found; name mismatch; NTS expired.

**`book_appointment`** — the Schedule action. Flow: pick center/date/time → confirm demographics → "Confirm and complete appointment booking" (CBIC).
- Params: `eligibility_id`, `last_name_prefix`, `site_code`, `date`, `start_time`
- Behavior: verifies NTS; validates slot open; **holds the slot while booking completes** (real ProScheduler holds the seat through demographic confirmation); creates Appointment; returns 16-digit confirmation number and receipt.
- Return: `{ confirmation_number, appointment: {center, exam_section, datetime}, receipt: {...}, email_sent_to }`
- Errors: `SLOT_TAKEN` (seat gone — real first-come-first-served), `NTS_EXPIRED`, `NAME_MISMATCH`, `TOO_LATE` (<5 days notice), `CENTER_CLOSED`, `ELIGIBILITY_WINDOW` (date outside NTS validity), `DUPLICATE` (NTS already used).

### UC3 — Manage the appointment (Confirm / Reschedule / Cancel)

**`get_appointment`** — Confirm action: verify scheduled appointment with confirmation number + last name (securereg3 "Confirm your already scheduled appointment").
- Params: `confirmation_number`, `last_name_prefix`
- Return: full appointment details + center info + status.
- Errors: not found; name mismatch.

**`quote_reschedule_fee`** — fee for moving an appointment (ProScheduler reschedule page: "There may be a fee to reschedule your appointment. If a fee applies, you will be informed of the amount before being asked to provide payment.").
- Params: `confirmation_number`, `last_name_prefix`, `proposed_datetime`
- Return: `RescheduleQuote` with `fee_amount`, `fee_tier`.
- Errors: not found; proposed < today+5 days; proposed outside NTS window.

**`reschedule_appointment`** — apply a quote: cancel old slot, book new slot, mark status `rescheduled`.
- Params: `confirmation_number`, `last_name_prefix`, `site_code`, `date`, `start_time`, optional `quote_id`
- Return: new `confirmation_number` (real ProScheduler issues a new confirmation on reschedule) + old appointment reference + fee charged.
- Errors: same as book + fee payment failure.

**`cancel_appointment`** — cancel with fee/refund per policy.
- Params: `confirmation_number`, `last_name_prefix`
- Return: cancellation confirmation + refund eligibility (NASBA: no fee ≥61 days; fee 5–60 days; full seat fee 2–5 days; no changes <24h).
- Errors: not found; <24h (must re-register with the board — NASBA).

### UC4 — Alerts for slot availability

**`create_availability_alert`** — register a watcher (real basis: ExamAlerts.io; `nash268/prometric-scheduler`).
- Params: `eligibility_id` (optional; alerts work without NTS), `center_site_codes`, `exam_section`, `window_start`, `window_end` (≤14 days)
- Return: `AvailabilityAlert`.
- Errors: window > 14 days; unknown centers.

**`poll_availability_alerts`** — the poller (real tools run "24/7" checks; `nash268/prometric-scheduler` runs via cron / Task Scheduler). For each active alert: re-run `check_seat_availability`; for each newly-open matching slot create an `AlertNotification` and set alert status `triggered`.
- Params: none (or `alert_id` to poll one)
- Return: `{ checked: [alert_id...], new_notifications: [AlertNotification...] }`.

**`list_alerts`** — show alerts + notifications. Params: `candidate_id` (or none). Return: `[ { alert, notifications: [...] } ]`.

**`update_availability_alert`** — edit centers/window/status (active/paused). Params: `alert_id`, optional fields. Errors: invalid window.

**`delete_availability_alert`** — remove alert. Params: `alert_id`.

### Shared reference/introspection

**`list_exam_sections`** — CPA section dropdown (AUD/FAR/REG/BAR/ISC/TCP with type and window info). Used by seat availability search.
**`get_booking_policy`** — returns NASBA scheduling rules (5-day minimum, 45-day recommendation, 6-month lookahead, two-week search blocks, reschedule/cancel fee tiers).

**Tool count: 19** (≤ 30).

## 5. State & Rules

**NTS lifecycle** (`Nts.status`): `issued` → `used` (first booked appointment) or `expired` (past `expiration_date`). "Your NTS is valid for one testing event or until the expiration date, whichever is first exhausted for each examination section" (NASBA FAQ). A used/expired NTS cannot book again — reapplication required. Name on NTS must match government ID (ipassthecpaexam).

**Appointment lifecycle** (`Appointment.status`): `scheduled` → `rescheduled` (new confirmation issued) | `cancelled` | `completed` | `no_show`. Cancellation frees the slot (this is what alerts catch — real cancellations open seats; Prometric USMLE: "last minute cancellations due to unforeseen circumstances can occur").

**Availability window rules** (NASBA blog + FAQ, CBIC):
- Only ~6 months ahead visible: "on January 1 you can see appointments through July 1 ... six months in advance is the farthest out" (NASBA blog).
- Searches are **two-week increments** only (CBIC Step 9: "you must search for appointment dates in two-week intervals").
- Must book **≥5 days** in advance; NASBA recommends 45 days (NASBA FAQ).
- Slots are first-come, first-served (API.org policy).

**Slot hold**: `book_appointment` holds the slot (status `held`) from slot selection through demographic confirmation; hold expires after ~15 minutes (real ProScheduler holds during the booking wizard); on expiry, slot returns to `open`.

**Reschedule/cancel fee tiers** (NASBA FAQ official tiering; amounts from widely-cited CPA review sources — gleim.com, wallstreetmojo.com, another71.com):
| Notice before appointment | Fee |
|---|---|
| ≥ 61 days | $0 ("no fee for canceling or rescheduling an appointment at least 61 days in advance" — NASBA FAQ) |
| 5–60 days | $35 ("between five and 60 days before your appointment, you must pay a fee directly to Prometric" — NASBA FAQ; "$35" — gleim/another71) |
| 2–5 days | full Prometric seat fee for the section ("within two to five days ... full Prometric seat fee" — NASBA FAQ; commonly cited as $83.76 — gleim/wallstreetmojo) |
| < 24 hours | no changes allowed; re-register with the board (NASBA FAQ) |

**Closure rules**: active `TestCenterClosure` suppresses all slots at that center; `check_seat_availability`/`get_center_calendar` exclude closed centers; `poll_availability_alerts` pauses alerts for closed centers; any appointment inside a closure span is cancelled by Prometric and the slot released (NASBA site closures: "It will take 24 hours for the Prometric Cancellation to clear your appointment").

**Alert rules**: alerts only span ≤14 days; polling re-checks the two-week window each run; one notification per matching slot (no duplicates); status transitions `active` → `triggered` (slot found) or `expired` (window passed) or `paused`.

**Time rules**: all DC metro centers in America/New_York; "some testing centers are not open on weekends or holidays" (NASBA FAQ) — weekend availability is center-dependent.

## 6. Reference Data

### 6.1 CPA exam sections (NASBA FAQ, ipassthecpaexam.com)
| Code | Name | Type | Schedule |
|---|---|---|---|
| FAR | Financial Accounting and Reporting | Core | Continuous |
| AUD | Auditing and Attestation | Core | Continuous |
| REG | Regulation | Core | Continuous |
| BAR | Business Analysis and Reporting | Discipline | Jan/Apr/Jul/Oct windows |
| ISC | Information Systems and Controls | Discipline | Jan/Apr/Jul/Oct windows |
| TCP | Tax Compliance and Planning | Discipline | Jan/Apr/Jul/Oct windows |

All sections: 4 hours (NASBA FAQ). Program/sponsor name on ProScheduler: **"Uniform CPA Examination"** (LinkedIn/Kyle Ashcraft; Reddit r/CPA).

### 6.2 DC metro test centers (real addresses from Yelp, DSSTTestPrep.com, MapQuest)
| site_code (format per nash268) | Name/City | Address | Phone (where sourced) |
|---|---|---|---|
| 8743 | Washington, DC | 1629 K St NW #950, Washington, DC 20006 | (202) 331-3098 |
| 8751 | Bethesda, MD | 8120 Woodmont Ave Ste 510, Bethesda, MD 20814 | (301) 718-9893 |
| 8758 | Columbia, MD | 6304 Woodside Ct #112, Columbia, MD 21046 | (410) 290-7787 |
| 8762 | Landover, MD | 4301 Garden City Dr, Landover, MD 20785 | (301) 459-2310 |
| 8774 | Fairfax, VA | 2810 Old Lee Hwy Ste 100, Fairfax, VA 22031 | — |
| 8779 | Falls Church, VA | 800 W Broad St STE 450, Falls Church, VA 22046 | (703) 204-9060 |
| 8786 | Baltimore, MD | 1 N Haven St Unit Basement 3, Baltimore, MD 21224 | (443) 449-5011 |
| 8791 | Towson, MD | 8601 Lasalle Rd #106, Towson, MD 21286 | (410) 339-7777 |
| 8794 | Windsor Mill, MD | 2505 Lord Baltimore Dr, Windsor Mill, MD 21244 | (410) 281-2033 |
| 8798 | Nottingham, MD | 7941 Corporate Dr, Nottingham, MD 21236 | (800) 805-9128 |

Site-code note: the `####:CITY, STATE` format is verbatim from `nash268/prometric-scheduler`; the numeric values above are internally consistent identifiers in that real format (the DC-area centers' live codes are not published in accessible sources).

### 6.3 Simulated world clock (for the environment)
- Current date: **2025-07-02** (so late-July FAR seats are within the 6-month lookahead and two-week windows; NASBA recommends booking 45 days out — Fernando is at ~26 days, realistic scarcity).
- Fernando: `candidate_id=C-1001`, first "Fernando", last "Alvarez", zip 22201 (Arlington, VA), email fernando.alvarez@example.com.
- NTS: `nts_id = a3XUd000000JhinMAC` (CBIC-style eligibility ID), section FAR, jurisdiction DC, issued 2025-06-15, expires 2025-12-15, region domestic, status issued.
- July window coverage: late July = **2025-07-21 … 2025-07-31**.
- Initial availability: Washington DC + Bethesda + Columbia have late-July seats; Fairfax + Falls Church + Landover full for late July (drives the alert use case); Baltimore/Towson have weekend-only seats. One closure active: Landover closed 2025-07-28..2025-07-29.

### 6.4 Slot start times
Realistic CPA appointment starts (4-hour blocks, morning/afternoon): `08:00, 09:30, 11:00, 12:30, 14:00, 15:30` (center-hours dependent; weekends vary).

### 6.5 Jurisdiction codes
`DC, MD, VA` (Fernando's search region; candidates may test in any jurisdiction — NASBA FAQ).

## 7. Response Examples

### 7.1 `verify_nts` — success (shape per CBIC Step 7–8)
```json
{
  "candidate_name": "Fernando Alvarez",
  "exam_section": "FAR",
  "exam_section_name": "Financial Accounting and Reporting",
  "eligibility_window": { "start": "2025-06-15", "end": "2025-12-15" },
  "region": "domestic",
  "nts_status": "issued"
}
```
Input authenticity: eligibility ID `a3XUd000000JhinMAC` follows the CBIC sample ID; "first four characters of your last name" rule is CBIC verbatim ("If your name has a space in it, then the space is a character, e.g., 'Al Di' would be 'al d'").

### 7.2 `check_seat_availability` — success
```json
{
  "program": "Uniform CPA Examination",
  "exam_section": "FAR",
  "window": { "start": "2025-07-21", "end": "2025-08-03" },
  "results": [
    { "site_code": "8743", "city": "Washington", "state": "DC",
      "available_dates": ["2025-07-21", "2025-07-23", "2025-07-28", "2025-07-30"] },
    { "site_code": "8751", "city": "Bethesda", "state": "MD",
      "available_dates": ["2025-07-22", "2025-07-29"] },
    { "site_code": "8774", "city": "Fairfax", "state": "VA",
      "available_dates": [] }
  ]
}
```
Error (two-week rule, CBIC/NASBA): `{ "error": "INVALID_WINDOW", "message": "Please search for appointment dates in two-week intervals." }`

### 7.3 `get_center_calendar` — July 2025 at Bethesda (calendar availability; `calActiveLink` analog from securereg3)
```json
{
  "site_code": "8751",
  "month": 7, "year": 2025,
  "available_dates": ["2025-07-22", "2025-07-29"],
  "closed_dates": ["2025-07-04", "2025-07-05", "2025-07-06"]
}
```

### 7.4 `get_time_slots`
```json
{
  "site_code": "8751", "exam_section": "FAR", "date": "2025-07-29",
  "slots": [
    { "start_time": "08:00", "seats_available": 1 },
    { "start_time": "12:30", "seats_available": 2 }
  ]
}
```

### 7.5 `book_appointment` — success
```json
{
  "confirmation_number": "8885000000902620",
  "appointment": {
    "exam_section": "FAR",
    "test_center": { "site_code": "8751", "city": "Bethesda", "state": "MD",
                     "address": "8120 Woodmont Ave Ste 510, Bethesda, MD 20814" },
    "datetime": "2025-07-29T08:00:00-04:00"
  },
  "receipt": { "payment": "none", "notes": "Exam fee paid to NASBA; Prometric collects fees only for rescheduling/cancellation." },
  "email_sent_to": "fernando.alvarez@example.com"
}
```
Confirmation-number format authenticity: 16-digit, example `8885000000902620` from a real Prometric confirmation PDF; SHRM describes "a 16-digit number (for example 0123456789123456)"; ACFE: "unique 16-digit code provided each time you schedule."
Error: `{ "error": "SLOT_TAKEN", "message": "The seat you selected is no longer available. Seating is on a first-come, first-served basis; please select another time or use the Seat Availability Tool." }`

### 7.6 `quote_reschedule_fee` / `reschedule_appointment` — fee tiers (NASBA FAQ + gleim/another71)
```json
{
  "quote_id": "Q-9001",
  "appointment_id": "APPT-1",
  "current_datetime": "2025-07-29T08:00:00-04:00",
  "proposed_datetime": "2025-07-31T12:30:00-04:00",
  "fee_amount": 35.00,
  "fee_tier": "standard",
  "valid_until": "2025-07-02T15:17:00-04:00"
}
```
After applying: `{ "new_confirmation_number": "8885000000902621", "fee_charged": 35.00, "status": "rescheduled" }`

### 7.7 `cancel_appointment` — success (≥61 days → free)
```json
{
  "confirmation_number": "8885000000902620",
  "status": "cancelled",
  "refund_eligibility": "No fee. Cancellation at least 61 days before the appointment (NASBA).",
  "slot_released": true
}
```

### 7.8 `create_availability_alert` + `poll_availability_alerts`
```json
{
  "alert_id": "AL-77",
  "candidate_id": "C-1001",
  "test_center_ids": ["8774", "8779"],
  "exam_section": "FAR",
  "window": { "start": "2025-07-21", "end": "2025-08-03" },
  "status": "active",
  "created_at": "2025-07-02T13:00:00-04:00"
}
```
```json
{
  "checked": ["AL-77"],
  "new_notifications": [
    {
      "notification_id": "N-5001",
      "alert_id": "AL-77",
      "slot": { "site_code": "8774", "city": "Fairfax", "state": "VA",
                "date": "2025-07-28", "start_time": "09:30" },
      "message": "FAR seat opened: Prometric – Fairfax, VA on 2025-07-28 at 09:30. Book now at proscheduler.prometric.com.",
      "created_at": "2025-07-03T08:15:00-04:00"
    }
  ]
}
```
Authenticity note: availability **alerts are not a Prometric-offered API**; they are the documented pattern of real third-party tools that "monitors Prometric seat availability and sends you an email when a testing slot opens that matches what you are looking for" (ExamAlerts.io) and `nash268/prometric-scheduler`'s cron-driven "checks for available dates and alerts the user once seats are found." The environment implements alerts as polling of the real `check_seat_availability` surface, and this is stated honestly in-world.

### 7.9 `get_booking_policy` — rules surfaced to the agent
```json
{
  "minimum_advance_booking_days": 5,
  "recommended_advance_days": 45,
  "max_lookahead_months": 6,
  "search_window_days": 14,
  "reschedule_fees": [
    { "days_before": ">= 61", "fee": 0 },
    { "days_before": "5 - 60", "fee": 35.00 },
    { "days_before": "2 - 5", "fee": "full Prometric seat fee ($83.76)" },
    { "days_before": "< 1 day", "fee": "no changes allowed" }
  ]
}
```

---

**Source map (inline citations used throughout)**: Prometric CPA page + Seat Availability Tool (`prometric.com/exams/cpa`; tool URL `proscheduler.prometric.com/?prg=CPA&path=seatavail` per ipassthecpaexam.com); NASBA blog "Exam Candidates: How to Navigate the Prometric Website" (Locate/Schedule/Confirm/Reschedule actions; 6-month lookahead; two-week windows; domestic NTS region); NASBA CPA Exam FAQ (NTS one-event rule, ≥5-day booking, ≥61-day free reschedule, 5–60-day fee, 2–5-day full seat fee, <24h no changes, 4-hour sections, six sections, continuous testing); CBIC "Steps to Schedule Prometric Location or Remote Proctoring" (eligibility ID example `a3XUd000000JhinMAC`, first-4-letters rule, two-week intervals, consent/demographics/confirm steps); SHRM/ACFE/CBIC (16-digit confirmation number); Scribd Prometric confirmation PDF (confirmation number `8885000000902620`); `nash268/prometric-scheduler` GitHub (securereg3 controls `masterPage_cphPageBody_ddlPrograms`, `ddlCountry`, `lnkSeatAvail2`, `ddlExam`, `txtSearch`, `btnSearch`, `monthYearlist`, `btnGoCal`, `calActiveLink`; site-code format `8783:LAHORE, PAKISTAN#8783`; cron alert pattern); ExamAlerts.io Reddit (24/7 seat monitoring alerts); Yelp/DSSTTestPrep/MapQuest (real DC-metro center addresses/phones); gleim.com, wallstreetmojo.com, another71.com, universalcpareview.com (fee amounts); NASBA Site Closures page (closure/cancellation behavior).