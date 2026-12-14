1. **Direction** — `AccessGate`: a security duty officer's authorization-and-clearance console for one live production incident — verifying a responder's on-call identity, checking standing permission for a production scope, issuing/extending/revoking time-bounded break-glass remediation grants, and quarantining, rate-capping or reinstating a merchant API client principal. It fills the "who is allowed to touch production, how long, and what do we do about the abusive caller" gap that IncidentHub (case state), ForensicBox (files), TelemetryCalc (numbers) and AlertBridge (messages) all depend on but none owns.

2. **Overview** — One signed-in CascadePay security duty officer works `INC-2026-0720-01` on `checkout-edge` in cluster `usw2-prod-01`, nine minutes after routing bundle `CFG-2026-0720A` rolled out at 08:42 PDT. Two connected workflows: (a) *remediation authorization* — verify the paged diagnostics engineer's on-call identity challenge, check their standing permission for the cluster, and issue a scoped, time-bounded break-glass grant whose reference is the only thing ForensicBox may cite for a production config write; (b) *principal containment* — read the standing of merchant integration principal `MRC-API-0419` (Harborline Wholesale, Enterprise) and quarantine or rate-cap it, then reinstate it if a late telemetry batch moves attribution. Scope exclusions: AccessGate does not page or message anyone, does not read or write diagnostic files, does not compute SLA credits, and does not manage incident state — it only records identity verification, authorization, principal standing and grant standing.

   **Source basis and limitation.** No single commercial product exposes this exact console. The member is a *simulator-local composition* of documented primitives, each used for the semantics it genuinely documents: Okta Factors API (`POST /api/v1/users/{userId}/factors/{factorId}/verify`, `factorResult` vocabulary) for an identity challenge; PagerDuty On-Calls API (`GET /oncalls`) for "is this person on call for this scope now"; AWS IAM Policy Simulator (`SimulatePrincipalPolicy`, `EvaluationResults[].EvalDecision` = `allowed|explicitDeny|implicitDeny`) for a standing-permission decision; AWS STS `AssumeRole` `DurationSeconds` bounds (900–43200, default 3600) and Google Cloud Privileged Access Manager v1 grants (`requestedDuration`, entitlement `maxRequestDuration`, `state`, `timeline`) for time-bounded scoped elevated access; Kong Admin API consumer-scoped `rate-limiting` plugin (`minute`/`hour`, `limit_by: consumer`) and `request-termination` plugin (`status_code: 403`) for rate-capping vs quarantining one API consumer. Grant references, verification records, containment records and state names below are AccessGate-local adaptations, **not** vendor objects; where a vendor's exact field or enumeration is uncertain it is flagged. The composition is a design choice, not a claim that any one provider offers this workflow.

