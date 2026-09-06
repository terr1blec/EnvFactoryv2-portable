# 1. Direction

**TravisCountyFireCommRetrofit** — a single environment reproducing the full lifecycle of sourcing, evaluating, ordering, bench-testing, and pilot-pitching a UL 864-listed cellular fire alarm communicator (Honeywell HWF2V-COM, Telguard TG-7FS-V, Napco StarLink Fire MAX2) for retrofitting legacy Travis County fire panels. It fills the gap of a **technical procurement + bench-test + government pilot-approval** environment (no existing environment covers safety-system hardware evaluation, distributor purchase orders, or AHJ-backed pilot approval).

# 2. Overview

The environment composites four real-world surfaces into one county workflow:
1. **Sourcing & evaluation** — vendor spec sheets (UL/NFPA certifications, LTE-M coverage notes), per-unit distributor quotes, and a comparison shortlist that recommends a unit.
2. **Distributor sample order** — quote acceptance, purchase order, and a FireAlarm.com order for one Telguard TG-7FS-V sample with Telguard dealer registration (portal.telguard.com), a monitoring-test account at a UL-listed central station, and UPS shipment tracking to Austin, TX 78701 [FireAlarm.com TG7FS-V SKU 72690; Telguard TG-7FS Install & Operating Guide P/N 56053501 Rev A; Telguard TG-7 Dual Path Install Guide P/N 56052601 Rev B].
3. **Workshop bench test** — against a retired Fire-Lite MS-10UD conventional FACP (built-in DACT, RJ31X, UL 864 9th ed.) [Fire-Lite MS-5UD/MS-10UD Series Manual P/N 52626]: wiring the panel's DACT phone jack into the communicator's black RJ-45 jack (≤20 ft, mechanically protected), powering, measuring RSSI in LED mode, activating via the TCC (first alarm signal confirms registration and is **not** sent to the central station), then triggering alarm/trouble/supervisory events and verifying they appear in the cloud monitoring portal with Contact ID codes [Telguard manual §Step 3–4, App.2; fss-slc.com Contact ID Event Definition Codes].
4. **County leadership pilot approval** — a pilot plan document carrying bench-test evidence, review by Travis County Facilities Management and the Travis County Fire Marshal's Office (AHJ, 700 Lavaca St Suite 1101), executive sign-off, and scheduling the pilot install at the Travis County Administration Building, 1010 Lavaca St, Austin, TX 78701 [traviscountytx.gov/fire-marshal; traviscountytx.gov/facilities; MapQuest Travis County Facilities Management 1010 Lavaca St Ste 400].

The shared identity chain: only an accepted quote can become a PO; only a delivered TG-7FS-V can be unboxed and bench-tested; only a TCC-registered unit can be activated; only an activated unit can deliver events to the monitoring portal; and only a pilot plan with verified bench-test evidence can be approved and scheduled for install.

# 3. Entities

### CountySite
Purpose: the county locations involved (the pilot install target and the workshop).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| site_id | string | unique, e.g. `site_tcad` | Key. |
| name | string | required | e.g. "Travis County Administration Building". |
| street | string | required | `1010 Lavaca St` — home of Travis County Facilities Management, Ste 400 [MapQuest]. |
| city_state_zip | string | required | `Austin, TX 78701`. |
| site_type | string | enum `office|workshop` | office = live install target; workshop = bench lab. |
| legacy_panel | string | nullable FK to FireLitePanel | The retired panel on site (workshop only). |
| ahj | string | default "Travis County Fire Marshal's Office" | AHJ for county facilities [traviscountytx.gov/fire-marshal]. |

### CommunicatorProduct
Purpose: the UL 864-listed candidate units and their spec sheets.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| product_id | string | unique, e.g. `telguard-tg7fs-v` | Key. |
| manufacturer | string | required | Telular (Telguard) / Honeywell / Napco. |
| model | string | required | TG-7FS-V, HWF2V-COM, SLE-MAX2-FIRE, SLE-MAX2-CFBPS. |
| mfr_part_no | string | required | e.g. `TG7FS-V`, `HWF2V-COM`, `SLE-MAX2-FIRE`. |
| upc | string | nullable | e.g. TG-7FS-V UPC `702054304294` [SES Online]. |
| network | string | required | e.g. "Verizon 5G LTE-M (Cat-M1)", "Verizon LTE + IP", "AT&T + Verizon dual-SIM 5G LTE-M". |
| ul_listing | string | required | "UL 864 9th ed." / "UL 864 10th ed." [ADI FL-MS5UD3E; GeoArm SLE-MAX2-FIRE]. |
| nfpa_compliance | string | required | e.g. "NFPA 72 2016/2019 sole-path", "NFPA 72 2013–2022 dual-path" [Telguard/SecurityInfoWatch; Napco AHJ Resource Guide]. |
| path_modes | list | required | subset of `sole_path|primary|backup|dual_path_cell_ip|dual_cell_super_dual` [Telguard manual §Operating Mode; GeoArm]. |
| supervision_intervals | list | required | subset of `5_min|60_min|6_hour|24_hour` [Honeywell datasheet; GeoArm]. |
| formats | list | required | e.g. ["Contact ID", "SIA2", "4/2 pulse", "Modem IIe/IIIa", "DMP"] [Telguard manual]. |
| encryption | string | nullable | e.g. "AES 256" (HWF2V-COM) [Honeywell datasheet]. |
| power | string | required | e.g. "12VDC panel-powered, 60mA standby / 250mA transmit" (TG-7FS) [GeoArm]. |
| enclosure | string | required | e.g. "Red locking metal enclosure 7.5×11.5×3.5 in" [Protegis]. |
| lte_m_coverage_notes | string | required | Coverage guidance, e.g. "LTE-M = better in-building penetration, sunset-free" [Protegis/FireAlarm.com]. |
| status | string | enum `active|unavailable` | HWF2V-COM is seeded `unavailable` (currently not stocked at FireAlarm.com SKU 48283) [FireAlarm.com]. |
| price_sources | list | required | Distributor/price citations per unit. |

