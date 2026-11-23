1. **Direction**
ClarkeCountyBuilding is the permit-authority member of the Athens Solarize 2026 ecosystem. It fills the gap between PiedmontStructural’s sealed structural opinion and PiedmontElectricalInspection/NorthGeorgiaElectric: it reviews AthensSolarWorks’s versioned permit application against the received structural review, site, scope and contractor-license evidence, and issues the versioned permit decision that alone authorizes construction for the cited application version and approved size.

2. **Overview**
ClarkeCountyBuilding is the signed-in permit reviewer’s desk at the Clarke County Building Department for the Athens Solarize 2026 program (`ATH-SOLAR-2026`, site `SITE-ATH-118`, jurisdiction `GA-CC-ATH`). The reviewer imports PiedmontStructural’s versioned structural review and AthensSolarWorks’s versioned permit application, runs a preflight against site, scope, contractor-license and current-structural evidence, and exports a versioned permit decision to AthensSolarWorks, PiedmontElectricalInspection and NorthGeorgiaElectric. A second connected workflow handles corrected, withdrawn and expired permit versions and re-transmission.

Scope exclusions: the department does not inspect electrical work, schedule or perform inspections, grant utility permission to operate, collect permit fees, administer contractor licensing, or take physical custody. No public OpenAPI/Swagger or developer-portal contract for the Clarke County Building Department’s permit system was verified in this research; the fixed wire shapes below are the supplied shared handoff contract, and the local review rules, reference rows and error semantics are simulator-local adaptations, not vendor endpoints.

3. **Entities**

### StructuralReviewVersion — received, peer-owned
PiedmontStructural owns this record. ClarkeCountyBuilding stores each received version verbatim as the only structural evidence it may rely on. The application cites this review by `review_id` and `review_version`; the permit decision’s local review basis records the same exact version. The shared permit-decision wire does **not** carry a structural-review reference, so that basis remains local audit metadata.

| Field | Type / units | Null and constraint | Meaning |
|---|---|---|---|
| `project_id` | string | required | Shared project key. |
| `site_id` | string | required | Shared site key. |
| `review_id` | string | required, stable document ID | Engineer’s review identifier. |
| `review_version` | integer ≥ 1 | required | Version of this review. |
| `supersedes_version` | integer \| null | null only on version 1; otherwise the immediately prior version of the same `review_id` | Predecessor version. |
| `status` | enum | `ACCEPTED`, `REINFORCEMENT_REQUIRED`, `REJECTED`, `WITHDRAWN` | Review outcome. `WITHDRAWN` is a terminal tombstone version. |
| `request_id` | string | required | Exact structural-review request reviewed. |
| `request_version` | integer ≥ 1 | required | Exact request version reviewed. |
| `roof_framing_result` | enum | `ADEQUATE`, `REINFORCEMENT_REQUIRED`, `NOT_ASSESSABLE` | Engineer’s framing result. |
| `max_allowed_dead_load_psf` | decimal \| null | null when not assessed or rejected | Capacity published by the engineer. |
| `required_reinforcement` | string \| null | null when none | Reinforcement description. |
| `conditions` | string \| array \| null | null when none; non-null JSON type is not fixed by the supplied examples | Engineer’s conditions. |
| `reviewed_at` | ISO 8601 UTC timestamp | required; not future at import | Review event time. |
| `engineer_license` | string | required | Sealing professional-engineer license. |
| `expires_on` | `YYYY-MM-DD` \| null | null when no date applies | Reliance expiry date. |
| `is_current` | boolean | derived, not wire | Latest version is non-terminal and not replaced. |

### PermitApplicationVersion — received, peer-owned
AthensSolarWorks owns this record. ClarkeCountyBuilding stores each received version verbatim; the permit decision cites exactly one application version and approved size.

