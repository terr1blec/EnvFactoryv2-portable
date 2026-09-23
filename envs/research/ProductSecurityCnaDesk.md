# ProductSecurityCnaDesk — Vendor PSIRT/CNA vulnerability disclosure, CVE publication & exploitation-driven remediation desk

**Domain:** code (software-supply-chain security) — the only empty territory among the catalogue's domains, and a deliberate complement to the two IAM-oriented `security` environments (`AccessRequests`, `IdentityGovernanceProvisioningConsole`), which own requests/grants and never vulnerability facts.

## 1. Direction

Build a single software vendor's **Product Security Incident Response Team (PSIRT) desk that is also a CVE Numbering Authority (CNA)**: it owns the inbound vulnerability-report ledger, CVE ID reservation/publication against the CVE Program's CVE Services API and CVE JSON 5.1 record format, the vendor/repository security advisory, and remediation clocks driven by CVSS severity, the publication rules of the CNA Operational Rules v4.2.0, and CISA's Known Exploited Vulnerabilities (KEV) due dates.

**Gap filled:** every existing environment models either an internal approval/permission system or a compliance filing desk; none models the *coordinated vulnerability disclosure* workflow where a private embargo clock and a public identifier (CVE ID ↔ GHSA ↔ OSV) must be kept consistent, and where a bounded 72-hour publication deadline (CNA Rules 4.5.1.4) plus exploitation-driven remediation due dates (KEV) are the state drivers. Source: CNA Operational Rules v4.2.0 §4.2–4.5; CVE Services API (cveawg.mitre.org); CVE JSON 5.1 schema; OSV schema 1.9.0; GitHub REST repository-advisories; CISA KEV catalog.

## 2. Overview

The desk is the system of record for one vendor-CNA (modeled org: `ExampleSoft`, CNA short name `ExampleSoft`, org UUID `b3f2c0a4-6d31-4a92-9f18-2f4c9a6b7d10`) over a simulated current date. Core resources and how they relate:

- **`vulnerability_report`** — an inbound researcher/partner/internal report. It is the only way vulnerability work enters the desk; it carries the intake clock (acknowledgement, assessment) and the coordinated-disclosure window.
- **`cve_id_reservation`** — a reserved identifier owned by the CNA (`CVE-YYYY-NNNN+`), drawn from the CNA's annual quota; exactly one reservation may be linked to a report, and only if triage determined a vulnerability *and* the product is in the CNA's published Scope Definition.
- **`cve_record`** — the CVE JSON 5.1 record (`cveMetadata` + `containers.cna`) that turns a reservation into a public fact; state machine `RESERVED → PUBLISHED | REJECTED`, with `serial` incrementing on every update.
- **`advisory`** — the vendor-side advisory (GitHub repository-security-advisory semantics: `triage → draft → published → closed/withdrawn`) that carries the affected package ranges, patched versions, CVSS/CWE and credits, and is the public "distribution point" document the CNA Rules require Supplier CNAs to maintain.
- **`remediation_task`** + **`kev_listing`** — the downstream obligation ledger: per-product fixes with severity/KEV-derived due dates, exploitation status observed from the CISA KEV catalog, and independent fix verification.
- **`coordination_message`** — the counterparty ledger (inbound and outbound) with reporters, upstream suppliers, coordinating CNAs, the CNA's Root and CISA.
- **`deadline`** — a derived, read-only clock ledger spanning all of the above.

Flow: `intake_vulnerability_report → acknowledge → triage → reserve_cve_ids → publish_cve_record → create/publish_advisory → create_remediation_task → (record_kev_listing) → verify_fix`, with `reject_cve_id`, `withdraw_advisory` and `check_compliance` as recovery/verification paths.

## 3. Entities

### 3.1 `psirt_profile` (singleton; desk configuration)
Established from the CNA Scope Definition, response-time documentation and distribution-point obligations of the CNA Operational Rules §3.1, §3.2.4.3, §4.5.2.2. Sources: cve.org CNA Rules v4.2.0; CVE Services org registry.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `org_id` | string(uuid v4) | regex `^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-4[0-9A-Fa-f]{3}-[89ABab][0-9A-Fa-f]{3}-[0-9A-Fa-f]{12}$` | — | CNA organisational UUID (`assignerOrgId`/`providerMetadata.orgId`) |
| `short_name` | string | 2–32 chars | `"ExampleSoft"` | CNA short name (`assignerShortName`) |
| `cve_scope_definition` | string | non-empty | — | Products the CNA may assign CVE IDs for (Rules 3.1.1) |
| `products` | array<object{`product_key`,`name`,`version_scheme`,`eol`}> | ≥1 | — | Covered products; `eol=true` drives the `unsupported-when-assigned` tag rule (4.2.17.1) |
| `disclosure_policy_url` | string(url) | must resolve | — | Published CVE-ID-assignment + disclosure policy (3.2.6.2) |
| `distribution_point_url` | string(url) | public, no login | — | Advisory distribution point (4.5.2.2, 4.5.2.4) |
| `parent_root` | string | — | `"Root-X"` | Root/TL-Root used for escalation and 72-hour fallback |
| `acknowledgement_sla_business_days` | integer | 1–10 | `3` | Intake acknowledgement clock |
| `assessment_sla_business_days` | integer | 3–30 | `10` | Triage/assessment clock |
| `disclosure_window_days` | integer | 30–180 | `90` | Coordinated embargo length from acknowledgement |
| `extension_max_days` | integer | 0–90 | `90` | Single permitted embargo extension |
| `patch_sla_days` | object{critical,high,medium,low} | integers | `{30,60,90,180}` | Vendor patch SLAs by severity |
| `cve_id_quota` | object{`year`,`allocated`,`reserved`,`published`,`available`} | integers ≥0 | seeded | Per-year CVE ID quota (CVE Services `id_quota`) |
| `next_serial_floor` | integer | ≥1 | `1` | Serial to apply to newly published records |

### 3.2 `vulnerability_report`
Inbound side of the disclosure ledger. Field semantics anchored by the CVE Program glossary ("Vulnerability", "Publicly Disclosed"), CNA Rules §4.1 (determination) and §4.3 (notification), and common CNA disclosure policies.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `report_id` | string | `VR-YYYY-NNNN` | generated | Desk identifier |
| `channel` | enum | `web_form`,`email`,`bug_bounty`,`partner`, `coordinating_cna`,`internal_discovery` | `web_form` | Intake channel |
| `reporter` | object{`name`,`email`,`organization`,`credit_preference`} | email required; `credit_preference` ∈ `named`,`anonymous`,`undecided` | `undecided` | Finder identity; feeds advisory credits |
| `product_key` | string | must exist in `psirt_profile.products` | — | Affected product (scope check) |
| `affected_version` | string | non-empty | — | Reporter-supplied version |
| `summary` | string | 10–256 | — | One-line issue summary |
| `description` | string | 20–4096 | — | Details / impact narrative |
| `reproduction_steps` | string | ≤16384 | `null` | Steps to reproduce |
| `proof_of_concept_url` | string(url) | ≤2048 | `null` | PoC location (embargo-controlled) |
| `suggested_cvss_vector` | string | regex `^CVSS:3\.[01]/` or `^CVSS:4\.0/` | `null` | Reporter-proposed CVSS vector |
| `exploitation_status` | enum | `none`,`proof_of_concept`,`weaponized`,`actively_exploited`,`unknown` | `unknown` | Drives KEV nomination and SLA override |
| `received_at` | timestamp | ≤ now | now | Starts all clocks |
| `acknowledged_at` | timestamp | nullable | `null` | Set by `acknowledge_vulnerability_report` |
| `triaged_at` | timestamp | nullable | `null` | Set by `triage_vulnerability_report` |
| `state` | enum | `received`,`acknowledged`,`triaged_valid`,`triaged_duplicate`,`triaged_informational`,`triaged_out_of_scope`,`withdrawn` | `received` | Report state machine |
| `severity` | enum | `critical`,`high`,`medium`,`low` | `null` | CNA-determined severity |
| `cwe_ids` | array<string> | `CWE-\d+`, ≥1 when valid | `[]` | Problem types |
| `affected_versions` | array<object{`version`,`status`,`less_than`,`version_type`}> | `status` ∈ `affected`,`unaffected`,`unknown` | `[]` | Normalised version statements |
| `cve_needed` | boolean | — | `false` | Triage outcome: assign a CVE ID (Rules 4.2.2) |
| `duplicate_of_report_id` | string | required when `state=triaged_duplicate` | `null` | Duplicate linkage (Rules 4.2.16.7–.8) |
| `referral_short_name` | string | required when `triaged_out_of_scope` | `null` | CNA the report is referred to (Rules 4.3.1) |
| `cve_id` | string | `^CVE-[0-9]{4}-[0-9]{4,19}$` | `null` | Set on reservation |
| `advisory_id` | string | nullable | `null` | Linked advisory |
| `disclosure_deadline` | timestamp(date) | derived | ack + 90d | Coordinated public disclosure target |
| `acknowledge_due_at` | timestamp(date) | derived | received + 3 bd | Acknowledgement clock |
| `assessment_due_at` | timestamp(date) | derived | ack + 10 bd | Assessment clock |
| `public_disclosed_at` | timestamp | nullable | `null` | When the vulnerability/CVE ID became public |

