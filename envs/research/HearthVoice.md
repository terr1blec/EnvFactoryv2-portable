# HearthVoice — Smart-Speaker Voice Assistant & Home Automation Configuration

## 1. Direction

**HearthVoice** fills the missing **consumer smart-home / voice-assistant configuration** gap: no existing environment covers voice-assistant routines and household automation. It simulates configuring a smart-speaker voice assistant for an aging-in-place client — **medication reminders, a morning weather briefing, a timed gentle-stretch routine on a weekly practice schedule**, and household automations (lights, thermostat warm-up, presence-gated actions) — modeled faithfully on the **Amazon Alexa Smart Home Skill API v3**, the **Alexa Smart Properties (ASP) Automation REST API**, and the **Alexa Haus Routines** design guidance, with weekly-scheduling shapes from **Alexa.ThermostatController.Schedule** and **Google Home Automations Script Editor**.

## 2. Overview

The agent is a **remote care coordinator** for "Ms. Delgado", an older adult aging in place. Over a **28-day care period**, the agent configures a HearthVoice smart-home cloud (fictional brand; API semantics from Amazon Alexa) so that:

- a **daily medication reminder** routine announces each morning at the prescribed time and tracks the client's spoken confirmation (missed confirmations escalate to the caregiver — the Alexa Together / Care Hub pattern);
- a **morning weather briefing** routine plays the day's forecast at a scheduled time;
- a **timed gentle-stretch** routine fires on the therapist's **weekly practice schedule** (Tue/Thu 09:00) and is audible/effective only when the environment is configured correctly;
- **household automations** (sunset porch light, thermostat warm-up before practice) support the schedule.

Core resources and their relationship: a **unit** (home) contains **rooms** and **devices** (endpoints) whose capabilities are declared through a `Discover.Response`; **automation templates** are abstract trigger+operations definitions; **routines** (automations) are template instances bound to the unit with resolved trigger, conditions, and an operations tree; every firing produces a **routine_run** and caregiver-visible **activity_feed_entry**. The puzzle layer is a set of hidden values (device offline windows, a hidden DND schedule, per-device volume thresholds, a pre-existing thermostat weekly schedule, permission/availability quirks) that the agent must discover by probing devices, simulating utterances, advancing time, and reading runs/feeds. The environment ends when the agent calls `submit_care_summary`, which computes a care score against success thresholds.

## 3. Entities

Field lists use snake_case in the tool layer; verbatim API JSON (camelCase) is preserved in **Response Examples**.

### 3.1 `unit` — the home (ASP `associatedEntity` of type `UNIT`)
Source: ASP Automation REST API — "associatedEntity … Valid value: UNIT", unit IDs `amzn1.alexa.unit.did.{id}`.
| field | type | constraints | default | description |
|---|---|---|---|---|
| unit_id | string | `amzn1.alexa.unit.did.{id}` | seeded `...101` | Unique ACI for the home. |
| friendly_name | string | 1–120 chars | "Delgado Residence" | Display name. |
| time_zone | string | IANA tz | "America/Chicago" | Clock zone used for all time triggers and sunset/sunrise. |
| client_name | string | — | "Ms. Delgado" | Care recipient profile name. |
| practice_days | list[string] | subset of MON..SUN | ["TUE","THU"] | Weekly gentle-stretch practice days (therapist-prescribed). |
| practice_time | string | "HH:MM" | "09:00" | Practice start time. |
| care_day | int | 1..28 | 1 | Current simulation day. |
| care_score | int | 0..100 | computed | Final score from `submit_care_summary`. |

### 3.2 `room`
| field | type | constraints | description |
|---|---|---|---|
| room_id | string | unique | e.g. `room.kitchen`. |
| name | string | — | "Kitchen", "Living Room", "Bedroom", "Hallway". |
| unit_id | string | FK → unit | Owning home. |

### 3.3 `device` — smart-home endpoint
Source: Alexa Smart Home Skill API v3 endpoint object (`endpointId`, `manufacturerName`, `friendlyName`, `displayCategories`, `capabilities`) and `Alexa.EndpointHealth` (`connectivity` = `OK` | `UNREACHABLE`).
| field | type | constraints | description |
|---|---|---|---|
| endpoint_id | string | ≤256 chars, `_ - = # ; : ? @ &` | Global unique endpoint id, e.g. `device.bedroom_lamp`. |
| friendly_name | string | — | "Bedroom Lamp". |
| manufacturer_name / model | string | — | e.g. "LumaCorp" / "GL-100". |
| room_id | string | FK → room | Placement. |
| display_categories | list[string] | Alexa display categories (see Reference Data) | e.g. `["LIGHT"]`. |
| capabilities | list[capability] | ≥1, includes `Alexa` interface | Declared capability interfaces. |
| connectivity | string | `OK` | `UNREACHABLE` | `OK` | EndpointHealth value; UNREACHABLE ⇒ all directives/operations fail. |
| volume | int | 0..10 | per device | Speaker volume (Alexa.Speaker `volume`). |
| dnd | bool | — | false | Do Not Disturb; suppresses Notify operations. |
| battery | int | 0..100 | 100 | Hidden for sensors; used by hidden battery-death rule. |
| hidden_reliability | string | sim-only | varies | Secret offline window / failure day (see Reference Data). |