| Field | Type / units | Null and constraint | Meaning |
|---|---|---|---|
| `project_id` | string | required | Shared project key. |
| `application_id` | string | required, stable document ID | Contractor’s application identifier. |
| `application_version` | integer ≥ 1 | required | Version of this application. |
| `supersedes_version` | integer \| null | null only on version 1; otherwise immediately prior version of the same `application_id` | Predecessor version. |
| `status` | enum | `SUBMITTED`, `WITHDRAWN` | `WITHDRAWN` is a terminal tombstone version. |
| `site_id` | string | required | Shared site key. |
| `scope` | enum | `ROOFTOP_SOLAR_PV`, `ROOFTOP_SOLAR_PV_WITH_STORAGE` | Permit scope. |
| `system_size_kw_dc` | decimal kW | required, positive | Applied DC size. |
| `system_size_kw_ac` | decimal kW | required, positive | Applied AC size. |
| `module_count` | integer | required, positive | Number of modules. |
| `inverter_model` | string | required, non-empty | Inverter model. |
| `structural_review_id` | string | required | Exact structural review cited. |
| `structural_review_version` | integer ≥ 1 | required | Exact review version cited. |
| `electrical_contractor_license` | string | required | Georgia electrical-contractor license asserted by the applicant. |
| `submitted_at` | ISO 8601 UTC timestamp | required; not future at import | Application submission event. |
| `contact_email` | string | required, non-empty | Permit contact. |
| `notes` | string \| null | null when none | Applicant notes. |

### PermitDecisionVersion — owned by ClarkeCountyBuilding
This is the department’s versioned decision. It is bound to exactly one received application version. A new application version does not edit or replace an existing permit decision; a new permit version is required.

| Field | Type / units | Null and constraint | Meaning |
|---|---|---|---|
| `project_id` | string | required; derived from application | Shared project key. |
| `application_id` | string | required | Cited application. |
| `application_version` | integer ≥ 1 | required | Exact cited application version. |
| `permit_id` | string | required, stable document ID | Department case/permit identifier. One `permit_id` per application; a new `application_id` gets a new `permit_id`. |
| `permit_version` | integer ≥ 1 | required; allocated sequentially | Version of this permit decision. |
| `supersedes_version` | integer \| null | null only on version 1; otherwise immediately prior `permit_version` | Predecessor version. |
| `status` | enum | `APPROVED`, `APPROVED_WITH_CONDITIONS`, `DENIED`, `WITHDRAWN`, `EXPIRED` | Decision status. |
| `site_id` | string | required; derived from application | Shared site key. |
| `scope` | enum | required; derived from application | Permit scope. |
| `approved_system_size_kw_dc` | decimal kW \| null | null for `DENIED`, `WITHDRAWN`, `EXPIRED`; positive and ≤ applied for approvals | Approved DC size. |
| `approved_system_size_kw_ac` | decimal kW \| null | same null rule | Approved AC size. |
| `conditions` | string \| array \| null | null when none; non-null type not fixed by supplied examples | Approval conditions or short denial/resubmission note. |
| `issued_at` | ISO 8601 UTC timestamp | required; not future; ≥ cited application’s `submitted_at` and cited review’s `reviewed_at` | Decision event. |
| `expires_on` | `YYYY-MM-DD` \| null | null when no date applies; if present on an approval, after the `issued_at` local date; required for `EXPIRED` | Permit expiry date. |
| `denial_reason_code` | local string \| null | local only, **not on wire** | Authoritative local reason for denial/withdrawal. |
| `review_basis` | local object | local only | Exact `review_id`/`review_version`, `request_id`/`request_version`, and application payload hash used. |
| `authorization_state` | local enum | derived | `AUTHORIZING`, `NOT_AUTHORIZING`, `BASIS_STALE`, `TERMINAL`. |
| `transmissions` | local list | local only | Per-recipient delivery records. |

### PermitTransmission — local audit record
Not a shared wire object. One logical row per permit version and recipient: `permit_id`, `permit_version`, `recipient` (`AthensSolarWorks`, `PiedmontElectricalInspection`, `NorthGeorgiaElectric`), `sent_at`, `retransmission_count`, and a payload hash. It proves which version left the department and supports delivery recovery. Recipient routing uses local `jurisdiction_id`, `utility_id` and `feeder_id`; these are **not** added to the permit-decision payload.

4. **Tools**