3. **Entities** — Six records. ID formats, status catalogs not listed here, and list/pagination envelopes are left to Draft.

   - **Responder** — a CascadePay engineer known to the security roster. Fields: `responder_ref` (business key, e.g. `RSP-0031`), display name, team (`Diagnostics`, `SRE`, `Platform`), `on_call_shift` {schedule name, `start`, `end` as UTC instants, clusters covered}, duty status (`ACTIVE` | `SUSPENDED`), challenge channel descriptor (registered device / callback number ending). Seeded roster/reference data; duty status is mutable only through the roster, never as a side effect of verification. Only an `ACTIVE` responder on a shift covering the current instant may be verified.
   - **ClearanceVerification** — one attempt to prove a responder's on-call identity for a specific incident and cluster. Fields: `verification_ref`, `responder_ref`, `incident_ref` (opaque business key such as `INC-2026-0720-01`, recorded verbatim), `cluster_ref`, `challenge_method` (`ONCALL_CALLBACK` | `PUSH_APPROVAL` | `TOTP`), `challenge_issued_at`, `attempt_count`, `result` (`VERIFIED` | `FAILED` | `EXPIRED`), `verified_at`, `expires_at`, `failure_reason`. Grounded in Okta's factor-verification result vocabulary (a verification is a discrete attempt with its own outcome, not a standing property of the user).
   - **StandingPermission** — reference data: what a responder is already entitled to before any break-glass grant. Fields: `responder_ref`, `cluster_ref`, `service_ref` (or `*`), allowed `path_prefixes` (absolute directories), permitted `remediation_scope` codes from the closed catalog, `max_grant_duration_seconds`, `requires_clearance` (always `true` for write scopes here). Deny-by-default: absence of a row is a denial, never an implicit allow.
   - **RemediationGrant** — the break-glass record. Fields: `grant_ref` (the only value ForensicBox may cite), `responder_ref`, `verification_ref`, `incident_ref`, `cluster_ref`, `service_ref`, `path_scopes` (non-empty list of absolute path prefixes), `scope_codes`, `granted_duration_seconds`, `granted_at`, `expires_at`, `extension_count`, `total_granted_seconds`, `state` (`ACTIVE` | `REVOKED` | `EXPIRED`), `revoked_at`, `revocation_reason`, `basis` (free-text justification naming the incident and suspected change). A grant is scoped to exactly one cluster and one service; widening is refused, not adjusted.
   - **ApiPrincipal** — an external merchant API client principal that presents credentials to `checkout-edge`. Fields: `principal_ref` (e.g. `MRC-API-0419`), merchant account name, merchant tier (`Enterprise`, `Growth`, `Standard` — closed catalog), `standing` (`ACTIVE` | `RATE_CAPPED` | `QUARANTINED`), `active_containment_ref` (null when `ACTIVE`), `observed_requests_per_minute` (context only, not authoritative). Ownership: AccessGate is the authoritative record for standing; peers may cite it and may not change it. Opening state: `MRC-API-0419` is `ACTIVE` — nothing was contained at 09:00 local.
   - **ContainmentAction** — immutable containment history per principal. Fields: `containment_ref`, `principal_ref`, `incident_ref`, `action` (`QUARANTINE` | `RATE_CAP`), `rate_cap_per_minute` (required and positive iff `action = RATE_CAP`; must be absent for `QUARANTINE`), `effective_at`, `reason`, `applied_at`, `status` (`ACTIVE` | `REINSTATED` | `SUPERSEDED`), `reinstated_at`, `reinstatement_reason`, `superseded_by`. Reinstatement closes an action; it never deletes it.

