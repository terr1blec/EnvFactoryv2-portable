# 1. Direction

**CustomsEntryFilingDesk** — a licensed US customs broker's entry-filing and post-entry compliance desk for the ACE/ABI electronic trade data set (CBP Form 7501 entry summaries, ISF 10+2, AD/CVD, Chapter 99 remedy programs, liquidation, protest and drawback). It fills the one gap nothing in the catalogue touches: **no existing environment owns tariff classification, duty/fee computation, customs entry filing, or the statutory entry→liquidation→protest lifecycle** — the closest neighbours (finance `ReceivablesCollectionDesk`, film `TheatricalReleaseDistributionDesk`, environment `HazardousWasteManifestDesk`) all model commercial or regulatory paperwork but never the imported-goods duty liability and its clocks.

# 2. Overview

The desk is the broker's system of record over one ABI filer code. It holds its own filer/licence/statement profile, the **importer of record** identities it files for (CBP Form 5106 importer records, 19 CFR 24.5) together with their **bonds** (19 CFR 113), the **shipments** (ocean bills of lading, vessel/voyage, port of unlading), the **ISF 10+2 filings** that must precede lading (19 CFR 149), the **entries** (CBP Form 7501 header + line items) with HTS classification, country of origin, entered value, computed duty, merchandise processing fee/harbor maintenance fee and Chapter 99 remedy lines, the **AD/CVD cases** referenced by entry type 03/07/34/38 lines, the **Post Summary Corrections** filed before liquidation, the **liquidation** records (314-day scheduled, 1-year deemed, extension/suspension), **protests** (180 days), **drawback claims** (5 years), **statements/duty payments**, and the inbound **CSMS** guidance feed that changes tariff programs mid-stream. Everything is driven by dated clocks derived from the entry date: ISF lading deadline, 10-working-day entry-summary deadline, 300-day/15-day PSC window, scheduled and deemed liquidation, protest and drawback windows, and the periodic-monthly-statement payment date.

# 3. Entities

Field provenance: field names and positions are taken from the ACE ABI CATAIR chapters and appendices published on cbp.gov (Entry Summary Create/Update, Importer/Consignee Create/Update, Importer Security Filing + Appendix S, AD/CVD Case Information Query, Daily/Periodic Monthly Statement, eBond, Drawback, PGA Message Set, Appendices B/C/F/N/P/S/T, Error Dictionary) — <https://www.cbp.gov/trade/automated/catair>; legal rules from 19 CFR (eCFR).

### 3.1 desk_profile
Broker's own ABI filing identity (CATAIR *Automation Requirements*, *ACH Debit Authorization Entry Summary*, *Statement Processing* chapters).
| field | type | constraints | default | description |
|---|---|---|---|---|
| filer_code | string(3) | alphanumeric, CBP-assigned | — | 3-character entry filer code, first 3 characters of every entry number (19 CFR 142.3a(b)(1)) |
| broker_name | string | — | — | Licensed customs broker name |
| broker_license_number | string | 19 CFR 111 | — | Broker licence number |
| permit_ports | string[] | Schedule D port codes | [] | Ports covered by permits |
| achi_payer_unit_number | string | — | — | ACH payer unit for duty payment |
| ddp_profile_active | boolean | — | true | Daily-draw payment (DDPP) profile required for statements (ACE condition 285) |
| statement_days | integer[] | 1–7 | [1] | Periodic monthly statement day schedule in the broker profile (ACE condition 313) |
| fiscal_year | integer | — | 2026 | Governs MPF/HMF fee table in force |

### 3.2 importer
CBP Form 5106 *Create/Update Importer Identity Form* record (19 CFR 24.5; CATAIR Importer/Consignee Create/Update + 5106 Error Dictionary).
| field | type | constraints | default | description |
|---|---|---|---|---|
| importer_number | string | EIN (11 digits), SSN, or CBP-assigned number | — | Importer of record number (CATAIR 11-record pos 3-14) |
| importer_name | string | required | — | Legal name |
| dba_name | string | — | null | Doing-business-as name |
| address_line / city / state / postal_code / country_code | string | ISO 3166-1 alpha-2 | — | 5106 address block |
| contact_email / contact_phone | string | — | null | 5106 contact |
| importer_type | enum | `corporation`,`partnership`,`sole_proprietorship`,`individual`,`government`,`other` | `corporation` | 5106 entity type |
| sanctioned | boolean | read-only | false | IOR on CBP sanction list; blocks periodic monthly statements (ACE condition 337) |
| bond_id | string | — | null | Continuous or single-entry bond on file |
| status | enum | `active`,`inactive`,`deleted` | `active` | 5106 record state (deletion is prohibited while unliquidated entries exist, per 19 CFR 24.5) |

### 3.3 bond
CATAIR *eBond: Create/Update* + 19 CFR 113.13 (continuous bond amount = 10% of duties, taxes and fees paid in the preceding 12 months, minimum $50,000; CBP *Monetary Guidelines for Setting Bond Amounts*, Pub 3510-004).
| field | type | constraints | default | description |
|---|---|---|---|---|
| bond_id | string | — | — | Bond identifier |
| bond_type_code | string(1) | e.g. `8` = continuous | — | Bond type transmitted in the 31-record (ACE condition 208) |
| surety_code | string(3) | valid surety | — | Surety code (31-record pos 6-8; conditions 142 cancelled, 143 revoked) |
| bond_amount_usd | number | ≥ 50,000 for continuous | — | Continuous bond amount |
| coverage_basis_usd | number | — | — | Prior-12-month duties/taxes/fees used in the 10% formula |
| effective_date / expiration_date | date (YYYY-MM-DD) | exp > eff | — | Bond term |
| riders | string[] | enum: `reconciliation`,`isf`,`drawback_decrementing` | [] | Attached riders |

### 3.4 shipment
Arriving cargo; ocean manifest / bill of lading level (CATAIR ISF chapter, 22/23-records; ISF "lowest bill of lading level" per 19 CFR 149.3(a)).
| field | type | constraints | default | description |
|---|---|---|---|---|
| shipment_id | string | — | — | Desk identifier |
| bill_of_lading | string | required | — | Master or house bill of lading number |
| carrier_scac | string(4) | — | — | Carrier SCAC |
| vessel_name / voyage_number | string | — | — | Vessel and voyage |
| port_of_unlading | string(4) | Schedule D | — | US port of unlading |
| foreign_port_of_lading | string | UN/LOCODE | — | Foreign load port |
| lading_date | date | — | — | Date laden aboard vessel; anchors the 24-hour ISF clock (19 CFR 149.2(b)(1)-(2)) |
| arrival_date | date | ≥ lading_date | — | US arrival; anchors the ISF container-stuffing clock (149.2(b)(3)) |
| mode_of_transportation | string(2) | CATAIR MOT code (10-record pos 36-37) | `10` | Mode of transport (condition 164 requires MOT for types 01,02,03,07,21,23,51,52) |
| container_count | integer | ≥ 0 | 0 | Containers |
| isf_required | boolean | derived | true | False for bulk cargo (19 CFR 149.4(a)) |