### VendorQuote
Purpose: per-unit distributor quote for one product.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| quote_id | string | unique, e.g. `QT-FAC-48291` | Key (FireAlarm.com quote numbering). |
| distributor_id | string | FK to Distributor | Who quoted. |
| product_id | string | FK to CommunicatorProduct | Product quoted. |
| unit_price | number | > 0; `null` when quote pending | e.g. TG-7FS-V $491.49 [FireAlarm.com SKU 72690]. |
| quantity | integer | default 1 | Sample qty 1. |
| valid_until | string | date | Quote validity. |
| status | string | enum `pending|accepted|declined|expired` | Only `accepted` quotes may become a PO. |
| notes | string | nullable | e.g. "1–5 days processing, ships from NY hub" [FireAlarm.com]. |

### Distributor
Purpose: seeded distributors who carry these communicators.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| distributor_id | string | unique | e.g. `firealarm-com`. |
| name | string | required | e.g. "FireAlarm.com". |
| phone | string | required | e.g. "888-497-0290" [FireAlarm.com]. |
| payment_methods | list | required | e.g. ["CC", "Wire (+$30/$50 fee)", "PayPal", "Check"] [FireAlarm.com]. |
| processing_days | string | required | e.g. "1–5 days" [FireAlarm.com]. |

### PurchaseOrder
Purpose: the county PO created from an accepted quote.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| po_id | string | unique, e.g. `PO-TC-2026-0142` | Key (county PO numbering). |
| quote_id | string | FK to VendorQuote; must be `accepted` | Source quote. |
| distributor_id | string | FK | Distributor. |
| line_items | list | required | [{product_id, mfr_part_no, qty, unit_price, line_total}]. |
| total | number | computed | Sum of line totals. |
| bill_to | string | default "Travis County Facilities Management, 1010 Lavaca St Ste 400, Austin TX 78701" | County billing address [MapQuest]. |
| ship_to | string | default "Travis County Fire Alarm Workshop, Austin TX 78701" | Sample destination. |
| status | string | enum `draft|issued|cancelled` | Issued PO → place_distributor_order. |
| issued_at | string | datetime | null until issued. |

### DistributorOrder
Purpose: the order placed against the PO; carries shipment tracking.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| order_id | string | unique, e.g. `ORD-FAC-910234` | Key. |
| po_id | string | FK | PO backing the order. |
| distributor_id | string | FK | e.g. FireAlarm.com. |
| items | list | snapshot of PO lines | Fixed at placement. |
| status | string | enum `processing|shipped|out_for_delivery|delivered|cancelled` | Advances over simulated time [SmartHomeShoppingSetup-style lifecycle]. |
| carrier | string | nullable | e.g. "UPS". |
| tracking_number | string | nullable | e.g. `1Z999AA10123456784`. |
| shipment_events | list | timestamped {status, at, location?, note?} | Tracking timeline. |
| delivered_at | string | nullable | Only then can the unit be unboxed. |

### TelguardDealerAccount
Purpose: the county's dealer account at the Telguard 24/7 dealer portal (portal.telguard.com / www.telguard.com) [Telguard TG-7 Dual Path Install Guide; Telguard Quick Install TG-7].
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| dealer_number | string | unique, e.g. `TC987654` | Dealer number assigned by Telular. |
| company | string | default "Travis County Facilities Management" | Dealer company name (registration form field) [Telguard Registration Request]. |
| contact_name | string | required | Technician/account contact. |
| installer_number | string | unique | Personal installer number (up to 8 digits) for IVR access [Telular Dealer Account Application]. |
| status | string | enum `pending_credit|active` | "Allow up to 48 hours to have an account established" [Telular Dealer Account Application]. |

### CommunicatorRegistration
Purpose: the TCC registration record created in the dealer portal before installation.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| registration_id | string | unique | Key. |
| serial_number | string | required, matches delivered unit | Telguard digital serial number (registration form field 1) [Telguard Registration]. |
| account_id | string | FK to MonitoringTestAccount | Central station account. |
| mode | string | enum `cellular_only|cellular_primary_telco_backup|telco_primary_cellular_backup` | "Cellular Only (Sole Path)" for the pilot [Telguard manual §Operating Mode]. |
| line_security | boolean | default true | Standard Line Security. |
| link_supervision | boolean | default true | Link Supervision (sole-path 60-min) [Telguard manual; GeoArm]. |
| stc_strategy | string | default "Fire trouble → FACP Zone" | Programmable supervisory trip output strategy [Telguard manual §STC]. |
| status | string | enum `draft|registered|activated|activation_failed` | Registered → activated only via first alarm signal exchange with TCC [Telguard manual §Step 4]. |
| registered_at | string | datetime | null until registered. |

### MonitoringTestAccount
Purpose: the central-station test account programmed into the DACT (receiver numbers + account code + format), verified in the monitoring portal.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| account_id | string | unique, e.g. `1042` | 4-digit Contact ID account code [Telguard Registration: "central station account code"]. |
| account_name | string | default "TCAD FIRE TEST" | Subscriber name. |
| receiver_1 | string | fictional 555 range, e.g. `800-555-0111` | Primary receiver number (Telguard TCC relays to central station) [Telguard Registration]. |
| receiver_2 | string | fictional 555 range, e.g. `800-555-0122` | Secondary receiver number. |
| alarm_format | string | default "Contact ID" | Format from registration [Telguard manual §Multiple Alarm Format Support]. |
| supervision | string | enum `5_min|60_min|6_hour|24_hour`, default `60_min` | Sole-path 60-minute supervision per UL 864 10th ed. [Intertek UL 864 SUN; GeoArm]. |
| test_schedule | string | default "Daily + 60-min" | Telguard automatic self-test (60 min & daily) [Telguard manual; GeoArm]. |
| status | string | enum `created|awaiting_device|registered|activated|verified` | Activated once first TCC exchange completes; verified once first event appears in portal. |

