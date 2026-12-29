1. **Direction**
Build **CareFacts** — the Ridgeway Community Clinic clinical data steward's keyed allergy-and-medication fact console for fictional patient Nora Whitfield's "spring 2026 follow-up" episode. It fills the PatientCareLog gap of *source-of-truth key values*: a versioned key-value store whose current view and history are separately retrievable, so the reconciliation clerk and the summary coordinator can carry the same key label, value, state and effective date downstream.

2. **Overview**
Operator: a clinical data steward signed in with clinic records write access for the Whitfield episode (2026-03-01 → 2026-07-15), working at the shared instant 2026-07-20T14:00:00Z. Two connected workflows: (a) **current read → history read**: the steward (or a coordinator acting in that authorized role) retrieves the current keyed allergy/medication facts, then opens the superseded/withdrawn versions to see the earlier 5 mg amlodipine value and the prior penicillin wording; (b) **amendment / withdrawal / reinstatement with version history**: each change is a new immutable version with its own effective date, the previous version survives in history, and a withdrawn key disappears from current retrieval. The outward handoffs are the key labels, values, states and effective dates that feed CareFollowup's line reconciliation and CareDigest's `keyed_facts` conformance input (CareDigest blocks already carry `subject_key_label` + `effective_date`, and its `check_conformance` takes an operator-supplied `keyed_facts` snapshot — CareFacts is the system that produces that snapshot).

Source grounding: the shape and semantics are taken from **HL7 FHIR R4 (4.0.1)** resources `Patient`, `EpisodeOfCare`, `AllergyIntolerance`, `MedicationStatement`, `Dosage`, plus the R4 RESTful API rules for **versioning (`meta.versionId`, `meta.lastUpdated`, ETag/`If-Match`), instance history (`_history`), conditional refusal (404/409/410/412/422) and `OperationOutcome`**, as published in the FHIR R4 specification. The brief's three-value entry state (Active / Amended / Withdrawn) is **not** a FHIR status: FHIR expresses an amendment as a new resource version and expresses "no longer current" through `MedicationStatement.status = stopped` or `AllergyIntolerance.clinicalStatus = inactive | resolved`. CareFacts' public surface is therefore a **simulator-local key-value adaptation over documented FHIR field semantics**, not a FHIR server: no resource envelopes, no `_format`, no `_include`, no SMART scopes are required on the wire. Scope exclusions: CareFacts never writes summaries, never reconciles follow-up or prescription lines, never reads CareDigest/CareFollowup, never checks drug interactions, severity, contraindications or dose appropriateness, never converts units, and offers no delete (history is append-only).

3. **Entities**
- **Chart identity (shared, fixed by brief).** Patient display name *Nora Whitfield* + episode label *spring 2026 follow-up* + period *2026-03-01 → 2026-07-15* + clinic *Ridgeway Community Clinic, Portland, Oregon*. These four values are the **stable cross-system reference** used downstream; CareFacts' internal record identifiers are private and are not the handoff (the brief states the operator takes away key labels and effective dates, "not internal record identifiers"). Modelled on FHIR `Patient` (name) and `EpisodeOfCare` (`status`, `period`); R4 `EpisodeOfCare.status` is required with the closed set planned / waitlist / active / onhold / finished / cancelled / entered-in-error.
- **KeyedFact** — the single record type the steward owns. One current fact per key per patient episode.
  - `key_label` (string, the operative business key; the same string that appears on CareFollowup lines and on CareDigest blocks as `subject_key_label`), e.g. `amlodipine`, `metformin`, `omeprazole`, `penicillin allergy`.
  - `category` (closed local vocabulary: `medication` | `allergy`). Maps to FHIR resource type: `MedicationStatement` vs `AllergyIntolerance`.
  - `value_text`: the transcribed value line, e.g. `10 mg by mouth once daily` (medication) or the allergy note text (allergy). This is a **transcription** of supplied fictional records, never a clinical judgement.
  - `dose_value` (number > 0, nullable — present for medications with a quantified dose) and `dose_unit` (string as supplied, e.g. `mg`; optional UCUM code `mg` — FHIR `Dosage.doseAndRate.doseQuantity` is a `SimpleQuantity` carrying value + unit + system/code and is **not** auto-converted; CareFacts likewise stores the supplied unit and performs no conversion).
  - `state` (closed shared vocabulary: `Active` | `Amended` | `Withdrawn`) — FHIR mapping: Active *and* Amended both mean "in use now" (FHIR `status=active` / `clinicalStatus=active`); Amended additionally means the value changed on its `effective_date` and a superseded version exists. Withdrawn ⇒ FHIR `status=stopped` (MedicationStatement) or `clinicalStatus=inactive`/`resolved` (AllergyIntolerance).
  - `effective_date` (date, `YYYY-MM-DD` — shared facts use date-only values 2026-06-10, 2026-07-02, 2026-07-08; FHIR analogue `MedicationStatement.effective[x]` = `effectiveDateTime`/`effectivePeriod`, and `AllergyIntolerance.recordedDate`). Outcome date on which this version's value/state took effect.
  - `asserted_at` (instant, UTC, server-stamped) — FHIR `meta.lastUpdated` / `dateAsserted`.
  - `asserted_by` (steward display name) — audit metadata, local, not on any handoff.
  - `note` (free text, nullable; carries the allergy wording and short correction/reason notes) — FHIR `note` is `0..*` `Annotation` with `text`.
  - `version` (positive integer per key, monotonic, starts at 1) — FHIR `meta.versionId`. Exposed publicly as `record_version` because it is the caller's optimistic-concurrency token; no opaque internal row id is exposed.
  - `supersedes_version` (integer, nullable) — the immediate predecessor inside this key's chain.
  - `evidence_reference` (free text, e.g. `June 2026 visit note supplied 2026-06-10`) — the supplied fictional document the steward transcribed. Local audit metadata only; the brief forbids CareFacts from owning visit/prescription reconciliation.
