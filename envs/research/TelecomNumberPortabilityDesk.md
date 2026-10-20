## 1. **Direction**

The **TelecomNumberPortabilityDesk** — a single licensed telecommunications service provider's Local Number Portability (LNP) and number-assignment operations and compliance desk, reproducing the FCC number-portability framework (47 CFR Part 52, Subpart C) and the North American Numbering Council (NANC) / NPAC service-provider-interface porting process. It fills a wholly absent domain: no existing environment models a telecommunications carrier's regulated operations. The operator acts as both *gaining* carrier (processing port-ins of numbers coming to this provider) and *losing* carrier (validating, completing, or declining port-outs of its own numbers), adjudicates erroneous-port disputes and restorations, and files the FCC number-utilization report — with every counterparty (other carriers, the FCC, state PUCs) as an in-state record and every deadline derived against `ProviderProfile.today`.

## 2. **Overview**

The desk owns three mutually consistent layers of records: the **number inventory** (NPA-NXX `NumberBlock` assignments and their individual `TelephoneNumber` line records), the **`SubscriberAccount`** master, and the **`PortRequest`** transaction ledger. Each port is a stateful transaction with a `direction`.

- **Port-in** (this provider is the gaining carrier): the desk creates a `PortRequest(direction=port_in)`, records the required customer-authorization `VerificationRecord` through a sanctioned method, submits the request to the losing `Carrier` counterparty, and records that carrier's `FirmOrderConfirmation` or `Declination` when it arrives as an updated record. On FOC the desk calls `activate_ported_number`, moving the `TelephoneNumber` to `active` under the target subscriber within the due window (simple = 1 business day, complex = 4 business days).
- **Port-out** (this provider is the losing carrier): a gaining `Carrier` counterparty submits an inbound request. The desk validates the number is a portable, active line whose subscriber record matches, acknowledges it, then issues its own FOC (`complete_port_out`) or declines on an FCC-permitted ground (`decline_port_out`, `validate_and_acknowledge_port_out`).
- **Disputes / erroneous ports**: `file_port_dispute`, `resolve_port_dispute`, and `restore_number` reverse a wrongly exercised port.
- **Regulatory**: `submit_number_utilization_filing` files the semi-annual FCC number-utilization report; `list_deadlines` and `check_compliance` surface every due obligation.

## 3. **Entities**

There is no currency in this desk; the unit is the telephone number.

### ProviderProfile (singleton)
Provider identity and the only clock; every derived deadline, window, and status is computed against `today`.
| field | type | constraints / default | description |
|---|---|---|---|
| `provider_id` | str | PK | Provider's own identifier. |
| `provider_name` | str | required | Legal name. |
| `spid` | str | 4-digit, required | Service Provider ID recorded in the LERG. |
| `ocn` | str | 4–5 digit, required | Operating Company Number. |
| `carrier_type` | enum | default `voip` | `ilec`, `clec`, `wireless`, `voip`, `cable`. |
| `home_lata` | str | required | LATA of principal operations. |
| `policy_windows` | object | see columns | `simple_port_business_days=1`, `complex_port_business_days=4`, `losing_carrier_response_business_days=1`, `verification_required=true`, `dispute_filing_days=30`, `number_utilization_filing_months=[9,3]`. |
| `business_day_calendar` | array[date] | required | Holiday calendar for business-day arithmetic. |
| `assigned_number_blocks` | array[FK] | required | The NPA-NXX blocks this provider holds. |
| `today` | date | required | Simulated current date. |

### ReferenceTable
Controlled vocabularies and constants delivered by `get_reference_data`; every mutation validates its enum inputs against them (see Reference Data).

