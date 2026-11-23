**Verification note (read first).** The direction and the ecosystem are fully supplied, so no gap discovery was performed. Primary-source retrieval was attempted for Georgia licensure/sealing rules, Athens-Clarke County permitting and PV structural practice, but the search/extract tools returned a hard daily-quota error on every call (three searches, two extracts, zero content returned). The report below therefore separates (a) the **fixed shared contract**, which is authoritative here, (b) **general professional/standards practice** that is well established but was *not* re-verified online this session, and (c) **simulator choices** left to Draft. No vendor API exists for this member (a structural engineer's internal review desk), so there is no product/version to name and no OpenAPI schema to reproduce; that limitation is itself the finding.

---

## 1. Direction

PiedmontStructural — the licensed structural engineer's review desk for the Athens Solarize 2026 program (`ATH-SOLAR-2026`), holding project `SOL-2026-0042` at `SITE-ATH-118` (Holly Hill Professional Center). It fills the "roof can carry the array" gap in the ecosystem: the structural opinion that the building department and installer must cite before a permit can issue.

## 2. Overview

The operator is a licensed professional engineer at Piedmont Structural Engineering (`PS-GA-0031`) who receives versioned rooftop structural-review requests from the contractor, records a roof-framing assessment against the cited request version, and issues a signed-and-sealed, versioned review letter (`ACCEPTED`, `REINFORCEMENT_REQUIRED`, `REJECTED`, `WITHDRAWN`) to the installer and to the Clarke County Building Department. The record is a professional opinion on documents, not construction authorization, not a permit, and not permission to operate; the firm never inspects installed work or takes custody of anything.

**Scope.** One project's structural review chain: received request versions (immutable), one locally authored review record with its own versions, the assessment evidence behind it, and the two-recipient transmission history. **Exclusions.** No permit decisions, no electrical inspections, no interconnection decisions, no drawings production, no fee/payment handling, no construction-phase observation sign-off, no multi-project portfolio management. **Opening.** Exactly one received request (`SRR-2026-0017` v1, verbatim from the supplied wire) and **no review of any status**; the unsent permit draft lives in AthensSolarWorks, not here.

## 3. Entities

### 3.1 Received structural review request (peer-owned, immutable snapshot)
Imported verbatim; the firm never mutates a received version. Keyed by `request_id` + `request_version`, with `project_id` as the business project.

| Field | Type / constraint | Notes |
|---|---|---|
| `project_id` | string, e.g. `SOL-2026-0042` | business project; present on every wire |
| `request_id` | string, e.g. `SRR-2026-0017` | document identity; stable across versions |
| `request_version` | integer ≥ 1 | per-document version sequence |
| `supersedes_version` | integer \| null | **null only on version 1**; otherwise the immediately prior version |
| `status` | `SUBMITTED` \| `WITHDRAWN` | only two request states in the contract |
| `site_id`, `site_address` | string | `SITE-ATH-118` / `118 Holly Hill Drive, Athens, GA 30605` |
| `building_type` | `COMMERCIAL_LOW_RISE` \| `RESIDENTIAL` \| `MIXED_USE` | |
| `roof_material` | `STANDING_SEAM_METAL` \| `ASPHALT_SHINGLE` \| `TPO_MEMBRANE` \| `OTHER` | |
| `roof_age_years` | integer | |
| `array_area_sqft` | decimal, square feet | array **footprint** (see 5.7), not sum of module areas |
| `module_count` | integer | |
| `module_model` | string | free text, e.g. `REC405AA Pure-R` |
| `dead_load_psf` | decimal, lb/ft² | added dead load the engineer must assess |
| `attachment_method` | `CLAMP_TO_STANDING_SEAM` \| `BALLASTED` \| `PENETRATING` \| `RACKED` | |
| `requested_review_due` | `YYYY-MM-DD` \| null | calendar date in America/New_York |
| `submitted_at` | ISO 8601 UTC timestamp | |
| `notes` | string \| null | |

Note: the structural wire carries **no** `jurisdiction_id`, `utility_id`, `feeder_id` or program key — the contract assigns jurisdiction/utility/feeder keys to the installer, permit office, inspection agency and utility, and `program` to the installer and permit office only. Do not add them to this wire.

### 3.2 Structural review (owned record)
One review document per `review_id`; `review_version` is its own integer sequence.

| Field | Type / constraint |
|---|---|
| `project_id`, `site_id` | strings carried from the reviewed request |
| `review_id` | string, e.g. `STR-2026-0021` |
| `review_version` | integer ≥ 1 |
| `supersedes_version` | integer \| null — null only on version 1; otherwise the prior `review_version` of the same `review_id` |
| `status` | `ACCEPTED` \| `REINFORCEMENT_REQUIRED` \| `REJECTED` \| `WITHDRAWN` |
| `request_id`, `request_version` | the exact request version reviewed — the review's sole authority scope |
| `roof_framing_result` | `ADEQUATE` \| `REINFORCEMENT_REQUIRED` \| `NOT_ASSESSABLE` |
| `max_allowed_dead_load_psf` | decimal \| **null when not assessed or rejected** |
| `required_reinforcement` | string \| null when none |
| `conditions` | string \| null when none |
| `reviewed_at` | ISO 8601 UTC timestamp (the opinion's effective instant) |
| `engineer_license` | string; program-local identifier in the wire (`GA-PE-041827`), not a Georgia board number format |
| `expires_on` | `YYYY-MM-DD` \| null when no date applies |

### 3.3 Roof-framing assessment (local evidence, off-wire)
The engineer's working basis for the opinion: code editions applied, hazard inputs (basic wind speed from the ASCE 7 map for the site, exposure/category), member and connection checks, clamp/rib pull-out capacity, uplift-vs-dead-load net effect, drawing set received, and any site observation. Kept so the review is defensible and so a later `REINFORCEMENT_REQUIRED` or `NOT_ASSESSABLE` outcome is explainable. Not transmitted; Draft sets its shape.

### 3.4 Review draft (unsent, mutable)
Editable/discardable locally. Never visible to any peer. No one must export known-wrong unsent data.

### 3.5 Transmission record (local audit, off-wire)
Per recipient (`AthensSolarWorks`, `ClarkeCountyBuilding`), per `review_id`/`review_version`: sent-at, payload hash, retransmission count. Routing hints and audit metadata stay outside the payload.

### 3.6 Peer records this member reads but does not own
`project_id`/`site_id` identity; the installed design parameters on the request; the permit decision, inspection report and interconnection decision (never received by this member — its letter simply stops at "structural review", and downstream reliance is the building department's and utility's business).

## 4. Tools

Prose capabilities; names, signatures, defaults and envelopes are Draft's. Every export must use the exact payload keys of the supplied contract, unchanged.

- **Import structural review request** — accepts the producer's payload as-is; writes an immutable version. Refuse with a native error and **no write** on: missing/extra-keyed payload, wrong types, non-sequential `supersedes_version`, `supersedes_version` naming a version the firm does not hold, or `project_id`/`site_id` that conflict with the same `request_id`'s earlier versions without a terminal `WITHDRAWN` predecessor. An **exact duplicate** (`request_id` + `request_version` + identical payload) is an error, not a silent upsert. A `WITHDRAWN` request version is accepted and recorded, and terminally closes that version.
- **List / get received requests** — must return every preserved wire value for every version, including withdrawn ones, addressable by `project_id`, `request_id`, `request_version` and `status`. This is the readback that lets the engineer prove which version was reviewed.
- **Record roof-framing assessment** — local evidence entry tied to a held request version; does not itself change any peer-visible state.
- **Save / update / discard review draft** — pre-export only; validation identical to export so a draft cannot be "saved" into an illegal shape and then exported later.
- **Export structural review** — the single producing operation; emits one identical payload to `AthensSolarWorks` and `ClarkeCountyBuilding` (two transmissions, one version). Creates an immutable version and advances the review document. Refusals in 5.3.
- **Prepare review withdrawal** — creates a **terminal `WITHDRAWN`** version of the same `review_id` that names the version it retires and is then exported to both recipients. This is the only correction path for a wrong `reviewed_at`, a wrong subject, or an opinion the firm no longer stands behind; it is not a deletion.
- **List / get structural reviews and transmissions** — readback of all owned versions and per-recipient sends.

No tool may: issue a permit, accept or perform an inspection, grant permission to operate, edit a received request, or "request more information" over the wire (there is no such payload — see 5.6).

## 5. State & Rules

**5.1 Request currentness.** Currentness is the highest `request_version` of the `request_id` that is not terminally `WITHDRAWN`. A withdrawal is terminal for that version; a producer may later send a higher version naming the withdrawn one. `request_version` 1 with `supersedes_version: null` is the only legal first version.

**5.2 Review authority is version-scoped.** A review authorizes only the cited `request_id`/`request_version`. It does **not** authorize construction, does not approve a permit, and does not permit operation. The letter's scope statement must be limited to the reviewed documents; the firm must never emit language that reads as a permit or PTO. A later request version does not retroactively alter an issued review — it becomes the basis for a *new* `review_version` if the engineer re-reviews.

**5.3 Export preconditions and refusals.** Export is refused when: the cited request version is not held locally; the cited request version is `WITHDRAWN`; `review_version` ≠ (max held for `review_id`) + 1, or `supersedes_version` ≠ that prior version; `reviewed_at` is earlier than the cited request's `submitted_at` or later than the firm's current time; a `WITHDRAWN` version fails to name its predecessor; `project_id`/`site_id` differ from the cited request; the assessment/status pairing in 5.4 is violated; or the payload lacks any contract key. Re-sending an already-exported identical version is allowed as a **retransmission** recorded in audit — it is not a new version.

**5.4 Status ↔ assessment consistency (derived from the contract's null meanings; treat as verified business logic, not vendor fact).**
- `ACCEPTED`: `roof_framing_result = ADEQUATE`; `max_allowed_dead_load_psf` **required** and must be ≥ the request's `dead_load_psf`; `required_reinforcement` null.
- `REINFORCEMENT_REQUIRED`: `required_reinforcement` non-null; `max_allowed_dead_load_psf` may carry the assessed *existing* capacity when the deficit is quantified (e.g. existing 2.6 psf vs proposed 3.2 psf ⇒ 0.6 psf deficit), else null when not assessed.
- `REJECTED`: `max_allowed_dead_load_psf` **null** (contract: null when rejected); `roof_framing_result` will normally be `NOT_ASSESSABLE` or `REINFORCEMENT_REQUIRED`.
- `WITHDRAWN`: terminal for that `review_version`; names `supersedes_version`.
- `conditions` may carry advisory limitations on an `ACCEPTED` letter (e.g. "verify clamp capacity at the measured rib spacing"). This is not the building department's `APPROVED_WITH_CONDITIONS`, which this member has no authority to issue.

**5.5 Time.** Every wire timestamp is ISO 8601 UTC; every calendar date (`requested_review_due`, `expires_on`, and any local appointment) is an America/New_York date. The illustrative wire sets `expires_on` exactly one year after `reviewed_at` (`2026-05-11` → `2027-05-11`); adopt that as the firm's default stance duration unless Draft decides otherwise, and keep it a **firm/program policy**, not a statutory rule — Georgia sets no general expiry for a structural review letter. `requested_review_due` in the past at import means a late review, not an invalid one; do not refuse it.

**5.6 Recovery paths.** Insufficient drawings/observations is a legitimate outcome: issue `REJECTED` with `roof_framing_result = NOT_ASSESSABLE` and a findings-style statement in `conditions`/`required_reinforcement`, and let the contractor file a fresh `request_id`. Wrong `reviewed_at` or wrong reviewed subject: terminal `WITHDRAWN` version + new `review_version` naming it (5.3). Wrong unsent draft value: edit or discard locally — never export known-wrong data. A withdrawn review leaves the project with no current structural opinion; there is no "reinstatement", only a new version.

**5.7 Quantity semantics (needed to keep the illustrative wire coherent).** `array_area_sqft` must be read as the array **footprint** including row spacing, walkways and perimeter setbacks, not the sum of module areas. Read as module area, the illustrative wire is internally impossible: `6120 ft² / 156 modules` ≈ 39.2 ft² per 405 W module (a 405 W module is ≈ 21 ft²). Likewise `156 × 0.405 kW = 63.2 kWdc`, not the wire's `84.6 kWdc`; 84.6 kWdc at 405 W needs ≈ 209 modules. These are **illustrative future-wire quantities, not contract facts** — keep every key, type and meaning, and if Draft seeds a concrete design choose a coherent combination (e.g. ≈209 × 405 W ≈ 84.6 kWdc, footprint 6,120 ft² ⇒ ≈1.39× module area, plausible) or keep 156 modules and restate sizes accordingly. The opening record is unaffected: opening state holds only the received request, and the contractor's unsent permit draft is not visible here.

**5.8 Design-consistency checks the engineer should refuse to "accept" through** (general PV/roof practice; simulator-enforceable): attachment method must suit the roof (`CLAMP_TO_STANDING_SEAM` requires `STANDING_SEAM_METAL`; `BALLASTED` is not a standing-seam clamp system; `PENETRATING` implies penetration detailing and flashing responsibility). A `dead_load_psf` outside a plausible range for clamped, non-ballasted PV (roughly 2.3–4 psf module-plus-rack; ballasted systems run far higher) warrants a warning or `NOT_ASSESSABLE` rather than silent acceptance. Wind uplift is the governing check for clamped standing-seam systems, and the basic wind speed must come from the ASCE 7 hazard map for the site — it is **not** a wire field and must not be invented into the payload.

**5.9 Standing practice this member may rely on (not re-verified this session; cite as professional basis only).** Georgia regulates professional engineering under O.C.G.A. Title 43, Chapter 15, with the State Board of Registration for Professional Engineers and Land Surveyors; board rules on sealing/signing of documents (Ga. Comp. R. & Regs. ch. 180-6 as commonly cited) require a licensed engineer's seal, signature and date on final engineering documents, with electronic sealing permitted. Structural evaluation of added rooftop loads follows the adopted building code (IBC ch. 16 — dead loads §1606, wind §1609 in the 2018/2021 editions) and ASCE 7, with `SEAOC PV2-2017` the widely used PV-specific structural guidance; Georgia's statewide code edition and any Athens-Clarke County amendments were **not** confirmed here. Treat the code edition as a local reference attribute of the assessment, never as a wire key.

**5.10 Caller assertions.** No caller may assert an event that contradicts a held predecessor: a review cannot claim to have reviewed a request version the firm never received, and cannot predate that request's `submitted_at`.

## 6. Reference Data

Small, static-plus-one-record set; needed so the one workflow is reachable and so the letter's identity fields are real.

| Table | Entries (representative) | Needed by |
|---|---|---|
| Firm / reviewer | `PS-GA-0031` Piedmont Structural Engineering; engineer license `GA-PE-041827` (program-local format); discipline: structural | every export (identity fields) |
| Site | `SITE-ATH-118` — Holly Hill Professional Center, 118 Holly Hill Drive, Athens, GA 30605; `COMMERCIAL_LOW_RISE`; `STANDING_SEAM_METAL`; `roof_age_years` 8; jurisdiction `GA-CC-ATH` (local filing only) | review scope; attachment compatibility |
| Program | `ATH-SOLAR-2026`, season 2026-05-04 → 2026-09-30, America/New_York | local filing / due-date handling |
| Roof material ↔ attachment compatibility | `STANDING_SEAM_METAL`→`CLAMP_TO_STANDING_SEAM`; `ASPHALT_SHINGLE`→`PENETRATING`/`RACKED`; `TPO_MEMBRANE`→`BALLASTED`/`RACKED` | 5.8 refusals |
| Code/standards basis | IBC ch. 16 (dead, wind); ASCE 7 (hazard map, C&C uplift); SEAOC PV2-2017; AISC 360 / NDS / AISI S100 by member type | assessment evidence |
| Status vocabularies | request `SUBMITTED`/`WITHDRAWN`; review `ACCEPTED`/`REINFORCEMENT_REQUIRED`/`REJECTED`/`WITHDRAWN`; framing `ADEQUATE`/`REINFORCEMENT_REQUIRED`/`NOT_ASSESSABLE` | closed catalogs; do not extend |
| Units | `array_area_sqft` ft² decimal; `dead_load_psf` and `max_allowed_dead_load_psf` lb/ft² decimal; kWdc/kWac decimal; `roof_age_years`, `module_count` integer | all validation |

The received request is **mutable peer-owned data**, not a lookup row: it arrives only through the import tool, in later versions, and must never be seeded as a static catalog from the illustrative wire. Only the firm/site/program/code rows are static.

## 7. Response Examples

**No verified source API responses exist for this member** — a structural engineering practice has no public specification, and this session's retrieval tools were unavailable, so no OpenAPI/SDK shape can be reproduced or imitated. Do not invent a vendor envelope.

- The opening record is the supplied wire `SRR-2026-0017` v1, `submitted_at 2026-05-04T13:00:00Z`, preserved **verbatim** by both PiedmontStructural and AthensSolarWorks; this report deliberately does not re-copy it.
- No structural review, permit application, permit decision, inspection request/report, interconnection application or decision exists at `2026-05-04T13:00:00Z`. The `STR-2026-0021` review and all later payloads are illustrative future wires, and their quantities are illustrative (see 5.7).
- Local list/get/pagination/error JSON for received requests, reviews and transmissions is Draft's to define; the only binding requirements are the contract's key names/types/nullability on the outbound wire, full-value readback of every received version, and a distinct native error for an exact duplicate import.