### 3.5 isf_filing
Importer Security Filing; the ten ISF-10 elements and five ISF-5 elements are enumerated verbatim in 19 CFR 149.3(a) and (b).
| field | type | constraints | default | description |
|---|---|---|---|---|
| isf_number | string | CBP-assigned | — | ISF transaction identifier returned on acceptance |
| filing_type | enum | `ISF-10`,`ISF-5` | `ISF-10` | ISF-10 for entered/FTZ shipments; ISF-5 for FROB/IE/T&E (19 CFR 149.3(b)) |
| bill_of_lading | string | FK shipment | — | Bill of lading linkage |
| seller / buyer | party object | name+address or accepted ID | — | 149.3(a)(1),(2) |
| importer_of_record_number | string | 11 digits | — | 149.3(a)(3) |
| consignee_number | string | — | — | 149.3(a)(4) |
| manufacturer_supplier | party object | — | — | 149.3(a)(5) |
| ship_to_party | party object | — | — | 149.3(a)(6) |
| country_of_origin | string(2) | ISO 3166-1 | — | 149.3(a)(7) |
| commodity_htsus_number | string | 6–10 digits | — | 149.3(a)(8); only usable for entry at 10 digits |
| container_stuffing_location | string | — | — | 149.3(a)(9) |
| consolidator_stuffer | string | — | — | 149.3(a)(10) |
| booking_party / foreign_port_of_unlading / place_of_delivery | string | ISF-5 only | null | 149.3(b)(1)-(3) |
| filing_deadline | datetime | computed | — | lading_date − 24h (or arrival_date − 24h for the (a)(9)/(a)(10) elements) |
| status | enum | `draft`,`transmitted`,`accepted`,`rejected`,`updated`,`withdrawn` | `draft` | 149.2(d) update, 149.2(e) withdrawal |
| condition_codes | string[] | Appendix S ISF error codes | [] | Returned ISF errors |
| exposure_usd | number | 5,000 per violation | 0 | Liquidated-damages exposure (CBP: $5,000 per violation) |

### 3.6 entry
The entry + entry summary header (CBP Form 7501; 19 CFR 142.11; CATAIR AE 10/11/20/31/88/89 records).
| field | type | constraints | default | description |
|---|---|---|---|---|
| entry_number | string | `XXX-NNNNNNN-N` | — | 3-char filer code + 7-digit serial + check digit (19 CFR 142.3a(b)) |
| entry_type_code | string(2) | Appendix B / ACE entry-type list | `01` | 01,02,03,06,07,08,09,11,12,21,22,23,31,32,34,38,47,51,52 |
| port_of_entry | string(4) | Schedule D, must be active | — | 10-record district/port (condition B78 inactive port) |
| entry_date | date | — | — | Time of entry; anchor for the 10-working-day and liquidation clocks |
| date_of_importation | date | required for types 21/23 and CBMA claims | null | 11-record pos 48-53 (conditions 127, 824) |
| estimated_entry_date | date | required for warehouse withdrawal 31–38 | null | 11-record pos 42-47 (condition 124) |
| carrier_scac / voyage | string | — | — | Carrier routing |
| bond_id | string | FK bond | — | Bond charged (31-record) |
| ftz_identifier | string | type `06` only | null | 11-record pos 63-71 (conditions 136, 288, 289) |
| firms_code | string(4) | required for 06/21/22/31–38 | null | 20-record pos 17-20 (condition 173) |
| immediate_delivery | boolean | not allowed for types 21/22 | false | ID procedure (conditions 338, 339, 340) |
| consolidated_summary_indicator | boolean | false when express-informal | false | 10-record pos 42 (conditions 230, 784) |
| deferred_tax_indicator | enum | `0`,`1`,`2` | `0` | 10-record pos 45; `2` not allowed for types 11/12 (condition 135) |
| preliminary_statement_print_date | date | — | null | 10-record statement scheduling (conditions B72, 321) |
| status | enum | `draft`,`filed`,`accepted`,`rejected`,`under_cbp_review`,`suspended`,`psc_filed`,`liquidated`,`deemed_liquidated` | `draft` | Entry summary state machine |
| totals | object | computed | — | entered_value, duty, mpf, hmf, ad_cvd_deposit, ir_tax, other_revenue, net_amount_due |
| submitted_at / accepted_at | datetime | — | null | Filing timestamps |
| condition_codes | string[] | ACE Error Dictionary codes | [] | Fatal + informational conditions returned by ACE |

### 3.7 entry_line
7501 line item (CATAIR AE 40/41/50/51/52/53/54/61/62 records; Appendix F Duty Calculation).
| field | type | constraints | default | description |
|---|---|---|---|---|
| line_number | integer | ≥ 1, unique per entry | — | Line sequence |
| line_item_identifier | string | no asterisk (condition 822) | — | Line ID |
| hts_number | string | valid 10-digit or 8-digit statistical HTSUS | — | 50-record pos 3-12 |
| hts_remedy_number | string | Chapter 99 code | null | Remedy HTS required for 232/301/IEEPA articles (conditions 771, 775) |
| description | string | — | — | Goods description |
| country_of_origin | string(2) | ISO 3166-1 | — | 40-record pos 9-10 |
| country_of_export | string(2) | ISO 3166-1; Canadian province required as origin for types other than 06/11/31/32/34 (condition 414) | — | Export country |
| manufacturer_id | string | MID format | null | Manufacturer identification number |
| gross_weight / net_quantity / unit_of_measure | number/string | HTS reference UOM | — | Quantity data |
| entered_value_usd | number | ≥ 0 | 0 | Customs value |
| charges | object | freight, insurance, other | 0 | Value additions |
| duty_rate_type | enum | `ad_valorem`,`specific`,`compound`,`free` | `ad_valorem` | Rate form (Appendix F) |
| duty_rate | number | — | 0 | Rate as percent or $/unit |
| estimated_duty_usd | number | ±$2.99 of computed duty (condition 624) | 0 | Duty asserted by filer |
| special_program_claim | string | 40-record pos 25-26 (e.g. USMCA `S`) | null | Preferential claim; duty-free claims may not report duty |
| product_claim_code | enum | `C`,`F`,`G`,`H`,`M` (condition 417) | null | Secondary special/product claim |
| importer_additional_declaration | object | type `02`,`03`,`05`,`06`,`07`,`09` (54-record) | null | Product exclusion ID, CBMA detail, AD/CVD certification, aluminium smelt/cast country detail |
| ad_cvd_case_number | string | 53-record pos 3-12 | null | e.g. `A-570-979` / `C-570-980` |
| ad_cvd_duty_usd | number | — | 0 | Cash deposit/duty amount |
| non_reimbursement_statement | boolean | AD/CVD entry types only (conditions 463, 452) | false | 40-record pos 60 |
| visa_number / license_number | string | 51/52-record | null | Visa or licence/certificate/permit |
| fee_pairs / other_revenue | object[] | 61/62-record class codes | [] | AMS fee, cotton fee, other revenue (conditions 657, 649, 665–667) |
| pga_data | object[] | PGA Message Set | [] | Agency programme data (FDA, APHIS, EPA, NHTSA, CPSC, TTB…) |

