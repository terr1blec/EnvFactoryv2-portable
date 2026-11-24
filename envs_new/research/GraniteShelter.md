# GraniteShelter — Research Report

## 1. Direction

**GraniteShelter** is the Granite County Shelter Team coordinator’s single-operator workspace for the 2026 wildfire season. It fills the shelter-operations gap in GraniteResponse by importing EOC shelter activations, opening and operating the named shelter at **SHL-02 Granite Fairgrounds Exhibit Hall**, tracking occupancy, and exporting versioned shelter-status wires to **GraniteEOC**.

## 2. Overview

The operator is the shelter coordinator for the **Granite County Shelter Team (GCSHL)**. Two connected workflows define the environment:

1. **Activation-to-opening** — import the EOC’s versioned shelter activation for SHL-02, preserve every received version, establish currentness, verify the site and activation status, and open the shelter with an actual operational capacity and designated shelter manager.
2. **Operate-and-report** — record parties entering and leaving the shelter (or equivalent occupancy snapshots), export versioned occupancy/capacity status reports to GraniteEOC, correct or retire them, and close the local operation when occupancy reaches zero.

The source basis is **FEMA’s ESF#6 Shelter System (formerly the National Shelter System)** and **American Red Cross shelter operations guidance**, not a public GraniteShelter API. FEMA NSS documents real shelter status, population, capacity and facility-attribute fields, but it is a national registry, not Granite County’s activation/status wire. The supplied GraniteResponse handoff contract is authoritative for this environment. The simulator is an adaptation of county shelter operations to that contract.

**Scope exclusions:** GraniteShelter does not dispatch fire or EMS resources, assign road closures, manage hospital beds, create EOC activation records, or alter peer records. It does not infer EOC activation status, hospital capacity, road status, or fire/EMS state. It does not produce a separate “shelter full” wire or a reporting-period field; both are outside the fixed contract.

**Opening presence:** At **2026-07-20T14:06:00Z**, GraniteShelter has received **no activation** and holds **no shelter operation or status report**. The EOC→Shelter handoff is unsent. Reference catalogs exist. The illustrative activation and status wires in the brief are future examples, not opening records; they must not be seeded as if they had occurred.

## 3. Entities

### 3.1 ReceivedShelterActivation

**Purpose:** Immutable local copy of each EOC shelter-activation wire version. It is the shelter’s only authority to open and operate a named site.

**Ownership:** GraniteEOC produces and owns the activation; GraniteShelter stores it verbatim and never edits it.

**Relationships:** One `shelter_activation_id` has versions `1..n`; a shelter operation cites one activation version; a shelter-status report cites the activation version it relied on.

**Wire fields:**

| Field | Type / constraint |
|---|---|
| `shelter_activation_id` | string; business identity |
| `activation_version` | integer ≥ 1 |
| `supersedes_shelter_activation_id` | string or null; null for a normal version, prior ID for a reissue |
| `supersedes_version` | integer or null; names the prior version being replaced |
| `incident_id` | string; Granite County operational incident, not a reference row |
| `shelter_site_id` | string; must be a known county shelter site; `SHL-02` is the fixed site |
| `requested_capacity` | integer persons ≥ 0; EOC’s requested capacity, not the shelter’s declared capacity |
| `opens_at` | ISO 8601 UTC; planned opening time |
| `status` | `ACTIVATION_REQUESTED`, `ACTIVE`, `CLOSED`, or `CANCELLED` |

**Local metadata:** `received_at`, `is_current`, `missing_predecessor`, and a predecessor-chain flag. These are local audit/routing fields and never appear on the wire.

**Currentness:** highest `activation_version` under the ID is current; equal timestamps do not override the version rule. A late lower version is preserved but not current. A reissue becomes current only when its `supersedes_shelter_activation_id`/`supersedes_version` match the receiver’s highest version of that predecessor.

### 3.2 ShelterOperation

**Purpose:** Local record that the named shelter is open and operating under a specific activation version.

**Ownership:** GraniteShelter.

**Relationships:** One open operation per activation/site at a time; occupancy entries belong to an operation; status reports reference the operation and activation.

**Consequential fields:**

