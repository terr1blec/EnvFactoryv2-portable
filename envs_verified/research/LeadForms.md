1. **Direction** — LeadForms, the campaign-operations coordinator's form-version and submission register at Camino Media (Santa Fe, NM), filling the gap between the channel accounts that deliver a click and the tracking desk that converts it: versioned lead-form definitions carrying one tracking source code and consent wording, plus the recorded submissions that hand over submission reference, email, submission time, source code and stated consent.

2. **Overview** — One signed-in operator, the campaign-operations coordinator, works two connected workflows for the live `TRAIL-GUIDE` form of campaign `RGO-TRAIL26`: (a) maintain the form's numbered versions — fields, the single tracking source code the version is published under, and the consent wording shown to the submitter — publishing, correcting, withdrawing and replacing them; and (b) record the submissions that arrive against the live version and keep every correction, withdrawal and restoration readable against the original record. Downstream, the tracking specialist reads a submission's email, submission time, source code and stated consent and matches it to an authorized client sales event; this desk never matches, attributes or submits a conversion.

   Source grounding: no single public vendor API models *versioned* form definitions plus consent evidence, so this member is an adaptation. Its field semantics are taken from real lead-capture contracts: Meta's Marketing API **Lead Ads** reference (lead retrieval `GET /{leadgen-id}`, form definition `GET /{form-id}` with questions, privacy-policy URL and custom disclaimer), Typeform's **Responses API** (`GET /forms/{form_id}/responses`: `response_id`, `submitted_at`, `hidden` values carrying UTM/tracking parameters, `answers[]` typed per field), and HubSpot's **Forms API v3** (form definition with `fieldGroups[].fields[]` and `configuration`, submission `POST /submissions/v3/integration/submit/{portalId}/{formGuid}` with `fields[]`, `context{}` and `legalConsentOptions`). None of the three versions a form definition as an immutable numbered artifact, none exposes a correction path, and HubSpot's submit endpoint returns no submission identifier at all — those parts are documented here as simulator adaptations with business evidence, not as vendor behavior.

   Scope: one agency's form register and its submissions. Excluded: channel accounts and spend (MediaDesk), campaign plan/attribution mapping and reports (CampaignBoard), audience membership and consent/suppression (AudienceBook), client sales events and their sharing authorization (SalesLedger), and conversion submission receipts (ConversionDesk).