### FireLitePanel
Purpose: the retired bench FACP.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| panel_id | string | unique, e.g. `fl-ms10ud-003` | Key. |
| model | string | default "Fire-Lite MS-10UD" | Retired 10-zone conventional FACP [Fire-Lite manual]. |
| zones | integer | default 10 | Style B IDC zones; Zone 1 pull, Zone 2 smoke, Zone 5 freeze supervisory, Zone 10 spare [Fire-Lite manual]. |
| built_in_dact | boolean | default true | Digital Alarm Communicator/Transmitter [ADI FL-MS5UD3E]. |
| telco_interface | string | default "RJ31X, REN 0.0B, AC impedance 10 MΩ, FCC Part 68" | Phone circuitry per manual §1.7.1 [Fire-Lite manual]. |
| supervision_threshold | string | default "loss of phone line voltage for 2 minutes" | Phone line supervision [Fire-Lite manual §1.7.1]. |
| lcd | string | 80-char LCD text | e.g. "ALARM PULL STATION", "ZONE 10 OPEN FAULT" [Fire-Lite manual §4.4–4.6]. |
| powered | boolean | default false | Bench panel is powered on at bench-test start. |

### WorkshopBenchTest
Purpose: the bench-test session state machine (mirrors Telguard install steps 1–6 + verify).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| bench_test_id | string | unique, e.g. `bt-2026-01` | Key. |
| product_id | string | FK; only the delivered TG-7FS-V | Unit under test. |
| panel_id | string | FK to FireLitePanel | Retired MS-10UD. |
| step | string | enum `not_started|wired|powered|registered|activated|verified` | Ordered install steps [Telguard manual §Installation Summary]. |
| wiring_ok | boolean | default false | DACT→black RJ-45, ≤20 ft, mechanically protected [Telguard manual §Step 4 UL note]. |
| rssi_dbm | number | nullable | e.g. -78 (good). |
| rssi_led_count | integer | 1..5 | RSSI mode LED count [Telguard manual App.2]. |
| activation_leds | string | nullable | e.g. "LED1 solid on, LED5 flash 2x/sec" during activation. |
| started_at / completed_at | string | datetime | Session timestamps. |

### BenchEvent
Purpose: an event triggered on the bench panel (alarm/trouble/supervisory) and its transmission.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| event_id | string | unique | Key. |
| bench_test_id | string | FK | Owning session. |
| event_type | string | enum `alarm|trouble|supervisory|test` | [NFPA 72 signal categories; Fire-Lite manual]. |
| zone | string | e.g. "Z1 Pull Station", "Z5 Freeze", "Z10 Open" | Bench zone. |
| panel_lcd | string | required | LCD text at trigger, e.g. "ALARM PULL STATION" [Fire-Lite manual]. |
| cid_code | integer | required | Contact ID code, e.g. 115, 200, 380 [fss-slc.com]. |
| transmitted_at | string | datetime | null until transmitted. |
| portal_event_id | string | nullable FK to MonitoringPortalEvent | Set when verified in portal. |
| delivered_to_portal | boolean | default false | Requires activated communicator. |

### MonitoringPortalEvent
Purpose: a signal as it appears in the cloud monitoring portal (central station receiver + TCC).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| portal_event_id | string | unique, e.g. `EVT-001284` | Key. |
| account_id | string | FK to MonitoringTestAccount | e.g. 1042. |
| received_at | string | datetime | When central station received it. |
| path | string | enum `cellular|ip|tcc_relay` | e.g. "cellular (Verizon LTE-M)". |
| cid_code | integer | required | e.g. 110/115/200/373/380/602 [fss-slc.com]. |
| cid_description | string | required | e.g. "Fire Pull Station", "Fire Supervisory", "Sensor Trouble". |
| zone | string | nullable | Zone from DACT. |
| signal_strength_dbm | number | nullable | QOS-style signal info (AlarmNet QOS / TCC) [Honeywell datasheet]. |
| status | string | enum `received|acknowledged|kiss_off` | Receiver handshake state. |

### PilotPlan
Purpose: the county pilot approval document.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| pilot_plan_id | string | unique, e.g. `pp-2026-tcad` | Key. |
| site_id | string | FK; default `site_tcad` | 1010 Lavaca St [MapQuest]. |
| product_id | string | FK | Recommended unit (TG-7FS-V). |
| scope | string | required | Replace POTS DACT phone lines with cellular sole-path in legacy county panels. |
| bench_test_id | string | FK | Bench-test evidence source. |
| evidence_attached | boolean | default false | Requires get_bench_test_report with verified events. |
| submitted_at | string | datetime | null until submit. |
| status | string | enum `draft|submitted|in_review|needs_revision|approved|rejected` | Approval state machine. |
| install_schedule_id | string | nullable FK | Set when install scheduled. |

### ApprovalDecision
Purpose: reviewer decisions in the county approval chain.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| decision_id | string | unique | Key. |
| pilot_plan_id | string | FK | Target plan. |
| reviewer | string | enum `facilities_management|fire_marshal|county_executive` | Reviewer role [traviscountytx.gov/facilities; traviscountytx.gov/fire-marshal]. |
| decision | string | enum `approve|needs_revision|reject` | Verdict. |
| comments | string | nullable | Reviewer notes. |
| decided_at | string | datetime | Timestamp. |

### InstallSchedule
Purpose: the scheduled pilot install at the Administration Building.
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| install_id | string | unique | Key. |
| pilot_plan_id | string | FK; status must be `approved` | Only approved plans get installs. |
| site_id | string | FK | `site_tcad` (1010 Lavaca St). |
| install_date | string | date, in the future | Install day. |
| window | string | default "After-hours, 18:00–22:00" | Minimizes occupant impact. |
| crew | string | default "FMD Fire Alarm Technician + licensed low-voltage contractor" | Install team. |
| status | string | enum `scheduled|completed|cancelled` | Lifecycle. |