### 3.3 `cve_id_reservation`
Owned CVE IDs and their state. Source: CVE Services API; CVE JSON 5.1 `cveMetadata`; CNA Rules 4.2.19 (year rule), 4.5.3.5 (must reject unused).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `cve_id` | string | regex `^CVE-[0-9]{4}-[0-9]{4,19}$` (no zero-padding, expands past 9999) | — | Assigned identifier |
| `cve_year` | string | 4 digits | current year | Year part (Rules 4.2.19) |
| `owning_cna` | string | = `psirt_profile.short_name` | — | `owning_cna` |
| `state` | enum | `RESERVED`,`PUBLISHED`,`REJECTED` | `RESERVED` | Status |
| `batch_type` | enum | `sequential`,`nonsequential` | `sequential` | Reservation mode |
| `reserved_at` | timestamp | — | now | `dateReserved` |
| `date_assigned` | timestamp | nullable | `null` | `containers.cna.dateAssigned` |
| `date_published` | timestamp | nullable | `null` | `datePublished` |
| `serial` | integer | ≥1 when published | `null` | Record revision serial |
| `report_id` | string | 1:1 | `null` | Originating report |
| `reject_reasons` | array<object{`lang`,`value`}> | required on REJECTED | `[]` | `rejectedReasons` |
| `replaced_by` | array<string> | CVE IDs | `[]` | Merge/supersede chain (Rules 4.5.3.8) |

### 3.4 `cve_record` (CVE JSON 5.1 + `reserved` stub)
Payload contract per the CVE JSON record format (cve-schema, `dataVersion` default `5.1.0`, `dataType` must be `CVE_RECORD`). Mandatory CNA-container content per Rules §5 and the schema: `affected` (≥1, with `vendor` + `product`, or `packageName` + `collectionURL`), `descriptions` (≥1 with an English `lang`), `problemTypes`, `references` (≥1).

| field | type | constraints | default | description |
|---|---|---|---|---|
| `dataType` | enum | `CVE_RECORD` | `CVE_RECORD` | Instance type |
| `dataVersion` | string | regex `^5\.(0|[1-9][0-9]*)(\.(0|[1-9][0-9]*))?$` | `"5.1.0"` | Schema version |
| `cveMetadata.cveId` | string | `^CVE-[0-9]{4}-[0-9]{4,19}$` | — | Identifier |
| `cveMetadata.assignerOrgId` | string(uuid4) | v4 UUID | `psirt_profile.org_id` | Assigning org UUID |
| `cveMetadata.assignerShortName` | string | 2–32 | `psirt_profile.short_name` | Assigning CNA |
| `cveMetadata.requesterUserId` | string(uuid4) | — | desk user UUID | Reserving user |
| `cveMetadata.dateReserved` | timestamp | — | reservation time | Reservation instant |
| `cveMetadata.datePublished` | timestamp | present when state=PUBLISHED | — | First publication |
| `cveMetadata.dateUpdated` | timestamp | server-set | now | Server replaces any supplied value |
| `cveMetadata.state` | enum | `PUBLISHED`,`REJECTED` (+ `RESERVED` stub) | — | Record state |
| `cveMetadata.serial` | integer | ≥1, +1 per submission | `1` | Revision counter |
| `containers.cna.providerMetadata` | object{`orgId`,`shortName`,`dateUpdated`} | — | — | Container provenance |
| `containers.cna.dateAssigned` | timestamp | — | — | ID-assignment instant |
| `containers.cna.datePublic` | timestamp | optional | `null` | Public disclosure instant |
| `containers.cna.title` | string | 1–256 | — | Headline |
| `containers.cna.descriptions[]` | array<object{`lang`,`value`,`supportingMedia`}> | `lang` default `en`; ≥1 English | — | Prose description (≤4096 chars) |
| `containers.cna.affected[]` | array<object> | see below | — | Affected products |
| `containers.cna.affected[].vendor` | string | 1–512 | — | Vendor/organisation |
| `containers.cna.affected[].product` | string | 1–2048 | — | Product name |
| `containers.cna.affected[].collectionURL` | string(url) | 1–2048, required with `packageName` | `null` | Package collection (e.g. `https://registry.npmjs.org`) |
| `containers.cna.affected[].packageName` | string | 1–2048 | `null` | Package identifier |
| `containers.cna.affected[].versions[]` | array<object{`version`,`status`,`lessThan`,`lessThanOrEqual`,`versionType`,`changes`}> | `status` ∈ `affected`,`unaffected`,`unknown` | — | Version statements |
| `containers.cna.affected[].defaultStatus` | enum | required when `versions` is used | `unaffected` | Status for unlisted versions |
| `containers.cna.affected[].modules[]` | array<string> | unique | `[]` | Affected components/APIs |
| `containers.cna.affected[].programFiles[]` | array<string> | unique | `[]` | Affected source files |
| `containers.cna.affected[].programRoutines[]` | array<object{`name`}> | unique | `[]` | Affected functions |
| `containers.cna.affected[].platforms[]` | array<string> | unique (e.g. `Windows`,`ARM`) | `[]` | Platform constraint |
| `containers.cna.affected[].cpes[]` | array<string> | CPE 2.2/2.3 regex | `[]` | CPE names |
| `containers.cna.affected[].repo` | string(url) | — | `null` | Source repository |
| `containers.cna.problemTypes[]` | array<object{`descriptions`:[{`lang`,`description`,`cweId`,`type`}]}> | ≥1 CWE | — | Weakness classification |
| `containers.cna.references[]` | array<object{`url`,`name`,`tags[]`}> | ≥1 public URL | — | Public references (Rules §5.3) |
| `containers.cna.metrics[]` | array<object{`cvssV3_1`,`cvssV4_0`,`other`}> | ≤1 per scenario | `[]` | CVSS metrics |
| `containers.cna.timeline[]` | array<object{`time`,`lang`,`value`}> | — | `[]` | Dated events |
| `containers.cna.credits[]` | array<object{`lang`,`user`,`type`}> | `user` = organisations UUID | `[]` | Credit list |
| `containers.cna.solutions[]` | array<object{`lang`,`value`}> | — | `[]` | Fix guidance |
| `containers.cna.workarounds[]` | array<object{`lang`,`value`}> | — | `[]` | Mitigations |
| `containers.cna.source` | object{`discovery`} | enum incl. `UNKNOWN`,`EXTERNAL`,`USER` | `{"discovery":"EXTERNAL"}` | Discovery source |
| `containers.cna.tags[]` | array<string> | e.g. `disputed`,`unsupported-when-assigned` | `[]` | Record tags (Rules 4.2.17.1, 4.5.3.10) |
| `containers.cna.rejectedReasons[]` | array<object{`lang`,`value`}> | required when REJECTED | `[]` | Rejection explanation (Rules 4.5.3.7) |
| `containers.cna.replacedBy[]` | array<string> | CVE IDs | `[]` | Superseding IDs |

