## 1. Direction

**FieldDesk** — the field coordinator's form-and-response desk at Tilden Survey, Corvallis, Oregon: numbered form versions carrying question codes Q1–Q8 with their response options, intercepted responses keyed by response ID and shared site code S01–S12, respondent-instructed corrections and withdrawals, and numbered response-set versions that state usable / withdrawn / excluded counts for a fieldwork window. It fills the fieldwork-evidence gap between StudyDesk's brief and TabDesk's tabulation: nothing in the catalogue currently owns *form definitions plus mutable response status plus a frozen, counted response-set version*.

## 2. Overview

One signed-in operator — Tilden Survey's field coordinator — works the Summer 2026 Rider Survey (study case **CVT-2026-07**) for Crescent Valley Transit. Two connected workflows:

1. **Publish the instrument.** The coordinator maintains the rider-intercept form and publishes numbered, immutable form versions; version **4** is the one in force with question codes **Q1–Q8** and their response options. Published versions are the closed vocabulary against which every recorded answer is validated.
2. **Freeze the evidence set.** The coordinator records intercept responses (response ID, site code S01–S12, capture instant in America/Los_Angeles, answers to Q1–Q8), applies respondent-instructed corrections and withdrawals, and issues numbered **response-set versions** for a fieldwork window that state usable, withdrawn and excluded counts and enumerate the usable responses. Version **2** (issued 2026-07-18, window 2026-07-06 → 2026-07-17) reports **412 usable / 6 withdrawn / 0 excluded** and is what TabDesk joins to SiteIndex reference-table version 3.

**Source product.** The closest documented analogue is **Qualtrics API v3** — its Response API (`GET /surveys/{surveyId}/responses`, `DELETE /surveys/{surveyId}/responses/{responseId}`) and Survey Definition API (`GET /survey-definitions/{surveyId}`, survey-version listing). Qualtrics' `DataExportTag` on each question is exactly the "question code" concept (Q1…Q8), and its response objects are keyed by `responseId` with a `values` map, a `completed` flag and a `status`. Everything below is labelled **documented** (Qualtrics behaviour I am confident of from the public developer portal) or **adaptation** (Tilden-local policy or simulator choice).

**Limitation of this run.** No live retrieval was available; the Qualtrics facts are stated from knowledge of the public v3 developer documentation, not re-verified today. Specifically **unverified**: the exact survey-version listing/creation paths and payloads, and whether a first-class "invalidate response" action exists alongside response deletion. Draft must treat those as business requirements, not as vendor wire facts.

**Exclusions.** FieldDesk holds no zone mapping (SiteIndex owns site→zone), no tabulation (TabDesk), no workbook or deck (SheetDesk / SlideDesk), no deliverable or client acceptance (StudyDesk). It does not send anything to respondents and has no respondent-facing surface; respondents appear only as recorded responses and as instruction evidence on a correction.

## 3. Entities

**Form** — the rider-intercept instrument for CVT-2026-07. Fields: form reference (stable, e.g. `F-CVT26-RIDER`), title, status (`DRAFT` / `PUBLISHED` / `RETIRED`), current published version number. One form per study; owned solely by FieldDesk.

**Form version** — numbered, immutable once published; version **4** is in force (versions 1–3 are historical and stay readable). Carries: version number, published instant (local + UTC), status, and the ordered **question list**. Qualtrics mapping (**documented**): each question has an internal id, a `DataExportTag` (adapted here to the shared question code **Q1–Q8**), `QuestionText`, `QuestionType` + `Selector` (single-answer vertical/horizontal, multi-answer, text entry, scale), `Choices` as an id→display map with an explicit `ChoiceOrder`, and `Validation`. Rating questions carry the shared **1–5 integer scale** with labelled endpoints (Qualtrics models this as a scale/slider question with low/high bounds). A published version's question codes and option codes are a **closed vocabulary**; they are never edited in place.

