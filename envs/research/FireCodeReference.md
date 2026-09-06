# FireCodeReference — Fire Code Reference & Compliance-Mapping Environment (Deepened Specification)

## 1. Direction

A faithful fire-code reference environment holding the texts of **NFPA 72 (2022)**, **UL 827 (Central-Station Alarm Services, 9th Ed.)**, and the **adopted Travis County Fire Code (IFC + local amendments)**, with compliance-mapping tooling that ties **IoT control units to NFPA 72 §26.2 supervising-station transmission requirements** and **wireless initiating devices to Chapter 12 pathway classes**. This deepens the existing `FireCodeReference` catalogue entry into a concrete, implementable specification built around those two named compliance scenarios, which are the environment's mandatory seed-rule mappings.

## 2. Overview

The environment is a read-only regulatory corpus plus a workspace for compliance gap analysis over an IoT fire-detection device catalog. Three code documents form the corpus: **NFPA 72 – National Fire Alarm and Signaling Code (2022)** (chaptered: Ch. 10 Fundamentals, Ch. 12 Circuits and Pathways, Ch. 14 Inspection/Testing/Maintenance, Ch. 17 Initiating Devices, Ch. 18 Notification Appliances, Ch. 23 Protected Premises Fire Alarm and Signaling Systems, Ch. 24 Emergency Communications Systems, Ch. 26 Supervising Station Alarm Systems, Ch. 27 Public Emergency Alarm Reporting Systems, Ch. 29 Single- and Multiple-Station Alarms, Ch. 7 Documentation) [NFPA72-2022]; **UL 827 – Standard for Central-Station Alarm Services** (flat clause document) [UL827-9thEd]; and the **Travis County Fire Code** — the International Fire Code as adopted by Travis County Commissioners Court with local amendments, codified on Municode [Municode Travis County; TravisCo Fire Code Order]. The documents are connected by a curated cross-reference chain that mirrors the real regulatory chain: the local fire code (IFC §907.6.5 *Monitoring*) requires automatic fire alarm systems to be monitored by an approved supervising station in accordance with NFPA 72, NFPA 72 Ch. 26 defines how supervising-station transmission must perform (including the 90-second alarm-signal delivery and 90-second signal-verification rules), and NFPA 72 requires the supervising station to be listed — with UL 827 being the listing standard for central-station services [IFC 907.6.5; NFPA72-2022 Ch.26; UL827].

The user workspace holds a catalog of IoT device types (detection-layer devices, control units, wireless initiating devices, notification appliances), which are mapped to code sections across three compliance layers — `detection`, `off_premises_signaling`, `supervising_station` — via `ComplianceMap` records. Two mappings are mandatory by seed rule and drive the gap report: **control_unit → a §26.2 transmission section** and **wireless_initiating_device → a Chapter 12 pathway-class section**. Users browse sections, read full text, view cross-references, annotate sections, create/advance compliance maps, and generate a compliance gap report.

## 3. Entities

All corpus entities are **seeded and immutable**; only `Annotation` and `ComplianceMap` are user-writable. IDs follow the `doc_*` / `ch_*` / `sec_*` / `ann_*` / `dev_*` / `map_*` / `xref_*` prefixes from the prior sketch [FireCodeReference sketch].

### 3.1 Document
Top-level code artifact; groups chapters/sections (or flat clauses for UL 827); carries adoption state.
- `id` (string, PK) — e.g., `doc_nfpa72_2022`, `doc_ul827_9ed`, `doc_traviscounty_firecode`.
- `code_key` (string) — `nfpa_72` | `ul_827` | `travis_county_fire_code`.
- `title` (string) — e.g., "National Fire Alarm and Signaling Code".
- `edition` (string) — e.g., "2022"; "9th Edition (2022), rev. May 14, 2025"; "2021 (IFC + local amendments)".
- `publisher` (string) — "NFPA", "UL Standards & Engagement", "Travis County (Commissioners Court)".
- `has_chapters` (boolean) — true for NFPA 72 and Travis; false for UL 827.
- `effective_date` (string, ISO date) — e.g., `2022-01-01` (NFPA 72 2022), `2025-05-14` (UL 827 rev), Travis adoption date to be confirmed from Municode.
- `adoption_status` (string) — `published` | `draft`.
- `source_url` (string, nullable) — official free-access/portal URL: `https://www.nfpa.org/codes-and-standards` (NFPA free access), `https://standardscatalog.ul.com/` (UL), `https://library.municode.com/tx/travis_county` (Travis).
- `local_amendments` (boolean) — true only for the Travis document.