### Carrier (counterparty)
A distinct service provider the desk transacts with; a losing or gaining carrier on a port, from the LERG projection.
| field | type | constraints / default | description |
|---|---|---|---|
| `carrier_id` | str | PK | e.g. `"CAR-0110"`. |
| `carrier_name` | str | required | Legal name. |
| `spid` | str | 4-digit | Service Provider ID. |
| `ocn` | str | 4–5 digit | Operating Company Number. |
| `carrier_type` | enum | `ilec`, `clec`, `wireless`, `voip`, `cable`. |
| `npa_nxx_served` | array[str] | default `[]` | Blocks the carrier serves. |
| `status` | enum | default `active` | `active`, `suspended`, `discontinued`. |
| `created_at`, `updated_at` | datetime | | Audit timestamps. |

### NumberBlock
One assigned NPA-NXX central-office block the provider holds in the NANP.
| field | type | constraints / default | description |
|---|---|---|---|
| `block_id` | str | PK | e.g. `"BLK-2125550"`. |
| `npa_nxx` | str | format `NNN-NNN-N`, unique | Block identifier, e.g. `"2125550"`. |
| `lata` | str | required | LATA of the block. |
| `ocn` | str | required | Operating Company Number. |
| `block_status` | enum | default `assigned` | `assigned`, `reserved`, `aging`. |
| `number_count` | int | required | Denominator for number-utilization. |
| `assigned_count` | int | default 0 | Numerator for number-utilization. |
| `portable` | bool | default `true` | Whether the block has LRN-based LNP. |

### TelephoneNumber
One line record the provider serves; the atomic subject of porting.
| field | type | constraints / default | description |
|---|---|---|---|
| `number_id` | str | PK | e.g. `"NUM-2125550147"`. |
| `telephone_number` | str | `NNN-NNN-NNNN`, unique | e.g. `"2125550147"`. |
| `number_block_id` | FK | required | Owning block. |
| `npa_nxx` | str | derived | Prefix of the number. |
| `subscriber_account_id` | FK | nullable | Owning account; null when unassigned. |
| `service_type` | enum | `wireless`, `wireline`, `voip`, `voip_var`, `resale`. |
| `status` | enum | default `available` | `available`, `reserved`, `active`, `port_pending_out`, `ported_out`, `pending_port_in`, `disconnected`, `terminal_invalid`. |
| `lrn` | str | 10-digit, nullable | Location Routing Number. |
| `port_request_id` | FK | nullable | In-flight port, if any. |
| `port_in_history` | array | default `[]` | Immutable trail of port-ins. |
| `port_out_history` | array | default `[]` | Immutable trail of port-outs. |
| `created_at`, `updated_at` | datetime | | Audit timestamps. |

### SubscriberAccount
The end-user whose numbers transact; the subject of porting authorization.
| field | type | constraints / default | description |
|---|---|---|---|
| `account_id` | str | PK | e.g. `"ACC-2210"`. |
| `account_name` | str | required | Customer name. |
| `customer_type` | enum | `residential`, `business_small`, `business_enterprise`. |
| `service_type` | enum | same enum as above. |
| `status` | enum | default `active` | `active`, `suspended`, `closed`. |
| `billing_address` | object | required | Street/city/state/ZIP. |
| `numbers` | array[FK] | default `[]` | Line records owned. |
| `port_auth_on_file` | bool | default `false` | Whether authorization was verified. |
| `created_at`, `updated_at` | datetime | | Audit timestamps. |

### PortRequest
The central aggregate and state machine; carries the full LSR/FOC-shaped transaction.
| field | type | constraints / default | description |
|---|---|---|---|
| `port_request_id` | str | PK | e.g. `"PORT-000874"`. |
| `direction` | enum | `port_in`, `port_out`. |
| `status` | enum | per direction (see State & Rules). |
| `telephone_number` | str | required | The number being ported. |
| `number_id` | FK | required | Line record. |
| `number_block_id` | FK | required | Owning block. |
| `subscriber_account_id` | FK | required | Account the number belongs to / moves to. |
| `service_type` | enum | required | Service class. |
| `scope` | enum | `simple`, `complex`. |
| `gaining_carrier_id` | FK | nullable | Set for port-outs. |
| `losing_carrier_id` | FK | nullable | Set for port-ins. |
| `request_reason` | enum | from `port_reasons`. |
| `requested_at` | datetime | required | Creation timestamp. |
| `due_at` | datetime | derived | `requested_at` + business-day window by scope. |
| `verification` | embed `VerificationRecord` | nullable | Authorization proof. |
| `lsr_reference` | str | nullable | e.g. `"LSR-202410871"`. |
| `foc` | embed `FirmOrderConfirmation` | nullable | Confirmation of record. |
| `declination` | embed `Declination` | nullable | Refusal, if declined. |
| `completed_at` | datetime | nullable | Terminal timestamp. |
| `cancelled_at` | datetime | nullable | If cancelled. |
| `created_at`, `updated_at` | datetime | | Audit timestamps. |

