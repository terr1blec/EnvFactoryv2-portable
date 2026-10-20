# SecurityIncidentResponseDesk
## SOC incident response & privacy-breach notification desk

---

## 1. Direction

**An enterprise Security Operations Center's incident-response and breach-notification desk**, reproducing the PagerDuty REST API v2 incident model (services, alerts, incidents, escalation policies, on-call schedules, log entries, business services) with the Atlassian Statuspage customer-communication surface, overlaid with the statutory privacy-breach notification clocks (GDPR 72h, HIPAA 60-day, SEC Form 8-K Item 1.05 4 business days, CIRCIA 72h/24h, NIS2 24h/72h/1 month, US state statutes) that NIST SP 800-61 incident handling requires the desk to honour.

**Gap filled:** the `security` domain currently contains only two environments, both of which are *identity governance* systems (`AccessRequests`, `IdentityGovernanceProvisioningConsole`) that explicitly own no operational response; the `code` domain's `ProductSecurityCnaDesk` is an outbound vulnerability-disclosure desk (CVE reservation, advisories, patch SLAs). **Nothing in the catalogue models security operations**: detection → alert triage → incident declaration → on-call escalation → containment → privacy-breach assessment → regulator/data-subject notification → post-incident review. That is the missing adjacent system implied by both existing security environments (an approved access request or a published advisory still has to be detected, contained and reported when it is abused).

---

## 2. Overview

The desk is the system of record for one organisation's security incident lifecycle. Monitoring integrations (CrowdStrike Falcon, Okta, AWS GuardDuty, Microsoft Defender, Zscaler) deposit **alerts** against **services**; alerts deduplicate by `alert_key` and are promoted into an **incident** by `trigger_incident`. Every incident carries a priority (P1–P5), an urgency, a category, a resolution code, an escalation level and an assignment derived from the service's **escalation_policy**, whose on-call targets come from **schedules** and **responders**. The incident advances `triggered → acknowledged → resolved`, with `unacknowledge` as the reverse path and `escalate`/`reassign` as the recovery paths; every transition writes an append-only **incident_log_entry** (PagerDuty log-entry vocabulary).

Parallel to the operational record run two dependent ledgers:

* the **public communication ledger** — **business_services** expose customer-visible component status, and **incident_updates** (Statuspage `investigating → identified → monitoring → verified → resolved`) publish to subscribers and move component status;
* the **privacy ledger** — **information_assets** carry data classification, record counts and per-jurisdiction data-subject counts; a **breach_assessment** consumes the incident and its assets and computes the obligation set from the **regulatory_clock_catalog**; each obligation becomes a **privacy_notification** to a regulator, data subject, media outlet, card network or insurer, whose acknowledgment (and follow-up information request) arrives as a status update on the same record.

**Containment/eradication/recovery** are executed as **response_actions** against assets or indicators, and every resolved incident carries a **post_incident_review** with dated corrective actions. All dated obligations — acknowledgement timeouts, auto-resolve timeouts, escalation delays, notification deadlines, review due dates, corrective-action due dates — are derived on demand against `DeskProfile.today` / `current_time` and the holiday calendar, and surfaced by `list_deadlines`, auditing through `check_compliance`.

---

## 3. Entities

Identifier conventions follow PagerDuty: 7-character uppercase alphanumeric object ids (`Q02JTS7`), `type` discriminator strings (`incident`, `service_reference`, `escalation_policy_reference`), and RFC 3339 UTC timestamps with a `Z` suffix. Money is not used in this environment.