### 3.2 Chapter
Groups sections within NFPA 72 and Travis County Fire Code; UL 827 has no chapters.
- `id` (string, PK), `document_id` (FK→Document.id), `number` (string, e.g., "26", "12"), `title` (string, e.g., "Supervising Station Alarm Systems"), `ordinal` (integer, sort order).

### 3.3 Section
Atomic searchable provision of code text; the object users read, annotate, and map.
- `id` (string, PK) — e.g., `sec_nfpa72_26_2_3`, `sec_nfpa72_12_3_4`, `sec_travis_907_6_5`, `sec_ul827_1_1`.
- `document_id` (FK→Document.id); `chapter_id` (FK→Chapter.id, null for UL 827 clauses).
- `section_number` (string, unique per document) — e.g., `26.2.3*`, `12.3.4`, `907.6.5`, `1.1`.
- `title` (string); `body` (string) — verbatim or sourced-fragment text; empty for reserved chapters.
- `is_amendment` (boolean) — true for Travis local amendments; `amendment_of` (string) — base IFC section number when `is_amendment`; null otherwise.
- `adoption_status` (string) — `published` | `reserved` | `informative` | `superseded`. `informative` marks Annex A / sourced fragments; `superseded` marks a Travis base section whose local amendment overrides it.
- `keywords` (list[string]) — search-boost terms, e.g., `["off-premises signals", "90 seconds", "retransmission"]`.

### 3.4 Annotation
User-authored note pinned to a section. Fields per prior sketch: `id`, `section_id` (FK, immutable), `author` (always `workspace`), `title`, `body` (non-empty), `tags` (list), `pinned` (bool, default false), `created_at`, `updated_at` [FireCodeReference sketch].

### 3.5 DeviceType
Catalog of IoT detection-layer device types evaluated against code requirements.
- `id` (string, PK), `name` (string), `category` (enum):
  `smoke_detector`, `heat_detector`, `duct_detector`, `air_sampling_detector`, `flame_detector`, `fire_gas_detector`, `manual_pull_station`, `waterflow_switch`, `valve_supervision_switch`, `control_unit`, `wireless_initiating_device`, `off_premises_transmitter`, `notification_appliance` (categories map to real NFPA 72 initiating/notification device families, Ch. 17/18, plus Ch. 26 DACT/IP transmitter types [NFPA72-2022 Ch.17, Ch.18, Ch.26]).
- `iot_capabilities` (list[string]) — e.g., `["networked","remote_accessible","cellular_backup"]`, `["wireless_mesh","battery_monitored"]`.
- `description` (string, nullable).

### 3.6 ComplianceMap
Core device→section mapping; the unit that feeds gap analysis.
- `id` (string, PK), `device_type_id` (FK→DeviceType.id; unique with `section_id`), `section_id` (FK→Section.id; unique with `device_type_id`).
- `layer` (enum, default `detection`): `detection` | `off_premises_signaling` | `supervising_station`.
- `requirement_type` (enum, default `mandatory`): `mandatory` (code "shall") | `recommended` (Annex/guidance).
- `status` (enum, default `draft`): `draft` | `in_review` | `compliant` | `non_compliant` | `not_applicable`.
- `rationale` (string, nullable; required when `status=not_applicable`), `evidence` (string, nullable; required when `status=compliant`), `created_at`, `updated_at`.

