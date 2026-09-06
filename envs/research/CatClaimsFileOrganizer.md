1. **Direction**
   CatClaimsFileOrganizer — a claims-administration workspace for organizing field photos, signed forms, and file notes by claim number for last week's Colorado hail claims (batch reported 2026-07-13–17), filling the intake file-assembly gap between generic claim-file management (ClaimsFile) and single-claim field inspection (StormClaimFieldWorkspace). It faithfully reproduces the Guidewire ClaimCenter REST API surface for claims, documents, notes, policy, and typelists (Guidewire, "ClaimCenter REST API", docs.guidewire.com/cloud/cc/ccrestapi).

2. **Overview**
   The environment clock is **2026-07-20 (Monday) 08:00 MDT**. A Denver-metro hailstorm on **2026-07-14** produced 10 property claims reported last week (2026-07-13–17). The coordinator works the batch by claim number: discover each claim (GET /claim, POST /claimSearch), inspect its claim file (GET /claim/{claimID}/document, /note, /policy), file field photo documents and signed-form documents (POST /claim/{claimID}/document), write file notes (POST /claim/{claimID}/note), correct and finalize document metadata (PATCH …/document/{documentID}), look up typelists (GET /typelist/{typelistName}), and verify per-claim file readiness through a workspace aggregation of the ClaimCenter claim-file view. Core resources: **Claim** (organizing key, claim number), **Document** (photos and signed forms), **Note** (file notes), **Policy** (form context), and computed **FileReadiness**. Claims are pre-seeded (the batch already exists); the agent never creates or closes claims — it organizes and verifies the files.