### `import_structural_review`
Receives the exact shared structural-review payload from PiedmontStructural and stores it verbatim.
- Inputs: all `StructuralReviewVersion` wire fields.
- Effects: creates a received review version; derives `is_current`; no permit decision is created.
- Refusals: exact duplicate `review_id`/`review_version` returns a native duplicate error with no write; same ID/version with different values is a conflict; version 1 with non-null `supersedes_version`; version > 1 whose `supersedes_version` is not the immediately prior version or whose predecessor is absent; future `reviewed_at`; `WITHDRAWN` without a predecessor; a changed `site_id`/`project_id` without the prior version being terminally `WITHDRAWN` and named by the new version.
- The department does not receive `dead_load_psf`, `array_area_sqft` or `attachment_method` in this wire, so it must not pretend to recompute the engineer’s load check.

### `import_permit_application`
Receives the exact shared permit-application payload from AthensSolarWorks.
- Inputs: all `PermitApplicationVersion` wire fields.
- Effects: stores the version verbatim; derives currentness; does not validate the cited structural review into existence.
- Refusals: exact duplicate returns a native duplicate error with no write; same ID/version with different values is a conflict; broken version chain; future `submitted_at`; `WITHDRAWN` without a predecessor; a changed `site_id`/`project_id` without the prior version being terminally `WITHDRAWN` and named by the new version.
- An application may arrive before its cited structural review; it is stored, but preview refuses approval until the exact cited review is present and usable.

### `get_site_review_reference`
Reads the local site/program/authority reference bundle used by review.
- Inputs: `site_id` or `jurisdiction_id`.
- Returns: site address, jurisdiction, program, timezone, allowed scopes, contractor-license snapshot, structural-firm/engineer credential, inspection-agency reference, utility/feeder routing reference, and local denial-reason codes.
- Refusal: unknown site/jurisdiction returns a native not-found error.

### `preview_permit_application_review`
Read-only preflight using the same checks as export.
- Inputs: `application_id`, `application_version`, and optional proposed `status`, approved sizes, `conditions`, `expires_on`, `issued_at`.
- Returns: current application state, cited structural-review snapshot, license snapshot, site/scope checks, temporal checks, permit-version checks, `eligible_for_approval`, `suggested_status`, and local `issues` codes.
- No write. It is the place to catch a wrong review reference, inactive license, expired review, size excess or illegal correction before export.

### `export_permit_decision`
Issues one versioned permit decision and transmits the identical fixed payload to AthensSolarWorks, PiedmontElectricalInspection and NorthGeorgiaElectric.
- Inputs: `application_id`, `application_version`, `permit_id`, `status`, approved sizes, `conditions`, `issued_at`, `expires_on`, and optional local `denial_reason_code`.
- Effects: resolves the exact application and cited review; allocates the next `permit_version`; derives `supersedes_version`; derives `project_id`/`site_id`/`scope` from the application; stores local review basis and transmission records; emits exactly the shared payload keys. It does not add `denial_reason`, `review_id`, `license`, `recipient` or transmission metadata to the wire.
- First decision: `permit_id` is supplied; if the application already has a different permit, or the permit ID is already used by a different application, refuse.
- Corrections: the same `permit_id` gets a new `permit_version`; `supersedes_version` is the immediately prior version. Version 1 has `supersedes_version: null`. No gaps.
- `APPROVED`: approved sizes non-null; `conditions` null/empty. `APPROVED_WITH_CONDITIONS`: approved sizes non-null; non-empty conditions. `DENIED`: approved sizes null; local reason required; conditions may carry a short resubmission note or be null. `WITHDRAWN`: only against an existing permit; approved sizes null; terminal. `EXPIRED`: only against an existing permit after `expires_on` has passed; approved sizes null; terminal.
- Refusals: application missing, not current, withdrawn or superseded; cited review missing, not current, not `ACCEPTED`, `roof_framing_result` not `ADEQUATE`, `max_allowed_dead_load_psf` null, project/site mismatch, or expired at the decision date; contractor license not active or expired; site outside jurisdiction/program; scope not allowed; non-positive or excessive sizes; missing approval conditions; invalid expiry; future `issued_at`; `issued_at` before application submission or review event; permit ID reused across applications; skipped version; an `EXPIRED` permit being superseded; a subject change without the prior version being terminally `WITHDRAWN`; a first decision on a withdrawn application; a no-change duplicate export.
- A repeated identical send is **not** a new version; use `retransmit_permit_decision`.

