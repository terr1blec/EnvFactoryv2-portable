## 1. Direction

**SkyWatch** — the regional weather service duty meteorologist's desk that issues numbered, citable hourly forecasts per shared park site code and serves station-observed hourly conditions and past-date readings as separate, non-interpolated results. It fills the "hourly forecast + observed history" gap in the TrailClub ecosystem: TrailGuide owns what a route is, TrailAccess owns drive time, ParkNotices owns closures, and nobody yet owns the forecast record or the observation record.

## 2. Overview

The operator is the duty meteorologist of a regional weather service covering the Blue Ridge foothills west of Asheville (the NWS Weather Forecast Office for this area is **GSP, Greenville–Spartanburg SC**; the local ASOS reporting station is **KAVL, Asheville Regional Airport**). Two connected workflows: (a) publish a numbered hourly forecast version for one site code and one local hour window (25 July 06:00–14:00 for `SLATE_ROCK` and `TURKEY_CREEK`), which the organizer cites and later re-reads after a revised version is published on Wednesday 22 July; (b) record station observations and answer two distinct reads — observed conditions for a dated local window and historical readings for named past Saturdays (11 and 18 July) — so the organizer can see how exposed the Slate Rock ridge gets by late morning.

**Source product/version:** U.S. National Weather Service public API (`api.weather.gov`, documented as **API version 1.0**, GeoJSON/OpenAPI 3.0). Endpoints relied on: `GET /points/{lat},{lon}`, `GET /gridpoints/{wfo}/{x},{y}`, `GET /gridpoints/{wfo}/{x},{y}/forecast/hourly`, `GET /stations/{stationId}`, `GET /stations/{stationId}/observations`, `GET /stations/{stationId}/observations/latest`. Documentation names: NWS "Weather.gov API" documentation and its OpenAPI specification; the "NWS API Web Service Documentation" wiki pages on `/points`, `/gridpoints` and `/stations`.

