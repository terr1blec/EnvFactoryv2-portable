## 1. Direction

**GuidePress** — the digital publications coordinator's publication console and public exhibition page for CityMuseum's *Working Water: Port Agnes Harbor Trades*. It fills the gap between the exhibition editor's issued guide version (ExhibitionDesk) and what a museum visitor actually sees: numbered published guide versions, supersession, withdrawal, and a public revision history.

## 2. Overview

The signed-in operator is CityMuseum's digital publications coordinator. Two connected workflows: (a) **publish** — record the numbered guide version the exhibition editor issued (bound to one approved SelectionDesk selection version), stage a publication, publish it as the next numbered visitor-guide version on the public page for the *Working Water* exhibition (opens 2026-10-03, closes 2027-01-10, River Gallery), and read back the public page to confirm the approved selection is what visitors see; (b) **correct or withdraw** — publish a later guide version so the earlier one is recorded as superseded, or withdraw the current version with a coded reason, while every earlier version stays readable in the public revision history.

Business/API basis: the closest verified public contract for "publish / unpublish a numbered version of a content entry, serve only the published state publicly, refuse stale-version writes" is **Contentful's Content Management API (CMA v1)** plus the **Content Delivery API (CDA v1)**, as documented in Contentful's Content Management API reference (Entries: publish, unpublish, `sys.revision`, `sys.publishedVersion`, `X-Contentful-Version`, error `VersionMismatch`) and Content Delivery API reference (published-only entries, collection response shape, `skip`/`limit`/`total`). GuidePress is an adaptation of those semantics, not a Contentful integration: the museum-specific records (exhibition page, guide version mirror, immutable per-page publication ledger, public revision history) are local constructs required by the shared CityMuseum workflow, because Contentful's Delivery API serves only the *current* published state of an entry and unpublishing removes the published fields — it does not serve a public per-version history. All such constructs are marked **[adaptation]** below.

**In scope:** one exhibition page; recording issued guide versions carried from ExhibitionDesk; staged publication drafts; numbered publication versions with supersede/withdraw; the public guide read and public revision history; an internal audit trail. **Out of scope (excluded deliberately):** editing labels or guide copy, deciding attribution or loan standing, resolving object/library/loan identifiers (GuidePress must not read peer consoles — those facts arrive only inside the carried guide version), timed/scheduled publication (Contentful *Scheduled Actions* is a real documented CMA feature but is not required by this ecosystem), archiving/deleting published history, localisation, and any monetary field (GuidePress holds no USD amounts).

## 3. Entities

**ExhibitionPage** — the one public exhibition page record (opening fixture; exists at start with no published guide).
- `page_key` (stable public slug, e.g. `working-water`), `exhibition_title` ("Working Water: Port Agnes Harbor Trades"), `gallery` ("River Gallery"), `public_path`.
- `opens_on` 2026-10-03, `closes_on` 2027-01-10 (local calendar dates, America/Chicago), `open_hours` Tuesday–Sunday 10:00–17:00 local, `timezone` "America/Chicago", `guide_freeze_on` 2026-09-18.
- `current_publication_version` (integer or null; null at open).
- No monetary fields. Exhibition dates and hours are display attributes, not eligibility inputs.