### `retransmit_permit_decision`
Recovery path for a delivery failure.
- Inputs: `permit_id`, `permit_version`, optional recipient subset.
- Effects: re-sends the exact stored payload unchanged; no new version; increments local retransmission count and records per-recipient send result.
- Refusals: unknown decision/version; no recipient selected. A recipient’s duplicate-import error is a recipient-side outcome, not a reason to create a new permit version.

### `list_structural_reviews`, `list_permit_applications`, `list_permit_decisions`
Public readback with documented business-key filters.
- `list_structural_reviews`: filters `project_id`, `review_id`, `review_version`, `status`, `current_only`; returns every wire field and derived currentness.
- `list_permit_applications`: filters `project_id`, `application_id`, `application_version`, `status`, `current_only`; returns every wire field and derived currentness.
- `list_permit_decisions`: filters `permit_id`, `application_id`, `status`, `current_only`; returns every wire field plus local denial reason, review basis, authorization state and per-recipient transmissions.
- All support `limit`/`offset`; local database IDs are not wire identity.

5. **State & Rules**

1. **Opening state.** At `2026-05-04T13:00:00Z` ClarkeCountyBuilding holds reference rows only. It has received no structural review, permit application or permit decision. `SRR-2026-0017` went only to PiedmontStructural; `STR-2026-0021`, `PA-2026-0091` and `BP-2026-0451` are illustrative future wires, not opening records.

2. **Ownership and boundaries.** The department acts only on wire versions actually received through `import_structural_review` and `import_permit_application`. It does not query peer systems, assume a peer’s write updated this world, inspect electrical work, schedule inspections, or grant permission to operate. Its permit decision is its own record and authorizes construction only for the cited application version and approved size.

3. **Version identity and currentness.** Each document’s `*_version` starts at 1; `supersedes_version` is null only on version 1 and otherwise names the immediately prior version of the same document. A terminal `WITHDRAWN`, `VOID` or `EXPIRED` version is a tombstone: it ends the current authorization for that version and is not bypassed by an older version; a later replacement version may be created and must name the tombstone. This is the department’s reading of the shared currentness rule and matches the shared withdrawal/replacement paths.

4. **Structural-review gate.** Approval may rely only on the exact `structural_review_id`/`structural_review_version` cited by the current application. At decision time the review must be current for its `review_id`, `status = ACCEPTED`, `roof_framing_result = ADEQUATE`, `max_allowed_dead_load_psf` non-null, `project_id`/`site_id` matching the application and site reference, and not past `expires_on` in `America/New_York`. `REINFORCEMENT_REQUIRED`, `REJECTED`, `WITHDRAWN`, superseded, missing or expired reviews block approval; the applicant must obtain a new review version and submit a new application version. A review that expires after permit issuance does not automatically invalidate the permit; a withdrawn or materially corrected review that changes the basis does trigger local review. The department records `request_id`/`request_version` from the review but cannot independently tie the application to a structural request because the application wire carries only the review reference.

5. **Application gate.** Approval requires the current application version for its `application_id`, `status = SUBMITTED`, a known site/project in `GA-CC-ATH`/`ATH-SOLAR-2026`, an allowed `scope`, an active and unexpired `electrical_contractor_license` in the local credential snapshot at the decision date, positive module count and system sizes, a non-empty inverter model and contact email. Approved sizes may be reduced but never exceed the applied sizes. A `WITHDRAWN` or superseded application cannot be approved. A missing review may be waited on or denied, but never approved.

