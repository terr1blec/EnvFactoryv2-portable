# WholesaleDrugTraceabilityDesk — a DSCSA serialized-traceability & verification desk (health)

## 1. Direction

**Direction:** Build the operations desk of a single **prescription-drug wholesale distributor** that owns a **GS1 EPCIS 2.0 event repository** and executes the FDA **Drug Supply Chain Security Act (DSCSA)** traceability, authorized-trading-partner, product-verification and illegitimate-product-notification duties on it.

**Gap filled:** No environment in the catalogue models *serialized pharmaceutical distribution* — the chain-of-custody **event ledger** (EPCIS 2.0 / CBV 2.0, ISO/IEC 19987/19988) plus the **product-identifier verification workflow** (suspect → quarantine → 24-hour verification response → cleared/illegitimate → FDA 3911 notification → disposition). It is neither the existing health pair (trial-site regulatory, payer prior-auth) nor the existing event/offsetting-ledger shapes: the unit of state is an *individual serialized package* moving between *authorized trading partners*.

## 2. Overview

The desk represents one distributor (`distributor_id = WDD-US-MERIDIAN-01`) shipping prescription drugs from three licensed distribution centres to dispensers. Everything it does is anchored on two real contracts:

* **GS1 EPCIS 2.0** — the visibility-event repository (`/epcis/capture`, `/epcis/events/{eventID}`, `/epcis/events?EQ_bizStep=…`), with a normative OpenAPI, JSON schema, query schema and JSON-LD context published by GS1 at `ref.gs1.org/standards/epcis/2.0.0/artefacts` ([EPCIS/CBV 2.0.0 normative artefacts](https://ref.gs1.org/standards/epcis/2.0.0/artefacts)); events answer the five dimensions *What/When/Where/Why/How* and are immutable (corrections are made with a new event carrying an `errorDeclaration`) ([GS1 EPCIS 2.0 overview](https://openepcis.io/docs/epcis/)).
* **21 U.S.C. §360eee–1** — the statutory duties: accept ownership only with transaction information/history/statement (TI/TH/TS) `(c)(1)(A)(i)`, ship only product bearing a product identifier `(c)(2)`, trade only with authorized trading partners `(c)(3)`, quarantine suspect product and investigate `(c)(4)(A)`, **notify FDA and immediate trading partners of an illegitimate product not later than 24 hours** `(c)(4)(B)(ii)`, **respond to requests for information within 1 business day and not to exceed 48 hours** `(c)(1)(C)`, verify the product identifier of saleable returns before further distribution `(c)(4)(D)`, keep records ≥ 6 years ([21 USC 360eee-1](https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title21-section360eee-1&num=0&edition=prelim)).

Core resources and their relations: `trading_partner` (authorized or not, per license) → `product` (NDC → GTIN-14 → SGTIN) → `serialized_item` (one package, one status) → `epcis_event` (immutable proof of every transition) → `advance_shipment_notice` / `shipment` / `customer_return` (the three transaction flows) → `suspect_investigation` → `verification_request` → `illegitimate_notification` → `regulator_request` / `annual_licensure_report`. Every dated obligation is derived on demand against `distributor_profile.today` and the federal-holiday calendar.

## 3. Entities

### 3.1 distributor_profile (singleton, read-mostly)
| field | type | constraints / default | description |
|---|---|---|---|
| `distributor_id` | string | pk, e.g. `WDD-US-MERIDIAN-01` | Entity identity |
| `legal_name` | string | — | Licensed entity name |
| `gcp` | string(4–12 digits) | GS1 Company Prefix | Prefix under which GLNs/SSCCs/GTIN refs are issued ([GS1 EPCIS overview, GCP](https://openepcis.io/docs/epcis/)) |
| `gln` | string | `urn:epc:id:sgln:` form used in events | HQ location GLN |
| `dea_number` | string | 2 letters + 7 digits + 1 check | Controlled-substance registration |
| `licenses` | array\<trading_partner_license\> | ≥1 active | Own state wholesale-distributor licenses (see 3.3) |
| `facilities` | array | ≥1 | `{facility_id, gln, name, address, state, license_numbers[]}` |
| `epcis_repository_url` | string | url | Repository root |
| `epcis_endpoint` | object | `{capture_path:"/epcis/capture", events_path:"/epcis/events"}` | EPCIS 2.0 REST binding paths |
| `annual_report_last_submitted` | object\|null | `{reporting_year, submitted_at, cder_direct_confirmation_number}` | FDA annual licensure report history |
| `today` | date (ISO) | default `2026-09-15` | Simulated current date; all clocks derive from it |
| `holiday_calendar` | array\<date\> | default US federal holidays for `today`'s year | Drives business-day math |

### 3.2 trading_partner
| field | type | constraints / default | description |
|---|---|---|---|
| `partner_id` | string | pk | e.g. `TP-MFR-000123` |
| `name` | string | — | Legal name |
| `role` | enum | `manufacturer` \| `repackager` \| `wholesale_distributor` \| `third_party_logistics_provider` \| `dispenser` \| `returns_processor` | Determines which duties apply ([§360eee–1(a)(1)](https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title21-section360eee-1&num=0&edition=prelim)) |
| `gln` | string | — | GS1 Location Number used as `source`/`destination` |
| `dea_number` | string\|null | — | Required for controlled substances |
| `facility_state` | string(2) | — | License-state match key |
| `licenses` | array\<trading_partner_license\> | — | 3.3 |
| `fda_annual_report_filed` | boolean | default `false` | WDD/3PL must have reported licensure to FDA annually to be authorized ([FDA Annual Licensure Reporting](https://www.fda.gov/drugs/drug-supply-chain-security-act-dscsa/annual-licensure-reporting-wholesale-drug-distributors-and-third-party-logistics-providers)) |
| `fda_report_verified_at` | datetime\|null | — | When the desk last checked `accessdata.fda.gov/scripts/cder/wdd3plreporting` |
| `disciplinary_actions` | array | `[]` | Significant state/federal disciplinary actions — a reportable item per FDA |
| `authorized` | boolean | **derived** | true iff every required license is active, unexpired as of `today`, FDA annual report filed (WDD/3PL only), and no disqualifying action |
| `authorization_checked_at` | datetime | — | Last verification run |
| `exempt_small_dispenser` | boolean | default `false` | Small-business-dispenser exemption flag ([FDA DSCSA exemptions](https://www.fda.gov/drugs/drug-supply-chain-security-act-dscsa/exemptions-under-drug-supply-chain-security-act)) |
| `notes` | string\|null | — | Free text |

### 3.3 trading_partner_license
| field | type | constraints / default | description |
|---|---|---|---|
| `license_id` | string | pk | — |
| `partner_id` | string | fk | Owner (or self, for the desk's own licenses) |
| `state` | string(2) | — | Issuing state |
| `license_type` | enum | `wholesale_distributor` \| `third_party_logistics_provider` \| `manufacturer` \| `repackager` \| `dispenser` \| `controlled_substance` | — |
| `license_number` | string | — | — |
| `issued_on` | date | — | — |
| `expires_on` | date | — | **Passing this date makes the partner unauthorized** — “If a wholesale distributor's license expires, it is no longer an authorized trading partner” ([FDA national licensure standards, Fed. Reg. 2022-01929](https://www.federalregister.gov/documents/2022/02/04/2022-01929/national-standards-for-the-licensure-of-wholesale-drug-distributors-and-third-party-logistics)) |
| `status` | enum | `active` \| `expired` \| `suspended` \| `revoked` \| `unverified` | — |
| `verification_source` | enum\|null | `state_board_lookup` \| `fda_reporting_database` \| `partner_attestation` | Where the check was made ([FDA Check Licensure page](https://www.fda.gov/drugs/drug-supply-chain-integrity/check-licensure-wholesale-drug-distributors-and-third-party-logistics-providers)) |
| `verified_at` | datetime\|null | — | Audit timestamp |

### 3.4 product
| field | type | constraints / default | description |
|---|---|---|---|
| `product_id` | string | pk | — |
| `ndc_10` | string | `^\d{4,5}-\d{3,4}-\d{1,2}$` | Labeler-product-package segments as printed ([FDA product-identifier guidance, NDC formats](https://www.fda.gov/media/116304/download)) |
| `ndc_11` | string(11 digits) | derived | 5-4-2 concatenation of `ndc_10` |
| `gtin14` | string(14 digits) | — | Packaging indicator + NDC-11 mapped to GTIN-14 |
| `labeler` | string | — | Labeler name |
| `brand_name` | string | — | — |
| `strength` | string | — | e.g. `100 mg/mL` |
| `dosage_form` | string | — | e.g. `Injection, solution` |
| `package_description` | string | — | e.g. `10 VIAL, SINGLE-DOSE in 1 CARTON` |
| `is_homogeneous_case` | boolean | default `false` | Case-level identifier rule ([§360eee–1(a)(9)(A)(ii)]) |
| `product_identifier_required` | boolean | default `true` | false only under a recorded waiver/exception/exemption |
| `exemption_reference` | string\|null | — | e.g. `FDA-granted-exemption-2024` |
| `is_controlled_substance` | boolean | default `false` | Requires DEA number on both sides |

### 3.5 serialized_item
| field | type | constraints / default | description |
|---|---|---|---|
| `item_id` | string | pk | Internal id |
| `sgtin` | string | `urn:epc:id:sgtin:<gcp>.<itemref>.<serial>` | Instance-level EPC (the “What”) |
| `gtin14` | string | fk → product | — |
| `serial_number` | string | ≤20 chars | Second half of the **Standardized Numerical Identifier** = NDC + serial ([§360eee(20)](https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title21-section360eee&num=0&edition=prelim); [FDA product identifiers](https://www.fda.gov/media/116304/download)) |
| `lot_number` | string | — | From `ilmd` at commissioning |
| `expiration_date` | date | — | From `ilmd` |
| `status` | enum | `in_transit` \| `on_hand_sellable` \| `quarantined` \| `illegitimate` \| `destroyed` \| `returned_pending_verification` \| `shipped` \| `error_declared` | Single package lifecycle (see §5) |
| `location_gln` | string\|null | — | Current holding GLN |
| `custody_partner_id` | string\|null | fk | Who physically holds it |
| `last_event_id` | string\|null | fk → epcis_event | Provenance |
| `persistent_dispositions` | array\<string\> | `[]` | EPCIS 2.0 `persistentDisposition.set`/`unset` values, e.g. `recalled`, `damaged` ([Closient EPCIS events](https://docs.closient.com/guides/epcis-events)) |
| `investigation_id` | string\|null | fk | Set while quarantined |
| `retained_sample` | boolean | default `false` | Illegitimate-product sample retained for FDA/lab analysis `(c)(4)(B)(i)(IV)` |
| `created_at` | datetime | — | First event governing it |

### 3.6 epcis_event (append-only repository record)
| field | type | constraints / default | description |
|---|---|---|---|
| `event_id` | string | pk, globally unique | UUID URN or CBV-2.0 event hash `ni:///sha-256;…?ver=CBV2.0` |
| `event_type` | enum | `ObjectEvent` \| `AggregationEvent` \| `TransactionEvent` \| `TransformationEvent` \| `AssociationEvent` | Five EPCIS 2.0 event types ([openepcis.io](https://openepcis.io/docs/epcis/)) |
| `action` | enum\|null | `ADD` \| `OBSERVE` \| `DELETE` | Mandatory for all but `TransformationEvent` |
| `biz_step` | string | CBV value, URN or Web-URI form (`urn:epcglobal:cbv:bizstep:shipping` ≡ `https://ref.gs1.org/cbv/BizStep-shipping`) | The “Why — what process” |
| `disposition` | string\|null | CBV value | State immediately after the event |
| `persistent_disposition` | object | `{set:[], unset:[]}` | EPCIS 2.0 addition |
| `event_time` | datetime | ISO 8601 | When it happened |
| `event_time_zone_offset` | string | `±HH:MM` | Mandatory |
| `record_time` | datetime | repository-stamped | When the repository stored it; ≠ `event_time` is normal, both are kept |
| `epc_list` | array\<string\> | — | Instance-level identifiers |
| `quantity_list` | array | `[{epcClass, quantity, uom}]` | Class-level quantities (UOM = UN/ECE Rec 20, e.g. `KGM`) |
| `parent_id` | string\|null | — | Aggregation parent (SSCC/SGCN) |
| `input_epc_list` / `output_epc_list` | array | TransformationEvent only | — |
| `read_point` / `biz_location` | object\|null | `{id: …}` | Scan point vs. post-event location |
| `source_list` / `destination_list` | array | `[{type, source\|destination}]` | `owning_party` \| `processing_party` \| `location` |
| `ilmd` | object\|null | ObjectEvent/TransformationEvent only | `{lotNumber, expirationDate, …}` |
| `biz_transaction_list` | array | `[{type, bizTransaction}]` | `inv`, `po`, `desadv`, `rma`, … |
| `sensor_element_list` | array | `[]` | The “How” dimension (cold-chain temperature reports) |
| `error_declaration` | object\|null | `{declarationTime, reason, correctiveEventIDs[]}` | Illegitimate events are **never edited**; a corrective event is appended |

### 3.7 advance_shipment_notice
| field | type | constraints / default | description |
|---|---|---|---|
| `asn_id` | string | pk | — |
| `supplier_partner_id` | string | fk | Must be authorized (§360eee–1(c)(3)) |
| `shipment_ref` | string | — | Supplier’s shipment id, carried as `bizTransaction(desadv)` |
| `expected_arrival` | date | — | Drives receiving deadline |
| `epcis_document_ref` | string | — | Supplier’s EPCIS shipping/aggregation document id |
| `declared_lines` | array | `[{gtin14, lot_number, expiration_date, quantity, serials[]}]` | Supplier-declared serials |
| `serials_declared` | integer | = sum of line serials | — |
| `status` | enum | `expected` \| `received_clean` \| `received_with_discrepancies` \| `rejected` | — |
| `received_at` | datetime\|null | — | — |
| `discrepancies` | array | `[]` | `[{type, serial, detail}]` with types `missing_serial`, `unexpected_serial`, `lot_mismatch`, `expiry_mismatch`, `duplicate_serial`, `no_product_identifier`, `handler_unmatched` |
| `transaction_statement_id` | string\|null | fk | TI/TS received with the shipment |

### 3.8 shipment (outbound)
| field | type | constraints / default | description |
|---|---|---|---|
| `shipment_id` | string | pk | — |
| `consignee_partner_id` | string | fk, must be `authorized` | Otherwise the dispatch is refused |
| `ship_from_gln` / `ship_to_gln` | string | — | — |
| `parent_sscc` | string | 18 digits | Logistic-unit identifier |
| `lines` | array | `[{product_id, gtin14, lot_number, expiration_date, quantity, serials[]}]` | — |
| `serial_count` | integer | — | — |
| `transaction_statement` | object | `{statement_id, statement_date, seller, purchaser, ti_fields{}}` | TI/TH/TS provided “prior to, or at the time of” transfer `(c)(1)(A)(ii)` |
| `status` | enum | `draft` \| `dispatched` \| `cancelled` | — |
| `dispatched_at` | datetime\|null | — | — |
| `epcis_document_id` | string\|null | — | Id of the captured shipping/aggregation document |

### 3.9 customer_return
| field | type | constraints / default | description |
|---|---|---|---|
| `return_id` | string | pk | — |
| `returning_partner_id` | string | fk, `dispenser`\|`repackager` | — |
| `received_at` | datetime | — | — |
| `lines` | array | `[{gtin14, lot_number, expiration_date, serials[], quantity, saleable}]` | — |
| `association_with_ti_ts` | boolean | required for saleable path | Wholesaler may accept a saleable return only if it “can associate returned product with the transaction information and transaction statement” `(c)(1)(B)(i)(II)` |
| `transaction_statement_id` | string\|null | fk | — |
| `history_begins_with_partner_id` | string | default = self | After acceptance, the transaction history restarts with us `(c)(1)(B)(i)(II)` |
| `status` | enum | `received` \| `verification_pending` \| `verified_saleable` \| `nonsaleable` \| `illegitimate` | — |
| `verification_request_id` | string\|null | fk | — |

### 3.10 suspect_investigation
| field | type | constraints / default | description |
|---|---|---|---|
| `investigation_id` | string | pk | — |
| `case_type` | enum | `suspect_product` \| `illegitimate_product` | — |
| `trigger` | enum | `internal_identification` \| `regulator_verification_request` \| `trading_partner_notification` \| `saleable_return_verification` | — |
| `product_id` | string | fk | — |
| `gtin14` | string | — | — |
| `serials` | array\<string\> | ≥1 | Quarantined packages |
| `quarantine_gln` | string | — | Quarantine location `(c)(4)(A)(i)(I)` |
| `status` | enum | `open` \| `verification_pending` \| `cleared` \| `illegitimate` | — |
| `opened_at` | datetime | — | Starts the working clock |
| `verification_request_id` | string\|null | fk | — |
| `finding_notes` | string\|null | — | — |
| `concluded_at` | datetime\|null | — | — |
| `records_retention_until` | date\|null | `= concluded_at + 6 years` | Records of the investigation kept ≥ 6 years `(c)(4)(A)(iii)` |

### 3.11 verification_request (product-identifier verification)
| field | type | constraints / default | description |
|---|---|---|---|
| `request_id` | string | pk | — |
| `investigation_id` | string\|null | fk | — |
| `return_id` | string\|null | fk | Saleable-return verifications |
| `direction` | enum | `outbound` (we ask the manufacturer) \| `inbound` (a downstream partner asks us) | — |
| `counterparty_partner_id` | string | fk | — |
| `sgtin` | string | — | The product identifier in dispute |
| `ndc_11` / `serial_number` / `lot_number` / `expiration_date` | string/date | — | Human-readable SNI components |
| `requested_at` | datetime | — | — |
| `response_due_at` | datetime | `= requested_at + 24h` | Statutory 24-hour expectation ([§360eee–1(b)(4)(C)](https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title21-section360eee-1&num=0&edition=prelim)) |
| `responded_at` | datetime\|null | — | — |
| `response` | enum\|null | `corresponds` \| `does_not_correspond` \| `suspect` \| `illegitimate_belief` | Per the statute the responder must say whether the identifier corresponds, and must advise a belief of illegitimacy *at the time of* the response |
| `status` | enum | `sent` \| `responded` \| `overdue` \| `withdrawn` | `overdue` when `today/now > response_due_at` |
| `linked_investigation_id` | string\|null | fk | Auto-opened when the answer is `does_not_correspond` |

### 3.12 illegitimate_notification
| field | type | constraints / default | description |
|---|---|---|---|
| `notification_id` | string | pk | — |
| `investigation_id` | string | fk | — |
| `determined_at` | datetime | — | Moment of the illegitimacy determination |
| `fda_notification_due_at` | datetime | `= determined_at + 24h` | Hard statutory clock `(c)(4)(B)(ii)` |
| `partner_notification_due_at` | datetime | same 24h | Notify all immediate trading partners that may have received it |
| `fda_submission` | object\|null | `{form:"FDA 3911", submitted_at, method:"CDER Direct"\|"email", confirmation_number}` | Form FDA 3911 “Drug Notification”, submitted via the 3911 platform in CDER NextGen or emailed to `drugnotifications@fda.hhs.gov` ([FDA Notify FDA of Illegitimate Products](https://www.fda.gov/drugs/drug-supply-chain-security-act-dscsa/notify-fda-illegitimate-products)) |
| `partners_notified` | array | `[{partner_id, notified_at, channel}]` | — |
| `status` | enum | `pending` \| `submitted` \| `termination_requested` \| `terminated` | — |
| `termination_requested_at` | datetime\|null | — | Termination is done **in consultation with FDA** `(c)(4)(B)(iv)` |
| `terminated_at` | datetime\|null | — | — |
| `disposition` | object\|null | `{method, dispositioned_at, sample_retained, certificate_ref}` | — |

### 3.13 regulator_request
| field | type | constraints / default | description |
|---|---|---|---|
| `request_id` | string | pk | — |
| `agency` | enum | `FDA` \| `state_board_of_pharmacy` | — |
| `purpose` | enum | `recall` \| `suspect_product_investigation` \| `illegitimate_product_investigation` | — |
| `received_at` | datetime | — | — |
| `due_at` | datetime | `= received_at + 1 business day`, hard-capped at `received_at + 48h` | “not later than 1 business day, and not to exceed 48 hours” `(c)(1)(C)` |
| `scope` | object | `{product_id?, lot_number?, date_from?, date_to?, partner_id?}` | — |
| `status` | enum | `open` \| `responded` \| `overdue` | — |
| `responded_at` | datetime\|null | — | — |
| `response_document` | object\|null | `{format:"TI/TH/TS-export", record_count, document_id}` | — |

### 3.14 annual_licensure_report
| field | type | constraints / default | description |
|---|---|---|---|
| `report_id` | string | pk | — |
| `reporting_year` | integer | — | — |
| `facility_id` | string | fk | One report line per licensed facility |
| `license_lines` | array | `[{state, license_type, license_number, issued_on, expires_on}]` | State licensure & contact information is what must be reported ([FDA Annual Licensure Reporting](https://www.fda.gov/drugs/drug-supply-chain-security-act-dscsa/annual-licensure-reporting-wholesale-drug-distributors-and-third-party-logistics-providers)) |
| `disciplinary_action_disclosed` | boolean | default `false` | Significant state/federal disciplinary actions are reportable |
| `window_opens` | date | `Jan 1` of `reporting_year` | Submission window |
| `window_closes` | date | `Mar 31` of `reporting_year` | After close → `overdue` |
| `status` | enum | `draft` \| `submitted` \| `updated` \| `withdrawn` | Updates and withdrawals are done in CDER Direct |
| `submitted_at` | datetime\|null | — | — |
| `cder_direct_confirmation_number` | string\|null | — | — |

### 3.15 deadline (derived, not stored)
`{deadline_id, type, subject_type, subject_id, due_at, basis_citation, status: open|due_soon|overdue|met}` with types `verification_response_due`, `inbound_verification_response_due`, `illegitimate_fda_notification_due`, `illegitimate_partner_notification_due`, `regulator_request_due`, `license_expiry`, `annual_licensure_report_window`, `saleable_return_verification_due`, `record_retention_expiry`.

## 4. Tools

*(30 tools. Errors are returned as `{type, title, status, detail, instance}` where `type` uses the EPCIS 2.0 exception vocabulary — `ValidationException`, `QueryParameterException`, `QueryTooLargeException`, `NoSuchEventException`, `SecurityException`, `ImplementationException` — plus desk-specific types `AuthorizationException`, `StateTransitionException`, `ClockViolationException`.)*

**Profile & reference**
1. `get_distributor_profile()` → the singleton profile (3.1), including own licenses, facilities, EPCIS endpoint, annual-report history, `today`. Errors: none.
2. `get_reference_data(table?)` → CBV vocabularies, event-type/action semantics, NDC formats, state licensure agencies, federal holidays. Without argument returns the table index. Errors: `ValidationException` on unknown table.

**Authorized trading partners** (use case: satisfy §360eee–1(c)(3) before any transaction)
3. `list_trading_partners(role?, authorized?, state?, q?, limit=50, offset=0)` → full partner records incl. nested `licenses[]` and derived `authorized`.
4. `register_trading_partner(name, role, gln, facility_state, dea_number?, licenses[], exempt_small_dispenser=false, notes?)` → creates the partner with `authorized=false` until verification. Errors: `ValidationException` (bad GLN/state), duplicate GLN → `409`.
5. `verify_trading_partner_authorization(partner_id, verification_source, license_checks:[{license_id, state_lookup_status, expires_on?}], fda_report_filed?)` → records the audit check, recomputes `authorized`; sets `license_expiry` deadlines. Errors: `NoSuchPartnerException`, `ValidationException`.

**Products & serialized inventory** (use case: know what is on hand and its provenance)
6. `list_products(brand_name?, labeler?, ndc_prefix?, limit=50, offset=0)` → full product records.
7. `register_product(ndc_10, labeler, brand_name, strength, dosage_form, package_description, is_homogeneous_case=false, product_identifier_required=true, exemption_reference?, is_controlled_substance=false)` → derives `ndc_11` and `gtin14`. Errors: `ValidationException` (NDC segmentation not one of 4-4-2 / 5-3-2 / 5-4-1).
8. `list_serialized_items(gtin14?, lot_number?, serial_number?, status?, location_gln?, expires_before?, limit=100, offset=0)`.
9. `get_serialized_item(item_id? | sgtin?)` → item + its full EPCIS event history (`events[]` newest-first) and `persistent_dispositions`. Errors: `404`.

**Inbound: advance shipment notice & EPCIS capture**
10. `list_advance_ship_notices(supplier_partner_id?, status?, expected_before?, limit=50, offset=0)`.
11. `get_advance_ship_notice(asn_id)` → header + declared lines/serials + discrepancies.
12. `receive_advance_ship_notice(asn_id, received_at, scanned_serials[], transaction_statement?, damaged_serials?=[])` → reconciles scanned serials against declared serials, creates `serialized_item` rows in `on_hand_sellable` (or `quarantined` if damaged/discrepant), sets `status = received_clean|received_with_discrepancies`, and **fails closed** if the supplier is not `authorized`. Errors: `AuthorizationException` (supplier unauthorized → cannot accept ownership, `(c)(1)(A)(i)`), `StateTransitionException` (already received), `ValidationException` (no product identifier on a scanned unit and no exemption).
13. `capture_epcis_document(document)` → POSTs an `EPCISDocument`, `EPCISQueryDocument`, bare event or bare array to `/epcis/capture`; validates against the GS1 JSON schema, deduplicates on `eventID`, returns `{capture_job_id, status, event_count, captured_count, errors[]}` exactly as the EPCIS 2.0 capture model returns (asynchronous per the standard; the desk resolves it synchronously). Errors: `ValidationException` with per-event `errors[]`, `SecurityException` if the document contains a `bizLocation` GLN not owned by the desk.
14. `query_epcis_events(EQ_bizStep?, EQ_disposition?, EQ_action?, EQ_eventType?, MATCH_epc?, EQ_epc?, EQ_bizLocation?, EQ_readPoint?, EQ_bizTransaction?, GE_eventTime?, LT_eventTime?, GE_recordTime?, LT_recordTime?, eventCountLimit=1000)` → EPCISQueryDocument. Unknown parameters must return `400` rather than being silently ignored (behaviour of a compliant EPCIS query node). Errors: `QueryParameterException`, `QueryTooLargeException`.

**Suspect & illegitimate product workflow** (the heart of the environment)
15. `open_suspect_investigation(case_type, product_id, serials[], trigger, quarantine_gln, source_notes?)` → creates the investigation, flips each serial to `quarantined`, and auto-creates an outbound verification request when `case_type = suspect_product` and the manufacturer is known. Errors: `StateTransitionException` (serial already in an open investigation), `ValidationException` (serial not on hand).
16. `list_investigations(status?, case_type?, opened_after?, limit=50, offset=0)`.
17. `get_investigation(investigation_id)` → investigation + quarantined serials + linked verification requests + linked notification + retention date.
18. `request_product_verification(counterparty_partner_id, sgtin, investigation_id? | return_id?, requested_at?)` → outbound request, `response_due_at = requested_at + 24h`. Errors: `ValidationException` (counterparty role cannot be a verifying party).
19. `record_verification_response(request_id, responded_at, response, response_notes?, advised_illegitimate_at_response=false)` → records the inbound answer. If `response = does_not_correspond`, the desk **must** keep the item quarantined and open an investigation (statutory consequence: the responder must treat it as suspect and investigate). Errors: `StateTransitionException` (already responded), `ValidationException` (`illegitimate_belief` requires `advised_illegitimate_at_response = true`).
20. `record_investigation_finding(investigation_id, finding, finding_notes, concluded_at?)` → `finding ∈ {cleared, illegitimate}`; `cleared` returns serials to `on_hand_sellable` and (when a regulator asked) records the “cleared product” notification `(c)(4)(A)(ii)`; `illegitimate` moves serials to `illegitimate` and pre-creates the 24-hour notification obligation. Sets `records_retention_until = concluded_at + 6y`.
21. `notify_illegitimate_product(investigation_id, determined_at, immediate_partner_ids[], submission_method, submitted_at, confirmation_number?, sample_retained=true)` → files Form FDA 3911 info and records partner notifications, closing the two 24-hour clocks. Errors: `ClockViolationException` when `submitted_at - determined_at > 24h` (the call still succeeds but the compliance record is flagged), `StateTransitionException` if the investigation is not `illegitimate`.
22. `terminate_illegitimate_notification(notification_id, consulted_fda=true, termination_requested_at, terminated_at?, partner_ids_notified[])` → `termination_requested` → `terminated`; notify previously notified partners `(c)(4)(B)(iv)`.

**Returns**
23. `receive_customer_return(returning_partner_id, received_at, lines[], association_with_ti_ts, transaction_statement_id?)` → creates the return in `received`; saleable lines move to `returned_pending_verification`; non-saleable lines set `status = nonsaleable` with no TI required `(c)(1)(B)(ii)`. Errors: `ValidationException` (saleable line without TI/TS association).
24. `verify_saleable_return(return_id, sgtin?, verification_request_id?, outcome, verified_at)` → records that the product identifier was verified **before further distribution** `(c)(4)(D)`; `verified` → `on_hand_sellable`; `not_verified` → open investigation; sets `history_begins_with_partner_id = self`.

**Outbound**
25. `create_shipment(consignee_partner_id, ship_from_gln, ship_to_gln, parent_sscc, lines[], ship_date?)` → draft shipment with TI/TS; **refuses** when the consignee is unauthorized or any serial is not `on_hand_sellable`. Errors: `AuthorizationException`, `StateTransitionException`.
26. `dispatch_shipment(shipment_id, dispatched_at, capture_document=true)` → flips serials to `shipped`, captures the `shipping` ObjectEvent + `AggregationEvent` (`ADD` onto the SSCC parent, `bizStep=picking|packing`), and emits the TI/TH/TS document. Errors: `StateTransitionException` (not draft), `ValidationException` (missing `eventTimeZoneOffset`).

**Regulator & annual reporting**
27. `respond_to_regulator_request(request_id, responded_at, document)` → produces the TI/TH/TS export bound by the 1-business-day / 48-hour clock. Errors: `ClockViolationException` when late.
28. `file_annual_licensure_report(reporting_year, facility_id, license_lines[], disciplinary_action_disclosed, submitted_at, cder_direct_confirmation_number?)` → validates the Jan 1–Mar 31 window and writes the submission. Supports re-submission as `updated` and `withdraw`. Errors: `ClockViolationException` (outside window; still recorded as late), `ValidationException`.

**Derived compliance**
29. `list_deadlines(include_met=false, due_before?, type?)` → the derived obligation inventory (3.15), sorted by `due_at`.
30. `check_compliance()` → `{status, generated_at, today, violations[], open_deadlines[], summary}`; violations include `unauthorized_partner_transaction`, `product_without_identifier_distributed`, `return_distributed_without_verification`, `illegitimate_notification_late`, `verification_response_overdue`, `regulator_response_overdue`, `annual_licensure_report_missing`, `records_retention_missing`, `quarantined_product_dispatched`, `capture_latency_warning` (`record_time - event_time` beyond a definitional threshold, i.e. events lazily recorded).

**Excluded source operations** (deliberately not reproduced): EPCIS REST repository-administration surface (`DELETE /events`, `GET /events/poll`, async `/queries` and capture-job polling endpoints, `/captures`); the SOAP/WSDL binding and all XML serializations; master-data capture (`epcglobal-epcis-masterdata-2_0.xsd`); GS1 Digital Link resolver paging; FDA CDER Direct login/database-download endpoints and the licensure-database search UI; the full Form FDA 3911 field set (only the fields needed for the 24-hour obligation are modelled); pure getters such as a separate get-product, get-partner-license, get-deadline. These are either repository plumbing, alternate serializations of the same contract, or thin getters already covered by the list/get pairs above.

## 5. State & Rules

**Serialized-item lifecycle** (`serialized_item.status`):
`in_transit → on_hand_sellable → shipped` (outbound); `in_transit → quarantined` (discrepancy at receipt); `on_hand_sellable → quarantined → on_hand_sellable` (cleared) or `→ illegitimate → destroyed` (after notification; sample retained); `on_hand_sellable → shipped → returned_pending_verification → on_hand_sellable` (saleable return verified) or `→ quarantined`. Illegal transitions rejected with `StateTransitionException`: a `quarantined`, `illegitimate` or `returned_pending_verification` item may never appear in `create_shipment`.

**Suspect investigation** `open → verification_pending → (cleared | illegitimate)`. Only an `illegitimate` investigation may produce a notification; only a notification in `submitted` may be terminated or dispositioned.

**Verification request** `sent → responded | overdue | withdrawn`; `overdue` is computed, not set.

**Notification** `pending → submitted → termination_requested → terminated`.

**Annual report** `draft → submitted → (updated | withdrawn)`.

**Cross-entity rules**
- *Authorized trading partner gate*: `create_shipment` and `receive_advance_ship_notice` refuse when the counterparty’s `authorized` is false; when a `license.expires_on < today`, `authorized` recomputes to false and an `license_expiry` deadline appears.
- *Accept-ownership rule*: a receipt without an associated transaction statement is still recordable but is flagged as a violation (`(c)(1)(A)(i)` requires TI/TH/TS “prior to, or at the time of,” the transaction).
- *Product-identifier rule*: serials without a resolvable SGTIN are rejected at capture unless the product carries a recorded waiver/exception/exemption (`(a)(9)`, `(c)(2)`).
- *Non-corresponding identifier rule*: an answer of `does_not_correspond` forces the item to stay quarantined and forces an investigation.
- *24-hour rules*: verification `response_due_at` and both `fda_notification_due_at` / `partner_notification_due_at` are wall-clock hours; breaching them is recorded, never silently forgiven.
- *Regulator clock*: `due_at = received_at + 1 business day`, capped at `+48 h`; business days exclude weekends and the desk holiday calendar.
- *Retention*: transaction records and investigation/disposition records carry `retention_until = event/conclusion date + 6 years`; expired-but-missing records surface in `check_compliance`.
- *Append-only ledger*: `epcis_event` rows are immutable. An incorrect event is superseded by appending a corrective event carrying `error_declaration {declarationTime, reason, correctiveEventIDs[]}` and setting the item to `error_declared`.
- *Time semantics*: `event_time` (when it happened, supplied by the capturing party, with mandatory `event_time_zone_offset`) is distinct from repository-stamped `record_time`; `capture_latency_warning` fires when the gap exceeds the desk threshold.

## 6. Reference Data

**A. CBV 2.0 `bizStep` values** (source: [GS1 CBV 2.0 / ISO-IEC 19988](https://ref.gs1.org/standards/cbv/); subset shown by [Closient](https://docs.closient.com/guides/epcis-events)): `commissioning`, `decommissioning`, `inspecting`, `receiving`, `storing`, `picking`, `packing`, `unpacking`, `shipping`, `accepting`, `arriving`, `departing`, `transporting`, `loading`, `unloading`, `repackaging`, `destroying`, `sampling`, `dispensing`, `retail_selling`, `returning`, `repairing`, `reserving`, `counting`, `cycle_counting`, `sensor_reporting`, `void_shipping`, `entering_exiting`.

**B. CBV 2.0 `disposition` values**: `active`, `available`, `sellable`, `non_sellable_other`, `conformant`, `non_conformant`, `container_closed`, `container_open`, `damaged`, `destroyed`, `disposed`, `dispensed`, `expired`, `in_progress`, `in_transit`, `inactive`, `recalled`, `reserved`, `returned`, `shipped`, `stolen`, `unknown`, `completeness_verified`, `completeness_inferred`, `mismatch_instance`, `mismatch_class`, `mismatch_quantity` ([Closient](https://docs.closient.com/guides/epcis-events); [GS1 CBV](https://ref.gs1.org/standards/cbv/)).

**C. EPCIS event types and action semantics** ([openepcis.io](https://openepcis.io/docs/epcis/); [Closient](https://docs.closient.com/guides/epcis-events))

| event_type | use | action |
|---|---|---|
| `ObjectEvent` | observing, inspecting, shipping, receiving, destroying individual objects | `ADD` / `OBSERVE` / `DELETE` |
| `AggregationEvent` | packing/unpacking cases onto pallets (reversible) | `ADD` / `OBSERVE` / `DELETE` |
| `TransactionEvent` | associating objects with invoice/PO/ASN | `ADD` / `OBSERVE` / `DELETE` |
| `TransformationEvent` | inputs consumed, outputs produced (irreversible) | none |
| `AssociationEvent` | associating objects with parent **or a physical location** (long-lived) | `ADD` / `OBSERVE` / `DELETE` |

**D. Source/destination types and business-transaction types**: source/destination `owning_party`, `processing_party`, `location` ([openepcis.io](https://openepcis.io/docs/epcis/)); business transactions `inv` (invoice), `po` (purchase order), `desadv` (dispatch advice), plus `rma`, `cert`, `pedigree`.

**E. EPCIS 2.0 REST error types** (OpenAPI `openapi.json`, [artefacts page](https://ref.gs1.org/standards/epcis/2.0.0/artefacts)): `ValidationException`, `QueryParameterException`, `QueryTooLargeException`, `NoSuchEventException`, `SecurityException`, `ImplementationException`.

**F. State agencies licensing wholesale distributors / 3PLs** (verbatim sample from [FDA, Check Licensure of Wholesale Drug Distributors and Third-Party Logistics Providers](https://www.fda.gov/drugs/drug-supply-chain-integrity/check-licensure-wholesale-drug-distributors-and-third-party-logistics-providers)) — use as `verification_source` targets:

| state | agency |
|---|---|
| AL | Alabama Board of Pharmacy |
| AZ | Arizona Board of Pharmacy |
| CA | California Board of Pharmacy |
| CO | Colorado Department of Regulatory Agencies |
| CT | Connecticut Department of Consumer Protection |
| FL | Florida Department of Business & Professional Regulation |
| GA | Georgia Board of Pharmacy |
| IL | Illinois Department of Financial and Professional Regulation |
| IN | Indiana Board of Pharmacy |
| LA | Louisiana Board of Wholesale Drug Distributors |
| MD | Maryland Board of Pharmacy |
| MI | Michigan Department of Licensing and Regulatory Affairs |
| MN | Minnesota Board of Pharmacy |
| NC | North Carolina Department of Agriculture and Consumer Services |
| NJ | New Jersey Department of Health |
| NY | New York State Office of the Professions |
| OH | Ohio Board of Pharmacy |
| PA | Pennsylvania Department of Health |
| TN | Tennessee Department of Health |
| TX | Texas Department of State Health Services |
| VA | Virginia Department of Health Professions |
| WA | Washington Department of Health |

Plus the FDA-side check: the **annual reporting database** at `https://www.accessdata.fda.gov/scripts/cder/wdd3plreporting` (one line per license per facility, “updated every business day”) and the bulk file `https://www.accessdata.fda.gov/cder/wdd_3pl_facilities_report.txt` ([FDA Annual Licensure Reporting](https://www.fda.gov/drugs/drug-supply-chain-security-act-dscsa/annual-licensure-reporting-wholesale-drug-distributors-and-third-party-logistics-providers)).

**G. NDC segmentation and packaging-indicator rules** ([FDA, Product Identifiers Under the DSCSA](https://www.fda.gov/media/116304/download); [§360eee(20) SNI](https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title21-section360eee&num=0&edition=prelim)):

| printed NDC format | 11-digit form | example (format-correct fixture) |
|---|---|---|
| 4-4-2 | 5-4-2 | `1234-5678-90` → `01234-5678-90` |
| 5-3-2 | 5-4-2 | `12345-678-90` → `12345-0678-90` |
| 5-4-1 | 5-4-2 | `12345-6789-0` → `12345-6789-02` |

Packaging indicator (first GTIN-14 digit): `0` = each/base package, `1`–`8` = standard case quantities, `9` = variable-measure. SNI = NDC + a unique serial of up to 20 characters; the product identifier also carries lot number and expiration date.

**H. US federal holidays used for business-day math** (11 per year; source: OPM federal-holiday schedule, mirrored by the desk’s `holiday_calendar`): New Year’s Day, Birthday of Martin Luther King Jr., Washington’s Birthday, Memorial Day, Juneteenth, Independence Day, Labor Day, Columbus Day, Veterans Day, Thanksgiving Day, Christmas Day.

**I. Legal-basis table** (each deadline row cites one): `21 U.S.C. §360eee–1(c)(1)(C)` (regulator response), `(c)(3)` (authorized partners), `(c)(4)(A)` (quarantine/investigate), `(c)(4)(B)(ii)` (24-hour notification), `(c)(4)(D)` (saleable returns), `(b)(4)(C)` (24-hour verification response), `(d)(1)(D)` (dispenser 2-business-day response), FDA annual-licensure-reporting guidance (Jan 1–Mar 31 window).

## 7. Response Examples

**7.1 `query_epcis_events` — 200 (verbatim contract of the EPCIS 2.0 SimpleEventQuery REST binding; captured from a compliant node, shape identical to GS1 `EPCISQueryDocument`, [TracePass query-events](https://www.tracepass.eu/docs/query-events))**
```json
{
  "@context": "https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld",
  "type": "EPCISQueryDocument",
  "schemaVersion": "2.0",
  "creationDate": "2026-09-15T12:00:00.000Z",
  "epcisBody": {
    "queryResults": {
      "queryName": "SimpleEventQuery",
      "resultsBody": {
        "eventList": [
          {
            "type": "ObjectEvent",
            "eventID": "ni:///sha-256;9f86d0...?ver=CBV2.0",
            "eventTime": "2026-09-15T11:58:00.000Z",
            "eventTimeZoneOffset": "-05:00",
            "recordTime": "2026-09-15T11:58:04.210Z",
            "epcList": ["urn:epc:id:sgtin:0614141.098765.100023"],
            "action": "OBSERVE",
            "bizStep": "urn:epcglobal:cbv:bizstep:shipping",
            "disposition": "urn:epcglobal:cbv:disp:in_transit",
            "readPoint": { "id": "urn:epc:id:sgln:0614141.00001.0" },
            "bizLocation": { "id": "urn:epc:id:sgln:0614141.00001.0" },
            "bizTransactionList": [
              { "type": "desadv", "bizTransaction": "ASN-2026-0915-0042" }
            ]
          }
        ]
      }
    }
  }
}
```
Unknown query parameter → `400` with `{"type":"QueryParameterException","title":"Unknown query parameter","status":400,"detail":"EQ_lotNumber is not a supported SimpleEventQuery parameter","instance":"/epcis/events"}` (behaviour and exception vocabulary per the GS1 OpenAPI/query schema).

**7.2 `capture_epcis_document` — 202 (verbatim capture contract, [TracePass capture-events](https://www.tracepass.eu/docs/capture-events))**
```json
{
  "captureJobId": "6650c4d5e6f7a8b9c0d1e2f3",
  "status": "success",
  "eventCount": 1,
  "capturedCount": 1,
  "errors": []
}
```
Request body shape accepted: full `EPCISDocument` / `EPCISQueryDocument` / a bare event / a bare array of events, `Content-Type: application/ld+json`, e.g.
```json
{
  "@context": "https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld",
  "type": "EPCISDocument",
  "schemaVersion": "2.0",
  "creationDate": "2026-09-15T12:00:00.000Z",
  "epcisBody": { "eventList": [ { "type": "ObjectEvent", "eventTime": "2026-09-15T11:58:00.000Z",
    "eventTimeZoneOffset": "-05:00", "action": "OBSERVE",
    "epcList": ["urn:epc:id:sgtin:0614141.098765.100023"],
    "bizStep": "urn:epcglobal:cbv:bizstep:inspecting",
    "disposition": "urn:epcglobal:cbv:disp:in_progress" } ] }
}
```

**7.3 `get_distributor_profile` — 200**
```json
{
  "distributor_id": "WDD-US-MERIDIAN-01",
  "legal_name": "Meridian Health Solutions Distribution LLC",
  "gcp": "0614141",
  "gln": "urn:epc:id:sgln:0614141.00001.0",
  "dea_number": "BM1234567",
  "today": "2026-09-15",
  "facilities": [
    { "facility_id": "DC-MEM", "gln": "urn:epc:id:sgln:0614141.00002.0", "state": "TN", "name": "Memphis DC" },
    { "facility_id": "DC-RNO", "gln": "urn:epc:id:sgln:0614141.00003.0", "state": "NV", "name": "Reno DC" }
  ],
  "licenses": [
    { "license_id": "LIC-TN-88123", "state": "TN", "license_type": "wholesale_distributor",
      "license_number": "WD-88123", "issued_on": "2025-07-01", "expires_on": "2027-06-30",
      "status": "active", "verification_source": "state_board_lookup", "verified_at": "2026-08-02T09:11:00Z" }
  ],
  "epcis_repository_url": "https://epcis.meridianhealth.example",
  "epcis_endpoint": { "capture_path": "/epcis/capture", "events_path": "/epcis/events" },
  "annual_report_last_submitted": { "reporting_year": 2026, "submitted_at": "2026-02-11T14:20:00Z",
    "cder_direct_confirmation_number": "CDERD-2026-004418" }
}
```

**7.4 `receive_advance_ship_notice` — 200 (received with discrepancies)**
```json
{
  "asn_id": "ASN-2026-0915-0042",
  "supplier_partner_id": "TP-MFR-000123",
  "supplier_authorized": true,
  "status": "received_with_discrepancies",
  "received_at": "2026-09-15T11:58:00Z",
  "serials_declared": 48,
  "serials_received": 47,
  "discrepancies": [
    { "type": "missing_serial", "serial": "100023", "detail": "declared for ASN but not scanned at receipt" },
    { "type": "expiry_mismatch", "serial": "100091", "detail": "declared 2028-03-31, label reads 2027-03-31" }
  ],
  "transaction_statement_id": "TS-2026-0915-0042",
  "items_created": 46,
  "items_quarantined": 1,
  "linked_investigation_id": null
}
```

**7.5 `open_suspect_investigation` — 201**
```json
{
  "investigation_id": "INV-2026-0031",
  "case_type": "suspect_product",
  "trigger": "internal_identification",
  "gtin14": "00012345678901",
  "serials": ["100023"],
  "quarantine_gln": "urn:epc:id:sgln:0614141.00002.0",
  "status": "verification_pending",
  "opened_at": "2026-09-15T12:04:00Z",
  "verification_request": {
    "request_id": "VR-2026-0088",
    "direction": "outbound",
    "counterparty_partner_id": "TP-MFR-000123",
    "sgtin": "urn:epc:id:sgtin:0614141.098765.100023",
    "requested_at": "2026-09-15T12:04:00Z",
    "response_due_at": "2026-09-16T12:04:00Z",
    "status": "sent"
  },
  "item_status": "quarantined"
}
```

**7.6 `record_verification_response` — 200 (non-corresponding answer keeps the item quarantined)**
```json
{
  "request_id": "VR-2026-0088",
  "status": "responded",
  "responded_at": "2026-09-15T19:42:00Z",
  "response": "does_not_correspond",
  "advised_illegitimate_at_response": true,
  "response_notes": "Serial never issued for this item reference; treat as high risk.",
  "linked_investigation_id": "INV-2026-0031",
  "item_status": "quarantined",
  "deadlines_created": [
    { "type": "illegitimate_fda_notification_due", "due_at": "2026-09-16T19:42:00Z", "basis_citation": "21 U.S.C. 360eee-1(c)(4)(B)(ii)" }
  ]
}
```

**7.7 `notify_illegitimate_product` — 200 (both 24-hour clocks closed)**
```json
{
  "notification_id": "NOT-2026-0009",
  "investigation_id": "INV-2026-0031",
  "determined_at": "2026-09-15T19:50:00Z",
  "fda_notification_due_at": "2026-09-16T19:50:00Z",
  "fda_submission": {
    "form": "FDA 3911",
    "submitted_at": "2026-09-16T07:15:00Z",
    "method": "CDER Direct",
    "confirmation_number": "3911-2026-002331"
  },
  "partners_notified": [
    { "partner_id": "TP-DSP-004410", "notified_at": "2026-09-16T07:22:00Z", "channel": "email" },
    { "partner_id": "TP-DSP-004915", "notified_at": "2026-09-16T07:22:00Z", "channel": "email" }
  ],
  "status": "submitted",
  "sample_retained": true,
  "clock_status": "met"
}
```

**7.8 `verify_saleable_return` — 200**
```json
{
  "return_id": "RET-2026-0140",
  "status": "verified_saleable",
  "verified_at": "2026-09-15T13:40:00Z",
  "lines": [
    { "gtin14": "00012345678901", "serials": ["100023", "100024"], "outcome": "verified",
      "item_status": "on_hand_sellable" },
    { "gtin14": "00012345678918", "serials": ["200118"], "outcome": "not_verified",
      "item_status": "quarantined", "linked_investigation_id": "INV-2026-0032" }
  ],
  "history_begins_with_partner_id": "WDD-US-MERIDIAN-01",
  "basis_citation": "21 U.S.C. 360eee-1(c)(4)(D)"
}
```

**7.9 `list_deadlines` — 200 (excerpt)**
```json
{
  "today": "2026-09-15",
  "deadlines": [
    { "deadline_id": "DL-VR-2026-0088", "type": "verification_response_due", "subject_type": "verification_request",
      "subject_id": "VR-2026-0088", "due_at": "2026-09-16T12:04:00Z", "status": "open",
      "basis_citation": "21 U.S.C. 360eee-1(b)(4)(C)" },
    { "deadline_id": "DL-RR-2026-0004", "type": "regulator_request_due", "subject_type": "regulator_request",
      "subject_id": "RR-2026-0004", "due_at": "2026-09-16T17:00:00Z", "status": "due_soon",
      "basis_citation": "21 U.S.C. 360eee-1(c)(1)(C)" },
    { "deadline_id": "DL-LIC-TP-004410-GA", "type": "license_expiry", "subject_type": "trading_partner_license",
      "subject_id": "LIC-GA-55210", "due_at": "2026-10-31", "status": "open",
      "basis_citation": "FDA national licensure standards (2022) — expired license ends ATP status" },
    { "deadline_id": "DL-ALR-2027", "type": "annual_licensure_report_window", "subject_type": "annual_licensure_report",
      "subject_id": "ALR-2027", "due_at": "2027-03-31", "status": "open",
      "basis_citation": "FDA DSCSA annual licensure reporting guidance" },
    { "deadline_id": "DL-RET-2026-0031", "type": "record_retention_expiry", "subject_type": "suspect_investigation",
      "subject_id": "INV-2026-0031", "due_at": "2032-09-16", "status": "open",
      "basis_citation": "21 U.S.C. 360eee-1(c)(4)(A)(iii) — 6 years" }
  ]
}
```

**7.10 `check_compliance` — 200**
```json
{
  "status": "violations_found",
  "generated_at": "2026-09-15T14:00:00Z",
  "today": "2026-09-15",
  "violations": [
    { "code": "unauthorized_partner_transaction", "subject": "shipment SHIP-2026-0771",
      "detail": "consignee TP-DSP-004410 license LIC-GA-55210 suspended; dispatch refused",
      "basis_citation": "21 U.S.C. 360eee-1(c)(3)" },
    { "code": "return_distributed_without_verification", "subject": "customer_return RET-2026-0138",
      "detail": "1 serial moved to on_hand_sellable before product-identifier verification",
      "basis_citation": "21 U.S.C. 360eee-1(c)(4)(D)" },
    { "code": "quarantined_product_dispatched", "subject": "epcis_event urn:uuid:0d5b…",
      "detail": "item 100023 included in a shipping event while quarantined",
      "basis_citation": "21 U.S.C. 360eee-1(c)(4)(A)(i)(I)" }
  ],
  "open_deadlines": 7,
  "records_retention_gaps": 0,
  "summary": { "trading_partners": 24, "unauthorized_partners": 1, "serialized_items": 183_442,
    "open_investigations": 1, "active_notifications": 1, "captured_events_30d": 41_228 }
}
```

**7.11 Error envelope (desk-level, mirroring the EPCIS exception vocabulary)**
```json
{
  "type": "AuthorizationException",
  "title": "Counterparty is not an authorized trading partner",
  "status": 409,
  "detail": "TP-DSP-004410 is unauthorized: license LIC-GA-55210 status=suspended; FDA annual report not on file",
  "instance": "/shipments",
  "basis_citation": "21 U.S.C. 360eee-1(c)(3)"
}
```