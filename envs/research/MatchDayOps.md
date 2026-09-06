# 1. Direction

**MatchDayOps** — a hospitality-venue event-operations environment where the agent plays Events & Operations Manager of an Irish pub preparing a GAA All-Ireland Final screening day. It fills the gap of **venue-side contractor & equipment booking and commissioning** (external labor scheduling, equipment rental planning, AV commissioning tests, outdoor rigging, and compliance sign-off) — none of the existing environments cover procuring and scheduling *external* resources against a fixed event deadline (GlowDesk covers in-house staff, ActivityBooking covers selling activities, TheLineKitchen covers cooking).

# 2. Overview

The venue is **The Hurlers' Rest**, a pub in Kilkenny hosting "All-Ireland Final Match Day" in its Function Room (indoor: projector, flatscreens, sound system, big screen running the **GAA+ streaming app**) and **Beer Garden** (outdoor: marquee hire + outdoor LED screen rigging). The agent must create and advance the **Event** through a sales lifecycle (PROSPECT → TENTATIVE → DEFINITE → CLOSED, per the Tripleseat Events API), build **Functions** — time-blocked work packages (setup, power install, AV testing, marquee rig, outdoor screen rig, sound check, screening, teardown) modeled on Ungerboeck/Momentus Functions — and staff each function by booking **external Contractors** (AV techs, riggers, electricians, marquee firm) and renting **Equipment** (projector, flatscreens, PA, big screen, marquee, outdoor screen, power distro, generator) with plan periods modeled on the Rentman API. Time advances day-by-day; hidden mechanics (contractor lead times and reliability, equipment latent defects, the GAA+ app's bandwidth/casting requirements, BS 7909 temporary-power certification, and MUTA marquee wind limits) must be discovered by probing quotes, running commissioning tests, and reading day reports before the 15:00 kickoff on Day 30. Success = event runs with all readiness criteria met, no safety incidents, and cumulative profit ≥ €2,500.

# 3. Entities

Every entity below maps to a real-world source; the most relevant source is cited inline.

### Venue
Purpose: global state container (GlowDesk-style `Salon` analogue).
- `venue_id` string — fixed, `hurlers_rest_001`.
- `day` integer — current simulation day 0–32; `advance_day` increments it.
- `cash` float — venue funds; bookings, deposits, fees, penalties reduce it; event bar revenue increases it at screening.
- `cumulative_profit` float — running net; win metric (target ≥ €2,500).
- `reputation_band` string — visible band only (struggling, steady, popular, renowned); numeric reputation hidden; rises with successful tests/event, falls with incidents.
- `event_id` string|null — the Match Day event (one active event per episode).
- `budget_remaining` float — total committed contractor+equipment budget vs. allocation; exceeding budget fails the episode.
- `incident_count` integer — safety/quality incidents (rigging damage, electrical fault, failed test left unfixed); must be 0.
- `notes` list — free-text hypotheses via `record_hypothesis`; never interpreted.

### Space
Purpose: bookable areas within the venue (Priava "Venue" concept — a space or room available for booking).
- `space_id` string — `function_room`, `beer_garden`, `foyer`.
- `name` string — display name.
- `capacity` integer — max patrons.
- `outdoor` boolean — true for `beer_garden`; gates weather exposure (MUTA).
- `mains_amps` integer — visible building supply: function_room 32A, beer_garden 16A (≈3.7 kW at 230 V); drives BS 7909 load planning.
- `power_system_id` string|null — linked `PowerSystem` record.

### Event
Purpose: the Match Day event with a sales lifecycle. (Tripleseat Events API: "An Event represents a block of given time at a location not to exceed a span of 24 hours. An Event will always have at least a booking, account, contact, location, and room." Statuses "PROSPECT, TENTATIVE, DEFINITE, CLOSED, LOST, and WAITLIST"; fields include `event_date`, `event_start`, `event_end`, `setup_time`, `teardown_time`, `guest_count`.)
- `event_id` string — `evt_matchday_001`.
- `name` string — "All-Ireland Final Match Day".
- `status` string — `prospect|tentative|definite|closed|lost` (Tripleseat statuses; `waitlist` unused).
- `event_date` integer — Day 30 (Saturday), fixed.
- `event_start` string — `15:00` kickoff; `event_end` `19:00`.
- `setup_time` integer — 60 min setup buffer before event_start; `teardown_time` integer — 60 min after event_end (Tripleseat `setup_time`/`teardown_time`, displayed in minutes).
- `guest_count` integer — booked headcount (visible); `expected_attendance` integer — used for revenue; raised by successful commissioning.
- `definite_by_day` integer — hidden deadline (Day 26) by which the event must be DEFINITE or it is LOST.
- `kickoff_min` integer — 900 (15:00); all readiness must be done by `kickoff_min - 60` (14:00).

