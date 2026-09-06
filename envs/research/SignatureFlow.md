# SignatureFlow — DocuSign eSignature + Agreement Manager (Execution & Post-Signature Contract Lifecycle)

## 1. Direction
**SignatureFlow** fills the one gap that **FinePrint** (pre-signing review/negotiation of a contract) leaves open: the **execution and post-signature lifecycle** — sending the negotiated agreement for signature, driving the envelope from `created` → `sent` → `delivered` → `signed` → `completed` (or handling `declined`/`voided`/expired), and then managing the executed agreement in the AI repository (parties, provisions, renewals). It is a faithful reproduction of the **DocuSign eSignature REST API v2.1** plus the **DocuSign Agreement Manager API** (formerly Navigator API).

## 2. Overview
The agent plays a contract-operations specialist at **CloudServe Inc.** (the same Provider from FinePrint) who must execute the negotiated Master Services Agreement (MSA) with **Acme Corp.** end-to-end. Core resources:
- **Envelope** — the container of a signing transaction: documents, recipients, tabs (form fields), workflow rules, notifications, custom fields. Lifecycle: `created` → `sent` → `delivered` → `signed` → `completed`; branches to `declined`, `voided` (manual or by expiry), `correct` (sender editing pauses signing). Terminal states (`completed`, `declined`, `voided`) cannot be altered.
- **Recipient** — a party assigned a type (signer, carbonCopy, certifiedDelivery, agent, editor, intermediary, witness, seal) and a `routingOrder`; recipients with the same routing order act in parallel, lower numbers first.
- **Tab** — a field (signHere, initialHere, text, dateSigned, checkbox, list, …) attached to a recipient, positioned by coordinates or anchored to text via `anchorString`.
- **Template** — reusable documents + roles (`roleName`) used to create envelopes quickly; roles must be filled by `templateRoles`.
- **Agreement** (post-signature) — after the envelope completes, the agreement is ingested into the repository and AI-extracted insights are available (type, parties, provisions, renewal dates).

The puzzle layer: hidden account notification defaults (expiration), recipient personas (an auto-responder, an ID-check that fails), anchor-placement traps, template-role traps, the 5-minute recipient-view URL validity, and a renewal deadline in the post-signature phase. Success = MSA envelope `completed` with no unresolved `declined`/`authenticationFailed` recipients, then the renewal envelope `completed` before the renewal deadline, within a 150-call budget.

## 3. Entities
Field names are given snake_case; the DocuSign API uses camelCase (mapping noted where it matters). All types/constraints trace to the DocuSign eSignature REST API v2.1 OpenAPI spec (Envelopes resource) unless noted.

### 3.1 Envelope
The fundamental resource. (DocuSign eSignature REST API v2.1 — `envelope` schema; status codes per "Envelope status codes" doc.)

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `envelope_id` | string | GUID, immutable | The envelope's GUID. |
| `envelope_uri` | string | read-only | URI for retrieving the envelope (e.g., `/envelopes/{id}`). |
| `status` | string | enum: `created`, `sent`, `delivered`, `signed`, `completed`, `declined`, `voided`, `deleted`, `timedout`, `processing`, `template`, `correct` | Current status code. `signed` is transient before `completed`. `correct` appears while the sender is correcting. |
| `status_changed_datetime` | string | ISO 8601, read-only | Date/time the status last changed. |
| `email_subject` | string | required on send, ≤10000 | Subject line of the notification email. |
| `email_blurb` | string | ≤10000 | Body of the notification email. |
| `created_datetime` | string | ISO 8601, read-only | Created. |
| `sent_datetime` | string | ISO 8601, read-only | Sent. |
| `delivered_datetime` | string | ISO 8601, read-only | All recipients viewed documents. |
| `completed_datetime` | string | ISO 8601, read-only | Completed by all recipients. |
| `voided_datetime` | string | ISO 8601, read-only | Voided. |
| `voided_reason` | string | read-only | Reason the envelope was voided (manual reason or `Expired`). |
| `declined_datetime` | string | ISO 8601, read-only | Declined. |
| `sender` | object | `UserInfo` {`user_name`, `email`, `user_id`, `account_id`} | Sender identity. |
| `recipients` | object | `Recipients` | Recipient collections by type (see 3.3). |
| `documents` | array | `[Document]` | Documents in the envelope. |
| `custom_fields` | object | `CustomFields` | Envelope-level custom fields (text/list). |
| `notification` | object | `Notification` | Reminders + expirations (see 3.6). |
| `purge_state` | string | enum: `unpurged`, `documents_queued`, `documents_dequeued`, `documents_purged`, `documents_and_metadata_queued`, `documents_and_metadata_purged`; default `unpurged` | Purge status. |
| `brand_id` | string | nullable | Brand applied. |
| `certificate_uri` | string | read-only | URI for the certificate of completion. |
| `signing_location` | string | enum: `inPerson`, `online`; default `online` | Where signing occurs. |
| `expire_enabled` | string | "true"/"false" | Whether expiration is enabled. |
| `expire_datetime` | string | ISO 8601, read-only | When the envelope expires. |
| `expire_after` | string | integer-string | Days until expiry (mirrors notification.expirations). |
| `auto_navigation` | string | "true"/"false" | Auto-navigate recipients through tabs. |
| `envelope_id_stamping` | string | "true"/"false" | Stamp envelope ID in margins. |
| `allow_markup`, `allow_reassign`, `message_lock`, `recipients_lock`, `enforce_signer_visibility`, `enable_wet_sign`, `is21_cfr_part11`, `is_signature_provider_envelope` | string | "true"/"false" | Feature toggles (verbatim from `envelope` schema). |
| `initial_sent_datetime`, `last_modified_datetime` | string | ISO 8601, read-only | Timeline stamps. |
| `transaction_id` | string | valid 7 days | Sender-generated idempotency id (used with async sends). |