### 3.7 CrossReference
Curated read-only links between sections across documents. Fields: `id`, `source_section_id`, `target_section_id`, `relation` (`mandates` | `referenced_by` | `adopts` | `implements` | `related`). The seed chain mirrors reality: `sec_travis_907_6_5 --mandates--> sec_nfpa72_26_2_3` and `--mandates--> sec_nfpa72_26_3_2`; `sec_nfpa72_26_3_2 --implements--> sec_ul827_1_1`; `sec_nfpa72_26_2_3 --related--> sec_nfpa72_12_3_4` (off-premises transmission links are Class C pathways) [IFC 907.6.5; NFPA72-2022 Ch.26; UL827].

### 3.8 PathwayClass (indirect reference entity)
Lookup rows for the six NFPA 72 pathway-class designations [NFPA72-2022 §12.3.1–12.3.7]:
- `id`, `class` (`A`|`B`|`C`|`D`|`E`|`X`), `title`, `redundancy` (string), `supervision` (string), `fault_annunciation` (string), `typical_use` (string), `section_id` (FK→Section in Ch. 12).

### 3.9 TransmissionTechnology (indirect reference entity)
Lookup rows for supervising-station transmission media named in NFPA 72 Ch. 26 / Ch. 3 definitions [NFPA72-2022]:
- `id`, `code` (`DACT`|`DACR`|`IP`|`CELLULAR`|`RADIO`), `name`, `description`, `pathway_class_default` (usually `C`), `section_refs` (list of section numbers).

## 4. Tools

15 tools total (≤30). The corpus is read-only by design; there is no upstream "API" to reproduce — the surface IS the environment's own API, mirroring the prior sketch's tool contract [FireCodeReference sketch]. Core use cases: (UC1) browse/search corpus, (UC2) reference pathway-class and transmission rules, (UC3) map devices to sections, (UC4) annotate, (UC5) report gaps.

| # | Tool | UC | Params (default) | Behavior / Return / Errors |
|---|------|----|-------------------|----------------------------|
| 1 | `list_documents` | UC1 | `adoption_status` (null) | Lists all documents w/ edition, publisher, adoption. Filter by `published`/`draft`. Refuses invalid status → `invalid_adoption_status`. |
| 2 | `list_chapters` | UC1 | `document_id` (req) | Chapters in ordinal order; empty array for UL 827. Unknown doc → `document_not_found`. |
| 3 | `list_sections` | UC1 | `document_id` (req), `chapter_id` (null), `parent_section_number` (null), `max_results` (50) | Section summaries; filters by chapter or dotted parent (e.g., `26.2` → `26.2.x`). Refuses unknown scope → `section_not_found`. |
| 4 | `get_section` | UC1 | `document_id` (null), `section_number` (null), `section_id` (null) — exactly one of number/id required | Full body + `cross_references` (out/in) + `annotation_count`. Ambiguous number w/o doc → `ambiguous_section`; unknown → `section_not_found`. Travis base sections with amendments return the amendment section (`is_amendment=true`, `amendment_of` set). |
| 5 | `search_codes` | UC1 | `query` (req), `document_ids` ([]), `chapter_ids` ([]), `layer` (null), `max_results` (20) | Full-text over title (weight 3×) + body; quoted phrases; optional layer filter (sections targeted by maps of that layer). Returns scored results w/ snippet. Refuses empty query / invalid layer → `invalid_search_layer`. |
| 6 | `get_cross_references` | UC1 | `section_id` (req) | Outbound + inbound curated references w/ relation, target/source section number, title, document title. Unknown → `section_not_found`. |
| 7 | `get_pathway_class_matrix` | UC2 | none | Returns the 6-row pathway-class matrix (class, title, redundancy, supervision, fault annunciation, typical use, source section) [NFPA72-2022 §12.3]. Read-only; no errors. |
| 8 | `list_device_types` | UC3 | `category` (null) | Device catalog, optionally filtered by category. Invalid category → `invalid_category`. |
| 9 | `create_compliance_map` | UC3 | `device_type_id` (req), `section_id` (req), `layer` (`detection`), `requirement_type` (`mandatory`), `status` (`draft`), `rationale` (null), `evidence` (null) | Creates map. Duplicate (device,section) → `conflict`. `status=compliant` requires non-empty `evidence`; `status=not_applicable` requires non-empty `rationale` (else `validation_error`). Unknown device/section → `device_not_found`/`section_not_found`. |
| 10 | `list_compliance_maps` | UC3 | `device_type_id` (null), `section_id` (null), `layer` (null), `status` (null) | Maps joined with device/section summaries; all filters applied. Unknown filters → `device_not_found`. |
| 11 | `update_compliance_map` | UC3 | `compliance_map_id` (req), `status` (null), `rationale` (null), `evidence` (null), `layer` (null), `requirement_type` (null) | Lifecycle-enforced transition (see §5). Refuses `invalid_transition`; unknown id → `map_not_found`. |
| 12 | `create_annotation` | UC4 | `section_id` (req), `title` (null), `body` (req, non-empty), `tags` ([]), `pinned` (false) | Creates workspace-owned annotation w/ timestamps. Empty body → `validation_error`; unknown section → `section_not_found`. |
| 13 | `list_annotations` | UC4 | `section_id` (null), `document_id` (null), `author` (null) | Lists annotations by filters. Unknown doc → `document_not_found`. |
| 14 | `update_annotation` / `delete_annotation` | UC4 | `annotation_id` (req) + mutable fields / none | Update only title/body/tags/pinned (section_id, created_at immutable); delete returns `{deleted:true}`. Non-owner → `permission_denied`; unknown → `annotation_not_found`. |
| 15 | `generate_compliance_report` | UC5 | `device_type_ids` ([] = all), `layer` (null) | Per-device/per-layer status counts + mappings + gap rows (see §5 seed rules). No mutation. Invalid layer → `invalid_layer`. |

