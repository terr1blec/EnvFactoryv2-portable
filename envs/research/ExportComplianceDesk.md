# ExportComplianceDesk — U.S. Exporter-of-Record EAR / AES EEI Filing Desk

## 1. Direction
A U.S. exporter-of-record's **export control and Electronic Export Information (EEI) filing desk**, modelled on the Census Bureau's Foreign Trade Statistics Regulations (15 CFR Part 30) and the AESDirect/ACE export filing workflow, with the BIS Export Administration Regulations (EAR, 15 CFR Parts 730–774) governing classification and licensing. It fills the missing **outbound counterpart** to the import-side `CustomsEntryFilingDesk`: import entry filing exists, but the export-side lifecycle (classify → screen → license → file EEI → comply) has no environment.

## 2. Overview
The desk owns one exporter (the U.S. Principal Party in Interest, **USPPI**) and the full outbound-shipment lifecycle from commodity classification to an answered AES filing. Its core resources are:
- **Product** records carrying a Census **Schedule B** code and a BIS **ECCN** (or **EAR99**) classification with reasons-for-control.
- **Party** records (consignee / end user) carrying **Consolidated Screening List** status; a **denied-party hit blocks shipment**.
- **ExportShipment** records tying products + parties + a destination country to a determined **license requirement** (none / license exception / validated license).
- **EeiFiling** records submitted to AES, receiving an **Internal Transaction Number (ITN)** on acceptance, or a rejection to correct.
- **ExportLicense** records (BIS individual validated licenses, SNAP-R style) that cover shipments and expire.

Every state advance is gated by real EAR/FTsR rules: license required ⇔ ECCN reason-for-control is matched by the destination on the Commerce Country Chart; EEI must be filed when value per Schedule B > **$2,500** or a license is required; automated filers must file **within 4 calendar days after departure**, manual filers by the **5th business day of the following month**. Counterparties (AES/Census, BIS) are in-state records whose responses arrive as updated records, so all workflows complete self-contained against `DeskProfile.today`.

Sources relied on: Census Bureau Foreign Trade Statistics Regulations (15 CFR Part 30) and the AESDirect / Automated Commercial Environment (ACE) AES filing documentation; BIS Export Administration Regulations (15 CFR Parts 730–774) including the Commerce Control List (Part 774, Supp. 1), the Commerce Country Chart (Part 738, Supp. 1), license exceptions (Part 740), and §744 end-user rules; the Consolidated Screening List. Formatting of EEI records and the ITN follows AES/AESDirect conventions.

## 3. Entities

### DeskProfile
The exporter (USPPI) identity and the AES filing configuration every deadline and threshold is computed from.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `desk_id` | string | pk | `"EXPDESK001"` | The environment’s exporter identity. |
| `exporter_name` | string | required | — | Legal name of the USPPI / exporter of record. |
| `ein_masked` | string | 9-digit masked | — | USPPI EIN (IRS number) as reported on the EEI. |
| `aes_filer_code` | string | required | — | Census-assigned filer identifier used on the EEI. |
| `filing_method` | enum | `automated`\|`manual` | `automated` | Drives which filing window applies (§30.4(b)). |
| `automated_filing_window_days` | int | const | `4` | Automated EEI window: within 4 calendar days after departure (§30.4(b)(1)). |
| `eei_value_threshold` | int | const | `2500` | EEI exemption threshold: $2,500 or less per Schedule B per destination (§30.2(c)). |
| `today` | date | sim clock | — | Simulated current date all windows are derived against. |
| `business_day_holidays` | string[] | — | federal | US federal holidays for business-day computations. |