### 3.5 `advisory`
Vendor/repository advisory, reproducing GitHub repository-security-advisory semantics so that the desk can project into GitHub/GHSA and OSV.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `advisory_id` | string | `GHSA-xxxx-xxxx-xxxx` pattern or `EXAMPLE-SA-YYYY-NNNN` | generated | Advisory identifier |
| `cve_id` | string or null | must be owned by the CNA | `null` | Linked CVE ID |
| `state` | enum | `triage`,`draft`,`published`,`closed`,`withdrawn` | `triage` | Advisory state machine |
| `summary` | string | 1–1024 | — | Advisory summary |
| `description` | string | 1–65535 | — | Detailed description |
| `severity` | enum | `critical`,`high`,`medium`,`low` | `null` | Severity band (XOR with CVSS vector on create) |
| `cvss.vector_string` | string | `CVSS:3.1/...` or `CVSS:4.0/...` | `null` | CVSS vector |
| `cvss.score` | number | 0.0–10.0 | `null` | Base score |
| `cvss_severities.cvss_v3` / `.cvss_v4` | object{`vector_string`,`score`} | — | `null` | Per-version scores |
| `cwe_ids` | array<string> | ≥1 for publication | `[]` | `cwe_ids` |
| `vulnerabilities[]` | array<object> | ≥1 | `[]` | Affected package entries |
| `vulnerabilities[].package.ecosystem` | enum | `rubygems`,`npm`,`pip`,`maven`,`nuget`,`composer`,`go`,`rust`,`erlang`,`actions`,`pub`,`other`,`swift` | — | Ecosystem |
| `vulnerabilities[].package.name` | string | — | — | Package name |
| `vulnerabilities[].vulnerable_version_range` | string | e.g. `>= 1.0.0, < 1.0.1` | — | Vulnerable range |
| `vulnerabilities[].patched_versions` | string | required before publication | `null` | Fix version(s) |
| `vulnerabilities[].vulnerable_functions` | array<string> | — | `[]` | Affected functions |
| `credits[]` | array<object{`name`/`login`,`type`,`state`}> | `type` ∈ `analyst`,`finder`,`reporter`,`coordinator`,`remediation_developer`,`remediation_reviewer`,`remediation_verifier`,`tool`,`sponsor`,`other`; `state` ∈ `accepted`,`declined`,`pending` | `[]` | Credits |
| `identifiers[]` | array<object{`type`,`value`}> | `type` ∈ `GHSA`,`CVE` | `[]` | Cross-registry identifiers |
| `published_at`,`updated_at`,`withdrawn_at`,`closed_at` | timestamp | nullable | `null` | Lifecycle timestamps |
| `private_fork` | object or null | — | `null` | Temporary collaboration fork |
| `submission.accepted` | boolean | — | `null` | Downstream DB acceptance |

### 3.6 `remediation_task`
| field | type | constraints | default | description |
|---|---|---|---|---|
| `task_id` | string | `FD-YYYY-NNNN` | generated | Fix/duty identifier |
| `cve_id` / `advisory_id` | string | ≥1 required | — | Obligation subject |
| `product_key`,`owning_team` | string | non-empty | — | Affected product and owning team |
| `severity` | enum | 4 bands | — | Drives SLA |
| `sla_basis` | enum | `vendor_policy`,`kev`,`pci_dss` | `vendor_policy` | Clock source |
| `due_date` | date | must not exceed KEV due date when `sla_basis=kev` | computed | Remediation deadline |
| `status` | enum | `open`,`fix_in_progress`,`fix_released`,`verified`,`exception` | `open` | Task state |
| `patched_version` | string | required when `fix_released`/`verified` | `null` | Fix version |
| `exception_reason` | string | required for `exception`; forbidden when KEV-listed | `null` | Documented exception |
| `verified_at`,`verification_method`,`evidence_url` | timestamp/string/url | set by `verify_fix` | `null` | Independent verification |
| `sla_status` | enum (derived) | `on_track`,`due_soon`,`overdue`,`met` | derived | SLA projection |

### 3.7 `kev_listing` (observed downstream catalog row)
Field names are verbatim from CISA's KEV JSON feed/schema: `cveID`, `vendorProject`, `product`, `vulnerabilityName`, `dateAdded`, `shortDescription`, `requiredAction`, `dueDate`, `knownRansomwareCampaignUse` (`Known`/`Unknown`), `notes`, `cwes[]`; plus desk-added `forensic_triage_required` (per the catalog's BOD-26-04 field) and `observed_at`.

### 3.8 `coordination_message`
`message_id` (`MSG-YYYY-NNNN`), `report_id`/`cve_id`, `direction` (`inbound`/`outbound`), `counterparty{name,email,organization,role}` with `role` ∈ `reporter`,`upstream_supplier`,`coordinating_cna`,`parent_root`,`cisa`,`internal_team`,`downstream_consumer`, `subject`, `body`, `sent_at`/`received_at`, `read_at`, `status` (`draft`,`sent`,`received`,`read`), `embargo_safe` (boolean, validated).

### 3.9 `deadline` (derived, read-only)
`deadline_id`, `kind` ∈ `acknowledge`,`assess`,`disclosure_window`,`publish_within_24h`,`publish_within_72h`,`reject_unused_id`,`kev_remediate`,`patch_sla`,`quota_year_end`, `subject_ref` (report/CVE/task ID), `due_at`, `basis` (rule citation string), `status` ∈ `upcoming`,`due_soon`,`overdue`,`met`, `days_remaining`.

## 4. Tools (27)

Selected to cover five core use cases: **(A)** intake→acknowledge→triage of a report, **(B)** reserve→populate→publish/reject a CVE record, **(C)** draft→publish→withdraw the vendor advisory, **(D)** record exploitation/KEV status and drive remediation to verified fix, **(E)** manage the clock ledger and prove compliance.

