## 1. Direction

**SupplyBOM** — the restricted where-used registry at Kestrel Aerostructures. It fills the gap between "we know the lot and the revision" and "we know which assemblies, which process sites and which serials are actually exposed, and which plausible sites are *not*": an exact, supplier-site-keyed where-used query that refuses everything inexact without becoming an existence oracle.

## 2. Overview

Operator: configuration analyst at the restricted where-used desk. The member holds one class of record — a **supplier-site-specific where-used link** keyed by the exact composite `(item_number, revision, supplier_site)` — and two public reads over it: the composite lookup (assemblies, contributing process sites, affected serial block) and the per-assembly configuration read used to inspect serial applicability of routing operations. In the shared workflow the analyst carries `item_number = 2204-4412-03`, `revision = C` (from ECN-2418 at SupplyChanges) and `supplier_site = S-10392` (from NCR-26-0118 / RI-2026-0781), receives `assemblies [HSG-44, FB-2200]`, `affected_sites [S-10392, S-30418]`, `serials 1042-1057`, and hands those site codes to SupplyMail; the same record must still read back identically after SupplyReceipts records the second acknowledgment.

**Source basis and limitation.** No public, versioned vendor REST specification exists for a *restricted, supplier-site-keyed as-built where-used registry*; this was not verifiable and is not claimed. The business semantics are grounded in established configuration-management and quality-system practice — ANSI/EIA-649-C *Configuration Management Standard* (configuration identification, effectivity, and the as-designed / as-built / as-maintained distinction, plus configuration status accounting), SAE AS9100D (8.5.2 identification and traceability, 8.5.6 control of changes, 8.7 nonconforming outputs), SAE AS9102B first-article inspection (a source's approval gates production use), and access-to-technical-data controls in ITAR 22 CFR 120–130 / EAR 15 CFR 730 et seq., which are the real-world reason such a registry is access-restricted and answers on a need-to-know basis. Where-used querying as an exact-key operation returning multi-level assemblies has an industry precedent in enterprise BOM tooling (SAP ERP where-used list, transaction CS15, and multi-level BOM explosion, transaction CS13); that is background for query shape only — no SAP contract, payload or error model is reproduced here, and the member is an adaptation, not a vendor endpoint.

**Scope.** One query surface over one access-restricted table plus one assembly-configuration read. Excluded deliberately: no record creation/edit/delete (BOM records change only through an approved change notice at SupplyChanges, per AS9100D 8.5.6 and EIA-649 change control — the analyst has read authority, not write authority); no inspection results, dimensions, notice/acknowledgment status, or supplier-approval status (those are peer members' records, and mirroring them is forbidden); no list/search/count/export; no hint fields, suggestions, "did you mean", or nearest matches.

## 3. Entities

### 3.1 Where-used record (the restricted record; one per exact composite)
Purpose: the as-built customer-side installation link for one part revision sourced from one supplier site. Ownership: restricted registry only. Source of the key: `item_number` and `revision` from the change desk, `supplier_site` from the alert/inspection. One record per `(item_number, revision, supplier_site)`; only *currently effective* links are addressable — a record whose links have all expired ceases to be addressable and yields the uniform no-record answer (see §5.3).

Consequential fields (names are the established business facts; exact JSON shape left to Draft):

| Field | Type | Fact |
| --- | --- | --- |
| `record_id` | string | Stable key of the returned record; embeds the composite. Local allocation, not a source field. |
| `item_number` | string | Exact, case-sensitive, hyphenated (`2204-4412-03`). Echo of the caller's own input. |
| `revision` | string | Single uppercase letter (`C`). Exact, case-sensitive. |
| `supplier_site` | string | Site code of the manufacturing source whose hardware is installed (`S-10392`). Not a process site, not a name. |
| `assemblies` | array of objects | Ordered lowest-level first. Each: `assembly_number` (string, e.g. `HSG-44`, `FB-2200`), `assembly_type` (`subassembly` \| `parent-assembly`), `level` (int, 1 = immediate, 2 = next higher), `parent_assembly` (string or null), `serials` (string block applying to that assembly). |
| `affected_sites` | array of strings | Contributing *process* sites for this exposure, sorted, verbatim site codes: `["S-10392","S-30418"]`. This is the array SupplyMail keys mailbox queries on. Distinct in meaning from the composite's `supplier_site` (S-10392 appears in both). |
| `process_sites` | array of objects | Each: `site_code`, `process_code` (`casting` \| `machining` \| `heat-treat` \| `plating` \| `assembly`), `serials` (string block). No certificate lots, no inspection references. |
| `serials` | string | Inclusive manufacturer serial block for this composite, rendered `"1042-1057"`, copied verbatim downstream. Never normalised, re-padded or expanded. |
| `serial_count` | int | 16 at opening (inclusive count of the block). |
| `revision_effective_on` | date string | `2026-07-15` — a static value loaded when the link was created under ECN-2418; it is a copied attribute, not a live read of the change desk. |
| `record_version` | int | Monotonic per record; distinguishes a configuration-management reissue. 4 at opening. |
| `last_verified_at` | ISO-8601 UTC timestamp | `2026-07-17T21:15:00Z` (16:15 CDT), before the opening clock. |
| `classification` | string | Restricted-access marking of the record, e.g. `RESTRICTED - Kestrel internal, need-to-know, technical data`. |

Not present in this record, by design: any dimension or measurement (DIM-07 and micrometre values live only in SupplyInspections; BOM carries no units of measure), any certificate lot (`HT-26-0417` is inspection evidence), any notice/acknowledgment reference, any supplier-approval or first-article date, any other item installed in the same assembly (which would make the read a parts list).

### 3.2 Assembly configuration record
Purpose: lets the analyst read *why* a site is or is not in the exposure. Ownership: restricted registry. Addressed only through an assembly key discovered in a where-used record plus the same item/revision composite — a caller cannot browse an assembly by guessing its number.

Fields: `assembly_number`, `assembly_name` (e.g. "housing subassembly"), `assembly_type`, `parent_assembly` (string or null), `serial_block` (string), and `routing`: array of `{operation_sequence: int, process_code, site_code, site_name, serial_ranges: [string]}`. Installations are filtered to the supplied `item_number` + `revision`; the record never enumerates other parts.

### 3.3 Composite key (not a stored record)
A request triple, not an entity: all three parts required, exact, one triple per call. Its three values arrive from three different places upstream, which is the point of the workflow — revision from the change desk kills the stale free-text lead, site from the alert/inspection names the source, item number is the shared spine.

### 3.4 Reference data objects
Site codes, assembly numbers, item revisions and process codes are static lookups (§6), not records; site *names* are local reference values, not a live mirror of a supplier master.

## 4. Tools

Two public operations, both necessary; no CRUD matrix, no aliases.

**4.1 Exact-composite where-used lookup** — `item_number`, `revision`, `supplier_site`, all required, all strings, one triple per request.
- Behaviour: returns the record defined in §3.1 for the exact, currently effective composite. Returns the uniform no-record answer (§5.3) for every well-formed triple with no current record. Returns the uniform refusal (§5.2) for any input that is not three exact scalar values.
- Why it exists: discovers the assembly identifiers needed by 4.2, discovers the affected-site set needed by SupplyMail, and is the independent readback (re-running the identical call must yield an identical record: same `record_id`, `record_version`, `serials`, `affected_sites`).
- Refusals: blank / whitespace-only / missing field; wildcard or pattern characters (`*`, `?`, `%`, `_`); comma- or list-valued fields; arrays or batches; lowercase revision; over-long values. One generic message, no echo of partial input, no statement about whether any similar key exists.
- Explicit absences: no `list_all`, no search, no count, no "exists?" probe, no bulk, no export, no cross-case view, no mirror of any peer table.

**4.2 Assembly configuration read** — `assembly_number` (must be an assembly returned by a current record for the supplied composite), `item_number`, `revision`.
- Behaviour: returns §3.2 for that assembly, including every routing operation with its site and serial applicability, so that disjoint serial blocks are visible. Authorization: refused generically unless the composite has a current where-used record whose `assemblies` contains the supplied assembly number; the refusal is identical whether the assembly number exists elsewhere in the plant or not.
- Why it exists: it is the only way to inspect the plating exclusion (S-45011 applies to serials 900-941 on HSG-44, disjoint from 1042-1057) and the next-higher assembly link, without exposing a parts list.

**4.3 Outbound use of the result (no tool).** The operator lifts `affected_sites` verbatim as SupplyMail mailbox keys with a bounded date window, and carries `serials` verbatim to SupplyReceipts. The supplied ecosystem handoff example (`{"item_number","revision","supplier_site","affected_sites","assemblies","serials"}`) is the reference contract; the record must contain at least those facts and must not add hint or suggestion fields.

**Description hygiene (constraint on Draft/Code):** neither tool description nor any opening fixture may name the real answer keys (`2204-4412-03`, `C`, `S-10392`, `HSG-44`, `FB-2200`, `S-30418`, `1042-1057`). Descriptions state the *shape* of an exact composite and the refusal policy only.

## 5. State & Rules

**5.1 Access and exactness rules (adaptation, grounded in restricted-technical-data practice).**
1. One composite per call; three non-empty exact scalars. No partial, wildcard, pattern, list, batch, blank or filter-less request.
2. Matching is exact and case-sensitive on all three parts. Normalisation is limited to trimming leading/trailing whitespace; anything else is a refusal, not a silent repair.
3. The registry contains **only currently effective as-built installation links**. Approval to supply is not a where-used link: an approved source for a revision with no recorded installation returns the uniform no-record answer (this is the Calder/S-20771 situation and is not a contradiction with the change desk's approved-source list).
4. Refusals and no-records are non-oracular: identical bodies across unknown item numbers, unknown revisions, stale/superseded revisions, unknown sites, namesake sites, approved-but-unlinked sites, and sites that are process sites rather than sources. No nearest match, no historical link, no alternate revision, no alternate site, no counts, no timing differences that distinguish the cases.
5. No operation enumerates, searches, exports or mirrors.

**5.2 Refusal (malformed request).** Single generic error, no echo of the offending value, no indication of similarly named keys; states the requirement in the abstract ("one exact item number, revision and supplier site per request") and nothing about the data.

**5.3 No current record (well-formed request).** Single generic body stating that no current where-used record exists for the supplied composite. May echo the caller's own three values; must not contain suggestions, supersession pointers, historical assemblies, or any statement that a *different* composite exists.

**5.4 Opening state and time.** All record timestamps are ≤ shared `initial_time` 2026-07-20T14:00:00Z (`last_verified_at` = 2026-07-17T21:15:00Z). Exactly one current where-used record is addressable: `(2204-4412-03, C, S-10392)` → assemblies HSG-44 (level 1, subassembly, parent FB-2200) and FB-2200 (level 2, parent-assembly, parent null); `affected_sites ["S-10392","S-30418"]`; `process_sites` S-10392 casting/machining and S-30418 heat-treat, both serials 1042-1057; `serials "1042-1057"`; `revision_effective_on 2026-07-15`; `record_version 4`. The HSG-44 assembly record carries a plating operation at S-45011 with serial applicability `900-941`, a casting/machining operation at S-10392 and a heat-treat operation at S-30418 both applicable to `1042-1057`, and parent FB-2200.

**5.5 Fixed exclusions and how each is inspectable from this member alone or with the upstream key.**
- *Namesake* S-11902 Meridian Castings Ltd.: `(2204-4412-03, C, S-11902)` → uniform no-record. The disambiguating business attribute (separate legal entity, no approval for this pin) comes from the alert/change desk, not from this member, because this member holds no approval data.
- *Obsolete substitute* 2204-4412-01 Rev B: this is a different item number, not merely a different revision, so it can never be a near key; the lookup yields the uniform no-record. Confirmation that its links are not current is stated by the change desk's supersession record (obsolete 2025-11-02, no current where-used); this member does not keep retired links and must not surface them, because doing so would both mirror the change desk and give a stale lead a misleading body to carry forward.
- *Near-match other source* `(2204-4412-03, C, S-20771)` → uniform no-record (rule 5.1.3). Disambiguation is by dates plus an independent attribute held upstream: Calder's first-article approval is 2026-06-30 while lot CP-25-0314 predates it (SAE AS9102B FAI gates production use), the inspection was conforming, and the notice belongs to CASE-26-0071. This member adds no explanation, by design.
- *Unaffected process site* S-45011 Northline Plating: never a `supplier_site`, so any composite naming it returns the uniform no-record; positively excluded by serial disjointness in the HSG-44 assembly record (900-941 vs 1042-1057).
- Stale revision "B" on the current item number also yields the uniform no-record, per the shared handoff contract.

**5.6 Correction, replacement and staleness.** The registry has no write tool; a wrong or stale link is corrected only by configuration management reissuing it under an approved change notice (AS9100D 8.5.6, EIA-649 status accounting). `record_version` and `last_verified_at` are how a reissue is detected: an unchanged version across two reads means the record has not changed, and a bumped version means the analyst must re-derive the affected sites and serials before continuing. Acknowledgment recording at SupplyReceipts must never change this record; a post-workflow readback returning identical facts is the expected "unaffected state" evidence. Unknown/uncertain: no source establishes a maximum age for `last_verified_at`; the member imposes none and neither should Draft invent one.

**5.7 Failure and recovery.**
- *Failure A (stale lead):* the operator uses the alert's free-text "2204-4412-01 Rev B" → uniform no-record with no hint. Recovery: take `change_ref` ECN-2418 to SupplyChanges, obtain `item_number 2204-4412-03` + `revision C` + `effective_on 2026-07-15`, keep `supplier_site` from the alert, re-query. The error body never names revision C.
- *Failure B (lazy key):* partial or wildcard attempt (`2204-4412-*`, empty revision) → generic refusal. Recovery: read the three exact values off the upstream records.
- *Failure C (typo/guessed site):* uniform no-record, indistinguishable from a genuinely unlinked site. Recovery: re-read the site code from the inspection record rather than guessing; this trade-off is accepted deliberately because distinguishing the two would be the existence oracle the member must not be.
- *Failure D (wrong assumption about approved source):* querying the approved second source returns no-record; recovery is upstream (first-article date and inspection record), not a hint from this member.

## 6. Reference Data

Small, static, local lookups (site and assembly names are copied reference values, not a peer mirror). All values are the shared fixtures.

**Sites (6)** — needed by the composite and by name display in records and routing.

| Site code | Name | Relevant role |
| --- | --- | --- |
| S-10392 | Meridian Castings LLC, Wichita KS | Casting and machining source; supplier_site of the opening record |
| S-30418 | Apex Heat Treat, Tulsa OK | Heat-treat process site contributing to the opening record |
| S-20771 | Calder Precision, Newton KS | Approved second source for the same pin revision; no installation link |
| S-11902 | Meridian Castings Ltd., Springfield MO | Namesake, separate legal entity, not approved for this pin |
| S-45011 | Northline Plating, Wichita KS | Plating on the HSG-44 routing, serial block 900-941 only |

**Assemblies (2)** — needed by the lookup and by the assembly read.

| Assembly | Type | Parent | Note |
| --- | --- | --- | --- |
| HSG-44 | subassembly | FB-2200 | Routing includes plating for serials 900-941 only |
| FB-2200 | parent-assembly | null | Top of the exposed chain |

**Item revisions (2)** — needed to interpret lookups and no-records.

| Item | Revision | Status |
| --- | --- | --- |
| 2204-4412-03 | C | Current, effective 2026-07-15 |
| 2204-4412-01 | B | Obsolete 2025-11-02 (different item number; never a near key) |

**Process codes (closed local vocabulary, 5):** `casting`, `machining`, `heat-treat`, `plating`, `assembly`.

**Serial block syntax:** string `NNNN-NNNN`, inclusive, no leading zeros, no expansion; compared as a block and passed verbatim. Units: none in this member — it carries no dimensions and performs no mm/µm conversion (that conversion belongs to the alert/inspection desks).

## 7. Response Examples

Verified public source shapes: **none**. No vendor specification for a restricted, supplier-site-keyed where-used registry was locatable, so no source JSON is presented and nothing here should be read as a vendor's response envelope, error taxonomy or pagination model. The established *business* facts (composite key, affected site set, assembly list, inclusive serial block, uniform non-oracular refusals) are fixed in §3, §5 and the supplied ecosystem handoff example; the concrete envelope, field ordering, status strings and error codes are Draft's local choices, and Draft should keep them free of suggestion, count, timing or existence-oracle fields. The two required observable outcomes for Draft's fixtures are: (a) the exact composite read back twice returns an identical record, and (b) every excluded key in §5.5 returns the same single no-record body, byte-identical to a lookup of a wholly invented key.