1. **Direction**
DiscoveryTree — a litigation-support **case-folder library** that resolves a counsel-supplied folder pointer (or a selective matter/court/folder-type/date composite) into an exact case folder, then exposes *dated, revision-aware* attachment versions and serves the **effective** attachment as of the current counsel instruction while marking voided/obsolete versions. It fills the "upstream evidence container" gap: no member can locate the contract exhibit unless the folder→file→version→attachment chain is resolvable and revision-aware.

2. **Overview**
Operator: the litigation support coordinator at Harlow & Finch LLP, Boston, Massachusetts (America/New_York, 10:00 EDT on 2026-07-20). Two connected workflows: (a) **pointer resolution** — an outside-counsel message supplies a case-folder pointer plus an effective date; the coordinator resolves it to exactly one matter folder (matter number, court, cycle code, folder type) and (b) **effective-attachment reading** — the coordinator walks the folder's file list, reads the schedule file's version history, and opens the version that is ACTIVE as of the instruction date, which reveals the vault exhibit reference, document type, execution date and document version consumed by DiscoveryVault. The voided 9 July version remains readable as an exclusion candidate but yields no exhibit reference; the retired 2025 pointer resolves to NO-MATCH.

*Business basis and source grounding.* No public legal-ethics or court API defines "folder with voided attachment versions", so the data model is grounded in a real document-management contract: **Microsoft Graph v1.0** `driveItem`, `driveItemVersion`, `publicationFacet` and SharePoint `listItem` resources (learn.microsoft.com/graph/api/resources/driveitem, /driveitemversion, /publicationfacet, /listitem; operations `driveItem-list-versions`, `driveItem-get`, `driveItem-list-children`, `driveItemversion-get-content`, `listItem-list`). Folder metadata and the "selective composite lookup" use the Graph/SharePoint list-items query with indexed columns and the `Prefer: HonorNonIndexedQueriesWarningMayFailRandomly` header. **No version of Graph or SharePoint has an ACTIVE/VOID/WITHDRAWN status**: `publication.level` (published / checkout) and SharePoint content approval (Approved / Pending / Rejected) are the nearest real analogues. The `ACTIVE / VOID / WITHDRAWN` catalog and the `SUPERSEDED / AUDIENCE-MISMATCH / NO-MATCH` exclusion reasons come from the supplied shared brief and are implemented locally as governance metadata on the version record. Likewise, the "attachment descriptor / exhibit reference" is a **local** business record, not a Graph resource; Graph only supplies the version-content stream. Everything below about exhibit references, pointers, cycle codes and matter folders is a simulation adaptation of that document-management contract.

Scope and exclusions (stated once): the library holds matter folders, files, immutable versions and attachment descriptors. It does **not** hold exhibit contents or exhibit access rights (DiscoveryVault), counsel messages (DiscoveryMail) or disclosure register entries (DiscoveryList), and it never exposes `list_all`, wildcard/blank lookups, `$search`/`search(q=)`, cross-matter enumeration or bulk export — even though Graph offers such endpoints.

3. **Entities**