| Field | Type / constraint |
|---|---|
| `operation_id` | local identifier, not a wire ID |
| `shelter_activation_id` | current activation ID |
| `activation_version` | activation version under which the shelter opened |
| `incident_id` | copied from the activation |
| `shelter_site_id` | copied from the activation; must match |
| `opened_at` | actual ISO 8601 UTC time |
| `capacity` | integer persons > 0; actual operational capacity declared at opening |
| `shelter_manager` | local name/reference of the designated manager |
| `status` | local `OPEN` or `CLOSED` |
| `closed_at` | ISO 8601 UTC or null |
| `notes` | local operational note |

**Constraints:** cannot open without a current activation; cannot open under `CLOSED` or `CANCELLED`; cannot open at a site that does not match the activation; actual times are not rewritten—mistakes are corrected with audit or void records.

### 3.3 ShelterOccupancyEntry

**Purpose:** Local party-level check-in/check-out ledger used to derive the shelter’s current occupancy. This is the operational record that makes the exported occupancy count truthful.

**Ownership:** GraniteShelter.

**Relationships:** Many entries per operation; active entries sum to occupancy.

**Fields:**

| Field | Type / constraint |
|---|---|
| `entry_id` | local identifier |
| `operation_id` | owning operation |
| `party_reference` | local pseudonymous label; not a shared patient/person ID |
| `party_size` | integer persons ≥ 1 |
| `checked_in_at` | actual ISO 8601 UTC |
| `checked_out_at` | ISO 8601 UTC or null |
| `destination` | local text or null; e.g., transferred to another shelter |
| `access_needs` | boolean; local accommodation flag, not a wire field |
| `pet_count` | integer ≥ 0; local only, not part of wire occupancy |
| `status` | local `ACTIVE`, `CHECKED_OUT`, or `VOIDED` |
| `note` | local text |

**Occupancy definition:** sum of `party_size` for entries with `status = ACTIVE`. Staff, volunteers, responders and pets are not included in wire `occupancy`; FEMA NSS likewise reports pet population separately from total population.

**Constraints:** check-in only while the operation is open; a party that would exceed declared capacity is refused unless capacity is first raised within the site’s planning limit; check-out cannot precede check-in; mistaken entries are corrected or voided with audit, never silently deleted.

### 3.4 ShelterStatusDraft

**Purpose:** Unsent staging record for a shelter-status wire. It is not visible to GraniteEOC until export.

**Ownership:** GraniteShelter.

**Relationships:** A draft references one operation and one activation version; export turns it into a wire version; discard leaves no wire.

**Fields:** the exact status-wire keys plus local `operation_id`, `created_at`, and `note`. `occupancy` and `capacity` are integer persons ≥ 0; `status_effective_at` is an actual ISO 8601 UTC time; `status` is `CURRENT` or `RETIRED`.

**Constraints:** a draft whose observation is superseded by a new activation version must be updated to the new version or discarded; discard consumes no wire ID/version; an unsent draft never establishes occupancy at EOC.

### 3.5 ShelterStatusReport

**Purpose:** Immutable exported wire version; GraniteShelter’s authoritative declaration of occupancy and capacity at a point in time.

**Ownership:** GraniteShelter produces; GraniteEOC receives and preserves.

**Relationships:** One `shelter_status_id` has versions `1..n`; one current version per ID; many status IDs can exist for one activation over time.

**Wire fields:**

| Field | Type / constraint |
|---|---|
| `shelter_status_id` | string; business identity |
| `status_version` | integer ≥ 1 |
| `supersedes_shelter_status_id` | string or null; prior ID for a reissue |
| `supersedes_version` | integer or null; prior version being replaced |
| `incident_id` | string; fixed under the status ID |
| `shelter_activation_id` | string; fixed under the status ID |
| `shelter_activation_version` | integer; activation version relied on for the observation |
| `shelter_site_id` | string; fixed under the status ID |
| `occupancy` | integer persons ≥ 0 |
| `capacity` | integer persons ≥ 0 |
| `status_effective_at` | ISO 8601 UTC; actual time the reported occupancy/capacity/status became effective |
| `status` | `CURRENT` or `RETIRED` |