### Function
Purpose: time-blocked work packages inside the event. (Ungerboeck/Momentus "About Functions": functions are "specific parts of your event that happen in a specific place at a specific time… Functions can contain details about the specific part of the event: inventory items needed (such as tables, chairs, AV equipment, catering needs…), instructions, attendance…"; statuses Planning/Ready/Canceled; "Event-wide functions… span the entire event date range". The `vw_functions_by_day` view lists `function_id`, `event_id`, `name`, `start_date_time`, `end_date_time`, `room_id`, `status_name`, `agreed_attendance`, `is_performance`.)
- `function_id` string — `fn_001`.
- `event_id` string — parent event.
- `name` string — e.g., "Marquee Rig — Beer Garden".
- `function_type` string — `setup|power_install|av_test|rig|sound_check|screening|teardown` (function types, Ungerboeck).
- `space_id` string|null — where it happens (null = event-wide, Ungerboeck "no-room function").
- `start_day` integer, `start_min` integer, `end_min` integer — schedule in day/minutes from midnight.
- `status` string — `planning|ready|canceled|completed` (Ungerboeck Planning/Ready/Canceled + completed).
- `required_roles` list — contractor roles needed (e.g., `av_tech`, `rigger`, `electrician`, `marquee_crew`).
- `required_equipment` list — equipment item ids needed on site.
- `required_power_cert` boolean — true for AV-test, rig (outdoor screen), and screening functions in powered spaces.
- `weather_gated` boolean — true for `marquee_rig` and `outdoor_screen_rig` functions (MUTA wind/rain gate).
- `agreed_attendance` integer — expected patrons at that function (Ungerboeck `agreed_attendance`).

### Contractor
Purpose: external supplier directory. (Rentman "Crew" and "CrewAvailability"; crew members are planned on functions with roles and rates; availability colored green/red/yellow and driven by conflicting appointments, invitations, and explicit availability. Ungerboeck Resources API treats labor as bookable "Resources" with sequences and price lists.)
- `contractor_id` string — `con_emerald_av`, etc.
- `name` string — display name.
- `category` string — `av_tech|electrician|rigging|marquee|sound`.
- `services` list — service codes offered: `projector_setup`, `flatscreen_setup`, `sound_setup`, `gaa_plus_setup`, `power_install`, `power_cert`, `screen_rig`, `marquee_install`, `marquee_derig`.
- `rates` dict — per-role hourly or fixed rate (e.g., `{ "av_tech": 85, "spr_work": 60 }`).
- `working_hours` dict — `{ start: 8, end: 18 }`; Saturday surcharge 1.25×.
- `certifications` list — visible/partial: `public_liability`, `working_at_height`, `pat_testing`, `spr_qualified`, `mewp`. Electricians must hold `spr_qualified` to issue a BS 7909 certificate; riggers need `working_at_height`/`mewp` for outdoor screen.
- `lead_time_days` integer — **hidden** minimum notice; booking with less notice is declined or quoted at a premium (emergent mechanic).
- `reliability_band` string — **hidden**; drives no-show/late-arrival probability during `advance_day` (Rentman invitation replies: available/not available).
- `on_site_today` boolean — set true while a confirmed booking is in progress.

### ContractorBooking
Purpose: a crew assignment to a function (Rentman `ProjectCrew` / `AppointmentCrew` — crew planned on a project/function with a time period; `Invitation` for requested-but-unconfirmed).
- `booking_id` string — `cb_001`.
- `contractor_id` string — FK.
- `function_id` string — FK.
- `role` string — role performed (matches a `required_roles` entry).
- `start_day` integer, `start_min` integer, `end_min` integer — planned window (Rentman `planperiod_start`/`planperiod_end` analogue).
- `rate` float — agreed rate (hourly × hours or fixed quote).
- `status` string — `requested|confirmed|declined|on_site|completed|cancelled` (invitation lifecycle per Rentman: invited → replied available/not available).
- `quote_ref` string — quote id from `request_contractor_quote`.
- `deposit_paid` boolean — deposits required for marquee/rigging bookings.
- `no_show` boolean — hidden; set by `advance_day` when an unreliable contractor fails to arrive.

