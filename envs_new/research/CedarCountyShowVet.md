## Evidence status (read first)

The supplied tool quota was exhausted before any primary source could be retrieved (three search attempts and two `extract` attempts all failed with a daily-quota error). **No external source is cited below and nothing here should be read as a verified vendor API or as Nebraska regulatory text.** The authoritative evidence for this build is the **shared ecosystem contract supplied with the brief** (payload keys, null rules, enum scopes, version/currentness rules, opening facts). Nebraska fair/veterinary practice is mentioned only as clearly-labelled background, and Draft/Code must not surface it as a state rule or as an API fact. There is, in any case, no public API specification for a county-fair show-veterinarian console; this environment is a business-process adaptation with simulator-local shapes (explicitly permitted by the brief).

## 1. Direction

**CedarCountyShowVet** — the show veterinarian's inspection console at the Cedar County Fairgrounds, filling the missing inspection/health-clearance stage of the Cedar County Livestock Showcase chain (roster → entry + inspection request → health clearance → sale eligibility → sale → transport).

## 2. Overview

The signed-in operator is the licensed show veterinarian for `FAIR-2026-CEDAR` at `SITE-CEDAR-FAIRGROUNDS` during the 2026 Cedar County Fair (2026-07-21 … 2026-07-25, America/Chicago; opening instant 2026-07-20T13:00:00Z). The console does two connected things: it **receives** the fair board's health inspection request wires (one immutable `inspection_request_id` per animal, `REQUESTED` / `CANCELLED`) and it **records local examination evidence** for that named animal, then **exports versioned health clearances** (`CLEARED`, `HOLD`, `REJECTED`, `WITHDRAWN`) for the named request, using the contract's `clearance_id` + `version` + `supersedes_version` policy for corrections and withdrawals.

Scope and exclusions (once): the console owns inspection evidence and clearance exports only. It does **not** hold rosters, exhibitor membership, ownership or weigh-in records, fair entries, stall/lot records, sale eligibility, sale catalogues, sale results, payment/settlement or transport custody; it never asserts a roster's eligibility and never verifies the `roster_id`/`roster_version` the fair board cites, because no roster wire reaches it (receiving scope = inspection requests only). Background, unverified and out of scope here: pre-arrival paperwork such as a Certificate of Veterinary Inspection or exhibitor vaccination/withdrawal documentation, brand inspection, and drug-residue testing. In this simulation a clearance is an **on-site examination record**, not a movement permit.

## 3. Entities

All names below are the shared contract's; anything marked *(local)* is a local record that never appears on a wire.

**ReceivedHealthInspectionRequest** — the peer wire record, preserved verbatim per receipt. Business identity `inspection_request_id` (immutable, **not versioned**); a later `CANCELLED` wire for the same ID retires the prior `REQUESTED` wire rather than superseding it as a version.
Fields (contract-fixed): `inspection_request_id`, `fair_id`, `roster_id`, `roster_version`, `animal_id`, `exhibitor_id`, `species` (`BEEF`/`SWINE`/`SHEEP`/`GOAT`), `arrival_location` (reference location, e.g. `BARN-C`), `requested_inspection_at` (instant), `request_status` (`REQUESTED`/`CANCELLED`), `cancellation_reason` (null unless `CANCELLED`), `requested_at` (instant).
Relationships: names exactly one animal of one species for one exhibitor, and cites the authorizing `roster_id` + `roster_version` as *received text*; it does not carry `division_code`, weight or any inspection finding. Ownership: peer-owned (CedarCountyFairBoard); this console stores and reads it, never alters or re-emits it.

**Examination** *(local evidence)* — one on-site examination performed by the signed-in veterinarian against one received request. Ownership: this console. Proposed fields: `examination_id`, `inspection_request_id`, `animal_id`, `examined_at` (instant), `exam_location` (must be a reference location), `species_observed`, `findings` (free text), `reason_codes` (zero or more local catalog codes), `examiner_license_id`, plus local void metadata (`voided_at`, `void_reason`). No examination field is exported; clearances summarise it. Multiple examinations per request are legitimate (re-check after `HOLD`); voided examinations may not support an export.

