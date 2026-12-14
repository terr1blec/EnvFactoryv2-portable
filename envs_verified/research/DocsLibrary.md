1. **Direction**
DocsLibrary — the documentation curator's versioned library-docs console for `trellis-client` at Arborline Software. It fills the missing documentation-evidence step in the supplied ReleaseTeam chain: a numbered, immutable doc snapshot that a maintainer reads (and whose exact version label the pull request cites) before the fix is finalised.

2. **Overview**
This is the supplied ecosystem member; no gap discovery was performed. The operator is the documentation curator (a second hat worn by the same signed-in Arborline staffer) who publishes numbered documentation versions of the `trellis-client` client library with change notes and deprecation markers, keeps every published snapshot readable and citable, and serves the exact version a maintainer reads while preparing the #412 month-end roster-export fix. Two connected workflows live here: (a) *author → publish → correct/supersede/withdraw* of a numbered doc version, and (b) *read → record citation* of one published version and topic so the maintainer can carry `documentation_version = "2.4"` (plus a content digest for evidence) onto the pull request, with staleness visible if that version is later superseded or withdrawn.

**Source basis and limitation.** There is no public vendor API for a "documentation curator console"; nothing here is a vendor endpoint. The design is grounded in documented *conventions* rather than one product's REST contract:
- **SemVer 2.0.0** (semver.org) — `MAJOR.MINOR.PATCH`, numeric precedence per identifier, pre-release ordering (`2.4.0-rc.1 < 2.4.0`), build metadata ignored for precedence. Used for version-label ordering and for "a correction is a new number, never an edit".
- **npm registry / `npm deprecate`** (docs.npmjs.com, npm registry package document) — a published version manifest is immutable, while `deprecated` is a *mutable string message* that can be set and cleared afterwards without unpublishing; deprecation never deletes history. This grounds mutable deprecation metadata over immutable published content.
- **Read the Docs API v3 versions resource** (docs.readthedocs.org, `GET /api/v3/projects/{project}/versions/`) — version objects carry `slug`, `verbose_name`, `active`, `hidden`, `built`, `type`, `urls.documentation`; deactivating a version keeps it readable. Field *names/meanings* are from the API reference; exact nullability/serializer details are unverified from memory and are not relied on.
- **Docusaurus docs versioning** (`versions.json`, `versioned_docs/version-<label>`) — each published version is a frozen snapshot directory; the "current" docs are not edited in place.
- **OpenAPI 3.1** (`deprecated: true` on an operation/parameter) — per-element deprecation markers as they appear in published reference docs.
- **ISO 8601-1:2019** — calendar-date form `YYYY-MM-DD`. (The *inclusive-range* rule is a `trellis-client` documentation convention authored in this environment, not an ISO requirement.)

Scope exclusions: DocsLibrary does not triage issues, own branches/commits/pull requests, record review verdicts, run tests, or publish releases; it holds no code and no release notes. It only owns doc versions, doc topics, deprecation markers, and read citations.

3. **Entities**

- **LibraryProduct** — the documented library. One record: `name: "trellis-client"`, `owner: "Arborline Software"`, `documents_release_line: "2.4"`, `current_version_label` (the version a maintainer should read now), `latest_published_at`. Relationship: every doc version, topic, marker and read belongs to one product. The Trellis *application* itself is out of scope (this console documents the client library only).

