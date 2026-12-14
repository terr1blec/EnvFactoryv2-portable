## 1. Direction

**TipLine** — the day editor's intake-and-assignment desk for the Arden Falls city newsroom's developing Eastside lead-service-line story. It fills the gap that every existing environment in the catalogue lacks: nothing logs an unsolicited **inbound item** (resident tip, press release, public-records response, wire item) with an immutable desk receipt time and a separately marked *claimed* provenance, triages it against a closed disposition catalog, and mints the one assignment record (slug, brief, reporter, filing window, claimed document title/date) that all downstream editorial members key on.

## 2. Overview

Operator: the signed-in **day editor** of a small American river-city newsroom (Arden Falls, America/New_York, EDT/UTC−4; opening instant 2026-07-20T14:00:00Z = 10:00 local). One connected workflow set:

1. **Intake** — log an inbound item with the channel it arrived by, the desk-recorded receipt instant, the sender's *claimed* identity and *claimed* provenance (claimed document kind/title/date/URL, or wire originator), plus optional forwarded-file metadata; correct it later under audit.
2. **Triage** — set one disposition (assign / hold / decline / refer / duplicate / logged-in-error) with a reason code, priority and topic; re-triage held or declined items later.
3. **Assignment** — open the assignment that the reporter carries into StoryDesk: stable assignment reference, fixed slug `eastside-lead-lines`, editor-authored brief, assigned reporter, filing window due 2026-07-20 16:00 EDT (20:00Z), priority, topic, and the linked intake item's claimed document title and date. Amend the brief/reporter/window under audit, link further corroborating intake items, withdraw a killed assignment, and read everything back.

**Scope exclusions (explicit).** TipLine does not verify documents, record quote checks, hold transcripts or the research corpus (SourceIndex); does not draft, translate, review or approve copy (StoryDesk / CopyDesk); does not schedule or publish, hold editions, reader replies, notes, follows or corrections (FrontPage / CopyDesk); does not carry internal verification questions (DeskWire). Publication time, edition labels and correction wording are never TipLine's to set — only the **filing window** is.

**Source basis and API limitation.** There is **no verifiable public REST API for newsroom tip intake / assignment desking**. Commercial newsroom systems that provide this function (AP ENPS, CGI/announce iNews, ARC XP newsroom tooling) publish no open contract for their intake and assignment objects; their documentation is customer-restricted, so no endpoint, request or response envelope can be cited here and none is invented. The only *authoritative published specification* covering these concepts is the **IPTC NewsML-G2 2.x standard and its implementation guidelines** (planning items, NewsCoverage, `contentMeta`), which is an XML *exchange format*, not a service: it fixes element/vocabulary semantics but has no endpoints, pagination or error envelopes. Accordingly this report grounds **field meaning and vocabulary** in NewsML-G2 plus ordinary newsroom desking practice, and marks every identifier, status catalog and envelope as a **simulator-local adaptation** for Draft.

## 3. Entities

Field types/units and constraints below are established by the sources or the supplied brief; ID allocation, status layout and storage shape are left to Draft.

### IntakeItem
The desk's own record of one inbound item — the evidence base for every later triage and assignment. Not a public artifact and never a citable verification record.

