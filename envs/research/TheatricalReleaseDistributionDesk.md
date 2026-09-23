# TheatricalReleaseDistributionDesk

## 1. Direction

A **theatrical distribution, DCP/KDM key-delivery and box-office settlement desk** for one independent film distributor — the counterparty system to the exhibitor-side booking/ticketing world, and the one film-domain environment in the catalogue. It fills the `film` domain gap (currently 0 environments; the only `film` vertical available is a torrent index) and, unlike anything already sketched, it is driven by *content-security clocks* — a KDM is a signed, per-device, time-boxed key envelope whose validity window must cover a contracted playdate, so the desk's whole state machine is "is this encrypted composition playable at this screen, on these dates, under these commercial terms".

## 2. Overview

The desk belongs to an independent distributor of record. It registers titles (with real EIDR content IDs), opens dated theatrical release windows, masters **Compositions** (CPLs) whose human-readable name is the ISDCF Digital Cinema Naming Convention string carried in `//ContentTitleText`, ships **DCP packages** to cinemas, books **screens** under film-hire terms, and issues **Key Delivery Messages** — one per (Composition UUID, media-block certificate thumbprint) pair, each with `ContentKeysNotValidBefore` / `ContentKeysNotValidAfter` (`source: https://cinepedia.com/security/key-delivery-message/`; `source: https://standards.iteh.ai/catalog/standards/iso/cff8f6d8-0784-49fa-9e86-680f3213d628/iso-26430-1-2008`). Bookings draw KDMs and shipments into existence; shipments and ingests feed the dated obligation inventory; weekly box-office reports from the exhibitor feed the film-rental settlement. The proprietary content-security relationship is the spine: **no confirmed booking → no KDM; no registered unexpired server certificate → no KDM; no KDM covering the playdate → the show does not play and the title is in breach of its window.**

## 3. Entities

### 3.1 DistributorProfile
*Purpose:* account-level seed: the distributor's EIDR party identity, its ISDCF studio/facility codes used inside every DCP name, the signing identity that stamps KDMs, the negotiated policy windows every deadline reads, and the simulated clock.
*Lifecycle:* read-only; never mutated.