### Product
A commodity the exporter sells abroad; the classification object uniting the Census and BIS dimensions.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `product_id` | string | pk | — | Internal product identity. |
| `sku` | string | required | — | Exporter’s own part number. |
| `description` | string | required | — | Commercial description of the good. |
| `schedule_b_code` | string | 10-digit | — | Census Schedule B classification (10 CFR/15 CFR§30). |
| `schedule_b_description` | string | — | — | Text of the Schedule B line. |
| `unit_of_measure` | enum | e.g. `NO`,`KG`,`M` | — | Quantity unit reported on the EEI. |
| `eccn` | string | 5-char \| `EAR99` | `EAR99` | BIS classification: an ECCN on the CCL, or EAR99 when not listed. |
| `classification_status` | enum | `unclassified`\|`ear99`\|`eccn` | `unclassified` | Whether classification has been formally assigned. |
| `reasons_for_control` | string[] | CCL reasons | `[]` | Reasons-for-control (AT, NS, …) shown for an ECCN; blank for EAR99. |
| `license_exceptions_applicable` | string[] | §740 codes | `[]` | License exceptions (GFT, LVS, TMP, …) that may apply. |
| `is_technology_or_software` | bool | — | `false` | Marks D-software / E-technology lines needing deemed/re-export scrutiny. |

### Party
A consignee, end user, or intermediate consignee screened against the Consolidated Screening List.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `party_id` | string | pk | — | Counterparty identity. |
| `name` | string | required | — | Legal name. |
| `address_city_country` | string | required | — | City and country of destination. |
| `country` | string | ISO2 | — | Destination country; key on the Commerce Country Chart. |
| `party_type` | enum | `consignee`\|`end_user`\|`intermediate_consignee` | `end_user` | Role in the transaction. |
| `screen_status` | enum | `not_screened`\|`clear`\|`hit` | `not_screened` | Result of the last screening (§FTSR/§744). |
| `screen_list` | enum | screening lists | — | Which list a hit matched (DPL, Entity List, SDN, …). |
| `screen_detail` | string | — | — | Matching name / entry cited. |
| `screen_date` | date | — | today | When screening ran. |
| `active` | bool | — | `true` | Blocked parties are inactivated for new shipments. |

### ExportShipment
One outbound transaction for which a license determination is made and EEI is (or is not) filed.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `shipment_id` | string | pk | — | Transaction identity. |
| `product_ids` | string[] | required | — | Commodities on the shipment. |
| `consignee_id` / `end_user_id` | string | required | — | The parties; end user drives §744 checks. |
| `destination_country` | string | ISO2 | — | Country of ultimate destination. |
| `commodity_value_usd` | number | >0 | — | Total value; compared to the $2,500 threshold. |
| `quantity` | number | >0 | — | Per Schedule B classification and unit. |
| `departure_date` | date | — | — | Actual date of departure; anchors the filing window. |
| `departure_state` | string | state code | — | State of original export location (§30). |
| `port_of_export` | string | port code | — | US port from which the goods departed. |
| `transport_mode` | enum | `vessel`\|`air`\|`rail`\|`truck`\|`mail` | — | Mode of transportation. |
| `license_requirement` | enum | `no_license`\|`license_exception`\|`license` | — | Determined by `determine_license_requirement`. |
| `license_exception_code` | string | §740 | — | Applied exception when one is used. |
| `license_id` | string | fk | — | Validated license covering the shipment, when required. |
| `itn` | string | null | — | ITN from an accepted EEI. |
| `status` | enum | `draft`\|`ready`\|`filed`\|`blocked` | `draft` | Shipment lifecycle state. |

### EeiFiling
The Electronically filed record sent to AES; the central state machine of the desk.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `filing_id` | string | pk | — | The filing identity. |
| `shipment_id` | string | fk | — | The transaction it reports. |
| `itn` | string | null | — | **Internal Transaction Number** issued on acceptance (`AES X…`). |
| `usppi` | string | from desk | — | USPPI name reported on the filing. |
| `schedule_b_code` | string | 10-digit | — | Schedule B classification reported. |
| `commodity_value_usd` | number | >0 | — | Value reported (dollars). |
| `quantity` / `unit_of_measure` | number/string | — | — | Quantity and unit. |
| `country_of_destination` | string | ISO2 | — | Country of ultimate destination. |
| `export_information_code` | enum | destination type | — | e.g. `DU` domestic export classification. |
| `license_code` | enum | e.g. `C35`, `E40`… | — | AES license code for the shipment. |
| `license_exception_code` | string | §740 | — | License exception code when applied. |
| `license_number` | string | — | — | Validated license number when used. |
| `filing_method` | enum | `automated`\|`manual` | from desk | Filing method governing the window. |
| `departure_date` | date | — | — | Anchors the filing deadline. |
| `filing_deadline` | date | derived | — | Due date under §30.4. |
| `filed_at` | datetime | — | — | When the filing was transmitted. |
| `status` | enum | `draft`\|`submitted`\|`accepted`\|`rejected`\|`corrected`\|`cancelled` | `draft` | AES lifecycle state. |
| `response_code` | string | — | — | AES response/status code. |
| `response_message` | string | — | — | AES acceptance or rejection narrative. |
| `timely` | bool | — | — | Filed on/before `filing_deadline`. |