- **DocumentationVersion** — one numbered, immutable published snapshot. Fields: `product`, `version_label` (string, e.g. `"2.4"`; **this is the value that crosses to RepoBench's `documentation_version`**), `documents_library_version` (e.g. `"2.4.0"`; which `trellis-client` release behaviour the snapshot documents), `state` ∈ {`published`, `deprecated`, `withdrawn`}, `is_current_for_line` (bool, at most one true per product), `published_at` (ISO 8601 UTC instant, server clock), `published_by`, `change_notes` (`summary` string, required non-empty; `bullets` string[]), `topics` (ordered list of DocumentationTopic), `content_digest` (hex digest computed deterministically over ordered `topic_key` + per-topic digest), `citation_token` (opaque string embedding product, label and digest — format is a simulator choice), `supersedes` (label or null), `superseded_by` (label or null), `deprecation_markers` (list), `withdrawn_at` / `withdrawn_by` / `withdrawn_reason`. Drafts are a separate record, so a `DocumentationVersion` always exists only after publication. Immutable after publication: `version_label`, `documents_library_version`, `topics`, `change_notes`, `content_digest`, `published_at`.

- **DocumentationTopic** — one section inside a version, keyed by a closed catalog key. Fields: `topic_key`, `title`, `body` (plain-text/markdown-ish content), `digest`. Topics are per-version content (not shared), so `date-ranges` text can differ between `2.3` and `2.4`. Consequential `2.4` content that the maintainer must satisfy (simulator-authored doc text, grounded in the ISO-8601/npm/OpenAPI conventions above, not quoted from any vendor):
  - `date-ranges`: `from`/`to` are ISO 8601 calendar dates (`YYYY-MM-DD`); **both endpoints are inclusive**; "month-end" means the last calendar day of the named month (28/29/30/31 per the Gregorian calendar); `to` before `from` is rejected with `RangeError`; dates are interpreted in the roster's configured timezone (default `America/Detroit`).
  - `roster-export`: `exportShifts({from, to, format: "csv"})`; an empty CSV body is correct **only** when no shift *starts* within the inclusive range; the header row is always emitted; a shift starting on the last day of the month must be included.

- **DocumentationDraft** — unsent authoring state before a number is consumed. Fields: `draft_id`, `product`, `proposed_version_label`, `documents_library_version`, `based_on_version`, `change_notes`, `topics` map, `pending_deprecation_markers`, `author`, `created_at`, `updated_at`. A discarded draft never becomes a version and never appears in version lists.

- **DeprecationMarker** — a per-element deprecation notice attached to a published version's content and mutable afterwards (npm `deprecated` analogy). Fields: `id`, `product`, `declared_in_version` (label), `topic_key`, `element` (e.g. `exportRoster({month})`), `message` (non-empty string; required), `replacement` (e.g. `exportShifts({from, to})`), `removal_target_version` (e.g. `"3.0.0"`), `reason_code` (closed catalog), `state` ∈ {`active`, `cleared`}, `effective_at` (may be a future date — legitimate future attribute), `set_at`, `cleared_at`, `cleared_reason`. Clearing keeps the record and the clearing event; it does not erase that the marker existed.

- **DocumentationRead** (read receipt / citation) — evidence that a specific person read a specific published version's topic for a purpose. Fields: `read_id`, `product`, `version_label`, `topic_keys` (≥1), `purpose` (closed catalog), `issue_reference` (e.g. `412`, the shared upstream case reference — DocsLibrary records it, it does not own issue state), `citation_token`, `content_digest` captured at read time, `read_at`, `reader`, `is_stale` (bool), `stale_reason` (e.g. `superseded_by: 2.4.1`, `version_withdrawn`). Read receipts are append-only; a re-read creates a new receipt.

- **DocumentationEvent** — append-only audit trail per product/version/draft: `draft_created`, `draft_updated`, `draft_discarded`, `version_published`, `marker_set`, `marker_cleared`, `version_deprecated`, `version_withdrawn`, `read_recorded`, `read_invalidated`, with actor, instant, reason and previous/new values.

- **ReferenceCatalog** — the closed picklists described in §6.

Ownership/relationships: `trellis-client` (LibraryProduct) → many DocumentationVersion (labels ordered by SemVer precedence within the product; at most one `is_current_for_line`) → ordered DocumentationTopic → 0..n DeprecationMarker; DocumentationDraft promotes to DocumentationVersion on publish; DocumentationRead points at exactly one published version and never at a draft.

4. **Tools**
No verified vendor endpoints exist for this console; the following are required capabilities with their established information requirements, preconditions and effects. Names, argument names, defaults and envelopes are Draft's to settle; the values that must be exposed are noted.

Discovery and reads
- **List documentation versions** — filter by product, `state`, release line, `documents_library_version`, `has_active_deprecation`, `q`, with pagination; newest-first by SemVer precedence, not by publication order alone. Must let the operator locate `2.4` and see `2.3`/`2.2` beside it.
- **Get documentation version** — full readback of one version: label, state, `documents_library_version`, `published_at`/`published_by`, `change_notes`, ordered topic index with digests, `content_digest`, `citation_token`, `supersedes`/`superseded_by`, active and cleared deprecation markers, withdrawal facts. This is the readback that supplies `documentation_version = "2.4"` plus a citable digest.
- **Read documentation topic** — returns one topic's body verbatim at a given published version, with its digest and the version's `citation_token`. Refuses on a draft (not yet published), on a `withdrawn` version (unless the caller asks for historical view, which returns the text flagged non-citable), and on an unknown `topic_key`.
- **Check documentation citation** — given `version_label` (+ optional digest/token), answers whether it is currently citable for its release line: `citable: true|false` with reasons (`current`, `superseded_by 2.4.1`, `withdrawn`, `deprecated — still citable`, `not the current version for line 2.4`). Used by the maintainer before citing on the pull request and after a supersession.
- **List documentation reads** — the recorded citations, filterable by version, purpose and issue reference; surfaces `is_stale`.
- **Get reference data** — the closed catalogs of §6, required before any write.

Authoring and publication
- **Create documentation draft** — stage a new numbered version: `proposed_version_label`, `documents_library_version`, `based_on_version` (copies that version's topics as a starting point), `change_notes`, initial topics. Refuses a label that duplicates an existing version in the product, or that is not greater than the current published label by SemVer precedence (an equal label must be handled as a correction → new patch label), or a `documents_library_version` outside the catalog. Consumes no number.
- **Update documentation draft** — revise change notes, topic bodies, pending deprecation markers, or the proposed label/`documents_library_version` while still a draft; records the previous values in the event trail.
- **Discard documentation draft** — throw away a mistyped or abandoned draft; no version, no label consumption.
- **Publish documentation version** — promotes a draft to an immutable numbered version. Preconditions: non-empty `change_notes`; every required topic key present and non-empty (`overview`, `date-ranges`, `roster-export`, `upgrade-notes`, `deprecations`); marker messages non-empty and `removal_target_version` a valid SemVer; label valid and greater than the current published label. Effects: `published_at` from the server clock (never caller-supplied, never future-dated), `state = published`, `is_current_for_line = true` and the previous current version flipped to false, `supersedes` set when a prior label is named, digests computed, `version_published` event. Refusals are explicit and leave the draft intact.
- **Set / clear deprecation marker** — attach a deprecation notice to a published version's element (`topic_key`, `element`, `message`, `replacement`, `removal_target_version`, `reason_code`, optional future `effective_at`) or clear an existing one with a reason. Mutable metadata on an immutable snapshot (npm-style): allowed after publication, never rewrites topic bodies or change notes, always leaves a `marker_set`/`marker_cleared` event. Refuses an unknown `topic_key`/element, an empty message, or a `removal_target_version` not greater than the declaring version's release line.
- **Deprecate documentation version** — mark a whole published version `deprecated` (typically because a newer version supersedes it), with reason and optional future `effective_at`. A deprecated version stays readable and citable (it is stale-but-historical, exactly like an npm-deprecated release).
- **Withdraw documentation version** — retract a version published with wrong content or a wrong `documents_library_version`, with reason; state becomes `withdrawn`, content stays readable for audit, `is_current_for_line` is cleared, and every open read receipt naming it flips to `is_stale` with `version_withdrawn`. The normal recovery path is a fresh draft + publication of a corrected label, not an edit.
- **Record documentation read** — the citation write: `version_label`, `topic_keys`, `purpose`, `issue_reference`, captures `content_digest` and `citation_token` at read time, returns `read_id` and whether the version is current. Refuses a draft version or an unknown topic. This is how "the 2.4 docs have been read for #412" becomes observable.
- **List documentation events** — the audit trail for one version, draft or the product.

Peripheral CRUD (product admin, per-topic alias management, bulk import) is deliberately omitted.

5. **State & Rules**

Publication lifecycle (product `trellis-client`)
1. `draft` (DocumentationDraft, invisible to version lists) → `published` on publication, or discarded.
2. `published` → `deprecated` when a newer numbered version supersedes it, or `withdrawn` on retraction. Both remain readable; neither is deletable.
3. Corrections: a published version is **never edited**. Wrong month-end wording, a wrong `documents_library_version`, or a mis-keyed label after publication are handled by (a) publishing a new label that `supersedes` the wrong one — e.g. `2.4` superseded by `2.4.1`, both documenting `trellis-client 2.4.0` — or (b) withdrawing the wrong version when its content is unsafe to cite, followed by publishing the corrected label. A draft-level mistake is discarded, not published.
4. Version ordering within a product follows SemVer 2.0.0 precedence (semver.org): numeric major/minor/patch comparison, then pre-release identifiers; build metadata is ignored. Publication refuses a label ≤ the current published label. `is_current_for_line` is singular per product and moves only on publication of a greater label; withdrawal of the current version leaves the line with **no** current version until a replacement is published (surfaced, not silently substituted with an older snapshot).
5. `published_at`, `read_at`, `set_at` come from the server clock at the shared instant base (2026-07-20T14:00Z onward); caller-supplied past or future publication instants are refused. `effective_at` on a deprecation marker or version deprecation *may* be in the future (a legitimate future attribute) — the marker/deprecation is recorded now and takes effect on that date; nothing is processed early.

Evidence and citation rules
6. Only a `published` (or `deprecated`) version is citable. Reading a draft or a withdrawn version does not produce a citable receipt; a `withdrawn` version's text is readable for audit but flagged non-citable.
7. A DocumentationRead is bound to the exact `version_label` **and** the `content_digest` observed at read time. If the version is later superseded or withdrawn, the receipt becomes `is_stale` with a reason; it is not deleted and is not silently re-pointed at the newer version. The maintainer must read the current version again and carry the new label to the pull request (RepoBench corrects the citation on its side).
8. Citing a non-current version is allowed but flagged: `check documentation citation` returns `citable: false, reason: not the current version for line 2.4` when the maintainer names `2.3` while `2.4` is current. The console never rewrites the caller's citation value.
9. A read receipt's `issue_reference` is the shared upstream case reference (#412) recorded as an attribute; DocsLibrary does not read or assert issue state, and a caller assertion that #412 is accepted cannot be verified or contradicted here — it is stored as given, labelled as caller-supplied.
10. The value that crosses the boundary is the plain version label (`"2.4"`), optionally accompanied by `content_digest` and `citation_token` for evidence. Shared workflow identity (issue reference, revision SHAs, verdict, run result) is peer-owned and not modelled here.

Deprecation rules
11. A marker's `message` is required and non-empty (npm `deprecate` requires a message; an empty message is the clear operation). Clearing sets `state = cleared`, keeps `set_at`/`cleared_at`/reason, and removes the marker from "active" reads; it never removes the fact it existed.
12. A marker cannot target a `removal_target_version` that is not greater than the declaring version's release line, and cannot reference a `topic_key` outside the catalog or an `element` absent from that topic's text (unknowns are refused, not coerced).
13. Deprecating or withdrawing a version does not alter any other version's markers, topics or digests.

Scenario/simulator choices (explicitly not source facts)
- The document-version label scheme (`2.4` documents release line 2.4; a corrected snapshot for the same line uses a patch increment such as `2.4.1`) is a local choice; SemVer only supplies the ordering rules.
- The required-topic set, the digest construction, the `citation_token` format, the staleness flag and the `is_current_for_line` rule are local choices.
- The documented month-end/inclusive-range semantics are authored `trellis-client` doc text used to make the fix checkable; inclusivity is *not* attributed to ISO 8601.
- Unknown/unverified: exact Read the Docs v3 serializer nullability, and whether any real docs host would permit post-publication marker mutation (npm permits it for `deprecated`; Docusaurus snapshots do not). The immutable-content + mutable-marker split is a deliberate blend of the two conventions and is labelled as such.

6. **Reference Data**

- **Products** (1 entry): `trellis-client` — Arborline Software, release line `2.4`, `current_version_label: "2.4"`. Needed by every write and read.
- **Documentation version states** (closed): `published`, `deprecated`, `withdrawn`. (Draft is a record type, not a version state.)
- **Documented library versions** (closed; ≤10): `2.2.0`, `2.3.0`, `2.3.1` (the version named in the #412 report), `2.4.0` (target release, Friday 24 July 2026), `2.4.0-rc.1` (pre-release; ordered before `2.4.0`). `publish`/`update draft` reject a `documents_library_version` outside this set.
- **Topic catalog** (closed, 7): `overview`, `installation`, `date-ranges`, `roster-export`, `errors`, `upgrade-notes`, `deprecations`. Required at publication: `overview`, `date-ranges`, `roster-export`, `upgrade-notes`, `deprecations`. The maintainer reads `date-ranges` and `roster-export` for #412.
- **Deprecation reason codes** (closed): `replaced-api`, `renamed-parameter`, `semantics-change`, `removed-in-major`, `documentation-correction`.
- **Read purposes** (closed): `change-preparation` (the maintainer before finalising a diff), `review` (a reviewer checking documented behaviour), `release-verification` (release coordinator confirming notes match the cited docs).
- **Seeded published versions** (prerequisite data, aligned to the 2026-07-20T14:00Z opening): `2.2` — published earlier, `deprecated`, superseded by `2.3`, carries a cleared or active marker for `exportRoster({month})`; `2.3` — published, superseded by `2.4`, `date-ranges` text describes `month` as a 1–12 integer (the older semantics); `2.4` — published 2026-07-06, `documents_library_version: "2.4.0"`, `is_current_for_line: true`, change notes referencing the date-range API, an **active** deprecation marker `exportRoster({month})` → `exportShifts({from, to})`, removal target `3.0.0`, and the ISO-8601/inclusive/month-end topic text from §3. **No DocumentationRead exists for issue #412 at the opening instant** (the shared fact "2.4 is published but not read for this change").
- **Opening drafts / reads**: none required; a draft may exist only if Draft chooses to seed one, and it must not consume a label.

The seeded versions are examples for a reachable workflow, not a closed eligibility catalog: further labels are created through draft + publication, and peers cannot inject doc versions.

7. **Response Examples**

Source responses for this console are **unverified** — no public vendor API exists for a documentation-curator console — so local record, list, pagination and error JSON are left to Draft. Established business fields and consequences are in §3 and §5.

Verified source shapes that ground the design (kept minimal; these are conventions, not this member's envelope):

npm registry package document — a published version manifest is immutable while `deprecated` is a mutable string, absent when not deprecated (`npm deprecate <pkg>@<range> "<message>"`; an empty message removes it):
```json
{
  "name": "trellis-client",
  "dist-tags": { "latest": "2.4.0" },
  "versions": {
    "2.3.1": { "name": "trellis-client", "version": "2.3.1" },
    "2.4.0": {
      "name": "trellis-client",
      "version": "2.4.0",
      "deprecated": "use exportShifts({from, to}) instead of exportRoster({month}); exportRoster is removed in 3.0.0"
    }
  }
}
```

Read the Docs API v3 version object (field names/meanings from the API reference; exact serializer nullability **unverified** — do not copy as a local contract):
```json
{
  "slug": "2.4",
  "verbose_name": "2.4",
  "active": true,
  "hidden": false,
  "type": "tag",
  "built": "2026-07-06T15:22:41Z",
  "urls": { "documentation": "https://trellis-client.readthedocs.io/en/2.4/", "dashboard": "..." }
}
```

SemVer precedence (semver.org 2.0.0) that the label-ordering rule relies on: `2.4.0-rc.1 < 2.4.0 < 2.4.1`; build metadata such as `2.4.0+build.7` is ignored for precedence and therefore must not be used to distinguish two documentation labels.

Open questions left to Draft: the exact shape of the citation token, whether `check documentation citation` is a separate tool or a mode of the version readback, and whether withdrawal of the current version should be refused outright rather than leaving the line without a current version.