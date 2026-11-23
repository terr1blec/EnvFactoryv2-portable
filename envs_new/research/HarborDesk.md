## 1. Direction

**HarborDesk** — the Tier-2 support duty manager's console for HarborCloud's 2026 Q3 cycle. It fills the missing customer-facing operator in the HarborCloud ecosystem: the only member that owns accounts, verified contacts, cases, case messages, case severity and resolution, and the only member that turns a resolved case into an SLA credit claim and that tells the customer anything about a credit.

## 2. Overview

The signed-in operator is HarborCloud's support duty manager in Portland, Maine (America/New_York calendar; UTC-offset ISO 8601 instants). Two connected workflows are in scope:

1. **Case → engineering triage → incident.** A case on a shared component is escalated to Shipyard (`export_escalation`), findings come back (`import_engineering_finding`), and a multi-account symptom is referred to Watchtower (`export_incident_referral`), whose incident state returns as `import_incident_status`. HarborDesk quotes workarounds/impact to the customer but owns neither defects nor incident state.
2. **Resolved case → commitment review → credit memo.** A resolved case is submitted to Covenant (`export_commitment_review`); Covenant's decision returns (`import_credit_decision`) and Ledgerline's memo returns (`import_credit_memo`). HarborDesk may state a credit is applied only after an `APPLIED` memo is received.

Out of scope: defect records and fix scheduling (Shipyard), incident IDs/status (Watchtower), plan and SLA definitions and credit calculation (Covenant), ledger application and memo issuance (Ledgerline), payment/invoicing.

**Source basis.** Field-level grounding comes from two public support products: **Zendesk Support Ticketing API** (ticket, comment, user-identity objects) and **Jira Service Management Cloud REST API v1 (`/rest/servicedeskapi/request`)**, both consulted for account-vs-case separation, severity/priority vocabularies, message visibility, verified identity, and the case-to-parent-issue link. HarborCloud's SEV scale, plan IDs, credit amounts and all wire envelopes are **ecosystem adaptations**, not Zendesk or Atlassian contracts; no vendor API is claimed for the peer handoffs.

## 3. Entities

Types/units below are contractual where they appear in the shared handoff payloads; local status catalogs and ID allocation for cases, contacts and drafts are left to Draft.

**Account** (HarborDesk-owned customer account). `account_id` (`ACCT-1001`…`ACCT-1005`, authoritative), `account_name` (snapshot display label only), assigned `plan_id` (one of three plan IDs), account status/verification-free. Source analogue: the Zendesk *organization* is a separate record from a ticket, and a ticket may only cite an organization the requester is a member of — in HarborCloud the peer wires carry `account_id` plus a display `account_name` snapshot, and `account_id` is what peer members match on. Accounts are records the operator acts on; no customer logs in.