### VerificationRecord
Proof the subscriber/losing carrier authorized the port (FCC verification duty).
| field | type | constraints / default | description |
|---|---|---|---|
| `verification_id` | str | PK | |
| `port_request_id` | FK | required | |
| `method` | enum | `third_party`, `electronic`, `written`. |
| `status` | enum | `verified`, `failed`, `not_required`. |
| `verified_at` | datetime | nullable | |
| `verification_source` | str | nullable | Third-party verifier or channel. |
| `engaged_number_called` | str | nullable, masked | Engaged-user check, if performed. |

### FirmOrderConfirmation (FOC)
The counterparty's confirmation of record; issued by the desk for port-outs, recorded from a losing carrier for port-ins.
| field | type | constraints / default | description |
|---|---|---|---|
| `foc_id` | str | PK | |
| `port_request_id` | FK | required | |
| `foc_number` | str | required | e.g. `"FOC-88213"`. |
| `issued_at` | datetime | required | |
| `by_carrier_id` | FK | required | Issuing carrier (`CAR-SELF` or a counterparty). |
| `completion_window` | datetime | required | Deadline carried in the FOC. |
| `direction` | enum | `port_in`, `port_out`. |

### Declination
A refusal of a port request with an FCC-permitted reason.
| field | type | constraints / default | description |
|---|---|---|---|
| `declination_id` | str | PK | |
| `port_request_id` | FK | required | |
| `reason` | enum | from `declination_reasons`. |
| `notes` | str | nullable | Free text. |
| `issued_at` | datetime | required | |
| `by_carrier_id` | FK | required | |

### PortDispute
An erroneous-port complaint and its resolution.
| field | type | constraints / default | description |
|---|---|---|---|
| `dispute_id` | str | PK | |
| `port_request_id` | FK | required | |
| `telephone_number` | str | required | |
| `reason` | enum | from `dispute_reasons`. |
| `status` | enum | default `filed` | `filed`, `under_review`, `resolved`. |
| `filed_at` | datetime | required | |
| `resolution` | enum | nullable | `port_restored`, `upheld`, `no_findings`. |
| `resolved_at` | datetime | nullable | |
| `notes` | str | nullable | |

### RegulatoryFiling
One of the provider's own filing obligations.
| field | type | constraints / default | description |
|---|---|---|---|
| `filing_id` | str | PK | |
| `kind` | enum | `number_utilization`, `fcc_477`, `e911_certification`. |
| `period` | str | e.g. `"2024H1"`. |
| `status` | enum | default `draft` | `draft`, `filed`, `accepted`, `rejected`. |
| `due_date` | date | derived | Semi-annual due. |
| `submitted_at` | datetime | nullable | |
| `confirmation_ref` | str | nullable | FCC/NPAC confirmation. |
| `filed_blocks` | array[FK] | default `[]` | Blocks reported. |
| `utilization_pct` | float | 0–100 | Computed utilization. |

