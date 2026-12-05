1. **Direction**
   SignoffDesk — the studio coordinator's signature-envelope desk at Northlight Studio, Providence: it binds a prepared signature envelope to exactly one recorded ProposalDesk awaiting-approval revision, assigns the client and studio signatories, sends and tracks signing, and issues the acceptance reference (proposal revision + asset revision + signer + signing time) that StudioFloor schedules against and InvoiceDesk bills the 50% deposit from.

2. **Overview**
   The operator is the studio coordinator. Two connected workflows are in scope: (a) **envelope preparation and completion** for a recorded proposal revision — prepare from a studio template, assign roles, send, record delivery/signing/decline, and issue an acceptance reference on completion; (b) **invalidation and correction** — void an in-flight envelope, supersede an envelope (and stale its acceptance) when ProposalDesk issues a later revision, and correct a mis-recorded signing event without destroying the audit trail. Business basis: no vendor is assigned to this ecosystem member, so behaviour is grounded in the public contract of a real e-signature service, the **DocuSign eSignature REST API v2.1** (Envelopes, Recipients and Templates resources and the `envelopeDefinition`, `EnvelopeSummary`, `Envelope`, `EnvelopeRecipient`, `EnvelopeTemplate` models). Signing itself happens outside this environment: the coordinator records the observed recipient events in place of DocuSign Connect webhooks or embedded-signing views, so **no embedded signing URL, recipient view token, OAuth/JWT consent, or webhook endpoint is in scope**. Also out of scope: PDF/document authoring, proposal pricing (ProposalDesk), scheduling (StudioFloor), invoice arithmetic (InvoiceDesk), payment capture. Document content is represented by a document name and the cited proposal/export facts, not by stored files.
   *Evidence limitation:* this run had no search/extract access. DocuSign facts below are drawn from my knowledge of the published eSignature REST API v2.1 reference (Envelopes, Recipients, Templates) and should be treated as **verified-in-substance, approximate-in-enum-membership**; every field the simulator must be exact about is restated as a local rule below rather than leaning on an unconfirmed vendor detail.