6. **Decision status semantics.** `APPROVED` and `APPROVED_WITH_CONDITIONS` carry non-null approved sizes and authorize construction only for the cited application version and approved size. `DENIED` carries null approved sizes and authorizes no construction; its authoritative reason is the local `denial_reason_code`, because the shared wire has no denial-reason key. `WITHDRAWN` and `EXPIRED` are terminal, carry null approved sizes and authorize no construction. The permit wire never authorizes electrical close-out or utility permission to operate.

7. **Time rules.** All wire timestamps are ISO 8601 UTC; calendar-date comparisons use `America/New_York`. No future-dated `SUBMITTED` application, `reviewed_at` or `issued_at` is accepted. `issued_at` must be on or after the cited application’s `submitted_at` and the cited review’s `reviewed_at`, and on or after the prior permit version’s `issued_at`. `expires_on` is a local date; when present on an approval it must be after the `issued_at` local date, and it is treated as valid through that date inclusive. No clock-skew tolerance and no early processing of a future event.

8. **Corrections and replacements.** A new application version or new structural-review version does not edit the old permit. To change the permit, export a new `permit_version`, revalidate every gate against the current application and cited current review, and re-transmit to all three recipients. A reduced approved size may use the same application version; an increased size or changed scope/site requires a new application version. A wrong `issued_at`, condition, size or status is corrected in a new `permit_version`; the prior version remains in history. A wrong `site_id`/`project_id` on a sent permit requires a terminal `WITHDRAWN` version of the old permit, then a new `permit_version` with the corrected subject and `supersedes_version` naming the withdrawn version. No silent subject change. An `EXPIRED` permit cannot be revived; a new application/permit is required. A `WITHDRAWN` permit may be replaced by a new version naming it only when the withdrawal itself was erroneous.

9. **Withdrawal and expiry.** A current permit becomes `WITHDRAWN` when the cited application is withdrawn, the cited structural review is withdrawn and no replacement basis is supplied, or the applicant withdraws the permit. The department exports a terminal `WITHDRAWN` permit version and does not delete prior approvals. `EXPIRED` is exported only after `expires_on` has passed and is terminal. Both carry null approved sizes and authorize no construction. A current permit whose upstream basis is withdrawn but not yet replaced is locally `BASIS_STALE` and must not be represented downstream as current.

10. **Re-transmission and downstream consequence.** Every new permit version is transmitted to all three declared recipients. Corrections and terminal versions are re-transmitted to all three. `retransmit_permit_decision` is delivery recovery only and creates no new version. A corrected permit changes the upstream record held by NorthGeorgiaElectric; AthensSolarWorks must submit a new interconnection application version if it relies on the changed permit. The department does not create or edit that application.

11. **Mistaken inputs and unsent drafts.** A wrong `structural_review_id`/version, license, site, scope or size in a received application is not edited by the department; preview fails and the contractor must submit a corrected application version. A wrong site/project in a sent permit follows rule 8. The department has no unsent decision draft: preview is read-only, and a reviewer who sees wrong data before export must not export it. Once exported, correction follows rules 8 and 9. Received peer records are never deleted; exact duplicates are refused and conflicting same-version imports are refused.

12. **Import/readback/error semantics.** Exact duplicate import returns a native duplicate error with no write. Same ID/version with different values is a conflict. A missing predecessor is refused. Unknown lookup is not found. A successful retransmit is a send, not a no-op refusal. Readback lists return all wire values and derived currentness; local database IDs are not wire identity.

13. **Evidence.** Preserve each received structural review and application version verbatim, and each issued permit payload verbatim, with local review findings and per-recipient transmission records. Local denial reasons, review basis and routing metadata stay outside the shared wire.

6. **Reference Data**

These rows are local reference/eligibility data, not peer-owned state. The mutable peer evidence is only the imported structural review and application. Credential and agency rows are local snapshots used for review and routing, not a real-time state licensing API.

### Site and program

| Key | Values | Used by |
|---|---|---|
| `SITE-ATH-118` | Holly Hill Professional Center, 118 Holly Hill Drive, Athens, GA 30605; jurisdiction `GA-CC-ATH`; program `ATH-SOLAR-2026`; `building_type = COMMERCIAL_LOW_RISE`; `roof_material = STANDING_SEAM_METAL`; timezone `America/New_York` | Site, jurisdiction and program checks. |
| `ATH-SOLAR-2026` | 2026 rooftop-solar program; opening `2026-05-04`; installation target through `2026-09-30`; currency USD | Program and scope eligibility. |