**Contact** (HarborDesk-owned verified contact at an account). Contact identity is separate from case state, mirroring Zendesk users/identities: a contact carries `contact_id`, `account_id`, `name`, `email`, `verification_method` ∈ {`none`, `low`, `sso`, `embed`, `full`}, `verified_at`. Documented Zendesk constraint worth preserving: an agent may set verification to `none` or `low` (agent-attested) and may not assert `sso`/`embed`/`full`; attempts to set those directly are rejected with 400 ([Zendesk user identities](https://developer.zendesk.com/api-reference/ticketing/users/user_identities/)). A case references exactly one requesting contact.

**Case** (HarborDesk-owned support case). `case_id` (`CASE-2026-####`), `account_id`, `account_name` snapshot, `plan_id` (the account's assigned plan at the time of the case/review), `severity` (SEV-1…SEV-4), `component` (one of five codes), `subject`, `requester_contact_id`, `opened_at`, `resolved_at` (null until the operator resolves), `resolution_notes`, `incident_id` (null unless populated from a received incident status linked by `referral_id`), `status`, `messages`. Source analogue: the Zendesk ticket object supplies `id`, `subject`, `status` ∈ new/open/pending/hold/solved/closed, `priority` ∈ urgent/high/normal/low, `type` ∈ problem/incident/question/task, `requester_id`, `submitter_id`, `organization_id`, `created_at`/`updated_at` read-only, `due_at`, `external_id` ([Zendesk tickets](https://developer.zendesk.com/api-reference/ticketing/tickets/tickets/)). HarborCloud's SEV scale **replaces** Zendesk priority; do not map SEV-2 to "high" and back. Zendesk's problem/incident pattern (an incident-type case carries `problem_id`, a parent problem reports `has_incidents`, read-only) supports HarborDesk holding a one-way link to an upstream record owned elsewhere; the incident ID itself always comes from Watchtower.

**CaseMessage** (HarborDesk-owned case message). `message_id`, `case_id`, `author` (operator or contact), `body`, `visibility` (`public` customer-visible vs `internal` note), `created_at`. Source analogue: Zendesk comment `public` boolean — "true if a public comment; false if an internal note" ([Zendesk ticket comments](https://developer.zendesk.com/api-reference/ticketing/tickets/ticket_comments/)).

**Escalation** (exported to Shipyard; exact payload in the shared contract, not repeated). Business key `escalation_id`; versioned via `escalation_version`/`supersedes_version`; `status` OPEN|WITHDRAWN; snapshot of `case_id`, `account_id`, `account_name`, `severity`, `component`, `summary`, plus `observed_at` (original symptom instant) and `created_at` (send instant). HarborDesk owns the produced record and keeps every version; Shipyard holds received copies.

**IncidentReferral** (exported to Watchtower). `referral_id`, `referral_version`, `supersedes_version`, `status` (OPEN in the only specified example), `referred_at`, `severity`, `component`, `summary`, `first_seen_at`, `affected_account_ids` (unordered set), `case_ids` (unordered set). A referral is a request to consider an incident; it does not create one and carries no incident ID.

**EngineeringFinding** (received from Shipyard, held verbatim). `finding_id`, `finding_version`, `supersedes_version`, `status` ∈ TRIAGED | WORKAROUND_AVAILABLE | FIX_SCHEDULED | RESOLVED | NOT_A_DEFECT | WITHDRAWN, `escalation_id`, `escalation_version` (exact cited version), `case_id`, `defect_ref` (null when TRIAGED or NOT_A_DEFECT; may remain on WITHDRAWN), `finding_summary`, `workaround` (null when none), `fix_version` and `target_release_date` (both null until FIX_SCHEDULED or RESOLVED; date is a calendar date in America/New_York), `updated_at`.

**IncidentStatus** (received from Watchtower, held verbatim). `incident_id`, `status_version`, `supersedes_version`, `status` ∈ INVESTIGATING | IDENTIFIED | MONITORING | RESOLVED, `severity`, `affected_components` (unordered set), `impact_summary`, `started_at`, `resolved_at` (null until RESOLVED; null again only if a later version reopens), `referral_id`, `updated_at`.

**CommitmentReviewRequest** (exported to Covenant). `review_request_id`, `request_version`, `supersedes_version`, `request_status` SUBMITTED|WITHDRAWN, `case_id`, `account_id`, `plan_id`, `severity`, `component`, `opened_at`, `resolved_at`, `incident_id` (null when the case is not linked to an incident), `customer_impact`, `requested_at`. A claim for review, not an approval.

**CreditDecision** (received from Covenant, held verbatim). `decision_id`, `decision_version`, `supersedes_version`, `review_request_id`, `review_request_version` (exact cited version), `case_id`, `account_id`, `outcome` APPROVED|PARTIAL|DENIED, `credit_amount` (decimal USD, 2 dp; 0.00 when DENIED, full calculated credit when APPROVED, positive reduced amount when PARTIAL), `currency` (`USD`), `sla_target_minutes` (integer), `actual_minutes` (integer), `reason_code` ∈ SLA_RESPONSE_BREACH | SLA_AVAILABILITY_BREACH | GOODWILL | NO_BREACH | OUT_OF_SCOPE, `decided_at`.

**CreditMemo** (received from Ledgerline, held verbatim). `memo_id`, `memo_version`, `supersedes_version`, `decision_id`, `decision_version`, `case_id`, `account_id`, `amount`, `currency`, `status` APPLIED|VOIDED, `effective_at`. Only an APPLIED memo is financial completion.

## 4. Tools

**Handoff tools (names fixed by the contract):** `export_escalation` → Shipyard, `export_incident_referral` → Watchtower, `export_commitment_review` → Covenant; `import_engineering_finding`, `import_incident_status`, `import_credit_decision`, `import_credit_memo`. Produce operations send a complete snapshot of one version; import operations persist every received wire value under `(business_id, version)` and refuse an exact duplicate with a native error and no write. Import legality: the cited predecessor must exist, `supersedes_version` must name the immediately prior version, version numbers must be contiguous, and the record must be a legal status for that object.

**Case work (capability, names to Draft).** Open a customer case against an existing account and requesting contact with subject, description, severity, component, `opened_at`; append a `public` or `internal` case message; change severity/component/subject on a case that has not yet been snapshot into a sent record; resolve a case with `resolution_notes`, setting `resolved_at`; record the case→incident link, accepted only from a received `IncidentStatus` whose `referral_id` matches a referral HarborDesk sent. Account/contact work: assign or change an account's `plan_id`; add a contact and set `verification_method` to `none` or `low` only.

**Escalation work.** Draft, edit and discard an unsent escalation (no wire record exists for a discarded draft); export a new `escalation_id` v1 for an open case; correct a sent escalation by a new version **while its status is OPEN**; withdraw by a new version with `status=WITHDRAWN` and, where case or account was wrong, create a new `escalation_id`.

**Referral work.** Draft, edit, discard; export a new `referral_id` v1 naming the affected accounts and cases; correct by a new version (e.g. adding a case) with the same ID.

**Review work.** Draft, edit, discard; export a review request for a resolved case; withdraw a submitted request by a new version with `request_status=WITHDRAWN`; re-submit a corrected request as a new version of the same `review_request_id`. A preflight/read-only evaluation of the would-be request (eligibility, missing fields, duplicate current request) is useful but is a simulator-local aid, not a Covenant decision.

**Readback (required for audit).** Accounts with assigned plan; contacts; cases with messages; own escalation versions (including WITHDRAWN and superseded); referral versions; received findings, incident statuses, decisions and memos each with every wire field, filterable by business ID, version, case, account, status, and "current version only" (highest version held). Readback must return wire values unchanged (a `date-time` field may be echoed in an equivalent UTC offset).

## 5. State & Rules

**Authority boundaries.** A support escalation requests triage and is not a defect finding; a referral does not create an incident; a review request is a claim for review, not an approval; a credit decision authorizes Ledgerline but is not completion. HarborDesk must not write defect_ref, incident status, SLA target math or memo state, and must not assert to a customer that a credit is applied until it receives an APPLIED memo. One member's local change does not update a peer until the declared export/import occurs.

**Version/currentness (shared policy).** `*_version` starts at 1; highest version held is current; `supersedes_version` is null on v1 and otherwise names the immediately prior version; a correction keeps the same business ID and leaves prior versions readable; an identical re-import is refused without writing. Changing `case_id`, `account_id` or `component` on a sent record is **not** a correction — withdraw the old record via its status and create a new business ID. Corrections to summary, workaround, impact, plan or amount preserve the original event time; a wrong event time is correctable only by a new version that explains the change.

**Case lifecycle.** Open case → worked (public replies/internal notes) → resolved (`resolved_at` set; `resolved_at` must be ≥ `opened_at` and ≤ `current_time`) → optionally closed. Resolution is the HarborDesk act that makes a commitment review possible; incident resolution does **not** resolve a case, and a resolved case is not evidence of a breach. A case cannot be escalated after resolution (simulator choice consistent with a triage request) and a resolved case cannot take a new escalation version beyond its OPEN window.

**Escalation rules.** Preconditions: case exists, is open, `observed_at` ≤ `created_at` ≤ `current_time`, `observed_at` not after the case's evidence allows, severity and component are from the closed vocabularies, `account_id`/`account_name` match the case's account. `escalation_version` is cited by findings, so a later escalation version never retroactively changes an existing finding. Withdrawal is final for that ID. Shipyard's obligation to withdraw an open finding when the escalation is withdrawn is a peer rule, not something HarborDesk performs.

**Finding rules.** HarborDesk's current finding version is the highest version **it has received**, which may lag Shipyard's latest (a later version exported only to Watchtower is not visible to HarborDesk). Nulls are meaningful and must be preserved: `defect_ref` null on TRIAGED/NOT_A_DEFECT, `workaround` null when none, `fix_version`/`target_release_date` null until FIX_SCHEDULED/RESOLVED, `target_release_date` a calendar date in America/New_York. A NOT_A_DEFECT finding must not be presented as a defect; a workaround must not be described as a fix or as having a ship date unless `fix_version`/`target_release_date` are populated.

**Incident rules.** Only Watchtower assigns `incident_id` and changes incident status. Case `incident_id` is populated only from a received `IncidentStatus` whose `referral_id` matches a referral HarborDesk sent; otherwise it stays null. `resolved_at` is null until RESOLVED and becomes null again only through a later reopening version; HarborDesk keeps the reopened version alongside the resolved one. Customer messaging may restate `impact_summary`/`status` for the current version only.

**Commitment-review rules.** Preconditions: case resolved with a real `resolved_at`; account has an assigned `plan_id`; severity and component set; `customer_impact` supplied; `requested_at` ≥ `resolved_at`; `incident_id` null or one HarborDesk has received. One current SUBMITTED request per case (simulator choice); corrections use a new version of the same `review_request_id`; a WITHDRAWN request stops a not-yet-decided review but does not erase an existing decision. `opened_at`/`resolved_at` in the request are the case's authoritative instants; correcting them requires the explaining-version rule.

**Decision and memo rules.** Imports must reference a `review_request_id`/`review_request_version` (and, for memos, a `decision_id`/`decision_version`) HarborDesk already holds, otherwise refuse. Amount consistency is enforced on read: DENIED ⇒ 0.00; APPROVED ⇒ full; PARTIAL ⇒ positive reduced amount; two-decimal USD. `sla_target_minutes`/`actual_minutes` are Covenant's evidence and are echoed, never recomputed from a plan table by HarborDesk. `review_request_version` is pinned: a later request version does not change a decision. Ledgerline acts only on the highest decision version and voids an existing memo by a new memo version when the current outcome becomes DENIED; HarborDesk reads `VOIDED` memos as withdrawn credit, and must correct any earlier customer statement accordingly.

**Time, currency, identity.** Default `current_time` is exactly `2026-09-14T13:00:00+00:00`; `America/New_York` governs calendar dates, plan periods, target release dates and monthly credit periods. Timestamps are timezone-aware instants; UTC-offset normalization on readback is allowed only when the instant is preserved. Credit amounts are decimal USD quantized to two places. `account_name` is a label; `account_id` is authoritative, and an account rename never rewrites a sent wire.

**Opening state.** Three open cases (CASE-2026-0412 ACCT-1004 PLAN-BUSINESS SEV-2 opened 12:20Z; CASE-2026-0408 ACCT-1002 PLAN-BUSINESS SEV-3 opened 12:35Z; CASE-2026-0417 ACCT-1005 PLAN-MISSION SEV-2 opened 12:50Z), all on `object-storage`. HarborDesk holds its own sent `ESC-2026-0007` v1 with exactly the shared values and no finding for it. HarborDesk holds **no** referral, incident status, review request, decision or memo — the shared example chain (`ESC-2026-0011`, `FIND-2026-0031`, `REF-2026-0014`, `INC-2026-0029`, `SLA-2026-0088`, `CRD-2026-0056`, `MEMO-2026-0311`) is future and must be created through the normal tools in that order.

## 6. Reference Data

**Accounts (5 rows, fixed IDs and names).** 1001 Casco Bay Health; 1002 Kestrel Freight; 1003 North Atlantic Title; 1004 Pine State Utilities; 1005 Breakwater Analytics. Plan assignments fixed by the opening cases: 1004 and 1002 = PLAN-BUSINESS, 1005 = PLAN-MISSION. **Not fixed by the brief:** the plan assigned to ACCT-1001 and ACCT-1003 — Draft chooses and must not contradict the case-borne assignments above.

**Support plans (3 IDs).** PLAN-CORE, PLAN-BUSINESS, PLAN-MISSION. HarborDesk stores only the assigned `plan_id`; Covenant owns the plan attributes (coverage window, SEV-2 response target 480/240/60 minutes, monthly availability 99.9/99.95/99.99%) and the SLA reference rows. HarborDesk must never derive a breach, a target or a credit from these numbers — the decision wire's `sla_target_minutes`/`actual_minutes` are authoritative read-only copies of Covenant's determination.

**Severity scale (closed, 4):** SEV-1 platform-wide outage or critical business impact; SEV-2 major function impaired; SEV-3 degraded or limited impact; SEV-4 question or cosmetic issue.

**Component codes (closed, 5):** `object-storage`, `compute`, `api-gateway`, `identity`, `reporting`.

**Reason codes (closed, 5, received only):** SLA_RESPONSE_BREACH, SLA_AVAILABILITY_BREACH, GOODWILL, NO_BREACH, OUT_OF_SCOPE.

**Status vocabularies** are declared per record in §3; they are closed and HarborDesk must reject an export or import value outside them. No network/partner table, tax table or price list is needed because HarborDesk computes no money — the credit arrives as a decided amount.

## 7. Response Examples

**Verified source shapes (field grounding only — not HarborCloud's wire format).** Keep these out of the peer envelopes; Draft owns local record/list/error JSON.

Zendesk ticket (subset; `created_at`/`updated_at`/`id`/`url` read-only, `via` read-only):

```json
{"ticket": {"id": 35436, "subject": "Help, my printer is on fire!",
  "status": "open", "priority": "high", "type": "incident",
  "requester_id": 20978392, "submitter_id": 76872, "organization_id": 509974,
  "problem_id": 9873764, "has_incidents": false, "due_at": null,
  "created_at": "2009-07-20T22:55:29Z", "updated_at": "2011-05-05T10:38:52Z",
  "via": {"channel": "web"}}}
```
Allowed values: `status` new/open/pending/hold/solved/closed; `priority` urgent/high/normal/low; `type` problem/incident/question/task; `problem_id` "for tickets of type incident"; `has_incidents` true only for a problem with linked incidents; `organization_id` only an organization associated with the requester ([Zendesk tickets](https://developer.zendesk.com/api-reference/ticketing/tickets/tickets/)).

Zendesk comment (subset): `author_id`, `body`, `public` (true = public comment, false = internal note), `created_at`, `id`, `type` (`Comment`|`VoiceComment`), `via` ([comments](https://developer.zendesk.com/api-reference/ticketing/tickets/ticket_comments/)).

Zendesk identity (subset): `user_id`, `type` ("email", "phone_number", …), `value`, `primary`, `verification_method` none/low/sso/embed/full, `verified` (deprecated bool), `verified_at`; direct attempts to set `sso`/`embed`/`full` are rejected 400 ([identities](https://developer.zendesk.com/api-reference/ticketing/users/user_identities/)).

Jira Service Management Cloud request (subset; `/rest/servicedeskapi/request/{issueIdOrKey}`): `issueId`, `issueKey`, `summary`, `requestTypeId`, `serviceDeskId`, `createdDate` (`iso8601` + `friendly` + `epochMillis`), `reporter` object, `requestFieldValues[]` (`fieldId`, `label`, `value`), `currentStatus` (`status`, `statusCategory`, `statusDate`), `_links`; paged list responses carry `size`, `start`, `limit`, `isLastPage`, `_links.next/prev` ([JSM request](https://developer.atlassian.com/cloud/jira/service-desk/rest/api-group-request/)). JSM also exposes per-request SLA metrics (`/request/{issueOrKey}/sla`) — noted only as evidence that SLA clocks belong to a service-commitment model; in HarborCloud that model is Covenant's and is **not** reproduced in HarborDesk.

**Handoff wires.** Refer to the shared contracts verbatim; the only wire record present at opening is `ESC-2026-0007` v1 in HarborDesk (produced) and Shipyard (received, unprocessed), with `observed_at=2026-09-14T12:18:00Z`, `created_at=2026-09-14T12:55:00Z`, `supersedes_version=null`. All other shared examples are future: at `2026-09-14T13:00:00Z` HarborDesk holds no `FIND-2026-0031`, `REF-2026-0014`, `INC-2026-0029`, `SLA-2026-0088`, `CRD-2026-0056` or `MEMO-2026-0311` version, and must not be able to read them back before the corresponding import occurs. Because no peer response envelope has a verified public specification (all seven handoffs are ecosystem-local contracts), local list/pagination/error JSON is left to Draft; the consequential field contracts are fixed in §3 and the rules in §5.