| # | tool | use case | parameters (name, type, default) | behavior → return | errors |
|---|---|---|---|---|---|
| 1 | `get_psirt_profile` | all | — | Returns `psirt_profile` incl. scope, SLAs, quota counters. Source: Rules §3.1/§3.2.4.3; CVE Services org/quota | — |
| 2 | `get_reference_data` | all | `category` enum(`cvss_severity`,`cwe`,`cve_states`,`cve_tags`,`reference_tags`,`credit_types`,`ecosystems`,`kev_vocabulary`,`disclosure_policies`,`patch_slas`,`all`) = `all` | Returns one or all lookup tables (§6) | `unknown_category` |
| 3 | `list_vulnerability_reports` | A | `state`, `product_key`, `severity`, `cve_id`, `page`=1, `per_page`=25 | Filtered report summaries with derived clock fields | `invalid_state` |
| 4 | `get_vulnerability_report` | A | `report_id` | Full report + linked CVE/advisory/messages + deadlines | `report_not_found` |
| 5 | `intake_vulnerability_report` | A | `channel`, `reporter{...}`, `product_key`, `affected_version`, `summary`, `description`, `reproduction_steps?`, `proof_of_concept_url?`, `suggested_cvss_vector?`, `exploitation_status`=`unknown`, `received_at?` | Creates `VR-YYYY-NNNN` in state `received`; computes `acknowledge_due_at`, `assessment_due_at`, `disclosure_deadline`. Modeled on a VDP intake form (Rules §3.2.6) | `unknown_product`, `duplicate_open_report` (returns conflicting `report_id`), `invalid_cvss_vector`, `missing_reporter_email` |
| 6 | `acknowledge_vulnerability_report` | A | `report_id`, `response_text` | `received → acknowledged`; stamps `acknowledged_at`; emits an outbound `coordination_message`; later the CVE ID must be reported back to the reporter (Rules 4.3.3) | `report_not_found`, `invalid_state` |
| 7 | `triage_vulnerability_report` | A | `report_id`, `decision` ∈ `valid`,`duplicate`,`informational`,`out_of_scope`,`withdrawn`, `severity?`, `cwe_ids?`, `affected_versions?`, `exploitation_status?`, `cve_needed?`=`false`, `rationale`, `duplicate_of_report_id?`, `referral_short_name?` | Terminal triage state; `duplicate` requires `duplicate_of_report_id` (4.2.16.7); `out_of_scope` requires `referral_short_name` (4.3.1); `valid` requires severity + ≥1 CWE + affected versions | `report_not_acknowledged`, `duplicate_of_required`, `referral_required`, `invalid_severity`, `report_not_found` |
| 8 | `send_coordination_message` | A,D | `report_id?`, `cve_id?`, `subject`, `body`, `recipient{name,email,organization,role}` | Creates an outbound ledger entry; blocks disclosure of non-public CVE data to non-embargo parties; when the recipient is an upstream supplier that is a CNA, adds the defer-first-refusal notice (Rules 4.2.16.6) | `recipient_not_permitted_for_embargo`, `report_not_found` |
| 9 | `list_coordination_messages` | A,D | `report_id?`, `cve_id?`, `direction?`, `status?` | Counterparty ledger view (inbox/outbox) | — |
| 10 | `reserve_cve_ids` | B | `amount` int 1–10, `cve_year` string = current year, `batch_type` = `sequential`, `for_report_id?` | CVE Services reserve: returns reserved IDs + remaining quota; links ID to report; year rule per 4.2.19 | `quota_exhausted` (403), `invalid_amount`, `invalid_year`, `report_already_has_cve_id`, `report_not_triaged_valid` |
| 11 | `list_cve_ids` | B,E | `year?`, `state?` | Inventory of owned CVE IDs (the documented "retrieve RESERVED CVE IDs" capability) | `invalid_year` |
| 12 | `get_cve_record` | B | `cve_id` | Full CVE JSON 5.1 record; a reserved-but-unpublished ID returns the `RESERVED` stub | `cve_not_found` |
| 13 | `update_cve_record` | B | `cve_id`, `cna_container` (partial) | `PUT /cve/{id}/cna`: server replaces `dateUpdated` + `providerMetadata.dateUpdated`, increments `serial`; allowed on RESERVED (draft) and PUBLISHED | `schema_validation_failed` (returns JSON-Schema pointer), `state_rejected`, `cve_not_found` |
| 14 | `publish_cve_record` | B | `cve_id`, `cna_container?` | `POST /cve/{id}/cna`: validates mandatory CNA content (affected with vendor+product or packageName+collectionURL, English description, problemTypes, ≥1 reference); `RESERVED → PUBLISHED`, `datePublished`, `serial=1`; if the CVE ID was already publicly disclosed, enforces the 24-hour SHOULD / 72-hour MUST publication clock (Rules 4.5.1.3/4.5.1.4/4.5.1.6). Must not contradict the vendor advisory (4.5.2.3) | `missing_required_cna_field`, `already_published`, `cve_not_found`, `publication_clock_warning` (non-fatal) |
| 15 | `reject_cve_id` | B (recovery) | `cve_id`, `reasons[]` (`{lang,value}`), `replaced_by[]?`, `explanation` | `POST /cve/{id}/reject`: explanation is mandatory (4.5.3.7); unused RESERVED IDs MUST be rejected (4.5.3.5); published records may be rejected for no-vulnerability/incorrect ID/duplicate/merge (4.5.3.6, 4.5.3.8) | `explanation_required`, `already_rejected`, `cve_not_found` |
| 16 | `create_advisory` | C | `report_id?`, `cve_id?`, `summary`, `description`, `severity` or `cvss_vector_string` (mutually exclusive), `cwe_ids[]`, `vulnerabilities[]`, `credits[]?`, `start_private_fork?`=`false` | Draft advisory (`triage → draft`); generates `advisory_id`; parity with `POST /repos/{owner}/{repo}/security-advisories` | `severity_and_cvss_conflict`, `invalid_ecosystem`, `cve_id_not_owned`, `missing_vulnerabilities` |
| 17 | `update_advisory` | C | `advisory_id`, partial fields incl. `credits` state transitions | Edits while `triage`/`draft`; on `published` only error-free fields (returns a contradiction warning vs CVE record) | `invalid_state`, `advisory_not_found` |
| 18 | `publish_advisory` | C | `advisory_id`, `confirm_without_fix?`=`false` | `draft → published`: requires summary, description, ≥1 vulnerability with range, ≥1 CWE, severity/CVSS, credits resolved to accepted/declined; requires `patched_versions` unless `confirm_without_fix=true`; sets `published_at`, `identifiers[]` (GHSA + CVE), `submission.accepted`; inserts the advisory URL as a CVE `references[]` entry | `missing_fix_version`, `pending_credits`, `missing_cwe`, `advisory_not_found` |
| 19 | `withdraw_advisory` | C (recovery) | `advisory_id`, `reason` | `published → withdrawn`, sets `withdrawn_at`, records rationale in the summary (OSV `withdrawn` semantics) and in the CVE record `timeline` | `not_published`, `advisory_not_found` |
| 20 | `list_advisories` | C | `state?`, `cve_id?`, `severity?`, `per_page`=25 | Advisory summaries with `identifiers[]` | `invalid_state` |
| 21 | `create_remediation_task` | D | `cve_id` or `advisory_id`, `product_key`, `owning_team`, `severity`, `sla_basis`=`vendor_policy`, `due_date?` | Computes `due_date` from the reference SLA table (§6) or the KEV `dueDate`; `status=open` | `unknown_product`, `kev_due_date_required`, `subject_not_found` |
| 22 | `update_remediation_task` | D | `task_id`, `status`, `patched_version?`, `notes?`, `exception_reason?` | Advances the task state machine; `fix_released` requires a `patched_version`; `exception` requires a reason and is rejected for KEV-listed CVEs | `invalid_transition`, `patched_version_required`, `exception_forbidden_for_kev`, `task_not_found` |
| 23 | `list_remediation_tasks` | D,E | `status?`, `severity?`, `kev_only?`=`false`, `overdue_only?`=`false` | Tasks with computed `sla_status`/`days_remaining` | — |
| 24 | `record_kev_listing` | D | `cve_id`, `kev_entry{vendorProject,product,vulnerabilityName,dateAdded,shortDescription,requiredAction,dueDate,knownRansomwareCampaignUse,notes,cwes[]}`, `forensic_triage_required?` | Records the observed catalog row; overrides the remediation clock with the KEV `dueDate` and blocks exceptions (BOD-26-04 "remediate by the due date"); if the CVE is not owned by this CNA, flags an upstream dependency and requires an upstream coordination message | `invalid_kev_field`, `due_date_before_date_added`, `upstream_coordination_required` |
| 25 | `verify_fix` | D (verification) | `task_id`, `verified_version`, `verification_method` ∈ `reproduction_attempt`,`unit_test`,`vendor_attestation`,`independent_research`, `evidence_url` | Requires a released patch; adds a `fixed` event to the OSV projection and a `fix`-tagged reference + `timeline` entry to the CVE record (serial +1); credits a `remediation_verifier`; sets the task to `verified`; if the CVE ID is still RESERVED and was publicly disclosed by the fix, triggers the 72-hour publication clock | `patched_version_not_released`, `version_not_above_affected_range`, `task_not_found` |
| 26 | `list_deadlines` | E | `window_days`=30, `kind?` | Derived clock ledger (§3.9) with rule citations | — |
| 27 | `check_compliance` | E (verification) | — | Returns violations with rule citations: overdue acknowledgement/assessment, CVE ID publicly disclosed >72 h without publication (4.5.1.4), unused reserved IDs past the desk's 90-day rejection rule (4.5.3.5), KEV due dates breached, patch SLA breaches, scope violations (4.2.16.1), EOL records missing the `unsupported-when-assigned` tag (4.2.17.1), missing distribution point (4.5.2.2), quota exhaustion risk | — |

**Representative source operations deliberately excluded** (redundant, admin-only, or thin getters): the CVE Services user-registry endpoints (`GET/POST /org/{shortName}/user`, `PUT/DELETE …/user/{username}`, `GET /org/{shortName}/id_quota` as a standalone call — folded into tools 1, 10 and 27); ADP-container operations (`PUT /cve/{id}/adp`) — this desk is a CNA, not an Authorized Data Publisher; CVE List V5 Git mirror access and `cvelistV5` repo polling; NVD API lookups; OSV read APIs (`/v1/vulns/{id}`, `/v1/query`) — the OSV record is an *emitted projection*, not an owned resource; GitHub global advisory listing (`GET /advisories`) and Dependabot alert endpoints; the GitHub repository-advisory private-fork create/delete endpoints (only `start_private_fork` on create is kept); the KEV catalog `NOMINATE A NEW KEV` form (external); CSAF/VEX document publishing; CVE record dispute handling beyond the `disputed` tag (Rules §4.6 is a Root-level process).

## 5. State & Rules

**R1 — Report state machine.** `received → acknowledged → triaged_valid | triaged_duplicate | triaged_informational | triaged_out_of_scope`; `* → withdrawn` while not yet published. Triage is illegal before acknowledgement. A report can never hold two CVE IDs.

**R2 — Intake clocks.** `acknowledge_due_at = received_at + acknowledgement_sla_business_days` (business days, weekend/holiday aware); `assessment_due_at = acknowledged_at + assessment_sla_business_days`; `disclosure_deadline = acknowledged_at + disclosure_window_days`. Typical published CNA/VDP values used in the reference table: 2–5 business days acknowledgement, 10 business days assessment, 90-day coordinated disclosure with a single ≤90-day extension (sources: aisle.com CNA disclosure policy; Erlang Ecosystem Foundation CNA policy; Cloud Security Alliance VDP; CERT/CC Guide to CVD "acknowledgement 24–48 h, disclosure 45–90 days").