### 3.8 adcvd_case
ACE *Query: AD/CVD Case Information* chapter; Commerce case numbering as published in Federal Register notices.
| field | type | constraints | default | description |
|---|---|---|---|---|
| case_number | string | `A-###-###` (AD) or `C-###-###` (CVD) | — | Commerce case number (e.g. A-570-979, C-570-980) |
| case_type_qualifier | enum | `A`,`S`,`R` | `A` | `A` required when both ad valorem and specific rates are zero (condition 572) |
| country_code | string(2) | ISO 3166-1 | — | Subject country |
| commodity | string | — | — | Case scope description |
| ad_valorem_rate | number | ≥ 0 | 0 | Company/rate-segment ad valorem cash deposit rate |
| specific_rate | number | ≥ 0 | 0 | Specific rate |
| all_others_rate | number | ≥ 0 | 0 | All-others rate (e.g. 15.24% for C-570-980) |
| effective_from / effective_to | date | — | — | Rate effective period |
| suspension_active | boolean | — | false | Liquidation suspended while case pending |
| hts_numbers | string[] | — | [] | Tariff numbers in scope (condition 548 warns if the line HTS is not on the case) |

### 3.9 psc (post summary correction)
CBP *Post Summary Corrections* page + 19 CFR 159/142; July 6 2026 Federal Register notice on PSC ACH payment of increases.
| field | type | constraints | default | description |
|---|---|---|---|---|
| psc_id | string | — | — | Desk identifier |
| entry_number | string | FK entry | — | Subject entry |
| filed_at | datetime | — | — | Filing timestamp |
| changes | object[] | line-level deltas | [] | Corrected HTS, value, quantity, 54-record declarations |
| duty_increase_usd / duty_decrease_usd | number | — | 0 | Net change |
| status | enum | `draft`,`transmitted`,`accepted`,`rejected` | `draft` | PSC state |
| condition_codes | string[] | see exclusions B59/B60/B71 | [] | Reject reasons |
| filed_within_300_days | boolean | ≤ 300 days from entry date | true | First PSC window gate |
| payment_required | boolean | ACH payment of increase required | false | Per 2026 PSC ACH rules |

### 3.10 liquidation
19 CFR 159.1–159.12; 19 U.S.C. 1504.
| field | type | constraints | default | description |
|---|---|---|---|---|
| liquidation_id | string | — | — | Identifier |
| entry_number | string | FK entry | — | Entry |
| scheduled_liquidation_date | date | entry_date + 314 days | computed | CBP practice under 19 U.S.C. 1504(a) / ACE scheduled liquidation date |
| deemed_liquidation_date | date | entry_date + 1 year | computed | 19 CFR 159.11(a) |
| absolute_deemed_date | date | entry_date + 4 years | computed | 19 CFR 159.12(f) |
| extension_months / extension_reason | integer/string | total ≤ 36 months | 0/null | 19 CFR 159.12(a)(1), (e) |
| suspended | boolean | — | false | Statute/court order (159.12(a)(2)) |
| liquidated_duty_usd | number | — | null | Final duty |
| net_difference_usd | number | <$20 disregarded as "entered" | null | 19 CFR 159.6(a) |
| notice_posted_at | date | — | null | Notice posted on cbp.gov (159.9(c)) |
| outcome | enum | `pending`,`liquidated`,`deemed_liquidated`,`reliquidated` | `pending` | Result |

### 3.11 protest
19 U.S.C. 1514; 19 CFR Part 174.
| field | type | constraints | default | description |
|---|---|---|---|---|
| protest_id | string | — | — | Identifier (protests are filed electronically via the ACE Secure Data Portal) |
| entry_number | string | FK entry | — | Subject entry |
| liquidation_date | date | — | — | Liquidated or deemed-liquidated date |
| protest_due_date | date | liquidation_date + 180 days | computed | 180 days for entries made on or after Dec 18, 2004 (19 CFR 159.9(c)(2)) |
| grounds | enum | `classification`,`valuation`,`rate_of_duty`,`charges`,`other` | `classification` | Protest grounds |
| claimed_amount_usd | number | — | 0 | Refund sought |
| status | enum | `draft`,`filed`,`under_review`,`allowed`,`denied` | `draft` | Protest state |
| reliquidation_outcome | object | — | null | Allowed/denied result and reliquidated duty |

### 3.12 drawback_claim
19 CFR Part 190 (Modernized Drawback); 19 CFR 190.51 (complete claim timely transmittal within 5 years); refund payable at 99%.
| field | type | constraints | default | description |
|---|---|---|---|---|
| claim_id | string | — | — | Identifier |
| claim_type | enum | `manufacturing`,`unused_merchandise`,`rejected_merchandise` | `unused_merchandise` | 19 CFR 190 subparts |
| import_entry_number | string | designated import | — | Entry of the designated imported merchandise |
| import_date | date | — | — | Anchor of the 5-year window |
| export_date / destruction_date | date | — | — | Exportation or destruction evidence date |
| designated_duty_usd | number | — | 0 | Duties, taxes and fees being claimed |
| claim_due_date | date | import_date + 5 years | computed | 19 CFR 190.51 |
| refund_rate | number | 0.99 | 0.99 | Drawback payable on 99% of duties, taxes, fees |
| refund_amount_usd | number | — | 0 | Computed |
| status | enum | `draft`,`transmitted`,`accepted`,`liquidated` | `draft` | Claim state |

### 3.13 statement
Statement processing (19 CFR 24.25; CATAIR Daily Statement / Periodic Monthly Statement chapters).
| field | type | constraints | default | description |
|---|---|---|---|---|
| statement_number | string | — | — | Statement identifier |
| statement_type | enum | `daily`,`periodic_monthly` | `daily` | Daily vs PMS |
| statement_month | string | YYYY-MM | null | Statement month for PMS |
| preliminary_print_date | date | generated by the 11th calendar day of the following month | null | Preliminary PMS generation |
| due_date | date | 15th business day of the month following release | computed | PMS payment due date |
| total_estimated_duty / total_mpf / total_hmf / total_ad_cvd | number | — | 0 | Amount components |
| interest_usd | number | underpayment interest | 0 | Interest on late payment |
| status | enum | `open`,`paid`,`paid_late`,`dishonored` | `open` | Statement state |
| entry_numbers | string[] | — | [] | Entries on the statement |

