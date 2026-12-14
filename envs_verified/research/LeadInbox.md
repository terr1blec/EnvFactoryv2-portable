1. **Direction**
LeadInbox — the intake coordinator's inbox of record for Marlow Equipment's inside-sales office in Spokane: it normalizes website-form and Inland Hospitality Expo badge-scan inquiries, finds and merges duplicates into one surviving lead reference, records the source campaign code and the contact's stated per-channel consent, and keeps merges, splits, corrections and voids inspectable for LeadDesk, AccountBook and CampaignRoster.

2. **Overview**
The operator is the intake coordinator. Two connected workflows live here: (a) *normalize-and-deduplicate* — each inbound submission is recorded with its own reference, channel, claimed submission time, office receipt time, normalized match keys and provenance, then duplicate candidates are surfaced and merged into one surviving lead; (b) *attribution-and-consent capture* — the surviving lead carries the source campaign code captured at intake and the contact's stated consent per channel (email, phone), which downstream members read but do not edit here. Correction paths cover mistaken merges (split, then re-merge with a different survivor), mis-keyed contact data, wrong source codes, wrong consent capture, and wrongly voided inquiries.

No vendor product is designated for this member, so the report grounds behavior in the lead-intake, merge and consent contracts of the three mainstream CRM platforms whose semantics this workflow mirrors: Salesforce Sales Cloud (Lead object, "Merge Leads" REST resource, Duplicate Management), Microsoft Dynamics 365 Sales Web API v9.2 (`lead` entity, `Merge` action), and HubSpot CRM API v3 (contact merge, communication preferences). **Verification limit:** this run has no search or extract tools, so no documentation page was re-opened; the facts below are recalled from those developer guides and are marked where the exact envelope or key is uncertain. LeadInbox has no public source API of its own, and its record/list/error JSON is left to Draft.

Scope exclusions, stated once: no qualification facts (need, site count, replacement timeline, budget band, decision maker) — those belong to LeadDesk; no organization/contact/opportunity creation or lead conversion — AccountBook; no campaign definition or authoritative consent — CampaignRoster; no appointment inventory or booking — DemoCalendar. There is no draft state: an intake record is complete when it is received (channels in scope are website form and expo badge scan only, not phone walk-ins).

3. **Entities**

**Inquiry / lead record (one record type).** Every inbound submission is a lead record with its own reference, exactly as a CRM stores each web-form submission as a Lead before merging. There is no separate "raw inquiry" object; the survivor of a merge is simply the lead record whose reference survives.

| Field | Type / constraint | Notes |
|---|---|---|
| `lead_reference` | string, stable, immutable | Issued at record creation. Grounded pattern: the record identifier is created once and the merge master keeps its identifier (Salesforce "Merge Leads" retains the master Id; Dynamics keeps the target `leadid`). A readable local format (e.g. `LI-2026-0007`) is a simulator choice; CRM ids are opaque 15/18-char ids. |
| `intake_channel` | closed: `WEBSITE_FORM`, `EXPO_BADGE_SCAN` | Both channels are in scope at opening; the expo channel is bound to 14–15 July 2026. |
| `source_campaign_code` | string, closed against reference data | The code the inquiry is attributed to (expo vs website). Analogous to Salesforce `LeadSource`/`CampaignMember.CampaignId` and Dynamics `lead.campaignid`; a single code field rather than a campaign-membership object is an adaptation. |
| `received_at` | ISO-8601 instant with offset, immutable | When the office system ingested the submission. Analogous to CRM `CreatedDate`. |
| `submitted_at` | ISO-8601 instant with offset, nullable | As claimed by the source (form timestamp or badge-scan time). Evidence only; never overrides `received_at`. |
| `external_reference` | string, nullable | Form submission id or badge/scan id from the source system. |
| `company_name` (as submitted) + `company_name_key` | string; normalized key | Key collapses whitespace, case and trailing legal suffixes (`Inc`, `LLC`, `Co`); the as-submitted value is retained separately. |
| `contact_first_name`, `contact_last_name` | string, nullable first | At least one of last name or full contact name required (Salesforce requires `LastName`; `Company` is required on Lead create). |
| `contact_title` | string, nullable | |
| `email` (as submitted) + `email_key` | string; lowercase-trimmed key | |
| `phone` (as submitted) + `phone_key` | string; digits normalized to E.164 `+1XXXXXXXXXX` | |
| `website` (as submitted) + `domain_key` | string; host-only key (strip scheme, `www.`, path) | |
| `city`, `state`, `postal_code` | string, nullable | |
| `interest_note` | string, nullable | Free-text "what are you interested in" from the form / booth note. |
| `intake_state` | closed: `UNPROCESSED`, `ACTIVE`, `MERGED`, `VOID` | Opening fixtures are all `UNPROCESSED`. Only `ACTIVE` is eligible for LeadDesk qualification. `MERGED` is the inspectable duplicate case, not a separate case. |
| `merged_into_lead_reference` | string, nullable | Set when `intake_state = MERGED`. |
| `void_reason_code`, `voided_at`, `void_note` | nullable | |
| `lineage_version` | integer, monotonic | Incremented on every merge, split, correction and state change. Local construct so LeadDesk can detect that its stored reference or version has gone stale; no vendor equivalent beyond record `SystemModstamp`. |
| `original_source_campaign_code` | string | First-acquisition attribution, frozen once set (HubSpot "Original Source" vs "Latest Source" distinction). |
| `consent_statements` | list, per channel | See below. |

