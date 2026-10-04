# ACH Origination & Exception Desk (`AchOriginationExceptionDesk`)

## 1. Direction

A bank-side (ODFI) **ACH origination and exception-management desk** for one financial institution and its commercial originator clients, reproducing the NACHA Operating Rules payment lifecycle — file creation and edit checks, Same Day windows and settlement, inbound returns, Notifications of Change, dishonored/contested returns, ODFI Request for Return (R06), reversals, Reg E unauthorized-debit warranty work, and the Nacha 0.5% / 3.0% / 15.0% return-rate enforcement clocks.

**Gap it fills:** the catalogue owns the *invoice/tax* side of money movement (`ReceivablesCollectionDesk`, `PayrollRunSettlementDesk` — which literally emits a NACHA funding file) but no environment owns the **interbank payment rail itself**. There is no environment with origination windows, settlement dates, return codes, NOC change codes, dishonor/contest windows, or network-level risk thresholds. This is the missing counterparty system to both existing desks: it is the bank that receives the payroll file and reports back R01, C01 and R06.

## 2. Overview

The desk is the system of record for a single ODFI's ACH origination ledger and its inbound exception ledger. Commercial **Originators** (payroll processors, utilities, lenders, subscription billers) hold origination agreements, company identifications, permitted SEC codes and a settlement-date exposure limit; their receivers are held as **ReceiverAccounts** whose consumer debits must be covered by a **ReceiverAuthorization** (the second warranty the ODFI gives the network). Work is done on **AchFiles** made of **AchBatches** of **AchEntries**; a file is edited, edited-checked, submitted inside a Same Day or next-day window, and settled. What comes back is owned here too: **ReturnEntries** (R01–R85), **NotificationsOfChange** (C01–C12), **DishonoredReturns** and **ContestedDishonoredReturns** (R61–R77), **ReturnRequests** (R06, RDFI must respond within 10 banking days), and **ReversalEntries** correcting erroneous originations. Every state advance is gated by a **derived deadline** computed against `DeskProfile.today` on the Federal Reserve banking-day calendar, and the desk continuously scores each originator's 60-day rolling return rates against Nacha's enforcement thresholds.

## 3. Entities

### 3.1 DeskProfile
Purpose: the account seed; supplies `today`, the banking-day calendar, the windows, the Same Day limit in force, the network risk thresholds and the desk's policy windows that every derived deadline reads.
| field | type | constraints / default | description |
|---|---|---|---|
| desk_id | string | pk | Desk key, e.g. `desk_odfi_021040029`. |
| institution_name | string | required | ODFI legal name. |
| routing_number | string | `^\d{9}$`, ABA check digit valid | The ODFI's own routing number; also the first 8 digits of `immediate_origin` (source: NACHA file header, moov-io/ach `FileHeader.ImmediateOrigin`). |
| immediate_origin | string | 10 chars, blank-prefixed 8-digit routing | NACHA file header field 4. |
| city_state | string | required | File-header origin city/state. |
| same_day_enabled | boolean | default true | Whether the desk offers Same Day ACH origination (ODFI participation is optional — Nacha SDA rule). |
| same_day_entry_limit | decimal string | default `1000000.00` | Per-entry Same Day limit in force; taken from the dated `same_day_entry_limits` reference table for `today` (Nacha: $1,000,000 effective 2022-03-18; raised to $10,000,000 effective March 2026). |
| windows | list[dict] | seeded | `[{window_id, submission_deadline_local, settlement_time_local, same_day}]` — see `same_day_windows`. |
| exposure_policy | dict | `{basis: settlement_date, include_same_day: true, include_credits: false}` | How the settlement-date exposure limit is computed. |
| policy_windows | dict | seeded | `{return_response_banking_days: 2, extended_return_days: 60, dishonor_banking_days: 5, contest_banking_days: 2, noc_apply_banking_days: 6, reversal_banking_days: 5, request_return_response_banking_days: 10, retry_window_days: 180, rate_window_days: 60, rate_remediation_days: 30, rate_maintenance_days: 180, prenote_wait_banking_days: 3}`. |
| holiday_calendar | list[string] | seeded | Federal Reserve holiday dates (see `fed_holidays_2026`). |
| today | string | YYYY-MM-DD | Simulated current date; basis of every `days_remaining`. |
| now_local_et | string | ISO-8601 | Simulated current timestamp in ET; basis of window-cutoff math. |

### 3.2 Originator
Purpose: the commercial client whose entries the desk originates and whose return rates the network watches; the party the R06/reinitiation/exposure rules apply to.
| field | type | constraints / default | description |
|---|---|---|---|
| originator_id | string | pk | Originator key. |
| name | string | ≤16 chars on the NACHA batch header | Company name on Company/Batch Header (field 5). |
| company_identification | string | 10 chars, `^[A-Za-z0-9]{10}$` | NACHA company ID (field 6); a malformed value is an R21-class error. |
| originating_dfi_identification | string | 8 digits, first digit = Federal Reserve routing symbol | Value in the Company/Batch Header field 13. |
| funding_account | dict | `{routing_number, account_number_masked, account_type}` | Settlement account for debit exposure. |
| permitted_sec_codes | list[string] | subset of `sec_codes` | Which SEC codes the origination agreement allows. |
| exposure_limit | decimal string | ≥ 0 | Maximum total debits the ODFI will originate for one settlement date (Nacha exposure limit). |
| current_exposure | decimal string | read-only, derived | Total live debits in flight for the originator's next settlement dates. |
| return_rates | dict | read-only, derived | 60-day rolling rates: `{window_start, window_end, debit_count, unauthorized_rate, administrative_rate, overall_rate, thresholds, status, inquiry_deadline_at}` (see §5.6). |
| third_party_sender | boolean | default false | Distinguishes an originator acting as a TPS for sub-originators. |
| agreement_on_file | boolean | default true | Origination agreement + creditworthiness evidence. |
| status | string | enum `active`, `suspended_return_rate`, `suspended_exposure`, `terminated`; default `active` | Non-`active` blocks `submit_file`. |
| created_at / updated_at | string | | Timestamps. |

### 3.3 ReceiverAccount
Purpose: the counterparty the desk debits or credits, as held in the originator's records; carries the standing that decides whether an entry may be originated at all.
| field | type | constraints / default | description |
|---|---|---|---|
| receiver_account_id | string | pk | Account key. |
| originator_id | string | fk | Owning originator. |
| individual_name | string | ≤22 chars | NACHA receiving name (field 7 of Entry Detail); missing value is an R26-class error. |
| receiver_reference | string | ≤22 chars | Originator's customer ID; goes into `identification_number`. |
| routing_number | string | `^\d{9}$`, ABA check digit valid | Receiving DFI identification; an invalid structure is R28/R13-class. |
| account_number_masked | string | last 4 visible | DFI account number (field 2 of Entry Detail). |
| account_type | string | enum `checking`, `savings`, `general_ledger`, `loan` | Selects the transaction-code family (`checking`/`savings`/`GL`/`loan` — moov-io/ach bank-account type enum). |
| status | string | enum `active`, `needs_correction`, `blocked_by_odfi`, `closed_by_rdfi`, `requires_new_authorization`; default `active` | Any non-`active` status blocks new entries in `validate_file`. |
| ach_return_code | string | nullable | "The return code of an ACH transaction that caused the bank account status to change" — moov bank-account field `achReturnCode`. |
| last_return_id | string | nullable fk | Most recent return against this account. |
| noc_hold_until | string | nullable date | Set when an NOC is applied; stale data may not be re-originated. |
| prenote_on_file | boolean | default false | Whether a non-dollar prenotification has settled for this account. |
| prenote_settlement_date | string | nullable | Basis of the prenote wait window. |
| created_at / updated_at | string | | Timestamps. |

