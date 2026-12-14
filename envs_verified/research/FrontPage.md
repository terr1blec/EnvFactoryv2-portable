## 1. Direction

**FrontPage** — the public site of the Arden Falls newsroom, run by the audience editor: it publishes CopyDesk-ordered English and Spanish editions of the Eastside lead-service-line story as one post with per-edition publication history and bylines, holds public photo posts and short notes, records reader replies, saved notes and topic follows, and attaches editor-approved corrections to exactly one post edition while keeping the original wording and the post lookup intact. It closes the last gap in the CityNewsroom chain (approval → public artifact → public correction), which no existing environment covers: CopyDesk only *mirrors* post state and correction attachment, and nothing currently owns the reader-facing artifact.

## 2. Overview

Operator: the audience editor of a small city newsroom, working in America/New_York (EDT, UTC−4) from Monday 20 July 2026 10:00 local (14:00Z). Connected workflows: (a) schedule and publish the ordered English edition for Tuesday 21 July 06:00 EDT and the separately ordered Spanish edition against **one** post, each bound to the approved revision and byline it came from; (b) attach the editor-approved correction (utility reissue: 1,200 → 1,450 service lines) to exactly the affected edition on Wednesday 22 July — a public notice above the retained original text where the edition is already published, and a pre-publication correction that changes the first published text of the Spanish edition if that edition is still scheduled; (c) reader activity on the public site — topic follows, saved notes, replies — and a separate public photo post from the testing site.

Scope boundaries (state once): one post per story carrying one or two ordered editions; public photo posts and short notes; reader replies, saved notes, topic follows; correction notices bound to one edition. Exclusions: no drafting, no quote checks, no review decisions, no internal messaging (those belong to StoryDesk, SourceIndex, CopyDesk, DeskWire); no subscription/paywall, newsletters, advertising, analytics dashboards, comment threading beyond a single optional parent, or reader authentication (readers are records, not callers). FrontPage opens with **no posts, editions, corrections, replies, saved notes or follows** — the shared workflow states nothing is on the public site at 10:00; seeded data is limited to the local topic catalog and reader roster.

Source basis and limitation: there is no vendor API for this site. Semantics below are grounded in documented news-publishing CMS behaviour — **WordPress REST API Handbook** (Posts, Post Revisions, Comments, Categories/Tags endpoints), **Ghost Admin API / Content API documentation**, and published corrections policy (AP Stylebook corrections practice; the Trust Project "corrections policy" indicator; ONA/WAN-IFRA unpublishing guidance) — and everything FrontPage-specific is labelled as a simulator adaptation.

## 3. Entities