### 3.14 csms_message
CBP Cargo Systems Messaging Service feed (<https://www.cbp.gov/trade/automated/cargo-systems-messaging-service>).
| field | type | constraints | default | description |
|---|---|---|---|---|
| csms_number | string | `NN-NNNNNN` (legacy) or long integer | — | Message identifier |
| title | string | — | — | Message title as published |
| published_at | date | — | — | Publication date |
| category | enum | `tariff_program`,`system`,`entry_summary`,`cargo_release`,`isf`,`drawback`,`pga` | `system` | Topic |
| body | string | — | — | Message text |
| affected_programs | string[] | Chapter 99 codes or chapters | [] | Programme impact |
| action_required | boolean | — | false | Whether filers must act |

### 3.15 deadline (derived inventory)
| field | type | constraints | default | description |
|---|---|---|---|---|
| deadline_id | string | — | — | Identifier |
| kind | enum | `isf_filing`,`entry_summary_filing`,`psc_window`,`scheduled_liquidation`,`deemed_liquidation`,`protest`,`drawback`,`statement_payment` | — | Obligation type |
| subject_type / subject_id | string | — | — | Shipment/entry/claim reference |
| due_date | date | — | — | Due date |
| status | enum | `upcoming`,`due_soon`,`met`,`missed`,`at_risk` | `upcoming` | Derived state |
| statutory_basis | string | — | — | e.g. `19 CFR 142.12(b)`, `19 CFR 190.51`, `19 CFR 149.2(b)` |
| exposure_usd | number | bond amount or $5,000 ISF violation | 0 | Penalty/liquidated-damages exposure |

# 4. Tools

Selected operations only. **Excluded as redundant/peripheral**: eBond Create/Update and the Automated Surety Interface downloads (surety-side, not broker-side), Batch & Block Control, In-Bond, Line Release, Foreign Trade Zone chapter, Duty Deferral (entry type 08), Reconciliation (entry type 09), DIS document imaging, Census Warning Query/Overrides, Query: Quota, Query: Manufacturer File, MID create, Global Business Identifier enrollment, PGA stand-alone PE/PX filing, Statement reroute, Temporary Importation Bond extension/closure, Currency Exchange Rates, Broker Download, Appendix I Hold Harmless, Manifest/in-bond query.

1. **get_desk_profile** — establish filing identity. Params: none. Returns 3-char filer_code, broker licence, permit ports, ACH payer unit, statement days, fiscal_year, and the active MPF/HMF fee table. Errors: none.
2. **get_reference_data** — discover valid codes before filing. Params: `table` enum (`entry_types`,`pga_agencies`,`condition_codes`,`chapter99_remedies`,`fees`,`countries`,`uom`,`modes_of_transport`,`ports`), `filter` string (optional). Returns the shipped table. Errors: `unknown_table`.
3. **search_hts** — find a classification candidate. Params: `query` (string, required), `offset`(int, 0), `limit`(int, 20, ≤ 500). Mirrors USITC `GET /reststop/api/details/sectionJSON`. Returns HTS detail list. Errors: `invalid_query`.
4. **get_hts_number** — verify a classification and its rates/units before asserting duty. Params: `hts_number` (string, 4/6/8/10-digit). Mirrors USITC `GET /reststop/api/details/htsnoJSON/{htsno}`. Returns htsno, description, general, special, other, units. Errors: `invalid_hts_number_format`, `hts_not_found`.
5. **list_importers** — locate an existing 5106 record. Params: `name_contains`(string), `importer_number`(string), `limit`(int, 25). Returns importer summaries. Errors: none.
6. **get_importer** — verify IOR identity, bond and sanction status (ACE condition 337 / 107). Params: `importer_number` (required). Returns full importer incl. `sanctioned`, active bond, unliquidated entry count. Errors: `importer_not_found`.
7. **create_importer** — onboard an importer of record (5106 create/update). Params: importer fields from §3.2 (importer_name, importer_number, address block, importer_type, contact). Returns created record. Errors: `importer_number_invalid`, `importer_exists`, 5106 error-dictionary codes.
8. **set_importer_bond** — attach/verify a bond; enforce bond sufficiency before filing. Params: `importer_number`, `bond_type_code`, `bond_amount_usd`, `surety_code`, `effective_date`, `expiration_date`, `riders`. Returns bond. Errors: `surety_revoked`(143), `surety_cancelled`(142), `bond_amount_below_minimum` (min $50,000 continuous per 19 CFR 113.13), `continuous_bond_required_for_pms`(208).
9. **list_shipments** — discover shipments needing an ISF/entry. Params: `bill_of_lading`, `arrival_from`, `arrival_to`, `isf_status`, `limit`. Returns shipment summaries with computed ISF deadline and lading/arrival dates.
10. **get_shipment** — verify cargo facts before filing. Params: `shipment_id` (required). Returns full shipment plus 24-hour ISF countdown, linked entry number and ISF number. Errors: `shipment_not_found`.
11. **create_shipment** — register arriving cargo. Params: bill_of_lading (required), carrier_scac, vessel_name, voyage_number, port_of_unlading, foreign_port_of_lading, lading_date, arrival_date, mode_of_transportation, container_count. Returns shipment with computed isf_deadline. Errors: `invalid_port_of_unlading`, `lading_date_after_arrival_date`, `duplicate_bill_of_lading`.
12. **file_isf** — file ISF 10+2 before lading (core state advance). Params: `shipment_id` (required), filing_type (`ISF-10`|`ISF-5`), and the 149.3 data elements (seller, buyer, importer_of_record_number, consignee_number, manufacturer_supplier, ship_to_party, country_of_origin, commodity_htsus_number, container_stuffing_location, consolidator_stuffer; for ISF-5: booking_party, foreign_port_of_unlading, place_of_delivery). Behavior: rejects if `now > filing_deadline` (marks late, sets $5,000 exposure) and if shipment is bulk cargo (19 CFR 149.4(a) exemption). Returns isf_number, status, filing_deadline, condition_codes, exposure_usd. Errors: `isf_deadline_missed`, `bulk_cargo_exempt`, `bond_required`(149.5(b)), `invalid_htsus_level` (6–10 digits required), Appendix S ISF errors.
13. **update_isf** — update the filing when data changes before arrival (19 CFR 149.2(d)) or record the flexible best-available response. Params: `isf_number`, `changes`(object), `reason`(string). Returns updated filing + condition_codes. Errors: `isf_not_found`, `isf_accepted_after_arrival`.
14. **get_isf** — verify ISF status (including the ISF status notification). Params: `isf_number` or `bill_of_lading`. Returns status, condition_codes, deadline compliance. Errors: `isf_not_found`.
15. **search_adcvd_cases** — determine whether a line is subject to AD/CVD before filing type 03/07/34/38. Params: `hts_number`, `country_of_origin`, `case_number`, `company`. Returns matching cases with rates, suspension status, case_type_qualifier. Errors: `case_not_found`.
16. **create_entry** — open a draft entry/entry summary (7501 header). Params: entry_type_code (required), port_of_entry (required), entry_date, date_of_importation, shipment_id/bill_of_lading, bond_id, ftz_identifier, firms_code, immediate_delivery, deferred_tax_indicator, preliminary_statement_print_date. Returns entry_number (`XXX-NNNNNNN-N`), status `draft`, computed entry_summary_deadline (entry_date + 10 working days). Errors: `invalid_entry_type_code`, `ftz_identifier_not_allowed_for_entry_type`(136), `ftz_identifier_missing`(288), `firms_code_required`(173), `immediate_delivery_not_allowed_for_entry_type`(340), `deferred_tax_not_allowed_for_informal`(135), `entry_summary_required_at_time_of_entry`(142.13).
17. **set_entry_lines** — set/annotate the 7501 lines and compute duty, fees and remedies. Params: `entry_number` (required), `lines` array of the §3.7 fields, plus optional `ad_cvd_cases` and `pga_data`. Behavior: computes ad valorem duty on even-dollar value (19 CFR 159.3(a)), specific duty rounding (159.3(b)), MPF 0.3464% clamped to $33.58–$651.50 per formal entry, HMF 0.125% for ocean, AMS/cotton/other revenue fees, and requires a Chapter 99 remedy HTS **or** an exclusion declaration for 232/301/IEEPA articles. Returns entry totals + per-line computed duty + condition_codes. Errors: `hts_not_found`, `hts_not_allowed_for_entry_type`(604), `remedy_hts_or_exclusion_missing`(771), `remedy_and_exclusion_conflict`(772), `product_exclusion_id_unknown`(776), `product_exclusion_ior_mismatch`(780), `estimated_duty_mismatch`(624, >$2.99), `fee_required_for_article`(657), `other_revenue_mismatch`(669), `sold_to_party_missing`(577), `duplicate_additional_declaration_type`(783).
18. **validate_entry** — dry-run ACE validation and return every condition code without filing (verification before commit). Params: `entry_number` (required), `scope` (`all`|`fatal_only`|`informational`). Returns condition list with severity (fatal vs informational). Errors: `entry_not_found`.
19. **file_entry_summary** — transmit the AE transaction and advance the entry to `filed`/`accepted`. Params: `entry_number` (required), `submit_immediately`(bool, true). Behavior: blocks submission when a fatal condition exists; flags late filing past the 10-working-day deadline and raises the liquidated-damages claim (19 CFR 142.15 — entire bond amount for a single-entry bond). Returns status, accepted_at, condition_codes, statement eligibility. Errors: `entry_summary_deadline_missed`, `fatal_condition_present`, `bond_insufficient`, `cargo_release_cert_not_authorized`(149), `entry_number_not_active`(B70).
20. **list_entries** — work queue / discovery. Params: `status`, `importer_number`, `port_of_entry`, `entry_date_from`, `entry_date_to`, `unliquidated_only`(bool), `limit`. Returns entry summaries incl. scheduled liquidation date and open deadlines.
21. **get_entry** — full entry state including lines, totals, condition history, PSC history, statement and liquidation linkage. Params: `entry_number` (required). Errors: `entry_not_found`.
22. **file_psc** — correct a filed summary before liquidation. Params: `entry_number` (required), `changes` (line deltas), `ach_payment_authorized`(bool, true). Behavior: enforces PSC window — no later than the earlier of 300 days from entry date or 15 days before the scheduled liquidation date; refuses if the summary is under CBP review, suspended, or has non-standard duty (marking duty). Returns psc_id, duty delta, payment requirement, condition_codes. Errors: `psc_window_expired` (300-day), `psc_inside_15_day_liquidation_block`, `psc_not_allowed_under_cbp_review`(B59), `psc_not_allowed_suspended`(B60), `psc_not_allowed_additional_duty`(B71), `psc_not_allowed_tib_closed`(B69).
23. **get_liquidation** — verify the liquidation outcome and the protest clock. Params: `entry_number` (required). Returns scheduled/deemed/absolute dates, extension months, suspension, liquidated duty, net difference (`disregarded_under_20` flag per 159.6(a)), notice posted date, outcome, protest_due_date, revenue_impact. Errors: `entry_not_found`, `entry_not_yet_liquidated`.
24. **file_protest** — protest a liquidation decision within 180 days. Params: `entry_number` (required), `grounds`, `claimed_amount_usd`, `statement_of_facts`, `legal_arguments`. Returns protest_id, protest_due_date, status. Errors: `protest_window_expired`, `entry_not_liquidated`, `duplicate_protest_on_grounds`, `protest_not_filed_electronically`.
25. **list_protests** — appeal inventory. Params: `entry_number`, `status`, `due_within_days`, `limit`. Returns protests with status and deadlines.
26. **submit_drawback_claim** — recover duty on designated imports. Params: `claim_type` (required), `import_entry_number` (required), `import_date`, `export_date`/`destruction_date`, `designated_duty_usd`. Behavior: enforces the 5-year filing window from the designated import date and computes the 99% refund; requires electronic filing. Returns claim_id, refund_amount_usd, claim_due_date. Errors: `drawback_window_expired`, `import_entry_not_found`, `claim_not_transmitted_electronically`.
27. **list_statements** — payment obligations. Params: `statement_type`, `statement_month`, `status`, `due_before`, `limit`. Returns statements with due dates (PMS: 15th business day of the following month) and unpaid amounts.
28. **record_duty_payment** — settle duties by ACH debit and advance the statement to `paid`. Params: `statement_number` (required), `payment_amount_usd`, `ach_debit_authorized`(bool, true), `paid_at`. Behavior: applies payment to the statement, computes interest on late payment, rejects ACH payment where a continuous bond is not on file (condition 208) or the IOR is sanctioned (condition 337). Returns statement status, remaining balance, interest_usd. Errors: `statement_not_found`, `statement_already_paid`, `ach_not_authorized`, `continuous_bond_required`(208), `pms_not_allowed_ior_sanctioned`(337).
29. **list_csms_messages** — inbound CBP guidance that can change programs mid-stream. Params: `published_from`, `published_to`, `category`, `affected_hts_prefix`, `limit`. Returns messages with `action_required`. Errors: none.
30. **list_deadlines** — the derived dated obligation inventory across all entities. Params: `kind`, `due_from`, `due_to`, `status`, `subject_id`, `limit`. Returns deadlines with statutory_basis and exposure_usd.
31. **check_compliance** — desk-level rule sweep. Params: `as_of_date` (default: today). Behavior: recomputes each entry's liquidation/protest/PSC clocks, ISF deadlines, statement due dates and drawback windows; verifies bond sufficiency, ISF presence for vessel shipments, remedy-HTS/exclusion pairing, AD/CVD case presence for types 03/07/34/38 (706), and remedy evidence; reports obligations `missed`/`at_risk` with the governing citation. Returns compliance report. Errors: none.

# 5. State & Rules

**Entity lifecycles.**
- *Importer*: `active` → `inactive` (5106 update); a CBP sanction flag blocks periodic monthly statements (ACE condition 337) while daily/single-pay remains available. No 5106 deletion while unliquidated entries exist (19 CFR 24.5).
- *Bond*: `on_file` → `cancelled`/`revoked` (conditions 142/143); expired or revoked surety blocks new entry filing and PMS.
- *Shipment → ISF*: `draft` → `transmitted` → `accepted` | `rejected`; accepted filings may be `updated` (19 CFR 149.2(d)) or `withdrawn` (149.2(e)).
- *Entry summary*: `draft` → `filed` → `accepted` → (`under_cbp_review` | `suspended`) → `psc_filed` → `liquidated` | `deemed_liquidated`. A rejected filing returns to `draft` for correction; corrections after acceptance must go through a PSC, never a re-file.
- *PSC*: `draft` → `transmitted` → `accepted` | `rejected`.
- *Liquidation*: `pending` → `liquidated` | `deemed_liquidated`, with `reliquidated` after an allowed protest.
- *Protest*: `draft` → `filed` → `under_review` → `allowed` | `denied`.
- *Drawback claim*: `draft` → `transmitted` → `accepted` → `liquidated`.
- *Statement*: `open` → `paid` | `paid_late` | `dishonored`.

**Temporal rules the implementation must enforce (all computed, never stored by the caller).**
1. **ISF**: seller, buyer, IOR number, consignee, manufacturer/supplier, ship-to party, country of origin and commodity HTSUS number no later than **24 hours before lading**; container stuffing location and consolidator as early as possible and no later than **24 hours before arrival** (19 CFR 149.2(b)(1)–(3)); ISF-5 elements prior to lading (149.2(b)(4)–(5)). Bulk cargo is exempt from filing (149.4(a)); non-containerized break bulk may file 24 hours before arrival (149.4(b)). Missed → exposure $5,000 per violation.
2. **Entry summary filing**: within **10 working days after the time of entry** unless filed at the time of entry (19 CFR 142.12(a)–(b)); failure → immediate demand for liquidated damages in the entire single-entry bond amount, or the equivalent amount charged against a continuous bond (142.15). Repeat failures force entry-summary-at-time-of-entry (142.13).
3. **PSC window**: no later than the **earlier of 300 days from the date of entry or 15 days before the scheduled liquidation date**; ACE auto-rejects outside the window. PSC is barred when the summary is under CBP review, suspended, TIB-closed, or carries non-standard duty (conditions B59, B60, B69, B71). Increases in duty must be paid by ACH with the PSC.
4. **Liquidation**: scheduled liquidation at **entry date + 314 days** (19 U.S.C. 1504(a)/ACE practice); if not liquidated within **1 year** the entry is **deemed liquidated** at the rate, value, quantity and duty asserted by the importer (19 CFR 159.11(a)); extension of up to 1 year per extension, **3 years total** (159.12(e)); an entry not liquidated within **4 years** is deemed liquidated (159.12(f)); AD/CVD liquidation is suspended while the case is pending; notices are posted on cbp.gov and stay posted ≥ 15 months (159.9(c)); a net difference under **$20** is disregarded and endorsed "as entered" (159.6(a)).
5. **Protest**: within **180 days** from liquidation (entries made on or after Dec 18, 2004) (19 CFR 159.9(c)(2)); filed electronically via the ACE Secure Data Portal (CBP *ACE Transaction Details*).
6. **Statement payment**: periodic monthly statement deposits are due on the **15th business day of the month following the month of release**; the preliminary PMS is generated by the **11th calendar day** of the following month (19 CFR 24.25; Sept 5 2019 Federal Register notice). Daily statements follow the ACH debit profile; dishonoured payments become bills due within 15 days (19 CFR 24.25 sequence).
7. **Drawback**: a complete claim is timely only if successfully transmitted **not later than 5 years** after the importation date of the designated merchandise (19 CFR 190.51); refund = **99%** of duties, taxes and fees. Claim must be filed electronically (19 CFR Part 190).
8. **Rate-change discipline**: duty is computed at the rate in force on the date of entry; consolidated multi-entry summaries are only permitted when all entries fall on the same side of a rate change, within a 1-week span and filed within 10 working days of the first entry (19 CFR 142.17).

**Cross-entity rules.**
- An entry cannot be filed without a bond on file for the importer (19 CFR 142.19); PMS additionally requires a **continuous** bond (ACE condition 208).
- Entry types **03, 07, 34, 38** (and conditionally 06/21/22/23) require at least one AD/CVD case on the entry and an AD/CVD duty total (conditions 706, 735, 466, 499); a non-reimbursement statement is permitted only on AD/CVD entry types (463, 452).
- Articles subject to Section 232/301/IEEPA remedies require either the Chapter 99 remedy HTS **or** an exclusion indication, never both (conditions 771, 772, 775, 778).
- Warehouse withdrawal types 31–38 require estimated entry date and a warehouse reference (conditions 124, 321); the date of importation is required for types 21/23 (127).
- Per-line estimated duty must agree with computed duty within **$2.99** (condition 624); other revenue within **$3.00** (669/698).
- Licences/visas are not allowed on types 06/21/22 for aluminium/steel articles (818); eCert licence limits and HTS/UOM matches are validated (L13–L18).
- Immediate delivery cannot be combined with warehouse entry types 21/22, nor with a Cargo Release Certification request (conditions 339, 340).
- MPF applies per formal entry only, clamped to the fiscal-year band; informal entries pay the per-shipment informal fee instead. Fiscal-year bands switch on 1 October — entries dated before a switch must use the prior band.

# 6. Reference Data

**Entry type codes** — verbatim from CBP *ACE Transaction Details* (<https://www.cbp.gov/trade/automated/ace-transaction-details>):
`01` Consumption · `02` Consumption Quota/Visa · `03` Consumption – Antidumping/Countervailing Duty · `04` Appraisement (paper only) · `05` Vessel – Repair (paper only) · `06` Consumption – Foreign Trade Zone · `07` Consumption AD/CVD and Quota/Visa Combination · `08` Duty Deferral · `09` Reconciliation Summary · `11` Informal · `12` Informal Quota/Visa (other than textiles) · `21` Warehouse · `22` Re Warehouse · `23` Temporary Importation Bond · `24` Trade Fair (paper only) · `25` Permanent Exhibition (paper only) · `31` Warehouse Withdrawal Consumption · `32` Warehouse Withdrawal Quota · `33` Aircraft and Vessel Supply – Immediate Exportation (paper only) · `34` Warehouse Withdrawal – AD/CVD · `38` Warehouse Withdrawal AD/CVD and Quota/Visa Combination · `47` Drawback (Appendix B update) · `51` Defense Contract Administration Service Region · `52` Government – Dutiable.

**ACE condition codes (Error Dictionary)** — verbatim narrative text (<https://www.cbp.gov/document/guidance/ace-catair-error-dictionary>; HTML mirror <https://www.rbsystems.com/support/acecaterror.html>):
| code | severity | narrative |
|---|---|---|
| 127 | fatal | IMPORT DATE MISSING (required for types 21/23 and NAFTA reconciliation claims) |
| 136 | fatal | FTZ Identifier Not Allowed for Ent Type |
| 142 | fatal | Surety Cancelled |
| 143 | fatal | Surety Revoked |
| 173 | fatal | FIRMS Required for Entry Type (06, 21, 22, 31–38) |
| 208 | fatal | Periodic statement requires continuous bond |
| 313/314 | fatal | PMS DAY NOT FOUND IN BROKER / IMPORTER PROFILE |
| 337 | fatal | PMS NOT ALLOWED – IOR ON SANCTION |
| 338/339/340 | fatal | Immediate-delivery / consolidated summary conflicts |
| 465 | informational | Article May Be Subject to AD/CVD |
| 572 | fatal | Zero-Rate Case; Qual Must Be A |
| 604 | fatal | HTS Not Allowed for Entry Type |
| 624 | fatal | EST DUTY/CALC'D DUTY MISMATCH – LINE (tolerance $2.99) |
| 657 | fatal | Fee Required for Article |
| 669/698 | fatal | Est Other Revenue / Calculated mismatch (tolerance $3.00) |
| 706 | fatal | At Least One Line Requires AD/CVD Case |
| 711 | fatal | Trff Adjstmnt HTS or Exclsn Missing |
| 771 | fatal | TRFF ADJSTMNT HTS OR EXCLSN MISSING |
| 772 | fatal | TRFF ADJSTMNT EXCPTN/EXCLSN CONFLICT |
| 776 | fatal | PRDCT EXCLSN ID UNKNOWN |
| 780 | fatal | PRDCT EXCLSN IOR MISMATCH |
| B59 | fatal | PSC Not Allowed – Under CBP Review |
| B60 | fatal | PSC NOT ALLOWED – SUSPENDED |
| B71 | fatal | PSC NOT ALLOWED – ADDITIONAL DUTY FOUND |
| B78 | fatal | District/Port of Entry Inactive |

**Chapter 99 remedy programs** (HTSUS Chapter 99; USITC HTS search and published guidance):
`9903.01.xx` IEEPA tariffs · `9903.74–9903.85` Section 232 steel and aluminium measures (e.g. `9903.80.01`, `9903.80.02`, `9903.85.xx`) · `9903.88.03` Section 301 List 1 articles · `9903.88.xx` Section 301 tranches · `9903.91.xx` post-Sept-2024 Section 301 codes · `9903.45.29` Section 201 bi-facial solar exclusion.

**User fees (fiscal-year table; CBP *User Fee Table*)**:
| fiscal_year | mpf_rate | mpf_min_usd | mpf_max_usd | mpf_manual_surcharge_usd | hmf_rate |
|---|---|---|---|---|---|
| 2026 (from 2025-10-01) | 0.3464 | 33.58 | 651.50 | 4.03 | 0.00125 |
| 2025 | 0.3464 | 32.71 | 634.62 | 4.03 | 0.00125 |
| informal entry (per shipment) | — | 2.69 / 8.06 / 12.09 | — | — | — |

**PGA agency codes** — verbatim from the CATAIR *PGA Message Set* implementation-guideline list: AMS (Agricultural Marketing Service), APHIS (incl. Lacey Act declarations), ATF, CPSC, DDTC, DEA, EPA, FWS, FDA, NHTSA, NMFS, OMC (Office of Marine Conservation), TTB, FSIS.

**AD/CVD cases** (seed; refresh via `search_adcvd_cases` / Commerce notices):
| case_number | country | commodity | all_others_rate | source |
|---|---|---|---|---|
| A-570-979 | CN | Crystalline silicon photovoltaic cells | — | FR 2022-26671 |
| C-570-980 | CN | Crystalline silicon photovoltaic cells | 15.24% | FR 2022-26671 |
| A-570-979 / C-570-980 | KH/MY/TH/VN (third-country) | Solar cells — circumvention segments | per segment | FR 2022-26671 |
*(The AD/CVD table should be seeded from CBP's ACE AD/CVD case database and Commerce Federal Register notices; the environment must carry `case-570-979`-style identity plus cash-deposit rates and suspension flags.)*

**Exporting countries** (ISO 3166-1 alpha-2, 18 most relevant to the desk's lanes): `CN`,`VN`,`MX`,`CA`,`DE`,`JP`,`KR`,`TW`,`IN`,`TH`,`MY`,`KH`,`ID`,`IT`,`FR`,`GB`,`BR`,`TR`.

**Unit-of-measure codes** (HTS `units` field): `kg`, `t`, `g`, `No.`, `doz`, `prs`, `m`, `m2`, `m3`, `L`, `carat`, `ctn`, `MWh`, `Btu`.

**Modes of transportation** (CATAIR 10-record pos 36-37; required for entry types 01, 02, 03, 07, 21, 23, 51, 52 — condition 164): vessel, rail, truck, air, mail, passenger hand-carried, pipeline, other (ship as the CATAIR MOT code table in `get_reference_data`).

**Ports of entry** (CBP Schedule D; ship as the schedule subset the desk files at — e.g. 1001 New York, 4601 Newark, 1101 Philadelphia, 1303 Baltimore, 1401 Norfolk, 1601 Charleston, 1704 Savannah, 1803 Jacksonville, 2002 New Orleans, 2301 Laredo, 2704 Los Angeles, 2709 Long Beach, 2809 San Francisco, 3001 Seattle, 3901 Chicago, 5201 Miami, 5301 Houston).

# 7. Response Examples

### 7.1 HTS classification lookup — `search_hts` (mirrors USITC REST API)
Documented endpoint/response shape: `GET https://hts.usitc.gov/reststop/api/details/sectionJSON?query=aluminum&offset=0&limit=20` (<https://dev.to/rmccharles/how-to-get-us-and-canadian-tariff-data-via-api-the-complete-developer-guide-1o71>, USITC HTS export/search at <https://hts.usitc.gov/export>):
```json
{
  "HTSDetails": [
    {
      "htsno": "0101.30.00.00",
      "description": "Asses",
      "general": "6.8%",
      "special": "Free (A+,AU,BH,CL,CO,D,E,IL,JO,KR,MA,MX,OM,P,PA,PE,SG)"
    }
  ]
}
```
`get_hts_number` returns the single-number detail shape from `GET /reststop/api/details/htsnoJSON/{htsno}`, whose documented fields are `htsno`, `description`, `general`, `special` (plus `other`, the Column 2 rate, and `units`).

### 7.2 Entry-summary rejection — fatal condition (ACE Error Dictionary response contract)
```json
{
  "entry_number": "ABC1234567-8",
  "status": "rejected",
  "condition_codes": [
    {
      "condition_code": "624",
      "severity": "fatal",
      "narrative_text": "EST DUTY/CALC'D DUTY MISMATCH - LINE",
      "explanation": "The duty calculated for the entry summary line item does not match the estimated duty as reported on the line. Each line on the entry summary should reflect the exact duty amount due based on the duty rate applicable to the tariff number. However, CBP systems allow a difference per entry summary line of up to $2.99 between the calculated duty and the amount reported by the filer.",
      "line_number": 2
    },
    {
      "condition_code": "771",
      "severity": "fatal",
      "narrative_text": "TRFF ADJSTMNT HTS OR EXCLSN MISSING",
      "explanation": "The article, found to be subject to a remedy or other measure (e.g., a Section 232 or Section 301 measure), is missing either the required remedy HTS (50-Record) or an indication of an 'exclusion' (e.g., a 54-Record Product Exclusion Identifier).",
      "line_number": 2
    },
    {
      "condition_code": "465",
      "severity": "informational",
      "narrative_text": "Article May Be Subject to AD/CVD",
      "explanation": "ACE will scan the transmitted tariff numbers and country of origin to determine if there is an active, valid AD or CVD case for those tariff number/c/o combinations. If so, and there is no 53 record included in the AE, this message will result."
    }
  ]
}
```
(All `narrative_text`/`explanation` values above are verbatim from CBP's ACE CATAIR Error Dictionary as published.)

### 7.3 Entry summary accepted (environment contract; header field names follow CATAIR AE 10/11 records)
```json
{
  "entry_number": "ABC1234567-8",
  "entry_type_code": "01",
  "port_of_entry": "2704",
  "entry_date": "2026-03-02",
  "date_of_importation": "2026-02-24",
  "status": "accepted",
  "accepted_at": "2026-03-04T14:22:07Z",
  "entry_summary_deadline": "2026-03-16",
  "filed_within_deadline": true,
  "bond": { "bond_id": "CB-884213", "bond_type_code": "8", "bond_amount_usd": 75000.00 },
  "totals": {
    "entered_value_usd": 182450.00,
    "duty_usd": 15241.30,
    "merchandise_processing_fee_usd": 631.99,
    "harbor_maintenance_fee_usd": 228.06,
    "ad_cvd_deposit_usd": 0.00,
    "other_revenue_usd": 0.00,
    "net_amount_due_usd": 16101.35
  },
  "lines": [
    {
      "line_number": 1,
      "hts_number": "8541.43.0010",
      "hts_remedy_number": null,
      "country_of_origin": "CN",
      "entered_value_usd": 182450.00,
      "duty_rate_type": "ad_valorem",
      "duty_rate": 0.0835,
      "computed_duty_usd": 15241.30,
      "ad_cvd_case_number": null
    }
  ],
  "scheduled_liquidation_date": "2027-01-10",
  "deemed_liquidation_date": "2027-03-02",
  "statement": { "statement_type": "periodic_monthly", "statement_month": "2026-03" }
}
```

### 7.4 ISF filing accepted / late (environment contract; element names verbatim from 19 CFR 149.3)
```json
{
  "isf_number": "ISF-ABC-0000471",
  "filing_type": "ISF-10",
  "bill_of_lading": "MAEU229847713",
  "status": "accepted",
  "filing_deadline": "2026-02-21T23:59:59Z",
  "filed_at": "2026-02-20T09:14:00Z",
  "timely": true,
  "condition_codes": [
    { "condition_code": "S07", "severity": "informational", "narrative_text": "ISF transaction accepted with warning" }
  ],
  "exposure_usd": 0
}
```
Late variant: `"status": "accepted_late"`, `"timely": false`, `"exposure_usd": 5000` with the standing CBP position that "CBP may issue liquidated damages of $5,000 per violation for the submission of an inaccurate, incomplete, or untimely filing" (<https://www.help.cbp.gov/s/article/Article-1868>; 19 CFR 149 bond conditions).

### 7.5 PSC rejection — liquidation-window gate
```json
{
  "entry_number": "ABC1234567-8",
  "status": "rejected",
  "condition_codes": [
    {
      "condition_code": "B60",
      "severity": "fatal",
      "narrative_text": "PSC NOT ALLOWED – SUSPENDED",
      "explanation": "If an ACE conventional summary has been suspended (other than for AD/CVD reasons 43, 44, 45) a PSC cannot be filed for that entry."
    }
  ],
  "psc_window": {
    "filed_at": "2026-11-05T18:40:00Z",
    "entry_date": "2026-03-02",
    "three_hundred_day_limit": "2026-12-27",
    "scheduled_liquidation_date": "2027-01-10",
    "fifteen_day_liquidation_block_start": "2026-12-26",
    "latest_permitted_filing": "2026-12-26",
    "within_window": true
  }
}
```

### 7.6 Liquidation record + protest clock — `get_liquidation`
```json
{
  "entry_number": "ABC1234567-8",
  "scheduled_liquidation_date": "2027-01-10",
  "deemed_liquidation_date": "2027-03-02",
  "absolute_deemed_date": "2030-03-02",
  "extension_months": 0,
  "suspended": false,
  "outcome": "liquidated",
  "liquidation_date": "2026-12-18",
  "notice_posted_at": "2026-12-20",
  "liquidated_duty_usd": 15195.14,
  "estimated_duty_deposited_usd": 15241.30,
  "net_difference_usd": -46.16,
  "disregarded_under_20": false,
  "protest_due_date": "2027-06-16",
  "citations": ["19 CFR 159.11(a)", "19 CFR 159.12(f)", "19 CFR 159.6(a)", "19 CFR 159.9(c)(2)"]
}
```
When the net difference is under $20 the record returns `"net_difference_usd": 11.40`, `"disregarded_under_20": true`, `"endorsement": "as entered"` (19 CFR 159.6(a)).

### 7.7 Drawback claim acceptance
```json
{
  "claim_id": "DBK-2026-000918",
  "claim_type": "unused_merchandise",
  "import_entry_number": "ABC1234567-8",
  "import_date": "2026-03-02",
  "export_date": "2026-06-14",
  "designated_duty_usd": 15195.14,
  "refund_rate": 0.99,
  "refund_amount_usd": 15043.19,
  "claim_due_date": "2031-03-02",
  "status": "accepted",
  "citations": ["19 CFR Part 190", "19 CFR 190.51"]
}
```

### 7.8 CSMS guidance message — `list_csms_messages`
```json
{
  "csms_number": "69813688",
  "title": "Update to Ocean CAMIR Export Manifest – Input to Customs and Border Protection Implementation Guide (IG)",
  "published_at": "2026-02-11",
  "category": "system",
  "affected_programs": [],
  "action_required": false,
  "body": "CBP has published an updated Ocean CAMIR Export Manifest Implementation Guide. Filers should review the revised record layouts before the next certification cycle."
}
```
(Title verbatim from the CBP Cargo Systems Messaging Service homepage, <https://www.cbp.gov/trade/automated/cargo-systems-messaging-service>.)

### 7.9 Deadline inventory — `list_deadlines`
```json
{
  "as_of_date": "2026-03-05",
  "deadlines": [
    {
      "kind": "entry_summary_filing",
      "subject_id": "ABC1234567-8",
      "due_date": "2026-03-16",
      "status": "due_soon",
      "statutory_basis": "19 CFR 142.12(b)",
      "exposure_usd": 75000.00
    },
    {
      "kind": "statement_payment",
      "subject_id": "STMT-PMS-2026-03",
      "due_date": "2026-04-22",
      "status": "upcoming",
      "statutory_basis": "19 CFR 24.25",
      "exposure_usd": 16101.35
    },
    {
      "kind": "isf_filing",
      "subject_id": "MAEU229847713",
      "due_date": "2026-02-21",
      "status": "met",
      "statutory_basis": "19 CFR 149.2(b)(1)",
      "exposure_usd": 5000.00
    },
    {
      "kind": "psc_window",
      "subject_id": "ABC1234567-8",
      "due_date": "2026-12-26",
      "status": "upcoming",
      "statutory_basis": "CBP PSC filing window (300 days / 15 days before scheduled liquidation)",
      "exposure_usd": 0
    }
  ]
}
```

### 7.10 Compliance sweep — `check_compliance`
```json
{
  "as_of_date": "2026-03-05",
  "violations": [
    {
      "code": "ISF_MISSING",
      "subject_id": "MAEU229847713",
      "message": "Vessel shipment lacks an accepted ISF-10 and the 24-hour pre-lading deadline has passed.",
      "citations": ["19 CFR 149.2(b)", "19 CFR 149.3(a)"],
      "remedy": "file_isf",
      "exposure_usd": 5000.00
    },
    {
      "code": "AD_CVD_CASE_REQUIRED",
      "subject_id": "ABC1234567-8",
      "message": "Entry type 03 has lines with no AD/CVD case reported.",
      "citations": ["ACE Error Dictionary condition 706"],
      "remedy": "set_entry_lines",
      "exposure_usd": 0
    }
  ],
  "ok": ["bond_sufficiency", "liquidation_clocks", "drawback_windows"],
  "totals": { "open_deadlines": 6, "at_risk": 1, "missed": 0, "exposure_usd": 5000.00 }
}
```

**Sources.** CBP ACE/ABI CATAIR chapter and appendix index — <https://www.cbp.gov/trade/automated/catair>; ACE Transaction Details (entry types) — <https://www.cbp.gov/trade/automated/ace-transaction-details>; ACE CATAIR Error Dictionary — <https://www.cbp.gov/document/guidance/ace-catair-error-dictionary> (mirrored HTML: <https://www.rbsystems.com/support/acecaterror.html>); Post Summary Corrections — <https://www.cbp.gov/trade/programs-administration/entry-summary/post-summary-correction>; User Fee Table — <https://www.cbp.gov/trade/basic-import-export/user-fee-table>; ISF FAQ — <https://www.help.cbp.gov/s/article/Article-1868>; CSMS — <https://www.cbp.gov/trade/automated/cargo-systems-messaging-service>; 19 CFR 24.5, 24.25, 113.13, 142.3a, 142.11–142.19, 149.1–149.6, 159.1–159.12, 190.51 (eCFR, Title 19, current as of 2026); USITC HTS REST API — <https://hts.usitc.gov/reststop/api/details/sectionJSON> and `/htsnoJSON/{htsno}`.