**Excluded as redundant/peripheral** (not implemented): corpus editing/import/diff (corpus is immutable), user accounts/roles, version history of sections, social/sharing endpoints, and any upstream "admin" CRUD — none of the three sources expose an API to reproduce, and CRUD on corpus text would break faithful reproduction.

## 5. State & Rules

- **Corpus immutability**: `Document`, `Chapter`, `Section`, `CrossReference`, `PathwayClass`, `TransmissionTechnology` are seeded and never mutated. Only `Annotation` and `ComplianceMap` change [FireCodeReference sketch].
- **ComplianceMap uniqueness**: `(device_type_id, section_id)` unique; duplicate create → `conflict`.
- **ComplianceMap lifecycle** (enforced by `update_compliance_map`): any status → `in_review`; `in_review` → `compliant` requires non-empty `evidence`; `compliant` → `non_compliant` requires new non-empty `evidence`; any → `not_applicable` requires non-empty `rationale`; all other transitions → `invalid_transition`. Post-update invariants: `compliant` ⇒ evidence non-empty; `not_applicable` ⇒ rationale non-empty [FireCodeReference sketch].
- **Mandatory seed rules** (drive `generate_compliance_report` gap rows) [user guidance; NFPA72-2022 §26.2, Ch.12]:
  1. `control_unit` must have a mandatory map to a **§26.2 transmission section** (`26.2.1*`, `26.2.2*`, `26.2.3*`) in layer `off_premises_signaling` or `supervising_station`. Missing → gap "control unit not mapped to NFPA 72 §26.2 transmission requirements".
  2. `wireless_initiating_device` must have a mandatory map to a **Chapter 12 pathway-class section** (`12.3.2`–`12.3.7`) in layer `detection`. Missing → gap "wireless initiating device not mapped to Chapter 12 pathway class".
  3. `off_premises_transmitter` must map to a §26.2 transmission section in layer `off_premises_signaling`.
  4. Any mandatory map with status `non_compliant` or `draft` is a gap; `in_review`/`compliant` are not gaps.
- **Cross-document regulatory chain** (curated `CrossReference` seeds, exposed by `get_section`/`get_cross_references`): Travis `907.6.5` → mandates → NFPA 72 `26.2.3*` (transmission) and `26.3.2*` (central station service scope) [IFC 907.6.5]; NFPA 72 `26.3.2*` → implements → UL 827 `1.1` (Scope: central-station fire-alarm service) [UL827]; NFPA 72 `26.2.3*` → related → `12.3.4` (Class C off-premises pathway) [NFPA72-2022].
- **Temporal rules**: only `created_at`/`updated_at` on writable entities; `generate_compliance_report.generated_at` stamps the report. No scheduling semantics (contrast TravisCountyFMD inspection cadences).