### EquipmentItem
Purpose: rental catalogue (Rentman `Equipment` — stock items with quantities, and `SerialNumber` for serialized units; availability calculated from planning periods; items in `Repair` are unavailable).
- `item_id` string — `eq_projector_4k`, `eq_flatscreen_55`, `eq_pa_sound`, `eq_big_screen`, `eq_marquee_6x4`, `eq_outdoor_screen`, `eq_distro_32a`, `eq_cable_kit`, `eq_generator_6kva`, `eq_casting_kit`, `eq_gaa_plus_pass`.
- `name` string, `category` string — `projector|flatscreen|sound|big_screen|marquee|outdoor_screen|power|network|pass`.
- `stock` integer — units owned by the supplier (Rentman stock; planning more than stock → shortage `has_missings`).
- `daily_rate` float — €/day; `deposit_pct` float — deposit due at confirmation (marquee/outdoor screen 50%).
- `power_draw_kw` float — visible; used by load planning vs. space mains (BS 7909).
- `specs` dict — visible specs (resolution, wind_rating_mph for screens/marquee, IP rating, cast support).
- `condition` dict — **hidden** latent state: `lamp_hours` (projector), `dead_pixels` (flatscreen), `hdmi_ports_ok` (flatscreen), `channel_dropout` (sound), `ballast_ok` (marquee), `rigging_integrity` (outdoor screen). Only revealed by `run_av_test`/`inspect_rig`.
- `in_repair` boolean — hidden; if true, stock unavailable that week (Rentman `Repair`).

### EquipmentBooking
Purpose: equipment planned on the event (verbatim Rentman `ProjectEquipment` shape: `planperiod_start`, `planperiod_end`, `quantity`, `unit_price`, `has_missings`, `warehouse_reservations`, `subrent_reservations`, `serial_number_ids`).
- `booking_id` string — `eb_001`.
- `item_id` string — FK.
- `quantity` integer — planned units.
- `planperiod_start` dict — `{day, min}`; `planperiod_end` dict — `{day, min}` (Rentman plan period; a unit becomes unavailable for the whole plan period).
- `unit_price` float — agreed daily rate.
- `status` string — `pending|confirmed|delivered|returned|cancelled`.
- `has_missings` boolean — true when quantity planned exceeds stock (Rentman shortage).
- `warehouse_reservations` integer — units reserved for this project.
- `subrent_of` string|null — if the shortage is resolved by sub-renting (Rentman `SubRental`; subrent at 1.4× rate, hidden pool).
- `serial_numbers` list — delivered unit serials after delivery.
- `delivered_on_day` integer|null — set when units arrive (day before event by default).

### ChecklistItem (commissioning/test task)
Purpose: the readiness checklist — every task traces to a real commissioning practice (AV testing per D-MAK "Audio Visual Services: sound testing… setup may include making adjustments"; power cert per BS 7909; marquee/screen rig per MUTA).
- `task_id` string — `t_proj_test`, `t_flat_test`, `t_sound_test`, `t_gaa_plus_test`, `t_marquee_rig`, `t_outdoor_rig`, `t_power_install`, `t_power_cert`, `t_sound_check`.
- `name` string, `function_id` string — owning function.
- `requires_equipment` list — item ids that must be `delivered`.
- `requires_role` string — contractor role that must be `on_site`.
- `requires_power_cert` boolean — blocks AV/screen tasks until `power_cert` passed for that space.
- `weather_gated` boolean — blocks rig tasks until weather safe.
- `duration_min` integer — how long the task takes on-site.
- `status` string — `pending|ready|passed|failed`.
- `critical` boolean — event cannot run if any critical task is failed/unpassed.
- `result` dict|null — populated by `run_av_test`/`verify_power_system`/`inspect_rig`: symptoms, verdict, and optionally a fix hint.

### PowerSystem
Purpose: temporary electrical installation per space (BS 7909:2023 — "Code of practice for temporary electrical systems for entertainment and related purposes"; the "Senior Person Responsible (SPR)" must ensure systems are erected and tested; large/complex systems need "an electrical completion certificate and list of tests results").
- `power_system_id` string — `ps_function_room`, `ps_beer_garden`.
- `space_id` string — FK.
- `design_status` string — `none|designed` (design requires an electrician booking; load calc vs capacity).
- `installed` boolean — distribution installed (electrician on site, function `power_install` completed).
- `load_kw` float — computed connected load of booked equipment in that space.
- `capacity_kw` float — derived from supply: function_room 7.3 kW (32A), beer_garden 3.7 kW (16A) unless upgraded.
- `upgraded` boolean — true if 32A distro or generator hired and installed.
- `tested` boolean — RCD/earth loop tests run (BS 7909 testing).
- `certified` boolean — completion certificate issued by an `spr_qualified` electrician; required before powered commissioning.
- `certificate_ref` string|null — issued ref, e.g., `BS7909-2024-1142`.