- `intake_reference` — stable identifier minted on logging; the value cited by triage, by the assignment, and by the day editor when she later corrects the item.
- `channel` — closed catalog value (see Reference Data); the *route* by which the item reached the newsroom.
- `received_at` — **desk clock**, UTC instant: when the item actually arrived at the newsroom (for a forwarded e-mail, the forwarded message's arrival, which may precede the moment the editor logs it). Desk-recorded, never claimed, and not overridable by anything the sender says. Analogue in NewsML-G2 is the item's own `contentCreated` timestamp rather than any sender-supplied date.
- `logged_at` — desk clock instant at which the record was created; `received_at ≤ logged_at ≤ current_time` always holds.
- `logged_by` — the signed-in day editor.
- `claimed_sender_name`, `claimed_sender_organization`, `claimed_contact_email`, `claimed_contact_phone` — **claimed, unverified**, nullable (an anonymous tip has none). Never presented as a verified identity; TipLine has no verification step.
- `claimed_document_kind` — closed catalog (utility notice / state agency report / public meeting transcript / press release / public records response / wire story / other).
- `claimed_document_title` — the sender's claimed title, verbatim string; nullable when the item claims no document.
- `claimed_document_date` — the sender's claimed document date, **date only** (no time, no zone), nullable.
- `claimed_document_url` — nullable string; the sender's claimed location of the document (NewsML-G2 analogue: a `link` element; the URL is a claim, not evidence of access).
- `claimed_originator` — for wire items and press releases, the claimed originating service or issuing organization, distinct from `claimed_sender_organization` when a person forwards on someone else's behalf.
- `claimed_embargo_until` — **omitted from this member**; embargo handling is a publication constraint owned by CopyDesk, and the shared brief states none.
- `body_text` — the item's raw text, held here only. Per the shared brief the raw text **stays in intake** and must not appear on any assignment readback.
- `topic_codes` — zero or more catalog topic codes (e.g. `water_utilities`, `public_health`, `city_government`).
- `attachments` — see IntakeAttachment; metadata only.
- `triage` — current disposition object: `disposition`, `reason_code`, `note`, `priority`, `triaged_by`, `triaged_at`, plus superseded triage entries in `triage_history` (append-only).
- `assignment_reference` — nullable; set once an assignment is opened from (or linked to) this item; never cleared by unlinking a *secondary* item, and never set on the primary item's behalf by any other member.
- `corrections` — append-only list of `{corrected_at, corrected_by, reason_code, reason_note, changed_fields, before, after}`.
- `state` — derived: `logged` (untriaged) / `triaged` / `assigned` / `retired` (logged-in-error or duplicate-declined with no assignment).

### IntakeAttachment
Forwarded-file metadata attached to an intake item. Content bytes are not stored; **content identity** is (`sha256`, `byte_size`), so a reporter or peer can tell whether a later library copy is the same file.

- `attachment_id`, `intake_reference`, `file_name`, `media_type`, `byte_size` (bytes), `sha256` (hex), `received_at`, `status` (`active` / `withdrawn`), `withdrawal_reason`. Attachment metadata stays in intake and is **not** copied onto the assignment readback; the claimed document title/date are what travel onward.

### Assignment
The one record every downstream member keys on. Handoff contract (fixed by the shared brief):

- `assignment_reference` — stable, never reused; the value StoryDesk opens its story case with and SourceIndex/DeskWire key threads to.
- `slug` — **fixed by shared facts as `eastside-lead-lines`** for the developing story; short internal identifier (newsroom practice: a slug is a desking handle, not a published headline), lowercase, hyphenated, unique.
- `brief` — the day editor's own instruction to the reporter (what to establish, who to call, the Thursday 23 July public works committee meeting as the forward peg). Editor-authored; **never** the tip's raw text.
- `reporter` — reference to a Reporter roster entry (id, display name, beat, status).
- `filing_due_at` — the filing window deadline, stated in Arden Falls local time with offset; for this story **2026-07-20T16:00:00−04:00 (20:00:00Z)**. This is a filing deadline, *not* a publication time.
- `priority` — catalog value; `topic_codes`; `status` — `open` / `withdrawn`.
- `primary_intake_reference` — the intake item the assignment was opened from (immutable).
- `linked_intake_references` — further corroborating items (press release, records response, wire item) added later.
- `claimed_document_kind`, `claimed_document_title`, `claimed_document_date` — the claimed provenance the reporter searches the library for. **Simulator choice (state explicitly in Draft):** these are *resolved live* from the linked primary intake item, so a corrected claim is what downstream sees; the values captured at opening are retained in `history` so the earlier handoff is explainable.
- `amendments` — append-only `{amended_at, amended_by, reason_code, reason_note, changed_fields, before, after}`.
- `withdrawn_at`, `withdrawn_by`, `withdrawal_reason_code`, `withdrawal_note`, `superseded_by_assignment_reference` (nullable; set only when the editor re-opens a replacement after a slug error).
- `history` — append-only assignment events (opened / amended / intake linked / intake unlinked / provenance corrected / withdrawn).

### Reporter (seeded reference data, not an opening business record)
`reporter_id`, `display_name`, `beat`, `status` (`available` / `on_assignment` / `off_duty`), `contact_email`. Only reporters on this roster with a workable status may be assigned; the roster is prerequisite lookup data, and no TipLine tool creates or edits reporters.

### Actor
The signed-in **day editor** is the only actor identity; she appears on intake logging, triage, corrections, assignment opening/amendment and withdrawal. Names of people are scenario choices for Draft; the shared facts fix roles, not individuals.

**Cross-member key discipline.** `assignment_reference` + `slug` + `claimed_document_title` + `claimed_document_date` are the values that travel to StoryDesk/SourceIndex. No TipLine field may carry an edition label, publication schedule, post reference or correction notice — those belong to CopyDesk/FrontPage.

## 4. Tools

No vendor endpoints exist to cite (see §2). The capabilities below are stated as workflow requirements; local tool names, signatures, defaults, envelopes and pagination are Draft's. Refer to Entities, State & Rules and Reference Data rather than re-stating fields.

**Discovery / reference**
- **Read the closed catalogs** (`get_reference_data`): channels, dispositions, reason codes, priorities, topics, claimed-document kinds, assignment statuses — everything the editor must choose from so no field is free-text.
- **List the reporter roster** (`list_reporters`, filterable by beat/status): needed to obtain a valid `reporter` reference before an assignment can name one; returns no assignment data.
- **List intake items** (`list_intake_items`: channel, state, disposition, topic, received window, text query over body/claimed sender, paging): the day editor's queue; the only place raw intake text is readable in bulk.
- **Get one intake item** (`get_intake_item`): full item with attachments, triage history, correction history, and the assignment it fed.
- **List assignments** (`list_assignments`: status, reporter, slug, filing-window range, topic, paging) and **list assignment events** (`list_assignment_events`): find and audit the desking record.
- **Get one assignment** (`get_assignment`): the handoff readback StoryDesk/SourceIndex/DeskWire rely on — reference, slug, brief, reporter, filing window, priority, topics, status, primary + linked intake references, claimed document kind/title/date, amendment history. Must not return `body_text` or attachment metadata.

**Intake writes**
- **Log an intake item** (`log_intake_item`): channel, claimed sender/organization/contacts (nullable), claimed document kind/title/date/URL, claimed originator, body text, topic codes, and `received_at` (defaults to now; may be set to the earlier arrival instant of a forwarded item). Records `logged_at` itself. Refuses: a `received_at` later than current time; unknown channel/topic codes; a claimed document kind without a claimed title (title is the search handle downstream) — the last is a local validation choice for Draft.
- **Register an intake attachment** (`register_intake_attachment`): file name, media type, byte size, sha256 against an intake item; no bytes stored.
- **Correct an intake item** (`correct_intake_item`): reason code + note required; may change claimed sender/organization/contacts, claimed document kind/title/date/URL, originator, body text, topics, and `received_at`. Every change is appended with before/after. Refuses: a future `received_at`; correcting an item whose assignment is withdrawn *and* the correction would change the claimed document title/date (that would silently rewrite a closed handoff — the recovery is a new assignment, §5). When the item is already assigned, the correction is surfaced on `get_assignment` as a provenance-correction notice.
- **Triage an intake item** (`triage_intake_item`): one disposition + reason code + note + priority + topic codes. Effects: sets state `triaged`; an `assign` disposition authorises `open_assignment`; `decline` with reason `logged_in_error` retires a mis-logged item without deleting it. Refuses: re-triage of an item that already has an assignment (use `retriage` only while unassigned; a live assignment is amended or withdrawn instead); triage with a disposition whose required reason code is missing.
- **Re-triage an intake item** (`retriage_intake_item`): changes a `hold`, `decline` or `refer` item's disposition later (e.g. hold becomes assign once the state report is public), appending to `triage_history` with a reason. Refuses once an assignment exists.

**Assignment writes**
- **Open an assignment** (`open_assignment`): from a triaged intake reference — slug, brief, reporter reference, filing due instant (local + offset), priority, topics. Effects: mints `assignment_reference`, sets status `open`, snapshots claimed document kind/title/date into `history`, marks the intake item `assigned`, emits an `opened` event. Refuses: intake item not triaged `assign`; slug not matching the slug pattern or already used by any assignment (including withdrawn ones — see §5); unknown/`off_duty` reporter; `filing_due_at` not after current time; empty brief.
- **Amend an assignment** (`amend_assignment`): reason code + note; may change brief, reporter, filing window, priority, topics on an `open` assignment. Refuses: slug changes (recovery path in §5); amending a withdrawn assignment.
- **Link a corroborating intake item** (`link_intake_item_to_assignment`): attaches a further triaged item (e.g. the utility's press release arriving after the resident's tip) to an open assignment with a reason; emits a `linked` event; adds the item to the assignment's provenance list. Refuses linking an item already linked elsewhere or still untriaged.
- **Unlink a mistaken intake item** (`unlink_intake_item_from_assignment`): removes a secondary link with a reason, keeping the link event readable. Refuses on the primary item — a wrong primary means the assignment was opened on the wrong item, so the editor withdraws it and opens a replacement.
- **Withdraw an assignment** (`withdraw_assignment`): reason code + note; status becomes `withdrawn`; the reference, slug, brief, reporter and filing window stay readable, the intake item keeps its `assigned` marker plus the withdrawal, and the event trail shows who killed it and why. Terminal; the slug stays reserved.

Roughly 17 substantive operations across discovery, the intake lifecycle, triage, the assignment lifecycle, correction and audit readback.

## 5. State & Rules

1. **Receipt time is desk evidence, claims are not.** `received_at` is recorded by the desk and is the only arrival instant the newsroom may cite; every sender-supplied date is held in a `claimed_*` field and is never promoted to receipt evidence. `received_at ≤ logged_at ≤ current_time` is enforced, with **no tolerance** and no invented clock skew: an item cannot be logged as received in the future, and a forwarded message's earlier arrival instant is accepted only if it is not later than now. (Sourced practice: provenance separation; NewsML-G2 keeps the item's own creation timestamp in `contentMeta` apart from provider/source claims.)
2. **Triage precedes assignment.** An assignment may be opened only from an intake item whose current disposition is `assign`. An item has at most one assignment. Once assigned, the item cannot be re-triaged; the assignment is amended or withdrawn instead.
3. **Disposition catalog is closed** (Reference Data). `decline` and `duplicate` require a reason code; `logged_in_error` retires a mis-logged item without deleting it; `hold` and `refer` are non-terminal and re-triageable while unassigned.
4. **Assignment identity.** `assignment_reference` is minted once and never reused. The slug is **immutable**: it is unique across all assignments including withdrawn ones, so a peer holding a reference-plus-slug pair can never be pointed at a different story. A wrong slug is repaired by **withdrawing** the assignment (reason `mis_keyed_slug`) and opening a replacement with a new reference and `superseded_by_assignment_reference` set — never by editing the old slug. The assignment reference and the slug both travel onward, so this is the only correction path that preserves peer keys.
5. **Filing window.** `filing_due_at` must lie after current time at opening and is expressed in Arden Falls local time (America/New_York, EDT = UTC−4 on 20 July 2026). The story's window is **16:00 local on Monday 20 July 2026 = 20:00Z**. A window moved after opening is an amendment with a reason (`window_changed`), retaining the previous value in history; a window moved into the past is refused (a missed window is reported by the reporter's member, not back-dated here). TipLine never sets a publication time.
6. **Raw text confinement.** `body_text` and attachment metadata exist only on the intake item; the assignment carries the editor's brief plus the *claimed* document kind/title/date and the intake reference. This is the shared brief's rule ("the tip's raw text stays in intake") and is a hard readback constraint on `get_assignment`.
7. **Claimed provenance is live-resolved, snapshot retained** (simulator choice). `get_assignment` returns the claimed document kind/title/date as currently held on the linked primary intake item, and flags `provenance_corrected_at` when a `correct_intake_item` changed them after opening; the opening snapshot stays in the assignment's history. This keeps the reporter's library search aligned with the newsroom's best current claim without erasing what was originally handed over.
8. **Correction coverage.** Covered mistakes: wrong claimed sender/organization/contact, wrong claimed document title/date/URL/kind, wrong `received_at` or channel, wrong body text, wrong topic — `correct_intake_item`, reason required, before/after audited. Wrong reporter, brief, priority or filing window on an open assignment — `amend_assignment`, reason required, before/after audited. Wrong slug or wrong primary intake item — `withdraw_assignment` plus a replacement assignment. Wrong secondary link — `unlink_intake_item_from_assignment`. Nothing is deleted: a mis-logged intake item is retired by disposition, a killed assignment stays readable.
9. **Terminal and stale states.** A `withdrawn` assignment accepts no amendment and no new links, keeps the slug reserved, and still answers `get_assignment` so a peer can see the story was killed. A `decline`d item can be re-triaged later; a `logged_in_error` item cannot be assigned without re-triage to `assign`.
10. **Authorisation and scope.** Only the signed-in day editor writes; only a roster reporter with status `available` or `on_assignment` may be named. TipLine holds no cross-member assertions: it cannot claim a quote was checked, a document verified, a revision approved or a story published — those states exist only in SourceIndex/CopyDesk/FrontPage, and no caller input here may assert them.
11. **Unknowns.** No source specifies newsroom intake triage catalogs, so all disposition/priority/reason vocabularies below are **simulator-local**, loosely modelled on NewsML-G2's urgency integer (1–9, 1 highest) and its QCode vocabularies; exact NewsML-G2 QCode values and element nesting are *not* asserted here and are not needed for the local API.