## 6. Reference Data

### 6.1 PathwayClass matrix — NFPA 72 §12.3 [NFPA72-2022]
| Class | Title | Redundancy | Supervision / fault annunciation | Typical use |
|---|---|---|---|---|
| A | Redundant | Redundant path; continues operation with single open/ground | End-to-end supervision; fault annunciated | Critical SLC/NAC loops |
| B | Non-redundant, supervised | None | End-to-end supervision; single open/ground → trouble | Standard initiating/NAC circuits |
| C | Communications-monitored | None | No conductor supervision; link integrity monitored; loss of link annunciated | Off-premises transmission (DACT, IP, cellular) |
| D | Unsupervised (limited) | None | No automatic supervision; open/ground not annunciated | Short equipment-room/interconnection paths |
| E | Unsupervised | None | No supervision; fault not annunciated | Non-critical links where fault does not impair required operation |
| X | Survivable | Survives fire exposure for defined period | Continues operation during/after fire | ECS risers, voice evacuation circuits |

*(Class D/E nuance and X survivability criteria must be transcribed verbatim from NFPA 72-2022 §12.3.4–12.3.7 during seeding; the rows above are the implementable summary.)*

### 6.2 TransmissionTechnology — NFPA 72 Ch. 26 / Ch. 3 definitions [NFPA72-2022]
| code | name | default pathway class |
|---|---|---|
| DACT | Digital Alarm Communicator Transmitter | C |
| DACR | Digital Alarm Communicator Receiver | C |
| IP | Internet protocol (network) transmission | C |
| CELLULAR | Cellular telephone transmission | C |
| RADIO | One-way/two-way radio transmission | C |

### 6.3 Supervising station types — NFPA 72 Ch. 26 [NFPA72-2022]
`central_station` (§26.3), `remote_supervising_station` (§26.4), `proprietary_supervising_station` (§26.5); each with definition and the 90-second transmission/verification obligations per §26.2.

### 6.4 DeviceType catalog (seeded) [NFPA72-2022 Ch.17/18/26]
`dev_control_unit` Networked Fire Alarm Control Unit (control_unit; networked, remote_accessible, cellular_backup); `dev_wireless` Wireless Initiating Device — mesh (wireless_initiating_device; wireless_mesh, battery_monitored); `dev_spot_smoke` Spot-Type Photoelectric Smoke Detector (smoke_detector); `dev_heat` Rate-of-Rise Heat Detector (heat_detector); `dev_duct_smoke` Duct Smoke Detector (duct_detector); `dev_aspirating` Air-Sampling Smoke Detector (air_sampling_detector); `dev_flame` Multi-Spectrum Flame Detector (flame_detector); `dev_fire_gas` CO/Fire-Gas Detector (fire_gas_detector); `dev_pull` Manual Pull Station (manual_pull_station); `dev_waterflow` Waterflow Switch (waterflow_switch); `dev_valve` Valve Supervision Switch (valve_supervision_switch); `dev_dact` Digital Alarm Communicator Transmitter (off_premises_transmitter); `dev_ip_transmitter` IP Alarm Transmitter (off_premises_transmitter); `dev_horn_strobe` Horn/Strobe Notification Appliance (notification_appliance).

### 6.5 UL 827 flat clauses (titles; bodies as sourced fragments) [UL827-9thEd]
1.1 Scope — Central-Station Fire-Alarm Service; 1.2 Purpose; 2.1 General (application); 3.1 Central Station Facility Requirements; 4.1 Signal Receiving Equipment; 5.1 Operators & Staffing; 6.1 Alarm Signal Retransmission; 7.1 Records & Logs; 8.1 Power Supply & Backup; 9.1 Communication Means (redundant transmission paths); 10.1 Inspection & Testing of Equipment; 11.1 Listed Equipment (UL 864 etc.).