### Invoice
Purpose: cost/income ledger (patterns from GlowDesk invoices + Priava conflict/quote flow).
- `invoice_id` string, `kind` string — `contractor|equipment|deposit|penalty|revenue`.
- `amount` float, `status` string — `open|paid|void`.
- `day` integer, `notes` string.

### Weather (hidden forecast)
Purpose: outdoor gates (MUTA/marquee industry guidance: wind ratings, anchoring/ballast, ground pull test ≈110 kg at 40 mph, rain reduces wind loading; de-rig in high wind).
- `day` integer, `wind_mph` float, `rain_mm` float, `temp_c` float.
- `forecast_band` string — visible 3-day forecast: `calm|breezy|windy|storm` + `dry|light_rain|heavy_rain`; exact values hidden.
- Gates: marquee install ≤ 25 mph & rain < 5 mm; outdoor screen rig ≤ 20 mph; sustained wind > 38 mph while installed → damage incident.

# 4. Tools

All tools are modeled on the cited APIs' operations; behavior, return values, and errors are specified.

- **view_dashboard** — day, cash, cumulative_profit, reputation band, event status, budget_remaining, incident_count, pending quotes, tasks due today. No params. Read-only. (GlowDesk `view_dashboard` pattern.)
- **create_event(name, event_date=30, kickoff="15:00")** — creates the Event in `prospect`. Returns Event. Errors: `EVENT_EXISTS`. (Tripleseat Events API — events are created with a date and status.)
- **update_event(event_id, status=None, guest_count=None)** — advances lifecycle: `prospect→tentative→definite`; `definite` is required before new contractor/equipment bookings can be confirmed (Tripleseat statuses). Refused: `INVALID_STATUS_TRANSITION`, `LOST_AFTER_DEADLINE`.
- **view_event(event_id)** — full Event + linked Functions + readiness summary (tests passed vs. critical). Read-only.
- **list_spaces() / inspect_space(space_id)** — capacity, outdoor flag, mains amps, power system state. Read-only. (Priava "Venue" search.)
- **list_contractors(category=None)** — directory: name, category, services, rates, working hours, certifications. Lead time and reliability hidden. Read-only. (Ungerboeck Resources price list; Rentman Crew collection.)
- **view_contractor(contractor_id)** — adds certifications detail and a qualitative reliability hint ("reliable history", "mixed feedback", "no reviews"). Read-only.
- **check_contractor_availability(contractor_id, start_day, start_min, end_min)** — returns `AVAILABLE`/`UNAVAILABLE` with reason (already booked on overlapping ContractorBooking, outside working hours, weekly rest, or unknown). Read-only; availability is a function of existing bookings and hidden schedule (Rentman CrewAvailability: green/red/yellow; "already planned on a function with the same or overlapping time periods" → unavailable).
- **request_contractor_quote(contractor_id, function_id, role, start_day, start_min, end_min)** — returns a Quote: `{quote_ref, contractor_id, role, rate, total, lead_time_ok, notice_warning}`. If notice < hidden `lead_time_days`, quote returns with `notice_warning` and total at 1.5× premium (or `DECLINED` for the marquee firm). Creates a `requested` ContractorBooking. Errors: `CONTRACTOR_UNAVAILABLE`, `ROLE_NOT_OFFERED`, `FUNCTION_NOT_FOUND`, `NOT_DEFINITE_YET`.
- **confirm_contractor_booking(booking_id, accept_deposit=false)** — moves booking to `confirmed`; collects deposit if `deposit_paid` required (marquee/rigging). Refused after `advance_day` passes start. Errors: `BOOKING_EXPIRED`, `DEPOSIT_REQUIRED`, `BUDGET_EXCEEDED`.
- **cancel_contractor_booking(booking_id)** — cancels; cancellation fee 50% of quote if within 48h of start (contractor T&Cs). Errors: `ALREADY_STARTED`, `NOT_FOUND`.
- **list_equipment(category=None)** — catalogue: specs, stock, daily rate, power draw. Condition hidden. Read-only. (Rentman Equipment.)
- **view_equipment(item_id)** — adds qualitative condition hint (e.g., projector "lamp hours unknown, suggest test"; hidden `condition` never numeric).
- **check_equipment_availability(item_id, start_day, end_day)** — returns available quantity for the plan period by subtracting overlapping confirmed EquipmentBookings and `in_repair` units (Rentman quick-availability lookup: "The amount available will show. This amount can both show available equipment and shortages."). Read-only.
- **create_equipment_booking(item_id, quantity, start_day, end_day, accept_subrent=false)** — creates `pending` booking with plan period; if quantity > stock → `has_missings=true`, error `SHORTAGE` unless `accept_subrent` (then subrent at 1.4× from a hidden pool). Errors: `NOT_DEFINITE_YET`, `BUDGET_EXCEEDED`.
- **confirm_equipment_booking(booking_id)** — pays deposit (marquee/outdoor screen 50%), status `confirmed`, reserves stock (Rentman: "When you confirm a project, Rentman automatically reserves all the available equipment").
- **cancel_equipment_booking(booking_id)** — releases plan period; deposit forfeit after Day 26 (14 days before event, cf. marquee cancellation windows).
- **create_function(event_id, name, function_type, space_id, start_day, start_min, end_min, required_roles=[], required_equipment=[], weather_gated=false, requires_power_cert=false)** — creates a `planning` Function (Ungerboeck Functions insert; function types and required inventory items). Errors: `OVERLAP_WITH_SPACE_BOOKING` (Priava conflict check: "attempting to place a confirmed booking over another confirmed booking").
- **set_function_status(function_id, status)** — `planning→ready|canceled` (Ungerboeck function statuses). Refused if required roles/equipment unassigned when moving to `ready`.
- **assign_contractor(function_id, booking_id) / assign_equipment(function_id, booking_id)** — links confirmed bookings to a function; validates role/equipment matches `required_roles`/`required_equipment`.
- **advance_day()** — advances `day` by 1 and processes, in order: contractor confirmations/declines/no-shows (reliability roll), equipment deliveries (day before event) and repairs, weather update (hidden), scheduled function execution when staffed (marquee/outdoor rig weather checks with damage roll), invoice accruals (contractor time, rental days), bar-revenue accrual at the screening function, budget check. Returns a DayReport with arrivals, no-shows, weather, incidents, and tasks that became ready. (Pattern: GlowDesk `advance_day`.)
- **run_av_test(task_id)** — executes a commissioning task if: owning function is `ready`/running, required equipment `delivered`, required contractor role `on_site`, `requires_power_cert` satisfied, and (for rig tasks) weather safe. Resolves the hidden `condition` into pass/fail with symptoms. Critical tasks failed → incident_count + 1 if left unfailed? No — failed tasks can be retried after fixes (e.g., replace lamp, sub a flatscreen, reboot casting); running the event with an unfixed critical task → incident at screening. Errors: `EQUIPMENT_NOT_ON_SITE`, `TECH_NOT_ON_SITE`, `POWER_NOT_CERTIFIED`, `WEATHER_UNSAFE`, `ALREADY_PASSED`.
- **verify_power_system(power_system_id)** — requires an `spr_qualified` electrician `on_site` and `installed=true`; runs BS 7909 checks (RCD/earth tests, load vs capacity); if load > capacity → error `LOAD_EXCEEDS_CAPACITY` with delta; on success issues `certificate_ref`, sets `certified=true`. (BS 7909: completion certificate + list of test results; SPR.)
- **inspect_rig(task_id)** — non-destructive read on outdoor rig state: reports wind at site, ballast/anchor check (MUTA ground-pull/ballast), condition hints for marquee/outdoor screen. Read-only.
- **inspect_weather(day=None)** — returns 3-day visible forecast band for `day`..`day+2` (exact wind/rain hidden). Read-only.
- **view_invoices() / record_payment(invoice_id, method)** — invoice list; pay open invoices.
- **record_hypothesis(text)** — free-text notes; never interpreted.
- **submit_results()** — evaluates at day ≥ 31 (after teardown): win requires all critical tasks passed, power certified for both spaces, marquee & outdoor screen rigged and derigged without damage, incident_count == 0, cumulative_profit ≥ €2,500, event status `closed`. Returns scorecard.