**Response** — one intercepted interview. Fields:
- `responseId` — the shared response ID (opaque, unique across the study; Tilden format `R-nnnn`, e.g. `R-2214`). Qualtrics: `responseId`, **documented**.
- form version cited (the version in force at capture; a later form version never retroactively re-keys an old response).
- **site code** — one of the shared closed set **S01–S12**; recorded by the coordinator as a response attribute, not as a Q1–Q8 answer (the shared contract says every response "carries a site from the shared site-code list"). Adaptation: Qualtrics would carry this as embedded data; here it is a first-class response field.
- captured-at instant, stored with America/Los_Angeles local time plus UTC offset (PDT, UTC-7 in July 2026).
- **answers** — map question code → value: single option code for single-answer questions, list of option codes for multi-answer, integer 1–5 for the rating questions, free text (bounded length) for the text question. **Adaptation:** Qualtrics keys `values` by internal QID, not by export tag; the simulator keys answers by the shared question code Q1–Q8 directly, because that is the downstream contract.
- **usability status** — `USABLE` / `WITHDRAWN` / `EXCLUDED`, with the current event that set it (**documented** analogue: Qualtrics `completed` + `status` on a response; the tri-state is a Tilden adaptation).
- last-modified instant and a readable event chain.

**Response event** — append-only record attached to one response ID: `RECORDED`, `CORRECTED` (field/question code, prior value, new value), `WITHDRAWN` (reason code), `WITHDRAWAL_CORRECTED` (restores usability), `EXCLUDED` (reason code). Each carries the respondent-instruction evidence for correction/withdrawal events (see §5), the operator, and the local instant. Prior values remain readable.

**Response set version** — numbered, immutable, issued by the coordinator for one fieldwork window. Carries: version number, issue instant, cited **brief version 2** and cited **form version 4**, window start and end (inclusive local dates), the counts **usable / withdrawn / excluded / total collected**, the count reconciliation, and the usable response enumeration (response ID, site code, answers) as at issue. Version 1 (earlier, superseded) and version 2 exist at open; version 2 is the current one. A later correction or withdrawal never mutates an issued set — it forces version 3.

**Reference catalogs held by FieldDesk** (see §6): the question catalog for form version 4, the closed site-code list S01–S12 (for validation only — FieldDesk holds no zone code), and the withdrawal/exclusion reason codes.

Relationships: Form 1→n Form version; Form version 1→n Response; Response 1→n Response event; Response set version n→1 Form version and n→1 Brief version; Response set version enumerates Responses as of its issue instant.

## 4. Tools

Capabilities the operator needs (names, signatures, defaults and envelopes left to Draft). Each is scoped to the one signed-in field coordinator.

**Instrument maintenance**
- *Stage or update a form-version draft* — add/reorder questions, set question code, text, type, option list and order, rating bounds (1–5), required flag, text length bound. Only a draft is mutable; refusal if the target version is published.
- *Publish a form version* — freezes the draft, assigns the next version number, sets the published instant. Refusals: duplicate or out-of-sequence question codes; rating question without 1–5 bounds; single-answer question with fewer than two options; empty question text. Publishing a new version does **not** re-open or re-key existing responses.
- *Read a form version / list form versions* — the readback TabDesk and SheetDesk cite by version number (they must be able to confirm "form version 4, questions Q1–Q8"). Must include the question catalog and options.

**Response recording**
- *Record a response* — inputs: response ID (or allocated), site code, captured-at local instant, answers for the questions the coordinator actually asked. Effects: creates the response as `USABLE` with a `RECORDED` event. Refusals: unknown/duplicate response ID; site code outside S01–S12; a question code absent from the cited form version; a value outside that question's option codes; a rating outside 1–5; a capture instant outside the brief's fieldwork window **for a set that will claim that window** (recording an out-of-window intercept is allowed but it can only enter a set as `EXCLUDED`/`OUT_OF_WINDOW`).
- *Find/list responses* — filter by site code, capture date range, usability status and response ID; needed to locate `R-2214` / `R-2308` before acting on them.
- *Read one response with its event chain* — the audit readback proving a value was corrected and by whose instruction.