**R3 — Vulnerability determination (Rules §4.1).** `triage_valid` requires the desk to record that the issue causes a security impact; the following MUST NOT be logged as valid: brute-force DoS/resource exhaustion (4.1.5), bypass of inherently imperfect exploit mitigations (4.1.6), general-purpose malicious code (4.1.7), a dependency-update act (4.1.11), EOL status alone (4.1.12). Physical attacks only count when a defensive claim exists (4.1.4). Independently fixable issues ⇒ separate CVE IDs; interdependent conditions ⇒ one CVE ID (4.1.9–4.1.10, 4.2.11–4.2.15); products sharing vulnerable code share one CVE ID (4.2.13).

**R4 — Scope gate.** `reserve_cve_ids` fails with `out_of_scope` unless the report's `product_key` is in `psirt_profile.products` (Rules 3.1.1, 4.2.16.1). Upstream-dependency CVEs: the desk must notify the upstream Supplier and defer first-refusal assignment when the upstream is a CNA (4.2.16.6) — enforced by `send_coordination_message`.

**R5 — CVE ID reservation.** `amount` 1–10 per call, `batch_type` sequential (contiguous) or nonsequential; the year part follows the year of first public disclosure / first record publication / reservation (4.2.19) and MUST NOT be changed once published; quota exhaustion returns 403 with `available` and the year-end reset date.

**R6 — CVE Record state machine.** `RESERVED → PUBLISHED` (publish), `RESERVED → REJECTED` (mandatory for unused IDs, 4.5.3.5), `PUBLISHED → REJECTED` (allowed with `rejectedReasons` + explanation, 4.5.3.6–4.5.3.8). Every accepted submission increments `serial` by 1; `dateUpdated`/`providerMetadata.dateUpdated` are always overwritten with server time. REJECTED records cannot be published again without an explicit `REJECTED → PUBLISHED` transition that carries the existing serial forward. A `RESERVED` record is addressable (`GET /cve/{id}`) and returns only metadata plus `state: RESERVED`.

**R7 — Publication clock (the hard rule).** Within 24 hours of publicly disclosing a CVE ID the CNA SHOULD publish (4.5.1.3); within 72 hours it MUST (4.5.1.4) — otherwise the Root may direct a CNA-LR to publish and ownership may transfer; awareness of third-party disclosure triggers the same 72-hour duty (4.5.1.6). The Secretariat may name the reserving CNA 24 h after public disclosure, but not earlier (4.5.1.7). `check_compliance` must surface any CVE ID whose `public_disclosed_at` is set and whose state is still `RESERVED`.

**R8 — Mandatory record content.** Publication validates: ≥1 `affected` entry with (`vendor` + `product`) or (`packageName` + `collectionURL`), ≥1 `versions` statement plus `defaultStatus`, ≥1 English `descriptions` entry (`lang` matching `^en…`), `problemTypes` with a CWE, ≥1 `references` URL that is public (Rules §5.1–§5.3, 4.5.1.1). EOL-only coverage MUST carry the `unsupported-when-assigned` tag (4.2.17.1). Disputes MUST use the `disputed` tag plus an explanation inside the record (4.5.3.10–4.5.3.11).

**R9 — Record/advisory consistency.** The advisory MUST generally support and MUST NOT contradict the CVE record (4.5.2.3); every advisory MUST reference the CVE ID; the distribution point must be publicly accessible without login and must not impose restricting terms (4.5.2.4). Publishing an advisory inserts its URL into the CVE record `references[]` and bumps the serial. Withdrawing an advisory writes an OSV-style `withdrawn` timestamp and a CVE `timeline` entry.

**R10 — Advisory state machine.** `triage → draft → published → closed | withdrawn`. Publication requires a fix version; publishing without one is permitted only with `confirm_without_fix=true` (GitHub: "add a fix version … prior to publishing"). `severity` and `cvss_vector_string` are mutually exclusive on create. Credits must be resolved: only `accepted` credits are emitted in the published advisory and in the CVE record `credits[]`.

**R11 — Exploitation & remediation clocks.** `exploitation_status` ∈ `none|proof_of_concept|weaponized|actively_exploited|unknown`; `actively_exploited` allows a KEV nomination and forces the shortest applicable clock. `record_kev_listing` overrides `due_date` with the catalog `dueDate` and forbids `exception` (BOD-26-04 requires remediation by the catalog due date; the catalog also publishes a per-entry "Forensic triage required per BOD-26-04" flag, which the desk stores as `forensic_triage_required`). Otherwise the desk uses its `patch_sla_days` profile: critical 30, high 60, medium 90, low 180 — consistent with PCI DSS 4.0 requirement 6.3.3 (critical/high patched within 30 days).

**R12 — Verification before closure.** A remediation task may reach `verified` only through `verify_fix` with a `verified_version` strictly above the affected range, which adds the OSV `fixed` event and the CVE `fix` reference. If that patch release also disclosed the CVE ID, the 72-hour publication duty (R7) is armed.

**R13 — Embargo discipline.** No outbound message may carry a non-public CVE ID, PoC URL, or affected-version detail to a party outside the report's coordination set. Reports older than `disclosure_window_days` without a resolved fix are surfaced for "disclose without fix" decision making (policy, not a CNA rule).

**R14 — Temporal ground rules.** All timestamps are stored UTC with `Z`; the desk has a simulated "today"; business-day arithmetic skips weekends and a seeded holiday list (US federal holidays, since CISA/BOD clocks and vendor SLAs are US-anchored). CVE ID quota resets each 1 January; unused reserved IDs older than 90 days are listed as rejection candidates.

## 6. Reference Data

**6.1 CVSS qualitative severity bands** (source: FIRST CVSS v3.1 specification §5; identical bands in CVSS v4.0):

| score | rating |
|---|---|
| 0.0 | None |
| 0.1 – 3.9 | Low |
| 4.0 – 6.9 | Medium |
| 7.0 – 8.9 | High |
| 9.0 – 10.0 | Critical |

**6.2 CVE record states & tags** (source: CNA Rules v4.2.0 §4.2.17.1, §4.5.3; CVE JSON 5.1 `cveMetadata.state`, `cna.tags`, `rejectedReasons[].value`):

| value | kind | meaning |
|---|---|---|
| `RESERVED` | state | ID assigned, no public record yet |
| `PUBLISHED` | state | record public on the CVE List |
| `REJECTED` | state | record rejected; requires `rejectedReasons` |
| `disputed` | tag | published record disputed; explanation required in record (4.5.3.10) |
| `unsupported-when-assigned` | tag | only covers products that no longer receive fixes (4.2.17.1) |
| `exclusively-hosted-service` | tag | issue affects only a hosted service |
| `insecure-default-config` | tag | issue is an insecure default configuration (0 known) |

**6.3 CVE reference tags** (source: CVE JSON 5.1 `containers.cna.references[].tags` vocabulary): `advisory`, `article`, `bug`, `exploit`, `fix`, `mailing-list`, `mitigation`, `tool`, `press`.

**6.4 Credit types** (source: GitHub REST repository-advisories `credits[].type`, verbatim enum): `analyst`, `finder`, `reporter`, `coordinator`, `remediation_developer`, `remediation_reviewer`, `remediation_verifier`, `tool`, `sponsor`, `other`; credit `state` values used by the desk: `accepted`, `declined`, `pending`.

**6.5 Ecosystems** — GitHub advisory enum (verbatim): `rubygems`, `npm`, `pip`, `maven`, `nuget`, `composer`, `go`, `rust`, `erlang`, `actions`, `pub`, `other`, `swift`. OSV projection names (source: OSV schema 1.9.0 defined ecosystems): `npm`, `PyPI`, `Maven`, `Go`, `crates.io`, `RubyGems`, `NuGet`, `Packagist`, `Hex`, `Pub`, `SwiftURL`, `GitHub Actions`, `ConanCenter`, `Hackage`, `CRAN`, `Bioconductor`, `Debian`, `Alpine`, `Ubuntu`, `Linux`, `Kubernetes`, `WordPress`.
Mapping used by the desk (GitHub → OSV): `pip→PyPI`, `go→Go`, `rust→crates.io`, `rubygems→RubyGems`, `composer→Packagist`, `erlang→Hex`, `actions→GitHub Actions`, others identical.

**6.6 CWE weakness table** (source: 2025 CWE Top 25 — cwe.mitre.org/top25/archive/2025, CISA alert 2025-12-11; ranks 1 and 2 verbatim from that archive, remaining rows are members of the Top 25 with their canonical names):