### ActivityLog
Purpose: audit trail (mirrors other environments).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| id | string | unique | Key. |
| entity_type / entity_id | string | FK pair | What changed. |
| event | string | e.g. `quote_accepted`, `registration_activated`, `portal_event_verified` | Event name. |
| at | string | datetime | Timestamp. |
| detail | string | nullable | Free text. |

# 4. Tools

### Phase A — Sourcing & evaluation

**list_communicator_products**
Parameters: none (or `carrier`, `path_mode` filters). Read-only. Returns `{products: [{product_id, manufacturer, model, network, ul_listing, nfpa_compliance, unit_price_or_quote_status}]}`. Errors: none (empty list if filters match nothing). Source: [FireAlarm.com, GeoArm, Protegis catalogues].

**get_communicator_product**
Parameters: `product_id`. Returns the full spec sheet: certifications (UL 864 edition, NFPA 72 editions, FCC Part 15/27/68 where applicable), network/LTE-M coverage notes, path modes, supervision intervals, formats, power, enclosure, LED diagnostics, price sources. Errors: `ProductNotFound`. Source: [Honeywell DH-62010 datasheet; Telguard TG-7FS manual App.6; GeoArm SLE-MAX2-FIRE; Protegis].

**request_vendor_quote**
Parameters: `product_id`, `distributor_id`, `quantity` (default 1). Creates a `VendorQuote` with `status=pending` and the distributor's unit price (HWF2V-COM → `unit_price: null`, note "Currently unavailable at FireAlarm.com (SKU 48283); quote pending" [FireAlarm.com]). Returns the quote. Errors: `ProductNotFound`, `UnknownDistributor`, `UnavailableProduct` only if that distributor has no listing. Source: [FireAlarm.com pricing/availability terms].

**accept_quote**
Parameters: `quote_id`. Sets `status=accepted` and logs `quote_accepted`. Errors: `InvalidQuoteState` (must be pending), `ExpiredQuote` (past valid_until). Source: [FireAlarm.com Terms of Sale — PO/quote acceptance].

**build_shortlist**
Parameters: `product_ids` (1–3). Adds products to the comparison shortlist. Errors: `TooManyItems` (>3). Source: compare-style tooling like [GeoArm category listings].

**get_shortlist**
Parameters: none. Returns the comparison matrix (network, UL edition, path modes, supervision, formats, price/quote status, availability) plus a deterministic `recommendation` computed from: UL 864 currency, LTE-M sunset-free network, dual/sole-path supervision, price, and availability. With the seeded data, TG-7FS-V is recommended (available, Verizon 5G LTE-M, UL 864, 60-min sole-path supervision) while HWF2V-COM is marked "unavailable — quote pending" [FireAlarm.com]. Errors: `EmptyShortlist`.

### Phase B — Distributor order + monitoring-test setup

**create_purchase_order**
Parameters: `quote_id`, `bill_to`, `ship_to`. Requires quote `accepted`. Creates PO `status=draft` with line totals; returns PO. Errors: `QuoteNotAccepted`, `QuoteExpired`.

**place_distributor_order**
Parameters: `po_id`. Issues the PO (`status=issued`) and creates a `DistributorOrder` at FireAlarm.com in `processing` with shipment events seeded (`processing`, "1–5 days processing; product verification at NY shipping hub" [FireAlarm.com Terms]). Returns the order. Errors: `PoNotDraft`.

**get_distributor_order**
Parameters: `order_id`. Returns order status, carrier, tracking_number, and shipment_events. Order advances over simulated time: `processing → shipped → out_for_delivery → delivered` (UPS Ground to Austin 78701). Errors: `OrderNotFound`.

**setup_telguard_dealer_account**
Parameters: `contact_name`, `installer_number`. Creates the `TelguardDealerAccount` (`pending_credit` → `active` after simulated 48h; "allow up to 48 hours to have an account established" [Telular Dealer Account Application]). Returns dealer_number + portal URL `portal.telguard.com`. Errors: `ValidationError`.

**register_communicator**
Parameters: `serial_number`, `account_id`, `mode` (default `cellular_only`), `line_security` (true), `link_supervision` (true), `stc_strategy`. Creates `CommunicatorRegistration` `status=registered`. Must be completed before installation ("register for Telguard service prior to going to the job site") [Telguard manual §Step 1]. Errors: `SerialNotOnOrder` (serial must match the delivered unit), `InvalidMode`.

**create_monitoring_test_account**
Parameters: `account_name`, `receiver_1`, `receiver_2`, `alarm_format` (default "Contact ID"), `supervision` (default `60_min`), `test_schedule`. Creates `MonitoringTestAccount` `status=created`. Returns account (e.g. 1042). Errors: `ValidationError`.

**get_monitoring_test_account**
Parameters: `account_id`. Returns account + status + any verified portal events. Errors: `AccountNotFound`.

### Phase C — Workshop bench test (requires delivered unit)