**Stated consent statement (child of a lead).** Per-channel evidence of what the contact said at intake: `channel` (`EMAIL` | `PHONE`), `status` (`GRANTED` | `DECLINED` | `NOT_STATED`), `basis` (`WEB_FORM_CHECKBOX` | `EXPO_BADGE_CONSENT_NOTICE` | `VERBAL_AT_BOOTH` | `CONTACT_WITHDRAWAL`), `scope` (`EVENT_FOLLOW_UP` | `GENERAL`), `stated_at`, `recorded_at`, `supersedes_statement_id`, `carried_from_lead_reference` (nullable). One current statement per channel; superseded statements stay readable. **This is evidence, not authority** — CampaignRoster owns canonical campaign membership and per-channel consent; LeadInbox's statement is the intake record CampaignRoster and the rep read. Vendor grounding is partial: HubSpot's communication-preferences API models status per subscription type with a legal basis and timestamp, and CRM leads carry do-not-contact flags (`Donotemail`/`donotphone` on Dynamics `lead`), but neither platform has a "stated at intake, scope-limited" object — that structure is a local business model, marked as such.

**Merge lineage (event, not a record).** Append-only entries naming survivor, merged references, reason code, actor and instant. Needed because the brief requires merges and splits to stay inspectable; this is an **adaptation**: Salesforce deletes the merged records on merge, HubSpot documents contact merges as permanent and irreversible, and Dynamics deactivates the subordinate (which at least stays queryable). None of the three offers split/unmerge, so `split_merged_lead` is a simulator capability, not a vendor one.

**Duplicate candidate (computed read, not stored).** Returned per candidate: `candidate_lead_reference`, `matched_keys` (list of `{key_type: EMAIL|PHONE|DOMAIN|COMPANY_NAME, submitted_value, existing_value, match_type: EXACT|NORMALIZED|FUZZY}`), `match_confidence` (integer 0–100), and the conflicting fields. Grounded in Salesforce Duplicate Management, whose `DuplicateResult`/`MatchResult` expose `MatchConfidence` and `FieldDiffs` and whose matched sets persist as `DuplicateRecordSet`/`DuplicateRecordItem`.

