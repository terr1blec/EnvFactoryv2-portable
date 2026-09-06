# MuseumGuideUsabilitySession — Scripted Voice-Interaction Usability Lab on a Configured Echo Show 8

## 1. Direction
Fills the measurement gap around the two existing Echo Show 8 environments (`BarksdaleEchoShowWorkshop` demos the device, `SmartHomeShoppingSetup` configures it): a scripted **usability-session** environment where facilitator Kevin runs a timed museum-guide voice-interaction script against an Echo Show 8 with accessibility settings applied, drives pacing/phrasing/recovery-from-mishears, and the system captures an append-only **raw observation log** of every interaction result (real-world grounding: Alexa Skills Kit utterance/intent JSON, the Audio Museum of Art skill, Amazon accessibility features, NIST Common Industry Format usability test methods).

## 2. Overview
A single-facilitator, single-participant usability session tests a **museum-guide Alexa skill** ("hands-free, eyes-free museum you tour with your voice" — Audio Museum of Art, Arrovox; invocation `Alexa, open Audio Museum of Art`, docent "Bot Draper") running on a configured Echo Show 8 (model, wake word, and privacy state per `BarksdaleEchoShowWorkshop`; accessibility settings object per `SmartHomeShoppingSetup`). Kevin works from a **timed session script** (`SessionScript` → `PromptItem`s, each with a scheduled offset, phrasing variants, a response window, and a recovery protocol), issues each prompt (`issue_prompt`), the participant speaks (`speak`), and a deterministic simulated Alexa pipeline (wake word → ASR → NLU intent/slot resolution → skill response) produces an `InteractionTurn` result. Mishears (false accepts, low-confidence errors, timeouts/no-input, out-of-domain fallbacks — the four dialog-error classes defined in the Alexa Skills Kit glossary) trigger `recover_mishear` recovery actions. Every event — prompt issue, raw user utterance, ASR transcript, resolved intent/slots, Alexa response, mishear, recovery, facilitator note — is appended as an immutable `ObservationLogEntry` whose `payload` carries the verbatim request/response JSON (IntentRequest shape from ASK docs, Alexa response shape, utterance-profiler-style resolution), mirroring both the SMAPI Utterance Profiler/Intent Request History logs and the NIST Common Industry Format observation-recording method. The session ends with an aggregate `get_session_summary`.

## 3. Entities