### ExportLicense
A BIS individual validated export license (SNAP-R application model) covering shipments.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `license_id` | string | pk | — | Application identity. |
| `license_number` | string | null | — | BIS-issued license number on approval. |
| `application_type` | enum | `single`\|`individual` | `individual` | License scope (§750). |
| `product_ids` | string[] | required | — | Commodities authorized. |
| `consignee_id` / `end_user_id` | string | required | — | Authorized parties. |
| `destination_country` | string | ISO2 | — | Authorized ultimate destination. |
| `value_usd` | number | >0 | — | Licensed value/quantity authorization. |
| `issue_date` | date | — | — | Date of approval. |
| `expiration_date` | date | — | — | Validated licenses expire (§740); shipments must clear before expiry. |
| `conditions` | string | — | — | License conditions/restrictions. |
| `status` | enum | `draft`\|`submitted`\|`under_review`\|`approved`\|`denied`\|`returned_without_action` | `draft` | SNAP-R application state. |

### Deadline
Derived dated obligation inventory across all entities, never stored.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `deadline_id` | string | pk | — | — |
| `kind` | enum | `eei_filing_due`\|`license_expiry`\|`manual_eei_due` | — | Obligation type. |
| `subject_type` / `subject_id` | string | — | — | Owning record. |
| `due_date` | date | — | — | Date the obligation lands. |
| `status` | enum | `open`\|`met`\|`due_today`\|`missed` | — | Current state. |
| `statutory_basis` | string | — | — | § citation (e.g. `15 CFR 30.4(b)(1)`). |
| `exposure_usd` | number | — | — | Civil-penalty exposure if missed. |

### ReferenceTable
Shipped controlled vocabularies and statutory constants (see §6).

## 4. Tools
Selected operations (26) cover the coherent lifecycle: **classify → screen → determine license → license/exception → ship → file EEI → correct/cancel → comply**. Excluded as redundant/peripheral: AES administrative/account tools, foreign-assembled-article "specially designed" sub-checks, and BIS recordkeeping-report (misc. statistical) endpoints.

### Classification
- **`get_desk_profile`** (params: none) — Returns the USPPI identity, `filing_method`, the $2,500 threshold, and `today`, required before any window or threshold computation. Errors: none.
- **`get_reference_data`** (params: `table`, `filter`) — Returns a shipped code table (reasons-for-control, license exceptions, screening lists, Schedule B, ECCN seeds, countries, EEI statuses). Errors: unknown table.
- **`search_ccl`** (params: `query`, `eccn_contains`, `limit`) — Searches the Commerce Control List for candidate ECCNs by description or number; returns candidates whose `eccn` is verified by `get_eccn`. Errors: none.
- **`get_eccn`** (params: `eccn`) — Returns one ECCN with its category/group, reasons-for-control (§742), and any notes; the ground truth `determine_license_requirement` reads. Errors: `eccn` not on the CCL (returns EAR99 guidance).
- **`list_products`** / **`get_product`** (params: list: `q`,`classification_status`,`limit`; get: `product_id`) — Inventory and verification; `get_product` is the read-back after `create_product` and `classify_product`.
- **`create_product`** (params: `sku`,`description`,`schedule_b_code`,`unit_of_measure`,`eccn` (optional)) — Registers a commodity; verifies the Schedule B code against the reference dictionary. Errors: invalid 10-digit Schedule B.
- **`classify_product`** (params: `product_id`,`eccn`) — Assigns a final ECCN or EAR99, populating `reasons_for_control` from the CCL seed; moves `classification_status` to `ear99`/`eccn`. Errors: controlled ECCN flagged for end-use.