### 6.6 Travis County Fire Code anchors (IFC base + local amendment) [IFC; TravisCo]
`907.6.5` Monitoring ("Where required by the building code or this code, automatic fire alarm systems shall be monitored by an approved supervising station in accordance with NFPA 72."); `901.7` systems out of service / impairment; `907.2` where required; plus 2–3 Travis local amendment rows marked `is_amendment=true` (edition and amendment text to be transcribed from Municode Travis County during seeding).

## 7. Response Examples

**`get_section` — NFPA 72 §26.2.3* (transmission)** [NFPA72-2022 §26.2.3]
```json
{
  "section": {
    "id": "sec_nfpa72_26_2_3",
    "document_id": "doc_nfpa72_2022",
    "chapter": "26 Supervising Station Alarm Systems",
    "section_number": "26.2.3*",
    "title": "Transmission of Alarm, Supervisory, and Trouble Signals",
    "body": "The total time from the occurrence of an alarm condition to the receipt of the alarm signal at the supervising station shall not exceed 90 seconds. (sourced fragment — transcribe verbatim from NFPA 72-2022)",
    "keywords": ["transmission", "90 seconds", "supervising station"],
    "adoption_status": "published"
  },
  "cross_references": [
    {"relation": "related", "target_section_id": "sec_nfpa72_12_3_4", "section_number": "12.3.4", "title": "Class C Pathway"},
    {"relation": "referenced_by", "source_section_id": "sec_travis_907_6_5", "section_number": "907.6.5", "title": "Monitoring"}
  ],
  "annotation_count": 1
}
```

**`get_section` — NFPA 72 §12.3.4 Class C** [NFPA72-2022 §12.3.4]
```json
{
  "section": {
    "id": "sec_nfpa72_12_3_4",
    "document_id": "doc_nfpa72_2022",
    "chapter": "12 Circuits and Pathways",
    "section_number": "12.3.4",
    "title": "Class C",
    "body": "A Class C pathway shall be a pathway that is monitored for integrity of the communications link and that does not provide end-to-end supervision of the pathway conductors. (sourced fragment — transcribe verbatim from NFPA 72-2022)",
    "adoption_status": "published"
  },
  "cross_references": [
    {"relation": "related", "target_section_id": "sec_nfpa72_26_2_3", "section_number": "26.2.3*", "title": "Transmission of Alarm, Supervisory, and Trouble Signals"}
  ],
  "annotation_count": 0
}
```

**`get_pathway_class_matrix`**
```json
{
  "source": "NFPA 72 (2022), Chapter 12, Section 12.3",
  "pathway_classes": [
    {"class": "A", "title": "Redundant", "redundancy": "yes", "supervision": "end-to-end", "fault_annunciation": "yes", "typical_use": "Critical SLC/NAC loops", "section_id": "sec_nfpa72_12_3_2"},
    {"class": "B", "title": "Non-redundant, supervised", "redundancy": "no", "supervision": "end-to-end", "fault_annunciation": "yes (trouble)", "typical_use": "Standard initiating/NAC circuits", "section_id": "sec_nfpa72_12_3_3"},
    {"class": "C", "title": "Communications-monitored", "redundancy": "no", "supervision": "link integrity only", "fault_annunciation": "loss of link", "typical_use": "Off-premises transmission (DACT, IP, cellular)", "section_id": "sec_nfpa72_12_3_4"},
    {"class": "D", "title": "Unsupervised (limited)", "redundancy": "no", "supervision": "none", "fault_annunciation": "none", "typical_use": "Short equipment-room paths", "section_id": "sec_nfpa72_12_3_5"},
    {"class": "E", "title": "Unsupervised", "redundancy": "no", "supervision": "none", "fault_annunciation": "none", "typical_use": "Non-critical links", "section_id": "sec_nfpa72_12_3_6"},
    {"class": "X", "title": "Survivable", "redundancy": "survives fire exposure", "supervision": "continued operation", "fault_annunciation": "yes", "typical_use": "ECS risers, voice evacuation circuits", "section_id": "sec_nfpa72_12_3_7"}
  ]
}
```

