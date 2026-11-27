1. **Direction**
RenderCheck fills the observation gap in the supplied WebStudio ecosystem: it is the studio editor's rendered-page inspection desk for one migration case's hostname and page path — a dated render capture plus one extracted public record — supplying two of the five required acceptance evidence kinds (`rendered-page`, `public-record`) and nothing else. No gap discovery or vendor selection was performed; the ecosystem member, its responsibility and its handoffs were supplied.

2. **Overview**
Operator: the Blue Heron Web Studio editor (Bellingham, Washington). Two connected workflows, both for the Copper Kettle Coffee case (`copperkettlecoffee.com`, opened by CutoverDesk, checked by DomainDesk):
- *Capture*: after DomainDesk's post-change public delegation read, the editor captures the rendered page at the case hostname and a page path — final HTTP status, final URL after redirects, document title, ordered main headings, asset count, SHA-256 snapshot checksum, capture instant — and records which domain-check instant the capture followed.
- *Extract*: from that exact capture the editor extracts the one public record the client named (the Hillside store visit record: address and hours fields exactly as rendered), so AcceptanceDesk can cite a `public-record` bound to the same snapshot the `rendered-page` evidence cites.

Source basis: RenderCheck has **no vendor API**. Its observed object is an ordinary public HTTP/HTML resource, so the field semantics come from public standards, not from a provider contract: HTTP status codes, redirects and the `Location` header (RFC 9110 §15 and §10.2.2), document title and `h1`–`h6` heading elements (WHATWG HTML Living Standard), subresource request accounting (W3C Resource Timing Level 2), SHA-256 digest form (FIPS 180-4), store-visit record fields (schema.org `LocalBusiness` / `PostalAddress` / `OpeningHoursSpecification`), and form-control semantics that the sibling FormCheck member relies on (WHATWG HTML forms). The conventions of a browser-driven capture — status, final URL, title, subresources — match the Playwright `Page` API and Chrome DevTools Protocol `Network` domain documentation. **Limitation: there is no public API specification for this desk's own records; every JSON envelope, identifier scheme, list/pagination shape and error body is a simulator-local adaptation for Draft to settle.** Scope exclusions: RenderCheck never reads registrar/registry records, never alters the client's site, never exercises the form (FormCheck), never judges acceptance, and holds no expected/verdict logic about which host served the page.

3. **Entities**

- **CaseHandover (mirror of CutoverDesk)** — purpose: bind every capture to the coordinator's case. Owner: CutoverDesk; RenderCheck holds a read-only mirror. Relationships: one case → many captures → each capture → zero or one extracted record. Fields (all mirrored, not authored here): `case_reference`, `hostname` (lowercase FQDN, the only hostname a capture may use), `client_name`, `source_host`, `target_host`, `required_evidence_kinds` (from the shared closed set: `domain-delegation`, `hosting-documentation`, `rendered-page`, `public-record`, `form-return`). Supplied contract: the case reference and hostname are fixed inputs; do not redesign them.

- **DomainCheckStanding (mirror of DomainDesk)** — purpose: the temporal gate for every capture. Owner: DomainDesk; RenderCheck holds `check_reference`, `hostname`, `post_change_checked_as_of` (UTC instant), `completeness` (whether both a pre-change and a post-change delegation read are held), `citable` (not voided). RenderCheck uses **only** the instant and the citable/completeness flags; it never evaluates delegation nameservers.

