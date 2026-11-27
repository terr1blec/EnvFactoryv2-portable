## 1. Direction

**PlatformDocs** — the documentation library of the managed host Juniper Hosting, worked by its documentation librarian: numbered, dated, supersedable migration-guide versions with a canonical source URL, publication instant, effective window, requirement lines (target nameserver pair, serving network, TTL, save-ahead minimum) and a coded withdrawal state. It fills the gap left by the read-only *pinning* desks in the ecosystem: someone must **own and change the documentation itself**, and no existing environment in any domain owns a versioned, withdrawable vendor-documentation record with machine-readable requirement lines.

## 2. Overview

Operator: the Juniper Hosting documentation librarian. Two connected workflows: (a) **serve** the migration guide — answer which numbered version is current, which are superseded or withdrawn, with the source URL, publication instant and the requirement lines a Blue Heron Web Studio coordinator pins into a migration case; (b) **maintain** the guide — stage the next numbered draft, publish it (superseding the current version), and withdraw a wrong version with a coded reason, which is the only way an already-pinned version can stop standing and force the coordinator to re-pin and restate the change record. `check_version_standing` is the recovery read that answers "does the version this case pinned still stand, and what replaced it".

Scope and exclusions: one guide (`migrate`) for one host product; no client site observation, no registry reads, no case state, no reader analytics. Case identity and pins live in DomainDesk/CutoverDesk; PlatformDocs is case-agnostic and hands over `guide_slug` + `version_number` + `source_url` + `published_at` + requirement lines, which the coordinator maps into the pin.

**Source grounding / limitation.** "Juniper Hosting" and its documentation portal are fictional; there is no public API specification for them, and this run has no network access to look for one. The versioning semantics below are therefore grounded in documented, publicly specified analogues rather than in a Juniper API:

- **Read the Docs API v3** (Read the Docs API v3 reference, `GET /api/v3/projects/{project_slug}/versions/` and the project object's `default_version`): numbered/slugged documentation versions with `state`, `active`, `hidden`, `built`, `created`, `urls.documentation`, and a paginated list envelope `{count, next, previous, results}`. This is the closest real analogue to "which numbered version is current and which are withdrawn".
- **GitHub REST API — Releases** (GitHub Docs, "Releases"): `draft`, `prerelease`, `created_at`, `published_at` (null while draft), `html_url`, `tag_name`, and the later-added `immutable` flag. This grounds "publication date is a distinct server-stamped instant, not the authoring date" and "a published release is immutable".
- **DNS requirements**: RFC 1034 §4.2.2 and RFC 1035 §3.3.11/§3.3.13 (NS RRset at the zone cut, TTL as a 32-bit seconds value), RFC 4343 (domain names compare case-insensitively), RFC 4632 (CIDR notation), RFC 5737 (`198.51.100.0/24` is TEST-NET-2, a documentation-only range — appropriate for a simulated network).
- **Instants**: RFC 3339 / ISO 8601 UTC (`…Z`).

Everything about the local record shapes, states, reason codes and requirement-line codes below is a **simulation adaptation**, marked as such.

## 3. Entities

### Guide (`guide_slug`)
Purpose: the stable identity of one documentation product — the migration guide — under which all numbered versions hang. Ownership: Juniper Hosting documentation, worked by the librarian.
Fields: `guide_slug` (`migrate`), `title`, `canonical_url` (`https://docs.juniperhost.net/migrate` — fixed by shared facts), `publisher` (Juniper Hosting), `current_version_number` (nullable: a guide can have no current version after the current one is withdrawn), `open_draft_version_number` (nullable, at most one), `created_at`.
Relationship: one guide has many GuideVersions; requirement lines belong to a **version**, never to the guide (so a pin is unambiguous). *Local model; no source product.*

### GuideVersion (`guide_slug` + `version_number`)
Purpose: one numbered, dated snapshot of the guide. `guide_slug` + `version_number` is the citable pair a coordinator pins; the requirement lines, source URL and publication instant are frozen into it.
Fields:
- `version_number` — positive integer, contiguous per guide.
- `state` — closed vocabulary: `draft` | `current` | `superseded` | `withdrawn`. Exactly one `current` per guide; zero or one `draft`; published versions are otherwise `superseded` or `withdrawn`. (Read the Docs models an equivalent with `state`/`hidden`; GitHub Releases with `draft`/published — adapted here to one four-value state machine.)
- `source_url` — absolute `https://docs.juniperhost.net/...` URL, **stable per version**. The current version carries the canonical `https://docs.juniperhost.net/migrate`; a superseded or withdrawn version keeps its own archived URL (`https://docs.juniperhost.net/migrate/v3`). Scenario choice; the brief fixes only the canonical path.
- `published_at` — UTC instant, **server-stamped at publication, never operator-supplied** (analogue: GitHub `published_at` distinct from `created_at`, and null for drafts). Null while `draft`.
- `effective_from` / `effective_to` — inclusive UTC instants; `effective_to` nullable meaning open-ended. A version is usable only while `effective_from <= now < effective_to` (or `effective_to` null).
- `change_summary` — short text describing what changed versus the superseded version.
- `supersedes_version_number` / `superseded_by_version_number` — nullable integers forming the chain.
- `withdrawn_at`, `withdrawal_reason_code`, `withdrawal_note` — populated only when `state = withdrawn`; `withdrawn_at` server-stamped.
- `content_digest` — optional SHA-256 over the frozen header + requirement lines, so a pinned version's content can be shown unchanged. Scenario choice (analogue: GitHub's `immutable` release flag).
- Requirement lines (below), frozen with the version.