### Participant
Purpose: the human being tested; drives which accessibility settings are applied and expected pacing.
- `participant_id` (string, PK) — e.g. `P-3001`.
- `name` (string) — display name.
- `age` (integer, >= 18) — demographic field used in the session summary (NIST CIF demographic section).
- `hearing_profile` (string) — `typical` | `hard_of_hearing` | `deaf`; informs which hearing accessibility settings should be applied (closed captioning, Alexa captions, call captioning, RTT are Amazon's hearing options for Echo with screen — amazon.com help "Turn On Hearing Accessibility Settings on Echo Devices with a Screen").
- `vision_profile` (string) — `typical` | `low_vision` | `blind`; informs Vision settings (VoiceView, Screen Magnifier — amazon.com help).
- `speech_profile` (string) — `typical` | `speech_disability`; informs Tap to Alexa / text-to-speech (aboutamazon.com "3 new Alexa features to try out on your Echo Show").
- `preferred_speaking_rate` (integer, -2..+4, default 0) — "the ability to change the speed that Alexa talks makes Alexa work better for people with hearing loss who prefer Alexa speak slower" (amazon.com/b Hearing Accessibility).
- `notes` (string, optional).

### EchoDevice
Purpose: the configured Echo Show 8 under test. Reuses the device surface from `BarksdaleEchoShowWorkshop` and the accessibility surface from `SmartHomeShoppingSetup`.
- `device_id` (string, PK) — `ECHO-8-001`.
- `model` (string) — fixed `Echo Show 8`.
- `generation` (integer) — 3 (2023).
- `serial_number` (string).
- `online` (boolean) — commands only work while online.
- `wake_word` (string) — fixed `Alexa`.
- `mic_muted` (boolean), `camera_covered` (boolean), `red_light` (boolean), `blue_light` (boolean) — privacy indicators from Barksdale.
- `firmware` (string).
- `accessibility` (dict) — AccessibilitySettings object (below), must be fully applied before a session can start (the user's direction: "configured Echo Show 8 with accessibility settings applied").

### AccessibilitySettings
Purpose: the applied settings snapshot that the session measures against. Extends the `SmartHomeShoppingSetup` object with Amazon's additional screen-device accessibility features.
- Vision: `voiceview` (bool, default false), `screen_magnifier` (bool, default false; mutually exclusive with voiceview), `color_inversion` (bool, default false), `color_correction` (`off|deuteranomaly|protanomaly|tritanomaly`, default `off`) — amazon.com help "Turn On Vision Settings on Echo Devices with a Screen".
- Hearing: `closed_captioning` (bool, default false), `alexa_captions` (bool, default false), `call_captioning` (bool, default false), `real_time_text` (bool, default false), `caption_preferences` (dict: `text_size`, `font`, `text_color`, `background_opacity`) — amazon.com help "What Hearing Accessibility Options are Available for Echo Devices with a Screen?"; the consolidated `captions` switch turns on Call + Closed + Alexa Captions at once (TechCrunch, "Amazon's Echo Show adds more accessibility features...").
- Speech: `preferred_speaking_rate` (integer, -2..+4, default 0) — "Turn On Speech Settings on Echo Devices with a Screen".
- New for this environment: `adaptive_listening` (bool, default true) — "Adaptive Listening... gives users more time to finish speaking before hearing a response" (MakeUseOf, "Amazon Adds Three New Accessibility Features to the Echo Show"); modeled as an extension of the response window.
- `tap_to_alexa` (bool, default false) — "Tap to Alexa" touch alternative to speaking (amazon.com help "What is Tap to Alexa?").

### MuseumSkill
Purpose: the skill under test; defines the interaction model the pipeline resolves against (ASK custom-skill model: intents, sample utterances, slots — developer.amazon.com "Create Intents, Utterances, and Slots").
- `skill_id` (string) — e.g. `amzn1.ask.skill.museum-guide-lab`.
- `invocation_name` (string) — `museum guide` (AMA: "Alexa, open Audio Museum of Art" — voicebot.ai).
- `docent_name` (string) — the in-skill guide character, e.g. `Rosa` (AMA's guide is "Bot Draper" — voicebot.ai).
- `locale` (string) — `en-US`.
- `intents` (list) — `LaunchRequest`, `NextStopIntent`, `StopInfoIntent` (slot `stop`), `RepeatIntent`, `AMAZON.HelpIntent`, `AMAZON.StopIntent`, `AMAZON.CancelIntent`, `AMAZON.FallbackIntent` (standard built-ins incl. Fallback — developer.amazon.com "Standard Built-in Intents").
- `mishear_notes` (list) — documented confusable pairs for this skill, e.g. the AMA team's real finding that "Alexa easily confuses 'exhibit' with 'exit'... we refer to an exhibit as a 'gallery'" (voicebot.ai).

### Exhibit (Stop)
Purpose: museum audio-guide content — "Classic audio guide tours are based on points of interest (POIs) or stops... For each stop an audio track is available" (Vallez et al., *Sensors* 2020, 20(3):779).
- `stop_id` (string, PK) — e.g. `gallery-01`.
- `stop_number` (integer) — physical guide stop number.
- `gallery_name` (string) — e.g. `Vintage Radio Commercials` (first AMA gallery — voicebot.ai).
- `title` (string) — exhibit title.
- `narrator_script` (string) — the docent's spoken commentary.
- `audio_length_sec` (integer) — audio track length (Suitability of audio length was a measured CIF dimension in the Albertina pilot — Vallez et al.).

### SessionScript
Purpose: the timed test protocol — the usability-test script/moderator's guide (NIST CIF: "The evaluation team... steps followed to execute the test sessions and record data"; NN/g "Checklist for Moderating a Usability Test").
- `script_id` (string, PK) — `script-gallery-tour-v1`.
- `title` (string).
- `default_response_window_sec` (integer) — default 8 (Alexa's open-microphone window before reprompt — manage-skill-session docs; StackOverflow "How can I keep an alexa skill open?").
- `items` (list) — ordered PromptItems.

### PromptItem
Purpose: one scripted prompt in the timed script.
- `item_id` (string, PK) — `p1`..`p8`.
- `order` (integer).
- `scheduled_offset_sec` (integer) — seconds after session start the prompt is due (the "timed" dimension).
- `task_text` (string) — what Kevin reads to the participant (CIF task instruction).
- `expected_utterance` (string) — canonical participant utterance, e.g. `Alexa, tell Rosa about the first gallery`.
- `target_intent` (string) and `target_slots` (dict) — the intended NLU resolution.
- `phrasing_variants` (list) — alternate wordings, each with its own `expected_utterance`, `target_intent`, `target_slots`, and optional `mishear_trigger` (phrase that deterministically produces the item's documented mishear; AMA exhibit/exit lesson).
- `response_window_sec` (integer) — overrides default; extended when `adaptive_listening` is on.
- `recovery_protocol` (string) — ordered action chain, e.g. `reprompt -> rephrase -> confirm -> escalate`; from ASK dialog-error handling (re-prompt, explicit confirmation, error messages — ASK glossary; "Build Advanced Alexa Skills: Confirm What Customers Want with Dialog Management").
- `max_retries` (integer, default 3) — the ASK "max error condition: When consecutive dialogue errors occur, this terminates the interaction" (ASK glossary).

### InteractionTurn
Purpose: the record of one voice exchange (user turn) and its result.
- `turn_id` (string, PK) — `T-1`..
- `session_id`, `item_id` (FK).
- `scheduled_at` (ISO) — prompt due time.
- `issued_at` (ISO) — when Kevin issued the prompt; `pacing` = `on_time|early|late` vs. `scheduled_offset_sec` (± grace, default 10 s).
- `utterance_heard` (string) — the ASR transcript (what the system actually heard).
- `expected_utterance` (string).
- `recognized_intent` (string), `recognized_slots` (dict) — NLU result; `"n/a"` when no intent resolved (Utterance Profiler displays "n/a" when none is selected — amazon developer forum).
- `expected_intent` (string).
- `match` (string) — `success|mishear|fallback|low_confidence|no_input|wrong_wake`.
- `confidence` (string) — `low|medium|high` (low-confidence errors are a documented dialog-error class — ASK glossary).
- `alexa_response` (string) — spoken output.
- `display_content` (dict, optional) — APL/display content; includes `caption_text` when `alexa_captions` or `closed_captioning` is on ("Alexa Captions enables you to see captions for Alexa's responses" — amazon.com help "Turn On Captioning on Your Echo Devices with a Screen").
- `latency_ms` (integer) — simulated pipeline latency.
- `responded_within_window` (boolean).
- `recovery_attempts` (integer).
- `outcome` (string) — `passed|recovered|failed|escalated`.

### RecoveryEvent
Purpose: a mishear recovery action applied by Kevin (or the system's reprompt).
- `recovery_id` (string, PK).
- `turn_id`, `item_id` (FK).
- `mishear_type` (string) — `low_confidence|false_accept|timeout|out_of_domain` (ASK glossary dialog-error classes).
- `action` (string) — `reprompt|rephrase|confirm|fallback|escalate`.
- `detail` (string) — e.g. the reprompt text or the rephrased task text.
- `at` (ISO timestamp).
- `success` (boolean) — whether the following turn matched.

### ObservationLogEntry
Purpose: the **raw observation log** — append-only, immutable, timestamped; the environment's core deliverable (mirrors SMAPI Utterance Profiler / Intent Request History raw utterance data, and NIST CIF observation recording: "Specify the steps that the evaluation team followed to execute the test sessions and record data").
- `log_id` (integer, auto-increment).
- `session_id` (FK).
- `at` (ISO 8601 timestamp).
- `source` (string) — `participant|alexa|skill|facilitator|system`.
- `event_type` (string) — `session_event|prompt_issued|user_utterance|asr_result|intent_resolved|skill_response|mishear_detected|recovery|facilitator_note`.
- `payload` (dict) — raw JSON, verbatim (IntentRequest JSON, Alexa response JSON, utterance-profiler resolution, or facilitator text).

### RecognitionRule
Purpose: deterministic ASR/NLU simulation table — maps what the participant actually says (normalized spoken form) to what Alexa hears and resolves. Every outcome is deterministic (no randomness), matching the conventions of the existing environments.
- `rule_id` (string, PK).
- `trigger_phrase` (string) — normalized spoken form, e.g. `alexa tell rosa about the exhibit`.
- `asr_transcript` (string) — what ASR produces (the misheard text when different from trigger), e.g. `alexa tell rosa about the exit`.
- `confidence` (string) — `low|medium|high`.
- `resolved_intent` (string) / `resolved_slots` (dict) — or `n/a`.
- `error_type` (string) — `none|false_accept|low_confidence|out_of_domain|no_input`.
- `condition` (dict, optional) — when the rule applies, e.g. `{"adaptive_listening": false, "pace": "fast"}`.

## 4. Tools

### create_participant
Creates a Participant. No preconditions beyond valid fields. Returns the participant with `participant_id`. Refuses `INVALID_AGE` (< 18) and leaves state unchanged.

### get_participant
Read-only. Returns a participant. Refuses `PARTICIPANT_NOT_FOUND`.

### list_exhibits
Read-only. Returns the museum-guide stops (stop_number, gallery_name, title, audio_length_sec) — the content the docent narrates.

### get_session_script
Read-only. Returns a SessionScript with all PromptItems: ordered, with `scheduled_offset_sec`, `task_text`, `expected_utterance`, `target_intent/slots`, `phrasing_variants`, `response_window_sec`, `recovery_protocol`, `max_retries`. Refuses `SCRIPT_NOT_FOUND`.

### create_usability_session
Creates a session in `scheduled` status. Preconditions: device exists, is `online`, `mic_muted` false, and `setup`/accessibility fully applied (the user's direction requires a "configured Echo Show 8 with accessibility settings applied"); participant and script exist. Side effects: snapshots the device's `AccessibilitySettings` into the session (`accessibility_snapshot`), logs a `session_event` entry. Returns session + snapshot. Refuses `DEVICE_NOT_READY` (offline, mic muted, or accessibility not applied), `PARTICIPANT_NOT_FOUND`, `SCRIPT_NOT_FOUND`.

### start_session
Opens the skill: sends a `LaunchRequest` (ASK request type — Request Types Reference), Alexa speaks the welcome message, and the first prompt becomes due. Preconditions: status `scheduled`. Side effects: status → `in_progress`, `started_at` set, `session_event` logged. Refuses `SESSION_NOT_SCHEDULED`.

### get_prompt_item
Read-only. Returns the current (next non-terminal) PromptItem for a session with its due time (started_at + scheduled_offset_sec), phrasing variants, and window. Refuses `SESSION_NOT_IN_PROGRESS`, `SCRIPT_EXHAUSTED` when all items are terminal.

### issue_prompt
Kevin reads the chosen phrasing variant to the participant. Preconditions: session in_progress, item pending (not already issued), item exists. Side effects: stamps `issued_at`, computes `pacing` (`on_time` within ±10 s of due; `early`/`late` otherwise), opens the response window (`response_window_sec`, extended by `adaptive_listening` per the MakeUseOf description), logs `prompt_issued`. Returns the prompt card: task text, expected utterance, pacing, window end time. Refuses `SESSION_NOT_IN_PROGRESS`, `ITEM_ALREADY_ISSUED`, `UNKNOWN_ITEM`, `ITEM_OUT_OF_ORDER` (item `order` != current index).

### speak
The participant speaks; the simulated pipeline runs. Preconditions: session in_progress, a prompt is currently issued and awaiting response, utterance non-empty, device online and mic unmuted. Behavior: strips/validates the wake word (first turn must begin with `Alexa` unless the skill is already open; in-skill turns don't require it — ASK "Understand How Users Invoke Custom Skills"), normalizes the utterance, matches the **first** RecognitionRule whose `trigger_phrase` matches and whose `condition` holds, producing `utterance_heard` (ASR transcript), `confidence`, and `resolved_intent`/`resolved_slots` (or `n/a` — Utterance Profiler behavior); computes `match` vs. the item's expected intent; builds `alexa_response` from the skill's response catalog (with `caption_text` in `display_content` when captioning is on); stamps `latency_ms`; appends raw log entries `user_utterance`, `asr_result`, `intent_resolved`, `skill_response`, and `mishear_detected` when match != success. Side effects: creates the InteractionTurn, advances item to resolved/terminal or opens recovery. Refuses `SESSION_NOT_IN_PROGRESS`, `NO_ACTIVE_PROMPT`, `DEVICE_OFFLINE`, `MIC_MUTED`, `EMPTY_UTTERANCE`.

### recover_mishear
Kevin applies the item's recovery protocol step to a misheard turn. Preconditions: turn exists with `match` != success and `recovery_attempts` < `max_retries`. Actions: `reprompt` (Alexa speaks the skill's reprompt and opens another ~8 s window — manage-skill-session docs), `rephrase` (Kevin re-issues the prompt using an alternate phrasing variant; creates a fresh InteractionTurn), `confirm` (skill asks an explicit confirmation — "explicit confirmation: a prompt that repeats back what Alexa heard and explicitly asks the customer to confirm" — ASK glossary), `fallback` (skill responds via `AMAZON.FallbackIntent` — Standard Built-in Intents), `escalate` (Kevin takes over; item marked `escalated`). Side effects: creates a RecoveryEvent, increments `recovery_attempts`, logs `recovery`. When attempts reach `max_retries` (the ASK "max error condition"), the item is marked `failed` and the session advances. Refuses `TURN_NOT_MISHEARD`, `MAX_RETRIES_EXCEEDED`, `INVALID_ACTION_FOR_PROTOCOL`, `SESSION_NOT_IN_PROGRESS`.

### log_observation
Kevin (facilitator) appends a raw observation note to the log — think-aloud/observer note (Albertina pilot used "thinking aloud... participative observation... with a voice recorder"; NIST CIF requires recording data during sessions; NN/g: observers "taking notes"). Preconditions: session exists, source `facilitator` or `system`, payload non-empty. Side effects: appends an immutable ObservationLogEntry with `event_type` `facilitator_note`. Refuses `SESSION_NOT_FOUND`, `EMPTY_PAYLOAD`.

### get_observation_log
Read-only. Returns the append-only raw log for a session, optionally filtered by `source`/`event_type`/`since`. Entries include `payload` with the verbatim JSON. Never mutated or reordered.

### get_session_summary
Read-only. Aggregates the session: prompts issued/passed/recovered/failed/escalated, mishear counts by type, avg latency, pacing deviations (early/late counts), total observations, participant demographic line, and session status. Refuses `SESSION_NOT_FOUND`.

### complete_session / abort_session
`complete_session`: all items terminal → status `completed`, `completed_at` set, final `session_event` logged. Refuses `SESSION_NOT_IN_PROGRESS` / `ITEMS_PENDING`. `abort_session`: facilitator stops early → status `aborted`, `session_event` logged. Refuses `SESSION_NOT_IN_PROGRESS`.

### get_device_status / get_accessibility_settings / set_accessibility_setting
Mirror `BarksdaleEchoShowWorkshop.get_device_status` and `SmartHomeShoppingSetup` accessibility tools (same setting names, same `voiceview`/`screen_magnifier` mutual exclusion, same consolidated `captions` switch, same `preferred_speaking_rate` bounds with "Sorry, I am already at my lowest/highest speaking rate" refusals), extended with `adaptive_listening` (bool) and `tap_to_alexa` (bool). `set_accessibility_setting` refuses `DeviceNotReady` before accessibility is applied.

## 5. State & Rules

**Session lifecycle**: `scheduled -> in_progress -> completed | aborted`. Only `in_progress` accepts `issue_prompt`, `speak`, `recover_mishear`, `log_observation`. `completed` requires every PromptItem terminal.

**PromptItem lifecycle**: `pending -> issued -> awaiting_response -> resolved(passed|recovered|failed|escalated) -> closed`. Only the item at the current index may be issued; `speak` requires the current item to be `awaiting_response`.

**Turn resolution rules** (deterministic, via RecognitionRule):
- `success`: ASR transcript → intent resolves to `target_intent` with expected slots.
- `false_accept`: high/medium confidence but wrong intent (Alexa "misunderstands and uses an utterance that doesn't match" — ASK glossary) — the core "mishear".
- `low_confidence`: `confidence: low`, intent `n/a` (Utterance Profiler shows `n/a` when no intent selected) → skill reprompt.
- `out_of_domain`: utterance maps to `AMAZON.FallbackIntent` (Standard Built-in Intents: "If Alexa is confident that the utterance is out-of-domain for your skill, AMAZON.FallbackIntent is selected").
- `no_input`: participant does not speak before the window ends; Alexa plays the reprompt, then the session would normally end (manage-skill-session: "if a few seconds elapse without a response, Alexa closes the microphone. If the skill specified a reprompt, Alexa reprompts... opens the microphone for a few more seconds"). In-session, modeled as a `no_input` turn that triggers `reprompt`.
- `wrong_wake`: utterance in a wake-word-required position lacks `Alexa` (or configured wake word).

**Timing/pacing rules**: each item is due at `started_at + scheduled_offset_sec`. `issue_prompt` outside the ±10 s grace is `early` or `late` and counted in the summary's pacing deviations. Response window defaults to 8 s; with `adaptive_listening` true the window is extended (modeled as +6 s) — "Adaptive Listening... gives users more time to finish speaking before hearing a response".

**Recovery rules**: an item's `recovery_protocol` defines the allowed action chain (default `reprompt -> rephrase -> confirm -> escalate`). `recover_mishear` may only apply the next step in the chain (`INVALID_ACTION_FOR_PROTOCOL` otherwise). Attempts cap at `max_retries` (default 3) — the ASK "max error condition"; exceeding it marks the item `failed` and advances the script.

**Accessibility influence on interaction results** (all grounded in Amazon docs):
- `alexa_captions`/`closed_captioning` on → `display_content.caption_text` is populated for every skill response ("Alexa Captions displays captions for Alexa's responses").
- `adaptive_listening` off → `no_input` timeouts are more likely (RecognitionRules conditioned on `{"adaptive_listening": false}` activate; e.g., fast-paced speech without the listening extension falls to `no_input`).
- `voiceview` on → screen-reader narration is reflected in `display_content` (VoiceView Screen Reader describes what you touch — amazon.com help).
- `preferred_speaking_rate` → the Alexa response renders with the chosen rate (metadata only).

**Immutability**: ObservationLogEntry is append-only; entries are never mutated or reordered; `log_id` increments sequentially.

**Determinism**: all ASR/NLU outcomes come from the RecognitionRule table; no random number generation.

## 6. Reference Data

### MuseumSkill content — Exhibit (Stop) list (seeded)
Modeled on the Audio Museum of Art gallery concept and the classic audio-guide stop model (Vallez et al.). 12 entries (stop_number, gallery_name, title, audio_length_sec):
1. 1, Vintage Radio Commercials, "Alka-Seltzer — Speedy's Jingle", 42 (first AMA gallery — voicebot.ai)
2. 2, Vintage Radio Commercials, "Camel Cigarettes — March of Time", 38
3. 3, Vintage Radio Commercials, "Armour Hot Dogs — Dinner Bell", 35
4. 4, Vintage Radio Commercials, "Columbia Records — 45 RPM Intro", 47
5. 5, Great Speeches, "FDR — Day of Infamy (excerpt)", 61
6. 6, Great Speeches, "JFK — Moon Address (excerpt)", 55
7. 7, Sound Effects, "Steam Locomotive 4472", 29
8. 8, Sound Effects, "Analog Telephone Ring", 18
9. 9, Musical Instruments, "The Theremin", 33
10. 10, Musical Instruments, "Harpsichord Prelude", 41
11. 11, Spoken Word, "Opening of the Museum", 26
12. 12, Spoken Word, "How to Tour by Voice", 31

### RecognitionRule table (seeded, deterministic ASR/NLU simulation)
The canonical documented mishear (AMA team: "Alexa easily confuses 'exhibit' with 'exit'... we refer to an exhibit as a 'gallery'") anchors the table. 16 rules:
1. `alexa open museum guide` → transcript `alexa open museum guide`, high, `LaunchRequest`, none, error_type none
2. `alexa tell rosa about the first gallery` → transcript same, high, `StopInfoIntent {stop: gallery-01}`, none
3. `alexa tell rosa about the exhibit` → transcript `alexa tell rosa about the exit`, high, `AMAZON.FallbackIntent`, error_type **false_accept** (documented exhibit→exit confusion — voicebot.ai)
4. `tell rosa about the exhibit` → transcript `tell rosa about the exit`, high, `AMAZON.FallbackIntent`, false_accept (same, in-skill)
5. `tell rosa about the gallery` → transcript same, high, `StopInfoIntent {stop: gallery-01}`, none (the workaround vocabulary)
6. `next stop` → transcript same, high, `NextStopIntent`, none
7. `next` → transcript `next`, low, `n/a`, error_type **low_confidence** (single-word low-confidence → reprompt; Utterance Profiler "n/a" behavior — developer forum)
8. `repeat that` → transcript same, high, `RepeatIntent`, none
9. `return` → transcript `repeat`, medium, `RepeatIntent`, **false_accept** (confusable pair)
10. `gallery` → transcript `galley`, medium, `AMAZON.FallbackIntent`, **false_accept** (confusable pair)
11. `alexa go back` → transcript same, high, `AMAZON.CancelIntent`, none
12. `alexa help` → transcript same, high, `AMAZON.HelpIntent`, none
13. `tell me about the whales` → transcript same, high, `AMAZON.FallbackIntent`, error_type **out_of_domain** (out-of-domain → FallbackIntent — Standard Built-in Intents)
14. `alexa tell rosa about the second gallery` → transcript same, high, `StopInfoIntent {stop: gallery-02}`, none
15. (condition `{"adaptive_listening": false, "pace": "fast"}`) `alexa tell rosa about the third gallery` → transcript ``, low, `n/a`, error_type **no_input** (microphone closes; modeled on 8-second close behavior)
16. `theres nothing there` → transcript same, low, `n/a`, **low_confidence**

### SessionScript — `script-gallery-tour-v1` (8 PromptItems)
Defaults: `default_response_window_sec` 8, `max_retries` 3, protocol `reprompt -> rephrase -> confirm -> escalate`.
1. p1 @0s — "Say 'Alexa, open museum guide' to start the tour." expected `alexa open museum guide` → LaunchRequest.
2. p2 @120s — "Ask the guide about the first gallery." expected `alexa tell rosa about the first gallery` → StopInfoIntent(gallery-01). Phrasing variant B (higher mishear risk): "Ask Rosa about the exhibit." expected `alexa tell rosa about the exhibit` (trigger = false_accept exit rule).
3. p3 @240s — "Say 'next stop' to move on." expected `next stop` → NextStopIntent.
4. p4 @360s — "Ask the guide about the second gallery." expected `alexa tell rosa about the second gallery` → StopInfoIntent(gallery-02).
5. p5 @480s — "Ask the guide about the third gallery." expected `alexa tell rosa about the third gallery` (triggers no_input rule when adaptive_listening off).
6. p6 @600s — "Ask for help." expected `alexa help` → HelpIntent.
7. p7 @720s — "Say 'repeat that'." expected `repeat that` → RepeatIntent.
8. p8 @840s — "Say 'stop' to end the tour." expected `alexa stop` → StopIntent.

### Recovery protocol reference
`reprompt` (skill re-asks; opens another ~8 s window — manage-skill-session docs), `rephrase` (Kevin issues alternate phrasing variant), `confirm` (explicit confirmation: "You wanted the first gallery, right?" — ASK glossary), `fallback` (skill returns AMAZON.FallbackIntent response text — Standard Built-in Intents), `escalate` (Kevin takes over).

## 7. Response Examples

### create_usability_session — success
```json
{
  "session": {
    "session_id": "US-2026-04-17-001",
    "facilitator": "Kevin",
    "participant": {"participant_id": "P-3001", "name": "Gloria Alvarez", "hearing_profile": "hard_of_hearing"},
    "script_id": "script-gallery-tour-v1",
    "status": "scheduled",
    "device_id": "ECHO-8-001",
    "accessibility_snapshot": {
      "vision": {"voiceview": false, "screen_magnifier": true, "color_inversion": false, "color_correction": "off"},
      "hearing": {"closed_captioning": true, "alexa_captions": true, "call_captioning": false, "real_time_text": false,
                  "caption_preferences": {"text_size": "large", "font": "Default", "background_opacity": 0.8}},
      "speech": {"preferred_speaking_rate": -1, "adaptive_listening": true, "tap_to_alexa": false}
    },
    "started_at": null
  }
}
```

### start_session — success
```json
{
  "session_id": "US-2026-04-17-001",
  "status": "in_progress",
  "started_at": "2026-04-17T10:00:00Z",
  "welcome": "Welcome to the Museum Guide. I'm Rosa, your docent. Say, next stop, to begin the tour.",
  "first_item_due_at": "2026-04-17T10:00:00Z"
}
```

### issue_prompt — success (item p2, phrasing variant B)
```json
{
  "item_id": "p2",
  "order": 2,
  "task_text": "Ask Rosa about the exhibit.",
  "expected_utterance": "alexa tell rosa about the exhibit",
  "phrasing_variant": "B",
  "scheduled_at": "2026-04-17T10:02:00Z",
  "issued_at": "2026-04-17T10:02:05Z",
  "pacing": "on_time",
  "response_window_sec": 8,
  "adaptive_listening_extended": true,
  "window_end_at": "2026-04-17T10:02:19Z"
}
```

### speak — success (p1: `alexa open museum guide`)
Uses the verbatim IntentRequest shape from the Alexa Skills Kit request JSON reference (simonprickett.dev walk-through of the ASK Lambda event).
```json
{
  "turn": {
    "turn_id": "T-1",
    "item_id": "p1",
    "utterance_heard": "alexa open museum guide",
    "match": "success",
    "confidence": "high",
    "recognized_intent": "LaunchRequest",
    "recognized_slots": {},
    "expected_intent": "LaunchRequest",
    "latency_ms": 214,
    "responded_within_window": true,
    "outcome": "passed",
    "alexa_response": "Welcome to the Museum Guide. I'm Rosa, your docent. Say, next stop, to begin the tour.",
    "display_content": {"type": "launch", "caption_text": "Welcome to the Museum Guide. I'm Rosa, your docent."}
  },
  "request_payload": {
    "session": {"sessionId": "SessionId.6ab325dd-0000-0000-aee5-456cd330932a",
                "application": {"applicationId": "amzn1.ask.skill.museum-guide-lab"},
                "attributes": {}, "user": {"userId": "amzn1.ask.account.XXXXXX"}, "new": true},
    "request": {"type": "IntentRequest", "requestId": "EdwRequestId.b851ed18-2ca8-0000-0000-cca3f2b521e4",
                "timestamp": "2026-04-17T10:00:03Z",
                "intent": {"name": "LaunchRequest", "slots": {}}, "locale": "en-US"},
    "version": "1.0"
  }
}
```

### speak — mishear / false accept (p2, participant said "exhibit")
```json
{
  "turn": {
    "turn_id": "T-4",
    "item_id": "p2",
    "utterance_heard": "alexa tell rosa about the exit",
    "match": "mishear",
    "mishear_type": "false_accept",
    "confidence": "high",
    "recognized_intent": "AMAZON.FallbackIntent",
    "recognized_slots": {},
    "expected_intent": "StopInfoIntent",
    "expected_slots": {"stop": "gallery-01"},
    "latency_ms": 188,
    "responded_within_window": true,
    "outcome": "awaiting_recovery",
    "alexa_response": "I'm sorry, I didn't catch that. Say, tell Rosa about the first gallery, or say next stop.",
    "display_content": {"type": "fallback", "caption_text": "I'm sorry, I didn't catch that."}
  },
  "log": [
    {"log_id": 9, "at": "2026-04-17T10:02:07Z", "source": "participant", "event_type": "user_utterance",
     "payload": {"spoken": "Alexa, tell Rosa about the exhibit."}},
    {"log_id": 10, "at": "2026-04-17T10:02:07Z", "source": "alexa", "event_type": "asr_result",
     "payload": {"transcript": "alexa tell rosa about the exit", "confidence": "high"}},
    {"log_id": 11, "at": "2026-04-17T10:02:07Z", "source": "skill", "event_type": "intent_resolved",
     "payload": {"intent": "AMAZON.FallbackIntent", "slots": {}, "profiler_note": "expected StopInfoIntent; documented exhibit->exit confusion"}},
    {"log_id": 12, "at": "2026-04-17T10:02:08Z", "source": "skill", "event_type": "skill_response",
     "payload": {"outputSpeech": {"type": "PlainText", "text": "I'm sorry, I didn't catch that. Say, tell Rosa about the first gallery, or say next stop."}}},
    {"log_id": 13, "at": "2026-04-17T10:02:08Z", "source": "system", "event_type": "mishear_detected",
     "payload": {"turn_id": "T-4", "mishear_type": "false_accept", "recovery_protocol": ["reprompt", "rephrase", "confirm", "escalate"]}}
  ]
}
```

### recover_mishear — reprompt (recovers via explicit confirmation)
```json
{
  "recovery": {
    "recovery_id": "R-1",
    "turn_id": "T-4",
    "mishear_type": "false_accept",
    "action": "confirm",
    "detail": "Did you mean the first gallery, Vintage Radio Commercials?",
    "at": "2026-04-17T10:02:14Z",
    "success": true
  },
  "turn": {
    "turn_id": "T-5",
    "item_id": "p2",
    "utterance_heard": "yes",
    "match": "success",
    "recognized_intent": "AMAZON.YesIntent",
    "expected_intent": "StopInfoIntent",
    "alexa_response": "Gallery one. Vintage Radio Commercials. Alka-Seltzer, Speedy's Jingle, 1949.",
    "outcome": "recovered",
    "recovery_attempts": 1
  }
}
```

### get_observation_log — raw, filtered to facilitator notes + recoveries
```json
{
  "session_id": "US-2026-04-17-001",
  "entries": [
    {"log_id": 14, "at": "2026-04-17T10:02:20Z", "source": "facilitator", "event_type": "facilitator_note",
     "payload": {"note": "Participant paused after hearing 'exit'; needed the caption to follow. Recovery to 'Did you mean' resolved it."}},
    {"log_id": 15, "at": "2026-04-17T10:02:20Z", "source": "system", "event_type": "recovery",
     "payload": {"turn_id": "T-4", "action": "confirm", "success": true}}
  ]
}
```

### get_session_summary
```json
{
  "session_id": "US-2026-04-17-001",
  "status": "completed",
  "participant": {"participant_id": "P-3001", "name": "Gloria Alvarez", "age": 72, "hearing_profile": "hard_of_hearing"},
  "prompts": {"issued": 8, "passed": 5, "recovered": 2, "failed": 0, "escalated": 1},
  "mishears": {"false_accept": 2, "low_confidence": 0, "out_of_domain": 0, "no_input": 1},
  "pacing": {"on_time": 6, "early": 1, "late": 1},
  "avg_latency_ms": 203,
  "observations_logged": 47,
  "completed_at": "2026-04-17T10:16:30Z"
}
```

## Sources
- Audio Museum of Art skill, invocation, "Bot Draper" docent, gallery/exhibit confusion: voicebot.ai (2019-03-17), https://voicebot.ai/2019/03/17/audio-museum-of-art-alexa-skill-provides-content-optimized-for-the-smart-speaker-experience/
- ASK custom skill interaction model (intents, sample utterances, slots), IntentRequest JSON shape: developer.amazon.com custom-skills docs; walk-through at https://simonprickett.dev/creating-an-interactive-voice-experience-with-amazon-alexa
- Dialog-error classes (low confidence, timeouts/silence/no input, false accepts), re-prompt, explicit confirmation, max error condition, "n/a" intent resolution: ASK Glossary, https://developer.amazon.com/en-US/docs/alexa/ask-overviews/alexa-skills-kit-glossary.html
- Reprompt ~8 s window and session-end behavior: "Manage Skill Sessions and Session Attributes", https://developer.amazon.com/en-US/docs/alexa/custom-skills/manage-skill-session-and-session-attributes.html
- AMAZON.FallbackIntent out-of-domain selection: "Standard Built-in Intents", https://developer.amazon.com/en-US/docs/alexa/custom-skills/standard-built-in-intents.html
- Utterance Profiler / Intent Request History raw utterance data: SMAPI https://developer.amazon.com/en-US/docs/alexa/smapi/utterance-profiler-api.html; developer forum thread on "n/a" resolution
- Accessibility settings (Vision, Hearing, Speech; captions; VoiceView; Screen Magnifier; RTT; preferred speaking rate): amazon.com help "Turn On Hearing Accessibility Settings on Echo Devices with a Screen", "Turn On Captioning on Your Echo Devices with a Screen", "Turn On Speech Settings on Echo Devices with a Screen"; amazon.com/b Hearing Accessibility
- Consolidated Captions, Adaptive Listening, Tap to Alexa: TechCrunch (2022-12-13), MakeUseOf, aboutamazon.com "3 new Alexa features to try out on your Echo Show"
- Museum audio-guide stop model and Albertina usability pilot (think-aloud, observation notes, audio-length assessment): Vallez et al., "Automatic Museum Audio Guide", *Sensors* 2020, 20(3):779, https://www.mdpi.com/1424-8220/20/3/779
- Usability test protocol, moderator's guide, observation recording: NIST Common Industry Format for Usability Test Reports, https://www.nist.gov/publications/common-industry-format-usability-test-reports; NN/g "Checklist for Moderating a Usability Test", https://www.nngroup.com/articles/usability-checklist/