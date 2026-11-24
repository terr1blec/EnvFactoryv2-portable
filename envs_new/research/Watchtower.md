1. **Direction**
Watchtower — the major-incident commander console inside the HarborCloud support ecosystem. It fills the missing incident-authority layer between Shipyard's engineering evidence and HarborDesk's customer-facing case work: referrals and findings come in, the commander opens and versions incidents, and every version is exported to HarborDesk.

2. **Overview**
The signed-in operator is HarborCloud's incident commander in Portland, Maine, during the 2026 Q3 support cycle (opening instant 2026-09-14T13:00:00Z). Two connected workflows run through the console: (a) **referral → incident**: HarborDesk sends a complete incident-referral snapshot naming affected accounts, case IDs, severity, component and first-seen time; the commander decides whether a major incident exists and, if so, assigns `incident_id`, records impact and issues versioned status snapshots; (b) **finding-informed status**: Shipyard's engineering finding versions (defect ref, workaround, fix version, target release date) are imported as evidence and linked to the incident so status changes (IDENTIFIED → MONITORING, or RESOLVED) are justified by current engineering evidence. Watchtower does not own cases, defects, plan/SLA references or credits.

Model grounding: the incident record, status vocabulary and impact fields are modelled on Atlassian Statuspage's incident API — statuses *Investigating, Identified, Monitoring, Resolved* (plus *Postmortem*, out of scope here) and impact *none/minor/major/critical* — and on Statuspage's authenticated incident create/update endpoints (`POST`/`PATCH /v1/pages/{page_id}/incidents`). Verified source facts are labelled below; the HarborCloud version chain (`status_version`, `supersedes_version`, complete-snapshot export to HarborDesk) is a **simulator adaptation** required by the shared ecosystem contract, not a Statuspage behavior. PagerDuty's incident API was reviewed as a comparison and **not** adopted: its status vocabulary (*triggered / acknowledged / resolved*) and assignee/escalation model do not match the shared closed status set.

Scope exclusions: no scheduled maintenance, postmortem bodies, subscriber notifications, status-page publishing, component-status rollups, case ownership, defect ownership, plan/SLA application or credit decisions.

3. **Entities**