Opening state fixed by the shared facts: **version 4**, `state = current`, `published_at = 2026-06-30T00:00:00Z`, `effective_from = 2026-06-30T00:00:00Z`, `effective_to = null`, `source_url = https://docs.juniperhost.net/migrate`, `supersedes_version_number = 3`; **version 3**, `state = withdrawn`, `withdrawn_at` earlier than 2026-06-30, `withdrawal_reason_code` set, archived `source_url = https://docs.juniperhost.net/migrate/v3`, `superseded_by_version_number = 4`. Seeding versions 1 and 2 as `superseded` is a local option so numbering reads naturally; only 3 and 4 are fixed.

### RequirementLine (frozen inside one GuideVersion)
Purpose: the machine-readable statements a coordinator compares registry reads against. Typed, not free prose, because DomainDesk compares a nameserver pair as a lowercase FQDN **set** and a network as **CIDR**.

| Code | Type / unit | Rule | Version 4 opening value |
|---|---|---|---|
| `target_nameservers` | array of exactly 2 FQDNs | normalized to lowercase, trailing dot stripped, compared as an unordered set (RFC 4343) | `["ns1.juniperhost.net","ns2.juniperhost.net"]` — scenario choice, not fixed by the brief; see §5 |
| `serving_network` | IPv4 CIDR string (RFC 4632) | prefix length required | `198.51.100.0/24` — fixed by shared facts |
| `serving_network_holder` | string | organization the network must be registered to | `Juniper Hosting` |
| `delegation_ttl_seconds` | integer seconds | positive | `3600` — fixed by shared facts |
| `save_ahead_minimum_seconds` | integer seconds | minimum interval between the registrar save and the verification read; must be ≥ `delegation_ttl_seconds` | `7200` (two TTLs) — scenario choice, see §5 |
| `requirement_notes` | ordered string lines | human-readable statements, not compared | e.g. "Save the delegation at least the stated interval before verifying it." |

### VersionEvent (append-only audit)
Purpose: who did what to a version and when — `draft_created`, `draft_updated`, `draft_discarded`, `published`, `superseded`, `withdrawn`, `reinstated`. Fields: `event_reference`, `guide_slug`, `version_number`, `event_type`, `occurred_at` (server clock), `actor`, `note`, `reason_code` (withdrawals). Read-only.

## 4. Tools

No vendor endpoint exists for this product; the capabilities below are stated as information requirements, preconditions, effects and refusals. Local names, argument names, defaults and response envelopes are Draft's.

**Read / discovery**
- **List the version chain** (`state` filter, optional "usable as of" instant, limit/offset). Returns every numbered version with `state`, `published_at`, `effective_from`/`effective_to`, `source_url`, supersession links and withdrawal code — the single call that answers "which is current and which are withdrawn" in workflow step 3. Default ordering: version number descending. Refuses an unknown state code.
- **Read one exact version** (`version_number`). Returns the frozen header and the full requirement lines, plus, when it is not current, `superseded_by_version_number` or the withdrawal code/instant/note and the replacement. This is the read the coordinator copies into the documentation pin. A draft version is readable only as a draft (it has no `published_at`).
- **Check version standing** (`version_number`, optional `as_of`). The recovery read: returns `stands` (boolean) and a standing code — `current`, `superseded` (+ replacement number), `withdrawn` (+ reason code, `withdrawn_at`, replacement), `not_yet_effective`, `expired`, `draft`, or `no_current_version` — together with `source_url`, `published_at` and the requirement lines, so a coordinator can re-pin in one round trip after the pinned version was withdrawn or superseded. Refuses an unknown version number.
- **Reference data**. Closed catalogs: version states, withdrawal reason codes, requirement-line codes with units and comparison conventions, the guide's canonical URL, the time conventions (instants UTC `Z`; the studio states its window in Pacific). Also states that requirement lines are frozen per version and that `published_at` is server-stamped.

