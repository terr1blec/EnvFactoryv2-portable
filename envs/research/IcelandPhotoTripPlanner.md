# Iceland Photo Trip Planner — "Aurora & Puffins" Workspace

## 1. Direction
A trip-planning workspace that lets a photographer research **when and where** to shoot in Iceland — volcanic landscapes, late-summer aurora, and seabird colonies — and **whether those windows fit** a busy work/family calendar. It faithfully reproduces five real public APIs (sunrise-sunset.org v2, NOAA SWPC, Icelandic Met Office, Vegagerðin, Google Calendar) plus authoritative seasonal reference data, and adds workspace-level computation (free-window finding and suitability scoring) on top.

## 2. Overview
The workspace answers three questions: *Is the light right?* (sun events, golden/blue hour, darkness for aurora, moon phase — from sunrise-sunset.org v2), *Is the wildlife/aurora in season?* (seabird breeding windows and NOAA Kp/OVATION aurora data), and *Can I actually go?* (IMO weather forecasts, Vegagerðin road conditions, and free time blocks computed from Google Calendar events). Core resources: **PhotoSite** reference locations, **SunTimes**, **AuroraForecast**, **WeatherForecast**, **RoadCondition**, **CalendarEvent**, and the plan state (**TripWindow** + **ItineraryEntry**). All numeric data comes from the source APIs verbatim; only free-window computation and the suitability score are workspace-level rules built on those data.

## 3. Entities

### PhotoSite (reference data, seeded)
Iceland photography locations used as the discovery spine. Fields:
| name | type | constraints | default | description |
|---|---|---|---|---|
| id | string | slug, unique | — | e.g. `kirkjufell`, `latrabjarg` |
| name | string | — | — | Display name |
| region | string | enum | — | Capital Area, Reykjanes, South Coast, Snæfellsnes, Westfjords, East Iceland, North Iceland, Highlands |
| lat / lng | float | lat −90..90, lng −180..180 | — | Coordinates (public sources; see Reference Data) |
| tags | list[str] | subset of {volcanic, black_sand_beach, waterfall, glacier_lagoon, basalt_cliffs, seabird_colony, mountain, geothermal, aurora_view, road_accessible, f_road} | — | Photography subject tags |
| imo_station_id | int? | nullable | null | Nearest IMO weather station id (e.g. 1 = Reykjavík, per Iceweather docs) |
| seabird_colony | bool | — | false | Is a documented seabird colony (Guide to Iceland) |
| best_season | string | — | — | Human-readable season text |
| notes | string | — | — | Site notes from travel guides |

