1. **Direction**
   A CPaaS messaging and phone-verification operations desk for one business customer of **Twilio** — reproduced from the real Twilio REST API v2010-04-01 (Messaging, Account, IncomingPhoneNumber, Media, MessagingService) and Twilio **Verify v2** API. It fills the telecom gap: the existing catalogue has number *portability* (the carrier layer) but no environment for the *messaging program* a business runs on top of those numbers.

2. **Overview**
   The desk is the system of record for one Twilio account's outbound messaging and subscriber-verification program. Core resources: an **Account** (DeskProfile), **MessagingServices** (sender-pools carrying signing/sending policy), **IncomingPhoneNumbers** (provisioned, then pooled into services), **Messages** with segment pricing, scheduling and carrier-delivery states, **Media** attachments, **VerifyServices** and their **Verifications/VerificationChecks** (2FA codes with TTL and attempt limits). The operator provisions and registers numbers, configures a messaging service, sends immediate and scheduled SMS/MMS, tracks each message through `queued → sending → sent → delivered/undelivered/failed`, and runs Verify code issuance/checking. A derived **Deadline** inventory and an append-only **DeskEvent** ledger drive `list_deadlines`/`check_compliance`. Everything (carriers, TCR/10DLC registration, delivery outcomes) is in-desk state advanced against `DeskProfile.today`.