### Screening
- **`search_parties`** / **`get_party`** (params: search: `name`,`country`,`limit`; get: `party_id`) — Find consignees/end users; `get_party` shows `screen_status` and any match detail.
- **`create_party`** (params: `name`,`city`,`country`,`party_type`) — Register a counterparty in `not_screened` state; returns `party_id`.
- **`screen_party`** (params: `party_id`) — Runs the party against the **Consolidated Screening List** and sets `screen_status` to `clear` or `hit` with the matched list/detail. Errors: none (a hit is recorded, not raised).
- **`adjudicate_screen_hit`** (params: `party_id`,`decision`,`rationale`) — Resolves a screening hit as `true_match` (party blocked/inactivated) or `false_positive` (party clear). Errors: cannot adjudicate a party that is already `clear`.

### License determination & licensing
- **`determine_license_requirement`** (params: `shipment_id`) — Applies EAR §732: reads each product’s ECCN reasons-for-control against the destination country on the Commerce Country Chart (§738); also applies §744 end-user and denied-party checks. Sets `license_requirement` to `no_license`/`license_exception`/`license`. Errors: **blocks a shipment** to a denied party; **blocks** an EAR99-to-embargoed-country shipment.
- **`apply_license_exception`** (params: `shipment_id`,`exception_code`,`product_id`,`value_usd`) — Records a §740 exception (GFT, LVS, TMP, …); validates the value ceiling for LVS and the eligibility of the exception. Errors: exception not applicable / LVS value ceiling exceeded.
- **`create_export_license`** (params: `product_ids`,`consignee_id`,`end_user_id`,`destination_country`,`value_usd`,`application_type`) — Opens a draft BIS license application (SNAP-R style); returns `license_id`.
- **`submit_license_application`** (params: `license_id`,`submitted_at`) — Submits the application; moves to `submitted`. Errors: incomplete party/product data.
- **`record_license_decision`** (params: `license_id`,`outcome`,`issued_at`) — Posts the inbound BIS decision: `approved` (sets `license_number`, `issue_date`, `expiration_date`), `denied`, or `returned_without_action`. Errors: cannot approve a non-`submitted` application.
- **`list_licenses`** / **`get_license`** (params: list: `status`,`destination_country`,`limit`; get: `license_id`) — License inventory; `get_license` confirms authorized value, parties, and `expiration_date` before a shipment may use it.

### EEI filing
- **`create_export_shipment`** (params: `product_ids`,`consignee_id`,`end_user_id`,`destination_country`,`commodity_value_usd`,`quantity`,`departure_date`,`departure_state`,`port_of_export`,`transport_mode`) — Opens the transaction; derives the EEI applicability from the $2,500 threshold and license requirement; sets `status`. Errors: departure before today not allowed.
- **`compute_eei_requirement`** (params: `shipment_id`) — Returns whether EEI must be filed (value per Schedule B > $2,500 **or** license/license-exception-required) and which filing window applies.
- **`file_eei`** (params: `shipment_id`,`filing_method`,`submit_immediately`) — Transmits the EEI to AES: on acceptance returns the **ITN** (`AES X…`), status `accepted`; on rejection returns the AES **response_code/message** with status `rejected` for correction. Also the dry-run validation when `submit_immediately` withheld. Errors: **blocked** if party `screen_status = hit` or `true_match`; **blocked** if a required license is absent/expired; **rejected** by AES for data errors.
- **`get_eei`** / **`list_eei_filings`** (params: get: `filing_id`/`itn`; list: `shipment_id`,`status`,`timely`,`limit`) — Read-back of acceptance/ITN and the filing queue with each `filing_deadline` and `timely` flag.
- **`correct_eei`** (params: `filing_id`,`changes`) — Files an AES correction to an accepted/rejected filing, updating value/quantity/license data; returns a new `itn` on re-acceptance (§30.6). Errors: cannot correct a `cancelled` filing.
- **`cancel_eei`** (params: `filing_id`,`reason`) — Files an AES cancellation when the shipment does not depart (single transport trip) or was returned (§30.6). Errors: cannot cancel an already-`cancelled` filing.