### SunTimes (computed via sunrise-sunset.org v2)
Per site per date. Mirrors the v2 response: `date`, `tzid`, `utc_offset`, `lat`, `lng`, `sunrise`, `sunset`, `solar_noon`, `day_length` (seconds), `sun_status` (`normal|midnight_sun|polar_night`), `civil_twilight_begin/end`, `nautical_twilight_begin/end`, `astronomical_twilight_begin/end`, `dawn`, `dusk`, `first_light`, `last_light`, `golden_hour.morning/evening.{begin,end}`, `blue_hour.morning/evening.{begin,end}`, `solar_position.{sunrise_azimuth, sunset_azimuth, solar_noon_azimuth, solar_noon_altitude}`, `moonrise`, `moonset`, `moon_phase`, `moon_illumination`. Events are individually nullable; `day_length` is `86400` under `midnight_sun`, `0` under `polar_night`, null on transition days (source: https://sunrise-sunset.org/api).

### AuroraForecast (computed via NOAA SWPC)
`generated` (ISO), `kp_series: [{time_tag, kp, observed: observed|estimated|predicted, noaa_scale: "G1"|...|null}]` (verbatim from `noaa-planetary-k-index-forecast.json`), `site_probability` (OVATION grid value at site lat/lng, %), `darkness_hours` (computed: astronomical twilight end → next astronomical twilight begin).

### WeatherForecast (computed via Icelandic Met Office xmlweather JSON)
`station_id`, `station_name`, `published`, `entries: [{time, T, W, N, P, RH, FX, FG, D, V, R, TD, SED, SND}]` — field codes per Iceweather: T air temp °C, W weather description, N cloud cover %, P pressure hPa, RH humidity %, FX top wind m/s, FG gust m/s, D wind direction, V visibility km, R precipitation mm/h, TD dewpoint °C, SED snow description, SND snow depth (source: https://github.com/mideind/Iceweather).

### RoadCondition (via Vegagerðin gagnaveita)
Segment form (from `faerd2017_1`): `id_butur` (IdButur), `short_name` (StuttNafnButs), `full_name` (FulltNafnButs), `surface` (AstandYfirbord), `additional` (AstandVidbotaruppl), `description_en` (AstandLysingEn), `works` (FrkvAudkenni), `axle_limit` (AsthungiAudkenni), `plow_rule` (Snjomokstursregla), `recorded_at` (DagsSkrad), `generated_at` (DagsKeyrtUt). Point form (from `faerdpunktar2017_1`): `id_punktur`, `lat` (Breidd), `lng` (Lengd), `condition` (Astand), `description_en` (LysingEn), `note_en` (AthsEn), `valid_until` (GildirTil) (source: https://www.vegagerdin.is/vegagerdin/gagnasafn/faerd-gagnasnid).

### CalendarEvent (via Google Calendar events.list)
`id`, `summary`, `description`, `location`, `start` (RFC3339 datetime or date for all-day), `end`, `all_day` (bool), `transparency` (`opaque|transparent`), `status` (`confirmed|tentative|cancelled`), `event_type` (`default|focusTime|outOfOffice|workingLocation|birthday|fromGmail`), `i_cal_uid`, `html_link` (source: https://developers.google.com/workspace/calendar/api/v3/reference/events/list).

### TripWindow (plan state, workspace)
`id`, `title`, `start_date`, `end_date`, `status` (`draft|evaluated|planned`), `score`, `score_components`, `conflicts: [CalendarEvent]`, `site_ids`, `notes`, `created_at`.

### ItineraryEntry (plan state, workspace)
`id`, `window_id`, `site_id`, `purpose` (`aurora|golden_hour|seabirds|volcanic`), `start_time`, `end_time` (ISO with offset), `sun_event` (e.g. `golden_hour_evening`, `astronomical_twilight_begin`), `notes`.

## 4. Tools
18 tools. Parameters use source-API names where they exist.

**Discover inputs / identifiers**
1. `list_photo_sites(region?, tag?, seabird_colony?)` — list seeded PhotoSites, filter by region/tag. Returns PhotoSite[].
2. `get_photo_site(site_id)` — full PhotoSite detail.
3. `list_imo_stations(active=true, station_type="sj")` — IMO automatic weather stations (https://api.vedur.is/weather/stations?active=true&station_type=sj; the Windy-announced public API). Returns station ids/names/coordinates to bind sites to forecasts.
4. `search_road_route(query)` — fetches `gagnaveita.vegagerdin.is/api/faerd2017_1`, filters by `StuttNafnButs`/`FulltNafnButs`; discovers `IdButur` for a route (e.g. "Þingv." → 904180010).
5. `list_calendar_events(calendar_id="primary", time_min, time_max, single_events=true, event_types?, q?, order_by="startTime", max_results=250)` — Google Calendar `events.list` (GET `https://www.googleapis.com/calendar/v3/calendars/{calendarId}/events`). Returns `items[]` mapped to CalendarEvent, plus `nextPageToken`.

**Timing research**
6. `get_sun_times(lat, lng, date?, date_start?, date_end?, tz?, time_format="iso8601")` — sunrise-sunset.org v2 (GET `https://api.sunrise-sunset.org/v2`). Supports 366-day ranges; returns SunTimes (single) or `{tzid, lat, lng, days: [...]}`. Errors: `invalid_lat`, `invalid_lng`, `invalid_tz`, `invalid_date`, HTTP 429 (source: https://sunrise-sunset.org/api).
7. `get_aurora_forecast(site_id, lat, lng)` — NOAA SWPC: parses `https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json` (3-day, 3-hourly Kp) and samples `https://services.swpc.noaa.gov/json/ovation_aurora_latest.json` (360×181 grid of aurora probability %, updated ~5 min) at the site's lat/lng. Returns AuroraForecast.
8. `get_seabird_calendar(species?, site_id?)` — returns the seeded species-season table (see Reference Data).

**Logistics**
9. `get_weather_forecast(station_id, lang="en")` — IMO xmlweather JSON: `https://xmlweather.vedur.is/?op_w=json&type=forec&lang=en&view=alp&ids={station_id}` (documented in https://github.com/mideind/Iceweather). Returns WeatherForecast.
10. `get_weather_observations(station_id, lang="en")` — IMO xmlweather JSON with `type=obs` (same field codes; example record verbatim in §7). Used for go/no-go verification before a planned session.
11. `get_road_conditions(scope="segment"|"point", route_query?)` — Vegagerðin: `https://gagnaveita.vegagerdin.is/api/faerd2017_1` (segments) or `https://gagnaveita.vegagerdin.is/api/faerdpunktar2017_1` (points). Returns RoadCondition[].

**Advance core state**
12. `find_free_windows(start_date, end_date, min_duration_hours, calendar_id="primary")` — fetches calendar events, computes contiguous free blocks (see Rules), returns `{start_date, end_date, min_duration_hours, windows: [{start, end, duration_hours}]}`.
13. `evaluate_window(start_date, end_date, site_ids[], priorities={aurora, seabirds, golden_hour, volcanic}, calendar_id="primary")` — the core scoring tool: pulls SunTimes (date range) per site, moon data, seabird season fit, calendar conflicts, and (when within forecast horizon) IMO cloud cover + SWPC Kp/OVATION; returns a 0–100 score with a component breakdown (§6, §7 example).
14. `save_plan(title, start_date, end_date, site_ids[], notes?)` — persists a TripWindow (`status=planned`) from an evaluated window.
15. `add_itinerary_entry(window_id, site_id, purpose, start_time, end_time, sun_event?)` — adds a photo session to a window.
16. `list_plan()` — returns TripWindows with their ItineraryEntries.
17. `remove_itinerary_entry(entry_id)` — recovery path for a mistaken session.
18. `clear_plan()` — recovery path; removes all windows/entries.

**Excluded as redundant/peripheral** (source operations deliberately not surfaced): Google Calendar insert/update/delete/patch (workspace is read-only with respect to the user's calendar — calendars are a constraint, not a write target), `calendarList.list` (always uses `primary`), sunrise-sunset.org v1 `/json` (superseded), SWPC image/PNG and text products, IMO forecast *text* products (`forecast_text` types 2/3/27/…), Vegagerðin WFS geometry downloads (`gis:faerdferlar2017_1`) and camera feeds, and the 45-day SWPC outlook (Kp 3-day + OVATION suffice for the use cases).

## 5. State & Rules

**TripWindow lifecycle**: `draft` → (evaluate_window) → `evaluated` (score + components recorded) → (save_plan) → `planned` (locked into the workspace plan; can still receive itinerary entries). `clear_plan` resets to empty; removing the last entry does not change window status.

**Calendar blocking rule** (Google Calendar semantics): an event blocks time iff `status != cancelled` and `transparency == opaque` (transparent events — e.g. free/available — do not block). All-day events block the entire calendar day. `focusTime`, `outOfOffice`, `workingLocation`, `default` are treated as opaque; `birthday` is treated as transparent (it does not consume planning time) (source: eventsResource transparency/status/eventTypes semantics, https://developers.google.com/workspace/calendar/api/v3/reference/events/list).

**Free-window rule** (workspace): a contiguous block qualifies for `find_free_windows` iff its duration ≥ `min_duration_hours` and it contains no opaque events. Blocks are reported in the calendar's timezone; weekends are included unless the caller restricts the range.

**evaluate_window scoring** (workspace rule, all inputs from real sources):
- `aurora` (0–100): darkness quality on the darkest night in range from SunTimes — `night_hours = astronomical_twilight_end − next astronomical_twilight_begin`; 0 if `midnight_sun` or night < 1 h; boosted by low `moon_illumination` (<30 % ideal); if the window overlaps the Kp forecast horizon, replace the seasonal baseline with the SWPC max expected Kp (`kp≥4` → strong, `G1+` scale labels from `noaa_scale`); if OVATION site probability is available use it directly.
- `seabirds` (0–100): for sites with `seabird_colony`, share of the species' breeding window covered by the trip dates; peaks within `peak_start..peak_end` score 100; outside `arrival_start..departure_end` scores 0. Puffin season: **15 April – 20 August**, peak May–mid-August (sources: https://www.facebook.com/inspiredbyiceland/... "puffin season runs from 15 April to 20 August"; https://guidetoiceland.is/travel-info/where-to-find-puffins-in-iceland). Grímsey colony departs earlier (~mid-August).
- `golden_hour` (0–100): total golden-hour minutes across the window (from SunTimes; golden hour = sun between −4° and +6°, https://sunrise-sunset.org/api), normalized against the seasonal maximum; rewards late-August/September when days shorten but golden hour lengthens and evening light aligns with aurora nights.
- `weather` (0–100): mean IMO cloud cover `N` across forecast entries for the window's sites when the window is within the forecast horizon; `unknown` outside the horizon → neutral 50 (forecast horizon noted in the breakdown).
- `calendar` (0–100): 100 minus penalty per opaque CalendarEvent overlapping the window (each conflict −25, capped at 0).
Final score = weighted mean of components with `priorities` weights (defaults 0.3 aurora, 0.2 seabirds, 0.25 golden_hour, 0.15 weather, 0.1 calendar). Every component and the raw inputs are returned in the response so the score is auditable.

**Temporal rules from sources**:
- Sun times for a fixed date are immutable and cacheable (`Cache-Control: immutable`), https://sunrise-sunset.org/api.
- Road-condition data is refreshed by Vegagerðin staff **0700–2200 daily (1 Oct – 30 Apr) and 0800–1600 (1 May – 30 Sep)**; `DagsKeyrtUt` should never be more than ~10 min old; treat stale `DagsSkrad` as low-confidence (source: https://umferdin.is/en/definitions and https://www.vegagerdin.is/vegagerdin/gagnasafn/faerd-gagnasnid).
- Surface severity order for trip blocking: `LOKAD` (closed) and `OFAERT_VEDUR` (impassable due to weather) block travel; `THUNGFAERT`, `HALKA`, `HALKUBLETTIR`, `SNJOTHEKJA`, `KRAP` require caution; `GREIDFAERT` is passable; `EKKI_I_THJONUSTU`/`OTHEKKT` are non-committal (values from https://www.vegagerdin.is/vegagerdin/gagnasafn/faerd-gagnasnid).
- Mountain (F-)roads are seasonal; closed in winter and open only after spring thaw (Highlands Map; https://www.vegagerdin.is/en/travel-info/mountain-roads). Sites tagged `f_road` (e.g. Landmannalaugar) get a weather/season gate in `evaluate_window`.
- Aurora: present year-round but only visible when the sky is astronomically dark; in Iceland that returns in **late August** — the exact date per site comes from `astronomical_twilight_begin/end` nullability in SunTimes (source: https://sunrise-sunset.org/api polar-day semantics + aurora season guidance on https://guidetoiceland.is/travel-iceland/drive/northern-lights).

## 6. Reference Data

**PhotoSites** (12 entries; coordinates are the widely published public values for these landmarks):
| id | name | region | lat | lng | tags | colony |
|---|---|---|---|---|---|---|
| grotta | Grótta lighthouse, Seltjarnarnes | Capital Area | 64.1644 | -22.0213 | aurora_view, geothermal | no |
| lundey | Lundey island, Faxaflói | Capital Area | 64.1818 | -21.9198 | seabird_colony | yes (boat) |
| thingvellir | Þingvellir | South Coast | 64.2555 | -21.1302 | volcanic, aurora_view | no |
| gullfoss | Gullfoss | South Coast | 64.3275 | -20.1198 | waterfall, volcanic | no |
| skogafoss | Skógafoss | South Coast | 63.5320 | -19.5113 | waterfall | no |
| seljalandsfoss | Seljalandsfoss | South Coast | 63.6155 | -19.9893 | waterfall | no |
| reynisfjara | Reynisfjara black beach | South Coast | 63.4078 | -19.0450 | black_sand_beach, basalt_cliffs | no |
| dyrholaey | Dyrhólaey | South Coast | 63.3999 | -19.1267 | basalt_cliffs, seabird_colony | yes |
| jokulsarlon | Jökulsárlón & Diamond Beach | South Coast | 64.0784 | -16.2306 | glacier_lagoon, aurora_view | no |
| vestrahorn | Vestrahorn/Stokksnes | East Iceland | 64.2847 | -15.0289 | mountain, black_sand_beach | no |
| hafnarholmi | Hafnarhólmi, Borgarfjörður eystri | East Iceland | 65.5403 | -13.8102 | seabird_colony | yes |
| latrabjarg | Látrabjarg cliffs | Westfjords | 65.5020 | -24.5314 | seabird_colony, basalt_cliffs | yes |
| heimaey | Vestmannaeyjar (Heimaey) | South Coast | 63.4381 | -20.2670 | seabird_colony, volcanic | yes (world's largest colony) |
| kirkjufell | Kirkjufell | Snæfellsnes | 64.9253 | -23.3101 | mountain, aurora_view | no |
| landmannalaugar | Landmannalaugar | Highlands | 63.9892 | -19.0625 | volcanic, geothermal, f_road | no |
| fagradalsfjall | Fagradalsfjall lava field | Reykjanes | 63.9034 | -22.2711 | volcanic | no |
(Colony facts and puffin timing: https://guidetoiceland.is/travel-info/where-to-find-puffins-in-iceland; coordinates as published on that site's linked location pages / OpenStreetMap.)

**Seabird breeding calendar** (species-level windows; puffin dates documented precisely, others documented as summer breeders):
| species | arrival_start | departure_end | peak_start | peak_end | best_time_of_day | source |
|---|---|---|---|---|---|---|
| Atlantic Puffin | 04-15 | 08-20 | 05-01 | 08-15 | early morning / evening | inspiredbyiceland; Guide to Iceland |
| Razorbill | 05-01 | 08-20 | 06-01 | 07-31 | morning / evening | Guide to Iceland (Látrabjarg: ~40% of world razorbills) |
| Common Guillemot | 05-01 | 08-20 | 06-01 | 07-31 | morning / evening | Guide to Iceland |
| Northern Gannet | 05-01 | 09-01 | 06-01 | 08-15 | morning / evening | Guide to Iceland |
| Kittiwake | 05-01 | 08-31 | 06-01 | 08-01 | morning / evening | Guide to Iceland |
| Arctic Tern | 05-15 | 08-31 | 06-15 | 08-10 | all day (defends nests) | Guide to Iceland |

**Road surface enum** (AstandYfirbord, verbatim from https://www.vegagerdin.is/vegagerdin/gagnasafn/faerd-gagnasnid): `EKKI_I_THJONUSTU`, `FAERT_FJALLABILUM`, `FLUGHALT`, `GREIDFAERT`, `HALKA`, `HALKUBLETTIR`, `KRAP`, `LOKAD`, `OFAERT_ANNAD`, `OFAERT_VEDUR`, `OTHEKKT`, `SNJOTHEKJA`, `THAEFINGUR`, `THUNGFAERT`. Additional conditions (`AstandVidbotaruppl`): `ALLUR_AKSTUR_BANN`, `ELJAGANGUR`, `FAERT_FJALLABILUM`, `MOKSTUR`, `OSLETTUR_VEGUR`, `OTHEKKT`, `OVEDUR`, `SANDBYLUR`, `SKAFRENNINGUR`, `SNJOKOMA`, `STEINKAST`, `STORHRID`, `THOKA`. Point conditions (`Astand`): `VEGAVINNA`, `ALLUR_AKSTUR_BANN`, `VATNASKEMMDIR`, `STEINKAST`, `OSLETTUR_VEGUR`, `ANNAD`. Snow-plow rules: `EKKI_MOKAD`, `2X`…`7X`, `VOR_HAUST`, `TILFALLANDI`, `FLUGMOKSTUR`. Axle limits: `2TONN`, `5TONN`, `7TONN`, `10TONN`.

**IMO stations**: seed `1 = Reykjavík` (documented in Iceweather README example `'id':'1','name':'Reykjavík'`); the full active list is fetched at runtime via `list_imo_stations` (`/weather/stations?active=true&station_type=sj`, https://api.vedur.is/weather/ — Windy community announcement).

## 7. Response Examples
Verbatim source responses the environment must reproduce, plus one workspace-computed example.

**sunrise-sunset.org v2** (verbatim from https://sunrise-sunset.org/api; `GET https://api.sunrise-sunset.org/v2?lat=36.7201600&lng=-4.4203400&date=2026-01-15`):
```json
{
  "date": "2026-01-15", "tzid": "Europe/Madrid", "utc_offset": "+01:00",
  "lat": 36.7202, "lng": -4.4203,
  "sunrise": "2026-01-15T08:27:43+01:00", "sunset": "2026-01-15T18:26:27+01:00",
  "solar_noon": "2026-01-15T13:27:05+01:00", "day_length": 35924, "sun_status": "normal",
  "civil_twilight_begin": "2026-01-15T08:01:01+01:00", "civil_twilight_end": "2026-01-15T18:53:09+01:00",
  "nautical_twilight_begin": "2026-01-15T07:29:13+01:00", "nautical_twilight_end": "2026-01-15T19:24:57+01:00",
  "astronomical_twilight_begin": "2026-01-15T06:58:10+01:00", "astronomical_twilight_end": "2026-01-15T19:56:00+01:00",
  "dawn": "2026-01-15T08:01:01+01:00", "dusk": "2026-01-15T18:53:09+01:00",
  "first_light": "2026-01-15T07:29:13+01:00", "last_light": "2026-01-15T19:24:57+01:00",
  "golden_hour": { "morning": { "begin": "2026-01-15T08:11:54+01:00", "end": "2026-01-15T09:08:17+01:00" },
                   "evening": { "begin": "2026-01-15T17:46:10+01:00", "end": "2026-01-15T18:42:33+01:00" } },
  "blue_hour": { "morning": { "begin": "2026-01-15T08:01:01+01:00", "end": "2026-01-15T08:11:54+01:00" },
                 "evening": { "begin": "2026-01-15T18:42:33+01:00", "end": "2026-01-15T18:53:09+01:00" } },
  "solar_position": { "sunrise_azimuth": 118.31, "sunset_azimuth": 241.82,
                      "solar_noon_azimuth": 180.09, "solar_noon_altitude": 32.06 },
  "moonrise": "2026-01-15T06:01:54+01:00", "moonset": "2026-01-15T15:14:23+01:00",
  "moon_phase": "Waning Crescent", "moon_illumination": 10.62
}
```

**NOAA SWPC Kp forecast** (verbatim from https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json — excerpt):
```json
[
  {"time_tag":"2026-08-18T00:00:00","kp":4.00,"observed":"observed","noaa_scale":null},
  {"time_tag":"2026-08-18T03:00:00","kp":5.00,"observed":"observed","noaa_scale":"G1"},
  {"time_tag":"2026-08-26T00:00:00","kp":1.67,"observed":"predicted","noaa_scale":null},
  {"time_tag":"2026-08-27T18:00:00","kp":4.00,"observed":"predicted","noaa_scale":null}
]
```

**OVATION aurora feed** (shape from https://services.swpc.noaa.gov/json/ovation_aurora_latest.json; 360×181 probability grid, updated ~every 5 min — see https://github.com/miaochengy-pngu/realtime-earth/blob/main/docs/DATA_SOURCES.md):
```json
{ "updated": "2026-08-25T16:53:00Z",
  "coordinates": [
    ["latitude", "longitude", "aurora_probability"],
    [65.5, -24.5, 12.4],
    [65.0, -22.0, 18.9]
  ] }
```

**IMO observation** (verbatim from Iceweather README, https://github.com/mideind/Iceweather):
```json
{'results': [{'D':'SSV','F':'3','FG':'7','FX':'4','N':'','P':'1001','R':'0.2','RH':'75','RTE':'','SED':'','SNC':'','SND':'','T':'9.3','TD':'5.1','V':'','W':'','err':'','id':'1','link':'http://www.vedur.is/vedur/athuganir/kort/hofudborgarsvaedid/#group=100&station=1','name':'Reykjavík','time':'2019-09-12 13:00:00','valid':'1'}]}
```

**Vegagerðin road segment** (field names/examples verbatim from https://www.vegagerdin.is/vegagerdin/gagnasafn/faerd-gagnasnid):
```json
{"IdButur":904180010,"DagsSkrad":"2019-02-18T12:10:59Z","StuttNafnButs":"Þingv.-Uxahryggir",
 "FulltNafnButs":"Kaldadalsvegur: Þingvellir - Uxahryggir","AstandYfirbord":"HALKUBLETTIR",
 "AstandVidbotaruppl":"ELJAGANGUR","AstandLysing":"Hálkublettir/éljagangur",
 "AstandLysingEn":"Spots of ice/snowshowers","Snjomokstursregla":"6X","DagsKeyrtUt":"2019-02-18T12:30:31Z"}
```

**Google Calendar events.list** (response envelope, verbatim from https://developers.google.com/workspace/calendar/api/v3/reference/events/list):
```json
{"kind":"calendar#events","etag":"...","summary":"string","timeZone":"string","accessRole":"string",
 "defaultReminders":[{"method":"popup","minutes":10}],"nextPageToken":"string","nextSyncToken":"string",
 "items":[{"id":"string","status":"confirmed","summary":"string","description":"string","location":"string",
   "iCalUID":"string","htmlLink":"string","transparency":"opaque",
   "start":{"dateTime":"2011-06-03T10:00:00-07:00"},"end":{"dateTime":"2011-06-03T11:00:00-07:00"},
   "eventType":"default"}]}
```

**evaluate_window output** (workspace-computed; all inputs sourced from the above):
```json
{
  "window_id": "w-20260822", "start_date": "2026-08-22", "end_date": "2026-08-27",
  "score": 71, "priorities": {"aurora": 0.3, "seabirds": 0.2, "golden_hour": 0.25, "weather": 0.15, "calendar": 0.1},
  "components": {"aurora": 78, "seabirds": 34, "golden_hour": 82, "weather": 55, "calendar": 100},
  "notes": ["Astronomical darkness returns ~Aug 23 at Grotta (night_hours=1.4h, moon_illumination=9%)",
            "Puffin season ends Aug 20 - Látrabjarg colony emptying",
            "SWPC predicts Kp=4 on Aug 27 (G1 possible)"],
  "conflicts": [], "per_site": {
    "grotta":  {"darkest_night": "2026-08-26", "night_hours": 1.6, "moon_illumination": 9.2,
                "ovation_probability": 18.9, "max_kp_3day": 4.0},
    "latrabjarg": {"puffin_window_share": 0.15, "road_surface": "GREIDFAERT"}}
}
```