### Deadline
Derived (never stored) obligation row produced by `list_deadlines`/`check_compliance`.
| field | type | description |
|---|---|---|
| `deadline_id` | str | |
| `kind` | enum | `port_due_simple`, `port_due_complex`, `losing_carrier_response`, `verification`, `utilization_filing`, `e911_certification`, `dispute_window`. |
| `subject_type`, `subject_id` | str | Owning record. |
| `basis_date`, `due_date` | datetime | Basis and computed due. |
| `business_days_remaining` | int | vs. `today`. |
| `status` | enum | `open`, `due_soon`, `overdue`, `met`. |
| `consequence` | str | What misses it. |

### DeskEvent
Append-only audit ledger consumed by `check_compliance`.
| field | type | description |
|---|---|---|
| `event_id` | str | |
| `kind` | str | e.g. `port_created`, `foc_issued`, `port_activated`. |
| `subject_type`, `subject_id` | str | |
| `created_at` | datetime | |
| `payload` | object | Snapshot of the mutation. |

## 4. **Tools** (27)

### Setup / discovery
**1. `get_provider_profile`**
- Goal: read provider identity, `spid`/`ocn`, `policy_windows`, business-day calendar, `today`; precondition for every deadline derivation.
- Params: none.
- Returns: `ProviderProfile` body.
- Errors: none.

**2. `get_reference_data`**
- Goal: resolve a controlled vocabulary (ports, reasons, statuses) before a write.
- Params: `table` (str, required), `query` (str, default `""`), `limit` (int, default 20).
- Returns: `{ "table": "...", "total_results": int, "items": [...] }`.
- Errors: `unknown_table` when the table name is not in the catalogue.

**3. `list_carriers`**
- Goal: discover a losing/gaining `Carrier` counterparty for a port.
- Params: `carrier_type` (enum, optional), `status` (enum, optional), `limit` (int, default 20).
- Returns: `{ "carriers": [Carrier...], "has_more": bool, "next_cursor": str }`.
- Errors: none.

**4. `list_number_blocks`**
- Goal: discover the provider's assigned blocks for utilization and number lookup.
- Params: `block_status` (enum, optional), `portable` (bool, optional), `limit` (int, default 20).
- Returns: `{ "number_blocks": [NumberBlock...], "has_more": bool, "next_cursor": str }`.
- Errors: none.

**5. `list_numbers`**
- Goal: find a line by number, block, status, or subscriber before porting.
- Params: `telephone_number` (str, optional), `number_block_id` (str, optional), `status` (enum, optional), `subscriber_account_id` (str, optional), `limit` (int, default 20).
- Returns: `{ "numbers": [TelephoneNumber...], "has_more": bool, "next_cursor": str }`.
- Errors: none.

**6. `get_number`**
- Goal: full read of one `TelephoneNumber` with port history.
- Params: `number_id` (str, required).
- Returns: `TelephoneNumber` body with `port_in_history`/`port_out_history`.
- Errors: `not_found`.

**7. `list_subscriber_accounts`**
- Goal: find accounts before porting.
- Params: `q` (str, optional), `status` (enum, optional), `service_type` (enum, optional), `limit` (int, default 20).
- Returns: `{ "subscriber_accounts": [SubscriberAccount...], "has_more": bool, "next_cursor": str }`.
- Errors: none.

**8. `get_subscriber_account`**
- Goal: read one account with its numbers and `port_auth_on_file`.
- Params: `account_id` (str, required).
- Returns: `SubscriberAccount` body.
- Errors: `not_found`.

### Port-in (provider is gaining)
**9. `create_port_in_request`**
- Goal: create a port-in against a losing carrier for a subscriber's number; the core entry of the port-in workflow.
- Params: `telephone_number` (str, required), `subscriber_account_id` (str, required), `losing_carrier_id` (str, required), `service_type` (enum, required), `request_reason` (enum, required), `complex_flag` (bool, default `false`).
- Behavior: validates your target account is `active`, the number is not already in an in-flight port, and the losing carrier is `active`; sets `scope` = `complex` when `complex_flag`, else examines arrangement to mark `simple`; mints `lsr_reference`; computes `due_at` from `requested_at` + `policy_windows` business days; status → `submitted`; writes a `DeskEvent`.
- Returns: `PortRequest` body (with `scope`, `due_at`, `lsr_reference`).
- Errors: `port_invalid_state` (already in flight), `carrier_inactive`, `number_not_assignable`, `subscriber_inactive`.