| field | type | constraints / default | description |
|---|---|---|---|
| distributor_name | string | — | Distributor of record. |
| eidr_party_id | string | `10.5240/XXXX-XXXX-XXXX-XXXX-XXXX-X` | Party DOI registered with the Entertainment Identifier Registry (`source: https://www.rfc-editor.org/info/rfc7302/`). |
| studio_code | string | ≤3 chars A–Z, uppercase | ISDCF studio code placed in field 8 of every DCP name; `NULL` when none applies (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`). |
| facility_code | string | exactly 3 chars, or `NUL` | ISDCF facility code for packages this desk masters (`source: https://www.isdcf.com/registry/general/`). |
| kdm_signer_subject | string | X.509 SubjectName | Signer identity carried in every KDM (`source: https://cinepedia.com/security/key-delivery-message/`). |
| kdm_signer_thumbprint | string | 40 hex chars | SHA-1 thumbprint of the signer certificate. |
| fulfillment_facility | string | — | Neutral facility that re-issues exhibition KDMs from the D-KDM (`source: https://cinepedia.com/security/key-delivery-message/`). |
| default_territory_code | string | one of `territory_rating_codes` | Territory placed in field 5 of a DCP name; default `INT`. |
| policy_windows | dict | see below | Every derived clock reads this. |
| today | string | ISO-8601 date | Simulated current date; basis of every `hours_remaining` / `days_remaining`. |

`policy_windows` defaults: `{dcp_delivery_lead_days: 14, dcp_ingest_lead_days: 2, kdm_issue_lead_days: 2, kdm_window_grace_hours: 6, kdm_default_window_days: 7, kdm_max_window_days: 30, booking_confirmation_lead_days: 7, holdover_decision_days_before_end: 3, shipment_transit_days: 3, box_office_report_days_after_week_end: 3, on_account_payment_days_after_week_start: 21, film_rental_settlement_days_after_run: 30, certificate_warning_days: 90}`. The 6-hour figure is the DCI-permitted continuation of a show already in progress past `ContentKeysNotValidAfter` (`source: https://files.isdcf.com/papers/ISDCF-Doc5-kdm-certs.pdf`); the 21-day figure is the industry on-account practice ("an average of 21 days after a playdate week began, theatre operators will make on-account estimate payments") (`source: https://celluloidjunkie.com/2015/05/08/dissecting-dispute-disney-cinema-owners-film-rental-terms/`); the 30-day figure follows standard exhibitor payment terms ("payment within 30 days of screening") (`source: https://kinolorber.com/exhibitor-information`).

### 3.2 Feature
*Purpose:* the title as an audiovisual work, with its registry identity and the structural facts every Composition must agree with.

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `feat_*` | Desk identifier. |
| title | string | 1–120 chars | Working title. |
| eidr_id | string | required, unique, DOI form | Content ID, e.g. `10.5240/34FF-5D79-E92A-86DB-0B99-K` (`source: https://ui.eidr.org/view/content?id=10.5240/34FF-5D79-E92A-86DB-0B99-K`). |
| content_kind | string | one of `content_kinds` | ISDCF content type the feature asserts; a DCP named `FTR` must carry Content Kind `feature` (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`). |
| runtime_minutes | integer | > 0 | Drives playdate show counts. |
| original_language | string | ISDCF language code, uppercase | Field 4 primary code. |
| native_aspect_ratio | string | e.g. `1.85`, `2.39`, `2.00` | Must be packageable into Flat or Scope (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`). |
| distributor_share_default_pct | float | 0–100 | Default film-hire percentage for this title. |
| state | string | `registered`→`in_release`→`closed`; default `registered` | Lifecycle. |
| release_window_ids | list[string] | derived | Windows opened for the title. |

### 3.3 ReleaseWindow
*Purpose:* the dated theatrical commitment in a territory: the run the desk books into and the period keys must cover.

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `win_*` | Desk identifier. |
| feature_id | string | must exist | Owning Feature. |
| name | string | — | e.g. `Domestic wide`. |
| territory | string | one of `territory_rating_codes` | Playing territory; `INT` allowed. |
| release_type | string | `wide`, `limited`, `exclusive`, `event` | Programming posture. |
| window_start | string | ISO date | First playdate day. |
| window_end | string | ISO date, ≥ window_start | Last contracted playdate day. |
| minimum_screens | integer | ≥ 0 | Wide-release obligation. |
| holdover_allowed | boolean | default true | Whether bookings may be extended. |
| status | string | `planned`→`booking_open`→`booked`→`in_release`→`closed`; default `planned` | Lifecycle. |

### 3.4 Composition (CPL)
*Purpose:* one playable composition — the object a KDM addresses and a DCP name describes. Carries the DCNC string in `ContentTitleText`, the CPL UUID, and the essence key IDs that encryption creates (`source: https://www.isdcf.com/registry/general/`; `source: https://cinepedia.com/security/key-delivery-message/`).

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `cpl_*` | Desk identifier. |
| feature_id | string | must exist | Owning Feature. |
| cpl_uuid | string | UUID per RFC 4122, unique | Composition identifier the KDM carries (`source: https://cinepedia.com/security/key-delivery-message/`). |
| content_title_text | string | must pass `validate_dcpc_name` | The DCNC name, verbatim in `//CompositionPlaylist//ContentTitleText` (`source: https://www.isdcf.com/registry/general/`). |
| full_content_title_text | string | plain title | `//CompositionMetadataAsset//FullContentTitleText`, the actual title (`source: https://www.isdcf.com/registry/general/`). |
| composition_metadata_asset | dict | `{language, content_kind, version_number}` | `469-16/2014/CPL-Metadata` projection (`source: https://www.isdcf.com/registry/general/`). |
| content_kind | string | must equal Feature.content_kind where type is `FTR` | Content kind consistency rule. |
| version_number | string | e.g. `1`, `7`, `A` | DCNC `FTR-7` sub-field; links an OV to its VFs (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`). |
| aspect_ratio | string | one of `aspect_ratios` | Container + fitted ratio. |
| language | string | ISDCF `XX-XX[+XX]` | Audio language then subtitle language(s). |
| territory_rating | string | one of `territory_rating_codes` | Field 5. |
| audio_config | string | one of `audio_configs` | Field 6. |
| resolution | string | `2K` or `4K` | Field 7. |
| standard | string | `SMPTE` or `IOP`; default `SMPTE` | Field 11. |
| package_type | string | `OV` or `VF` | Field 12; `VF` is a supplement that references its `OV` (`source: https://www.isdcf.com/registry/pkgtypes/`). |
| referenced_ov_id | string | required when `VF`, null when `OV` | OV this VF supplements; must share title, feature and version number. |
| encrypted | boolean | default true | Encrypted compositions require KDMs and essence key IDs. |
| essence_key_ids | list[string] | UUIDs; non-empty when encrypted | Key identifiers matched by the media block (`source: https://cinepedia.com/security/key-delivery-message/`). |
| state | string | `draft`→`validated`→`packaged`→`distributed`→`retired`; default `draft` | Lifecycle. |
| created_at | string | ISO date-time | — |

### 3.5 DcpPackage
*Purpose:* the shippable folder (asset map + PKL + one or more CPLs) that is physically or virtually delivered; the unit a Shipment references.

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `dcp_*` | Desk identifier. |
| dcp_name | string | equals the primary CPL's `content_title_text` | DCNC name is also the folder/PKL name (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`). |
| composition_ids | list[string] | ≥1, non-empty | CPLs in the package. |
| primary_composition_id | string | must be in composition_ids | The CPL the name is taken from. |
| size_bytes | integer | > 0 | Package size. |
| package_hash | string | hex | Integrity digest. |
| state | string | `assembled`→`released`→`superseded`; default `assembled` | Lifecycle. |
| created_at | string | ISO date-time | — |

### 3.6 Site
*Purpose:* the cinema the desk books; mirrors the exhibitor's site record (`GET /v1/site` returns "Screens: The ids of screens for this site") (`source: https://api.useast.veezi.com/Help/Site`).

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `site_*` | Desk identifier, mapped to the exhibitor's site id. |
| exhibitor_site_id | string | integer as string | Exhibitor-side id. |
| name | string | — | Cinema name. |
| exhibitor | string | — | Operating company. |
| circuit | string | — | Chain the site belongs to (film-hire "Terms as Circuit" reads this) (`source: https://help.vista.co/hc/en-nz/articles/12122545861401-Film-hire-calculation-methods`). |
| city | string | — | — |
| territory | string | one of `territory_rating_codes` | Playing territory. |
| timezone | string | IANA tz | Show times are local; KDM windows are UTC (`source: https://www.isdcf.com/registry/terms/`). |
| screen_ids | list[string] | derived | Screens at the site. |
| booking_ids | list[string] | derived | Bookings at the site. |

### 3.7 Screen
*Purpose:* the bookable auditorium and its playback device; fields mirror the exhibitor's screen record (`source: https://api.us.veezi.com/help/Screen`).

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `scr_*` | Desk identifier. |
| site_id | string | must exist | Owning Site. |
| exhibitor_screen_id | integer | — | Veezi `Id`. |
| name | string | — | Veezi `Name`, e.g. `Screen 1`. |
| screen_number | string | — | Veezi `ScreenNumber`. |
| has_custom_layout | boolean | — | Veezi `HasCustomLayout`. |
| total_seats | integer | ≥ 0 | Veezi `TotalSeats`. |
| house_seats | integer | ≥ 0 | Veezi `HouseSeats` — required for "after deducting house costs" film-hire methods. |
| wheelchair_seats | integer | ≥ 0 | Veezi `WheelChairSeats`. |
| supported_audio_configs | list[string] | subset of `audio_configs`; default `["51"]` | Audio the media block can render; gates ATMOS/71 VF bookings. |
| resolution_capability | string | `2K` or `4K` | Container the media block can play. |
| supports_3d | boolean | default false | 3D bookings require a 3D-capable CPL. |
| server_vendor | string | one of `server_models` | Media block vendor (Dolby, Barco, GDC, Doremi, Qube, Christie, NEC, Sony). |
| server_model | string | one of `server_models` | Model. |
| server_serial | string | — | — |
| certificate_ids | list[string] | derived | Certificates registered for this screen. |
| has_active_certificate | boolean | derived | True only if an unexpired certificate exists. |

### 3.8 ServerCertificate
*Purpose:* the media block's digital-cinema certificate; its public-key thumbprint *is* the KDM recipient identity (`source: https://cinepedia.com/security/key-delivery-message/`).

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `cert_*` | Desk identifier. |
| screen_id | string | must exist | Owning Screen. |
| subject_name | string | X.509 SubjectName | Carried in the KDM (`source: https://cinepedia.com/security/key-delivery-message/`). |
| dn_qualifier | string | 40 hex chars, equals thumbprint | ST 430-2 dictates the `dnQualifier` attribute contains the public-key thumbprint (`source: https://cinepedia.com/security/key-delivery-message/`). |
| thumbprint | string | 40 hex, unique per screen | SHA-1 hash of the media block public key; the KDM recipient identifier. |
| issuer | string | — | Certificate issuer. |
| serial_number | string | — | X.509 serial. |
| not_before | string | ISO date-time | — |
| not_after | string | ISO date-time | KDM issuance is refused after this moment. |
| is_valid | boolean | derived | `not_before ≤ today ≤ not_after`. |
| registered_at | string | ISO date-time | — |

### 3.9 Booking
*Purpose:* the commercial contract with an exhibitor for a screen and a run of weeks; the object that authorises key issuance and drives settlement. Terms vocabulary is the exhibitor system's own film-hire method list (`source: https://help.vista.co/hc/en-nz/articles/12122545861401-Film-hire-calculation-methods`).

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `bkg_*` | Desk identifier. |
| exhibitor_ref | string | — | Exhibitor's booking number. |
| site_id | string | must exist | Site. |
| screen_id | string | must belong to site_id | Screen. |
| release_window_id | string | must exist | Window being programmed. |
| feature_id | string | must exist | Title. |
| composition_id | string | `validated`/`packaged` CPL of that feature | The version being played. |
| playdate_start | string | ISO date, within window | First playdate. |
| playdate_end | string | ISO date, ≥ playdate_start | Last contracted playdate. |
| weeks_booked | integer | ≥ 1 | Contracted weeks. |
| holdover_weeks | integer | ≥ 0, default 0 | Extensions granted. |
| shows_per_day | integer | ≥ 1, default 4 | Programming density. |
| film_hire_method | string | one of `film_hire_methods` | Settlement method. |
| distributor_share_pct | float | 0–100, nullable | Aggregate or weekly percentage. |
| weekly_share_pct | list[float] | ≤10 entries, nullable | Variable weekly ladder; week 10 applies to week 11+ (`source: https://help.vista.co/hc/en-nz/articles/12122545861401-Film-hire-calculation-methods`). |
| distributor_minimum_amount | number | ≥ 0, nullable | Guarantee floor. |
| min_ticket_price | number | ≥ 0, nullable | Per-capita guarantee basis. |
| deduct_house_costs | boolean | default false | "After deducting house costs" flag. |
| status | string | `draft`→`submitted`→`confirmed`→`played`→`closed`, plus `declined`; default `draft` | Lifecycle. |
| submitted_at / confirmed_at | string | ISO date-time / null | Confirmation starts the key-issuance right. |
| decline_reason | string | nullable | Populated when `declined`. |

### 3.10 Kdm
*Purpose:* the signed key envelope that makes one encrypted composition play on one media block for a bounded time — the desk's highest-consequence output. Structurally an Extra-Theater Message (`source: https://cinepedia.com/security/key-delivery-message/`).

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `kdm_*` | Desk identifier. |
| kdm_type | string | `exhibition` or `d_kdm`; default `exhibition` | D-KDMs target the fulfillment facility; exhibition KDMs target media blocks (`source: https://cinepedia.com/security/key-delivery-message/`). |
| booking_id | string | must exist and be `confirmed` for exhibition KDMs | Authorising booking. |
| composition_id | string | must exist | Composition addressed. |
| cpl_uuid | string | must equal Composition.cpl_uuid | Composition identifier in the KDM. |
| screen_id | string | must exist | Target screen. |
| recipient_thumbprint | string | must match a registered certificate thumbprint | KDM recipient identifier. |
| recipient_subject_name | string | — | Carried in the KDM. |
| not_valid_before | string | `ContentKeysNotValidBefore`, UTC | Window opens. |
| not_valid_after | string | `ContentKeysNotValidAfter`, UTC | Window closes. |
| validity_days | float | derived | `(not_valid_after − not_valid_before)` in days; must be ≤ `kdm_max_window_days`. |
| key_ids | list[string] | must equal Composition.essence_key_ids when encrypted | Key identifiers carried. |
| forensic_marking | string | `always`, `selective`, `none`; default `always` | Forensic-marking instruction (`source: https://cinepedia.com/security/key-delivery-message/`). |
| signature_algorithm | string | default `http://www.w3.org/2001/04/xmldsig-more#rsa-sha256` | XML-signature profile (`source: https://cinepedia.com/security/key-delivery-message/`). |
| signed_by | string | equals DistributorProfile.kdm_signer_subject | Signer. |
| covers_playdate | boolean | derived | True when the window spans every playdate in the booking. |
| state | string | `issued`→`delivered`→`active`→`expired`, or `revoked` | Lifecycle. |
| issued_at / revoke_reason | string | — | — |

### 3.11 Shipment
*Purpose:* transport of a DCP to a site and proof of receipt/ingest — "the distribution of the KDM is a matter of pure logistics", and so is the package (`source: https://cinepedia.com/security/key-delivery-message/`).

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `shp_*` | Desk identifier. |
| dcp_package_id | string | must be `released` | Package shipped. |
| site_id | string | must exist | Destination. |
| booking_ids | list[string] | bookings the package serves | Scope. |
| method | string | `drive`, `satellite`, `e_delivery` | Transport. |
| tracking_number | string | nullable (required for `drive`) | Carrier reference. |
| shipped_at | string | ISO date-time | — |
| expected_arrival | string | ISO date | `shipped_at + shipment_transit_days`. |
| received_at | string | ISO date-time / null | Exhibitor receipt. |
| ingested_at | string | ISO date-time / null | Loaded into the media block ("a DCP, when it reaches the cinema, is ingested into a Digital Cinema Server") (`source: https://www.visualdatamedia.com/resources/faqs-digital-cinema-mastering/`). |
| ingested_verified | boolean | default false | Set true only by `record_delivery_receipt` with an ingest confirmation. |
| state | string | `created`→`in_transit`→`received`→`ingested`, or `failed` | Lifecycle. |

### 3.12 BoxOfficeReport
*Purpose:* the exhibitor's weekly statement of admissions and gross; the input to film rental and the trigger for the on-account payment clock.

| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `bor_*` | Desk identifier. |
| booking_id | string | must be `confirmed`/`played` | Booking reported. |
| week_ending | string | ISO date, Sunday, within booking | Reported week. |
| admissions | integer | ≥ 0 | Tickets sold. |
| gross_receipts | number | ≥ 0 | Box-office gross. |
| currency | string | ISO-4217, must match the desk's | — |
| average_ticket_price | number | derived | `gross_receipts / admissions`. |
| film_rental_due | number | derived from `film_hire_method` | Film hire for the week. |
| reported_at | string | ISO date-time | Basis of the reporting clock. |
| status | string | `expected`, `received`, `late`, `settled` | Lifecycle. |

### 3.13 DistributionDeadline
*Purpose:* the dated obligation inventory, computed per call, never stored.

| field | type | description |
|---|---|---|
| deadline_id | string | `DDL-#####`. |
| entity_ref | string | Object carrying the clock (`feat_`, `win_`, `cpl_`, `bkg_`, `kdm_`, `shp_`, `cert_`, `bor_`). |
| feature_id / window_id / booking_id | string | Scope; nullable. |
| category | string | One of `deadline_categories`. |
| obligation | string | Human-readable required action. |
| basis_field | string | Field the clock is measured from. |
| basis_at | string | Clock start. |
| due_at | string | Due moment. |
| hours_remaining | float | Negative means overdue. |
| status | string | `upcoming`, `due_soon`, `overdue`, `met`, `missed`, `expired`, `waived`. |
| consequence | string | What breaks if missed. |
| source | string | Authoritative URL. |

### 3.14 DistributionEvent
*Purpose:* append-only ledger proving every state advance landed.

| field | type | description |
|---|---|---|
| event_id | string | `evt_*`. |
| feature_id / window_id / booking_id | string | Scope; nullable. |
| type | string | Closed list: `feature.registered`, `window.opened`, `composition.registered`, `composition.validated`, `dcp.assembled`, `dcp.naming_rejected`, `certificate.registered`, `booking.created`, `booking.confirmed`, `booking.declined`, `booking.extended`, `kdm.issued`, `kdm.revoked`, `shipment.created`, `shipment.received`, `shipment.ingested`, `box_office.recorded`, `settlement.computed`. |
| created_at | string | Event date-time. |
| payload_ref | string | Id of the object recorded. |

## 4. Tools

Selected operations only. Excluded as peripheral/redundant: Veezi `GET /v1/session`, `GET /v1/film`, and ticket/POS sales operations (exhibitor-side programming and retail, not distribution); EIDR party/administrative registration and XPath pass-through queries (the desk resolves and asserts IDs, it does not administer the registry); ISDCF registry administration; per-essence key rotation endpoints; carrier tracking endpoints; Comscore/BoxOffice Essentials ingestion (`Comscore's Exhibitor Management System` covers booking/box-office/payment reporting on the exhibitor side — the desk receives reports, it does not run the measurement service) (`source: https://www.comscore.com/Products/Movies/Exhibitor-Management-System`).

| # | tool | use case | parameters (name, type, default) | behavior | returns | errors |
|---|---|---|---|---|---|---|
| 1 | `get_distributor_profile` | seed every workflow | — | Read-only, never errors. | DistributorProfile incl. `policy_windows`, `today`. | — |
| 2 | `get_reference_data` | build valid requests | `table` string null; `query` string null; `limit` int 50 | Returns `{table, total_results, items[]}`; `table=null` returns the table index. | Rows with `source` URL per row. | `invalidValue` unknown table. |
| 3 | `list_features` | pick the title | `state` string null; `query` string null; `limit` int 50 | Summaries with `window_count`, `open_booking_count`, `next_due`. | `{total_results, features[]}`. | — |
| 4 | `get_feature` | verify title setup | `feature_id` string | Read-only; folds windows, compositions and package summaries. | Feature + `release_windows[]`, `compositions[]`. | `notFound`. |
| 5 | `register_feature` | onboard a title | `title`, `eidr_id`, `content_kind`, `runtime_minutes`, `original_language`, `native_aspect_ratio`, `distributor_share_default_pct` | Validates the EIDR DOI form and uniqueness; creates in `registered`; appends `feature.registered`. | Feature. | `eidrIdMalformed`, `eidrIdAlreadyRegistered`, `invalidContentKind`. |
| 6 | `create_release_window` | open the run | `feature_id`, `name`, `territory`, `release_type` `wide`, `window_start`, `window_end`, `minimum_screens` 0, `holdover_allowed` true | Creates `planned`; sets Feature `state=in_release` when the window opens on/before `today`. | ReleaseWindow. | `notFound`, `windowOverlap`, `windowEndBeforeStart`. |
| 7 | `get_release_window` | read the run | `window_id` | Read-only; folds bookings and their key/shipment coverage. | Window + `bookings[]`, `coverage{confirmed_screens, screens_with_covering_kdm, screens_with_ingested_dcp}`. | `notFound`. |
| 8 | `validate_dcpc_name` | verify naming before mastering | `content_title_text` | Parses all 12 DCNC fields positionally and reports per-field verdicts plus violations; accepts a candidate and optionally checks an `OV`/`VF` pair. | `{parsed{...}, fields_valid, violations[], ov_vf_link{...}}`. | Never errors on a malformed string; returns `fields_valid=false`. |
| 9 | `create_composition` | master a playable version | `feature_id`, `content_title_text`, `package_type`, `referenced_ov_id` null, `language`, `territory_rating` null, `audio_config` `51`, `resolution` `2K`, `standard` `SMPTE`, `encrypted` true, `aspect_ratio`, `version_number` `1`, `full_content_title_text` null, `essence_key_ids` [] | Refuses an invalid DCNC name, a `VF` with no valid OV, a mismatched content kind, or an encrypted composition with no essence key IDs; generates `cpl_uuid`; creates in `validated`; appends `composition.registered`. | Composition. | `invalidDcpcName`, `vfWithoutOv`, `ovVersionNumberMismatch`, `contentKindMismatch`, `missingEssenceKeyIds`. |
| 10 | `list_compositions` | discover CPLs | `feature_id`, `package_type` null, `state` null, `limit` 50 | Read-only. | `{total_results, compositions[]}`. | `notFound`. |
| 11 | `create_dcp_package` | assemble the shippable package | `composition_ids`, `primary_composition_id`, `size_bytes`, `package_hash` null | Requires every CPL `validated` and belonging to one feature; a `VF`-only package is refused; sets `dcp_name = primary CPL content_title_text`; state `released`; appends `dcp.assembled`. | DcpPackage. | `primaryNotInPackage`, `mixedFeatures`, `vfRequiresOv`, `compositionNotValidated`. |
| 12 | `list_sites` | find cinemas | `query` null, `territory` null, `circuit` null, `limit` 50 | Read-only; returns each site with `screen_count` and `certified_screen_count`. | `{total_results, sites[]}`. | — |
| 13 | `get_site` | read site + screens + certs | `site_id` | Read-only; folds screens with their certificates and `has_active_certificate`. | Site + `screens[]`. | `notFound`. |
| 14 | `list_screens` | find bookable auditoria | `site_id` null, `resolution_capability` null, `supports_3d` null, `has_active_certificate` null, `limit` 50 | Read-only; returns Veezi-shaped screen fields plus capability and certificate summary. | `{total_results, screens[]}`. | `notFound`. |
| 15 | `register_screen_certificate` | enrol a media block | `screen_id`, `subject_name`, `thumbprint`, `dn_qualifier` null, `issuer`, `serial_number`, `not_before`, `not_after` | Requires `thumbprint` = 40 hex and `dn_qualifier` (when given) = `thumbprint`; replaces a prior certificate for the same screen; appends `certificate.registered`. | ServerCertificate. | `thumbprintMalformed`, `dnQualifierMismatch`, `certificateExpired`. |
| 16 | `create_booking` | contract a screen | `site_id`, `screen_id`, `release_window_id`, `feature_id`, `composition_id`, `playdate_start`, `playdate_end`, `weeks_booked` 1, `shows_per_day` 4, `film_hire_method`, `distributor_share_pct` null, `weekly_share_pct` [], `distributor_minimum_amount` null, `min_ticket_price` null, `deduct_house_costs` false, `exhibitor_ref` null | Requires: screen belongs to site; playdates inside the window; a `validated` composition of the feature; matched audio/resolution/3D capability; no overlapping confirmed booking on the same screen; the film-hire method's required fields populated. Creates `submitted`; appends `booking.created`. | Booking. | `screenSiteMismatch`, `playdateOutsideWindow`, `compositionNotValidated`, `screenOverlap`, `filmHireFieldsMissing`, `formatUnsupported`. |
| 17 | `list_bookings` | the dated booking queue | `site_id` null, `feature_id` null, `screen_id` null, `status` null, `due_within_hours` null, `limit` 50 | Read-only; attaches `next_due`. | `{total_results, bookings[]}`. | — |
| 18 | `confirm_booking` | bind the contract and release keys | `booking_id`, `confirmed_at` null | Legal only from `submitted`; sets `confirmed_at` and creates the booking-confirmation, DCP-delivery, DCP-ingest and KDM-issue deadlines; a booking in a window whose `minimum_screens` is unreachable is confirmed with a warning; appends `booking.confirmed`. | Booking + `deadlines_created[]`. | `invalidState`, `playdateInPast`, `audioConfigUnavailable`. |
| 19 | `extend_booking` | holdover | `booking_id`, `additional_weeks` ≥1 | Legal only when the booking is `confirmed`/`played`, the window allows holdover, and (for `played` bookings) at least one box-office report exists; extends `playdate_end`, increments `holdover_weeks`, and returns the KDM-coverage gap it created; appends `booking.extended`. | Booking + `kdm_coverage_gap{needs_reissue[]}`. | `holdoverNotAllowed`, `boxOfficeUnreported`, `windowEndExceeded`. |
| 20 | `issue_kdm` | make a screened show playable | `booking_id`, `composition_id` null (defaults to the booking's), `screen_id` null, `kdm_type` `exhibition`, `not_valid_before` null, `not_valid_after` null, `forensic_marking` `always` | Requires a `confirmed` booking, a registered unexpired certificate for the screen, a matching-format screen, and a validity window that (a) opens no later than the first playdate, (b) closes no earlier than the last playdate, and (c) is ≤ `kdm_max_window_days`; defaults to `playdate_start`−`kdm_issue_lead_days` … `playdate_end`+1 day. Defaults `key_ids` from the composition. Replaces an existing KDM for the same (CPL, thumbprint) and marks the old one `revoked`; appends `kdm.issued`. | Kdm + `deadlines_created[]`. | `bookingNotConfirmed`, `noActiveCertificate`, `certificateExpired`, `windowDoesNotCoverPlaydate`, `windowTooLong`, `windowInPast`, `formatUnsupported`. |
| 21 | `list_kdms` | audit key coverage | `booking_id` null, `screen_id` null, `composition_id` null, `state` null, `expiring_within_hours` null, `limit` 50 | Read-only; each row carries `covers_playdate` and `days_remaining`. | `{total_results, kdms[]}`. | — |
| 22 | `revoke_kdm` | pull a key | `kdm_id`, `reason` | Legal from `issued`/`delivered`/`active`; sets `revoked`; appends `kdm.revoked`. | Kdm. | `notFound`, `invalidState`. |
| 23 | `create_shipment` | get the package to the site | `dcp_package_id`, `site_id`, `booking_ids` [], `method`, `tracking_number` null | Requires a `released` package; bookings must be at the site and `confirmed`; `drive` requires a tracking number; sets `expected_arrival`; appends `shipment.created`. | Shipment. | `packageNotReleased`, `bookingSiteMismatch`, `trackingRequired`, `invalidMethod`. |
| 24 | `record_delivery_receipt` | prove receipt and ingest | `shipment_id`, `received_at` null, `ingested_at` null, `ingested_verified` false | Moves `in_transit`→`received`→`ingested`; only a verified ingest marks the DCP coverage complete; appends `shipment.received` / `shipment.ingested`. | Shipment + `deadlines_created[]`. | `invalidState`, `receivedBeforeShip`. |
| 25 | `record_box_office` | capture the exhibitor's statement | `booking_id`, `week_ending`, `admissions`, `gross_receipts`, `currency` null | Requires a `confirmed`/`played` booking and a `week_ending` inside the playdate range and on a Sunday; computes `average_ticket_price` and `film_rental_due` from the booking's film-hire method; refuses a duplicate week; creates the on-account payment clock; appends `box_office.recorded`. | BoxOfficeReport + `deadlines_created[]`. | `bookingNotFound`, `weekOutsidePlaydate`, `duplicateWeek`, `currencyMismatch`. |
| 26 | `get_booking_settlement` | compute film rental | `booking_id` | Read-only; applies the booking's method — distributor percentage, variable weekly ladder with week 10 carrying forward, minimum guarantee floors, per-capita and house-cost deductions — across the reported weeks and reports the on-account total, the contract-to-date total and the outstanding balance. | `{booking_id, method, weeks[], on_account_total, contract_to_date, outstanding_balance, unreported_weeks[]}`. | `notFound`. |
| 27 | `list_deadlines` | the dated obligation inventory | `feature_id` null, `booking_id` null, `category` null, `horizon_hours` 72, `include_overdue` true | Read-only, never stamps anything met; recomputes every row from `today` and the policy windows. | `{as_of, deadlines[]}`. | `invalidCategory`. |
| 28 | `check_distribution_compliance` | reconcile before the show | `window_id` null, `booking_id` null, `horizon_hours` 48 | Read-only; evaluates naming/OV-VF linkage, missing or non-covering KDMs, expired or missing certificates, un-ingested packages, unconfirmed bookings, missing or late box-office reports, unpaid on-account balances, 3D/ATMOS capability mismatches, KDM windows exceeding the maximum, and holdovers that outran their keys; emits `violations[]` and `warnings[]` each with `code`, `message`, `regulation_or_source`, `entity_ref`. | `{as_of, scope, violations[], warnings[]}`. | `notFound`. |

## 5. State & Rules

**Lifecycles.**
- Feature `registered → in_release → closed`; a Feature moves to `in_release` when one of its windows opens, and cannot be closed while any booking is open.
- ReleaseWindow `planned → booking_open → booked → in_release → closed`. `minimum_screens` is checked at `booked`.
- Composition `draft → validated → packaged → distributed → retired`. A `VF` cannot exist without a referenced `OV` of the same feature and version number (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`).
- Booking `draft → submitted → confirmed → played → closed`, with `declined` terminal from `submitted`. Only `confirmed` or `played` bookings authorise KDMs.
- Kdm `issued → delivered → active → expired`, plus `revoked`. Shipment `created → in_transit → received → ingested`, plus `failed`. BoxOfficeReport `expected → received → settled`, with `late`.

**Naming rules (enforced by `validate_dcpc_name`, `create_composition`).** Twelve underscore-separated fields, never eliminated; hyphens only inside a field; placeholders `NULL`/`NUL` used instead of blanking a field; title ≤15 alphanumeric characters in CamelCase with no spaces or separators; content type must match the composition's content kind; `OV` and its `VF` must share title, version number and correlated fields (`source: https://www.isdcf.com/registry/general/`; `source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`).

**Key-delivery rules.** One KDM addresses exactly one composition on exactly one device, and conveys trust only for that pair; the trust is expressed at creation, not by the transport, so KDM distribution is pure logistics (`source: https://cinepedia.com/security/key-delivery-message/`).
1. A KDM cannot be issued without a registered, unexpired media-block certificate; the recipient is identified by the SHA-1 public-key thumbprint also carried in the certificate's `dnQualifier` (`source: https://cinepedia.com/security/key-delivery-message/`).
2. `ContentKeysNotValidBefore` ≤ first playdate, and `ContentKeysNotValidAfter` ≥ last playdate; a show already in progress may continue at most `kdm_window_grace_hours` (6) beyond `ContentKeysNotValidAfter`, as allowed by the DCI Specification (`source: https://files.isdcf.com/papers/ISDCF-Doc5-kdm-certs.pdf`).
3. Window length is capped at `kdm_max_window_days` (30); the desk's default window is `7` days.
4. An encrypted composition requires essence key IDs (SMPTE ST 429-6 key identifiers) and its KDM must carry the same set (`source: https://cinepedia.com/security/key-delivery-message/`).
5. Holdover always breaks key coverage: extending `playdate_end` requires new or extended KDMs before the new dates, or the extension is reported as a `kdm_coverage_gap`.
6. `d_kdm` targets the fulfillment facility and carries no booking obligation; only `exhibition` KDMs count toward playdate coverage.

**Cross-entity rules.** A booking requires a `validated`/`packaged` composition belonging to the booked feature, with screen format capability (resolution, `supports_3d`, and an `audio_config` the screen supports). Two confirmed bookings may not overlap on one screen. A package cannot be shipped to a site with no confirmed booking. A DCP for an encrypted composition must be `ingested` and verified at the site before `playdate_start − dcp_ingest_lead_days`, and its KDMs issued by `playdate_start − kdm_issue_lead_days`. Film rental is computed only from `received` reports; on-account estimate payment is due `on_account_payment_days_after_week_start` (21) after each playdate week began (`source: https://celluloidjunkie.com/2015/05/08/dissecting-dispute-disney-cinema-owners-film-rental-terms/`), and the contract balance settles within `film_rental_settlement_days_after_run` (30) (`source: https://kinolorber.com/exhibitor-information`).

**Temporal rules.** All clocks are measured from `DistributorProfile.today`; KDM validity windows are UTC while playdates are local site time, so a window computed from local dates must be widened by the site's UTC offset (`source: https://www.isdcf.com/registry/terms/`). Deadlines are recomputed, never stored.

## 6. Reference Data

*`film_hire_methods`* — 17 rows, verbatim method names and definitions from the exhibitor system's film-hire calculation methods (`source: https://help.vista.co/hc/en-nz/articles/12122545861401-Film-hire-calculation-methods`): `distributor_fixed_amount_contract`, `distributor_fixed_amount_per_session`, `distributor_fixed_amount_per_week`, `distributor_percentage` (fixed share, variable weekly ladder, or guaranteed minimum percentage), `exhibitor_fixed_amount_per_session`, `exhibitor_fixed_amount_per_week` (the "Theatre Rental" method), `minimum_average_net_ticket_price_per_capita`, `minimum_average_guarantee_per_capita`, `minimum_guarantee_by_contract`, `minimum_guarantee_by_week`, `minimum_guarantee_combined_aggregate`, `minimum_guarantee_comparative_aggregate`, `minimum_guarantee_per_capita`, `minimum_guarantee_dual_level`, `terms_as_circuit`, `tiered_based_on_contract_revenue`, `tiered_screen_performance_by_week`. Each row also carries `required_fields[]` and `uses_house_costs` (e.g. `minimum_guarantee_by_week` requires `distributor_minimum_amount`, `deduct_house_costs`, `weekly_share_pct`).

*`content_kinds`* — `FTR` feature, `TLR` trailer, `SHR` short, `ADV` advertisement, `PSA` public-service announcement, `TST` test content, `PRO` promo, `XSN` external/special content, `EPS` episodic, `FEA` feature-episodic, `OBR` opening branding, `SNE` snack/event content. A DCP named `FTR` must carry Content Kind `feature` (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`; `source: https://www.isdcf.com/registry/contenttypes/`).

*`package_types`* — `OV` Original Version: always contains a complete feature/package; `VF` Version File: usually a partial feature (subtitles, dub, immersive audio) that references its OV (`source: https://www.isdcf.com/registry/pkgtypes/`).

*`aspect_ratios`* — `F` Flat 1.85:1; `S` Scope 2.39:1; and fitted non-standard ratios carried as container-ratio: `F-133`, `F-166`, `F-178`, `F-190`, `F-200`, `S-220`, `S-266`; `C` Full container (not recommended) (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`).

*`resolution_containers`* — `2K Flat 1998×1080`, `2K Scope 2048×858`, `4K Flat 3996×2160`, `4K Scope 4096×1716` (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`).

*`audio_configs`* — `51` (5.1, L/R/C/LFE/Ls/Rs, the most compatible OV mix), `71` (7.1), `ATMOS`, `71-ATMOS`, `51-HI-VI` (plus hearing-impaired and visually-impaired tracks), `71-HI-VI`, `51-HI-VI-CCAP` (plus closed captions), `71-HI-VI-CCAP`, `ATMOS-71-HI-VI`, `ATMOS-DBOX`, `71-Dbox`, `ATMOS-VI-SL-DBOX` (`source: https://www.isdcf.com/registry/general/`; `source: https://www.isdcf.com/registry/audioconfigs/`).

*`territory_rating_codes`* — `INT` (standard international version, all territories), `US-G`, `US-PG`, `US-PG13`, `US-R`, `US-NC17`, `CA-PG`, `CA-14A`, `UK-12A`, `UK-15`, `DE-12`, `FR-U`, `FR-12`, `NO-15`, `SE-15`, `AU-M`, `BR-14`, `MX-B`, `JP-G`; also the combined form `US-R-INT-TD` used on international-texted packages (`source: https://www.isdcf.com/registry/general/`).

*`studio_codes`* — `UP` Universal Pictures, `TCF` 20th Century Fox, `DI` Disney, `WR` Warner Bros., `SPE` Sony Pictures, `PAR` Paramount, `LGF` Lionsgate, `A24` A24, `NEO` NEON, `MGM` MGM, `STX` STX, `NULL` (no studio/distribution deal) (`source: https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/`; `source: https://www.isdcf.com/registry/general/`).

*`facility_codes`* — `DTB` Deluxe Technicolor Burbank, `DLB` Dolby Laboratories LA, `DTU` Deluxe Technicolor (East Coast), `DLX` Deluxe, `TCF` (studio in-house, as seen on Fox packages), `NUL` (no registered facility) (`source: https://www.isdcf.com/registry/general/`).

*`server_models`* — `Dolby DSS200`, `Dolby IMS2000`, `Dolby IMS3000`, `Barco ICMP`, `Barco Alchemy ACP`, `Doremi DCP-2K4`, `Doremi DCP2000`, `GDC SX-3000`, `GDC SX-2000`, `Qube XP-D`, `Christie Solaria`, `Christie IMB-S3`, `NEC NC1000C`, `NEC NC2000C`, `Sony LMT-300`, `RealD XL`. Each row carries `dci_compliant` (true) and `max_resolution`.

*`deadline_categories`* — `booking_confirmation`, `dcp_delivery`, `dcp_ingest`, `kdm_issue`, `kdm_window_expiry`, `certificate_expiry`, `box_office_report`, `on_account_payment`, `film_rental_settlement`, `holdover_decision`, `window_open`, `trailer_ingest`.

*`kdm_types`* — `exhibition` (targets a media block), `d_kdm` (Distribution KDM, targets a trusted device at the fulfillment entity; identical in structure to an exhibition KDM, different in application) (`source: https://cinepedia.com/security/key-delivery-message/`).

*`forensic_marking_modes`* — `always` (default real-time marking by a DCI-compliant media block), `selective` (mark selected audio channels so non-audio payload such as motion-seat data is left intact), `none` (honouring a request to leave picture and sound untouched, e.g. a premiere) (`source: https://cinepedia.com/security/key-delivery-message/`).

*`delivery_methods`* — `drive` (physical CRU/drive shipment), `satellite` (satellite delivery network), `e_delivery` (electronic transfer/secure cloud delivery).

## 7. Response Examples

**`get_distributor_profile`**
```json
{
  "distributor_name": "Lantern Row Pictures",
  "eidr_party_id": "10.5240/8C41-2B7E-5A93-D0F6-1E28-K",
  "studio_code": "LRP",
  "facility_code": "LRD",
  "kdm_signer_subject": "CN=Lantern Row Pictures KDM Signer,O=Lantern Row Pictures,dnQualifier=9a4c17be0d2f83915a6c04e7b81d30f2c6a9e540",
  "kdm_signer_thumbprint": "9a4c17be0d2f83915a6c04e7b81d30f2c6a9e540",
  "fulfillment_facility": "Meridian Cinema Services",
  "default_territory_code": "INT",
  "policy_windows": {
    "dcp_delivery_lead_days": 14,
    "dcp_ingest_lead_days": 2,
    "kdm_issue_lead_days": 2,
    "kdm_window_grace_hours": 6,
    "kdm_default_window_days": 7,
    "kdm_max_window_days": 30,
    "booking_confirmation_lead_days": 7,
    "holdover_decision_days_before_end": 3,
    "shipment_transit_days": 3,
    "box_office_report_days_after_week_end": 3,
    "on_account_payment_days_after_week_start": 21,
    "film_rental_settlement_days_after_run": 30,
    "certificate_warning_days": 90
  },
  "today": "2026-10-05"
}
```

**`get_reference_data(table="film_hire_methods")`** (`source: https://help.vista.co/hc/en-nz/articles/12122545861401-Film-hire-calculation-methods`)
```json
{
  "table": "film_hire_methods",
  "total_results": 17,
  "items": [
    {
      "method": "distributor_percentage",
      "description": "The Distributor receives a percentage of Box Office revenue — fixed for the contract, variable by week, or with a guaranteed minimum percentage. In longer contracts, the 10th week's percentage is used for the 11th and subsequent weeks.",
      "required_fields": ["distributor_share_pct", "weekly_share_pct", "deduct_house_costs"],
      "uses_house_costs": true,
      "source": "https://help.vista.co/hc/en-nz/articles/12122545861401-Film-hire-calculation-methods"
    },
    {
      "method": "exhibitor_fixed_amount_per_week",
      "description": "The Exhibitor receives a fixed amount per week, regardless of Box Office revenue. The Distributor receives all Box Office revenue less the amount specified here. Sometimes known as \"Theatre Rental\".",
      "required_fields": ["exhibitor_fixed_amount", "add_house_costs_per_session"],
      "uses_house_costs": true,
      "source": "https://help.vista.co/hc/en-nz/articles/12122545861401-Film-hire-calculation-methods"
    }
  ]
}
```

**`validate_dcpc_name`** — parsing a real convention example verbatim from the ISDCF registry (`source: https://www.isdcf.com/registry/general/`)
```json
{
  "content_title_text": "ThankYouService_FTR-4_S_EN-XX-CCAP_US-R-INT-TD_51-HI-VI_2K_UP_20170928_DTB_SMPTE_OV",
  "parsed": {
    "title": "ThankYouService",
    "content_type": "FTR-4",
    "content_type_base": "FTR",
    "version_number": "4",
    "aspect_ratio": "S",
    "language": "EN-XX",
    "audio_language": "EN",
    "subtitle_languages": ["XX"],
    "subtitles_burned_in": false,
    "territory_rating": "US-R-INT-TD",
    "audio_config": "51-HI-VI",
    "resolution": "2K",
    "studio_code": "UP",
    "date": "20170928",
    "facility_code": "DTB",
    "standard": "SMPTE",
    "package_type": "OV"
  },
  "fields_valid": true,
  "field_count": 12,
  "violations": [],
  "ov_vf_link": null
}
```
Refusal-shaped result for a mis-cased name in the same field set:
```json
{
  "content_title_text": "Thank You Service_FTR-4_S_EN-XX_51-HI-VI_UP_20170928_DTB_SMPTE_OV",
  "parsed": { "title": "Thank You Service", "facility_code": "NUL" },
  "fields_valid": false,
  "field_count": 10,
  "violations": [
    { "field": "title", "code": "TITLE_INVALID_CHARS", "message": "The title may contain letters and numbers only, in CamelCase, and is limited to 15 characters; 'Thank You Service' contains spaces." },
    { "field": "territory_rating", "code": "FIELD_CANNOT_BE_ELIMINATED", "message": "Fields are never eliminated. Use the placeholders NULL (studio) or NUL (facility) and a territory code of INT when no specific territory applies." },
    { "field": "facility_code", "code": "FIELD_COUNT_MISMATCH", "message": "Expected 12 underscore-separated fields, found 10; downstream software counts fields positionally." }
  ],
  "ov_vf_link": null
}
```

**`create_composition`** — the desk stores the DCNC name in `//ContentTitleText` and the plain title in `//CompositionMetadataAsset//FullContentTitleText`, exactly as the ISDCF registry documents the two locations (`source: https://www.isdcf.com/registry/general/`)
```json
{
  "id": "cpl_51042",
  "feature_id": "feat_the_salt_harvest",
  "cpl_uuid": "f0a4c1d2-7b3e-4a51-9c88-2d6e5b4f1097",
  "content_title_text": "SaltHarvest_FTR-1_S_EN-XX_US-R_51-HI-VI_2K_LRP_20261005_LRD_SMPTE_OV",
  "full_content_title_text": "The Salt Harvest",
  "composition_metadata_asset": { "language": "en", "content_kind": "feature", "version_number": "1" },
  "content_kind": "FTR",
  "version_number": "1",
  "aspect_ratio": "S",
  "language": "EN-XX",
  "territory_rating": "US-R",
  "audio_config": "51-HI-VI",
  "resolution": "2K",
  "standard": "SMPTE",
  "package_type": "OV",
  "referenced_ov_id": null,
  "encrypted": true,
  "essence_key_ids": [
    "8d2f6a31-5c04-4e7b-b1a9-3f0c7d5e8821",
    "1b7e4c92-0a3d-4f68-9c25-6d8b1e0a7345"
  ],
  "state": "validated",
  "created_at": "2026-10-05T09:14:00Z",
  "cpl_xml_fragment": "<CompositionPlaylist xmlns=\"http://www.smpte-ra.org/schemas/429-7/2006/CPL\"><Id>urn:uuid:f0a4c1d2-7b3e-4a51-9c88-2d6e5b4f1097</Id><ContentTitleText>SaltHarvest_FTR-1_S_EN-XX_US-R_51-HI-VI_2K_LRP_20261005_LRD_SMPTE_OV</ContentTitleText><Reel><CompositionMetadataAsset xmlns=\"http://www.smpte-ra.org/schemas/429-16/2014/CPL-Metadata\"><FullContentTitleText language=\"en\">The Salt Harvest</FullContentTitleText></CompositionMetadataAsset></Reel></CompositionPlaylist>"
}
```
Refusal (`VF` with no OV):
```json
{
  "error": {
    "code": 409,
    "status": "FAILED_PRECONDITION",
    "message": "A VF package must reference an existing OV of the same feature with the same version number.",
    "errors": [{ "domain": "dcp", "reason": "vfWithoutOv", "message": "referenced_ov_id is required when package_type is 'VF'." }]
  }
}
```

**`list_sites`** — site summaries follow the exhibitor's site API, whose screen list is exposed as ids (`source: https://api.useast.veezi.com/Help/Site`)
```json
{
  "total_results": 2,
  "sites": [
    {
      "id": "site_belmont",
      "exhibitor_site_id": "41",
      "name": "Belmont Cinema",
      "exhibitor": "Belmont Film Co.",
      "circuit": "Belmont",
      "city": "Portland, ME",
      "territory": "US-R",
      "timezone": "America/New_York",
      "screen_count": 4,
      "certified_screen_count": 3,
      "next_due": { "deadline_id": "DDL-01882", "category": "kdm_issue", "due_at": "2026-10-13T00:00:00Z", "status": "upcoming" }
    },
    {
      "id": "site_unionhall",
      "exhibitor_site_id": "77",
      "name": "Union Hall 6",
      "exhibitor": "Union Hall Theatres",
      "circuit": "Union Hall",
      "city": "Albany, NY",
      "territory": "US-R",
      "timezone": "America/New_York",
      "screen_count": 6,
      "certified_screen_count": 5
    }
  ]
}
```

**`get_site`** — screen fields are the exhibitor's screen resource verbatim (`source: https://api.us.veezi.com/help/Screen`), extended with the desk's server and certificate data
```json
{
  "id": "site_belmont",
  "name": "Belmont Cinema",
  "exhibitor_site_id": "41",
  "timezone": "America/New_York",
  "territory": "US-R",
  "screens": [
    {
      "id": "scr_bel_1",
      "exhibitor_screen_id": 1,
      "Name": "Screen 1",
      "ScreenNumber": "1",
      "HasCustomLayout": true,
      "TotalSeats": 118,
      "HouseSeats": 3,
      "WheelChairSeats": 2,
      "resolution_capability": "4K",
      "supports_3d": false,
      "supported_audio_configs": ["51", "51-HI-VI", "71"],
      "server_vendor": "Dolby",
      "server_model": "IMS3000",
      "server_serial": "IMS3-2231-8891",
      "has_active_certificate": true,
      "certificates": [
        {
          "id": "cert_bel_1",
          "screen_id": "scr_bel_1",
          "subject_name": "CN=Dolby-IMS3000-22318891,OU=Belmont Cinema,O=Belmont Film Co.",
          "dn_qualifier": "3f5a1c9e0b7d4628a1f0c3d9e8b7a6540c1d2e3f",
          "thumbprint": "3f5a1c9e0b7d4628a1f0c3d9e8b7a6540c1d2e3f",
          "issuer": "CN=Dolby D-Cinema Intermediate CA,O=Dolby Laboratories",
          "serial_number": "5E:11:22:3A:44:0F",
          "not_before": "2024-08-01T00:00:00Z",
          "not_after": "2029-07-31T23:59:59Z",
          "is_valid": true,
          "registered_at": "2026-09-18T14:02:00Z"
        }
      ]
    }
  ]
}
```

**`issue_kdm`** — desk envelope over the Extra-Theater-Message payload; the field names are the ones the standards and the KDM literature fix: composition identifier as an RFC 4122 UUID, recipient thumbprint, and the two `ContentKeys…` validity moments (`source: https://cinepedia.com/security/key-delivery-message/`; `source: https://standards.iteh.ai/catalog/standards/iso/cff8f6d8-0784-49fa-9e86-680f3213d628/iso-26430-1-2008`)
```json
{
  "id": "kdm_99120341",
  "kdm_type": "exhibition",
  "booking_id": "bkg_4402",
  "composition_id": "cpl_51042",
  "cpl_uuid": "f0a4c1d2-7b3e-4a51-9c88-2d6e5b4f1097",
  "screen_id": "scr_bel_1",
  "recipient_thumbprint": "3f5a1c9e0b7d4628a1f0c3d9e8b7a6540c1d2e3f",
  "recipient_subject_name": "CN=Dolby-IMS3000-22318891,OU=Belmont Cinema,O=Belmont Film Co.",
  "not_valid_before": "2026-10-14T00:00:00Z",
  "not_valid_after": "2026-10-23T00:00:00Z",
  "validity_days": 9.0,
  "key_ids": [
    "8d2f6a31-5c04-4e7b-b1a9-3f0c7d5e8821",
    "1b7e4c92-0a3d-4f68-9c25-6d8b1e0a7345"
  ],
  "forensic_marking": "always",
  "signature_algorithm": "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256",
  "signed_by": "CN=Lantern Row Pictures KDM Signer,O=Lantern Row Pictures",
  "covers_playdate": true,
  "state": "issued",
  "issued_at": "2026-10-05T11:20:44Z",
  "deadlines_created": [
    {
      "deadline_id": "DDL-01890",
      "category": "kdm_window_expiry",
      "obligation": "Re-issue keys if the run is held over past 2026-10-22",
      "basis_field": "kdm.not_valid_after",
      "basis_at": "2026-10-23T00:00:00Z",
      "due_at": "2026-10-22T18:00:00Z",
      "hours_remaining": -1.0,
      "status": "upcoming",
      "consequence": "After the window closes the media block will refuse to start a new show; a show already in progress may continue at most 6 hours.",
      "source": "https://files.isdcf.com/papers/ISDCF-Doc5-kdm-certs.pdf"
    }
  ]
}
```
Refusal:
```json
{
  "error": {
    "code": 409,
    "status": "FAILED_PRECONDITION",
    "message": "The KDM validity window does not cover the booked playdates.",
    "errors": [
      {
        "domain": "dcp",
        "reason": "windowDoesNotCoverPlaydate",
        "message": "not_valid_after 2026-10-17T00:00:00Z precedes booking playdate_end 2026-10-22 for bkg_4402 (screen scr_bel_1)."
      },
      {
        "domain": "dcp",
        "reason": "noActiveCertificate",
        "message": "Screen scr_bel_4 has no registered certificate or the certificate expired."
      }
    ]
  }
}
```

**`create_booking` / `confirm_booking`**
```json
{
  "id": "bkg_4402",
  "exhibitor_ref": "BEL-2026-0417",
  "site_id": "site_belmont",
  "screen_id": "scr_bel_1",
  "release_window_id": "win_salt_domestic",
  "feature_id": "feat_the_salt_harvest",
  "composition_id": "cpl_51042",
  "playdate_start": "2026-10-16",
  "playdate_end": "2026-10-22",
  "weeks_booked": 1,
  "holdover_weeks": 0,
  "shows_per_day": 4,
  "film_hire_method": "distributor_percentage",
  "distributor_share_pct": 45.0,
  "weekly_share_pct": [],
  "distributor_minimum_amount": null,
  "min_ticket_price": null,
  "deduct_house_costs": false,
  "status": "submitted",
  "submitted_at": "2026-10-05T10:02:00Z",
  "confirmed_at": null,
  "deadlines_created": [
    { "deadline_id": "DDL-01881", "category": "booking_confirmation", "obligation": "Obtain exhibitor confirmation", "basis_at": "2026-10-05T10:02:00Z", "due_at": "2026-10-09T00:00:00Z", "hours_remaining": 86.0, "status": "upcoming", "consequence": "Unconfirmed screens cannot be issued keys and are not covered by the window." }
  ]
}
```

**`create_shipment` / `record_delivery_receipt`**
```json
{
  "id": "shp_22041",
  "dcp_package_id": "dcp_7781",
  "dcp_name": "SaltHarvest_FTR-1_S_EN-XX_US-R_51-HI-VI_2K_LRP_20261005_LRD_SMPTE_OV",
  "site_id": "site_belmont",
  "booking_ids": ["bkg_4402"],
  "method": "drive",
  "tracking_number": "7741 8812 3095",
  "shipped_at": "2026-10-06T15:40:00Z",
  "expected_arrival": "2026-10-09",
  "received_at": "2026-10-09T13:12:00Z",
  "ingested_at": "2026-10-09T16:48:00Z",
  "ingested_verified": true,
  "state": "ingested",
  "deadlines_created": [
    { "deadline_id": "DDL-01888", "category": "dcp_ingest", "obligation": "Confirm the DCP is ingested into the media block", "basis_field": "shipment.expected_arrival", "basis_at": "2026-10-09", "due_at": "2026-10-14", "hours_remaining": 120.0, "status": "met", "consequence": "An un-ingested package cannot be played even when its key is present.", "source": "https://www.visualdatamedia.com/resources/faqs-digital-cinema-mastering/" }
  ]
}
```

**`record_box_office` + `get_booking_settlement`**
```json
{
  "id": "bor_9912",
  "booking_id": "bkg_4402",
  "week_ending": "2026-10-18",
  "admissions": 1_412,
  "gross_receipts": 14_120.0,
  "currency": "USD",
  "average_ticket_price": 10.0,
  "film_rental_due": 6_354.0,
  "reported_at": "2026-10-19T08:41:00Z",
  "status": "received",
  "deadlines_created": [
    { "deadline_id": "DDL-01901", "category": "on_account_payment", "obligation": "Pay the exhibitor on-account estimate for the week beginning 2026-10-16", "basis_field": "booking.playdate_start", "basis_at": "2026-10-16", "due_at": "2026-11-06", "hours_remaining": 528.0, "status": "upcoming", "consequence": "On-account estimates are typically paid about 21 days after a playdate week begins.", "source": "https://celluloidjunkie.com/2015/05/08/dissecting-dispute-disney-cinema-owners-film-rental-terms/" }
  ]
}
```
```json
{
  "booking_id": "bkg_4402",
  "method": "distributor_percentage",
  "weeks": [
    { "week_ending": "2026-10-18", "admissions": 1412, "gross_receipts": 14120.0, "share_pct": 45.0, "film_rental_due": 6354.0, "status": "received" }
  ],
  "on_account_total": 6354.0,
  "contract_to_date": 6354.0,
  "outstanding_balance": 6354.0,
  "unreported_weeks": ["2026-10-25"]
}
```

**`check_distribution_compliance`**
```json
{
  "as_of": "2026-10-05",
  "scope": { "window_id": "win_salt_domestic", "booking_id": null },
  "violations": [
    {
      "code": "KDM_WINDOW_TOO_SHORT",
      "message": "kdm_99120188 covers 2026-10-16T00:00:00Z–2026-10-22T00:00:00Z but booking bkg_4411 runs to 2026-10-24 on screen scr_uh_3; the window closes before the last playdate (only a show already in progress may continue, and only for 6 hours).",
      "regulation_or_source": "https://files.isdcf.com/papers/ISDCF-Doc5-kdm-certs.pdf",
      "entity_ref": "kdm_99120188"
    },
    {
      "code": "DCP_NOT_INGESTED",
      "message": "Package dcp_7784 for site_unionhall was received on 2026-10-02 but no verified ingest has been recorded; playdate_start is 2026-10-16.",
      "regulation_or_source": "https://www.visualdatamedia.com/resources/faqs-digital-cinema-mastering/",
      "entity_ref": "shp_22066"
    },
    {
      "code": "BOX_OFFICE_REPORT_OVERDUE",
      "message": "Booking bkg_4320 (played) has no report for week ending 2026-09-27, which was due 3 days after week end.",
      "regulation_or_source": "https://www.comscore.com/Products/Movies/Exhibitor-Management-System",
      "entity_ref": "bkg_4320"
    }
  ],
  "warnings": [
    {
      "code": "CERTIFICATE_EXPIRING",
      "message": "Certificate cert_uh_5 for screen scr_uh_5 expires 2026-11-30; a KDM cannot be issued after expiry.",
      "regulation_or_source": "https://cinepedia.com/security/key-delivery-message/",
      "entity_ref": "cert_uh_5"
    },
    {
      "code": "HOLDOVER_DECISION_PENDING",
      "message": "Booking bkg_4320 reaches playdate_end 2026-10-08; the holdover decision is due 3 days before end and any extension requires new or extended KDMs.",
      "regulation_or_source": "https://celluloidjunkie.com/2015/05/08/dissecting-dispute-disney-cinema-owners-film-rental-terms/",
      "entity_ref": "bkg_4320"
    },
    {
      "code": "VF_WITHOUT_OV_IN_WINDOW",
      "message": "Composition cpl_51160 is a FTR-1-style VF but no OV with the same version number is registered for feat_the_salt_harvest.",
      "regulation_or_source": "https://www.knuterikevensen.com/2023/06/22/making-a-dcnc-dcp-name/",
      "entity_ref": "cpl_51160"
    }
  ]
}
```