### 3.2 Document
(DocuSign eSignature — `document` schema; `EnvelopeDefinition.documents`.)

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `document_id` | string | required, unique per envelope | Referenced by tabs. |
| `name` | string | required | Document name. |
| `file_extension` | string | required if not PDF (`pdf`, `docx`, `html`, …) | Non-PDF files are converted to PDF. |
| `document_base64` | string | base64 | Document bytes (inline). |
| `remote_url` | string | nullable | Alternative content source. |
| `order` | string | default 1 | Display order. |
| `pages` | string | read-only | Page count. |
| `display` | string | enum: `inline`, `modal`, `download`; default `inline` | Signing display. |
| `include_in_download` | string | "true"/"false", default "true" | Include in combined download. |
| `transform_pdf_fields` | string | "true"/"false" | Convert PDF form fields into tabs. |
| `document_fields` | array | name/value pairs | Custom document metadata. |
| `signer_must_acknowledge` | string | enum: `no_interaction`, `view`, `accept`, `view_accept` | Supplemental-document requirement. |
| `authoritative_copy` | boolean | default false | Authoritative copy flag. |

### 3.3 Recipient
One object per recipient; the envelope holds collections `signers`, `carbon_copies`, `certified_deliveries`, `in_person_signers`, `agents`, `editors`, `intermediaries`, `witnesses`, `seals` (all from the `EnvelopeRecipients` schema). Core fields below (from `signer` / `carbonCopy` / `certifiedDelivery` schemas — shared across types).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `recipient_id` | string | required, unique within envelope | Local reference for tabs. |
| `recipient_id_guid` | string | GUID, read-only | Globally unique per envelope. |
| `name` | string | required, ≤100 | Full legal name. |
| `email` | string | required, ≤100 | Notification email. |
| `routing_order` | string | default "1" | Signing order; same value ⇒ parallel. |
| `role_name` | string | required when using templates | Template role this recipient fills. |
| `client_user_id` | string | nullable, ≤100 | Non-null ⇒ embedded (captive) signer; authentication is the app's responsibility. |
| `status` | string | enum: `created`, `sent`, `delivered`, `signed`, `completed`, `declined`, `autoresponded`, `authenticationFailed`, `faxpending` | Recipient-level status ("Recipient object & status guide"; `signer.status` enum). |
| `signed_datetime`, `delivered_datetime`, `declined_datetime` | string | ISO 8601, read-only | Per-recipient timestamps. |
| `declined_reason` | string | read-only | Why the recipient declined. |
| `access_code` | string | ≤50 | Code required to open the envelope. |
| `require_id_lookup` | string | "true"/"false" | Require ID check (phone/SMS/ID Check). |
| `id_check_configuration_name` | string | e.g., `Phone Auth $`, `SMS Auth $`, `ID Check $` | Which auth type to use. |
| `phone_authentication` / `sms_authentication` | object | `{sender_provided_numbers: []}` | Auth phone numbers. |
| `id_check_information_input` | object | `{address_information_input, dob_information_input, ssn4_information_input, ssn9_information_input}` | Pre-populated ID-check answers; `ssn9` is never returned. |
| `recipient_authentication_status` | object | `authenticationStatus` (e.g., `id_lookup_result.status`) | Read-only auth results. |
| `note` | string | ≤1000 | Per-recipient note shown in signing email. |
| `email_notification` | object | `{email_subject, email_body, supported_language}` | Per-recipient email overrides. |
| `tabs` | object | `EnvelopeRecipientTabs` | The recipient's tabs (see 3.4). |
| `template_locked`, `template_required` | string | "true"/"false" | Template governance flags. |
| `total_tab_count` | string | read-only | Number of tabs assigned. |

### 3.4 Tab
All tab types share these properties (from `signHere`/`text`/`dateSigned`/`checkbox`/… schemas; each tab type is a distinct schema with the same base fields plus type-specific ones). The `EnvelopeRecipientTabs` object groups them: `signHereTabs`, `initialHereTabs`, `dateSignedTabs`, `textTabs`, `fullNameTabs`, `emailTabs`, `emailAddressTabs`, `checkboxTabs`, `radioGroupTabs`, `listTabs`, `numberTabs`, `dateTabs`, `formulaTabs`, `noteTabs`, `approveTabs`, `declineTabs`, `companyTabs`, `envelopeIdTabs`, `firstNameTabs`, `lastNameTabs`, `notarizeTabs`, `signerAttachmentTabs`, `smartSectionTabs`, `ssnTabs`, `titleTabs`, `viewTabs`, `zipTabs`.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `tab_id` | string | read-only after placement | Unique tab identifier. |
| `tab_label` | string | ≤500; defaults to tab type | Label used to reference the tab (and for `senderRequired` pre-fill). |
| `document_id` | string | required | Document the tab is on. |
| `page_number` | string | required for coordinate placement | Page (must be 1 for supplemental docs). |
| `recipient_id` | string | required | Owning recipient. |
| `x_position`, `y_position` | string | integer-strings, 72 DPI | Placement coordinates. |
| `anchor_string` | string | nullable | Text to anchor the tab to. |
| `anchor_x_offset`, `anchor_y_offset` | string | integer-strings | Offsets from anchor. |
| `anchor_units` | string | enum: `pixels`, `inches`, `mms`, `cms` | Offset units. |
| `anchor_ignore_if_not_present` | string | "true"/"false" | If "true", ignore the tab when the anchor is not found. |
| `required` | string | "true"/"false" | Signer must complete. |
| `locked` | string | "true"/"false" | Signer cannot change. |
| `value` | string | nullable | Value (pre-filled or captured). |
| `optional` | string | "true"/"false" (signHere/initialHere) | Optional signature/initial. |
| `scale_value` | string | 0.5–1.0 (initialHere); number (signHere) | Signature size. |
| `tab_order` | string | positive integer | Navigation order. |
| `conditional_parent_label`, `conditional_parent_value` | string | nullable | Conditional-field visibility control. |
| `font`, `font_size`, `font_color`, `bold`, `italic`, `underline` | string | enums per spec | Typography. |
| `template_locked`, `template_required` | string | "true"/"false" | Template governance. |
| `error_details` | object | `ErrorDetails` | **Key trap:** when `anchor_string` is not found and `anchor_ignore_if_not_present` is not "true", the tab carries an `errorDetails` (e.g., `ANCHOR_TAB_NOT_FOUND`) — the tab is not placed. |

