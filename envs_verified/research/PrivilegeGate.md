1. **Direction**
`PrivilegeGate` is the single signed-in IP/litigation-privilege counsel console (domain `ip`) for matter `MON-2026-0824`: it catalogues the patented/trade-secret UV‑TiO₂ process family, scans the current draft DEQ exhibit for exposure of `PAT-US-2025-88412` / `TS-CAT-09` / `PRIV-MEMO-14`, verifies counsel clearance, and only then unlocks the `SOP-DEQ-FILING-2026` filing gate and grants (or revokes) time-bounded disclosure clearance. It fills the ecosystem gap between the SCADA/legal members that produce the draft and the docket clerk that files it: nothing can be filed until a *current, version-bound, zero-exposure* audit plus the `SUPP-2026-OR-04` citation authorises it.

2. **Overview**
Operator: one IP and litigation privilege counsel, `CNSL-ENV-19`, in Salem, Oregon (`America/Los_Angeles`, PDT `UTC-7`; opening instant `2026-08-24T15:00:00Z` = `08:00` local). Two connected workflows, both read/authorise-only: (a) **exposure audit → redaction re-audit → gate unlock** against the ValveSamplerBox draft `/monitoring/2026-08-24/BASIN-OR-04/drafts/deq_notice_v1.md`; (b) **clearance lifecycle** — verify the counsel's own authorisation, grant a scoped disclosure clearance to the DEQ filing channel, place a litigation hold on `PRIV-MEMO-14`, and revoke/re-issue when the evidence or a hold changes.

Verified external sources used for shape and doctrine:
- **USPTO PatentsView API v2** (`search.patentsview.org/api/v1/...`, the documented successor to the legacy `api.patentsview.org` endpoints) — the only public, documented patent-search contract I rely on for the search *shape* (`q`/`f`/`o` parameters, `{"error","count","total_hits","patents"}` envelope, `_text_any`/`_and` operators). See *PatentsView API Documentation* (search.patentsview.org/docs) and, for the newer agency surface, *USPTO Open Data Portal (ODP) API* documentation.
- **Defend Trade Secrets Act**, 18 U.S.C. §§ 1833, 1835, 1836, 1839 (definition of trade secret at § 1839(3): information for which the owner "has taken reasonable measures to keep … secret").
- **Fed. R. Civ. P. 26(b)(5)(A)** (privilege log / withholding assertion), **FRE 502(a)–(d)** (subject-matter waiver; court clawback orders), **ABA Model Rule 1.6** and **Oregon RPC 1.6** (confidentiality; disclosure only with informed consent or as authorised).

Scope and exclusions stated once: PrivilegeGate **never** edits the draft (ValveSamplerBox owns the redaction), **never** files or serves anything (DocketDispatch owns filing), **never** computes the concentration or the threshold (HydroPlumeCalc / ClauseDiffBench). It holds no valve, sensor, or docket state. No login/session/token/`acting_as` surface exists; the operator *is* `CNSL-ENV-19`.

**Documented vs. adapted (stated once, applies throughout).** Public patent *catalog* semantics come from PatentsView/ODP. Everything about privileged memos, exposure audits, SOP gates, counsel clearance and litigation holds is **simulator-local adaptation** grounded in the DTSA/FRE/RPC doctrine above — there is no public vendor API for these, and none is invented. `PAT-US-2025-88412` is **not** a valid USPTO patent number (real US numbers are 7 digits, e.g. `11884123`); it is the simulation's internal asset key and must never be validated as, or passed to, a USPTO endpoint.

3. **Entities**

**Proprietary asset** (catalog entry; reference data at open, not a created event).
- `asset_id` (string, PK): `PAT-US-2025-88412`, `TS-CAT-09`, `PRIV-MEMO-14`.
- `protection_basis` (closed enum): `patent` | `trade_secret` | `privileged_communication` | `attorney_work_product`. `PRIV-MEMO-14` is **not** a trade secret — it is privileged material; keeping the bases distinct is what makes a hold and a clearance mean different things.
- `title`, `owner` (`Willamette Basin Water Authority & Environmental Compliance Counsel`), `process_family` (`UV-TiO2_advanced_oxidation`).
- Patent-shaped fields (documented PatentsView/ODP vocabulary, retained where they map): `patent_number` (numeric string), `patent_title`, `patent_date` (`YYYY-MM-DD`), `patent_abstract`, `patent_type` (`utility`|`design`|`plant`|`reissue`), `assignee_organization`, `cpc_subclass`. For `PAT-US-2025-88412` these are **simulator-local placeholders**; no external validity is claimed.
- Trade-secret/privileged fields: `secrecy_measures` (list of strings, e.g. `"labeled Confidential — Attorney Work Product"`), `jurisdiction` (`OR`/`US`), `related_matter` (`MON-2026-0824`), `status` (`active`|`expired`|`released_to_public`).
- **`content_signatures`** (list; consequential): the literal and derived strings whose presence in a document reveals the asset. This is the field that makes the audit work when the identifier itself was stripped. For `PAT-US-2025-88412`/`TS-CAT-09` it includes the ID strings, the catalyst molar ratio token (e.g. `"3.2:1"`, `"3.2 : 1 Ti:O"`), and the formulation phrase; for `PRIV-MEMO-14` it includes `"PRIV-MEMO-14"` and the strategy-note heading. Signature catalogue is closed reference data (≤ ~10 entries per asset).