### 3.1 DeskProfile (singleton)
The desk configuration that every clock and every legal-entity decision reads (modelled on the PagerDuty *account/settings* surface plus the organisation's regulatory posture).
- `desk_id`: string, required — e.g. `"NW-SOC-1"`.
- `organization_name`, `soc_name`: string, required.
- `time_zone`: string, required, default `"America/New_York"` — IANA tz used for display and business-day maths.
- `today`: date (`YYYY-MM-DD`), required — the simulated clock date (seed `2026-03-02`).
- `current_time`: datetime (RFC 3339), required — the simulated clock instant (seed `2026-03-02T14:00:00Z`).
- `holiday_calendar`: string, required — key into the shipped holiday table (e.g. `US_FEDERAL_2026`); used for the SEC 4-business-day and PIR 5-business-day clocks.
- `holidays`: array of `{date, name}` — expanded calendar (see Reference Data).
- `privacy_officer`: object `{responder_id, name, email, title}` — the accountable DPO/CPO for regulator filings.
- `supervisory_authority`: object `{name, country, portal}` — the GDPR Art. 4(21) lead supervisory authority.
- `sec_registrant`: bool, default `true` — gates the Form 8-K Item 1.05 obligation.
- `hipaa_covered_entity`: bool, default `true` — gates the 45 CFR Part 164 Subpart D obligations.
- `circia_covered_entity`: bool, default `true` — gates the CIRCIA 72h/24h obligations.
- `pci_merchant_level`: string, default `"Level 1"` — drives the card-network notification path.
- `cyber_insurance`: object `{carrier, policy_number, notification_window_hours, hotline}`.
- `business_day_definitions`: object `{sec_materiality_disclosure: 4, post_incident_review: 5}`.

### 3.2 responder
A human on the SOC roster; PagerDuty *User* (name, email, role, time_zone, contact_methods, teams).
- `id`: string, required — PagerDuty-style 7-char id (`PXPGF42`).
- `type`: string, constant `"user"`.
- `name`, `email`: string, required; `email` unique.
- `role`: enum `admin|manager|responder|observer`, default `responder`.
- `job_title`: string, nullable — e.g. `"SOC Tier 2 Analyst"`.
- `time_zone`: string, required — IANA.
- `color`: string, nullable — hex avatar colour (PagerDuty field).
- `description`: string, nullable.
- `active`: bool, default `true`.
- `teams`: array of `{id, type: "team_reference", summary}`.
- `contact_methods`: array of `{id, type, label, address, send_short_email}` where `type ∈ email_contact_method|phone_contact_method|sms_contact_method|push_notification_contact_method|slack_contact_method`.
- `certifications`: array of strings — e.g. `["GIAC GCIH","GCFA"]` (desk-specific; used when auto-selecting an incident commander).

### 3.3 service
A monitored system that originates alerts; PagerDuty *Service*, and the carrier of the acknowledgement and auto-resolve timeouts that generate deadlines.
- `id`, `type` (`"service"`), `name`, `description`, `created_at`.
- `status`: enum `active|warning|disabled`, default `active`.
- `teams`, `escalation_policy` (reference), `business_service_id`.
- `acknowledgement_timeout`: integer seconds, default `1800` — null disables the ack clock.
- `auto_resolve_timeout`: integer seconds, default `14400`.
- `alert_creation`: enum `create_alerts_and_incidents|create_alerts_only`, default `create_alerts_and_incidents`.
- `incident_urgency_rule`: object `{type: "constant"|"use_support_hours", urgency: "high"|"low"}`.
- `support_hours`: object `{type: "fixed_time_per_day", time_zone, start_time, end_time, days_of_week}`.
- `integration_types`: array of `{id, type, label}` — e.g. `crowdstrike`, `okta`, `aws_guardduty`, `microsoft_defender`, `zscaler`, `datadog`, `splunk_es`.
- `last_incident_timestamp`: datetime, nullable.

### 3.4 business_service
A customer-visible capability: the join between technical services/assets and the public status page (PagerDuty *Business Service* × Statuspage *Component*).
- `id` (e.g. `BS-ERP-01`), `name`, `description`, `team_id`, `point_of_contact_responder_id`.
- `criticality`: enum `tier_1|tier_2|tier_3`, default `tier_2`.
- `component_name`: string — the label published on the status page; unique.
- `status`: enum `operational|degraded_performance|partial_outage|major_outage|under_maintenance`, default `operational` (Statuspage component statuses).
- `status_updated_at`, `status_updated_by_incident_id`: nullable.
- `service_ids`, `asset_ids`: arrays of references.
- `customer_facing`: bool, default `true` — non-public internal capabilities may be excluded from updates.
- `subscriber_count`: integer, default `0` — drives `deliver_notifications` volume.

### 3.5 information_asset
The data-scope record that makes breach assessment computable: what data lives where and how many people are affected (modelled on a data-map / record-of-processing inventory, which is what the state statutes and 45 CFR 164.402 require you to consult).
- `id` (e.g. `AST-1042`), `name`, `type` enum `application|database|endpoint|cloud_account|saas_tenant|file_share|backup_media|network_device|email_tenant`.
- `business_service_id`, `owner_responder_id`, `environment` enum `production|staging|corporate`.
- `data_classifications`: array of enum `public|internal|confidential|restricted|personal_data|special_category_personal_data|phi|cardholder_data|credentials_and_secrets|source_code|financial_records`.
- `records_count`: integer, default `0`.
- `contains_personal_data`, `contains_phi`, `contains_cardholder_data`: bool, default derived from `data_classifications`.
- `individual_count_by_jurisdiction`: object mapping jurisdiction code → resident count, e.g. `{"EU": 240, "US-CA": 1260, "US-NY": 5400, "US-TX": 810, "US-FL": 640}` — **the threshold input** for §1798.82(f), NY §899-aa(8)(a), Fla. Stat. §501.171(4), Colo. Rev. Stat. §6-1-716, RCW 19.255.010 and 45 CFR 164.406.
- `encryption_at_rest`: enum `none|aes_256|kms_managed`, default `none`; `encryption_keys_compromised`: bool, default `false` — together they drive the encryption safe harbour (Cal. Civ. Code §1798.82(a) applies to *unencrypted* personal information; 45 CFR 164.402 excludes *secured* PHI).
- `last_assessed_at`: datetime, nullable.

### 3.6 alert
One detection event; PagerDuty *Alert*.
- `id` (`P5IPN6U`), `type` (`"alert"`), `created_at`, `resolved_at` (nullable).
- `status`: enum `triggered|resolved`, default `triggered`.
- `alert_key`: string — the deduplication key; alerts sharing a key group into one incident (e.g. `falcon:detect:7c1f9a2be4d8`).
- `severity`: enum `critical|error|warning|info`, required.
- `service_id`, `incident_id` (nullable), `source_integration`: string.
- `summary`: string, required — one-line title.
- `body`: object `{type: "alert_body", cef_details: {source_identity, device_event_class_id, event_class, name, severity}, details: {…}}` — PagerDuty alert body contract.

### 3.7 incident
The aggregate root and state machine; PagerDuty *Incident* plus desk extensions (`incident_category`, `security_incident`).
- `id` (`Q02JTS7`), `incident_number` (monotonic integer, seed floor `4400`), `type` (`"incident"`).
- `title`: string, required; `body`: `{type: "incident_body", details: string}`.
- `status`: enum `triggered|acknowledged|resolved`, default `triggered`.
- `urgency`: enum `high|low`, default from the service's `incident_urgency_rule`.
- `priority`: `{id, type: "priority_reference", summary}` — one of P1–P5.
- `incident_category`: enum from the reference table (e.g. `ransomware`).
- `security_incident`: bool, default `true` — distinguishes security incidents from availability incidents and gates breach assessment.
- `incident_key`: string, nullable — idempotency key for `trigger_incident`.
- `created_at`, `updated_at`, `resolved_at` (nullable), `last_status_change_at`.
- `last_status_change_by`: actor reference (responder or integration).
- `service_id`, `business_service_id`, `escalation_policy` reference, `teams`.
- `escalation_level`: integer, default `1`.
- `assignments`: array of `{at, assignee: {id, type: "user_reference", summary}}`; `acknowledgements`: array of `{at, acknowledger}`.
- `alert_counts`: object `{all, triggered, resolved}`.
- `is_mergeable`: bool, default `true`.
- `resolution_code`: enum from the resolution table, nullable until resolved; `resolution_notes`: string, nullable.
- `detection_source`: string — e.g. `"CrowdStrike Falcon"`.

### 3.8 incident_log_entry
Append-only timeline; PagerDuty *Log Entry* vocabulary (verification surface for every state change).
- `id`, `type` enum `trigger_log_entry|acknowledge_log_entry|unacknowledge_log_entry|resolve_log_entry|assign_log_entry|reassign_log_entry|escalate_log_entry|notify_log_entry|annotate_log_entry`.
- `created_at`, `incident_id`.
- `agent`: `{id, type, summary}` — responder or integration.
- `channel`: enum `web|api|phone|email|sms|slack`, default `api`.
- `note`: string, nullable (for `annotate_log_entry`).
- `previous_status`, `new_status`: enum, nullable; `escalation_level`: integer, nullable; `assignee_id`: nullable.

### 3.9 response_action
The containment/eradication/recovery record (NIST SP 800-61r2 §3.3 phases; PagerDuty has no native equivalent, so the desk owns it).
- `id` (`RA-…`), `incident_id`, `asset_id` (nullable), `target` (string — hostname, IP, domain, account UPN, mailbox).
- `action_type`: enum from the reference table (e.g. `isolate_endpoint`, `revoke_session_tokens`).
- `phase`: enum `containment|eradication|recovery`, required.
- `status`: enum `planned|executed|failed|reverted`, default `executed`.
- `requested_by_responder_id`, `executed_by`, `executed_at`, `reverted_at`, `revert_reason`.
- `notes`: string, nullable; `automation_runbook`: string, nullable.

### 3.10 incident_update
The customer-facing update; Atlassian Statuspage *Incident Update* + affected components.
- `id`, `incident_id`, `status`: enum `investigating|identified|monitoring|verified|resolved`.
- `body`: string, required.
- `created_at`, `display_at` (nullable — back/post-dated publication).
- `deliver_notifications`: bool, default `true`; `notified_subscriber_count`: integer.
- `affected_components`: array of `{component_name, old_status, new_status}` — applying these mutates `business_service.status`.

### 3.11 breach_assessment
The privacy determination for one incident, versioned (re-assessment supersedes).
- `id` (`BA-2026-0007`), `incident_id`, `version` (integer, default `1`), `created_at`, `assessed_by_responder_id`.
- `status`: enum `pending_notifications|complete|not_a_breach`.
- `determination`: enum `not_a_breach|reportable_dpa|reportable_individuals|reportable_both`.
- `asset_ids`: array; `data_categories`: array of enum.
- `affected_individual_count`: integer; `individual_count_by_jurisdiction`: object.
- `risk_of_harm`: enum `none|low|medium|high` (GDPR Art. 33(1) "risk to the rights and freedoms"; 45 CFR 164.402 "probability of compromise").
- `unauthorized_access_confirmed`: bool, default `false`.
- `encryption_at_rest_applied`, `encryption_keys_compromised`: bool — safe-harbour inputs.
- `ransom_paid`: bool, default `false`; `ransom_paid_at`: datetime, nullable (CIRCIA 24-hour clock).
- `materiality_determined`: bool, default `false`; `materiality_determined_at`: datetime, nullable (starts the SEC 4-business-day clock).
- `jurisdictions`: array of codes derived from assets plus explicit input.
- `obligations`: array of `{obligation_id, code, recipient_type, recipient_name, jurisdiction, legal_basis, clock_description, due_at, threshold_applied, status: pending|notified|waived, notification_id}`.
- `notes`: string.

### 3.12 privacy_notification
One filing obligation realisation; the counterparty ledger for regulators, individuals, media and insurers.
- `id` (`PN-2026-0031`), `breach_assessment_id`, `incident_id`, `obligation_id`.
- `recipient_type`: enum (see Reference Data), `recipient_name`, `jurisdiction`, `legal_basis`.
- `due_at`: datetime; `clock_description`: string — e.g. `"72 hours from awareness of the breach"`.
- `status`: enum `pending|sent|acknowledged|information_requested|waived`, default `pending`.
- `sent_at`, `acknowledged_at`, `late`: bool (computed at submission), `late_by_seconds`.
- `method`: enum `regulator_portal|email|written_letter|web_form|mass_mail|phone`, required.
- `reference_number`: string, nullable — the regulator's acknowledgment id.
- `summary`: string, required — the notification narrative.
- `follow_up_due_at`: datetime, nullable — populated when the regulator returns an information request.
- `response_notes`: string, nullable.

### 3.13 post_incident_review
NIST SP 800-61r2 post-incident activity record, with dated corrective actions.
- `id` (`PIR-2026-0012`), `incident_id`, `status` enum `draft|in_review|completed`, default `draft`.
- `created_at`, `scheduled_for` (datetime, nullable), `completed_at` (nullable), `facilitator_responder_id`.
- `due_at`: datetime — computed as 5 business days after `incident.resolved_at` (desk policy; holiday calendar aware).
- `root_cause`: string, nullable; `contributing_factors`: array of strings; `lessons_learned`: string.
- `action_items`: array of `{id, description, owner_responder_id, due_date, status: open|in_progress|closed, closed_at}`.

---

## 4. Tools

29 tools (ceiling 30). Envelope convention: list endpoints return `{"<collection>": [...], "limit": 25, "offset": 0, "more": false}` exactly as PagerDuty REST API v2 does (`limit` max 100, `offset`-based paging, no total count); single-resource endpoints return the singular key (`{"incident": {…}}`); mutations return the mutated resource.

**Desk context and discovery (8)**

| # | Tool | Core use case | Parameters | Behaviour / returns / errors |
|---|---|---|---|---|
| 1 | `get_desk_profile` | Source org identity, clock, holiday calendar, regulatory posture | — | Returns `{"desk_profile": {…}}` incl. `today`, `current_time`, `holidays`, `sec_registrant`, `supervisory_authority`. |
| 2 | `get_reference_data` | Build valid parameters for every other call | `category` (optional enum: `incident_priorities, alert_severities, incident_statuses, incident_urgencies, incident_categories, resolution_codes, data_classifications, response_action_types, component_statuses, public_update_statuses, notification_recipient_types, regulatory_clock_catalog, teams, contact_method_types, escalation_target_types`) | Returns `{"reference_data": { "<category>": [...] }}`; all categories when omitted. |
| 3 | `list_responders` | Find a responder id to assign, notify or make owner | `team_id`, `role`, `on_call_only` (bool, default false), `escalation_policy_id`, `name_contains`, `limit`, `offset` | Returns `{"responders": [...]}` with contact methods and team references. |
| 4 | `list_services` | Find the service that will carry the incident; read ack/auto-resolve timeouts | `status`, `team_id`, `business_service_id`, `name_contains`, `limit`, `offset` | Returns `{"services": [...]}` incl. `acknowledgement_timeout`, `auto_resolve_timeout`, `escalation_policy`. |
| 5 | `list_business_services` | Identify the customer-visible component and its criticality | `criticality`, `customer_facing`, `name_contains`, `limit`, `offset` | Returns `{"business_services": [...]}`. |
| 6 | `list_assets` | Scope which systems/data are in play for a breach assessment | `business_service_id`, `data_classification`, `environment`, `name_contains`, `limit`, `offset` | Returns `{"assets": [...]}` with `records_count` and `individual_count_by_jurisdiction`. |
| 7 | `get_escalation_policy` | Read who gets paged, after how long, and how many loops | `escalation_policy_id` | Returns `{"escalation_policy": {...}}` with ordered `escalation_rules[]` (`escalation_delay_in_minutes`, `targets[]`), `num_loops`. Errors: `escalation_policy_not_found`. |
| 8 | `list_on_calls` | Resolve the current on-call responder for assignment/escalation | `schedule_id`, `escalation_policy_id`, `user_id`, `at` (datetime, default `current_time`), `limit`, `offset` | Returns `{"oncalls": [{escalation_policy, escalation_level, schedule, user, start, end}]}` (PagerDuty `GET /oncalls` shape). |

**Detection intake (2)**

| # | Tool | Core use case | Parameters | Behaviour / returns / errors |
|---|---|---|---|---|
| 9 | `list_alerts` | Triage the inbound detection stream | `status` (`triggered|resolved`), `severity`, `service_id`, `incident_id`, `alert_key`, `since`, `until`, `limit`, `offset` | Returns `{"alerts": [...]}` newest-first. |
| 10 | `trigger_incident` | Declare the incident that all later work hangs off | `title` (required), `service_id` (required), `urgency` (default from service rule), `priority_id`, `incident_category`, `security_incident` (default true), `body_details`, `alert_ids` (array), `incident_key`, `escalation_policy_id`, `assignee_id`, `detection_source` | Creates the incident, allocates `incident_number`, attaches the listed alerts, sets `escalation_level=1`, assigns the level-1 on-call target (or `assignee_id`), writes `trigger_log_entry` (+`assign_log_entry`) and a `notify_log_entry`. Idempotent on `incident_key`. Errors: `service_not_found`, `no_on_call_target`, `duplicate_incident_key` (returns the existing incident). |

**Incident lifecycle (9)**

| # | Tool | Core use case | Parameters | Behaviour / returns / errors |
|---|---|---|---|---|
| 11 | `get_incident` | Read the whole record incl. inline response actions, obligations and updates | `incident_id`, `include` (array of `alerts|log_entries|response_actions|updates|breach_assessment|post_incident_review`) | Returns `{"incident": {...}}`. |
| 12 | `list_incidents` | Find open work and the incident id for every downstream call | `status`, `urgency`, `priority_id`, `incident_category`, `security_incident`, `service_id`, `business_service_id`, `created_since`, `created_until`, `limit`, `offset` | Returns `{"incidents": [...]}`. |
| 13 | `acknowledge_incident` | Stop the escalation clock and take ownership | `incident_id`, `acknowledger_id` (default: current assignee) | `triggered → acknowledged`; appends `acknowledgements[]` and `acknowledge_log_entry`. Errors: `invalid_status_transition` (already acknowledged or resolved). |
| 14 | `unacknowledge_incident` | Reverse path when the ack was wrong or the responder went unavailable | `incident_id`, `responder_id` | `acknowledged → triggered`; clears the acknowledgement, restarts the escalation clock, writes `unacknowledge_log_entry`. Errors: `invalid_status_transition` when not acknowledged. |
| 15 | `reassign_incident` | Hand the incident to a specific responder | `incident_id`, `assignee_id`, `reason` (optional) | Replaces `assignments`, writes `reassign_log_entry` (+`assign_log_entry`). Errors: `incident_resolved`, `responder_not_found`. |
| 16 | `escalate_incident` | Recovery when the current level is unresponsive past its delay | `incident_id` | Advances `escalation_level`, resolves the next rule's targets, assigns the on-call user (or first target), writes `escalate_log_entry`, resets `last_status_change_at`. Errors: `escalation_exhausted` (`escalation_level` already ≥ `num_loops × len(escalation_rules)`), `incident_resolved`. |
| 17 | `add_incident_note` | Build the investigation timeline / evidence narrative | `incident_id`, `note` (required), `responder_id` | Appends `annotate_log_entry`; returns `{"log_entry": {...}}`. Errors: `incident_not_found`, `empty_note`. |
| 18 | `resolve_incident` | Close the operational lifecycle with a code | `incident_id`, `resolution_code` (required, from reference data), `resolution_notes`, `responder_id`, `publish_update` (bool, default false) | Sets `status=resolved`, `resolved_at`; resolves all attached alerts; writes `resolve_log_entry`; optionally emits a `resolved` incident update; computes PIR `due_at`. Errors: `invalid_status_transition` (already resolved), `invalid_resolution_code`. |
| 19 | `list_incident_log_entries` | Verify every state change actually happened | `incident_id`, `type`, `since`, `until`, `limit`, `offset` | Returns `{"log_entries": [...]}` ascending. |

**Response actions (1)**

| # | Tool | Core use case | Parameters | Behaviour / returns / errors |
|---|---|---|---|---|
| 20 | `record_response_action` | Plan, execute, fail or revert containment/eradication/recovery | `incident_id` (required), `action_id` (update mode), `action_type`, `phase`, `target`, `asset_id`, `status` (default `executed`), `notes`, `responder_id` | Create mode requires `action_type`, `phase`, `target`; update mode transitions `planned→executed|failed`, `executed→reverted`. Recovery-phase actions require at least one executed containment action (`recovery_not_permitted`). Errors: `incident_resolved` (no new actions on a resolved incident), `action_not_found`, `invalid_action_transition`. Returns `{"response_action": {...}}`. |

**Customer communication (1)**

| # | Tool | Core use case | Parameters | Behaviour / returns / errors |
|---|---|---|---|---|
| 21 | `create_incident_update` | Publish status-page updates and move component status | `incident_id`, `status` (required), `body` (required), `affected_components` (array of `{component_name/new_status}` or `{business_service_id, new_status}`), `deliver_notifications` (default true), `display_at` | Writes `incident_update`; applies each component transition to `business_service.status` and records `old_status`/`new_status`; increments `notified_subscriber_count`. Enforces monotonic progression `investigating < identified < monitoring < verified < resolved` (`status_regression_not_allowed`). A `resolved` update requires `incident.status = resolved`. Errors: `incident_not_found`, `component_not_found`, `invalid_component_status`. |

**Privacy / breach notification (4)**

| # | Tool | Core use case | Parameters | Behaviour / returns / errors |
|---|---|---|---|---|
| 22 | `run_breach_assessment` | Turn an incident + data scope into a dated obligation set | `incident_id`, `asset_ids` (required), `data_categories` (required), `risk_of_harm` (required), `unauthorized_access_confirmed`, `affected_individual_count`, `individual_count_by_jurisdiction`, `jurisdictions`, `encryption_at_rest_applied`, `encryption_keys_compromised`, `ransom_paid`, `ransom_paid_at`, `materiality_determined`, `materiality_determined_at`, `assessed_by_responder_id`, `notes` | Idempotent per (incident, version): creates a new `breach_assessment`, computes `determination` and the `obligations[]` with `due_at` from the regulatory clock catalog, and marks it `pending_notifications` / `not_a_breach`. Errors: `incident_not_found`, `not_a_security_incident`, `asset_not_found`, `assessment_already_open` (a prior version with pending obligations). |
| 23 | `get_breach_assessment` | Read the determination and the obligation ledger | `breach_assessment_id` **or** `incident_id` (+ optional `version`) | Returns `{"breach_assessment": {...}}` incl. per-obligation `status` and linked `notification_id`. |
| 24 | `submit_privacy_notification` | File with a regulator / notify individuals / media / insurer | `breach_assessment_id`, `obligation_id` (required), `method` (required), `summary` (required), `submitted_by_responder_id`, `attach_reference` | Creates the `privacy_notification`, sets `status=sent`, `sent_at=current_time`, computes `late`/`late_by_seconds` against `due_at` (a late filing still succeeds but is flagged — real regulators accept late filings and record the delay). Errors: `obligation_not_found`, `obligation_already_notified`, `method_not_permitted_for_recipient`. |
| 25 | `list_privacy_notifications` | Track due, sent, acknowledged and information-requested filings | `breach_assessment_id`, `incident_id`, `status`, `recipient_type`, `jurisdiction`, `due_before`, `limit`, `offset` | Returns `{"privacy_notifications": [...]}` sorted by `due_at`. |

**Post-incident & audit (4)**

| # | Tool | Core use case | Parameters | Behaviour / returns / errors |
|---|---|---|---|---|
| 26 | `create_post_incident_review` | Open the mandatory review for a resolved incident | `incident_id`, `facilitator_responder_id`, `scheduled_for` | Allocates `PIR-…`, computes `due_at` = 5 business days after `resolved_at`. Errors: `incident_not_resolved`, `pir_already_exists`. Returns `{"post_incident_review": {...}}`. |
| 27 | `complete_post_incident_review` | Record root cause, lessons learned and dated corrective actions | `post_incident_review_id`, `root_cause` (required), `contributing_factors`, `lessons_learned`, `action_items` (array of `{description, owner_responder_id, due_date}`) | Sets `status=completed`, `completed_at`, materialises action items with ids; each action item becomes a `corrective_action` deadline. Errors: `pir_not_found`, `already_completed`, `invalid_owner`. |
| 28 | `list_deadlines` | The single derived dated-obligation inventory | `kind` (`incident_acknowledgement, incident_auto_resolve, incident_escalation, breach_assessment, regulatory_notification, post_incident_review, corrective_action`), `status` (`upcoming, due_today, overdue, met`), `incident_id`, `due_before`, `window_days`, `limit`, `offset` | Returns `{"today": …, "current_time": …, "deadlines": [...], "limit": …, "offset": …, "more": …}`; each row carries `deadline_id`, `kind`, `related_type`, `related_id`, `title`, `due_at`, `basis` (the rule citation string), `status`, `overdue_by_seconds`, `recommended_action`. |
| 29 | `check_compliance` | Audit gate proving no clock or duty was missed | `incident_id` (optional scope) | Returns `{"checked_at": …, "findings": [...], "summary": {total, critical, high, medium, compliant}}` with categories `acknowledgement_overdue`, `auto_resolve_breached`, `escalation_due`, `assessment_not_run`, `regulatory_notification_overdue`, `information_request_overdue`, `pir_missing`, `pir_overdue`, `corrective_action_overdue`, `action_planned_not_executed`, `component_status_stale`. |

**Representative source operations deliberately excluded as redundant or peripheral:** PagerDuty `PUT /incidents/{id}` (a generic multipurpose patch — replaced by the explicit `acknowledge_/unacknowledge_/reassign_/escalate_/resolve_` verbs so transitions are auditable), `POST /incidents/{id}/merge` and `PUT /incidents/{id}/snooze` (merge/snooze are convenience operations with no rule content beyond the log entry), `POST /schedules`, `POST /users`, `POST /teams`, `GET /priorities`, `GET /vendors`, `GET /extensions` (entity administration and thin getters; the seeded roster, teams and priorities ship as reference data), Statuspage `POST /subscribers` and `POST /pages` (no subscriber-management workflow is required by the core use cases), and the whole `/analytics/*` and `/audit/*` families (reporting surfaces, not state-advancing operations). The Statuspage `scheduled_maintenances` family is excluded because maintenance suppression is not part of the selected use cases.

---

## 5. State & Rules

### 5.1 Lifecycles

**alert:** `triggered → resolved`. Alerts sharing an `alert_key` are grouped into one incident; resolving an incident resolves all attached alerts (`resolved_at = current_time`). A `triggered` alert with no incident is visible in `list_alerts` and in the `assessment_not_run`/triage finding set.

**incident (the central machine):**
```
triggered ──acknowledge──▶ acknowledged ──resolve──▶ resolved (terminal)
    ▲                          │
    └────unacknowledge─────────┘
triggered|acknowledged ──escalate──▶ same status, escalation_level +1
triggered|acknowledged ──reassign──▶ same status, new assignee
```
* `trigger_incident` always produces `triggered` with `escalation_level = 1` and an automatic assignment to the level-1 target resolved through `list_on_calls`.
* Every transition appends an `incident_log_entry`; the log is append-only and is the only evidence of the transition (`list_incident_log_entries`).
* `resolve_incident` requires a `resolution_code` from the reference table and forbids resolving an already-resolved incident (PagerDuty returns `2002`-style "Invalid Input Provided" for an invalid status change). **A resolved incident is terminal**: no new `response_action`, no `escalate`, no `reassign`.
* Re-running `trigger_incident` with an existing `incident_key` returns the existing incident and adds the named alerts to it instead of creating a duplicate (deduplication).

**response_action:** `planned → executed | failed`; `executed → reverted`. Recovery-phase actions require at least one `executed` containment action on the same incident. No action may be created on a resolved incident.

**incident_update:** strictly monotonic `investigating → identified → monitoring → verified → resolved`; a duplicate of the current status is allowed (Statuspage permits re-posting), a regression is refused. Applying `affected_components` mutates `business_service.status` and stamps `status_updated_by_incident_id`.

**breach_assessment:** `pending_notifications → complete` once every obligation has `status ∈ {notified, waived}`; or `not_a_breach` immediately (no obligations). Re-running creates `version + 1`; the prior version's already-notified obligations are carried forward and never re-issued.

**privacy_notification:** `pending → sent → acknowledged | information_requested`; `information_requested` sets `follow_up_due_at = acknowledged_at + 30 days` and can be returned to `sent` on reply. `waived` is reachable only with a `response_notes` justification.

**post_incident_review:** `draft → in_review → completed`. Its `action_items` are `open → in_progress → closed`.

### 5.2 Temporal rules (all measured from `DeskProfile.current_time` / `today`)

| Clock | Derivation | Citation |
|---|---|---|
| `incident_acknowledgement` | `created_at + service.acknowledgement_timeout` (default 1800 s); overdue while `status = triggered` | Desk policy modelled on PagerDuty `acknowledgement_timeout` service setting |
| `incident_escalation` | `last_status_change_at + escalation_rules[level-1].escalation_delay_in_minutes`; overdue while not acknowledged | PagerDuty escalation-rule semantics |
| `incident_auto_resolve` | `last alert.triggered_at + service.auto_resolve_timeout` | PagerDuty `auto_resolve_timeout` |
| `breach_assessment` | `incident.created_at + 24 h` — the desk's internal "without undue delay" assessment target; findings when a resolved `security_incident` has no assessment | GDPR Art. 33(1) "without undue delay"; 45 CFR 164.404(b) |
| `regulatory_notification` | Per-obligation `due_at` from the regulatory clock catalog (below) | Statutory |
| `post_incident_review` | `incident.resolved_at + 5 business days` (holiday-calendar aware) | NIST SP 800-61r2 §3.4 post-incident activity, operationalised as desk policy |
| `corrective_action` | `action_item.due_date` | Desk policy |

**Business-day arithmetic** uses the shipped US federal holiday calendar (FRCP-6-style roll-forward: a due date falling on a Saturday, Sunday or holiday moves to the next business day). Calendar-day clocks (GDPR 72 h, HIPAA 60 days, CIRCIA 72 h/24 h, state 30/60-day clocks) ignore weekends entirely.

### 5.3 Obligation selection rules (implemented by `run_breach_assessment`)

1. Derive `jurisdictions` as the union of the explicit parameter and the keys of every in-scope asset's `individual_count_by_jurisdiction`.
2. **GDPR/EU** — if personal data is in scope and any EU/EEA jurisdiction is present: emit `gdpr_art33` (supervisory authority, 72 h from awareness). If `risk_of_harm ∈ {medium, high}` also emit `gdpr_art34` (affected individuals, "without undue delay" — modelled 72 h). GDPR offers **no** encryption safe harbour.
3. **HIPAA** — if `phi` is in scope and `DeskProfile.hipaa_covered_entity`: emit `hipaa_individual` (60 days) unless the assets are `aes_256`/`kms_managed` **and** `encryption_keys_compromised = false` (secured PHI exclusion, 45 CFR 164.402). If `affected_individual_count ≥ 500`, also emit `hipaa_hhs_500plus` (contemporaneous, modelled 60 days) and `hipaa_media` for each state with ≥ 500 residents (45 CFR 164.406); otherwise emit `hipaa_hhs_under500_annual` with `due_at` = 1 March of the following year (45 CFR 164.408(c)).
4. **SEC** — if `DeskProfile.sec_registrant` and `materiality_determined`: emit `sec_8k_item105` at `materiality_determined_at + 4 business days`.
5. **CIRCIA** — if `DeskProfile.circia_covered_entity` and `unauthorized_access_confirmed`: emit `circia_covered_incident` (72 h); if `ransom_paid`: emit `circia_ransom_payment` at `ransom_paid_at + 24 h`.
6. **PCI** — if `cardholder_data` is in scope: emit `pci_network` (acquirer/card network, 24 h programme rule).
7. **US states** — for each state code present, apply that statute's threshold against `individual_count_by_jurisdiction` and emit a `state_attorney_general` obligation (and the state individual-notice clock) when the threshold is met: `US-CA` > 500 (Cal. Civ. Code §1798.82(f)), `US-NY` > 5000 (NY GBL §899-aa(8)(a)), `US-FL` ≥ 500 within 30 days (Fla. Stat. §501.171(3)–(4)), `US-CO` ≥ 500 within 30 days (Colo. Rev. Stat. §6-1-716), `US-WA` ≥ 500 within 30 days (RCW 19.255.010(6)), `US-TX` 60 days (Tex. Bus. & Com. Code §521.053(b)), `US-MA` and `US-IL` on the "without unreasonable delay" clock modelled at 30 days. State individual notices are suppressed when the affected personal information was encrypted and the keys were not compromised (statutory safe harbours).
8. **Always-on desk obligations** — `cyber_insurer` (policy condition, 48 h per `DeskProfile.cyber_insurance.notification_window_hours`) and `law_enforcement` (24 h, "as soon as practicable").
9. `determination` = `not_a_breach` when no personal data, PHI or cardholder data is in scope; otherwise `reportable_dpa`, `reportable_individuals` or `reportable_both` per which obligation families were emitted.

### 5.4 Cross-entity rules

* `incident.service_id` → `service.escalation_policy` → `escalation_rules[escalation_level-1]` → on-call user resolved through the schedule; `list_on_calls` is the only sanctioned resolution path.
* `service.business_service_id` → the customer-visible component updated by `create_incident_update`; a business service is `operational` only when no unresolved incident references it.
* `breach_assessment.asset_ids` must all be `information_asset` records; `data_categories` must be a subset of their `data_classifications` (`data_category_not_present_on_assets` error) — this stops an assessment from inventing exposure the data map does not support.
* `privacy_notification.obligation_id` must exist on the named assessment and must not already have a notification.
* A `post_incident_review` exists only for resolved incidents; P1/P2 incidents resolved without one raise a `pir_missing` compliance finding.
* `check_compliance` treats an overdue `regulatory_notification` as `critical` and an overdue `corrective_action` as `medium`; any `critical` finding sets `summary.compliant = false`.

---

## 6. Reference Data

`get_reference_data` returns the following tables. Unless noted, entries are desk-owned vocabularies; the legal entries cite the statute they implement.

**`incident_priorities`** (PagerDuty *Priority*: `id`, `name`, `description`, `order`)
`P1T1` P1 – Critical (order 1, ack target 15 min, confirmed compromise or total outage of a tier-1 service) · `P2H2` P2 – High (order 2, 30 min) · `P3M3` P3 – Moderate (order 3, 4 h) · `P4L4` P4 – Low (order 4, 1 business day) · `P5I5` P5 – Informational (order 5, 3 business days).

**`alert_severities`** — `critical`, `error`, `warning`, `info` (PagerDuty `Alert.severity`).

**`incident_statuses`** — `triggered`, `acknowledged`, `resolved`. **`incident_urgencies`** — `high`, `low`.

**`incident_categories`** — `ransomware`, `business_email_compromise`, `phishing_credential_harvest`, `credential_stuffing`, `web_application_compromise`, `data_exfiltration`, `insider_misuse`, `denial_of_service`, `misconfiguration_exposure`, `lost_or_stolen_device`, `third_party_breach`, `supply_chain_compromise`, `malware_infection`, `unauthorized_access`, `physical_security_incident`.

**`resolution_codes`** — `false_positive`, `benign_activity`, `duplicate`, `operational_fix_applied`, `workaround_applied`, `change_related`, `misconfiguration_remediated`, `malware_eradicated`, `contained_no_data_loss`, `confirmed_breach_remediated`, `vendor_patch_pending`, `legal_hold_open`, `inconclusive_no_further_action`.

**`data_classifications`** — `public`, `internal`, `confidential`, `restricted`, `personal_data`, `special_category_personal_data`, `phi`, `cardholder_data`, `credentials_and_secrets`, `source_code`, `financial_records`, `customer_contract_data`.

**`response_action_types`** (each with a permitted `phase`) — `isolate_endpoint` (containment), `disable_account` (containment), `revoke_session_tokens` (containment), `revoke_api_key` (containment), `block_ip_or_domain` (containment), `quarantine_email` (containment), `disable_mailbox_forwarding` (containment), `enable_waf_rule` (containment), `force_password_reset` (eradication), `reset_mfa_enrollment` (eradication), `rotate_encryption_key` (eradication), `patch_vulnerability` (eradication), `take_service_offline` (eradication), `restore_from_backup` (recovery), `preserve_forensic_image` (recovery).

**`component_statuses`** — `operational`, `degraded_performance`, `partial_outage`, `major_outage`, `under_maintenance` (Statuspage). **`public_update_statuses`** — `investigating`, `identified`, `monitoring`, `verified`, `resolved` (Statuspage incident status).

**`notification_recipient_types`** — `supervisory_authority`, `affected_individual`, `hhs_ocr`, `state_attorney_general`, `consumer_reporting_agency`, `media_outlet`, `card_network`, `securities_regulator`, `cisa_csirt`, `law_enforcement`, `cyber_insurer`, `business_partner`, `internal_executive_committee`.

**`regulatory_clock_catalog`** (the obligation engine's rule table)

| code | recipient_type | jurisdiction | legal_basis | clock |
|---|---|---|---|---|
| `gdpr_art33` | supervisory_authority | EU/EEA | GDPR Art. 33(1) | 72 h calendar hours from awareness |
| `gdpr_art34` | affected_individual | EU/EEA | GDPR Art. 34(1) | without undue delay (modelled 72 h) |
| `nis2_early_warning` | cisa_csirt | EU/EEA | NIS2 (EU) 2022/2555 Art. 23(4)(a) | 24 h |
| `nis2_incident_notification` | cisa_csirt | EU/EEA | NIS2 Art. 23(4)(b) | 72 h |
| `nis2_final_report` | cisa_csirt | EU/EEA | NIS2 Art. 23(4)(d) | 1 month |
| `hipaa_individual` | affected_individual | US (HIPAA) | 45 CFR 164.404(b) | ≤ 60 calendar days from discovery |
| `hipaa_hhs_500plus` | hhs_ocr | US | 45 CFR 164.408(b) | contemporaneous with individual notice |
| `hipaa_hhs_under500_annual` | hhs_ocr | US | 45 CFR 164.408(c) | annual log, by 1 March following |
| `hipaa_media` | media_outlet | US state | 45 CFR 164.406 | ≤ 60 days when ≥ 500 state residents |
| `sec_8k_item105` | securities_regulator | US | Form 8-K Item 1.05, Rel. 33-11216 / 34-97989 | 4 business days after materiality determination |
| `circia_covered_incident` | cisa_csirt | US | 6 U.S.C. §681b(b)(1) | 72 h |
| `circia_ransom_payment` | cisa_csirt | US | 6 U.S.C. §681b(b)(2) | 24 h after payment |
| `ca_ag` / `ca_individual` | state_attorney_general / affected_individual | US-CA | Cal. Civ. Code §1798.82(f) / (a) | without unreasonable delay (modelled 30 d); AG threshold > 500 CA residents; encryption safe harbour |
| `ny_ag_dos` | state_attorney_general | US-NY | NY Gen. Bus. Law §899-aa(8)(a) | without unreasonable delay (modelled 30 d); threshold > 5000 NY residents |
| `ma_ag_ocabr` | state_attorney_general | US-MA | M.G.L. c. 93H §3(b) | without unreasonable delay (modelled 30 d) |
| `il_ag` | state_attorney_general | US-IL | 815 ILCS 530/10(a) | without unreasonable delay (modelled 30 d); threshold > 500 IL residents |
| `tx_ag` | state_attorney_general | US-TX | Tex. Bus. & Com. Code §521.053(b) | 60 days |
| `fl_ag` | state_attorney_general | US-FL | Fla. Stat. §501.171(3)–(4) | 30 days; threshold ≥ 500 FL residents |
| `co_ag` | state_attorney_general | US-CO | Colo. Rev. Stat. §6-1-716(2)(g) | 30 days; threshold ≥ 500 residents |
| `wa_ag` | state_attorney_general | US-WA | RCW 19.255.010(6) | 30 days; threshold ≥ 500 residents |
| `pci_network` | card_network | global | PCI DSS v4.0.1 Req. 12.10.1 + card-brand rules | 24 h to acquirer/network |
| `cyber_insurer` | cyber_insurer | n/a | policy notification condition | 48 h |
| `law_enforcement` | law_enforcement | n/a | desk policy for suspected computer crime | 24 h |

**`teams`** — `PQ9K7I8` Security Operations Center · `PQ9K7I9` Security Engineering · `PQ9K7IA` Identity & Access Management · `PQ9K7IB` Privacy Office · `PQ9K7IC` Legal & Compliance · `PQ9K7ID` IT Infrastructure · `PQ9K7IE` Application Engineering · `PQ9K7IF` Executive Leadership.

**`contact_method_types`** — `email_contact_method`, `phone_contact_method`, `sms_contact_method`, `push_notification_contact_method`, `slack_contact_method`, `whatsapp_contact_method`.

**`holidays`** (`US_FEDERAL_2026`, shipped on `desk_profile`) — 2026-01-01 New Year's Day · 2026-01-19 Martin Luther King, Jr. Day · 2026-02-16 Washington's Birthday · 2026-05-25 Memorial Day · 2026-06-19 Juneteenth · 2026-07-03 Independence Day (observed) · 2026-09-07 Labor Day · 2026-10-12 Columbus Day · 2026-11-11 Veterans Day · 2026-11-26 Thanksgiving Day · 2026-12-25 Christmas Day.

**Seeded operational state** — 12 responders, 5 schedules (SOC Tier 1 24×7, SOC Tier 2 24×7, Security Engineering follow-the-sun, Privacy Office business hours, Incident Commander rotation), 3 escalation policies, 9 services (`Okta Authentication`, `Financial Reporting Platform`, `Patient Portal API`, `Corporate Email`, `AWS Production Account`, `Endpoint Fleet`, `Data Warehouse`, `VPN Gateway`, `Public Website`), 8 business services, 14 information assets, and a live stream of `triggered` alerts from the six named integrations.

---

## 7. Response Examples

All bodies follow PagerDuty REST API v2 conventions (`snake_case`, singular-key envelopes for single resources, `{collection, limit, offset, more}` for lists, RFC 3339 `Z` timestamps); Statuspage conventions are used inside incident updates and component status values.

### 7.1 `get_desk_profile` — success
```json
{
  "desk_profile": {
    "desk_id": "NW-SOC-1",
    "organization_name": "Northwind Health Systems, Inc.",
    "soc_name": "Northwind Global Security Operations Center",
    "time_zone": "America/New_York",
    "today": "2026-03-02",
    "current_time": "2026-03-02T14:00:00Z",
    "holiday_calendar": "US_FEDERAL_2026",
    "holidays": [
      {"date": "2026-01-01", "name": "New Year's Day"},
      {"date": "2026-01-19", "name": "Martin Luther King, Jr. Day"},
      {"date": "2026-02-16", "name": "Washington's Birthday"},
      {"date": "2026-05-25", "name": "Memorial Day"},
      {"date": "2026-06-19", "name": "Juneteenth National Independence Day"},
      {"date": "2026-07-03", "name": "Independence Day (observed)"},
      {"date": "2026-09-07", "name": "Labor Day"},
      {"date": "2026-10-12", "name": "Columbus Day"},
      {"date": "2026-11-11", "name": "Veterans Day"},
      {"date": "2026-11-26", "name": "Thanksgiving Day"},
      {"date": "2026-12-25", "name": "Christmas Day"}
    ],
    "privacy_officer": {
      "responder_id": "P4RTY7K",
      "name": "Dana Whitfield",
      "email": "dana.whitfield@northwindhealth.example",
      "title": "Chief Privacy Officer"
    },
    "supervisory_authority": {
      "name": "Data Protection Commission (Ireland)",
      "country": "IE",
      "portal": "https://www.dataprotection.ie/report-a-breach"
    },
    "sec_registrant": true,
    "hipaa_covered_entity": true,
    "circia_covered_entity": true,
    "pci_merchant_level": "Level 1",
    "cyber_insurance": {
      "carrier": "Ardent Specialty Insurance",
      "policy_number": "CYB-2026-004188",
      "notification_window_hours": 48,
      "hotline": "+1-800-555-0142"
    },
    "business_day_definitions": {"sec_materiality_disclosure": 4, "post_incident_review": 5}
  }
}
```

### 7.2 `list_incidents` — list envelope
```json
{
  "incidents": [
    {
      "id": "Q02JTS7",
      "incident_number": 4471,
      "type": "incident",
      "title": "Ransomware execution on FIN-DB-02 (financial reporting database)",
      "status": "triggered",
      "urgency": "high",
      "priority": {"id": "P1T1", "type": "priority_reference", "summary": "P1 - Critical"},
      "incident_category": "ransomware",
      "security_incident": true,
      "created_at": "2026-03-02T13:35:00Z",
      "updated_at": "2026-03-02T13:41:22Z",
      "resolved_at": null,
      "last_status_change_at": "2026-03-02T13:40:00Z",
      "last_status_change_by": {"id": "PXPGF42", "type": "user_reference", "summary": "Earline Greenholt"},
      "incident_key": "falcon:detect:7c1f9a2be4d8",
      "service": {
        "id": "PIJ90N7",
        "type": "service_reference",
        "summary": "Financial Reporting Platform",
        "self": "https://api.desks.example/services/PIJ90N7",
        "html_url": "https://northwind.desks.example/service-directory/PIJ90N7"
      },
      "business_service": {"id": "BS-ERP-01", "type": "business_service_reference", "summary": "Financial Reporting (customer-facing)"},
      "escalation_policy": {"id": "PQ9K7I8", "type": "escalation_policy_reference", "summary": "SOC Tier 1 -> Tier 2 -> Security Leadership"},
      "escalation_level": 2,
      "teams": [{"id": "PQ9K7I8", "type": "team_reference", "summary": "Security Operations Center"}],
      "assignments": [
        {"at": "2026-03-02T13:35:00Z", "assignee": {"id": "PXPGF42", "type": "user_reference", "summary": "Earline Greenholt"}},
        {"at": "2026-03-02T13:40:00Z", "assignee": {"id": "P7K9L2M", "type": "user_reference", "summary": "Marcus Oyelaran"}}
      ],
      "acknowledgements": [],
      "alert_counts": {"all": 3, "triggered": 3, "resolved": 0},
      "is_mergeable": true,
      "body": {
        "type": "incident_body",
        "details": "Falcon detected on-host encryption behaviour consistent with ransomware on FIN-DB-02. Host isolated by automation ticket SOAR-88412."
      },
      "incident_type": {"name": "security_incident", "type": "incident_type"},
      "resolution_code": null,
      "resolve_reason": null
    },
    {
      "id": "Q02JTR2",
      "incident_number": 4470,
      "type": "incident",
      "title": "Impossible-travel sign-ins for 14 Okta accounts",
      "status": "acknowledged",
      "urgency": "high",
      "priority": {"id": "P2H2", "type": "priority_reference", "summary": "P2 - High"},
      "incident_category": "credential_stuffing",
      "security_incident": true,
      "created_at": "2026-03-02T09:12:44Z",
      "updated_at": "2026-03-02T09:31:02Z",
      "resolved_at": null,
      "last_status_change_at": "2026-03-02T09:18:03Z",
      "last_status_change_by": {"id": "P3MN8Q4", "type": "user_reference", "summary": "Priya Raghunathan"},
      "incident_key": "okta:risk:impossible_travel:20260302",
      "service": {"id": "PIJ90N1", "type": "service_reference", "summary": "Okta Authentication"},
      "business_service": {"id": "BS-IAM-01", "type": "business_service_reference", "summary": "Workforce Sign-In"},
      "escalation_policy": {"id": "PQ9K7I8", "type": "escalation_policy_reference", "summary": "SOC Tier 1 -> Tier 2 -> Security Leadership"},
      "escalation_level": 1,
      "teams": [{"id": "PQ9K7IA", "type": "team_reference", "summary": "Identity & Access Management"}],
      "assignments": [{"at": "2026-03-02T09:12:44Z", "assignee": {"id": "P3MN8Q4", "type": "user_reference", "summary": "Priya Raghunathan"}}],
      "acknowledgements": [{"at": "2026-03-02T09:18:03Z", "acknowledger": {"id": "P3MN8Q4", "type": "user_reference", "summary": "Priya Raghunathan"}}],
      "alert_counts": {"all": 14, "triggered": 0, "resolved": 14},
      "is_mergeable": false,
      "body": {"type": "incident_body", "details": "Okta risk engine flagged 14 sign-ins from two ASNs with no prior history."},
      "incident_type": {"name": "security_incident", "type": "incident_type"},
      "resolution_code": null,
      "resolve_reason": null
    }
  ],
  "limit": 25,
  "offset": 0,
  "more": false
}
```

### 7.3 `trigger_incident` — success (single-resource envelope)
```json
{
  "incident": {
    "id": "Q02JTS7",
    "incident_number": 4471,
    "type": "incident",
    "title": "Ransomware execution on FIN-DB-02 (financial reporting database)",
    "status": "triggered",
    "urgency": "high",
    "priority": {"id": "P1T1", "type": "priority_reference", "summary": "P1 - Critical"},
    "incident_category": "ransomware",
    "security_incident": true,
    "incident_key": "falcon:detect:7c1f9a2be4d8",
    "detection_source": "CrowdStrike Falcon",
    "created_at": "2026-03-02T13:35:00Z",
    "updated_at": "2026-03-02T13:35:00Z",
    "last_status_change_at": "2026-03-02T13:35:00Z",
    "service": {"id": "PIJ90N7", "type": "service_reference", "summary": "Financial Reporting Platform"},
    "escalation_policy": {"id": "PQ9K7I8", "type": "escalation_policy_reference", "summary": "SOC Tier 1 -> Tier 2 -> Security Leadership"},
    "escalation_level": 1,
    "assignments": [{"at": "2026-03-02T13:35:00Z", "assignee": {"id": "PXPGF42", "type": "user_reference", "summary": "Earline Greenholt"}}],
    "acknowledgements": [],
    "alert_counts": {"all": 3, "triggered": 3, "resolved": 0},
    "body": {"type": "incident_body", "details": "Falcon detected on-host encryption behaviour consistent with ransomware on FIN-DB-02."},
    "is_mergeable": true,
    "resolve_reason": null
  }
}
```

### 7.4 `list_incident_log_entries` — list envelope (verification of state changes)
```json
{
  "log_entries": [
    {
      "id": "R4TG1Y8",
      "type": "trigger_log_entry",
      "created_at": "2026-03-02T13:35:00Z",
      "incident_id": "Q02JTS7",
      "agent": {"id": "P9RQ2X1", "type": "integration_reference", "summary": "CrowdStrike Falcon"},
      "channel": "api",
      "alert_id": "P5IPN6U",
      "previous_status": null,
      "new_status": "triggered"
    },
    {
      "id": "R4TG1YA",
      "type": "assign_log_entry",
      "created_at": "2026-03-02T13:35:00Z",
      "incident_id": "Q02JTS7",
      "agent": {"id": "P9RQ2X1", "type": "integration_reference", "summary": "CrowdStrike Falcon"},
      "channel": "api",
      "assignee_id": "PXPGF42",
      "escalation_level": 1
    },
    {
      "id": "R4TG2C3",
      "type": "escalate_log_entry",
      "created_at": "2026-03-02T13:40:00Z",
      "incident_id": "Q02JTS7",
      "agent": {"id": "P4ADM1N", "type": "user_reference", "summary": "Sam Okonkwo"},
      "channel": "web",
      "previous_status": "triggered",
      "new_status": "triggered",
      "escalation_level": 2,
      "assignee_id": "P7K9L2M",
      "note": "No acknowledgement after the 5-minute incident-commander beacon; escalated to Tier 2."
    },
    {
      "id": "R4TG3E9",
      "type": "annotate_log_entry",
      "created_at": "2026-03-02T13:52:11Z",
      "incident_id": "Q02JTS7",
      "agent": {"id": "P7K9L2M", "type": "user_reference", "summary": "Marcus Oyelaran"},
      "channel": "web",
      "note": "Confirmed LockBit-family notes; FIN-DB-02 contains 12,400 patient financial records."
    }
  ],
  "limit": 25,
  "offset": 0,
  "more": false
}
```

### 7.5 `record_response_action` — success
```json
{
  "response_action": {
    "id": "RA-2026-0088",
    "incident_id": "Q02JTS7",
    "asset_id": "AST-1042",
    "action_type": "isolate_endpoint",
    "phase": "containment",
    "target": "FIN-DB-02",
    "status": "executed",
    "requested_by_responder_id": "P7K9L2M",
    "executed_by": "P7K9L2M",
    "executed_at": "2026-03-02T13:44:19Z",
    "reverted_at": null,
    "revert_reason": null,
    "notes": "Network isolation applied via CrowdStrike RTR; host left online for memory capture.",
    "automation_runbook": "SOAR-88412"
  }
}
```

### 7.6 `create_incident_update` — success (Statuspage shape inside a desk envelope)
```json
{
  "incident_update": {
    "id": "dyq3z6l8v1kq",
    "incident_id": "Q02JTS7",
    "status": "identified",
    "body": "We are responding to a security incident affecting the Financial Reporting platform. Reporting is unavailable while we contain it. No action is required from customers at this time.",
    "created_at": "2026-03-02T14:05:00Z",
    "display_at": "2026-03-02T14:05:00Z",
    "deliver_notifications": true,
    "notified_subscriber_count": 3184,
    "affected_components": [
      {"component_name": "Financial Reporting", "old_status": "operational", "new_status": "major_outage"}
    ]
  }
}
```

### 7.7 `run_breach_assessment` — success (obligation ledger)
```json
{
  "breach_assessment": {
    "id": "BA-2026-0007",
    "incident_id": "Q02JTS7",
    "version": 1,
    "created_at": "2026-03-02T14:20:00Z",
    "assessed_by_responder_id": "P4RTY7K",
    "status": "pending_notifications",
    "determination": "reportable_both",
    "asset_ids": ["AST-1042"],
    "data_categories": ["personal_data", "phi", "financial_records"],
    "affected_individual_count": 12400,
    "individual_count_by_jurisdiction": {"EU": 240, "US-CA": 1260, "US-NY": 5400, "US-TX": 810, "US-FL": 640},
    "risk_of_harm": "high",
    "unauthorized_access_confirmed": true,
    "encryption_at_rest_applied": false,
    "encryption_keys_compromised": false,
    "ransom_paid": false,
    "ransom_paid_at": null,
    "materiality_determined": false,
    "materiality_determined_at": null,
    "jurisdictions": ["EU", "US-CA", "US-NY", "US-TX", "US-FL"],
    "obligations": [
      {
        "obligation_id": "OB-1",
        "code": "gdpr_art33",
        "recipient_type": "supervisory_authority",
        "recipient_name": "Data Protection Commission (Ireland)",
        "jurisdiction": "EU",
        "legal_basis": "GDPR Art. 33(1)",
        "clock_description": "72 hours from awareness of the breach",
        "due_at": "2026-03-05T13:35:00Z",
        "threshold_applied": null,
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-2",
        "code": "gdpr_art34",
        "recipient_type": "affected_individual",
        "recipient_name": "240 EU data subjects",
        "jurisdiction": "EU",
        "legal_basis": "GDPR Art. 34(1)",
        "clock_description": "without undue delay - 72 hours modelled",
        "due_at": "2026-03-05T13:35:00Z",
        "threshold_applied": null,
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-3",
        "code": "hipaa_individual",
        "recipient_type": "affected_individual",
        "recipient_name": "12,400 affected individuals",
        "jurisdiction": "US",
        "legal_basis": "45 CFR 164.404(b)",
        "clock_description": "no later than 60 calendar days from discovery",
        "due_at": "2026-05-01T13:35:00Z",
        "threshold_applied": null,
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-4",
        "code": "hipaa_hhs_500plus",
        "recipient_type": "hhs_ocr",
        "recipient_name": "U.S. Department of Health and Human Services, Office for Civil Rights",
        "jurisdiction": "US",
        "legal_basis": "45 CFR 164.408(b)",
        "clock_description": "contemporaneous with individual notice - 60 days modelled",
        "due_at": "2026-05-01T13:35:00Z",
        "threshold_applied": "affected individuals >= 500",
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-5",
        "code": "hipaa_media",
        "recipient_type": "media_outlet",
        "recipient_name": "Prominent media outlets serving NY and CA",
        "jurisdiction": "US-NY,US-CA",
        "legal_basis": "45 CFR 164.406",
        "clock_description": "no later than 60 calendar days when >= 500 residents of a State",
        "due_at": "2026-05-01T13:35:00Z",
        "threshold_applied": "US-NY 5400 >= 500; US-CA 1260 >= 500",
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-6",
        "code": "ny_ag_dos",
        "recipient_type": "state_attorney_general",
        "recipient_name": "New York Attorney General, Department of State and State Police",
        "jurisdiction": "US-NY",
        "legal_basis": "NY Gen. Bus. Law \u00a7899-aa(8)(a)",
        "clock_description": "without unreasonable delay - 30 days modelled",
        "due_at": "2026-04-01T13:35:00Z",
        "threshold_applied": "US-NY 5400 > 5000",
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-7",
        "code": "ca_ag",
        "recipient_type": "state_attorney_general",
        "recipient_name": "California Attorney General",
        "jurisdiction": "US-CA",
        "legal_basis": "Cal. Civ. Code \u00a71798.82(f)",
        "clock_description": "single sample submitter notice, without unreasonable delay",
        "due_at": "2026-04-01T13:35:00Z",
        "threshold_applied": "US-CA 1260 > 500",
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-8",
        "code": "fl_ag",
        "recipient_type": "state_attorney_general",
        "recipient_name": "Florida Department of Legal Affairs",
        "jurisdiction": "US-FL",
        "legal_basis": "Fla. Stat. \u00a7501.171(3)-(4)",
        "clock_description": "30 days",
        "due_at": "2026-04-01T13:35:00Z",
        "threshold_applied": "US-FL 640 >= 500",
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-9",
        "code": "tx_ag",
        "recipient_type": "state_attorney_general",
        "recipient_name": "Texas Attorney General",
        "jurisdiction": "US-TX",
        "legal_basis": "Tex. Bus. & Com. Code \u00a7521.053(b)",
        "clock_description": "60 days",
        "due_at": "2026-05-01T13:35:00Z",
        "threshold_applied": "US-TX 810 >= 500",
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-10",
        "code": "circia_covered_incident",
        "recipient_type": "cisa_csirt",
        "recipient_name": "CISA / CIRCIA Incident Reporting",
        "jurisdiction": "US",
        "legal_basis": "6 U.S.C. \u00a7681b(b)(1)",
        "clock_description": "72 hours after the covered cyber incident",
        "due_at": "2026-03-05T13:35:00Z",
        "threshold_applied": null,
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-11",
        "code": "cyber_insurer",
        "recipient_type": "cyber_insurer",
        "recipient_name": "Ardent Specialty Insurance (CYB-2026-004188)",
        "jurisdiction": null,
        "legal_basis": "policy notification condition",
        "clock_description": "48 hours",
        "due_at": "2026-03-04T13:35:00Z",
        "threshold_applied": null,
        "status": "pending",
        "notification_id": null
      },
      {
        "obligation_id": "OB-12",
        "code": "law_enforcement",
        "recipient_type": "law_enforcement",
        "recipient_name": "FBI IC3 / local field office",
        "jurisdiction": "US",
        "legal_basis": "desk policy for suspected computer crime",
        "clock_description": "24 hours",
        "due_at": "2026-03-03T13:35:00Z",
        "threshold_applied": null,
        "status": "pending",
        "notification_id": null
      }
    ],
    "notes": "Ransomware with confirmed exfiltration of the FIN-DB-02 reporting tables. Materiality determination with Legal scheduled 2026-03-03."
  }
}
```

### 7.8 `submit_privacy_notification` — success
```json
{
  "privacy_notification": {
    "id": "PN-2026-0031",
    "breach_assessment_id": "BA-2026-0007",
    "incident_id": "Q02JTS7",
    "obligation_id": "OB-1",
    "recipient_type": "supervisory_authority",
    "recipient_name": "Data Protection Commission (Ireland)",
    "jurisdiction": "EU",
    "legal_basis": "GDPR Art. 33(1)",
    "due_at": "2026-03-05T13:35:00Z",
    "status": "sent",
    "sent_at": "2026-03-02T15:02:40Z",
    "acknowledged_at": null,
    "late": false,
    "late_by_seconds": 0,
    "method": "regulator_portal",
    "reference_number": null,
    "summary": "Notification of a personal data breach affecting 240 EU-resident data subjects: ransomware with confirmed unauthorised exfiltration from the financial reporting database FIN-DB-02 on 2026-03-02 at 13:35 UTC. Containment actions taken; remedial measures under way.",
    "follow_up_due_at": null,
    "response_notes": null
  }
}
```

### 7.9 `list_privacy_notifications` — list envelope after a regulator response arrives
```json
{
  "privacy_notifications": [
    {
      "id": "PN-2026-0031",
      "breach_assessment_id": "BA-2026-0007",
      "incident_id": "Q02JTS7",
      "obligation_id": "OB-1",
      "recipient_type": "supervisory_authority",
      "recipient_name": "Data Protection Commission (Ireland)",
      "jurisdiction": "EU",
      "legal_basis": "GDPR Art. 33(1)",
      "due_at": "2026-03-05T13:35:00Z",
      "status": "information_requested",
      "sent_at": "2026-03-02T15:02:40Z",
      "acknowledged_at": "2026-03-03T09:15:00Z",
      "late": false,
      "late_by_seconds": 0,
      "method": "regulator_portal",
      "reference_number": "DPC-2026-BR-004481",
      "follow_up_due_at": "2026-04-02T09:15:00Z",
      "response_notes": "DPC requested the full data-subject notification template and the forensic report by 2026-04-02."
    },
    {
      "id": "PN-2026-0032",
      "breach_assessment_id": "BA-2026-0007",
      "incident_id": "Q02JTS7",
      "obligation_id": "OB-11",
      "recipient_type": "cyber_insurer",
      "recipient_name": "Ardent Specialty Insurance (CYB-2026-004188)",
      "jurisdiction": null,
      "legal_basis": "policy notification condition",
      "due_at": "2026-03-04T13:35:00Z",
      "status": "sent",
      "sent_at": "2026-03-02T15:20:11Z",
      "acknowledged_at": null,
      "late": false,
      "late_by_seconds": 0,
      "method": "email",
      "reference_number": "CLM-2026-77412",
      "follow_up_due_at": null,
      "response_notes": null
    }
  ],
  "limit": 25,
  "offset": 0,
  "more": false
}
```

### 7.10 `list_deadlines` — the derived dated-obligation inventory
```json
{
  "today": "2026-03-02",
  "current_time": "2026-03-02T14:00:00Z",
  "deadlines": [
    {
      "deadline_id": "DL-INC-4470-ACK",
      "kind": "incident_acknowledgement",
      "related_type": "incident",
      "related_id": "Q02JTR2",
      "title": "Acknowledge incident #4470 (P2 - Impossible-travel sign-ins)",
      "due_at": "2026-03-02T09:42:44Z",
      "basis": "service.acknowledgement_timeout = 1800s",
      "status": "met",
      "met_at": "2026-03-02T09:18:03Z",
      "overdue_by_seconds": 0,
      "recommended_action": null
    },
    {
      "deadline_id": "DL-INC-4471-ACK",
      "kind": "incident_acknowledgement",
      "related_type": "incident",
      "related_id": "Q02JTS7",
      "title": "Acknowledge incident #4471 (P1 - Ransomware execution)",
      "due_at": "2026-03-02T13:35:15Z",
      "basis": "service.acknowledgement_timeout = 15s for P1 priority override",
      "status": "overdue",
      "overdue_by_seconds": 2685,
      "recommended_action": "acknowledge_incident or escalate_incident"
    },
    {
      "deadline_id": "DL-PN-0031",
      "kind": "regulatory_notification",
      "related_type": "privacy_notification",
      "related_id": "PN-2026-0031",
      "title": "GDPR Art. 33(1) notification to Data Protection Commission (Ireland)",
      "due_at": "2026-03-05T13:35:00Z",
      "basis": "regulatory_clock_catalog[gdpr_art33]: 72 hours from awareness",
      "status": "upcoming",
      "overdue_by_seconds": 0,
      "recommended_action": "submit_privacy_notification"
    },
    {
      "deadline_id": "DL-PN-0031-FU",
      "kind": "regulatory_notification",
      "related_type": "privacy_notification",
      "related_id": "PN-2026-0031",
      "title": "Respond to DPC information request (DPC-2026-BR-004481)",
      "due_at": "2026-04-02T09:15:00Z",
      "basis": "follow_up_due_at set from the regulator acknowledgement",
      "status": "upcoming",
      "overdue_by_seconds": 0,
      "recommended_action": "submit_privacy_notification"
    },
    {
      "deadline_id": "DL-PIR-4471",
      "kind": "post_incident_review",
      "related_type": "incident",
      "related_id": "Q02JTS7",
      "title": "Post-incident review for incident #4471",
      "due_at": null,
      "basis": "incident.resolved_at + 5 business days (computed on resolution)",
      "status": "not_started",
      "overdue_by_seconds": 0,
      "recommended_action": "create_post_incident_review"
    }
  ],
  "limit": 25,
  "offset": 0,
  "more": true
}
```

### 7.11 `check_compliance` — audit gate
```json
{
  "checked_at": "2026-03-02T14:00:00Z",
  "findings": [
    {
      "finding_id": "F-0001",
      "category": "acknowledgement_overdue",
      "severity": "critical",
      "related_type": "incident",
      "related_id": "Q02JTS7",
      "incident_number": 4471,
      "due_at": "2026-03-02T13:35:15Z",
      "overdue_by_seconds": 2685,
      "description": "Incident Q02JTS7 (priority P1 - Critical, service PIJ90N7) was triggered at 2026-03-02T13:35:00Z and has not been acknowledged within the 15-second P1 acknowledgement target; it is now at escalation level 2.",
      "recommended_action": "acknowledge_incident"
    },
    {
      "finding_id": "F-0002",
      "category": "action_planned_not_executed",
      "severity": "high",
      "related_type": "response_action",
      "related_id": "RA-2026-0089",
      "incident_number": 4471,
      "due_at": "2026-03-02T13:50:00Z",
      "overdue_by_seconds": 600,
      "description": "Preservation action RA-2026-0089 (preserve_forensic_image on FIN-DB-02) has been in status 'planned' for more than 15 minutes on an active P1 incident.",
      "recommended_action": "record_response_action"
    },
    {
      "finding_id": "F-0003",
      "category": "assessment_not_run",
      "severity": "high",
      "related_type": "incident",
      "related_id": "Q02JTR2",
      "incident_number": 4470,
      "due_at": "2026-03-03T09:12:44Z",
      "overdue_by_seconds": 0,
      "description": "Security incident Q02JTR2 (credential_stuffing) has no breach assessment. The desk's internal target is 24 hours from declaration (GDPR Art. 33(1) 'without undue delay').",
      "recommended_action": "run_breach_assessment"
    },
    {
      "finding_id": "F-0004",
      "category": "component_status_stale",
      "severity": "medium",
      "related_type": "business_service",
      "related_id": "BS-ERP-01",
      "due_at": "2026-03-02T14:50:00Z",
      "overdue_by_seconds": 0,
      "description": "Business service BS-ERP-01 is 'major_outage' because of open incident Q02JTS7 but has had no customer-facing update in the last 60 minutes.",
      "recommended_action": "create_incident_update"
    }
  ],
  "summary": {
    "total": 4,
    "critical": 1,
    "high": 2,
    "medium": 1,
    "compliant": false
  }
}
```

### 7.12 Error envelope (PagerDuty convention)
```json
{
  "error": {
    "message": "Invalid Input Provided",
    "code": 2001,
    "errors": [
      "Incident Q02JTS7 cannot be acknowledged: its status is 'resolved'. The incident lifecycle is terminal once resolved."
    ]
  }
}
```
```json
{
  "error": {
    "message": "Invalid Input Provided",
    "code": 2001,
    "errors": [
      "resolve_incident requires resolution_code to be one of: false_positive, benign_activity, duplicate, operational_fix_applied, workaround_applied, change_related, misconfiguration_remediated, malware_eradicated, contained_no_data_loss, confirmed_breach_remediated, vendor_patch_pending, legal_hold_open, inconclusive_no_further_action."
    ]
  }
}
```
```json
{
  "error": {
    "message": "Not Found",
    "code": 2100,
    "errors": [
      "No obligation with id OB-99 exists on breach assessment BA-2026-0007."
    ]
  }
}
```
Numeric error codes follow PagerDuty's `error.code` convention (four-digit client/server codes carried inside `error`, with a human-readable `error.message` and a machine-consumable `error.errors` string array); the specific code-to-condition mapping is environment-defined and must be documented in `get_reference_data` output for callers.

---

### Sources relied on
PagerDuty REST API v2 reference (Incidents, Incidents/Log Entries, Incidents/Notes, Alerts, Services, Escalation Policies, Schedules, On-Calls, Users, Teams, Business Services, Priorities, Error Responses) · Atlassian Statuspage API v1 reference (Components, Incidents, Incident Updates) · NIST SP 800-61r2 *Computer Security Incident Handling Guide* (and the SP 800-61r3 revision) · GDPR Articles 4(21), 33(1) and 34(1) · HIPAA Breach Notification Rule, 45 CFR Part 164 Subpart D (§§164.402, 164.404(b), 164.406, 164.408(b)–(c)) · SEC Release Nos. 33-11216 / 34-97989 (26 July 2023), Form 8-K Item 1.05 · Cyber Incident Reporting for Critical Infrastructure Act, 6 U.S.C. §681b · NIS2 Directive (EU) 2022/2555 Article 23 · PCI DSS v4.0.1 Requirement 12.10 · Cal. Civ. Code §1798.82(a) and §1798.82(f) · N.Y. Gen. Bus. Law §899-aa(2)/§899-aa(8)(a) · M.G.L. c. 93H §3(b) · 815 ILCS 530/10(a) · Tex. Bus. & Com. Code §521.053(b) · Fla. Stat. §501.171(3)–(4) · Colo. Rev. Stat. §6-1-716(2)(g) · RCW 19.255.010(6).