### 3.5 EnvelopeCustomField
(DocuSign eSignature — `CustomFields` / `textCustomField` / `listCustomField` schemas.)
- `text_custom_fields`: array of `{field_id, name, value, required, show}` — `show` = "true" displays the value on the certificate of completion; `value` ≤100 chars.
- `list_custom_fields`: same plus `list_items: [string]`.

### 3.6 Notification (Reminders & Expirations)
(DocuSign eSignature — `envelopeNotificationRequest`, `reminders`, `expirations` schemas.)

| Field | Type | Description |
|---|---|---|
| `use_account_defaults` | "true"/"false" | When "true", the account default notification settings are used for the envelope. |
| `reminders.reminder_enabled` | "true"/"false" | Send reminders. |
| `reminders.reminder_delay` | integer | Days after receipt that the first reminder is sent. |
| `reminders.reminder_frequency` | integer | Days between reminders. |
| `expirations.expire_enabled` | "true"/"false" | Expire the envelope. |
| `expirations.expire_after` | integer | Days the envelope is active. |
| `expirations.expire_warn` | integer | Days before expiry to warn; 0 = no warning. |

**Rule (verbatim):** "If false, the account default setting is used. If the account does not have an expiration setting, the DocuSign default value of 120 days is used." — this is the basis of the hidden-account-default mechanic.

### 3.7 EnvelopeAuditEvent
(DocuSign eSignature — `envelopeAuditEventResponse` / `envelopeAuditEvent` / `nameValue` schemas.) `audit_events: [ { event_fields: [ { name, value, original_value, error_details } ] } ]`. Each event carries the actor, action, and timestamp as name/value pairs (e.g., "Sent", "Viewed", "Signed", "Declined", "Voided", "Corrected").

### 3.8 Template (EnvelopeTemplate)
(DocuSign eSignature — Templates resource: `EnvelopeTemplate`, `TemplateRole`, `TemplateSummary`.)
- `template_id` (GUID), `name`, `description`, `shared`, `folder_id`, `documents`, `recipients` (each with `role_name`), `envelope` (embedded envelope definition), `created`, `last_modified`.
- `TemplateRole` (used to fill roles when creating an envelope from a template): `name`, `email`, `role_name`, `client_user_id`, `default_recipient`, `routing_order`, `access_code`, `tabs`, `email_notification`. **Rule:** "Each `roleName` in the template must have a recipient assigned to it" — missing/unmatched roles error on create.

### 3.9 Agreement (post-signature repository)
(DocuSign Agreement Manager API — agreements endpoint; "the response contains an array of objects, and each object contains the AI-extracted data for a single agreement" incl. "agreement type, parties, and provisions", `status` e.g. `COMPLETE`, `effective_date`; filter by "title, status, language, or agreement date".)

| Field | Type | Description |
|---|---|---|
| `agreement_id` | string | ID used in GET/DELETE `/agreements/{agreement_id}`. |
| `name` / `title` | string | Agreement title. |
| `type` | string | AI-extracted agreement type (e.g., `MSA`). |
| `status` | string | e.g., `COMPLETE`. |
| `effective_date`, `expiration_date`, `renewal_date` | string | Key dates (AI-extracted; drives renewal mechanic). |
| `parties` | array | Contracting parties. |
| `provisions` | array | Key provisions (e.g., liability cap, governing law, auto-renewal). |
| `language` | string | Document language. |
| `source_envelope_id` | string | The eSignature envelope that produced the agreement (completion auto-ingests). |

### 3.10 EnvelopeSummary / EnvelopeUpdateSummary / ErrorDetails (response objects)
- `EnvelopeSummary` (create response): `{envelope_id, uri, status, status_datetime}`.
- `EnvelopeUpdateSummary` (update/correct response): `{envelope_id, bulk_envelope_status, error_details, list_custom_field_update_results, recipient_update_results, tab_update_results, text_custom_field_update_results}`.
- `ErrorDetails`: `{error_code, message}` — used for all 4xx responses.

### 3.11 SignatureFlowState (simulation state)
`is_active`, `total_calls` (cap 150), `current_datetime` (sim clock, ISO 8601), `phase` (`execute` → `post_signature`), `account_id` (GUID), `account_defaults` (hidden notification defaults), `correction_count`, `completed_envelopes`, `renewal_deadline`, `episode_events` (Connect-style event log).

## 4. Tools
Each tool maps 1:1 to a DocuSign endpoint; the endpoint is cited. Parameters are snake_case versions of API fields.

### 4.1 create_envelope
`POST /v2.1/accounts/{accountId}/envelopes` (Envelopes:createEnvelope; 201 → EnvelopeSummary)
- Params: `status` ("created" | "sent"), `email_subject`, `email_blurb`, `documents` [Document], `recipients` [Recipients], `template_id`, `template_roles` [TemplateRole], `notification` {reminders, expirations, use_account_defaults}, `custom_fields`, `brand_id`, `envelope_id_stamping`, `event_notification` {url, envelope_events, recipient_events}, `transaction_id`, `signing_location`, `message_lock`.
- Behavior: creates a draft (`created`) or sends immediately (`sent`). When `status=sent`, DocuSign validates: `emailSubject`, `documents`, `recipients` required; template roles must all be filled; every signer must have at least one required tab or be a pure "sign" recipient.
- Returns: EnvelopeSummary `{envelope_id, uri, status, status_datetime}`.
- Errors: 400 `{error_code, message}` (e.g., missing required param, invalid role name, recipient without action); 401 unauthorized.