**Currentness:** highest `status_version` under the ID is current, including a current `RETIRED` terminal version. A late lower version never becomes current. A reissue is current only when its `supersedes_*` values match the receiver’s highest version of the predecessor.

**Key distinction:** `shelter_activation_version` identifies the EOC activation version under which the observation was made. A new observation after an activation correction cites the new version; a correction to an earlier observation may retain the earlier version. A change to `incident_id`, `shelter_activation_id`, or `shelter_site_id` cannot be made under the same status ID—it requires retire-and-reissue.

### 3.6 ShelterSite

**Purpose:** County-designated shelter facility reference record used to validate activations and bound declared capacity.

**Ownership:** Static/local reference catalog; shared site IDs are fixed by the GraniteResponse facts.

**Fields:** `shelter_site_id`, `name`, `address`, `facility_type`, `planning_capacity` (integer persons), `ada_accessible`, `generator_onsite`, `pet_accommodations`, `status` (local `ACTIVE`/`INACTIVE`).

**Fixed shared value:** `SHL-02` = **Granite Fairgrounds Exhibit Hall**. Other attributes are local site-survey data; they must not be presented as shared facts unless supplied. `planning_capacity` is a planning value, not the shelter’s declared operational `capacity`.

### 3.7 AgencyRef

**Purpose:** Static display/validation catalog for county agency IDs.

**Fixed values used by this member:** `GCEOC` = Granite County Emergency Operations Center (activation producer, status recipient); `GCSHL` = Granite County Shelter Team (operating agency). Other county agency IDs may exist for display/context but are not used in this member’s workflows.

## 4. Tools

No public GraniteShelter API or OpenAPI specification was found. The following are required workflow capabilities, not vendor endpoints. Local tool names, signatures, defaults and response envelopes are left to Draft.

### 4.1 Receive and read activations

**`import_shelter_activation`** — accept the exact flat EOC activation wire with all keys listed in §3.1.

- Preserves every received version; validates `shelter_site_id` against the reference catalog and `incident_id` against Granite County scope.
- Computes currentness by highest `activation_version`; stores missing-predecessor state when a gap exists.
- Accepts every legal status within scope, including `CLOSED` and `CANCELLED`; it does not open or close the local operation by itself.
- An exact duplicate (same ID, same version, identical values) returns a native error and writes nothing.
- A same-ID/same-version payload with different values is illegal and is refused.
- A legal older version is accepted and preserved but does not become current; that is a successful receipt, not a refusal.

**`get_shelter_activation` / `list_shelter_activations`** — public readback by `shelter_activation_id`, `incident_id`, `shelter_site_id`, or `status`; return all versions with full wire values, currentness, missing-predecessor state and receipt time.

### 4.2 Open and operate

**`open_shelter`** — create the local operation from a current activation version.

Inputs: `shelter_activation_id`, `activation_version`, `opened_at`, `capacity`, `shelter_manager`.

Preconditions:
- activation exists and is the current version under its ID; predecessor chain complete;
- status is `ACTIVATION_REQUESTED` or `ACTIVE` (not `CLOSED`/`CANCELLED`);
- `shelter_site_id` exists and matches the operation site;
- no open operation already exists for that activation/site;
- `capacity` is a positive integer and does not exceed the site’s planning capacity;
- `opened_at` is an actual time, not in the future.

Effect: creates a local `OPEN` operation. It does **not** emit a wire and does **not** change EOC’s activation status.

`opens_at` is a planned time, not a hard authorization window in the fixed contract. Recommended simulation choice: allow opening at or after `opens_at`; if the coordinator opens earlier, record the actual `opened_at`, report it truthfully, and flag the deviation locally. Do not rewrite `opens_at`; EOC may correct it by version.

**`record_shelter_check_in`** — add an active party.

Inputs: `operation_id`, `party_reference`, `party_size`, `checked_in_at`, `access_needs`, `pet_count`, `note`.

Preconditions: operation `OPEN`; `party_size ≥ 1`; `checked_in_at ≥ opened_at` and not future; resulting occupancy ≤ declared capacity (local policy). Refusal: shelter is full; recovery is to raise capacity within the site planning limit first, or redirect the party and record the local outcome.