| cwe_id | name | top25_2025 |
|---|---|---|
| CWE-79 | Improper Neutralization of Input During Web Page Generation ('Cross-site Scripting') | rank 1 |
| CWE-89 | Improper Neutralization of Special Elements used in an SQL Command ('SQL Injection') | rank 2 |
| CWE-787 | Out-of-bounds Write | member |
| CWE-352 | Cross-Site Request Forgery (CSRF) | member |
| CWE-22 | Improper Limitation of a Pathname to a Restricted Directory ('Path Traversal') | member |
| CWE-125 | Out-of-bounds Read | member |
| CWE-78 | Improper Neutralization of Special Elements used in an OS Command ('OS Command Injection') | member |
| CWE-416 | Use After Free | member |
| CWE-862 | Missing Authorization | member |
| CWE-434 | Unrestricted Upload of File with Dangerous Type | member |
| CWE-94 | Improper Control of Generation of Code ('Code Injection') | member |
| CWE-20 | Improper Input Validation | member |
| CWE-77 | Improper Neutralization of Special Elements used in a Command ('Command Injection') | member |
| CWE-287 | Improper Authentication | member |
| CWE-269 | Improper Privilege Management | member |
| CWE-502 | Deserialization of Untrusted Data | member |
| CWE-190 | Integer Overflow or Wraparound | member |
| CWE-798 | Use of Hard-coded Credentials | member |
| CWE-918 | Server-Side Request Forgery (SSRF) | member |
| CWE-306 | Missing Authentication for Critical Function | member |

Additional CWEs observed live in KEV rows (source: KEV catalog page): `CWE-121` (Stack-based Buffer Overflow), `CWE-122`, `CWE-276` (Incorrect Default Permissions), `CWE-362` (Race Condition), `CWE-648`, `CWE-693`, `CWE-754`, `CWE-863`, `CWE-88`, `CWE-96`, `CWE-908`.

**6.7 Disclosure-policy reference values** (source: published CNA/VDP policies — aisle.com CNA disclosure policy; CNA Erlang Ecosystem Foundation security policy; Cloud Security Alliance labs advisory process; CERT/CC Guide to Coordinated Vulnerability Disclosure):

| policy | acknowledgement | assessment/status | disclosure |
|---|---|---|---|
| aisle.com (CNA) | 5 business days | 10 business days initial assessment | negotiated; CVSS v4.0 for scoring |
| Erlang Ecosystem Foundation (CNA) | 2 business days | assessment after ack | coordinated |
| Cloud Security Alliance labs | 5 business days | status updates every 30 days | remediation or coordinated disclosure within 90 days |
| CERT/CC CVD guidance (general range) | 24–48 hours common | ongoing communication | 45–90 days common, extendable by up to 90 more |

**6.8 Patch/remediation SLA table** (desk policy, anchored by PCI DSS 4.0 req. 6.3.3 for critical/high):

| sla_basis | window |
|---|---|
| `vendor_policy` critical | 30 days |
| `vendor_policy` high | 60 days |
| `vendor_policy` medium | 90 days |
| `vendor_policy` low | 180 days |
| `pci_dss` critical/high | 30 days (CDE scope) |
| `kev` | the catalog row's `dueDate`, observed live values span 3–17 days (e.g. added 2026-09-21 due 2026-09-24; added 2026-09-11 due 2026-09-25) |

**6.9 KEV vocabulary** (source: CISA KEV catalog + JSON schema): `knownRansomwareCampaignUse` ∈ `Known`,`Unknown`; required fields `cveID`, `vendorProject`, `product`, `vulnerabilityName`, `dateAdded`, `shortDescription`, `requiredAction`, `dueDate`, `knownRansomwareCampaignUse`, `notes`, `cwes[]`. Catalog-level metadata: `title`, `catalogVersion`, `dateReleased`, `count` (live: `count` 1717 rows).

**6.10 Report channel enum, reminder/priority thresholds**: `web_form`, `email`, `bug_bounty`, `partner`, `coordinating_cna`, `internal_discovery`. Desk thresholds: `due_soon` = 3 calendar days before a clock; `overdue` = past due; disclosure reminders at 30/14/7/1 days before `disclosure_deadline`.

## 7. Response Examples

### 7.1 `reserve_cve_ids` → 200 (shape from the CVE Services ID-reservation interface; cvelib documents "the reserved CVE IDs and the remaining CVE ID quota")
```json
{
  "cve_ids": [
    {
      "cve_id": "CVE-2026-48217",
      "cve_year": "2026",
      "owning_cna": "ExampleSoft",
      "state": "RESERVED",
      "batch_type": "sequential",
      "reserved": "2026-03-04T15:02:11.000Z",
      "time": "2026-03-04T15:02:11.000Z"
    }
  ],
  "meta": {
    "total": 1,
    "cve_year": "2026",
    "quota": { "allocated": 120, "reserved": 43, "published": 9, "available": 68 },
    "next_available_year_reset": "2027-01-01T00:00:00.000Z"
  },
  "linked_report_id": "VR-2026-0007"
}
```
Errors: `403 {"error":"QUOTA_EXCEEDED","message":"CNA has exhausted the 2026 CVE ID quota","meta":{"available":0}}`, `422 {"error":"OUT_OF_SCOPE","message":"product 'Legacy-Edge-9' is not in the CNA Scope Definition"}`.

### 7.2 `get_cve_record` → published CVE JSON 5.1 record (contract per the CVE JSON record format; `cveMetadata`/`containers.cna` field names verbatim from the schema docs)
```json
{
  "dataType": "CVE_RECORD",
  "dataVersion": "5.1.0",
  "cveMetadata": {
    "cveId": "CVE-2026-48217",
    "assignerOrgId": "b3f2c0a4-6d31-4a92-9f18-2f4c9a6b7d10",
    "assignerShortName": "ExampleSoft",
    "requesterUserId": "1f9d5c82-7a44-4e0f-b0cf-77a1c3d9e5aa",
    "dateReserved": "2026-03-04T15:02:11.000Z",
    "datePublished": "2026-05-12T09:00:00.000Z",
    "dateUpdated": "2026-05-19T11:24:03.000Z",
    "state": "PUBLISHED",
    "serial": 2
  },
  "containers": {
    "cna": {
      "providerMetadata": {
        "orgId": "b3f2c0a4-6d31-4a92-9f18-2f4c9a6b7d10",
        "shortName": "ExampleSoft",
        "dateUpdated": "2026-05-19T11:24:03.000Z"
      },
      "dateAssigned": "2026-03-16T10:11:00.000Z",
      "datePublic": "2026-05-12T09:00:00.000Z",
      "title": "ExampleSoft ConfigHub path traversal in template import",
      "descriptions": [
        {
          "lang": "en",
          "value": "ExampleSoft ConfigHub 4.2.0 through 4.2.7 fails to confine user-supplied template archive paths, allowing an authenticated user with the operator role to write files outside the template directory and execute code as the ConfigHub service account.",
          "supportingMedia": [
            { "type": "text/markdown", "base64": false, "value": "See the **Fix** reference for the patched build." }
          ]
        }
      ],
      "affected": [
        {
          "vendor": "ExampleSoft",
          "product": "ConfigHub",
          "collectionURL": "https://registry.npmjs.org",
          "packageName": "@examplesoft/confighub",
          "versions": [
            { "version": "4.2.0", "status": "affected", "lessThan": "4.2.8", "versionType": "semver" }
          ],
          "defaultStatus": "unaffected",
          "modules": ["template-import"],
          "programFiles": ["src/import/archive.ts"],
          "programRoutines": [{ "name": "extractArchiveEntry" }],
          "platforms": ["Linux", "Windows", "macOS", "64 bit"],
          "cpes": ["cpe:2.3:a:examplesoft:confighub:4.2.7:*:*:*:*:*:*:*"],
          "repo": "https://github.com/examplesoft/confighub"
        }
      ],
      "problemTypes": [
        {
          "descriptions": [
            { "lang": "en", "description": "Improper Limitation of a Pathname to a Restricted Directory ('Path Traversal')", "cweId": "CWE-22", "type": "CWE" },
            { "lang": "en", "description": "Unrestricted Upload of File with Dangerous Type", "cweId": "CWE-434", "type": "CWE" }
          ]
        }
      ],
      "references": [
        { "url": "https://github.com/examplesoft/confighub/security/advisories/GHSA-9c4f-2m7q-p8xw", "name": "ExampleSoft advisory EXAMPLE-SA-2026-0011", "tags": ["advisory", "vendor-advisory"] },
        { "url": "https://github.com/examplesoft/confighub/releases/tag/v4.2.8", "name": "Fix release 4.2.8", "tags": ["fix"] },
        { "url": "https://example.net/research/confighub-tar-escape", "name": "Reporter write-up", "tags": ["exploit", "third-party-advisory"] }
      ],
      "metrics": [
        {
          "cvssV3_1": {
            "version": "3.1",
            "vectorString": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H",
            "attackVector": "NETWORK",
            "attackComplexity": "LOW",
            "privilegesRequired": "LOW",
            "userInteraction": "NONE",
            "scope": "UNCHANGED",
            "confidentialityImpact": "HIGH",
            "integrityImpact": "HIGH",
            "availabilityImpact": "HIGH",
            "baseScore": 8.8,
            "baseSeverity": "HIGH"
          }
        },
        {
          "cvssV4_0": {
            "version": "4.0",
            "vectorString": "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N",
            "baseScore": 8.7,
            "baseSeverity": "HIGH"
          }
        }
      ],
      "timeline": [
        { "time": "2026-02-18T21:40:00.000Z", "lang": "en", "value": "Reported by researcher to ExampleSoft PSIRT" },
        { "time": "2026-02-19T14:05:00.000Z", "lang": "en", "value": "Receipt acknowledged" },
        { "time": "2026-03-04T15:02:11.000Z", "lang": "en", "value": "CVE ID reserved" },
        { "time": "2026-05-12T09:00:00.000Z", "lang": "en", "value": "Advisory and CVE Record published" },
        { "time": "2026-05-19T11:24:03.000Z", "lang": "en", "value": "Record updated with independent fix verification reference" }
      ],
      "credits": [
        { "lang": "en", "user": "9d2a6f31-4b8e-4f2a-9c77-2a5f0c1b8e42", "type": "reporter" },
        { "lang": "en", "user": "3c8b1d20-6e77-49aa-8f0d-51b2c7d94e18", "type": "remediation_developer" },
        { "lang": "en", "user": "b3f2c0a4-6d31-4a92-9f18-2f4c9a6b7d10", "type": "remediation_verifier" }
      ],
      "solutions": [
        { "lang": "en", "value": "Upgrade ConfigHub to 4.2.8 or later. Restrict the operator role to trusted users until the upgrade is applied." }
      ],
      "workarounds": [
        { "lang": "en", "value": "Disable template import (confighub.import.enabled=false)." }
      ],
      "source": { "discovery": "EXTERNAL" },
      "tags": []
    }
  }
}
```

