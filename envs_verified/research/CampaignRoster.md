1. **Direction**
CampaignRoster — the marketing coordinator's campaign membership and consent register for Marlow Equipment's Spokane inside-sales office. It fills the consent-and-contactability gap in the SalesOffice ecosystem: the one place that owns *which channel may carry a message to a contact*, which no other member (LeadInbox, LeadDesk, AccountBook, DemoCalendar, DealDesk) is allowed to assert or edit.

2. **Overview**
One signed-in operator (the marketing coordinator) works three connected jobs: (a) maintain the campaign register — one record per intake source with a unique source code, so the expo badge-scan roster and the website-form roster are addressable by code; (b) enrol a contact reference produced by AccountBook as a member of a campaign, recording the channel-level consent the contact stated at intake and any later opt-out; (c) serve a **contactability read** that DemoCalendar and the rep consume to decide which channels may carry a demo confirmation — sales can read it, never write it.

Scope boundary (stated once): CampaignRoster does **not** send email/SMS, hold email addresses or phone numbers as destinations, deduplicate leads, qualify leads, create accounts/opportunities, book demos, or price deals. It holds campaign records, membership records, consent versions and the derived contactability answer only. Consent withdrawal after a booking has no effect here on any appointment — the appointment's fate belongs to DemoCalendar.

Source basis: the per-channel permission, member-status and opt-out semantics are grounded in the **Mailchimp Marketing API v3 (Intuit Mailchimp, `3.0`), "List members" and "Marketing permissions" documentation** (developer reference for `POST/PATCH/GET /3.0/lists/{list_id}/members…` plus the API errors reference), consulted from knowledge in this no-web-access run; documentation names are cited rather than linked. Two things are *not* verified against that source and are labelled adaptations below: a campaign registry keyed by an intake **source code** (Mailchimp's `campaigns` resource is an email send, not an intake-source registry), and **phone**-channel consent (Mailchimp's `marketing_permissions` are email-scoped). CRM-style campaign membership (Salesforce `Campaign`/`CampaignMember`) was considered and rejected as a wire source so the report does not blend two vendors.

3. **Entities**

- **Campaign** — the register entry for one intake source. Fields: `campaign_id` (local, stable), `name`, `source_code` (operator-supplied, unique, case-insensitive-unique, e.g. `EXPO2026`, `WEB-Q3-2026`; immutable once members are enrolled), `source_type` (closed catalog: `expo_badge_scan`, `website_form`, `inbound_phone`, `referral`), `status` (`open` | `closed`), `starts_on` / `ends_on` (dates, optional), `description`, `created_at`. Relationships: one campaign → many memberships. *Adaptation:* Mailchimp has no source-code campaign register; the shape is grounded in the business need for the expo roster to be citable by the same source code LeadInbox captured.

- **Membership** — one contact's enrolment in one campaign. Fields: `membership_id` (local), `campaign_id`, `contact_ref` (opaque AccountBook contact reference — the only contact identity held here), `lead_ref` (optional opaque LeadInbox surviving-lead reference, evidence of where the enrolment came from), `source_code` (copied from the campaign at enrolment so the roster row is self-describing), `status` (`active` | `withdrawn` | `voided`), `enrolled_at`, `withdrawn_at`/`withdrawal_reason`, `last_changed`. Idempotency: unique per (`campaign_id`, `contact_ref`) — a repeat enrolment returns the existing membership. *Grounded analogue:* Mailchimp member resources are unique per list and are updated by `PATCH`, not duplicated.