**`record_shelter_check_out`** — close an active party with `checked_out_at` and optional `destination`; `checked_out_at ≥ checked_in_at` and not future.

**`correct_occupancy_entry` / `void_occupancy_entry`** — correct a mistaken party size or time, or void a mistaken entry, with audit. If the correction affects a status already exported, export a same-ID status correction.

**`close_shelter`** — close the local operation at `closed_at`, only when no active occupancy remains. Effect: operation becomes `CLOSED`; the coordinator can then export the final status version with `occupancy = 0` and `status = RETIRED`. This closes GraniteShelter’s operation/report series, not EOC’s activation.

**`list_shelter_operations` / `list_occupancy_entries`** — local readback of operations, active/checked-out/voided entries and derived occupancy.

### 4.3 Report status to EOC

**`create_shelter_status_draft`** — stage a status wire from an open operation.

Inputs: operation, `shelter_activation_version`, `occupancy` (derived from active entries), `capacity`, `status_effective_at`, `status`.

Preconditions: operation open; activation version is a received version; `status_effective_at` is an actual time at or after `opened_at` and not future; integer counts are non-negative; capacity is consistent with the operation’s current capacity.

**`update_shelter_status_draft` / `discard_shelter_status_draft`** — edit or discard an unsent draft; discard emits nothing and consumes no wire version.

**`export_shelter_status`** — emit the complete versioned status wire to GraniteEOC.

Modes:
- **Initial:** `status_version = 1`, `supersedes_* = null`, `status = CURRENT`.
- **Same-ID update/correction:** `status_version = prior + 1`, same `shelter_status_id`, complete wire, `supersedes_* = null`; used for changed occupancy/capacity or correction of those values.
- **Same-ID retirement:** `status_version = prior + 1`, `status = RETIRED`; terminal for that ID. A retirement that ends the report series should carry `occupancy = 0`; a retirement that precedes a reissue may carry the last observed occupancy, but the successor must carry the corrected current value.
- **Reissue:** new `shelter_status_id`, `status_version = 1`, naming the prior ID and its highest version in `supersedes_shelter_status_id`/`supersedes_version`; used when `incident_id`, `shelter_activation_id`, `shelter_site_id`, or `status_effective_at` was wrong.

Refusals: stale/missing activation version; identity-field mismatch; attempted revival of a `RETIRED` ID; future `status_effective_at`; retirement with positive occupancy and no successor; exact duplicate export attempt.

**`get_shelter_status` / `list_shelter_statuses`** — public readback by `shelter_status_id`, `incident_id`, `shelter_activation_id`, `shelter_site_id`, or `status`; return every version with full wire values, currentness, supersession chain and export time.

### 4.4 Reference readback

**`list_reference_data`** — return agency and shelter-site lookups, plus the fixed activation/status enums. This is discovery/validation support, not a CRUD surface.

## 5. State & Rules

### 5.1 Jurisdiction, time and units

- Place: **Granite County, Montana, United States**. IANA zone: **America/Denver**.
- The 2026 wildfire season is **May 1–October 31, 2026**, evaluated in America/Denver. Calendar dates and local shift/roster dates use America/Denver; all wire timestamps are ISO 8601 UTC.
- `occupancy`, `capacity`, `requested_capacity` and party sizes are non-negative integers of **persons**, not beds or cots.
- Currency is USD but is not used by this member; the shelter-status and activation wires contain no monetary fields.

### 5.2 Activation lifecycle and authority

GraniteEOC owns the activation. GraniteShelter imports and preserves every legal version and status; it never changes EOC’s activation status or infers an unseen activation.

| Status | Shelter effect |
|---|---|
| `ACTIVATION_REQUESTED` | May prepare and open, subject to current-version and site validation. |
| `ACTIVE` | May open, or continue operating if already open. |
| `CLOSED` | Cannot newly open. If already open with zero occupancy, close locally; if occupancy > 0, preserve the wire and flag a reconciliation conflict. |
| `CANCELLED` | Cannot open. If already open with occupancy > 0, preserve the wire and flag a reconciliation conflict; do not fabricate a zero-occupancy report. |