### Compliance
- **`list_deadlines`** (params: `kind`,`subject_id`,`due_from`,`due_to`,`status`,`horizon_days`,`limit`) — Derives the whole dated obligation inventory (automated 4-day, manual 5th-business-day, license expiry) with § citations.
- **`check_compliance`** (params: `as_of_date`,`shipment_id`|`none`) — Desk sweep recomputing every window and cross-checking classification, screening, license presence/expiry, filed-EEI presence, and timeliness; returns violations with § citations and civil-penalty exposure.

## 5. State & Rules
- **Shipment lifecycle**: `draft → ready → filed → blocked`. `ready` means classification, screening, and license determination are all complete. `filed` once a valid EEI is `accepted` (or EEI is determined not required). `blocked` is set by a denied-party adjudication or a required-but-missing/expired license; no EEI may be filed while `blocked`.
- **EEI filing threshold** (15 CFR §30.2(c)): EEI is **required** when (a) the value of commodities under a **single Schedule B number** **exceeds $2,500**, or (b) the shipment requires a validated license, or (c) another §30.2(c) condition applies. A shipment whose value per Schedule B is ≤ $2,500 and needs no license requires no EEI (`no filing`), closing its cycle at `ready`.
- **Filing window** (15 CFR §30.4): **automated** filers must file within **4 calendar days after departure**; **manual** filers by the **5th business day of the month following departure**. `filing_deadline` is derived from `departure_date` and the desk business-day calendar; `timely` compares `filed_at` to it.
- **License requirement** (EAR §732 / §738): a license is required only if the product’s ECCN carries a **reason for control** whose country column is checked for the **destination country** on the **Commerce Country Chart**. EAR99 items require no license except for embargoed destinations or listed end users (§744). `determine_license_requirement` enforces both.
- **Denied parties** (§744 / Consolidated Screening List): a screened party matching the **Denied Persons List**, **Entity List**, or **Specially Designated Nationals** set **blocks shipment** and **overrides** any license/exception. A `hit` must be adjudicated (`true_match` → block/inactivate; `false_positive` → clear) before filing.
- **License exceptions** (§740): an exception may apply only if the ECCN/reason permits it. **LVS** is capped by a per-country value ceiling; **GFT** is limited to gift parcels/humanitarian donations; others (TMP, ENC, STA) carry their own eligibility. Using an inapplicable or over-limit exception is rejected.
- **License use & expiry**: a validated license covers only its authorized products, parties, and ultimate destination, and only before `expiration_date`; a shipment past expiry or outside authorization cannot be filed under it.
- **Rejection → correction**: a rejected or erroneous accepted EEI is corrected via `correct_eei` (new `itn`); a shipment that never departs or is returned is `cancel_eei`. `cancelled` and `corrected` are terminal end states for a filing.
- **Temporal derivation**: all windows are computed on demand against `DeskProfile.today` and the federal business-day calendar, never stored independently of their basis dates.