### 3.4 ReceiverAuthorization
Purpose: the written/recorded consumer authorization the ODFI warrants to the network; the desk refuses debit entries without it.
| field | type | constraints / default | description |
|---|---|---|---|
| authorization_id | string | pk | Authorization key. |
| receiver_account_id | string | fk | Authorized account. |
| originator_id | string | fk | Party authorized to debit. |
| sec_code | string | enum `PPD`, `WEB`, `TEL`, `CCD`, `CTX` | Rule: `PPD` = written consumer authorization; `WEB` = internet/e-sign authorization; `TEL` = oral authorization of a consumer, recorded; `CCD`/`CTX` = corporate agreement (used by R05/R29 analysis). |
| authorization_type | string | enum `written_consumer`, `web_e_sign`, `oral_recorded_tel`, `corporate_agreement` | Must match `sec_code` or `register_receiver_authorization` refuses. |
| signed_at | string | date ≤ today | Evidentiary date of the authorization. |
| amount_ceiling | decimal string | nullable, ≥ 0 | Maximum per-entry amount the receiver agreed to; a larger live entry refuses. |
| recurring | boolean | default false | Whether standing authorization covers multiple debits. |
| notice_days_advance | integer | default 0 | Advance notice days the receiver was promised (R11 exposure). |
| evidence_ref | string | required for consumer types | Pointer to the stored written statement/SOUP evidence. |
| revoked_at | string | nullable | Set by `revoke_receiver_authorization`; an R07/R10 return sets it as part of the action plan. |
| status | string | enum `valid`, `revoked`, `superseded`, `expired`; default `valid` | Only `valid` satisfies the authorization edit check. |
| expires_at | string | nullable | Optional expiry. |

### 3.5 AchFile
Purpose: aggregate root and state machine for one origination submission — the object whose status, window, settlement date and control totals the desk verifies.
| field | type | constraints / default | description |
|---|---|---|---|
| file_id | string | pk | File key. |
| originator_id | string | fk | Owning originator. |
| file_id_modifier | string | `^[A-Z0-9]$` | NACHA File Header field 9; uniqueness per (originator, file creation date) is the duplicate-file edit. |
| immediate_destination | string | blank-prefixed 9-digit routing, from each batch's RDFI (single-RDFI files only) | File Header field 3. |
| immediate_origin | string | from DeskProfile | File Header field 4. |
| file_creation_date | string | YYMMDD or ISO | File Header field 6. |
| file_creation_time | string | HHMM | File Header field 7. |
| same_day | boolean | default false | Whether Same Day processing is requested. |
| effective_entry_date | string | YYYY-MM-DD, banking day | Nacha rule: for credits the EED is the processing day (Same Day) or 1–2 banking days after; for debits it is 1 banking day after the processing date. Stale/invalid EEDs settle at the next opportunity. |
| window | string | enum `next_day`, `sda_1030`, `sda_1445`, `sda_1645`; null while draft | Assigned at submission. |
| submission_deadline_at | string | read-only | Window cutoff in ET. |
| settlement_date | string | read-only, nullable until originated | Inserted by the receiving ACH operator per Nacha Appendix Three. |
| status | string | enum `draft`, `validated`, `submitted`, `originated`, `rejected`, `settled`, `partially_returned`, `canceled`; default `draft` | State machine in §5.1. |
| batches | list[AchBatch] | ≥ 1 before submit | File contents. |
| total_debit_entry_dollar_amount | decimal string | read-only | NACHA File Control field; must equal the sum of debit entries. |
| total_credit_entry_dollar_amount | decimal string | read-only | NACHA File Control field. |
| batch_count / block_count / entry_addenda_count / entry_hash | integer, integer, integer, string | read-only | NACHA File Control and Batch Control fields (verbatim names from the NACHA control records reproduced in payment APIs). |
| return_summary | dict | read-only | `{return_count, returned_amount, by_code: {...}}`. |
| submitted_at / originated_at | string | read-only | Timestamps. |

### 3.6 AchBatch
Purpose: the SEC-code-scoped unit that carries the company entry description and the retry labeling.
| field | type | constraints / default | description |
|---|---|---|---|
| batch_id | string | pk | Batch key. |
| file_id | string | fk | Owning file. |
| service_class_code | string | enum `200` (mixed), `220` (credits only), `225` (debits only), `280` (automated accounting advices) | Must agree with the entries' transaction codes or `validate_file` raises an R35/R36-class violation. |
| company_name | string | ≤16 chars | Batch Header field 5. |
| company_identification | string | from Originator | Batch Header field 6. |
| sec_code | string | from `sec_codes` | Batch Header field 8. One SEC code per batch. |
| company_entry_description | string | required; `RETRY PYMT` required on reinitiations, `REVERSAL` on reversals | Batch Header field 10 — the field Nacha requires for retry and reversal labeling. |
| company_descriptive_date | string | ≤6 chars, optional; convention `SDHHMM` (`SD1300`/`SD1700`) | Optional Same Day intent indicator per Nacha SDA rule. |
| effective_entry_date | string | banking day | Batch Header field 11. |
| batch_number | integer | 1-based | Batch Header field 12. |
| entries | list[AchEntry] | ≥ 1 | Batch contents. |

### 3.7 AchEntry
Purpose: the single originated item whose trace number is the join key to every return, NOC, dishonor and R06 request.
| field | type | constraints / default | description |
|---|---|---|---|
| entry_id | string | pk | Entry key. |
| batch_id | string | fk | Owning batch. |
| receiver_account_id | string | fk | Receiver debited/credited. |
| transaction_code | string | from `transaction_codes` | Must match account type: 22/23/24 checking, 32/33/34 savings, 41–49 GL, 52–56 loan; credit codes for credits, debit codes for debits. |
| receiving_dfi_identification | string | blank-prefixed 8 digits | From the receiver account. |
| check_digit | string | `^\d$` | Ninth digit of the receiver's routing number. |
| dfi_account_number | string | required | Receiver's account number. |
| amount | decimal string | ≥ 0; must be 0.00 for prenote/zero-dollar codes | Entry Detail field 6. |
| identification_number | string | ≤15 chars | Receiver reference. |
| individual_name | string | ≤22 chars | Receiver name. |
| addenda_indicator | string | enum `0`, `1` | Whether an addenda record follows. |
| trace_number | string | `^[0-9]{15}$` = ODFI 8-digit id + 7-digit ascending sequence | Generated by `set_file_entries`. |
| status | string | enum `draft`, `originated`, `settled`, `returned`, `corrected`, `canceled`; default `draft` | Advances via submit/return/reversal. |
| same_day | boolean | derived from the file | Same-day entries are limited to `DeskProfile.same_day_entry_limit` and may not be IAT/ENR. |
| reinitiation | dict | `{is_retry, retry_count, original_entry_id, original_settlement_date, retry_label}` | Populated by `reinitiate_entry`. |
| return_id | string | nullable fk | The return that closed the entry. |