**Librarian writes**
- **Stage the next numbered version** (optional `copy_from_version_number`, `change_summary`). Creates the one open draft at the next free number, prefilled from an existing version when asked; refuses when a draft is already open or the source version is unknown.
- **Amend the open draft** (`version_number`, `source_url`, `effective_from`, `effective_to`, `change_summary`, requirement lines). Validates: exactly two distinct FQDNs after normalization; IPv4 CIDR with a prefix; positive integer TTL; `save_ahead_minimum_seconds >= delegation_ttl_seconds`; `effective_to` absent or later than `effective_from`; `source_url` on the documentation host and HTTPS. Refuses any write to a published version — published content is immutable (analogue: GitHub immutable releases; Read the Docs versions are built artefacts, not editable text).
- **Discard the open draft** (`version_number`). Deletes the draft and releases its number so no gap appears in the chain; refuses a published version.
- **Publish the open draft** (`version_number`). Server-stamps `published_at` (the librarian cannot set or backdate it), sets `state = current`, sets the previous current version to `superseded` with `superseded_by_version_number`, and refuses when: the version is not the open draft; `effective_from` is absent; `effective_from` is more than a small tolerance after `published_at` (a future-dated publication is staged by publishing later, not by backdating); required requirement lines are missing.
- **Withdraw a published version** (`version_number`, `reason_code` from the closed catalog, `withdrawal_note`). Server-stamps `withdrawn_at`, sets `state = withdrawn`, keeps content readable and keeps `superseded_by_version_number`. Withdrawing the **current** version is permitted and is the workflow's alternate path: it leaves `current_version_number = null` until a replacement is published, so every pin of that version stops standing. Refuses a draft, a version already withdrawn, and an unknown reason code.
- **Reinstate a withdrawn version** (`version_number`, note). Only when it was withdrawn while current, no later version has been published since, and `now` is inside its effective window; restores it to `current`. Otherwise refuses with a code telling the librarian to publish a replacement version.
- **List version events** (optional `version_number`). Append-only audit of the above, so a withdrawal-then-repin path is reconstructable.

Omitted deliberately: reader/citation analytics, case-keyed read receipts (the pin belongs to DomainDesk), search over guide prose, and any tool that edits a published version's text or dates — correction of a published version is a **new numbered version**, or a withdrawal when the content is wrong and must not stand.

## 5. State & Rules

**Numbering and identity.** Versions are numbered 1..N contiguously per guide; `guide_slug` + `version_number` is the only citable identity. A draft holds the next free number and releases it on discard. Requirement lines and `source_url` are part of the version, so the same number can never describe two different requirement sets.