A correction to `requested_capacity` or `opens_at` does not invalidate an already-open operation; the next status report cites the corrected activation version. A correction to `shelter_site_id` or `incident_id` is a reissue: the old operation is no longer authorized for the new site. If already open at the old site, the coordinator must close/retire the old report series after accounting for occupants, then open at the new site under the reissue. A reissue is usable only when its predecessor matches the shelter’s highest received version; a missing predecessor is requested through the same EOC→Shelter handoff.

### 5.3 Opening and capacity

- Opening requires a current, complete activation version and a matching known site.
- The shelter declares its **actual operational capacity**, which may be lower than EOC’s `requested_capacity` because of staffing, utilities, damage or partial facility use. The shortfall is a local note; the status wire carries only actual `capacity`. EOC can compare it with its own `requested_capacity`.
- `capacity` may not exceed the site’s planning capacity. FEMA NSS distinguishes `evacuation_capacity` (pre-impact) from `post_impact_capacity` (usable after impact); the Granite wire’s single `capacity` is an adaptation representing the shelter’s currently usable maximum.
- A capacity of 0 is legal in imported source data and in the wire type, but a shelter should not open with zero capacity. If capacity later falls below current occupancy, the status may truthfully report `occupancy > capacity`; this is an over-capacity condition requiring local relief or diversion, not a reason to falsify the count.
- A shelter at `occupancy == capacity` is “full” for operational purposes. The fixed wire has no `FULL` status; do not add one. EOC sees fullness from the occupancy/capacity comparison. FEMA NSS’s Open/Closed/Full/Alert layers are a different registry model and are not the Granite enum.

### 5.4 Occupancy and check-in policy

- Occupancy is derived from active shelter parties, not typed arbitrarily. This keeps the wire consistent with the local operation.
- Occupancy counts sheltered persons only. Staff, volunteers, responders and pets are excluded from the wire; pets may be tracked locally for facility management.
- A check-in that would exceed declared capacity is refused. Recovery: raise capacity within the site planning limit and reattempt, or redirect the party and record the outcome. This is a simulator operational policy, not a FEMA API rule.
- `access_needs` is local accommodation information; it does not create a medical-needs population field on the wire. A person requiring care beyond the shelter’s capability is transferred; GraniteShelter does not manage hospital beds.
- A status report is a snapshot. Later check-ins/outs do not retroactively change an exported snapshot; a wrong snapshot is corrected by a same-ID status version.

### 5.5 Status currentness, correction and retirement

- `shelter_status_id` fixes `incident_id`, `shelter_activation_id` and `shelter_site_id`. `status_version` is an integer starting at 1; the highest version under the ID is current, including a current `RETIRED` version.
- Same-ID correction: keep the ID, increment version, resend the complete wire, leave `supersedes_shelter_status_id` and `supersedes_version` null. Use for changed/corrected `occupancy` or `capacity`, and for a normal status update.
- **Mistaken `status_effective_at`:** it is an actual timestamp fixed under the ID. Correct it by retiring that ID at its next version and reissuing a new status ID at version 1, naming the prior ID and the prior highest version in the supersedes fields.
- **Mistaken `incident_id`, `shelter_activation_id` or `shelter_site_id`:** same retire-and-reissue path.
- **RETIRED is terminal for that ID.** Do not revive it with a later `CURRENT` version. A shelter that closes and later reopens under the same activation starts a new status ID.
- A reissue is current only when its predecessor matches the receiver’s highest version; if the receiver lacks that predecessor, it requests it through the same handoff and does not treat the reissue as current.
- An exact duplicate import at EOC is a native error with no write. A legal older version is preserved but not current; that is not an error.

### 5.6 Closure and terminal paths