3. **Entities**

   - **LeadForm** — stable identity of one published form, keyed by `form_code` (natural key, e.g. `TRAIL-GUIDE`; immutable, uppercase with hyphens). Fields: `form_code`, `form_name`, `client_reference` (Rio Grande Outfitters), `description`, `status` (ACTIVE / CLOSED), `latest_version_number`, `live_version_number` (nullable when no version is live), `created_at`, `updated_at`. It deliberately carries **no** campaign reference, channel code or attribution: the source-code→channel mapping and campaign attribution belong to CampaignBoard and ConversionDesk.
   - **FormVersion** — numbered, immutable once published definition of the form at one point in time. Fields: `form_code`, `version_number` (1..n, contiguous per form), `status` (DRAFT / LIVE / SUPERSEDED / WITHDRAWN), `tracking_source_code` (exactly one code from the source-code catalogue, e.g. `TRAIL-SEARCH`), `consent_wording_text`, `consent_required` (boolean), `fields[]` — each `{field_key, label, field_type, required, display_order, options[]}` with `field_type` from the closed catalogue and **exactly one** field of type `EMAIL` designated as the email field — plus `submit_label`, `change_note`, `published_at`, `superseded_by_version`, `withdrawn_at`, `withdrawal_reason_code`, `withdrawal_note`, `created_at`, `updated_at`. A version is editable only while `DRAFT`; publishing freezes every field above.
   - **Submission** — one recorded arrival of the live form, the record ConversionDesk works from. Fields: `submission_reference` (desk-minted, stable for life), `form_code`, `form_version_number` (the version it was captured against), `email_address` (lower-cased for comparison, original casing retained), `submitted_at` (the submitter's stated/observed instant, America/Denver offset, e.g. `2026-07-20T08:12:00-06:00`), `received_at` (desk-recorded instant), `tracking_source_code` (as captured), `consent_decision` (GRANTED / NOT_GRANTED), `consent_wording_version` (the `form_version_number` whose wording was displayed), `consent_stated_at`, `field_answers` (map `field_key` → value, including any hidden source-code field), `external_submission_reference` (nullable platform identifier such as a Meta `leadgen_id` or Typeform `response_id`), `state` (RECORDED / WITHDRAWN), `revision_number` (1 at capture, +1 per correction), `original_values` (frozen first-captured snapshot), `withdrawal_reason_code`, `withdrawal_note`, `withdrawn_at`, `restored_at`, `created_at`, `updated_at`. It carries no order, amount, campaign, channel or conversion reference.
   - **SubmissionEvent** — append-only audit record: `event_id`, `submission_reference`, `event_type` (RECORDED, CORRECTED, WITHDRAWN, RESTORED), `occurred_at`, `revision_number_after`, `changed_fields` (prior → new per field), `reason_code`, `note`. Form-version events (draft created, published, superseded, withdrawn) are surfaced in the version chain read rather than as a second entity.

4. **Tools** (local names; signatures, defaults and envelopes are Draft's)

   - **register_form** — mint a new form identity from `form_code`, `form_name`, `client_reference`; refuses a duplicate or malformed code. Needed so a later client form can exist without renaming `TRAIL-GUIDE`.
   - **get_form** — read one form: identity, live version number, latest version number, version chain summary, whether capture is currently open. This is the coordinator's "confirm the live form version" read.
   - **get_form_version** — read one exact version's frozen definition (also readable after supersession/withdrawal), used to confirm the source code, fields and consent wording a submission was captured against.
   - **list_form_versions** — full version chain of one form with publish/supersede/withdraw stamps and change notes.
   - **create_form_version_draft** — open the next version number in DRAFT with `tracking_source_code`, `consent_wording_text`, `consent_required`, `fields[]`, `submit_label`, `change_note`; refuses when an open draft already exists, or when the source code is not in the catalogue.
   - **update_form_version_draft** — correct any draft field before publication (only while DRAFT).
   - **discard_form_version_draft** — drop an unsent draft so a mistaken version never consumes a published number; refuses on a LIVE or already-published version.
   - **publish_form_version** — make one DRAFT version LIVE at `current_time`, stamp `published_at`, and mark the previously LIVE version SUPERSEDED with `superseded_by_version`. Refusals: no exactly-one EMAIL field, empty consent wording while `consent_required`, unknown source code, form CLOSED.
   - **withdraw_form_version** — stop a LIVE version from accepting submissions with `withdrawal_reason_code` and note; the form then has no live version and capture is refused until a replacement is published. Already-captured submissions keep their version citation.
   - **record_submission** — capture one arrival against the form's live version: `form_code`, `email_address`, `submitted_at`, `tracking_source_code`, `consent_decision`, `field_answers`, optional `external_submission_reference`; returns the minted `submission_reference` in state RECORDED. Pins `form_version_number` and `consent_wording_version` from the live version. Refusals listed in State & Rules.
   - **get_submission** — the handoff read: current email, submission time, source code, consent decision with the wording version and wording text, form and version cited, `state`, `revision_number`, `original_values`, withdrawal details, and the event trail.
   - **list_submissions** — discovery by `form_code`, `email_address`, `tracking_source_code`, `submitted_from`/`submitted_to`, `state`; the email filter is the path by which "the same case can be found later" after a correction.
   - **correct_submission** — append a revision fixing a mistyped email, a wrong submission time, a wrongly captured source code, a changed consent decision or wrong answers, with `correction_reason_code` and note; prior values stay readable and `revision_number` increments. Refuses on a WITHDRAWN submission (restore first) and enforces the same source-code/time/consent validations as capture.
   - **withdraw_submission** — set state WITHDRAWN with `withdrawal_reason_code` (test submission, duplicate, spam, subject removal request, wrong form) and note; the record and its evidence stay readable and the reference never disappears.
   - **restore_submission** — reverse a wrong withdrawal back to RECORDED with a reason code, keeping both events.
   - **list_submission_events** — audit trail filterable by submission, event type and window.
   - **get_reference_data** — the closed catalogues below.

5. **State & Rules**

   - **Form/version lifecycle** — `DRAFT → LIVE → SUPERSEDED` or `DRAFT → LIVE → WITHDRAWN`. At most one LIVE version per form. Publication is the only transition that creates capture authority; a draft never accepts submissions. A superseded or withdrawn version stays readable forever and remains the citation for submissions captured under it. (Simulator adaptation; real vendors replace a form in place, which is why version pinning is the local evidence device.)
   - **Capture eligibility** — a submission may only be recorded against the form's LIVE version; with no live version the desk refuses `FORM_NOT_LIVE`. The captured `tracking_source_code` must equal the live version's single code, otherwise `SOURCE_CODE_MISMATCH`; a code outside the catalogue is `UNKNOWN_SOURCE_CODE`. Rationale from the shared workflow: the live form version carries the code of the account that delivered the click, and the code must stay unchanged so the same case can be found later. A social-delivered lead therefore requires the coordinator to publish a version carrying `TRAIL-SOCIAL` rather than re-key an existing submission.
   - **Temporal rules** — `submitted_at` must be at or after the cited version's `published_at` (`SUBMISSION_BEFORE_FORM_VERSION`) and not after `current_time` (`FUTURE_SUBMISSION_TIME`); `received_at` defaults to `current_time`. No tolerance, no skew is invented. Opening fixture: `TRAIL-GUIDE` version 1 is LIVE, published before 08:12 MDT on 20 July 2026, carrying `TRAIL-SEARCH`; Marisol Quintana's submission is recorded at `2026-07-20T08:12:00-06:00` with consent GRANTED, state RECORDED, revision 1.
   - **Consent evidence** — the wording shown comes from the cited version; `consent_wording_version` always equals `form_version_number` at capture and a submission may not cite another version's wording. When the version sets `consent_required`, a NOT_GRANTED decision is refused `CONSENT_REQUIRED` (mirrors a required custom-disclaimer checkbox). Where consent is optional, a NOT_GRANTED decision is recorded and travels unchanged in the handoff. A later change of stated consent is a correction (`GRANTED→NOT_GRANTED` or back), not a withdrawal of the submission. Consent revocation by the customer in the client's ledger is SalesLedger's fact, not this desk's; LeadForms never asserts it.
   - **Email as the matching key** — the email field is required and validated (`INVALID_EMAIL`); a correction that changes it is consequential and must carry a reason code, retain `original_values`, and increment `revision_number` so a downstream reader can tell a corrected key from an as-captured one. LeadForms does not decide whether an email matches a sales event.
   - **Duplicate control (local, limited)** — the desk refuses a second submission with the same `form_code` and `external_submission_reference` (`DUPLICATE_EXTERNAL_REFERENCE`), covering re-synced platform leads. It does **not** deduplicate by email or time: two genuine submissions by one person are possible, and one-submission-per-order-and-type is ConversionDesk's rule.
   - **Withdrawal/replacement coverage** — a submission that should never have counted (test, spam, duplicate, subject removal request, wrong form) is WITHDRAWN, never deleted; a wrongly withdrawn one is RESTORED. A form version found to carry a wrong source code or wrong consent wording is withdrawn and replaced by a new numbered version; the wrong submissions are corrected individually with reason codes. There is no path that rewrites a published version or a submission's captured history.
   - **Unknowns left to Draft** — the local reference format for `submission_reference` and `event_id`, whether a `CLOSED` form status needs its own tool, list pagination envelopes, and error JSON shapes.

6. **Reference Data** (validated on every write; `get_reference_data` serves them)

   - **Tracking source codes** (mirror of CampaignBoard's plan mapping, seeded for `RGO-TRAIL26`): `TRAIL-SEARCH` → `PAID_SEARCH`; `TRAIL-SOCIAL` → `PAID_SOCIAL`; `TRAIL-RADIO` → `LOCAL_RADIO`. The channel-code column is a read-only label; LeadForms does not enforce or compute attribution. New codes arrive only when the plan declares them — this is a mirrored lookup, not a closed eligibility catalogue.
   - **Field types**: `TEXT`, `EMAIL`, `PHONE`, `TEXTAREA`, `SELECT`, `CHECKBOX`, `HIDDEN`.
   - **Consent decisions**: `GRANTED`, `NOT_GRANTED`.
   - **Form/version statuses**: `ACTIVE`, `CLOSED` (form); `DRAFT`, `LIVE`, `SUPERSEDED`, `WITHDRAWN` (version). **Submission states**: `RECORDED`, `WITHDRAWN`.
   - **Correction reason codes**: `EMAIL_TYPO`, `NAME_TYPO`, `WRONG_SUBMISSION_TIME`, `WRONG_SOURCE_CODE`, `CONSENT_RESTATED`, `WRONG_FIELD_VALUE`.
   - **Withdrawal reason codes**: `TEST_SUBMISSION`, `DUPLICATE_SUBMISSION`, `SPAM`, `SUBJECT_REMOVAL_REQUEST`, `WRONG_FORM`, `CAPTURED_IN_ERROR`. **Restore reasons**: `WITHDRAWN_IN_ERROR`, `SUBJECT_RECONSIDERED`.
   - **Form-version withdrawal reasons**: `WRONG_SOURCE_CODE`, `WRONG_CONSENT_WORDING`, `WRONG_FIELDS`, `FORM_RETIRED`.
   - **Prerequisite data**: the `TRAIL-GUIDE` form and its version 1 definition (fields, `TRAIL-SEARCH`, consent wording, `consent_required = true`), plus the one opening submission. The consent wording text itself is a scenario choice, not a sourced value.

7. **Response Examples** — Documented source shapes below are the grounding for fields; the local record, list and error envelopes are Draft's. No structured wire contract was supplied for this member.

   Meta Marketing API, Lead Ads lead retrieval (`GET /{leadgen-id}`) — documented in Meta's Lead Ads reference; shape stable across recent Graph versions, exact optional fields vary by ad type. `created_time` is the submission instant; `field_data` is the ordered answer array (note `values` is an array, not a scalar); consent evidence is a separate array of checkbox results:
   ```json
   {
     "id": "1234567890123456",
     "created_time": "2026-07-20T14:12:00+0000",
     "form_id": "987654321098765",
     "ad_id": "112233445566778",
     "field_data": [
       {"name": "email", "values": ["marisol.quintana@example.com"]},
       {"name": "full_name", "values": ["Marisol Quintana"]}
     ],
     "custom_disclaimer_responses": [{"checkbox_key": "share_with_agency", "is_checked": true}],
     "platform": "mobile",
     "is_organic": false
   }
   ```
   Typeform Responses API (`GET /forms/{form_id}/responses`) — `submitted_at` is ISO-8601 with offset, `hidden` carries the tracking parameter values passed on the form URL (the real-world counterpart of the version's tracking source code), and answers are typed per field:
   ```json
   {
     "response_id": "abc123xyz",
     "landed_at": "2026-07-20T14:10:11Z",
     "submitted_at": "2026-07-20T14:12:00Z",
     "hidden": {"source": "TRAIL-SEARCH"},
     "answers": [
       {"field": {"id": "f1", "type": "email", "ref": "email"}, "type": "email", "email": "marisol.quintana@example.com"}
     ],
     "metadata": {"referer": "https://riograndeoutfitters.example/trail-guide"}
   }
   ```
   HubSpot Forms API v3 — submission (`POST /submissions/v3/integration/submit/{portalId}/{formGuid}`) accepts `fields[]`, `context{}` and `legalConsentOptions.consent{consentToProcess, text, communications[]}`, and returns only `{ "redirectUri": ..., "inlineMessage": ... }`: **no submission identifier and no stored-record read**, which is why LeadForms mints its own `submission_reference` and owns the record (adaptation). Correction and withdrawal have no vendor counterpart in any of the three APIs — Meta and Typeform responses are immutable and HubSpot exposes no edit/delete on a submission — so those are simulator-local paths supported by the business evidence that mistyped, test and removal-request submissions occur.