**HealthClearanceVersion** — the versioned business object that authorises (or withholds) health clearance for one named inspection request; the only artifact this desk exports. Business identity `clearance_id`; versions of the same `clearance_id`.
Contract-fixed fields: `clearance_id`, `version`, `supersedes_version` (null only on version 1, else the immediate predecessor version), `inspection_request_id`, `fair_id`, `animal_id`, `inspection_status` (`CLEARED`/`HOLD`/`REJECTED`/`WITHDRAWN`), `reason_code` (null when `CLEARED`), `inspected_at` (instant), `valid_through` (instant; null when `REJECTED` or `WITHDRAWN`), `veterinarian_license_id`, `withdrawal_reason` (null unless `WITHDRAWN`).
*(Local)* draft/routing metadata that stays outside the wire: `draft_state`, `drafted_at`, `exported_at`, cited `examination_id`s, `supersedes_version` bookkeeping notes. Local database IDs may differ from business IDs; the wire values are authoritative and are preserved.

Note the contract's null asymmetry, which must be honoured rather than "fixed": `HOLD` therefore carries a non-null `valid_through` (treat it as the re-check deadline, not as an authorisation) and a non-null `reason_code`.

## 4. Tools

Source operations: none (no vendor API). The only fixed operation pair from the contract is `import_health_inspection_request` (receive) and `export_health_clearance` (produce, to CedarCountyFairBoard). Everything else is a workflow capability; Draft sets final names/signatures/envelopes.

