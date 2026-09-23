# 1. Direction

**HazardousWasteManifestDesk** — an environmental-compliance desk for a single RCRA large-quantity-generator site that operates the chain-of-custody ledger for hazardous-waste shipments through EPA's hazardous waste electronic manifest (e-Manifest) system, modelled on the RCRAInfo e-Manifest REST API and its JSON schemas.

**Gap filled:** the `environment` domain is entirely unrepresented in the catalogue, and no existing environment models a *multi-party shipment chain of custody* — a document that is signed in strict sequence by the generator, each transporter in order, and the receiving TSDF, and that can be rejected, residued, discrepant, corrected by a state agency, and exception-reported. Every existing environment is a single-organisation system of record; this one is a shipment ledger whose other parties are outside the boundary and whose clocks start when *someone else* accepts the waste.

# 2. Overview

A single operating site (a generator, EPA ID `VATESTGEN001`) uses its e-Manifest account to move hazardous waste off-site. The core resource is the **Manifest** — the uniform hazardous waste manifest, identified by a Manifest Tracking Number (MTN) of the form `[0-9]{9}[A-Z]{3}` ([emanifest.json](https://raw.githubusercontent.com/USEPA/e-manifest/master/Services-Information/Schema/emanifest.json)). A manifest carries one **generator**, an ordered array of **transporters**, one **designated facility** (TSDF), optionally a **broker**, and one or more **waste lines** each carrying DOT shipping information, EPA/state waste codes, container/quantity data, management method and biennial-report fields. It is created through the Save service (Status `Pending`/`Scheduled` for `FullElectronic`/`Hybrid`; `ReadyForSignature` for `DataImage5Copy`/`Image`), signed in sequence through the Sign service, and then lives on as a **shipping record** that generates a set of statutory clocks: the 45-day delivery follow-up and 60-day **Exception Report** when no signed return copy arrives ([40 CFR 262.42](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-I/part-262/subpart-D/section-262.42)), the 20-day **Discrepancy Report** the receiving facility owes on an unresolved significant discrepancy ([40 CFR 264.72](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-I/part-264/subpart-E/section-264.72)), the `CorrectionRequest`/ManifestVersion chain a state agency can open, and the March 1 **Biennial Report** built from the waste lines' `br`/`brInfo` fields ([40 CFR 262.41](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-I/part-262/subpart-D/section-262.41)). Rejected waste and container residues leave the original manifest on a **new** manifest whose status is tracked alongside the original.

# 3. Entities

## 3.1 SiteProfile (read-only, identity of the operating site)
Source: the `ManifestHandlerSite` definition plus RCRAInfo site attributes.

| field | type | notes |
|---|---|---|
| site_id | string | `epaSiteId`, e.g. `VATESTGEN001`; format "two-letter activity-location code + up to 10 alphanumeric characters" (emanifest.json) |
| site_name | string | ≤80 chars |
| site_type | string | `Generator` (this site's fixed role) |
| mailing_address, site_address | object | `{address1 ≤50 (required), address2, city ≤25, state {code, name}, country {code, name}, zip}` (Address definition) |
| contact | object | `{firstName ≤38, lastName ≤38, phone {number, extension ≤6}, email, companyName ≤80}` |
| emergency_phone | object | `{number}` — format `###-###-####` |
| generator_size_category | string | `LQG` \| `SQG` \| `VSQG` (40 CFR 262.13 generator categories) |
| epa_region | integer | 1–10 |
| authorized_state | string | 2-letter state code of the authorized program |
| can_esign | boolean | at least one user associated with the site can electronically sign (emanifest.json) |
| limited_esign | boolean | at least one preparer user associated with the site can quick-sign |
| has_registered_emanifest_user | boolean | |
| policy_windows | object | environment parameters: `discrepancy_window_days` 20, `delivery_followup_window_days` 45, `exception_report_window_days` 60, `retention_years` 3, `state_correction_response_days` 30 (state-set; environment policy), `public_disclosure_days` 90 |
| today | string | simulated current date, default `2026-02-17`; basis for every `days_remaining` |

## 3.2 Handler (other parties to a manifest)
Source: `ManifestHandlerSite` + the Site IDs service ([other.md](https://raw.githubusercontent.com/USEPA/e-manifest/master/docs/Services/Manifest/other.md)).

| field | type | notes |
|---|---|---|
| site_id | string | `epaSiteId` |
| name | string | ≤80 |
| site_type | string | `Generator` \| `Transporter` \| `Tsdf` \| `Broker` (SiteType enum) |
| state_code | string | 2 chars; the Site IDs service is keyed on state + type |
| mailing_address, site_address | object | as Address above |
| contact | object | as Contact above |
| registered | boolean | registered in RCRAInfo (returned by Get Manifest for transporters and generators) |
| can_esign / limited_esign / has_registered_emanifest_user | boolean | determine which signature methods are legal for this party |
| site_state | object | `{code, name}` |

## 3.3 Manifest (root aggregate)
Source: `Emanifest` definition, [save.md](https://usepa.github.io/e-manifest/Services/Manifest/save/), [search-manifest.json](https://raw.githubusercontent.com/USEPA/e-manifest/master/Services-Information/Schema/search-manifest.json).

| field | type | notes |
|---|---|---|
| manifest_tracking_number | string | `[0-9]{9}[A-Z]{3}`; **generated by the service** for `FullElectronic`/`Hybrid`, **supplied by the caller** for `DataImage5Copy`/`Image` |
| status | string | `NotAssigned` \| `Pending` \| `Scheduled` \| `InTransit` \| `ReadyForSignature` \| `Signed` \| `SignedComplete` \| `Corrected` \| `UnderCorrection` \| `MtnValidationFailed` |
| submission_type | string | `FullElectronic` \| `DataImage5Copy` \| `Hybrid` \| `Image` |
| origin_type | string | `Web` \| `Service` \| `Mail`; `Mail` manifests cannot be saved through the Save service |
| is_public | boolean | public 90 days after the manifest completes |
| signature_status | boolean | true once signed by the TSDF |
| generator, designated_facility, broker | object | Handler-shaped |
| transporters | list[Handler-shaped] | each carries `order` (integer, 1..n) |
| wastes | list[WasteLine] | see 3.4 |
| shipped_date | datetime | date the waste was accepted by the initial transporter |
| received_date | datetime | date the TSDF received the waste |
| certified_date, certified_by | datetime, Signer | TSDF certification |
| rejection, residue | boolean | set from the waste lines |
| rejection_info | object | see 3.5 |
| discrepancy | boolean | true if at least one waste line carries a discrepancy |
| residue_new_manifest_tracking_numbers | list[string] | MTNs created to ship residues onward |
| contains_previous_reject_or_residue | boolean | true on a manifest created *because of* an earlier rejection/residue |
| import, export, import_info, export_info | boolean, object | import: `importGenerator{name,foreignId,address...}`, `portOfEntry{state,cityPort}`; export: `exporter`, `exportTsdf`, `finalTransporterPaperSignature`, `portOfExit` |
| correction_requests | list[CorrectionRequest] | state correction requests |
| correction_info | object | `{versionNumber, active, ppcActive, epaSiteId, initiatorRole, updateRole}` |
| ppc_status | string | `Draft` \| `PendingDataEntry` \| `DataEntryInProgress` \| `PendingDataQc` \| `PendingDataQa` \| `DataQaCompleted` \| `PendingIndustryCorrections` \| `IndustryCorrected` |
| mtn_validation_info | object | `{mtnExtractionStatus NotStarted\|Completed\|Failed, mtnsMatch, pdfMtn, pdfMtnUnique, mtnCorrect, mtnRerunCounter, mtnDiscrepancyCorrection}` |
| printed_document, form_document | object | `{name (pattern `^[0-9a-zA-Z_\-\. ]+$`), size, mimeType APPLICATION_PDF\|TEXT_HTML}` |
| additional_info | object | `{originalManifestTrackingNumbers[], newManifestDestination OriginalGenerator\|Tsdf, comments[{label,description,handlerId}], handlingInstructions ≤4000}` |
| locked, lock_reason | boolean, string | `AsyncSign` \| `EpaChangeBiller` \| `EpaCorrection`; locked manifests are in the signing queue and cannot be updated, deleted, corrected or reverted |
| created_date, updated_date | datetime | returned by Get only |

## 3.4 WasteLine
Source: `Waste` definition; sample at [emanifest-save-valid-Data-and-Image-example.json](https://raw.githubusercontent.com/USEPA/e-manifest/master/Services-Information/Schema/manifest-save-return-examples/emanifest-save-valid-Data-and-Image-example.json).

| field | type | notes |
|---|---|---|
| line_number | number | integer starting at 1; **required** |
| dot_hazardous | boolean | **required**; when true `dotInformation` is required, when false `wasteDescription` (≤500) is required |
| epa_waste | boolean | **required** |
| br | boolean | **required**; whether biennial-report info is present |
| pcb | boolean | **required**; when true `pcbInfos[]` expected |
| dot_information | object | `{idNumber{code}, printedDotInformation ≤500}` — both required when dot_hazardous |
| quantity | object | `{containerNumber 0–99999, containerType{code}, quantity 0–99999999999, unitOfMeasurement{code}}`; `quantity` depends on `unitOfMeasurement` |
| hazardous_waste | object | `{federalWasteCodes[{code,description}], tsdfStateWasteCodes[], generatorStateWasteCodes[], txWasteCodes[8-char]}` |
| management_method | object | `{code, description}` e.g. `H010` "METALS RECOVERY" |
| br_info | object | `{density ≤999.99 2dp, densityUnitOfMeasurement{code 1\|2}, formCode, sourceCode, wasteMinimizationCode, mixedRadioactiveWaste}` |
| pcb_infos | list[object] | `{loadType, articleContainerId, dateOfRemoval, weight, wasteType, bulkIdentity}` |
| discrepancy_residue_info | object | `{wasteQuantity, wasteType, discrepancyComments (mandatory if either flag is true, ≤255), residue, residueComments}` |
| additional_info | object | `{consentNumber (import `[0-9]{6}I[0-9]{5}` / export `[0-9]{6}E[0-9]{5}`), comments[{label,description,handlerId}], handlingInstructions, pcbAlternateDesignatedFacility}` |

## 3.5 RejectionInfo (receiving-facility rejection)
Source: `rejectionInfo` definition.

| field | type | notes |
|---|---|---|
| transporter_on_site | boolean | whether the transporter was still on site at rejection |
| rejection_type | string | `FullReject` \| `PartialReject` |
| alternate_designated_facility_type | string | `Generator` \| `Tsdf` |
| alternate_designated_facility | object | Handler-shaped |
| generator_paper_signature / generator_electronic_signature | object | the generator's authorising signature for the return shipment |
| new_manifest_tracking_numbers | list[string] | MTNs of the manifests created to move the rejected waste, `[0-9]{9}[A-Z]{3}` |
| rejection_comments | string | 1–255 chars |

## 3.6 Signature
Source: `PaperSignature`, `ElectronicSignature`, `Signer`, and the [Manifest Sign Service](https://usepa.github.io/e-manifest/Services/Manifest/sign/).

| field | type | notes |
|---|---|---|
| signature_id | string | environment id, e.g. `SIG-0007` |
| manifest_tracking_number | string | owning manifest |
| site_id, site_type | string | the signing handler; `Generator`, `Transporter`, `Tsdf` (sign service takes `siteType`) |
| transporter_order | integer | required only when `siteType` is `Transporter` |
| printed_signature_name | string | **required**; truncated to 80 chars with a warning |
| printed_signature_date | datetime | **required**; normalised to noon UTC of the given day with a warning; must not precede the previous signer's printed signature date |
| electronic_signature_date | datetime | system-captured timestamp |
| signature_type | string | `NotSigned` \| `TypedName` \| `QuickSign` \| `CROMERRSign` \| `QuickerSign` |
| signature_method | string | `QuickerSign` \| `QuickSign` (electronic signatures only) |
| signer | object | `{userId, firstName, middleInitial, lastName, phone, email, companyName, contactType Email\|Text\|Voice}` |
| signer_role | string | `Industry` \| `State` \| `PPC` \| `EPA` |
| on_behalf | boolean | signature given on behalf of the user |
| cromerr_activity_id, cromerr_document_id | string | CROMERR audit identifiers |
| human_readable_document | object | `{name "cor-tsdf.html", size, mimeType TEXT_HTML}` — the Copy of Record |

## 3.7 DiscrepancyReport (receiving-facility obligation, 40 CFR 264.72)
| field | type | notes |
|---|---|---|
| report_id | string | e.g. `DR-0004` |
| manifest_tracking_number | string | the manifest received |
| receiving_facility_id | string | the designated facility (or alternate facility after a forwarding) |
| discrepancy_types | list[string] | `QUANTITY` \| `WASTE_TYPE` \| `REJECTED_WASTE` (from `discrepancyResidueInfo.wasteQuantity` / `wasteType`, and `rejection`) |
| discovered_date | datetime | date the waste was received and the discrepancy found |
| resolution_due_date | date | discovered_date + `policy_windows.discrepancy_window_days` (20) |
| reconciliation_attempts | list[object] | `{party Generator\|Transporter, contacted_date, outcome}` |
| resolved | boolean | |
| resolution_notes | string | |
| submitted_date | date | date the report was filed through e-Manifest; null until filed |
| status | string | `OPEN` \| `RESOLVED` \| `REPORT_DUE` \| `REPORTED` \| `REPORT_OVERDUE` |

## 3.8 ExceptionReport (generator obligation, 40 CFR 262.42)
| field | type | notes |
|---|---|---|
| exception_report_id | string | e.g. `ER-0002` |
| manifest_tracking_number | string | the manifest whose signed return copy never arrived |
| basis_date | date | date the waste was accepted by the initial transporter (restarts from the forwarding transporter's acceptance date for rejected/residued shipments, 262.42(c)) |
| followup_due_date | date | basis_date + 45 calendar days — contact the transporter and/or the designated facility |
| followup_contacts | list[object] | `{party, contacted_date, outcome}` |
| submission_due_date | date | basis_date + 60 calendar days |
| submitted_date | date | |
| cover_letter | string | signed explanation of the efforts taken to locate the waste and their results |
| manifest_copy_attached | boolean | a legible copy of the manifest is required (262.42(a)(2)(i)) |
| status | string | `FOLLOWUP_DUE` \| `FOLLOWUP_OVERDUE` \| `DUE` \| `SUBMITTED` \| `OVERDUE` |

## 3.9 CorrectionRequest and ManifestVersion
Source: `correctionRequests`/`CorrectionRequest`, and the Correction Details / Correction Version services ([other.md](https://raw.githubusercontent.com/USEPA/e-manifest/master/docs/Services/Manifest/other.md)).

| field | type | notes |
|---|---|---|
| correction_request_id | string | e.g. `CR-0003` |
| manifest_tracking_number | string | |
| initiator_state | object | `{code}` — the state agency that raised the request |
| correction_request_status | string | `NotSent` \| `Sent` \| `IndustryResponded` \| `Cancelled` |
| correction_request_date | datetime | |
| response_due_date | date | request date + `policy_windows.state_correction_response_days` (environment policy; the CFR leaves this to the state) |
| sections | list[object] | `{sectionNumber, comments}` — the manifest sections the state disputes |
| active | boolean | |
| version_number | integer | assigned when the version becomes `Corrected`/`Signed`; not assigned while `UnderCorrection` |
| version_status | string | `Signed` \| `UnderCorrection` \| `Corrected` \| `UnderPpcDataEntry` |
| ppc_status | string | the PPC status of that version |
| electronic_signature | object | signer + signatureDate + humanReadableDocument |
| epa_site_id | string | site of the user who signed the version |

## 3.10 Deadline (derived, never stored)
| field | type | notes |
|---|---|---|
| deadline_id | string | `DL-0001` |
| category | string | `DELIVERY_FOLLOWUP` \| `EXCEPTION_REPORT` \| `DISCREPANCY_REPORT` \| `DISCREPANCY_RESOLUTION` \| `CORRECTION_RESPONSE` \| `BIENNIAL_REPORT` \| `RECORD_RETENTION` |
| entity_ref | string | MTN, report id or correction request id |
| obligation | string | human description |
| regulation | string | e.g. `40 CFR 262.42(a)(1)` |
| basis_date | date | the date the clock started |
| due_date | date | |
| days_remaining | integer | computed against `site_profile.today`; negative means overdue |
| status | string | `SCHEDULED` \| `DUE_SOON` \| `OVERDUE` \| `MET` |

## 3.11 BiennialReport (40 CFR 262.41)
| field | type | notes |
|---|---|---|
| report_id | string | `BR-2025` |
| reporting_year | integer | the odd/even reporting year cycle |
| site_id | string | the LQG |
| form | string | `EPA Form 8700-13 A/B` |
| due_date | date | March 1 of the following year |
| waste_lines | list[object] | one row per manifest waste line with `br=true`, carrying MTN, epa waste codes, form code, source code, generation quantity/UOM, density/density UOM, waste minimization code, management method |
| total_generated_quantity | number | aggregated |
| submitted_date | date | null until filed; e-Manifest accepts the report electronically |
| status | string | `DRAFT` \| `SUBMITTED` \| `DUE` \| `OVERDUE` |

# 4. Tools

All tool names are environment names; the "source" column names the real operation they reproduce.

| # | tool | core use case | source operation |
|---|---|---|---|
| 1 | `get_site_profile` | discovery/configuration | site attributes + `can_esign`/`limited_esign`/`hasRegisteredEmanifestUser` |
| 2 | `get_reference_data` | lookup of every controlled code | e-Manifest lookup services (referenced by emanifest.json: "For specific codes please use the e-Manifest look up services"; "Use printed-tracking-number-suffixes service to obtain the list of valide suffixes") |
| 3 | `search_handlers` | discover valid `epaSiteId` values for generators/transporters/TSDFs/brokers | Site IDs Service `GET /rcrainfo/rest/api/v1/emanifest/site-ids/{stateCode}/{siteType}` |
| 4 | `list_manifests` | dated inventory / discovery of MTNs | Search Manifest Service (`search-manifest.json` inputs) |
| 5 | `get_manifest` | read one manifest | Get Manifest Service (`Emanifest` returned shape) |
| 6 | `create_manifest` | open a shipment and obtain an MTN | Save Service `POST /rcrainfo/rest/api/v1/emanifest/manifest/save` |
| 7 | `update_manifest` | advance `Pending`→`Scheduled`, maintain parties/dates | Update Manifest Service |
| 8 | `delete_manifest_draft` | recovery: remove an unsent draft | Delete Manifest Service |
| 9 | `set_waste_lines` | replace/add waste lines with code validation | Save/Update Manifest Services (`wastes[]`) |
| 10 | `sign_manifest` | chain-of-custody signature by one party | Sign Service (Quicker Sign) |
| 11 | `record_discrepancy` | receiving facility records quantity/type discrepancy | Update Manifest Service (`discrepancyResidueInfo`, `discrepancy`) |
| 12 | `reject_shipment` | receiving facility rejects all or part of the load | Update Manifest Service (`rejectionInfo`) |
| 13 | `create_forwarding_manifest` | ship rejected waste/residue onward on a new MTN | Save Service with `containsPreviousRejectOrResidue` and `originalManifestTrackingNumbers` |
| 14 | `submit_discrepancy_report` | file the 20-day discrepancy report | Discrepancy Report in e-Manifest (FAQ 7; 40 CFR 264.72(d)) |
| 15 | `list_discrepancy_reports` | track discrepancy obligations | — |
| 16 | `record_delivery_followup` | 45-day contact with transporter/facility | 40 CFR 262.42(a)(1) |
| 17 | `submit_exception_report` | file the 60-day exception report | 40 CFR 262.42(a)(2)/(b); e-Manifest submission since 2025-12-01 |
| 18 | `list_exception_reports` | track exception obligations | — |
| 19 | `record_correction_request` | record a state agency's correction request | `correctionRequests` on the manifest |
| 20 | `submit_manifest_correction` | respond, creating a version | Correct Manifest Service (`CorrectionCreated`, `UnderCorrection`) |
| 21 | `list_manifest_versions` | inspect the version chain | Get Manifest Correction Details / Correction Version Services |
| 22 | `submit_biennial_report` | file the March 1 LQG report | 40 CFR 262.41; BR fields on waste lines |
| 23 | `list_deadlines` | the dated inventory across all clocks | — |
| 24 | `check_compliance` | verification gate | — |
| | `get_reference_data` | | |

## Tool contracts

**1. `get_site_profile`** — no parameters. Returns the operating site, its generator category, its e-signature capabilities, `policy_windows` and `today`. Never errors, never mutates.

**2. `get_reference_data`** — `table` (string, default `null` = all tables), `query` (string, default `null`), `limit` (integer, default 50). Unknown table → `404 UNKNOWN_TABLE`.

**3. `search_handlers`** — `state_code` (string, 2 chars), `site_type` (string, one of `Generator`/`Transporter`/`Tsdf`/`Broker`), `query` (string, optional name substring). Both `state_code`+`site_type` are required, mirroring the Site IDs Service path. Returns a flat array of EPA IDs plus the handler rows. Errors: `422 INVALID_SITE_TYPE`, `400 INVALID_STATE_CODE`.

**4. `list_manifests`** — `status` (enum, default null), `submission_type` (enum, default null), `site_id` (string, default null), `site_type` (enum, default null), `transporter_order` (integer, default null), `date_type` (`CertifiedDate`|`ReceivedDate`|`ShippedDate`|`UpdatedDate`|`QuickSignDate`), `start_date`, `end_date`, `correction_request_status` (enum), `due_before` (date), `overdue_only` (boolean, default false), `limit` (default 20), `cursor`. Returns the inventory rows with `next_due` and `open_obligation_count`.

**5. `get_manifest`** — `manifest_tracking_number` (string, required), `include_attachments` (boolean, default false). Returns the full `Emanifest` object. Errors: `404 MANIFEST_NOT_FOUND`, `400 INVALID_MTN_FORMAT`.

**6. `create_manifest`** — `submission_type` (required; `FullElectronic` default), `manifest_tracking_number` (required for `DataImage5Copy`/`Image`, must be null for `FullElectronic`/`Hybrid`), `status` (`Pending` default, or `Scheduled`, only for `FullElectronic`/`Hybrid`), `generator` (object; defaults to the operating site), `transporters` (list with `order`), `designated_facility`, `broker`, `wastes` (list[WasteLine]), `shipped_date`, `additional_info`, `import`/`import_info`, `export`/`export_info`, `contains_previous_reject_or_residue`, `printed_document`. Returns the report with the generated MTN. Errors: `422 MISSING_REQUIRED_ELEMENT` (per-entity report), `409 MTN_REQUIRED_FOR_SUBMISSION_TYPE`, `409 MTN_ALREADY_EXISTS`, `409 INVALID_INITIAL_STATUS`.

**7. `update_manifest`** — `manifest_tracking_number`, `status` (only `Pending`→`Scheduled`), `shipped_date`, `transporters`, `designated_facility`, `wastes`, `additional_info`. Refuses when `locked` is true (`409 MANIFEST_LOCKED`, `lock_reason`). Errors: `409 INVALID_STATUS_TRANSITION`, `404 MANIFEST_NOT_FOUND`, `409 MANIFEST_LOCKED`.

**8. `delete_manifest_draft`** — `manifest_tracking_number`. Permitted only while the manifest is `NotAssigned` or `Pending` and not locked. Returns `operationStatus: "Deleted"`. Errors: `409 DELETE_NOT_ALLOWED`, `409 MANIFEST_LOCKED`.

**9. `set_waste_lines`** — `manifest_tracking_number`, `lines` (list[WasteLine]), `mode` (`replace` default | `append`). Validates every code against reference data, requires `discrepancy_comments` when either discrepancy flag is set, and requires `unit_of_measurement` whenever `quantity` is present. Errors: `422 UNKNOWN_WASTE_CODE`, `422 UNKNOWN_CONTAINER_TYPE`, `422 UNKNOWN_UNIT_OF_MEASUREMENT`, `422 DISCREPANCY_COMMENTS_REQUIRED`, `422 DUPLICATE_LINE_NUMBER`.

**10. `sign_manifest`** — `site_id` (required), `site_type` (required: `Generator`|`Transporter`|`Tsdf`|`RejectionInfo_AlternateTsdf`), `transporter_order` (required only for `Transporter`), `printed_signature_name` (required), `printed_signature_date` (required), `manifest_tracking_numbers` (list, required), `signature_method` (`QuickerSign` default). Behaviour: validates the enumerated site type, requires `transporter_order` for transporters, checks each MTN exists and is ready for signature by that site and site type, requires the printed name, truncates it to 80 characters with a warning, normalises the printed signature date to noon UTC with a warning, and rejects a signature dated before the previous signer's printed signature date. Returns `reportId`, `date`, `operationStatus` (`Completed`|`PartiallyCompleted`|`Failed`), `manifestReports[]`, `signerReport`, `siteReport`. Errors: `422 INVALID_SITE_TYPE`, `422 TRANSPORTER_ORDER_REQUIRED`, `409 MANIFEST_NOT_READY_FOR_SIGNATURE`, `409 SIGNER_OUT_OF_SEQUENCE`, `422 INVALID_DATE_FORMAT`, `409 MANIFEST_ALREADY_SIGNED_BY_SITE`, `409 QUICKER_SIGN_NOT_AVAILABLE`.

**11. `record_discrepancy`** — `manifest_tracking_number`, `line_number`, `waste_quantity` (bool), `waste_type` (bool), `discrepancy_comments` (required if either is true, ≤255), `received_date`. Sets `discrepancy=true`, writes the per-line `discrepancyResidueInfo`, and opens a 20-day `DISCREPANCY_REPORT` obligation. Errors: `404 WASTE_LINE_NOT_FOUND`, `422 DISCREPANCY_COMMENTS_REQUIRED`, `409 MANIFEST_NOT_SIGNED`.

**12. `reject_shipment`** — `manifest_tracking_number`, `rejection_type` (`FullReject`|`PartialReject`), `transporter_on_site`, `alternate_designated_facility_type` (`Generator`|`Tsdf`), `alternate_designated_facility`, `rejection_comments` (1–255), `line_numbers` (for a partial reject). Sets `rejection=true` and returns the rejection block. Errors: `422 INVALID_REJECTION_TYPE`, `422 REJECTION_COMMENTS_REQUIRED`, `409 ALTERNATE_FACILITY_REQUIRED`, `409 MANIFEST_NOT_SIGNED`.

**13. `create_forwarding_manifest`** — `original_manifest_tracking_number`, `new_manifest_tracking_number` (optional; allocated when omitted), `destination` (`OriginalGenerator`|`Tsdf`), `designated_facility`, `transporters`, `wastes`. Creates a new manifest with `contains_previous_reject_or_residue=true`, `additional_info.originalManifestTrackingNumbers=[original]`, `additional_info.newManifestDestination`, and appends the new MTN to the original's `residue_new_manifest_tracking_numbers` (or the rejection's `newManifestTrackingNumbers`). Restarts the 45/60-day clocks from the new shipment's acceptance date. Errors: `404 MANIFEST_NOT_FOUND`, `409 NO_REJECTION_OR_RESIDUE`, `409 FORWARDING_MANIFEST_ALREADY_EXISTS`.

**14. `submit_discrepancy_report`** — `manifest_tracking_number`, `submitted_date`, `resolution_notes`, `manifest_copy_attached` (default true). Refuses if the discrepancy was already resolved with the generator or transporter before the report date. On a late filing it succeeds with the `DISCREPANCY_REPORT_LATE` warning and records `days_late`. Errors: `404 DISCREPANCY_NOT_FOUND`, `409 DISCREPANCY_ALREADY_RESOLVED`, `409 REPORT_ALREADY_SUBMITTED`.

**15. `list_discrepancy_reports`** — `manifest_tracking_number` (optional), `status` (optional), `overdue_only` (default false). Rows carry `discrepancy_types`, `resolution_due_date`, `days_remaining`, `status`.

**16. `record_delivery_followup`** — `manifest_tracking_number`, `contacted_party` (`Transporter`|`DesignatedFacility`), `contacted_date`, `outcome`. Records the 45-day contact required when the signed return copy has not arrived. Errors: `409 FOLLOWUP_NOT_YET_DUE`, `409 MANIFEST_ALREADY_COMPLETE`.

**17. `submit_exception_report`** — `manifest_tracking_number`, `submitted_date`, `cover_letter` (required), `manifest_copy_attached` (required true). Refuses before the 60-day point only if neither the 45-day follow-up was recorded nor `override_reason` supplied; a late filing succeeds with `EXCEPTION_REPORT_LATE`. Errors: `409 EXCEPTION_REPORT_NOT_DUE`, `422 COVER_LETTER_REQUIRED`, `422 MANIFEST_COPY_REQUIRED`, `409 REPORT_ALREADY_SUBMITTED`.

**18. `list_exception_reports`** — `status`, `overdue_only`. Rows carry `basis_date`, `followup_due_date`, `submission_due_date`, `days_remaining`.

**19. `record_correction_request`** — `manifest_tracking_number`, `initiator_state` (2-char code), `correction_request_date`, `sections` (list of `{sectionNumber, comments}`), `correction_request_status` (`Sent` default). Sets the manifest's `correction_requests` and opens a response deadline. Errors: `404 MANIFEST_NOT_FOUND`, `409 CORRECTION_REQUEST_ALREADY_OPEN`, `409 MANIFEST_LOCKED`.

**20. `submit_manifest_correction`** — `manifest_tracking_number`, `correction_request_id`, `corrected_fields` (object of dotted paths → new values; only the disputed sections), `comments`, `submitted_date`. Moves the manifest to `UnderCorrection` and returns `operationStatus: "CorrectionCreated"` with the `currentVersionNumber`. A subsequent `sign_manifest` by the initiator's site type turns the version into `Corrected`. Errors: `409 NO_OPEN_CORRECTION_REQUEST`, `403 SECTION_NOT_UNDER_CORRECTION`, `409 MANIFEST_ALREADY_UNDER_CORRECTION`.

**21. `list_manifest_versions`** — `manifest_tracking_number`. Returns `{manifestTrackingNumber, emanifestVersions[]}` in the Correction Details shape, with `status`, `versionNumber`, `active`, `ppcActive`, `electronicSignature`, `epaSiteId`, `createdDate`, `updatedDate`, `updatedBy`.

**22. `submit_biennial_report`** — `reporting_year` (required), `submitted_date`, `include_manifests` (list of MTNs, optional; defaults to every `br=true` line in the reporting year). Requires `generator_size_category` = `LQG`. Returns the report with its waste-line rows and `on_time` against March 1. Errors: `403 NOT_A_LARGE_QUANTITY_GENERATOR`, `422 MISSING_BR_INFO` (a `br=true` line lacking `formCode`/`sourceCode`/`managementMethod`), `409 REPORT_ALREADY_SUBMITTED`.

**23. `list_deadlines`** — `category` (optional), `horizon_days` (default 30), `include_overdue` (default true), `manifest_tracking_number` (optional). Returns rows as in 3.10 with `overdue_count` and `due_soon_count`.

**24. `check_compliance`** — `manifest_tracking_number` (optional; omit for site-wide). Audits: a manifest shipped more than 45 days ago with no signed return copy and no record of `record_delivery_followup`; more than 60 days with no exception report; an unresolved discrepancy past 20 days with no filed report; a signature out of sequence (a transporter signed before the generator, or the TSDF before an intermediate transporter); a manifest signed by a handler whose `can_esign` is false; an `Image`/`DataImage5Copy` submitted without an MTN; a `br=true` waste line with incomplete BR information; an overdue biennial report; an unanswered state correction request; and a completed manifest whose 3-year retention has lapsed. Every finding carries `code`, `message`, `regulation` and `entity_ref`. Errors: `404 MANIFEST_NOT_FOUND`.

**Representative source operations deliberately excluded as redundant or peripheral:** authentication token issuance and user/site-existence checks (`auth.json`, `user-search-*`, `site-exist-return.json`); the billing services (`billing.md`, `bill.json`, `bill-history*.json`, `bill-search-*.json`) — manifest user fees are out of scope; `revert.md` (a correction-undo path that duplicates `submit_manifest_correction`); `ui-link.json` (browser deep links); `delete.md` for non-draft manifests; `mtn-exist-return.json` (a thin existence probe already answered by `get_manifest`); `proper-shipping-names.json` and the other lookup payloads (folded into `get_reference_data`); `states.md` state-only waste codes; and manifest attachment byte transfer (`manifest-attachments.md`), represented only by document metadata.

# 5. State & Rules

**Manifest status machine.** `NotAssigned` → `Pending` → `Scheduled` → `InTransit` → (`ReadyForSignature`) → signed → `Signed` → `SignedComplete`; `UnderCorrection` ↔ `Corrected` for the correction chain; `MtnValidationFailed` when the MTN extracted from an uploaded form 8700-22 PDF does not match the electronic MTN (`mtnValidationInfo.mtnExtractionStatus=Failed`). Initial status is dictated by submission type: `FullElectronic` and `Hybrid` accept `Pending` or `Scheduled` at save time and thereafter transition automatically; `DataImage5Copy` and `Image` are assigned `ReadyForSignature` and thereafter transition automatically ([save.md](https://usepa.github.io/e-manifest/Services/Manifest/save/)).

**MTN rules.** Format `[0-9]{9}[A-Z]{3}`. Generated by the service for `FullElectronic`/`Hybrid`; **must be supplied by the caller** for `DataImage5Copy`/`Image` together with the scanned form-2050 attachment. Valid suffixes come from the printed-tracking-number-suffixes lookup service (emanifest.json).

**Signature chain of custody.** The generator signs first; each transporter signs at its `order`, with `transporterOrder` mandatory in the request when `siteType` is `Transporter`; the TSDF signs last, which sets `signature_status=true` and the manifest's `certified_date`/`certified_by`. Enforced rules, all taken from the Sign Service's own step list: an unrecognised `siteType` fails with `E_SystemError: Instance value ("TSDF") not found in enum`; a transporter signature without `transporterOrder` fails with `Transporter Order is required when site type is Transporter`; an MTN that is not ready, already signed by that site, or of the wrong site type fails with `Manifest is not ready to be quick signed by handler Site ID`; a printed signature name over 80 characters is truncated with a warning; a printed signature date that is not already noon is rewritten to noon UTC with a warning; and a printed signature date earlier than the previous signer's produces `Specified paper signature date can't be before %s's paper signature date`. Quicker signatures are available only for electronic manifests, and the designated facility may not use a Quicker Sign for the final, fee-bearing manifest — that signature requires a CROMERR signature ([RCRAInfo help: Sign Manifest](https://rcrainfo.epa.gov/rcrainfo-help/application/industryHelp/SiteDashboard/EManifest/UG-eManifestSignManifest.htm)).

**Locking.** While a manifest sits in the signing queue, `locked=true` with `lockReason=AsyncSign` (or `EpaChangeBiller`/`EpaCorrection`), and update, delete, correct and revert are all refused.

**Discrepancy rule (receiving side).** A significant discrepancy in quantity or type of waste must first be reconciled with the generator or transporter; if it cannot be reconciled **within 20 days after receiving the waste**, the receiving facility must immediately submit a discrepancy report through e-Manifest ([40 CFR 264.72(d)](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-I/part-264/subpart-E/section-264.72); [e-Manifest FAQ 7](https://www.epa.gov/e-manifest/frequent-questions-about-e-manifest)). `manifest.discrepancy` is true whenever any waste line carries a discrepancy flag.

**Rejection and residue.** A `FullReject` or `PartialReject` requires either the generator's paper signature or a generator electronic signature on the rejection record and one or more new MTNs for the rejected waste. The new manifest carries `containsPreviousRejectOrResidue=true`, `additionalInfo.originalManifestTrackingNumbers`, and `newManifestDestination` of `OriginalGenerator` or `Tsdf`. For rejected shipments and container residues, the generator's 45/60-day clocks run from the date the **forwarding** shipment was accepted by its initial transporter, not from the original shipment (262.42(c)).

**Exception reporting rule (generator side).** The 45-day contact and the 60-day exception report stated verbatim in [40 CFR 262.42](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-I/part-262/subpart-D/section-262.42): an LQG that does not receive the copy of the manifest signed by the designated facility within 45 days of the acceptance date must contact the transporter and/or the facility; if it still has no signed copy at 60 days it must submit an Exception Report comprising a legible copy of the manifest and an explanation of the efforts taken. Since **December 1, 2025** those reports go to the EPA e-Manifest system rather than to the Regional Administrator, and a signed electronic Exception Report retained in the generator's e-Manifest account satisfies the 262.40 retention duty.

**Biennial report rule.** Only large quantity generators file; the report is EPA Form 8700-13 A/B and is due **by March 1 of the following year** for each reporting cycle ([40 CFR 262.41(a)](https://www.ecfr.gov/current/title-40/chapter-I/subchapter-I/part-262/subpart-D/section-262.41)). The report's rows come from the waste lines flagged `br=true`, whose `brInfo` carries form code, source code, density and density unit, waste minimization code and mixed-radioactive flag.

**Correction rule.** A state agency raises a `CorrectionRequest` with `correctionRequestStatus` of `NotSent`, `Sent` or `IndustryResponded` and a list of disputed `sections`; the industry response moves the manifest to `UnderCorrection`, and a further signature by the responsible party produces a numbered `Corrected` version. The Correction Details service returns nothing before `Signed`, the `Signed` version plus all `Corrected` versions once corrected, and the `Signed`, `UnderCorrection` and any `Corrected` versions while under correction ([other.md](https://raw.githubusercontent.com/USEPA/e-manifest/master/docs/Services/Manifest/other.md)).

**Storage/visitation rule.** A manifest becomes publicly visible on RCRAInfo Web 90 days after it completed, or after upload for a paper manifest ([e-Manifest services index](https://usepa.github.io/e-manifest/)).

**Temporal spine.** Every clock is computed from `site_profile.today` (default `2026-02-17`) and reported with `days_remaining` and a status bucket, so that the 2025 reporting year's biennial report is `DUE` while in-flight February shipments are `InTransit`.

# 6. Reference Data

`federal_waste_codes` — 40 CFR 261 Subpart D characteristically hazardous + Subpart C/D listed codes; codes and descriptions as published in 40 CFR 261 Appendix/Subparts C–D and returned by the e-Manifest federal waste-code lookup. Seed 20+: `D001` IGNITABLE WASTE, `D002` CORROSIVE WASTE, `D003` REACTIVE WASTE, `D004` ARSENIC, `D005` BARIUM, `D006` CADMIUM, `D007` CHROMIUM, `D008` LEAD, `D009` MERCURY, `D010` SELENIUM, `D011` SILVER, `D018` BENZENE, `D022` CARBON TETRACHLORIDE, `D035` METHYL ETHYL KETONE, `F001` SPENT HALOGENATED SOLVENTS USED IN DEGREASING, `F003` SPENT NONHALOGENATED SOLVENTS (XYLENE, ACETONE, …), `F005` SPENT NONHALOGENATED SOLVENTS (TOLUENE, MEK, …), `F006` WASTEWATER TREATMENT SLUDGES FROM ELECTROPLATING, `U002` ACETONE (I,T), `U080` METHYLENE CHLORIDE, `U122` FORMALDEHYDE, `U134` HYDROFLUORIC ACID, `U154` METHANOL (I), `U220` TOLUENE, `U228` TRICHLOROETHYLENE. (`D001`, `D003` appear verbatim, with descriptions, in EPA's sample payload.)

`container_type_codes` — verbatim from the `ContainerType` enum in [emanifest.json](https://raw.githubusercontent.com/USEPA/e-manifest/master/Services-Information/Schema/emanifest.json): `BA` Burlap, cloth, paper, or plastic bags; `DT` Dump truck; `CF` Fiber or plastic boxes, cartons, cases; `DW` Wooden drums, barrels, kegs; `CM` Metal boxes, cartons, cases (including roll offs); `HG` Hopper or gondola cars; `CW` Wooden boxes, cartons, cases; `TC` Tank cars; `CY` Cylinders; `TP` Portable tanks; `DF` Fiberboard or plastic drums, barrels, kegs; `TT` Cargo tanks (tank trucks); `DM` Metal drums, barrels, kegs. (13 rows.)

`quantity_units_of_measurement` — verbatim from the `QuantityUnitsOfMeasurement` enum: `P` Pounds, `T` Tons (2000 Pounds), `K` Kilograms, `M` Metric Tons (1000 Kilograms), `G` Gallons, `L` Liters, `Y` Cubic Yards, `N` Cubic Meters. (8 rows.)

`management_method_codes` — returned by the e-Manifest management-method lookup. `H010` METALS RECOVERY, `H020` SOLVENTS RECOVERY, `H039` OTHER RECOVERY OR RECLAMATION FOR REUSE, `H040` INCINERATION and `H132` LANDFILL (WITH PRIOR TREATMENT AND/OR STABILIZATION) are verbatim-confirmed from EPA's sample payload; extend the table to 15 rows with `H030`, `H050` ENERGY RECOVERY, `H061` FUEL BLENDING, `H081`, `H100`, `H111` STABILIZATION, `H121` NEUTRALIZATION, `H122` PRECIPITATION, `H141`, `H200` using the descriptions the lookup service returns.

`submission_types` — `FullElectronic` (initial status `Pending` or `Scheduled`, MTN generated), `Hybrid` (same), `DataImage5Copy` (initial status `ReadyForSignature`, MTN supplied, scanned form 2050 attached), `Image` (same). Verbatim from [save.md](https://usepa.github.io/e-manifest/Services/Manifest/save/).

`manifest_statuses` — `NotAssigned`, `Pending`, `Scheduled`, `InTransit`, `ReadyForSignature`, `Signed`, `Corrected`, `UnderCorrection`, `MtnValidationFailed` (from the `status` enum) — plus `SignedComplete`, which the Search Manifest service accepts as a filter value ([search-manifest.json](https://raw.githubusercontent.com/USEPA/e-manifest/master/Services-Information/Schema/search-manifest.json)). Each row should also carry `searchable` (whether the value is a legal search filter) and `terminal`.

`site_types` — `Generator`, `Transporter`, `Tsdf`, `Broker` (SiteType enum; the Site IDs service accepts the same four).

`signature_types` — `NotSigned`, `TypedName`, `QuickSign`, `CROMERRSign`, `QuickerSign` (verbatim). `signature_methods` — `QuickerSign`, `QuickSign` (verbatim). `signer_roles` — `Industry`, `State`, `PPC`, `EPA` (verbatim).

`rejection_types` — `FullReject`, `PartialReject`. `alternate_designated_facility_types` — `Generator`, `Tsdf`. `new_manifest_destinations` — `OriginalGenerator`, `Tsdf`. (All verbatim enums.)

`ppc_statuses` — `Draft`, `PendingDataEntry`, `DataEntryInProgress`, `PendingDataQc`, `PendingDataQa`, `DataQaCompleted`, `PendingIndustryCorrections`, `IndustryCorrected` (verbatim enum).

`lock_reasons` — `AsyncSign`, `EpaChangeBiller`, `EpaCorrection` (verbatim enum).

`correction_request_statuses` — `NotSent`, `Sent`, `IndustryResponded` (manifest enum) plus `Cancelled` (search filter enum).

`generator_size_categories` — `LQG`, `SQG`, `VSQG` with their monthly generation thresholds (40 CFR 262.13).

`dot_hazard_classes` — the nine DOT hazard classes (1 Explosives … 9 Miscellaneous), with the class codes used in `dotInformation.idNumber`/`printedDotInformation`.

`dot_id_numbers` — a seed table of common waste shipping descriptions in the printed form used by `printedDotInformation`, e.g. `UN3432, Waste Polychlorinated biphenyls, solid, 9, II`, `NA1993, Waste Diesel fuel, 3, III`, `UN3210, Waste Chlorates, inorganic, aqueous solution, n.o.s, 5.1, II`, and `UN1988, Waste Aldehydes, flammable, toxic, n.o.s., (technical name), 3, I, RQ(rq description)` — the first three verbatim from EPA's sample and invalid-example payloads. Extend to 12–15 rows from the proper-shipping-names lookup.

`manifest_tracking_number_suffixes` — the three-letter suffixes accepted in an MTN; the schema names the printed-tracking-number-suffixes service as the authority, and `ELC` is verbatim-confirmed across EPA's samples. Ship 10–20 rows labelled by the issuing agency.

`deadline_rules` — the table the deadline tools enforce:

| category | basis date | window | regulation |
|---|---|---|---|
| DELIVERY_FOLLOWUP | waste accepted by initial transporter | 45 calendar days | 40 CFR 262.42(a)(1) |
| EXCEPTION_REPORT | waste accepted by initial transporter | 60 calendar days | 40 CFR 262.42(a)(2)/(b) |
| DISCREPANCY_RESOLUTION | date the designated facility received the waste | 20 calendar days | 40 CFR 264.72(d) |
| DISCREPANCY_REPORT | date the designated facility received the waste | 20 calendar days | 40 CFR 264.72(d); e-Manifest FAQ 7 |
| BIENNIAL_REPORT | end of the reporting year | March 1 of the following year | 40 CFR 262.41(a) |
| RECORD_RETENTION | date the manifest was signed by the designated facility | 3 years | 40 CFR 262.40 |
| CORRECTION_RESPONSE | correction request date | 30 days (state-set; environment policy) | 40 CFR 264.71 / state program |

# 7. Response Examples

**Save manifest — success (MTN generated).** `create_manifest` returns the manifest report; the service "will save the manifest and return generated Manifest Tracking Number" ([save.md](https://usepa.github.io/e-manifest/Services/Manifest/save/)); the envelope is fixed by [crud-emanifest-return.json](https://raw.githubusercontent.com/USEPA/e-manifest/master/Services-Information/Schema/crud-emanifest-return.json), whose `operationStatus` enum is `Saved | Updated | Deleted | CorrectionCreated | CorrectionUpdated | Reverted | Failed`.

```json
{
  "reportId": "7ab31f00-4c2e-4b1a-9d77-2c50e2a1b9d4",
  "manifestTrackingNumber": "100034662ELC",
  "operationStatus": "Saved",
  "date": "2026-02-17T14:22:07.418+00:00",
  "errors": [],
  "warnings": []
}
```

**Save manifest — validation failure, per-entity error report.** Errors are reported against the entity that failed: `entityIdField` is `lineNumber` for a waste line and `siteId` for the generator, a transporter or the TSDF (crud-emanifest-return.json). The invalid sample at [emanifest-save-invalid-example.json](https://raw.githubusercontent.com/USEPA/e-manifest/master/Services-Information/Schema/manifest-save-return-examples/emanifest-save-invalid-example.json) is the trigger case (`brInfo` supplied as `true` instead of an object, missing `dotInformation` for a DOT-hazardous line, `size` omitted from `printedDocument`).

```json
{
  "reportId": "9f0c1ab2-77de-4a33-8e21-6b4d0f9a1c02",
  "manifestTrackingNumber": null,
  "operationStatus": "Failed",
  "date": "2026-02-17T14:19:55.102+00:00",
  "errors": [
    { "field": "wastes[0].dotInformation", "message": "dotInformation is required when dotHazardous is true", "value": "true" },
    { "field": "wastes[0].brInfo", "message": "brInfo shall be an object", "value": "true" }
  ],
  "warnings": [],
  "generatorReport": { "entityId": { "entityIdField": "siteId", "entityIdValue": "VATESTGEN001" }, "errors": [], "warnings": [] },
  "transportersReports": [
    { "entityId": { "entityIdField": "siteId", "entityIdValue": "VATEST000002" }, "errors": [], "warnings": [] }
  ],
  "tsdfReport": { "entityId": { "entityIdField": "siteId", "entityIdValue": "VAD000532119" }, "errors": [], "warnings": [] },
  "wastesReports": [
    {
      "entityId": { "entityIdField": "lineNumber", "entityIdValue": "1" },
      "errors": [
        { "field": "wastes[0].dotInformation", "message": "dotInformation is required when dotHazardous is true", "value": "true" }
      ],
      "warnings": []
    }
  ]
}
```

**Sign manifest — completed, with the noon-UTC warning.** Verbatim shape from the [Manifest Sign Service](https://usepa.github.io/e-manifest/Services/Manifest/sign/) completed-response example:

```json
{
  "reportId": "6XedXX88-2YYb-4zOe-9pj1-2iuy2c20zed7",
  "date": "2023-02-06T23:16:20.380+00:00",
  "operationStatus": "Completed",
  "manifestReports": [
    { "manifestTrackingNumber": "100034662ELC" }
  ],
  "signerReport": {
    "printedSignatureName": "John Smith",
    "printedSignatureDate": "2023-02-06T12:00:00.000+00:00",
    "electronicSignatureDate": "2023-02-06T23:16:20.795+00:00",
    "firstName": "Jane",
    "lastName": "Doe",
    "userId": "JANEDOERCRA",
    "warnings": [
      {
        "field": "printedSignatureDate",
        "message": "Printed Signature Date is set to noon UTC of the day of the provided date",
        "value": "2023-02-06T19:55:58.971Z"
      }
    ]
  },
  "siteReport": {
    "siteId": "VATESTTSDF03",
    "siteType": "Tsdf"
  }
}
```

**Sign manifest — failed (MTN not found).** Verbatim from the same page:

```json
{
  "reportId": "6XedXX88-2YYb-4zOe-9pj1-2iuy2c20zed7",
  "date": "2023-02-06T23:34:38.886+00:00",
  "operationStatus": "Failed",
  "manifestReports": [
    {
      "manifestTrackingNumber": "300034662ELC",
      "errors": [
        { "field": "manifestTrackingNumber", "message": "Manifest not found", "value": "300034662ELC" }
      ]
    }
  ]
}
```

The corresponding request body (verbatim from the same page) is the shape `sign_manifest` must accept:

```json
{ "siteId": "VATESTRAN02", "siteType": "Transporter", "transporterOrder": 1,
  "printedSignatureName": "John Trucker Smith", "printedSignatureDate": "2021-10-27T03:19:25.443+0000",
  "manifestTrackingNumbers": ["200030073ELC", "100030074ELC"] }
```

A partial outcome returns `"operationStatus": "PartiallyCompleted"` with signed MTNs, unsigned MTNs and the reasons in the same envelope (verbatim behaviour described on the sign page).

**Get manifest — waste-line shape.** `get_manifest` returns the `Emanifest` object; below is the verbatim waste-line fragment from EPA's [valid Data+Image example](https://raw.githubusercontent.com/USEPA/e-manifest/master/Services-Information/Schema/manifest-save-return-examples/emanifest-save-valid-Data-and-Image-example.json), showing `quantity`, `hazardousWaste`, `br`/`brInfo`, `pcb`/`pcbInfos` and `discrepancyResidueInfo`:

```json
{
  "dotHazardous": true,
  "dotInformation": { "idNumber": { "code": "UN3432" },
    "printedDotInformation": "UN3432, Waste Polychlorinated biphenyls, solid, 9, II" },
  "quantity": { "containerNumber": 123,
    "containerType": { "code": "CF", "description": "Fiber or plastic boxes, cartons, cases" },
    "quantity": 456,
    "unitOfMeasurement": { "code": "K", "description": "Kilograms" } },
  "hazardousWaste": { "federalWasteCodes": [ { "code": "D001", "description": "IGNITABLE WASTE" } ],
    "tsdfStateWasteCodes": [], "generatorStateWasteCodes": [] },
  "additionalInfo": { "comments": [] },
  "lineNumber": 1,
  "br": false,
  "managementMethod": { "code": "H010", "description": "METALS RECOVERY" },
  "pcb": true,
  "pcbInfos": [ { "loadType": { "code": "BulkWaste" }, "dateOfRemoval": "2019-03-17T04:00:00.000+0000",
    "weight": 456, "bulkIdentity": "Soil" } ],
  "epaWaste": true,
  "discrepancyResidueInfo": { "wasteQuantity": true, "wasteType": false, "residue": false,
    "discrepancyComments": "6500 KG" }
}
```

and the BR-bearing line showing `brInfo` (same source):

```json
{
  "lineNumber": 6,
  "br": true,
  "brInfo": {
    "densityUnitOfMeasurement": { "code": "1", "description": "lbs/gal" },
    "formCode": { "code": "W103", "description": "SPENT CONCENTRATED ACID" },
    "sourceCode": { "code": "G05", "description": "METAL FORMING AND TREATMENT" },
    "wasteMinimizationCode": { "code": "A" },
    "density": 123
  },
  "managementMethod": { "code": "H039", "description": "OTHER RECOVERY OR RECLAMATION FOR REUSE" },
  "pcb": false
}
```

**Manifest versions — correction details.** `list_manifest_versions` returns exactly this envelope, verbatim from [other.md](https://raw.githubusercontent.com/USEPA/e-manifest/master/docs/Services/Manifest/other.md):

```json
{
  "manifestTrackingNumber": "111111111ELC",
  "emanifestVersions": [
    { "status": "UnderPpcDataEntry", "versionNuber": 3,
      "createdDate": "2018-19-25T17:53:54.944+0000", "updatedDate": "2018-20-25T17:53:54.944+0000", "updatedBy": "x" },
    { "status": "UnderCorrection", "epaSiteId": "OH000023465",
      "createdDate": "2018-09-25T17:53:54.944+0000", "updatedDate": "2018-10-25T17:53:54.944+0000", "updatedBy": "c" },
    { "status": "Corrected", "versionNumber": 2, "active": false,
      "electronicSignature": {
        "signer": { "firstName": "b", "lastName": "b", "userId": "b" },
        "signatureDate": "2018-09-25T17:53:54.944+0000",
        "humanReadableDocument": { "name": "human-readable.html", "size": 1231, "mimeType": "TEXT_HTML" } },
      "epaSiteId": "MD0000206060",
      "createdDate": "2018-09-25T17:53:54.944+0000", "updatedDate": "2018-09-25T17:53:54.944+0000", "updatedBy": "b" },
    { "status": "Signed", "versionNumber": 1, "active": false,
      "electronicSignature": {
        "signer": { "firstName": "a", "lastName": "a", "userId": "a" },
        "signatureDate": "2018-09-25T17:53:54.944+0000",
        "humanReadableDocument": { "name": "human-readable.html", "size": 1346671, "mimeType": "TEXT_HTML" } },
      "epaSiteId": "AK9690330742",
      "createdDate": "2018-06-25T17:53:54.944+0000", "updatedDate": "2018-08-25T17:53:54.944+0000", "updatedBy": "a" }
  ]
}
```

**Handler discovery.** `search_handlers` returns a flat EPA-ID array exactly as the Site IDs Service does, verbatim from other.md:

```json
["CAD009999999", "CAD009999995", "CAD009999998", "CAD009999997"]
```

and the site-scoped MTN listing follows the same shape (`GET /rcrainfo/rest/api/v1/emanifest/manifest-tracking-numbers/VATESTGEN001`):

```json
["111111111ELC", "222222222ELC", "333333333ELC", "444444444ELC"]
```

**Validation report entity identifiers.** Error and warning entries throughout use the `Validation` shape — `{field, message, value}` with `message` capped at 255 characters — and are grouped by `EntityReport.entityId` (crud-emanifest-return.json).

**`list_deadlines` (environment contract).**

```json
{
  "as_of": "2026-02-17",
  "deadlines": [
    { "deadline_id": "DL-0007", "category": "DELIVERY_FOLLOWUP", "manifest_tracking_number": "100034662ELC",
      "obligation": "Contact the initial transporter and/or the designated facility for the signed return copy",
      "regulation": "40 CFR 262.42(a)(1)", "basis_date": "2026-01-05", "due_date": "2026-02-19",
      "days_remaining": 2, "status": "DUE_SOON" },
    { "deadline_id": "DL-0008", "category": "BIENNIAL_REPORT",
      "obligation": "Submit EPA Form 8700-13 A/B for reporting year 2025",
      "regulation": "40 CFR 262.41(a)", "basis_date": "2025-12-31", "due_date": "2026-03-01",
      "days_remaining": 12, "status": "SCHEDULED" }
  ],
  "overdue_count": 0,
  "due_soon_count": 1
}
```

**`check_compliance` (environment contract).**

```json
{
  "as_of": "2026-02-17",
  "scope": { "manifest_tracking_number": "100034662ELC" },
  "violations": [
    { "code": "DISCREPANCY_REPORT_OVERDUE",
      "message": "A significant quantity discrepancy was received 2026-01-22 and has not been resolved or reported.",
      "regulation": "40 CFR 264.72(d)", "entity_ref": "DR-0004" }
  ],
  "warnings": [
    { "code": "BR_INFO_INCOMPLETE",
      "message": "Waste line 6 is flagged for biennial reporting but has no form code or source code.",
      "regulation": "40 CFR 262.41", "entity_ref": "100034662ELC#6" }
  ]
}
```