**10. `verify_authorization`**
- Goal: record the customer-authorization `VerificationRecord` via a sanctioned method; a precondition to activate.
- Params: `port_request_id` (str, required), `method` (enum, required), `verification_source` (str, optional), `engaged_number` (str, optional).
- Behavior: sets the port's `verification`; status `submitted` → `awaiting_verification` if not already; if the method check fails (source invalid), `status` → `declined` with `verification_failed`.
- Returns: `VerificationRecord` body.
- Errors: `port_invalid_state` (not in a verifiable state), `verification_failed`.

**11. `receive_losing_carrier_response`**
- Goal: record the losing carrier's FOC or declination as it "arrives" (an updated state record); a branch point of the port-in.
- Params: `port_request_id` (str, required), `response_type` (enum: `foc` | `decline`, required), `foc_number` (str, optional), `declination_reason` (enum, optional), `notes` (str, optional).
- Behavior: for `foc`, attach the `FirmOrderConfirmation` and set `status` → `in_progress`; for `decline`, attach a `Declination` (reason validated against the FCC list) and set `status` → `declined`. Validates the response is timely against the losing-carrier response window.
- Returns: `PortRequest` body.
- Errors: `port_invalid_state` (already terminal), `invalid_declination_reason`, `response_late`.

**12. `activate_ported_number`**
- Goal: complete the port-in on a received FOC within `due_at`; moves the number to `active` under the subscriber.
- Params: `port_request_id` (str, required).
- Behavior: requires `foc` present and `verification.status=verified`; requires `today <= due_at`; sets the `TelephoneNumber` to `active` under the target account, clears `port_request_id`, appends the port-in history; sets `completed_at`; status → `activated`.
- Returns: updated `TelephoneNumber` body.
- Errors: `port_invalid_state` (no FOC / unverified), `port_overdue`.

**13. `cancel_port_request`**
- Goal: withdraw a pre-completion port-in; recovery path.
- Params: `port_request_id` (str, required), `reason` (str, required).
- Behavior: allowed before `activated`; sets `cancelled_at`, status → `cancelled`, frees the number's in-flight `port_request_id`.
- Returns: `PortRequest` body.
- Errors: `port_invalid_state` (already terminal).

### Port-out (provider is losing)
**14. `receive_port_out_request`**
- Goal: accept an inbound request from a gaining carrier for one of our active portable numbers.
- Params: `gaining_carrier_id` (str, required), `telephone_number` (str, required), `subscriber_account_id` (str, required), `request_reason` (enum, required), `lsr_reference` (str, optional).
- Behavior: rejects if the number is not `active` and `portable`, if it has an in-flight port, or if the subscriber record does not match; otherwise creates the request with `direction=port_out`, `scope` from the arrangement, `status` → `received`.
- Returns: `PortRequest` body.
- Errors: `number_not_portable`, `subscriber_record_mismatch`, `port_invalid_state`, `carrier_inactive`.

**15. `validate_and_acknowledge_port_out`**
- Goal: validate the number/subscriber again and issue the acknowledgment.
- Params: `port_request_id` (str, required), `acknowledgement_ref` (str, required).
- Behavior: confirms the number is still `active`/`portable`, `port_auth_on_file` is satisfied; on success sets `status` → `acknowledged` and mints the acknowledgment; on failure sets `status` → `declined` with `non_responsive_request`.
- Returns: `PortRequest` body.
- Errors: `port_invalid_state`, `subscriber_record_mismatch`.

**16. `complete_port_out`**
- Goal: issue our FOC and release the number; the terminal port-out advance.
- Params: `port_request_id` (str, required), `foc_number` (str, required).
- Behavior: requires `status=acknowledged` and within the response window; attaches the `FirmOrderConfirmation` (`by_carrier_id=CAR-SELF`), sets `TelephoneNumber.status` → `ported_out`, appends `port_out_history`, sets `completed_at`; status → `completed`.
- Returns: updated `TelephoneNumber` + `PortRequest` body.
- Errors: `port_invalid_state`, `port_overdue`.