- **RenderCapture** — purpose: one dated observation of one page of one case's public site. Owner: RenderCheck (authoritative). Fields and constraints:
  - `capture_reference` (local id), `case_reference`, `hostname`, `page_path` (leading `/`; no scheme, host, fragment; a bare `/` is the site root).
  - `captured_at` (UTC instant, ISO 8601 with offset, stored/normalized to UTC — shared reading: all instants in UTC).
  - `follows_check_reference`, `follows_checked_as_of` (copied from the mirrored domain-check standing, not caller-editable independently).
  - `http_status` (3-digit integer of the **final** response after redirects, RFC 9110 §15: `200`, `301`/`302`/`308` are redirects not terminal states of the capture; `404` and `503` are legitimate terminal observations and must be recordable, since a wrong-host or half-migrated site can render either).
  - `final_url` (absolute URL actually served; RFC 9110 §10.2.2 `Location` resolution — the equivalent of curl `--write-out %{url_effective}` or Playwright `page.url()`), `redirect_count` (integer ≥ 0, local convenience).
  - `content_type` (final `Content-Type` header value, may be omitted).
  - `title` (document title text, WHATWG HTML `title` element / `document.title`; **string, may be empty** — the standard permits documents without one).
  - `headings` (ordered array of `{level: 1–6, text}`, document order, WHATWG HTML `h1`–`h6`; **may be empty** — no heading is required by the standard).
  - `asset_count` (integer ≥ 0; simulator definition: number of subresource fetches the document initiated and completed, i.e. Resource Timing entries, excluding the document request itself).
  - `snapshot_checksum` (SHA-256 over the single rendered capture, lowercase hex, exactly 64 characters, FIPS 180-4). Shared reading: comparable **only** with another capture of the same hostname + page path.
  - `state` (`current` | `voided`), `voided_at`, `void_reason_code`, `supersedes_capture_reference`, `retaken_by_capture_reference`, `recorded_by`, `recorded_at`.