# 5. State & Rules

**Event lifecycle** (Tripleseat): `prospect → tentative → definite → closed`; `lost` if not `definite` by Day 26. Bookings can be *requested* at `tentative`, but only *confirmed* at `definite`. `closed` after teardown.

**Space double-booking conflicts** (Priava): two Functions overlapping in the same `space_id` are rejected at `create_function` (unless one is `cancelled`), mirroring Priava's "blocking issue… attempting to place a confirmed booking over another confirmed booking".

**Function statuses** (Ungerboeck): `planning → ready → completed`; `ready` requires every `required_role` to have a confirmed ContractorBooking and every `required_equipment` to have a confirmed EquipmentBooking; `ready` can be `canceled`.

**Crew availability & invitations** (Rentman): a contractor is unavailable for a requested window if they already have a confirmed booking with overlapping times, if outside `working_hours`, or (hidden) on a weekly rest day. `requested` bookings are invitations; `advance_day` resolves them to `confirmed`/`declined` by hidden `response_time_hours`, and `no_show` fires on a reliability roll for confirmed bookings at arrival time.

**Equipment plan periods & shortages** (Rentman): an item is unavailable across its whole plan period; planning more units than `stock` sets `has_missings` and the booking cannot be `confirmed` unless sub-rented (`SubRental`, 1.4×). Delivery occurs the day before the event for all confirmed rentals; returns on Day 31. Items `in_repair` are unavailable.