**Correction and withdrawal (respondent instruction only)**
- *Correct a response* — inputs: response ID, question code, new value, plus **instruction evidence**: instruction received instant (local + UTC), channel (`PHONE` / `EMAIL` / `IN_PERSON` / `WEB_FORM`), and an instruction reference/note. Effects: appends a `CORRECTED` event with prior and new value; response stays `USABLE`. Refusals: missing instruction evidence; response currently `WITHDRAWN`; new value outside the cited form version's option set/scale; correction that would leave a required answer empty.
- *Withdraw a response* — inputs: response ID, reason code, instruction evidence. Effects: appends `WITHDRAWN`, moves usability to `WITHDRAWN`; the record and its answers stay readable but are not enumerated in a usable set. Refusals: missing instruction evidence; already withdrawn; unknown response ID.
- *Correct a withdrawal (restore usability)* — the mistaken-reference recovery path: when a withdrawal was recorded against the wrong response ID or the respondent retracts, append `WITHDRAWAL_CORRECTED` with fresh instruction evidence and return the response to `USABLE`. Refusal without instruction evidence. The original withdrawal event remains readable; it is superseded, not erased.
- *Exclude a response* — a coordinator QC decision distinct from respondent withdrawal (out of window, out of site scope, incomplete, duplicate, test entry). Appends `EXCLUDED` with reason code and stays readable.

**Freezing the evidence**
- *Issue a response-set version* — inputs: cited brief version (2), cited form version (4), window start and end. Effects: computes usable / withdrawn / excluded / total from the responses whose capture instant falls in the window, enumerates the usable responses, assigns the next set version number, and returns the counted, citable reference that TabDesk pins. Refusals: window outside the brief's fieldwork window without an explicit stated reason; form version not published or not the one the responses cite; count reconciliation failure.
- *Read / list response-set versions* — full readback of an issued version including counts, window, cited versions and the usable enumeration; earlier versions remain readable and marked superseded once a later version is issued.

Deliberately omitted: bulk import/export of raw responses, respondent-facing submission, survey-logic/branching authoring, quota management, and any zone/tabulation function.

## 5. State & Rules

**Form-version lifecycle.** `DRAFT` → `PUBLISHED` (numbered, immutable) → `RETIRED` when superseded for new collection. Only one version is *in force* for new recordings at a time (form version 4). A published version's question codes, option codes and scale bounds are closed; corrections to the instrument are a new numbered version, and responses already recorded keep citing the version they were collected under. **(Documented** Qualtrics analogue: survey definitions carry version numbers and per-question `DataExportTag`/`Choices`; the "publish-once" freeze is a Tilden policy on top of it.**)**

**Response lifecycle.** `USABLE` ↔ (withdraw / correct-withdrawal) and `USABLE` → `EXCLUDED`. Withdrawal and exclusion are not deletions: the response, its answers and its full event chain stay readable forever. Corrections change answers, never the response ID, site code or capture instant — a wrong site code or wrong capture instant on the record is handled by withdrawing the response and re-recording it under a correct ID (the event chain on the old ID must say so), because those two fields are the join and window keys. **Adaptation:** Qualtrics exposes response deletion; FieldDesk deliberately does not delete, so the analyst can never see a vanished record.

**Respondent-instruction rule.** A correction, a withdrawal or a withdrawal correction is admissible only with recorded instruction evidence (instant, channel, reference) attributable to that respondent's request. The coordinator cannot silently edit answers; an analyst has no write path at all. Missing evidence is a hard refusal, and the refusal must be visible to the operator. This is the shared-cooperation rule "only the field coordinator records a correction or a withdrawal, and only on the respondent's instruction" expressed as an admissibility check.

**Count rule.** For one response set version and window: `total collected = usable + withdrawn + excluded`, computed over responses whose capture instant lies within the window's inclusive local dates. Withdrawal/exclusion events that land *after* an issue instant do not change that version's counts; they change the next version's. At open, version 2 reports 412 / 6 / 0 = 418 over 2026-07-06 → 2026-07-17.