**GuideVersionRecord** [adaptation: mirror of a peer record] — the exhibition editor's issued guide version, recorded exactly as carried. Read-only after recording except for status mirroring and pre-publication correction.
- `guide_version_number` (integer ≥ 1, the editor's numbering; unique per page), `guide_reference` (opaque editor reference), `selection_version_number` (integer — the approved SelectionDesk selection version the guide is bound to), `revision_note` (editor's text), `issued_at` (UTC instant).
- `labels`: ordered list, each `{ object_number, label_title, attribution_text, credit_line? }` — editorial wording only; GuidePress never derives or corrects attribution.
- `sections`: ordered `{ heading, body }` guide sections.
- `guide_status`: `issued` | `withdrawn` (closed set, mirrored from the editor's notice). `withdrawn_at`, `withdrawal_note` when withdrawn.
- Invariant: at least one label and at least one section; `selection_version_number` present. GuidePress does not verify attribution or loan standing and holds no object, author, citation-check or loan tables.

**PublicationVersion** [adaptation] — one numbered published version of the guide on the page. Immutable once published.
- `publication_version` (integer, sequential per page from 1, never reused), `page_key`, `guide_version_number` (the guide version published by this version).
- `status`: `published` | `superseded` | `withdrawn` (closed set; at most one `published` per page).
- `published_at` (UTC instant, immutable), `published_by` (staff actor, internal only), `revision_note` (public-safe; defaults to the guide version's `revision_note`).
- `supersedes_publication_version` (integer|null; null for version 1), `superseded_by` (integer|null), `superseded_at` (UTC|null).
- `withdrawn_at` (UTC|null), `withdrawal_reason_code` (from catalog), `withdrawal_note`.
- `content_digest` (SHA-256 hex of the exact public payload served for this version) [adaptation; lets the coordinator prove what was on display].
- `attention_reason` (nullable; e.g. the backing guide version was withdrawn by the editor while this version is current).

**PublicationEvent** [adaptation, internal] — append-only audit: `event_id`, `at` (UTC), `actor`, `type` (`guide_version_recorded`, `guide_version_corrected`, `guide_version_notice_recorded`, `draft_created`, `draft_updated`, `draft_discarded`, `published`, `superseded`, `withdrawn`), `publication_version?`, `note`. Never exposed on the public page.

**PublicGuideView / PublicRevisionHistoryEntry** [adaptation, projection] — public-safe shapes derived from the above: page key, title, dates, hours, `current_guide_version_number`, `current_publication_version`, `status` (`published` | `no_guide_published` | `withdrawn`), labels and sections, revision note, and a history list of `{ publication_version, guide_version_number, status, published_at, revision_note, superseded_by?, withdrawal_note? }`. Excludes staff identities, internal ids, event ids, drafts and digests.

## 4. Tools

Capabilities required by the two workflows; local names/signatures/envelopes are Draft's. Source analogues named where verified.

**Discovery / prerequisite handoff**
- **Reference data read** — returns the page fixture(s), publication status vocabulary, withdrawal reason codes, guide-version status vocabulary, timezone and freeze date.
- **Exhibition page read** — page attributes plus `current_publication_version` and whether a guide is currently published.
- **Record guide version** [adaptation of "create entry", but the record is a mirror] — inputs: page key, `guide_version_number`, `guide_reference`, `selection_version_number`, `revision_note`, `issued_at`, labels, sections. Effect: creates a `GuideVersionRecord` with `guide_status: issued`. Refusals: duplicate `(page_key, guide_version_number)`; empty labels or sections; missing selection version. No attribution or loan validation is performed or invented.
- **Correct guide version record** — inputs: guide version identifier plus corrected fields. Effect: replaces mirrored fields **only while the record has never backed a publication version**; otherwise refused (use supersede/withdraw on the publication). Records a `guide_version_corrected` event.
- **Record guide version notice** — inputs: guide version identifier, notice (`withdrawn`), `withdrawn_at`, note. Effect: sets `guide_status: withdrawn`. If that guide version backs the current publication version, sets `attention_reason` on that publication version; it does **not** silently change the public page.
- **Guide version read / list guide versions** — one record or a filtered list with, per record, whether it is unpublished, current, superseded or withdrawn on the page.

**Publication lifecycle**
- **Create publication draft** — inputs: page key, guide version identifier, revision note. Effect: staged draft, invisible publicly. Refusals: guide version not `issued`; page frozen in a way the local rule forbids (see §5); guide version already the current published one.
- **Update publication draft / discard publication draft** — retarget or re-note an unsent draft; discard removes it. Drafts never reach the public projection.
- **Publish guide version** (CMA analogue: `PUT /entries/{id}/published` with `X-Contentful-Version`) — inputs: page key, guide version identifier (or the draft to publish), `revision_note`, **`expected_current_publication_version`** (optimistic concurrency, the local analogue of the CMA version header). Effects: allocates `publication_version = max + 1`; sets it `published` with `published_at` = operator clock; marks the previously current version `superseded` with `superseded_by`/`superseded_at`; computes `content_digest`; appends events. Refusals: `expected_current_publication_version` does not match the page's current version (version-mismatch conflict, CMA `VersionMismatch` analogue); guide version not `issued` (withdrawn guide version); guide version equals the current published guide version (no-op republish of unchanged content).
- **Withdraw publication version** (CMA analogue: `DELETE /entries/{id}/published` with `X-Contentful-Version`) — inputs: `publication_version`, `expected_current_publication_version`, `withdrawal_reason_code` (catalog), `withdrawal_note`. Effect: status `withdrawn`, `withdrawn_at`; the page then serves `status: withdrawn` with a public withdrawal notice and no current labels; the version stays in history. Refusals: version is not the current published one; unknown reason code; version-mismatch conflict.
- **Publication version read / list publication versions** — internal readback including status, supersession links, reason codes, `attention_reason`, digest.

**Public readback**
- **Public guide read** (CDA analogue: published-only single entry) — public-safe projection of the current version, or `no_guide_published` / `withdrawn` state with the exhibition dates and hours. Never returns drafts, superseded or withdrawn content as current.
- **Public revision history read** (CDA analogue: collection with `total`, `skip`, `limit`, `items`) — public-safe list of versions newest-first with `limit`/`offset` (or `skip`), statuses, publication dates and revision notes.
- **Publication event list** — internal append-only audit, filterable by publication version.

Excluded: scheduled/timed publication, archive/delete of history, restore of a superseded version as current (superseding is done by publishing forward), any tool that reads CollectionIndex, LibraryCatalog, SourceArchive, LoanDesk, SelectionDesk or ExhibitionDesk databases.

## 5. State & Rules

**Documented source behaviour (Contentful CMA/CDA) used as the semantic basis**
- A published entry carries `sys.publishedVersion` and `sys.publishedAt` in addition to `sys.revision`; publishing and unpublishing require the current `X-Contentful-Version` and a mismatch returns HTTP **409** with error `sys.id: "VersionMismatch"` (Contentful Content Management API reference — Entries publish/unpublish and Errors).
- The Content Delivery API serves only published content and wraps collections as `{ sys: { type: "Array" }, total, skip, limit, items }` (Contentful Content Delivery API reference).
- These are the *only* vendor facts relied on; everything below marked [adaptation] is GuidePress's own rule.

**Lifecycle and numbering** [adaptation]
1. Publication versions are numbered sequentially per page from 1 and are never reused or renumbered. A published version's `published_at`, guide version binding, note and digest are immutable.
2. At most one version is `published`. Publishing version N+1 marks version N `superseded` with `superseded_by = N+1` and `superseded_at`. Superseded and withdrawn versions remain readable internally and in the public revision history.
3. Republishing an unchanged guide version as the next version is refused as a no-op; recovery from a mistaken withdrawal is done by publishing a **new** version (possibly from the same guide version), which becomes N+1 — never by mutating the withdrawn version.

**Eligibility to publish** [adaptation]
4. Only a `GuideVersionRecord` with `guide_status: issued` may be published; a withdrawn guide version is refused. GuidePress asserts nothing about attribution or loan standing — those are settled upstream and arrive only as the editor's issued labels and the cited `selection_version_number`.
5. Publish and withdraw both require `expected_current_publication_version`; a stale expectation is refused with a version-mismatch conflict (the caller must re-read the page). This mirrors the CMA concurrency rule and prevents two coordinators double-publishing.
6. **Freeze (2026-09-18)**: the freeze is a dated display attribute and a signal, not a hard block. Rationale: the exhibition opens 2026-10-03, and the public page must stay truthful, so withdrawal and corrective supersession must remain possible after the freeze. A *first* publication or a supersession that occurs after `guide_freeze_on` is accepted but flagged in the event trail as late [simulation choice; the brief does not state enforcement]. Whether Draft hardens this into a refusal is a local decision, not a source fact.
7. Nothing here constrains publication to the exhibition window; publishing before opening is the normal case (initial_time is 2026-07-20). Behaviour after `closes_on` is unresolved — leave the page published unless a withdrawal is recorded [unknown; no source and no brief requirement].

**Staleness, correction and recovery** [adaptation]
8. If the editor's guide version is withdrawn after it backed the current publication version, GuidePress records the notice and flags `attention_reason` on that version; the public page is not changed by a peer event. The coordinator must then withdraw the current version (public withdrawal notice) or publish a later issued guide version.
9. Mistaken inputs: a mis-keyed guide version record can be corrected only before it ever backed a publication; after publication, correction is expressed as a superseding version whose `revision_note` names the correction, so the public history shows both. A wrong-version publication is withdrawn (with reason code) or superseded — never deleted.
10. Unsent drafts are invisible publicly and can be updated or discarded; a discarded draft leaves no public trace, only an internal event.
11. Withdrawal is terminal for that publication version (status `withdrawn`, kept in history). There is no "reinstate"; recovery is a forward publication.
12. Caller assertions cannot contradict recorded events: a caller may not publish a guide version GuidePress has recorded as withdrawn, may not withdraw a version that is not current, and may not supply a reason code outside the catalog.

**Time and display**
13. All instants (`issued_at`, `published_at`, `superseded_at`, `withdrawn_at`, event times) are recorded from the operator clock in UTC ISO-8601; the default clock is the shared initial instant `2026-07-20T14:00:00+00:00` = Monday 20 July 2026 09:00 CDT. The public page renders America/Chicago local dates/times; exhibition dates are calendar dates, not instants. No clock skew or future-tolerance rule is introduced.

**Public projection safety** [adaptation]
14. The public guide and revision history expose guide version numbers, publication version numbers, exhibition dates/hours, labels, sections, revision notes, statuses and withdrawal notes only. Staff identities, internal ids, events, digests, drafts and the `attention_reason` stay internal.

## 6. Reference Data

Small closed catalogs plus the one page fixture. GuidePress needs no object, author, edition, citation-check or loan tables — those identifiers appear only inside the carried guide version and must not be resolved locally.

| Catalog | Entries (representative) | Used by |
|---|---|---|
| `publication_status` (closed) | `published`, `superseded`, `withdrawn` | publish/withdraw transitions, public status label |
| `guide_version_status` (closed) | `issued`, `withdrawn` | publish eligibility; notice mirroring |
| `withdrawal_reason_code` (local, ≤10) | `attribution_corrected`, `object_removed_from_selection`, `loan_standing_lapsed`, `factual_error`, `editorial_correction`, `publication_mistake` | withdraw publication version; shown as a public withdrawal note label |
| Exhibition page fixture | `working-water` · "Working Water: Port Agnes Harbor Trades" · River Gallery · 2026-10-03 → 2027-01-10 · Tue–Sun 10:00–17:00 America/Chicago · guide freeze 2026-09-18 | every tool |

Opening state: the page fixture exists with `current_publication_version: null`; **no** guide version records, publication versions, drafts or events exist (the shared facts state no selection version is approved and no public guide is published). Guide version records and publication versions are created only through the workflow at the proper time; a wire example is not an opening record. The reason-code catalog is a GuidePress local catalog, not a vendor enumeration; GuidePress must not import a vendor or regulatory classification to make the handoff work.

## 7. Response Examples

Verified source shapes (Contentful; field names and status codes are long-standing documented behaviour, values illustrative). These are the *source* shapes only — GuidePress's own record/list/error JSON is Draft's to define, and the public guide payload is a local projection.

**CMA entry while published** (Contentful CMA reference — Entry `sys`):
```json
{
  "sys": {
    "type": "Entry",
    "id": "guideWorkingWater",
    "space": { "sys": { "type": "Link", "linkType": "Space", "id": "..." } },
    "environment": { "sys": { "type": "Link", "linkType": "Environment", "id": "master" } },
    "contentType": { "sys": { "type": "Link", "linkType": "ContentType", "id": "visitorGuide" } },
    "revision": 7,
    "createdAt": "2026-09-10T15:04:00.000Z",
    "updatedAt": "2026-09-16T18:22:11.000Z",
    "publishedAt": "2026-09-16T18:22:11.000Z",
    "publishedVersion": 7
  },
  "fields": { "title": { "en-US": "Working Water: Visitor Guide" } }
}
```
`sys.revision` increments on every update; `sys.publishedAt` / `sys.publishedVersion` are present only while published (CMA reference). Contentful does not expose a public per-version history — hence GuidePress's own ledger [adaptation].

**Publish** — `PUT /spaces/{space}/environments/{env}/entries/{entry}/published` with header `X-Contentful-Version: <revision>` returns the entry with `publishedVersion`/`publishedAt` set (CMA reference).

**Unpublish** — `DELETE .../entries/{entry}/published` with `X-Contentful-Version: <revision>` returns the entry in its unpublished state; the published fields are removed (CMA reference; the exact returned body is not relied on here).

**Version mismatch** — HTTP **409** (CMA reference — Errors):
```json
{
  "sys": { "type": "Error", "id": "VersionMismatch" },
  "message": "The version you sent does not match the current version of the resource.",
  "requestId": "..."
}
```
(Contentful's error envelope also carries `details` on some errors; the precise `details` members are not asserted here — GuidePress's own conflict error is local.)

**CDA collection** (Content Delivery API reference):
```json
{ "sys": { "type": "Array" }, "total": 3, "skip": 0, "limit": 100, "items": [ { "sys": { "type": "Entry" } } ] }
```
`limit` defaults to 100 and is capped at 1000; `skip` offsets — the model for the public revision-history paging. CDA serves published entries only; requesting a single unpublished entry returns 404. Field values are returned per requested `locale` (default locale when unspecified) — GuidePress serves one locale (`en-US`) and needs no locale matrix.

**Unverified/left to Draft:** the public guide payload, revision-history item shape, publication-version readback, list envelopes and all GuidePress error codes; the withdrawal-notice presentation; and the digest computation. No official CityMuseum or Contentful "visitor guide" endpoint exists — the museum records are business-driven adaptations, not vendor endpoints.