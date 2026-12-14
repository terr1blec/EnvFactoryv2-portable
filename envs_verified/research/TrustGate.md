## 1. Direction

**TrustGate** — a brand-security containment and enforcement-clearance console for one signed-in Harborlight brand security officer, filling the `security` domain gap in CreatorShield: it is the only member that can verify reviewer/counsel authority, quarantine impersonator accounts, flag phishing domains, and issue the time-bounded clearance that AssetBox and RightsVault cite.

## 2. Overview

The operator is the Harborlight brand security officer at 09:00 EDT on 2026-07-20 (`2026-07-20T13:00:00Z`), opening campaign `CMP-2026-Q3-LUMEN` while two lookalike accounts (`IMP-ACC-901` @`lumen_audio_drop`, `IMP-ACC-902` @`harborlight_giveaway`) push watermarked cuts of `ASSET-VID-0304` to phishing domain `lumen-claim-drop.example`. Two connected workflows define the console: (a) **authority** — verify `REV-SEC-112` and `CNSL-IP-07` against an internal clearance roster and confirm that `@harborlight_hq` / `@lumen_audio` are the only handles carrying brand publishing and enforcement-referral rights; (b) **containment + clearance** — record quarantine for the two accounts, flag the domain, then grant a scope-limited, expiring enforcement clearance whose reference AssetBox (evidence bundle) and RightsVault (takedown filing) cite, with reinstate/release and revoke/narrow paths when a sweep was mistaken. TrustGate never publishes social copy, never touches evidence files, and never files a legal notice.

**Source basis and limits (read this before modeling the wire).** TrustGate is a simulator-local console: no vendor publishes an API that lets a brand quarantine a third-party account or block a domain. On real platforms the brand *reports* and the platform *decides* — Meta's IP/brand-rights reporting surfaces, X's impersonation report form (which normally must be filed by the account holder or an authorized representative), and YouTube's copyright webform/Content ID API (Content ID is partner-gated) are all report-and-review, not brand-controlled enforcement. Reported law and standards are therefore used for the **rules**, not for a response envelope: 17 U.S.C. § 512(c)(3)(A) (notice elements, including the signer authorized to act for the owner), § 512(f) (liability for knowing misrepresentation — the reason a takedown clearance demands verified authority), § 512(g) (counter-notification, the reason clearances must be narrowable/revocable); NIST SP 800-53 Rev. 5 (AC-2, AC-5 separation of duties, AC-6 least privilege), NIST SP 800-162 (attribute-based authorization with time/environment attributes), NIST SP 800-61 (containment/eradication/recovery); Google Safe Browsing Update API v4 for threat-type vocabulary; RFC 3986 § 6.2.2, RFC 5890 and UTS #39 for URL/host and confusable-label normalization; RFC 9083 for domain-object shape; FIPS 180-4 for the SHA-256 prefix; ISO 8601-1:2019 and the IANA `America/New_York` zone for instants. Local tool names, record IDs, status catalogs, pagination and error bodies are explicitly Draft's to define (§7). Scope exclusion: TrustGate does not decide infringement, does not compute royalties, does not stage bundles, and does not assert a platform removal it cannot observe.

## 3. Entities

Shared references (`CMP-2026-Q3-LUMEN`, `ASSET-VID-0304` + prefix `9f86d081884c`, `IMP-ACC-901`/`IMP-ACC-902`, `lumen-claim-drop.example`, `REV-SEC-112`, `CNSL-IP-07`, `@harborlight_hq`, `@lumen_audio`) are **cited opaque strings** owned by other members or the shared brief; TrustGate stores them as text fields and never re-mints or rewrites them.