- **import_health_inspection_request** — takes the supplied wire object exactly (all 11 keys); effect: stores the receipt verbatim and sets the request's current status; a `CANCELLED` receipt for an existing `inspection_request_id` retires the prior `REQUESTED` state and preserves both values. Refusals (all "native error, no write"): exact duplicate wire; unknown `fair_id`; an `inspection_status`-like illegal enum value; a `REQUESTED` wire for an ID already received as `REQUESTED` or `CANCELLED` with a different payload; any wire whose `cancellation_reason` breaks the null rule.
- **list_received_health_inspection_requests / get_health_inspection_request** — discovery and readback of every receipt and current `request_status`, including cancelled and already-cleared requests; filters by `inspection_request_id`, `animal_id`, `species`, `request_status`. These are the required discovery path for a legal export.
- **record_examination** — inputs `inspection_request_id`, `examined_at`, `exam_location`, `species_observed` (defaults to the request's `species`), `findings`, `reason_codes`. Preconditions: the request exists and is currently `REQUESTED`; `animal_id` comes from the request (the operator may not re-key it — that is the main mistaken-identity gate); `examined_at` not in the future relative to local `current_time`. Refusal when the request is `CANCELLED` (a cancelled request cannot be examined without a new wire).
- **void_examination** — retires wrong-animal / wrong-time / wrong-finding evidence so its support for an export is withdrawn; refused if the examination is the sole support the operator is trying to keep alive (simplest rule: allow the void, then refuse any export that cites no live examination).
- **prepare_health_clearance** *(local draft step; optional per Draft)* — builds an unsent version for a request from live examination evidence, with `version` 1 for a new `clearance_id` or the next version of an existing one; **update_health_clearance_draft** and **discard_health_clearance_draft** edit/annihilate unsent versions (no wire trace, version number reusable).
- **export_health_clearance** — the produce tool for the fixed `CedarCountyShowVet → CedarCountyFairBoard` handoff. Inputs: `clearance_id` + `version` of an unsent version (or the full contract payload, if Draft exports without drafts). Effects: emits the payload with exactly the contract keys, freezes that version, advances the request's derived clearance state, and fixes currentness to the highest exported version. Refusals: unknown/cancelled `inspection_request_id`; `animal_id`/`fair_id` differing from the cited request; missing `veterinarian_license_id` or an unlicensed/expired licence value; `CLEARED` with a `reason_code`, or `HOLD`/`REJECTED` without one; `REJECTED`/`WITHDRAWN` with `valid_through`; `WITHDRAWN` without `withdrawal_reason`; `supersedes_version` not the current version; version already exported; `valid_through` not later than `inspected_at`; exporting `CLEARED`/`HOLD` whose `valid_through` is already past local `current_time` (stale-cleared recovery = re-examine → new version, or withdraw).
- **prepare_clearance_correction / prepare_clearance_withdrawal** — create the next version of an *exported* clearance with the same `clearance_id` and `supersedes_version` = current version; withdrawal sets `inspection_status` `WITHDRAWN`, `withdrawal_reason`, `valid_through` null. Refused after a terminal version or when a version is already pending export.
- **list_health_clearances / get_health_clearance** — readback of every version (drafts, superseded, withdrawn) plus local metadata; filters `clearance_id`, `inspection_request_id`, `animal_id`, `inspection_status`, `current_only`. Required so the operator can see which version the fair board would evaluate.
- **list_reference_data** — fair, site, locations, species, licence register, reason codes (Section 6).

Peripheral CRUD (renaming the vet, editing the fair calendar, exporting request copies) is deliberately out of scope.

## 5. State & Rules

**Request lifecycle.** `REQUESTED` → `CANCELLED` only, per immutable `inspection_request_id`. A `CANCELLED` receipt retires the `REQUESTED` wire; the request is then terminal and no clearance may be created or re-created against it. A later `REQUESTED` wire for the same ID contradicts a known predecessor event and must be refused — the fair board must send a new request ID. Exact-duplicate imports are refusals, and a no-op "ok" is not an acceptable substitute for refusal.

**Clearance lifecycle.** Version 1 is created for a request in `REQUESTED` state from live examination evidence; `supersedes_version` null. Corrections and withdrawals are new versions of the same `clearance_id`, `supersedes_version` naming the immediate predecessor, and the highest version is current. Exported versions are immutable; nothing edits them in place. Permitted progression: `CLEARED` → `CLEARED` (corrected `valid_through`, corrected `inspected_at`, corrected reason text) or `WITHDRAWN`; `HOLD` → `CLEARED` after re-examination (same request) or → `REJECTED` / `WITHDRAWN`; `REJECTED` and `WITHDRAWN` are terminal for that `clearance_id`. A re-inspection after `REJECTED`, or any inspection of an animal under a *new* board request, uses a **new** `clearance_id`, because a clearance cites exactly one `inspection_request_id` and cannot migrate (this is a simulator reading of the contract's "for the named request"; Draft may confirm the wording).

**Authority and evidence.** Only the signed-in licensed show veterinarian authorises clearance; every exported version carries that vet's `veterinarian_license_id` from the local licence register, and an export without at least one non-voided examination of that animal, on that request, by that vet is refused. `CLEARED` means cleared for exhibition at the fairgrounds through `valid_through`; it is not a movement permit and not a sale authorisation — the fair board alone decides entry, inspection requests and sale eligibility. Health clearance is one-way in this build: no peer acknowledgement is expected or required.

**Status/null rules (contract-fixed, mirrored in §3).** `CLEARED` ⇒ `reason_code` null, `valid_through` present and later than `inspected_at`; `HOLD` ⇒ `reason_code` present and `valid_through` present (re-check deadline, non-authorising); `REJECTED` ⇒ `reason_code` present, `valid_through` null; `WITHDRAWN` ⇒ `withdrawal_reason` present, `valid_through` null, and `reason_code` may retain the predecessor's code (the contract only forbids a code on `CLEARED`).

**Cancellation interaction.** If the board cancels a request after a clearance was exported, the vet must export a `WITHDRAWN` version with a `cancellation_reason`-derived `withdrawal_reason`; exporting a fresh `CLEARED` on a cancelled request, or leaving the stale clearance standing silently, is refused behaviour. Peers are never updated implicitly.

**Time.** All wire timestamps are timezone-aware ISO 8601 instants and may be read back with an equivalent UTC offset (normalising offset spelling is the only permitted transformation). Fair dates, arrival windows, sale times and local deadlines are evaluated in America/Chicago — e.g. the contract's example `valid_through` 2026-07-25T22:00:00Z is 17:00 CDT on the last fair day. Opening instant is 2026-07-20T13:00:00Z (08:00 CDT 2026-07-20), so no examination can exist at opening. Local policy that confines `examined_at` to the 2026-07-21…2026-07-25 fair window, and that treats a `valid_through` in the past as ineligible for a new `CLEARED`, are **simulator choices**; the contract itself only requires `valid_through` > `inspected_at`, and Draft may relax the window rule.

**Correction coverage for bad inputs.** (a) Wrong animal pre-selected for an examination: `animal_id` is derived from the request, so the recovery is to void the examination and examine the correct request before any export. (b) Wrong `inspected_at`, wrong status or wrong reason in an **unexported** draft: update or discard the draft — no wire trace, no version consumed. (c) Wrong values in an **exported** version: `prepare_clearance_correction` → `export_health_clearance` of the next version; a wrong `animal_id` cannot be repaired by versioning against the same request — withdraw the wrong clearance and issue a new `clearance_id` for the correct request. (d) A clearance issued on evidence later found invalid (e.g. an examination voided after export): withdraw by new version rather than forcing the known-wrong original onward. (e) Mistaken request wires belong to the peer; this console records them verbatim and refuses to reinterpret them.

**Isolation.** No rule here may assume another member's write mutates this world; every change arrives as an `import_health_inspection_request` wire, and every outbound change leaves as an `export_health_clearance` version. Local IDs, routing hints and audit notes stay outside the wire. The vet never evaluates `roster_id`/`roster_version` for validity — that citation is the fair board's assertion, and placing an obligation on the vet to re-verify it would invent a workflow the brief does not grant.

## 6. Reference Data

Static shared reference rows (from the supplied contract; needed to validate wire values and to render exam worklists):

| Ref | Values needed here | Used by |
|---|---|---|
| Fair | `FAIR-2026-CEDAR` = Cedar County Fair 2026; 2026-07-21…2026-07-25; America/Chicago | every request/clearance validation |
| Site | `SITE-CEDAR-FAIRGROUNDS` = Cedar County Fairgrounds, Hartington, Nebraska | exam context/readback |
| Arrival/exam locations | `BARN-C` = Beef Barn C; `LOADING-DOCK` = Fairgrounds Livestock Loading Dock | `arrival_location` validation, `exam_location` |
| Species | `BEEF`, `SWINE`, `SHEEP`, `GOAT` | request validation; clearance inherits species implicitly via the request |
| Divisions (read-only echo) | `MARKET_STEER`, `MARKET_HOG`, `MARKET_LAMB`, `MARKET_GOAT` | display only — **no vet wire carries `division_code`**, so it must not be required on any clearance |

Local prerequisite/registry data (owned by this console, seeded, mutable by the operator through local tools):
- **Veterinarian licence register** — `license_id`, licensed name, state, expiry; every export copies the acting `veterinarian_license_id` (the contract's illustrative `NE-VET-4481` may be seeded but is not fixed by opening facts). Needed because `export_health_clearance` must carry a licence and must refuse an expired one.
- **Reason code catalogue** — an open local list consumed only by peers as an opaque string (the contract fixes no enum scope for `reason_code`): e.g. `RESPIRATORY_SIGNS`, `LAMENESS`, `FEVER`, `ABSCESS`, `RINGWORM`, `EXTERNAL_PARASITES`, `IDENTIFICATION_MISMATCH`, `WITHDRAWAL_PERIOD_ACTIVE`, `OTHER`. Peers must accept any code this producer emits; do not present this list as a regulatory code set.
- **Exam location list** — the two shared locations above, plus any additional fairgrounds location added locally; must include the value used as `arrival_location`.

`HARTINGTON-FEEDLOT` (delivery location) is irrelevant to this console: it appears only on transport wires. Opening world: reference data only — **zero received inspection requests, zero examinations, zero clearances**; `ROST-2026-0014` v1 went to the fair board, not here.

## 7. Response Examples

No source response shapes exist to reproduce: there is no public API for this product, and the external retrieval budget was exhausted before any documentation could be verified. Local record/list/pagination/error envelopes are Draft's choice.

The only fixed wire shapes are the supplied handoff payloads, which this environment **receives** and **produces**; refer to them rather than re-deriving them:
- received: the `CedarCountyFairBoard → CedarCountyShowVet` `HINSP-2026-0031` health inspection request payload (`request_status` `REQUESTED`, `cancellation_reason` null);
- produced: the `CedarCountyShowVet → CedarCountyFairBoard` `CLR-2026-0022` v1 health clearance payload (`inspection_status` `CLEARED`, `reason_code` null, `valid_through` present, `withdrawal_reason` null).

Both are future workflows, not opening events; their IDs, instants and licence value are illustrative and must be created at the proper time by the normal workflow. Variants the examples do not show, which Draft must support without extending the key set:

| Variant | `supersedes_version` | `reason_code` | `valid_through` | `withdrawal_reason` |
|---|---|---|---|---|
| v1 `HOLD` | null | required | required (re-check deadline) | null |
| v1 `REJECTED` | null | required | null | null |
| v2 correction of a `CLEARED` | 1 | null | required | null |
| v2 `CLEARED` after `HOLD` | 1 | null | required | null |
| v2 `WITHDRAWN` | 1 | predecessor's code or null | null | required |

Documented vs adapted, explicitly: the payload keys, enum scopes, null meanings, version/currentness policy, opening facts and reference records are **contract-fixed**; the request/clearance lifecycle interpretations (re-inspection after `HOLD`, terminality of `REJECTED`/`WITHDRAWN`, the "live examination required" export gate, `valid_through` staleness at export, and the fair-window examination bound) are **simulator adaptations** to be settled by Draft; Nebraska exhibition paperwork (CVI, vaccination, brand inspection, residue testing) is **unverified background and out of scope** — no report in this build may cite it as a source rule.