**17. `decline_port_out`**
- Goal: decline on an FCC-permitted ground; validation of the reason against the reference table.
- Params: `port_request_id` (str, required), `reason` (enum, required), `notes` (str, optional).
- Behavior: sets the `Declination` with the validated reason, sets status → `declined`, keeps the number's status unchanged (still `active`).
- Returns: `PortRequest` body.
- Errors: `invalid_declination_reason`, `port_invalid_state`.

### Port discovery
**18. `get_port_request`**
- Goal: full read of one `PortRequest` with embedded verification, FOC, declination.
- Params: `port_request_id` (str, required).
- Returns: `PortRequest` body.
- Errors: `not_found`.

**19. `list_port_requests`**
- Goal: the working queue of ports by direction/status/scope/due window.
- Params: `direction` (enum, optional), `status` (enum, optional), `scope` (enum, optional), `due_before` (datetime, optional), `limit` (int, default 20).
- Returns: `{ "port_requests": [summary...], "has_more": bool, "next_cursor": str }`.
- Errors: none.

### Disputes / erroneous ports
**20. `file_port_dispute`**
- Goal: open an erroneous-port dispute on a completed port.
- Params: `port_request_id` (str, required), `reason` (enum, required), `notes` (str, optional).
- Behavior: requires the port be terminal; opens a `PortDispute` with `status=filed`; sets `TelephoneNumber.status` per resolution later.
- Returns: `PortDispute` body.
- Errors: `port_invalid_state` (not terminal).

**21. `resolve_port_dispute`**
- Goal: adjudicate the dispute.
- Params: `dispute_id` (str, required), `resolution` (enum: `port_restored` | `upheld` | `no_findings`, required), `notes` (str, optional).
- Behavior: resolves the dispute in `under_review` → `resolved`; on `port_restored` it flags the linked port for `restore_number` (the number is returned to its rightful subscriber).
- Returns: `PortDispute` body.
- Errors: `dispute_invalid_state`.

**22. `restore_number`**
- Goal: reverse a port found erroneous: return the `TelephoneNumber` to its rightful subscriber and open a compensating port-in.
- Params: `port_request_id` (str, required), `target_account_id` (str, required).
- Behavior: requires a resolved dispute with `resolution=port_restored`; moves the `TelephoneNumber` to `active` under `target_account_id`, sets `status` → `active`, closes the dispute, and opens a compensating `PortRequest(direction=port_in)`.
- Returns: updated `TelephoneNumber` + new `PortRequest` body.
- Errors: `dispute_not_resolved`, `port_invalid_state`.

### Regulatory
**23. `submit_number_utilization_filing`**
- Goal: file the semi-annual number-utilization report for the provider's blocks.
- Params: `period` (str, required, e.g. `"2024H2"`), `as_of` (date, default `today`).
- Behavior: computes `assigned_count/number_count` per `NumberBlock`, sets `status=filed`, `due_date`, `submitted_at`, `confirmation_ref`; validates the filing window.
- Returns: `RegulatoryFiling` body.
- Errors: `filing_outside_window`, `filing_incomplete`.

**24. `list_regulatory_filings`**
- Goal: queue of filings by kind/status/period.
- Params: `kind` (enum, optional), `status` (enum, optional), `period` (str, optional), `limit` (int, default 20).
- Returns: `{ "filings": [RegulatoryFiling...], "has_more": bool, "next_cursor": str }`.
- Errors: none.

**25. `list_deadlines`**
- Goal: the derived dated-obligation inventory across ports, disputes, and filings.
- Params: `kind` (enum, optional), `subject_id` (str, optional), `horizon_days` (int, default 30), `include_overdue` (bool, default `true`).
- Returns: `{ "deadlines": [Deadline...] }`.
- Errors: none.