**StoryPost** — the public post for one story; minted by the audience editor when the first ordered edition is scheduled, and the reference readers and CopyDesk resolve after any correction (post reference is stable for the post's life; WordPress `id`/Ghost `id`+`slug` behave the same way — a correction does not change the post identifier). Fields: `post_reference` (stable), `story_reference` (the CopyDesk/StoryDesk key), `slug` (inherited from the story case, e.g. `eastside-lead-lines`), `post_kind` = `story`, `canonical_path`, `topic_codes[]` (FrontPage-local), `post_state` (`scheduled` | `published` | `withdrawn`), `created_at`, `created_by`, `editions[]`, `correction_notices[]`, `publication_history[]`.

**EditionPublication** — one public edition of a story post; the unit CopyDesk orders and the unit a correction targets. Fields: `edition` (`english` | `spanish`), `language_tag` (`en` | `es`), `order_reference` (CopyDesk publication order), `approved_revision_reference`, `decision_reference` (nullable), `headline`, `dek` (optional), `body` (text/HTML snapshot of the approved revision), `byline` `{reporter_id, display_name}` (WordPress `author`, Ghost `primary_author`), `translated_by` (nullable; only Spanish), `scheduled_publish_local` (ISO 8601 with −04:00), `scheduled_publish_utc`, `edition_state` (`scheduled` | `published` | `withdrawn`), `first_published_at_local` / `_utc` (null until published), `published_versions[]` (immutable snapshots: `version_number`, `headline`, `body`, `approved_revision_reference`, `published_at_local`/`_utc`), `corrections[]`, `amendments[]` (prior values + reason code + actor).

Rule carried from the source and the brief: once an edition is published its text is a retained snapshot; factual change is expressed by an appended correction notice, never by silently rewriting the published text (corrections practice; WordPress revisions exist as an editorial audit trail, not as a public replacement). Per-edition state is what CopyDesk mirrors via `record_post_edition_state` (`state`, `published_at_local`).

**CorrectionNotice** — editor-approved wording bound to exactly one `(post_reference, edition)`. Fields: `correction_reference` (CopyDesk), `correction_kind` (`correction` | `clarification` | `editor_note`), `approved_wording`, `approved_at`, `applied_at`, `applied_before_publication` (bool), `target_edition_state_at_application` (`scheduled` | `published`), `public_visible` (bool; false for a pre-publication correction), `placement` (`above_original` for published editions), `supersedes_correction_reference` (nullable), `superseded_by_correction_reference` (nullable), `withdrawn_at` / `withdrawal_reason_code` (nullable). Wording is CopyDesk's; FrontPage never authors it.

**PhotoPost** — a separate public post (`post_kind` = `photo`) from the testing site: `post_reference`, `caption`, `credit`, `photo_file {file_name, media_type, byte_size, sha256}`, `captured_at` (optional), `published_at_local`/`_utc`, `byline`, `topic_codes[]`, `state`. Never a route to internal material.

**NotePost** — a short public note (`post_kind` = `note`): `post_reference`, `body_text` (short), `author`, `published_at_local`/`_utc`, `topic_codes[]`, `state`. Distinct from an internal DeskWire message.

**Topic** — public topic catalog entry: `topic_code`, `display_name`, `slug`, `state`. FrontPage-local closed catalog; it is **not** on any shared wire, so it need not mirror TipLine's internal `topic_codes` (that mapping is not required by any supplied contract).

**TopicFollow** — `follow_reference`, `topic_code`, `reader_reference`, `followed_at_local`/`_utc`, `state` (`active` | `ended`), `ended_at` (nullable). At most one active follow per `(reader, topic)`.

**Reader** — seeded local reader record: `reader_reference`, `display_name`, `handle`, `joined_at`, `state`. No credentials and no caller session; the audience editor records reader actions against a reader reference (simulation adaptation, since the site must still produce reader replies, saved notes and follows).

**Reply** — `reply_reference`, `post_reference`, `reader_reference`, `display_name` (snapshot), `body_text`, `created_at_local`/`_utc`, `parent_reply_reference` (nullable; WordPress comments use `parent` = 0 for top level), `status` (`visible` | `hidden` | `withdrawn`), `moderation_reason_code` (nullable).

**SavedNote** — a reader's private note saved on a post: `save_reference`, `post_reference`, `reader_reference`, `note_text`, `saved_at`, `state` (`saved` | `removed`). Not rendered in public post text.

**PublicationOrderRecord** — FrontPage's mirror of CopyDesk's order (the supplied contract fields: `order_reference`, `story_reference`, `edition`, `language_tag`, `approved_revision_reference`, `decision_reference`, `scheduled_publish_local`, `issued_at`, `status`): plus `recorded_at`, `post_reference` (null until scheduled), `consumed_at`, `withdrawn_at` / `withdrawal_reason_code`.

**PublicationEvent** — append-only per-post trail: `event_reference`, `post_reference`, `edition` (nullable), `event_type` (`edition_scheduled`, `edition_amended`, `edition_published`, `edition_cancelled`, `correction_applied`, `correction_superseded`, `reply_recorded`, `reply_hidden`, `note_saved`, `topic_followed`, `post_withdrawn`), `occurred_at`, `actor`, `details` (prior/after values).

## 4. Tools

Capabilities the workflows require; local names/signatures/envelopes are Draft's, and all identifiers come from records above rather than from caller invention.

- **Reference catalogs read** — editions/language tags, post kinds, post and edition states, correction kinds, amendment/withdrawal/cancellation reason codes, reply statuses, topic catalog, reader roster, time zone with the July 2026 offset. Needed before any write so no code is guessed.
- **Record publication order** (from CopyDesk) — registers `order_reference`, story, edition, approved revision reference and scheduled local time. Refuses an unknown story reference, an edition label outside the catalog, a duplicate `order_reference`, or a scheduled local time already in the past relative to the current instant. Re-invocation for the same order records CopyDesk's correction/withdrawal instead of duplicating.
- **Record order withdrawal** — applies CopyDesk's withdrawal/hold of an ordered edition: a still-scheduled edition moves to `withdrawn` with the reason; refusal once the edition is published (recovery there is a correction, not an order withdrawal).
- **Create story post** — mints the stable `post_reference` and slug for a `story_reference` from a recorded order. Refuses a second live story post for the same story reference (one post, both editions).
- **Schedule edition** — attaches one edition to the post with its content snapshot (headline, body, byline, `translated_by`) taken from the approved revision plus the scheduled local time; sets `edition_state = scheduled`. Refuses: no recorded order for that edition, `approved_revision_reference` not matching the order, an edition already scheduled/published/withdrawn on the post, a scheduled time not in the future, or a missing byline. Scheduling a second edition on an already-published post is allowed (Spanish publishes later).
- **Amend scheduled edition** — fixes headline/body/byline/scheduled time on a `scheduled` edition under a reason code, recording prior values in `amendments[]`; this is also the write that carries a **pre-publication** correction into the pending text, citing the approved `correction_reference`. Refuses on published (use correction notice) or withdrawn editions, and refuses once the scheduled instant has passed without a publish.
- **Publish edition** — transitions `scheduled → published` and appends the first immutable published version with `published_at_local`/`_utc`; sets the post to `published` when its first edition publishes. Refuses before the scheduled instant (no skew, no early tolerance) and refuses an edition with no recorded order. Because there is no background scheduler here, publication is operator-triggered at/after the due instant (simulation adaptation of WordPress WP-Cron `future → publish` and Ghost's server-side scheduler).
- **Cancel scheduled edition** — withdraws a not-yet-published edition with a reason; if it was the post's only edition the post becomes `withdrawn`; if another edition is published the post stays published.
- **Apply correction** — records CopyDesk's approved correction against exactly one post and edition. Published edition → appends a public notice with `placement = above_original`, `public_visible = true`, retaining original text and history. Scheduled edition → records `applied_before_publication = true`, `public_visible = false`, so the first published version already carries the corrected text and shows no public notice. Refuses: unknown post or edition, a duplicate `correction_reference`, a correction for a withdrawn edition, or an edition label that does not exist on the post (so a correction can never leak to the other edition).
- **Supersede correction notice** — replaces a wrong public correction with a newly approved one, keeping the earlier notice readable and marked superseded (a correction to a correction; AP/Trust Project practice).
- **Get post** (operator readback) — by `post_reference` **or** `story_reference`: both editions with state, approved revision reference and decision, byline, scheduled and published local/UTC instants, every published version, all corrections with their target state at application, publication history, replies, saved notes, topic follows, and order references. Must still resolve after any correction.
- **Get public post** (reader projection) — by `post_reference`/`slug`: published editions only, each with its correction notice (or none), byline, published local time, visible replies, topic and follow counts; scheduled and withdrawn editions, order references, approval references and internal notes are omitted (WordPress public posts queries default to `status=publish`; Ghost Content API returns published posts only).
- **List posts** — discovery by story, slug, post kind, post/edition state, topic, and scheduled/published window; summary rows only (paginated).
- **Create photo post** — publishes a standalone public photo post with caption, credit, photo file identity (sha256), byline and local/UTC publish instant; no edition, no order required.
- **Create note** — publishes a short public note with body text and author.
- **Record topic follow** — records a reader following a topic (idempotent per reader+topic) or ending that follow, returning the active follower count for the topic.
- **Save note on post** — records a reader's private saved note against a published post (and its removal), refused for a post with no published edition.
- **Record reply** — records a reader's reply on a published post with its local/UTC creation instant and optional parent; refused on a post with no published edition.
- **Hide or withdraw public reader content** — hides a reply or withdraws a photo post/note under a reason code, keeping the record and text readable internally while the public projection stops showing it.

## 5. State & Rules

**Opening state.** No posts, editions, corrections, replies, saved notes or follows exist at 2026-07-20T14:00:00Z; only the topic catalog and reader roster are seeded. Nothing about the story is public until an ordered edition publishes.

**Ordering → scheduling eligibility.** An edition may be scheduled only from a recorded CopyDesk order that carries `approved_revision_reference` and a scheduled local time in Arden Falls local time; FrontPage stores both the local (−04:00) and UTC instants and treats the UTC instant as authoritative for "is it due". One edition label per post; approval of one edition never authorises the other, so each edition is scheduled from its own order.

**Temporal rules.** Scheduling requires a future instant. `publish` requires `current_time ≥ scheduled_publish_utc`; early publication is refused outright (no tolerance). An amendment is refused once the scheduled instant has passed without publication. All operator-visible timestamps are shown in America/New_York with the −04:00 offset in July 2026 (US DST runs 8 March – 1 November 2026) alongside UTC.

**Publication and history.** Publishing appends an immutable published version (headline, body, byline, approved revision reference, instants) and never mutates an earlier version. The post's per-edition history therefore shows: order recorded → scheduled (with any amendments and their reasons) → published version 1 → correction notices (or the pre-publication correction marker) in order.

**Correction rules (the consequential path).** A correction is authoritative only from CopyDesk's approved wording bound to a `post_reference` and `edition`; FrontPage records, never authors it.
- Published edition: notice is public, placed above the retained original wording, stamped with its own applied instant; the original text and all earlier versions stay readable side by side.
- Still-scheduled edition: no public notice is created; the correction is recorded as applied before publication and the pending edition text is amended under a reason code citing the correction reference, so the first published version carries the corrected figure (1,450 service lines) and the public view shows no correction notice. **Unresolved detail for Draft:** CopyDesk's approval carries the notice wording (`approved_wording`), not a replacement body, so FrontPage needs the corrected pending-edition text supplied by the operator alongside the correction reference; the report does not invent a CopyDesk field for it.
- Edition scoping: a correction attached to the English edition never alters the Spanish edition's text, state, or notices, and vice versa. A post with one published and one scheduled edition is therefore legitimately in a mixed correction state.
- Corrections are immutable once applied except through supersession; a superseded notice stays readable with its replacement link. A correction approved but not yet applied is CopyDesk's to withdraw — FrontPage simply never receives it.
- Post lookup by `post_reference` survives every correction; `story_reference` lookup resolves the same post.

**Public/private boundary.** The reader projection exposes only published editions, published correction notices, public photo posts, public notes, visible replies and follow counts. Scheduled edition text, order and decision references, approval references, saved notes (private to the reader) and any internal message content are never public; photo posts and notes are public artifacts, never a channel to internal material.

**Reader activity.** Follows are one active per reader+topic, endable, and counted only while active. Replies require a published post, are timestamped at record time, may be hidden under a reason code without deletion, and never change edition text. Saved notes are per post, private, removable.

**Correction coverage and terminal paths.** Wrong schedule or wrong byline before publication → amend the scheduled edition (reason-coded, prior values kept). Order killed by CopyDesk → scheduled edition withdrawn. Wrong published text → correction notice, not silent edit. Wrong correction → supersede. Edition that must not appear at all → cancel/withdraw before publication, with the post still resolvable for internal audit but showing nothing publicly for that edition. Unsent or scheduled-but-unpublished editions must never be exposed by any public read.

**Infeasible combinations refused, not weakened.** No publication before the scheduled instant; no publishing an edition with no order; no correction for an edition that does not exist on the post; no second live story post per story; no reply or saved note on a post with no published edition.

## 6. Reference Data

**Editions** (closed, shared vocabulary with CopyDesk): `english` / `en`; `spanish` / `es`.

**Post kinds**: `story`, `photo`, `note`.

**States**: post `scheduled | published | withdrawn`; edition `scheduled | published | withdrawn`; reply `visible | hidden | withdrawn`; saved note `saved | removed`; follow `active | ended`.

**Correction kinds** (CopyDesk-supplied): `correction`, `clarification`, `editor_note` — a factual error, an ambiguity, and a broader explanatory note; FrontPage renders all three as an edition-bound notice.

**FrontPage-local reason codes** (amendment / cancellation / withdrawal / hide): `schedule_error`, `content_error`, `source_superseded`, `duplicate_edition`, `editorial_request`, `reader_report`. Local codes, not CopyDesk's catalog.

**Topic catalog** (local, ≤10 entries, representative): `eastside-water` "Eastside water", `lead-service-lines` "Lead service lines", `public-health` "Public health", `city-council` "City council", `water-utility` "Arden Falls Water Works". Needed so follows and post tagging reference stable codes.

**Reader roster** (seeded, representative): `reader-001` "Marisol Vega" (@marisolv), `reader-002` "Dee Whitcomb" (@deewhit), `reader-003` "Tomas Ibarra" (@tibarra). Needed because the operator records reader replies, saved notes and follows against an existing reader.

**Prerequisite values for the opening workflow**: the CopyDesk order for the English edition (scheduled 2026-07-21T06:00:00−04:00 = 10:00Z) and, later, the order for the Spanish edition; the approved revision references carried by those orders; the story reference and slug `eastside-lead-lines`. FrontPage invents none of these.

## 7. Response Examples

FrontPage has **no vendor API**, so there is no source response envelope to reproduce; local record/list/pagination/error JSON is left to Draft, and the shared wire contract is CopyDesk's publication order and correction approval (fields already fixed in the supplied brief — not repeated here). What is documented and worth preserving as field semantics:

WordPress REST API (documented post object, abridged) — grounds `status: "future"` scheduling, split local/UTC date fields, slug and author:
```json
{ "id": 412, "date": "2026-07-21T06:00:00", "date_gmt": "2026-07-21T10:00:00",
  "slug": "eastside-lead-lines", "status": "future", "type": "post",
  "title": { "rendered": "…" }, "content": { "rendered": "…", "protected": false },
  "author": 7, "featured_media": 0, "link": "…" }
```
WordPress Comments (documented comment object, abridged) — grounds `post`, `parent`, `author_name`, `date`, `status`:
```json
{ "id": 91, "post": 412, "parent": 0, "author_name": "Marisol Vega",
  "date": "2026-07-21T09:14:00", "date_gmt": "2026-07-21T13:14:00",
  "content": { "rendered": "…" }, "status": "approved", "type": "comment" }
```
Ghost Admin API (documented post object, abridged) — grounds `status: "scheduled"` with a future `published_at`, `locale` for an edition language, and author/byline:
```json
{ "id": "…", "uuid": "…", "title": "…", "slug": "eastside-lead-lines",
  "status": "scheduled", "published_at": "2026-07-21T10:00:00.000Z",
  "locale": "es", "primary_author": { "name": "…" }, "visibility": "public" }
```
Documented behaviours to carry into the simulator: a WordPress `future` post and a Ghost `scheduled` post are invisible to public reads until their scheduled instant (public queries default to published status; Ghost Content API serves published posts only); WordPress revisions are per-post immutable history entries with author and date, which is the analogue for FrontPage's published-version history; WordPress paginates with `page`/`per_page` (max 100) and `X-WP-Total`/`X-WP-TotalPages` headers, Ghost with `page`/`limit` and a `meta.pagination` object — Draft may mirror either shape for FrontPage's lists. Anything about editions/translation grouping (Polylang/WPML-style translation groups), reader follows, saved notes, notes as a post kind, and pre-publication corrections is a **simulator adaptation**, not a documented vendor feature.