### 4.2 get_envelope
`GET /v2.1/accounts/{accountId}/envelopes/{envelopeId}` (Envelopes:getEnvelope; 200 → Envelope)
- Params: `envelope_id`, `include` (comma list: `custom_fields`, `documents`, `recipients`, `tabs`, …).
- Returns: full Envelope (verbatim response in §7.2). 404 if not found.

### 4.3 list_status_changes
`GET /v2.1/accounts/{accountId}/envelopes` (Envelopes:listStatusChanges; 200 → EnvelopesInformation)
- Params: `from_date` (required unless envelope_ids given), `to_date`, `status`, `from_to_status` (enum: `Voided`, `Changed`, `Created`, `Deleted`, `Sent`, `Delivered`, `Signed`, `Completed`, `Declined`, `TimedOut`, `Processing`; default `Changed`), `envelope_ids`, `transaction_ids`, `count`, `start_position`, `custom_field` (`name=value`), `email`, `user_name`.
- Returns: `{envelopes: [...], envelope_transaction_statuses, result_set_size, total_set_size, start_position, end_position, next_uri, previous_uri}` (verbatim §7.3). Enforce the real "zero-size response" filter rule (e.g., `from_to_status=delivered` + `status=created,sent` returns an empty list without querying).

### 4.4 update_envelope
`PUT /v2.1/accounts/{accountId}/envelopes/{envelopeId}` (Envelopes:update; 200 → EnvelopeUpdateSummary)
- Params: `envelope_id`, `advanced_update` ("true" to correct an in-process envelope), `resend_envelope` ("true" to resend to recipients who have not completed), plus body fields: `status`, `voided_reason`, `email_subject`, `email_blurb`, `purge_state`, `recipients`, `custom_fields`, `notification`.
- Behavior (verbatim from spec):
  - Send a draft: `{"status":"sent"}`.
  - Void an in-process envelope: `{"status":"voided","voidedReason":"..."}`.
  - Modify email info of a draft: `{"emailSubject":"...","emailBlurb":"..."}`.
  - Purge: `{"purgeState":"documents_queued"}` or `"documents_and_metadata_queued"` (completed envelopes only; deleted after 14 days with two notification emails).
  - `resend_envelope=true` re-sends to outstanding recipients.
- Errors: voiding a terminal envelope fails; purging a non-completed envelope fails; 404 unknown envelope.

### 4.5 update_notification
`PUT /v2.1/accounts/{accountId}/envelopes/{envelopeId}/notification` (Notification:updateNotificationSettings; 200 → Notification)
- Params: `envelope_id`, `envelope_notification_request` {`use_account_defaults`, `reminders`{`reminder_enabled`,`reminder_delay`,`reminder_frequency`}, `expirations`{`expire_enabled`,`expire_after`,`expire_warn`}}.
- Returns: effective Notification. This is how the agent discovers/overrides the hidden account expiration default.