**26. `check_compliance`**
- Goal: audit sweep recomputing every clock and flagging violations with regulatory consequence.
- Params: `horizon_days` (int, default 30), `port_request_id` (str, optional, scope to one port).
- Returns: `{ "violations": [...], "warnings": [...], "open_obligations": int }`.
- Errors: none.

**Excluded as redundant/peripheral:** the full NPAC service-provider-interface message set (no `submit_npac_message`); switch/LRN provisioning end-points (LRN is a static field); wholesale UNE unbundling; per-line billing/tariff administration; thin getters already covered by `list_*` filters.

## 5. **State & Rules**

**PortRequest status machines** (fields: `status`, `requested_at`, `due_at`, `completed_at`):
- **Port-in**: `submitted` → (`verify_authorization`) `awaiting_verification`/`in_progress` → (`receive_losing_carrier_response foc`) `in_progress` → (`activate_ported_number`) `activated` (terminal), **or** (`receive_losing_carrier_response decline`) → `declined` (terminal), **or** (`cancel_port_request`) → `cancelled` (terminal). `activate_ported_number` is the terminal advance and may only run within `due_at`.
- **Port-out**: `received` → (`validate_and_acknowledge_port_out`) `acknowledged` → (`complete_port_out`) `completed` (terminal), **or** → `declined` (terminal). `complete_port_out`/`decline_port_out` are the terminal advances within the response window.

**Temporal rules (measured from `ProviderProfile.today` + business-day calendar):**
- Simple port due = `requested_at + 1 business day`; complex port due = `requested_at + 4 business days` (FCC Part 52 LNP timeframes).
- Losing-carrier response must issue within `1` business day (simple) / `4` (complex) of the request.
- `activate_ported_number`, `complete_port_out`, and `decline_port_out` enforce their windows; a port past `due_at` is flagged `overdue`.
- Authorization must be `verified` before a port-in can activate.

**Cross-entity rules:**
- A port-out may be declined only on an FCC-permitted `declination_reason`; `decline_port_out` validates it.
- A number in `ported_out`, `terminal_invalid`, or `available` status may not port out; `receive_port_out_request` rejects it.
- `receive_port_out_request`/`create_port_in_request` fail when the number already has an in-flight `port_request_id` (one in-flight port per number).
- Only `portable=true` blocks port out; `restore_number` re-establishes an `active` number under the rightful account.

**Dispute/restore:** `file_port_dispute` targets a terminal port; `resolve_port_dispute` with `port_restored` prepares `restore_number`, which is the only path that reverses a completed port.

**Regulatory:** number-utilization filing is due semi-annually (FCC Form 477-style) and is reported from `assigned_count/number_count`; a filing outside its window is rejected.

## 6. **Reference Data** (10–20 entries each)

**carriers** (SPID/OCN): `0110/9213` Acme Regional LEC; `0111/7312` Delta Wireless; `0230/7321` Metro CMRS; `2114/1090` Granite State Tel; `2230/1308` Hawkeye Tel; `3321/2245` Veridian Landline; `4010/3410` Peak Mobile; `2121/0963` Sierra Copper; `5678/8877` Horizon CLEC; `6101/9990` Windmill VoIP; `7021/2811` Cascade Interconnect; `4456/6634` Piedmont Cable; plus `CAR-SELF` (the provider).

**declination_reasons** (FCC-permitted): `customer_not_subscriber`, `subscriber_record_mismatch`, `number_not_assigned`, `number_not_portable`, `incomplete_request`, `invalid_information`, `service_not_orderable`, `duplicate_request`, `non_responsive_request`, `number_segregated`.

**port_reasons**: `relocation`, `bundled_services`, `better_pricing`, `service_quality`, `number_retention`, `switch_carrier`, `scope_change`, `repair_relief`.

**service_types**: `wireless`, `wireline`, `voip`, `voip_var`, `resale`.