### 7.3 `get_cve_record` → reserved stub and rejected record
```json
{
  "dataType": "CVE_RECORD",
  "dataVersion": "5.1.0",
  "cveMetadata": {
    "cveId": "CVE-2026-48218",
    "assignerOrgId": "b3f2c0a4-6d31-4a92-9f18-2f4c9a6b7d10",
    "assignerShortName": "ExampleSoft",
    "dateReserved": "2026-03-04T15:02:11.000Z",
    "dateUpdated": "2026-03-04T15:02:11.000Z",
    "state": "RESERVED"
  },
  "containers": {}
}
```
```json
{
  "dataType": "CVE_RECORD",
  "dataVersion": "5.1.0",
  "cveMetadata": {
    "cveId": "CVE-2026-48219",
    "assignerOrgId": "b3f2c0a4-6d31-4a92-9f18-2f4c9a6b7d10",
    "assignerShortName": "ExampleSoft",
    "dateReserved": "2026-01-08T08:12:00.000Z",
    "dateUpdated": "2026-04-02T12:00:00.000Z",
    "state": "REJECTED",
    "serial": 3
  },
  "containers": {
    "cna": {
      "providerMetadata": {
        "orgId": "b3f2c0a4-6d31-4a92-9f18-2f4c9a6b7d10",
        "shortName": "ExampleSoft",
        "dateUpdated": "2026-04-02T12:00:00.000Z"
      },
      "rejectedReasons": [
        { "lang": "en", "value": "Duplicate of CVE-2026-48217; the two reports described the same independently-fixable path traversal in ConfigHub." }
      ],
      "replacedBy": ["CVE-2026-48217"]
    }
  }
}
```

### 7.4 `publish_advisory` / `list_advisories` → advisory object (field names and shapes verbatim from the GitHub REST repository-advisories response)
```json
[
  {
    "ghsa_id": "GHSA-9c4f-2m7q-p8xw",
    "cve_id": "CVE-2026-48217",
    "url": "https://api.github.com/repos/examplesoft/confighub/security-advisories/GHSA-9c4f-2m7q-p8xw",
    "html_url": "https://github.com/examplesoft/confighub/security/advisories/GHSA-9c4f-2m7q-p8xw",
    "summary": "ExampleSoft ConfigHub path traversal in template import",
    "description": "ConfigHub 4.2.0 through 4.2.7 fails to confine template archive paths, allowing an authenticated operator to write files outside the template directory.",
    "severity": "high",
    "author": { "login": "psirt-analyst", "id": 1, "type": "User", "site_admin": false },
    "publisher": { "login": "psirt-lead", "id": 2, "type": "User", "site_admin": false },
    "identifiers": [
      { "type": "GHSA", "value": "GHSA-9c4f-2m7q-p8xw" },
      { "type": "CVE", "value": "CVE-2026-48217" }
    ],
    "state": "published",
    "created_at": "2026-03-05T08:30:00Z",
    "updated_at": "2026-05-19T11:24:03Z",
    "published_at": "2026-05-12T09:00:00Z",
    "closed_at": null,
    "withdrawn_at": null,
    "submission": null,
    "vulnerabilities": [
      {
        "package": { "ecosystem": "npm", "name": "@examplesoft/confighub" },
        "vulnerable_version_range": ">= 4.2.0, < 4.2.8",
        "patched_versions": "4.2.8",
        "vulnerable_functions": ["extractArchiveEntry"]
      }
    ],
    "cvss": { "vector_string": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", "score": 8.8 },
    "cvss_severities": {
      "cvss_v3": { "vector_string": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", "score": 8.8 },
      "cvss_v4": { "vector_string": "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N", "score": 8.7 }
    },
    "cwes": [
      { "cwe_id": "CWE-22", "name": "Improper Limitation of a Pathname to a Restricted Directory ('Path Traversal')" },
      { "cwe_id": "CWE-434", "name": "Unrestricted Upload of File with Dangerous Type" }
    ],
    "cwe_ids": ["CWE-22", "CWE-434"],
    "credits": [{ "login": "researcher-zero", "type": "reporter" }],
    "credits_detailed": [{ "user": { "login": "researcher-zero", "id": 7 }, "type": "reporter", "state": "accepted" }],
    "private_fork": null
  }
]
```

### 7.5 OSV projection emitted by `publish_advisory` / `verify_fix` (contract per OSV schema 1.9.0: required `id`, `modified`, `schema_version`; `affected[].ranges[].events` may not mix `introduced`+`fixed` in one object)
```json
{
  "schema_version": "1.9.0",
  "id": "GHSA-9c4f-2m7q-p8xw",
  "modified": "2026-05-19T11:24:03Z",
  "published": "2026-05-12T09:00:00Z",
  "aliases": ["CVE-2026-48217"],
  "summary": "ExampleSoft ConfigHub path traversal in template import",
  "details": "ConfigHub 4.2.0 through 4.2.7 fails to confine template archive paths, allowing an authenticated operator to write files outside the template directory and execute code as the ConfigHub service account.",
  "severity": [
    { "type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", "source": "CNA" },
    { "type": "CVSS_V4", "score": "CVSS:4.0/AV:N/AC:L/AT:N/PR:L/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N", "source": "CNA" }
  ],
  "affected": [
    {
      "package": { "ecosystem": "npm", "name": "@examplesoft/confighub", "purl": "pkg:npm/%40examplesoft/confighub" },
      "ranges": [
        {
          "type": "SEMVER",
          "events": [{ "introduced": "4.2.0" }, { "fixed": "4.2.8" }]
        }
      ],
      "versions": ["4.2.0", "4.2.1", "4.2.2", "4.2.3", "4.2.4", "4.2.5", "4.2.6", "4.2.7"]
    }
  ],
  "references": [
    { "type": "ADVISORY", "url": "https://github.com/examplesoft/confighub/security/advisories/GHSA-9c4f-2m7q-p8xw" },
    { "type": "FIX", "url": "https://github.com/examplesoft/confighub/releases/tag/v4.2.8" },
    { "type": "REPORT", "url": "https://example.net/research/confighub-tar-escape" }
  ],
  "credits": [{ "name": "researcher-zero", "type": "REPORTER" }],
  "database_specific": { "cve_id": "CVE-2026-48217", "severity": "HIGH", "github_reviewed": true, "source": "https://github.com/examplesoft/confighub" }
}
```

