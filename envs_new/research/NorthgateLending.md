1. **Direction**  
NorthgateLending fills the lender-side gap in HarborviewBuild: the construction loan administrator’s certification-to-funding-authorization step, including the Draw 1 closing-policy / later prior-draw lien-status prerequisite and versioned revocation or reissue.

2. **Overview**  
NorthgateLending is the signed-in workspace of the construction loan administrator at Northgate Lending for the Harborview redevelopment. The operator imports Calloway Architects’ versioned certificate and Beacon Title’s versioned lien-status report, checks the Draw 1 closing title policy or the immediately preceding draw’s current CLEAR lien-status report, and exports a versioned funding authorization to Beacon Title. It does not disburse funds, receive remittances, issue lien waivers, or receive draw requests or pay applications; those are other members’ records and edges.

The closest verified product behavior is general construction-loan draw administration: Built’s public draw-management page describes draw-request status/action, budget tracking, and an authorize-draw-request step ([getbuilt.com](https://getbuilt.com/draw-management-lp/)); Rabbet’s public page describes reconciling pay applications and retainage and approving draws and disbursements with covenant checks ([rabbet.com](https://rabbet.com/lenders/solutions/draw-management)). Neither supplies a public REST/OpenAPI contract: the Built profile available here states that Built does not expose a public REST API or OpenAPI ([apis.io](https://apis.io/providers/built)), and Rabbet describes API integrations as custom, SOW-based projects with API review by request ([rabbet.com](https://rabbet.com/lenders/api-integration)). Accordingly, no vendor endpoint, API version, response envelope, pagination, or error shape is asserted; the wire contract below is the supplied HarborviewBuild contract, and local operations are simulator adaptations.

3. **Entities**  
All money fields are integer USD cents; all dates are `YYYY-MM-DD` evaluated in `America/Chicago`; all wire timestamps are ISO 8601 UTC. `prior_version` is an integer nullable exactly at version 1. Business IDs are project-scoped for `certificate_id`, `authorization_id`, and `report_id`.

- **CertificateVersion** — immutable received wire from CallowayArchitects. Fields: `certificate_id`, `certificate_version`, `prior_version`, `project_id`, `draw_id`, `draw_version`, `approved_completed_cents`, `retainage_cents`, `certified_amount_cents`, `reduction_cents`, `reduction_reason` (null exactly when `reduction_cents` is 0), `status` (`CERTIFIED`, `CERTIFIED_AS_REDUCED`, `REJECTED`), `certified_at`. Local readback flags `is_current` and `received_at` are not wire fields. Highest version per `certificate_id` is current; every version is retained. A `REJECTED` certificate is terminal for that `certificate_id`. The certificate is not payment and does not include draw-request or application details.

- **LienStatusReportVersion** — immutable received wire from BeaconTitle. Fields: `report_id`, `report_version`, `prior_version`, `project_id`, `draw_id`, `draw_version`, `waivers_received` (array of objects with `contract_id`, `waiver_id`, `waiver_version`, `amount_cents`), `open_lien_count` (integer >= 0), `report_date`, `status` (`CLEAR`, `EXCEPTIONS`), `issued_at`. Highest version per `report_id` is current. Reports are not terminal: a higher version supersedes a lower one, including a status change. Local `is_current` and `received_at` are not wire fields.

- **FundingAuthorizationVersion** — immutable exported wire to BeaconTitle. Fields: `authorization_id`, `authorization_version`, `prior_version`, `project_id`, `draw_id`, `draw_version`, `certificate_id`, `certificate_version`, `amount_cents`, `payee_party_id`, `status` (`AUTHORIZED`, `REVOKED`), `authorized_at`. Highest version per `authorization_id` is current; `REVOKED` is terminal for that business ID. Local `exported_at` and `is_current` are not wire fields.

- **AuthorizationBasis** — local, non-wire evidence snapshot attached to a prepared/exported authorization version. Fields: `prerequisite_type` (`CLOSING_POLICY` for Draw 1, `PRIOR_LIEN_STATUS` for Draw 2 onward), `closing_policy_id` nullable, `prior_draw_id` nullable, `prior_report_id` nullable, `prior_report_version` nullable, `checked_at`, `stale_reason` nullable. This is how Northgate maintains the current certificate/lien prerequisite without adding a report or policy field to the funding-authorization wire.

- **DrawScheduleEntry** — static reference record: `draw_id`, `sequence` 1–14, `period_start`, `period_end`, `pay_app_due_at` (5:00 p.m. Central on the last day of the billing period, stored as UTC). Used to validate a draw and to identify the immediately preceding draw; Northgate has no stated late-authorization cutoff.

- **Static reference records** — project/site, parties, contracts, retainage rate, closing title policy, and draw schedule. These are lookup records, not peer-owned wires. See Reference Data.

- **Local authorization draft** — unsent working record mirroring the wire fields plus `AuthorizationBasis` and `prepared_at`. It is discardable and invisible to BeaconTitle; it has no wire version history until exported.

4. **Tools**  
Only the three shared edge operations have fixed names and payloads. Other capability labels below are illustrative; Draft chooses local names, signatures, filters, and response envelopes. All operations refer to the records, constraints, and handoffs already defined here.

- **`import_certificate`** — receives exactly the supplied certificate payload. Stores every received version immutably, recalculates currentness, and validates wire shape, enums, nullability, project/draw existence, and version arithmetic (`prior_version` null exactly at version 1, otherwise version − 1). It does not require the prior version to have already arrived: a higher version may arrive first and be current; a later lower version is retained but never becomes current. An exact duplicate returns a native error without writing. A same-ID/same-version payload that conflicts with the stored version is refused as an integrity error, never overwritten. It does not verify the architect’s site observation or the draw request’s current version, which Northgate does not hold.

- **`import_lien_status`** — receives exactly the supplied lien-status payload. Stores every report version immutably, recalculates currentness, and validates the array element shape, integer `open_lien_count >= 0`, status enum, project/draw existence, and version arithmetic. Exact duplicate returns a native error without writing. A later lower version is stored but does not become current. It does not re-derive waiver completeness or the 30-day lien period, and it does not treat `open_lien_count` as an independent gate beyond the reported `status`.

- **`export_funding_authorization`** — sends the current unsent draft as the fixed funding-authorization wire to BeaconTitle. Before writing, it revalidates that the draft is the next unsent version, the selected certificate version is still current and has status `CERTIFIED` or `CERTIFIED_AS_REDUCED`, the Draw 1 closing policy or Draw 2+ prior-draw CLEAR report is still satisfied, `amount_cents` equals the certificate’s `certified_amount_cents`, `payee_party_id` is `GC-001`, and `authorized_at` is not before the evidence or after the simulator’s current time. Success creates an immutable wire version and consumes the draft. A stale basis, terminal authorization ID, already-exported draft, or invalid reference is refused.

- **Readiness / preview operation** — read-only. Given a `draw_id` or a certificate reference, returns whether authorization is possible, blocking reasons, the amount and payee that would be used, the prerequisite evidence (policy ID or prior report ID/version/status), and the current authorization if any. It writes nothing.

- **Prepare authorization operation** — creates an unsent draft for a current certificate. A new authorization gets version 1 with `prior_version` null; a reissue uses the existing `authorization_id` and the next version. The amount and payee are derived, not operator-editable; the operation snapshots `AuthorizationBasis` and refuses ineligible, stale, or terminal cases. It does not send the wire.

- **Prepare revocation operation** — creates a higher-version `REVOKED` draft for a current exported `AUTHORIZED` record when its certificate or prior-lien basis has failed, or when the authorization was issued against a wrong project/draw/payee reference. It preserves the authorization’s amount and certificate references, treats `REVOKED` as terminal, and records any revocation time/reason only in local audit, because the fixed wire has no revocation timestamp field. A draft that has never been exported should normally be discarded instead.

- **Discard draft operation** — removes an unsent local draft without changing any received or exported wire. If the discarded draft was version 1, the `authorization_id` may be reused; if a prior version was exported, the last exported version remains current.

- **Certificate readback** — filter by `certificate_id`, `draw_id`, `status`, or `current_only`; return every wire field plus currentness and receipt audit. No deletes.

- **Lien-status readback** — filter by `report_id`, `draw_id`, `status`, or `current_only`; return every wire field, the full `waivers_received` array, and currentness. No deletes.

- **Funding-authorization readback** — filter by `authorization_id`, `draw_id`, `certificate_id`, `status`, or `current_only`; return every wire field plus currentness, local basis, export audit, and any stale flag/reason.

- **Reference-data readback** — return the static project, site, party, contract, retainage, closing-policy, and draw-schedule records needed to validate and contextualize authorization.

5. **State & Rules**

**Opening state.** At `2026-07-01T14:00:00Z` Northgate holds static reference data and an empty certificate/lien-status inbox and an empty authorization outbox. No `CertificateVersion`, `LienStatusReportVersion`, or `FundingAuthorizationVersion` exists. The only shared operational record, `PA-2026-001` v1, is on the RidgeMechanical → LakesideBuilders edge and is not visible to Northgate. The future `CERT-2026-001`, `FA-2026-001`, and `LSR-2026-001` IDs are illustrative, not seeded records or reference rows. No draw request, certificate, funding authorization, disbursement, remittance, waiver, or lien-status report has been sent.

**Currentness and immutability.** For each business ID, the highest version received is current; lower versions are retained for audit and never become current, even if they arrive later or carry equal timestamps. The recipient does not require contiguous receipt: a version 3 may arrive before version 2, and version 3 remains current when version 2 later arrives. `prior_version` must be null at version 1 and otherwise the immediately preceding version number. Exact duplicates return a native error without writing; conflicting same-version payloads are refused, not treated as corrections. There is no delete of a received or exported wire. Lien-status reports are non-terminal and are superseded by higher versions; certificates with `REJECTED` and authorizations with `REVOKED` are terminal for that business ID.

**Certificate eligibility and amount.** Authorization is against one explicit current certificate version. The certificate must have `project_id = HRB-2026` and a `draw_id` present in the draw schedule. Its status must be `CERTIFIED` or `CERTIFIED_AS_REDUCED`; `REJECTED` blocks authorization and is terminal for that certificate ID. The authorization amount is exactly the certificate’s `certified_amount_cents`; Northgate has no independent reduction authority in this scope. The payee is exactly `GC-001`. Northgate may check that `certified_amount_cents = approved_completed_cents − retainage_cents` and that the reduction/status fields are mutually consistent with the brief’s full/reduced/rejected model. It does not recompute the 5% retainage because the brief does not state a rounding rule for fractional cents. It does not verify the architect’s site observation or whether the certificate references the highest draw-request version; those are Calloway-owned prerequisites. `draw_version` is carried through exactly as received; Northgate cannot verify it is current because it does not receive draw requests.

**Lien prerequisite.** For a draw with schedule sequence 1, the prerequisite is the existence of closing title policy `TL-2026-0001` for `HRB-2026`; no lien-status report is required for Draw 1. For sequence 2 and later, the current (highest-version) lien-status report for the immediately preceding draw must exist, belong to the same project, and have `status = CLEAR`. A missing report, an `EXCEPTIONS` report, a report for the wrong draw, or an unknown prior draw blocks authorization. Only the immediately preceding draw is checked; the rule is not cumulative across earlier draws. `open_lien_count` and the waiver array are preserved and displayed, but the brief fixes `status = CLEAR` as the gating value, not a separate zero-open-lien rule. The report may arrive before or after the certificate; readiness is evaluated at prepare and again at export. Northgate does not re-derive the title agent’s waiver completeness or 30-day lien-period decision.

**Temporal rules.** `authorized_at` is an ISO 8601 UTC event timestamp. It must not precede `certified_at` of the certificate being authorized, nor `issued_at` of the prior-draw lien-status report for Draw 2 onward, and it must not be later than the simulator’s current time. No clock skew, future-event tolerance, or backdating is implied. The opening current time is `2026-07-01T14:00:00Z`; later events must be processed through the normal workflow/time advance, not by treating a future example as already occurred. The pay-application due time is reference data for the draw schedule; the brief states no late-authorization cutoff for Northgate, so do not reject an otherwise valid authorization solely because the pay-application deadline passed.

**Authorization versioning and reissue.** A first authorization for a draw uses a new `authorization_id`, version 1, `prior_version` null. The same authorization ID keeps its identity for amount corrections, status corrections short of terminal revocation, and event-timestamp corrections. When the architect reissues the same `certificate_id` at a higher `certificate_version`, or reissues the draw request and the certificate’s `draw_version` changes, Northgate reissues the authorization at a higher version with the new certificate/draw references and the newly derived amount. A certificate version change makes the prior authorization stale even if the amount is unchanged, because the shared version rule requires the dependent record to be reissued when its explicit upstream reference changes. If the certificate is reissued as `REJECTED`, the authorization must be revoked. If the certificate is replaced under a new `certificate_id`, or the authorization itself names the wrong project, draw, certificate, or payee, the existing authorization cannot be repaired by changing that reference in a higher `AUTHORIZED` version; it must be revoked to terminal status and a new authorization ID issued. A mistyped `authorized_at` is the exception: it is repaired by a higher version of the same authorization ID carrying the corrected value, with the certificate/draw references and amount unchanged, and with the corrected time revalidated against the evidence.

**Staleness and later evidence.** A funding authorization is stale if its referenced certificate version is no longer current, if for Draw 2 onward the prior draw’s current lien-status report is no longer `CLEAR`, or if a corrected certificate/report timestamp makes the authorization appear to precede its evidence. Readback must expose the stale condition and reason; export refuses a stale draft. For Draw 2 onward, a higher-version prior-draw report that remains `CLEAR` confirms the same prerequisite and does not require a new authorization wire solely because the report version changed; refresh the local basis to the current report version. A higher-version report that becomes `EXCEPTIONS` makes the authorization stale and requires revocation. Once revoked, a later CLEAR report does not revive the authorization ID; a new authorization ID is required.

**Revocation and correction paths.** `REVOKED` is terminal for the authorization ID and no higher version may follow. The `REVOKED` wire preserves the amount and certificate/draw references of the authorization being reversed; the fixed payload has no separate revocation timestamp, so revocation time and reason stay in local audit rather than being added to the wire. A written authorization can never be deleted. A replacement funding decision after revocation uses a new `authorization_id` with version 1 and `prior_version` null. A draft discarded before export has no wire effect and, if version 1, its ID may be reused.

**Readback and scope boundaries.** All received and exported wire values are retained and readable through the lookup arguments above. Northgate never edits a received certificate or lien-status wire and never assumes another member’s write has changed its world. It does not record disbursements, remittances, lien waivers, or lien-status issuance; it only receives certificates/reports and exports funding authorizations. The funding-authorization wire must not be extended with `lien_report_id`, `closing_policy_id`, basis notes, or audit metadata.

**Brief/source conflicts and unresolved points.** The brief says “Construction season May 2026 through June 2027; 14 monthly draws,” while the only fixed operational billing period is June 2026 and the supplied future draw example uses `DRW-2026-001` for June 2026. The full 14-period mapping is therefore not unambiguous. Northgate’s rules depend on draw sequence order, not the final month; Draft should preserve the opening June period and seed the schedule consistently, treating the May start as season context rather than a fixed first billing period. The brief does not fix how multiple certificate or report business IDs for the same draw are designated, how `open_lien_count` relates to `CLEAR`, the rounding rule for recalculating 5% retainage on arbitrary cents, or the `amount_cents` semantics of a `REVOKED` version; the recommendations above are explicit simulator choices. No public vendor API specification was found, so API-level details remain unknown rather than substituted.

6. **Reference Data**

**Project / site**

| project_id | project_name | site_id | site_address | time_zone | currency | retainage_bps |
|---|---|---|---|---|---|---|
| HRB-2026 | Harborview | SITE-001 | 400 Quarry Street, Duluth, Minnesota, United States | America/Chicago | USD | 500 |

**Parties**

| party_id | name | role |
|---|---|---|
| OWN-001 | Harborview Partners LLC | Owner |
| GC-001 | Lakeside Builders Inc | General contractor; fixed funding payee |
| SUB-001 | Ridge Mechanical Inc | Mechanical subcontractor |
| AR-001 | Calloway Architects PA | Architect of record |
| LN-001 | Northgate Lending | Construction lender; workspace operator |
| TI-001 | Beacon Title & Escrow | Title agent and disbursing agent |

**Contracts**

| contract_id | project_id | party_id | type | contract_sum_cents | retainage_bps |
|---|---|---|---|---:|---:|
| GMP-2026-001 | HRB-2026 | GC-001 | GMP | 2,840,000,000 | 500 |
| SC-2026-017 | HRB-2026 | SUB-001 | Subcontract | 485,000,000 | 500 |

The brief says Northgate needs contract IDs, schedules of values, and the retainage rate. Only the contract IDs, sums, and 5% rate are fixed; schedule-of-values line detail is not supplied. Northgate uses contract references for context and validates its authorization against the certificate’s net amount, not by re-pricing the schedule of values.

**Draw schedule (representative; 14 monthly entries required)**

| draw_id | sequence | period_start | period_end | pay_app_due_at |
|---|---:|---|---|---|
| DRW-2026-001 | 1 | 2026-06-01 | 2026-06-30 | 2026-06-30T22:00:00Z |
| DRW-2026-002 | 2 | 2026-07-01 | 2026-07-31 | 2026-07-31T22:00:00Z |

The opening June 2026 billing period and the supplied future draw example point to Draw 1 beginning in June 2026. The full 14-period mapping should be seeded consistently with the opening and used only for draw validity and immediately-preceding-draw lookup.

**Closing title policy**

| policy_id | project_id | type | prerequisite_for |
|---|---|---|---|
| TL-2026-0001 | HRB-2026 | Closing title policy | Draw 1 / sequence 1 |

The brief fixes the policy ID and its role as the Draw 1 lien prerequisite. No status, expiry, amount, or amendment workflow is fixed; existence for the project is the prerequisite. Do not invent an expiry rule or substitute a lien-status report for Draw 1.

**Static vs. peer-owned records.** The project, site, parties, contracts, retainage rate, closing policy, and draw schedule are static lookups. Certificates and lien-status reports are mutable peer-owned operational records and may arrive only through their import tools, not as seeded reference rows. `CERT-2026-001`, `FA-2026-001`, `LSR-2026-001`, and other future wire IDs are not reference data at opening.

7. **Response Examples**  
No verified vendor response shapes exist for this workflow. Built and Rabbet do not publish a public REST/OpenAPI contract accessible here, so endpoint names, response envelopes, pagination, and native error bodies remain unknown and must not be invented as vendor behavior. The fixed certificate, funding-authorization, and lien-status payloads in the supplied shared contract are the authoritative wire examples; this report refers to them rather than reproducing or replacing them. The certificate, authorization, and lien-status examples are future illustrative records, not opening events. Local readback/list JSON, pagination, validation errors, duplicate-import errors, and export refusals are simulator-local and left to Draft. Do not add a lien-report reference, closing-policy ID, basis snapshot, or revocation timestamp to the funding-authorization wire.