4. **Tools** (capabilities and constraints; names/signatures/envelopes are Draft's)

- **`get_reference_data`** — intake channels, source campaign codes, merge reason codes, void reason codes, consent channels/statuses/bases/scopes, match key types and confidence bands. Prerequisite for every write that takes a code.
- **`list_leads`** — filter by `intake_state`, `intake_channel`, `source_campaign_code`, `received_at` window, and normalized-key value; paginated. This is how the coordinator "filters the unprocessed inquiries by the expo source code and by website form".
- **`get_lead`** — full readback: as-submitted values, normalized keys, channel, both timestamps, `intake_state`, source campaign codes, current and superseded consent statements, merge lineage (survivor and merged references), void details, `lineage_version`. Must expose `intake_state` and `merged_into_lead_reference` so LeadDesk can see that a stored reference has become `MERGED`.
- **`record_inquiry`** — creates one intake record. Requires `intake_channel` and channel-appropriate fields: for `WEBSITE_FORM`, at least company/contact name plus one contact channel and the form's consent checkbox outcome; for `EXPO_BADGE_SCAN`, the scan/badge reference and the booth consent-notice outcome. Sets `received_at` (default: now) and optional claimed `submitted_at`; computes normalized keys; state `UNPROCESSED`. Refuses a `submitted_at` later than `received_at`, and refuses a source code not in reference data.
- **`correct_inquiry`** — corrects as-submitted values (name, company, email, phone, website, location, note, `received_at`) with a mandatory reason and an appended event; recomputes normalized keys and `lineage_version`. Refuses on `MERGED` or `VOID` records (recovery: split or restore first) so a subordinate record cannot silently diverge from the survivor.
- **`find_duplicate_candidates`** — takes a lead reference (or explicit email/phone/domain/company) and returns candidates with matched keys and confidence. Read-only; used before merging and again after a contact-data correction.
- **`merge_leads`** — survivor reference, one or more duplicate references, merge reason code, optional note. Preconditions: survivor and all duplicates are `ACTIVE` or `UNPROCESSED` and distinct; at least one matched key is present unless the reason code is an explicit manual-override code with a note; the survivor is not `VOID`. Effects: survivor keeps its reference and becomes `ACTIVE`; duplicates become `MERGED` with `merged_into_lead_reference`; blank survivor fields are filled from the duplicates (documented Salesforce behavior: the master's values win and blanks are populated from merged records); `original_source_campaign_code` is frozen from the earliest-received record and the current `source_campaign_code` follows the latest touch; consent statements are carried per the rule in §5; one lineage event per merge. Salesforce caps a merge at three records (master plus two) and requires delete permission on the merged records — carry a batch cap and note it.
- **`split_merged_lead`** — restores one `MERGED` record to `ACTIVE` with a reason and event; unwinds values and consent statements that were carried from that record into the survivor and re-evaluates the survivor's source codes; increments `lineage_version` on both. This is the correction path for a wrong pair or wrong survivor (follow with a fresh `merge_leads` naming a different survivor, which changes the surviving lead reference).
- **`void_inquiry`** — reason code plus note; sets `VOID`. Refuses on a survivor that still has `MERGED` children (recovery: split them first). Refuses on an already-void record.
- **`restore_inquiry`** — returns a `VOID` record to `UNPROCESSED`/`ACTIVE` with a reason and event; keeps the void entry readable.
- **`record_source_campaign`** — sets or supersedes the source campaign code on an `ACTIVE`/`UNPROCESSED` lead with a basis and event; refuses an unknown code and refuses on `MERGED`/`VOID`.
- **`record_stated_consent`** — records a per-channel statement (`GRANTED`/`DECLINED`/`NOT_STATED`) with basis and scope; supersedes the prior statement for that channel and appends an event. Allowed on `ACTIVE`/`UNPROCESSED` leads; refused on `MERGED`/`VOID`. Must not be presented as changing campaign consent — CampaignRoster is the authority.
- **`confirm_intake`** — the intake completion step: `UNPROCESSED` → `ACTIVE`, requiring a source campaign code and a recorded consent outcome for each channel the contact supplied; appends an event. `ACTIVE` is the state LeadDesk qualifies against.
- **`list_intake_events`** — append-only audit across received/corrected/merged/split/voided/restored/source/consent/confirmed events, filterable by lead reference, event type and time window; this is the inspectability surface for merges, splits and voids.

5. **State & Rules**

*Normalization (source-grounded keys, local rules).* Email key = trim + lowercase. Phone key = digits only, `+1` NANP format; a 10-digit local number is accepted as `+1`. Domain key = host only. Company key = trim, collapse internal whitespace, case-fold, drop trailing legal suffix — used for matching only, never written back over the as-submitted value. Normalization is deterministic and re-run on every `correct_inquiry`.

*Duplicate detection and confidence bands (adaptation of Salesforce matching rules).* `EMAIL` exact = 100; `PHONE` exact = 95; `DOMAIN` exact = 90; `COMPANY_NAME` normalized = 70 (fuzzy variants lower). A company-name-only match is never sufficient to merge on its own: two different people at the same restaurant group are two leads, and `merge_leads` must refuse a company-name-only merge unless a manual-override reason code and note are supplied. This is the main mistaken-identity path and is covered by `split_merged_lead`.

*Merge semantics.* Survivor reference is retained; duplicates become `MERGED` and remain readable (adaptation: real platforms delete or deactivate the subordinate). Field precedence: survivor wins, blanks filled from duplicates; where two duplicates disagree on a filled survivor field, the survivor keeps its value and the conflict is recorded on the merge event. Attribution: `original_source_campaign_code` from the earliest `submitted_at`/`received_at` record (frozen), current code from the latest. Consent on merge: the most recent `stated_at` statement per channel governs; if the survivor has `NOT_STATED` for a channel and a duplicate has a stated value, the duplicate's statement is carried with `carried_from_lead_reference` set. This is a local business rule (platform merges simply keep the master's values) and must be labelled as such.

*Split semantics.* Restores the subordinate; any survivor value or consent statement that was carried from the restored record is unwound and the survivor's `lineage_version` increments. Splitting does not by itself invalidate LeadDesk's qualification; changing the surviving lead reference (split, then re-merge onto a different survivor) does — the old reference becomes `MERGED`, so a qualification keyed to it no longer stands and must be re-recorded. Caller assertions cannot override this: a downstream member cannot declare a `MERGED` reference current.

*Void and restore.* Void is terminal for the record but reversible only through `restore_inquiry`, which appends evidence rather than erasing the void. A survivor with merged children cannot be voided (children would be orphaned) — split first. Voiding does not delete the intake evidence.

*Time rules.* `received_at` is the office's own ingestion instant and is authoritative for ordering and for the "unprocessed since" view; `submitted_at` is the source's claim and may predate it (expo badge scans 14–15 July 2026 imported after the event; weekend web forms 18–19 July 2026). A claimed `submitted_at` after `received_at` is refused rather than stored, and no tolerance or clock-skew allowance is applied. Opening instant for this member is 2026-07-20T16:00:00Z (09:00 America/Los_Angeles); office hours 08:00–17:30 local Mon–Fri bound any "today" views.

*Consent rules.* One current statement per channel, superseded statements readable; `CONTACT_WITHDRAWAL` may set `DECLINED` after a `GRANTED`, but LeadInbox only records the evidence — it must not claim to cancel a booked demo (DemoCalendar rule) or to change campaign consent (CampaignRoster rule). Absence of a statement is `NOT_STATED`, not `DECLINED`, and must not block `confirm_intake` when the channel was supplied.

*Correction coverage.* Wrong pair merged → split; wrong survivor → split then re-merge; typo'd email/phone that hid a duplicate → correct, then `find_duplicate_candidates` again; wrong source code on a web form → `record_source_campaign` supersede; operator ticked the wrong consent box → `record_stated_consent` supersede with the correcting basis; inquiry wrongly voided as spam → restore. Each appends an event and bumps `lineage_version`.

*Unresolved (left to Draft).* Whether `lineage_version` is per-lead or office-wide; whether the survivor's current source code should follow latest touch or stay pinned to the expo code (business argues both — the shared brief only fixes that the intake source code is recorded and passed on); whether merge batches above three records are supported; the exact void/merge reason-code catalog.

6. **Reference Data**

*Intake channels* (closed, needed by `record_inquiry`/`list_leads`): `WEBSITE_FORM`, `EXPO_BADGE_SCAN`.

*Source campaign codes* (closed catalog, representative entries — the fixtures and the CampaignRoster side must agree on the same strings; these are proposed, not vendor codes):

| Code | Meaning | Window |
|---|---|---|
| `EXPO-IHE-2026` | Inland Hospitality Expo, Spokane Convention Center | 2026-07-14 → 2026-07-15 |
| `WEB-2026Q3-GENERAL` | Website general contact/quote form, Q3 2026 selling period | to 2026-09-30 |
| `WEB-2026Q3-DEMO` | Website "request a demo" form | to 2026-09-30 |

*Merge reason codes:* `EVENT_AND_WEB_DUPLICATE`, `SAME_CONTACT_REPEAT_SUBMISSION`, `BADGE_AND_FORM_SAME_PERSON`, `MANUAL_OVERRIDE_WITH_NOTE`.
*Void reason codes:* `SPAM_OR_BOT`, `TEST_SUBMISSION`, `VENDOR_SOLICITATION`, `INCOMPLETE_CONTACT_DETAILS`, `CONTACT_REQUESTED_REMOVAL`, `OTHER_WITH_NOTE`.
*Consent:* channels `EMAIL`, `PHONE`; statuses `GRANTED`, `DECLINED`, `NOT_STATED`; bases `WEB_FORM_CHECKBOX`, `EXPO_BADGE_CONSENT_NOTICE`, `VERBAL_AT_BOOTH`, `CONTACT_WITHDRAWAL`; scopes `EVENT_FOLLOW_UP`, `GENERAL`.
*Match key types and bands:* `EMAIL` 100, `PHONE` 95, `DOMAIN` 90, `COMPANY_NAME` 70 (as above).

No USD amounts, durations or units of measure are needed in this member; those belong to DealDesk and DemoCalendar. Opening prerequisite data: a small set of `UNPROCESSED` inquiries across both channels, including at least one restaurant group that submitted a badge scan at the expo and a website form, plus several other single-submission inquiries from restaurants and hotels — no merge, no source code assignment, no consent statement, no confirmed lead exists at the opening instant.

7. **Response Examples**

Verification limit: no source was re-opened in this run, so the shapes below are recalled from the named guides and their exact keys should be treated as indicative. LeadInbox has no verified vendor response of its own — its record, list, pagination and error JSON must be defined by Draft against the field contracts in §3 and the rules in §5.

Salesforce, "Merge Leads" (REST API Developer Guide; recalled, keys approximate) — request `POST /services/data/vXX.X/sobjects/Lead/merge`:

```json
{
  "masterRecord": { "Id": "00Q000000000001AAA" },
  "recordToMergeIds": ["00Q000000000002AAA"]
}
```

Response carries the surviving record id and the consumed ids, e.g. `{"id": "...", "mergedRecordIds": ["..."], "success": true, "errors": []}` (`updatedRelatedIds` also appears where related records are reparented). Note the survivor's id is the master id, and the merged ids cease to be readable — which is exactly why LeadInbox's `MERGED` state and split path are adaptations.

Dynamics 365 Web API v9.2, `Merge` Action (Web API Reference; recalled):

```json
{
  "Target": { "leadid": "00000000-0000-0000-0000-000000000001", "@odata.type": "Microsoft.Dynamics.CRM.lead" },
  "Subordinate": { "leadid": "00000000-0000-0000-0000-000000000002", "@odata.type": "Microsoft.Dynamics.CRM.lead" },
  "PerformParentingChecks": false
}
```

The response is a `MergeResponse` naming the target; the subordinate is deactivated rather than deleted, which is the closest real precedent for an inspectable merge.

HubSpot CRM API v3 merges two records at a time (`POST /crm/v3/objects/contacts/merge` with `primaryObjectId` and `objectIdToMerge`) and documents the merge as permanent; HubSpot's communication-preferences read returns per-subscription status with a legal basis and timestamp. Neither is reproduced here because LeadInbox's consent record is intake evidence with scope, not a subscription status.