## 1. Direction

**BridgerAvalanche** is the forecast-authority desk for Tamarack Pass: it issues versioned daily avalanche forecasts for zone **BR-07** and imports peer-owned field snow observations, without owning terrain, aircraft or road state. It fills the forecast-and-evidence role implied by the resort, helicopter, road and patrol members.

## 2. Overview

The signed-in operator is the avalanche forecaster at the Bridger Avalanche Center. The two connected workflows are: (1) draft, issue, correct or cancel a daily forecast for the Tamarack Pass zone; and (2) import and read back Tamarack Mountain’s versioned field snow observations.

No vendor product exists for this fictional center. The closest verified public contract is Avalanche Canada’s public forecast API, used here only as evidence for forecast-product semantics and versioning, not as BridgerAvalanche’s vendor endpoint ([Avalanche Canada API docs](https://avalanche.ca/api-docs)). Public centers issue daily forecasts, commonly on a fixed schedule; NWAC states its daily forecasts are issued every day at 6 pm ([NWAC About the Forecasts](https://nwac.us/about-the-forecasts-2/)). The shared opening issuance at `2026-01-15T12:30:00Z` is therefore a local schedule, not a source rule.

The shared wire is deliberately simpler than a full public forecast product: one hazard rating, one avalanche problem, integer confidence, no elevation-band ratings, no narrative/HTML, no multiple-problem array. **Excluded from this member:** terrain or lift closures, helicopter dispatch, mission reports, road notices or road state, patrol incidents, weather-station administration, and insurance/coverage records. The documented Avalanche Canada public endpoints are read-only; BridgerAvalanche’s issuance and cancellation workflow is a local simulation, not a claimed vendor write API.

## 3. Entities

| Entity | Ownership | Consequential fields and constraints |
|---|---|---|
| **Forecast** | BridgerAvalanche | `forecast_id` string; `forecast_version` integer ≥ 1; `supersedes_version` integer or null; `issued_at`, `valid_from`, `valid_to` ISO 8601 UTC; `zone_id` from reference data; `hazard_rating` from the shared five-value enum; `avalanche_problem` from the shared four-value enum; `confidence` integer 1–5; `status` `ISSUED` or `CANCELLED`. Business key is `forecast_id` + `forecast_version`. Version 1 has `supersedes_version: null`; version *N* > 1 has `supersedes_version: N-1`. Exported versions are immutable. |
| **Forecast draft** | BridgerAvalanche | Local, editable, unsent staging record. Holds the target `forecast_id` and, for a correction, the expected current version; holds the same forecast payload fields. It has no wire version or wire status until export, is not visible to TamarackMountain, and may be edited or discarded without creating a wire record. |
| **Snow observation** | TamarackMountain; preserved verbatim by BridgerAvalanche | `observation_id` string; `observation_version` integer ≥ 1; `supersedes_version` integer or null; `observed_at` ISO 8601 UTC; `zone_id`; `location_id`; `elevation_m` number; `new_snow_cm` number; `snow_depth_cm` number; `wind_speed_kmh` number; `test_result` free-text string; `observer` free-text string; `status` `SUBMITTED` or `CANCELLED`. All numeric and string fields are required by the supplied wire; units are cm, m and km/h. Business key is `observation_id` + `observation_version`. |

The forecast carries no `replaces_id`; a replacement series uses a new `forecast_id`. The observation wire carries no temperature, aspect, coordinates, observer ID, or formal link to a forecast. `observer` is a display string, not a person foreign key; do not create an observer registry from it.

The opening record is the supplied **FC-2026-0115 v1**; it is already issued and held by BridgerAvalanche. The opening observation is the supplied **OBS-2026-0115-03 v1**; it is already imported. No later version or unsent draft is declared at opening.

### Source-to-wire adaptations

These are simplifications required by the shared contract, not claims about Avalanche Canada’s API:

- Avalanche Canada exposes danger ratings by elevation band (`alp`, `tln`, `btl`) for each date; the shared wire has one `hazard_rating` ([API docs](https://avalanche.ca/api-docs)).
- Avalanche Canada exposes `problems` as an array or null, with distribution/likelihood/size concepts; the shared wire has one `avalanche_problem` ([Avalanche.org avalanche problem](https://avalanche.org/avalanche-encyclopedia/avalanche-problem/)).
- Avalanche Canada’s forecast confidence is a three-point low/moderate/high rating; the shared wire uses an integer 1–5 ([Avalanche Savvy details](https://avysavvy.avalanche.ca/en-ca/details)).
- Avalanche Canada exposes `dateIssued` and `validUntil`; the shared wire adds a separate `valid_from`, which is a contract field rather than a documented source field.
- Avalanche Canada’s documented public forecast endpoints are read-only; BridgerAvalanche’s issue/correct/cancel lifecycle is local.
- Avalanche Canada station measurements may be fractional and may omit nullable snow values; BridgerAvalanche’s observation wire requires its listed numeric fields. BridgerAvalanche is not a weather-station measurement system.

No material conflict was found between the supplied contract and the sources; the differences above are deliberate source-to-simulation adaptations.

## 4. Tools

Draft should expose only the capabilities needed for the two workflows and readback.

- **Reference lookup.** List forecast zones, observation locations, hazard values and avalanche-problem values. This discovers valid `zone_id`/`location_id` inputs and supports draft validation. It must not create reference rows from incoming observations.

- **Draft authoring.** Create, update and discard an unsent forecast draft. Required draft inputs: `zone_id`, `valid_from`, `valid_to`, `hazard_rating`, `avalanche_problem`, `confidence`. For a correction, the draft also names the base `forecast_id` and expected current version. Refuse unknown zone, invalid enum, confidence outside 1–5, `valid_to` not after `valid_from`, and a base version that is no longer current. Discarding a draft has no wire effect.

- **Forecast export.** The producer handoff is exactly **`export_avalanche_forecast`**, using the supplied flat payload at `payload_path: []`. Exporting a new forecast creates version 1 with `supersedes_version: null` and `status: ISSUED`. Exporting a correction creates the next version with `supersedes_version` equal to the immediately prior version and `status: ISSUED`. Exporting a cancellation creates the next version with `status: CANCELLED` and the same identity fields. The operation advances the current version and makes the draft immutable/consumed. Refuse a missing draft, an initial export for an existing `forecast_id`, a correction whose expected predecessor is not current, and a cancellation of a non-current version. Do not allocate a version until export succeeds.

- **Forecast readback.** List and retrieve forecasts by `forecast_id`, `zone_id`, `status`, validity interval and “current at” time; return every version with all wire values, not only the latest. Local database IDs may differ, but public lookup must use the business ID and version.

- **Observation import.** The receive handoff is exactly **`import_snow_observation`**, using the supplied flat payload at `payload_path: []`. It stores the wire as an immutable received version and updates currentness. Refuse malformed or missing required fields, unknown `zone_id`/`location_id`, a location that does not belong to the stated zone, invalid status, `supersedes_version` inconsistent with `observation_version`, negative new snow/snow depth/wind speed, a future `observed_at` relative to receipt, an exact duplicate, and a same-version/different-payload conflict. Do not require the predecessor version to be present before accepting a later version. Accept legal out-of-order versions and preserve them.

- **Observation readback.** List and retrieve observations by `observation_id`, `zone_id`, `location_id`, `observed_at` range and current-only flag; return every received version and all wire values.

- **No additional domain tools.** Do not add mission reporting, terrain closure, road notice/status, incident, weather-station, or coverage tools. BridgerAvalanche does not act on those records.

## 5. State & Rules

### 5.1 Version identity and currentness

For every versioned wire, `business_id` + version is the revision identity; version 1 is initial, later versions increment by one and name the immediately prior version in `supersedes_version`; the highest version is current regardless of arrival order. Superseded versions remain readable and immutable. Do not collapse history into a single current row.

For a forecast series, the highest version is current even if lower versions arrive or are read later. For an imported observation, the highest version is current regardless of the order in which TamarackMountain’s versions arrive; a version 2 may be accepted before version 1, and version 1 may be stored later as history. Do not reject a later version solely because its predecessor is absent.

A current version with status `CANCELLED` means there is no active forecast/observation for that business ID; do not fall back to an earlier `ISSUED`/`SUBMITTED` version. For imported observations, BridgerAvalanche cannot impose terminality on the producer: a legal higher version after a cancelled version is stored, and if its status is `SUBMITTED` it becomes current. For locally issued forecasts, Draft may treat cancellation as a closed series and require a new `forecast_id` for reinstatement; document that local choice.

### 5.2 Forecast lifecycle

A draft becomes wire version 1 only on export. A correction of hazard, problem or confidence is a new version with `supersedes_version` naming the current version. A cancellation is also a new version with `status: CANCELLED`; it remains a full wire record and must not blank the forecast fields. `issued_at` on a cancellation is the cancellation instant.

The zone and validity period are identity-bearing for a forecast series in this simulation: do not silently change `zone_id`, `valid_from` or `valid_to` in a correction. If the zone or period was wrong, cancel the current series and issue a new `forecast_id`. This mirrors the shared contract’s separation of identity repair from ordinary correction, though the shared contract gives that example for control missions rather than forecasts.

Only the current version may be corrected or cancelled. A draft prepared against an older current version becomes stale if another version is exported first; exporting it must fail and require the operator to refresh/rebase. Exported versions cannot be edited or deleted. Expiry does not change `status`; an expired forecast remains `ISSUED` historically but is not current.

Importing a new observation does not mutate or automatically revise an issued forecast. The observation is evidence available to the forecaster; if conditions change, the forecaster issues a new forecast version. The wire has no observation-reference field, so do not require a forecast to cite an observation or block issuance until a new observation arrives.

### 5.3 Time and validity

All wire timestamps are ISO 8601 UTC. Calendar dates, local opening windows and deadlines display in `America/Denver`. Do not introduce clock skew or tolerance to process a future event early.

`valid_to` must be after `valid_from`. Use a half-open validity interval `[valid_from, valid_to)` unless Draft documents another convention: the forecast is valid at `valid_from` and expired at `valid_to`. At opening, `2026-01-15T13:00:00Z` is exactly `valid_from`, so FC-2026-0115 v1 is current.

`issued_at` is the actual issuance or cancellation instant; it is not the start of the forecast window. An initial issuance may precede `valid_from`, and a correction may be issued during the validity interval. Require `issued_at < valid_to`; do not require `issued_at < valid_from` for corrections. Do not enforce a particular clock time for daily issuance: the real-world 6 pm example is operational context, not a wire rule.

An observation’s `observed_at` must not be in the future relative to receipt. This is a local field-observation validation, not a documented Avalanche Canada constraint. A forecast may have a future `valid_from`.

### 5.4 Observation import, duplicates and conflicts

Validate the wire’s exact keys and types; do not silently extend the shared payload or store unknown fields. `zone_id` and `location_id` must both exist, and the location must belong to the zone. `elevation_m`, `new_snow_cm`, `snow_depth_cm` and `wind_speed_kmh` are required numeric values in their fixed units; reject negative snow depth, new snow or wind speed. `test_result` and `observer` are required non-empty strings; `test_result` is free text, not a closed code or a ranked stability score.

`observation_version` 1 requires `supersedes_version: null`; version *N* > 1 requires `supersedes_version: N-1`. A version that skips or misnames its immediate predecessor is invalid. Do not require the predecessor to have been received already.

An exact duplicate import — same `observation_id`, same version and same complete payload — returns a native error and performs no write. A successful no-op receipt is not a valid refusal. A second distinct payload for the same business ID and version is a version conflict and must not overwrite the stored wire. A lower version received after the current version is accepted and stored as history but does not become current.

### 5.5 Correction and recovery paths

| Situation | Required path |
|---|---|
| Wrong value in an unsent draft | Edit or discard the draft; no wire version is created. |
| Wrong hazard, problem or confidence in an issued forecast | Export a new version with `supersedes_version` naming the current version; keep zone and validity fixed. |
| Wrong zone or validity period in an issued forecast | Cancel the current series and issue a new `forecast_id`; do not rewrite identity in place. |
| Need to withdraw a current forecast | Export a new version with `status: CANCELLED`; do not delete prior versions. |
| Stale draft after a newer version | Refuse export; refresh the draft against the new current version and revalidate. |
| Wrong or retracted field observation | TamarackMountain sends a higher observation version; BridgerAvalanche stores it verbatim and does not edit received values. |
| Cancelled observation | Store the higher `CANCELLED` version; do not fall back to an earlier `SUBMITTED` version. |

Caller assertions cannot override known predecessor state: a draft cannot claim to supersede version 1 when version 2 is current, a version cannot name a non-immediate predecessor, and a forecast correction cannot change the series’ zone or validity period without using a new series.

### 5.6 Authority boundary

BridgerAvalanche owns the forecast record and the observation intake view only. It does not close or open terrain, dispatch helicopters, execute control missions, close or reopen roads, or record patrol incidents. Do not infer those actions from an imported observation or a forecast. The forecast is the authorizing product that other members may reference; BridgerAvalanche does not import their mission, road or incident wires.

## 6. Reference Data

### Forecast zones and observation locations

| ID | Display name | Role |
|---|---|---|
| `BR-07` | Tamarack Pass | The forecast zone for every BridgerAvalanche forecast. |
| `NR-01` | North Ridge | Control area and observation location within `BR-07`; used by the opening observation. |
| `SB-02` | South Bowl | Control area and observation location within `BR-07`; available for observations, though not used by the opening observation. |
| `TAM-01` | Tamarack Mountain Resort | Shared resort context; not carried in the BridgerAvalanche forecast or observation wire. |

`WY-22-PASS` is a road-segment reference used by the road workflow; BridgerAvalanche does not use it. These reference records are static lookup data, not peer-created records. An incoming observation must not create a new zone or location.

### North American public avalanche danger scale

| Code | Level | Core meaning |
|---|---|---|
| `LOW` | 1 | Generally safe; natural and human-triggered avalanches unlikely. |
| `MODERATE` | 2 | Heightened conditions on specific features; natural avalanches unlikely, human-triggered possible. |
| `CONSIDERABLE` | 3 | Dangerous; natural avalanches possible, human-triggered likely. |
| `HIGH` | 4 | Very dangerous; natural avalanches likely, human-triggered very likely. |
| `EXTREME` | 5 | Avoid all avalanche terrain; natural and human-triggered avalanches certain. |

The five levels and their ordering come from the North American Public Avalanche Danger Scale ([Avalanche Canada glossary](https://avalanche.ca/glossary/terms/avalanche-danger-scale)). The wire uses the uppercase codes above.

### Avalanche-problem values

| Code | Meaning |
|---|---|
| `WIND_SLAB` | Cohesive slab formed by wind-drifted snow, often below leeward ridges or in crossloaded gullies. |
| `STORM_SLAB` | Cohesive new-snow slab breaking within new snow or at the old snow surface; typically lasts hours to a few days. |
| `WET_SLAB` | Cohesive slab released when meltwater weakens the bond above a weak layer; associated with warming or rain-on-snow, often variable and destructive. |
| `PERSISTENT_SLAB` | Slab over a persistent weak layer such as surface hoar, depth hoar, near-surface facets, or faceted crusts; can release weeks or months later and be triggered remotely. |

Definitions follow the Avalanche.org problem taxonomy ([Avalanche Problem](https://avalanche.org/avalanche-encyclopedia/avalanche-problem/); [problem type index](https://avalanche.org/avalanche-encyclopedia/avalanche/avalanche-problems/avalanche-problem-type/)). The source taxonomy is broader; the shared contract exposes only these four, so reject the others rather than extending the wire.

### Confidence and test results

`confidence` is an integer from 1 to 5, ordered with higher values representing greater confidence. The contract does not carry the source’s low/moderate/high text labels; do not emit a text label into the wire. `test_result` is free text, for example `ECTP12`; SWAG is the U.S. observational-guidelines basis for professional snow, weather and avalanche observations ([American Avalanche Association SWAG](https://www.americanavalancheassociation.org/swag)). Do not parse, rank or validate `test_result` against a closed code list.

## 7. Response Examples

No public API specification exists for BridgerAvalanche’s exact wire. The supplied FC-2026-0115 v1 and OBS-2026-0115-03 v1 payloads are the authoritative wire examples and should be preserved as given; they are not repeated here. The shape below is an abridged, verified Avalanche Canada `GET /forecasts/{lang}/products/{id}` response, useful only for source field semantics and nullable/array behavior ([API docs](https://avalanche.ca/api-docs)). Its off-season `noRating` values and elevation-band arrays are not valid BridgerAvalanche wire values.

```json
{
  "id": "8c73a629-a4ba-4bc6-abc3-a1bdda2aa584_426b4bc4f761f2890921214b32ed3bf9f5de086f39b6f755296daf3a3048587e",
  "type": "avalancheforecast",
  "area": {
    "id": "426b4bc4f761f2890921214b32ed3bf9f5de086f39b6f755296daf3a3048587e",
    "name": "Brazeau-Churchill-Cirrus-Wilson-Fryatt-Icefields-Maligne-Marmot-Miette Lake-Pyramid",
    "bbox": null
  },
  "report": {
    "id": "8c73a629-a4ba-4bc6-abc3-a1bdda2aa584_426b4bc4f761f2890921214b32ed3bf9f5de086f39b6f755296daf3a3048587e",
    "forecaster": "Parks Canada",
    "dateIssued": "2025-07-01T23:00:00.000Z",
    "validUntil": "2025-10-15T23:00:00.000Z",
    "timezone": "America/Edmonton",
    "title": "Brazeau-Churchill-Cirrus-Wilson-Fryatt-Icefields-Maligne-Marmot-Miette Lake-Pyramid",
    "confidence": {
      "rating": {
        "value": "noRating",
        "display": "No Rating"
      }
    },
    "dangerRatings": [
      {
        "date": {
          "value": "2025-07-02T23:00:00Z",
          "display": "Wednesday"
        },
        "ratings": {
          "alp": {
            "display": "Alpine",
            "rating": {"value": "norating", "display": "No Rating"}
          },
          "tln": {
            "display": "Treeline",
            "rating": {"value": "norating", "display": "No Rating"}
          },
          "btl": {
            "display": "Below Treeline",
            "rating": {"value": "norating", "display": "No Rating"}
          }
        }
      }
    ],
    "problems": null,
    "terrainAndTravelAdvice": null,
    "message": null,
    "season": null,
    "comment": null,
    "isFullTranslation": true
  },
  "version": 1,
  "owner": {
    "value": "parks-jasper",
    "display": "Parks Canada",
    "isExternal": false,
    "url": "Parks Canada"
  },
  "media": {
    "images": null
  }
}
```

The source demonstrates a numeric product `version`, a nested `confidence.rating` object, an elevation-band `dangerRatings` array, and `problems`/`terrainAndTravelAdvice`/`media.images` that may be arrays or null. BridgerAvalanche’s wire replaces these with a flat single-hazard, single-problem, integer-confidence record as fixed by the shared contract. No verified error envelope or pagination contract exists for BridgerAvalanche; Draft should define local list, readback and error shapes without changing the supplied wire.