- **Consent record** (versioned, append-only) — one channel-level consent decision for one contact reference. Fields: `consent_id`, `contact_ref`, `channel` (`email` | `phone`), `status` (`granted` | `withdrawn`), `basis` (closed catalog, see Reference Data), `statement_text` and `statement_version` (the wording the contact saw/agreed to), `captured_at` (UTC ISO-8601 instant; the analogue of Mailchimp's `timestamp_opt`), `effective_at`, `source_code` / `campaign_id` (where the consent was obtained), `evidence_ref` (opaque lead/call reference), `withdrawal_reason` (required when `status = withdrawn`), `supersedes_consent_id`, `voided` flag + `void_reason`, `recorded_at`. Relationship: many consent records per contact reference per channel; the **latest non-voided record by `effective_at`** is the standing one. This record is the local equivalent of one element of Mailchimp's `marketing_permissions[]` array plus the member-level `status`, split into its own versioned record because the same contact is enrolled in several campaigns.

- **Contactability read** (derived, not stored) — per contact reference: `contact_ref`, `as_of`, `channels: [{channel, usable, standing_status, reason_code, consent_id, effective_at}]`, `usable_channels: []`. Never persisted as authority; recomputed on read.

Excluded on purpose: no email address or phone number is stored here (the read returns *channels*, not destinations), so the register cannot be used as a send list.

4. **Tools** (local names/signatures are Draft's; capabilities and preconditions below)

Register maintenance
- `create_campaign` — inputs: name, source_code, source_type, optional starts_on/ends_on, description. Refuses a duplicate source code (case-insensitive) with a field-level conflict; returns the campaign with its id.
- `update_campaign` — corrects name, source_type, dates or description. `source_code` is correctable only while the campaign has no memberships; afterwards the refusal names the correction path (create a replacement campaign and move memberships), so an already-cited roster code never silently changes meaning.
- `close_campaign` — flips `open` → `closed`; after this, new enrolments are refused but consent and contactability reads continue. Reopen is not offered (a new campaign is the path).
- `get_campaign`, `list_campaigns` (filter by source_code, source_type, status).

Membership
- `enroll_member` — inputs: campaign (id or source_code), contact_ref, optional lead_ref, optional enrolled_at (defaults to now, never future). Preconditions: campaign exists and is `open`; contact_ref is a non-empty opaque reference. Effects: creates the membership (or returns the existing one unchanged) carrying the campaign's source_code. Refusals: closed campaign, unknown campaign, blank contact_ref.
- `get_membership`, `list_campaign_members` (by campaign, status).
- `withdraw_membership` — records `withdrawn` with a reason (e.g. wrong contact enrolled, duplicate roster row) and keeps the row readable; does **not** touch consent records, because consent is per contact, not per campaign.
- `correct_membership` — fixes a mis-keyed `lead_ref`/`contact_ref` before any consent record cites the membership; after that, the path is withdraw + re-enrol, so no standing consent is silently re-attached to a different person.

Consent
- `record_consent` — inputs: contact_ref, channel, basis, statement_version (+ text), optional source_code/campaign, optional evidence_ref, captured_at (defaults now; may be back-dated to the actual intake instant but never into the future). Effects: appends a `granted` record superseding the prior standing record for that channel. Re-granting after a withdrawal is the supported re-consent path.
- `withdraw_consent` — inputs: contact_ref, channel, reason_code, effective_at (must be ≥ the standing grant's `captured_at`), optional note. Effects: appends a `withdrawn` record; contactability for that channel immediately becomes not usable.
- `correct_consent` — voids a wrong record (wrong channel, wrong contact, wrong instant, wrong statement version) with a `void_reason` and re-issues the corrected record; the voided record stays readable and never counts as standing.
- `get_contact_consent` — the standing record per channel for one contact reference, with history references.
- `get_contactability` — the sales-facing read described in Entities; must be answerable for a contact that has never been enrolled or has no consent on record (returns not-usable with `no_consent_on_record`), because the rep may ask before enrolment.
- `list_consent_events` / `list_membership_events` — append-only audit readback (who recorded what, when, superseding what).

Deliberately omitted: any send/dispatch tool, any destination mutation, any bulk import, and any tool that would let the sales rep write consent.

5. **State & Rules**

- **Ownership.** Consent and campaign membership are owned here; LeadInbox's "stated consent" and AccountBook's contact reference are *evidence and keys*, not authority. Callers may not assert a consent state; they read `get_contactability`. *Simulator rule grounded in the ecosystem brief.*
- **Standing consent.** For a (contact_ref, channel) pair the standing record is the non-voided record with the greatest `effective_at` (ties broken by `recorded_at`). A `withdrawn` standing record blocks the channel; absence of any record blocks it with `no_consent_on_record`. Mailchimp's documented behaviour is the same shape: a member carries `status` plus a `marketing_permissions[]` entry whose `enabled` boolean governs that permission (Mailchimp Marketing API v3, list-members reference).
- **Opt-out is sticky until re-consent.** Withdrawal is terminal for that grant; the only way back is a new `record_consent` (re-consent), which is itself versioned. A withdrawal is never edited into a grant.
- **Contactability derivation.** `usable = true` iff standing status is `granted` **and** the membership (if any) for the contact is not `withdrawn`/`voided` **and** no later withdrawal exists. It returns *channels*, never destinations. A contact with phone consent only yields `usable_channels: ["phone"]` — this is exactly the ecosystem rule that "a contact with no email consent can still be booked; the booking simply carries a phone confirmation instead", which is a *downstream* decision DemoCalendar makes from this read.
- **Timing.** All instants stored UTC ISO-8601 and displayed `America/Los_Angeles` (PDT, UTC−7) at opening; office hours 08:00–17:30 local Mon–Fri are a display/validation convention, not a gate on recording a consent captured at the expo on 14–15 July 2026. `captured_at`/`enrolled_at` may not be in the future relative to the member's current time (2026-07-20T16:00:00Z at open); `effective_at` of a withdrawal may not precede the grant it withdraws.
- **Idempotency & duplicates.** Enrolment is idempotent per (campaign, contact_ref) and returns the existing membership; a merged/split duplicate in LeadInbox never creates a second roster row here because the key is the surviving contact reference.
- **Correction coverage.** Mis-keyed source code (correct only while empty, else replacement campaign), wrong contact enrolled (withdraw + re-enrol), wrong channel or wrong instant on a consent (void + re-issue via `correct_consent`), mistaken withdrawal (void the withdrawal record and re-issue, or re-consent), and an unsent/never-enrolled case (nothing exists — a campaign may sit open with an empty roster). No path deletes evidence.
- **Withdrawal does not reach backwards.** A consent withdrawal recorded after a demo was booked changes `get_contactability` from that instant forward only; it does not cancel, amend or void any appointment, and CampaignRoster exposes no operation that could. *Ecosystem rule.*
- **Unknowns for Draft.** Whether a contact reference is validated against AccountBook at enrolment (recommended: accept opaque, do not validate, because the register must be readable without the peer) and the exact local response envelopes are Draft's calls. Mailchimp's own "member status" vocabulary is richer than this register needs; the mapping used here is: `subscribed`→`granted`, `unsubscribed`/`cleaned`/`archived`→`withdrawn` (with reason codes), `pending`→not modelled (double opt-in is out of scope).

6. **Reference Data**

Prerequisite and lookup data (a few representative entries each; closed catalogs unless noted):

| Table | Entries | Needed by |
|---|---|---|
| `channel` | `email` (Email address — confirmation by email), `phone` (Telephone call — confirmation by phone) | consent records, contactability read |
| `consent_status` | `granted`, `withdrawn` | standing-consent resolution |
| `consent_basis` | `stated_at_intake` (contact stated consent on the web form / badge scan), `written_opt_in` (signed or emailed opt-in), `existing_relationship` | `record_consent` |
| `withdrawal_reason` | `contact_opt_out`, `spam_complaint`, `hard_bounce`, `administrative_correction` | `withdraw_consent`, `correct_consent` |
| `source_type` | `expo_badge_scan`, `website_form`, `inbound_phone`, `referral` | `create_campaign` |
| `campaign_status` | `open`, `closed` | enrolment eligibility |
| `membership_status` | `active`, `withdrawn`, `voided` | roster reads, contactability |
| `statement_version` | e.g. `demo-confirm-v1` ("Marlow Equipment may contact me about this inquiry by email"), `demo-confirm-phone-v1` | `record_consent` — the wording a consent is bound to |

Opening campaigns (fixed by the shared facts: "the expo campaign roster is open"; the expo ran 14–15 July 2026 at the Spokane Convention Center; Q3 2026 selling period runs to 2026-09-30):

| campaign_id | name | source_code | source_type | status | dates |
|---|---|---|---|---|---|
| `camp_expo2026` | Inland Hospitality Expo 2026 | `EXPO2026` | `expo_badge_scan` | `open` | 2026-07-14 … 2026-07-15 |
| `camp_webq3` | Website inquiries — Q3 2026 | `WEB-Q3-2026` | `website_form` | `open` | 2026-07-01 … 2026-09-30 |

Both rosters open with **no members and no consent records**: no lead is deduplicated or qualified at 09:00 on Monday 20 July 2026, so no contact reference exists to enrol yet. Contact references, membership rows and consent rows are created only through the workflow at the proper time. All reference data above is local (source attributes such as Mailchimp's permission ids are not imported; no conversion or classification is invented to make the AccountBook→CampaignRoster handoff work — the register simply accepts the peer's opaque contact reference).

7. **Response Examples**

Verified source shapes (Mailchimp Marketing API v3, list-members resource — abridged to consequential fields; documentation: Mailchimp Marketing API v3 "Lists / Members" reference and the API "Errors" reference):

```json
// GET /3.0/lists/{list_id}/members/{subscriber_hash}
{
  "id": "b1a2c3d4e5f60718293a4b5c6d7e8f90",
  "email_address": "buyer@example.com",
  "unique_email_id": "a1b2c3d4e5",
  "web_id": 123456789,
  "email_type": "html",
  "status": "subscribed",
  "merge_fields": {},
  "interests": {},
  "stats": { "avg_open_rate": 0, "avg_click_rate": 0 },
  "ip_signup": "",
  "timestamp_signup": "",
  "ip_opt": "192.0.2.10",
  "timestamp_opt": "2026-07-15T18:04:22+00:00",
  "member_rating": 2,
  "last_changed": "2026-07-15T18:04:22+00:00",
  "language": "",
  "vip": false,
  "email_client": "",
  "location": { "latitude": 0, "longitude": 0, "gmtoff": 0, "dstoff": 0, "country_code": "", "timezone": "", "region": "" },
  "marketing_permissions": [
    { "marketing_permission_id": "9d5c1a2b3e", "text": "Marlow Equipment may contact me by email", "enabled": true }
  ],
  "tags_count": 1,
  "tags": [ { "id": 1234, "name": "EXPO2026" } ],
  "list_id": "a1b2c3",
  "_links": []
}
```
Consequential details preserved: `id` is the MD5 of the lowercased email address (the path key); `status` is a closed enum (`subscribed`, `unsubscribed`, `cleaned`, `pending`, `transactional`, `archived`); each `marketing_permissions` entry carries its own `enabled` boolean plus the consent `text`; `timestamp_opt` records when the opt-in was captured; `PATCH` is a partial update while `PUT` is an add-or-update upsert; the list endpoint pages with `count` (default 10, max 1000) and `offset` (default 0) and returns `{ "members": [...], "list_id": "...", "total_items": n, "_links": [...] }`.

```json
// 400 error envelope
{
  "type": "https://mailchimp.com/developer/marketing/docs/errors/",
  "title": "Invalid Resource",
  "status": 400,
  "detail": "The resource submitted could not be validated. For field-specific details, see the 'errors' array.",
  "instance": "…",
  "errors": [ { "field": "status", "message": "Data presented is not one of the accepted values." } ]
}
```
(404 uses `title: "Resource Not Found"`; 429 signals rate limiting.)

Not verified / left to Draft: the local campaign, membership, consent-version, contactability and audit JSON envelopes, their pagination, and their error codes. No vendor endpoint returns a "which channels may we use" answer — the contactability read is a simulator-local derivation over the standing-consent records plus membership status, so its shape is Draft's decision and must not be presented as a Mailchimp response.