### 3.4 `capability` — capability interface (embedded in device)
Source: Smart Home API v3 capability objects in `Discover.Response` (`type`, `interface`, `version`, `properties.supported/retrievable/proactivelyReported`, `configuration`).
| field | type | description |
|---|---|---|
| interface | string | e.g. `Alexa.PowerController`, `Alexa.BrightnessController`, `Alexa.Speaker`, `Alexa.ThermostatController`, `Alexa.ThermostatController.Schedule`, `Alexa.TemperatureSensor`, `Alexa.MotionSensor`, `Alexa.EndpointHealth`, `Alexa` |
| version | string | e.g. "3", "3.2" |
| properties | list[{name, retrievable, proactivelyReported}] | Reportable property names (e.g. `powerState`, `brightness`, `volume`, `muted`, `targetSetpoint`, `thermostatMode`, `connectivity`). |
| configuration | object | Per-interface config: `supportedModes` (`HEAT/COOL/AUTO/OFF`), `supportsScheduling`, `supportedFanModes`, `maxEntryPerDay`. |

### 3.5 `automation_template`
Source: ASP Automation API template (`template.trigger`, `template.operations`, `dataDefinition`, `friendlyName`); templates "won't invoke any operations … you must construct automations from the template".
| field | type | constraints | description |
|---|---|---|---|
| template_id | string | `amzn1.alexa.automation.template.{id}` | Unique ACI. |
| trigger | trigger | exactly one | Trigger of the template. |
| operations | operations_node | ≤150 total nodes | Serial/parallel/operation tree (see 3.9). |
| data_definition | object | JSON Schema | Placeholder variables `${data.customUtterance.text}` bound at automation creation. |
| friendly_name | string | — | Developer-facing name. |

### 3.6 `routine` — automation instance (the user-facing "routine")
Source: ASP Automation API "Create automation … Creates an automation instance from the specified automation template"; Alexa Haus Routines ("Routines are shortcuts … activated … with their voice, at a certain time of day, with a smart home device").
| field | type | constraints | description |
|---|---|---|---|
| automation_id | string | `amzn1.alexa.automation.{id}` | Unique ACI. |
| template_id | string | FK → template | Source template. |
| unit_id | string | FK → unit | Bound home (associatedEntity). |
| friendly_name | string | — | e.g. "Morning meds". |
| status | string | `ENABLED` | `DISABLED` | ENABLED | Routines can be disabled (Alexa app semantics). |
| trigger | trigger | exactly one | Resolved trigger (data applied). |
| operations | operations_node | ≤150 nodes | Resolved operations tree. |
| conditions | list[condition] | optional | Only run operations if all conditions true (ASP: "if the rules are true, Alexa invokes the associated operations"). |
| created_day | int | 1..28 | Day created. |

### 3.7 `trigger`
Source: ASP Automation API — "Automations in ASP supports the following triggers: Utterances, Time, Sunrise, Sunset"; Alexa Haus — "You must choose one trigger for your routine"; Google Home Automations `TimeScheduleEvent` (`at`, `weekdays`).
| field | type | constraints | description |
|---|---|---|---|
| type | string | `Alexa.Automation.Trigger.Voice.CustomUtterance` \| `Alexa.Automation.Trigger.Time` \| `Alexa.Automation.Trigger.Sunrise` \| `Alexa.Automation.Trigger.Sunset` | Trigger kind. |
| version | string | "1.0" | Trigger version. |
| payload | object | type-dependent | Voice: `{utterances: [..], locale: "en-US"}`; Time: `{time: "HH:MM", daysOfWeek: ["MON",...], recurrence: "DAILY"|"WEEKLY"}`; Sunrise/Sunset: `{offset: "-00:45:00"}`. |

### 3.8 `condition`
Source: ASP Automation API — "A condition is one or more rules that Alexa evaluates"; Home Assistant conditions (`condition: time`, `condition: state`, weekday).
| field | type | constraints | description |
|---|---|---|---|
| type | string | `time` | `state` | `weekday` | Condition kind. |
| payload | object | — | Time: `{after:"08:00", before:"20:00", weekday:[...]}`; State: `{endpoint_id, property, value}` (e.g. motion sensor `detectionState` = `DETECTED`). |