- The local operation closes only at zero active occupancy. Residents are checked out or transferred first.
- The final status version carries `occupancy = 0`, the last declared `capacity`, the actual closure/observation time in `status_effective_at`, and `status = RETIRED`. This is the shelter’s signal that the report series is closed.
- GraniteEOC may then close its activation. GraniteShelter does not set EOC’s activation to `CLOSED` and does not infer that EOC has done so.
- If EOC sends `CLOSED` or `CANCELLED` while the shelter still has active occupants, the shelter preserves the wire but flags a conflict: it cannot truthfully report zero occupancy, and it cannot evict residents by changing a peer record. The recovery is reconciliation with EOC—either the shelter completes check-outs/transfers and retires its status, or EOC corrects/reissues the activation.
- There is no refusal/decline wire in the contract. If SHL-02 cannot open, the coordinator records the local assessment and does not emit a misleading status; the activation remains pending until EOC cancels or reissues it. Do not invent a new handoff for this.

### 5.7 Source rules vs simulation choices vs unknowns

| Area | Status |
|---|---|
| FEMA NSS field types, nullability, integer capacity/population, separate pet population | **Sourced** from FEMA ESF#6/NSS. |
| NSS Open/Closed/Full/Alert layers and `shelter_status_code` values | **Sourced**, but **not** mapped one-to-one to Granite enums. |
| American Red Cross 20 sq ft/person short-term and up to 40 sq ft/person longer-term; toilet/shower/handwash ratios | **Sourced guidance**, not legal limits. |
| Activation/status wire keys, IDs, versions, enums and currentness policy | **Supplied contract**; simulator adaptation. |
| Local operation, party ledger, capacity check and check-in refusal | **Simulator choice**; Draft may simplify to headcount snapshots if it preserves truthfulness. |
| Whether EOC sends `ACTIVE` before or after the shelter opens | **Unknown**; recommended to allow opening from `ACTIVATION_REQUESTED` or `ACTIVE`. |
| Whether `opens_at` is a hard gate | **Unknown**; recommended to treat it as a planned time and record actual early/late opening. |
| Reporting cadence (e.g., every 12 hours) | **Unknown and not in the wire**; do not invent a cadence or add `reporting_period`. |
| SHL-02 planning capacity, ADA, generator and pet attributes | **Local site-survey data**, not shared facts beyond the site ID/name. |
| Local staffing ratios and exact shelter SOP | **Unknown**; do not invent hard staffing gates. |

## 6. Reference Data

### 6.1 Agencies

| agency_id | Name | Role in this member |
|---|---|---|
| `GCEOC` | Granite County Emergency Operations Center | Produces shelter activations; receives shelter-status wires. |
| `GCSHL` | Granite County Shelter Team | Operates the shelter; produces shelter-status wires. |
| `GCC911` | Granite County 911 Communications | Context/display only; no workflow. |
| `GNFD` | Granite Fire Rescue District | Context/display only; no workflow. |
| `GCEMS` | Granite Ambulance Service | Context/display only; no workflow. |
| `GCRD` | Granite County Road Department | Context/display only; no workflow. |
| `GRMC` | Granite Regional Medical Center | Context/display only; no workflow. |

Only `GCEOC` and `GCSHL` are required by the activation/status handoffs. `INC-2026-0087` is an operational incident identifier, not an agency/site reference row; the shelter must not require an incident master record to accept an activation.

### 6.2 Shelter sites

| shelter_site_id | Name | Facility type | Planning capacity | Notes |
|---|---|---|---|---|
| `SHL-02` | Granite Fairgrounds Exhibit Hall | Exhibit hall | 120 persons (scenario/planning value; confirm from local site survey) | Fixed shared site. Actual operational capacity is declared at opening and may be lower. |

Additional county shelter sites may exist in the local catalog; do not invent them as shared reference rows. For site planning, American Red Cross guidance uses approximately **20 sq ft per person** for short-term evacuation sheltering and **up to 40 sq ft per person** for longer-term sheltering; the National Mass Care Strategy guidance aid also lists **1 toilet per 40 persons**, **1 shower per 72 persons**, and **1 handwash sink per 20 persons**. These ratios inform `planning_capacity` but are not wire fields or legal limits.

### 6.3 Fixed enums

| Domain | Values |
|---|---|
| Activation status (EOC-owned) | `ACTIVATION_REQUESTED`, `ACTIVE`, `CLOSED`, `CANCELLED` |
| Shelter status (GraniteShelter-owned) | `CURRENT`, `RETIRED` |
| Local operation status | `OPEN`, `CLOSED` |
| Local occupancy entry status | `ACTIVE`, `CHECKED_OUT`, `VOIDED` |