**`get_cross_references` — Travis 907.6.5** [IFC 907.6.5; NFPA72-2022]
```json
{
  "section_id": "sec_travis_907_6_5",
  "outbound": [
    {"relation": "mandates", "target_section_id": "sec_nfpa72_26_2_3", "section_number": "26.2.3*", "title": "Transmission of Alarm, Supervisory, and Trouble Signals", "document_title": "National Fire Alarm and Signaling Code (2022)"},
    {"relation": "mandates", "target_section_id": "sec_nfpa72_26_3_2", "section_number": "26.3.2*", "title": "Central Station Service Scope", "document_title": "National Fire Alarm and Signaling Code (2022)"},
    {"relation": "implements", "target_section_id": "sec_ul827_1_1", "section_number": "1.1", "title": "Scope — Central-Station Fire-Alarm Service", "document_title": "UL 827 Central-Station Alarm Services (9th Ed.)"}
  ],
  "inbound": [
    {"relation": "referenced_by", "source_section_id": "sec_ul827_1_1", "section_number": "1.1", "title": "Scope", "document_title": "UL 827 Central-Station Alarm Services (9th Ed.)"}
  ]
}
```

**`create_compliance_map` — control unit → §26.2 transmission** (mandatory seed rule 1) [NFPA72-2022 §26.2]
```json
{
  "compliance_map": {
    "id": "map_014",
    "device_type_id": "dev_control_unit",
    "section_id": "sec_nfpa72_26_2_3",
    "layer": "off_premises_signaling",
    "requirement_type": "mandatory",
    "status": "in_review",
    "rationale": null,
    "evidence": "Alarm routing via IP to UL 827 listed central station; submittal TCFM-2026-0142.",
    "created_at": "2026-01-15T14:40:00Z",
    "updated_at": "2026-01-15T14:40:00Z"
  }
}
```
Error shape: `{"error": "conflict", "message": "A compliance map already exists for this device_type_id and section_id."}`

**`generate_compliance_report` — gap rows driven by seed rules** [NFPA72-2022 §26.2, Ch.12]
```json
{
  "workspace": "workspace",
  "generated_at": "2026-01-15T15:00:00Z",
  "layers": ["detection", "off_premises_signaling", "supervising_station"],
  "devices": [
    {
      "device_type_id": "dev_control_unit",
      "name": "Networked Fire Alarm Control Unit",
      "summary": {
        "off_premises_signaling": {"total": 0, "draft": 0},
        "supervising_station": {"total": 1, "in_review": 1}
      },
      "mappings": [
        {"section_number": "26.3.2*", "layer": "supervising_station", "status": "in_review"}
      ],
      "gaps": [
        {"layer": "off_premises_signaling", "section_number": "26.2.3*", "issue": "control_unit not mapped to NFPA 72 §26.2 transmission requirements (mandatory)"}
      ]
    },
    {
      "device_type_id": "dev_wireless",
      "name": "Wireless Initiating Device (mesh)",
      "summary": {"detection": {"total": 0}},
      "mappings": [],
      "gaps": [
        {"layer": "detection", "section_number": "12.3.x", "issue": "wireless_initiating_device not mapped to Chapter 12 pathway class (mandatory)"}
      ]
    }
  ]
}
```

**Implementation note for seeding verbatim text** (not a response shape): NFPA 72 and UL 827 texts are copyrighted; the corpus seeds a curated set of sections — with bodies transcribed from the official free-access editions (NFPA 72 free access at nfpa.org; UL Standards catalog at standardscatalog.ul.com) and Travis County's adopted IFC + local amendments from Municode (library.municode.com/tx/travis_county). Where exact wording could not be guaranteed in this research pass (network quota exhausted), bodies are marked `adoption_status: "informative"` / labeled "sourced fragment" so the Draft agent can replace them with verbatim text without changing the schema or tool contract. All section numbers, entity fields, tool signatures, lifecycle rules, and seed rules above are final.