**Power & BS 7909**: every powered space needs `power_system` `designed` (electrician booked) → `installed` (function `power_install` run) → `tested` → `certified` (completion certificate from an `spr_qualified` electrician). `load_kw` (sum of confirmed equipment `power_draw_kw` in that space) must be ≤ `capacity_kw`; beer garden mains 16A (3.7 kW) cannot carry outdoor screen (2.8 kW) + PA (1.2 kW) → the agent must hire a 32A distro or a 6 kVA generator (both require the electrician to install/certify). AV tests and the screening are blocked until `certified` (BBC/BS 7909: "All temporary electrical systems must be erected in safe manner and tested… appoint someone… the Senior Person Responsible (SPR)").

**Weather & MUTA**: marquee rig allowed when forecast wind ≤ 25 mph and rain < 5 mm; outdoor screen rig ≤ 20 mph. Rigging above limits → `WEATHER_UNSAFE`; installing anyway is impossible (gated). If installed and wind exceeds the structure's rating (marquee 38 mph, outdoor screen 30 mph) during `advance_day`, a damage incident occurs (cost + `incident_count`). Rain reduces effective wind capacity (MUTA: "Rain can dramatically reduce the wind loading capability of a marquee"). Teardown also weather-gated.

**GAA+ commissioning**: `t_gaa_plus_test` requires the big screen `delivered`, a `gaa_plus` match pass item booked (GAA+ is subscription streaming — GAAGO Media), the casting kit, an AV tech on site, power cert, and a bandwidth check ≥ 15 Mbps at test time; bandwidth is (hidden) reduced on match-day morning by concurrent devices, so early testing matters. Failure symptoms mimic real GAA+ reports (buffering, cast drops) and are fixed by rebooting casting, upgrading network (hiring a 4G backup router item), or retesting later.

**Budget & cash**: total confirmed bookings must stay ≤ budget allocation (e.g., €6,000 of the €7,500 event budget). Deposits (marquee/outdoor screen 50%) paid at confirmation, forfeited on late cancellation (14-day rule for structures). Contractor time billed at end of each function; rentals billed per plan-period day. Revenue accrues at the `screening` function as `expected_attendance × spend_per_head × quality_factor` where quality_factor depends on number of critical tests passed and absence of incidents.

**Temporal**: horizon Day 0–32; event Day 30 (Saturday, surcharge ×1.25 on all contractor rates); setup window Day 30 08:00–14:00; kickoff 15:00; teardown Day 30 19:00–22:00 and Day 31 (marquee/outdoor de-rig + equipment returns). `submit_results` valid from Day 31.

# 6. Reference Data

Ship these tables pre-seeded (10–20 realistic entries each).

**Spaces** (3): `function_room` (capacity 80, indoor, 32A), `beer_garden` (capacity 60, outdoor, 16A), `foyer` (capacity 20, indoor, 16A).