3. **Entities**

   **ProposalRevisionSnapshot** (mirror of the ProposalDesk handoff; SignoffDesk's only admissible envelope basis)
   - `proposal_reference` (string, upstream-owned), `revision_number` (integer ≥ 1), `state` (`awaiting_approval` | `superseded` | `withdrawn`; only `awaiting_approval` may be enveloped), `title`, `scope_summary`, `fee_total_usd` (decimal, 2 dp, USD), `currency` (always `USD`), `asset_reference`, `asset_revision` (integer — an **asset** revision, never a proposal revision), `export_reference`, `export_format` (`pdf` | `png`), `issued_at`, `valid_until` (= `issued_at` + 30 days, fixed shared term), `supersedes_revision` (nullable), `recorded_at`, `recorded_by`.
   - Relationship: one proposal has many numbered revisions; the *current* revision is the highest-numbered recorded revision whose state is `awaiting_approval`. An envelope is bound to exactly one (proposal_reference, revision_number) pair. SignoffDesk copies these facts and never recomputes fee, scope or citation. A revision without a cited completed export cannot arrive as `awaiting_approval` (ProposalDesk's rule) and SignoffDesk refuses to envelop one that lacks `asset_revision`/`export_reference`.

   **EnvelopeTemplate** (static studio catalog, seeded)
   - `template_code`, `template_version`, `name`, `document_name`, `required_roles` (ordered list of role names with fixed `routing_order`), `default_subject`, `default_message`, `default_expire_after_days`, `default_reminder_delay_days`, `status` (`active` | `retired`).
   - DocuSign grounding: templates expose `templateId`, `name`, `shared`, and a `recipients` block whose `signers[]` carry `roleName` and `routingOrder`; envelopes are created from a template by passing `templateId` plus `templateRoles[]` of `{email, name, roleName}` (DocuSign eSignature REST API v2.1, Templates resource and `POST /accounts/{accountId}/envelopes`). The local `template_code`/`template_version` pair is a simulation naming choice; the role-binding semantics are the source behaviour.

   **SignatureEnvelope** (the coordinator's envelope of record)
   - `envelope_reference` (studio-local, e.g. `ENV-2026-0001`; the source `envelopeId` is an opaque GUID, so a readable local reference is a labelled adaptation), `proposal_reference`, `revision_number`, `template_code`, `template_version`, `subject`, `message`, `status` (see status catalog), `created_at`, `created_by`, `sent_at`, `delivered_at` (first recipient access), `completed_at`, `voided_at`, `voided_reason_code`, `voided_note`, `superseded_at`, `supersede_reason_code`, `expires_at`, `expire_after_days`, `reminder_delay_days`, `current_routing_order`, `acceptance_reference` (null until completion), `replaces_envelope_reference` (nullable, links a re-prepared envelope to a declined/voided/expired predecessor), `document_name`.
   - DocuSign grounding: envelope `status`, `sentDateTime`, `completedDateTime`, `voidedDateTime`, `voidedReason`, `statusChangedDateTime`, `expireEnabled`, `expireAfter`, `expireDateTime`, `expireWarn`, and `notification.reminders` are real `Envelope` fields; `expireAfter` is a day count in the 1–120 range. Draft envelopes are created with `status: "created"` and sent with `status: "sent"` (or created-then-sent in one call).

   **EnvelopeRecipient**
   - `recipient_id` (local string; source `recipientId` is a GUID string), `envelope_reference`, `role_name` (`CLIENT_SIGNATORY` | `STUDIO_SIGNATORY`), `recipient_name`, `recipient_email`, `routing_order` (integer; 1 = client, 2 = studio), `status` (`created` | `sent` | `delivered` | `signed` | `declined`), `sent_at`, `delivered_at`, `signed_at`, `declined_at`, `decline_reason_code`, `decline_note`.
   - DocuSign grounding: `EnvelopeRecipient`/`Signer` carry `recipientId`, `roleName`, `routingOrder` (serialized as a **string**, e.g. `"1"`), `status`, `sentDateTime`, `deliveredDateTime`, `signedDateTime`, `declinedDateTime`, `declineReason`; recipients sharing a `routingOrder` act in parallel and higher orders are not notified until earlier orders complete (`GET /accounts/{accountId}/envelopes/{envelopeId}/recipients` returns `signers[]`, `recipientCount`, `currentRoutingOrder`, also string-typed).

   **AcceptanceRecord** (the handoff object StudioFloor and InvoiceDesk cite)
   - `acceptance_reference` (e.g. `ACC-2026-0001`), `envelope_reference`, `proposal_reference`, `revision_number`, `asset_reference`, `asset_revision`, `export_reference`, `export_format`, `accepted_fee_total_usd`, `currency`, `signer_name`, `signer_email`, `signer_role` (`CLIENT_SIGNATORY`), `signed_at` (studio local, `America/New_York`, UTC-4 in July, offset recorded), `studio_signer_name`, `studio_signed_at`, `completed_at`, `state` (`valid` | `stale` | `revoked`), `stale_reason`, `superseded_by_revision` (nullable), `acceptance_version` (integer, starts at 1), `issued_at`, `issued_by`.
   - This record does not exist in DocuSign; it is the **studio's local acceptance artefact** derived from a completed envelope's recipient and status facts. It is a simulation construct and must be labelled as such.

   **SigningEvent** (append-only audit)
   - `event_id`, `envelope_reference`, `recipient_id` (nullable), `event_type`, `occurred_at` (local + UTC instant), `actor`, `detail` (before/after values for corrections). DocuSign's equivalent is the envelope audit trail plus Connect events; here the coordinator records the events directly.

4. **Tools** (capabilities; local names, signatures, defaults and envelopes are Draft's choice)
   - **Reference read** — return templates, signer roles and routing orders, status vocabularies, decline/void/supersede reason codes, and fixed terms (30-day proposal validity, envelope expiry days, studio local timezone/hours). Precondition for every write.
   - **Template lookup** — list/get active envelope templates with their required ordered roles, so the coordinator picks the right template for a first-issue acceptance versus a scope-change acceptance.
   - **Record the upstream revision** — capture the ProposalDesk awaiting-approval revision (proposal_reference, revision_number, scope_summary, fee_total_usd, currency, asset_reference, asset_revision, export_reference, export_format, issued_at, valid_until, supersedes_revision). Refusals: non-USD currency; missing citation; `state` other than `awaiting_approval`; duplicate (proposal_reference, revision_number). Recording a **later** awaiting-approval revision of the same proposal is the event that supersedes earlier-revision envelopes and stales their acceptances (see State & Rules).
   - **List/read recorded revisions** — find the revision to envelop and confirm which revision is current, its fee and its cited asset/export pair.
   - **Create envelope draft** — from a template code and a recorded current revision; allocates `envelope_reference`, copies subject/message defaults, computes `expires_at` basis, status `created`. Refusals: revision not current; revision `valid_until` already passed; a live (created/sent/delivered) envelope already exists for that revision unless the coordinator first voids/supersedes or the predecessor is declined/expired.
   - **Update envelope draft** — subject, message, expire_after_days (1–120), reminder delay; only while status is `created`.
   - **Assign recipients** — set the client signatory (name, email) at routing order 1 and the studio signatory at routing order 2, by role name; refuses missing roles, duplicate emails, invalid email format, role names not in the template, and any assignment on a non-`created` envelope (source: recipients may be corrected only while the envelope is editable/in-flight, `PUT /accounts/{accountId}/envelopes/{envelopeId}/recipients`).
   - **Discard envelope draft** — delete a never-sent draft; the draft is absent downstream (no envelope, no acceptance).
   - **Send envelope** — `created` → `sent`; stamps `sent_at`, sets `current_routing_order` to 1 and the client recipient to `sent`. Refusals: required roles unassigned; subject empty; revision no longer current; revision `valid_until` passed; envelope already sent. Source equivalent: `PUT /accounts/{accountId}/envelopes/{envelopeId}` with `status: "sent"` (or creation with `status: "sent"`).
   - **Resend envelope** — re-issue notification to the current routing order's pending recipient without changing status or any timestamp other than the event trail. Source equivalent: `PUT /accounts/{accountId}/envelopes/{envelopeId}?resend_envelope=true`.
   - **Record recipient signature** — record the observed signature for a recipient: requires envelope `sent`/`delivered`, recipient pending at `current_routing_order`, `signed_at` not before that recipient's `sent_at` and not after the current instant. Effects: recipient → `signed`; if a higher routing order remains, `current_routing_order` advances and the next recipient becomes `sent`; if all recipients have signed, envelope → `completed` with `completed_at`, and the **acceptance reference is issued**.
   - **Record recipient decline** — record a refusal with reason code and optional note; envelope → `declined`; no acceptance is ever issued for that envelope; the envelope is terminal.
   - **Correct signing event** — repair a mis-recorded recipient, event type or timestamp; permitted with before/after audit. If the envelope is not yet completed the correction is applied in place; if it is completed, correcting a *time* keeps the acceptance valid and increments `acceptance_version`, while correcting the *signer identity* marks the acceptance `revoked` with a reason and requires a new envelope for that revision (no path exists to "un-complete" a completed envelope — see State & Rules).
   - **Read one envelope** — full readback: status, revision binding, template, recipients with per-recipient status and timestamps, `expires_at`, void/supersede facts, acceptance reference and its state. This is the status check the bookkeeper performs directly.
   - **List envelopes** — discovery by proposal_reference, revision_number, status and date, for the case view and for finding a predecessor to replace.
   - **Void envelope** — `created`/`sent`/`delivered` → `voided` with a reason code; refuses on `completed` (source rule: a completed envelope cannot be voided) and on already-terminal envelopes.
   - **Supersede envelope** — retire an in-flight or completed envelope because the proposal moved on or the binding was wrong, with a reason code and the replacing revision; the acceptance (if any) becomes `stale`. Simulation adaptation of the workflow requirement.
   - **Get acceptance** — the downstream readback: acceptance_reference, proposal revision and asset revision covered, signer name/role, signing time in local time, accepted fee total, and current state plus the reason it is not `valid`. Refuses nothing; returns the record even when stale or revoked, because StudioFloor and InvoiceDesk must be able to *see* the hold condition.

5. **State & Rules**

   *Sourced (DocuSign eSignature REST API v2.1 semantics)*
   - Envelope lifecycle: `created` (draft) → `sent` → `delivered` (a recipient has accessed it) → `completed`; terminal alternatives `declined`, `voided`, `timedout`/expired. Draft envelopes may be edited and discarded; sent envelopes may have recipients corrected and may be resent.
   - Sequential routing: recipients with a lower `routingOrder` must complete before higher-order recipients are notified; an envelope completes only when every recipient has signed.
   - A voided envelope requires a reason; a **completed envelope cannot be voided**.
   - Expiry is expressed in whole days (`expireAfter`, 1–120) with an optional warning lead time, and produces a terminal expired state.
   - Field-level: `routingOrder`, `recipientCount`, `currentRoutingOrder` and `resultSetSize` are string-serialized in the vendor payloads; recipient status and signed/declined timestamps are per-recipient, while envelope-level `completedDateTime` is the moment the last recipient finished.
   - *Uncertain / approximate:* the exact membership of the vendor envelope- and recipient-status enums (notably `signed` vs `completed` at recipient level, and the `correct` status used when editing an in-flight envelope). Draft should implement the local catalog below rather than claim the vendor list is exhaustive.

   *Shared/fixed facts (from the ecosystem brief)*
   - Studio: Northlight Studio, Providence, Rhode Island; `America/New_York` (EDT, UTC-4) on Monday 20 July 2026; studio hours 09:00–17:30 local; all amounts USD; proposals valid 30 days; standard scope two revision rounds; deposit 50% of accepted fee, Net 15; exports PDF or PNG. Only the 30-day proposal validity and USD currency constrain SignoffDesk writes; the deposit percentage and Net 15 are InvoiceDesk's arithmetic, and the studio-hours window is a shared fact with **no source requirement** that sends be restricted to it (Draft may leave sends unrestricted).
   - Handoff keys preserved verbatim: `proposal_reference`, `revision_number`, `asset_reference`, `asset_revision`, `export_reference`, `export_format`, `fee_total_usd`; outbound `acceptance_reference` plus signer name/role and signing time in studio local time.

   *Simulator policies (labelled choices)*
   - **Envelope eligibility:** an envelope may be created only from the *current* recorded `awaiting_approval` revision, and only before that revision's `valid_until`. One live envelope per revision; a replacement is allowed only after the predecessor is `declined`, `voided`, `expired` or `superseded`, and must record `replaces_envelope_reference`.
   - **Expiry:** default `expire_after_days` = 30 from `sent_at`, and `expires_at` must not fall after the bound revision's `valid_until`; an expired envelope is terminal and yields no acceptance.
   - **Completion and acceptance:** completion requires both roles signed; the acceptance names the **client signatory** as signer, their `signed_at` (local, offset recorded) as signing time, the studio countersigner, and copies the revision's fee and cited asset/export pair. Acceptance issuance is idempotent per envelope.
   - **Supersession on a later revision:** recording a later `awaiting_approval` revision for the same proposal automatically moves every envelope bound to an earlier revision to `superseded` (if in flight) and every acceptance derived from those revisions to `stale` with `superseded_by_revision`; no new envelope can be created until the new revision is recorded. Explicit `supersede_envelope` covers other causes (wrong revision bound, wrong template, wrong signatory).
   - **Correction coverage:** unsent drafts are discardable and invisible downstream; a mis-recorded signer or timestamp is corrected through `correct_signing_event` with before/after audit; a wrong-signer signature on a completed envelope `revokes` the acceptance and forces a new envelope — the original evidence is retained and replaced, never erased or silently re-dispatched. A declined envelope cannot be flipped to completed; the coordinator prepares a new envelope.
   - **Temporal integrity:** signing events cannot precede the recipient's `sent_at`, cannot precede the earlier routing order's signature, and cannot be later than the current instant. No clock skew and no future-event tolerance is modelled: at the shared opening instant (2026-07-20T14:00:00+00:00 = 10:00 EDT) there is no proposal revision, no envelope and no acceptance for the inquiry, so nothing downstream exists yet.
   - *Unknown left to Draft:* local ID formats, pagination shapes, error envelope, and whether an expired envelope is shown as `expired` or vendor-style `timedout`.

6. **Reference Data** (seed lookups; representative, not exhaustive)

   **Envelope templates** (needed by create-envelope-draft)
   | template_code | name | required roles (routing order) | default expire days |
   |---|---|---|---|
   | `PROPOSAL_ACCEPTANCE` | Standard proposal acceptance | `CLIENT_SIGNATORY` (1), `STUDIO_SIGNATORY` (2) | 30 |
   | `SCOPE_CHANGE_ACCEPTANCE` | Scope-change acceptance | `CLIENT_SIGNATORY` (1), `STUDIO_SIGNATORY` (2) | 30 |

   **Signer roles** (needed by assign-recipients): `CLIENT_SIGNATORY` — routing order 1, "signs for the client business, accepts the named proposal revision"; `STUDIO_SIGNATORY` — routing order 2, "countersigns for Northlight Studio".

   **Envelope statuses:** `created`, `sent`, `delivered`, `completed`, `declined`, `voided`, `expired`, `superseded` (last one local). **Recipient statuses:** `created`, `sent`, `delivered`, `signed`, `declined`.

   **Decline reason codes:** `PRICE_NOT_AGREED`, `SCOPE_MISMATCH`, `TIMELINE_NOT_WORKABLE`, `NEEDS_INTERNAL_APPROVAL`, `WRONG_RECIPIENT`, `OTHER`.
   **Void reason codes:** `WRONG_RECIPIENT`, `WRONG_REVISION`, `WRONG_TEMPLATE`, `DUPLICATE_ENVELOPE`, `CLIENT_WITHDREW`, `OTHER`.
   **Supersede reason codes:** `NEWER_PROPOSAL_REVISION`, `WRONG_REVISION_BOUND`, `WRONG_SIGNATORY`, `OTHER`.
   **Acceptance states:** `valid`, `stale`, `revoked`.

   **Fixed terms** (read-only): `proposal_validity_days = 30`; `currency = USD`; `export_formats = [pdf, png]`; `timezone = America/New_York (UTC-4 in July)`; `studio_hours = 09:00–17:30`; `deposit_percent = 50`, `deposit_terms = Net 15` (informational for this member; InvoiceDesk owns the arithmetic).

   Mutable peer-owned records (proposal revisions) arrive only through the record-revision tool; seeded examples are not an eligibility catalog.

7. **Response Examples**
   The following are minimal shapes from DocuSign eSignature REST API v2.1 as I recall them, kept only where the shape matters for the simulator's semantics. **Exact serialization is approximate** (string-typed numerics, optional/nullable members) and should not be copied as the simulator's own JSON.

   Create envelope from template → `EnvelopeSummary`:
   ```json
   {"envelopeId": "8f3b1c2a-...-a91d", "status": "created", "statusDateTime": "2026-07-20T10:04:11.0000000Z", "uri": "/envelopes/8f3b1c2a-...-a91d"}
   ```
   (`status` is `sent` instead of `created` when the definition is submitted to send immediately; `statusDateTime` is UTC.)

   Recipients readback (`GET /envelopes/{envelopeId}/recipients`) — note string-typed numerics and the per-recipient timestamps that the acceptance's signing time comes from:
   ```json
   {"signers": [
     {"recipientId": "1", "roleName": "CLIENT_SIGNATORY", "routingOrder": "1", "status": "completed",
      "deliveredDateTime": "2026-07-21T13:12:02.0000000Z", "signedDateTime": "2026-07-21T13:40:55.0000000Z"},
     {"recipientId": "2", "roleName": "STUDIO_SIGNATORY", "routingOrder": "2", "status": "completed",
      "signedDateTime": "2026-07-21T14:05:10.0000000Z"}],
    "recipientCount": "2", "currentRoutingOrder": "2"}
   ```

   Envelope readback (`GET /envelopes/{envelopeId}`) — omitted fields are absent rather than null:
   ```json
   {"envelopeId": "8f3b1c2a-...-a91d", "status": "completed",
    "sentDateTime": "2026-07-20T14:04:11.0000000Z", "completedDateTime": "2026-07-21T14:05:12.0000000Z",
    "statusChangedDateTime": "2026-07-21T14:05:12.0000000Z", "expireEnabled": "true",
    "expireAfter": "30", "expireDateTime": "2026-08-19T14:04:11.0000000Z"}
   ```
   A voided envelope adds `"status": "voided"`, `voidedDateTime`, `voidedReason` and has no `completedDateTime`; an expired one carries `"status": "timedout"` (vendor naming; the simulator may use `expired`).

   Template list (`GET /templates`) uses the `envelopeTemplates` key with a `recipients.signers[]` role block and `resultSetSize`/`startPosition`/`totalSetSize` paging fields.

   The exact response model of `PUT /envelopes/{envelopeId}` with `status: "voided"` (an update summary rather than a full envelope) is **uncertain**; Draft should treat the subsequent envelope readback as authoritative for void facts. Local record, list, pagination and error JSON — and the studio's `ENV-…` / `ACC-…` references — are Draft's to define.