**1. ImpersonatorAccount** — a lookalike social account observed operating against a verified brand identity; the unit of quarantine and reinstatement.
- `account_ref` (shared, e.g. `IMP-ACC-901`), `handle_display` (`@lumen_audio_drop`), `handle_normalized` (local rule: lowercase, strip leading `@`, IDNA/UTS #39-confusable-folded form for lookalike comparison — platform handle normalization is platform-specific, so this is a simulator rule).
- `platform` — local catalog (§6); the brief fixes no platform for the handles or the brand handles, so assignment is Draft's choice.
- `impersonated_handle` — must be a handle present in **BrandPermission** (verified roster); a quarantine naming an unknown handle is refused.
- `campaign_ref`, `asset_refs` (`[{asset_id: "ASSET-VID-0304", sha256_prefix: "9f86d081884c"}]`; prefix is 12 lowercase hex chars per FIPS 180-4 truncation).
- `status` — closed lifecycle `observed → quarantined → reinstated`; `observed` covers accounts known at opening but not yet contained.
- `first_observed_at` (incident 08:30 EDT = `2026-07-20T12:30:00Z`), `quarantined_at`, `quarantined_by_authority_ref`, `reinstated_at`, `reinstatement_reason_code`, `reinstate_rationale`.
- `evidence_refs` → EvidenceCitation ids (≥1 required for a state change); `platform_report_reference` — optional opaque string for a report filed with the platform; it records a *referral*, never a platform removal.

**2. MaliciousDomain** — a domain flagged for routing campaign traffic to a counterfeit/phishing destination.
- `domain_canonical` — required normalization before storage/matching: lowercase, IDNA **A-label** (punycode) form, scheme/path/query/userinfo/port stripped, trailing dot removed (RFC 3986 § 6.2.2 host normalization; RFC 5890 A-label). Duplicate detection is on the canonical form only.
- `category` — closed catalog (§6), mapped to Safe Browsing `threatTypes` vocabulary where it fits.
- `status` — `observed → flagged → released`; `released` is the correction terminal for a mistaken flag, history preserved.
- `campaign_ref`, `associated_account_refs[]` (e.g. both impersonator accounts), `first_seen_at`, `flagged_at`, `released_at`, `release_reason_code`, `evidence_refs`.
- `registrar_or_host_note` — optional free text. **Important:** `lumen-claim-drop.example` sits in the RFC 2606/6761 reserved `.example` TLD, so no real registration, registrar, or RDAP (RFC 9083) record can exist for it; registrar/abuse-contact enrichment must be omitted for it rather than invented.

**3. ClearanceVerification** — immutable event recording that a named reviewer or counsel was checked against the internal clearance roster for a stated purpose. This is an *authorization-roster check on a subject record*, not caller authentication; the signed-in officer is implicit.
- `verification_ref` (local), `subject_ref` (`REV-SEC-112`, `CNSL-IP-07`), `subject_role` (`brand_security_reviewer` | `ip_counsel`), `requested_actions[]` (subset of the grantable-purpose catalog), `result` (`verified` | `no_match` | `expired` | `out_of_scope` | `role_mismatch`), `entitlements[]`, `roster_valid_until` (e.g. 2026-12-31, reference data), `verified_at`, `verification_valid_until` (short window; proposal in §5), `campaign_ref`, `notes`.
- Failed results are recorded too — a `no_match` verification is not citable as authority.

**4. BrandPermission** — reference record of a verified brand-owned handle and what it may authorize.
- `handle` (`@harborlight_hq`, `@lumen_audio`), `handle_normalized`, `platform`, `platform_verification_reference`, `permitted_actions[]` (`publish_as_brand`, `authorize_enforcement`), `campaign_scope[]`, `status` (`active` | `suspended`).
- Only records here count as brand identity. `@lumen_audio_drop` and `@harborlight_giveaway` must return *not authorized* from `check_brand_permission` — the identity-confusion guard for the whole specialist domain.

**5. EnforcementClearance** — the time-bounded authorization that AssetBox and RightsVault cite by reference; the console's central decision record.
- `clearance_ref` (local, citable string), `campaign_ref`.
- `purposes[]` — closed catalog `evidence_bundling` | `takedown_filing` | `crisis_publishing` (a clearance may carry several).
- `subject_scope` — `account_refs[]`, `domains[]` (canonical), `asset_refs[]`, `handles[]` (must be BrandPermission handles).
- `authority_refs[]` — ClearanceVerification refs backing the grant; `takedown_filing` requires at least one current `ip_counsel`-role verification, `crisis_publishing` requires `publish_as_brand` on every cited handle (17 U.S.C. § 512(c)(3)(A)(vi) authorization-to-act rationale; § 512(f) misrepresentation risk).
- `evidence_refs[]` → EvidenceCitation ids (≥1 required).
- `granted_at`, `expires_at` (both ISO 8601 instants, `expires_at > granted_at`), `status` (`active` | `revoked` | `expired`), `version` (starts at 1; narrowing creates a new version and retains the prior one), `extension_history[]` (`{extended_at, previous_expires_at, new_expires_at, reason, authority_ref}`), `narrowing_history[]`, `revoked_at`, `revoke_reason_code`, `superseded_by_ref`, `conditions` (free text the downstream operator must respect).

**6. EvidenceCitation** — a pointer to something another member (or the officer) produced; TrustGate cites evidence, it does not hold or validate it.
- `citation_id`, `source_system` (`assetbox` | `pulsestudio` | `reachcalc` | `trustgate_manual`), `reference` (bundle ref/checksum, workspace path under `/campaigns/2026-07-20/CMP-2026-Q3-LUMEN/`, capture id, mention id, statement id), `sha256_prefix` (optional, ≥12 hex chars), `captured_at` (optional), `asset_refs[]`, `campaign_ref`, `cited_at`, `note`.
- Immutable once created; a wrong citation is superseded by a new citation and referenced, never edited in place.

## 4. Tools

No vendor endpoint is reproduced; each entry states the workflow capability, its consequential inputs, preconditions/refusals and effects. Field definitions live in §3, catalogs in §6, rules in §5. Arguments are semantic, not signatures.

**Discovery / reads**
1. **`search_security_registry`** — keyword (BM25-style) search across impersonator accounts, domains, clearances and verifications. Inputs: free-text query (handle, domain, hash prefix, campaign, account ref), optional `kind` filter, optional `status` filter, campaign filter, page/cursor. Effect: ranked matches with the shared references needed to align with the other members. Refusal: empty query. Purpose: lets a later operator prove the same case by `IMP-ACC-901`, `lumen-claim-drop.example`, `9f86d081884c` or `CMP-2026-Q3-LUMEN` without a shared database.
2. **`get_containment_status`** — the single read downstream members rely on: by `campaign_ref`, returns accounts, domains, active/expired/revoked clearances, and pending verification state. Effect: read-only; no state change. Refusal: unknown campaign with no records.
3. **`get_enforcement_clearance`** — one clearance with full scope, purpose set, authority/evidence references, extension and narrowing history, current status computed at `current_time`, and `version`. Used by AssetBox/RightsVault immediately before citing, to confirm the clearance still covers the subject and purpose.

**Authority**
4. **`verify_reviewer_clearance`** — check a named subject (`REV-SEC-112`, `CNSL-IP-07`) against the roster for requested actions and campaign. Inputs: `subject_ref`, `requested_actions[]`, `campaign_ref`. Effect: creates an immutable ClearanceVerification with result, entitlements and `verification_valid_until`. Refusals/results: unknown subject → `no_match`; roster entry lapsed → `expired`; role not entitled to the action (e.g. `ip_counsel` asked to authorize quarantine) → `role_mismatch`; action outside the subject's scope → `out_of_scope`. A `verified` result is the only thing a grant may cite.
5. **`check_brand_permission`** — confirm that a handle is a verified brand handle and may exercise `publish_as_brand` / `authorize_enforcement` for the campaign. Effect: read-only result with basis (`platform_verification_reference`) and the permitted actions. Refusals: lookalike or unknown handles (`@lumen_audio_drop`, `@harborlight_giveaway`) return not-authorized with `reason: handle_not_in_verified_roster`; suspended handles return not-authorized even if verified.

**Containment**
6. **`quarantine_impersonator_account`** — move an observed account to `quarantined` (or create it directly as quarantined if Draft does not seed `observed` rows). Inputs: `account_ref`, handle, `platform`, `impersonated_handle`, `campaign_ref`, `asset_refs[]`, `evidence_refs[]`, optional `platform_report_reference`, note. Preconditions: `impersonated_handle` exists in BrandPermission and is `active`; ≥1 evidence citation; the account is not already quarantined. Effects: status change, `quarantined_at = current_time`, authority/verification reference recorded. Refusals: already quarantined (return current state, not a duplicate record), unknown impersonated handle, no evidence, handle identical to a verified brand handle (that is *not* impersonation — the tool must not let the officer quarantine the brand's own account by mistake).
7. **`flag_malicious_domain`** — canonicalize and flag a domain. Inputs: raw domain string, `category`, `campaign_ref`, `associated_account_refs[]`, `evidence_refs[]`, note. Preconditions: input canonicalizes to a syntactically valid host (after stripping scheme/path/port/trailing dot; IDN converted to A-label), category in the closed catalog, ≥1 evidence citation. Effects: `observed → flagged`, `flagged_at = current_time`; canonical duplicate returns the existing record. Refusals: malformed host, unknown category, domain already `flagged`, missing evidence. No registrar/WHOIS/RDAP lookup is performed (see §3 on `.example`).
8. **`reinstate_flagged_account`** — release an account containment. Inputs: `account_ref`, `reason_code` (`mistaken_sweep` | `authorized_partner` | `insufficient_evidence` | `incident_closed` | `other`), rationale (required, non-empty), `evidence_refs[]` (required for `mistaken_sweep` / `authorized_partner`), optional authority ref. Effect: `quarantined → reinstated`, timestamps and reason preserved; prior quarantine remains readable. Refusal: account not currently quarantined. Post-effect advisory in the response: clearances whose `subject_scope` still names the reinstated account must be narrowed or revoked by the operator — the tool does **not** silently edit any clearance.
9. **`release_domain_flag`** — symmetric correction for domains (a wrongly flagged authorized partner destination). Inputs: canonical domain, `reason_code`, rationale, `evidence_refs[]`. Effect: `flagged → released`, history preserved. Refusal: domain not currently flagged. Same advisory about narrowing clearances that name the released domain.

**Clearance lifecycle**
10. **`grant_enforcement_clearance`** — issue a time-bounded clearance. Inputs: `campaign_ref`, `purposes[]`, `subject_scope` (accounts/domains/assets/handles), `authority_refs[]`, `evidence_refs[]`, `expires_at` (or a duration), optional `conditions`. Preconditions and refusals: every `authority_ref` must be `verified` and still within its `verification_valid_until` at grant time; `takedown_filing` without a current `ip_counsel` verification → refused (`missing_counsel_authority`); `crisis_publishing` on a handle lacking `publish_as_brand` → refused; scope naming an account that is not `quarantined` or a domain that is not `flagged` → refused (clearance cannot authorize action on a subject the console has not contained); `expires_at <= granted_at` or beyond policy maximum → refused; identical active clearance already covering the same scope/purposes → refused with the existing `clearance_ref` (no duplicate authorizations). Effect: new EnforcementClearance v1, `status: active`; the `clearance_ref` is the citation AssetBox and RightsVault will embed.
11. **`extend_enforcement_clearance`** — move `expires_at` later. Inputs: `clearance_ref`, `new_expires_at`, reason, optional fresh `authority_ref` (required when the backing verification has lapsed). Effect: `expires_at` updated, `extension_history` entry appended; scope and purposes unchanged, `version` unchanged. Refusals: clearance `revoked` (must grant anew), clearance already `expired` (grant a new clearance citing the old ref), `new_expires_at` not later than current, extension beyond the policy horizon.
12. **`narrow_enforcement_clearance`** — reduce scope (the mistaken-sweep path). Inputs: `clearance_ref`, `remove_account_refs[]`, `remove_domains[]`, `remove_purposes[]`, reason. Effect: new `version` with reduced scope, prior version retained and readable as superseded, `narrowing_history` entry. Refusal: removing everything / unknown members; `revoked`/`expired` clearance. Extension may only change expiry, never re-widen a narrowed scope.
13. **`revoke_enforcement_clearance`** — terminate authorization immediately. Inputs: `clearance_ref`, `reason_code` (`mistaken_sweep` | `scope_narrowed` | `incident_closed` | `subject_released` | `authority_lapsed` | `other`), rationale, optional `superseded_by_ref`. Effect: `status: revoked`, `revoked_at = current_time`; the reference stays resolvable for audit but must not authorize new bundling or filings. Refusal: already revoked.

**Evidence + audit**
14. **`cite_case_evidence`** — register an EvidenceCitation from another member or a manual observation. Inputs: `campaign_ref`, `source_system`, `reference`, optional `sha256_prefix`, `captured_at`, `asset_refs[]`, note. Preconditions: known `source_system`; non-empty `reference`; `sha256_prefix` at least 12 hex characters if supplied; `captured_at` not in the future relative to `current_time`. Effect: `citation_id` usable by quarantine/flag/grant calls. It does not verify the referenced bytes and must not claim to.
15. **`list_enforcement_actions`** — chronological audit trail filtered by campaign, subject ref, action kind and time window, with pagination. Effect: read-only; the evidence that a consequential state (quarantine, flag, clearance, reinstate, revoke) happened at a specific instant by the signed-in officer with specific authority and evidence references.

Deliberately excluded: any publish/schedule/post tool (PulseStudio), any legal-filing or scope-decision tool (RightsVault), any file or bundle tool (AssetBox), any royalty/match tool (ReachCalc), and any general CRUD matrix over the six records.

## 5. State & Rules

**Guideline A — Authority precedes every consequential action.**
- A1. No quarantine, flag, release, reinstate, or clearance grant may cite a verification whose `result` is not `verified`, whose `subject_role` does not match the action, or that is stale at use time. Verifications are immutable events; a refresh is a new verification (§3.3).
- A2. `check_brand_permission` is the sole proof of brand identity. Lookalike handles are, by definition, outside the verified roster, so a quarantine request that names a non-roster handle as the *impersonated* party is refused, and a request to contain an actual brand handle is refused (identity/confusable comparison uses the normalized form, RFC 5890 / UTS #39).
- A3. `takedown_filing` clearance requires a current `ip_counsel`-role verification in `authority_refs`, because the § 512(c)(3)(A)(vi) statement is made by a person authorized to act for the owner and § 512(f) exposes a knowing misrepresentation; `crisis_publishing` requires `publish_as_brand` on each cited handle. *(Sourced rule shape; the mapping of roles to purposes is a simulator adaptation.)*

**Guideline B — Clearances are time-bounded and are re-checked at use, not at grant.**
- B1. `expires_at` is mandatory and strictly after `granted_at` (ISO 8601 instants in UTC; display may render `America/New_York`, e.g. 09:00 EDT = `2026-07-20T13:00:00Z`).
- B2. Proposed simulator policy, since no source mandates durations: default 24 h; crisis-publishing clearances may default to 8 h to cover the launch day; hard maximum 7 × 24 h from `granted_at`, extensions included; extensions do not alter scope or purposes. *(Local policy — mark as such.)*
- B3. Status is computed, not just stored: `active` while `current_time < expires_at` and not revoked; otherwise `expired` / `revoked`. Actions completed while the clearance was active stay valid; **new** AssetBox staging or RightsVault filings after expiry/revocation must be refused by those members when they re-read the reference. TrustGate never retroactively voids completed work, and never back-dates a grant.
- B4. Extension requires an active clearance and, if the backing verification has lapsed, a fresh verification; an already expired clearance is replaced by a new grant citing the old `clearance_ref` (preserves lineage, avoids silent resurrection). Revoked clearances are terminal for that `clearance_ref`.
- B5. Narrowing creates a new version and keeps the prior version readable as superseded; widening requires a new grant. This is the concrete mechanism the alternate path needs when an authorized regional partner clip was swept into the flagged set.

**Guideline C — Containment and correction preserve history.**
- C1. Transitions are only: `observed → quarantined → reinstated` for accounts and `observed → flagged → released` for domains. Repeating a completed transition returns the current record with a refusal, never a second record or a duplicate clearance.
- C2. Every containment write records `evidence_refs` and the authorizing verification/clearance, timestamps from `current_time`, and is visible in `list_enforcement_actions`. Nothing is deleted.
- C3. Mistaken identity/reference and time-input errors must be correctable: reinstating an account or releasing a domain records a required `reason_code` + rationale, does not edit the original evidence citation (a wrong citation is superseded by a new one), and returns an advisory that clearances still naming the released subject need narrowing or revocation. A known-wrong containment is never forced forward just because a downstream filing already cited it.
- C4. Opening state at `2026-07-20T13:00:00Z`: `IMP-ACC-901` and `IMP-ACC-902` are **not** quarantined, `lumen-claim-drop.example` is **not** flagged, and no clearance exists. Draft may seed the two accounts and the domain as `observed` (consistent with an 08:30 detection being known at 09:00) or let the first quarantine/flag create them; either way, no quarantine, flag, clearance, or revocation timestamp may precede the opening instant.

**Guideline D — Cite across members; never own another member's decision.**
- D1. Cross-member keys (`CMP-2026-Q3-LUMEN`, `ASSET-VID-0304`, `9f86d081884c`, `IMP-ACC-901/902`, `lumen-claim-drop.example`, `REV-SEC-112`, `CNSL-IP-07`, `LIC-2026-044`, `IP-REG-2026-019`) are opaque strings stored verbatim; TrustGate does not derive, reformat, or validate them against a live catalog, except the one normalization it must do itself (domain canonical form, handle normalized form).
- D2. A `clearance_ref` is meaningful to AssetBox and RightsVault only together with its current status/scope; TrustGate must therefore keep the reference resolvable for reads after expiry or revocation rather than deleting it.
- D3. TrustGate never asserts a platform outcome. `platform_report_reference` records a referral; whether the platform removed content is RightsVault's `record_platform_takedown_outcome`. TrustGate also does not compute the verified-impression or net-sales split; it only records that a containment exists, which ReachCalc/AssetBox cite as the fraud category.
- D4. Local audit/routing metadata (record IDs, versions, audit entries) stays inside TrustGate; no field is added to another member's contract.

**Unknowns to leave open (not invent).** Platform names for the two brand handles and the two impersonator accounts; the concrete verification window length; whether a clearance carries `counter_notice_response` as a fourth purpose; and how a real platform report reference is shaped. No source fixes these for a brand-side console.

## 6. Reference Data

Small seeded lookup sets; none is a complete closed eligibility catalog of people or cases.

**Verified brand handles (BrandPermission) — 2 required rows**

| handle | permitted_actions | campaign_scope | status |
|---|---|---|---|
| `@harborlight_hq` | `publish_as_brand`, `authorize_enforcement` | `CMP-2026-Q3-LUMEN` | active |
| `@lumen_audio` | `publish_as_brand`, `authorize_enforcement` | `CMP-2026-Q3-LUMEN` | active |

Needed by `check_brand_permission`, `quarantine_impersonator_account` (impersonated handle must resolve here) and `grant_enforcement_clearance` (cited handles). `platform` is per-row and unfixed by the brief. `@lumen_audio_drop` and `@harborlight_giveaway` are intentionally absent — their absence is the negative case.

**Clearance roster (subject reference data) — 2 required rows**

| subject_ref | subject_role | entitled actions | roster_valid_until |
|---|---|---|---|
| `REV-SEC-112` | `brand_security_reviewer` | quarantine, flag, release, reinstate, grant/extend/narrow/revoke clearance, authorize `evidence_bundling` | 2026-12-31 |
| `CNSL-IP-07` | `ip_counsel` | authorize `takedown_filing`; legal-scope attestation | 2026-12-31 |

Draft may add one non-entitled or lapsed subject purely to exercise `no_match` / `expired` / `role_mismatch` refusals (private local choice, not emittable on any shared wire).

**Closed catalogs needed by specific tools**

| catalog | entries | used by |
|---|---|---|
| Clearance purposes | `evidence_bundling`, `takedown_filing`, `crisis_publishing` | grant, narrow, extend, downstream citation |
| Domain categories (mapped to Safe Browsing `threatTypes`) | `phishing` → `SOCIAL_ENGINEERING`; `malware` → `MALWARE`; `unwanted_software` → `UNWANTED_SOFTWARE`; `counterfeit_store` → *(no Safe Browsing equivalent; local label)* | `flag_malicious_domain` |
| Reason codes (release/reinstate/revoke) | `mistaken_sweep`, `authorized_partner`, `insufficient_evidence`, `incident_closed`, `scope_narrowed`, `authority_lapsed`, `other` | reinstate, release, revoke |
| Evidence source systems | `assetbox`, `pulsestudio`, `reachcalc`, `trustgate_manual` | `cite_case_evidence` |
| Account status | `observed`, `quarantined`, `reinstated` | quarantine, reinstate |
| Domain status | `observed`, `flagged`, `released` | flag, release |
| Clearance status | `active`, `revoked`, `expired` | grant, extend, narrow, revoke |
| Platforms (local labels) | `instagram`, `tiktok`, `x`, `youtube`, `facebook` | account and handle records |

**Shared case references to seed as data (not owned by this member):** campaign `CMP-2026-Q3-LUMEN`; asset `ASSET-VID-0304` with prefix `9f86d081884c`; accounts `IMP-ACC-901` (@`lumen_audio_drop`), `IMP-ACC-902` (@`harborlight_giveaway`); domain `lumen-claim-drop.example`; incident instant `2026-07-20T12:30:00Z` (08:30 EDT); workspace root `/campaigns/2026-07-20/CMP-2026-Q3-LUMEN/` (cited only, never traversed here); `LIC-2026-044` and `IP-REG-2026-019` (cited as the counsel-facing scope references). These arrive as operator-supplied citations; no peer-owned mutable record is mirrored into TrustGate.

## 7. Response Examples

**No TrustGate wire contract is verifiable.** No vendor publishes an API for brand-side account quarantine, domain blocking, or enforcement clearance, so this report cannot supply a genuine response envelope, pagination shape, or error body for these tools. Per the handoff rules, record/list/pagination/error JSON for TrustGate is left to Draft, with established business fields in §3 and consequences in §5.

Two genuine source shapes are recorded only as vocabulary/shape precedents for the adapters above.

**(a) Google Safe Browsing Update API v4 — `threatMatches.find`** (source of the threat-type vocabulary adapted in §6; request carries `client.clientId`/`client.clientVersion` and `threatInfo.threatTypes` / `platformTypes` / `threatEntryTypes` / `threatEntries[].url`; response omits `matches` when nothing is found and bounds caching with `cacheDuration`):

```json
{
  "matches": [
    {
      "threatType": "SOCIAL_ENGINEERING",
      "platformType": "ANY_PLATFORM",
      "threat": { "url": "https://lumen-claim-drop.example/claim" },
      "cacheDuration": "300s",
      "threatEntryType": "URL"
    }
  ]
}
```

Adaptation note: this is a *lookup verdict* shape, not an enforcement action; newer revisions of the API rename or restructure some fields (`threatEntries` → URI-oriented inputs), so no version pinned here should be treated as TrustGate's contract.

**(b) RDAP domain object, RFC 9083** — the only verified shape available if Draft models registrar/abuse metadata on `MaliciousDomain` (fields: `objectClassName`, `ldhName`, `status[]`, `events[].eventAction`/`eventDate`, `entities[].roles` incl. `registrar`/`abuse`):

```json
{
  "objectClassName": "domain",
  "handle": "D1234-EXAMPLE",
  "ldhName": "lumen-claim-drop.example",
  "status": ["client transfer prohibited"],
  "events": [
    { "eventAction": "registration", "eventDate": "2026-07-19T18:04:11Z" },
    { "eventAction": "last changed", "eventDate": "2026-07-19T18:04:11Z" }
  ],
  "entities": [ { "handle": "REG-1", "roles": ["registrar"] } ]
}
```

Adaptation note: TrustGate performs **no** live RDAP/WHOIS lookup, and for `lumen-claim-drop.example` none is possible — `.example` is reserved by RFC 2606/6761, so `handle`, `events` and registrar `entities` must be omitted rather than fabricated. Treat any registrar metadata as optional local data.