- **PublicRecordExtraction** — purpose: the client-named public record taken from one exact capture. Fields: `extraction_reference`, `case_reference`, `capture_reference`, `capture_checksum` (must equal the cited capture's checksum at extraction time), `record_type` (closed code, e.g. `STORE_VISIT`), `record_label` (e.g. "Hillside store visit"), `fields` (see below), `extracted_at`, `state` (`current` | `voided`), `void_reason_code`, `superseded_by_extraction_reference`, `extracted_by`. One current extraction per `record_type` per case.
  - `fields` for `STORE_VISIT`, named after the schema.org vocabulary and stored as **verbatim rendered strings** (schema.org `LocalBusiness` → `name`, `PostalAddress` → `streetAddress`, `addressLocality`, `addressRegion`, `postalCode`, `addressCountry`; `openingHoursSpecification` → per-day `dayOfWeek` / `opens` / `closes`, or one verbatim hours string when the page renders prose hours). Prohibited: normalizing, reformatting, converting `7:00 AM` to `07:00`, reordering days, or inferring values the page does not render. A missing field is absent/`null`, never invented.

- **DeskEvent (audit)** — append-only record of every handover mirror, capture, extraction, retake and void, with actor, instant, subject and reason. Readable so AcceptanceDesk and the coordinator can see retired captures.

4. **Tools**
Verified source endpoints: none (see Overview limitation). Necessary capabilities for the shared workflow, with established requirements; local names, signatures, defaults and envelopes are Draft's.

- **Get reference data** — closed vocabularies the editor and downstream members need: capture states, void reason codes, record types with their required field keys, evidence-kind codes (referencing the shared set once), and format rules (UTC instants, lowercase-hex 64-char SHA-256, page-path form).
- **Mirror case handover** (`case_reference`, `hostname`, `client_name`, `source_host`, `target_host`, `required_evidence_kinds`) — files the CutoverDesk handover so captures can be bound to it. Refuse a duplicate mirror for the same case with a different hostname (the case header must be corrected upstream); idempotent for identical values.
- **Read case** — header plus the case's captures and extractions with their states, so the editor can confirm the hostname and see what already exists before capturing.
- **Mirror domain-check standing** (`case_reference`, `check_reference`, `post_change_checked_as_of`, `completeness`, `citable`) — the DomainDesk → RenderCheck handoff; a later standing for the same case replaces the gate but leaves the earlier mirror readable. Refuse a check whose hostname is not the case hostname.
- **Capture render observation** (`case_reference`, `page_path`, and the observed `http_status`, `final_url`, `title`, `headings`, `asset_count`, `snapshot_checksum`, optional `content_type`, `redirect_count`, optional `captured_at` defaulting to the desk's current instant, and the `check_reference` it follows) — creates a `current` capture, copies `follows_checked_as_of` from the mirrored standing, and voids the previously current capture for the same case + hostname + page path with reason `RETAKEN`. Refusals: unknown case; no mirrored standing, or standing voided/`completeness` false/`citable` false; `captured_at` not strictly later than `follows_checked_as_of`; `captured_at` later than the desk's current instant (no future stamps, no clock-skew tolerance); `page_path` carrying a scheme/host/fragment; `final_url` whose host is not the case hostname; malformed or non-hex `snapshot_checksum`; `http_status` not a 3-digit code.
- **Extract public record** (`case_reference`, `capture_reference`, `record_type`, and the rendered field values) — binds the record to that capture and its checksum, making it the case's current `public-record` evidence. Refusals: capture voided or not `current`; capture belongs to another case; unknown `record_type`; a required field for the record type absent from the supplied values (reported as "record not present on this capture", the alternate-path outcome when the old host serves the page); a current extraction of the same type already exists (supersede by void-and-re-extract, not overwrite).
- **Void render capture** (`capture_reference`, `void_reason_code`, note) — retires a capture taken against the wrong case, wrong page path, wrong domain-check instant or with a mis-keyed checksum, keeping it readable and cascading to the extraction that cites it. Refuse voiding an already-voided capture (idempotent no-op or coded refusal, Draft's choice).
- **Void public record extraction** (`extraction_reference`, `void_reason_code`) — retires a mis-keyed extraction so the same capture can be re-extracted. Editing rendered values in place is not offered.
- **Get capture** — full readback: all fields above, `follows_checked_as_of`, the extraction references bound to it, and its state; this is the object AcceptanceDesk cites as `rendered-page`.
- **List captures** (`case_reference`, `page_path`, `state`, pagination) — earlier captures stay discoverable after a retake.
- **Get public record extraction** — verbatim field values, `capture_checksum`, standing; this is what AcceptanceDesk cites as `public-record`.
- **Compare snapshots** (`first_capture_reference`, `second_capture_reference`) — returns checksum equality and both instants; **refused** when the two captures differ in hostname or page path, because a SHA-256 of one capture is only comparable with another capture of the same page (shared reading).
- **List desk events** — audit trail for the case, including retired captures and extractions.

Omit: any HTTP fetch/proxy surface, any registrar or registry read, any form submission, any acceptance/verdict computation, any content authoring or CMS write.

5. **State & Rules**
- **Ordering gate (sourced from the supplied workflow, not from a vendor spec).** A capture may only be recorded after DomainDesk's post-change `checked_as_of` instant; the capture stores that instant so AcceptanceDesk can distinguish a page served under the new delegation from one still served by the old host. A capture whose instant is equal to or earlier than the gate is refused, not silently re-stamped.
- **One current capture per (case, hostname, page path).** A retake voids the previous current capture with reason `RETAKEN` and links `supersedes_capture_reference` / `retaken_by_capture_reference`. The voided capture stays readable but is not citable; a form submission bound to it becomes stale downstream (RenderCheck exposes the state, FormCheck enforces staleness).
- **Immutability and correction.** A capture's observed facts are never edited: mistaken case, page path, instant or checksum are handled by void + retake; mistaken extracted field values by void extraction + re-extract against the same current capture. The capture keeps the domain-check instant it actually followed, even after the gate is replaced by a later standing.
- **Checksum semantics.** SHA-256 over one rendered capture, lowercase hex, 64 characters (FIPS 180-4). Comparable only within the same hostname + page path; cross-page comparison is refused rather than reported as a mismatch.
- **Alternate path (documented outcome, not a verdict).** When the post-change delegation still points at the old host, the capture at the case hostname simply records what was served — typically a different `title` and a different `snapshot_checksum`, possibly a `404`/`503` — and the extraction either yields different field values or is refused as not present. RenderCheck asserts no mismatch verdict; AcceptanceDesk owns that judgement.
- **Identity inputs.** The capture's `final_url` host must equal the case hostname (a redirect to an unrelated host is a refusal, a redirect within the hostname is recorded with `redirect_count`). Page path is the editor's stated path; a wrong path is corrected by void + retake, not by relabeling.
- **No drafts.** Captures are observations taken in one step; there is no unsent capture state to reconcile. An extraction that is abandoned before recording leaves no record.
- **Opening state.** Nothing recorded for the Copper Kettle case: no handover mirror, no domain-check standing, no capture, no extraction. Reference data only.
- **Unresolved / left to Draft:** whether the handover mirror is authored by RenderCheck or pre-populated from CutoverDesk; exact refusal codes; whether `compare_snapshots` survives the final surface; how `asset_count` is produced (real render vs. counted markup) inside the simulator; whether prose-hours vs. per-day-rows form is fixed by the record-type catalogue.

6. **Reference Data**
Small closed catalogues only; no fixture captures, records or histories.
- **Record types** (needed by extraction): `STORE_VISIT` — "Hillside store visit"; required field keys `name`, `street_address`, `address_locality`, `address_region`, `postal_code`, `address_country`, `hours` (per-day rows or verbatim hours text). Field names follow the schema.org `LocalBusiness` / `PostalAddress` / `OpeningHoursSpecification` vocabulary so the mapping is auditable.
- **Capture states**: `current`, `voided`.
- **Void reason codes** (closed): `RETAKEN`, `WRONG_CASE`, `WRONG_PAGE_PATH`, `WRONG_DOMAIN_CHECK_INSTANT`, `WRONG_CAPTURE_INSTANT`, `BAD_SNAPSHOT_CHECKSUM`, `MISKEYED_RECORD_FIELD`, `RECORD_NOT_ON_CAPTURE`.
- **Evidence kinds** (referenced, not redefined): `rendered-page`, `public-record` from the shared five-member set.
- **Format rules**: instants UTC ISO 8601; checksum lowercase hex, 64 chars; page path leading `/`; hostname lowercase FQDN; heading levels 1–6.
- **Prerequisites at run time** (not seeded): the CutoverDesk case reference + hostname, and a citable DomainDesk check with a post-change `checked_as_of`. Both arrive through their owning members; seeding an example check here would be a fabricated upstream fact.

7. **Response Examples**
**Limitation: no verified source API responses exist for this member.** RenderCheck is a studio-internal desk over an ordinary public web page; there is no vendor contract to quote, so local capture/record/list/pagination/error JSON is left to Draft. What follows are the *observed source shapes* the standards define, minimal and marked.

(a) HTTP response of the observed page (RFC 9110 §15 status codes, §10.2.2 `Location`, §8.3 `Content-Type`):
```
HTTP/1.1 200 OK
Content-Type: text/html; charset=utf-8
```
A redirect hop would be `HTTP/1.1 301 Moved Permanently` with `Location: /hillside`; the capture records the **final** status and the resolved final URL (curl `--write-out %{http_code} / %{url_effective} / %{num_redirects}`, Playwright `response.status()` / `page.url()`).

(b) Document identity and headings (WHATWG HTML Living Standard — `title` element, `h1`–`h6`). Illustrative values only; the real strings are whatever the case's page renders:
```html
<title>Copper Kettle Coffee — Hillside</title>
<h1>Copper Kettle Coffee</h1>
<h2>Visit our Hillside store</h2>
```
`title` may be empty and `headings` may be an empty array; neither is required by the standard.

(c) Store-visit record as rendered (schema.org vocabulary; `PostalAddress` and `OpeningHoursSpecification` property names; illustrative values, not case facts):
```json
{
  "@type": "CoffeeShop",
  "name": "Copper Kettle Coffee — Hillside",
  "address": {
    "@type": "PostalAddress",
    "streetAddress": "…",
    "addressLocality": "Bellingham",
    "addressRegion": "WA",
    "postalCode": "…",
    "addressCountry": "US"
  },
  "openingHoursSpecification": [
    { "@type": "OpeningHoursSpecification", "dayOfWeek": "Monday", "opens": "07:00", "closes": "17:00" }
  ]
}
```
Extraction stores these values verbatim as rendered — no reformatting, no defaulting of absent properties.

**Source/brief conflicts:** none found. The supplied brief's five evidence kinds, the case reference/hostname handoff, the "capture after the post-change checked-as-of instant" ordering, and the "retaken capture voids the earlier one" rule are all preserved above; no rule was weakened and no peer field was given a meaning the brief does not state (notably, RenderCheck reads only the domain check's instant and flags, never its delegation verdict).