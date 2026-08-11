# Barksdale Echo Show Workshop Environment

## 1. Direction
A single-scenario operations environment at the **David M. Barksdale Active Older Adult Center** (a real City of Tampa facility) where presenter **Ching** runs a small-group **Echo Show 8** workshop for adults 50+, controls a realistic Echo Show 8 demo unit, and captures participant questions for follow-up. This fills the gap of a *senior-center digital-literacy workshop* environment — no existing environment covers community/senior programming, voice-assistant demos, or participant Q&A capture.

## 2. Overview
The environment reproduces the operations of the **David M. Barksdale Center** ("an active older adult facility… designed to serve seniors 50 years old and older," per the City of Tampa), which requires an annual **Rec Card ($15/year)** to participate in most programs and registers participants through **WebTrac** (Vermont Systems' `myvscloud.com` online registration portal). Ching schedules a small-group workshop in the center's **Open Computer Lab**, presents it against the real weekly activity calendar, demos an **Amazon Echo Show 8 (3rd Gen, 2023)** using the device's real capabilities and privacy controls, and logs every participant question with a follow-up channel (email/phone/in-person) and due date. The demo content mirrors Amazon's **Alexa Smart Properties for Senior Living** use cases (call family, set reminders, play music, ask property questions, control smart-home devices) and the current remote-caregiving service **Alexa Emergency Assist** ("Alexa, call for help"). Core resources: `center`, `room`, `program`, `participant`/`household`, `registration`, `echo_device`, `demo_stage`, and `question`; tools are grouped into facility/scheduling, WebTrac-style registration, device demo, and Q&A follow-up.

## 3. Entities

### center (singleton)
The facility itself. Sources: City of Tampa Seniors page (tampa.gov/parks-and-recreation/activities-recreation/seniors) and Barksdale Center Daily Calendar (tampa.gov/parks-and-recreation/activities-recreation/seniors/barksdale-center-daily-calendar).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `name` | string | default `"David M. Barksdale Active Older Adult Center"` | Official name ("David M Barksdale Active Older Adult Center" section heading on the City of Tampa Seniors page) |
| `address` | string | `"1801 N Lincoln Ave, Tampa, FL 33607"` | Official address |
| `phone` | string | `"(813) 348-1180"` | Official front-desk line |
| `open_hours` | dict | Mon–Fri 08:00–18:00; Sat–Sun closed | "Open weekdays, 8 am-6 pm"; Sat–Sun closed |
| `min_age` | int | `50` | "designed to serve seniors 50 years old and older" |
| `rec_card_required` | bool | `true` | "Rec Cards are required" for most programs |
| `rec_card_cost` | money | `15.00` USD/yr | "A senior Rec Card in Tampa costs $15 per year for citizens 50 and older" |
| `registration_system` | string | `"WebTrac"` | "WebTrac is our Online Registration program" (fltampaweb.myvscloud.com) |

### room
Spaces named by official sources. Capacity is a workshop-planning value only (city does not publish Barksdale room capacities); the small-group default of 15 follows Senior Planet/AARP live classes ("often have as few as 12 to 15 people" — AARP). Sources: Barksdale Daily Calendar (Dining Room), findhelp.org Barksdale listing (Open Computer Lab, Fitness Room).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | PK | e.g. `open_computer_lab`, `dining_room`, `fitness_room` |
| `name` | string | required | "Open Computer Lab", "Dining Room", "Fitness Room" |
| `capacity` | int | default `15` | planning capacity; small-group workshop convention (Senior Planet/AARP) |
| `notes` | string | optional | e.g. "Movie (Dining Room)" per calendar |

### program (workshop)
A class/activity at the center. Reference programs come from the official Daily Calendar; the new Echo Show workshop is an instructor-led program of the same kind (cf. real "iPhone Class; 4 weeks, space limited (Rosie)"). Sources: tampa.gov daily calendar; findhelp.org program list; Senior Planet/AARP class model.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | PK | e.g. `line_dancing_mon`, `echo_show_workshop` |
| `title` | string | required | e.g. `"Echo Show 8 for Active Older Adults"` |
| `presenter` | string | default `"Ching"` | instructor/leader |
| `weekday` | enum | Mon..Fri | center closed weekends |
| `start_time` / `end_time` | time | within 08:00–18:00 | |
| `room_id` | FK → room | default `open_computer_lab` | |
| `capacity` | int | default `15`, "space limited" | |
| `fee` | money | default `0.00` | many center activities are free |
| `rec_card_required` | bool | default `true` | |
| `status` | enum | `draft` `scheduled` `in_progress` `completed` `cancelled` | lifecycle |
| `notes` | string | optional | e.g. "4 weeks, space limited" |

### household / participant
WebTrac-style accounts. Sources: Tampa Parks & Rec FAQ (WebTrac account = household; "account must have a valid email address and birthdate for the member"; residency needs "2 recent forms of address identification"); Seniors page (50+, senior Rec Card at resident rate).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `household_id` | string | PK | WebTrac household |
| `primary_contact` | string | required | name/email/phone of account holder |
| `residency` | enum | `resident` / `non_resident` | seniors pay resident rate regardless of residency |
| `participant_id` | string | PK | member of household |
| `first_name` / `last_name` | string | required | |
| `birthdate` | date | required; age ≥ 50 enforced | "proof of birthdate requirement" (WebTrac) |
| `age` | int | derived from birthdate | |
| `email` | string | required (WebTrac valid email) | |
| `phone` | string | optional | |
| `rec_card_status` | enum | `active` / `expired` / `none` | active card required for most programs |
| `rec_card_expires` | date | +1 year from purchase | annual pass |

### registration
Source: Tampa Parks & Rec FAQ (all participants "must be registered in our software system"; online availability flag; "Available" vs facility-direct).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `registration_id` | string | PK | |
| `participant_id` | FK | | |
| `program_id` | FK | | |
| `status` | enum | `registered` `waitlisted` `attended` `no_show` `cancelled` | |
| `source` | enum | `web` / `phone` / `walk_in` | "We allow registrations online and in-person" |
| `registered_at` | datetime | | |

### echo_device
The demo unit. Specs are the real Echo Show 8 (3rd Gen, 2023). Sources: Amazon press release 2023-09-20 (press.aboutamazon.com), PCMag UK review, pocket-lint comparison, official Echo Show 8 Quick Start Guide (QSG, "22-002730-01_EchoShow8_Gen2_Online_QSG").
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `device_id` | string | PK | ASP-style device id (fleet-managed) |
| `model` | string | `"Echo Show 8"` | |
| `generation` | int | `3` | 2023 release |
| `serial_number` | string | required | |
| `room_id` | FK | `open_computer_lab` | |
| `online` | bool | default `true` | device connectivity |
| `wake_word` | string | `"Alexa"` | configurable via ASP console |
| `mic_muted` | bool | default `false` | mic/camera off button disconnects power; red light illuminates (ASP FAQ) |
| `camera_covered` | bool | default `false` | mechanical privacy slider |
| `display` | string | `"8\" HD 1280×800"` | real spec |
| `camera` | string | `"13MP, auto-framing, privacy shutter"` | real spec |
| `chip` | string | `"Octa-core with AZ2 neural engine"` | real spec |
| `audio` | string | `"2× 2\" drivers, passive bass radiator, spatial audio"` | real spec |
| `smart_home_hub` | string | `"Zigbee, Sidewalk, Thread, Bluetooth, Matter"` | real spec |

### demo_stage
The workshop agenda, one row per live segment. Capabilities are real Echo Show 8 / ASP / Emergency Assist features. Sources: QSG "Things to try", Amazon help (video calls), ASP senior-living page, aboutamazon.com (Alexa+ guide), Alexa Together/Emergency Assist press.
| Field | Type | Description |
|---|---|---|
| `id` / `order` | string / int | e.g. `welcome_privacy` (1) … `safety_caregiving` (8) |
| `name` | string | e.g. "Privacy basics" |
| `duration_min` | int | e.g. 10 |
| `description` | string | what Ching demonstrates |
| `commands` | list | real utterances + expected Alexa responses (see Reference Data C) |

### question
The captured follow-up log (user-specified core function; modeled on Senior Planet's question-driven classes — "students benefit from asking questions," AARP — and the center's front-desk phone follow-up, (813) 348-1180).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `question_id` | string | PK | |
| `participant_id` | FK | | |
| `program_id` | FK | | |
| `demo_stage_id` | FK | optional | which demo segment prompted it |
| `text` | string | required | verbatim question |
| `topic` | enum | see Reference Data F | classification |
| `status` | enum | `open` → `answered` → `closed` | lifecycle |
| `follow_up_channel` | enum | `email` / `phone` / `in_person` | how Ching will respond |
| `follow_up_due` | date | default +3 business days | |
| `follow_up_owner` | string | default `"Ching"` | |
| `notes` / `resolution` | string | optional | |
| `created_at` / `resolved_at` | datetime | | |

## 4. Tools

### Facility & scheduling
- **`get_center_profile()`** → returns the `center` singleton (name, address, phone, hours, min_age, rec card policy). *Source: tampa.gov seniors + daily calendar.*
- **`get_daily_calendar(weekday)`** → returns the official Barksdale weekly schedule for that weekday (programs with time, title, instructor, location, notes). *Source: tampa.gov Barksdale Daily Calendar.*
- **`list_rooms()`** → rooms at the center. *Source: calendar (Dining Room), findhelp (Open Computer Lab, Fitness Room).*
- **`check_room_availability(room_id, date, start_time, end_time)`** → `{available: bool, conflicts: [...]}`; conflicts come from the weekly calendar + already-scheduled workshops. Enforces center open hours (Mon–Fri 08:00–18:00). Errors: `INVALID_HOURS`, `CENTER_CLOSED`, `ROOM_CONFLICT`. *Source: open-hours rule from tampa.gov.*
- **`schedule_workshop(title, presenter, room_id, date, start_time, end_time, capacity, fee, rec_card_required)`** → creates a `program` in `scheduled` state; validates hours, weekday, room conflict, capacity>0. Errors as above plus `INVALID_CAPACITY`. *Source: real center classes are scheduled against this calendar.*

### Registration (WebTrac-style)
- **`create_household(primary_contact, email, phone, address, residency)`** → household; residency governs Rec Card rate. *Source: WebTrac FAQ ("create an account"; "Rec Card fees based on your residency").*
- **`add_participant(household_id, first_name, last_name, birthdate, email, phone)`** → participant; error `AGE_REQUIREMENT` if age < 50 ("designed to serve seniors 50 years old and older"). *Source: WebTrac birthdate requirement + Seniors page.*
- **`purchase_rec_card(participant_id)`** → sets `rec_card_status=active`, expiry +1 year, fee $15 (senior rate regardless of residency). Errors: `ALREADY_ACTIVE`. *Source: Seniors page; FAQ.*
- **`register_participant(participant_id, program_id, source)`** → creates `registration`; errors `REC_CARD_REQUIRED` / `REC_CARD_EXPIRED` (active card must cover program duration), `AGE_REQUIREMENT`, `WORKSHOP_FULL` ("space limited"), `REGISTRATION_CLOSED` (program not in open state), `ALREADY_REGISTERED`. *Source: FAQ (Rec Card required; "all participants must be registered"; space-limited classes).*
- **`list_participants(program_id)`** → registrations with participant + rec-card status. *Source: FAQ household/participant model.*
- **`mark_attendance(program_id, participant_id, status)`** → `attended`/`no_show`. *Operational (roster management, cf. WebTrac activity records).*

### Device demo
- **`get_device_status(device_id)`** → echo_device state (online, wake word, mic/camera, firmware). *Source: ASP fleet management ("configure… which wake word the device responds to"); QSG privacy controls.*
- **`demo_alexa_command(device_id, utterance, stage_id)`** → simulates the live demo: validates the utterance against the command catalog (Reference Data C), returns the **real Alexa behavior/expected response**, and mutates demo state where applicable (timer started, music now playing, call initiated, smart home endpoint state flipped). Rejects unknown utterances with `UNSUPPORTED_COMMAND` (devices only do what real Alexa does). If `mic_muted` and utterance is voice-triggered, returns `MIC_CAMERA_OFF`. *Sources: QSG "Things to try" expected behaviors; Amazon forum (video calls); Alexa Smart Home API shape for smart-home commands; ASP privacy note ("voice recordings are not saved").*
- **`set_device_privacy(device_id, mic_muted, camera_covered)`** → toggles privacy controls; when muted, power to mic/camera is disconnected and a red light illuminates (returned in status). *Source: ASP FAQ ("the power to the camera and microphone are disconnected and a dedicated red light is illuminated"); QSG.*
- **`show_demo_stage(stage_id)`** → returns the stage agenda (name, description, command list) so Ching can follow the script. *Source: demo agenda derived from real device capabilities.*
- **`start_demo(program_id, device_id)`** → sets program `in_progress`, initializes device state for the demo. *Operational.*

### Q&A follow-up
- **`log_question(program_id, participant_id, text, topic, demo_stage_id, follow_up_channel, follow_up_due)`** → creates `question` (status `open`, owner Ching). Errors: `PARTICIPANT_NOT_REGISTERED`, `EMPTY_TEXT`. *Model: Senior Planet question-driven classes (AARP); center follow-up by phone.*
- **`list_questions(program_id, status)`** → questions, optionally filtered. *Operational.*
- **`update_question(question_id, status, follow_up_channel, follow_up_due, notes, resolution)`** → moves `open→answered→closed`; sets `resolved_at` on `closed`. Error `INVALID_TRANSITION` (e.g. open→closed). *Operational.*
- **`generate_follow_up_list(program_id)`** → summary of open questions grouped by channel with due dates (the "capture for follow-up" deliverable). *Operational.*

## 5. State & Rules
- **Open-hours rule**: center open Mon–Fri 08:00–18:00, closed Sat/Sun; no workshop may be scheduled outside these windows. *Source: tampa.gov.*
- **Age rule**: all center programs are for adults 50 and older; participant registration enforces it. *Source: tampa.gov Seniors page.*
- **Rec Card rule**: a current Rec Card ($15/yr for seniors 50+) is required to participate in most programs; a registration fails with an expired/nonexistent card; seniors pay the resident rate regardless of residency. *Source: tampa.gov Seniors page; FAQ.*
- **Registration rule**: first-come, first-served via WebTrac; some programs show "Available" online, others require facility-direct registration; capacity is "space limited". *Source: FAQ; daily calendar (iPhone Class "space limited").*
- **Workshop lifecycle**: `draft → scheduled → in_progress → completed` (or `cancelled`); registration only while `scheduled`/`in_progress`; attendance recorded at `in_progress`. *Operational, mirrors center class workflow.*
- **Question lifecycle**: `open → answered → closed`; only `open` items appear in the follow-up list; `resolved_at` stamped on close. *Operational.*
- **Device rules**: wake word is "Alexa"; a blue indicator shows when audio is being sent to Amazon's cloud; muting the mic/camera cuts power to both and lights a red indicator; camera privacy slider physically covers the lens; voice purchasing is **not** available on ASP-style devices; voice recordings are **not** saved on ASP devices — Ching teaches these as demo talking points and the demo tool enforces them (e.g., no video call while muted). *Sources: QSG privacy section; ASP FAQ ("Voice purchasing… is not currently available"; "Voice recordings… are not stored").*
- **Demo realism rule**: `demo_alexa_command` only accepts real, documented utterances (Reference Data C); the smart-home segment uses the real Alexa Smart Home API response contract (`Alexa.PowerController` `TurnOn`/`TurnOff` with `powerState` context). *Source: Alexa Smart Home Skill API.*
- **Caregiving currency rule**: the demo presents **Alexa Emergency Assist** as the current remote-caregiving service and notes that its predecessor **Alexa Together** ($19.99/mo, Urgent Response, Circle of Support of up to 10 caregivers) was discontinued (Amazon: "Alexa Together is no longer available. You can now subscribe to Alexa Emergency Assist"). *Source: aboutamazon.com update May 21, 2025.*

## 6. Reference Data

### A. Weekly activity calendar — official Barksdale schedule (tampa.gov)
| Day | Time | Activity | Instructor/Location/Notes |
|---|---|---|---|
| Mon | 10:00–10:45 | Line Dancing | Gail |
| Mon | 10:00–10:45 | Arts and Crafts | Rosie |
| Mon | 11:00–11:45 | Bingo | Clarence |
| Mon | 11:00–11:45 | Conditioning | Meredith |
| Mon | 12:00–12:45 | Circuit Training | Charlie |
| Mon | 13:00–13:45 | Dominoes | |
| Mon | 13:00–15:00 | Pickleball Lessons | |
| Mon | 15:00–17:30 | Pickleball Open Play | |
| Tue | 10:00–TBD | 9-Ball | Charlie |
| Tue | 11:00–11:45 | Strength Training | Clarence |
| Tue | 12:00–12:45 | Chair Yoga | Rosie |
| Tue | 13:00–13:45 | Urban Line Dancing | Latricia |
| Tue | 14:00–17:30 | Pickleball Open Play | |
| Wed | 09:00–09:45 | Morning Walk | Rosie |
| Wed | 10:00–10:45 | HIIT | Meredith |
| Wed | 11:00–11:45 | Beginner Line Dancing | Gail |
| Wed | 12:00–12:45 | Strength Training | Clarence |
| Wed | 13:00–13:45 | Circuit Training | Charlie |
| Wed | 14:00–17:30 | Pickleball Open Play | |
| Thu | 10:00–TBD | 9-Ball | Charlie |
| Thu | 10:00–12:00 | Art/Painting | |
| Thu | 11:00–11:45 | Strength Training | Clarence |
| Thu | 11:00–13:00 | Bridge | |
| Thu | 12:00–12:45 | Chair Yoga | Rosie |
| Thu | 14:00–17:30 | Pickleball Open Play | |
| Fri | 10:00–TBD | 8-ball | Charlie |
| Fri | 10:00–10:45 | Line Dancing | Gail |
| Fri | 11:00–11:45 | iPhone Class | Rosie; 4 weeks, space limited |
| Fri | 13:00–15:00 | Movie | Dining Room |
| Fri | 14:00–17:30 | Pickleball Open Play | |

Other center offerings (findhelp.org): Sewing/Quilting, Painting Class, Clay Hand Built, Open Computer Lab, Cooking Class, Chair Exercise, Group Exercise, Table Games, Crafts, Open Fitness Room; guest presentations (e.g., Wellcare on understanding your bill; Tampa PD on safety and scams).

### B. Echo Show 8 (3rd Gen, 2023) spec table (Amazon press release 2023-09-20; PCMag; pocket-lint)
| Attribute | Value |
|---|---|
| Display | 8" HD touchscreen, 1280×800, edge-to-edge glass |
| Camera | 13MP, centered, auto-framing, mechanical privacy shutter |
| Processor | Octa-core SoC with Amazon AZ2 Neural Network Engine |
| Audio | 2× 2" drivers + passive bass radiator; spatial audio; room adaptation |
| Smart home hub | Zigbee, Sidewalk, Thread, Bluetooth, Matter |
| Adaptive Content | on-device computer vision adjusts UI by proximity; Visual ID personalization |
| Price (launch) | $149.99 |
| Dimensions / weight | 200 × 139 × 106 mm; 1034 g |
| Controls | mic/camera off button, camera cover slider, volume up/down |
| Privacy | wake word + blue indicator; view/delete voice history in Alexa app |

### C. Alexa command catalog for the demo (real utterances from the official Echo Show 8 QSG "Things to try" and Amazon help; expected responses are the real device behaviors)
| Stage | Utterance | Expected Alexa behavior |
|---|---|---|
| Privacy basics | "Alexa, go to Settings" (or swipe down) | opens Settings |
| Video calling | "Alexa, video call [contact]" / "Alexa, call [contact]" | initiates video/audio call to the contact's Echo or Alexa app |
| Timers & reminders | "Alexa, set a 10-minute timer." | "10 minutes. Starting now."; timer shown on screen |
| Timers & reminders | "Alexa, remind me to water the plants." | reminder created |
| Timers & reminders | "Alexa, what's on my calendar today?" | calendar readout |
| Music & entertainment | "Alexa, play music for cooking." | music starts (default service) |
| Music & entertainment | "Alexa, what song is this?" | identifies playing song |
| Music & entertainment | "Alexa, play Virgin Radio." | live radio plays |
| Smart home | "Alexa, turn on the lights." | light endpoint `powerState=ON` (Alexa Smart Home API contract) |
| Smart home | "Alexa, what's the living room temperature?" | temperature readout |
| Smart home | "Alexa, open my smart home dashboard." | full-screen smart home dashboard |
| Info & news | "Alexa, show me the news." / "Alexa, show me the weather." | news/weather card on screen |
| Info & news | "Alexa, who was the first man on the moon?" | answers "Neil Armstrong" |
| Info & news | "Alexa, when is sunset?" | local sunset time |
| Photos | "Alexa, show my photos." | Amazon Photos slideshow |
| Caregiving & safety | "Alexa, call for help." | connects to Urgent Response agent (Alexa Emergency Assist; 24/7, works on Echo devices) |

### D. Demo agenda (8 stages, ~75 min total; structure modeled on Senior Planet ~1-hour live tech classes, AARP)
1. Welcome & privacy basics (10 min) — wake word, blue indicator, mic/camera off, camera cover, voice history
2. Video calling (10 min) — "Alexa, video call…"; inbound calling to family (ASP)
3. Timers, reminders & calendar (10 min)
4. Music & entertainment (10 min)
5. Smart home control (10 min) — built-in Zigbee/Thread/Matter hub
6. Information: weather, news, property questions (10 min) — ASP: activity schedule, meal menus
7. Photos & accessibility (10 min) — Amazon Photos; captions, adaptive listening, larger text
8. Caregiving & safety (5 min) — Alexa Emergency Assist ("Alexa, call for help"); Alexa Together → Emergency Assist history

### E. Sample participants (representative seed data — not real individuals; ages 50+; Rec Card statuses varied)
| Name | Age | Residency | Rec Card |
|---|---|---|---|
| Gloria Alvarez | 72 | resident | active |
| Robert Chen | 66 | resident | active |
| Margaret Doyle | 81 | non_resident | expired |
| Arthur Evans | 58 | resident | none |
| Helen Foster | 75 | resident | active |
| James Grant | 69 | non_resident | active |
| Dorothy Hayes | 84 | resident | expired |
| Irene Jackson | 63 | resident | active |
| Kenneth Lee | 70 | resident | active |
| Maria Lopez | 77 | non_resident | active |
| Nancy Moore | 68 | resident | none |
| Oscar Perez | 74 | resident | active |
| Ruth Simmons | 79 | resident | active |
| Walter Thomas | 65 | resident | active |

### F. Question topics (enum for `question.topic`)
`privacy_security`, `video_calling`, `timers_reminders`, `music_entertainment`, `smart_home`, `cost_purchase`, `setup_at_home`, `accessibility`, `caregiving_safety`, `other`.

## 7. Response Examples
Shapes are modeled on the real WebTrac activity-detail fields ("prices, dates, times, locations, activity description" — Tampa FAQ), the official tampa.gov calendar structure, the real Alexa Smart Home Skill API response contract, and the user-specified Q&A follow-up deliverable.

### `get_center_profile`
```json
{
  "center": {
    "name": "David M. Barksdale Active Older Adult Center",
    "address": "1801 N Lincoln Ave, Tampa, FL 33607",
    "phone": "(813) 348-1180",
    "open_hours": {"monday_friday": "8:00 AM - 6:00 PM", "saturday_sunday": "closed"},
    "min_age": 50,
    "rec_card_required": true,
    "rec_card_cost": 15.00,
    "registration_system": "WebTrac",
    "source": "tampa.gov/parks-and-recreation/activities-recreation/seniors"
  }
}
```

### `get_daily_calendar("friday")`
```json
{
  "weekday": "friday",
  "programs": [
    {"id": "8ball_fri", "title": "8-ball", "start_time": "10:00", "end_time": "TBD", "instructor": "Charlie"},
    {"id": "line_dancing_fri", "title": "Line Dancing", "start_time": "10:00", "end_time": "10:45", "instructor": "Gail"},
    {"id": "iphone_class_fri", "title": "iPhone Class", "start_time": "11:00", "end_time": "11:45", "instructor": "Rosie", "notes": "4 weeks, space limited"},
    {"id": "movie_fri", "title": "Movie", "start_time": "13:00", "end_time": "15:00", "location": "Dining Room"},
    {"id": "pickleball_open_fri", "title": "Pickleball Open Play", "start_time": "14:00", "end_time": "17:30"}
  ]
}
```

### `schedule_workshop(...)` → `register_participant(...)` (WebTrac-style activity detail)
```json
{
  "registration": {
    "registration_id": "REG-1042",
    "activity": {
      "activity_id": "ECHO-SHOW-8-WS",
      "title": "Echo Show 8 for Active Older Adults",
      "description": "Hands-on demo of the Amazon Echo Show 8 smart display: video calls, timers, music, smart home, accessibility, and safety.",
      "category": "Senior Programs (SNR)",
      "start_date": "2026-03-06", "end_date": "2026-03-06",
      "start_time": "11:00", "end_time": "12:15",
      "location": "Open Computer Lab",
      "price": 0.00,
      "capacity": 15,
      "seats_remaining": 12,
      "availability": "Available"
    },
    "participant": {"participant_id": "P-2107", "name": "Gloria Alvarez", "age": 72, "rec_card_status": "active"},
    "source": "web",
    "status": "registered",
    "registered_at": "2026-02-25T09:14:00Z"
  }
}
```

### `demo_alexa_command(device_id, "Alexa, set a 10-minute timer.", "timers_reminders")`
```json
{
  "command": {"device_id": "ECHO-8-001", "utterance": "Alexa, set a 10-minute timer.", "stage": "timers_reminders"},
  "alexa_response": "10 minutes. Starting now.",
  "display_content": {"type": "timer", "countdown_seconds": 600, "ring_volume": "normal"},
  "privacy_state": {"mic_muted": false, "camera_covered": false, "wake_word": "Alexa"},
  "timestamp": "2026-03-06T11:05:22Z"
}
```

### `demo_alexa_command(..., "Alexa, turn on the lights.", "smart_home")` — real Alexa Smart Home API response contract
```json
{
  "event": {
    "header": {"namespace": "Alexa", "name": "Response", "messageId": "msg-9921", "payloadVersion": "3"},
    "endpoint": {"endpointId": "lab-lamp-01"},
    "payload": {}
  },
  "context": {
    "properties": [
      {"namespace": "Alexa.PowerController", "name": "powerState", "value": "ON",
       "timeOfSample": "2026-03-06T11:06:01Z", "uncertaintyInMilliseconds": 500}
    ]
  },
  "device_state": {"mic_muted": false, "camera_covered": false}
}
```

### `log_question(...)` → `generate_follow_up_list(...)`
```json
{
  "question": {
    "question_id": "Q-77",
    "participant_id": "P-2109",
    "program_id": "ECHO-SHOW-8-WS",
    "demo_stage_id": "video_calling",
    "text": "Can I video call my granddaughter if she doesn't have an Echo?",
    "topic": "video_calling",
    "status": "open",
    "follow_up_channel": "email",
    "follow_up_due": "2026-03-11",
    "follow_up_owner": "Ching",
    "created_at": "2026-03-06T11:09:40Z"
  }
}
```
```json
{
  "workshop_id": "ECHO-SHOW-8-WS",
  "open_questions": 6,
  "by_channel": {
    "email": [
      {"question_id": "Q-77", "participant": "Helen Foster", "topic": "video_calling",
       "text": "Can I video call my granddaughter if she doesn't have an Echo?", "due": "2026-03-11"},
      {"question_id": "Q-79", "participant": "Maria Lopez", "topic": "cost_purchase", "due": "2026-03-11"}
    ],
    "phone": [
      {"question_id": "Q-78", "participant": "Arthur Evans", "topic": "setup_at_home",
       "text": "Do I need Wi-Fi at home for this?", "due": "2026-03-11"}
    ],
    "in_person": [
      {"question_id": "Q-80", "participant": "Ruth Simmons", "topic": "privacy_security", "due": "2026-03-12"}
    ]
  },
  "overdue": 0
}
```

**Sources cited throughout:** City of Tampa — Seniors page, Barksdale Center Daily Calendar, Parks & Recreation FAQ (WebTrac/Rec Card); findhelp.org David Barksdale Active Adult Center listing; AARP — "Senior Planet, AARP's Virtual Community Center Offer Free Classes"; OATS — Senior Planet from AARP; Amazon — press release 2023-09-20 (Echo Show 8 3rd Gen), press.aboutamazon.com Alexa Together update (May 21, 2025), developer.amazon.com Alexa Smart Properties for Senior Living, Alexa Smart Properties FAQ, official Echo Show 8 Quick Start Guide ("22-002730-01"), Amazon Customer Service help pages (video calls, photo display, Alexa Emergency Assist); Blocker et al. 2022, *Developing an Instructional Suite for the Amazon Echo to Support Novice Older Adults' Use* (PMC10961977) for the workshop's instructional design grounding.