**Supersession and staleness.** Issuing a new response-set version supersedes the previous one for downstream citation; the previous version stays readable and marked superseded with the reason (e.g. "respondent correction R-2214; withdrawal R-2308"). Downstream (TabDesk) must pin the newest version; a result set, workbook, deck or deliverable built on version 2 becomes stale the moment version 3 is issued, and the revision must propagate forward as new versions rather than by editing the old ones. FieldDesk states this in the response-set readback but does not enforce other members' behaviour.

**Temporal rules.** All local times are America/Los_Angeles; July 2026 is PDT (UTC-7). Fieldwork window 2026-07-06 → 2026-07-17 inclusive; brief version 2 issued 2026-07-02 is the authority for that window, the Q1–Q8 scope and the S01–S12 site scope. A capture instant outside the window can be recorded but only counted as excluded. No clock-skew tolerance and no "process early" behaviour: the current instant is 2026-07-20 09:00 PDT, after the window closed.

**Correction scenarios to support (stated by the shared workflow).** After delivery of deliverable version 1, the coordinator corrects **R-2214** at **S04** — Q5 rating keyed 2, corrected to 4 — and withdraws **R-2308** at **S09**, then issues response-set version 3. Those two responses must be locatable and editable at open (they are part of the 412 usable). Draft must ensure the *effect* propagates: Z2's Q5 mean moves to 3.4 and Z3's base to 118 — those are TabDesk's computations, not FieldDesk's, but FieldDesk must not obstruct them by, for example, keeping a stale usable enumeration after version 3.

**Known-unknown / infeasible details.** The exact Qualtrics wire shapes for survey-version listing and for an invalidate-response action are unverified in this run; FieldDesk's correction/withdrawal/restore verbs are therefore specified as business capabilities, and Draft should not present them as vendor endpoints. The 412/6/0 split is a shared fixed fact; the individual response records that make it up are opening data Draft may construct freely (fresh IDs, plausible answers), not a closed published catalog.

## 6. Reference Data

**Question catalog — form version 4 (fixed by the shared facts as Q1–Q8; the texts/types below are representative values for Draft).**

| Code | Question | Type | Options / bounds |
|---|---|---|---|
| Q1 | Primary purpose of this trip | single answer | `COMMUTE`, `SCHOOL`, `SHOPPING`, `MEDICAL`, `LEISURE`, `OTHER` |
| Q2 | How often do you ride this route | single answer | `DAILY`, `WEEKLY`, `MONTHLY`, `RARELY`, `FIRST_TIME` |
| Q3 | Fare or pass used today | single answer | `CASH`, `DAY_PASS`, `MONTHLY_PASS`, `STUDENT_PASS`, `EMPLOYER_PASS`, `REDUCED_FARE`, `OTHER` |
| Q4 | Number of transfers needed | single answer | `NONE`, `ONE`, `TWO_OR_MORE` |
| Q5 | Overall satisfaction with today's trip | scale | integer 1–5 (1 very dissatisfied … 5 very satisfied) |
| Q6 | Cleanliness of the vehicle | scale | integer 1–5 |
| Q7 | Would you recommend this service | single answer | `YES`, `NO`, `UNSURE` |
| Q8 | Anything else we should know | text | optional, ≤ 500 characters |

Q3 drives the workbook's "Q3 Frequency" sheet and Q5 the "Q5 Ratings" sheet, so their option codes must be stable and complete; a code that is not in this catalog cannot be recorded. Earlier form versions 1–3 exist as history but are not used for new recordings.

**Site codes — shared closed set S01–S12** (validation catalog only; representative values: `S01` downtown transit center, `S04` … , `S09` … , `S12` …). FieldDesk checks membership and nothing else: it must **not** hold, infer or expose a zone code, site type or boarding band — those belong to SiteIndex reference-table version 3, and inventing a zone here would break the single-owner rule. The list arrives from the brief's site scope (brief version 2) and is a static lookup, not a peer-mutable record.

**Withdrawal reason codes** (representative): `RESPONDENT_REQUEST`, `PRIVACY_REQUEST`, `DUPLICATE_HOUSEHOLD`, `RECORDED_IN_ERROR`.

