1. **Direction**
`TransferTree` — the shared-document half of the PeopleTransferHub transfer: a case-scoped, path-addressable store of dated transfer slips in which exactly one nested current slip is the first and only source of the staff key `SN-2849176`, a superseded slip is retained as a decoy, and a stale path lead returns a bare `NO_ENTRY` that must be recovered through the case folder index rather than through the error.

2. **Overview**
The operator is an HR records officer (the transfer coordinator's hat) working a shared file area for case `HR-TRF-26-0716-042` at the fixed opening clock `2026-07-20T14:00:00Z` (Europe/London, BST). Two connected workflows: (a) *locate the authoritative slip* — the coordinator arrives with a stale path from TransferInbox, gets `NO_ENTRY`, opens the exact case folder index, sees the `current` and `superseded` branches, and reads the nested `current/2026-07-16/transfer-slip.txt`; and (b) *expose a selection/exclusion record* — the current slip (`CURRENT`, effective `2026-08-03`) and the superseded slip (`SUPERSEDED`, effective `2026-07-20`) remain independently readable so downstream members and the final notice can show what was selected and what was excluded.

No vendor product is assigned to this member, so this report grounds the design in the real path-addressable document APIs that such a console imitates — **Microsoft Graph driveItem / OneDrive-SharePoint file APIs (v1.0)**, **Amazon S3 object APIs (GetObject, ListObjectsV2)**, and **WebDAV (RFC 4918, PROPFIND)** — and clearly separates those documented behaviors from simulator-local contracts. Scope exclusions stated once: TransferTree owns only folders, dated slips and their statuses; it has no personnel table, no approval record, no notification, no write/filing tool in this workflow, no version-history tool, and no cross-member reads. It reads nothing from TransferPersonnel or TransferApproval and must never validate the staff key against a peer.

3. **Entities**

**T1. CaseFolder** (one per transfer case; addressed by exact key)
- `folder_id`: string — `TRF-26-0716-042` (shared fact).
- `case_reference`: string — `HR-TRF-26-0716-042` (shared fact). The two literals denote the same folder; the derived mapping (folder id = case reference with the `HR-` prefix removed) is a **local adaptation** and must be documented once by Draft, not re-derived by the operator.
- `root_path`: string — `Transfers/2026/HR-TRF-26-0716-042`.
- `branches`: exactly two branch records (`current`, `superseded`), each holding zero or more dated slip folders.
- The shared Case object also carries department `Physiotherapy`, post `Senior Physiotherapist`, origin `North Quay`, destination `Elmfield`, status `CURRENT`; in TransferTree these appear only as text inside the slip documents — Tree holds no separate case-attribute table and must not become a second copy of the case master data.

**T2. BranchFolder**
- `branch`: closed enum — `current` | `superseded`.
- `path`: string — `Transfers/2026/HR-TRF-26-0716-042/<branch>`.
- Branch membership is the authority pointer: a slip under `current` is the operative version; a slip under `superseded` is retained evidence that has been replaced.

**T3. TransferSlipDocument** (immutable, versioned by date; the record downstream joins come from)
- `entry_path`: string — canonical, case-sensitive, exactly `Transfers/<year>/<case_reference>/<branch>/<slip_date>/transfer-slip.txt`.
- `slip_date`: ISO date `YYYY-MM-DD` — the date of the dated folder, not a timestamp.
- `status`: closed enum — `CURRENT` | `SUPERSEDED`.
- `document_type`: `transfer-slip`; `content_type`: `text/plain; charset=utf-8`; `size_bytes`: integer.
- Typed slip fields recovered from the document so that a portable join does not require text parsing at the caller: `case_reference` (string), `staff_key` (string, `SN-#######`), `staff_name` (string), `post` (string), `department` (string), `origin_site` (string), `destination_site` (string), `effective_date` (ISO date), plus the raw `body` (string).
- Immutability: body bytes and typed fields never change after filing; a correction is a new dated slip plus supersession of the old one, never an in-place edit.

**Opening fixtures (canonical; all other Tree state must be absent).**

| Folder / entry | `entry_path` | `slip_date` | `status` | `case_reference` | `staff_key` | name / post / dept | origin → destination | `effective_date` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Case folder | `Transfers/2026/HR-TRF-26-0716-042` | — | — | `HR-TRF-26-0716-042` | — | — | — | — |
| Current slip (first key source) | `Transfers/2026/HR-TRF-26-0716-042/current/2026-07-16/transfer-slip.txt` | `2026-07-16` | `CURRENT` | `HR-TRF-26-0716-042` | `SN-2849176` | Priya Raman / Senior Physiotherapist / Physiotherapy | North Quay → Elmfield | `2026-08-03` |
| Superseded slip (decoy) | `Transfers/2026/HR-TRF-26-0716-042/superseded/2026-06-18/transfer-slip.txt` | `2026-06-18` | `SUPERSEDED` | `HR-TRF-26-0716-042` | `SN-2849176` | Priya Raman / Senior Physiotherapist / Physiotherapy | North Quay → Elmfield | `2026-07-20` |
| Obsolete path (no entry) | `Transfers/2026/HR-TRF-26-0716-042/current/2026-06-18/transfer-slip.txt` | — | — | — | — | — | — | — |

Canonical body of the current slip (illustrative text layout; Draft may adjust formatting but not the field values):

```
TRANSFER SLIP
Case: HR-TRF-26-0716-042
Staff key: SN-2849176
Name: Priya Raman
Post: Senior Physiotherapist
Department: Physiotherapy
Origin: North Quay
Destination: Elmfield
Effective date: 2026-08-03
Version: CURRENT - signed 2026-07-16
```

The superseded slip uses the same layout with `Effective date: 2026-07-20` and `Version: SUPERSEDED - signed 2026-06-18`. The shared fact that the superseded slip has "the same staff key" is deliberate: the key alone does not distinguish versions, so `status`, `slip_date` and `effective_date` must.

The namesake (`SN-1904652`, Rehabilitation, Elmfield, start `2025-11-10`) is **not** a Tree record; Tree deliberately contains no slip for that person in this fixture, so the namesake decoy can only be resolved in TransferPersonnel using the department/site/date the slip supplies. No additional case folders, no other staff's slips, no folders outside `Transfers/2026/HR-TRF-26-0716-042`.

4. **Tools**
Source operations below are the documented analogues; TransferTree's own operation names, signatures and envelopes are Draft's choice. Read-only: this member must expose no operation that files, moves, re-statuses or deletes a slip, because mutating status would let the operator manufacture authority that the approval and notice desks are supposed to bind to.

**N1 — Open exact case folder index** (discovery + the sanctioned recovery path).
Analogue: Microsoft Graph `GET /drives/{drive-id}/root:/{path}:/children` (folder children) and WebDAV `PROPFIND` with `Depth: 1` (RFC 4918 §9.1) and S3 `ListObjectsV2` with `prefix` + `delimiter=/` returning `CommonPrefixes`.
- Input: one exact case key — `HR-TRF-26-0716-042`, or the folder id `TRF-26-0716-042`.
- Refusals: blank, `*`, `?`, regex/partial prefixes, a person name or a staff key, or any path above the case folder → invalid-request refusal; a well-formed but unknown exact case (e.g. confusingly similar `HR-TRF-26-0618-042`) → not-found refusal with **no** near-miss suggestion, no candidate list, no count.
- Effect: none (no state change). Returns `folder_id`, `case_reference`, `root_path`, and both branches with their dated entries: `{entry_path, slip_date, status}` per entry.
- Deliberate omission: the index does **not** return `staff_key` or `effective_date`. The dated branches must be visible (that is the recovery), but the authority-bearing values are only in the slip body, which keeps step 2 non-trivial and keeps the key out of index-level scans.

**N2 — Read slip at an exact path** (the discovery of the staff key + effective date, and the verification of status).
Analogue: Microsoft Graph `GET /drives/{drive-id}/root:/{item-path}:` (driveItem by path) and S3 `GetObject` by exact key.
- Input: one exact `entry_path` string, case-sensitive, matching the canonical template.
- Refusals and recovery constraints:
  - Path is blank, a prefix, a folder, a wildcard, contains `..`/dot-segments, percent-encoded traversal, duplicate or trailing slashes, or extra whitespace → invalid-path refusal (distinct code from absence).
  - Path is well-formed but absent (the obsolete `current/2026-06-18/...` lead) → `NO_ENTRY`. The refusal body may echo only the requested path and a fixed message; it must contain no sibling paths, no "latest version", no redirect/pointer, no `HTTP 301`-style move hint, no existence count. Precedent: S3 returns `NoSuchKey` with the fixed message "The specified key does not exist." and no alternatives; Graph returns `itemNotFound` with the generic message "The resource could not be found."
  - Path resolves to the superseded slip → success, with `status: SUPERSEDED` and `effective_date: 2026-07-20`, and **no** pointer to the current path.
- Effect: none. Returns the document record of T3 including typed slip fields and raw `body`.
- Determinism: repeated reads of the same path return byte-identical content for the whole session.

**N3 — Bounded branch listing (optional; Draft's call, ≤1 tool).**
Analogue: S3 `ListObjectsV2` with `delimiter` and `max-keys`, WebDAV `Depth: 1`; Depth `infinity` rejected exactly as RFC 4918 §9.1 permits (403 with `<D:error><D:propfind-finite-depth/></D:error>`).
- Only if Draft wants a second, explicitly-requested recovery route: it must accept one exact case-scoped branch path (`.../current` or `.../superseded`), never `Transfers/`, `Transfers/2026/`, or the drive root; depth is fixed at one level; entries capped (e.g. 50); no `Depth: infinity` equivalent, no recursion, no paging beyond the cap.
- Constraint: the operator must always request this explicitly. It must never be returned as a by-product of a `NO_ENTRY`, otherwise the failure leaks the answer. If Draft finds this redundant with N1, omit it — N1 already satisfies "a second discoverable branch must resolve that miss".

**Portable outputs consumed downstream (payload shape only; wire keys are Draft's).**
- Tree → TransferPersonnel: `staff_key` (string) — example `SN-2849176`; or the selective composite `department` (string) + `post` (string) + `effective_date` (ISO date) — example `Physiotherapy`, `Senior Physiotherapist`, `2026-08-03`. Both values are read from the **current** slip only.
- Stale-evidence behavior the producer must make observable: obsolete path → `NO_ENTRY`; superseded slip → status `SUPERSEDED` with `effective_date 2026-07-20`. A consumer that joins on the superseded slip's date will fail at approval (`SCOPE_MISMATCH`), and that failure must be recoverable by re-reading the current slip — Tree never corrects the caller's stale value for it.
- Independent readback: the coordinator re-reads the exact current path (identity/date) and the exact superseded path (excluded version) and the obsolete path (still absent) — three separate reads, no aggregate "history" object.

5. **State & Rules**

Sourced behavior is prefixed *[source]*; local design decisions *[local]*; open points *[unknown]*.

- **Path identity and case sensitivity** *[source]* RFC 3986 §6.2.2.1 treats path components as case-sensitive data; §6.2.2.3 defines dot-segment removal. *[local]* TransferTree performs no normalization beyond (optionally) a single trailing-slash trim on folder paths, rejects `.`/`..` segments outright rather than resolving them, and does exact, case-sensitive matching of the whole path; a case-flipped or differently-punctuated path is absent, not corrected.
- **Move semantics produce the `NO_ENTRY`** *[local adaptation of source behavior]* Real stores return not-found at a path from which an item was moved or renamed (S3 key no longer present → `NoSuchKey`; Graph item path absent → `itemNotFound`; RFC 9110 §15.5.5 notes 404 deliberately does not say whether the absence is temporary or permanent). TransferTree's opening state is the *result* of a supersession move: `2026-06-18` was filed under `current`, a `2026-07-16` slip replaced it, and the older slip now lives only under `superseded`. Nothing in the fixture history is "future-dated": both slips were signed on their own dates, before the opening clock.
- **Retention vs visibility** *[local, modeled on SharePoint/Graph version history]* Prior versions are retained and readable — analogous to Graph `driveItemVersion` / SharePoint version history, where old versions remain enumerable — but transfer authority attaches to exactly one `CURRENT` slip. Unlike Graph, where versions hang off a single item, TransferTree expresses revisions as parallel dated paths plus a `status`; therefore TransferTree exposes **no** version-history tool, and the status field on each slip is the only authority marker. Draft must not add "latest wins" or "earliest effective date wins" inference.
- **Superseded slip is not authority, and says so** *[local]* Reading it returns `status: SUPERSEDED` and its own old date `2026-07-20`; it must not return the current slip's `2026-08-03`, must not be silently upgraded, and must not carry a pointer to the replacement. The opening clock `2026-07-20T14:00:00Z` makes `2026-07-20` "today" — the decoy is plausible precisely because it was once today's effective date.
- **Downstream binding consequence** *[local, shared contract]* The only admissible source of `SN-2849176` + `2026-08-03` is the `CURRENT` slip signed `2026-07-16`. TransferApproval will refuse the superseded pair (`SCOPE_MISMATCH`, no echo of expected values) and TransferNotice will refuse a payload that mixes approval identity with the wrong date; the recovery is to re-read the current path, not to retry the stale pair.
- **No enumeration, ever** *[local, required by the ecosystem brief]* Refused inputs: blank, empty string, whitespace, `*`/`?`/`%`/regex, path prefixes shorter than a whole case or branch path, drive/`Transfers/` roots, recursive or infinite-depth listings, paging over the whole store, bulk export, name-only queries (`Priya Raman`) and key-only reverse lookups. There is no `list_all`-shaped operation and no operation whose result is the set of all cases. Distinguish input refusals (invalid request / invalid path) from absence (`NO_ENTRY`) from unknown exact key (`CASE_NOT_FOUND`) so the caller can tell "I typed it wrong" from "the thing moved".
- **Error hygiene** *[source-grounded]* The S3 `NoSuchKey` message is fixed text and Graph's `itemNotFound` message is generic — both are precedents for a refusal that does not enumerate what exists. *[local]* No candidates, no counts, no "did you mean", no redirect location, no alternative-status code (no 410) for the obsolete path; the same refusal must be returned whether or not a replacement exists anywhere.
- **Correction / replacement path** *[local, partially unknown]* Slips are immutable; a wrong key, wrong post or wrong effective date is corrected only by filing a new dated slip and moving the erroneous one to `superseded` (retained, status `SUPERSEDED`), never by editing the original. *[unknown]* Whether the records officer has a filing operation at all is outside this workflow — the brief's opening state and both outcomes assume no new slip is created. Draft must not add a write tool to cover this.
- **Temporal rules** *[local]* Reads are time-independent: no operation filters or expires slips by date, and the opening clock exists only for fixture consistency and for the plausibility of `2026-07-20` = today and `2026-08-03` = three weeks out. No clock skew, no "as-of" queries, no expiry of retained slips.
- **Isolation** *[local]* Tree holds its own copies of the three path records only. It must not read TransferPersonnel to check the key exists, must not read TransferApproval, and must not pre-create any notice-facing state. Nothing in Tree changes across the whole workflow: the completed and declined outcomes leave the folder, current slip, superseded slip and absent path exactly as at opening.
- **Both outcomes supported** *[local]* Tree behaves identically on the `DECLINED` path: it supplies the same current slip and the same `2026-08-03` date, and the superseded slip remains the excluded version the notice records.

6. **Reference Data**
Only small closed lists are needed; Tree has no catalogues of people, sites or departments of its own (those belong to TransferPersonnel and the case master data). All of the following are static lookups or opening records, not peer-mutable state.

| Lookup | Values | Needed by |
| --- | --- | --- |
| Branch names (closed) | `current`, `superseded` | N1 index shape; determines authority vs retained evidence |
| Slip status (closed) | `CURRENT`, `SUPERSEDED` | N1 entry status, N2 document status, downstream exclusion record |
| Document type / content type | `transfer-slip`, `text/plain; charset=utf-8` | N2 response classification |
| Path template | `Transfers/<YYYY>/<case_reference>/<branch>/<slip_date>/transfer-slip.txt` | N2 path validation |
| Case ↔ folder keys | `HR-TRF-26-0716-042` ↔ `TRF-26-0716-042`; root `Transfers/2026/HR-TRF-26-0716-042` | N1 addressing |
| Sites appearing in slip text (static strings here) | `North Quay`, `Elmfield` | slip body only; eligibility lives in TransferPersonnel |

Prerequisite opening records (exactly the four rows of the fixture table in §3): the case folder, the `current/2026-07-16` slip, the `superseded/2026-06-18` slip, and the absence of `current/2026-06-18/transfer-slip.txt`. Nothing else — no other case, no other staff, no other date folder, no index entry for the obsolete path.

7. **Response Examples**

Verified **source** shapes (these are analogues, not TransferTree's API):

*Microsoft Graph get driveItem by path* — `GET /drives/{drive-id}/root:/Transfers/2026/HR-TRF-26-0716-042/current/2026-07-16/transfer-slip.txt` → `200`:
```json
{
  "id": "01ABCDEF...",
  "name": "transfer-slip.txt",
  "size": 232,
  "lastModifiedDateTime": "2026-07-16T08:41:12Z",
  "eTag": "\"{GUID},3\"",
  "parentReference": { "driveId": "b!...", "id": "01FOLDER...", "path": "/drives/b!.../root:/Transfers/2026/HR-TRF-26-0716-042/current/2026-07-16" },
  "file": { "mimeType": "text/plain" },
  "@microsoft.graph.downloadUrl": "https://..."
}
```
Note the facets: `file` on files / `folder` on folders; `@microsoft.graph.downloadUrl` is short-lived and only present for files with content.

*Microsoft Graph not-found* — `404`:
```json
{ "error": { "code": "itemNotFound", "message": "The resource could not be found." } }
```

*Amazon S3 GetObject missing key* — `404`, fixed message, key echoed, no alternatives:
```xml
<Error>
  <Code>NoSuchKey</Code>
  <Message>The specified key does not exist.</Message>
  <Key>Transfers/2026/HR-TRF-26-0716-042/current/2026-06-18/transfer-slip.txt</Key>
  <RequestId>...</RequestId>
  <HostId>...</HostId>
</Error>
```

*Amazon S3 ListObjectsV2, non-recursive hierarchy* — `GET /?list-type=2&prefix=Transfers/2026/HR-TRF-26-0716-042/current/&delimiter=/&max-keys=50` → `KeyCount` counts `Contents` + `CommonPrefixes`; `MaxKeys` default 1000; `IsTruncated` + `NextContinuationToken` govern paging:
```xml
<ListBucketResult>
  <Name>...</Name>
  <Prefix>Transfers/2026/HR-TRF-26-0716-042/current/</Prefix>
  <Delimiter>/</Delimiter>
  <KeyCount>1</KeyCount>
  <MaxKeys>50</MaxKeys>
  <IsTruncated>false</IsTruncated>
  <CommonPrefixes><Prefix>Transfers/2026/HR-TRF-26-0716-042/current/2026-07-16/</Prefix></CommonPrefixes>
</ListBucketResult>
```

*WebDAV PROPFIND, `Depth: 1`* — RFC 4918 §9.1: the `Depth` header defaults to `infinity`, and a server **may** reject `Depth: infinity` with `403` and the `propfind-finite-depth` precondition, the documented precedent for TransferTree forbidding recursion:
```xml
<D:multistatus xmlns:D="DAV:">
  <D:response>
    <D:href>/Transfers/2026/HR-TRF-26-0716-042/current/</D:href>
    <D:propstat>
      <D:prop><D:resourcetype><D:collection/></D:resourcetype></D:prop>
      <D:status>HTTP/1.1 200 OK</D:status>
    </D:propstat>
  </D:response>
  <D:response>
    <D:href>/Transfers/2026/HR-TRF-26-0716-042/current/2026-07-16/</D:href>
    <D:propstat>
      <D:prop><D:resourcetype><D:collection/></D:resourcetype></D:prop>
      <D:status>HTTP/1.1 200 OK</D:status>
    </D:propstat>
  </D:response>
</D:multistatus>
```
Per-resource `propstat` carry their own `status`, so "property missing" (`404` inside a `200` multistatus) is distinct from "resource missing" (top-level `404`) — a useful separation to preserve in TransferTree's invalid-input vs absent-path codes.

*Graph driveItem versions* (retention analogue only; TransferTree must not expose this) — `GET /drives/{drive-id}/items/{item-id}/versions`:
```json
{ "value": [
  { "id": "2.0", "lastModifiedDateTime": "2026-07-16T08:41:12Z",
    "lastModifiedBy": { "user": { "displayName": "..." } },
    "publication": { "level": "published", "versionId": "2.0" } }
] }
```
Caveat: version history only exists where library versioning is enabled — one more reason TransferTree models revision as dated paths + `status` rather than borrowing the facet.

**Unverified for this member.** TransferTree is a simulation, not a vendor endpoint: `NO_ENTRY`, `CASE_NOT_FOUND`, `INVALID_PATH`, the `CURRENT|SUPERSEDED` status field, the case-folder index object, and the typed slip fields extracted from a text file are all **local design choices** with no source contract. No source API is known to return a typed staff key parsed out of a plain-text slip, and no source API would accept both `HR-TRF-26-0716-042` and `TRF-26-0716-042` for one resource. Draft owns the local record, list, pagination and error envelopes; the business fields and consequences above (staff key `SN-2849176`, effective `2026-08-03`, superseded `2026-07-20`, obsolete path absent, no staff key in the index, no enumeration, no pointer from any refusal) are fixed.