- **Incident** (owned by Watchtower; the authoritative major-incident record).
  Fields fixed by the shared contract: `incident_id` (assigned by Watchtower; stable business ID, format `INC-YYYY-NNNN` as in the shared example `INC-2026-0029`), `status_version` (integer, starts at 1, highest is current), `supersedes_version` (null on version 1, otherwise immediately prior version), `status` ∈ {INVESTIGATING, IDENTIFIED, MONITORING, RESOLVED}, `severity` ∈ shared scale {SEV-1, SEV-2, SEV-3, SEV-4}, `affected_components` (unordered set of shared component codes), `impact_summary` (free text), `started_at` (instant; first observed impact), `resolved_at` (instant or null; null until status RESOLVED and null again only on a reopening version), `referral_id` (the referral this incident was opened from, nullable only if the incident was opened from commander-observed conditions with no referral — see rules), `updated_at` (instant of the version's event). Each version is a **complete snapshot**; prior versions remain readable for audit.
  Source analogue: Statuspage incident objects carry `id`, `name`, `status`, `impact`, `created_at`, `updated_at`, `monitoring_at`, `resolved_at`, `shortlink` and an `incident_updates[]` array whose entries each carry their own `status`, `body`, `created_at`, `display_at`, `updated_at` ([Statuspage public API v2 reference, e.g. https://status.speakbenefits.com/api](https://status.speakbenefits.com/api)). Watchtower's version chain is the ecosystem's replacement for Statuspage's update array — it preserves snapshots rather than append-only free-text updates.

- **Received incident referral** (produced by HarborDesk, stored verbatim by Watchtower as an immutable received record). Required wire fields: `referral_id`, `referral_version`, `supersedes_version`, `status` ∈ {OPEN, WITHDRAWN}, `referred_at`, `severity`, `component`, `summary`, `first_seen_at`, `affected_account_ids` (set), `case_ids` (set). A referral is a *request to consider a major incident*, never an incident. Later versions replace the current pointer; all versions stay readable.

- **Received engineering finding** (produced by Shipyard, stored verbatim). Required wire fields: `finding_id`, `finding_version`, `supersedes_version`, `status` ∈ {TRIAGED, WORKAROUND_AVAILABLE, FIX_SCHEDULED, RESOLVED, NOT_A_DEFECT, WITHDRAWN}, `escalation_id`, `escalation_version` (the exact escalation version triaged), `case_id`, `defect_ref` (null when no defect identified), `finding_summary`, `workaround` (null when none), `fix_version` (null until FIX_SCHEDULED/RESOLVED), `target_release_date` (calendar date in America/New_York, null until FIX_SCHEDULED/RESOLVED), `updated_at`. Findings are evidence; they never set incident status.
  Source analogue for the nullability shape: Statuspage component/incident objects routinely carry explicit `null` for not-yet-applicable timestamps (`monitoring_at`, `resolved_at`) rather than omitting them (same reference).

- **Incident-to-evidence links** (Watchtower-local association records, not part of any wire): which referral version opened the incident, and which finding versions were used as evidence for each incident version. Links cite exact peer versions so a later peer version does not retroactively alter a recorded decision (shared contract). Local link rows and local row IDs are Watchtower-private.

- **Incident idempotency/intake records**: local row per received `(referral_id, referral_version)` and `(finding_id, finding_version)`, supporting duplicate detection and exact readback.

4. **Tools** (capabilities and preconditions; names/signatures/envelopes left to Draft)

- **Import incident referral** — accepts a complete referral snapshot in the fixed wire shape. First receipt creates the received record; a later version of the same `referral_id` becomes current while the earlier stays readable. Refuses: exact duplicate `(referral_id, referral_version)` (native duplicate error, no write); a version number lower than current; a reused version number with different content; `supersedes_version` that does not name the current version for versions ≥ 2. A received WITHDRAWN referral blocks any new incident from it.

- **Import engineering finding** — same intake semantics for `finding_id`/`finding_version`, including duplicate/ordering refusals. Import alone never opens, changes or resolves an incident; a withdrawn finding remains readable for audit.

- **Open incident** — preconditions: a current referral with `status=OPEN` (cited by `referral_id` + `referral_version`), no incident already opened from that referral version, `started_at` (default = referral `first_seen_at`; may be corrected with evidence), `severity` (default = referral severity; commander may reclassify with a recorded rationale), `affected_components` (subset of the five shared component codes; default = the referral `component`), `impact_summary`. Effects: assigns `incident_id`, creates `status_version=1`, `supersedes_version=null`, `status=INVESTIGATING`, `resolved_at=null`, records the opening event time in `updated_at`. The new version is **unsent** until exported.

- **Version incident status** — preconditions: incident exists; caller states the version it is revising (stale expectation is refused, not merged); `status` in the closed set; `severity` and `affected_components` valid codes; `impact_summary` non-empty; an `explanation` text. Effects: creates `status_version = current+1` with `supersedes_version = current`, preserving the prior version; sets `resolved_at` to the version's event time when status becomes RESOLVED; sets `resolved_at = null` on a reopening version; carries forward unchanged fields. Refuses: unknown incident; stale expected version; empty/no-op versions that change nothing; a RESOLVED→(open status) version without a recurrence explanation; a new version dated before the current version's event time or after the console's current time.

- **Export incident status** — emits the complete current incident snapshot to HarborDesk in the shared wire keys only (`incident_id`, `status_version`, `supersedes_version`, `status`, `severity`, `affected_components`, `impact_summary`, `started_at`, `resolved_at`, `referral_id`, `updated_at`; routing/audit metadata stays local). Only a version that exists locally can be exported; content is immutable once a version is created, so re-exporting the same version is a retransmission of identical content, not a new version. Refuses export of a nonexistent or partially formed version.

- **Readback** — list received referrals (filter by status/`referral_id`, read any version), list received findings (filter by `finding_id`/`status`/`case_id`), get an incident with full version history (read any `status_version`), list incidents filtered by status/severity/component, and read the component/severity/account reference rows. Readbacks must return every stored wire value unchanged (offset spelling may normalize while preserving the instant) — required because HarborDesk reconciles against its own copies of business IDs, versions and status values.

5. **State & Rules**

- **Authority chain.** A referral is a request, a finding is evidence, an incident is Watchtower's authoritative record. Watchtower assigns `incident_id`, owns incident status, and is the only member that can change it. HarborDesk cannot create or alter an incident by sending a referral; Shipyard cannot resolve an incident by sending a finding (shared contract).
- **Opening.** One incident may be opened per referral version; the incident's `referral_id` records the source. If an incident is later discovered to have been opened from the wrong referral (wrong customer, wrong event, duplicate of an existing incident), the incident's status set has no WITHDRAWN value, so the recovery path is: issue a new version setting `status=RESOLVED` with an `impact_summary`/explanation that the incident was opened in error or is a duplicate, then open a fresh incident from the correct referral with a new `incident_id`. This is a **local recovery rule** derived from the contract's closed status list. A referral `WITHDRAWN` before opening simply leaves no incident; withdrawal after opening does not delete the incident.
- **Status progression.** Forward lifecycle INVESTIGATING → IDENTIFIED → MONITORING → RESOLVED mirrors Statuspage's documented incident progression ([Statuspage public API v2 incident reference](https://status.speakbenefits.com/api)). Forward skips are allowed (a referral may arrive already diagnosed) but each transition requires an explanation. Statuspage allows any of its four statuses to be set on a later update via `PATCH /v1/pages/{page_id}/incidents/{id}` with `incident[status]` ([Port Statuspage guide, "Update incident status"](https://docs.port.io/guides/all/visualize-and-manage-statuspage-incidents/); Statuspage developer reference `postPagesPageIdIncidents` mirrored in [Checkly's Statuspage integration doc](https://www.checklyhq.com/docs/integrations/statuspage/)); the stricter ordering-with-explanation rule is a HarborCloud policy choice.
- **Reopen.** A RESOLVED incident may be reopened only by a new `status_version` that sets `status` to an open status, sets `resolved_at` back to null, and explains the recurrence (shared contract). Statuspage's operational analogue is that an incident's status can be moved back to `investigating` by a subsequent incident update — Atlassian support describes exactly this to re-date/backfill an incident ([Atlassian Community, Statuspage "backfill" answer using Update an Incident](https://community.atlassian.com/t5/Statuspage-questions/How-do-I-visually-get-a-red-bar-if-an-incident-happened-in-the/qaq-p/2221050)). The version-chain mechanics are simulator-local.
- **Corrections and event time.** Correcting `impact_summary`, `severity` or `affected_components` is a new `status_version` from the same `incident_id` and preserves `started_at`. Correcting a wrong `started_at` is allowed only via a new version whose explanation states the change; the wrong value stays readable in the prior version. A version's `updated_at` must not be earlier than its predecessor's `updated_at`, must not be in the future relative to the console's current time, and must not precede `started_at`; `resolved_at`, when set, lies between `started_at` and the version's `updated_at`. All instants are timezone-aware ISO 8601; calendar-date fields (only `target_release_date` on findings, America/New_York) stay calendar dates.
- **Evidence scoping.** An incident version may cite specific finding versions; a later finding version does not retroactively justify or invalidate the earlier incident version. A finding that becomes WITHDRAWN is visible but cannot be cited as support for a new version. A finding with `status=RESOLVED`, a `fix_version`, and a `target_release_date` in the past is legitimate support for MONITORING or RESOLVED, but the commander — not the finding status — decides the incident status.
- **Severity and impact.** The incident `severity` uses the shared SEV-1…SEV-4 scale and may differ from the referral's severity when impact broadens or narrows; the divergence needs a reason in the version explanation. `affected_components` is a set of the five shared codes; changing it is a correction to the incident, not a new incident, because an incident can legitimately span several components (contrast: a referral naming the wrong component must be withdrawn and re-sent by HarborDesk under a new `referral_id`).
- **Intake integrity.** Peers' complete snapshots are stored verbatim; Watchtower's own version chain never rewrites a received record. Duplicate imports are refused; out-of-order or supersedes-mismatched versions are refused rather than silently accepted (simulator-local integrity policy derived from the contract's currentness rule).
- **Opening state.** At 2026-09-14T13:00:00Z Watchtower holds **reference data only**: no referral, finding, incident or exported status exists. `REF-2026-0014`, `INC-2026-0029` and `FIND-2026-0031` appear only in the shared illustrative wires and must not be pre-seeded; they can become real later only through the declared import/open/export workflows at plausible later times. Nothing in Watchtower may claim a customer-facing status before the corresponding incident version is exported.

6. **Reference Data**

| Table | Entries (representative) | Needed by |
|---|---|---|
| Component codes (shared, closed) | `object-storage`, `compute`, `api-gateway`, `identity`, `reporting` | validating `affected_components` on incident versions; matching a referral's single `component`; defaulting the opening set |
| Severity codes (shared, closed) | `SEV-1` platform-wide outage/critical business impact; `SEV-2` major function impaired; `SEV-3` degraded/limited; `SEV-4` question/cosmetic | incident `severity`, referral/finding comparison, list filters |
| Incident status codes (closed) | `INVESTIGATING`, `IDENTIFIED`, `MONITORING`, `RESOLVED` | version transitions, reopen detection, list filters |
| Referral status codes (closed, peer-owned) | `OPEN`, `WITHDRAWN` | opening precondition; withdrawal handling |
| Finding status codes (closed, peer-owned) | `TRIAGED`, `WORKAROUND_AVAILABLE`, `FIX_SCHEDULED`, `RESOLVED`, `NOT_A_DEFECT`, `WITHDRAWN` | evidence eligibility and display |
| Customer account labels (shared IDs; HarborDesk-owned names) | `ACCT-1001` Casco Bay Health; `ACCT-1002` Kestrel Freight; `ACCT-1003` North Atlantic Title; `ACCT-1004` Pine State Utilities; `ACCT-1005` Breakwater Analytics | resolving `affected_account_ids` on imported referrals for operator display only; Watchtower never creates or edits accounts and must not treat its labels as authoritative over HarborDesk |

No plan or SLA rate rows belong here — Covenant owns those. Mutable peer records (referrals, findings) arrive only through the declared import tools; the rows above are static lookup codes plus one read-only shared account label table.

7. **Response Examples**

Verified source shape — Statuspage public status API v2 incident object (read-only, page-scoped; observed on a live page, [https://status.speakbenefits.com/api](https://status.speakbenefits.com/api)):

```json
{
  "created_at": "2014-05-14T14:22:39.441-06:00",
  "id": "cp306tmzcl0y",
  "impact": "critical",
  "incident_updates": [
    {
      "body": "…",
      "created_at": "2014-05-14T14:22:40.301-06:00",
      "display_at": "2014-05-14T14:22:40.301-06:00",
      "id": "jdy3tw5mt5r5",
      "incident_id": "cp306tmzcl0y",
      "status": "identified",
      "updated_at": "2014-05-14T14:22:40.301-06:00"
    }
  ],
  "monitoring_at": null,
  "name": "Unplanned Database Outage",
  "page_id": "dc0t2lxm2p57",
  "resolved_at": null,
  "shortlink": "http://stspg.co:5000/Q0E",
  "status": "identified",
  "updated_at": "2014-05-14T14:35:21.711-06:00"
}
```

Verified source shape — Statuspage management endpoint for creating/updating an incident (`POST`/`PATCH /v1/pages/{page_id}/incidents`), request field set as documented and used in integrations: `incident{name, status, impact_override, body, component_ids[], components{}, deliver_notifications, metadata{}}` ([Statuspage developer reference `postPagesPageIdIncidents`, mirrored by Checkly](https://www.checklyhq.com/docs/integrations/statuspage/); update variant `incident{status, body, metadata}` in the [Port guide](https://docs.port.io/guides/all/visualize-and-manage-statuspage-incidents/)). Status values accepted there: `investigating`, `identified`, `monitoring`, `resolved` (plus scheduled-maintenance values outside this environment's scope); `impact_override`: `none|minor|major|critical|maintenance`.

**Limitation:** no public vendor specification exists for HarborCloud's incident wire. The exported `incident_status` snapshot is the ecosystem contract's own shape; its literal example (`INC-2026-0029`, `status_version=3`, `supersedes_version=2`, `status=IDENTIFIED`, `affected_components=["object-storage"]`, `started_at=2026-09-14T12:18:00Z`, `resolved_at=null`, `referral_id=REF-2026-0014`, `updated_at=2026-09-14T15:45:00Z`) must be treated as illustrative future content and referenced as given rather than copied into opening state. Local record/list/pagination/error JSON for imports and readbacks is left to Draft; the consequential business fields, nullability and status semantics are fixed in sections 3–5. Statuspage's own `Postmortem` status, `shortlink`, subscriber notification and scheduled-maintenance fields are deliberately not carried into the cloud simulator.