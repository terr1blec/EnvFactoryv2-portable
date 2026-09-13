# County Land Records & Property Dispute Portal

## 1. Direction

Build a **county land-records and property-dispute portal** that unifies (a) the parcel file — recorded deed, recorded survey/plat, uploaded boundary photographs and prior complaint correspondence, plus the **neighboring** parcel's permit and notice records — with (b) a **boundary-encroachment complaint** intake that runs on a published intake window and books **inspector site-visit slots over a rolling four-week horizon**. The gap it fills: no existing environment joins *immutable recording-office instruments* (deed/plat index) to *mutable code-enforcement case workflow* (complaint → notice of violation → inspection result) on the same parcel graph.

Composition, all from real systems:
- **Recording/index layer** — recorder-assigned **instrument number** with book/page, document type, grantor/grantee, and indexed legal description and parcel number ([Franklin County, OH Recorder Recording FAQs](https://www.franklincountyohio.gov/Agency-Directory/Recorder/Real-Estate/Recording-FAQs); [Delaware County, OH Recorder — instrument number + book/page, tract index](https://recorder.co.delaware.oh.us/records-search-page/)).
- **Parcel layer** — GeoJSON `FeatureCollection` parcel records keyed by **APN**, `ll_uuid`, and human-readable `path` ([Regrid Parcel API](https://support.regrid.com/docs/api-endpoint-overview)).
- **Case/record layer** — the "record" as the main transactional object, with sub-objects for addresses, parcels, owners, documents, and inspections ([Accela Records API](https://developer.accela.com/docs/construct-api-records.html)).
- **Complaint layer** — Open311 **service list / service definition / POST request / GET request** semantics, including `media_url`, 4,000-character description, and `open`/`closed` status ([Open311 GeoReport v2](https://wiki.open311.org/GeoReport_v2/)).
- **Site-visit layer** — `availableDates` (≤31-day range) and `checkAvailability` (per-inspector dates × times), `schedule`, `reschedule`, `cancel`, `result` ([Accela Inspections API](https://developer.accela.com/docs/api_reference/api-inspections.html)).
- **Attachment layer** — document upload/attach with `group`, `category`, `entityType`, `fileName`, `size`, `source`, `virtualFolders`, `publicVisible` ([Accela Documents API](https://developer.accela.com/docs/api_reference/api-documents.html)).

## 2. Overview

A resident, a claim agent, or a county clerk opens the portal against jurisdiction `meridiancounty.gov`. They **search the parcel index** (`search_parcels`) by APN, address, owner name, or map point; open the **parcel file** (`get_parcel`) to see the situs address, assessed area, zoning, legal description, and boundary geometry; then walk the recorded history (`list_recorded_documents` → the deed and the recorded survey plan) and the evidential file (`list_parcel_attachments` → survey exhibits, dated boundary photographs, prior correspondence). Because a boundary dispute is inherently dyadic, the portal exposes `list_adjacent_parcels` and then the neighbour's `list_parcel_permits` and `list_parcel_notices` — through a **public-visible redaction filter** — so the claimant can see, e.g., a fence permit or a prior encroachment notice on the other side of the line.

To file, the claimant reads the **complaint service catalogue** (`list_complaint_types`, `get_complaint_type`) to learn the required attributes for `BNDRY-ENC`, attaches evidence (`attach_survey_exhibit`, `attach_boundary_photograph`, `attach_correspondence`), then submits (`file_complaint`). Submission is gated by the **intake window** (`get_intake_calendar`): boundary-encroachment complaints are accepted only inside the open window and inside daily counter hours. The complaint opens as an `open` service request in stage *Complaint Received*; the portal then offers **inspection slots** for the next 28 days (`list_inspection_slots`) filtered by cut-off time and days-out rules, and the claimant books one (`book_inspection`), later reschedules or cancels (`reschedule_inspection`, `cancel_inspection`) and reads the outcome (`get_inspection`). A `Denied` result with a major violation auto-generates a **notice record** on the subject parcel, visible to the respondent through `list_parcel_notices`.

Entity graph: `parcel` 1—N `party`, 1—N `recorded_document`, 1—N `attachment`, 1—N `permit`, 1—N `notice_record`, 1—N `complaint` (as subject or respondent); `complaint` 1—N `attachment`, 1—N `complaint_attribute`, 1—N `inspection`; `inspection` N—1 `inspector`; `inspection_slot` is derived from `inspector` × `inspection_type` × `intake_window`.

## 3. Entities

### 3.1 `parcel`
The unit of land. Identity follows the Regrid model: `ll_uuid` (persistent global id), `path` (`/country/state/county/neighborhood/parcel-id`), and `headline` (display address falling back to the parcel number) ([Regrid API](https://support.regrid.com/docs/api-endpoint-overview), [Regrid Parcel Schema](https://support.regrid.com/reference/get_schemas-parcel-1)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `parcel_id` | string | PK, immutable | — | Portal key; equals the Regrid `path` (e.g. `/us/tx/dallas/northeast-dallas/6471`). |
| `parcel_number` | string | required, indexed, unique per county | — | Assessor Parcel Number (APN) assigned by the county assessor. [Regrid APN Lookup](https://support.regrid.com/docs/api-endpoint-overview) |
| `alternate_parcel_numbers` | array[string] | optional | `[]` | Former/alternate APNs; APN search spans primary and alternate fields. [Regrid](https://support.regrid.com/docs/api-endpoint-overview) |
| `ll_uuid` | string (uuid) | required, immutable | — | Regrid globally unique parcel identifier. |
| `headline` | string | required | — | Human-friendly display address; falls back to parcel number. |
| `situs_address` | string | required | — | Street address of the land. |
| `situs_city` / `situs_state` / `situs_postal_code` | string | `situs_state` exactly 2 chars | — | Situs components. |
| `county_fips` | string | 5 digits | — | County FIPS, matches Regrid `ed_geoid` county code convention. |
| `jurisdiction_id` | string | required | `meridiancounty.gov` | Open311 jurisdiction identifier (jurisdiction's site root without `www`). [Open311](https://wiki.open311.org/GeoReport_v2/) |
| `legal_description` | text | required | — | Metes-and-bounds or lot/block description; the recorder indexes the legal description and parcel number(s). [Franklin County Recorder](https://www.franklincountyohio.gov/Agency-Directory/Recorder/Real-Estate/Recording-FAQs) |
| `area_acres` | number | > 0 | — | Assessed acreage. |
| `zoning` | string | optional | `null` | Standardized zoning code. |
| `land_use` | string | optional | `null` | Standardized land-use classification. |
| `geometry` | GeoJSON Polygon \| MultiPolygon | required, WGS84 (RFC 7946) | — | Parcel boundary; responses are GeoJSON Feature Collections. [Regrid](https://support.regrid.com/docs/getting-started-api) |
| `latitude` / `longitude` | number | −90..90 / −180..180 | centroid | WGS84 coordinates. |
| `owner_of_record` | string | required | — | Current deeded owner (denormalized latest deed grantee). |
| `last_assessor_update` | date | ISO 8601 | — | Freshness of assessor attributes. |
| `record_status` | enum | `active`, `historic`, `merged` | `active` | Merged/historic parcels remain addressable for index integrity. |

### 3.2 `party`
Owners of record, claimants, respondents, surveyors, and agents attached to a parcel or a record. Mirrors Accela "owner" and "contact" sub-objects on a record ([Accela Records](https://developer.accela.com/docs/construct-api-records.html)) and Regrid enhanced ownership (multiple owner names, mailing addresses, entity type).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `party_id` | string | PK | — | — |
| `parcel_id` | string | FK → `parcel`, required | — | Parcel this party attaches to. |
| `party_role` | enum | `owner_of_record`, `co_owner`, `claimant`, `respondent_owner`, `agent`, `attorney`, `surveyor` | — | Role in the parcel file or dispute. |
| `party_type` | enum | `individual`, `organization` | — | Mirrors Regrid's "multiple owner names … entity-type fields". |
| `full_name` | string | required | — | Display name. |
| `organization_name` | string | required if `party_type=organization` | `null` | — |
| `mailing_address_line1` | string | required | — | Owner mailing address. |
| `mailing_city` / `mailing_state` / `mailing_postal_code` | string | state 2 chars | — | — |
| `email` | string (email) | optional, format-checked | `null` | Contact channel. |
| `phone` | string | optional, E.164 or `NNN-NNN-NNNN` | `null` | — |
| `source` | enum | `deed_index`, `assessor_roll`, `complaint_submitter`, `permit_applicant` | — | Provenance of the party row. |
| `deed_reference` | string | FK → `recorded_document.instrument_number`, optional | `null` | Instrument that vested this owner. |
| `active` | boolean | — | `true` | Historical owners kept with `false`. |

### 3.3 `recorded_document`
An immutable recorder-assigned instrument. **Append-only**: corrections are new instruments, never edits ([Delaware County, OH Recorder](https://recorder.co.delaware.oh.us/records-search-page/); PRIA indexing practice records document type, recording date, book/page/doc #, grantee/grantor — [PRIA & MISMO standards](https://www.hitechbpo.com/blog/property-record-data-standards-pria-mismo.php)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `instrument_number` | string | PK, immutable | — | Unique number assigned by the recorder to every recorded document. |
| `book` / `page` | string | optional | `null` | Legacy book/page index reference. |
| `document_type` | enum | see Reference Data 6.2 | — | Indexed instrument type. |
| `recording_date` | date | required, immutable, not future | — | Date of recording. |
| `parcel_id` / `parcel_number` | string | required | — | Primary parcel indexed from the document. |
| `grantor` / `grantee` | array[string] | required for conveyances | `[]` | Indexed conveying parties. |
| `legal_description` | text | required for conveyances/plats | — | Description as indexed. |
| `surveyor_name` | string | required if `document_type` ∈ {SURVEY, PLAT types, EASEMENT PLAT, EXHIBIT PLAT} | `null` | Licensed surveyor of record. |
| `surveyor_license_number` | string | required with `surveyor_name` | `null` | State registration number. |
| `survey_date` | date | required with `surveyor_name`, ≤ `recording_date` | `null` | Date the survey was performed. |
| `page_count` | integer | ≥ 1 | 1 | — |
| `consideration_amount` | number | ≥ 0, optional | `null` | Transfer consideration where stated. |
| `image_url` | string (uri) | required | — | Scanned image of the recorded instrument. |
| `status` | enum | `recorded`, `corrected`, `released`, `superseded`, `vacated` | `recorded` | Lifecycle. |
| `correcting_instrument_number` | string | FK → `recorded_document`, optional | `null` | Points to the instrument that corrects/releases this one. |

### 3.4 `attachment`
An uploaded survey exhibit, dated boundary photograph, or piece of complaint correspondence, attached to a parcel, complaint, inspection, permit, or notice. Field set is the Accela document model (`category`, `group`, `entityId`, `entityType`, `fileName`, `size`, `source`, `status`, `statusDate`, `uploadedBy`, `uploadedDate`, `virtualFolders`, `publicVisible`) plus dispute-specific capture metadata ([Accela Documents API](https://developer.accela.com/docs/api_reference/api-documents.html)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `attachment_id` | string | PK | — | — |
| `entity_type` | enum | `parcel`, `complaint`, `inspection`, `permit`, `notice`, `recorded_document` | — | Accela `entityType`. |
| `entity_id` | string | required | — | Accela `entityId`. |
| `document_group` | enum | `SURVEY`, `PHOTOGRAPH`, `CORRESPONDENCE`, `NOTICE`, `PERMIT`, `DEED`, `APPLICATION` | — | Accela `group`. |
| `document_category` | string | required | — | Finer category within the group. |
| `attachment_kind` | enum | `survey_exhibit`, `boundary_photograph`, `complaint_correspondence`, `recorded_plat_image`, `notice_image`, `permit_plan` | — | Dispute-specific kind driving conditional fields. |
| `file_name` | string | required, ≤ 255 chars | — | Original file name. |
| `content_type` | enum | `application/pdf`, `image/jpeg`, `image/png`, `image/tiff`, `image/heic` | — | Validated on upload. |
| `size_bytes` | integer | 1 .. 26,214,400 (25 MB) | — | Accela `size`. |
| `sha256` | string | 64 hex chars | — | Dedupe/integrity. |
| `virtual_folder` | string | optional | `/parcels/{parcel_id}` | Accela `virtualFolders` — organizes uploads. |
| `uploaded_by` | string | required | — | Account id. |
| `uploaded_date` | datetime | default server time | now | Accela `uploadedDate`. |
| `status` | enum | `pending`, `accepted`, `rejected` | `pending` | Clerk review of evidence. |
| `status_date` | datetime | — | now | Accela `statusDate`. |
| `rejection_reason` | string | required if `status=rejected` | `null` | — |
| `public_visible` | boolean | — | `false` | Accela `publicVisible`; governs neighbour visibility. |
| `title_viewable` | boolean | — | `true` | Accela `titleViewable` privilege model. |
| `downloadable` | boolean | — | `true` | Accela `downloadable`. |
| `deletable` | boolean | — | `true` until linked to a filed complaint | Accela `deletable`. |
| `captured_at` | datetime | **required** when `attachment_kind=boundary_photograph`; ≤ now; ISO 8601 with `Z` or `±HH:MM` | `null` | The *dated* photograph — w3 datetime format per Open311. |
| `capture_latitude` / `capture_longitude` | number | optional, WGS84 | `null` | GPS of the photo. |
| `capture_bearing_deg` | number | 0 ≤ x < 360, optional | `null` | Compass bearing photographed along. |
| `survey_type` | enum | `ALTA_NSPS_LAND_TITLE`, `BOUNDARY`, `TOPOGRAPHIC`, `LOT_LINE_ADJUSTMENT`, `RECORD_OF_SURVEY`, `MONUMENT_RETRACEMENT` | `null` | Required when `attachment_kind=survey_exhibit`. ALTA/NSPS surveys must establish or retrace boundaries and corners ([ALTA/NSPS Standards](https://nsps.us.com/page/2026ALTA)). |
| `surveyor_license` | string | required when `attachment_kind=survey_exhibit` | `null` | — |
| `survey_date` | date | required when `attachment_kind=survey_exhibit` | `null` | — |
| `correspondence_direction` | enum | `inbound`, `outbound` | `null` | Required for correspondence. |
| `correspondence_date` | date | required for correspondence, not future | `null` | Date of the letter/email. |
| `correspondent_name` | string | required for correspondence | `null` | Who sent/received. |
| `description` | text | ≤ 2000 chars | `null` | Free-form caption. |

### 3.5 `permit`
A development/land-use permit on a parcel — read for the **neighbouring** parcel to explain an encroachment (a fence permit, a grading permit, a right-of-way permit). Modelled on Accela permit record types ([Accela Records](https://developer.accela.com/docs/construct-api-records.html)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `permit_id` | string | PK | — | — |
| `permit_number` | string | required, unique | — | Agency-issued permit number. |
| `parcel_id` / `parcel_number` | string | required | — | Permitted parcel. |
| `record_type` | enum | `BUILDING_PERMIT`, `GRADING_PERMIT`, `FENCE_PERMIT`, `ENCROACHMENT_PERMIT`, `RIGHT_OF_WAY_PERMIT`, `ZONING_VARIANCE`, `SITE_PLAN`, `DEMOLITION_PERMIT`, `LOT_LINE_ADJUSTMENT` | — | Accela record type. |
| `description` | text | required | — | Scope description. |
| `scope_structures` | array[enum] | values from 6.7 | `[]` | Structures that can encroach (fence, retaining wall, driveway approach, utility line, accessory structure, grading). |
| `applicant_name` | string | required | — | — |
| `applied_date` | date | required, ≤ now | — | — |
| `issued_date` | date | optional | `null` | — |
| `expiration_date` | date | optional, > `issued_date` | `null` | — |
| `finaled_date` | date | optional | `null` | — |
| `status` | enum | `applied`, `under_review`, `issued`, `inspection_pending`, `finaled`, `expired`, `revoked`, `withdrawn` | `applied` | — |
| `public_visible` | boolean | — | `true` | Accela `publicVisible`. |

### 3.6 `notice_record`
A notice of violation, encroachment notice, cease-and-desist direction, abatement order, or recorded notice — read for the neighbour's side of the line, and generated by the portal after an adverse inspection. Status vocabulary follows code-enforcement practice (complaint → inspection → notice of violation → compliance/re-inspection → abatement/legal → closure) ([Baltimore County Code Enforcement](https://www.baltimorecountymd.gov/departments/pai/code-enforcement)) and Open311's `status_notes` explanation-of-state-change ([Open311](https://wiki.open311.org/GeoReport_v2/)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `notice_id` | string | PK | — | — |
| `notice_number` | string | required, unique | — | — |
| `parcel_id` / `parcel_number` | string | required | — | Parcel the notice burdens. |
| `notice_type` | enum | `NOTICE_OF_VIOLATION`, `ENCROACHMENT_NOTICE`, `CORRECTION_NOTICE`, `CEASE_AND_DESIST`, `ABATEMENT_ORDER`, `RECORDED_LIEN_NOTICE`, `COURT_SUMMONS` | — | — |
| `issued_by` | string | required | — | Issuing agency/unit. |
| `issued_date` | date | required, ≤ now | — | — |
| `violation_description` | text | required | — | — |
| `code_section` | string | required | — | Cited ordinance section. |
| `related_complaint_id` | string | FK → `complaint`, optional | `null` | Case that generated it. |
| `related_permit_id` | string | FK → `permit`, optional | `null` | — |
| `compliance_due_date` | date | required, > `issued_date` | `issued_date + 30d` | Correction deadline. |
| `served_method` | enum | `personal_service`, `certified_mail`, `first_class_mail`, `posting`, `email` | `certified_mail` | — |
| `status` | enum | `issued`, `served`, `acknowledged`, `compliance_received`, `reinspection_pending`, `violation_upheld`, `abated`, `referred_to_legal`, `vacated`, `closed` | `issued` | — |
| `status_date` | datetime | — | now | — |
| `status_notes` | text | required when `status` ∈ {`referred_to_legal`, `closed`, `vacated`} | `null` | Open311-style explanation of state change. |
| `document_id` | string | FK → `attachment`, optional | `null` | Scanned notice image. |
| `public_visible` | boolean | — | `true` | Only public-visible notices are readable on parcels the caller does not own. |

### 3.7 `complaint_type` (Open311 service)
The catalogue of filable service types ([Open311 GET Service List](https://wiki.open311.org/GeoReport_v2/)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `service_code` | string | PK | — | Unique identifier for the service request type. |
| `service_name` | string | required | — | Human-readable name. |
| `description` | text | required | — | Brief description. |
| `group` | string | required | `property_disputes` | Category grouping several service types. |
| `metadata` | boolean | — | `true` | Whether a Service Definition call is required. |
| `type` | enum | `realtime`, `batch`, `blackbox` | `realtime` | ID returned immediately on submit. |
| `keywords` | string | comma-separated | — | Synonyms for search. |
| `active` | boolean | — | `true` | — |
| `intake_window_id` | string | FK → `intake_window`, required | — | Governing intake window. |
| `required_document_groups` | array[enum] | subset of `document_group` | `["SURVEY","PHOTOGRAPH"]` | Evidence mandatory before submit. |
| `sla_days` | integer | 1..30 | `10` | Drives `expected_datetime`. |

### 3.8 `complaint_attribute_def` (Open311 service definition attribute)
[Open311 GET Service Definition](https://wiki.open311.org/GeoReport_v2/): `variable`, `code`, `datatype`, `required`, `datatype_description`, `order`, `description`, `values[{key,name}]`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `service_code` | string | FK → `complaint_type` | — | Owning service. |
| `code` | string | PK with `service_code` | — | Attribute identifier used as `attribute[code]=value`. |
| `datatype` | enum | `string`, `number`, `datetime`, `text`, `singlevaluelist`, `multivaluelist` | — | Input control type. |
| `variable` | boolean | — | `true` | `true` = user input needed. |
| `required` | boolean | — | — | Required to submit. |
| `order` | integer | ≥ 1, unique per service | — | Display order. |
| `description` | text | required | — | Instructions to the filer. |
| `datatype_description` | string | optional | `null` | — |
| `values` | array[{`key`,`name`}] | required for list datatypes | `[]` | Allowed options. |

### 3.9 `complaint` (case / service request)
The filed boundary-encroachment case. Open311 response fields are carried verbatim; code-enforcement stage is layered on `status` + `status_notes` ([Open311](https://wiki.open311.org/GeoReport_v2/); Accela record = main transactional object with address/parcel/owner/document sub-objects — [Accela Records](https://developer.accela.com/docs/construct-api-records.html)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `complaint_id` | string | PK, Open311 `service_request_id`, generated | — | Returned immediately (`type=realtime`). |
| `service_code` / `service_name` | string | required | — | From `complaint_type`. |
| `jurisdiction_id` | string | required | `meridiancounty.gov` | — |
| `subject_parcel_id` / `subject_parcel_number` | string | required, must exist | — | Claimant's parcel. |
| `respondent_parcel_id` / `respondent_parcel_number` | string | required, must be adjacent to subject | — | Neighbouring parcel. |
| `address_string` | string | required if no `lat`/`long` (most specific → most general) | — | Complaint location. |
| `address_id` | string | optional internal address id | `null` | — |
| `lat` / `long` | number | required if no `address_string`; WGS84 | — | — |
| `description` | text | required, ≤ 4000 chars, no HTML/code | — | Full narrative; Open311 hard limit. |
| `media_url` | string (uri) | optional; must resolve to an accepted `attachment` | `null` | URL to media associated with the request. |
| `attributes` | map[string,string\|number\|datetime\|array] | must satisfy required defs | `{}` | `attribute[code]=value` pairs. |
| `status` | enum | `open`, `closed` | `open` | Open311 status. |
| `case_stage` | enum | see 6.4 | `complaint_received` | Code-enforcement workflow stage. |
| `status_notes` | text | required when `status=closed` or `case_stage` changes | `null` | Explanation of the state change. |
| `agency_responsible` | string | — | `Land Records & Code Enforcement Division` | — |
| `service_notice` | text | — | — | Action expected to fulfil the request. |
| `requested_datetime` | datetime | ISO 8601 w3, timezone required | now | When filed. |
| `updated_datetime` | datetime | = closure time when `status=closed` | now | Last modified. |
| `expected_datetime` | datetime | `requested_datetime + sla_days` | derived | Expected fulfilment. |
| `closed_datetime` | datetime | required when `status=closed` | `null` | — |
| `submitter_name` / `submitter_email` / `submitter_phone` | string | at least one contact required | — | Open311 `first_name`+`last_name`, `email`, `phone`. |
| `account_id` | string | optional | `null` | Open311 account id. |
| `public_visible` | boolean | — | `false` | If `false`, respondent-side fields are redacted. |
| `duplicate_of_complaint_id` | string | FK → `complaint`, optional | `null` | Set when deduplicated. |

### 3.10 `inspection` (inspector site visit)
Modelled directly on Accela's inspection model and lifecycle ([Accela Inspections API](https://developer.accela.com/docs/api_reference/api-inspections.html)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `inspection_id` | string | PK, generated | — | — |
| `complaint_id` | string | FK → `complaint`, required | — | Owning case/record. |
| `type` | enum | see 6.5 | `BOUNDARY_ENCROACHMENT_SITE_VISIT` | Accela inspection `type`. |
| `inspector_id` / `inspector_full_name` | string | required | — | Assigned inspector. |
| `district_id` | string | required, must match parcel district | — | Accela `inspectionDistrict`. |
| `status` | enum | `Pending`, `Scheduled`, `In Progress`, `Completed`, `Canceled` | `Pending` | Accela `status`. |
| `category` | string | — | `Insp Scheduled` when scheduled | Accela sets status "Scheduled" and category "Insp Scheduled" on schedule. |
| `schedule_date` | date | within slot horizon | — | Accela `scheduleDate`. |
| `schedule_start_time` / `schedule_end_time` | string | `HH:MM:ss` | — | Accela `scheduleStartTime`/`scheduleEndTime`. |
| `schedule_start_ampm` / `schedule_end_ampm` | enum | `AM`, `PM` | — | Accela AMPM fields. |
| `completed_date` / `completed_time` | datetime/string | required when `status=Completed` | `null` | — |
| `result_type` | enum | `Approved`, `Denied`, `Informational` | `null` | Accela's three result types. |
| `result_comment` | text | required with `result_type` | `null` | Accela `resultComment`. |
| `major_violation` | integer | ≥ 0 | `0` | Accela `majorViolation`; > 0 on a Denied result triggers a notice. |
| `required_inspection` | enum | `Y`, `N` | `Y` | Accela `requiredInspection`. |
| `latitude` / `longitude` | number | WGS84 | parcel centroid | Accela inspection coordinates. |
| `surveyor_present` | boolean | — | `false` | Whether a licensed surveyor attended. |

### 3.11 `inspection_slot` (read-only, derived)
Availability objects shaped from Accela `checkAvailability`: each inspector returns `availableDates[]`, each with `date` and `times[{startTime,endTime,startDate,endDate}]` ([Accela Inspections API](https://developer.accela.com/docs/api_reference/api-inspections.html)).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `slot_id` | string | PK | — | — |
| `type` | enum | see 6.5 | — | Inspection type. |
| `inspector_id` | string | required | — | Accela `inspectorId`. |
| `district_id` | string | required | — | — |
| `date` | date | `today + min_days_out` .. `today + slot_horizon_days` | — | Within the 4-week horizon. |
| `start_time` / `end_time` | string | `HH:MM:ss` | — | Accela `times[]`. |
| `available` | boolean | — | `true` | Recomputable; false once booked. |

### 3.12 `intake_window`
The published intake rules for a service and the scheduling policy — the portal's analogue of the Civic Platform inspection calendar's **Schedule Cut-off Time** and **Schedule Number of Days Out** fields ([Accela Inspections API](https://developer.accela.com/docs/api_reference/api-inspections.html), `availableDates` note).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `window_id` | string | PK | — | e.g. `BNDRY-ENC-2026Q3`. |
| `service_code` | string | FK → `complaint_type` | — | — |
| `opens_at` / `closes_at` | datetime | ISO 8601, `closes_at > opens_at` | — | Overall filing window. |
| `days_of_week` | array[integer] | 1=Mon .. 7=Sun | `[1,2,3,4,5]` | Counter days. |
| `daily_start_time` / `daily_end_time` | string | `HH:MM` local | `08:00` / `17:00` | Daily counter hours. |
| `slot_horizon_days` | integer | 1..31 | `28` | Site-visit booking horizon = four weeks; matches Accela's ≤31-day availability range. |
| `schedule_cutoff_hours` | integer | ≥ 0 | `24` | Minimum lead time before a visit. |
| `min_days_out` / `max_days_out` | integer | ≥ 0 / ≤ `slot_horizon_days` | `1` / `28` | Accela "Schedule Number of Days Out". |
| `capacity_per_day` | integer | ≥ 1 | `6` | Site visits per inspector per day. |
| `required_document_groups` | array[enum] | — | `["SURVEY","PHOTOGRAPH"]` | — |

### 3.13 `inspector`

| field | type | constraints | default | description |
|---|---|---|---|---|
| `inspector_id` | string | PK | — | Accela inspector id. |
| `full_name` | string | required | — | — |
| `district_id` | string | required | — | Coverage district. |
| `inspection_types` | array[enum] | non-empty | — | Types this inspector may perform. |
| `license_number` | string | optional | `null` | Surveyor/engineering registration where held. |
| `active` | boolean | — | `true` | — |

## 4. Tools

### Discovery & parcel-file review

**1. `search_parcels`** — *Use case: locate the parcel file.*
Params: `apn` (string, optional), `address` (string, optional), `owner_name` (string, optional), `lat`/`long` (number, optional), `radius_m` (integer, default `0`), `path_prefix` (string, e.g. `/us/tx/dallas`, optional), `limit` (integer, default `20`, range 1–1000). At least one of `apn|address|owner_name|lat+long` required.
Behavior: mirrors Regrid's APN, address, owner-name, and point lookups; `path_prefix` restricts to a `/country/state/county` context ([Regrid Endpoint Overview](https://support.regrid.com/docs/api-endpoint-overview)).
Returns: GeoJSON `FeatureCollection` of parcel features with `headline`, `path`, `ll_uuid`, `properties.fields`, `score`.
Errors: `400 MISSING_SEARCH_CRITERION`, `400 AMBIGUOUS_ADDRESS` (multiple counties match — include `path_prefix`), `401 UNAUTHORIZED`.

**2. `get_parcel`** — *Use case: read the parcel file header.*
Params: `parcel_id` (string, required) or `ll_uuid` (string).
Behavior: returns the full parcel record including boundary geometry, legal description, acreage, zoning, owner of record, and `context` for further searches.
Returns: single parcel entity + `adjacent_parcel_count`.
Errors: `404 PARCEL_NOT_FOUND`, `400 INVALID_GEOMETRY_ID`.

**3. `list_parcel_owners`** — *Use case: establish who is on the deed.*
Params: `parcel_id` (required), `role_filter` (array[enum], optional), `include_inactive` (boolean, default `false`).
Returns: array of `party` rows with `source` and `deed_reference`.
Errors: `404 PARCEL_NOT_FOUND`.

**4. `list_adjacent_parcels`** — *Use case: find the respondent parcel.*
Params: `parcel_id` (required), `shared_boundary_only` (boolean, default `true`), `limit` (integer, default `10`).
Behavior: polygon-adjacency search over the parcel index (Regrid area/point search over the same jurisdiction).
Returns: array of `{parcel_id, parcel_number, headline, owner_of_record, shared_boundary_length_m, shared_boundary_wkt}`.
Errors: `404 PARCEL_NOT_FOUND`, `409 GEOMETRY_UNAVAILABLE`.

**5. `list_recorded_documents`** — *Use case: pull the deed and the recorded survey plan.*
Params: `parcel_id` (required), `document_type` (array[enum], optional), `recorded_from`/`recorded_to` (date, optional), `limit` (integer, default `50`).
Behavior: returns recorder index entries for the parcel, newest first ([PRIA indexing fields](https://www.hitechbpo.com/blog/property-record-data-standards-pria-mismo.php)).
Returns: array of `recorded_document` summaries with `instrument_number`, `document_type`, `recording_date`, `book`, `page`, `page_count`, `image_url`.
Errors: `404 PARCEL_NOT_FOUND`, `400 INVALID_DATE_RANGE`.

**6. `get_recorded_document`** — *Use case: read the instrument of record.*
Params: `instrument_number` (required).
Returns: full `recorded_document`, plus `grantor`, `grantee`, `legal_description`, `surveyor_name`, `survey_date`, and `linked_attachments`.
Errors: `404 INSTRUMENT_NOT_FOUND`.

**7. `list_parcel_attachments`** — *Use case: review survey exhibits, dated photographs, prior correspondence.*
Params: `entity_type` (enum, required), `entity_id` (required), `document_group` (array[enum], optional), `attachment_kind` (array[enum], optional), `accepted_only` (boolean, default `false`), `limit` (integer, default `50`).
Returns: array of `attachment` metadata (never binary), newest first, `has_thumbnail` flag.
Errors: `404 ENTITY_NOT_FOUND`, `403 TITLE_NOT_VIEWABLE`.

**8. `get_attachment`** — *Use case: open one exhibit.*
Params: `attachment_id` (required), `thumbnail` (boolean, default `false`).
Returns: full `attachment` metadata + `download_url`/`thumbnail_url` (Accela `download` and `thumbnail` operations).
Errors: `404 ATTACHMENT_NOT_FOUND`, `403 DOWNLOAD_NOT_ALLOWED`.

**9. `list_parcel_permits`** — *Use case: check the neighbour's permit history.*
Params: `parcel_id` (required), `status` (array[enum], optional), `record_type` (array[enum], optional), `issued_from`/`issued_to` (date, optional).
Behavior: returns permits on the parcel. If the caller is not the parcel's owner and no `public_visible` complaint links the caller to it, `public_visible=false` fields are redacted to `null` and `redacted: true` is set.
Returns: array of `permit` summaries.
Errors: `404 PARCEL_NOT_FOUND`, `403 PARCEL_ACCESS_DENIED` (parcel marked non-public).

**10. `list_parcel_notices`** — *Use case: check the neighbour's notice records.*
Params: `parcel_id` (required), `notice_type` (array[enum], optional), `status` (array[enum], optional), `issued_from`/`issued_to` (date, optional).
Returns: array of `notice_record` entries with the same redaction rule.
Errors: `404 PARCEL_NOT_FOUND`.

**11. `get_notice_record`** — *Use case: read one notice's terms and deadline.*
Params: `notice_id` (required).
Returns: full `notice_record` + `linked_complaint` summary + `linked_permit` summary.
Errors: `404 NOTICE_NOT_FOUND`, `403 NOTICE_NOT_PUBLIC`.

### Complaint catalogue & intake rules

**12. `list_complaint_types`** — *Use case: see what can be filed.*
Params: `group` (string, optional), `active_only` (boolean, default `true`).
Returns: `services[]` with `service_code`, `service_name`, `description`, `metadata`, `type`, `keywords`, `group` — the Open311 Service List contract.
Errors: `400 JURISDICTION_NOT_FOUND`.

**13. `get_complaint_type`** — *Use case: learn the required attributes for a service.*
Params: `service_code` (required).
Behavior: only meaningful when the service's `metadata` is `true`; returns the attribute definitions.
Returns: `service_definition` with `service_code` and `attributes[]` (`variable`, `code`, `datatype`, `required`, `datatype_description`, `order`, `description`, `values[]`).
Errors: `404 SERVICE_CODE_NOT_FOUND`, `400 SERVICE_CODE_NOT_PROVIDED`.

**14. `get_intake_calendar`** — *Use case: confirm the intake window and the site-visit horizon.*
Params: `service_code` (required), `weeks_ahead` (integer, default `4`, range 1–4).
Behavior: returns the window's open/close instants, daily counter hours, current `is_open` flag with `next_open_datetime` when closed, and per-day site-visit capacity across the requested horizon. Cut-off and days-out policy is applied here so `list_inspection_slots` never returns a slot the calendar would reject.
Returns: `window` object, `is_open`, `next_open_datetime`, `horizon_days`, `days[]` with `{date, day_of_week, counter_open, slots_available, slots_booked}`.
Errors: `404 SERVICE_CODE_NOT_FOUND`, `400 WEEKS_OUT_OF_RANGE`.

### Evidence attachment

**15. `attach_survey_exhibit`** — *Use case: attach a survey exhibit.*
Params: `entity_type` (required), `entity_id` (required), `file_name` (string, required), `content_type` (enum, required), `size_bytes` (integer, required), `sha256` (required), `survey_type` (enum, required), `surveyor_license` (string, required), `survey_date` (date, required), `description` (text, optional), `virtual_folder` (string, optional).
Behavior: validates type/size, stores as `document_group=SURVEY`, `attachment_kind=survey_exhibit`, `status=pending`, and links to the entity (Accela `POST /v4/records/{recordId}/documents`).
Returns: created `attachment` with `attachment_id`, `status`, `uploaded_date`.
Errors: `413 FILE_TOO_LARGE`, `415 UNSUPPORTED_MEDIA_TYPE`, `409 DUPLICATE_SHA256`, `400 MISSING_SURVEYOR_LICENSE`, `409 ENTITY_LOCKED` (recorded-document attachments are read-only).

**16. `attach_boundary_photograph`** — *Use case: attach a dated boundary photograph.*
Params: `entity_type`, `entity_id`, `file_name`, `content_type`, `size_bytes`, `sha256` (all required), `captured_at` (datetime, **required**, ISO 8601 with timezone), `capture_latitude`/`capture_longitude` (optional), `capture_bearing_deg` (optional), `description` (optional).
Behavior: `document_group=PHOTOGRAPH`, `attachment_kind=boundary_photograph`.
Returns: created `attachment`.
Errors: `400 MISSING_CAPTURE_DATE`, `400 CAPTURE_DATE_IN_FUTURE`, `400 INVALID_DATETIME_FORMAT` (must be w3 ISO 8601 with `Z`/offset), `413 FILE_TOO_LARGE`.

**17. `attach_correspondence`** — *Use case: attach prior complaint correspondence.*
Params: `entity_type`, `entity_id`, `file_name`, `content_type`, `size_bytes`, `sha256`, `correspondence_direction` (enum, required), `correspondence_date` (date, required), `correspondent_name` (string, required), `description` (optional).
Returns: created `attachment` with `document_group=CORRESPONDENCE`.
Errors: `400 MISSING_CORRESPONDENCE_DATE`, `400 CORRESPONDENCE_DATE_IN_FUTURE`, `413 FILE_TOO_LARGE`.

**18. `delete_attachment`** — *Use case: recovery — retract a mis-uploaded exhibit before filing.*
Params: `attachment_id` (required), `reason` (string, required when `deletable=false`).
Behavior: permitted only while `deletable=true` (i.e. not yet referenced by a filed complaint or a recorded document); otherwise returns a conflict and directs the caller to file a superseding supplement.
Returns: `{deleted: true, attachment_id}`.
Errors: `409 ATTACHMENT_LOCKED`, `403 DELETE_NOT_ALLOWED`.

### Complaint lifecycle

**19. `file_complaint`** — *Use case: file the boundary-encroachment complaint.*
Params: `service_code` (required); `subject_parcel_id` (required); `respondent_parcel_id` (required); `address_string` (required if no `lat`/`long`); `lat`, `long` (required if no `address_string`); `description` (required, ≤ 4000 chars); `attributes` (map, required keys per definition); `media_url` (optional); `submitter_name`, `submitter_email`, `submitter_phone` (at least one required); `account_id` (optional).
Behavior: (1) validates the intake window is open; (2) validates parcel existence and adjacency; (3) validates required document groups are already attached to the subject parcel; (4) validates required attributes and datatypes; (5) deduplicates; (6) creates the complaint as `status=open`, `case_stage=complaint_received`, sets `requested_datetime`, `updated_datetime`, `expected_datetime = requested + sla_days`, `service_notice`, and returns the id immediately (`type=realtime`).
Returns: `[{service_request_id, service_notice, account_id}]` (Open311 POST contract).
Errors:
- `400 INTAKE_WINDOW_CLOSED` (include `next_open_datetime`)
- `400 INTAKE_HOURS_CLOSED` (outside `daily_start_time`..`daily_end_time`)
- `404 PARCEL_NOT_FOUND`
- `409 PARCEL_NOT_ADJACENT`
- `409 MISSING_REQUIRED_EVIDENCE` (lists missing `document_group`s)
- `400 MISSING_REQUIRED_ATTRIBUTE` (lists attribute `code`s)
- `400 DESCRIPTION_TOO_LONG` (> 4000)
- `400 MISSING_LOCATION` (no `address_string`, `lat`/`long`, or `address_id`)
- `400 INVALID_MEDIA_URL` (URL does not resolve to an accepted attachment)
- `409 DUPLICATE_COMPLAINT` (returns `duplicate_of_complaint_id`)

**20. `get_complaint`** — *Use case: check case status.*
Params: `complaint_id` (required).
Returns: Open311 single-request shape — `service_request_id`, `status`, `status_notes`, `service_name`, `service_code`, `description`, `agency_responsible`, `service_notice`, `requested_datetime`, `updated_datetime`, `expected_datetime`, `address`, `address_id`, `zipcode`, `lat`, `long`, `media_url` — plus portal extensions `case_stage`, `subject_parcel_number`, `respondent_parcel_number`, `attributes`, `latest_inspection`, `linked_notices`.
Errors: `404 COMPLAINT_NOT_FOUND`, `400 JURISDICTION_NOT_PROVIDED`.

**21. `list_complaints`** — *Use case: review and deduplicate cases.*
Params: `parcel_id` (optional), `service_code` (optional, repeatable), `status` (optional, repeatable), `start_date`/`end_date` (datetime, **span ≤ 90 days**, default most recent 90 days), `limit` (default `1000`).
Behavior: Open311 "short, paginated, 90-day window" semantics.
Returns: `[{service_request_id, status, status_notes, service_name, service_code, description, agency_responsible, service_notice, requested_datetime, updated_datetime, expected_datetime, address, address_id, zipcode, lat, long, media_url}]`.
Errors: `400 DATE_RANGE_TOO_LARGE`, `400 INVALID_DATE_FORMAT`.

**22. `add_complaint_note`** — *Use case: record a material case fact (e.g. neighbour removed the fence).*
Params: `complaint_id` (required), `note` (text, required, ≤ 2000 chars), `note_type` (enum `party_statement`, `clerk_note`, `respondent_response`, default `clerk_note`), `media_attachment_ids` (array[string], optional).
Behavior: appends to the case timeline, bumps `updated_datetime`, sets `status_notes`.
Returns: updated `complaint` summary.
Errors: `404 COMPLAINT_NOT_FOUND`, `409 CASE_CLOSED`.

**23. `withdraw_complaint`** — *Use case: recovery — withdraw before any site visit occurs.*
Params: `complaint_id` (required), `reason` (string, required).
Behavior: permitted only while `status=open` and no `inspection` with `status ∈ {In Progress, Completed}` exists; cancels any `Scheduled` inspection and sets `status=closed`, `case_stage=closed_withdrawn`, `status_notes=reason`, `closed_datetime`.
Returns: updated `complaint`.
Errors: `409 INSPECTION_ALREADY_CONDUCTED`, `409 CASE_CLOSED`.

### Site-visit scheduling

**24. `list_inspection_slots`** — *Use case: find a site-visit time in the next four weeks.*
Params: `complaint_id` (optional), `type` (enum, optional), `district_id` (string, optional), `inspector_id` (string, optional), `start_date` (date, optional, default today), `end_date` (date, optional, default `start_date + slot_horizon_days`), `limit` (default `200`).
Behavior: returns only dates in the current/next month window as Accela does, within `start_date + min_days_out` .. `today + slot_horizon_days` (≤ 31 days), and ≥ `now + schedule_cutoff_hours`; grouped by inspector and date with time ranges.
Returns: `[{inspector_id, inspector_full_name, district_id, availableDates:[{date, times:[{startTime, endTime, startDate, endDate}]}]}]`.
Errors: `400 DATE_RANGE_TOO_LARGE` (span > 31 days), `404 COMPLAINT_NOT_FOUND`, `403 TYPE_NOT_INSPECTABLE`.

**25. `book_inspection`** — *Use case: book the inspector site visit.*
Params: `complaint_id` (required), `type` (required), `inspector_id` (required), `district_id` (required), `schedule_date` (date, required), `schedule_start_time` (string, required), `schedule_end_time` (string, optional), `request_comment` (text, optional), `requestor_name`, `requestor_phone` (optional), `latitude`/`longitude` (optional, default parcel centroid).
Behavior: validates the slot is available and policy-compliant, creates the inspection, sets `status=Scheduled` and `category=Insp Scheduled`, atomically marks the slot unavailable, advances `case_stage` to `inspection_scheduled`, and bumps complaint `updated_datetime`.
Returns: created `inspection` record.
Errors: `409 SLOT_UNAVAILABLE`, `400 SCHEDULE_CUTOFF_PASSED`, `400 DATE_OUTSIDE_HORIZON`, `409 INSPECTION_ALREADY_OPEN` (one open visit per complaint), `400 INSPECTOR_TYPE_MISMATCH`, `404 COMPLAINT_NOT_FOUND`.

**26. `reschedule_inspection`** — *Use case: move a booked visit.*
Params: `inspection_id` (required), `schedule_date` (date, required), `schedule_start_time`/`schedule_end_time` (required), `inspector_id` (optional), `request_comment` (optional).
Behavior: releases the old slot and books the new one in a single transaction; keeps `status=Scheduled`.
Returns: updated `inspection`.
Errors: `409 SLOT_UNAVAILABLE`, `400 SCHEDULE_CUTOFF_PASSED` (inside the cut-off before the existing start), `409 INSPECTION_FINISHED`, `400 DATE_OUTSIDE_HORIZON`.

**27. `cancel_inspection`** — *Use case: recovery — cancel a booked visit.*
Params: `inspection_id` (required), `reason` (string, required).
Behavior: permitted only before the cut-off; frees the slot; sets `status=Canceled`; complaint `case_stage` returns to `under_review`.
Returns: `[{code, id, isSuccess, message}]` (Accela multi-delete result shape).
Errors: `400 SCHEDULE_CUTOFF_PASSED`, `409 INSPECTION_FINISHED`, `404 INSPECTION_NOT_FOUND`.

**28. `get_inspection`** — *Use case: verify the inspection effect.*
Params: `inspection_id` (required), or `complaint_id` (required) to list all visits for a case.
Returns: full `inspection` with `status`, `category`, schedule fields, `completed_date`/`completed_time`, `result_type`, `result_comment`, `major_violation`, `surveyor_present`, plus `generated_notice_id` when a Denied+major-violation result spawned a notice.
Errors: `404 INSPECTION_NOT_FOUND`, `400 INSPECTION_ID_OR_COMPLAINT_ID_REQUIRED`.

**Representative source operations deliberately excluded as redundant or peripheral:** Accela `Get All Record Votes` / `votes/summary`, `Update Record`/`Delete Records`, `Records/Costs`, `Records/Fees`, `Records/Invoices`, `Records/Payments`, `Records/TrustAccounts`, `Records/Professionals`, `Records/WorkflowTasks` (internal back-office), `Records/Assets`, every `CustomForms`/`CustomTables` metadata getter, `DocumentReview` check-in/comments (third-party review integration), `Get Image Document Thumbnail` beyond `get_attachment(thumbnail=true)`, the whole `records/describe/create` + `initialize`/`finalize` partial-record dance (the portal submits atomically), Accela `Delete Inspections` (superseded by `cancel_inspection`), Regrid `/parcels/typeahead`, `/parcels/query`, `/parcels/area` (folded into `search_parcels` + `list_adjacent_parcels`), `/usage`, `/usage/detailed`, `/verse`, `/report`, all `/schemas/*`, and Open311 `GET service_request_id from a token` (the portal is `type=realtime`, so no token is ever returned) and the `batch`/`blackbox` service types.

## 5. State & Rules

**5.1 Complaint state machine**

1. `open` / `complaint_received` — created by `file_complaint`; `service_notice` states the expected action ("The Division will inspect and require the responsible party to correct within 21 days and/or issue a Notice of Violation") — the Open311 `service_notice` convention.
2. `open` / `under_review` — evidence reviewed; any attachment may be `pending → accepted | rejected`; a rejected required group blocks step 3 and raises `409 MISSING_REQUIRED_EVIDENCE` on the next booking attempt.
3. `open` / `inspection_scheduled` — set by `book_inspection`; exactly one inspection with `status ∈ {Pending, Scheduled, In Progress}` may exist per complaint.
4. `open` / `inspection_completed` — set when `result_type` is written.
5. `open` / `notice_issued` — set when the adverse result generates a `notice_record`.
6. `open` / `awaiting_compliance` → `open` / `reinspection_pending` — driven by the notice's `compliance_due_date` and re-inspection.
7. `closed` / `closed_resolved`, `closed_unsubstantiated`, `closed_withdrawn`, `closed_duplicate`, `closed_referred_to_legal` — always with `status_notes` and `closed_datetime`; `updated_datetime` equals `closed_datetime` when `status=closed` (Open311).

Illegal transitions (must return `409`): any change to a `closed` complaint except `add_complaint_note` is disallowed; `withdraw_complaint` rejected once an inspection reached `In Progress`/`Completed`.

**5.2 Cross-entity rules**
- `respondent_parcel_id` must be adjacent to `subject_parcel_id` (shared boundary segment, `shared_boundary_only=true` semantics); otherwise `409 PARCEL_NOT_ADJACENT`. A complaint may not name the same parcel twice.
- Filing requires, on the subject parcel, at least one `attachment` with `attachment_kind=survey_exhibit`, `status ∈ {pending, accepted}` and at least one with `attachment_kind=boundary_photograph` whose `captured_at` is within 365 days of `requested_datetime`. `survey_exhibit` requires `survey_type`, `surveyor_license`, `survey_date`; a `survey_date` later than the exhibit's `uploaded_date` is rejected.
- If attribute `prior_correspondence = Y` then ≥ 1 `attachment` with `document_group=CORRESPONDENCE` and `correspondence_date ≤ requested_datetime` is required.
- `recorded_document` rows are **append-only**; a correction is a *new* instrument with `document_type` = the correcting type and `correcting_instrument_number` set on the predecessor (recorder practice: instrument number assigned to every recorded document; corrections recorded as new instruments).
- `permit.issued_date` must be ≥ `applied_date`; `finaled_date` ≥ `issued_date`; `expiration_date` > `issued_date`.
- `notice_record.compliance_due_date` must be > `issued_date` (default `+30 days`).
- Inspection result propagation: `result_type=Denied` **and** `major_violation > 0` auto-creates a `notice_record` with `notice_type=NOTICE_OF_VIOLATION`, `issued_date=completed_date`, `related_complaint_id=complaint_id`, `status=issued`; `result_type ∈ {Approved, Informational}` never creates a notice.
- If `result_type=Denied` and the inspector observed `surveyor_present=false`, the notice's `status_notes` must record that no licensed surveyor attended, and `case_stage` may not advance to `closed_resolved`.

**5.3 Visibility / redaction rule**
Field-level redaction follows Accela's `publicVisible` / `titleViewable` / `downloadable` privilege model. For a parcel the caller does not own and is not disputing, `list_parcel_permits`, `list_parcel_notices`, and `get_notice_record` return only rows/fields with `public_visible=true`; every redacted field is emitted as `null` with a sibling `redacted: true`. A notice with `public_visible=false` returns `403 NOTICE_NOT_PUBLIC`. Full records are visible once the caller's `complaint` naming that parcel exists.

**5.4 Temporal rules**
- All datetimes are ISO 8601 in a common w3 subset with an explicit timezone (`Z` or `±HH:MM`); storage is UTC; comparison is instant-based.
- `description` ≤ 4,000 characters; `list_complaints` window ≤ 90 days, default most recent 90 days, default response cap 1,000 requests.
- `expected_datetime = requested_datetime + complaint_type.sla_days`.
- `list_inspection_slots` range ≤ 31 days; `slot_horizon_days` default 28 (four weeks); `schedule_cutoff_hours` default 24; slots before `now + cutoff` are omitted (Accela "Schedule Cut-off Time" and "Schedule Number of Days Out" behavior).
- `get_intake_calendar(weeks_ahead)` is capped at 4.
- Photograph `captured_at`, `correspondence_date`, and `survey_date` may not be in the future; `recording_date` may not be in the future.

**5.5 Duplicate rule**
A new `file_complaint` with the same `subject_parcel_id` + `service_code` + same `respondent_parcel_id`, within 90 days of an existing complaint whose `status=open`, is rejected with `409 DUPLICATE_COMPLAINT` and the surviving `duplicate_of_complaint_id`; a case closed as `closed_duplicate` carries `status_notes` such as `"Duplicate request."` (Open311 example value).

**5.6 Error envelope**
HTTP codes and body codes are decoupled: the body may carry more specific codes than the HTTP status. `403` only for missing/invalid API key or privilege denial; `404` only for absent resources; `400` for everything else the request cannot satisfy. Multiple errors may be returned as an array.

## 6. Reference Data

**6.1 Complaint types (service catalogue) — selected/adapted from the Open311 service-list contract**
| service_code | service_name | group | metadata | type | keywords |
|---|---|---|---|---|---|
| `BNDRY-ENC` | Boundary Encroachment | property_disputes | true | realtime | boundary, encroachment, fence, property line |
| `BNDRY-MON` | Boundary Monument Disturbed | property_disputes | true | realtime | monument, pin, corner, survey marker |
| `BNDRY-SUR` | Survey Exhibit Verification | land_records | true | realtime | survey, plat, exhibit, metes and bounds |
| `BNDRY-DRN` | Drainage or Grading Dispute | property_disputes | true | realtime | drainage, grading, swale, runoff |
| `BNDRY-ACC` | Access and Easement Dispute | property_disputes | true | realtime | easement, access, right of way |
| `BNDRY-TRE` | Boundary Tree or Hedge Dispute | property_disputes | true | realtime | tree, hedge, vegetation, overhang |
| `BNDRY-STR` | Structure Across Boundary Line | property_disputes | true | realtime | wall, footing, garage, structure |
| `BNDRY-DRW` | Driveway or Approach Encroachment | property_disputes | true | realtime | driveway, apron, approach, curb |
| `BNDRY-UTL` | Utility Line Encroachment | property_disputes | true | realtime | utility, conduit, pipe, service line |
| `BNDRY-PER` | Encroachment Permit Review | permits_land_use | true | realtime | permit, encroachment permit, right of way |
| `DEED-COR` | Deed Correction or Scrivener's Error | land_records | true | realtime | deed, correction, instrument |
| `PLAT-REC` | Plat or Survey Recording Question | land_records | true | realtime | plat, recording, book and page |
| `NOV-APP` | Notice of Violation Appeal | code_enforcement | true | realtime | notice, violation, appeal, abatement |
| `RCD-REC` | Request Recorded Document Copy | land_records | false | realtime | copy, certified, image |
| `ASR-COR` | Assessor Record Correction | land_records | true | realtime | assessor, APN, acreage, owner |
| `CMP-STS` | Case Status Enquiry | property_disputes | false | realtime | status, case, update |

**6.2 Recorded document types (recorder index types)** — compiled from real recorder document indexes ([DuPage County Recorder document search types](https://recorder.dupageco.org/Search.aspx); [Marion County IDX recording types](http://129.71.118.22/); [Madison County, IL Recorder](https://www.madisoncountyil.gov/departments/recorder/documents.php); [Maryland Land Records](http://www.mdcourts.gov/legalhelp/landrecords))
| code | type | notes |
|---|---|---|
| `DEED` | Warranty Deed | primary conveyance; grantor/grantee indexed |
| `QC` | Quitclaim Deed | conveyance without warranty |
| `DOT` | Deed of Trust | security instrument |
| `MTG` | Mortgage | security instrument |
| `REL` | Release of Lien | releases a prior instrument |
| `LIEN` | Lien | general encumbrance |
| `MECH` | Mechanic's Lien | construction lien |
| `FEDLIEN` | Federal Tax Lien | — |
| `EASE` | Easement | access/utility grant |
| `EASEPLAT` | Easement Plat | plat-form easement |
| `SURVEY` | Survey | boundary/record of survey |
| `PLAT` | Plat | subdivision/dedication |
| `DEDPLAT` | Dedication Plat | — |
| `EXHPLAT` | Exhibit Plat | survey exhibit of record |
| `LOTADJ` | Lot Line Adjustment | boundary relocation |
| `BLA` | Boundary Line Agreement | neighbours' agreement on line location |
| `ROSW` | Right of Way | road/utility corridor |
| `VACPLAT` | Vacation Plat | extinguishes a platted line/easement |
| `COV` | Restrictive Covenant | private restrictions |
| `LISPEN` | Lis Pendens | notice of pending litigation affecting title |
| `AFF` | Affidavit | e.g. affidavit of correction |
| `RODPAY` | Record of Payment | receipt instrument |

**6.3 Attachment document groups & categories (Accela `group` / `category`)**
| group | categories |
|---|---|
| `SURVEY` | Survey Exhibit, ALTA/NSPS Land Title Survey, Boundary Survey, Topographic Survey, Lot Line Adjustment, Record of Survey, Monument Retracement |
| `PHOTOGRAPH` | Boundary Photograph, Monument Photograph, Encroachment Photograph, Site Overview Photograph |
| `CORRESPONDENCE` | Cease and Desist Letter, Demand Letter, Neighbour Letter, Email Thread, Mediation Record, Prior Complaint Filing |
| `NOTICE` | Notice of Violation, Encroachment Notice, Correction Notice, Abatement Order |
| `PERMIT` | Permit Application, Approved Plan Set, Site Plan, Inspection Report |
| `DEED` | Recorded Deed Image, Recorded Plat Image, Title Report |
| `APPLICATION` | Complaint Form, Intake Checklist, Fee Receipt |

**6.4 Case stages (`complaint.case_stage`)**
`complaint_received`, `under_review`, `evidence_incomplete`, `inspection_scheduled`, `inspection_completed`, `notice_issued`, `awaiting_compliance`, `reinspection_pending`, `referred_to_legal`, `closed_resolved`, `closed_unsubstantiated`, `closed_withdrawn`, `closed_duplicate`, `closed_referred_to_legal`.

**6.5 Inspection types**
| id | name |
|---|---|
| `BOUNDARY_ENCROACHMENT_SITE_VISIT` | Boundary Encroachment Site Visit |
| `SURVEY_EXHIBIT_VERIFICATION` | Survey Exhibit Verification |
| `MONUMENT_VERIFICATION` | Monument Verification |
| `ADJACENT_PARCEL_IMPACT` | Adjacent Parcel Impact Review |
| `REINSPECTION_COMPLIANCE` | Re-inspection (Compliance) |
| `NATURAL_FEATURE_ASSESSMENT` | Natural Feature (Tree/Hedge) Assessment |
| `DRAINAGE_ASSESSMENT` | Drainage and Grading Assessment |
| `UTILITY_LOCATE_REVIEW` | Utility Locate Review |

**6.6 Boundary-encroachment attribute definitions (`service_code=BNDRY-ENC`)**
| order | code | datatype | required | description / values |
|---|---|---|---|---|
| 1 | `ENCROACH_TYPE` | singlevaluelist | true | Structure Footing; Fence; Wall; Driveway/Approach; Landscaping; Grading; Utility Line; Tree/Hedge (keys `STR`, `FEN`, `WAL`, `DRV`, `LND`, `GRD`, `UTL`, `TRE`) |
| 2 | `DATE_FIRST_OBSERVED` | datetime | true | When the encroachment was first observed (ISO 8601). |
| 3 | `EST_ENCROACH_FT` | number | false | Estimated depth of encroachment in feet across the line. |
| 4 | `MONUMENT_CONDITION` | singlevaluelist | true | Intact (`INT`); Displaced (`DIS`); Missing (`MIS`); None Found (`NON`) |
| 5 | `SURVEY_AVAILABLE` | singlevaluelist | true | Yes (`Y`); No (`N`) |
| 6 | `PRIOR_CORRESPONDENCE` | singlevaluelist | true | Yes (`Y`); No (`N`) |
| 7 | `AFFECTED_IMPROVEMENT` | multivaluelist | false | Fence (`FEN`); Shed (`SHD`); Garage (`GAR`); Patio (`PAT`); Retaining Wall (`RWL`); Septic (`SEP`); Pool (`POL`) |
| 8 | `REQUESTED_RESOLUTION` | singlevaluelist | true | Surveyor Verification (`SUR`); Notice to Abate (`ABT`); Mediation Referral (`MED`); Permit Condition Review (`PRM`); Legal Referral (`LEG`) |
| 9 | `ACCESS_PERMISSION` | singlevaluelist | true | Yes (`Y`); No (`N`) — may the inspector enter the subject parcel? |
| 10 | `NARRATIVE` | text | false | Additional detail (line breaks allowed). |

**6.7 Permit scope structures (`permit.scope_structures`)**
`fence`, `retaining_wall`, `accessory_structure`, `driveway_approach`, `utility_line`, `grading`, `shed`, `garage`, `pool`, `septic_system`, `patio`, `sign`, `paving`, `landscaping_berm`, `tree_removal`.

**6.8 Intake & scheduling policy defaults**
| policy | value |
|---|---|
| Counter days | Mon–Fri (`days_of_week = [1,2,3,4,5]`) |
| Counter hours | `08:00`–`17:00` local |
| Slot horizon | 28 days (4 weeks); Accela permits up to 31 days per availability request |
| Schedule cut-off | 24 hours before start |
| Min/max days out | 1 / 28 |
| Capacity per inspector-day | 6 site visits |
| Daily slot templates | `08:00–10:00`, `09:00–11:00`, `10:00–12:00`, `13:00–15:00`, `14:00–16:00`, `15:00–17:00` |
| Inspectors | `INS-114 M. Okafor (D1)`, `INS-118 R. Delgado (D1)`, `INS-203 T. Lindqvist (D2)`, `INS-207 A. Bhatt (D2)`, `INS-311 J. Fairweather (D3)`, `INS-315 L. Ngata (D3)` |
| Districts | `D1 North`, `D2 Central`, `D3 South` |
| Evidence retention | survey exhibits and photographs retained for the life of the case + 5 years |

## 7. Response Examples

### 7.1 `list_complaint_types` → Open311 Service List (verbatim shape from [Open311 GeoReport v2](https://wiki.open311.org/GeoReport_v2/), values localized)
```json
[
  {
    "service_code": "BNDRY-ENC",
    "service_name": "Boundary Encroachment",
    "description": "A structure, fence, wall, driveway, utility line or grading appears to cross the recorded property line between two parcels.",
    "metadata": true,
    "type": "realtime",
    "keywords": "boundary, encroachment, fence, property line",
    "group": "property_disputes"
  },
  {
    "service_code": "BNDRY-MON",
    "service_name": "Boundary Monument Disturbed",
    "description": "A survey monument, pin or corner marker appears to be displaced or missing.",
    "metadata": true,
    "type": "realtime",
    "keywords": "monument, pin, corner, survey marker",
    "group": "property_disputes"
  }
]
```

### 7.2 `get_complaint_type` → Service Definition (verbatim shape from [Open311 GeoReport v2](https://wiki.open311.org/GeoReport_v2/))
```json
{
  "service_code": "BNDRY-ENC",
  "attributes": [
    {
      "variable": true,
      "code": "ENCROACH_TYPE",
      "datatype": "singlevaluelist",
      "required": true,
      "datatype_description": "Select the type of encroaching improvement",
      "order": 1,
      "description": "What type of improvement crosses the line?",
      "values": [
        { "key": "STR", "name": "Structure Footing" },
        { "key": "FEN", "name": "Fence" },
        { "key": "WAL", "name": "Wall" },
        { "key": "DRV", "name": "Driveway/Approach" },
        { "key": "LND", "name": "Landscaping" },
        { "key": "GRD", "name": "Grading" },
        { "key": "UTL", "name": "Utility Line" },
        { "key": "TRE", "name": "Tree/Hedge" }
      ]
    },
    {
      "variable": true,
      "code": "DATE_FIRST_OBSERVED",
      "datatype": "datetime",
      "required": true,
      "datatype_description": null,
      "order": 2,
      "description": "When did you first observe the encroachment?",
      "values": []
    },
    {
      "variable": true,
      "code": "MONUMENT_CONDITION",
      "datatype": "singlevaluelist",
      "required": true,
      "datatype_description": null,
      "order": 4,
      "description": "Condition of the corner monument at the disputed line",
      "values": [
        { "key": "INT", "name": "Intact" },
        { "key": "DIS", "name": "Displaced" },
        { "key": "MIS", "name": "Missing" },
        { "key": "NON", "name": "None Found" }
      ]
    }
  ]
}
```

### 7.3 `file_complaint` → POST Service Request response (verbatim shape from [Open311 GeoReport v2](https://wiki.open311.org/GeoReport_v2/))
```json
[
  {
    "service_request_id": 293944,
    "service_notice": "The Division will inspect the subject property and require the responsible party to correct within 21 days and/or issue a Notice of Violation of the Land Use Code.",
    "account_id": null
  }
]
```

### 7.4 `get_complaint` → single request (fields verbatim from [Open311 GeoReport v2](https://wiki.open311.org/GeoReport_v2/), `*` = portal extension)
```json
{
  "service_request_id": 293944,
  "status": "open",
  "status_notes": "Complaint received at counter; evidence review pending.",
  "service_name": "Boundary Encroachment",
  "service_code": "BNDRY-ENC",
  "description": "Neighbour's wooden fence footing appears to extend roughly 2 feet across the recorded line near the rear corner monument. Survey exhibit EXHPLAT-2019-4418 attached.",
  "agency_responsible": "Land Records & Code Enforcement Division",
  "service_notice": "The Division will inspect the subject property and require the responsible party to correct within 21 days and/or issue a Notice of Violation of the Land Use Code.",
  "requested_datetime": "2026-04-14T06:37:38-05:00",
  "updated_datetime": "2026-04-14T06:37:38-05:00",
  "expected_datetime": "2026-04-24T06:37:38-05:00",
  "address": "1841 PINEWOOD TRAIL, MERIDIAN COUNTY",
  "address_id": 545483,
  "zipcode": "75209",
  "lat": 32.842211,
  "long": -96.812045,
  "media_url": "https://records.meridiancounty.gov/attachments/PH-2026-04-13-014.jpg",
  "case_stage": "inspection_scheduled",
  "subject_parcel_number": "0000123456-000-0000",
  "respondent_parcel_number": "0000123460-000-0000",
  "attributes": {
    "ENCROACH_TYPE": "FEN",
    "DATE_FIRST_OBSERVED": "2026-03-30T00:00:00Z",
    "EST_ENCROACH_FT": 2.1,
    "MONUMENT_CONDITION": "DIS",
    "SURVEY_AVAILABLE": "Y",
    "PRIOR_CORRESPONDENCE": "Y",
    "REQUESTED_RESOLUTION": "SUR",
    "ACCESS_PERMISSION": "Y"
  },
  "latest_inspection": {
    "inspection_id": "INSP-2026-004417",
    "type": "BOUNDARY_ENCROACHMENT_SITE_VISIT",
    "status": "Scheduled",
    "category": "Insp Scheduled",
    "schedule_date": "2026-04-22T00:00:00Z",
    "schedule_start_time": "09:00:00",
    "schedule_end_time": "11:00:00",
    "schedule_start_ampm": "AM",
    "inspector_id": "INS-203",
    "inspector_full_name": "T. Lindqvist"
  },
  "linked_notices": []
}
```

### 7.5 `list_complaints` → Open311 `GET Service Requests` array (verbatim sample values from the spec, extended with `case_stage`)
```json
[
  {
    "service_request_id": 638344,
    "status": "closed",
    "status_notes": "Duplicate request.",
    "service_name": "Boundary Encroachment",
    "service_code": "BNDRY-ENC",
    "description": null,
    "agency_responsible": null,
    "service_notice": null,
    "requested_datetime": "2026-04-14T06:37:38-05:00",
    "updated_datetime": "2026-04-14T06:37:38-05:00",
    "expected_datetime": "2026-04-15T06:37:38-05:00",
    "address": "1841 PINEWOOD TRAIL",
    "address_id": 545483,
    "zipcode": "75209",
    "lat": 32.842211,
    "long": -96.812045,
    "media_url": "https://records.meridiancounty.gov/attachments/PH-2026-04-13-014.jpg",
    "case_stage": "closed_duplicate"
  },
  {
    "service_request_id": 638349,
    "status": "open",
    "status_notes": null,
    "service_name": "Boundary Encroachment",
    "service_code": "BNDRY-ENC",
    "description": null,
    "agency_responsible": null,
    "service_notice": null,
    "requested_datetime": "2026-04-19T06:37:38-05:00",
    "updated_datetime": "2026-04-19T06:37:38-05:00",
    "expected_datetime": "2026-04-19T06:37:38-05:00",
    "address": "1841 PINEWOOD TRAIL",
    "address_id": 545483,
    "zipcode": "75209",
    "lat": 32.842211,
    "long": -96.812045,
    "media_url": "https://records.meridiancounty.gov/attachments/PH-2026-04-13-014.jpg",
    "case_stage": "complaint_received"
  }
]
```

### 7.6 `list_inspection_slots` → Accela `checkAvailability` shape (verbatim structure from [Accela Inspections API](https://developer.accela.com/docs/api_reference/api-inspections.html))
```json
{
  "result": [
    {
      "inspectorId": "INS-203",
      "inspectorFullName": "T. Lindqvist",
      "districtId": "D2 Central",
      "availableDates": [
        {
          "date": "2026-04-22",
          "times": [
            { "startTime": "09:00:00", "endTime": "11:00:00", "startDate": "2026-04-22", "endDate": "2026-04-22" },
            { "startTime": "13:00:00", "endTime": "15:00:00", "startDate": "2026-04-22", "endDate": "2026-04-22" }
          ]
        },
        {
          "date": "2026-04-24",
          "times": [
            { "startTime": "09:00:00", "endTime": "11:00:00", "startDate": "2026-04-24", "endDate": "2026-04-24" }
          ]
        }
      ]
    }
  ],
  "status": 0
}
```
(`availableDates` alone — an array of plain date strings — is the simpler Accela form: `["2026-04-22", "2026-04-24"]`.)

### 7.7 `book_inspection` / `get_inspection` → inspection record (Accela `GET /v4/inspections/{ids}` fields, trimmed to the used subset)
```json
{
  "result": [
    {
      "id": "INSP-2026-004417",
      "recordId": { "id": "BNDRY-ENC-26-0293", "customId": "293944", "trackingId": 293944, "serviceProviderCode": "MERIDIAN" },
      "type": { "group": "Property Disputes", "id": 4412, "text": "BOUNDARY_ENCROACHMENT_SITE_VISIT", "value": "BOUNDARY_ENCROACHMENT_SITE_VISIT" },
      "category": "Insp Scheduled",
      "status": { "text": "Scheduled", "value": "Scheduled" },
      "inspectorId": "INS-203",
      "inspectorFullName": "T. Lindqvist",
      "address": {
        "addressLine1": "1841 Pinewood Trail",
        "city": "Meridian",
        "county": "Meridian County",
        "state": { "text": "TX", "value": "TX" },
        "postalCode": "75209",
        "inspectionDistrict": "D2 Central"
      },
      "scheduleDate": "2026-04-22T00:00:00Z",
      "scheduleStartTime": "09:00:00",
      "scheduleEndTime": "11:00:00",
      "scheduleStartAMPM": "AM",
      "scheduleEndAMPM": "AM",
      "desiredDate": "2026-04-22T00:00:00Z",
      "requestDate": "2026-04-19T06:41:02Z",
      "requestComment": "Filed by claimant at counter; please confirm corner monument condition.",
      "completedDate": null,
      "completedTime": null,
      "resultType": null,
      "resultComment": null,
      "majorViolation": 0,
      "requiredInspection": "Y",
      "latitude": 32.842211,
      "longitude": -96.812045,
      "publicVisible": "N"
    }
  ],
  "status": 0
}
```
After the visit completes with an adverse finding the same record carries `"status": {"text": "Completed"}`, `"resultType": "Denied"`, `"resultComment": "Fence footing extends approximately 2.1 ft across the recorded line; monument displaced. Correction required.", "majorViolation": 1, "completedDate": "2026-04-22T00:00:00Z"` and a sibling `"generatedNoticeId": "NOV-2026-011842"`.

### 7.8 `get_parcel` → Regrid GeoJSON parcel feature (verbatim structure from [Regrid Address Search](https://support.regrid.com/reference/get_parcels-address-1), fields abbreviated)
```json
{
  "parcels": {
    "type": "FeatureCollection",
    "features": [
      {
        "type": "Feature",
        "id": 6471,
        "geometry": {
          "type": "Polygon",
          "coordinates": [[[-96.812300, 32.842050], [-96.811800, 32.842050], [-96.811800, 32.842420], [-96.812300, 32.842420], [-96.812300, 32.842050]]]
        },
        "properties": {
          "headline": "1841 Pinewood Trail, Meridian, TX 75209",
          "path": "/us/tx/meridian/pinewood/6471",
          "ll_uuid": "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0",
          "score": 86.75966,
          "fields": {
            "parcelnumb": "0000123456-000-0000",
            "alt_parcelnumb": "R-123456",
            "situs_address": "1841 PINEWOOD TRAIL",
            "owner": "HALVERSON, MARA J",
            "zoning": "R-1",
            "usedesc": "Single Family Residential",
            "area_acres": 0.34,
            "legaldesc": "LOT 12, BLOCK 4, PINEWOOD ESTATES ADDITION, CITY OF MERIDIAN, MERIDIAN COUNTY, TEXAS, ACCORDING TO THE PLAT THEREOF RECORDED IN VOLUME 41, PAGE 118, PLAT RECORDS",
            "lat": 32.842235,
            "lon": -96.812045
          },
          "context": {
            "city": "Meridian",
            "county": "Meridian County",
            "path": "/us/tx/meridian"
          }
        }
      }
    ]
  }
}
```

### 7.9 `list_recorded_documents` → recorder index entry (fields grounded in PRIA indexing practice: document type, date of recording, book/page/doc #, grantor/grantee, legal description, parcel number — [PRIA & MISMO](https://www.hitechbpo.com/blog/property-record-data-standards-pria-mismo.php), [Franklin County Recorder](https://www.franklincountyohio.gov/Agency-Directory/Recorder/Real-Estate/Recording-FAQs))
```json
[
  {
    "instrument_number": "EXHPLAT-2019-4418",
    "book": "EXH",
    "page": "4418",
    "document_type": "EXHPLAT",
    "recording_date": "2019-08-06",
    "parcel_number": "0000123456-000-0000",
    "grantor": ["HALVERSON, MARA J"],
    "grantee": ["MERIDIAN COUNTY RECORDS"],
    "legal_description": "EXHIBIT PLAT OF A BOUNDARY SURVEY OF LOT 12, BLOCK 4, PINEWOOD ESTATES ADDITION; COURSE TABLE AND MONUMENT SCHEDULE ATTACHED.",
    "surveyor_name": "R. A. Whitfield",
    "surveyor_license_number": "TX-RPLS-118842",
    "survey_date": "2019-07-29",
    "page_count": 3,
    "image_url": "https://records.meridiancounty.gov/recorder/EXHPLAT-2019-4418.pdf",
    "status": "recorded",
    "correcting_instrument_number": null
  },
  {
    "instrument_number": "DEED-2016-091283",
    "book": "VOL 9612",
    "page": "283",
    "document_type": "DEED",
    "recording_date": "2016-03-11",
    "parcel_number": "0000123456-000-0000",
    "grantor": ["OKONKWO, DANIEL", "OKONKWO, ADAEZE"],
    "grantee": ["HALVERSON, MARA J"],
    "legal_description": "LOT 12, BLOCK 4, PINEWOOD ESTATES ADDITION, VOLUME 41, PAGE 118, PLAT RECORDS, MERIDIAN COUNTY, TEXAS",
    "surveyor_name": null,
    "surveyor_license_number": null,
    "survey_date": null,
    "page_count": 2,
    "image_url": "https://records.meridiancounty.gov/recorder/DEED-2016-091283.pdf",
    "status": "recorded",
    "correcting_instrument_number": null
  }
]
```

### 7.10 `get_attachment` → Accela document model (verbatim field set from [Accela Documents API](https://developer.accela.com/docs/api_reference/api-documents.html), extended with capture metadata)
```json
{
  "result": {
    "id": 5518231,
    "category": { "text": "Boundary Photograph", "value": "BNDRY_PHOTO" },
    "group": { "text": "Photograph", "value": "PHOTOGRAPH" },
    "entityId": "0000123456-000-0000",
    "entityType": "parcel",
    "fileName": "PH-2026-04-13-014.jpg",
    "size": 3820441,
    "source": "MeridianCountyEDMS",
    "status": { "text": "Accepted", "value": "A" },
    "statusDate": "2026-04-14T06:33:02Z",
    "type": "image/jpeg",
    "uploadedBy": "acct_8814",
    "uploadedDate": "2026-04-13T18:02:31Z",
    "virtualFolders": "/parcels/0000123456-000-0000/boundary-photos",
    "deletable": { "citizenRoles": ["registeredUser"], "licenseTypeRules": [] },
    "downloadable": { "citizenRoles": ["registeredUser", "anonymous"], "licenseTypeRules": [] },
    "titleViewable": { "citizenRoles": ["registeredUser", "anonymous"], "licenseTypeRules": [] },
    "description": "Rear corner monument, view north-east along the disputed line.",
    "attachment_kind": "boundary_photograph",
    "document_group": "PHOTOGRAPH",
    "captured_at": "2026-04-13T16:41:00-05:00",
    "capture_latitude": 32.842219,
    "capture_longitude": -96.812058,
    "capture_bearing_deg": 47.5,
    "public_visible": false,
    "sha256": "9f2c7a1d5b8e0c4f6a3d2b1c0e9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d2e1f",
    "download_url": "https://records.meridiancounty.gov/v4/documents/5518231/download",
    "thumbnail_url": "https://records.meridiancounty.gov/v4/documents/5518231/thumbnail?pixelWidth=256&pixelHeight=256"
  },
  "status": 0
}
```

### 7.11 `get_intake_calendar` → intake window with four-week horizon
```json
{
  "window": {
    "window_id": "BNDRY-ENC-2026Q2",
    "service_code": "BNDRY-ENC",
    "opens_at": "2026-04-06T08:00:00-05:00",
    "closes_at": "2026-06-30T17:00:00-05:00",
    "days_of_week": [1, 2, 3, 4, 5],
    "daily_start_time": "08:00",
    "daily_end_time": "17:00",
    "slot_horizon_days": 28,
    "schedule_cutoff_hours": 24,
    "min_days_out": 1,
    "max_days_out": 28,
    "capacity_per_day": 6,
    "required_document_groups": ["SURVEY", "PHOTOGRAPH"]
  },
  "is_open": true,
  "next_open_datetime": null,
  "horizon_days": 28,
  "days": [
    { "date": "2026-04-20", "day_of_week": 1, "counter_open": true, "slots_available": 11, "slots_booked": 1 },
    { "date": "2026-04-21", "day_of_week": 2, "counter_open": true, "slots_available": 10, "slots_booked": 2 },
    { "date": "2026-04-22", "day_of_week": 3, "counter_open": true, "slots_available": 8, "slots_booked": 4 },
    { "date": "2026-04-25", "day_of_week": 6, "counter_open": false, "slots_available": 0, "slots_booked": 0 }
  ]
}
```

### 7.12 `list_parcel_notices` → redacted neighbour notice (public-visible filter applied)
```json
[
  {
    "notice_id": "NOV-2025-008110",
    "notice_number": "2025-008110",
    "parcel_number": "0000123460-000-0000",
    "notice_type": "ENCROACHMENT_NOTICE",
    "issued_by": "Code Enforcement Division",
    "issued_date": "2025-09-18",
    "violation_description": "Fence and footing encroach across the platted rear lot line.",
    "code_section": "LUC 14.32.040(B)",
    "related_complaint_id": null,
    "related_permit_id": null,
    "compliance_due_date": "2025-10-18",
    "served_method": "certified_mail",
    "status": "abated",
    "status_date": "2025-11-04T15:12:09Z",
    "status_notes": "Respondent removed the fence and reset the footing inside the line.",
    "document_id": "5517999",
    "public_visible": true,
    "redacted": false
  }
]
```

### 7.13 Error response (verbatim model from [Open311 GeoReport v2](https://wiki.open311.org/GeoReport_v2/))
```
HTTP/1.1 403 Forbidden
```
```json
[
  { "code": 403, "description": "Invalid api_key received -- can't proceed with create_request." }
]
```
Domain error example (Open311 envelope, portal code):
```json
[
  { "code": 409, "description": "PARCEL_NOT_ADJACENT: parcel 0000123460-000-0000 does not share a boundary with subject parcel 0000123456-000-0000. Use list_adjacent_parcels to select the respondent parcel." }
]
```
Intake-window error example:
```json
[
  { "code": 400, "description": "INTAKE_WINDOW_CLOSED: Boundary Encroachment intake is closed. It reopens 2026-04-20T08:00:00-05:00 on the next counter day." }
]
```