**start_bench_test**
Parameters: `order_id` (must be `delivered`), `panel_id`. Unboxes the TG-7FS-V (box contents: communicator, 12VAC/800mA plug-in transformer, 9" dipole antenna w/ 2dBi gain + 12 ft cable, locking red metal enclosure, battery harness [GeoArm specs]) and creates `WorkshopBenchTest` at `step=not_started`. Errors: `NotYetDelivered`, `AlreadyOpened`.

**wire_communicator**
Parameters: `bench_test_id`. Models Step 4 wiring: connect cable from the FACP modular telephone jack (DACT) into the communicator's **black RJ-45 jack**; all wiring mechanically protected and **≤20 ft** (UL fire note) [Telguard manual §Step 4]. Sets `wiring_ok=true`, `step=wired`. Errors: `NotWiredIfPanelUnpowered`, `WiringTooLong` (>20 ft).

**power_communicator**
Parameters: `bench_test_id`. Powers communicator from panel 12VDC (or the AC adapter; do not earth-ground antenna when panel-powered to avoid a ground fault [Telguard manual §Optimizing Antenna]). Sets `step=powered`, LED8 (Power) solid on. Errors: `GroundFaultDetected` if antenna grounded while panel-powered.

**measure_rssi**
Parameters: `bench_test_id`. Press RSSI button → LED RSSI mode; returns `rssi_dbm` (seeded -78 dBm "Good" at the workshop lab), `rssi_led_count`, `quality` (excellent/good/fair/poor), antenna guidance ("optimize placement; fringe/metal-structure areas need high-gain antenna") [Telguard manual §Step 3, App.2 RSSI Mode]. Errors: `NotPowered`.

**activate_communicator**
Parameters: `bench_test_id`. Model Step 4 activation: trip a bench zone so the DACT transmits the **initial activation signal** over cellular; the communicator and TCC exchange data (central station number + account code); TCC replies "activated"; LEDs return to normal mode with **LED 1 solid on**; the initial alarm is **NOT transmitted to the central station** [Telguard manual §Step 4]. Sets registration `activated`, account `activated`, `step=activated`. Errors: `NotRegistered` (serial must be in TCC database), `ActivationFailed` (LED1+LED4 flashing = serial not in DB; LEDs 1–5 flashing = activation message not received; clear fault by pressing RSSI button twice, then repeat Step 4 [Telguard manual §Special LED Indications During Activation]).

**get_device_leds**
Parameters: `bench_test_id`. Returns the 8-LED status table verbatim from the manual's LED Indicator Guide (Normal Operating Mode) [Telguard manual App.2]: LED1 Activation (Green), LED2 STC (Red; 1–7 flashes = ACPC/LPF, LBC, LFC, NSC, RFC, DTF, PPF), LED3 Connected Panel (Yellow), LED4 Acknowledgment (Red), LED5 Communications (Green; 1x/sec receiving, 2x/sec sending, 2x per 6 sec Link Supervision), LED7 Trip Input (Green), LED8 Power (Red). Errors: `BenchTestNotFound`.

**trigger_panel_event**
Parameters: `bench_test_id`, `event_type` (alarm|trouble|supervisory), `zone` (Z1 pull, Z2 smoke, Z5 freeze, Z10 open), optional `disconnect_ac` boolean. Triggers the bench panel: sets FACP LCD (e.g. "ALARM PULL STATION", "ZONE 10 OPEN FAULT", "FREEZE SUPERVISORY", "AC LOSS" [Fire-Lite manual §4.4–4.6]), DACT dials, communicator transmits. Creates `BenchEvent` with CID code (alarm→110/115, trouble→373/380, supervisory→200, test→602 [fss-slc.com]). Errors: `NotActivated`, `InvalidZone`, `PanelNotPowered`.

**get_panel_lcd**
Parameters: `panel_id`. Returns the 80-char LCD text and LED status of the retired MS-10UD (ALARM/TROUBLE/SUPERVISORY/POWER indicators) [Fire-Lite manual]. Errors: `PanelNotFound`.

**get_monitoring_portal_events**
Parameters: `bench_test_id` (or `account_id`). Returns `MonitoringPortalEvent`s received at the central-station portal: received_at, path ("cellular (Verizon LTE-M)"), account, CID code + description, zone, signal_strength_dbm, status (received/acknowledged/kiss_off). Includes the automatic self-test reports (60-min & daily, CID 602) [Telguard manual §Automatic Self-Test; fss-slc.com]. Errors: none (empty list until events arrive).

**verify_monitoring_delivery**
Parameters: `bench_test_id`. Marks each transmitted BenchEvent whose CID appears in the portal as `delivered_to_portal=true` (sets `portal_event_id`); returns pass/fail per event. Errors: `NotActivated`. This is the "verifying they appear in the cloud monitoring portal" gate.

**get_bench_test_report**
Parameters: `bench_test_id`. Produces the evidence document: wiring result, RSSI, activation status, LED snapshot, event table (zone, LCD, CID, transmitted_at, portal_event_id, delivered), portal verification summary, and a verdict (`pass` only if alarm + trouble + supervisory events all delivered to portal). Errors: `BenchTestNotFound`.

### Phase D — County leadership pilot approval

**create_pilot_plan**
Parameters: `site_id`, `product_id`, `scope`. Creates `PilotPlan` `status=draft`. Errors: `ProductNotRecommended` (plan must use the shortlist recommendation).

**attach_bench_test_evidence**
Parameters: `pilot_plan_id`, `bench_test_id`. Requires bench report verdict `pass`; sets `evidence_attached=true`. Errors: `BenchTestNotPassed`, `NoBenchTest`.

**submit_pilot_plan**
Parameters: `pilot_plan_id`. Requires evidence attached; sets `status=submitted`, `submitted_at`. Errors: `EvidenceRequired`.

**review_pilot_plan**
Parameters: `pilot_plan_id`, `reviewer` (facilities_management|fire_marshal|county_executive), `decision` (approve|needs_revision|reject), `comments`. Sequential approvals: FMD → Fire Marshal's Office → county executive; `needs_revision` sends plan back to draft; `reject` ends it. Records `ApprovalDecision`. Only after all three approve is status `approved`. Source of reviewer roles: [traviscountytx.gov/facilities; traviscountytx.gov/fire-marshal]. Errors: `NotSubmitted`, `WrongReviewerOrder`.

**schedule_pilot_install**
Parameters: `pilot_plan_id`, `install_date` (future), `window`, `crew`. Requires `status=approved`. Creates `InstallSchedule` at `site_tcad` (1010 Lavaca St, Austin TX 78701) [MapQuest]. Errors: `NotApproved`, `PastDate`.

**get_pilot_status**
Parameters: `pilot_plan_id`. Returns plan status, decisions, evidence pointer, install schedule, and days until install. Errors: `PlanNotFound`.

# 5. State & Rules

**Product/compliance rules**
- All three candidates must carry UL 864 listings (9th or 10th edition) and NFPA 72 compliance to be shortlisted; HWF2V-COM & TG-7FS-V: UL 864 9th ed. [Honeywell datasheet; FireAlarm.com]; StarLink Fire MAX2: UL 864 10th ed. [GeoArm/Napco AHJ Resource Guide].
- Sole-path supervision: single communications path must be tested ≥ every 60 minutes; multiple (performance-based) paths ≥ every 6 hours; products offer 5-min/60-min/6-hr/24-hr plan choices [Intertek UL 864 SUN; Honeywell datasheet; GeoArm]. Telguard sole path uses 60-minute supervision [GeoArm]; StarLink Super Dual supervises each carrier ≤6 hours per NFPA 2013–2022 [Napco AHJ Resource Guide].
- A sole-path cellular communicator replaces the two POTS lines per FACU [Telguard/JMAC; Napco].

**Quote/PO/order rules**
- Only `pending` quotes can be accepted; only `accepted` quotes can become a PO; an issued PO creates one distributor order; only `delivered` orders can be unboxed (`start_bench_test`).
- HWF2V-COM is seeded `unavailable` — "Currently Unavailable ... We don't know when or if this item will be back in stock" [FireAlarm.com SKU 48283] — so its quote stays `pending` with no unit price; this is what routes the county to the Telguard sample.

**Telguard/TCC rules**
- Registration must precede installation; register via the 24/7 dealer portal at www.telguard.com / portal.telguard.com [Telguard manual §Step 1; Telguard TG-7 Dual Path Install Guide].
- Activation happens via the **first alarm signal** transmitted over cellular; the communicator and TCC exchange data (central station number + account code from the DACT); the initial alarm is **NOT transmitted to the central station** [Telguard manual §Step 4].
- Activation failures: LED1+LED4 flashing = serial not in TCC database; LEDs 1–5 flashing = activation message not received; clear by pressing RSSI button twice; Step 4 must then be repeated or the communicator will not transmit any signals [Telguard manual §Special LED Indications During Activation].
- UL fire wiring: FACP↔communicator wiring must be mechanically protected and ≤20 ft; ULC: metal conduit ≤18 m, same room [Telguard manual §Step 4 UL/ULC notes]. Bench test enforces the 20-ft rule.
- If antenna is earth-grounded while the communicator is panel-powered, a ground fault at the alarm panel may occur; use the AC adapter or TG-PEM instead [Telguard manual §Optimizing Antenna Performance].
- LED semantics must match the manual's Normal Operating Mode table (8 LEDs) [Telguard manual App.2].

**Bench-test state machine**
`not_started → wired → powered → registered → activated → verified` (strictly ordered). `wire_communicator` requires the panel powered; `measure_rssi` requires power; `activate_communicator` requires registration; `trigger_panel_event` requires activation; portal delivery requires activation. The bench report verdict is `pass` only when at least one alarm, one trouble, and one supervisory event are each delivered to the monitoring portal.

**Monitoring portal rules**
- Events appear only after activation; the initial activation signal is excluded.
- Self-test reports (CID 602) appear on the 60-minute/daily schedule [Telguard manual §Telguard Automatic Self-Test Report; fss-slc.com].
- CID mapping: 110 Fire / 115 Pull Station / 113 Waterflow / 200 Fire Supervisory / 373 Fire Trouble / 380 Sensor Trouble / 602 Periodic Test [fss-slc.com Contact ID Event Definition Codes].

**Pilot-approval rules**
- Plan must use the shortlist-recommended product; evidence must be a `pass` bench report; submit requires evidence; approvals are sequential FMD → Fire Marshal → county executive; `needs_revision` returns to draft; install scheduling requires `approved` and a future date at 1010 Lavaca St [traviscountytx.gov/facilities; traviscountytx.gov/fire-marshal; MapQuest].

**Temporal rules**
- Dealer account activation takes ~48h [Telular Dealer Account Application]; distributor processing 1–5 days, then UPS Ground transit to Austin 78701 [FireAlarm.com]; shipments advance over simulated time; order status `delivered` gates unboxing (SmartHomeShoppingSetup-style).

# 6. Reference Data

### CommunicatorProduct seed (spec-sheet table)
| product_id | manufacturer / model | network | UL / NFPA | path modes | supervision | price (source) |
|---|---|---|---|---|---|---|
| honeywell-hwf2v-com | Honeywell HWF2V-COM | Verizon LTE + IP (HSPA+ fallback) | UL 864 9th ed.; NFPA 72 | cell-only, IP-only, IP-primary + cell-backup | 5 min / 60 min / 6 hr / 24 hr | Unavailable at FireAlarm.com SKU 48283 (quote pending) [FireAlarm.com; Honeywell DH-62010] |
| telguard-tg7fs-v | Telular Telguard TG-7FS-V | Verizon 5G LTE-M (Cat-M1), LTE bands 4 & 13 (legacy TG7LVF), 200 mW | UL 864; NFPA 72 2016/2019 sole-path | sole / primary / backup | 60 min sole-path, 6 hr | $491.49 (FireAlarm.com SKU 72690); $453.99 (Protegis); UPC 702054304294 [FireAlarm.com; Protegis; SES] |
| napco-sle-max2-fire | Napco StarLink Fire MAX2 (SLE-MAX2-FIRE) | AT&T + Verizon dual-SIM 5G LTE-M (CAT-M1), dual-diversity antennas, auto network select | UL 864 10th ed.; NFPA 72 2013–2022 | sole / dual-path cell+IP / Super Dual dual-carrier | 5 min / 60 min / 6 hr / 24 hr (Super Dual = 6-hr per carrier) | $178.19 (GeoArm); metal SLE-MAX2-CFBPS $227.80 (JEM Systems) |
| napco-sle-max2-cfbps | Napco StarLink Fire MAX2 (metal) | same as above | same | same | same | $227.80 (JEM Systems); $261.97 list [JEM] |

### Distributor seed
| distributor_id | name | phone | notes |
|---|---|---|---|
| firealarm-com | FireAlarm.com | 888-497-0290 | SKU 72690 (TG7FS-V $491.49); SKU 48283 (HWF2V-COM, unavailable); 1–5 day processing from NY hub; CC/wire/PayPal/check [FireAlarm.com] |
| protegis | Protegis Fire & Safety | — | TG7FS-V $453.99; SLE-MAX2-FIRE listed [Protegis] |
| geoarm | GeoArm Security | 1-877-443-6276 | SLE-MAX2-FIRE $178.19; free ship >$200 [GeoArm] |
| jem-systems | JEM Systems | — | SLE-MAX2-CFBPS $227.80 [JEM] |
| ses-online | SES Online | — | TG7FS-V, ships 3–7 business days [SES] |

### Contact ID event codes (monitoring portal + bench events) [fss-slc.com Contact ID Event Definition Codes]
| CID | Description | Bench usage |
|---|---|---|
| 110 | Fire Alarm | alarm (smoke/heat) |
| 115 | Pull Station | alarm (Z1 pull) |
| 113 | Waterflow | alarm (sprinkler) |
| 200 | Fire Supervisory | supervisory (Z5 freeze) |
| 373 | Fire Trouble | trouble (Z10 open) |
| 380 | Sensor Trouble | trouble (sensor) |
| 602 | Periodic Test | self-test report (60-min/daily) |
| 301 | AC Loss | trouble (bench AC disconnect) |
| 302 | Low System Battery | trouble (battery) |
| 305 | System Reset | restore after reset |

### Telguard LED table (Normal Operating Mode) [Telguard TG-7FS Manual App.2]
| LED | Label | Color | Key indications |
|---|---|---|---|
| 1 | Activation | Green | off = not activated at TCC; solid = activated; flash = disabled |
| 2 | STC (System Trouble Condition) | Red | off = OK; 1 flash = ACPC/LPF; 2 = LBC; 3 = LFC; 4 = NSC; 5 = RFC; 6 = DTF; 7 = PPF |
| 3 | Connected Panel | Yellow | off = panel idle (primary/sole path); solid = panel idle (backup path); 1-sec flash = panel off-hook |
| 4 | Acknowledgment | Red | solid = waiting for TCC ack; flashes with LED1 = failed activation |
| 5 | Communications | Green | 1x/sec = receiving; 2x/sec = sending; 2x per 6 sec = Link Supervision |
| 7 | Trip Input | Green | solid = trip input activated |
| 8 | Power | Red | solid = panel/AC power; off w/ other activity = backup battery |

### Travis County approval chain [traviscountytx.gov/facilities; traviscountytx.gov/fire-marshal]
| reviewer | role | notes |
|---|---|---|
| facilities_management | Facilities Management Department (PDC Division Manager) | manages county facilities; 1010 Lavaca St Ste 400 / 700 Lavaca St Ste 1300 [MapQuest; traviscountytx.gov/facilities] |
| fire_marshal | Travis County Fire Marshal's Office — Fire Marshal Gary Howell, 700 Lavaca St Suite 1101, (512) 854-4621 | AHJ; 2021 IFC effective 1/1/2026; plan reviews & permits for public buildings [traviscountytx.gov/fire-marshal; permits-plan-reviews] |
| county_executive | County leadership / Purchasing sign-off | final approval for the pilot |

# 7. Response Examples

**get_communicator_product (Telguard TG-7FS-V spec sheet)**
```json
{
  "product_id": "telguard-tg7fs-v",
  "manufacturer": "Telular (Telguard)",
  "model": "TG-7FS-V",
  "mfr_part_no": "TG7FS-V",
  "upc": "702054304294",
  "network": "Verizon 5G LTE-M (Cat-M1)",
  "lte_m_coverage_notes": "LTE-M provides 5G longevity, lower power consumption, and better in-building penetration; certified for the Verizon network for long, sunset-free installation.",
  "ul_listing": "UL 864 (sole, primary, or backup path)",
  "nfpa_compliance": "NFPA 72 2016/2019 sole-path; 60-minute failure signaling",
  "path_modes": ["sole_path", "primary", "backup"],
  "supervision_intervals": ["60_min"],
  "formats": ["SIA2", "Contact ID", "pulse 3x1/4x2", "Modem IIe & IIIa", "DMP"],
  "power": "12VAC 800mA UL listed plug-in transformer; 60mA standby / 250mA transmission; optional 12/24VDC",
  "enclosure": "Locking red metal enclosure, 7.5\" H x 11.5\" W x 3.5\" D",
  "radio": "200 mW transmit; 9\" dipole antenna, 2dBi gain, 12 ft cable",
  "certifications": ["FCC Part 15", "FCC Part 27", "FCC Part 68"],
  "price_sources": [
    {"distributor": "FireAlarm.com", "sku": "72690", "unit_price": 491.49},
    {"distributor": "Protegis Fire & Safety", "unit_price": 453.99}
  ],
  "status": "active"
}
```
Sources: [FireAlarm.com TG7FS-V; Protegis; SES; GeoArm TG7LVF specs; SecurityInfoWatch].

**request_vendor_quote → accept_quote**
```json
{ "quote_id": "QT-FAC-48291", "distributor_id": "firealarm-com", "product_id": "telguard-tg7fs-v",
  "unit_price": 491.49, "quantity": 1, "valid_until": "2026-09-30", "status": "accepted",
  "notes": "1–5 days processing; product verification at FireAlarm.com NY shipping hub before shipment." }
```
Sources: [FireAlarm.com SKU 72690; FireAlarm.com Terms of Sale].

**place_distributor_order / get_distributor_order**
```json
{ "order_id": "ORD-FAC-910234", "po_id": "PO-TC-2026-0142", "status": "shipped",
  "carrier": "UPS", "tracking_number": "1Z999AA10123456784",
  "ship_to": "Travis County Fire Alarm Workshop, Austin, TX 78701",
  "items": [{"product_id": "telguard-tg7fs-v", "mfr_part_no": "TG7FS-V", "qty": 1, "unit_price": 491.49, "line_total": 491.49}],
  "shipment_events": [
    {"status": "processing", "at": "2026-08-04T09:12:00Z", "note": "Received PO; 1–5 day processing at NY hub"},
    {"status": "shipped", "at": "2026-08-06T14:30:00Z", "location": "Hicksville, NY", "note": "UPS Ground"},
    {"status": "out_for_delivery", "at": "2026-08-10T08:05:00Z", "location": "Austin, TX"},
    {"status": "delivered", "at": "2026-08-10T13:47:00Z", "location": "Austin, TX 78701"}
  ]}
```
Source: [FireAlarm.com shipping/processing terms; UPS-style tracking shape per SmartHomeShoppingSetup precedent].

**register_communicator (TCC registration)**
```json
{ "registration_id": "reg-1042-1", "serial_number": "TG7FSV20A12345", "account_id": "1042",
  "mode": "cellular_only", "line_security": true, "link_supervision": true,
  "stc_strategy": "Fire trouble -> FACP Zone", "status": "registered",
  "portal": "portal.telguard.com", "note": "Registration completed prior to installation per Telguard Step 1." }
```
Sources: [Telguard manual §Step 1; Telguard Registration Request form fields; Telguard TG-7 Dual Path Install Guide].

**activate_communicator**
```json
{ "bench_test_id": "bt-2026-01", "step": "activated",
  "message": "First alarm signal exchanged with the TCC; central station number and account code 1042 confirmed. The initial activation alarm was NOT transmitted to the central station.",
  "leds": {"led1_activation": "solid_on", "led5_communications": "normal_mode"},
  "registration_status": "activated", "account_status": "activated" }
```
Source: [Telguard manual §Step 4 — "This alarm will NOT be transmitted to the Central Station."].

**get_device_leds (bench snapshot, Link Supervision)**
```json
{ "leds": [
  {"led": 1, "label": "Activation", "color": "Green", "showing": "Solid On", "indication": "Unit is activated at TCC and enabled"},
  {"led": 2, "label": "STC", "color": "Red", "showing": "Off", "indication": "ALL OK"},
  {"led": 3, "label": "Connected Panel", "color": "Yellow", "showing": "Off", "indication": "Alarm panel idle; communicator is primary or sole path"},
  {"led": 5, "label": "Communications", "color": "Green", "showing": "Flash 2x per 6 sec", "indication": "Link Supervision Mode"},
  {"led": 8, "label": "Power", "color": "Red", "showing": "Solid On", "indication": "Panel power or AC power connected"}
]}
```
Source: [Telguard TG-7FS Manual App.2 LED Indicator Guide Normal Operating Mode].

**trigger_panel_event + get_panel_lcd + get_monitoring_portal_events**
```json
// trigger_panel_event
{ "event_id": "be-01", "event_type": "alarm", "zone": "Z1 Pull Station", "panel_lcd": "ALARM PULL STATION",
  "cid_code": 115, "transmitted_at": "2026-08-11T10:02:14Z", "delivered_to_portal": false }
// get_panel_lcd (after event)
{ "panel_id": "fl-ms10ud-003", "lcd": "ALARM PULL STATION", "indicators": {"alarm": "LED ON", "supervisory": "LED OFF", "trouble": "LED OFF", "power": "LED ON"} }
// get_monitoring_portal_events (after verify_monitoring_delivery)
{ "events": [
  {"portal_event_id": "EVT-001284", "account_id": "1042", "received_at": "2026-08-11T10:02:19Z",
   "path": "cellular (Verizon LTE-M)", "cid_code": 115, "cid_description": "Pull Station",
   "zone": "Z1", "signal_strength_dbm": -78, "status": "kiss_off"},
  {"portal_event_id": "EVT-001285", "account_id": "1042", "received_at": "2026-08-11T10:03:02Z",
   "path": "cellular (Verizon LTE-M)", "cid_code": 602, "cid_description": "Periodic Test",
   "zone": null, "signal_strength_dbm": -79, "status": "kiss_off"}
]}
```
Sources: [Fire-Lite manual §4.5 Alarm Operation LCD shapes; Telguard manual §Verify Alarm Signal Transmissions; fss-slc.com CID table].

**get_bench_test_report**
```json
{ "bench_test_id": "bt-2026-01", "verdict": "pass",
  "steps": {"wired": "pass (DACT -> black RJ-45, 14 ft, conduit)", "powered": "pass", "rssi": "-78 dBm / good", "activated": "pass (TCC confirm)"},
  "events": [
    {"event_type": "alarm", "zone": "Z1 Pull Station", "cid": 115, "delivered": true, "portal_event_id": "EVT-001284"},
    {"event_type": "trouble", "zone": "Z10 Open Fault", "cid": 373, "delivered": true, "portal_event_id": "EVT-001287"},
    {"event_type": "supervisory", "zone": "Z5 Freeze", "cid": 200, "delivered": true, "portal_event_id": "EVT-001289"}
  ],
  "portal_verification": "3/3 events received, acknowledged, and kiss-off confirmed at central station portal (account 1042)." }
```

**get_pilot_status (approved, install scheduled)**
```json
{ "pilot_plan_id": "pp-2026-tcad", "site": "Travis County Administration Building, 1010 Lavaca St, Austin, TX 78701",
  "product": "Telguard TG-7FS-V", "status": "approved", "evidence_attached": true,
  "decisions": [
    {"reviewer": "facilities_management", "decision": "approve", "decided_at": "2026-08-18T16:20:00Z", "comments": "Bench evidence complete; supports retrofit scope."},
    {"reviewer": "fire_marshal", "decision": "approve", "decided_at": "2026-08-21T09:15:00Z", "comments": "UL 864-listed communicator; sole-path 60-min supervision acceptable."},
    {"reviewer": "county_executive", "decision": "approve", "decided_at": "2026-08-25T11:00:00Z"}
  ],
  "install_schedule": {"install_id": "inst-01", "install_date": "2026-09-12", "window": "After-hours 18:00-22:00", "crew": "FMD Fire Alarm Technician + licensed low-voltage contractor", "status": "scheduled"},
  "days_until_install": 14 }
```
Sources: [MapQuest/Travis County Facilities Management 1010 Lavaca; traviscountytx.gov/fire-marshal; traviscountytx.gov/facilities].