## 6. Reference Data

Seeded lookup catalogs only; no opening intake items or assignments exist at 2026-07-20T14:00:00Z (the shared brief requires "nothing has been assigned"). Representative entries, at most ten per table.

**Intake channel** (needed by `log_intake_item`, `list_intake_items`)
`web_tip_form`, `tip_hotline`, `press_release_email`, `records_response`, `wire_feed`, `in_person`.
Representative use: the Eastside resident's forwarded utility notice arrives by `web_tip_form` or `tip_hotline`; the utility's own release by `press_release_email`; the city's reply to a records request by `records_response`; the state newswire item by `wire_feed`.

**Triage disposition** (needed by `triage_intake_item`/`retriage_intake_item`)
`assign` (authorises an assignment), `hold` (monitor; re-triageable), `refer` (other desk; re-triageable), `decline` (not newsworthy/unsourced), `duplicate`, `logged_in_error`.

**Priority** (local adaptation of NewsML-G2's urgency scale; 1–9, 1 highest — this table is simulator-local, not the IPTC value set)
`urgent` (same-day, developing), `same_day`, `routine`, `background`.

**Triage / amendment / withdrawal reason code**
`unsourced_claim`, `duplicate_intake`, `out_of_beat`, `no_local_angle`, `wrong_sender_claimed`, `wrong_received_time`, `mis_keyed_slug`, `wrong_primary_item`, `duplicate_link`, `reassigned_reporter`, `window_changed`, `story_killed`, `assignment_opened_in_error`, `logged_in_error`.

**Claimed document kind** (needed by `log_intake_item`; drives the downstream library search)
`utility_notice`, `state_agency_report`, `public_meeting_transcript`, `press_release`, `public_records_response`, `wire_story`, `other`.

**Topic code** (needed by intake and assignment)
`water_utilities`, `public_health`, `city_government`, `environment`, `eastside_district`.

**Reporter roster** (prerequisite data; seeded, read-only here)
Three or four entries with distinct beats so the Eastside water story has one plausible owner — e.g. a city/environment reporter marked `available`, a schools reporter, a sports reporter. Names, ids and statuses are scenario choices for Draft; the roster must be non-empty so `open_assignment` is reachable.

**Fixed values that are not lookups:** slug `eastside-lead-lines`; filing due `2026-07-20T16:00:00−04:00` (= `2026-07-20T20:00:00Z`); topic of the developing story = `water_utilities` (+ `eastside_district`). The *claimed document title and date* on the opening tip are **not** fixed by the shared facts — they are whatever the logged intake item claims, and Draft should pick a plausible utility-notice title and a July 2026 date as a scenario choice, labelled as such (the later reissue to 1,450 service lines is a SourceIndex document revision and must not be pre-loaded here).

## 7. Response Examples

**Limitation stated:** no verified source response shapes exist for this member. NewsML-G2 is an XML exchange format with no service, endpoints or error envelope, and no open vendor API for newsroom intake/assignment could be cited. Therefore no JSON payload, list envelope, pagination shape or error object is reproduced here; Draft owns those. The consequential contract facts Draft must honour are already stated once above:

- the assignment handoff values — `assignment_reference`, `slug` (`eastside-lead-lines`), `brief`, `reporter`, `filing_due_at` (2026-07-20 16:00 EDT / 20:00Z), `claimed_document_kind`, `claimed_document_title`, `claimed_document_date` — resolved by `get_assignment` (§3, §5.7);
- the confinement rule that `body_text` and attachment metadata never appear on that readback (§5.6);
- the append-only audit surfaces (`triage_history`, `corrections`, `amendments`, `history`) that make a correction or withdrawal inspectable rather than erased (§5.8–5.9);
- receipt time as desk clock versus every sender claim as `claimed_*` (§3, §5.1).

For a NewsML-G2 mapping reference only (element names recalled from the published specification, nesting to be verified before any emission): `contentMeta/slugline` ↔ slug, `contentMeta/urgency` (integer 1–9) ↔ priority, `contentMeta/contentCreated` ↔ `received_at`, `contentMeta/link` ↔ `claimed_document_url`, `itemMeta/edNote` ↔ `brief`, and `planningItem/planningMeta/newsCoverageSet/newsCoverage` with `role`, `party` (assigned reporter), `scheduled` (filing window) ↔ Assignment. These are semantic anchors, not a wire format for this simulator.