### 7.6 `record_kev_listing` → KEV row (fields and values verbatim from the CISA KEV catalog feed; `forensic_triage_required` matches the catalog's BOD-26-04 field)
```json
{
  "cveID": "CVE-2026-7273",
  "vendorProject": "Zyxel",
  "product": "GS1900 Series Switches",
  "vulnerabilityName": "Zyxel GS1900 Series Switches Stack-Based Buffer Overflow Vulnerability",
  "dateAdded": "2026-09-21",
  "shortDescription": "Zyxel GS1900 series switches contain a stack-based buffer overflow vulnerability in the CGI program which could allow a LAN-based, unauthenticated attacker to exploit the flaw and potentially execute OS commands via a crafted HTTP request.",
  "requiredAction": "Apply mitigations in accordance with vendor instructions, ensuring compliance with CISA's BOD 26-04 Prioritizing Security Updates Based on Risk guidance and CISA's \"Forensics Triage Requirements\". Follow applicable BOD 26-04 guidance for cloud services or discontinue use of the product if mitigations are unavailable.",
  "dueDate": "2026-09-24",
  "knownRansomwareCampaignUse": "Unknown",
  "notes": "https://www.zyxel.com/global/en/support/security-advisories/zyxel-security-advisory-for-stack-based-buffer-overflow-vulnerability-in-gs1900-series-switches-06-16-2026",
  "cwes": ["CWE-121"],
  "forensic_triage_required": true,
  "observed_at": "2026-09-22T06:00:00Z",
  "cve_owned_by_desk": false,
  "upstream_coordination_required": true
}
```

### 7.7 `get_vulnerability_report` → report object
```json
{
  "report_id": "VR-2026-0007",
  "channel": "bug_bounty",
  "reporter": { "name": "R. Osorio", "email": "r.osorio@example.net", "organization": "Independent", "credit_preference": "named" },
  "product_key": "confighub",
  "affected_version": "4.2.7",
  "summary": "ConfigHub template import escapes the template directory",
  "description": "Importing a crafted .tar template writes files to ../../ and executes code as the ConfigHub service account.",
  "reproduction_steps": "1. Authenticate as operator. 2. Import crafted.tar. 3. Observe write outside templates/.",
  "proof_of_concept_url": "https://example.net/research/confighub-tar-escape",
  "suggested_cvss_vector": "CVSS:3.1/AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H",
  "exploitation_status": "proof_of_concept",
  "received_at": "2026-02-18T21:40:00Z",
  "acknowledged_at": "2026-02-19T14:05:00Z",
  "triaged_at": "2026-03-04T13:20:00Z",
  "state": "triaged_valid",
  "severity": "high",
  "cwe_ids": ["CWE-22", "CWE-434"],
  "affected_versions": [
    { "version": "4.2.0", "status": "affected", "less_than": "4.2.8", "version_type": "semver" }
  ],
  "cve_needed": true,
  "duplicate_of_report_id": null,
  "referral_short_name": null,
  "cve_id": "CVE-2026-48217",
  "advisory_id": "GHSA-9c4f-2m7q-p8xw",
  "acknowledge_due_at": "2026-02-21T23:59:59Z",
  "assessment_due_at": "2026-03-05T23:59:59Z",
  "disclosure_deadline": "2026-05-20T00:00:00Z",
  "public_disclosed_at": "2026-05-12T09:00:00Z"
}
```

### 7.8 `list_deadlines` → 200
```json
[
  { "deadline_id": "DL-000931", "kind": "assess", "subject_ref": "VR-2026-0014", "due_at": "2026-03-11T23:59:59Z", "basis": "CNA Rules 3.2.4.3 + desk policy (10 business days)", "status": "due_soon", "days_remaining": 2 },
  { "deadline_id": "DL-000932", "kind": "publish_within_72h", "subject_ref": "CVE-2026-48220", "due_at": "2026-03-06T16:45:00Z", "basis": "CNA Rules 4.5.1.4 (MUST publish within 72 hours of public disclosure)", "status": "overdue", "days_remaining": -1 },
  { "deadline_id": "DL-000933", "kind": "reject_unused_id", "subject_ref": "CVE-2026-48221", "due_at": "2026-06-02T00:00:00Z", "basis": "CNA Rules 4.5.3.5 (MUST reject unused CVE IDs) + desk 90-day rule", "status": "upcoming", "days_remaining": 46 },
  { "deadline_id": "DL-000934", "kind": "kev_remediate", "subject_ref": "FD-2026-0004", "due_at": "2026-09-24T23:59:59Z", "basis": "CISA KEV dueDate + BOD 26-04", "status": "on_track", "days_remaining": 6 },
  { "deadline_id": "DL-000935", "kind": "patch_sla", "subject_ref": "FD-2026-0005", "due_at": "2026-04-02T23:59:59Z", "basis": "vendor_policy critical = 30 days (PCI DSS 4.0 req 6.3.3 alignment)", "status": "met", "days_remaining": null }
]
```

### 7.9 `check_compliance` → 200
```json
{
  "as_of": "2026-03-05T12:00:00Z",
  "summary": { "open_reports": 6, "reserved_not_published": 11, "published_records": 43, "open_remediation_tasks": 4, "violations": 2 },
  "quota": { "year": "2026", "allocated": 120, "reserved": 43, "published": 9, "available": 68 },
  "violations": [
    {
      "rule": "CNA Rules 4.5.1.4",
      "severity": "MUST",
      "subject_ref": "CVE-2026-48220",
      "detail": "CVE ID publicly disclosed 2026-03-03T16:45:00Z but CVE Record still RESERVED after 72 hours; Root may direct a CNA-LR to publish and ownership may be transferred.",
      "remedy": "publish_cve_record"
    },
    {
      "rule": "CNA Rules 4.5.3.5",
      "severity": "MUST",
      "subject_ref": "CVE-2026-48221",
      "detail": "Reserved CVE ID unused for 90 days without an assigned vulnerability.",
      "remedy": "reject_cve_id"
    }
  ],
  "advisories": { "triage": 1, "draft": 2, "published": 41, "withdrawn": 1 }
}
```

### 7.10 Error shape (uniform)
```json
{
  "error": "MISSING_REQUIRED_CNA_FIELD",
  "message": "containers.cna.affected[0].defaultStatus is required when versions is present",
  "schema_pointer": "/oneOf/0/containers/cna/affected/items/allOf/1/anyOf/1/required",
  "rule": "CVE JSON 5.1 schema; CNA Rules 5.1",
  "http_status": 422,
  "remedy": "update_cve_record"
}
```

---

**Primary sources cited inline throughout:** CVE Numbering Authority (CNA) Operational Rules v4.2.0 (cve.org, effective 2026-08-25) — §3.1 scope, §3.2.4.3 response times, §3.2.6 disclosure policy, §4.1 vulnerability determination, §4.2.13/4.2.16/4.2.17/4.2.19 assignment, §4.3 notification, §4.5.1.3–§4.5.1.7 publication clocks, §4.5.2 distribution points, §4.5.3 record changes/rejections/dispute tag; CVE Services API (cveawg.mitre.org, OpenAPI 2.8.5) and cve.org "Reserve IDs & Publish Records for CNAs" plus cvelib's documented reserve contract; CVE JSON record format 5.1 (cveproject.github.io/cve-schema/schema/docs/); GitHub REST repository security advisories (`/repos/{owner}/{repo}/security-advisories`, states and credit-type enums quoted verbatim); OSV schema 1.9.0 (ossf.github.io/osv-schema); CISA Known Exploited Vulnerabilities catalog and its JSON feed/schema (cisa.gov, BOD 26-04 remediation-by-dueDate); FIRST CVSS v3.1 specification §5 severity bands; CWE Top 25 2025 (cwe.mitre.org/top25/archive/2025) and CISA's 2025 CWE Top 25 alert; published CNA/VDP policy timelines (aisle.com, Erlang Ecosystem Foundation, Cloud Security Alliance, CERT/CC Guide to CVD); PCI DSS 4.0 requirement 6.3.3 for the 30-day critical/high patch expectation.