### 3.8 ReturnEntry
Purpose: the inbound exception that drives the desk's action plans and the originator's risk score.
| field | type | constraints / default | description |
|---|---|---|---|
| return_id | string | pk | Return key. |
| file_id / entry_id | string | fk | The returned original. |
| trace_number | string | matches the original entry | Matching key. |
| return_code | string | from `return_codes` | R01–R85; for ACH returns this is the required return code (Modern Treasury Return object's `code`). |
| reason | string | read-only | Human reason text (Modern Treasury Return `reason`). |
| role | string | enum `receiving`, `originating` | The desk is the ODFI, so its inbound returns carry `role: "receiving"` (Modern Treasury Return `role`). |
| rate_category | string | enum `unauthorized`, `administrative`, `overall`, `none` | Classification used by the risk monitor: R05/R07/R10/R11/R29/R51 → unauthorized; R02/R03/R04 → administrative; every other debit return → overall. |
| original_settlement_date | string | required | Starts every return clock. |
| return_settlement_date | string | required | Settlement of the return itself; starts the dishonor clock. |
| return_deadline_at | string | derived | `original_settlement_date + 2 banking days` for most codes, `+ 60 calendar days` for R05/R07/R10/R11 and the check-conversion extended returns, `next file delivery time` for the formatting codes (R13/R18/R19/R25/R26/R27/R28/R30/R32/R34/R35/R36). |
| timely | boolean | derived | `return_settlement_date ≤ return_deadline_at`; an untimely return is dishonorable with R68. |
| amount | decimal string | | Returned amount. |
| addenda_99 | dict | `{original_trace_number, return_reason_code, date_of_death, original_receiving_dfi, addenda_information}` | Return addenda record contents. |
| action_plan | dict | derived | `{retry_allowed, retry_count_remaining, retry_deadline_at, new_authorization_required, stop_initiation, corrective_resubmit_deadline_at, dishonorable, dishonor_deadline_at}`. |
| status | string | enum `received`, `processed`, `dishonored`, `contested`, `closed`; default `received` | Lifecycle in §5.2. |
| received_at | string | | Timestamp. |

### 3.9 DishonoredReturn
Purpose: the ODFI's counter-move against an improper return (untimely, duplicate, misrouted, erroneous).
| field | type | constraints / default | description |
|---|---|---|---|
| dishonor_id | string | pk | Dishonor key. |
| return_id | string | fk | Return being dishonored. |
| dishonor_code | string | from `dishonored_return_codes` (R61, R62, R67–R72) | Reason for refusing the return. |
| transmitted_at | string | required | Must be within 5 banking days of the return's settlement date. |
| dishonor_deadline_at | string | derived | `return_settlement_date + 5 banking days`. |
| settlement_date | string | nullable, read-only | Dishonor settlement; starts the RDFI's contest clock. |
| contested_by_return_id | string | nullable | Contested dishonored return raised by the RDFI. |
| status | string | enum `transmitted`, `settled`, `contested`, `accepted`; default `transmitted` | Lifecycle in §5.2. |

### 3.10 NotificationOfChange
Purpose: the non-monetary correction the desk must apply to receiver records inside the 6-banking-day window.
| field | type | constraints / default | description |
|---|---|---|---|
| noc_id | string | pk | NOC key. |
| trace_number / entry_id | string | fk | The entry whose data was wrong. |
| change_code | string | from `noc_change_codes` (C01–C12) | Change code carried in the NOC's addenda. |
| corrected_data | dict | `{routing_number, dfi_account_number, transaction_code, individual_id, company_name, company_identification}` | Only the fields the change code authorizes may be sent. |
| received_at | string | required | Basis of the RDFI's 2-banking-day send window and the originator's 6-banking-day apply window. |
| apply_deadline_at | string | derived | `received_at + 6 banking days`. |
| status | string | enum `received`, `applied`, `rejected`, `overdue`; default `received` | Lifecycle in §5.3. |
| applied_at | string | nullable | Set by `apply_notification_of_change`. |
| new_receiver_account_id | string | nullable | Account reseeded with corrected data when the change creates a new account. |
| noc_hold_until | string | derived | `received_at + 2 banking days`: entries carrying the erroneous data are refused until corrected data is in use. |

### 3.11 ReturnRequest
Purpose: the ODFI's R06 request that an RDFI return an entry, with the 10-banking-day response clock.
| field | type | constraints / default | description |
|---|---|---|---|
| request_id | string | pk | Request key. |
| entry_id / trace_number | string | fk | Entry being requested back. |
| reason_code | string | fixed `R06` | "ODFI Requested Return" (expanded so an ODFI may request return of any entry for any reason). |
| reason | string | free text, required | Desk's stated reason. |
| requested_at | string | required | Timestamp. |
| response_deadline_at | string | derived | `requested_at + 10 banking days` (RDFI response rule effective 2025). |
| response | dict | `{response_code, responded_at, response_type: return|denial, note}` | Filled when the RDFI answers. |
| status | string | enum `pending`, `responded`, `overdue`, `closed`; default `pending` | Lifecycle in §5.4. |

### 3.12 ReversalEntry
Purpose: the desk's correction of its own erroneous/duplicate origination, allowed only inside 5 banking days.
| field | type | constraints / default | description |
|---|---|---|---|
| reversal_id | string | pk | Reversal key. |
| original_entry_id / trace_number | string | fk | The erroneous entry. |
| file_id | string | fk | The reversing file. |
| amount | decimal string | must equal the original amount | A reversal of a different amount is an improper reversal. |
| reason_type | string | enum `erroneous_entry`, `duplicate_entry`, `incorrect_amount`, `wrong_receiver`, `unauthorized_origination` | Desk vocabulary for the correction. |
| company_entry_description | string | fixed `REVERSAL` | Nacha requires the reversing entry to be identified as a reversal. |
| window_deadline_at | string | derived | `original_settlement_date + 5 banking days`. |
| not_before_settlement_date | string | derived | A reversal may not settle before the original entry. |
| status | string | enum `created`, `originated`, `settled`, `rejected`; default `created` | |

### 3.13 AchDeadline (derived, never stored)
Purpose: the desk's dated obligation inventory across files, returns, NOCs, dishonors, requests and rate inquiries, computed against `DeskProfile.today`.
`deadline_id, category, entity_ref, obligation, basis_field, basis_at, due_at, banking_days_remaining, days_remaining, status (upcoming|due_soon|overdue|met|missed|waived), consequence, source (URL)`.

### 3.14 LedgerEvent (internal)
Purpose: append-only audit trail (`event_id, entity_type, entity_ref, type (e.g. `file.submitted`, `return.processed`, `noc.applied`, `rate.threshold_exceeded`), origin (desk|originator|fedach_operator|rdfi), created_at, payload_ref`), appended by every mutation tool, surfaced through `get_file`, `get_return` and `check_compliance` rather than a dedicated tool.

### 3.15 ReferenceTable (internal)
Purpose: shipped controlled vocabulary so a client can discover every legal input before writing. Tables: `sec_codes`, `transaction_codes`, `service_class_codes`, `return_codes`, `dishonored_return_codes`, `noc_change_codes`, `same_day_windows`, `same_day_entry_limits`, `return_rate_thresholds`, `file_record_types`, `deadline_categories`, `fed_holidays_2026`, `receiver_account_statuses`, `originator_statuses`.

## 4. Tools (29)

### Profile & discovery
1. **get_desk_profile** — *use case: precondition every workflow.* Params: none. Returns DeskProfile incl. `today`, `now_local_et`, next banking day, windows, `same_day_entry_limit`, `policy_windows`, `holiday_calendar`. Read-only; no refusal path.
2. **get_reference_data** — *use case: discover legal inputs before any write.* Params: `table` (default null = all), `query`, `limit` (default 50). Returns `{table, total_results, items[]}`. Refuses unknown table.

### Originator administration
3. **list_originators** — *discover the originator_id.* Params: `status`, `sec_code`, `query`, `limit` (25), `offset` (0). Returns `{originators[], total_elements, page}`. Refuses invalid pagination.
4. **get_originator** — *read exposure, permitted SEC codes and the return-rate monitor before submitting.* Params: `originator_id`. Returns Originator with `return_rates` block and `deadlines[]`. Refuses unknown id (`not_found`).
5. **update_originator_limits** — *advance/recover: raise exposure so a file can settle, change permitted SEC codes, suspend or reinstate.* Params: `originator_id`, `exposure_limit` (nullable), `permitted_sec_codes` (nullable), `status` (nullable), `third_party_sender` (nullable). Refuses a limit below the originator's outstanding exposure, an unknown SEC code, or terminating an originator with unsettled originated files.

### Receiver standing
6. **list_receiver_accounts** — *find the receiver whose standing blocks an entry.* Params: `originator_id`, `status`, `routing_number`, `query`, `limit`, `offset`. Returns `{receiver_accounts[], total_elements, page}`.
7. **get_receiver_account** — *read standing, authorization, last return and NOC hold before writing.* Params: `receiver_account_id`. Returns the account with nested `authorization`, `last_return`, `notifications_of_change[]`, `noc_hold_until`.
8. **register_receiver_authorization** — *make a consumer debit lawful before origination.* Params: `receiver_account_id`, `sec_code`, `authorization_type`, `signed_at`, `amount_ceiling`, `recurring` (false), `notice_days_advance` (0), `evidence_ref`, `expires_at`. Refuses a `sec_code`/`authorization_type` mismatch (e.g. WEB without e-sign evidence), a `signed_at` in the future, an account in `closed_by_rdfi`.
9. **revoke_receiver_authorization** — *recovery after R07/R10: stop initiation immediately.* Params: `receiver_account_id`, `authorization_id`, `revoked_at`, `source`, `reason`. Sets the authorization to `revoked` and the account to `requires_new_authorization`; blocks reinitiation of any entry to that account. Refuses an unknown or already-revoked authorization.
10. **update_receiver_account** — *recovery/advance: apply corrected bank data, block or unblock.* Params: `receiver_account_id`, `routing_number`, `account_number`, `account_type`, `individual_name`, `status`, `block_reason`. Validates the ABA check digit; refuses `active` while `requires_new_authorization` has no `valid` authorization; refuses applying `routing_number` differing from the last applied NOC's corrected routing.

### Origination
11. **create_ach_file** — *open a submission; the main state advance on the origination side.* Params: `originator_id`, `sec_code`, `effective_entry_date`, `same_day` (false), `company_entry_description`, `company_descriptive_date` (nullable; `SD1300`/`SD1700` convention), `file_id_modifier`, `service_class_code` (225 for debits, 220 for credits). Returns the draft file with `window`, `submission_deadline_at`, `effective_entry_date` derived. Refuses a SEC code outside `permitted_sec_codes`; refuses an Effective Entry Date that violates the credit (0/1/2 banking days) or debit (1 banking day) rule; refuses a duplicate `(originator, file_creation_date, file_id_modifier)`.
12. **set_file_entries** — *populate the file with entries.* Params: `file_id`, `batch_number`, `entries[]` (each `{receiver_account_id, transaction_code, amount, identification_number, individual_name, addenda_indicator, addenda_content}`), `replace` (true). Generates trace numbers (ODFI id + ascending 7 digits), recomputes control totals, refuses amount > 0 on prenote/zero-dollar codes, refuses entries on files that are not `draft`/`validated`.
13. **validate_file** — *the edit-check gate; the tool that must be satisfied before money moves.* Params: `file_id`. Returns `{file_id, status, control_totals, violations[], warnings[]}` where each violation is `{code, message, severity, entry_ref, source}`. Detects at least: routing-number check digit, invalid transaction code, SEC/transaction-code mismatch, service-class mismatch, missing consumer authorization, blocked receiver account, stale data after an applied NOC, Same Day limit exceeded, Same Day ineligible (IAT/ENR), Effective Entry Date out of range, duplicate trace number, exposure limit exceeded, company identification malformed, individual name missing, CTX addenda missing. Read-only.
14. **submit_file** — *originate: assign the window, settle.* Params: `file_id`, `window` (nullable; `next_day`, `sda_1030`, `sda_1445`, `sda_1645`), `confirm_total_debit`. Behavior: requires `validated`; enforces the window cutoff against `now_local_et` (refuses past cutoff and names the next available window); enforces exposure; on success sets `submitted` → `originated` with an operator acceptance receipt, inserts `settlement_date`, marks entries `originated`, and accrues exposure. Refuses unvalidated files, unaccepted windows, exposure breaches, suspended originators.
15. **get_file** — *verification read.* Params: `file_id`, `include_entries` (false). Returns the file with control totals, settlement, raw records and return summary. Refuses unknown id.
16. **list_files** — *dated inventory of origination.* Params: `originator_id`, `status`, `sec_code`, `same_day`, `effective_entry_date`, `settlement_date`, `limit` (25), `offset`.
17. **cancel_file** — *recovery: kill a mis-built file before submission and release exposure.* Params: `file_id`, `reason`. Allowed only from `draft`/`validated`; refuses `submitted`/`originated` (use `originate_reversal`).
18. **originate_reversal** — *recovery: undo an erroneous or duplicate origination.* Params: `original_entry_id`, `reason_type`, `reason`, `same_day` (false). Creates the reversing file/batch with `company_entry_description = REVERSAL` and the same amount/trace, refuses after 5 banking days from the original settlement date, refuses a reversal that would settle before the original, refuses if the original was already returned, refuses if a reversal already exists for that trace.

### Inbound exceptions
19. **list_returns** — *work the exception queue.* Params: `originator_id`, `status`, `return_code`, `rate_category`, `settlement_from`, `settlement_to`, `timely`, `limit`, `offset`.
20. **get_return** — *read code, time frames and the derived action plan before acting.* Params: `return_id`, `include_addenda` (true).
21. **process_inbound_return** — *the central exception advance: accept the return and let the code set the action.* Params: `return_id`, `action` (nullable; `accept`, `dishonor`, `route_to_retry`), `note`. Effects: sets `processed`, updates the ReceiverAccount `ach_return_code`/`status`, recomputes the originator's 60-day rolling rates, and writes the action plan's deadlines (dishonor window, 60-day corrective window, 180-day retry window). Refuses an already-processed return; refuses `accept` on an untimely return (forces `dishonor`).
22. **reinitiate_entry** — *the only sanctioned retry path.* Params: `return_id`, `effective_entry_date`, `company_entry_description` (must be `RETRY PYMT` for a reinitiation), `same_day` (false). Rules enforced: R01/R09 → at most 2 retries, all within 180 days of the original settlement date, identical entry data; R08 → a new `valid` authorization is required; R11 → one corrective resubmission within 60 days with no new authorization; R05/R07/R10/R29/R51 → refused outright. Refuses when the receiver account is `blocked_by_odfi`/`requires_new_authorization`.
23. **dishonor_return** — *counter-move against a bad return.* Params: `return_id`, `dishonor_code` (`R61`,`R62`,`R67`,`R68`,`R69`,`R70`,`R71`,`R72`), `note`. Refuses more than 5 banking days after the return's settlement date; refuses a code whose condition is unmet (e.g. R68 only for an untimely return, R67 only for a duplicate return, R61 only for a misrouted return).
24. **contest_dishonored_return** — *final step of the bank-to-bank exchange.* Params: `dishonor_id`, `contest_code` (`R73`,`R74`,`R75`,`R76`,`R77`), `note`. Must be within 2 banking days of the dishonor's settlement date; refuses an earlier contest or a missing dishonor.

### Corrections
25. **list_notifications_of_change** — *find NOCs approaching the 6-banking-day apply deadline.* Params: `originator_id`, `change_code`, `status`, `received_from`, `received_to`, `limit`, `offset`.
26. **apply_notification_of_change** — *apply the correction to the receiver record.* Params: `noc_id`, `corrected_data` (each field optional; must match what the change code authorizes), `create_new_account` (false). Validates the corrected routing check digit; for C01/C02/C03/C06/C07 rewrites the account data; for C04/C09 rewrites name/individual ID; for C10/C11/C12 rewrites company name/identification on the Originator. Sets `noc_hold_until`, clears the deadline, refuses an already-applied NOC, refuses incomplete data for the code, warns (and raises a compliance warning) when applied after `apply_deadline_at`.
27. **request_return** — *ODFI recovery path: ask the RDFI to return an entry.* Params: `entry_id`, `reason`, `reason_code` (fixed R06), `same_day` (false). Creates the request with `response_deadline_at = requested_at + 10 banking days`; refuses a draft entry, an entry that has already been returned, or an entry settled outside the request window. Also records the RDFI response when supplied.

### Derived views
28. **list_deadlines** — *the desk's dated obligation inventory.* Params: `scope` (`desk`|`originator_id`|`file_id`|`return_id`), `category`, `horizon_days` (30), `include_overdue` (true). Returns deadlines with `category, entity_ref, obligation, basis_field, basis_at, due_at, banking_days_remaining, status, consequence, source`.
29. **check_compliance** — *audit gate; never mutates.* Params: `originator_id`, `as_of` (default `today`), `horizon_days` (30). Returns `{as_of, scope, violations[], warnings[]}` with `{code, message, regulation_or_source, entity_ref, amount_affected}`. Codes include `UNAUTHORIZED_RETURN_RATE_EXCEEDED`, `ADMINISTRATIVE_RETURN_RATE_EXCEEDED`, `OVERALL_RETURN_RATE_EXCEEDED`, `RETURN_RATE_INQUIRY_DEADLINE`, `REINITIATION_LIMIT_EXCEEDED`, `PROHIBITED_REINITIATION`, `MISSING_CONSUMER_AUTHORIZATION`, `RETRY_LABEL_MISSING`, `SAME_DAY_LIMIT_EXCEEDED`, `EXPOSURE_LIMIT_EXCEEDED`, `NOC_NOT_APPLIED_WITHIN_6_BANKING_DAYS`, `REQUEST_RETURN_RESPONSE_OVERDUE`, `DISHONOR_WINDOW_MISSED`, `CONTEST_WINDOW_MISSED`, `REVERSAL_WINDOW_MISSED`, `DUPLICATE_FILE_EDIT`, `UNTIMELY_RETURN_DISHONORABLE`, `EFFECTIVE_ENTRY_DATE_INVALID`, `HOLIDAY_SETTLEMENT_DATE`.

**Excluded as redundant/peripheral:** the source material's file-creation utilities (`POST /files/{fileID}` plaintext upload, `GET /files` in moov-io/ach), account/wallet CRUD, card and RTP rails, refunds/disputes for other rails, Same Day entry fee billing, operator accounting advices (ATX/ADV), regulator filing endpoints, and every pure getter that duplicates a nested read already returned by `get_file` / `get_return` / `get_originator` (e.g. separate `get_batch`, `get_entry`, `get_addenda`).

## 5. State & Rules

**5.1 File state machine.** `draft → validated → submitted → originated → settled`, with side branches `rejected` (operator edit failure), `partially_returned`, `canceled` (draft/validated only). A file cannot be edited after `submitted`; entries become immutable at `originated`. `settlement_date` is *inserted by the receiving ACH operator* — the desk may only project it: for credits it equals the Effective Entry Date, for debits it is the banking day following the processing date, and it is pushed to the next banking day when a Same Day entry is received after the window deadline, exceeds the Same Day limit, or bears SEC code IAT or ENR (Nacha Appendix Three, as reproduced in the SDA rule text).

**5.2 Return lifecycle and the bank-to-bank exchange.** `receivable → received → processed → (dishonored → (contested → accepted)) → closed`. A return must be dishonorable-ready for 5 banking days after its settlement date; a dishonor of an R62 return may itself be contested by the RDFI within 2 banking days of the dishonor's settlement date. An untimely return is dishonorable with R68; a duplicate with R67; a misrouted one with R61.

**5.3 NOC lifecycle.** RDFI must send a NOC within 2 banking days of the original entry's settlement date; the desk must apply it within **6 banking days** of receipt (Modern Treasury, Nacha practice) and, from `received_at + 2 banking days`, may not re-originate the erroneous data. `applied` requires the code-appropriate corrected fields; `overdue` after the deadline raises a compliance warning.

**5.4 R06 request lifecycle.** `pending → responded` inside 10 banking days of `requested_at` (2025 Nacha rule), else `overdue`.

**5.5 Reinitiation legality matrix (the desk's hardest rule).**
| return code | reinitiation position | constraint |
|---|---|---|
| R01, R09 | allowed | max **2** retries, all within **180 days** of the original settlement date, labeled `RETRY PYMT`, identical entry data |
| R08 (stop payment) | conditional | only with a **new valid receiver authorization** |
| R11 | allowed once | correct the error and resubmit within **60 days**, no new authorization required; R11 still counts toward the unauthorized rate |
| R05, R07, R10, R29, R51 | **prohibited** | never re-present; R07/R10 additionally revoke the authorization and set the account to `requires_new_authorization`/`blocked_by_odfi` |
| R02, R03, R04 | stop as-is | corrected/new account details required before any further entry |

All reinitiations are refused once the account is blocked, and `reinitiate_entry` writes `reinitiation.retry_count` so that the third attempt on an R01/R09 is impossible.

**5.6 Return-rate enforcement clocks.** Three rates are computed over a **60-day rolling window** as `returns in category ÷ total debits (returns + completed debits)`: unauthorized ≤ **0.5%** (R05, R07, R10, R11, R29, R51), administrative ≤ **3.0%** (R02, R03, R04), overall ≤ **15.0%**. Breaching the unauthorized threshold is an enforcement matter; breaching the administrative or overall level opens an inquiry in which the ODFI has **30 days** to bring the rate down and must hold it down for a further **180 days**, or the case moves to the National System of Fines. These clocks surface as `RETURN_RATE_*` deadlines and violations.

**5.7 Reversal rules.** A reversal must be transmitted so that it is available to the RDFI within **5 banking days** following the original settlement date, must not settle before the original, must carry `REVERSAL` in the company entry description, and is Same Day eligible subject to the Same Day limit. Improper use of reversals (beyond the permitted corrections) is itself a rules violation.

**5.8 Exposure.** For each settlement date, the sum of an originator's live debit entries (including Same Day) may not exceed `exposure_limit`; `submit_file` refuses a breach and `submit_file`/`cancel_file`/`process_inbound_return` recompute `current_exposure`. A return releases exposure; a dishonored return re-accrues it.

**5.9 Temporal math.** All deadlines are computed in **banking days** against `DeskProfile.today`, weekday weekdays minus `holiday_calendar`. Same Day windows carry fixed ET deadlines (`10:30`, `14:45`, `16:45`) with settlement at `13:00`, `17:00`, `18:00` ET. Entry money movement is only permitted for a `validated` file, and `settlement_date` may never fall on a holiday.

**5.10 Cross-entity invariants.** (a) A debit entry with SEC PPD/WEB/TEL requires a `valid` ReceiverAuthorization whose `amount_ceiling` covers the amount and whose type matches the SEC code. (b) A ReceiverAccount in `blocked_by_odfi`, `closed_by_rdfi` or `requires_new_authorization` cannot be entered into a file. (c) After an applied NOC, the corrected data must be used — `validate_file` refuses the stale routing/account pair. (d) `AchFile` control totals must equal the sum of entry amounts and the batch service class must agree with transaction code direction. (e) Every mutation appends a LedgerEvent; no tool deletes one.

## 6. Reference Data

**`sec_codes`** (16) — source: Nacha Standard Entry Class codes as enumerated in the SDA rule glossary and payment-API documentation (`PPD`, `CCD`, `CTX`, `WEB`, `TEL` appear verbatim in Moov's `achDetails` SEC-code enum).
| code | name | consumer / corporate | monetary | key rule |
|---|---|---|---|---|
| PPD | Prearranged Payment and Deposit | consumer | yes | written consumer authorization required |
| CCD | Cash Concentration or Disbursement | corporate | yes | corporate agreement; R29/R05 exposure |
| CTX | Corporate Trade Exchange | corporate | yes | addenda required (R25-class if missing) |
| WEB | Internet-Initiated/Mobile Entry | consumer | yes | authorization must be internet/e-sign authenticated; R05/R07/R10 exposure |
| TEL | Telephone-Initiated Entry | consumer | yes | oral authorization, recorded |
| ARC | Accounts Receivable Conversion | consumer | yes | check conversion family |
| BOC | Back Office Conversion | consumer | yes | check conversion family |
| POP | Point-of-Purchase | consumer | yes | check conversion family |
| RCK | Re-presented Check | consumer | yes | excluded from overall return-rate math |
| XCK | Destroyed Check | consumer | yes | 60-day return window |
| IAT | International ACH Transaction | both | yes | cannot be a Same Day Entry; OFAC screening burden |
| ENR | Automated Enrollment Entry | consumer | no | cannot be a Same Day Entry; non-monetary |
| TRC / TRX | Truncated Check / Truncated Check (TRX) | consumer | yes | treated as ordinary SEC codes for Same Day |
| COR | Automated Notification of Change | both | no | carries NOC addenda |
| MTE | Machine Transfer Entry | consumer | yes | ATM-originated |
| ADV | Automated Accounting Advice | corporate | no | excludes from return-rate math |

**`transaction_codes`** (14) — source: NACHA Entry Detail transaction-code family (checking 22–29, savings 32–39, GL 41–49, loan 51–56).
`22` checking credit, `23` checking credit prenotification, `24` checking zero-dollar with remittance data, `27` checking debit, `28` checking debit prenotification, `29` checking zero-dollar debit (ACK), `32` savings credit, `33` savings credit prenote, `34` savings zero-dollar credit, `37` savings debit, `38` savings debit prenote, `39` savings zero-dollar debit, `52` loan credit, `55` loan debit.

**`service_class_codes`** (4): `200` mixed debits and credits, `220` credits only, `225` debits only, `280` automated accounting advices.

**`return_codes`** (20) — titles, time frames and re-presentment positions reproduced from the published R01–R85 reference (Modern Treasury's R01–R85 reference, as compiled by Eco) and the Nacha return-rate/enforcement pages.
| code | title | return time frame | rate category | reinitiable |
|---|---|---|---|---|
| R01 | Insufficient Funds | 2 banking days | overall | yes, ≤2 in 180 days |
| R02 | Account Closed | 2 banking days | administrative | no |
| R03 | No Account / Unable to Locate Account | 2 banking days | administrative | no |
| R04 | Invalid Account Number Structure | 2 banking days | administrative | no |
| R05 | Unauthorized Debit to Consumer Account Using Corporate SEC Code | 60 calendar days | unauthorized | never |
| R06 | ODFI Requested Return | undefined | none | n/a |
| R07 | Authorization Revoked by Customer | 60 calendar days | unauthorized | new authorization only |
| R08 | Payment Stopped | 2 banking days | overall | new authorization only |
| R09 | Uncollected Funds | 2 banking days | overall | yes, ≤2 in 180 days |
| R10 | Originator Not Known and/or Not Authorized | 60 calendar days | unauthorized | never |
| R11 | Entry Not in Accordance with Terms of Authorization | 60 calendar days | unauthorized | correct and resubmit within 60 days |
| R12 | Account Sold to Another DFI | 2 banking days | overall | with new routing |
| R13 | Invalid ACH Routing Number | next file delivery time | overall | after correction |
| R14 | Representative Payee Deceased | 2 banking days | overall | no |
| R15 | Beneficiary or Account Holder Deceased | 2 banking days | overall | no |
| R16 | Account Frozen / Returned per OFAC | 2 banking days | overall | no; escalate to compliance |
| R17 | File Record Edit Criteria / Suspicious Entry | 2 banking days | overall | after review |
| R20 | Non-Transaction Account | 2 banking days | overall | no |
| R24 | Duplicate Entry | 2 banking days | overall | accept return |
| R29 | Corporate Customer Advises Not Authorized | 2 banking days | unauthorized | never |

**`dishonored_return_codes`** (13): `R61` Misrouted Return, `R62` Return of Erroneous or Reversing Debit, `R67` Duplicate Return, `R68` Untimely Return, `R69` Field Error(s), `R70` Permissible Return Not Accepted/Not Requested by ODFI, `R71` Misrouted Dishonored Return, `R72` Untimely Dishonored Return (all dishonor codes, 5-banking-day window), `R73` Timely Original Return, `R74` Corrected Return, `R75` Return Not a Duplicate, `R76` No Errors Found, `R77` Non-Acceptance of R62 Dishonored Return (contest codes, 2-banking-day window). Source: the published R61–R77 group.

**`noc_change_codes`** (12) — source: VeriCheck's NOC code table and Modern Treasury's NOC reference (Modern Treasury notes "over 50 different NOC codes" exist; these are the published common set).
`C01` Incorrect bank account number (DFI account number wrong/misformatted) · `C02` Incorrect transit/routing number · `C03` Incorrect transit/routing number and bank account number · `C04` Bank account name change · `C05` Incorrect payment code (demand vs savings transaction code) · `C06` Incorrect bank account number and transit code · `C07` Incorrect transit/routing number, bank account number and payment code · `C08` Corrected foreign routing number · `C09` Incorrect individual ID number · `C10` Incorrect company name · `C11` Incorrect company identification · `C12` Incorrect company name and company ID.

**`same_day_windows`** (3) — source: Nacha Same Day ACH rule (10:30 AM ET → 1:00 PM settlement; 2:45 PM ET → 5:00 PM) plus the added third window allowing submission until 4:45 PM ET with 6:00 PM settlement.
`{window_id: sda_1030, submission_deadline_local: "10:30", settlement_time_local: "13:00", same_day: true}` · `{sda_1445, "14:45", "17:00", true}` · `{sda_1645, "16:45", "18:00", true}` · plus `next_day` (`"16:45"` file delivery, settlement next banking day, `same_day: false`).

**`same_day_entry_limits`** (dated rows): `25000.00` effective 2016-09-23 · `100000.00` effective 2020-03-20 · `1000000.00` effective 2022-03-18 · `10000000.00` effective 2026-03 (Nacha rule raising the per-payment limit to $10 million). The desk must select the row effective on `today`.

**`return_rate_thresholds`** (3): unauthorized 0.005 over codes R05, R07, R10, R11, R29, R51 · administrative 0.03 over R02, R03, R04 · overall 0.15 over all debit returns excluding RCK. Measurement window 60 days; remediation 30 days then 180 days of maintenance.

**`file_record_types`** (6): File Header (`1`), Company/Batch Header (`5`), Entry Detail (`6`), Addenda (`7`), Company/Batch Control (`8`), File Control (`9`), with the standard field inventory (file: `immediate_destination`, `immediate_origin`, `file_creation_date`, `file_creation_time`, `file_id_modifier`, `record_size`, `blocking_factor`, `format_code`; batch: `service_class_code`, `company_name`, `company_identification`, `sec_code`, `company_entry_description`, `company_descriptive_date`, `effective_entry_date`, `originating_dfi_identification`, `batch_number`; control: `batch_count`, `block_count`, `entry_addenda_count`, `entry_hash`, `total_debit_entry_dollar_amount`, `total_credit_entry_dollar_amount`).

**`fed_holidays_2026`** (11): 2026-01-01 New Year's Day · 2026-01-19 MLK Jr. Day · 2026-02-16 Washington's Birthday · 2026-05-25 Memorial Day · 2026-06-19 Juneteenth · 2026-07-03 Independence Day (observed) · 2026-09-07 Labor Day · 2026-10-12 Columbus Day · 2026-11-11 Veterans Day · 2026-11-26 Thanksgiving · 2026-12-25 Christmas.

**`deadline_categories`** (14): `window_cutoff`, `origination_settlement`, `return_response`, `extended_return_response`, `dishonor_window`, `contest_window`, `noc_apply`, `request_return_response`, `reinitiation_deadline`, `corrective_resubmit_60_day`, `reversal_window`, `unauthorized_rate_inquiry`, `rate_remediation_30_day`, `rate_maintenance_180_day`.

**`receiver_account_statuses`** (5) and **`originator_statuses`** (4) as defined in §3.

## 7. Response Examples

Field names below are reproduced from the cited public contracts; the composition is the desk's own.

**7.1 `get_desk_profile`**
```json
{
  "desk_id": "desk_odfi_021040029",
  "institution_name": "Harborline Bank, N.A.",
  "routing_number": "021040029",
  "immediate_origin": " 02104002",
  "city_state": "Newark NJ",
  "same_day_enabled": true,
  "same_day_entry_limit": "1000000.00",
  "windows": [
    {"window_id": "next_day",  "submission_deadline_local": "16:45", "settlement_time_local": null,   "same_day": false},
    {"window_id": "sda_1030",  "submission_deadline_local": "10:30", "settlement_time_local": "13:00", "same_day": true},
    {"window_id": "sda_1445",  "submission_deadline_local": "14:45", "settlement_time_local": "17:00", "same_day": true},
    {"window_id": "sda_1645",  "submission_deadline_local": "16:45", "settlement_time_local": "18:00", "same_day": true}
  ],
  "policy_windows": {"return_response_banking_days": 2, "extended_return_days": 60, "dishonor_banking_days": 5,
                     "contest_banking_days": 2, "noc_apply_banking_days": 6, "reversal_banking_days": 5,
                     "request_return_response_banking_days": 10, "retry_window_days": 180, "rate_window_days": 60,
                     "rate_remediation_days": 30, "rate_maintenance_days": 180, "prenote_wait_banking_days": 3},
  "today": "2026-06-30",
  "now_local_et": "2026-06-30T11:12:00-04:00",
  "next_banking_day": "2026-07-01",
  "holiday_calendar": ["2026-07-03"]
}
```

**7.2 `get_reference_data` (table = `return_codes`, first rows)** — shape `{table, total_results, items[]}`; an unknown table returns the refusal object (7.9).
```json
{
  "table": "return_codes",
  "total_results": 20,
  "items": [
    {"code": "R01", "title": "Insufficient Funds", "time_frame": "2 banking days",
     "rate_category": "overall", "reinitiable": true, "max_reinitiations": 2, "reinitiation_window_days": 180},
    {"code": "R10", "title": "Originator Not Known and/or Not Authorized", "time_frame": "60 calendar days",
     "rate_category": "unauthorized", "reinitiable": false,
     "note": "Timely R10 leaves no further recovery path under Nacha rules; do not re-present."},
    {"code": "R11", "title": "Entry Not in Accordance with Terms of Authorization", "time_frame": "60 calendar days",
     "rate_category": "unauthorized", "reinitiable": true, "max_reinitiations": 1, "reinitiation_window_days": 60,
     "requires_new_authorization": false}
  ]
}
```

**7.3 `get_originator`**
```json
{
  "originator_id": "org_9f21c4",
  "name": "Northvale Payroll Services",
  "company_identification": "1234567890",
  "originating_dfi_identification": "02104002",
  "funding_account": {"routing_number": "021040029", "account_number_masked": "****4471", "account_type": "checking"},
  "permitted_sec_codes": ["PPD", "CCD", "WEB", "TEL"],
  "exposure_limit": "2500000.00",
  "current_exposure": "1184300.00",
  "third_party_sender": true,
  "agreement_on_file": true,
  "status": "active",
  "return_rates": {
    "window_start": "2026-05-01", "window_end": "2026-06-30",
    "debit_count": 48211,
    "unauthorized_rate": 0.0062,
    "administrative_rate": 0.0131,
    "overall_rate": 0.0427,
    "thresholds": {"unauthorized": 0.005, "administrative": 0.03, "overall": 0.15},
    "status": "inquiry_open",
    "inquiry_deadline_at": "2026-07-30",
    "maintenance_deadline_at": "2027-01-26"
  },
  "deadlines": [
    {"deadline_id": "DDL-ATT-8841", "category": "unauthorized_rate_inquiry",
     "entity_ref": "org_9f21c4", "obligation": "Reduce unauthorized debit return rate below 0.5%",
     "basis_field": "return_rates.unauthorized_rate", "basis_at": "0.0062",
     "due_at": "2026-07-30", "banking_days_remaining": 21, "status": "due_soon",
     "consequence": "Case advances to the National System of Fines if the rate is not reduced for 30 days and held 180 days",
     "source": "https://www.nacha.org/rules/ach-network-risk-and-enforcement-topics"}
  ]
}
```

**7.4 `get_receiver_account`**
```json
{
  "receiver_account_id": "ra_55120",
  "originator_id": "org_9f21c4",
  "individual_name": "Jules Jackson",
  "receiver_reference": "CUST-77120",
  "routing_number": "121000248",
  "account_number_masked": "****2000",
  "account_type": "checking",
  "status": "requires_new_authorization",
  "ach_return_code": "R07",
  "last_return_id": "ret_778201",
  "noc_hold_until": null,
  "prenote_on_file": true,
  "prenote_settlement_date": "2026-05-04",
  "authorization": {
    "authorization_id": "auth_33219", "sec_code": "WEB", "authorization_type": "web_e_sign",
    "signed_at": "2025-11-02", "amount_ceiling": "199.00", "recurring": true,
    "notice_days_advance": 3, "evidence_ref": "s3://auth-evidence/33219.pdf",
    "revoked_at": "2026-06-18", "status": "revoked"
  },
  "notifications_of_change": [],
  "return_history": [{"return_id": "ret_778201", "return_code": "R07",
                      "original_settlement_date": "2026-06-01", "return_settlement_date": "2026-06-18",
                      "rate_category": "unauthorized", "timely": true}]
}
```

**7.5 `create_ach_file`** (draft; window and deadline derived)
```json
{
  "file_id": "file_20260630_9f21c4_A",
  "originator_id": "org_9f21c4",
  "status": "draft",
  "same_day": false,
  "file_id_modifier": "A",
  "file_creation_date": "2026-06-30",
  "file_creation_time": "1112",
  "immediate_destination": " 121000248",
  "immediate_origin": " 02104002",
  "effective_entry_date": "2026-07-01",
  "window": "next_day",
  "submission_deadline_at": "2026-06-30T16:45:00-04:00",
  "projected_settlement_date": "2026-07-01",
  "service_class_code": "225",
  "sec_code": "WEB",
  "company_entry_description": "MONTHLY BILL",
  "batches": [],
  "total_debit_entry_dollar_amount": "0.00",
  "total_credit_entry_dollar_amount": "0.00",
  "created_at": "2026-06-30T11:12:04-04:00"
}
```

**7.6 `validate_file`** — violations block (read-only; nothing changes)
```json
{
  "file_id": "file_20260630_9f21c4_A",
  "status": "draft",
  "control_totals": {"batch_count": 1, "block_count": 1, "entry_addenda_count": 3,
                     "entry_hash": "0910234061", "total_debit_entry_dollar_amount": "412.63",
                     "total_credit_entry_dollar_amount": "0.00"},
  "violations": [
    {"code": "MISSING_CONSUMER_AUTHORIZATION", "severity": "error",
     "message": "WEB debit for receiver account ra_55120 has no valid authorization",
     "entry_ref": "ent_00000012", "source": "https://www.nacha.org/rules/differentiating-unauthorized-return-reasons"},
    {"code": "ROUTING_NUMBER_CHECK_DIGIT", "severity": "error",
     "message": "Receiving DFI identification 121000249 fails the ABA check digit (R28-class edit)",
     "entry_ref": "ent_00000013", "source": "https://www.moderntreasury.com/learn/ach-return-code-reference"}
  ],
  "warnings": [
    {"code": "EXPOSURE_NEAR_LIMIT", "severity": "warning",
     "message": "Projected settlement-date debits 2,431,900.00 exceed 90% of exposure_limit 2,500,000.00"}
  ]
}
```

**7.7 `submit_file`**
```json
{
  "file_id": "file_20260630_9f21c4_A",
  "status": "originated",
  "window": "next_day",
  "submitted_at": "2026-06-30T11:14:52-04:00",
  "submission_deadline_at": "2026-06-30T16:45:00-04:00",
  "effective_entry_date": "2026-07-01",
  "settlement_date": "2026-07-01",
  "file_id_modifier": "A",
  "operator_receipt": {"accepted": true, "receipt_id": "fedach_rcpt_77120934", "accepted_at": "2026-06-30T11:15:03-04:00"},
  "control_totals": {"batch_count": 1, "entry_addenda_count": 3, "entry_hash": "0910234061",
                     "total_debit_entry_dollar_amount": "412.63"},
  "current_exposure": "1184712.63",
  "exposure_limit": "2500000.00",
  "deadlines_created": [
    {"category": "origination_settlement", "entity_ref": "file_20260630_9f21c4_A",
     "due_at": "2026-07-01", "banking_days_remaining": 1, "status": "upcoming"}
  ]
}
```

**7.8 `get_file` (include_entries = true)** — NACHA record field names reproduced from the file/control inventory and the payment-API file representation; the raw-record block is the desk's own rendering.
```json
{
  "file_id": "file_20260630_9f21c4_A",
  "status": "settled",
  "settlement_date": "2026-07-01",
  "batches": [
    {
      "batch_number": 1,
      "service_class_code": "225",
      "company_name": "NORTHVALE PAYROLL",
      "company_identification": "1234567890",
      "sec_code": "WEB",
      "company_entry_description": "MONTHLY BILL",
      "company_descriptive_date": "SD1300",
      "effective_entry_date": "2026-07-01",
      "originating_dfi_identification": "02104002",
      "entries": [
        {
          "entry_id": "ent_00000011",
          "transaction_code": "27",
          "receiving_dfi_identification": "12100024",
          "check_digit": "8",
          "dfi_account_number": "99441002",
          "amount": "199.00",
          "identification_number": "CUST-77120",
          "individual_name": "Jules Jackson",
          "addenda_indicator": "1",
          "trace_number": "021040020000011",
          "status": "settled",
          "reinitiation": {"is_retry": false, "retry_count": 0, "original_entry_id": null,
                           "original_settlement_date": null, "retry_label": null}
        }
      ],
      "batch_control": {"entry_addenda_count": 1, "entry_hash": "0301220028",
                        "total_debit_entry_dollar_amount": "199.00", "total_credit_entry_dollar_amount": "0.00"}
    }
  ],
  "file_control": {"batch_count": 1, "block_count": 1, "entry_addenda_count": 3, "entry_hash": "0910234061",
                   "total_debit_entry_dollar_amount": "412.63", "total_credit_entry_dollar_amount": "0.00"},
  "return_summary": {"return_count": 1, "returned_amount": "199.00",
                     "by_code": {"R07": 1}, "by_rate_category": {"unauthorized": 1}}
}
```

**7.9 `get_return`** — mirroring a payment API's Return object (Modern Treasury Return fields `id`, `object`, `code`, `reason`, `role`, `status`, `raw_return`, `date_of_death`, `written_statement_of_unauthorized_debit`) plus the ACH status enum from Moov's ACH details (`initiated`, `originated`, `corrected`, `returned`, `completed`, `canceled`).
```json
{
  "return_id": "ret_778201",
  "object": "return",
  "trace_number": "021040020000011",
  "entry_id": "ent_00000011",
  "file_id": "file_20260630_9f21c4_A",
  "code": "R07",
  "reason": "Authorization Revoked by Customer",
  "role": "receiving",
  "status": "completed",
  "ach_status": "returned",
  "amount": "199.00",
  "rate_category": "unauthorized",
  "original_settlement_date": "2026-06-01",
  "return_settlement_date": "2026-06-18",
  "return_deadline_at": "2026-07-31",
  "timely": true,
  "date_of_death": null,
  "written_statement_of_unauthorized_debit": {"required": true, "received": true, "received_at": "2026-06-17"},
  "addenda_99": {
    "original_trace_number": "021040020000011",
    "return_reason_code": "R07",
    "date_of_death": null,
    "original_receiving_dfi": "12100024",
    "addenda_information": "AUTHORIZATION REVOKED"
  },
  "action_plan": {
    "retry_allowed": false, "retry_count_remaining": 0, "retry_deadline_at": null,
    "new_authorization_required": true, "stop_initiation": true,
    "corrective_resubmit_deadline_at": null,
    "dishonorable": false, "dishonor_deadline_at": null,
    "receiver_account_status_after": "requires_new_authorization"
  },
  "status_history": [{"status": "received", "at": "2026-06-18T09:02:00-04:00"},
                     {"status": "processed", "at": "2026-06-18T09:41:00-04:00"}]
}
```

**7.10 `reinitiate_entry` (refused on a prohibited code)** — the desk's refusal style follows the payment API's typed error objects (Moov's `TransferValidationError` 422 and Gusto-style `{success:false, error:{...}}`).
```json
{
  "success": false,
  "error": {
    "code": 422,
    "type": "PROHIBITED_REINITIATION",
    "message": "Entries returned R07 may not be re-presented; obtain a new receiver authorization before originating again.",
    "source": "https://www.nacha.org/rules/differentiating-unauthorized-return-reasons",
    "details": {"return_id": "ret_778201", "return_code": "R07", "trace_number": "021040020000011",
                "receiver_account_id": "ra_55120", "authorization_status": "revoked"}
  }
}
```

**7.11 `dishonor_return`**
```json
{
  "dishonor_id": "dsh_20471",
  "return_id": "ret_778302",
  "dishonor_code": "R68",
  "reason": "Untimely Return",
  "transmitted_at": "2026-06-30T12:02:11-04:00",
  "dishonor_deadline_at": "2026-07-06",
  "settlement_date": null,
  "status": "transmitted",
  "deadline": {"category": "dishonor_window", "due_at": "2026-07-06", "banking_days_remaining": 3,
               "status": "due_soon", "consequence": "The untimely return stands and the ODFI absorbs the loss"}
}
```

**7.12 `apply_notification_of_change`**
```json
{
  "noc_id": "noc_45119",
  "trace_number": "021040020000011",
  "change_code": "C01",
  "corrected_data": {"dfi_account_number": "99441887"},
  "received_at": "2026-06-29",
  "apply_deadline_at": "2026-07-08",
  "status": "applied",
  "applied_at": "2026-06-30T11:52:00-04:00",
  "receiver_account_id": "ra_55120",
  "new_receiver_account_id": null,
  "noc_hold_until": "2026-07-01",
  "warnings": []
}
```

**7.13 `request_return`**
```json
{
  "request_id": "req_90233",
  "entry_id": "ent_00000009",
  "trace_number": "021040020000009",
  "reason_code": "R06",
  "reason": "Duplicate origination of the same invoice",
  "requested_at": "2026-06-30T11:20:00-04:00",
  "response_deadline_at": "2026-07-15",
  "status": "pending",
  "response": null
}
```

**7.14 `list_deadlines`**
```json
{
  "as_of": "2026-06-30",
  "deadlines": [
    {"deadline_id": "DDL-ATT-90011", "category": "window_cutoff", "entity_ref": "file_20260630_9f21c4_A",
     "obligation": "Submit the file before the same-day window closes or it settles next banking day",
     "basis_field": "submission_deadline_at", "basis_at": "2026-06-30T16:45:00-04:00",
     "due_at": "2026-06-30T16:45:00-04:00", "days_remaining": 0, "status": "due_soon",
     "consequence": "Effective Entry Date becomes stale; settlement moves to the next window",
     "source": "https://www.nacha.org/rules/same-day-ach-moving-payments-faster-phase-1"},
    {"deadline_id": "DDL-ATT-90042", "category": "noc_apply", "entity_ref": "noc_45119",
     "obligation": "Apply the Notification of Change to the receiver record",
     "basis_field": "received_at", "basis_at": "2026-06-29", "due_at": "2026-07-08",
     "banking_days_remaining": 6, "status": "upcoming",
     "consequence": "The erroneous data may not be re-originated; continued use is a rules violation",
     "source": "https://www.moderntreasury.com/learn/ach-notification-of-change"}
  ]
}
```

**7.15 `check_compliance`**
```json
{
  "as_of": "2026-06-30",
  "scope": {"originator_id": "org_9f21c4", "horizon_days": 30},
  "violations": [
    {"code": "UNAUTHORIZED_RETURN_RATE_EXCEEDED", "message": "Unauthorized debit return rate 0.62% exceeds the 0.5% threshold over the 60-day window",
     "regulation_or_source": "https://www.nacha.org/rules/ach-network-risk-and-enforcement-topics",
     "entity_ref": "org_9f21c4", "amount_affected": null},
    {"code": "NOC_NOT_APPLIED_WITHIN_6_BANKING_DAYS", "message": "NOC noc_45098 was received 2026-06-19 and remains unapplied",
     "regulation_or_source": "https://www.moderntreasury.com/learn/ach-notification-of-change",
     "entity_ref": "noc_45098", "amount_affected": null}
  ],
  "warnings": [
    {"code": "UNTIMELY_RETURN_DISHONORABLE", "message": "Return ret_778302 settled 2026-06-27 but the originator debited 2026-06-15; a dishonor with R68 is available",
     "regulation_or_source": "https://eco.com/support/en/articles/17190468-ach-return-codes-the-complete-r01-to-r85-list-explained",
     "entity_ref": "ret_778302"},
    {"code": "EXPOSURE_LIMIT_EXCEEDED", "message": "Projected settlement-date debits 2,610,000.00 exceed exposure_limit 2,500,000.00 for 2026-07-02",
     "regulation_or_source": "https://www.nacha.org/rules/ach-network-risk-and-enforcement-topics",
     "entity_ref": "org_9f21c4"}
  ]
}
```

**7.16 Refusal objects.** Unknown reference table and unknown resource follow the payment-API shapes: `{"error": {"type": "invalid_request_error", "code": "parameter_invalid", "message": "Unknown table", "param": "table"}}` and `{"error": {"type": "invalid_request_error", "code": "resource_missing", "message": "No such file", "param": "file_id"}}`; a validation failure returns 422 with a per-field error map keyed like Moov's `TransferValidationError` (`{"amount":"string","source":"string","metadata":"string"}`), and malformed syntax returns Moov's bare `{"error":"string"}` 400.

### Sources
Nacha Same Day ACH rule (windows, $25,000 limit, ENR/IAT ineligibility, `SDHHMM` indicator, RDFI funds availability, return/NOC same-day eligibility) — https://www.nacha.org/rules/same-day-ach-moving-payments-faster-phase-1 · Nacha ACH Network Risk and Enforcement (0.5% unauthorized threshold effective 2015-09-18, administrative and overall levels, 30/180-day remediation) — https://www.nacha.org/rules/ach-network-risk-and-enforcement-topics · Nacha Differentiating Unauthorized Return Reasons (R10/R11 60-day frames, R11 resubmission without new authorization, R11 in the unauthorized rate) — https://www.nacha.org/rules/differentiating-unauthorized-return-reasons · Nacha reversals and enforcement (5-banking-day reversal transmission) — https://www.nacha.org/rules/reversals-and-enforcement · Nacha Same Day limit increase to $1,000,000 effective 2022-03-18 — https://www.nacha.org/million and https://www.frbservices.org/resources/resource-centers/same-day-ach · R01–R85 titles, time frames, re-presentment positions and rate categories — Modern Treasury R01–R85 reference as compiled with quotes at https://eco.com/support/en/articles/17190468-ach-return-codes-the-complete-r01-to-r85-list-explained · Dishonored/contested return windows (5 and 2 banking days) — https://www.moderntreasury.com/learn/ach-return-code-reference and https://plaid.com/resources/ach/ach-return/ · NOC codes C01–C12 and the 6-banking-day apply obligation — https://www.vericheck.com/ach-notification-of-change-noc-codes/ and https://www.moderntreasury.com/learn/ach-notification-of-change · Return-rate window math and category membership — https://docs.moderntreasury.com/payments/docs/ach-return-risk-thresholds · ODFI Request for Return (R06) expansion and the 10-banking-day RDFI response rule — https://www.taftpaytechlaw.com/ and https://www.classiccitybank.com/nacha-rules-updates · 2026 Same Day limit increase to $10,000,000 — https://www.macatawabank.com/commercial/resources/nach-ach-rule-changes.html and https://www.alacriti.com/knowledge-hub/blog/same-day-ach-limit-increase-to-10-million-what-it-means-for-financial-institutions/ · Transfer/ACH object shapes, ACH status enum (`initiated`, `originated`, `corrected`, `returned`, `completed`, `canceled`), `achReturnCode`, SEC-code enum, error objects, `X-Idempotency-Key`, file-control field names — https://docs.moov.io/api/money-movement/transfers/create/ and https://docs.moov.io/api/sources/bank-accounts/list/ · NACHA file/batch/entry/control record field inventory — NACHA file structure as reproduced in the payroll NACHA funding-file contract · Return object fields (`code`, `reason`, `role`, `status`, `raw_return`, `date_of_death`, written statement of unauthorized debit) — https://docs.moderntreasury.com/platform/reference/create-return · Reg E error-resolution clocks (10 business days, 45-day investigation with provisional credit, 20/90-day extensions, 3-business-day notice, 1-business-day correction) — 12 CFR 1005.11, https://www.ecfr.gov/current/title-12/chapter-X/part-1005/subpart-A/section-1005.11