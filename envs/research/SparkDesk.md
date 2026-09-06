# SparkDesk — A Senior STEM Circuit-Building Workshop Facilitation Environment

## 1. Direction
**SparkDesk** fills the gap of *live workshop facilitation*: unlike LearnHub (a course-management LMS) or TheLineKitchen (a service kitchen), it simulates the real-time job of a workshop facilitator who must keep **six senior participants** moving through a hands-on circuit build — tracking per-participant build progress (modeled as Arduino IoT Cloud Things/Properties), answering their questions (drawn verbatim from the SparkFun Inventor's Kit troubleshooting canon), and collecting their feedback (modeled as Typeform survey responses) — while discovering each participant's hidden learning profile and managing shared component inventory, attention, and time.

## 2. Overview
The agent is the facilitator of a **two-session, 180-minute** "Light Up Your Life" electronics workshop in which six older adults (60+) each build a **Blink-an-LED circuit** from a no-solder kit (the SparkFun SIK Circuit 1A build: baseplate assembly → LED/resistor insertion → jumper wiring → sketch upload → verified blink). Each participant has a **hidden profile** — prior experience, dexterity, vision comfort, confidence, stamina, and learning style (visual/verbal/hands-on) — that deterministically drives how fast they build, which questions they ask, whether they damage components, and how they react to help. The facilitator's core loop is: observe the workshop dashboard → answer questions correctly **and in the right help mode** → assist participants and check in one-on-one → run feedback polls → replace damaged components from shared inventory → advance time (5-minute ticks). Success requires all six builds reach `blink_verified = true` **and** average feedback satisfaction ≥ 4.0/5 within 36 ticks without exhausting spares.

The environment is grounded in four real systems: **Eventbrite v3** (workshop/attendee layer: `event`, `attendee` with `checked_in`/`status`/`profile`/`answers`), **Arduino IoT Cloud REST API** (build state layer: each participant's build is a *Thing* whose *Properties* are the build steps, with `READ_WRITE`, `ON_CHANGE`, `last_value`, and the `publish` endpoint), **SparkFun Inventor's Kit v4.1 guide** (the actual 8 build steps, parts inventory, and the verbatim troubleshooting Q&A used as the question bank), and **Typeform Responses API** (feedback poll responses with `rating`/`opinion_scale`/`long_text` answers). The senior-participant framing follows real programs such as SARCNET's no-soldering STEM workshops ("components are provided, with pre-formed leads, in a kit together with full instructions"), STEAMwSeniors, and AARP Senior Planet / OLLI lifelong-learning offerings.

---

## 3. Entities

### 3.1 Workshop
Analog: **Eventbrite Event** (id, name, start/end with timezone, status, capacity, is_free, online_event, currency) — [Eventbrite Platform Docs](https://www.eventbrite.com/platform/docs/api-basics).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `workshop_id` | string | auto, prefix `wks_` | Unique identifier. Immutable. |
| `name` | string | 1-100 chars, default `"Light Up Your Life: Build a Blinking LED Circuit"` | Workshop title. |
| `start_at` / `end_at` | string (ISO 8601) | end after start | Session bounds; the sim runs 180 minutes regardless. |
| `timezone` | string | default `"America/New_York"` | IANA timezone (Eventbrite `start.timezone`). |
| `status` | string | `scheduled` → `live` → `ended` | Lifecycle state (Eventbrite event status semantics). |
| `capacity` | integer | fixed `6` | Max attendees. |
| `is_free` | boolean | default `true` | Free community workshop. |
| `online_event` | boolean | default `false` | In-person. |
| `currency` | string | `"USD"` | Eventbrite `currency`. |
| `tick` | integer | 0..36, default 0 | 5-minute ticks elapsed (180 min ÷ 5). |
| `minute` | integer | derived `tick × 5` | Minutes elapsed. |
| `attention` | integer | 0..3, refills to 3 each tick | Interventions available this tick. |
| `phase` | string | `setup` → `building` → `wrap_up` | Derived from tick (ticks 0-1 setup, 2-32 building, 33-36 wrap_up). |
| `avg_satisfaction` | float | nullable | Latest poll average (1-5); hidden until first poll. |
| `incident_count` | integer | 0+ | Damaged/burned components so far. |

### 3.2 Participant
Analog: **Eventbrite Attendee** — "an individual holding a ticket to, and planning to attend or having attended, an Event. The model is one Attendee per ticket" — with `profile`, `checked_in`, `status`, `answers`, `created`, `changed` ([Eventbrite Attendees Docs](https://www.eventbrite.com/platform/docs/attendees)). The pre-workshop registration survey (`answers`) asks "How much experience do you have with electronics?" Hidden attributes never appear; they are only inferred via qualitative hints from `check_in_participant` and feedback comments.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `participant_id` | string | auto, prefix `prt_` | Unique. Immutable. |
| `profile` | dict | `{first_name, last_name, email, name}` | Attendee profile. Visible. |
| `checked_in` | boolean | default `true` at workshop start | Attendee `checked_in`. |
| `status` | string | `"attending"`, `"Checked In"`, `"not_attending"` | Attendee `status`. |
| `ticket_class_name` | string | default `"Senior Electronics"` | Attendee `ticket_class_name`. |
| `answers` | list | `[{question_id, text}]` | Registration answers; only experience self-report is visible. |
| `created` / `changed` | string | ISO 8601 | Attendee timestamps. |
| **Hidden:** `experience_level` | integer | 0 (none) – 3 (hobbyist) | Baseline speed and question selection. |
| **Hidden:** `dexterity` | integer | 1–5 | Physical-step success; low ⇒ fumbled legs, component damage. |
| **Hidden:** `vision_comfort` | integer | 1–5 | Reading resistor color bands/leg polarity; low ⇒ wrong part chosen. |
| **Hidden:** `confidence` | integer | 1–5 | Likelihood of asking vs. struggling silently; drops on wrong answers. |
| **Hidden:** `stamina` | integer | 1–5, decays per tick by hidden `fatigue_rate` | Speed late in session; restored by `take_break`. |
| **Hidden:** `learning_style` | string | `visual` \| `verbal` \| `hands_on` | Help-mode match drives intervention effectiveness. |
| `satisfaction` | float | 1-5, hidden, starts 3.5 | Only revealed as band/rating via polls. |
| `engagement_band` | string | derived: `"eager"`/`"steady"`/`"flagging"`/`"frustrated"` | Visible qualitative proxy for satisfaction+stamina. |

### 3.3 Build
Analog: **Arduino IoT Cloud Thing** — "a logical representation of a connected object… Each Thing is represented by a collection of Properties" ([ArduinoIoTCloud README](https://github.com/arduino-libraries/ArduinoIoTCloud)).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `build_id` | string | auto, prefix `bld_` | Thing id (e.g. `6e171f42-…` style UUID). |
| `participant_id` | string | FK to Participant | Owner. |
| `device_id` | string | prefix `dev_` | Assigned kit (RedBoard). |
| `name` | string | `"Blink LED — <First Name>"` | Thing name. |
| `properties` | list[BuildProperty] | 8 properties, one per step | Cloud variables. |
| `progress` | float | 0.0–1.0 | Fraction of steps completed (derived). |
| `blink_verified` | boolean | default `false` | Terminal success flag (property `blink_verified`). |

### 3.4 BuildProperty
Analog: **Arduino IoT Cloud Property/Cloud Variable** — has `name`, `type`, `permission` (`READ`, `READWRITE`, `WRITE`), `update_strategy` (`ON_CHANGE` or periodic), and `last_value` ([ArduinoIoTCloud README](https://github.com/arduino-libraries/ArduinoIoTCloud); property JSON shape seen in the Arduino forum example `{"name":"DSP","permission":"READ_WRITE","type":"STATUS","update_strategy":"ON_CHANGE","last_value":true}`).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `property_id` | string | auto, prefix `prp_` | Property id. |
| `build_id` | string | FK to Build | Parent thing. |
| `name` | string | e.g. `led_inserted` | Cloud variable name. |
| `type` | string | `"boolean"` (all steps are boolean) | Property type. |
| `permission` | string | `"READ_WRITE"` | The facilitator can read/write. |
| `update_strategy` | string | `"ON_CHANGE"` | Value changes only when step state changes. |
| `last_value` | boolean | default `false` | Current value. |
| `step_id` | string | FK to BuildStep | Which build step this property tracks. |
| `step_state` | string | `pending` \| `in_progress` \| `done` \| `error` | State machine (§5). |
| `progress` | float | 0.0–1.0 | Accumulated progress on this step. |
| `attempts` | integer | 0+ | Times the step failed. |

### 3.5 Question
Grounded in the **SparkFun Inventor's Kit Circuit 1A Troubleshooting table** — every `body` in the question bank is a verbatim Problem row from that table or a directly derived concept question ([SparkFun Learn, Circuit 1A](https://learn.sparkfun.com/tutorials/sparkfun-inventors-kit-experiment-guide---v41/circuit-1a-blink-an-led)).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `question_id` | string | auto, prefix `qst_` | Unique. |
| `participant_id` | string | FK | Who asked. |
| `build_id` | string | FK | Their build. |
| `step_id` | string | FK to BuildStep | Step they're on. |
| `question_type` | string | `troubleshooting` \| `concept` \| `parts` \| `safety` | Drives which help mode matches. |
| `body` | string | verbatim bank text | What the participant asks. |
| `status` | string | `open` → `answered` → `resolved`; `open` → `escalated` → `answered` | §5 state machine. |
| `created_at` / `answered_at` | string | ISO 8601 | Timestamps. |
| `ticks_open` | integer | 0+ | Escalation trigger (>2). |
| `canonical_tokens` | list[string] | hidden | Reference keywords the correct answer must hit. |
| `hint` | string | visible after one wrong attempt | Pointer to the guide. |

### 3.6 InventoryItem
Analog: the **SparkFun Inventor's Kit v4.1 included-parts list** (RedBoard Qwiic, breadboard, baseplate, USB cable, 330Ω/10K resistors, LEDs, jumper wires, battery holder, screwdriver) ([SparkFun SIK v4.1](https://media.digikey.com/pdf/Data%20Sheets/Sparkfun%20PDFs/KIT-15267_Web.pdf)).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `item_id` | string | auto, prefix `inv_` | Unique. |
| `name` | string | e.g. `330 Ohm Resistor` | Display name. |
| `category` | string | `component` \| `tool` \| `consumable` | Grouping. |
| `stock_total` | integer | fixed per table (§6.4) | Initial stock. |
| `stock_available` | integer | 0..stock_total | Decremented by `replace_component`. |
| `unit_cost` | float | USD | Budget impact (informational; budget not the primary constraint). |

### 3.7 FeedbackPoll & FeedbackResponse
Analog: **Typeform** form + Response — a response has `landing_id`, `token`, `landed_at`, `submitted_at`, `metadata`, and `answers[]`, where a rating question yields `{"field":{...},"type":"number","number":3}` and a long-text question yields `{"type":"text","text":"..."}` ([Typeform Responses JSON docs](https://developers.typeform.com/developers/responses/JSON-response-explanation/)).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `poll_id` | string | auto, prefix `pol_` | Form id. |
| `title` | string | default `"Workshop Feedback"` | Poll title. |
| `status` | string | `draft` → `open` → `closed` | Lifecycle. |
| `started_at` / `closed_at` | string | ISO 8601 | Timing. |

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `response_id` | string | auto, prefix `rsp_` | Typeform `landing_id`. |
| `poll_id` | string | FK | Which poll. |
| `participant_id` | string | FK | Who responded. |
| `submitted_at` | string | ISO 8601 | `submitted_at`. |
| `answers` | list[dict] | rating (number 1-5), confidence (opinion_scale 1-5), comments (long_text) | `answers[]` in Typeform shape. |
| `rating` | float | 1.0–5.0 | Extracted satisfaction. |
| `comment` | string | from hidden-profile comment pool (§6.5) | Qualitative reveal of hidden attributes. |

### 3.8 Incident
Grounded in the SIK failure modes: LEDs burn out if too much current flows ("LEDs can also burn out if too much electricity flows through them, so you should always use a resistor"), and "Jumper wires… can go 'bad' from getting bent too much. The copper wire inside can break" ([SparkFun Circuit 1A](https://learn.sparkfun.com/tutorials/sparkfun-inventors-kit-experiment-guide---v41/circuit-1a-blink-an-led)).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `incident_id` | string | auto, prefix `inc_` | Unique. |
| `participant_id` | string | FK | Who damaged it. |
| `item_id` | string | FK to InventoryItem | Component consumed. |
| `cause` | string | `burned_led` \| `broken_jumper` \| `reversed_polarity` \| `wrong_resistor` | Failure mode. |
| `tick` | integer | 0-36 | When it happened. |

---

## 4. Tools
All tools are the "facilitator API." Interventions cost `attention` (3 per tick). Time only moves via `advance_time`.

| Tool | Parameters | Behavior / Return | Errors |
|---|---|---|---|
| `start_workshop` | — | `scheduled` → `live`; auto-check-in all six attendees (`checked_in=true`, Eventbrite check-in semantics). Returns workshop summary. | `InvalidTransition` |
| `get_workshop_status` | — | Read-only dashboard: phase, tick/minute, attention left, per-participant row (name, current step, progress band, engagement band, satisfaction band = "not yet surveyed" until first poll), incidents, low-stock warnings. | — |
| `list_participants` | `status` (optional: `attending`/`Checked In`/`not_attending`) | Returns Eventbrite-style attendee array (§7.1). | — |
| `get_participant` | `participant_id` | Profile + build summary + open questions + qualitative bands (`energy`: energetic/steady/tired/exhausted; `confidence`: confident/uncertain). Never exposes hidden numbers. | `ParticipantNotFound` |
| `get_build` | `participant_id` | Thing view: all 8 properties with `last_value`, `step_state`, `progress` (§7.2). | `ParticipantNotFound` |
| `get_build_property` | `participant_id`, `property_id` | Single property detail incl. `permission`, `update_strategy`, `step_state`, `attempts`. | `PropertyNotFound` |
| `list_questions` | `status` (optional), `participant_id` (optional) | Question array: body (verbatim), type, step, ticks_open, status (§7.3). | — |
| `answer_question` | `question_id`, `answer_text`, `help_mode` ∈ `explain`/`demonstrate`/`assist`/`troubleshoot` | Scores `answer_text` against `canonical_tokens`. **Correct** → question `answered`→`resolved` next tick, progress +0.15, satisfaction +0.1; if question predicted a latent error, error prevented. **Incorrect** → satisfaction −0.25, confidence −0.3; certain questions (e.g., "which resistor?") trigger an error state. Help-mode match to participant's hidden `learning_style` gives ×1.15 progress on next tick (`visual`↔`demonstrate`, `verbal`↔`explain`, `hands_on`↔`assist`; `troubleshoot` always matches `troubleshooting` questions). Costs 1 attention. | `QuestionNotFound`, `QuestionAlreadyAnswered`, `NoAttention`, `WorkshopNotLive` |
| `assist_participant` | `participant_id`, `assist_type` ∈ `correct_component`/`seat_led`/`bend_legs`/`replace_wire`/`walk_through`/`show_where` | Hands-on help: clears matching `error` states (`seat_led` clears `reversed_polarity`, `replace_wire` clears `broken_jumper`, `correct_component` clears `wrong_value`), progress +0.1. `show_where` counts as `demonstrate`, `walk_through` as `explain`, others as `assist` for style matching. Costs 1 attention. | `ParticipantNotFound`, `NoAttention`, `NothingToAssist` |
| `check_in_participant` | `participant_id` | One-on-one: returns 1-2 qualitative hints from the participant's hint pool (§6.5, e.g. "James squints hard at the color bands"), satisfaction +0.1. Costs 1 attention. | `ParticipantNotFound`, `NoAttention` |
| `run_feedback_poll` | `title` (optional) | Opens poll, every checked-in participant submits (Typeform shape §7.4). Updates `avg_satisfaction`. Cooldown 2 ticks. Costs 1 attention. | `PollCooldown`, `NoAttention`, `WorkshopNotLive` |
| `get_feedback_responses` | `poll_id` (optional, default latest) | Returns FeedbackResponses incl. ratings and comments. | `NoPoll` |
| `check_inventory` | `category` (optional) | Inventory rows with stock (§7.5). | — |
| `replace_component` | `participant_id`, `item_id`, `note` (optional) | Decrements stock, clears component-related `error`, creates Incident. Costs 1 attention. | `ParticipantNotFound`, `ItemNotFound`, `OutOfStock`, `NoAttention` |
| `take_break` | `minutes` ∈ {5,10} (1-2 ticks) | Restores stamina +2 (cap 5) for all participants, advances time by that many ticks (fatigue/decay do **not** run during break). Cannot be called twice in a row. | `BreakCooldown`, `WorkshopOver` |
| `advance_time` | `ticks` ∈ 1..3 | Advances clock; each tick: refill attention to 3, participants progress (§5 rules), new questions spawn, fatigue decays, questions escalate, incidents fire, narrative summary returned. Blocks at tick 36 (`WorkshopOver`). | `WorkshopNotLive`, `WorkshopOver` |
| `get_troubleshooting_guide` | `step_id` (optional) | Returns the reference troubleshooting table (verbatim SparkFun rows) for the step(s) (§7.6). | — |
| `end_workshop` | — | `live` → `ended`. Final report: builds completed, avg satisfaction, incidents, spares left, pass/fail. | `InvalidTransition`, `WorkshopNotLive` |
| `record_note` | `note_text` | Appends facilitator note; no effect. Always succeeds. | — |

---

## 5. State & Rules

### 5.1 Lifecycles
- **Workshop**: `scheduled` →(`start_workshop`)→ `live` →(`end_workshop`)→ `ended`. `tick` runs 0→36; any `advance_time` at tick 36 fails with `WorkshopOver`; the workshop auto-finalizes on the first `end_workshop`.
- **BuildProperty**: `pending` →(progress ≥ 1.0, no latent error)→ `done`; `in_progress` →(step-specific failure roll)→ `error`; `error` →(`assist_participant`/`replace_component`)→ `in_progress` (progress reset to 0.5, `attempts` += 1). Steps are strictly sequential: a step's progress only accrues when the previous step is `done` (SIK ordering).
- **Question**: `open` →(correct answer)→ `answered` →(next tick)→ `resolved`; `open` with `ticks_open` > 2 → `escalated` (satisfaction −0.2, participant pauses); `escalated` →(`answer_question`)→ `answered`.
- **FeedbackPoll**: `draft` →(`run_feedback_poll`)→ `open` →(all responses in)→ `closed`.

### 5.2 Participant progression (per tick, per participant)
`progress_gain = step_base_rate × experience_factor × stamina_factor × confidence_factor × learning_factor`
- `step_base_rate` per step (e.g., 0.35/tick for physical steps, 0.25 for `upload_sketch`/`verify_blink`).
- `experience_factor`: `0.85 + 0.15 × experience_level`.
- `stamina_factor`: stamina 5→1.0, 4→1.0, 3→0.95, 2→0.85, 1→0.70; stamina decays each tick by hidden `fatigue_rate` (0.02–0.06); `take_break` restores +2 (cap 5).
- `confidence_factor`: confidence 5→1.0, 4→1.0, 3→0.95, 2→0.85, 1→0.70.
- `learning_factor`: 1.15 for the 2 ticks after a style-matched intervention, else 1.0.
- **Blockers**: an `open`/`escalated` question or an `error` step-state zeroes progress that tick.

### 5.3 Step-failure mechanics (hidden, discoverable)
- `insert_led`: if the "which leg is positive?" question was answered incorrectly, or `vision_comfort` < 3 with no prior assist, 35% chance `reversed_polarity` error on `led_inserted`.
- `insert_resistor`: if `vision_comfort` < 3 and no `check_in`/assist hint received, 40% chance `wrong_value` error on `resistor_inserted` (grabbed the 10K resistor, not the 330Ω).
- `connect_jumpers`: 15% chance `broken_jumper` error on `wires_connected` (SIK: "Jumper wires… can go bad").
- `verify_blink`: if any upstream property is in `error`, the circuit does not light; the participant then asks the verbatim question *"My code uploads, but my LED won't turn on"*. If `wrong_value` was never corrected, power-up **burns the LED** (Incident `burned_led`, `led_red` stock −1) — the causal chain "wrong resistor → burned LED at power-up" is the environment's central hidden rule.

### 5.4 Question generation
Per tick, each non-blocked participant on a step has a spawn probability (base ~0.10, higher for low experience/vision). Type is profile-biased: `vision_comfort` < 3 → `parts` questions; `experience_level` 0 → `concept` questions; on steps 6-8 → `troubleshooting` questions. Question bodies come verbatim from §6.3.

### 5.5 Cross-entity & temporal rules
- **Attention**: 3 per tick, refilled by `advance_time`; interventions (answer/assist/check-in/replace/poll) each cost 1. This forces triage — the real constraint of live facilitation.
- **Poll cooldown**: ≥2 ticks between `run_feedback_poll` calls; a poll reveals current per-participant satisfaction ratings (which otherwise stay hidden).
- **Break rule**: `take_break` cannot follow another `take_break`; breaks advance time but skip fatigue/decay (stamina restored only).
- **Inventory**: `replace_component` on empty stock → `OutOfStock`; the affected participant is permanently blocked (their build cannot complete).
- **Satisfaction**: starts 3.5; +0.1 per correct answer / check-in / style-matched assist; −0.25 per wrong answer; −0.2 per escalated question; −0.15 per incident. Only visible via polls.
- **Win condition**: `end_workshop` succeeds iff all 6 builds have `blink_verified = true` **and** `avg_satisfaction ≥ 4.0`. Otherwise the workshop report shows exactly which participants/satisfaction shortfalls caused failure.

---

## 6. Reference Data

### 6.1 Participant roster (6; fixed by the brief)
| Name | experience | dexterity | vision | confidence | stamina | fatigue_rate | learning_style |
|---|---|---|---|---|---|---|---|
| Margaret Chen, 72 (retired teacher) | 1 | 3 | 4 | 4 | 3 | 0.03 | visual |
| Robert Alvarez, 68 (retired electrical engineer) | 3 | 4 | 3 | 5 | 4 | 0.02 | hands_on |
| Evelyn Brooks, 75 (retired nurse) | 0 | 2 | 3 | 3 | 2 | 0.05 | verbal |
| James Okafor, 71 (retired postal clerk) | 0 | 4 | 2 | 3 | 4 | 0.03 | verbal |
| Doris Whitfield, 69 (retired librarian) | 1 | 2 | 4 | 4 | 3 | 0.04 | hands_on |
| Frank Delgado, 74 (retired farmer) | 1 | 3 | 3 | 2 | 5 | 0.02 | visual |

### 6.2 BuildStep registry (8 steps, from the SIK page sequence)
| step_id | name | parts | base_rate | questions |
|---|---|---|---|---|
| `stp_baseplate` | Assemble baseplate & mount RedBoard | baseplate, breadboard, RedBoard, screwdriver | 0.40 | — |
| `stp_connect_usb` | Connect microcontroller to computer | USB cable | 0.40 | `q_upload_error` |
| `stp_bend_legs` | Bend 330Ω resistor legs 90° | 330Ω resistor | 0.35 | `q_bend_legs` |
| `stp_insert_led` | Insert LED at A1(−)/A2(+) with correct polarity | LED | 0.30 | `q_which_leg_positive`, `q_breadboard_rows` |
| `stp_insert_resistor` | Insert 330Ω resistor E2→F2 | 330Ω resistor | 0.30 | `q_which_resistor`, `q_what_is_resistor_for` |
| `stp_connect_jumpers` | Jumper GND→E1 and D13→J2 | 2 jumper wires | 0.35 | `q_still_not_working` |
| `stp_upload_sketch` | Open SIK Blink code, select board/port, upload | RedBoard, USB | 0.25 | `q_upload_error`, `q_upload_error_2`, `q_serial_port` |
| `stp_verify_blink` | Confirm LED blinks 2s on/2s off | — | 0.25 | `q_led_wont_turn_on`, `q_onboard_led`, `q_code_delay` |

### 6.3 Question bank (12; bodies verbatim from [SparkFun Circuit 1A Troubleshooting](https://learn.sparkfun.com/tutorials/sparkfun-inventors-kit-experiment-guide---v41/circuit-1a-blink-an-led))
| id | type | step | body | canonical tokens |
|---|---|---|---|---|
| `q_upload_error` | troubleshooting | stp_upload_sketch | "I get an error when uploading my code" | `board`, `Arduino/Genuino Uno` |
| `q_upload_error_2` | troubleshooting | stp_upload_sketch | "I still get an error when uploading my code" | `serial port` |
| `q_serial_port` | troubleshooting | stp_upload_sketch | "Which Serial Port is the right one?" | `unplug`, `disappeared` |
| `q_led_wont_turn_on` | troubleshooting | stp_verify_blink | "My code uploads, but my LED won't turn on" | `180`, `turn`, `direction` |
| `q_still_not_working` | troubleshooting | stp_connect_jumpers | "Still not working?" | `jumper wire`, `replace` |
| `q_which_resistor` | parts | stp_insert_resistor | "Which one is the 330 ohm resistor?" | `orange, orange, brown` |
| `q_which_leg_positive` | parts | stp_insert_led | "How do I know which LED leg is positive?" | `long leg`, `anode` |
| `q_what_is_resistor_for` | concept | stp_insert_resistor | "What does the resistor do?" | `limit`, `current`, `burn` |
| `q_bend_legs` | concept | stp_bend_legs | "How do I bend the resistor legs?" | `90` |
| `q_breadboard_rows` | concept | stp_insert_led | "How does the breadboard connect things?" | `row`, `five`, `horizontal` |
| `q_code_delay` | concept | stp_verify_blink | "What does the delay(2000) do?" | `wait`, `two seconds` |
| `q_onboard_led` | concept | stp_verify_blink | "Why is there a second blinking LED?" | `onboard`, `pin 13` |

### 6.4 InventoryItem (13; from the [SIK v4.1 included list](https://media.digikey.com/pdf/Data%20Sheets/Sparkfun%20PDFs/KIT-15267_Web.pdf))
| item_id | name | category | stock_total |
|---|---|---|---|
| `inv_redboard` | RedBoard Qwiic | component | 6 |
| `inv_breadboard` | Solderless Breadboard | component | 6 |
| `inv_baseplate` | Arduino & Breadboard Holder | component | 6 |
| `inv_usb_cable` | 6' USB Micro-B Cable | component | 6 |
| `inv_resistor_330` | 330Ω Resistor (orange, orange, brown) | component | 12 |
| `inv_resistor_10k` | 10KΩ Resistor | component | 12 |
| `inv_led_red` | Red LED | component | 9 |
| `inv_led_blue` | Blue LED | component | 3 |
| `inv_led_yellow` | Yellow LED | component | 3 |
| `inv_led_green` | Green LED | component | 3 |
| `inv_jumper_wire` | Jumper Wire (4" M/M) | consumable | 18 |
| `inv_battery_holder` | AA Battery Holder | component | 6 |
| `inv_screwdriver` | Mini Screwdriver | tool | 6 |

### 6.5 Hint & comment pools (check-in hints / poll comments reveal hidden attributes)
| Attribute | check_in hint (sample) | poll comment (sample) |
|---|---|---|
| dexterity < 3 | "Her fingers struggle to grip the tiny LED legs." | "The little legs are so fiddly; I wish my hands were steadier." |
| vision < 3 | "He squints hard at the resistor bands." | "The color bands are too small for me to read." |
| experience = 0 | "She's never touched a circuit before." | "I had no idea what a breadboard was!" |
| confidence < 3 | "He second-guesses every connection." | "I kept thinking I'd broken something." |
| stamina < 3 | "She's slowing down noticeably." | "My eyes are getting tired — I need a rest." |
| learning_style | "He watches your hands closely." (visual) | "I learn by doing, not just listening." (hands_on) |

---

## 7. Response Examples
Verbatim shapes from the real APIs, adapted to environment field names.

### 7.1 `list_participants` → Eventbrite attendee array (from [Eventbrite Attendees Docs](https://www.eventbrite.com/platform/docs/attendees), trimmed)
```json
{
  "attendees": [
    {
      "id": "prt_001",
      "profile": {
        "first_name": "Margaret",
        "last_name": "Chen",
        "email": "margaret.chen@example.com",
        "name": "Margaret Chen"
      },
      "answers": [
        { "question_id": "q_exp", "text": "A little — I did crafts with circuits once" }
      ],
      "checked_in": true,
      "cancelled": false,
      "refunded": false,
      "status": "Checked In",
      "ticket_class_name": "Senior Electronics",
      "event_id": "wks_001",
      "order_id": "ord_881",
      "created": "2025-01-10T14:00:00Z",
      "changed": "2025-01-10T14:02:11Z"
    }
  ],
  "pagination": {
    "object_count": 6,
    "page_number": 1,
    "page_size": 50,
    "page_count": 1,
    "has_more_items": false,
    "continuation": null
  }
}
```

### 7.2 `get_build` → Arduino IoT Cloud Thing with properties (endpoint `GET https://api2.arduino.cc/iot/v2/things/{id}` and `…/properties`; property shape per [Arduino forum example](https://forum.arduino.cc/t/update-publish-properties-variables-with-v2-cloud-api/1288691))
```json
{
  "id": "bld_6e171f42-ed71-44a8-8425-0bff2724855d",
  "name": "Blink LED - Margaret",
  "device_id": "dev_91a2",
  "properties": [
    {
      "id": "prp_led_inserted",
      "name": "led_inserted",
      "type": "boolean",
      "permission": "READ_WRITE",
      "update_strategy": "ON_CHANGE",
      "last_value": false,
      "step_id": "stp_insert_led",
      "step_state": "in_progress",
      "progress": 0.55,
      "attempts": 0
    },
    {
      "id": "prp_blink_verified",
      "name": "blink_verified",
      "type": "boolean",
      "permission": "READ_WRITE",
      "update_strategy": "ON_CHANGE",
      "last_value": false,
      "step_id": "stp_verify_blink",
      "step_state": "pending",
      "progress": 0.0,
      "attempts": 0
    }
  ],
  "progress": 0.24,
  "blink_verified": false
}
```

### 7.3 `list_questions` → question object
```json
{
  "question_id": "qst_014",
  "participant_id": "prt_004",
  "build_id": "bld_6e171f42-ed71-44a8-8425-0bff2724855d",
  "step_id": "stp_insert_resistor",
  "question_type": "parts",
  "body": "Which one is the 330 ohm resistor?",
  "status": "open",
  "created_at": "2025-01-10T14:25:00Z",
  "answered_at": null,
  "ticks_open": 1
}
```

### 7.4 `run_feedback_poll` → Typeform-style responses (shape per [Typeform Responses API](https://developers.typeform.com/developers/responses/JSON-response-explanation/))
```json
{
  "poll_id": "pol_002",
  "total_items": 6,
  "items": [
    {
      "landing_id": "rsp_5a2c",
      "token": "rsp_5a2c",
      "submitted_at": "2025-01-10T15:02:22Z",
      "answers": [
        { "field": { "id": "f_rating", "type": "rating", "ref": "satisfaction" }, "type": "number", "number": 4 },
        { "field": { "id": "f_conf", "type": "opinion_scale", "ref": "confidence" }, "type": "number", "number": 3 },
        { "field": { "id": "f_comment", "type": "long_text", "ref": "comments" }, "type": "text", "text": "The color bands are too small for me to read." }
      ]
    }
  ]
}
```

### 7.5 `check_inventory` → inventory rows
```json
{ "items": [
  { "item_id": "inv_resistor_330", "name": "330Ω Resistor (orange, orange, brown)", "category": "component", "stock_total": 12, "stock_available": 10, "unit_cost": 0.05 },
  { "item_id": "inv_led_red", "name": "Red LED", "category": "component", "stock_total": 9, "stock_available": 7, "unit_cost": 0.20 }
] }
```

### 7.6 `get_troubleshooting_guide` → verbatim SparkFun troubleshooting rows ([SparkFun Circuit 1A](https://learn.sparkfun.com/tutorials/sparkfun-inventors-kit-experiment-guide---v41/circuit-1a-blink-an-led))
```json
{ "step_id": "stp_verify_blink", "troubleshooting": [
  { "problem": "I get an error when uploading my code", "solution": "The most likely cause is that you have the wrong board selected in the Arduino IDE. Make sure you have selected Tools > Board > Arduino/Genuino Uno." },
  { "problem": "My code uploads, but my LED won't turn on", "solution": "LEDs will only work in one direction. Try taking it out of your breadboard, turning it 180 degrees, and reinserting it." },
  { "problem": "Still not working?", "solution": "Jumper wires unfortunately can go \"bad\" from getting bent too much… try replacing one or more of the jumper wires for the component that is not working." }
] }
```

### 7.7 `advance_time` narrative (environmental return, not an external API)
```json
{
  "tick": 14,
  "attention_refilled_to": 3,
  "events": [
    "Margaret finished inserting her LED (led_inserted = true).",
    "James asked: \"Which one is the 330 ohm resistor?\" (qst_014, open).",
    "Evelyn's question qst_011 escalated (3 ticks open).",
    "Doris' LED burned out when the circuit powered up (wrong 330Ω resistor was used).",
    "Frank is getting tired (energy band: steady)."
  ]
}
```

---

**Authoritative sources cited**: [Eventbrite Attendees Docs](https://www.eventbrite.com/platform/docs/attendees) (attendee object, `checked_in`, `status`, `status` filter `attending`/`not_attending`, `changed_since`, pagination); [Arduino IoT Cloud API docs](https://docs.arduino.cc/arduino-cloud/api/arduino-iot-api) & [ArduinoIoTCloud README](https://github.com/arduino-libraries/ArduinoIoTCloud) (Devices/Things/Properties, `READ`/`READWRITE`/`WRITE`, `ON_CHANGE`, `PUT /v2/things/{id}/properties/{pid}/publish` with `{"value":true}`); [SparkFun SIK v4.1 Experiment Guide – Circuit 1A](https://learn.sparkfun.com/tutorials/sparkfun-inventors-kit-experiment-guide---v41/circuit-1a-blink-an-led) (hookup table, polarity, Ohm's law, verbatim troubleshooting, jumper-wire failure, LED burnout) and [SIK v4.1 kit datasheet](https://media.digikey.com/pdf/Data%20Sheets/Sparkfun%20PDFs/KIT-15267_Web.pdf) (parts list); [Typeform Responses JSON docs](https://developers.typeform.com/developers/responses/JSON-response-explanation/) (response object, rating/opinion_scale/long_text answer shapes); senior-program context from [SARCNET Workshops](https://www.sarcnet.org/workshops.html) (no-solder kits with pre-formed leads), [STEAMwSeniors](https://steamwseniors.org/), and [AARP Senior Planet / OLLI](https://www.aarp.org/pri/initiatives/lifelong-learners/).