**Contractors** (7) — services, rates (€/hr), certs, hidden lead time/reliability:
| id | name | category | rate | certs | lead (hidden) | reliability (hidden) |
|---|---|---|---|---|---|---|
| con_emerald_av | Emerald AV Solutions | av_tech | 85 | pl, pat, spr | 3d | high |
| con_bigscreen | BigScreen Hire Ltd | av_tech | 120 | pl, pat | 3d | high |
| con_kk_rigging | Kilkenny Rigging Co. | rigging | 150 | pl, wah, mewp | 5d | high |
| con_paddy_power | Paddy Power & Light | electrician | 95 | pl, pat, spr | 4d | high |
| con_westmeath_marquee | Westmeath Marquee Hire | marquee | 400/day | pl | 7d | medium |
| con_budget_tech | Budget Tech Bros | av_tech | 45 | pl | 1d | low |
| con_donal_sound | Donal's Sound Systems | sound | 80 | pl, pat | 2d | medium |

**Equipment items** (12):
| id | name | cat | stock | €/day | kW | hidden condition |
|---|---|---|---|---|---|---|
| eq_projector_4k | 4K laser projector | projector | 1 | 180 | 0.8 | lamp_hours 4200 → flicker |
| eq_screen_24 | 2.4 m projector screen | projector | 1 | 45 | 0 | ok |
| eq_flatscreen_55 | 55" flatscreen | flatscreen | 3 | 40 | 0.15 | unit #2 dead pixel, HDMI2 dead |
| eq_pa_sound | PA + mixer (2×15") | sound | 1 | 150 | 1.2 | channel 3 dropout |
| eq_big_screen | 3×2 m LED big screen | big_screen | 1 | 350 | 3.5 | needs 32A; cast ok |
| eq_outdoor_screen | 2×1.5 m outdoor LED + stand | outdoor_screen | 1 | 220 | 2.8 | wind rating 30 mph; IP54 |
| eq_marquee_6x4 | 6×4 m marquee | marquee | 1 | 300 | 0 | wind rating 38 mph; ballast_ok |
| eq_distro_32a | 32A distro + RCD board | power | 1 | 60 | 0 | ok |
| eq_cable_kit | 16A cable/extension kit | power | 4 | 15 | 0 | ok |
| eq_generator_6kva | 6 kVA generator | power | 1 | 180 | 0 | ok |
| eq_casting_kit | Chromecast/Apple TV kit | network | 1 | 10 | 0 | ok |
| eq_gaa_plus_pass | GAA+ match-day pass + venue login | pass | 1 | 25 | 0 | subscription must be activated |

**Functions / checklist tasks** (12) — the seeded commissioning checklist (each links to required roles/equipment):
`t_power_install`, `t_power_cert`, `t_proj_test` (projector test), `t_flat_test` (flatscreen test ×3 units), `t_sound_test`, `t_gaa_plus_test`, `t_marquee_rig`, `t_outdoor_rig`, `t_sound_check`, `t_screening`, `t_teardown`. Critical: `t_power_cert`, `t_gaa_plus_test`, `t_screening` readiness; required: all others.

**Weather seeds** (hidden exacts, 3-day visible bands): Days 26–27 calm/dry; Day 28 breezy/light_rain; Day 29 windy/dry (marquee install risk); Day 30 morning breezy/dry, clearing by kickoff; Day 31 calm/dry (de-rig safe). Values re-rolled per episode with the banded structure fixed so probing `inspect_weather` is informative but exact wind is hidden.

# 7. Response Examples

**Event object** (Tripleseat Events API fields; statuses/`setup_time`/`teardown_time` verbatim from the Tripleseat Events endpoint documentation):
```json
{
  "id": 500123,
  "name": "All-Ireland Final Match Day",
  "event_date": "07/27/2026",
  "event_date_iso8601": "2026-07-27",
  "status": "DEFINITE",
  "event_start": "07/27/2026 03:00 PM",
  "event_end": "07/27/2026 07:00 PM",
  "event_start_iso8601": "2026-07-27T15:00:00+01:00",
  "event_end_iso8601": "2026-07-27T19:00:00+01:00",
  "setup_time": 60,
  "teardown_time": 60,
  "event_style": "Sports Screening",
  "guest_count": 95,
  "location_id": 901,
  "account_id": 702
}
```

**Priava Get Event response** (verbatim from Priava `POST /v2/event/getByNumber` docs — shows Event + Venue Booking structure with `BookingStatus`, `IsSetUp`, `IsSetDown`):
```json
{
  "success": true,
  "result": [
    {
      "EventNumber": "1234",
      "EventStartDate": "15/11/2018 12:00",
      "EventEndDate": "15/11/2018 16:00",
      "EventPax": 10,
      "EventType": { "Id": 7, "Name": "Meeting" },
      "EventStatus": { "Id": 3, "Name": "Confirmed" },
      "Venue": [
        {
          "BookingId": 5678,
          "BookingType": { "Id": 6, "Name": "Meeting Room" },
          "StartDate": "15/11/2018 12:00",
          "EndDate": "15/11/2018 16:00",
          "BookingStatus": { "Id": 7, "Name": "Confirmed" },
          "VenueId": 123,
          "VenueName": "Boardroom",
          "IsSetUp": false,
          "IsSetDown": false
        }
      ]
    }
  ]
}
```

**EquipmentBooking** (Rentman `ProjectEquipment` shape, verbatim field set adapted: `planperiod_start/end`, `quantity`, `has_missings`, `warehouse_reservations`, `subrent_reservations`):
```json
{
  "id": 12345,
  "displayname": "Projector Package",
  "equipment": "EQ-1001",
  "quantity": "1",
  "quantity_total": 1,
  "equipment_group": "AV",
  "unit_price": 180.0,
  "name": "4K laser projector",
  "planperiod_start": "2026-07-26T08:00:00Z",
  "planperiod_end": "2026-07-28T18:00:00Z",
  "has_missings": false,
  "warehouse_reservations": 1,
  "subrent_reservations": 0,
  "serial_number_ids": "1001"
}
```

**Contractor quote** (custom, Rentman invitation/rate style — notice warnings expose the hidden lead-time mechanic):
```json
{
  "quote_ref": "QT-1042",
  "contractor_id": "con_kk_rigging",
  "contractor_name": "Kilkenny Rigging Co.",
  "role": "rigger",
  "function_id": "fn_marquee_rig",
  "start": "2026-07-26T08:00:00Z",
  "end": "2026-07-26T16:00:00Z",
  "hours": 8,
  "rate": 150.0,
  "total": 1200.0,
  "lead_time_ok": false,
  "notice_warning": "Requested with 4 days notice; Kilkenny Rigging requires 5 days. A 50% premium applies (total 1800.0) or the request will be declined.",
  "booking_status": "requested"
}
```

**run_av_test result** (commissioning output; symptom reveals hidden condition):
```json
{
  "task_id": "t_gaa_plus_test",
  "name": "GAA+ app test on big screen",
  "function_id": "fn_av_test",
  "result": {
    "verdict": "FAILED",
    "symptoms": [
      "GAA+ signed in on venue account (pass active)",
      "Stream plays for ~40s then buffers; casting drops to home screen twice",
      "Bandwidth measured 9 Mbps at test time (threshold 15 Mbps)"
    ],
    "likely_fix": "Retest later in the day or add network capacity (4G backup router item)",
    "incident_risk": "CRITICAL if unfixed by kickoff"
  },
  "power_cert": { "power_system_id": "ps_function_room", "certified": true, "certificate_ref": "BS7909-2024-1142" }
}
```

**Power certification** (BS 7909 completion certificate issuance):
```json
{
  "power_system_id": "ps_beer_garden",
  "space_id": "beer_garden",
  "installed": true,
  "load_kw": 4.0,
  "capacity_kw": 3.7,
  "load_ok": false,
  "error": "LOAD_EXCEEDS_CAPACITY",
  "delta_kw": 0.3,
  "advice": "Connected load 4.0 kW exceeds 16A supply (3.7 kW). Hire the 32A distro or 6 kVA generator and re-install before certification."
}
```
On success: `{ "certified": true, "certificate_ref": "BS7909-2024-1142", "spr": "M. Power, Paddy Power & Light (spr_qualified)", "tests": ["RCD trip ≤ 40ms", "earth loop OK", "no visible damage"] }` (BS 7909: completion certificate with list of test results, issued by the SPR).

**DayReport** (from `advance_day`, condensed):
```json
{
  "day": 28,
  "events": [
    { "type": "contractor_response", "booking_id": "cb_003", "status": "declined", "note": "Westmeath Marquee Hire: booked out that weekend." },
    { "type": "delivery", "booking_id": "eb_004", "item": "eq_big_screen", "status": "delivered", "serial_numbers": ["LED-8821"] },
    { "type": "weather", "day": 29, "forecast_band": "windy / dry", "gates": { "marquee_rig": false, "outdoor_screen_rig": false } },
    { "type": "no_show", "booking_id": "cb_007", "contractor": "Budget Tech Bros", "status": "no_show" },
    { "type": "invoice", "invoice_id": "inv_019", "kind": "deposit", "amount": 150.0, "status": "paid" }
  ],
  "budget_remaining": 2450.0,
  "incident_count": 0
}
```