### 3.9 `operation` / `operations_node`
Source: ASP Automation API — "The operation property is constructed as a tree … each serial, parallel, and operation object is considered as a tree node … less than 90 nodes [per parallel] … less than 150 nodes in total"; operation types "Notifications, Brightness (only in Smart Home devices), Power On/Off, Set Volume, Stop Media, Set SetPoint temperature on a thermostat, Do Not Disturb On/Off"; Alexa Haus — a routine may include a Flash Briefing/weather-style action.
| field | type | description |
|---|---|---|
| kind | string | `operation` | `serial` | `parallel` | Node type. |
| type | string | for `operation`: `Alexa.Automation.Operation.Notification.Notify` (Announcement/SpokenText), `Alexa.Automation.Operation.Power.On/Off`, `Alexa.Automation.Operation.Brightness.Set`, `Alexa.Automation.Operation.Volume.Set`, `Alexa.Automation.Operation.Thermostat.SetSetPoint`, `Alexa.Automation.Operation.Dnd.On/Off`, plus sim weather/Flash-Briefing and stretch-skill launch operations. |
| payload | object | type-dependent (see Reference Data). |
| children | list[operations_node] | for `serial`/`parallel` only; parallel ≤90 children. |

### 3.10 `routine_run` — execution record
Source: modeled on Home Assistant automation trace/logbook (state `stopped`, trigger, actions) and ASP "Get automation … returns the automation with all resolved parameters".
| field | type | description |
|---|---|---|
| run_id | string | Unique UUID. |
| automation_id | string | FK → routine. |
| day / time | int / "HH:MM" | When the trigger fired. |
| trigger_fired | string | e.g. `time 09:00`, `voice "good morning"`, `sunset`. |
| conditions_met | bool | Whether conditions passed. |
| operations | list[{type, endpoint_id, outcome}] | outcome ∈ `SUCCESS` | `FAILED` | `SUPPRESSED` | `SKIPPED`. |
| client_response | string | e.g. `CONFIRMED_MEDS`, `STOPPED_STRETCH`, `NO_RESPONSE` | Simulated client behavior. |

### 3.11 `activity_feed_entry` — caregiver notification
Source: Alexa Together / Care Hub — "Activity feed … where caregivers can manage their alerts" and remote reminders; modeled on Home Assistant `/api/logbook/` entries.
| field | type | description |
|---|---|---|
| entry_id | string | UUID. |
| day / time | int / "HH:MM" | Timestamp. |
| category | string | `MEDICATION` | `PRACTICE` | `AUTOMATION` | `SYSTEM`. |
| severity | string | `INFO` | `WARNING` | `CRITICAL`. |
| message | string | Human-readable caregiver alert, e.g. "Meds not confirmed for 30 min — call Ms. Delgado." |

### 3.12 `practice_session` — weekly practice tracking
| field | type | description |
|---|---|---|
| session_id | string | UUID. |
| scheduled_day | int (1..28) | A TUE/THU practice day. |
| status | string | `COMPLETED` | `MISSED` | `PARTIAL` | Whether the 15-min guided stretch ran and the client finished it. |
| reason | string | sim-only | Hidden cause (inaudible announcement, DND, offline device, thermostat conflict). |

## 4. Tools

All tools are exposed as functions wrapping HearthVoice's REST surface; HTTP semantics follow the ASP Automation API (`POST /v2/automations/templates`, `POST /v2/automations`, `PUT/DELETE/GET /v2/automations/{id}`, `GET /v2/automations?expand=all`) and Smart Home API v3 directive/event exchange.