3. **Entities**

   **Claim** — the parent container and organizing key; every document and note belongs to exactly one claim addressed by claim number. Read-only in this environment (seeded Open; no lifecycle tools — out of scope). Source: Guidewire ClaimCenter REST `Claim` resource (GET /claim, GET /claim/{claimID}, POST /claimSearch).
   - `id` (string) — resource id, e.g. `cc:401`.
   - `claim_number` (string) — unique, read-only, serialized as `claimNumber`, format `###-YY-NNNNNN`, e.g. `035-26-000401`.
   - `status` (string) — ClaimStatus display value, e.g. `Open`; filters use lower-case codes (`open`).
   - `loss_type` (string) — LossType code, e.g. `property`.
   - `loss_cause` (string) — LossCause code, e.g. `windhail`.
   - `loss_date` (string) — YYYY-MM-DD, e.g. `2026-07-14`.
   - `loss_description` (string) — free text, e.g. "Hail damage to roof and siding".
   - `reported_date` (string) — server-set ISO timestamp for when the claim was reported.
   - `policy_number` (string) — policy the claim is filed against.
   - `insured` (dict) — `{id, display_name}` named insured.
   - `claimant` (dict|null) — `{id, display_name}`; null when the insured is the claimant.
   - `assigned_adjuster` (dict) — `{id, display_name}`.
   - `assigned_group` (string) — `CAT-CO-HAIL`.
   - `loss_location` (dict) — `{address_line1, address_line2, city, state, postal_code, country}`.
   - `total_incurred` / `total_paid` (float) — financial totals, `0.00` in this intake batch.
   - `flagged` (boolean) — adjuster flag.
   - `created_date` (string) — ISO creation timestamp.
   - `closed_date` (string|null) — null for all seeded claims.
   - `exposures` (list) — always `[]` in this environment (exposures out of scope, preserved in shape).

   **Document** — a file in the claim file: a field photo (`type=photo`) or signed form (`type=signed_form`/`proof_of_loss`/`authorization`). Source: Guidewire ClaimCenter REST `Document` (GET/POST /claim/{claimID}/document, GET/PATCH /claim/{claimID}/document/{documentID}).
   - `id` (string) — e.g. `doc:11-31`.
   - `claim_id` (string) — parent claim resource id.
   - `name` (string) — document name, e.g. `IMG_2441_north_roof.jpg` or `ACORD017_ProofOfLoss_signed.pdf`.
   - `description` (string|null) — optional free text, e.g. "North roof slope, hail strikes at test square 2".
   - `type` (dict) — `{code, name}` from DocumentType, e.g. `{code: "photo", name: "Field Photo"}`.
   - `status` (dict) — `{code, name}` from DocumentStatusType: `draft`→`final` only.
   - `author` (string|null) — metadata author.
   - `mime_type` (string|null) — required when content is uploaded; must be in the allowed MIME list.
   - `content` (string|null) — stored bytes as base64 when `include_content=true`; else null.
   - `doc_uid` (string|null) — DMS identifier; mutually exclusive with `pending_doc_uid`.
   - `pending_doc_uid` (string|null) — pending-storage identifier; cannot combine with `dms=true` or `status=final`.
   - `dms` (boolean) — DMS-managed flag, default `false`.
   - `visibility` (string) — `public` or `private`, default `public`.
   - `uploaded_date` (string) — server-set ISO upload timestamp.
   - `uploaded_by` (dict) — `{id, display_name}`.
   - `size_bytes` (integer|null) — file size when content stored; null for metadata-only.

   **Note** — a file note on a claim, capturing intake/coverage/field observations. Source: Guidewire ClaimCenter REST `Note` (GET/POST /claim/{claimID}/note, GET/PATCH /claim/{claimID}/note/{noteID}).
   - `id` (string) — e.g. `cc:101`.
   - `claim_id` (string) — parent claim resource id.
   - `body` (string) — note text; the only required field.
   - `subject` (string|null) — optional subject.
   - `topic` (dict) — `{code, name}` from NoteTopicType, default `general`.
   - `confidential` (boolean) — default `false`.
   - `security_type` (dict|null) — `{code, name}` from NoteSecurityType (`public`, `private`, `internal`, `confidential`).
   - `related_to` (dict|null) — child object reference `{id, type}`; null when attached only to the claim.
   - `author` (dict) — creating user `{id, display_name}`.
   - `created_time` / `updated_time` (string) — server-set ISO timestamps.

   **Policy** — the policy behind a claim, used to reference policy number/type and coverage limits when filing proof-of-loss forms. Source: Guidewire ClaimCenter REST `GET /claim/{claimID}/policy`.
   - `id` (string) — policy resource id, e.g. `cc:2001`.
   - `claim_id` (string) — parent claim.
   - `policy_number` (string) — e.g. `HO-88413-01`.
   - `policy_type` (dict) — `{code, name}` from PolicyType, e.g. `{code: "HO3", name: "Special Form"}`.
   - `policy_status` (dict) — `{code, name}` from PolicyStatus, e.g. `{code: "active", name: "Active"}`.
   - `insured` (dict) — `{id, display_name}`.
   - `effective_date` / `expiration_date` (string) — policy period, YYYY-MM-DD.
   - `coverages` (list) — `[{name, type:{code,name}, limit, deductible}]`, e.g. Dwelling limit 350000, deductible 2500.

   **User** (indirect) — lightweight identity for `assigned_adjuster`, `uploaded_by`, `author`; seeded CAT adjusters with group `CAT-CO-HAIL`. No create/update endpoints (Guidewire user administration is out of scope).

   **FileReadiness** (computed, workspace-level) — the organization goal state: per-claim counts of photo documents, signed-form documents, and notes, plus readiness flags; aggregated batch summary. Computed from live claim/document/note state (no separate storage).