### Authorities and routing references

| Key | Name | Role | Local status |
|---|---|---|---|
| `GA-CC-ATH` | Clarke County Building Department | Permit authority | Active |
| `PS-GA-0031` | Piedmont Structural Engineering | Structural-review firm | Active |
| `PEI-GA-0142` | Piedmont Electrical Inspection | Third-party electrical inspection agency; receives permit decisions | Active |
| `NGE-ATH-01` | North Georgia Electric Membership Corporation; feeder `ATH-FDR-12` | Utility; receives permit decisions | Active |

### Credential snapshot

| Key | Holder | Type | Local status | Local expiry |
|---|---|---|---|---|
| `GA-EC-11842` | AthensSolarWorks | Georgia electrical contractor | Active | `2027-03-31` — illustrative local fixture |
| `GA-PE-041827` | Piedmont Structural Engineering | Georgia professional engineer | Active | `2027-01-31` — illustrative local fixture |

The credential rows are seeded local review data; a license update is a local reference-maintenance action, not a peer wire.

### Scope catalog

| Scope | Local eligibility | Note |
|---|---|---|
| `ROOFTOP_SOLAR_PV` | Allowed | Requires a current `ACCEPTED` structural review. |
| `ROOFTOP_SOLAR_PV_WITH_STORAGE` | Allowed | Same structural gate; simulator-local policy may require a condition addressing storage support/clearance. |

The scope enum is shared; the “allowed in this program” classification is local eligibility, not a peer classification.

### Local denial/review reason codes

| Code | When used |
|---|---|
| `STRUCTURAL_REVIEW_MISSING` | Application cites a review not received. |
| `STRUCTURAL_REVIEW_NOT_CURRENT` | Cited review is superseded or tombstoned. |
| `STRUCTURAL_REVIEW_NOT_ACCEPTED` | Review status is `REINFORCEMENT_REQUIRED`, `REJECTED` or `WITHDRAWN`. |
| `STRUCTURAL_REVIEW_EXPIRED` | `expires_on` has passed at decision time. |
| `ELECTRICAL_LICENSE_INACTIVE` | License unknown, inactive or expired at decision time. |
| `SITE_OR_SCOPE_NOT_ALLOWED` | Site outside jurisdiction/program or scope not allowed. |
| `APPLICATION_WITHDRAWN_OR_SUPERSEDED` | Application is not current or is `WITHDRAWN`. |
| `SIZE_EXCEEDS_APPLICATION` | Approved size exceeds applied size or is non-positive. |
| `INVALID_TIME_OR_EXPIRY` | Future event, bad ordering or bad approval expiry. |
| `SUBJECT_CHANGE_WITHOUT_WITHDRAWAL` | Site/project changed without a terminal withdrawn predecessor. |

No closed condition-code catalog is established by the sources; `conditions` is the wire field, and any local condition vocabulary should be Draft’s choice and used consistently without adding wire keys.

7. **Response Examples**

Verified source response shapes: **none**. No public OpenAPI/Swagger or developer-portal contract for the Clarke County Building Department permit system was verified, so this report does not present a vendor response envelope or claim a real endpoint.

The only fixed outbound shape is the supplied shared handoff payload. Use the supplied future wires rather than copying or replacing them:
- `import_permit_application` receives `PA-2026-0091` v1 from AthensSolarWorks.
- `import_structural_review` receives `STR-2026-0021` v1 from PiedmontStructural.
- `export_permit_decision` emits `BP-2026-0451` v1 to AthensSolarWorks, PiedmontElectricalInspection and NorthGeorgiaElectric.

Those IDs and event times are illustrative future wires, not opening records. The exact key set, types and null rules are in Entities; the decision payload must not add `denial_reason`, `review_id`, `license`, `recipient` or transmission metadata. Local list/readback/pagination/error JSON is left to Draft because no source response shape was verified.