**Current-version invariant.** At most one version is `current`; at most one draft may be open. Publishing a version makes it current and marks the prior current version `superseded` in the same operation. Withdrawing the current version leaves the guide with **no** current version — the library does not silently fall back to an older version (analogue: GitHub never makes an older release current, and Read the Docs' `default_version` must be set deliberately).

**Immutability and the correction path.** Once published, `source_url`, `published_at`, `effective_from`/`effective_to`, `change_summary` and requirement lines cannot be edited. Corrections: (a) wrong requirement values or wording → publish the next numbered version and let it supersede the old one; (b) content that must not be relied on at all (wrong nameservers already acted on, unsafe instructions) → withdraw with a coded reason and publish a replacement; (c) a withdrawal made in error while it was still current, with no later version published → reinstate. There is no path that rewrites history.

**Standing rules.** `check_version_standing` answers with the priority: `draft` → `withdrawn` → `superseded` → `expired`/`not_yet_effective` (outside the effective window) → `current`. `stands = true` only for `current` inside its effective window. A withdrawn version never becomes `current` again through a later publication; only `reinstate` restores it, under the conditions above.

**Publication date integrity (acceptance-critical).** The downstream acceptance test requires the pinned documentation version to **predate the performed change**. Therefore `published_at` is server-stamped at the moment of publication and is never accepted as an operator input, and a draft cannot be published with a backdated or future-dated `published_at`. Seed data for version 4 (`2026-06-30`) is historical fixture data, not an operator write. *Simulator rule; the underlying business requirement comes from the ecosystem brief.*

**Effective window.** Inclusive `effective_from`, exclusive `effective_to` (nullable). A future `effective_from` is allowed and the version then reads `not_yet_effective`; an elapsed `effective_to` reads `expired`. Publishing requires `effective_from`; no other default is assumed.

**Save-ahead consistency (cross-member scenario choice).** The brief fixes the TTL (3600 s) but not the save-ahead minimum. This report proposes `save_ahead_minimum_seconds = 7200` (two TTLs — the interval after which a registrar change can be expected to be observable) as the version-4 value, so that a save performed inside the 20:00–22:00Z window is verifiable from ~22:00–24:00Z, still inside studio hours (17:30 local = 00:30Z). **This value must match the interval DomainDesk enforces before it records the post-change read**; if the built DomainDesk enforces a different figure, this fixture value is the thing to align, not a rule to weaken. The target nameserver pair is likewise not fixed by the brief: `ns1.juniperhost.net` / `ns2.juniperhost.net` is proposed so it matches the documentation host's zone, and must match the delegation DomainDesk's simulated registry publishes after the save.

**Value formats.** Nameservers compare as a lowercase FQDN set (RFC 4343), order-insensitive, exactly two entries. The network is compared as CIDR (RFC 4632) and must be a block the public registry assigns to the documented holder. `198.51.100.0/24` is TEST-NET-2 (RFC 5737), reserved for documentation, which is appropriate for the simulated registry and must not be presented as a real Juniper allocation.

**Evidence and time scope.** Every instant recorded by PlatformDocs is the server clock in UTC (`…Z`); the cutover window is stated in America/Los_Angeles local time by the peer desks and is not stored here. A version's evidence scope is its own publication instant and effective window — the library never claims anything about what the client's site actually serves.

**Unknowns left to Draft/Code:** whether versions 1–2 are seeded as `superseded`; whether `content_digest` is implemented; the exact withdrawal reason-code list (proposed below); pagination shape; whether `check_version_standing` echoes requirement lines (recommended, to avoid a second round trip).

## 6. Reference Data

**Guide (1 row).** `guide_slug = migrate`; title "Migration guide: moving a site onto Juniper Hosting"; `canonical_url = https://docs.juniperhost.net/migrate`; publisher "Juniper Hosting"; `current_version_number = 4`; no open draft. Needed by every read and by the coordinator's pin.

**Version states (4 codes).** `draft`, `current`, `superseded`, `withdrawn`. Needed to interpret the chain listing and the standing read.

**Standing codes (closed).** `current`, `superseded`, `withdrawn`, `not_yet_effective`, `expired`, `draft`, `no_current_version`. Needed by the re-pin read.

**Withdrawal reason codes (proposed, ≤10).** `incorrect_nameservers`, `incorrect_network`, `incorrect_ttl`, `unsafe_instructions`, `superseded_in_error`, `wrong_audience`, `legal_or_policy`, `other`. Representative, not verified; needed by `withdraw_version` and by the acceptance desk's ability to say *why* a pin stopped standing.

**Requirement-line codes (5 + notes).** `target_nameservers`, `serving_network`, `serving_network_holder`, `delegation_ttl_seconds`, `save_ahead_minimum_seconds`, `requirement_notes` — with the units and comparison conventions in §3/§5.

**Version chain (opening fixture).** v4 current (published 2026-06-30, effective open-ended, canonical URL); v3 withdrawn (archived URL, reason code, superseded by 4); optionally v2/v1 superseded. These are seeded documentation records, not a catalog of eligible client cases — there is no eligibility classification here, and the library must not invent one for a peer.

## 7. Response Examples

No verified source responses exist for Juniper Hosting (fictional product, no public API specification). The documented analogue shapes below are shown only to anchor semantics; PlatformDocs' own JSON envelopes, pagination and error bodies are **simulator-local and left to Draft**.

Read the Docs API v3 — list envelope and version object (documented; `state`/`active`/`hidden`/`created`/`urls` are the analogue for "numbered version, current vs hidden"):

```json
{
  "count": 2, "next": null, "previous": null,
  "results": [
    {"id": 41, "slug": "v4", "verbose_name": "4", "type": "tag",
     "state": "closed", "active": true, "hidden": false, "built": true,
     "created": "2026-06-30T00:00:00Z",
     "urls": {"documentation": "https://docs.juniperhost.net/migrate/", "vcs": null}}
  ]
}
```

GitHub Releases — the draft/published distinction that grounds "publication instant is server-stamped and null until published" and post-publication immutability (documented fields shown; abbreviated):

```json
{
  "tag_name": "v4",
  "draft": false,
  "prerelease": false,
  "created_at": "2026-06-29T18:20:00Z",
  "published_at": "2026-06-30T00:00:00Z",
  "html_url": "https://docs.juniperhost.net/migrate"
}
```
For a draft release the same object carries `"draft": true` and `"published_at": null` — the property PlatformDocs must preserve for an open guide draft.

Established business fields and consequences (not JSON shape) that Draft must carry into its own records: `guide_slug`, `version_number`, `state`, `source_url`, `published_at`, `effective_from`, `effective_to`, `supersedes_version_number`, `superseded_by_version_number`, `withdrawn_at`, `withdrawal_reason_code`, `withdrawal_note`, and the five typed requirement lines with the values and comparison rules in §3/§5. No conflict with the supplied ecosystem contract was found; the only unfixed inputs are the nameserver pair, the save-ahead duration, the withdrawal reason vocabulary and the archived-version URL convention, all flagged above as scenario choices that must stay consistent with DomainDesk.