### 6.4 Peer-owned vs static records

- **Mutable peer-owned:** `ReceivedShelterActivation` is EOC-owned and changes only by new versions imported through `import_shelter_activation`. Do not seed it as a static lookup or let the shelter edit it.
- **Static lookup:** agency IDs, shelter-site IDs, enums, and site planning attributes.
- **Legitimate arrival path:** EOC activation versions arrive through the declared handoff; the shelter’s status versions leave through `export_shelter_status`. Seed examples are not a closed eligibility catalog.

## 7. Response Examples

No verified public API response exists for GraniteShelter; the supplied activation/status wire examples are the authoritative contract shape and should not be copied or replaced. Local record/list/pagination/error JSON is left to Draft. The illustrative `SA-2026-0014` activation and `SS-2026-0019` status in the brief are future examples, not opening records.

The following is a **verified FEMA NSS source shape**, not the Granite wire. It documents the real registry’s field types and nullability that inform this report:

```json
{
  "shelter_name": "Sinagua Middle School",
  "shelter_status_code": "OPEN",
  "general_population": 11,
  "medical_needs_population": null,
  "other_population": null,
  "total_population": 11,
  "pet_population": null,
  "evacuation_capacity": 275,
  "post_impact_capacity": 0,
  "reporting_period": "OVERNIGHT"
}
```

A second FEMA NSS record shows that zero is a valid capacity/population value and that `reporting_period` may be blank:

```json
{
  "shelter_name": "South Fork Community Building",
  "shelter_status_code": "OPEN",
  "general_population": 0,
  "medical_needs_population": 0,
  "other_population": 0,
  "total_population": 0,
  "pet_population": 0,
  "evacuation_capacity": 0,
  "post_impact_capacity": 0,
  "reporting_period": " "
}
```

**Mapping cautions:** FEMA NSS uses `OPEN`/`CLOSED`/`FULL`/`ALERT` operational layers and a `shelter_status_code`; Granite uses EOC activation statuses plus a `CURRENT`/`RETIRED` report lifecycle. Do not map NSS `OPEN` to Granite `CURRENT`, do not add a `FULL` enum, and do not add `reporting_period` to the Granite wire. NSS `total_population` counts persons and `pet_population` is separate; the Granite wire has only `occupancy`, which should count sheltered persons, not pets or staff. NSS distinguishes `evacuation_capacity` from `post_impact_capacity`; the Granite wire’s single `capacity` is the shelter’s currently usable maximum.

**Sources:** [FEMA ESF#6 Shelter System FeatureServer](https://gis.fema.gov/arcgis/rest/services/NSS/FEMA_NSS/FeatureServer); [Open Shelters layer fields](https://gis.fema.gov/arcgis/rest/services/NSS/FEMA_NSS/FeatureServer/0); [NSS Open Shelters query](https://gis.fema.gov/arcgis/rest/services/NSS/FEMA_NSS/FeatureServer/0/query?where=1%3D1&outFields=shelter_name,shelter_status_code,general_population,medical_needs_population,other_population,total_population,pet_population,evacuation_capacity,post_impact_capacity,reporting_period&returnGeometry=false&f=json&resultRecordCount=3); [American Red Cross Sheltering Handbook](https://crcogct.gov/wp-content/uploads/2017/12/American-Red-Cross-Sheltering-Handbook.pdf); [Red Cross shelter space/layout guidance](https://cslib.contentdm.oclc.org/digital/api/collection/p128501coll2/id/113506/download); [National Mass Care Strategy shelter guidance aid](https://www.nationalmasscarestrategy.org/wp-content/uploads/2014/07/sheltering_guidance_aid_october_2010.pdf); [FEMA IS-406 Operating a Shelter](https://training.fema.gov/is/courseoverview.aspx?code=IS-406&lang=en); [Red Cross wildfire sheltering in Montana](https://flatheadbeacon.com/2023/07/31/red-cross-opens-emergency-shelter-for-wildfire-evacuees/).