## 6. Reference Data (shipped tables, 10–20 entries each)
**`reasons_for_control`** (EAR §742): AT–Anti-terrorism, NS–National security, CB–Chemical & biological, NP–Nuclear nonproliferation, MT–Missile technology, EI–Encryption items, CC–Crime control, RS–Regional stability, SS–Short supply, FC–Firearms/Convention, UN–UN/other embargo.
**`license_exceptions`** (EAR §740): GFT–§740.12 gifts/humanitarian, LVS–§740.3 limited value, TMP–§740.9 temporary, ENC–§740.17 encryption, STA–§740.20 strategic trade, GBS–§740.4 Group B, TSU–§740.13 unrestricted tech/software, APR–§740.7 additional-permissive reexport, BAG–§740.14 baggage, RPL–§740.6 replacement parts.
**`eccn_seeds`** (CCL examples): 3A001, 3A991, 3A611, 4A003, 4A994, 5A002, 5A992, 5D002, 7A103, 9A610 — each with its categories and reasons-for-control.
**`schedule_b_seeds`** (Census, 10-digit): 8471.30.0100, 8471.41.0110, 8471.49.0000, 8517.62.0010, 8517.62.0090, 9001.90.0000, 8473.30.1180, 9503.00.0090, 6309.00.0010, 8802.11.0000 — with descriptions and `unit_of_measure`.
**`screening_lists`** (Consolidated Screening List sources): Denied Persons List (BIS), Entity List (BIS), Unverified List (BIS), Specially Designated Nationals (OFAC), Nonproliferation Sanctions (State), Debarred List (DDTC).
**`eei_status_codes`**: `accepted` (ITN issued), `rejected` (correct), `corrected`, `cancelled`, `draft`, `submitted`.
**`export_information_codes`**: `DU` domestic export, `FC` foreign export, `MV` moving vessel, `XP` deemed export, `ZZ` other.
**`countries`** (subset w/ §738 chart flags): CA, GB, DE, FR, SG, JP, AU, MX, KR, CN (controls), IR, KP, SY, CU (embargoed).

## 7. Response Examples
Follow AES/AESDirect and BIS record conventions; field names here are snake_case for the environment but preserve the AES nested shape.

**Success — `file_eei` accepted (returns ITN + accepted filing):**
```json
{
  "filing_id": "EEI-000089",
  "shipment_id": "SHP-000211",
  "itn": "AES X20250514112233445",
  "status": "accepted",
  "response_code": "AES-ACCEPT",
  "response_message": "Accepted. Internal Transaction Number (ITN) issued.",
  "filing_method": "automated",
  "departure_date": "2025-05-10",
  "filing_deadline": "2025-05-14",
  "filed_at": "2025-05-14T09:12:03Z",
  "timely": true,
  "usppi": "ACME EXPORTS INC",
  "schedule_b_code": "8471.30.0100",
  "commodity_value_usd": 14850.00,
  "quantity": 25,
  "unit_of_measure": "NO",
  "country_of_destination": "DE",
  "export_information_code": "DU",
  "license_code": "C35",
  "license_number": "LSN-2025-004411"
}
```

**List — `list_eei_filings` paginated envelope:**
```json
{
  "object": "list",
  "data": [
    {
      "filing_id": "EEI-000089",
      "shipment_id": "SHP-000211",
      "itn": "AES X20250514112233445",
      "status": "accepted",
      "filing_deadline": "2025-05-14",
      "timely": true
    },
    {
      "filing_id": "EEI-000086",
      "shipment_id": "SHP-000203",
      "itn": null,
      "status": "rejected",
      "response_code": "AES-ERR-0152",
      "response_message": "Quantity/unit of measure inconsistent with Schedule B.",
      "filing_deadline": "2025-05-13",
      "timely": false
    }
  ],
  "has_more": false,
  "total_count": 2
}
```

**Success — `get_eccn` classification ground truth:**
```json
{
  "eccn": "3A001",
  "category": 3,
  "product_group": "A",
  "description": "Electronic equipment … not controlled under 3A002.",
  "reasons_for_control": ["AT", "NS", "MT", "NP"],
  "license_exceptions_applicable": ["GBS", "TSU", "CIV"]
}
```

**Error — `file_eei` blocked (denied party):**
```json
{
  "error": {
    "type": "denied_party_block",
    "message": "Shipper cannot proceed: end user matches the Entity List.",
    "party_id": "PTY-000042",
    "screen_list": "Entity List",
    "screen_detail": "Entry No. 1835",
    "statutory_basis": "15 CFR 744",
    "shipment_id": "SHP-000215",
    "code": "EAR_BLOCK_744"
  }
}
```

**Error — `file_eei` AES rejection (correctable data error):**
```json
{
  "error": {
    "type": "aes_rejection",
    "filing_id": "EEI-000086",
    "response_code": "AES-ERR-0152",
    "message": "Quantity/unit of measure inconsistent with Schedule B. Refile after correction.",
    "action": "correct_eei",
    "code": "AES_REJECT"
  }
}
```