3. **Entities**

   **DeskProfile** (singleton; the Account and the only clock).
   | field | type | constraints / default | description |
   |---|---|---|---|
   | account_sid | string | `"AC…"`, 34 chars | Twilio Account SID. |
   | owner_account_sid | string | `"AC…"` | Master/subaccount owner. |
   | friendly_name | string | "Business Messaging" | Account name. |
   | status | enum | `active` ([`active`,`suspended`,`closed`]) | Account lifecycle status (corresponds to 30002 suspended). |
   | type | enum | `Full` ([`Trial`,`Full`]) | Trial accounts cannot send to unverified recipients. |
   | auth_token | string | hidden | Auth credential (identity only). |
   | region | string | `us1` | API region. |
   | policy_windows | map | send window, validity, TTL defaults | Named durations read by deadline derivation. |
   | today | date | simulated current date | Every clock/window derivation reads this. |

   **MessagingService** (Copilot sender pool).
   | field | type | constraints / default | description |
   |---|---|---|---|
   | sid | string | `"MG…"` | Service SID. |
   | friendly_name | string | required | Display name. |
   | account_sid | string | `"AC…"` | Owning account. |
   | date_created / date_updated | datetime | auto | Timestamps. |
   | status_callback | string | null | Webhook URL (identity). |
   | validity_period | int | 14400 | Seconds a message lingers before failing (30006/30034). |
   | smart_encoding_enabled | bool | false | Convert to GSM-7 charset when possible. |
   | mms_converter | bool | false | Render MMS from body when SMS too long. |
   | fallback_to_long_code | bool | true | Fall back to a long code when a short code/toll-free fails (else 21408). |
   | sticky_sender | bool | false | Keep the same `from` for a recipient across messages. |
   | area_code_geomatch | bool | false | Prefer a sender matching recipient area code. |
   | synchronous_validation | bool | false | Validate recipient before queueing. |
   | us_app_to_person_registered | bool | false | 10DLC/TCR brand+campaign registered gate for US A2P. |
   | number_count | int | 0 | Size of its sender pool. |

   **PhoneNumber** (IncomingPhoneNumber resource).
   | field | type | constraints / default | description |
   |---|---|---|---|
   | sid | string | `"PN…"` | Number SID. |
   | friendly_name | string | null | Display name. |
   | phone_number | string | E.164 `+1…` | The number. |
   | area_code | string | for provisioning | Used to request a number in an area code. |
   | status | enum | `in-progress` ([`in-progress`,`pending`,`complete`]) | Lifecycle status. |
   | provisioning_status | enum | [`in_progress`,`complete`,`failed`] | Simulated activation gate. |
   | capabilities | object | `{voice,sms,mms}` | Per-channel capability booleans. |
   | address_requirements | enum | `none` ([`none`,`local`,`federal`,`any`]) | Regulatory registration requirement. |
   | toll_free | bool | false | Is a TFN (requires 10DLC brand registration). |
   | messaging_service_sid | string | null | Pool it is assigned to. |
   | sms_url / voice_url | string | null | Webhook URLs (identity). |
   | date_created / date_updated | datetime | auto | Timestamps. |

   **Message** (the central lifecycle object).
   | field | type | constraints / default | description |
   |---|---|---|---|
   | sid | string | `"SM…"` | Message SID. |
   | to | string | E.164 | Recipient. |
   | from | string | E.164 (or null) | Sender when no MessagingService. |
   | messaging_service_sid | string | null | Pool used; source of sender. |
   | body | string | ≤1600 chars | SMS body. |
   | num_segments | int | auto | Segment count (string in API JSON). |
   | num_media | int | 0 | Media count (string in API JSON). |
   | status | enum | `queued` | [`queued`,`sending`,`sent`,`delivered`,`undelivered`,`failed`]. |
   | direction | enum | `outbound-api` | Always `outbound-api`. |
   | date_sent | datetime | null | When sent to carrier. |
   | date_created / date_updated | datetime | auto | Timestamps. |
   | price | string/null | null → set at delivery | Per-segment priced cost, decimal string. |
   | price_unit | enum | `USD` | Billing currency. |
   | error_code | int/null | null | Failing Twilio error code. |
   | error_message | string/null | null | Human error text. |
   | schedule_type | enum | null ([`fixed`]) | `fixed` = scheduled send. |
   | send_at | datetime | null | Scheduled send time (15 min ≥ now ≤ 72 h ahead). |
   | date_scheduled | datetime | null | Time the schedule was set. |
   | validity_period | int | service default | Delivery attempt window (seconds). |

   **Media** (Message subresource).
   | field | type | constraints | description |
   |---|---|---|---|
   | sid | string | `"ME…"` | Media SID. |
   | content_type | string | e.g. `image/jpeg` | MIME type. |
   | size | int | bytes | Attachment size. |
   | url | string | https | Download URL (identity). |

   **VerifyService** (Verify v2).
   | field | type | constraints / default | description |
   |---|---|---|---|
   | sid | string | `"VA…"` | Service SID. |
   | friendly_name | string | required | Display name. |
   | account_sid | string | `"AC…"` | Owning account. |
   | status | enum | [`pending`,`active`,`inactive`] | Service status. |
   | code_length | int | 6 ([4,10] in practice 4-10) | Verification code length. |
   | skip_sms_to_landlines | bool | false | Do not deliver to landlines. |
   | dtmf_input_required | bool | false | Require DTMF entry. |
   | tts_name | string | null | Voice name for call channel. |
   | from | string | null | Sending number. |
   | custom_code_enabled | bool | false | Allow operator-supplied codes. |
   | date_created / date_updated | datetime | auto | Timestamps. |

   **Verification** (Verify v2 — the per-attempt code).
   | field | type | constraints / default | description |
   |---|---|---|---|
   | sid | string | `"VE…"` | Verification SID. |
   | service_sid | string | `"VA…"` | Owning service. |
   | to | string | E.164 | Recipient. |
   | channel | enum | `sms` | [`sms`,`call`,`email`,`whatsapp`,`silent_auth`]. |
   | status | enum | `pending` | [`pending`,`approved`,`canceled`,`max_attempts_reached`,`expired`]. |
   | valid | bool | false | Surfaces only via a successful check. |
   | code | string (internal) | length `code_length` | The generated/custom code. |
   | ttl | int | 600 | Seconds until auto-expiry. |
   | expires_at | datetime | created_at + ttl | Expiry instant (→ `expired`). |
   | send_code_attempts | array | [] | `{time, channel}` per delivery attempt. |
   | amount / payee | string | null | Amount for PSD2/payee confirmations. |
   | lookup | object | null | Carrier lookup `{carrier:{name,type,...}}`. |
   | date_created | datetime | auto | Timestamp. |

   **VerificationCheck** (Verify v2).
   | field | type | constraints / default | description |
   |---|---|---|---|
   | sid | string | `"VE…"` | SID of the verification checked. |
   | service_sid / account_sid | string | `"VA…"` / `"AC…"` | Owning scope. |
   | to | string | E.164 | Recipient. |
   | channel | enum | `sms` | Channel. |
   | status | enum | pending→`approved` | Result status after check. |
   | valid | bool | false | `true` only when code matches within TTL. |
   | attempt_count | int | 0 | Cumulative check attempts (limit 10 / 5 min → `max_attempts_reached`). |
   | date_created / date_updated | datetime | auto | Timestamps. |

   **DeskEvent** (append-only ledger consumed by `check_compliance`).
   | field | type | description |
   |---|---|---|
   | event_id | string | `"EV…"` |
   | resource_type | enum | message / verification / check / number / service |
   | resource_sid | string | the SID |
   | event_type | enum | created / status_change / error / scheduled / cancelled / provisioned / pooled / registered |
   | event_at | datetime | timestamp |
   | payload | map | error code, price, status delta |
   | uri | string | canonical resource URI |

   **Deadline** (derived obligation inventory).
   | field | type | description |
   |---|---|---|
   | deadline_id | string | `"DL…"` |
   | kind | enum | scheduled_send / verification_expiry / attempt_window / provisioning / tcr_registration / suspended_remediation |
   | subject_type / subject_id | string | owning resource and SID |
   | basis_at | datetime | what the clock is counted from |
   | due_at | datetime | derived due instant |
   | status | enum | `pending`/`due`/`overdue` |
   | consequence | string | what happens on miss |

