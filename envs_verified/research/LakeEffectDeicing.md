# 1. Direction

**LakeEffectDeicing** is the contract deicing provider’s single-operator console for per-aircraft Type I/Type IV fluid applications at Frost Ridge Regional Airport. It fills the provider-side gap before the airport’s runoff, sampling and POTW-discharge compliance file: the provider records, versions and exports only aircraft application events.

# 2. Overview

The signed-in deicing operations supervisor records an application against one aircraft tail, pad, carrier, fluid type, gallon quantity and application interval, then exports the event to FrostRidgeAirport. The same console supports controlled correction and terminal void of previously exported event versions. There is no inbound processing, sampling, runoff inventory, laboratory work, discharge request or POTW determination in this environment.

The workflow is grounded in the FAA ground deicing/anti-icing programme context in [AC 120-60B](https://www.faa.gov/airports/resources/advisory_circulars/index.cfm/go/document.information/documentID/23199) and the EPA aircraft-deicing framework in [40 CFR Part 449](https://www.law.cornell.edu/cfr/text/40/449.2), with Type I and Type IV fluids corresponding to [SAE AMS1424 and AMS1428](https://saemobilus.sae.org/standards/ams14281-fluid-aircraft-deicing-anti-icing-non-newtonian-pseudoplastic-sae-types-ii-iii-iv-glycol-conventional-non-conventional-based). A representative airport deicing-services scope also requires the contracted operator to collect and report operational data for carriers and airport/agencies ([Outagamie County/ATW](https://www.outagamie.gov/files/assets/county/v/1/finance/bids-rfps/closing-2026/airport/deicing-service/attachment-a-scope.pdf)).

**API limitation:** no public FAA, EPA, airport or provider API/OpenAPI specification was found for provider-to-airport deicing-event reporting. The exchange is a contractual/local business interface, not a vendor endpoint with a documented response envelope. The event wire keys, enums and version rules below therefore come from the supplied shared contract; FAA/EPA sources establish the operational meaning and recordkeeping context only.

Scope is the 2026-11-01 through 2027-03-31 local season at FRR-2026. Deliberate exclusions: pad runoff, tanks and containers, sample orders, laboratory accession/results, discharge requests, sewer acceptance, surcharges, weather/holdover-time decisions, fluid purchasing, and aircraft airworthiness.

# 3. Entities

## DeicingEvent

A provider-owned record of **one fluid product application to one aircraft on one pad over one interval**. Because the fixed wire carries one `fluid_type` and one `fluid_gallons` value, a two-step Type I-then-Type IV treatment is represented as two application events, one per fluid product. This is a modelling consequence of the fixed wire, not an FAA requirement.

| Field | Type and constraint | Meaning |
|---|---|---|
| `event_id` | exact string; business identifier | Identifies the application record across all versions. Exact and case-sensitive; no normalization. |
| `event_version` | positive integer ≥ 1 | Version of that business record. Integer, never a string. |
| `airport_id` | exact string; must be `FRR-2026` | Airport context. |
| `pad_id` | exact reference code: `PAD-A` or `PAD-B` | Deicing pad where the application occurred. |
| `carrier_id` | exact reference code; currently `CARRIER-NW-07` | Aircraft operator/carrier for the treated aircraft. |
| `aircraft_tail` | exact non-empty string | Aircraft registration/tail treated. It is a mutable business value, not a reference row; preserve spelling exactly. |
| `fluid_type` | closed wire enum: `Type I` or `Type IV` | Applied fluid product. Exact capitalization and spacing. |
| `fluid_gallons` | decimal number, unit **gal**; must be greater than 0 | Volume of fluid applied. This is sprayed/applied fluid volume, not “available ADF” after applying the EPA’s 75%/10% normalization factors ([40 CFR § 449.2](https://www.law.cornell.edu/cfr/text/40/449.2)). |
| `event_started_at` | timezone-aware ISO 8601 instant | Start of the application. |
| `event_ended_at` | timezone-aware ISO 8601 instant | End of the application; must be later than `event_started_at`. |
| `status` | wire enum: `SENT` or `VOID`; local `DRAFT` is never exported | Wire status of this version. `DRAFT` is a local editing state only. |
| `supersedes_event_version` | integer or `null` | `null` only on version 1; otherwise the immediate predecessor integer version. |

Additional record rules:

- Each exported version is an immutable snapshot. Later corrections do not overwrite prior versions; readback must retain every version and its exact values.
- `fluid_gallons` is a JSON number, not a string. No unit conversion, liter conversion, dilution adjustment or available-ADF computation occurs in this console. EPA’s recordkeeping provision distinguishes the volume of ADF sprayed from available ADF collected ([40 CFR § 449.20(a)(3)](https://www.law.cornell.edu/cfr/text/40/449.20)).
- The fixed wire has no concentration/dilution ratio, truck, weather, holdover-time, site, tank, sample or laboratory key. Those must not be added to the wire. Local audit metadata such as preparation/export time and operator notes stays outside the payload.
- `aircraft_tail` is not a reference lookup. There is no aircraft master or per-tail eligibility table in this environment.

# 4. Tools

The provider needs the following workflow capabilities. Local tool names, optional defaults and local error envelopes remain Draft’s choices.

**Create application draft** — capture a new intended event: pad, carrier, tail, fluid type, gallons and start/end instants. `airport_id` may default to the only in-scope airport. `status`, version and predecessor are not caller-supplied wire values; they are derived by the local lifecycle. A draft has no peer existence.

**Update application draft** — edit an unsent `DRAFT` after discovering a data-entry mistake. Correcting or replacing unsent data must not consume a wire version or create version history.

**Discard application draft** — remove an unsent draft that is erroneous or no longer needed. This is the correct path for a known-wrong record that was never exported; it is not a void wire.

**Export new deicing event** — validate the draft, assign the event’s first business version, set `status` to `SENT`, set `supersedes_event_version` to `null`, and emit the fixed wire to FrostRidgeAirport. Refuse export while required values are missing, references are unknown, `fluid_gallons` is not positive, the interval is invalid, the event has not yet ended, or the event falls outside the program season.

**Prepare/export event correction** — against the current non-VOID version of an existing event, create a later version with the same `event_id`, the next consecutive integer version, `status` `SENT`, and `supersedes_event_version` equal to the immediate predecessor. Only correctable attributes may change; subject, location and the original event interval remain as in the predecessor. Exporting a correction does not automatically alter any peer state.

**Prepare/export event void** — against the current non-VOID version, create the next version with `status` `VOID` and the immediate predecessor in `supersedes_event_version`. A first wire version cannot be `VOID`; an unsent draft is discarded instead. The void version is terminal for that `event_id`.

**Readback** — retrieve an exact event version by `event_id` plus optional `event_version`, and list event records by filters such as pad, tail, carrier, status and application-date range. Readback must preserve every wire value, expose all versions for a business ID, and make clear which version is current (highest version that is not `VOID`). A normal read must not silently collapse history to only the latest version.

**Read local references** — provide the airport, pads and carriers needed to validate a draft and interpret event records.

Refusals and recovery:

- Correcting a VOID business ID is refused; reinstatement requires a new `event_id` at version 1.
- A stale correction that names something other than the current non-VOID version is refused rather than forked or silently renumbered.
- A same-ID correction that attempts to change the aircraft tail, pad, carrier or event interval is refused; the operator must void and create a new event ID.
- Re-exporting an already-exported version, or attempting to emit the same `event_id`/`event_version` twice, is a local conflict with no additional write. It must not be converted into an automatic correction.
- There is no inbound import tool. The provider does not receive an airport acknowledgement, lab result, discharge determination or peer correction in this environment.

# 5. State & Rules

## Opening state and clock

Default `current_time` is exactly **2026-11-16T14:00:00+00:00**, equivalent to **2026-11-16T09:00:00-05:00** in America/New_York.

The only stated event is:

- `event_id` `DE-2026-0006`
- `event_version` `1`
- `airport_id` `FRR-2026`
- `pad_id` `PAD-B`
- `carrier_id` `CARRIER-NW-07`
- `aircraft_tail` `N742NW`
- `fluid_type` `Type I`
- `fluid_gallons` `38.5`
- `event_started_at` `2026-11-16T06:10:00-05:00`
- `event_ended_at` `2026-11-16T06:28:00-05:00`
- `status` `SENT`
- `supersedes_event_version` `null`

It was exported at `2026-11-16T08:40:00-05:00`; that export time is local audit metadata and is not a wire key. FrostRidgeAirport’s “unprocessed inbox” condition belongs to the airport, not to this provider record. No other application event, event version or export is stated. The future handoff example `DE-2026-0007` is not an opening record and must not be seeded. Its application interval ends at 13:02 EST, so it cannot be processed earlier at the opening instant or without appropriate time advancement.

## Event identity and currentness

- One business object is identified by `event_id`; `event_version` identifies a snapshot. The two together are the exact wire identity.
- Currentness is the highest version that is not `VOID`. A correction becomes current only when its new version is exported; an unsent correction draft does not displace the prior sent version.
- A `VOID` version is terminal. No later version may use that `event_id`. A replacement record gets a new `event_id`, a new version 1 and `supersedes_event_version` `null`; there is no replacement-ID wire key.
- Version numbers are consecutive integers. A same-ID correction or void must name the immediate predecessor, not an older version.
- At most one unsent successor draft should exist for an event. If a correction draft is wrong, update or discard it before preparing another; do not skip to a higher version.

## Correction versus void

| Changed fact | Required handling |
|---|---|
| `fluid_gallons` understated/overstated | Same `event_id`, new `SENT` version naming the immediate predecessor. Preserve tail, pad, carrier and original event interval. |
| `fluid_type` recorded incorrectly | Same-ID correction is permitted because the subject, location and event time are unchanged. New `SENT` version, immediate predecessor. |
| Wrong aircraft tail | Do not rewrite the event. Export a `VOID` version of the old ID, then create a new ID/version 1 against the correct tail. |
| Wrong pad or carrier identity | Same as wrong subject/location: void old ID, new ID against the correct pad or carrier. |
| Wrong event start/end | The shared policy says an event correction preserves the original event time. Because the interval cannot be rewritten under the same ID, void the old ID and create a new event ID with the corrected interval. This is a simulator interpretation of the shared version policy, not an FAA/EPA rule. |
| Wrong `airport_id` | Reject before export. If a wrong airport was somehow emitted, void it and use a new ID under `FRR-2026`; the console has no authority to create an event for another airport. |
| `event_id` or `event_version` | Immutable; a new business ID or new version is the only path. |

The correction action does not permit a caller to assert a subject, location or event interval inconsistent with the predecessor. A local change never updates the airport silently; every correction or void must go through the same `export_deicing_event` handoff with the new version.

## Drafts and temporal gates

- `DRAFT` is local only and is never exported as a status. A known-wrong unsent draft is corrected or discarded locally.
- A completed application event cannot be exported before `event_ended_at`. No clock skew, future-event tolerance or retroactive “assume it happened” exception is permitted. A draft may be prepared in advance, but export waits for the event to end.
- `event_started_at` and `event_ended_at` must both be timezone-aware instants. Local calendar/date interpretation uses America/New_York; an equivalent offset is acceptable for a new instant, but readback may normalize the offset only while preserving the exact instant. The opening `-05:00` values must remain substantively exact.
- The program season is 2026-11-01 through 2027-03-31 inclusive by local date. Enforcing that boundary as an export eligibility rule is a simulator scope choice, not a quoted FAA/EPA mandate.
- Gallon quantities are decimal gal and must be positive. No maximum single-event volume, rounding precision or maximum duration is stated; do not invent one.

# 6. Reference Data

The provider needs only the shared rows used by its event wire. These are read-only local copies; no reference-maintenance workflow is required.

| Code | Meaning | Use |
|---|---|---|
| `FRR-2026` | Frost Ridge Regional Airport | `airport_id` on every event. |
| `PAD-A` | Pad A | Valid pad reference; used by the later illustrative `DE-2026-0007` example, not by the opening event. |
| `PAD-B` | Pad B | Valid pad reference; used by opening event `DE-2026-0006`. |
| `CARRIER-NW-07` | Northwind Airways | Valid `carrier_id`; used by the opening event. |

Program constants: fluid types are exactly `Type I` and `Type IV`; `fluid_gallons` is decimal gal; the season is 2026-11-01 through 2027-03-31 in America/New_York; wire statuses are `SENT` and `VOID`, with `DRAFT` local only.

`N742NW` is **not** a reference row; it is the exact mutable aircraft tail on the opening event. The same tail may appear in multiple events. No aircraft table, eligibility classification or carrier conversion should be invented from this value. Tanks, containers, `site_id`, laboratory, POTW account and industrial-user references are outside this provider’s workflow and must not be used in its event wire.

# 7. Response Examples

No verified public API or official response schema exists for this provider-to-airport exchange. Do not invent a vendor-style JSON envelope, pagination object or HTTP error body.

The authoritative wire shape is the supplied deicing-event handoff with exactly these twelve keys: `event_id`, `event_version`, `airport_id`, `pad_id`, `carrier_id`, `aircraft_tail`, `fluid_type`, `fluid_gallons`, `event_started_at`, `event_ended_at`, `status`, `supersedes_event_version`. All keys are present; only `supersedes_event_version` may be null, and only on version 1. The opening `DE-2026-0006` values in §5 are the authoritative complete opening record. The future `DE-2026-0007` handoff example remains illustrative and must not be reproduced as an already-existing readback or seeded database row.

For local readback, Draft may define its own detail/list envelope, but it must retain the twelve wire keys and types, retain every historical version, and keep local audit/routing metadata outside the wire. No source-backed error examples are available.