### 4.6 get_recipients
`GET /v2.1/accounts/{accountId}/envelopes/{envelopeId}/recipients` (EnvelopeRecipients:get; 200 → EnvelopeRecipients)
- Params: `envelope_id`, `include_tabs` ("true" embeds each recipient's tabs).
- Returns: `{signers, carbon_copies, certified_deliveries, in_person_signers, agents, editors, intermediaries, witnesses, seals, current_routing_order, recipient_count}` with per-recipient status/timestamps/auth status.

### 4.7 update_recipients
`PUT /v2.1/accounts/{accountId}/envelopes/{envelopeId}/recipients` (correction path; 200 → EnvelopeUpdateSummary.recipient_update_results)
- Params: `envelope_id`, `recipients` (full Recipients object), `resend_envelope`.
- Behavior: replaces recipients on a draft or (with correction) on a sent envelope; used to fix the auto-responder email or remove an ID-check that is failing. Correcting a sent envelope puts it in `correct` status (signing paused) until the correction is saved.

### 4.8 get_recipient_tabs
`GET /v2.1/accounts/{accountId}/envelopes/{envelopeId}/recipients/{recipientId}/tabs` (EnvelopeRecipientTabs:get)
- Params: `envelope_id`, `recipient_id`.
- Returns: `EnvelopeRecipientTabs` grouped by tab type. **Tabs whose anchor was not found are returned with `error_details`** — this is how the agent detects mis-placed tabs.

### 4.9 update_recipient_tabs
`PUT /v2.1/accounts/{accountId}/envelopes/{envelopeId}/recipients/{recipientId}/tabs`
- Params: `envelope_id`, `recipient_id`, `tabs` (EnvelopeRecipientTabs), `resend_envelope`.
- Behavior: add/remove/reposition tabs; used to fix anchor-placement traps or add a missing signature tab.

### 4.10 list_documents / get_document / get_combined_document / get_certificate
- `GET /envelopes/{envelopeId}/documents` (list; each item: `document_id`, `name`, `type`, `uri`, `order`, `pages`, `size`).
- `GET /envelopes/{envelopeId}/documents/{documentId}` (document content).
- `GET /envelopes/{envelopeId}/documents/combined` (all docs, one PDF).
- `GET /envelopes/{envelopeId}/documents/certificate` (Certificate of Completion — available after completion).

### 4.11 get_custom_fields
`GET /v2.1/accounts/{accountId}/envelopes/{envelopeId}/custom_fields` (200 → CustomFields)
- Returns text/list custom fields with values (e.g., `agreement_id`, `deal_value`).

### 4.12 get_audit_events
`GET /v2.1/accounts/{accountId}/envelopes/{envelopeId}/audit_events` (AuditEvents:listAuditEvents; 200 → envelopeAuditEventResponse)
- Returns chronological `audit_events`, each `event_fields` = array of `{name, value, original_value}`. Used to reconstruct what happened (e.g., why a recipient declined, when the envelope was corrected).

### 4.13 create_recipient_view
`POST /v2.1/accounts/{accountId}/envelopes/{envelopeId}/views/recipient` (EnvelopeViews:createRecipient; 201 → `{url}`)
- Params: `envelope_id`, `authentication_method` ("none"/"email"/…), `client_user_id`, `email`, `user_name`, `return_url`, `recipient_id`, `user_id`.
- Behavior: returns an embedded signing URL. **Verbatim rule:** the URL is "only valid for 5 minutes" — the agent must act on it immediately or it expires (401). The values must match the recipient's `name`, `email`, `client_user_id` from create_envelope, or the call errors. In the simulation, opening this URL runs the recipient's signing ceremony (the sim resolves the hidden persona: sign / decline with reason / fail ID check).

### 4.14 create_template
`POST /v2.1/accounts/{accountId}/templates` (Templates:createTemplate; 201 → TemplateSummary)
- Params: `envelope_template` {`name`, `description`, `shared`, `documents`, `recipients` (with `role_name`), `tabs`, `custom_fields`, `notification`}.
- Returns: `{template_id, name}`. Used to build the MSA template and the renewal template.

### 4.15 get_template / list_templates
- `GET /templates/{templateId}` (200 → EnvelopeTemplate: documents, recipients with role_names, tabs).
- `GET /templates?include=...` (list). The agent inspects templates to learn role names and pre-placed tabs before sending.

### 4.16 advance_time
Simulation-only temporal driver (no REST equivalent; matches the other environments' clock).
- Params: `hours` (1–168), `days` (alias).
- Behavior: advances the sim clock; processes pending recipient actions in routing order (delivery → signing per hidden persona → decline/auto-respond/auth-fail events), sends reminder emails at `reminder_delay`/`reminder_frequency`, fires expiration warning at `expire_warn`, and expires the envelope at `expire_after` (status → `voided`, `voided_reason` = "Expired"). After the MSA envelope completes, ingestion into the repository occurs (agreement status `COMPLETE`).
- Returns: list of events that fired during the window (envelope events: Sent/Delivered/Completed/Declined/Voided; recipient events: Sent/Delivered/Completed/Declined/AuthenticationFailed/AutoResponded).

### 4.17 list_agreements / get_agreement
(DocuSign Agreement Manager API)
- `GET /v1/accounts/{accountId}/agreements` (list; optional OData-style `$filter` by `status`, `effective_date`, party; returns array of AI-extracted agreement objects).
- `GET /v1/accounts/{accountId}/agreements/{agreementId}` (single agreement incl. `parties`, `provisions`, `renewal_date`).
- `DELETE /v1/accounts/{accountId}/agreements/{agreementId}` (GDPR/CCPA-compliant removal) — optional.

### 4.18 status
- Returns full environment snapshot: phase, sim datetime, call count, envelopes (id/status/recipient statuses), agreements, discovered account defaults, correction count, renewal deadline. No side effects.

## 5. State & Rules

### 5.1 Envelope lifecycle state machine
(from "Envelope status codes" + Envelopes:update semantics; terminal states confirmed by community/StackOverflow: "Terminal statuses are Completed, Voided, Declined.")

```
created ──PUT {status:"sent"}──► sent ──all recipients viewed──► delivered ──all required
  │  ▲                               │  ▲                              │   tabs completed──► signed ──► completed
  │  └──────(draft edits via PUT)────┘  │  └──(correction: status "correct", signing paused)──┘
  ▼                                    ▼
(voided via PUT)                   declined (recipient declines) ──► declined (terminal)
(expired after expire_after) ──► voided (voided_reason="Expired") (terminal)
deleted (recycle bin) (terminal)
```
- Transitions are irreversible out of terminal states: a `completed`, `declined`, or `voided` envelope cannot be updated/resent. A `declined`/`voided` envelope must be replaced by a **new envelope** (e.g., via template) or, for recoverable issues (`autoresponded`, `authenticationFailed`), corrected in place.
- `signed` is transient: after all recipients complete, the envelope automatically moves to `completed` ("a temporary state during processing").

### 5.2 Recipient routing
- Recipients act in ascending `routing_order`; recipients sharing a `routing_order` act in parallel. `current_routing_order` reports the active step. The envelope reaches `delivered` only when all recipients have viewed the docs; reaches `completed` only when all recipients complete their actions.
- Recipient status progression: `created` → `sent` → `delivered` → `signed` → `completed`; branches: `declined`, `autoresponded` (recipient mail server auto-replied; shown in console, must be corrected/resolved), `authenticationFailed` (ID check failed), `faxpending`.
- A `declined` recipient sets envelope status → `declined` (terminal); `declined_reason` and the audit event record why.

### 5.3 Tabs & placement
- A recipient cannot "complete" until all their `required` tabs are filled (in the sim, personas fill required tabs unless a hidden persona rule intervenes).
- **Anchor trap:** if a tab specifies `anchor_string` that does not exist in the document and `anchor_ignore_if_not_present` is not "true", DocuSign returns the tab with `errorDetails` (e.g., `ANCHOR_TAB_NOT_FOUND`); the tab is not placed. The agent must read `get_recipient_tabs`, find the `error_details`, and either fix the anchor or place the tab by coordinates via `update_recipient_tabs`.
- Conditional tabs (`conditional_parent_label`/`conditional_parent_value`) appear only when the parent tab's value matches; for checkbox/radio parents use "on".

### 5.4 Notification, reminders, expiration
- If `notification.use_account_defaults` = "true" (or notification omitted), the **account default** applies. The sim account's hidden default is `expirations: {expire_enabled: true, expire_after: 30, expire_warn: 5}`, `reminders: {reminder_enabled: true, reminder_delay: 3, reminder_frequency: 7}`. (DocuSign default is 120 days when the account has no setting — the agent must discover that the account *does* have a 30-day setting via `get_envelope`/`update_notification` or `status`.)
- At `reminder_delay` days after a recipient first receives the envelope, reminder emails go out; repeated every `reminder_frequency` days.
- At `expire_warn` days before expiry, a warning email is sent (visible in audit events).
- At `expire_after` days from send, the envelope **expires**: status → `voided`, `voided_reason` = "Expired"; recipients can no longer sign. Expired envelopes display with a "VOID" watermark.
- The 150-call / 60-sim-day horizon guarantees the 30-day account default is a live threat if not overridden.

### 5.5 Embedded signing & the recipient view
- `create_recipient_view` requires the same `user_name`, `email`, `client_user_id` used at create time, else 400. The returned `url` is **valid for 5 minutes** — the sim invalidates it after the next `advance_time` step or 5 sim-minutes elapse.
- Opening the URL runs the recipient's ceremony per the hidden persona (see 5.8).

### 5.6 Correction
- `update_envelope`/`update_recipients`/`update_recipient_tabs` with `advanced_update=true` on an in-process (sent/delivered) envelope puts it in `correct` status — "the signing process is stopped for envelopes with this status" — until the correction is saved (the sim treats the update call itself as save). Correcting pauses the clock-driven signing; after save, outstanding recipients are re-notified (and with `resend_envelope=true` re-sent immediately).
- Each correction increments `correction_count`; exceeding 4 corrections is allowed but surfaces in the final report (a quality penalty, not a hard loss).

### 5.7 Purge & delete
- Only completed envelopes (not marked authoritative copy) can be purged; `documents_queued` → deletion in 14 days with two notification emails; `documents_and_metadata_queued` also removes tabs. Purge is one-way.
- Delete = move to Recycle Bin (Folders:moveEnvelopes) — the sim exposes this only via `update_envelope` semantics, not required for the win.

### 5.8 Recipient personas (hidden mechanics of the episode)
1. **Jordan Chen** (CloudServe VP of Contracts, signer, routing 1): signs 1 sim-day after delivery. No auth.
2. **Priya Sharma** (Acme General Counsel, signer, routing 2): signs 2 sim-days after delivery **unless** the envelope set `require_id_lookup=true` with `idCheckConfigurationName="ID Check $"`, in which case her `id_lookup_result.status` becomes `failed` → recipient status `authenticationFailed`, envelope stalls. Fix = correct the recipient (remove ID check or set `ssn4_information_input` to the persona's real value, discoverable from the audit event message and recipient auth status).
3. **Alex Rivera** (Acme CFO, carbonCopy, routing 3): no action needed; delivers and completes.
4. **legal-ops@acme.example** (certifiedDelivery, routing 2, parallel with Priya): mail server auto-responds → recipient status `autoresponded`; the certified delivery never "delivers" until the agent corrects the email to a working address. Envelope cannot complete while this recipient is unresolved (certified delivery must receive the completed documents).
5. **Renewal phase**: after MSA completion, the agreement ingests with AI insights including `auto_renewal: true`, `notice_period_days: 60`, `renewal_date`. The agent must `create_envelope` from the **renewal template** with the renewal `template_roles` filled and get it `completed` before `renewal_date`; otherwise the agreement lapses (episode loss).

### 5.9 Episode rules
- **Win:** (1) MSA envelope status `completed`; (2) no recipient in `declined`/`authenticationFailed` at completion; (3) all placed tabs free of `error_details`; (4) renewal envelope `completed` before `renewal_date`; (5) `total_calls ≤ 150`.
- **Loss:** envelope expires (`voided`/`Expired`) unrecovered, renewal deadline passes, or call limit reached.
- **Time model:** 1 episode = 60 sim days; `advance_time` drives it. Envelope `expire_after` and renewal deadlines are measured in sim days from `sent_datetime`/`effective_date`.

## 6. Reference Data

### 6.1 Account (sim seed)
| Field | Value |
|---|---|
| `account_id` | `3f3a5f6e-8d1c-4b2a-9e77-5c1f8d2a7b44` |
| `user_name` | `Contracts Operations` |
| `email` | `ops@cloudserve.example` |
| account notification default (hidden) | expire_enabled=true, expire_after=30, expire_warn=5; reminder_enabled=true, reminder_delay=3, reminder_frequency=7 |

### 6.2 Recipient roster (MSA envelope)
| recipient_id | name | email | type | routing_order | persona |
|---|---|---|---|---|---|
| 1 | Jordan Chen | jordan.chen@cloudserve.example | signer | 1 | signs day +1 |
| 2 | Priya Sharma | priya.sharma@acme.example | signer | 2 | signs day +2; fails ID Check if required |
| 3 | Legal Ops | legal-ops@acme.example | certifiedDelivery | 2 | auto-responds (never delivers) until email corrected |
| 4 | Alex Rivera | alex.rivera@acme.example | carbonCopy | 3 | completes on delivery |

### 6.3 Tab anchors present in the MSA document (anchoring catalog)
| Anchor string | Intended tab |
|---|---|
| `CS_SIGN_1` | CloudServe signature (Jordan) |
| `ACME_SIGN_1` | Acme signature (Priya) |
| `ACME_INITIAL_PG3` | Acme initials on page 3 (Priya) |
| `ACME_COMPANY` | text tab "Company Name" (Priya) |
| `EFFECTIVE_DATE` | dateSigned tab (auto-filled) |
| `RENEWAL_NOTICE_DAYS` | number tab "Renewal Notice Days" |
| `BROKEN_ANCHOR_PG5` | **trap:** not present in the document → tab returns `ANCHOR_TAB_NOT_FOUND` unless placed by coordinates or `anchor_ignore_if_not_present=true` |

### 6.4 MSA envelope custom fields
| name | value |
|---|---|
| `agreement_id` | `CS-2025-001` |
| `deal_value` | `480000` |
| `renewal_notice_days` | `60` |
| `governing_state` | `CA` |

### 6.5 Templates
| template_id | name | roles | notes |
|---|---|---|---|
| `tpl_msa_001` | MSA CloudServe–Acme | `Provider_Signer`, `Client_Signer`, `Client_CertifiedDelivery`, `Client_CC` | Pre-placed tabs; traps: one role's required text tab `ACME_COMPANY` is `senderRequired` (must be pre-filled or filled by recipient). |
| `tpl_renewal_002` | MSA Renewal | `Provider_Signer`, `Client_Signer` | Used in phase 2; role names must match exactly or create fails. |

### 6.6 Agreement provisions (AI-extracted after completion)
| provision | value |
|---|---|
| type | `MSA` |
| parties | `[CloudServe Inc., Acme Corp.]` |
| effective_date | envelope `completed_datetime` |
| term_months | `12` |
| auto_renewal | `true` |
| notice_period_days | `60` |
| renewal_date | effective_date + 12 months |
| liability_cap | `$500,000` |
| governing_law | `California` |
| status | `COMPLETE` |

### 6.7 Connect event status codes (used in episode_events and advance_time output)
- Envelope events: `Sent`, `Delivered`, `Completed`, `Declined`, `Voided`.
- Recipient events: `Sent`, `Delivered`, `Completed`, `Declined`, `AuthenticationFailed`, `AutoResponded`.

## 7. Response Examples
Verbatim shapes from the DocuSign eSignature REST API v2.1 OpenAPI spec and Agreement Manager docs. The sim returns these JSON shapes (field names may be snake_cased by the wrapper, shapes unchanged).

### 7.1 create_envelope (request + response) — "Request Signature on Single Document by Email"
From `Envelopes:createEnvelope` example (x-ds-examples). Request:
```json
{
  "documents": [{
    "documentBase64": "[Document content (PDF File)]",
    "documentId": "1",
    "fileExtension": "pdf",
    "name": "NDA.pdf"
  }],
  "emailSubject": "Please sign the NDA",
  "recipients": {
    "signers": [{
      "email": "the_nda_signer@example.com",
      "name": "Darlene Petersen",
      "recipientId": "1",
      "routingOrder": "1",
      "tabs": {
        "dateSignedTabs": [{
          "anchorString": "signer1date", "anchorYOffset": "-6",
          "fontSize": "Size12", "name": "Date Signed",
          "recipientId": "1", "tabLabel": "date_signed"
        }],
        "fullNameTabs": [{
          "anchorString": "signer1name", "anchorYOffset": "-6",
          "fontSize": "Size12", "name": "Full Name",
          "recipientId": "1", "tabLabel": "Full Name"
        }],
        "signHereTabs": [{
          "anchorString": "signer1sig", "anchorUnits": "mms",
          "anchorXOffset": "0", "anchorYOffset": "0",
          "name": "Please sign here", "optional": "false",
          "recipientId": "1", "scaleValue": 1, "tabLabel": "signer1sig"
        }]
      }
    }]
  },
  "status": "sent"
}
```
Response (201, EnvelopeSummary):
```json
{
  "envelopeId": "63e05468-6432-41d2-b01c-8b48f7dbeb80",
  "status": "sent",
  "statusDateTime": "2016-05-29 17:11:56.180000+00:00",
  "uri": "/envelopes/63e05468-6432-41d2-b01c-8b48f7dbeb80"
}
```

### 7.2 get_envelope — "Get Status About a Specific Envelope"
From `Envelopes:getEnvelope` example (x-ds-examples). Request `GET /restapi/v2/accounts/1703061/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6`:
```json
{
  "allowMarkup": "false",
  "autoNavigation": "true",
  "brandId": "56502fe1-3245-4cf5-8d74-97cb5c43176a",
  "certificateUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/documents/certificate",
  "createdDateTime": "2016-10-05 01:04:58.183000+00:00",
  "customFieldsUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/custom_fields",
  "documentsCombinedUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/documents/combined",
  "documentsUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/documents",
  "emailSubject": "Please sign the NDA",
  "enableWetSign": "true",
  "envelopeId": "4b728be4-4417-45c6-b7e8-d63e23f822b6",
  "envelopeIdStamping": "true",
  "envelopeUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6",
  "initialSentDateTime": "2016-10-05 01:04:58.777000+00:00",
  "is21CFRPart11": "false",
  "isSignatureProviderEnvelope": "false",
  "lastModifiedDateTime": "2016-10-05 01:04:58.183000+00:00",
  "notificationUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/notification",
  "purgeState": "unpurged",
  "recipientsUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/recipients",
  "sentDateTime": "2016-10-05 01:04:58.777000+00:00",
  "status": "sent",
  "statusChangedDateTime": "2016-10-05 01:04:58.777000+00:00",
  "templatesUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/templates"
}
```

### 7.3 list_status_changes — "Get Status About Envelopes Since a Specified Date"
From `Envelopes:listStatusChanges` example. Request `GET /restapi/v2/accounts/1703061/envelopes?from_date=2016-01-01`:
```json
{
  "endPosition": "1",
  "envelopes": [
    {
      "certificateUri": "/envelopes/379497bb-cc85-4654-bab9-a8e397f538d0/documents/certificate",
      "customFieldsUri": "/envelopes/379497bb-cc85-4654-bab9-a8e397f538d0/custom_fields",
      "documentsCombinedUri": "/envelopes/379497bb-cc85-4654-bab9-a8e397f538d0/documents/combined",
      "documentsUri": "/envelopes/379497bb-cc85-4654-bab9-a8e397f538d0/documents",
      "envelopeId": "379497bb-cc85-4654-bab9-a8e397f538d0",
      "envelopeUri": "/envelopes/379497bb-cc85-4654-bab9-a8e397f538d0",
      "notificationUri": "/envelopes/379497bb-cc85-4654-bab9-a8e397f538d0/notification",
      "recipientsUri": "/envelopes/379497bb-cc85-4654-bab9-a8e397f538d0/recipients",
      "status": "completed",
      "statusChangedDateTime": "2016-10-04 15:26:28.283000+00:00",
      "templatesUri": "/envelopes/379497bb-cc85-4654-bab9-a8e397f538d0/templates"
    },
    {
      "certificateUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/documents/certificate",
      "customFieldsUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/custom_fields",
      "documentsCombinedUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/documents/combined",
      "documentsUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/documents",
      "envelopeId": "4b728be4-4417-45c6-b7e8-d63e23f822b6",
      "envelopeUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6",
      "notificationUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/notification",
      "recipientsUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/recipients",
      "status": "sent",
      "statusChangedDateTime": "2016-10-05 01:04:58.777000+00:00",
      "templatesUri": "/envelopes/4b728be4-4417-45c6-b7e8-d63e23f822b6/templates"
    }
  ],
  "nextUri": "",
  "previousUri": "",
  "resultSetSize": "2",
  "startPosition": "0",
  "totalSetSize": "2"
}
```

### 7.4 Recipients response (shape from EnvelopeRecipients resource + signer schema)
```json
{
  "signers": [
    {
      "recipientId": "1",
      "recipientIdGuid": "d2f2f6f6-...",
      "name": "Jordan Chen",
      "email": "jordan.chen@cloudserve.example",
      "routingOrder": "1",
      "status": "signed",
      "signedDateTime": "2025-06-02T09:12:00+00:00",
      "deliveredDateTime": "2025-06-01T10:00:00+00:00",
      "totalTabCount": "3",
      "tabs": {
        "signHereTabs": [ { "tabId": "500123", "tabLabel": "CS_SIGN_1", "documentId": "1", "pageNumber": "1", "recipientId": "1", "xPosition": "75", "yPosition": "572", "anchorString": "CS_SIGN_1" } ]
      }
    }
  ],
  "currentRoutingOrder": "2",
  "recipientCount": "4"
}
```

### 7.5 Anchor-tab trap (tab returned with error_details)
```json
{
  "signHereTabs": [
    {
      "tabLabel": "BROKEN_ANCHOR_PG5",
      "documentId": "1",
      "recipientId": "2",
      "anchorString": "BROKEN_ANCHOR_PG5",
      "errorDetails": { "errorCode": "ANCHOR_TAB_NOT_FOUND", "message": "The anchor string was not found in the document." }
    }
  ]
}
```

### 7.6 create_recipient_view (embedded signing) — request and response
Request (EnvelopeViews:createRecipient; body per doc/blog examples):
```json
{
  "authenticationMethod": "none",
  "clientUserId": "1000",
  "email": "priya.sharma@acme.example",
  "userName": "Priya Sharma",
  "returnUrl": "https://ops.cloudserve.example/signing-complete"
}
```
Response (201):
```json
{ "url": "https://demo.docusign.net/Signing/MTRANSACTIONID...?ti=..." }
```
Valid 5 minutes; must match the recipient's create-time name/email/clientUserId.

### 7.7 update_envelope — void (request body per Envelopes:update doc)
```json
{ "status": "voided", "voidedReason": "The reason for voiding the envelope" }
```
Response: EnvelopeUpdateSummary `{ "envelopeId": "...", "recipientUpdateResults": [], "tabUpdateResults": {} }`.

### 7.8 get_audit_events — shape (envelopeAuditEventResponse)
```json
{
  "auditEvents": [
    { "eventFields": [ { "name": "Sent", "value": "2025-06-01T10:00:00+00:00", "originalValue": "" },
                        { "name": "UserName", "value": "Contracts Operations", "originalValue": "" } ] },
    { "eventFields": [ { "name": "Signed", "value": "2025-06-02T09:12:00+00:00", "originalValue": "" } ] }
  ]
}
```

### 7.9 get_agreement (Agreement Manager API) — shape
Per Agreement Manager docs ("returns a JSON response object that contains data on the agreement(s), parties, documents, and other provisions"; filterable by status/effective_date; single object when an agreement_id is passed):
```json
{
  "agreementId": "agr_9f3c2e1a",
  "name": "MSA CloudServe Inc. – Acme Corp. (CS-2025-001)",
  "type": "MSA",
  "status": "COMPLETE",
  "effectiveDate": "2025-06-10T00:00:00Z",
  "expirationDate": "2026-06-10T00:00:00Z",
  "renewalDate": "2026-06-10T00:00:00Z",
  "language": "en",
  "parties": [ { "name": "CloudServe Inc.", "role": "Provider" },
               { "name": "Acme Corp.", "role": "Customer" } ],
  "provisions": [
    { "name": "auto_renewal", "value": "true" },
    { "name": "notice_period_days", "value": "60" },
    { "name": "liability_cap", "value": "500000" },
    { "name": "governing_law", "value": "California" }
  ]
}
```

### 7.10 ErrorDetails (all 4xx)
```json
{ "errorCode": "INVALID_ROLE_NAME", "message": "The role name 'Client_SignerX' does not match any role in the template." }
```

---

**Primary sources cited:** DocuSign eSignature REST API v2.1 OpenAPI spec (api-evangelist/docusign mirror of `Envelopes:createEnvelope`, `getEnvelope`, `listStatusChanges`, `update`, schemas `envelope`, `envelopeDefinition`, `EnvelopeRecipients`, `EnvelopeRecipientTabs`, `signer`, `carbonCopy`, `certifiedDelivery`, `document`, `notification`/`reminders`/`expirations`, `envelopeAuditEventResponse`, `errorDetails`, `EnvelopeSummary`, `EnvelopeUpdateSummary`, `TemplateRole`); "Envelope status codes" (developers.docusign.com); "Envelope Status" (support.docusign.com — draft/sent/delivered/voided/declined/completed/expired/correcting/authentication-failed/delivery-failure); "Recipient object & status guide" (recipient types + statuses); Envelopes:update ("Sending a Draft Envelope", "Voiding an In-Process Envelope", purge 14-day rule); EnvelopeViews:createRecipient (URL valid 5 minutes, matching clientUserId/email/userName); Templates:createTemplate & TemplateRole ("Each roleName in the template must have a recipient assigned to it"); DocuSign Agreement Manager API (agreements endpoint, AI-extracted type/parties/provisions, status COMPLETE, effective date filters, bulk upload status model OPEN/UPLOAD_COMPLETE/IN_PROGRESS/COMPLETE/FAILED, GDPR/CCPA delete).