**Exclusion reason codes** (representative): `OUT_OF_WINDOW`, `SITE_OUT_OF_SCOPE`, `INCOMPLETE`, `DUPLICATE`, `TEST_ENTRY`, `INELIGIBLE_RESPONDENT`.

**Instruction channels**: `PHONE`, `EMAIL`, `IN_PERSON`, `WEB_FORM`.

Prerequisite data for a reachable workflow: form version 4 published; ~418 recorded responses across S01–S12 dated 2026-07-06 → 2026-07-17 with 412 usable and 6 withdrawn (the six withdrawn ones carry reason codes and instruction evidence dated on or before 2026-07-18); response-set versions 1 and 2 issued, version 2 dated 2026-07-18 with the 412/6/0 counts. No deliverable, workbook, deck or tabulation exists yet.

## 7. Response Examples

Qualtrics wire shapes below are **documented behaviour recalled from the public Qualtrics API v3 developer documentation and not re-verified in this run**; they are given only to anchor field names, types and pagination, not as FieldDesk's own envelopes. FieldDesk's local record/list/error JSON, its response-set payload and its pagination are Draft's to design, and must carry the shared meanings (response ID, site code, question code, base count, 1–5 scale) unchanged.

Response listing (`GET /surveys/{surveyId}/responses`) — elements keyed by `responseId`, answers under `values` (keyed by internal question id, **not** by export tag; FieldDesk re-keys to Q1–Q8), with `completed`, `status`, `recordedDate`, and cursor-style pagination via `result.nextPage`:

```json
{
  "meta": { "httpStatus": "200 - OK", "requestId": "…" },
  "result": {
    "elements": [
      {
        "id": "R_3aBcD…",
        "responseId": "R_3aBcD…",
        "surveyId": "SV_…",
        "values": { "QID12": 4, "QID13": 2, "QID14": "MONTHLY_PASS" },
        "displayedFields": ["QID12"],
        "completed": true,
        "status": 0,
        "recordedDate": "2026-07-14T08:41:22Z"
      }
    ],
    "nextPage": "https://{dc}.qualtrics.com/API/v3/surveys/SV_…/responses?cursor=…"
  }
}
```

Survey definition read (`GET /survey-definitions/{surveyId}`) — the question map that establishes codes, types and options; note `DataExportTag` as the origin of "Q1…Q8" and `Choices`/`ChoiceOrder` as the closed option set:

```json
{
  "result": {
    "SurveyID": "SV_…",
    "SurveyName": "Summer 2026 Rider Survey",
    "SurveyStatus": "Active",
    "Questions": {
      "QID14": {
        "QuestionType": "MC",
        "Selector": "SAVR",
        "DataExportTag": "Q3",
        "QuestionText": "Fare or pass used today",
        "Choices": { "1": { "Display": "CASH" }, "2": { "Display": "DAY_PASS" } },
        "ChoiceOrder": ["1", "2"]
      },
      "QID12": {
        "QuestionType": "MC",
        "Selector": "SAVR",
        "DataExportTag": "Q5",
        "QuestionText": "Overall satisfaction with today's trip",
        "Choices": { "1": { "Display": "1" }, "5": { "Display": "5" } }
      }
    }
  }
}
```

Response deletion (`DELETE /surveys/{surveyId}/responses/{responseId}`) exists as a documented vendor action returning a success meta block; **FieldDesk deliberately does not expose deletion**, substituting the withdraw / withdraw-correct / exclude event chain so the analyst never sees a record disappear. The existence and payload of a separate vendor "invalidate response" action is **unverified** and must not be modelled as a vendor endpoint.

**Unverified / left to Draft:** exact Qualtrics survey-version listing and creation paths and payloads; whether Qualtrics records a survey version per response; the response-set version envelope (counts, window, cited versions, usable enumeration); FieldDesk's error codes and refusals; pagination on FieldDesk's own list tools; and the opening allocation of response IDs and answer values that make up the 412 usable / 6 withdrawn responses.