1. **`discover_devices(unit_id)`** — Sends the `Alexa.Discovery` `Discover` directive; returns the `Discover.Response` payload with all endpoints and capabilities. *Source: Alexa.Discovery; Discover.Response examples.*
2. **`get_device_state(unit_id, endpoint_id)`** — Sends `ReportState`; returns `StateReport` with `context.properties` for all retrievable properties. *Source: Alexa.PowerController state reporting.*
3. **`control_device(unit_id, endpoint_id, directive)`** — `directive = {namespace, name, payload}`; executes e.g. `Alexa.PowerController.TurnOn/TurnOff`, `Alexa.BrightnessController.SetBrightness {brightness}`, `Alexa.Speaker.SetVolume {volume}`, `Alexa.Speaker.SetMute`, `Alexa.ThermostatController.SetTargetTemperature {targetSetpoint, holdUntil}`, `SetThermostatMode {thermostatMode}`, `Alexa.ThermostatController.Schedule.SetWeeklySchedule {weeklySchedule}`, `SetScheduleState {scheduleEnabled}`; returns `Alexa.Response` (with context) or `Alexa.ErrorResponse`. Errors: `NO_SUCH_ENDPOINT`, `ENDPOINT_UNREACHABLE`, `NOT_SUPPORTED_IN_CURRENT_MODE`, `INVALID_VALUE`, `PERMISSION_DENIED`. *Source: Smart Home API v3 interfaces; message/property reference.*
4. **`create_automation_template(name, trigger, operations, data_definition)`** — `POST /v2/automations/templates`; returns `{templateId}` (201). Validates trigger/operation types and node limits (≤150 total, parallel ≤90). *Source: ASP Automation API.*
5. **`list_automation_templates(expand="all")` / `get_automation_template(template_id)`** — GET; return seeded + created templates.
6. **`create_routine(unit_id, template_id, data, friendly_name)`** — `POST /v2/automations` with `associatedEntity {type:"UNIT", id}` and `automation.data` validated against `dataDefinition`; returns `{automationId}` (201). Enforces trigger uniqueness and one-trigger rule. *Source: ASP Automation API.*
7. **`get_routine(routine_id)` / `list_routines(unit_id, expand="all")`** — GET with resolved trigger/operations/conditions.
8. **`update_routine(routine_id, data, friendly_name)`** — `PUT /v2/automations/{id}`; re-resolves data; re-checks conflicts.
9. **`delete_routine(routine_id)`** — `DELETE /v2/automations/{id}`; 204 on success. *Source: ASP Automation API.*
10. **`trigger_voice_utterance(unit_id, utterance)`** — Simulates the client speaking; fires the matching Voice.CustomUtterance routine, or returns `NO_MATCH` (and, if the utterance collides with a built-in Alexa task like "what's the weather", returns `UTTERANCE_RESERVED`). *Source: Alexa Haus voice-trigger guidance (reject common-Alexa-task triggers).*
11. **`advance_time(days)`** — Advances the simulation clock (minute resolution), evaluates Time/Sunrise/Sunset triggers and conditions, executes operations with device/DND/volume/offline effects, generates `routine_run`s, practice sessions, and activity feed entries; returns a day summary. *Source: ASP trigger semantics; EndpointHealth; DND operation.*
12. **`get_activity_feed(unit_id)`** — Returns caregiver notifications (medication escalations, practice results, automation failures). *Source: Alexa Together activity feed.*
13. **`simulate_client_utterance(unit_id, utterance)`** — Test-only hook for client-side phrases ("I took my meds", "stop the stretch", "what's the weather"); auto-confirmations during `advance_time` are governed by hidden audibility rules, not by this tool.
14. **`submit_care_summary(unit_id)`** — Ends the run and computes the care score from adherence, practice completion, automation health, and briefing reliability.

**Errors** (tool-level): `INVALID_REQUEST` (malformed body), `TRIGGER_CONFLICT` (duplicate/reserved utterance), `NODE_LIMIT_EXCEEDED` (150/90), `TEMPLATE_NOT_FOUND`, `ROUTINE_NOT_FOUND`, `AUTOMATION_DISABLED`, `DEVICE_OFFLINE`, `DND_ACTIVE`, `UNABLE_TO_UPDATE` (template in use). *Sources: ASP HTTP 400/404/403 semantics; Alexa ErrorResponse types.*

## 5. State & Rules