4. **Tools** — the required capabilities, their documented grounding, and operation-specific inputs/effects/refusals. Names, argument spellings and response envelopes are Draft's; shared record fields are defined in §3 and rules in §5 and are not repeated here.

   *Discovery / read (needed to obtain a valid identifier before any write)*
   - **Roster lookup** — find a responder by name/team/on-call window; returns roster rows including shift coverage and duty status. Grounded in PagerDuty `GET /oncalls` (user reference, schedule, escalation policy, `start`/`end`). Needed because a page identifies a person, not an internal key.
   - **Principal lookup** — find an API principal by merchant name, tier or `principal_ref`; returns the ApiPrincipal record with current standing and active containment. Needed before containment (right principal) and after (citation for AlertBridge).
   - **Read verification** — return one verification record and its current effective result (an `expires_at` in the past reads as `EXPIRED` without a write).
   - **Read grant** — return one `grant_ref` with state and `expires_at`; this is how the officer confirms the exact reference, cluster, path scopes and expiry window to hand to ForensicBox, and how standing is re-verified before the commander resolves.
   - **List grants / list containment actions** — filtered by incident, responder, cluster or principal; supports "what is still open on this incident" before resolution and revocation.
   - **Compile authorization record for an incident** — a read-model over locally held records for one `incident_ref`: verification(s) and their outcomes, permissions consulted, grants and current state, containment actions and current standing. This is the artifact the officer cites to AlertBridge (containment action, start time, grant standing) and to the commander (nothing left open). It is generated from records, not stored as a new source of truth.

   *Identity and authorization*
   - **Verify responder clearance** — inputs: `responder_ref` (from roster lookup), `incident_ref`, `cluster_ref`, `challenge_method`, and the challenge response the responder supplies through the recorded channel. Preconditions: responder `ACTIVE` and on call for the requested cluster at the current instant. Effects: creates a ClearanceVerification with `result` and, on success, `expires_at`; wrong response increments `attempt_count` and after the allowed attempts the attempt is terminal `FAILED`. Refusals: unknown responder; not on call for that cluster/window; suspended; cluster not in a known cluster catalog; challenge response mismatch; challenge already expired. A `FAILED` verification must never satisfy a grant precondition; recovery is a fresh verification attempt (new challenge).
   - **Check access permission** — inputs: `responder_ref`, `cluster_ref`, `service_ref`, requested `path_prefixes`, requested `scope_codes`. Returns, per requested scope/resource, a decision of `allowed` / `explicit_deny` / `implicit_deny` (AWS Policy Simulator vocabulary) plus the matched permission row (or none) and the applicable `max_grant_duration_seconds`. Read-only: it never creates authorization, and `allowed` is only a precondition, not a grant.

   *Grants*
   - **Grant remediation access** — inputs: `responder_ref`, `verification_ref`, `incident_ref`, `cluster_ref`, `service_ref`, `path_scopes`, `scope_codes`, `requested_duration_seconds`, `basis`. Preconditions and refusals are in §5. Effect: creates a RemediationGrant in state `ACTIVE` with `expires_at = granted_at + duration`, returns the `grant_ref` and the full scope window for handoff.
   - **Extend remediation access** — inputs: `grant_ref`, additional seconds, reason. Preconditions: grant `ACTIVE` and not past `expires_at` at the current instant; a still-valid verification (or a fresh verification for the same responder/cluster); resulting `total_granted_seconds` within the cap. Effect: new `expires_at`, `extension_count + 1`; path scope and cluster are never widened by extension — a wider scope needs a new grant.
   - **Revoke remediation access** — inputs: `grant_ref`, reason. Effect: `state = REVOKED`, `revoked_at`, reason recorded; revocation is immediate and terminal for that reference, so later writes citing it must be refused, and resuming work requires a new verification and a new grant. Revoking an already `REVOKED`/`EXPIRED` grant is a no-op that reports the existing state rather than creating a second record.

   *Principal containment*
   - **Quarantine / rate-cap API principal** — inputs: `principal_ref`, `incident_ref`, `action` (`QUARANTINE` | `RATE_CAP`), `rate_cap_per_minute` (iff `RATE_CAP`), `reason`, optional observed evidence note. Preconditions: principal exists and is not already contained by an `ACTIVE` action of the same effect; the action requires a stated basis and the incident business key. Effects: creates a ContainmentAction with `effective_at` and sets `ApiPrincipal.standing` (`QUARANTINED` / `RATE_CAPPED`) with `active_containment_ref`; returns `containment_ref`, action, `effective_at`. Refusals: unknown principal; `RATE_CAP` without a positive per-minute value; `QUARANTINE` carrying a rate value; duplicate containment on an already-containing action (the existing action is reported instead).
   - **Reinstate API principal** — inputs: `principal_ref`, `containment_ref` being reversed, `incident_ref`, `reinstatement_reason` (must state the revised attribution or evidence, e.g. a superseding TelemetryCalc calculation reference that moves the burst off this principal). Effects: closes the action (`REINSTATED`, `reinstated_at`, reason), clears `active_containment_ref`, sets standing `ACTIVE`. Refusals: no active containment; mismatched `containment_ref`; missing reason. Does not combine with quarantining the corrected principal in one call — that is a second containment action.

   **Cross-call guidelines**
   1. *Verify → check → grant* in that order, for the same responder and cluster; a grant must name a `VERIFIED` verification that is not yet expired at decision time. A page or acknowledgement is evidence of who to verify, never authorization.
   2. The `grant_ref`, cluster, path scopes and `expires_at` are the whole handoff to ForensicBox; the officer must read them back from the grant record before communicating them, and must not paraphrase a broader scope than recorded.
   3. Containment facts handed to AlertBridge are the `containment_ref`, action, `effective_at` and current standing — all re-readable; AlertBridge may cite them but cannot widen or reverse them.
   4. Resolution closes access: when the commander's resolution is being recorded, no grant may remain `ACTIVE` for that incident; a revoked or expired grant is not reopened — later remediation re-runs verification and issues a new grant.