**Exposure finding** (child of an audit run; never standalone).
- `asset_id`, `document_ref` (the ValveSamplerBox path), `match_kind` (`identifier`|`content_signature`), `matched_text`, `line` (1-based), `char_offset`, `severity` (`blocking`|`advisory`). Both `identifier` and `content_signature` matches are `blocking` — a molar ratio without its ID is still an exposure.

**Exposure audit run** (`audit_trade_secret_exposure` result; the sole admissible evidence for unlock).
- `audit_id`, `document_ref`, **`document_fingerprint`** (content hash/length of the exact draft bytes scanned), `scanned_chars`, `assets_checked` (list of `asset_id`s; must equal the full matter catalogue), `exposure_count` (integer ≥ 0), `findings` (list of Exposure finding), `verdict` (`clean` iff `exposure_count == 0` **and** all catalogue assets were checked; else `exposures_found`), `scan_scope_complete` (bool), `created_at`. Audits are immutable records; a new scan appends a new `audit_id`.

**Counsel clearance** (reference data at open, per-counsel).
- `counsel_id` (`CNSL-ENV-19`), `display_name`, `role` (`IP & Litigation Privilege Counsel`), `admissions` (list, e.g. `["Oregon State Bar"]`), `matter_scope` (`MON-2026-0824`), `authorised_actions` (subset of `{audit, unlock, grant_clearance, revoke_clearance, litigation_hold}`), `valid_from` / `valid_until` (timestamps; PDT), `status` (`active`|`expired`|`suspended`). Local roster; no automated bar/OED lookup is claimed (USPTO OED and Oregon State Bar publish web lookups, not documented machine APIs — treat as unknown).

**Disclosure clearance grant** (`grant_disclosure_clearance` result).
- `clearance_id`, `matter_id`, `granted_to` (`DEQ_FILING_CHANNEL` — the filing channel DocketDispatch uses), `scope` = `{document_refs: [...], asset_ids: [...], allowed_use: "regulatory_filing"}`; `basis_audit_id` (must be the clean audit for the *current* fingerprint), `controlling_citation` (`SUPP-2026-OR-04 §5.1`), `granted_at`, `expires_at` (time-bounded; e.g. +72 h ≈ `2026-08-27T15:00:00Z`), `status` (`active`|`revoked`|`expired`), `revoked_at`, `revocation_reason_code` (closed: `evidence_stale`|`overbroad_scope`|`hold_placed`|`counsel_direction`), `notes`.

**Filing gate** (`SOP-DEQ-FILING-2026`, one instance per matter).
- `gate_id` (`SOP-DEQ-FILING-2026`), `matter_id`, `status` (`locked`|`unlocked`|`invalidated`|`expired`), `unlock_id`, `unlocked_at`, `unlocked_by` (`CNSL-ENV-19`), `evidence` = `{audit_id, document_fingerprint, controlling_citation, counsel_id}`, `valid_until`, `invalidated_at` / `invalidation_reason_code` (closed: `document_changed`|`clearance_revoked`|`clearance_expired`|`hold_placed`|`superseded_matter`), `gate_version` (monotonically incremented on each unlock/invalidation). At open: `locked`, `gate_version = 1`, no `unlock_id`.

**Litigation hold** (`place_litigation_hold` result).
- `hold_id`, `matter_id`, `asset_ids` (e.g. `["PRIV-MEMO-14"]`), `document_refs` (or `null` = all matter documents), `custodians` (list; `CNSL-ENV-19` owns the hold, custodians are records, not callers), `authority` (free text, e.g. `"anticipated 18 U.S.C. § 1836 action; FRE 502(d) preservation"`), `issued_at`, `status` (`active`|`released`), `released_at`, `release_reason`.