4. **Tools**

   All names reproduce the listed real Twilio endpoints; JSON bodies returned are in Twilio's snapshot and message conventions (snake_case fields; numeric counts as strings; prices as decimal strings; SID prefixes).

   | tool | serves | parameters | behavior / returns | errors |
   |---|---|---|---|---|
   | `get_desk_profile` | precondition, clock | — | `GET /Accounts/{Sid}.json`. Returns DeskProfile. | 30002 suspended read | 
   | `get_reference_data` | vocabulary discovery | `table, query, limit` | `GET /ReferenceTable.json` style enumeration of statuses, encoding, error codes, countries, capabilities. | — |
   | `create_messaging_service` | onboard program | `friendly_name`, optional `validity_period`, `smart_encoding_enabled`, `sticky_sender`, `fallback_to_long_code`, `us_app_to_person_registered` | `POST /MessagingServices.json`. Returns MessagingService. | 20001 invalid params |
   | `get_messaging_service` | verify config | `sid` | `GET /MessagingServices/{Sid}.json`. | 20404 not found |
   | `list_messaging_services` | discovery | `limit, after` | `GET /MessagingServices.json` page envelope (`{messaging_services:[...], first_page_uri,...}`). | — |
   | `update_messaging_service` | reconfigure sending policy | `sid`, optional `validity_period`, `sticky_sender`, `fallback_to_long_code`, `smart_encoding_enabled`, `us_app_to_person_registered`, `friendly_name` | `POST /MessagingServices/{Sid}.json`. Applies immediately. | 20001, 20404 |
   | `provision_phone_number` | acquire a sender | `phone_number` or `area_code`, optional `capabilities`, `friendly_name` | `POST /IncomingPhoneNumbers.json`. Returns PhoneNumber with `status=in-progress`, `provisioning_status=in_progress`. | 21452 no number in area, 21408 limits |
   | `complete_number_provisioning` | finish number activation | `sid`, optional outcome `complete|failed` | Simulated transition of `provisioning_status` → `complete` (the desk's step for the real in_progress→complete latch). Precondition to pooling/sending. | 20404, cannot complete failed |
   | `get_phone_number` | verify number | `sid` | `GET /IncomingPhoneNumbers/{Sid}.json`. | 20404 |
   | `list_phone_numbers` | discovery | `phone_number`, `provisioning_status`, `messaging_service_sid`, `limit` | `GET /IncomingPhoneNumbers.json` page envelope. | — |
   | `add_number_to_messaging_service` | pool sender | `messaging_service_sid`, `phone_number_sid` | `POST /MessagingServices/{Sid}/PhoneNumbers.json` (Copilot subresource). Assigns to pool (must be provisioned & capable). Returns PhoneNumber with `messaging_service_sid` set. | 20404, 21408 not eligible, 21461 already pooled |
   | `create_verify_service` | onboard 2FA | `friendly_name`, optional `code_length`, `skip_sms_to_landlines`, `from`, `dtmf_input_required`, `status` | `POST /v2/Services.json`. Returns VerifyService. | 20001 |
   | `get_verify_service` | verify service | `sid` | `GET /v2/Services/{Sid}.json`. | 20404 |
   | `list_verify_services` | discovery | `limit, after` | `GET /v2/Services.json` envelope. | — |
   | `send_message` | core send | `to`, `from` or `messaging_service_sid` (one required), `body`, optional `media_url[]` (≤10), `send_at`+`schedule_type=fixed`, `validity_period`, `status_callback` | `POST /2010-04-01/Accounts/{Sid}/Messages.json`. Computes `num_segments`; queues immediately or schedules (send_at ≥15 min & ≤72 h ahead). Returns queued Message. | 21211 invalid to, 21401 auth, 21602 scheduling, 21610 segment limit, 21408 toll-free fallback, 30007 blocked |
   | `get_message` | verify send | `sid` | `GET …/Messages/{Sid}.json` incl. `uri`; embeds `media` under subresource_uris. | 20404 |
   | `list_messages` | visit queue | `to`, `from`, `status`, `date_sent_after`/`before`, `limit, after` | `GET …/Messages.json` envelope: `{sid,status,to,from,body,num_segments,price,error_code,message_response…}`. | — |
   | `record_message_delivery` | simulate carrier outcome | `sid`, `status` ∈ {`sent`,`delivered`,`undelivered`,`failed`}, optional `price`, `price_unit`, `error_code`, `error_message` | Drives the message forward (`queued`→`sending` implicit; then to the supplied terminal/intermediate state). Sets `date_sent`, price at delivery, error on failure. Rejects out-of-order/downward transitions. | 20404, 30004/30005/30007 surfaced via error_code |
   | `cancel_scheduled_message` | recovery | `sid` | `POST …/Messages/{Sid}.json` setting `send_at` to empty → removes scheduling. Allowed only while `status=queued` and before `send_at`. Returns unscheduled Message. | 21433 expired schedule, 20404 |
   | `send_verification_code` | issue 2FA | `service_sid`, `to`, `channel=sms`, optional `custom_code`, `ttl`, `amount`, `payee`, `custom_message` | `POST /v2/Services/{Sid}/Verifications.json`. Generates/records code, sets `expires_at`, appends `send_code_attempts`. Returns pending Verification (never returns the code in the real API). | 60200 invalid param, 60209 blocked, 60212 to not authorized |
   | `get_verification` | verify code state | `sid`, optional `service_sid` | `GET /v2/Services/{Sid}/Verifications/{Sid}.json` with status, lookup, attempts. | 20404 |
   | `list_verifications` | history | `service_sid`, `to`, `status`, `limit` | `GET /v2/Services/{Sid}/Verifications.json` envelope. | — |
   | `check_verification_code` | verify 2FA | `service_sid`, (`verification_sid` OR `to`+`channel`), `code` | `POST /v2/Services/{Sid}/VerificationCheck.json`. Correct code within TTL → `approved`,`valid=true`; wrong → `pending` and increments attempt_count; at max attempts within window → `max_attempts_reached`; past TTL → `expired`. Returns VerificationCheck. | 20404, 60201 no pending verification, 60203 max attempts |
   | `list_deadlines` | obligation inventory | `kind`, `subject_id`, `horizon_hours`, `include_overdue` | Derived list across scheduled sends, verification expiries, attempt windows, provisioning, TCR registration. | — |
   | `check_compliance` | audit gate | `horizon_hours`, `subject_id` | Re-scans DeskEvent ledger + clocks; flags violations with consequences (suspended account, blocked sends, chargeback/regulatory). | — |

   **Representative source operations excluded as redundant/peripheral:** Media subresource upload/download (`/Media.json` GET/POST per message), AlphanumericSender and ShortCode subresources, WhatsApp/Conversations session APIs, Verify RateLimit and webhook (com.`/StatusCallback` / fallback_url) management endpoints, Copilot phone-number read-back endpoints beyond pooling, and Trial-account sandbox helpers — all skipped to keep the tool surface focused on core send/verify/provision workflows.

5. **State & Rules**

   - **Message lifecycle** `queued → sending → sent → delivered | undelivered | failed`; single-direction progression only. `record_message_delivery` rejects any backwards or skipped-capability transition. A `queued` message with `send_at` in the past that is still queued is sent immediately when the clock passes `send_at`.
   - **Scheduling** — `send_at` must be ≥ 15 minutes in the future and ≤ 72 hours ahead (Twilio scheduled-messaging bounds); otherwise error 21602. Only `schedule_type=fixed` supported. `cancel_scheduled_message` allowed only while `queued` and before `send_at`.
   - **Segmentation** — GSM-7 charsets are 160 chars/segment (153 multipart); non-GSM-7 (UCS-2) are 70 (67 multipart). `num_segments` derives from body length × encoding chosen by `smart_encoding_enabled`. Per-message `price` = (per-segment price × num_segments), recorded at delivery in `price_unit USD`.
   - **Validity period** — a message not delivered within `validity_period` seconds of send fails (30006). 
   - **Sender provenance** — only a `complete`-provisioned, SMS-capable number already in a MessagingService pool may be used when `messaging_service_sid` is supplied. `sticky_sender` locks the sender for a recipient. `fallback_to_long_code=false` with a short-code/toll-free sender that fails → error 21408.
   - **10DLC / TCR** — sending US A2P requires `us_app_to_person_registered` on the service; a toll-free sender without registered brand → 21408. Registration is an in-desk record the operator flips once complete.
   - **Number provisioning** — `in_progress → complete`; a number cannot be pooled (`add_number_to_messaging_service`) or used to send until `complete`.
   - **Verification** — code length = `code_length` (default 6); auto-expires at `created_at + ttl` (default 600 s) → `expired`. Status transitions `pending → approved | canceled | max_attempts_reached | expired`. Wrong codes return `valid=false` (status unchanged) and increment attempt_count; >10 check attempts within a 5-minute window → `max_attempts_reached`. Attempted `send_verification_code` actions also raise the attempt count on the same window. Successful check of a code within TTL → `approved` + `valid=true` (surfaces for the first time).
   - **Account gating** — `suspended` account fails all sends (30002); `Trial` accounts can only send to the account's verified destination numbers.
   - **Derived deadlines** (computed from `DeskProfile.today`): scheduled sends firing at `send_at`; verification `expires_at`; the 5-minute attempt window's close; number provisioning completing within its window; TCR registration within a 30-day window; and a failure-remediation obligation on any `failed`/`undelivered` active message.
   - **Audit** — every state advance writes a `DeskEvent`; `check_compliance` replays them to confirm no clock lapsed silently.

6. **Reference Data** (ships with the desk, 10–20 rows each)

   - **message_statuses**: `queued, sending, sent, delivered, undelivered, failed`
   - **verification_statuses**: `pending, approved, canceled, max_attempts_reached, expired`
   - **channels**: `sms, call, email, whatsapp, silent_auth`
   - **capabilities**: `{voice}, {sms}, {mms}` (boolean capability objects)
   - **number_provisioning_statuses**: `in_progress, complete, failed`
   - **scheduled_types**: `fixed`
   - **service_statuses** (Verify): `pending, active, inactive`
   - **segment_encodings**: `GSM-7` (160/153), `UCS-2` (70/67)
   - **countries** (12): US `+1` SMS, CA `+1`, UK `+44`, IE `+353`, DE `+49`, FR `+33`, ES `+34`, AU `+61`, MX `+52`, BR `+55`, IN `+91`, JP `+81` (each with default segment charset and per-segment price tier)
   - **error_codes** (14): `21211` invalid-`to`, `21401` auth invalid, `21408` toll-free/long-code fallback failed, `21433` scheduling not supported, `21602` schedule window, `21610` amount/segment limit, `30002` account suspended, `30003` unreachable, `30004` carrier error, `30005` blocked by carrier, `30006` invalid destination country/permission, `30007` message blocked by carrier, `60200` invalid param (Verify), `60203` max attempts (Verify) — each with `message` and `more_info` link.

7. **Response Examples** (real Twilio JSON conventions)

   **Create message — success (immediate, queued):**
   ```json
   {
     "account_sid": "ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
     "api_version": "2010-04-01",
     "body": "Hello there!",
     "date_created": "Fri, 24 May 2026 18:37:57 +0000",
     "date_updated": "Fri, 24 May 2026 18:37:57 +0000",
     "date_sent": null,
     "direction": "outbound-api",
     "error_code": null,
     "error_message": null,
     "from": "+15017122661",
     "messaging_service_sid": "MG11111111111111111111111111111111",
     "num_media": "0",
     "num_segments": "1",
     "price": null,
     "price_unit": "USD",
     "sid": "SM1a7b2c3d4e5f6a7b8c9d0e1f2a3b4c5d",
     "status": "queued",
     "subresource_uris": {
       "media": "/2010-04-01/Accounts/ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX/Messages/SM1a7b2c3d4e5f6a7b8c9d0e1f2a3b4c5d/Media.json"
     },
     "to": "+15558675310",
     "uri": "/2010-04-01/Accounts/ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX/Messages/SM1a7b2c3d4e5f6a7b8c9d0e1f2a3b4c5d.json"
   }
   ```
   **Scheduled message** adds: `"schedule_type": "fixed", "date_scheduled": "Fri, 24 May 2026 18:37:57 +0000", "send_at": "Fri, 24 May 2026 21:00:00 +0000"`.

   **List messages — page envelope:**
   ```json
   {
     "end": 100,
     "first_page_uri": "/2010-04-01/Accounts/ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX/Messages.json?PageSize=50&Page=0",
     "messages": [
       { "sid": "SM1a7b2c3d4e5f6a7b8c9d0e1f2a3b4c5d", "status": "delivered", "to": "+15558675310",
         "from": "+15017122661", "body": "Hello there!", "num_segments": "1", "price": "0.0075", "price_unit": "USD",
         "error_code": null, "date_sent": "Fri, 24 May 2026 18:38:01 +0000",
         "uri": "/2010-04-01/Accounts/ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX/Messages/SM1a7b2c3d4e5f6a7b8c9d0e1f2a3b4c5d.json" }
     ],
     "next_page_uri": null,
     "page": 0,
     "page_size": 50,
     "previous_page_uri": null,
     "start": 0,
     "uri": "/2010-04-01/Accounts/ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX/Messages.json"
   }
   ```

   **Create Verification — success (pending):**
   ```json
   {
     "sid": "VE3b18d865b4e5f6a7b8c9d0e1f2a3b4c5",
     "service_sid": "VA1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6",
     "account_sid": "ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
     "to": "+14159373923",
     "channel": "sms",
     "status": "pending",
     "valid": false,
     "date_created": "2026-05-07T19:23:10Z",
     "date_updated": "2026-05-07T19:23:10Z",
     "amount": null,
     "payee": null,
     "send_code_attempts": [
       { "time": "2026-05-07T19:23:10Z", "channel": "sms" }
     ],
     "lookup": { "carrier": { "mobile_country_code": "310", "mobile_network_code": "410", "name": "Verizon", "type": "mobile" } }
   }
   ```

   **Check Verification — success (approved):**
   ```json
   {
     "sid": "VE3b18d865b4e5f6a7b8c9d0e1f2a3b4c5",
     "service_sid": "VA1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6",
     "account_sid": "ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
     "to": "+14159373923",
     "channel": "sms",
     "status": "approved",
     "valid": true,
     "amount": null,
     "payee": null,
     "date_created": "2026-05-07T19:23:10Z",
     "date_updated": "2026-05-07T19:23:14Z"
   }
   ```

   **Provision phone number — success (in progress):**
   ```json
   {
     "sid": "PN2a0747eba6abf96b7e3c3ff0b4530f6e",
     "account_sid": "ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX",
     "friendly_name": "Outbound Sales Pool",
     "phone_number": "+14155551234",
     "status": "in-progress",
     "provisioning_status": "in_progress",
     "capabilities": { "voice": true, "sms": true, "mms": true },
     "address_requirements": "none",
     "messaging_service_sid": null,
     "date_created": "Fri, 24 May 2026 18:37:57 +0000",
     "date_updated": "Fri, 24 May 2026 18:37:57 +0000",
     "uri": "/2010-04-01/Accounts/ACXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX/IncomingPhoneNumbers/PN2a0747eba6abf96b7e3c3ff0b4530f6e.json"
   }
   ```

   **Error envelope (used by all failing tools):**
   ```json
   {
     "code": 21408,
     "message": "Unable to create record",
     "more_info": "https://www.twilio.com/docs/errors/21408",
     "status": 400
   }
   ```