- **FactVersion / history record** — every KeyedFact version, immutable, retained forever: same fields as above plus the previous value/state snapshot. History retrieval must return *superseded* versions **and** the `Withdrawn` version. There is no deletion and no `entered-in-error` state (the shared vocabulary is closed at three values), so a mistake is repaired by a further version, not by removing the wrong one — a deliberate divergence from FHIR's `entered-in-error`, forced by the brief's fixed vocabulary.
- **KeySnapshot** — a derived, non-stored read model: the ordered current facts as of an instant, plus an optional `snapshot_fingerprint` string. Purpose: give the coordinator one consistent thing to carry into CareDigest's `keyed_facts`. The fingerprint is local and grants no authority; downstream matching must use `key_label` + `effective_date`, not the fingerprint.

4. **Tools** (six focused capabilities; local names/signatures/envelopes left to Draft)
- **Find case** (discovery of the identifier). Inputs: patient display name + episode label (optional as-of date). Effect: returns the chart identity, episode period and the key labels currently on file. Authorized document analogue: FHIR search `GET [base]/Patient?name=…` and `GET [base]/EpisodeOfCare?patient=…` returning a `Bundle` of type `searchset` with `total` and `entry[].resource`. Refusals: no match ⇒ not-found; several patients matching the name ⇒ multiple-matches, operator must supply the episode label; a wrong episode label partnered with a real patient must be refused, never created implicitly.
- **Read current facts** (the handoff-producing read). Inputs: chart identity, optional `as_of` (default = the operator's clock, 2026-07-20T14:00:00Z). Effect: returns one current entry per key — `key_label`, `category`, `value_text`, `dose_value`/`dose_unit` (nullable), `state` ∈ {Active, Amended}, `effective_date`, `record_version`, `snapshot_fingerprint`. **Excludes** superseded versions and every Withdrawn key. Documented analogue: `MedicationStatement?patient=…&status=active` / `AllergyIntolerance?patient=…&clinical-status=active`; the *point-in-time* `as_of` filter is a **local adaptation** (FHIR has no native "state as of date" search — it must be computed from the version chain and effective dates), which is how the steward shows the 2026-05-31 position (5 mg amlodipine, omeprazole still active, original allergy wording) and re-reads after each write.
- **Read fact history**. Inputs: chart identity + `key_label` (or explicitly "all keys"). Effect: the full ordered version chain for each key, each version with `state`, `value_text`/dose, `effective_date`, `asserted_at`, `asserted_by`, `version`, `supersedes_version`, `note`; withdrawn versions included and marked. Documented analogue: instance history `GET [base]/MedicationStatement/{id}/_history` (a `Bundle` of type `history`) plus `vread` of a specific version; FHIR deletion is *not* used here. Refusal: unknown `key_label` ⇒ not-found (list valid labels in the message).
- **Amend fact**. Inputs: `key_label`, new value text, optional `dose_value`+`dose_unit`, `effective_date`, optional `note`, **`expected_record_version`**. Effect: creates version *n+1* with `state=Amended`, links `supersedes_version=n`, leaves version *n* in history, and the key remains in the current view with the new value. Refusals (all atomic — nothing written): `expected_record_version` ≠ latest ⇒ conflict (FHIR `If-Match`/ETag mismatch ⇒ HTTP **412 Precondition Failed** with `OperationOutcome`, R4 issue code `conflict`); `effective_date` earlier than the key's latest `effective_date` ⇒ business-rule/422; `effective_date` later than the operator's current date ⇒ business-rule (no clock-skew tolerance, no future-dating to make an example pass); blank value or non-positive dose ⇒ required/value error; attempted change to a Withdrawn key ⇒ business-rule directing the steward to reinstatement.
- **Withdraw fact**. Inputs: `key_label`, `effective_date` (the withdrawal date, e.g. 2026-07-02), optional reason note, `expected_record_version`. Effect: creates a new version with `state=Withdrawn`; the key disappears from every subsequent current read (active *and* as-of reads at or after the date) and remains readable in history. Refusals: already Withdrawn ⇒ conflict/business-rule (no duplicate withdrawal); `effective_date` before the latest version's date ⇒ business-rule; stale `expected_record_version` ⇒ conflict.
- **Reinstate fact** (the brief's alternate path). Inputs: `key_label`, `effective_date` (the reinstatement date, on/after the withdrawal date, not after the operator's clock date), optional note, `expected_record_version`. Effect: new version with `state=Active` (or `Amended` if the reinstated value differs from the pre-withdrawal value — Draft's choice, but only these two are current states); history then shows withdrawal date *and* reinstatement date. Refusal: key is not currently Withdrawn ⇒ business-rule.
- **Record new fact** (optional; only if Draft wants a create path). FHIR analogue `POST [base]/MedicationStatement` returning **201 Created** with a new `meta.versionId`. Must not be usable to bypass amend conflicts (same `key_label`+period already present ⇒ conflict). Drop it if the brief-only three keys are enough.

Shared readback contract either way: no tool returns advice, interaction warnings, dose suggestions, summary text, reconciliation status or capacity numbers; every write returns the resulting `record_version`, `state`, `effective_date` and the recalculated current snapshot line so the operator can verify the effect without a second call chain.

5. **State & Rules**
- **Append-only versioning (sourced).** FHIR R4 versioning makes each `PUT` create a new `meta.versionId` and retain prior versions retrievable via `_history`; CareFacts adopts that as its core rule: no in-place update, no delete, no compaction. A wrong `effective_date` or a wrong value is corrected by a further version whose `note` names the version it corrects; the wrong version remains visible in history (adaptation caused by the fixed 3-value vocabulary; mark in the record that the version is superseded/wrong, do not erase).
- **Current vs history (shared definition, restated once).** Current = newest version of a key with `state ∈ {Active, Amended}` as of the `as_of` instant (default 2026-07-20T14:00:00Z). History = all superseded versions plus any Withdrawn version. The two sets are disjoint and are served by different tools; a current read must never include a Withdrawn key or a superseded value, and a history read must never be required to get a current value.
- **Effective-date ordering.** Per key, `effective_date` is non-decreasing; equal dates are allowed (two same-day events) but must be distinguishable by `asserted_at` and `version`. Strictly earlier dates are refused so the chain stays replayable for as-of reads. Reinstatement date ≥ withdrawal date.
- **Temporal boundary.** Default `as_of` and any write timestamp derive from the fixed `current_time` 2026-07-20T14:00:00Z (07:00 Pacific); no wall-clock or skew allowance may be introduced. Effective dates after that instant are refused as not-yet-occurred; effective dates within the episode or earlier are allowed if ordering holds. Opening facts are all dated no later than 2026-07-08.
- **Identity and reference safety.** Patient name + episode label must resolve to the seeded fictional case; mismatched identity is refused with the closest matches surfaced (only the fictional patient exists). `key_label` matching is exact and case-insensitive-normalised by Draft's choice; the operator may map a label to another member's spelling but CareFacts returns one canonical label per key, and that canonical label is what goes downstream.
- **Concurrency and atomicity.** Every write requires the caller's `expected_record_version`; mismatch refuses with no partial write and no auto-merge (documented analogue: 412 + `OperationOutcome`). The refusal message reports the observed `record_version` so recovery is one re-read, not a blind retry.
- **Authorizing evidence.** A change requires the steward to have a supplied fictional source line (visit note or prescription month) and to record its reference and date in `evidence_reference`. CareFacts stores that as audit metadata; it does **not** verify against, or wait on, CareFollowup (no cross-system coupling). A caller's assertion that "June shows 5 mg" cannot override the stored chain: it is either a source line for a new version or it is refused.
- **Correction and retirement paths.** (a) Mistaken value ⇒ amend with correct value, note names the corrected version; (b) mistaken withdrawal ⇒ reinstate with a later effective date (brief's alternate path) — history shows both dates; (c) mistaken key label ⇒ refused at read/write because the label does not resolve, and the steward uses the canonical label; (d) unsent draft: a change the steward has not submitted does not exist, and nothing downstream may assume it — CareDigest will keep flagging the item stale until a version is written and a fresh snapshot is carried over.
- **No advice.** Values are transcriptions; CareFacts performs no interaction checking, no severity grading, no dose recommendation, no unit conversion and no interpretation of what a dose change means clinically. This must be reflected in tool descriptions and refusals ("recorded, not assessed").
- **Unknowns / unverified.** Whether a dose change should be one amended `MedicationStatement` version or a stopped-plus-new pair is a modelling choice (FHIR allows both); CareFacts uses one versioned key per medication because the brief fixes the keyed key-value shape. Real terminology codes for the seeds are unverified in this run (see Reference Data).

6. **Reference Data**
- **Seeded case (fixed by shared facts):** patient display name `Nora Whitfield`; episode label `spring 2026 follow-up`; period `2026-03-01` → `2026-07-15`; clinic `Ridgeway Community Clinic, Portland, Oregon, USA`; timezone `America/Los_Angeles`; acting instant `2026-07-20T14:00:00Z`.
- **Seeded keys (fixed by shared facts) — needed by the current-read and history tools and by both downstream handoffs:**
  | key_label | category | current state | effective_date | value | history retained |
  |---|---|---|---|---|---|
  | `metformin` | medication | Active | before episode (unchanged) | continuing dose line | none (single version) |
  | `amlodipine` | medication | Amended | 2026-06-10 | `10 mg` daily | version 1 `5 mg` daily, superseded 2026-06-10 |
  | `omeprazole` | medication | Withdrawn | 2026-07-02 | prior dose line | prior Active version + withdrawal version |
  | `penicillin allergy` | allergy | Amended | 2026-07-08 | reworded note text | prior note wording, superseded 2026-07-08 |
  Metformin's and omeprazole's dose lines are **not** fixed by the brief: Draft seeds plausible fictional values (e.g. metformin 500 mg twice daily) and must keep them identical wherever they appear, including any later summary text. The exact old/new penicillin wording is likewise a Draft scenario choice; only the reword date 2026-07-08 and the requirement that the earlier wording survives in history are fixed.
- **Closed vocabularies:** entry state `Active` / `Amended` / `Withdrawn` (shared, fixed); category `medication` / `allergy` (local, 2 values); follow-up outcomes (`Completed` / `Rescheduled` / `Not attended`) exist in the ecosystem but are **not** stored or used by CareFacts. Dose unit: `mg` for all three seeded medications; stored as supplied text with optional UCUM code `mg` (UCUM is the FHIR `SimpleQuantity` code system) — no other units are needed and no conversion table should be invented.
- **Coding systems (context, unverified here):** US Core expects medication codings from RxNorm and allergy substance codings from RxNorm or SNOMED CT. Specific CUIs/SCTIDs were not verified in this run, so the **display label is the operative key** and any code column must be omitted or verified before seeding rather than guessed.
- **Change vocabulary for notes:** short free text such as `dose changed 5 mg -> 10 mg effective 2026-06-10`, `withdrawn 2026-07-02 per supplied prescription record`, `wording revised 2026-07-08`, `corrects version 2 effective date`. No clinical interpretation.

7. **Response Examples**
Documented FHIR R4 shapes below establish field names, types and nullability; CareFacts' public JSON is a **local adaptation** and Draft owns its final envelope. Shared identity is fixed: `spring 2026 follow-up`, 2026-03-01 → 2026-07-15.

Current medication fact, amended (FHIR R4 `MedicationStatement`; `status` is required, `effective[x]` is dateTime|Period, `dosage` repeats):
```json
{
  "resourceType": "MedicationStatement",
  "id": "med-amlodipine",
  "meta": { "versionId": "2", "lastUpdated": "2026-06-10T18:05:00Z" },
  "status": "active",
  "medicationCodeableConcept": { "text": "amlodipine" },
  "subject": { "display": "Nora Whitfield" },
  "effectiveDateTime": "2026-06-10",
  "dateAsserted": "2026-06-10T18:05:00Z",
  "dosage": [ { "text": "10 mg by mouth once daily",
    "doseAndRate": [ { "doseQuantity": { "value": 10, "unit": "mg", "system": "http://unitsofmeasure.org", "code": "mg" } } ] } ],
  "note": [ { "text": "Dose changed from 5 mg to 10 mg daily effective 2026-06-10." } ]
}
```
Current allergy fact, reworded (`AllergyIntolerance.clinicalStatus` is a CodeableConcept bound to active | inactive | resolved; `note` is `0..*` Annotation; `code` is where the substance goes):
```json
{
  "resourceType": "AllergyIntolerance",
  "id": "alg-penicillin",
  "meta": { "versionId": "2", "lastUpdated": "2026-07-08T16:40:00Z" },
  "clinicalStatus": { "coding": [ { "system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", "code": "active" } ] },
  "patient": { "display": "Nora Whitfield" },
  "recordedDate": "2026-07-08",
  "note": [ { "text": "Reworded note text as supplied 2026-07-08." } ]
}
```
Withdrawal as a new version, then history read (`GET [base]/MedicationStatement/{id}/_history`, a `Bundle` of type `history`; each entry carries `request.method`/`request.url` and `response.status`/`lastModified`/`etag`). Withdrawn state is `status: "stopped"` here — CareFacts renders it as `Withdrawn`:
```json
{
  "resourceType": "Bundle",
  "type": "history",
  "total": 2,
  "entry": [
    { "resource": { "resourceType": "MedicationStatement", "id": "med-omeprazole", "meta": { "versionId": "1" }, "status": "active", "effectiveDateTime": "2026-03-04" },
      "request": { "method": "POST", "url": "MedicationStatement" },
      "response": { "status": "201 Created", "lastModified": "2026-03-04T17:20:00Z", "etag": "W/\"1\"" } },
    { "resource": { "resourceType": "MedicationStatement", "id": "med-omeprazole", "meta": { "versionId": "2" }, "status": "stopped", "effectiveDateTime": "2026-07-02",
        "note": [ { "text": "Withdrawn 2026-07-02 per supplied prescription record." } ] },
      "request": { "method": "PUT", "url": "MedicationStatement/med-omeprazole" },
      "response": { "status": "200 OK", "lastModified": "2026-07-02T19:02:00Z", "etag": "W/\"2\"" } }
  ]
}
```
Refusals (FHIR R4 `OperationOutcome`; `issue.severity` fatal|error|warning|information, `issue.code` from the R4 issue-type value set — `conflict` (409/412), `business-rule` (422), `not-found` (404), `deleted` (410); the STU3 `version-conflict` code was replaced by `conflict` in R4):
```json
{ "resourceType": "OperationOutcome",
  "issue": [ { "severity": "error", "code": "conflict",
    "diagnostics": "expected_record_version 1 does not match current version 2 for key 'amlodipine'; nothing was written." } ] }
```
Unverified/unknown: CareFacts' own current-snapshot, history and error JSON envelopes, the `snapshot_fingerprint` format, pagination of long history chains, and the flattened one-line `key_label … value … state … effective_date` string the operator carries into CareDigest's `keyed_facts`. Draft defines these locally; the established business fields above (`key_label`, category, value, dose value + `mg`, state ∈ {Active, Amended, Withdrawn}, `effective_date`, `record_version`, `asserted_at`, `note`, superseded/withdrawn history) and the refusal-and-recovery consequences must be preserved.