4. **Tools**
   All operations are faithful reproductions of Guidewire ClaimCenter REST endpoints (Guidewire, "ClaimCenter REST API"). Excluded as peripheral to the organizing use case: `POST /claim` (FNOL intake — the batch already exists), `PATCH /claim` / claim close/reopen (lifecycle management), `GET/POST /claim/{claimID}/exposure|incident|contact|activity|check|reserve|transaction` (financials and tasking not needed to assemble photo/form/note files), and `DELETE` for documents/notes (the real API's DMS-backed records are corrected via PATCH, not deleted).

   - `list_claims` — *batch discovery* — GET /claim. Filters: `loss_date_from`, `loss_date_to`, `reported_date_from`, `reported_date_to`, `status`, `group`, `adjuster`, `flagged`; pagination `page_size=25`, `page_number=1`. Returns paginated claim summaries sorted by claim number. Invalid filter codes/pagination refused.
   - `search_claims` — *find a claim by claim number* — POST /claimSearch. Criteria: `claim_number`, `policy_number`, `first_name`+`last_name` (paired), `company_name` (not combinable with names), `loss_date_from`, `loss_date_to`, `name_search_type` (default `claimant`; accepts `claimant`, `insured`, `addinsured`, `any`). At least one criterion required; empty/illegal criteria refuse with "Please specify Claim #, Policy #, any Contact field..." Returns `{count, data:[{attributes}]}` in the documented claim-search result shape.
   - `get_claim` — *inspect a claim file header* — GET /claim/{claimID}. Accepts `claim_id` as `cc:N` or a public claim number. Returns full Claim; 404 "Claim not found" if unknown.
   - `get_policy` — *discover policy context for forms* — GET /claim/{claimID}/policy. Returns the Policy object for the claim; 404 "Policy not found" if the claim has no policy.
   - `list_documents` — *show a claim's Documents tab* — GET /claim/{claimID}/document. Filters: `type` (DocumentType code), `status` (DocumentStatusType code), `visibility`, `uploaded_by` (user id). Content never included. Returns document summaries.
   - `get_document` — *verify a document* — GET /claim/{claimID}/document/{documentID}. `include_content=false`; when true and content stored, returns base64 `content`. 404 "Document not found".
   - `upload_document` — *file a field photo or signed form* — POST /claim/{claimID}/document. Required: `name`, `type`. `status` defaults `draft`, `visibility` defaults `public`. `content` optional; when provided, `mime_type` required and must be in the allowed MIME list. Enforces Guidewire document invariants: `content` mutually exclusive with `doc_uid`/`pending_doc_uid`; `doc_uid` mutually exclusive with `pending_doc_uid`; `pending_doc_uid` cannot combine with `dms=true` or `status=final`. Invalid claim id (404) or unsupported MIME (400 DATA_INTEGRITY_VIOLATION) refused without creating a document.
   - `update_document` — *correct/finalize a document* — PATCH /claim/{claimID}/document/{documentID}. PATCH semantics; supports `name`, `description`, `type`, `status` (draft→final only), `visibility`, `doc_uid`, `pending_doc_uid` with the same invariants as upload. 404/422/400 as appropriate.
   - `list_notes` — *show a claim's file notes* — GET /claim/{claimID}/note. `include_body=false` (body omitted by default); filters `topic`, `author`. Returns note list.
   - `get_note` — *read one note with body* — GET /claim/{claimID}/note/{noteID}. 404 "Note not found".
   - `create_note` — *write a file note* — POST /claim/{claimID}/note. `body` required; `topic` defaults `general`; `confidential` defaults `false`; optional `subject`, `security_type`, `related_to`. Returns created Note.
   - `update_note` — *correct a file note* — PATCH /claim/{claimID}/note/{noteID}. PATCH semantics for `body`, `subject`, `topic`, `confidential`, `security_type`.
   - `get_typelist` — *reference typelists* — GET /typelist/{typelistName}. Recognized names: `DocumentType`, `DocumentStatusType`, `NoteTopicType`, `NoteSecurityType`, `LossType`, `LossCause`, `ClaimStatus`, `PolicyType`, `PolicyStatus`. `include_retired=false`; unknown name refused (400 INVALID_CODE).
   - `get_file_readiness` — *verify organization of the batch* — workspace aggregation over the claim-file view (equivalent to reading every claim's Documents/Notes tabs, as surfaced in the ClaimCenter claim-file UI). Optional `claim_numbers` filter; returns per-claim photo/form/note counts, readiness flags, and batch summary. No state changes.

5. **State & Rules**
   - **Claim lifecycle**: All 10 claims are seeded `Open`; claim numbers are unique and read-only; the environment provides no claim create/close/reopen tools (the batch is fixed). `reported_date` values all fall in 2026-07-13..17 and `loss_date` on 2026-07-14; this is the "last week's claims" batch. Environment clock is fixed at 2026-07-20T08:00:00-06:00; document `uploaded_date` and note timestamps use this clock.
   - **Document state machine**: Created `draft` (or `final` only when explicitly passed and consistent with invariants). Allowed transition `draft`→`final` only; `final` cannot revert to `draft`. A `final` document cannot carry a `pending_doc_uid`. `doc_uid` and `pending_doc_uid` are mutually exclusive. Content-bearing documents cannot gain `doc_uid`/`pending_doc_uid`. `content` requires `mime_type` from the allowed MIME list; unsupported MIME refuses with DATA_INTEGRITY_VIOLATION (field `mimeType`).
   - **Note rules**: `body` required; `topic` defaults to `general`; `confidential` defaults `false`; `security_type` nullable; all NoteTopicType/NoteSecurityType values must come from the seeded typelists or INVALID_CODE is refused.
   - **Cross-entity rules**: Every document and note references exactly one existing claim (`claim_id` or public claim number); documents/notes cannot exist independently. `get_policy` resolves through the claim. Document types for this workspace: `photo` documents are field photos; `signed_form`/`proof_of_loss`/`authorization` documents are signed forms; file notes are `Note` records. Claim numbers address all read operations.
   - **File-readiness policy (workspace rule)**: A claim is **ready** when it has (a) ≥1 photo document with `status=final`, (b) ≥1 signed-form document (`signed_form`, `proof_of_loss`, or `authorization`) with `status=final`, and (c) ≥1 file note (any topic). `photos_ok`, `signed_forms_ok`, `notes_ok` flags and the overall `ready` flag derive from live state. The batch is `ready` when all 10 claims are ready.
   - **Search rules**: `search_claims` requires at least one criterion; `first_name` must be paired with `last_name`; `company_name` cannot be combined with names; `name_search_type` defaults `claimant`. Violations refuse with INVALID_SEARCH_CRITERIA and the documented "Please specify Claim #, Policy #..." message.
   - **Temporal rule**: seeded photo documents carry `uploaded_date` on 2026-07-18/19 (field uploads after the loss); organizer uploads use the fixed workspace clock; no document may carry an `uploaded_date` before the batch reporting window began.

6. **Reference Data**
   Seeded adjusters (User) — group `CAT-CO-HAIL`:
   | id | display_name |
   |---|---|
   | demo_sample:11 | Dana Whitfield |
   | demo_sample:12 | Marcus Leal |
   | demo_sample:13 | Priya Raman |
   | demo_sample:14 | J.T. Okafor |

   Seeded claims (all status `Open`, loss_type `property`, loss_cause `windhail`, loss_date `2026-07-14`, assigned_group `CAT-CO-HAIL`):
   | id | claim_number | insured | loss_location (city, CO) | policy_number | reported_date | adjuster |
   |---|---|---|---|---|---|---|
   | cc:401 | 035-26-000401 | Maria Gonzalez | 1820 Nome St, Aurora 80010 | HO-88413-01 | 07-15 | demo_sample:11 |
   | cc:402 | 035-26-000402 | Robert & Elaine Hsu | 4475 Pierce St, Wheat Ridge 80033 | HO-77102-04 | 07-15 | demo_sample:11 |
   | cc:403 | 035-26-000403 | Thomas Beaumont | 9132 W 56th Ave, Arvada 80002 | HO-66190-02 | 07-15 | demo_sample:11 |
   | cc:404 | 035-26-000404 | Yolanda Castillo | 12878 E 47th Ave, Denver 80239 | HO-50944-01 | 07-16 | demo_sample:12 |
   | cc:405 | 035-26-000405 | Frank Lindqvist | 5560 S Emporia Ct, Greenwood Village 80111 | HO-33418-03 | 07-16 | demo_sample:12 |
   | cc:406 | 035-26-000406 | Anita Sharma | 7892 Pecos St, Westminster 80030 | HO-99871-02 | 07-16 | demo_sample:12 |
   | cc:407 | 035-26-000407 | Dwayne Carter | 3311 E 104th Ave, Thornton 80233 | HO-40265-01 | 07-16 | demo_sample:13 |
   | cc:408 | 035-26-000408 | Lucia Fernandez | 21400 E Quincy Ave, Aurora 80015 | HO-18734-02 | 07-17 | demo_sample:13 |
   | cc:409 | 035-26-000409 | Samuel Okonkwo | 1207 S Sheridan Blvd, Lakewood 80232 | HO-77620-01 | 07-17 | demo_sample:13 |
   | cc:410 | 035-26-000410 | Karen O'Dell | 2840 W 144th Ave, Broomfield 80023 | HO-51208-04 | 07-17 | demo_sample:14 |

   Seeded file contents (design for organizer work): every claim has ≥1 intake note (topic `general`). Claims cc:401–cc:406 carry 4–8 `photo` documents uploaded 07-18/19 (mostly `final`; cc:403 and cc:405 each have one `draft` photo needing finalization; cc:406 has one photo mis-typed as `estimate` needing `update_document` type correction). Signed forms: cc:401, cc:402, cc:407, cc:408 already have a `final` `proof_of_loss`; cc:404 has a `draft` `signed_form` (authorization to obtain records) needing finalization; cc:403, cc:405, cc:406, cc:409, cc:410 have no signed form and need the organizer to file one. All `uploaded_by` values are the field adjuster or the coordinator (demo_sample:11/12/13/14).

   Typelists (Guidewire ClaimCenter typelist codes; `get_typelist` returns these with `code`, `name`, `description`, `priority`, `sortOrder`, `retired`):
   - **DocumentType** (12): `photo` Field Photo; `signed_form` Signed Form; `proof_of_loss` Proof of Loss; `authorization` Authorization; `estimate` Estimate; `correspondence` Correspondence; `letter_received` Letter Received; `report` Report; `form` Form; `application` Application; `policy` Policy; `misc` Miscellaneous.
   - **DocumentStatusType** (2): `draft` Draft; `final` Final.
   - **NoteTopicType** (8): `general` General; `coverage` Coverage; `investigation` Investigation; `phone` Phone; `litigation` Litigation; `subrogation` Subrogation; `policy` Policy; `other` Other.
   - **NoteSecurityType** (4): `public` Public; `private` Private; `internal` Internal; `confidential` Confidential.
   - **LossType** (4): `property` Property; `auto` Auto; `liability` Liability; `workers_comp` Workers Comp.
   - **LossCause** (12): `windhail` Wind and Hail; `hail` Hail; `wind` Wind; `fire` Fire; `water` Water; `lightning` Lightning; `vandalism` Vandalism; `theft` Theft; `flood` Flood; `collapse` Collapse; `smoke` Smoke; `explosion` Explosion.
   - **ClaimStatus** (4): `draft` Draft; `open` Open; `closed` Closed; `reopened` Reopened.
   - **PolicyType** (4): `HO3` Special Form; `HO4` Contents Broad Form; `HO6` Unit-Owners Form; `DP3` Dwelling Fire Special Form.
   - **PolicyStatus** (3): `active` Active; `cancelled` Cancelled; `expired` Expired.
   - **Allowed MIME types** (6): `image/jpeg`, `image/png`, `image/heic`, `application/pdf`, `text/plain`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`.

7. **Response Examples**
   All shapes follow the Guidewire ClaimCenter REST API response conventions (Guidewire, "ClaimCenter REST API"); document/note/claim shapes match the validated reproduction in the existing ClaimsFile environment.

   `search_claims` (POST /claimSearch) success:
   ```json
   {
     "count": 1,
     "data": [
       {
         "attributes": {
           "adjusterName": "Dana Whitfield",
           "assignedGroup": "CAT-CO-HAIL",
           "claimId": "cc:401",
           "claimNumber": "035-26-000401",
           "claimants": ["Maria Gonzalez"],
           "flagged": false,
           "futurePayments": { "amount": "0.00", "currency": "usd" },
           "insuredName": "Maria Gonzalez",
           "lossDate": "2026-07-14T00:00:00.000Z",
           "lossCause": { "code": "windhail", "name": "Wind and Hail" },
           "paid": { "amount": "0.00", "currency": "usd" },
           "policyNumber": "HO-88413-01",
           "remainingReserves": { "amount": "0.00", "currency": "usd" },
           "status": { "code": "open", "name": "Open" }
         }
       }
     ]
   }
   ```
   Refusal:
   ```json
   {
     "status": 400,
     "errorCode": "INVALID_SEARCH_CRITERIA",
     "userMessage": "Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate"
   }
   ```

   `get_claim` (GET /claim/cc:401) success:
   ```json
   {
     "data": {
       "id": "cc:401",
       "claimNumber": "035-26-000401",
       "status": "Open",
       "lossType": "property",
       "lossCause": "windhail",
       "lossDate": "2026-07-14",
       "lossDescription": "Hail damage to roof and siding",
       "reportedDate": "2026-07-15T18:02:11.000Z",
       "policyNumber": "HO-88413-01",
       "insured": { "id": "cc:1101", "displayName": "Maria Gonzalez" },
       "claimant": null,
       "assignedAdjuster": { "id": "demo_sample:11", "displayName": "Dana Whitfield" },
       "assignedGroup": "CAT-CO-HAIL",
       "lossLocation": {
         "address_line1": "1820 Nome St", "address_line2": null,
         "city": "Aurora", "state": "CO", "postal_code": "80010", "country": "US"
       },
       "totalIncurred": 0.0,
       "totalPaid": 0.0,
       "flagged": false,
       "createdDate": "2026-07-15T18:02:11.000Z",
       "closedDate": null,
       "exposures": []
     }
   }
   ```

   `get_policy` (GET /claim/cc:401/policy) success:
   ```json
   {
     "data": {
       "id": "cc:2001",
       "claim_id": "cc:401",
       "policyNumber": "HO-88413-01",
       "policyType": { "code": "HO3", "name": "Special Form" },
       "policyStatus": { "code": "active", "name": "Active" },
       "insured": { "id": "cc:1101", "displayName": "Maria Gonzalez" },
       "effectiveDate": "2025-08-01",
       "expirationDate": "2026-08-01",
       "coverages": [
         { "name": "Dwelling", "type": { "code": "dwelling", "name": "Dwelling" }, "limit": 350000.0, "deductible": 2500.0 },
         { "name": "Other Structures", "type": { "code": "otherstructures", "name": "Other Structures" }, "limit": 35000.0, "deductible": 2500.0 },
         { "name": "Personal Property", "type": { "code": "personalproperty", "name": "Personal Property" }, "limit": 175000.0, "deductible": 2500.0 }
       ]
     }
   }
   ```

   `upload_document` (POST /claim/cc:405/document) success — filing a signed proof of loss:
   ```json
   {
     "data": {
       "id": "doc:11-31",
       "claim_id": "cc:405",
       "name": "ACORD017_ProofOfLoss_signed.pdf",
       "description": "Signed proof of loss for hail damage",
       "type": { "code": "proof_of_loss", "name": "Proof of Loss" },
       "status": { "code": "final", "name": "Final" },
       "author": "Frank Lindqvist",
       "mime_type": "application/pdf",
       "content": null,
       "doc_uid": null,
       "pending_doc_uid": null,
       "dms": false,
       "visibility": "public",
       "uploaded_date": "2026-07-20T08:30:00.000Z",
       "uploaded_by": { "id": "demo_sample:12", "displayName": "Marcus Leal" },
       "size_bytes": 245760
     }
   }
   ```
   Refusal:
   ```json
   {
     "status": 400,
     "errorCode": "DATA_INTEGRITY_VIOLATION",
     "message": "Unsupported MIME type",
     "field": "mimeType"
   }
   ```

   `update_document` (PATCH /claim/cc:403/document/doc:11-32) success — finalizing a draft photo:
   ```json
   {
     "data": {
       "id": "doc:11-32",
       "claim_id": "cc:403",
       "name": "IMG_2441_north_roof.jpg",
       "description": "North roof slope, hail strikes at test square 2",
       "type": { "code": "photo", "name": "Field Photo" },
       "status": { "code": "final", "name": "Final" },
       "author": "Thomas Beaumont",
       "mime_type": "image/jpeg",
       "content": null,
       "doc_uid": "doc:11-32",
       "pending_doc_uid": null,
       "dms": false,
       "visibility": "public",
       "uploaded_date": "2026-07-18T16:12:00.000Z",
       "uploaded_by": { "id": "demo_sample:11", "displayName": "Dana Whitfield" },
       "size_bytes": 3145728
     }
   }
   ```
   Refusal (invalid transition):
   ```json
   {
     "status": 422,
     "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.OperationNotCurrentlyAllowedException",
     "userMessage": "The operation is not currently allowed for this resource"
   }
   ```

   `list_documents` (GET /claim/cc:401/document?type=photo) success:
   ```json
   {
     "data": [
       {
         "id": "doc:11-01", "claim_id": "cc:401", "name": "IMG_2401_front.jpg",
         "type": { "code": "photo", "name": "Field Photo" },
         "status": { "code": "final", "name": "Final" },
         "visibility": "public",
         "uploaded_date": "2026-07-18T15:40:00.000Z",
         "uploaded_by": { "id": "demo_sample:11", "displayName": "Dana Whitfield" }
       }
     ]
   }
   ```

   `create_note` (POST /claim/cc:409/note) success:
   ```json
   {
     "data": {
       "id": "cc:141",
       "claim_id": "cc:409",
       "body": "Proof of loss mailed to insured 07-20; awaiting signed copy before file can be finalized.",
       "subject": "Proof of loss outstanding",
       "topic": { "code": "coverage", "name": "Coverage" },
       "confidential": false,
       "security_type": { "code": "public", "name": "Public" },
       "related_to": null,
       "author": { "id": "demo_sample:13", "displayName": "Priya Raman" },
       "created_time": "2026-07-20T08:45:00.000Z",
       "updated_time": "2026-07-20T08:45:00.000Z"
     }
   }
   ```

   `get_typelist` (GET /typelist/DocumentType) success:
   ```json
   {
     "data": [
       { "code": "photo", "name": "Field Photo", "description": "Photograph taken during the field inspection", "priority": -1, "sortOrder": 1, "retired": false },
       { "code": "signed_form", "name": "Signed Form", "description": "Signed form returned by the insured or a vendor", "priority": -1, "sortOrder": 2, "retired": false },
       { "code": "proof_of_loss", "name": "Proof of Loss", "description": "ACORD 017 proof of loss", "priority": -1, "sortOrder": 3, "retired": false }
     ]
   }
   ```

   `get_file_readiness` success:
   ```json
   {
     "workspace_date": "2026-07-20T08:00:00-06:00",
     "batch": { "total_claims": 10, "ready": 5, "not_ready": 5 },
     "claims": [
       {
         "claim_id": "cc:401",
         "claim_number": "035-26-000401",
         "insured": "Maria Gonzalez",
         "photos": { "count": 6, "final": 6, "draft": 0 },
         "signed_forms": { "count": 1, "final": 1 },
         "notes": { "count": 2 },
         "readiness": { "photos_ok": true, "signed_forms_ok": true, "notes_ok": true, "ready": true }
       },
       {
         "claim_id": "cc:409",
         "claim_number": "035-26-000409",
         "insured": "Samuel Okonkwo",
         "photos": { "count": 5, "final": 5, "draft": 0 },
         "signed_forms": { "count": 0, "final": 0 },
         "notes": { "count": 1 },
         "readiness": { "photos_ok": true, "signed_forms_ok": false, "notes_ok": true, "ready": false }
       }
     ]
   }
   ```

   Not-found errors use the Guidewire framework shape, e.g.:
   ```json
   {
     "status": 404,
     "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
     "userMessage": "Document not found"
   }
   ```

**Sources**: Guidewire, "ClaimCenter REST API" (docs.guidewire.com/cloud/cc/ccrestapi — claim, claimSearch, document, note, policy, typelist resources and their response shapes; DocumentType/DocumentStatusType/NoteTopicType/NoteSecurityType/LossType/LossCause/ClaimStatus/PolicyType/PolicyStatus typelists; document invariants around docUID/pendingDocUID/DMS/mimeType and the draft→final status transition); Guidewire ClaimCenter claim-file UI for the Documents/Notes file view that `get_file_readiness` aggregates; ACORD (acord.org) for the ACORD 017 Proof of Loss form referenced by the `proof_of_loss` document type. Response shapes for claim/document/note endpoints follow the same Guidewire conventions already validated in the existing ClaimsFile reproduction.