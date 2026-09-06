# Art Therapy & Expressive Arts Certificate Catalog (`art_therapy_catalog`)

## 1. Direction
A course-catalog and comparison environment for **non-clinical art-therapy / expressive-arts certificate programs**, built so an evening-only working adult can filter, compare, and shortlist options by **cost, length, and schedule fit**. It fills the education/training-catalog gap as the first environment in the set.

## 2. Overview
The environment models a curated catalog of real, verifiable non-clinical certificate and continuing-education options in art therapy and expressive arts therapy (12 programs from 12 providers), each with published or published-derived **cost** (per-credit rate, total tuition, fees), **length** (credits, duration in months, contact/CE hours), and **schedule** (modality, meeting pattern, evening compatibility, weekly commitment). It also ships a **credential glossary** (ATR-P/ATR/ATR-BC/ATCS, REAT, CE) so users can see which certificates lead to credentials and which are enrichment-only. Core use cases: (1) discover and filter programs; (2) compare programs side-by-side; (3) evaluate a program against an evening-study profile (budget, hours-per-week, max duration); (4) maintain a wishlist. The clinical master's route (AATA-approved programs, 100h practicum + 600h internship) exists only as a reference boundary — the catalog's default filter hides clinical-track programs (AATA: https://arttherapy.org/becoming-art-therapist/).

## 3. Entities

### `provider` — institution offering one or more programs
| field | type | constraints | default | description |
|---|---|---|---|---|
| `provider_id` | string | pk, slug | — | e.g. `"meca"`, `"aata"` |
| `name` | string | required | — | Legal/display name of the institution |
| `provider_type` | enum | `university`, `professional_association`, `ce_provider`, `institute` | — | Category of provider |
| `location` | string | required | — | Campus city/region plus delivery note, e.g. `"Portland, ME (fully online)"` |
| `accreditation` | array[string] | optional, empty allowed | `[]` | Only values sourced from the program page, e.g. `["NECHE"]`, `["WSCUC"]`, `["NBCC ACEP No. 7486"]` |
| `website` | string (url) | required | — | Official program/provider URL |
| `description` | string | required | — | 1–2 sentence description |

### `program` — the comparison resource (a certificate / course)
| field | type | constraints | default | description |
|---|---|---|---|---|
| `program_id` | string | pk, slug | — | e.g. `"meca-expressive-arts"` |
| `provider_id` | string | fk → provider | — | Owning provider |
| `name` | string | required | — | e.g. `"Graduate Certificate in Expressive Arts Therapy"` |
| `program_type` | enum | `undergraduate_certificate`, `graduate_certificate`, `post_masters_certificate`, `continuing_education`, `professional_training` | — | Academic level / audience type |
| `modality` | enum | `online_asynchronous`, `online_live`, `hybrid_low_residency`, `in_person`, `hybrid_online_inperson` | — | How content is delivered |
| `meeting_pattern` | enum | `self_paced`, `live_weekday_evening`, `live_weekend`, `weekend_immersion`, `intensive_residency`, `in_person_courses` | — | When required sessions occur |
| `evening_compatible` | enum | `yes`, `partial`, `no` | — | `yes` = fully self-paced/asynchronous; `partial` = some live/immersion commitments; `no` = weekday-daytime or fixed weekend-daytime |
| `evening_note` | string | optional | `""` | Verbatim or short schedule explanation (e.g. MECA: "asynchronous 8-week e-terms… when it fits your schedule") |
| `credits` | int \| null | null when not credit-based | — | Credit hours required |
| `credit_cost_usd` | float \| null | > 0; null when not published | — | Per-credit tuition |
| `total_cost_usd` | float \| null | derived or published | — | Published total, else `credits × credit_cost_usd` + required fees |
| `fees` | array[{name, amount_usd}] | optional | `[]` | Application fee, technology fee, materials, deposit |
| `duration_min_months` | float | > 0 | — | Fastest published completion |
| `duration_max_months` | float \| null | ≥ min | — | Slowest published completion |
| `total_hours` | int \| null | null unless hour-based | — | Contact/training hours (CE-style programs) |
| `ce_credits` | int \| null | 0 for non-CE | — | CE hours awarded (for license maintenance) |
| `weekly_commitment_hours` | int | estimated | — | Typical hours/week; flagged `"estimated"` in `notes` when not published |
| `clinical_track` | bool | required | `false` | `true` only if program can satisfy ATCB/state-licensure requirements (e.g. Prescott) |
| `credential_path` | enum | `none`, `reat`, `atr`, `ce_only` | `none` | Credential a graduate may pursue after the certificate |
| `start_dates` | array[{term, date, deadline}] | optional | `[]` | Admission terms, start dates, application deadlines |
| `admission_requirements` | array[string] | optional | `[]` | e.g. `"Master's degree in mental health discipline (Pathway I)"` |
| `website` | string (url) | required | — | Program page |
| `notes` | string | optional | `""` | Caveats and data-source flags (e.g. "does not lead to professional art therapy licensure (ATCB)") |

### `credential` — glossary of professional designations (reference data)
| field | type | constraints | default | description |
|---|---|---|---|---|
| `credential_id` | enum | `atr_p`, `atr`, `atr_bc`, `atcs`, `reat`, `ce` | — | Stable id |
| `name` | string | required | — | Display name |
| `issuer` | string | required | — | Issuing body (ATCB, IEATA, NBCC/NYS, etc.) |
| `requires_clinical_masters` | bool | required | — | Whether a master's-level clinical degree is required |
| `certificates_can_lead_to` | bool | required | — | Whether catalog certificates can satisfy this credential |
| `description` | string | required | — | Requirements summary (verbatim-sourced) |
| `source_url` | string (url) | required | — | Authority page |

## 4. Tools (12)

Core-use-case mapping: **discover** → search/get/list tools; **compare** → `compare_programs`, `estimate_total_cost`, `check_evening_fit`; **state** → `save_program`, `list_saved_programs`, `remove_saved_program`. Excluded as redundant/peripheral: source sites' CRUD endpoints (applications, enrollment, payment), provider admin endpoints, and the ATCB/IEATA registration workflows — the catalog only links out to those.

1. **`search_programs`** — discover/filter. Params: `query` (text, optional), `provider_id`, `program_type[]`, `modality[]`, `max_total_cost_usd`, `max_duration_months`, `min_ce_credits`, `evening_compatible` (`yes`/`partial`/`any`, default `any`), `clinical_track` (default `false`), `credential_path[]`, `sort_by` (`total_cost_usd`, `duration_min_months`, `weekly_commitment_hours`, `relevance`; default `relevance`), `max_results` (default 20). Returns matching program summaries + applied filters + count. Errors: unknown `provider_id`/enum values.

2. **`get_program`** — full detail. Param `program_id`. Returns every field of the program plus derived `estimated_total_cost` breakdown (tuition + fees) and credential implications (`clinical_track`, `credential_path`). Errors: unknown id.

3. **`list_providers`** — discover valid provider ids. No params. Returns providers with program counts.

4. **`get_provider`** — provider detail + all its programs. Param `provider_id`.

5. **`list_credentials`** — discover credential glossary. No params. Returns all credentials.

6. **`get_credential`** — one credential's full requirements. Param `credential_id`.

7. **`compare_programs`** — side-by-side comparison. Params: `program_ids[]` (1–5). Returns a comparison table (rows = attributes) plus a summary text naming cheapest, shortest, most evening-compatible, and clinical-track outliers. Errors: >5 ids, unknown id.

8. **`estimate_total_cost`** — cost projection. Params: `program_id`, `pace` (`fastest` | `standard` | `extended`, default `standard`). Returns tuition, fees, total, effective monthly cost given duration at that pace, and pace note. Errors: `PROGRAM_COST_NOT_PUBLISHED` when neither credits×rate nor a stated total exists (e.g. App State).

9. **`check_evening_fit`** — decision support. Params: `program_id`, `weekly_hours_available` (int, >0), `evenings_only` (bool, default `true`), `max_duration_months` (float, optional), `budget_usd` (float, optional). Returns `fit` (`high`/`medium`/`low`), a reason list (schedule conflicts, weekly load, duration, budget), and up to 3 alternative `program_id` suggestions. Errors: invalid id/params.

10. **`save_program`** — wishlist state. Param `program_id`. Adds and returns full wishlist. Errors: unknown id. Duplicate add is idempotent (returns list with note).

11. **`list_saved_programs`** — verify state. No params. Returns wishlist with live program details.

12. **`remove_saved_program`** — recovery path. Param `program_id`. Removes and returns wishlist. Errors: `PROGRAM_NOT_IN_WISHLIST`.

## 5. State & Rules

- **Static catalog.** Programs/providers/credentials are read-only reference data; there is no enrollment, payment, or seat inventory (the environment is a catalog, not a booking system). Program records carry a `last_verified` date; the reference data below is verified as of the 2026 admissions cycle.
- **Clinical boundary rule.** AATA defines entry-level practice as requiring a master's degree with graduate coursework (creative process, psychological development, group therapy, art therapy assessment, psychodiagnostics, research methods, multicultural competency) plus **minimum 100 hours supervised practicum and 600 hours supervised art therapy clinical internship**; education standards are managed by **ACATE**, overseen by **CAAHEP** (source: https://arttherapy.org/becoming-art-therapist/). Therefore a catalog certificate with `clinical_track=false` **never** confers ATR/ATR-BC; programs must carry the note "does not lead to professional art therapy licensure (ATCB)" (verbatim from MECA's page: "this certificate does not lead to professional art therapy licensure"). `search_programs` defaults `clinical_track=false`, hiding the single clinical-track program (Prescott).
- **Credential rules.** ATR-P/ATR/ATR-BC/ATCS are issued by the Art Therapy Credentials Board (ATCB) and verify graduate-level education, supervised clinical experience, and (for ATR-BC) passing the national board exam (source: https://atcb.org/). REAT is IEATA's registration requiring training, education, and supervised experience per REAT standards (source: https://www.ieata.org/what-is-reat/; Adler states its EXAT meets REAT Categories B and C). CE hours maintain existing licenses and do not create new credentials. Only `credential_path` values trace to these bodies.
- **Cost derivation rule.** `total_cost_usd` = published stated total if present, else `credits × credit_cost_usd` + required recurring fees (e.g., MECA tech fee $100/e-term) + application fee when published. If neither credits×rate nor a stated total exists (`total_cost_usd=null`), `estimate_total_cost` raises `PROGRAM_COST_NOT_PUBLISHED` and displays the provider's cost-page note verbatim.
- **Evening-fit rule.** `check_evening_fit` scores: `self_paced`/`online_asynchronous` → pass schedule gate; `live_weekday_evening` → pass if `evenings_only`; `live_weekend`/`weekend_immersion`/`intensive_residency` → `partial` (requires weekend blocks); weekday-daytime `in_person_courses` → fail when `evenings_only`. Weekly load gate: fail if `weekly_commitment_hours > weekly_hours_available`. Budget gate: fail if `total_cost_usd > budget_usd`. Duration gate: fail if `duration_min_months > max_duration_months`. Fit = high (all gates pass), medium (only partial-schedule caveats), low (any hard failure). Reasons returned verbatim.
- **Temporal rules.** Admission terms and deadlines are stored per program (e.g., MECA rolling with Fall 2026 priority July 1 / final August 1; App State Spring November 1 / Fall July 1; Adler admits fall/winter/spring; Summit fixed Saturday dates Sept 19–Dec 12, 2026). No enroll-by-now enforcement, but `get_program` surfaces the nearest deadline relative to the environment's simulated "today".
- **Wishlist rules.** Single implicit user session; add/remove/list; idempotent add; removal of a non-wishlisted id errors with `PROGRAM_NOT_IN_WISHLIST`; saving an unknown id errors with `UNKNOWN_PROGRAM`.

## 6. Reference Data

### Providers (12)
`meca` Maine College of Art & Design (university; Portland, ME; accreditation `["NECHE"]`; https://online.meca.edu/graduatecertificate/art-therapy) · `husson` Husson University (university; Bangor, ME; note: NC-SARA participant; https://www.husson.edu/online/online-degrees/undergraduate-certificate-in-expressive-arts-therapy) · `meridian` Meridian University (university; Santa Monica/Petaluma, CA; `["WSCUC"]`; https://meridianuniversity.edu/public-programs/certificate-programs/expressive-arts-therapy) · `adler` Adler Graduate School (university; Richfield, MN; online; https://www.alfredadler.edu/program/post-masters-certificate-in-expressive-arts-therapy/) · `prescott` Prescott College (university; Prescott, AZ; `["CACREP (MS in Counseling)", "HLC"]`; https://prescott.edu/area-of-study/expressive-arts-therapy/) · `appstate` Appalachian State University (university; Boone, NC; R2 Carnegie; https://www.appstate.edu/academics/gradcerts/id/expressive-arts-therapy-certificate) · `salve` Salve Regina University (university; Newport, RI; https://salve.edu/academics/find-your-program/expressive-and-creative-arts-certificate) · `summit` Expressive Therapies Summit (ce_provider; Kingston, NY + virtual; `["NBCC ACEP No. 7486", "NYS SW CPE #0730"]`; https://www.expressivetherapiessummit.com/ti-cat) · `create` The CREATE Institute (institute; Toronto, ON; https://www.thecreateinstitute.org/admissions.html) · `tamalpa` Tamalpa Institute (institute; Kentfield, CA; note: CA BPPE-registered; https://tamalpa.org/professional-training/) · `aata` American Art Therapy Association (professional_association; Alexandria, VA; CE accepted by ATCB; https://arttherapy.org/aata-online-learning-academy/) · `pesi` PESI (ce_provider; Eau Claire, WI; https://www.pesi.com/category/art-therapy).

### Programs (12) — `total_cost_usd` derived where noted
| program_id | provider | type / modality / pattern | credits | credit $ | total $ | length | hours / CE | evening | clinical / credential |
|---|---|---|---|---|---|---|---|---|---|
| `meca-expressive-arts` | meca | graduate / online_async / self_paced | 12 | 720 | **8,640** (12×720; stated) | 5–10 mo | — | **yes** | no / none ("does not lead to professional art therapy licensure (ATCB)") |
| `husson-expressive-arts` | husson | undergraduate / online_async / self_paced | 9 | 448 | **4,032** | ~6–12 mo (3 courses; est.) | — | **yes** | no / none |
| `meridian-expressive-arts` | meridian | graduate / online_live / live_weekday_evening | 16 | 476 | **7,616** (stated) | 6–12 mo | — | **partial** (live video sessions; webcam required) | no / none |
| `adler-exat` | adler | post_masters / online_live / live_weekday_evening | 12–18 (P-I), 24 (P-II) | 779 | **9,348–18,696** + $194/term | ~1–2 yrs | 200h field (500h for REAT Cat C) | **partial** | no / **reat** (IEATA Categories B & C) |
| `prescott-eat` | prescott | post_masters / hybrid_online_inperson / intensive_residency | 30 | 830 | **24,900** | ~2 yrs | practicum+internship+capstone | **no** (Summer Institute residency) | **true** / **atr** & reat |
| `appstate-eat` | appstate | graduate / in_person / in_person_courses | 15 (9 req + 6 electives) | null | **null** (UNC per-credit rate) | ~1–2 yrs | — | **partial** | no / none |
| `salve-eca` | salve | graduate / hybrid_low_residency / weekend_immersion | 15 | 800 | **12,000** | 1–2 yrs | — | **partial** | no / none |
| `summit-ti-cat` | summit | continuing_ed / online_live (or in-person) / live_weekend | — | — | **1,197** (flat) | Sept 19–Dec 12, 2026 (6 Saturdays) | 30h / 30 CE | **no** | no / ce_only |
| `create-three-year` | create | professional_training / in_person (Toronto) / live_weekday_evening | — | — | **22,110** (7,370/yr × 3; intl 8,690/yr) | 3 yrs | — | **partial** | no / reat-aligned |
| `tamalpa-level2` | tamalpa | professional_training / in_person / intensive_residency | — | — | **5,000** (+$50 materials, $350 cert reg) | per level; 6 days in-person + one-on-ones | — | **no** | no / none |
| `aata-online-academy` | aata | continuing_ed / online_async / self_paced | — | — | **~20/CEU** (290+ self-study courses; member discount) | self-paced | 1+ CE per course | **yes** | no / ce_only |
| `pesi-art-therapy` | pesi | continuing_ed / online_async / self_paced | — | — | **599.99** (list 1,099.97; "Art Therapy: Creative Interventions", 6h5m) | self-paced | 6 CE | **yes** | no / ce_only |

Verified source URLs for the above: MECA (https://online.meca.edu/graduatecertificate/art-therapy), Husson (https://www.husson.edu/online/online-degrees/undergraduate-certificate-in-expressive-arts-therapy), Meridian (https://meridianuniversity.edu/public-programs/certificate-programs/expressive-arts-therapy), Adler (https://www.alfredadler.edu/program/post-masters-certificate-in-expressive-arts-therapy/, tuition https://www.alfredadler.edu/admission-aid/financial-aid/tuition/), Prescott (https://prescott.edu/area-of-study/expressive-arts-therapy/), App State (https://www.appstate.edu/academics/gradcerts/id/expressive-arts-therapy-certificate), Salve (https://salve.edu/academics/find-your-program/expressive-and-creative-arts-certificate, tuition https://salve.edu/our-mission/campus-offices-and-services/bursars-office/tuition-and-fees), Summit (https://www.expressivetherapiessummit.com/ti-cat), CREATE (https://www.thecreateinstitute.org/admissions.html), Tamalpa (https://tamalpa.org/professional-training/, https://www.bppe.ca.gov/webapplications/annualReports/2020/document/e1ff3d3c-0593-4276-9a16-8d84941b47ad), AATA (https://arttherapy.org/aata-online-learning-academy/), PESI (https://www.pesi.com/category/art-therapy).

### Credentials (6)
| id | name | issuer | clinical masters? | certificates can lead? | summary |
|---|---|---|---|---|---|
| `atr_p` | Provisional Registered Art Therapist (ATR-P®) | ATCB | yes | no | Supports individuals completing post-graduate supervision (https://atcb.org/) |
| `atr` | Registered Art Therapist (ATR℠) | ATCB | yes | no | Master's from AATA-approved/CAAHEP-accredited program + 100h practicum + 600h internship + post-grad supervised hours (https://arttherapy.org/becoming-art-therapist/, https://atcb.org/) |
| `atr_bc` | Board Certified Registered Art Therapist (ATR-BC®) | ATCB | yes | no | ATR + pass national board exam; depends on active ATR (https://atcb.org/) |
| `atcs` | Art Therapy Credentialed Supervisor (ATCS℠) | ATCB | yes | no | Recognizes qualified supervisors meeting ATCB requirements (https://atcb.org/) |
| `reat` | Registered Expressive Arts Therapist (REAT®) | IEATA | no (training-based; categories A–C) | **yes** (e.g., Adler EXAT meets Categories B & C) | Training, education, supervised experience per REAT standards; annual CE required (https://www.ieata.org/what-is-reat/, https://www.alfredadler.edu/program/post-masters-certificate-in-expressive-arts-therapy/) |
| `ce` | Continuing Education credit | NBCC / NYS / ATCB-AATCEP | no | yes (as license maintenance only) | e.g., NBCC ACEP No. 7486, NYS SW CPE #0730; ATCB content areas 1–7 (https://www.expressivetherapiessummit.com/ti-cat, https://atcb.org/atcb-authorized-art-therapy-continuing-education-aatce-provider-program/) |

## 7. Response Examples

### `search_programs` — filters: `evening_compatible=yes`, `max_total_cost_usd=9000`, `clinical_track=false`, `sort_by=total_cost_usd`
```json
{
  "count": 2,
  "filters_applied": {
    "evening_compatible": "yes", "max_total_cost_usd": 9000,
    "clinical_track": false, "sort_by": "total_cost_usd:asc"
  },
  "results": [
    {
      "program_id": "husson-expressive-arts",
      "name": "Undergraduate Certificate in Expressive Arts Therapy",
      "provider": "Husson University",
      "program_type": "undergraduate_certificate",
      "modality": "online_asynchronous",
      "total_cost_usd": 4032, "credits": 9,
      "duration_min_months": 6, "duration_max_months": 12,
      "weekly_commitment_hours": 8,
      "evening_compatible": "yes",
      "credential_path": "none", "ce_credits": 0
    },
    {
      "program_id": "meca-expressive-arts",
      "name": "Graduate Certificate in Expressive Arts Therapy",
      "provider": "Maine College of Art & Design",
      "program_type": "graduate_certificate",
      "modality": "online_asynchronous",
      "total_cost_usd": 8640, "credits": 12,
      "duration_min_months": 5, "duration_max_months": 10,
      "weekly_commitment_hours": 10,
      "evening_compatible": "yes",
      "credential_path": "none", "ce_credits": 0
    }
  ]
}
```

### `get_program` — `meca-expressive-arts` (verbatim-derived fields)
```json
{
  "program_id": "meca-expressive-arts",
  "name": "Graduate Certificate in Expressive Arts Therapy",
  "provider": { "provider_id": "meca", "name": "Maine College of Art & Design",
                "provider_type": "university", "location": "Portland, ME (fully online)",
                "accreditation": ["NECHE"], "website": "https://online.meca.edu/graduatecertificate/art-therapy" },
  "program_type": "graduate_certificate",
  "modality": "online_asynchronous",
  "meeting_pattern": "self_paced",
  "evening_compatible": "yes",
  "evening_note": "Courses are delivered asynchronously in accelerated eight-week e-terms, with five e-terms offered each year; 'the asynchronous online format allows you to complete coursework when it fits your schedule.'",
  "credits": 12, "credit_cost_usd": 720.0, "total_cost_usd": 8640.0,
  "fees": [ {"name": "Application fee", "amount_usd": 70.0},
            {"name": "Technology fee", "amount_usd": 100.0, "frequency": "per e-term"} ],
  "duration_min_months": 5, "duration_max_months": 10,
  "total_hours": null, "ce_credits": 0, "weekly_commitment_hours": 10,
  "clinical_track": false, "credential_path": "none",
  "start_dates": [
    {"term": "Fall 2026", "deadline_note": "Priority July 1, 2026; FINAL August 1, 2026"},
    {"term": "Spring 2027", "deadline_note": "Priority December 1, 2026"} ],
  "admission_requirements": ["Online application ($70)", "Personal statement (max 750 words)",
      "Two professional references", "Résumé or CV", "Transcripts; cumulative GPA 3.0 or higher",
      "No GRE required"],
  "website": "https://online.meca.edu/graduatecertificate/art-therapy",
  "notes": "Four courses (one core + three electives). Does not lead to professional art therapy licensure (ATCB). Credits may transfer into the online MA in Education. Verified from provider page, 2026 cycle."
}
```

### `compare_programs` — `["husson-expressive-arts", "meridian-expressive-arts", "summit-ti-cat"]`
```json
{
  "programs": ["husson-expressive-arts", "meridian-expressive-arts", "summit-ti-cat"],
  "table": {
    "Provider": ["Husson University", "Meridian University", "Expressive Therapies Summit"],
    "Type": ["undergraduate_certificate", "graduate_certificate", "continuing_education"],
    "Modality": ["online_asynchronous", "online_live", "online_live / in-person"],
    "Credits": [9, 16, null],
    "Total cost (USD)": [4032, 7616, 1197],
    "Length": ["6–12 months", "6–12 months", "Sept 19–Dec 12, 2026 (6 Saturdays)"],
    "CE hours": [0, 0, 30],
    "Evening compatible": ["yes", "partial", "no"],
    "Credential path": ["none", "none", "ce_only"]
  },
  "summary": "Cheapest: summit-ti-cat ($1,197). Shortest calendar span: summit-ti-cat (12 weeks). Most evening-friendly: husson-expressive-arts (fully self-paced). Note: summit-ti-cat requires Saturday daytime sessions and is CE-only."
}
```

### `estimate_total_cost` — `meridian-expressive-arts`, `pace=standard`
```json
{
  "program_id": "meridian-expressive-arts",
  "pace": "standard",
  "tuition_usd": 7616.0, "fees_usd": 50.0,
  "estimated_total_usd": 7666.0,
  "duration_months": 12,
  "effective_monthly_usd": 638.83,
  "pace_note": "6 months at 8 credits/quarter (fastest) or 12 months at 4 credits/quarter (standard). Source: meridianuniversity.edu"
}
```
Error case: `estimate_total_cost(appstate-eat)` → `{"error": "PROGRAM_COST_NOT_PUBLISHED", "message": "Tuition is set by the UNC system per-credit rate; see https://www.appstate.edu/costs/."}`

### `check_evening_fit` — `summit-ti-cat`, `weekly_hours_available=8`, `evenings_only=true`, `max_duration_months=6`, `budget_usd=2000`
```json
{
  "program_id": "summit-ti-cat",
  "fit": "low",
  "reasons": [
    "Schedule conflict: required live sessions are Saturdays (daytime), not evenings.",
    "Duration OK: 12-week span within 6-month limit.",
    "Budget OK: $1,197 within $2,000 budget."
  ],
  "alternatives": [
    {"program_id": "aata-online-academy", "fit": "high", "reason": "Self-paced CE courses (~$20/CEU) fit evenings and budget."},
    {"program_id": "meca-expressive-arts", "fit": "high", "reason": "Asynchronous 8-week e-terms; $8,640 total."}
  ]
}
```

### Wishlist state tools
`save_program(meca-expressive-arts)` → `{"saved": ["meca-expressive-arts"], "note": "Added to wishlist."}` (repeat call → `{"saved": ["meca-expressive-arts"], "note": "Already in wishlist (no change)."}`)
`list_saved_programs()` → `{"saved": [{"program_id": "meca-expressive-arts", "name": "Graduate Certificate in Expressive Arts Therapy", "provider": "Maine College of Art & Design", "total_cost_usd": 8640, "evening_compatible": "yes", "clinical_track": false}]}`
`remove_saved_program(meca-expressive-arts)` → `{"saved": [], "note": "Removed from wishlist."}`; removing an absent id → `{"error": "PROGRAM_NOT_IN_WISHLIST", "program_id": "meca-expressive-arts"}`

### `get_credential` — `atr`
```json
{
  "credential_id": "atr",
  "name": "Registered Art Therapist (ATR)",
  "issuer": "Art Therapy Credentials Board (ATCB)",
  "requires_clinical_masters": true,
  "certificates_can_lead_to": false,
  "description": "Requires a master's degree from an AATA-approved/CAAHEP-accredited art therapy program, graduate coursework (creative process, psychological development, group therapy, art therapy assessment, psychodiagnostics, research methods, multicultural competency), minimum 100 hours supervised practicum and 600 hours supervised clinical internship, plus post-graduate supervised experience per ATCB. Catalog certificates are non-clinical and do not satisfy ATR requirements.",
  "source_url": "https://atcb.org/"
}
```