1. **One trigger per routine; trigger uniqueness.** A routine contains exactly one trigger (Alexa Haus: "your routine contains one trigger"). Voice triggers must be unique across the unit (`TRIGGER_CONFLICT` on create/update) and must not collide with built-in Alexa tasks such as "what's the weather" or "set a timer" (Alexa Haus Don't-example) → `UTTERANCE_RESERVED`.
2. **Operations tree limits.** Total nodes ≤ 150; any `parallel` node ≤ 90 children (ASP Automation API). Exceeding either returns `NODE_LIMIT_EXCEEDED`.
3. **Template immutability once instantiated.** Deleting a template with live routine instances returns 400 (ASP: "If there are automation instances based on this template, Alexa returns HTTP 400"). Templates never execute on their own (ASP).
4. **EndpointHealth gating.** Every directive and automation operation targeting a device with `connectivity=UNREACHABLE` fails with `ENDPOINT_UNREACHABLE`. Hidden device reliability (see Reference Data): `device.bedroom_plug` goes offline daily 13:00–14:00; `device.kitchen_motion_sensor` battery dies on day 17 (permanently UNREACHABLE). *Source: Alexa.EndpointHealth.*
5. **Do Not Disturb suppression.** The Living Room Echo has a hidden DND window 13:00–15:00 daily. `Notification.Notify` operations that fire into DND still create a `routine_run` but the operation outcome is `SUPPRESSED` and the client does not hear it. DND can be toggled via `Dnd.On/Off` operation or by controlling the device. *Source: ASP DND operation type.*
6. **Audibility threshold (hidden).** A Notify announcement on a speaker whose `volume < 4` is inaudible: the client does not respond. This gates medication confirmations and practice start.
7. **Medication confirmation window.** The daily medication routine announces at its scheduled time; the simulated client confirms within 30 minutes if the announcement was audible and DND was off. Unconfirmed → `CRITICAL` caregiver escalation in the activity feed and a hit to adherence. *Source: Alexa Together / Care Hub caregiver remote reminders + activity feed.*
8. **Weekly practice schedule.** The gentle-stretch routine must fire on `practice_days` (`TUE`,`THU`) at `practice_time` (`09:00`) — i.e., a Time trigger with `daysOfWeek` (Google Home `TimeScheduleEvent.weekdays`; ASP Time trigger). A 15-minute guided-stretch skill session is launched by the routine; the session counts `COMPLETED` only if the client heard the start and did not stop early. Missed starts due to DND/volume/offline are `MISSED`.
9. **Thermostat weekly schedule override (hidden conflict).** The Hallway Thermostat ships with a pre-existing `WeeklySchedule` (e.g., Mon–Fri 08:00 → 19°C, 22:00 → 17°C). A routine warm-up that calls `SetTargetTemperature` is reverted at the next schedule entry unless the schedule is disabled (`SetScheduleState {scheduleEnabled:false}`) or the setpoint carries a `holdUntil` interval (ThermostatController `supportsScheduling`). *Source: Alexa.ThermostatController.Schedule (`scheduleEnabled`, `SetScheduleState`, `WeeklySchedule`, `ScheduleEntry.startTimeInMinutes`); ThermostatController `holdUntil`.*
10. **Weather availability quirk (hidden).** The morning weather operation depends on the unit's weather permission (enabled) and a data-source availability window: briefings requested before 06:00 return "weather unavailable" and the operation outcome is `FAILED`. Schedule the briefing at/after 06:00. *Source: Alexa Haus Flash Briefing routine action; skill permission concept.*
11. **Sunset trigger.** Sunset time varies by day (hidden table); `offset` is supported (e.g. `-00:15:00`). *Source: ASP Sunrise/Sunset triggers; Home Assistant sun trigger offset.*
12. **Routine lifecycle.** Routines are `ENABLED` by default; only the customer can disable in the Alexa app — the sim exposes `DISABLED` as a state reachable via routine config or the hidden client behavior; disabled routines never fire. *Source: Alexa Haus ("customer will have to disable or re-enable it in their Alexa app").*
13. **Disassociation cascade.** If a device is removed (or permanently dies via battery), routines referencing it fail their operations (ASP: "If a device is disassociated from the unit, the automations created for the device are also deleted") — the sim models this as persistent `ENDPOINT_UNREACHABLE` after day 17 for the dead sensor.
14. **Temporal rule.** The simulation runs days 1–28 with minute resolution. Time triggers fire when clock time equals payload time on matching days; each routine fires at most once per scheduled slot; overlapping routines both run.

## 6. Reference Data

### 6.1 Devices (seeded, 12 entries)
| endpoint_id | friendly_name | room | displayCategories | capabilities | initial state | hidden reliability |
|---|---|---|---|---|---|---|
| device.living_echo | Living Room Echo | Living Room | SPEAKER | Alexa.Speaker(volume,muted), Alexa.EndpointHealth, Alexa | volume 3 | DND hidden 13:00–15:00 daily |
| device.kitchen_show | Kitchen Echo Show | Kitchen | SPEAKER, SCREEN | Alexa.Speaker, Alexa.EndpointHealth, Alexa | volume 6 | none |
| device.bedroom_lamp | Bedroom Lamp | Bedroom | LIGHT | Alexa.PowerController(powerState), Alexa.BrightnessController(brightness), Alexa.EndpointHealth | OFF, 0 | none |
| device.living_lamp | Living Room Lamp | Living Room | LIGHT | Alexa.PowerController, Alexa.BrightnessController, Alexa.EndpointHealth | OFF | none |
| device.porch_light | Porch Light | Hallway | EXTERIOR_LIGHT | Alexa.PowerController, Alexa.EndpointHealth | OFF | none |
| device.hall_thermostat | Hallway Thermostat | Hallway | THERMOSTAT | Alexa.ThermostatController(targetSetpoint, thermostatMode, supportsScheduling), Alexa.TemperatureSensor(temperature), Alexa.ThermostatController.Schedule(scheduleEnabled), Alexa.EndpointHealth | mode HEAT, 19°C, schedule ENABLED | pre-existing weekly schedule (see 6.4) |
| device.living_motion | Living Room Motion Sensor | Living Room | OTHER | Alexa.MotionSensor(detectionState), Alexa.EndpointHealth | DETECTED | none |
| device.kitchen_motion | Kitchen Motion Sensor | Kitchen | OTHER | Alexa.MotionSensor(detectionState), Alexa.EndpointHealth | DETECTED | battery dies day 17 → UNREACHABLE |
| device.front_contact | Front Door Contact Sensor | Hallway | DOOR | Alexa.ContactSensor(contactState), Alexa.EndpointHealth | CLOSED | none |
| device.bedroom_plug | Bedroom Plug | Bedroom | PLUG | Alexa.PowerController, Alexa.EndpointHealth | OFF | offline daily 13:00–14:00 |
| device.practice_speaker | Practice Room Speaker | Bedroom | SPEAKER | Alexa.Speaker, Alexa.EndpointHealth | volume 2 | none |
| device.bath_light | Bathroom Light | Bathroom | LIGHT | Alexa.PowerController, Alexa.BrightnessController, Alexa.EndpointHealth | OFF | none |

Sources: Alexa display categories, PowerController/BrightnessController/Speaker/ThermostatController/Schedule/EndpointHealth/MotionSensor/ContactSensor interface capability sets (developer.amazon.com Smart Home API reference).

### 6.2 Automation templates (seeded, 8 entries)
| template_id | friendly_name | trigger | operations (serial) | dataDefinition |
|---|---|---|---|---|
| tpl.med_reminder | Daily Medication Reminder | Time (placeholder time) | Notify Announcement "Time for your morning medication." | `{reminderTime: {time}}` |
| tpl.morning_weather | Morning Weather Briefing | Time (placeholder) | Weather/Flash-Briefing (play forecast) | `{briefingTime}` |
| tpl.gentle_stretch | Timed Gentle Stretch | Time (placeholder, daysOfWeek) | [Notify "Time for your gentle stretch.", Launch stretch skill (15 min)] | `{practiceTime, practiceDays}` |
| tpl.warm_up | Practice Warm-Up | Time (placeholder) | Thermostat.SetSetPoint 22°C (+ optional holdUntil) | `{warmUpTime, warmUpTemp}` |
| tpl.sunset_lights | Porch Light at Sunset | Sunset | Power.On (porch_light) | — |
| tpl.med_confirmed_fallback | Med Confirmation Escalation | Time (placeholder, offset) | Notify to caregiver channel | `{escalationTime}` |
| tpl.good_morning | "Good Morning" Voice Routine | Voice.CustomUtterance "good morning" | [Weather briefing, News/Flash Briefing] | — |
| tpl.stretch_voice | Stretch Timer Voice Routine | Voice.CustomUtterance "start my stretch" | [Notify, Launch stretch skill] | — |

Sources: ASP trigger/operation type vocabulary; Alexa Haus routine patterns (time-trigger for daily habits; voice-trigger for irregular use; Flash Briefing action; routine launching a skill/custom task).

### 6.3 Operation types & payloads
| type | payload | notes |
|---|---|---|
| `Notification.Notify` | `{notification: {variants: [{type:"Announcement", content: {variants:[{type:"SpokenText", values:[{locale:"en-US", text:"..."}]}]}}]}}` | Announcement; subject to DND + audibility (verbatim ASP shape). |
| `Power.On` / `Power.Off` | `{endpoint_id}` | ASP Power On/Off. |
| `Brightness.Set` | `{endpoint_id, brightness: 0..100}` | ASP Brightness (Smart Home devices only). |
| `Volume.Set` | `{endpoint_id, volume: 0..10}` | ASP Set Volume. |
| `Thermostat.SetSetPoint` | `{endpoint_id, targetSetpoint: {value, scale}, holdUntil?: {duration:"PT30M"}}` | ASP Set SetPoint; holdUntil per ThermostatController. |
| `Dnd.On` / `Dnd.Off` | `{endpoint_id}` | ASP Do Not Disturb On/Off. |
| `Stop.Media` | `{endpoint_id}` | ASP Stop Media. |
| `Weather.Briefing` | `{locale:"en-US"}` | Sim Flash Briefing/weather action (Alexa Haus). |
| `Skill.Launch` | `{skill_id, task}` | Launch stretch-skill custom task (Alexa Haus skill connection). |
| `Wait` | `{duration:"PT10M"}` | Consumer routine wait action (Alexa Haus / consumer routines). |

### 6.4 Hallway Thermostat pre-existing weekly schedule (hidden)
`WeeklySchedule` (verbatim Alexa.ThermostatController.Schedule shape): `temperatureScale: "FAHRENHEIT"`, `Monday..Friday: [{startTimeInMinutes: 480, setpoints: {lowerSetpoint: 62.0, upperSetpoint: 66.0}}]`, `Saturday/Sunday: []`. Reverts manual setpoints at 08:00 unless schedule disabled or holdUntil given.

### 6.5 Error / outcome codes
| code | meaning | source |
|---|---|---|
| `NO_SUCH_ENDPOINT` / `ENDPOINT_UNREACHABLE` / `NOT_SUPPORTED_IN_CURRENT_MODE` / `INVALID_VALUE` / `PERMISSION_DENIED` | Alexa ErrorResponse error types | Alexa.ErrorResponse |
| `TRIGGER_CONFLICT` / `UTTERANCE_RESERVED` | duplicate/reserved voice trigger | Alexa Haus (one trigger; avoid common tasks) |
| `NODE_LIMIT_EXCEEDED` | >150 total or >90 parallel nodes | ASP Automation API |
| 400 on template delete with instances | template in use | ASP Automation API |
| `SUPPRESSED` / `FAILED` / `SKIPPED` / `SUCCESS` | operation outcomes in routine_run | sim (DND/device-state) |

### 6.6 Day-of-week codes
`MON..SUN` (Google Home `TimeScheduleEvent.weekdays`); day names `Monday..Sunday` in `WeeklySchedule` (Alexa.ThermostatController.Schedule); `startTimeInMinutes` 0–1439.

## 7. Response Examples

**1. `discover_devices` → `Discover.Response` (light endpoint; verbatim pattern from Alexa.PowerController Interface 3):**
```json
{
  "event": {
    "header": { "namespace": "Alexa.Discovery", "name": "Discover.Response", "payloadVersion": "3",
                "messageId": "550e8400-e29b-41d4-a716-446655440000" },
    "payload": {
      "endpoints": [{
        "endpointId": "device.bedroom_lamp",
        "manufacturerName": "LumaCorp",
        "description": "Bedroom lamp by LumaCorp",
        "friendlyName": "Bedroom Lamp",
        "displayCategories": ["LIGHT"],
        "capabilities": [
          { "type": "AlexaInterface", "interface": "Alexa.PowerController", "version": "3",
            "properties": { "supported": [{ "name": "powerState" }], "proactivelyReported": true, "retrievable": true } },
          { "type": "AlexaInterface", "interface": "Alexa.BrightnessController", "version": "3",
            "properties": { "supported": [{ "name": "brightness" }], "proactivelyReported": true, "retrievable": true } },
          { "type": "AlexaInterface", "interface": "Alexa.EndpointHealth", "version": "3",
            "properties": { "supported": [{ "name": "connectivity" }], "proactivelyReported": true, "retrievable": true } },
          { "type": "AlexaInterface", "interface": "Alexa", "version": "3" }
        ]
      }]
    }
  }
}
```

**2. `control_device` TurnOn directive → `Alexa.Response` (verbatim from Alexa.PowerController):**
```json
{ "directive": { "header": { "namespace": "Alexa.PowerController", "name": "TurnOn",
      "messageId": "b14c5d9f-2a41-4b6e-9c7d-3a1f0e6d8c2b", "correlationToken": "corr-token-1", "payloadVersion": "3" },
    "endpoint": { "scope": { "type": "BearerToken", "token": "access-token" }, "endpointId": "device.bedroom_lamp", "cookie": {} },
    "payload": {} } }
```
```json
{ "event": { "header": { "namespace": "Alexa", "name": "Response", "messageId": "5f8a426e-01e4-4cc9-8b79-65f8bd0fd8a4",
      "correlationToken": "corr-token-1", "payloadVersion": "3" },
    "endpoint": { "endpointId": "device.bedroom_lamp" }, "payload": {} },
  "context": { "properties": [ { "namespace": "Alexa.PowerController", "name": "powerState", "value": "ON",
      "timeOfSample": "2026-05-01T09:32:05.05Z", "uncertaintyInMilliseconds": 0 } ] } }
```

**3. `get_device_state` → `StateReport` (verbatim from Alexa.PowerController):**
```json
{ "event": { "header": { "namespace": "Alexa", "name": "StateReport", "messageId": "9d0c4c8b-1f6e-4d3a-8b2c-7f5a9e3d1c0b",
      "correlationToken": "corr-token-2", "payloadVersion": "3" },
    "endpoint": { "endpointId": "device.bedroom_lamp" }, "payload": {} },
  "context": { "properties": [ { "namespace": "Alexa.PowerController", "name": "powerState", "value": "OFF",
      "timeOfSample": "2026-05-01T09:31:00.00Z", "uncertaintyInMilliseconds": 0 } ] } }
```

**4. `create_automation_template` (verbatim from ASP Automation API):**
```json
POST /v2/automations/templates
{ "template": { "trigger": { "type": "Alexa.Automation.Trigger.Time", "version": "1.0",
      "payload": { "time": "09:00", "daysOfWeek": ["MON","TUE","WED","THU","FRI","SAT","SUN"], "recurrence": "DAILY" } },
    "operations": { "serial": [ { "operation": { "type": "Alexa.Automation.Operation.Notification.Notify", "version": "1.0",
        "payload": { "notification": { "variants": [ { "type": "Announcement", "content": { "variants": [ {
          "type": "SpokenText", "values": [ { "locale": "en-US", "text": "Time for your morning medication." } ] } ] } } ] } } } } ] } },
  "dataDefinition": { "reminderTime": { "type": "object", "required": ["time"],
      "properties": { "time": { "type": "string", "minLength": 1 } } } },
  "friendlyName": { "value": { "text": "Daily Medication Reminder" } } }
→ 201 Created
{ "templateId": "amzn1.alexa.automation.template.1" }
```

**5. `create_routine` (verbatim from ASP Automation API):**
```json
POST /v2/automations
{ "associatedEntity": { "type": "UNIT", "id": "amzn1.alexa.unit.did.101" },
  "automation": { "templateId": "amzn1.alexa.automation.template.1",
      "data": { "reminderTime": { "time": "09:00" } } },
  "friendlyName": { "value": { "text": "Morning meds" } } }
→ 201 Created
{ "automationId": "amzn1.alexa.automation.123" }
```

**6. `get_routine` expanded (verbatim pattern from ASP Automation API "Get automation"):**
```json
{ "automationId": "amzn1.alexa.automation.123",
  "friendlyName": { "value": { "text": "Morning meds" } },
  "associatedEntity": { "type": "UNIT", "id": "amzn1.alexa.unit.did.101" },
  "automation": { "templateId": "amzn1.alexa.automation.template.1",
    "trigger": { "type": "Time", "version": "1.0",
      "payload": { "time": "09:00", "daysOfWeek": ["MON","TUE","WED","THU","FRI","SAT","SUN"], "recurrence": "DAILY" } },
    "operations": { "serial": [ { "operation": { "type": "AlexaAnnouncement", "version": 1.0,
        "payload": { "content": [ { "locale": "en-US", "speak": { "type": "text",
          "value": "Time for your morning medication." } } ] } } } ] } } }
```

**7. `control_device` SetWeeklySchedule on thermostat (verbatim from Alexa.ThermostatController.Schedule):**
```json
{ "directive": { "header": { "namespace": "Alexa.ThermostatController.Schedule", "name": "SetWeeklySchedule",
      "messageId": "55c0f0c8-9b4e-4f7a-9d2e-6a1b8c3d4e5f", "correlationToken": "corr-token-3", "payloadVersion": "3.2" },
    "endpoint": { "scope": { "type": "BearerToken", "token": "access-token" }, "endpointId": "device.hall_thermostat", "cookie": {} },
    "payload": { "weeklySchedule": { "temperatureScale": "FAHRENHEIT",
      "Tuesday": [ { "startTimeInMinutes": 525, "setpoints": { "lowerSetpoint": 68.0, "upperSetpoint": 72.0 } } ] } } } }
```

**8. Sim-specific `routine_run` + activity feed entry (modeled on Home Assistant logbook/trace):**
```json
{ "run_id": "66eb860d27971e75cf095844c31c8267", "automation_id": "amzn1.alexa.automation.123",
  "day": 3, "time": "09:00", "trigger_fired": "time 09:00", "conditions_met": true,
  "operations": [ { "type": "Notification.Notify", "endpoint_id": "device.living_echo", "outcome": "SUPPRESSED",
      "reason": "DND_ACTIVE 13:00-15:00" } ],
  "client_response": "NO_RESPONSE" }
```
```json
{ "entry_id": "01JZRCY510XKXEFSYB77AQ3ZZQ", "day": 3, "time": "09:30", "category": "MEDICATION",
  "severity": "CRITICAL", "message": "Meds not confirmed within 30 min — call Ms. Delgado." }
```

## Success Criteria (sim goal)
Calling `submit_care_summary(unit_id)` ends day 28 and scores 100 points: medication confirmation rate ≥ 90% (≤2 escalations); gentle-stretch practice sessions completed ≥ 10 of 12 scheduled; automation health (no SUPPRESSED/FAILED operations in the final 7 days) ≥ 90; morning weather briefing fired on ≥ 20 of 28 mornings. Score ≥ 80 = care handoff approved.