- **CaseFolder** (source mapping: Graph `driveItem` with a `folder` facet inside a SharePoint document library, plus a metadata `listItem`). Purpose: the container a counsel pointer targets. Fields: opaque folder key (e.g. `FLD-00A7`); matter number (public, e.g. `2026-CV-04187`); court (closed code, e.g. `SUFFOLK-SUPERIOR`); disclosure-cycle code (`SUPP-2026-07`); folder type (`CONTRACT-EXHIBITS`); display title; `opened_on` and `closed_on` (business dates, `yyyy-MM-dd`, `closed_on` nullable — a closed folder is outside the active window for date-selective lookup); file count; `retired_on` (nullable; retired folders are removed from the active index so pointers to them return NO-MATCH). Relationship: one folder → many FolderFiles.
- **FolderFile** (source mapping: `driveItem` with a `file` facet). Purpose: a named document inside a folder. Fields: opaque file key (`FIL-01D2`); parent folder key; name (`Supplemental Exhibit Schedule.docx`); media type; `current_version_id`; version count. Relationship: one file → many FileVersions (1..n, immutable, never deleted).
- **FileVersion** (source mapping: Graph `driveItemVersion` + local governance columns). Fields: version id string (`1.0`, `2.0`, `3.0` — Graph's SharePoint version-id form); `published_on` date-time (UTC ISO-8601, rendered in America/New_York); `published_by` (staff display name); `size_bytes` (int, may be omitted when unknown); source `publication.level` (`published` | `checkout`); **local** `status` (`ACTIVE` | `VOID` | `WITHDRAWN`, from the shared closed catalog); **local** `status_changed_on` (nullable) and `status_authority` (nullable free reference, e.g. the voiding counsel message id — set only for non-ACTIVE versions); **local** `supersedes_version_id` (nullable) and `superseded_by_version_id` (nullable). Version order is by `published_on`, ties broken by version id. At most one ACTIVE version per file at any instant.
- **AttachmentDescriptor** (local business record attached to a FileVersion; not a Graph resource). Purpose: what the schedule version points at. Fields: `present` (boolean — a version may legitimately have no attachment, e.g. an early working draft); when present: `document_title`, `document_type` (closed code, e.g. `MSA`, `SOW-DRAFT`), `document_date` (`yyyy-MM-dd` business date — execution date for executed instruments, draft date for drafts), `document_version` (the instrument's own version label, e.g. `2.0`), `vault_reference` (string, **only** for executed/in-vault instruments; absent or omitted for drafts), `page_count` (int, optional), `digest_sha256` (string, optional — never a substitute for the vault record). The descriptor is the handoff payload to DiscoveryVault; it must not carry confidentiality codes or audiences (vault-owned).
- **FolderPointer** (source mapping: Graph driveItem `id` / `webUrl` path token, recorded by DiscoveryMail). Fields: pointer string (`PTR-FLD-…` folder-level, `PTR-VER-…` version-pinned), issuing message reference (peer-owned, read-only copy), `pinned_version_id` (nullable; only for `PTR-VER-` pointers), `effective_date` (`yyyy-MM-dd`, nullable). A pointer is an *input*, not owned state; DiscoveryTree stores no mail content.
- **ResolutionRecord** (local audit, never on any peer wire). Fields: request kind (`POINTER` | `SELECTIVE`), input echo (pointer or the four selective criteria), resolved folder/file/version keys, outcome (`RESOLVED` | `NO-MATCH` | `VOID` | `WITHDRAWN`), and `checked_at` (default `2026-07-20T14:00:00Z`).

Types/constraints inherited from the source: ids are opaque strings; date-times are ISO-8601 UTC with `Z`; `size` is Int64; collections are paged with `@odata.nextLink`; the `publication` facet is `{level, versionId}` with `level` ∈ {published, checkout}.

4. **Tools**
Local names/signatures/envelopes are Draft's choice; these are the capabilities required by the connected workflows, with source operations.

1. **Resolve an exact folder pointer.** Input: pointer string. Source: Graph `GET /drives/{drive-id}/items/{item-id}` (or path form `GET /drives/{drive-id}/root:/{path}`), documented to return 404 `itemNotFound` for unknown/malformed ids. Effect: returns CaseFolder metadata, and for a `PTR-VER-` pointer also the pinned FileVersion's `status` and `status_changed_on`. Refusals: blank or non-pointer input → rejected as invalid input (required form stated, no candidate offer); unknown or retired pointer → NO-MATCH with a fixed statement of the safe recovery route (selective lookup by matter + court + folder type + date); pinned version not ACTIVE → outcome `VOID`/`WITHDRAWN` and **no attachment descriptor and no vault reference in the response**. Never returns a "did you mean" list.
2. **Selective composite folder lookup.** Inputs (all required, no wildcard/blank/omission): matter number, court code, folder type, as-of date. Source: Graph `GET /sites/{site-id}/lists/{list-id}/items?expand=fields(select=…)&filter=fields/MatterNumber eq '…' and …`, which fails by default on unindexed columns (that failure is the authentic basis for refusing broad queries). Effect: bounded result page (≤5 folders) of folder metadata (`opened_on`, `closed_on`, cycle code, file count) — enough to disambiguate the current cycle folder from a closed prior-cycle folder of the same matter. Refusals: fewer than all four criteria → rejected, no partial scan.
3. **List a folder's files.** Input: exact folder key (plus optional page cursor). Source: Graph `GET /drives/{drive-id}/items/{item-id}/children` (server default page size, `@odata.nextLink`). Effect: file key, name, media type, `current_version_id`, version count. Refusal: unknown folder key, blank key, or a key that is a file → invalid/not-found, no siblings.
4. **Read a file's version history as of a date.** Inputs: exact file key, as-of date (`yyyy-MM-dd`, normally the counsel instruction's effective date). Source: Graph `GET /drives/{driveId}/items/{itemId}/versions` (driveItemVersion collection; version content is a separate `/versions/{version-id}/content` call returning a 302 to a short-lived pre-authenticated URL). Effect: ordered versions with `published_on`, `published_by`, `publication.level`, local `status`, super session links and an explicit `effective_version_id` (the ACTIVE version whose `published_on` date ≤ as-of date and which has no later ACTIVE successor) or `null` when none is ACTIVE. Includes non-ACTIVE versions so an exclusion candidate can be recorded.
5. **Read one version's attachment descriptor.** Inputs: exact file key + exact version id. Source: `GET …/versions/{version-id}` and `/content` for the underlying bytes (bytes themselves are out of scope; only the descriptor is returned here). Effect: on an ACTIVE version — the AttachmentDescriptor including `vault_reference`, `document_type`, `document_date`, `document_version`; on a VOID or WITHDRAWN version — refusal carrying only `status`, `status_changed_on` and the recovery route, **never** the descriptor's `vault_reference`, and never a hint about which version is ACTIVE. Also refuses when the descriptor is absent (`present: false`).
6. *(Optional, Draft's call — supports the declared alternate business outcome)* **Withdraw or void a version.** Inputs: exact file key + version id + reason code (`WITHDRAWN` | `VOID`) + authority reference (counsel message pointer or coordinator note). Effect: flips local `status` with `status_changed_on` = current_time, records `superseded_by_version_id` when a successor exists; makes the file's `effective_version_id` `null` and every subsequent attachment read on that version refuse. Refusal: re-activating a non-ACTIVE version is not supported (a new version must be published instead); a version already non-ACTIVE cannot be re-terminated with a different reason.

Deliberately **not** provided: `list_all`/unrestricted enumeration, `$search`/`search(q=)`/`$filter` on free text, wildcard or blank criteria, cross-matter listing, bulk/zip export, a single call that maps a matter number straight to a vault reference (that would collapse the workflow), and any read of vault confidentiality/audience data.

5. **State & Rules**

*Resolution*
- Pointers are matched exactly and case-sensitively; there is no prefix, fuzzy or partial matching. Unknown, malformed, or retired pointers return NO-MATCH; the response text is identical for unknown and retired pointers so a retired reference cannot be confirmed as historical (adapted from Graph's uniform `itemNotFound`).
- Version-pinned pointers resolve the folder but report the pinned version's current `status`; when the pinned version is not ACTIVE the outcome is `VOID`/`WITHDRAWN` with no descriptor. This is the 9 July path: the analyst sees only a VOID version plus the matter/court/type/date recovery route.
- The selective lookup requires all four criteria (matter number, court, folder type, as-of date) and returns only folders whose `[opened_on, closed_on or ∞]` window contains the as-of date. Similar matter numbers are *different matters*, not near matches — 2026-CV-04178 can only be reached by naming it.

*Versioning*
- Versions are immutable after publication: only `status`, `status_changed_on`, `status_authority`, `superseded_by_version_id` may change. Voiding never deletes a version or its descriptor; the descriptor stays readable in an exclusion context only through register-level recording, never by returning `vault_reference` for a non-ACTIVE version.
- Exactly one ACTIVE version per file at any instant; "effective as of date D" = the ACTIVE version with `published_on` ≤ D and no later ACTIVE successor. A non-ACTIVE version is never promoted by recency: the "latest-looking" version is not automatically effective.
- Status transitions: ACTIVE → VOID or ACTIVE → WITHDRAWN, authorised by a dated counsel instruction (the voiding event records its authority reference). VOID and WITHDRAWN are terminal for that version id; recovery is a new published version, not a reinstatement. A withdrawn attachment (alternate outcome) leaves the file with `effective_version_id = null`; every attachment read then refuses, and the file remains inspectable so the coordinator can report the state.
- No clock skew or future-date tolerance: nothing published after `current_time` (`2026-07-20T14:00:00Z`) exists in the opening state; as-of dates after `current_time` are still servable using only existing versions.

*Disambiguation and anti-leak*
- Two independent attributes separate the active instrument from decoys, and both must be checked by the caller: the **date** (`document_date` 2024-11-12 executed MSA vs 2025-02-03 draft SOW) and the **business attribute** `document_type` (`MSA` vs `SOW-DRAFT`). Status alone is not offered as the discriminator in error text.
- Refusals name only the failed condition (`VOID`, `WITHDRAWN`, `NO-MATCH`, `ATTACHMENT-ABSENT`, `NOT-FOUND`) and the safe recovery route; they never name the correct folder key, version id, exhibit reference, or the count of hidden candidates.
- Caller assertions cannot override stored state: supplying a differently named matter/court alongside a folder key does not re-label the folder; the stored metadata is returned and any mismatch is surfaced as a conflict condition (analogous to Graph returning the requested resource rather than an edited copy).
- Mistaken inputs covered: wrong similar matter number (returns that matter's folder only), stale pinned pointer (VOID path), retired 2025 pointer (NO-MATCH), as-of date before the current version's `published_on` (no effective version → explicit `null`, not the newest), attachment-less version (`present: false`).

Fixture consequences at the opening instant (unchanged until a normal workflow event): the 2026-CV-04187 SUPP-2026-07 `CONTRACT-EXHIBITS` folder is open; its schedule file has v1.0 (2026-07-06, VOID, no attachment), v2.0 (2026-07-09, VOID, draft SOW 2025-02-03, no vault reference), v3.0 (2026-07-16, ACTIVE, executed MSA 2024-11-12, vault reference and document version present). The 2026-CV-04178 folder, the closed SUPP-2026-03 folder of the same matter, and the retired 2025 folder reference are untouched and checkable only by their exact references.

6. **Reference Data**

| Table | Entries (representative) | Needed by |
|---|---|---|
| Court codes | `SUFFOLK-SUPERIOR` = Suffolk Superior Court, Boston, MA; `MIDDLESEX-SUPERIOR`; `BOSTON-MUNICIPAL` | selective lookup criterion; folder metadata display |
| Folder types | `CONTRACT-EXHIBITS`, `PLEADINGS`, `CORRESPONDENCE`, `EXPERT-MATERIALS` | selective lookup criterion; distinguishes the schedule folder from adjacent folders |
| Disclosure-cycle codes | `SUPP-2026-07` (current, opened 2026-07-02); `SUPP-2026-03` (closed 2026-04-30); `RESP-2025-11` (prior-year, retired) | folder metadata; the date window is the tie-breaker when a matter has more than one contract-exhibit folder |
| Version statuses (closed, shared brief) | `ACTIVE`, `VOID`, `WITHDRAWN` | version history, attachment refusals, exclusion-candidate reporting |
| Source publication levels (closed, Graph `publicationFacet.level`) | `published`, `checkout` | version rows; explains why a checked-out version is never effective as of an instruction date |
| Document types | `MSA`, `SOW-DRAFT`, `AMENDMENT`, `COVER-SHEET` | the independent business attribute used to separate executed MSA from draft SOW |
| Pointer prefixes | `PTR-FLD-` (folder-level, with effective date), `PTR-VER-` (version-pinned, legacy style) | pointer resolution; explains the 9 July vs 16 July paths |

Representative opening records (fixtures, not a complete catalogue): `PTR-FLD-2026-07-16-0003` → `FLD-00A7` (2026-CV-04187, SUFFOLK-SUPERIOR, SUPP-2026-07, CONTRACT-EXHIBITS, opened 2026-07-02) with `FIL-01D2` *Supplemental Exhibit Schedule.docx* and `FIL-01DA` *Cover Sheet — SUPP-2026-07.pdf*; `PTR-VER-2026-07-09-0002` → same folder pinned to version `2.0` (VOID); `PTR-FLD-2026-07-08-0001` → `FLD-00B3` (2026-CV-04178, same court/type/cycle, opened 2026-07-08); `PTR-FLD-2025-11-14-0009` → no record (matter `2025-CV-00913`, retired 2025-12-31).

Cross-member fixture note for Draft: the attachment descriptor's `vault_reference` (`EXH-TSNQL-MSA-2024-1112` proposed) and `document_version` (`2.0` proposed) are produced here and consumed by DiscoveryVault, so both members' seeds must use the same literal values; if DiscoveryVault's builder settled a different literal, align DiscoveryTree's seed to it rather than changing the workflow. These values must appear only inside the effective attachment response — never in tool descriptions, error text, or the initial request.

7. **Response Examples**

Source-shape examples (Microsoft Graph v1.0 shapes; ids/values are fixture values). Consequential nullable fields preserved: `publication` may be absent on non-SharePoint drives; `size` may be omitted; `closed_on`/`superseded_by_version_id`/`vault_reference`/`document_version` are the nullable business fields.

Folder children (basis for the file list):
```json
{
  "@odata.context": "https://graph.microsoft.com/v1.0/$metadata#drives('b!Lit')/items('01FOLDERA7')/children",
  "value": [
    {
      "id": "01FILE01D2",
      "name": "Supplemental Exhibit Schedule.docx",
      "size": 48213,
      "createdDateTime": "2026-07-06T19:12:00Z",
      "lastModifiedDateTime": "2026-07-16T20:41:00Z",
      "file": {"mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
      "publication": {"level": "published", "versionId": "3.0"},
      "parentReference": {"driveId": "b!Lit", "driveType": "documentLibrary", "id": "01FOLDERA7", "path": "/drives/b!Lit/root:/2026-CV-04187/SUPP-2026-07/Contract-Exhibits"}
    },
    {
      "id": "01FILE01DA",
      "name": "Cover Sheet — SUPP-2026-07.pdf",
      "size": 91240,
      "createdDateTime": "2026-07-02T15:04:00Z",
      "lastModifiedDateTime": "2026-07-02T15:04:00Z",
      "file": {"mimeType": "application/pdf"},
      "publication": {"level": "published", "versionId": "1.0"},
      "parentReference": {"driveId": "b!Lit", "driveType": "documentLibrary", "id": "01FOLDERA7"}
    }
  ],
  "@odata.nextLink": "https://graph.microsoft.com/v1.0/drives/b!Lit/items/01FOLDERA7/children?$skiptoken=..."
}
```

Version list (basis for the version history; `status`, `status_changed_on`, `supersedes_version_id` and the attachment descriptor are **local governance fields**, not Graph properties):
```json
{
  "@odata.context": "https://graph.microsoft.com/v1.0/$metadata#drives('b!Lit')/items('01FILE01D2')/versions",
  "value": [
    {"id": "1.0", "lastModifiedDateTime": "2026-07-06T19:12:00Z",
     "lastModifiedBy": {"user": {"displayName": "Marcus Bell", "id": "8f21"}},
     "publication": {"level": "published"}, "size": 44110},
    {"id": "2.0", "lastModifiedDateTime": "2026-07-09T21:05:00Z",
     "lastModifiedBy": {"user": {"displayName": "Marcus Bell", "id": "8f21"}},
     "publication": {"level": "published"}, "size": 45880},
    {"id": "3.0", "lastModifiedDateTime": "2026-07-16T20:41:00Z",
     "lastModifiedBy": {"user": {"displayName": "Elena Ruiz", "id": "b40c"}},
     "publication": {"level": "published"}, "size": 48213}
  ]
}
```
Local additions on these rows would read e.g. `"status": "VOID", "status_changed_on": "2026-07-16"` for `2.0` and `"status": "ACTIVE", "supersedes_version_id": "2.0"` for `3.0`; `status_authority` on `2.0` references the 16 July counsel message. The version-content call (`GET …/versions/3.0/content`) is documented to answer `302` with a short-lived pre-authenticated URL; whether a `@microsoft.graph.downloadUrl` annotation appears on the version resource itself is version-dependent — treat as unverified and do not depend on it.

Error/not-found envelope (Graph error shape, reused as the basis for NO-MATCH; the `message` must not name any hidden candidate):
```json
{"error": {"code": "itemNotFound",
           "message": "The resource could not be found.",
           "innerError": {"date": "2026-07-20T14:00:00", "request-id": "2c9f…", "client-request-id": "2c9f…"}}}
```
Documented Graph codes worth reusing as the local refusal vocabulary: `invalidRequest` (400 — here: blank/malformed pointer, missing selective criteria), `itemNotFound` (404 — unknown/retired pointer, unknown folder or file key), `accessDenied` (403 — request outside the coordinator's permitted scope). Local-only refusal codes (`VOID`, `WITHDRAWN`, `ATTACHMENT-ABSENT`) have no Graph equivalent and are simulation choices; the AttachmentDescriptor, pointer records and register-facing fields are likewise local, so their exact JSON envelopes, list/pagination casing and error bodies are left to Draft.

**Unresolved (for Draft, not to be invented as vendor fact):** (a) whether a checked-out (`publication.level = "checkout"`) version is displayed at all, and whether minor SharePoint versions surface in the Graph version list — treat only `published` versions as effective and mark any checkout row as explicitly non-effective; (b) alignment of the `vault_reference` and `document_version` literals with DiscoveryVault's seeds; (c) whether the optional withdraw/void transition tool is exposed, since the shared opening state requires v3.0 to be ACTIVE at 2026-07-20T14:00:00Z.