**Scope and exclusions (once):** forecast versions, their supersession/withdrawal, station observations, corrections, and the three read shapes. Explicitly excluded: NWS `/alerts` (watches, warnings, advisories) and any park/trail/road closure, gate or fee fact — the ecosystem assigns those to **ParkNotices**, and the supplied responsibility statement limits SkyWatch to the forecast and observation record. Also excluded: radar, climate products, marine products, and any club-facing decision (go/no-go is OutingDesk's).

**Documented vs. adaptation (summary):**

| Fact | Status |
|---|---|
| Hourly forecast shape, `validTimes`, `generatedAt`/`updateTime`, `units`, one-hour periods with `startTime`/`endTime` | Documented (NWS) |
| Forecast values in °F/mph when `units=us`; observation values always SI (°C, km/h, mm, Pa, m) | Documented (NWS) |
| No numeric thunder field in the *text* hourly forecast; thunder appears in `shortForecast` wording and in raw gridpoint `probabilityOfThunder` / `weather` | Documented (NWS); the local numeric thunder-risk field is an **adaptation** |
| Forecasts are updated in place at the source (`updateTime`); no version numbering | Documented; **numbered, immutable, citable versions are SkyWatch's local model** |
| Observations are ASOS/METAR reports at ~:51–:54 past the hour, not on the hour | Documented behaviour of station reports; **hour bucketing and an on-the-hour hourly series are SkyWatch adaptations** |
| Retention of long-past station observations is not clearly documented and community reports a short window (~7 days) | **Unknown**; SkyWatch must keep its own observation archive so the 11 and 18 July reads work on 20 July |
| Site codes `SLATE_ROCK`, `TURKEY_CREEK` are issued by TrailGuide, not by any weather product | Supplied ecosystem fact; SkyWatch holds only a forecast-location binding per code |

No wire contract, payload path, tool signature or response envelope was supplied for this member; all local JSON, argument names and defaults are Draft's choice.

## 3. Entities

**Site forecast binding** (local; one per shared site code). Fields: `site_code` (closed set carried from TrailGuide: `SLATE_ROCK`, `TURKEY_CREEK`), display name, `latitude`/`longitude` in decimal degrees (NWS documents support for at most four decimal places), `elevation_ft` and source `elevation_m`, time zone `America/New_York`, and the resolved forecast identity `wfo` + `grid_x` + `grid_y` plus the `observation_station_id`. SkyWatch never renames or redefines a site code; it only binds a code to a forecast location and an observation station. One observation station may serve both sites (KAVL), in which case the site distinguishes only the forecast grid/elevation, not the observations.

**Hourly forecast version** (local numbered record). Identity: site code + monotonically increasing version number per site, plus an opaque forecast reference the organizer cites. Fields: `issued_at` (the `generatedAt` instant), optional `grid_updated_at` (the source `updateTime`), `window_start_local`/`window_end_local` (America/New_York, whole hours, end exclusive), `units` (`us`: °F, mph, percent), `basis`/provenance code, issuing meteorologist, and an ordered array of **hourly periods**. Each period: `period_start`/`period_end` (local, one hour, end exclusive, matching NWS period semantics), `is_daytime` (bool), `temperature_f` (integer, as NWS hourly forecasts report whole degrees), `precipitation_chance_pct` (integer 0–100 **or null** — NWS `probabilityOfPrecipitation.value` is nullable), `thunder_risk_pct` (integer 0–100 or null; adaptation, see below), `wind_speed_mph` (integer ≥ 0; adaptation of the NWS text `windSpeed` range string "5 to 9 mph" and of raw gridpoint `windSpeed` in km/h), `wind_gust_mph` (integer, nullable), `wind_direction` (16-point compass string, e.g. `SW`), `condition_code` (local closed vocabulary, see Reference Data), `short_forecast` (the source wording, e.g. "Chance Showers And Thunderstorms"), optional `relative_humidity_pct` (0–100, nullable) and `dewpoint_f` (nullable). Version-level status: `current` | `superseded` | `withdrawn`, with `supersedes` / `superseded_by` links and a `withdrawal_reason` when withdrawn. Content is immutable once published.

**Observation report** (local append-only record of a station report). Fields: `station_id`, `observed_at` (exact report instant with offset; typically ~:54 past the hour), `local_hour` (derived floor-to-hour bucket in America/New_York), `temperature_f` (converted from the source `wmoUnit:degC`), `wind_speed_mph` and `wind_gust_mph` (converted from `wmoUnit:km_h-1`), `wind_direction_deg` (source `wmoUnit:degree_(angle)`, nullable), `text_description` (e.g. "Partly Cloudy"), `present_weather` (source `presentWeather` entries or empty array), `relative_humidity_pct` (nullable), `precipitation_last_hour_in` (converted from `wmoUnit:mm`, nullable), `cloud_layers` (list of `{amount, base_ft}`), and `raw_message` (the METAR text, optional). Any measured `value` may be null when the sensor reported nothing — a null is a recorded null, never a zero. Status: `active` | `superseded` (by a correction) with `correction_reason`, original always readable.

**Observation day read** — not stored; the shape of the answer for one site and one local window on one date: the ordered hourly rows actually covered, plus an explicit list of hours with no report and a reason code. No interpolation, no filling from the forecast.

**Station** (reference record): `station_id` (e.g. `KAVL`), name, elevation, time zone, and the reporting cadence caveat. Used to validate that an observation belongs to the station bound to the site.

## 4. Tools

Capabilities the workflow needs, with the documented source behaviour that grounds each. Local names, arguments, defaults and envelopes are Draft's.

- **Bind a shared site code to a forecast location** — records/updates the site forecast binding for a carried site code. Precondition: the code is one of the shared park site codes; SkyWatch does not mint codes. Idempotent per code; a re-binding must not silently change the site a published forecast version was issued for (that would orphan the organizer's citation), so a re-binding either requires no current version or is refused.
- **Publish a numbered hourly forecast version** — source basis: `GET /gridpoints/{wfo}/{x},{y}/forecast/hourly?units=us` (GeoJSON `Feature`; `properties.units`, `generatedAt`, `updateTime`, `validTimes`, `elevation`, `periods[]`). The operator supplies site code, local window, issue instant and the hourly periods; the desk freezes them as version *n* and returns the version reference plus the periods as stored. Effects: previous current version for that site becomes `superseded`, linked both ways. Refusals: window not whole local hours / not contiguous / not America/New_York; any hour already begun at `current_time`; window beyond the source horizon (the NWS hourly product's `validTimes` runs about **156 hours** ahead, so 25 July read on 20 July is inside coverage and a window a month out is not); a percent outside 0–100; a non-null value for a field the source could not supply; duplicate publish of an identical window from the same issue (idempotency or explicit new version, Draft's choice, but never two current versions).
- **Read one forecast version by reference** — returns the frozen periods with the same values regardless of later supersession, plus status and `superseded_by`. This is the read that makes the organizer's citation of version 1 survive the Wednesday revision.
- **List forecast versions for a site** — includes superseded and withdrawn, newest first, with window and status; needed to show that version 1 remains readable as superseded.
- **Read the current forecast for a site and local window** (handoff read) — resolves the site's single current version, returns the version reference, the hourly rows for the requested window, and an explicit coverage statement (covered hours vs. hours the version does not cover). Refuses with "no current forecast" when the head was withdrawn; it must never fall back to a superseded version. Source grounding: `validTimes` bounds what a product actually covers, and the NWS API returns a product, not a request-shaped answer.
- **Withdraw a forecast version** — for a mistakenly issued version (wrong site, wrong window, wrong day). Withdrawing the current version leaves the site with no current forecast (an explicit terminal state) rather than resurrecting the superseded one. A corrected forecast is published as a new version, not by editing.
- **Record observation reports** — appends station reports for a bound station: exact `observed_at`, converted °F/mph values, source text and METAR. Refusals: `observed_at` later than `current_time` (no observation can exist for an hour that has not happened); a station not bound to any site; a duplicate `station_id` + `observed_at` (idempotent or refused as duplicate, never two active rows for one report).
- **Correct an observation** — records a replacement for one report with a reason (bad sensor value, mis-keyed temperature), supersedes the original, keeps both readable; an hourly read uses the superseding row.
- **Read observed conditions for a site and local window** — the "current/recent observations" result: hourly rows bucketed by local hour, each naming the report instant it came from, plus missing hours with reasons. Refuses a window whose hours have not yet occurred (or returns only the elapsed hours plus the uncovered remainder — Draft's choice, but it may not fabricate).
- **Read historical readings for named past dates** — the separate history result the organizer uses for 11 and 18 July: site, one or more past dates, the same 06:00–14:00 local window, returning per-date hourly rows and the aggregate shape the comparison needs (e.g. temperature at the end of the window, wind, whether precipitation was observed). Refuses any window containing hours after `current_time`, and refuses to merge history with the forecast in one payload.
- **Reference read** — bound sites, stations, condition codes, unit definitions, and missing/withdrawal reason codes.

Not needed: getters for individual hours, station CRUD beyond the bound pair, alert endpoints (out of scope), and any route/trail/closure operation.

## 5. State & Rules

**Forecast version lifecycle (SkyWatch local model; source has no numbering).** Per site: versions are numbered from 1 upward and never reused. Publishing version *n* requires that no version with number *n* exists and that the version currently marked `current` (if any) covers the same site; it then flips to `superseded` with a bidirectional link. Exactly one `current` version per site at a time. States: `current` → `superseded` (by a later version) or `current` → `withdrawn` (by the meteorologist); `superseded` and `withdrawn` are terminal for citation-as-current but stay fully readable. A withdrawn version can be cited as history but not as the current forecast. There is no path that turns a `superseded` version back into `current`: restoring an earlier forecast is done by publishing a new numbered version.

**Publication admissibility.** The window is expressed in America/New_York whole hours, start inclusive and end exclusive, matching NWS hourly period semantics (`startTime`/`endTime` per period). Periods must be contiguous and one hour each. `temperature_f` is an integer; `precipitation_chance_pct`, `thunder_risk_pct`, `relative_humidity_pct` are integers 0–100 **or null**, and a null must survive storage and readback as null (the NWS schema marks these values nullable). `wind_speed_mph` ≥ 0; a gust, when present, is ≥ the sustained speed. No forecast hour may start before `current_time`. The source product's own coverage (`validTimes`, about 156 hours) bounds the publishable horizon; a window the source product does not cover cannot be published as if it did.

**Thunder risk is an adaptation with a documented basis.** The NWS *text* hourly forecast carries no numeric thunder field — thunder appears only in `shortForecast` wording (e.g. "Chance Showers And Thunderstorms") and, at the raw gridpoint level, in `probabilityOfThunder` (percent) and in the `weather` entries with `coverage`/`weather` (e.g. `thunderstorms`, `rain_showers_and_thunderstorms`). SkyWatch therefore stores a per-hour thunder-risk percent (or null) alongside the verbatim `short_forecast` string. A categorical banding (e.g. none/low/medium/high) is a possible local derivation but is **not** documented behaviour; if Draft adds one, it must be derived from the stored percent and never replace it. Thunder risk is a probability statement: it cannot be read as a closure, a status or a go/no-go, and SkyWatch exposes no field that could carry one.

**Forecast ≠ observation ≠ closure.** The three reads return different objects and are never merged: the forecast read names a version and a window; the observed read names station reports and elapsed hours; the history read names past dates. SkyWatch holds no trail, road, gate or campground state and no alert category; an attempt to record a closure, gate hour or fee has no home here and must be refused as out of scope rather than accepted as a note.

**Observation rules.** Observations are append-only station reports. `observed_at` must be at or before `current_time`; a future-dated report is refused (no skew, no tolerance). ASOS/METAR reports arrive at roughly :51–:54 past the hour, so an "hourly" series is built by flooring `observed_at` to its America/New_York hour; if two reports fall in one hour, the latest report in that hour is the hour's value and the read names it; if none falls in an hour, the hour is **missing** with a reason — never interpolated, never filled from the forecast, never carried forward from the previous hour. Units conversion is one-way and documented: source °C → °F, km/h → mph, mm → inches, m → feet; conversions round to the stored precision (whole °F, whole mph) and the source value remains in `raw_message`/provenance. A measured null (sensor absent, e.g. `windGust` or `precipitationLastHour` null) is stored and returned as null, not zero.

**Correction coverage.** (a) *Wrong forecast*: withdraw the version, or publish the next numbered version — never edit periods in place, because the organizer has already cited version *n*. (b) *Wrong site or wrong window published*: withdraw; a replacement version may reuse the same issue instant. (c) *Wrong observation value*: supersede the report with a reason; both rows readable; the hourly read uses the superseding row and the corrected hour must be identifiable. (d) *Observation recorded against the wrong station/site*: supersede with reason; the site read then shows that hour as missing rather than silently keeping the mis-stationed value. (e) *Mistaken date/time on a history read*: refused before any data is served, with the offending hours named — a history read may not be "corrected" by widening into the future.

**Staleness and downstream effect.** The organizer cites a version reference; when a later version supersedes it, the cited version still reads back with its own periods and a `superseded_by` pointer, and the site's current-forecast read returns the newer version. A version older than the outing window's start that has not been superseded is still citable — SkyWatch does not impose an age limit, but it reports `issued_at` so the organizer can judge. Whether a stale forecast blocks anything is OutingDesk's rule, not SkyWatch's.

**Time and jurisdiction.** All clock times America/New_York; on 20–25 July 2026 that is EDT, UTC−4, so 06:00 local = 10:00Z and 09:00 local on 20 July = 13:00Z (`initial_time`). Windows and periods always carry their offset. Units are the shared ones: °F, mph, percent, minutes not used here, miles/feet not used here.

**Simulator choices to record as such:** version numbering, the forecast-reference format, the condition vocabulary, the missing-hour reason codes, the mapping of an NWS wind range string to one `wind_speed_mph` integer (upper bound or midpoint), and the decision to keep SkyWatch's own observation archive for reads older than the source's retention.

**Open (unknown) details for Draft:** NWS's documented retention for `/stations/{id}/observations` past a few days; whether the hourly text forecast includes `detailedForecast` as an empty string for every period (it is present but typically empty — do not depend on it); the exact current `gridX`/`gridY` for these coordinates (illustrative here); the precise `probabilityOfThunder` availability per grid (it is in the gridpoint schema but not in every grid's populated fields).

## 6. Reference Data

**Bound sites** (codes owned by TrailGuide; SkyWatch holds only the binding; coordinates/elevation illustrative and to be treated as simulator data, not verified NWS facts):

| site_code | name | elevation (ft / m) | station | note |
|---|---|---|---|---|
| `SLATE_ROCK` | Slate Rock Trailhead | ~2,300 / ~700 | `KAVL` | preferred route; ridge exposure matters late morning |
| `TURKEY_CREEK` | Turkey Creek Campground day-use area | ~2,000 / ~610 | `KAVL` | lower, shaded loop |

**Observation stations** (illustrative but real identifiers): `KAVL` — Asheville Regional Airport, ASOS, America/New_York, reports about hourly at :51–:54; optionally a second mountain station for contrast. SkyWatch must state which station each site's observations come from, because station and site are not the same place.

**Condition codes** (local closed vocabulary for `condition_code`, mapped from NWS `shortForecast` wording / gridpoint `weather` values): `CLEAR`, `MOSTLY_CLEAR`, `PARTLY_CLOUDY`, `MOSTLY_CLOUDY`, `CLOUDY`, `FOG`, `DRIZZLE`, `RAIN`, `RAIN_SHOWERS`, `THUNDERSTORMS`. Needed so the organizer's comparison can be read without parsing prose; `short_forecast` keeps the source wording verbatim.

**Unit definitions** (needed by every write and read): temperature °F (source °C), wind mph (source km/h), gust mph, chance/risk percent 0–100 nullable, precipitation inches (source mm), elevation feet (source m), time America/New_York (EDT UTC−4 on the outing dates).

**Reason codes** (local): publication refusal (`WINDOW_NOT_WHOLE_HOURS`, `WINDOW_IN_PAST`, `WINDOW_BEYOND_HORIZON`, `SITE_NOT_BOUND`, `DUPLICATE_VERSION`); withdrawal (`ISSUED_IN_ERROR`, `WRONG_SITE`, `WRONG_WINDOW`, `SOURCE_CORRECTION`); missing observation hour (`NO_REPORT`, `SENSOR_UNAVAILABLE`, `CORRECTED_AWAY`); history refusal (`WINDOW_NOT_ELAPSED`).

**Prerequisite opening data (not a closed catalog):** two site bindings; the two stations; and, for the observations archive, past hourly reports for 11 and 18 July 2026, 06:00–14:00 local, per site — enough rows that the history read returns a full window. Representative values only: 18 July on the Slate Rock ridge, 68 °F at 06:00 rising to about 84 °F by 11:00 with clear sky and wind under 5 mph; 11 July similar with a mid-morning broken cloud deck. Do not enumerate all rows in the report; Code generates them from these anchors. The 25 July forecast versions for both sites (dry, 68 °F rising to 82 °F, light wind, thunder risk after 14:00) are legitimate opening records because the organizer reads them on Monday morning; the **revised** forecast (thunderstorms from 13:00) is a Wednesday 22 July event and must be created through the publish tool at that time, never seeded.

## 7. Response Examples

Verified NWS source shapes below; values for 2026 dates, grid coordinates and station readings are illustrative. Local SkyWatch JSON (version envelopes, reference formats, pagination, error bodies) is left to Draft.

**`GET /points/{lat},{lon}`** — the site→grid binding SkyWatch records (illustrative coordinates/grid):

```json
{"type":"Feature","geometry":{"type":"Point","coordinates":[-82.5419,35.4362]},
 "properties":{"@id":"https://api.weather.gov/points/35.4362,-82.5419",
  "cwa":"GSP","forecastOffice":"https://api.weather.gov/offices/GSP",
  "gridId":"GSP","gridX":0,"gridY":0,
  "forecast":"https://api.weather.gov/gridpoints/GSP/0,0/forecast",
  "forecastHourly":"https://api.weather.gov/gridpoints/GSP/0,0/forecast/hourly",
  "forecastGridData":"https://api.weather.gov/gridpoints/GSP/0,0",
  "observationStations":"https://api.weather.gov/gridpoints/GSP/0,0/stations",
  "forecastZone":"https://api.weather.gov/zones/forecast/NCZ053",
  "county":"https://api.weather.gov/zones/county/NCC021",
  "timeZone":"America/New_York","radarStation":"KGSP",
  "relativeLocation":{"type":"Feature","properties":{"city":"Asheville","state":"NC"}}}}
```

**`GET /gridpoints/{wfo}/{x},{y}/forecast/hourly?units=us`** — trimmed to two periods; note `units`, `validTimes` (coverage bound), string `windSpeed`, nullable `probabilityOfPrecipitation`, and the absence of any numeric thunder field:

```json
{"@context":["https://geojson.org/geojson-ld/geojson-context.jsonld",{}],
 "type":"Feature","geometry":{"type":"Polygon","coordinates":[[[0,0]]]},
 "properties":{"units":"us","forecastGenerator":"BaselineForecastGenerator",
  "generatedAt":"2026-07-20T12:41:00+00:00","updateTime":"2026-07-20T12:19:00+00:00",
  "validTimes":"2026-07-20T12:00:00+00:00/PT156H",
  "elevation":{"unitCode":"wmoUnit:m","value":700},
  "periods":[
   {"number":1,"name":"Saturday","startTime":"2026-07-25T06:00:00-04:00",
    "endTime":"2026-07-25T07:00:00-04:00","isDaytime":true,
    "temperature":68,"temperatureUnit":"F","temperatureTrend":null,
    "probabilityOfPrecipitation":{"unitCode":"wmoUnit:percent","value":0},
    "dewpoint":{"unitCode":"wmoUnit:degC","value":16.1},
    "relativeHumidity":{"unitCode":"wmoUnit:percent","value":82},
    "windSpeed":"3 to 6 mph","windDirection":"NW",
    "icon":"https://api.weather.gov/icons/land/day/few?size=small",
    "shortForecast":"Sunny","detailedForecast":""},
   {"number":2,"name":"Saturday","startTime":"2026-07-25T07:00:00-04:00",
    "endTime":"2026-07-25T08:00:00-04:00","isDaytime":true,
    "temperature":69,"temperatureUnit":"F","temperatureTrend":null,
    "probabilityOfPrecipitation":{"unitCode":"wmoUnit:percent","value":0},
    "dewpoint":{"unitCode":"wmoUnit:degC","value":16.7},
    "relativeHumidity":{"unitCode":"wmoUnit:percent","value":80},
    "windSpeed":"3 to 6 mph","windDirection":"NW",
    "icon":"https://api.weather.gov/icons/land/day/few?size=small",
    "shortForecast":"Sunny","detailedForecast":""}]}}
```

Raw `GET /gridpoints/{wfo}/{x},{y}` carries the only documented numeric thunder signal and the km/h wind series; fields are `uom`-tagged with `{validTime, value}` arrays, e.g. `"probabilityOfThunder":{"uom":"wmoUnit:percent","values":[{"validTime":"2026-07-25T18:00:00+00:00/PT1H","value":35}]}`, `"windSpeed":{"uom":"wmoUnit:km_h-1","values":[...]}`, `"weather":{"values":[{"validTime":"...","value":[{"coverage":"chance","weather":"thunderstorms","intensity":null,"visibility":null}]}]}` (exact `weather` enum list to be confirmed before use).

**`GET /stations/KAVL/observations/{timestamp}`** — SI units in the source; nullable measured values are real:

```json
{"properties":{"@id":"https://api.weather.gov/stations/KAVL/observations/2026-07-18T11:54:00+00:00",
 "@type":"wx:ObservationStation","station":"https://api.weather.gov/stations/KAVL",
 "elevation":{"unitCode":"wmoUnit:m","value":659},
 "timestamp":"2026-07-18T11:54:00+00:00",
 "rawMessage":"KAVL 181154Z 00000KT 10SM FEW060 SCT250 21/18 A3006 RMK AO2 SLP149 T02110183",
 "textDescription":"Partly Cloudy",
 "icon":"https://api.weather.gov/icons/land/day/sct?size=small",
 "presentWeather":[],
 "temperature":{"unitCode":"wmoUnit:degC","value":21.1},
 "dewpoint":{"unitCode":"wmoUnit:degC","value":18.3},
 "windDirection":{"unitCode":"wmoUnit:degree_(angle)","value":0},
 "windSpeed":{"unitCode":"wmoUnit:km_h-1","value":0},
 "windGust":{"unitCode":"wmoUnit:km_h-1","value":null},
 "barometricPressure":{"unitCode":"wmoUnit:Pa","value":101760},
 "seaLevelPressure":{"unitCode":"wmoUnit:Pa","value":101490},
 "visibility":{"unitCode":"wmoUnit:m","value":16090},
 "precipitationLastHour":{"unitCode":"wmoUnit:mm","value":null},
 "relativeHumidity":{"unitCode":"wmoUnit:percent","value":83},
 "windChill":{"unitCode":"wmoUnit:degC","value":null},
 "heatIndex":{"unitCode":"wmoUnit:degC","value":null},
 "cloudLayers":[{"base":{"unitCode":"wmoUnit:m","value":1830},"amount":"FEW"}]}}
```

**`GET /stations/KAVL/observations?start=…&end=…&limit=500`** — GeoJSON `FeatureCollection` with a `pagination.next` URL (documented `limit` maximum 500); this is the source of the 11/18 July history rows, and the reason a read can legitimately come back with gaps rather than a full hour grid:

```json
{"type":"FeatureCollection","features":[{"properties":{"timestamp":"2026-07-18T11:54:00+00:00","temperature":{"unitCode":"wmoUnit:degC","value":21.1}}}],
 "pagination":{"next":"https://api.weather.gov/stations/KAVL/observations?start=2026-07-18T12:00:00Z&end=2026-07-18T22:00:00Z&limit=500"}}
```

**Errors** — RFC 7807 `application/problem+json` with `type`, `title`, `status`, `detail`, `correlationId`; SkyWatch may use the same problem shape for refusals, but the refusal reason codes in Reference Data are local.

**Unverified in this report:** exact grid coordinates, exact station elevation for the chosen trailhead points, NWS observation retention beyond a few days, the full `weather` enum, and whether every hourly period carries an empty `detailedForecast`. Draft should not encode these as vendor facts; the established business facts (units, hour semantics, nullable probabilities, °F forecast vs SI observation split, forecast-vs-observation separation, no closure ownership) are what the simulator must honour.