5. **State & Rules** — each rule once; sourced rules are labelled, simulator choices are labelled, unknowns are marked.

   - **Time basis (shared fact).** Default current instant is `2026-07-20T16:00:00Z` = 09:00 PDT (`America/Los_Angeles`, UTC-7), USD. All `granted_at`/`expires_at`/`effective_at` values are UTC instants; local display is PDT. Effective state is computed against the current instant on read: a grant past `expires_at` reads `EXPIRED` even if no revocation occurred; a verification past `expires_at` reads `EXPIRED` and cannot support a new grant or extension.
   - **Opening state (shared fact).** Nothing is mitigated, authorized or contained at 09:00 local. Therefore at opening: no ClearanceVerification exists, no RemediationGrant exists, `MRC-API-0419` is `ACTIVE`, and no ContainmentAction exists. Every grant/verification/containment record in any later example is created only through a tool call at or after `16:00Z`.
   - **Deny by default (sourced pattern: AWS IAM evaluation semantics applied locally).** A permission decision is `allowed` only when a StandingPermission row covers the requested cluster, service and *every* requested path prefix; a matched row with an excluding statement yields `explicit_deny`; no matching row yields `implicit_deny`. `implicit_deny` is not escalated to `allowed` by a grant request.
   - **Grant preconditions (simulator choices constrained by sourced bounds).** All must hold or the grant is refused with the specific failing condition: verification `VERIFIED` and unexpired; `verification.responder_ref == grant responder`; `verification.cluster_ref == grant cluster`; permission decision `allowed` for every path scope; `requested_duration_seconds` ≥ 900 and ≤ the smaller of the permission's `max_grant_duration_seconds` and the per-incident cap; exactly one cluster and one service per grant; non-empty `path_scopes` and `basis`. Duration bounds mirror AWS STS `DurationSeconds` (900–43200, default 3600); the per-incident break-glass cap is a **local policy** — proposed default 1 hour per grant, 4 hours total per incident for a SEV-2 production fix — and must be stated in the tool description rather than left implicit.
   - **Path-scope containment.** `path_scopes` must be absolute prefixes inside the permission's allowed prefixes and inside the incident's captured tree (e.g. `/incidents/2026-07-20/usw2-prod-01/config/`). A request for a sibling directory on another cluster, another service root, or a prefix broad enough to cover other incidents is refused with the offending prefix named — never quietly narrowed. Read-only inspection needs no grant; only writes do.
   - **Extension is not widening.** Extension requires an `ACTIVE`, unexpired grant and either an unexpired verification or a fresh one for the same responder and cluster (re-authentication before re-authorizing — the analog of a lapsed MFA window). Extension may not change `path_scopes`, `cluster_ref`, or `service_ref`; total granted time may not exceed the cap. Rationale mirrored from GCP PAM's entitlement `maxRequestDuration` cap on a grant's `requestedDuration`.
   - **Revocation is terminal.** A revoked grant cannot be reactivated, extended, or cited for writes; the recovery path after revocation is a new verification plus a new grant (this is the brief's alternate path after a failed patch and a lost grant). Revocation needs a reason and is recorded with `revoked_at`; it does not delete the record, because the authorization record must still show what was open.
   - **Containment is an officer action, not a responder action.** Interpretation note (brief): the guidance's "verify the responder before any engineer can write or patch … or quarantine an external API principal" is read as *the officer is the authority for containment*; containment therefore requires the incident business key and a stated basis but **does not** require a responder clearance, since the officer acts on their own authority. The clearance precondition binds the remediation-write grant that ForensicBox cites. Flagged for Draft so the tool descriptions state the gate explicitly.
   - **Containment scope and reversal.** A principal carries at most one `ACTIVE` containment action; containment is effective immediately (`effective_at` = decision time, next-instant policy effect) and AccessGate records standing only — it does not enforce at the gateway, and it must not claim enforcement. Reinstatement requires a stated revised basis, closes exactly the cited action, and preserves the original action and timestamps in history. Misattribution (`MRC-API-0419` wrongly blamed) is handled by reinstate + a new containment on the corrected principal, not by editing the first record. An attempted duplicate containment of the same principal returns the existing action rather than stacking records.
   - **Mistaken-input and correction coverage.** Mistaken responder (challenge mismatch, attempt limit reached) → verification `FAILED`, no grant possible, fresh attempt with a new challenge; mistaken cluster or service → permission `implicit_deny`, refused with the requested scope restated; over-broad path → refused with the offending prefix; wrong duration → refused with the allowed band; grant issued to the wrong responder — if not yet used it is revoked with the reason recorded, and a correct grant issued after re-verification. Unsent/failed attempts are genuine states (a `FAILED` verification, a refused grant request) that exist without any downstream export; nothing is dispatched by AccessGate.
   - **Cross-member boundary rules.** `incident_ref` is an opaque business key supplied by IncidentHub and recorded verbatim; AccessGate cannot validate incident state or severity and must not refuse a grant for "unknown incident" beyond format checks. Conversely, AccessGate owns the `grant_ref` ForensicBox cites, the standing AlertBridge may quote, and the containment record the commander links — peers must not restate them as their own. Grant issuance is never triggered by a page: the page only identifies the person to verify (AlertBridge → AccessGate boundary).
   - **Unknowns.** Exact vendor max-duration defaults vary by product and edition; the 1h/4h figures are local policy. Whether containment should also auto-expire at incident resolution is not fixed by the brief — Draft should either leave containment open until explicitly reinstated or state an explicit decision; do not silently auto-reinstate.

6. **Reference Data** — lookups required before the writes above; representative entries only, not a closed fixture database.

   - **Clusters**: `usw2-prod-01` (production, us-west-2, the incident cluster), `usw1-prod-01` (production, other region — used to prove path/cluster scoping refusals), `usw2-stg-01` (staging, not eligible for production break-glass).
   - **Services**: `checkout-edge` (incident service), `auth-service`, `ledger-service` (present so a request for another service is refusable).
   - **Responder roster** (2–4 rows): the on-call Diagnostics engineer covering `usw2-prod-01` 2026-07-20 08:00–20:00 PDT (the person AlertBridge pages; the specific name is a scenario choice not fixed by shared facts — Draft should choose one and must not imply AccessGate read AlertBridge's page); one SRE responder without `PROD_CONFIG_WRITE` on `checkout-edge` (used to demonstrate `implicit_deny`); one `SUSPENDED` responder (used to demonstrate a verification refusal).
   - **Remediation scope catalog** (closed): `LOG_READ`, `CONFIG_WRITE`, `SERVICE_RESTART`, `TRAFFIC_SHIFT`, `PRINCIPAL_CONTAINMENT` — with `CONFIG_WRITE` the only one that authorizes a ForensicBox config patch, and `PRINCIPAL_CONTAINMENT` reserved for the officer's own containment authority (not grantable to a responder).
   - **Standing permissions**: the diagnostics responder holds `LOG_READ` on `/incidents/2026-07-20/usw2-prod-01/` and `CONFIG_WRITE` on `/incidents/2026-07-20/usw2-prod-01/config/` for `checkout-edge`, `max_grant_duration_seconds` 14400, `requires_clearance: true`.
   - **Merchant tiers** (closed): `Enterprise`, `Growth`, `Standard`.
   - **API principals**: `MRC-API-0419` — Harborline Wholesale, `Enterprise`, `ACTIVE` at opening, observed ~burst rate recorded as context; at least one unrelated principal (e.g. `MRC-API-0287`, another merchant) so a wrong-principal containment is demonstrably avoidable and correctable.
   - **Containment modes** (closed): `QUARANTINE` (all requests from the principal refused), `RATE_CAP` (`rate_cap_per_minute` integer > 0). Rate units are requests per minute, matching the gateway's per-consumer rate-limit configuration surface; notes carrying `rps` must be converted or labelled — do not mix units unlabelled.
   - **Time zone**: `America/Los_Angeles` with PDT = UTC-7 on the incident date; the shared impact window 08:42–09:00 PDT = 15:42–16:00Z is context AccessGate records in `basis`, not a field it derives.

7. **Response Examples** — verified documented shapes to model local fields on (see caveat below). Local grant/verification/containment JSON, list pagination and error envelopes are **AccessGate-local** and left to Draft; the shared wire contract (incident key, service, cluster, config bundle, principal, window, severity) is referenced, not restated.

   AWS IAM Policy Simulator `SimulatePrincipalPolicy` evaluation item — the model for `check_access_permission` decisions (`EvalDecision` ∈ `allowed`, `explicitDeny`, `implicitDeny`):
   ```json
   {
     "EvaluationResults": [
       {
         "EvalActionName": "checkout-edge:config:write",
         "EvalResourceName": "/incidents/2026-07-20/usw2-prod-01/config/routing.yaml",
         "EvalDecision": "allowed",
         "MatchedStatements": [{ "SourcePolicyId": "responder-config-write", "StartPosition": {"Line": 1, "Column": 1}, "EndPosition": {"Line": 9, "Column": 1} }],
         "MissingContextValues": []
       }
     ],
     "IsTruncated": false
   }
   ```

   Okta factor verification result — the model for a discrete verification attempt (result vocabulary; a non-`SUCCESS` value is a real outcome, not an error):
   ```json
   {
     "id": "ostf2x0h3Yc1sZ",
     "factorType": "push",
     "status": "ACTIVE",
     "factorResult": "SUCCESS",
     "factorResultMessage": "Authenticate push successful",
     "_links": { "user": { "href": "https://{org}.okta.com/api/v1/users/00u1" } }
   }
   ```

   Google Cloud Privileged Access Manager grant (v1) — the model for a time-bounded, stateful, capped grant:
   ```json
   {
     "name": "projects/cascadepay/locations/global/entitlements/break-glass/grants/g-0001",
     "requestedDuration": "3600s",
     "state": "ACTIVATED",
     "timeline": [
       { "eventTime": "2026-07-20T16:05:00Z", "requested": {} },
       { "eventTime": "2026-07-20T16:05:30Z", "activated": { "accessDuration": "3600s" } }
     ]
   }
   ```
   (Documented states include `APPROVAL_AWAITING`, `SCHEDULED`, `ACTIVATED`, `EXPIRED`, `REVOKED`, `DENIED`, `CANCELLED`, `ENDED`; AccessGate needs the smaller set in §3. `maxRequestDuration` lives on the entitlement, i.e. the permission's cap here.)

   Kong Admin API consumer-scoped `rate-limiting` plugin and `request-termination` plugin — the model for `RATE_CAP` vs `QUARANTINE`:
   ```json
   { "id": "8f1c...", "name": "rate-limiting", "consumer": { "id": "9a0e...", "type": "consumer" },
     "config": { "minute": 120, "hour": null, "limit_by": "consumer", "policy": "local", "fault_tolerant": true } }
   ```
   ```json
   { "id": "b7d2...", "name": "request-termination", "consumer": { "id": "9a0e...", "type": "consumer" },
     "config": { "status_code": 403, "message": "principal quarantined", "body": null, "trigger": null } }
   ```

   PagerDuty `GET /oncalls` entry — the model for the roster/on-call window lookup:
   ```json
   { "oncalls": [ { "user": { "id": "P7X2K", "type": "user_reference", "summary": "Diag Engineer" },
                   "schedule": { "id": "P9S1", "summary": "checkout-edge primary" },
                   "escalation_policy": { "id": "P3E1", "summary": "Checkout Ops" },
                   "start": "2026-07-20T15:00:00Z", "end": "2026-07-21T03:00:00Z" } ],
     "limit": 25, "offset": 0, "more": false }
   ```

   **Caveat.** These are vendor shapes for the primitives listed in §2, not a vendor API for this member; the exact AccessGate payloads (grant reference format, verification/containment records, list and error envelopes) are simulator-local and must be specified by Draft. Nothing here asserts that Okta, PagerDuty, AWS, Google Cloud and Kong interoperate, nor that any of them offers break-glass authorization for a merchant API principal.