**number_statuses**: `available`, `reserved`, `active`, `port_pending_out`, `ported_out`, `pending_port_in`, `disconnected`, `terminal_invalid`.

**port_scope**: `simple`, `complex`.

**dispute_reasons**: `erroneous_port`, `unauthorized_activity`, `service_interruption`, `customer_not_intended`, `duplicate_activity`.

**verification_methods**: `third_party`, `electronic`, `written`.

**filing_kinds**: `number_utilization`, `fcc_477`, `e911_certification`.

**block_statuses**: `assigned`, `reserved`, `aging`.

## 7. **Response Examples**

**Success body (`get_port_request`)** — FCC LNP / LSR / FOC conventions:
```json
{
  "port_request_id": "PORT-000874",
  "direction": "port_in",
  "status": "activated",
  "telephone_number": "2125550147",
  "number_id": "NUM-2125550147",
  "number_block_id": "BLK-2125550",
  "npa_nxx": "2125550",
  "subscriber_account_id": "ACC-2210",
  "service_type": "wireless",
  "scope": "simple",
  "losing_carrier": { "carrier_id": "CAR-0110", "spid": "0110", "ocn": "9213", "carrier_name": "Acme Regional LEC" },
  "request_reason": "switch_carrier",
  "requested_at": "2024-11-04T09:12:00Z",
  "due_at": "2024-11-05T09:12:00Z",
  "verification": { "verification_id": "VER-011", "method": "third_party", "status": "verified",
                     "verified_at": "2024-11-04T09:20:00Z", "verification_source": "VerifyPort LLC" },
  "lsr_reference": "LSR-202410871",
  "foc": { "foc_id": "FOC-22", "foc_number": "FOC-88213", "issued_at": "2024-11-04T15:00:00Z",
           "by_carrier_id": "CAR-0110", "completion_window": "2024-11-05T09:12:00Z", "direction": "port_in" },
  "declination": null,
  "completed_at": "2024-11-04T15:05:00Z",
  "created_at": "2024-11-04T09:12:00Z",
  "updated_at": "2024-11-04T15:05:00Z"
}
```

**List body (`list_port_requests`)**:
```json
{
  "port_requests": [
    { "port_request_id": "PORT-000874", "telephone_number": "2125550147", "direction": "port_in",
      "status": "activated", "scope": "simple", "due_at": "2024-11-05T09:12:00Z", "business_days_remaining": -2 },
    { "port_request_id": "PORT-000881", "telephone_number": "2125550219", "direction": "port_out",
      "status": "acknowledged", "scope": "simple", "due_at": "2024-11-05T11:00:00Z", "business_days_remaining": 1 }
  ],
  "has_more": false,
  "next_cursor": null
}
```

**Error envelope**:
```json
{
  "error": {
    "code": "port_invalid_state",
    "message": "activate_ported_number requires the losing carrier to have issued a Firm Order Confirmation and the authorization to be verified.",
    "fields": ["port_request_id"],
    "regulatory_basis": "47 CFR Part 52, Subpart C"
  }
}
```

**Declination body (`decline_port_out`)**:
```json
{
  "port_request_id": "PORT-000880",
  "status": "declined",
  "declination": {
    "declination_id": "DEC-014",
    "reason": "subscriber_record_mismatch",
    "notes": "Account name recorded differs from the requesting subscriber of record.",
    "issued_at": "2024-11-04T11:22:00Z",
    "by_carrier_id": "CAR-SELF"
  }
}
```

**Deadline row (`list_deadlines`)**:
```json
{
  "deadline_id": "DL-3301",
  "kind": "port_due_complex",
  "subject_type": "PortRequest",
  "subject_id": "PORT-000902",
  "basis_date": "2024-11-02T10:00:00Z",
  "due_date": "2024-11-08T10:00:00Z",
  "business_days_remaining": 3,
  "status": "open",
  "consequence": "Failure to complete the complex port within 4 business days triggers an FCC noncompliance flag and escalates to the NPAC."
}
```