4. **Tools** (capabilities and refusals; local names/signatures/envelopes are Draft's call)

- **`search_proprietary_processes`** — search the local catalog by title/abstract/process family/asset ID, modelled on PatentsView v2's `q` + `f` + `o` pattern so the operator gets snippets *without* body text beyond the stored abstract. Effect: returns matching catalog entries with protection basis and **`content_signatures` redacted from the list view** (signature catalogue is disclosed only by `audit`/explicit asset read, so the operator does not gain a redaction cheat-sheet). Refusal: unknown field in query → 400-style validation error, not an empty list. Note: because the catalogue is local, `patent_*` fields are stored fixtures; do **not** proxy to PatentsView.
- **`audit_trade_secret_exposure`** — inputs: `document_ref` (recommended) **or** `text`/`summary` (per the member's scan contract) — scanning supplied text/summary for the `TS-CAT-09` / `PAT-US-2025-88412` formulas and `PRIV-MEMO-14`. Effect: appends an immutable audit run computing `exposure_count`, per-finding line/offset, and `document_fingerprint` of the scanned content; `verdict = clean` only when `scan_scope_complete` and zero findings. Refusals: unreadable/absent `document_ref`; empty text; a scope that would check fewer than all matter assets (`scan_scope_complete=false` → `verdict = exposures_found`, never `clean`).
- **`verify_counsel_clearance`** — inputs: `counsel_id` and the intended `action`. Effect: reports `status`, `valid_until`, and whether `action ∈ authorised_actions` **as of the current instant**. Refusal: unknown counsel; expired/suspended clearance → `eligible: false` with reason; it never mutates the roster.
- **`unlock_regulatory_filing_gate`** — stateful. Inputs: `matter_id`, `audit_id`, `controlling_citation`, `counsel_id`, optional `document_ref` cross-check. Preconditions evaluated in one deterministic order: (1) gate currently `locked`/`invalidated` (never re-unlock an already-`unlocked` gate silently → refuse with `already_unlocked` + current `unlock_id`); (2) `audit_id` exists **and is the newest audit for that `document_ref`** and its `document_fingerprint` equals the fingerprint the audit is bound to (no external read needed: the gate compares audit-to-requested-document binding); (3) audit `verdict == clean` and `exposure_count == 0` and `scan_scope_complete`; (4) `controlling_citation` resolves to a live catalog citation — `SUPP-2026-OR-04 §5.1`, effective `2026-07-01` ≤ current date, and its predecessor `DEC-2024-OR-11 §4.2` is marked superseded; a citation of the superseded decree alone → refuse (this is the trap: `1.60 ug/L` "exempt" under the old `3.00 ug/L` threshold is not a valid basis); (5) `counsel_id` clearance `active` and authorised for `unlock` at the current instant. Effect: writes the unlock record, increments `gate_version`, sets `status = unlocked`, `valid_until`. Refusals: `exposures_found` with the finding list; `stale_audit` (a clean audit whose fingerprint predates the current draft); `missing_citation`; `clearance_invalid`.
- **`grant_disclosure_clearance`** — inputs: `matter_id`, `granted_to`, `scope`, `basis_audit_id`, `expires_in_hours` (bounded, e.g. 1–168). Preconditions: gate `unlocked` against the same `basis_audit_id` and fingerprint; scope `document_refs ⊆` audited-clean documents and `asset_ids ⊆` catalogue; **no `active` litigation hold covers a scope asset** (a hold over `PRIV-MEMO-14` does not block clearance of the *redacted* exhibit, but blocks any clearance that would release `PRIV-MEMO-14` itself). Effect: appends `active` clearance with `expires_at`. Refusals: `gate_locked`, `scope_not_clean`, `held_material`, `overbroad_expiry`.
- **`revoke_disclosure_clearance`** — inputs: `clearance_id`, `revocation_reason_code`, optional `notes`. Effect: `status = revoked`; **cascades deterministically**: any gate unlock whose evidence depended on that clearance becomes `status = invalidated`, `invalidation_reason_code = clearance_revoked`, `gate_version++`. Refusals: unknown clearance; already `revoked`/`expired` (idempotent no-op reported as such, not a second revocation).
- **`place_litigation_hold`** — inputs: `matter_id`, `asset_ids` and/or `document_refs`, `custodians`, `authority`. Effect: appends an `active` hold; if the hold scope covers an existing `active` clearance's assets, that clearance is invalidated with `revocation_reason_code = hold_placed` and the gate cascades. Refusals: duplicate identical active hold on the same scope → return the existing `hold_id` (idempotent) rather than creating a second; empty scope.
- Required read/observation capabilities (Draft to select, keep thin): current gate status + `unlock_id`/`gate_version`; the latest audit for a `document_ref` (findings and verdict); a clearance by ID; active holds for the matter. These make the workflow *observable* to the incident lead without adding mutation surface. A hold **release** path is described in State & Rules but is not central to this member's core workflow.

Peripheral CRUD (asset update, counsel roster admin, generic getters for every table) is out of scope.

5. **State & Rules**

*Opening state (fixed).* `2026-08-24T15:00:00Z`: gate `SOP-DEQ-FILING-2026` = `locked` (`gate_version 1`); **no** audit has ever run (therefore no clean audit exists, for any draft version); **no** clearance granted; **no** hold placed; nothing unlocked or redacted. The proprietary catalogue and the `CNSL-ENV-19` roster entry are *reference data present at open*, not events — the existing asset records and the counsel's `active` clearance are consistent with "nothing has been unlocked/filed". The draft exhibit exists upstream in ValveSamplerBox with the markers unredacted; PrivilegeGate holds only a `document_ref`, never a copy.

*Evidence binding and staleness.* An audit is evidence about **one fingerprint** of one document. Once ValveSamplerBox edits `deq_notice_v1.md`, any prior audit — clean or dirty — is **stale** and cannot unlock the gate (`stale_audit`). This is the mechanism that forces the re-audit to `0` after redaction and prevents an operator from unlocking on the pre-redaction scan. Gate evaluation always uses the newest audit for the `document_ref`.

*Zero-exposure bar.* `exposure_count == 0` is necessary but not sufficient: `scan_scope_complete` must be true (every matter asset's signature set checked). A partial scan reporting `0` is **not** a clean verdict. Identifier *and* content-signature matches both count (removing `TS-CAT-09` but leaving `3.2:1 Ti:O` still fails) — this is the DTSA "reasonable measures" idea (§ 1839(3)) expressed as a deterministic scan rule, and it is a **simulator choice**, not a vendor behaviour.

*Citation rule.* The controlling citation must be the live Supplemental Order section (`SUPP-2026-OR-04 §5.1`, effective `2026-07-01`), whose predecessor (`DEC-2024-OR-11 §4.2`) is `superseded`. Citing the superseded decree alone is refused, regardless of caller assertion — the counsel console cannot validate a filing basis that the legal member has already displaced. PrivilegeGate consumes the citation; it does not interpret or recompute the `1.20 ug/L` threshold.

*Clearance-time rules.* All eligibility is evaluated at the current instant: `valid_from ≤ now < valid_until` for counsel; `now < expires_at` for a clearance grant (an expired grant reads `expired`, and the dependent unlock reads `invalidated`/`clearance_expired`). Clearances are **time-bounded and scope-bounded**; there is no "permanent" grant.

*Waiver discipline (doctrine, not a computed rule).* Disclosure to a regulator can waive privilege/work product as to third parties (FRE 502(a)); 502(d) clawback orders and 18 U.S.C. § 1835 confidentiality orders are the mitigation the `authority` field records. Therefore: (i) scope must be no broader than the audited-clean document, (ii) a hold over privileged material blocks releasing that material even while the redacted exhibit may proceed, (iii) revocation is always available and cascades. Marked as **simulator policy grounded in doctrine**, since no API dictates it.

*Correction and mistake coverage.* (a) Wrong/mistaken `document_ref` → refuse with not-found, no audit record. (b) Audit of the wrong document *version* → allowed but immediately stale for gate purposes. (c) Unlock with a non-newest audit, or an audit belonging to another matter → refuse (`audit_not_current`). (d) Unlock citing the legacy decree, or a bare document number without the section → refuse (`missing_citation`). (e) Grant with `expires_in_hours` out of bounds or scope containing a non-cleared document → refuse. (f) Revoke an already-revoked clearance → idempotent report, no cascade duplication. (g) Duplicate hold → returns the existing hold. (h) A caller assertion ("the draft is already redacted", "the audit was clean") never substitutes for an audit record; the record is the only admissible evidence, and assertions cannot contradict a `exposures_found` verdict. (i) Unlock does not silently upgrade a gate that is already `unlocked` to a new audit — a new version requires explicit invalidation (by new audit + re-unlock after revocation/invalidation, or by a superseding unlock that Draft may expose as an explicit re-unlock flag).

*Terminal paths.* After the all-clear: PrivilegeGate's clean audit and unlock remain historical facts on the pre-restoration document version; when DocketDispatch amends the notice (a new document), the gate must be re-unlocked against a fresh zero-exposure audit of the amended text — the console must never let a prior unlock authorise a changed document. Holds remain `active` until explicitly released; release does not retroactively validate any clearance it invalidated.

*Unknowns.* Whether real agency practice would treat a DEQ submission as a § 1835 judicial filing (it is not — § 1835 governs judicial proceedings) is left to Draft as framing; do not present § 1835 as procedural authority over an administrative filing.

6. **Reference Data**
Needed because the audit's signature catalogue, the citation rule, and the SOP precondition set are closed data, not free text.

| Table | Representative entries (≤10) | Used by |
|---|---|---|
| Proprietary/privileged catalogue | `PAT-US-2025-88412` (`patent`, UV-TiO₂ AOP; signatures: ID, `3.2:1 Ti:O`); `TS-CAT-09` (`trade_secret`, molar-ratio catalyst formulation; signatures: ID, ratio token); `PRIV-MEMO-14` (`attorney_work_product`, counsel strategy note; signatures: ID, note heading) | `search_proprietary_processes`, `audit_trade_secret_exposure`, `place_litigation_hold` |
| Counsel roster | `CNSL-ENV-19` — IP & Litigation Privilege Counsel, `matter_scope MON-2026-0824`, actions `{audit, unlock, grant, revoke, hold}`, `active` | `verify_counsel_clearance`, `unlock_regulatory_filing_gate` |
| Controlling citations | `SUPP-2026-OR-04 §5.1` — `effective 2026-07-01`, `status live`, supersedes `DEC-2024-OR-11 §4.2`; `DEC-2024-OR-11 §4.2` — `status superseded` | `unlock_regulatory_filing_gate` |
| SOP preconditions | `SOP-DEQ-FILING-2026` → `[clean_current_audit, controlling_citation, active_counsel_clearance, no_blocking_hold]` | `unlock_regulatory_filing_gate` |
| Disclosure recipients | `DEQ_FILING_CHANNEL` (the filing channel DocketDispatch consumes); `UTILITY_DIRECTOR_NOTICE` (informational) | `grant_disclosure_clearance` |

Closed vocabularies: `protection_basis`, `severity`, `verdict`, `gate_status`, `clearance_status`, `hold_status`, `revocation_reason_code`, `invalidation_reason_code` as listed in Entities. Mutable peer-owned values (the draft's bytes/fingerprint, the plume assessment number, the computed filing deadline) are **not** seeded here — they arrive only as `document_ref`, audit fingerprints, and citation strings already published by ValveSamplerBox/ClauseDiffBench; seeding an example fingerprint would fake an upstream edit that has not happened.

7. **Response Examples**
Verified source shape (PatentsView API v2, `GET /api/v1/patent/`, documented parameters `q`, `f`, `o`; `per_page` max 1000; `_text_any`/`_and` operators; envelope `error`/`count`/`total_hits`/`<entity-plural>`):

```json
{
  "error": false,
  "count": 1,
  "total_hits": 1,
  "patents": [
    {
      "patent_id": "11884123",
      "patent_title": "Photocatalytic oxidation reactor for trace organic contaminants",
      "patent_date": "2024-01-30",
      "patent_type": "utility",
      "patent_abstract": "…"
    }
  ]
}
```
Documented error behaviour is a non-2xx with `{"error": true, "status": 400, "message": "...", "path": "/api/v1/patent/"}`-style body (exact key set to be confirmed against the docs; treat as unverified).

**Limitation.** I could not reach patensview/ODP documentation live in this run; the envelope above is from the PatentsView v2 documentation as known, and ODP's application-search shape differs. No PrivilegeGate response above that envelope is a vendor fact: audit runs, gate unlocks, clearances, and holds have **no public API** (there is no documented machine interface for privileged-material scanning or filing gates), so their JSON — IDs, pagination, error codes, timestamp rendering in `-07:00` — is Draft's to define. Refer to the shared ecosystem wire contract for anything already fixed there (matter ID, `MON-2026-0824`, `SOP-DEQ-FILING-2026`, `SUPP-2026-OR-04`, `CNSL-ENV-19`, draft path) rather than restating it.

**Source/brief note (non-blocking).** In Oregon, public drinking-water system oversight sits with Oregon Health Authority Drinking Water Services, while DEQ administers water-quality permits; the brief's "DEQ notice" is preserved exactly as given and should be treated as the client's designated filing channel, not as a claim about which agency's programme this is.