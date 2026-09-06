# NYC CHW Program Research Environment

## 1. Direction
A web-research environment in which a user researches and compares two real New York City community health worker (CHW) training programs — **LaGuardia Community College's Community Health Worker Certificate Training Program** and **Columbia University's free 8-week hybrid InTOuCH program** — by searching the web, reading program/event pages, checking schedules and application requirements, and submitting applications. This is the first environment generated; it opens the **health-workforce / adult-education research** domain with a faithful reproduction of the two programs' real public web presence.

## 2. Overview
The environment simulates the public web corpus an NYC resident would encounter while deciding where to train as a CHW. It contains two "live" programs (entities of type `program`), each with cohorts and info-session events carrying real-world dates, plus context pages (NYC/NYS certification policy, career/salary data, the CHW Core Consensus (C3) competencies, employer lists). The user's research flow is: **search → open pages → compare → register for an info session (LaGuardia prerequisite) → submit an application → check status**. The two programs are deliberately contrasted:
- **LaGuardia** (`laguardia-chw-certificate`): free (HRSA-funded, full-tuition scholarships + up to $2,500 in stipends), 4 months, **in-person evening/weekend** classes, 3 college-level courses (176 hrs) + a **125-hour paid internship**, up to 9 college credits, certificate of completion; apply only after attending a virtual info session, then pass a reading/writing/computer assessment and interview.
- **Columbia** (`columbia-intouch`): **free**, 8 weeks, **hybrid** (first 6 weeks via Zoom, last 2 weeks in person at Columbia's Manhattanville campus), Tue–Thu 10:00 am–1:00 pm, certificate of completion; direct online application; accepts trainees each fall and spring.

The simulated "today" is **January 5, 2027**, chosen so both programs have an open application window (Columbia deadline Jan 15; LaGuardia info sessions Feb 1/Feb 8, classes begin Mar 1), following the real recurring cadence documented below.

## 3. Entities
Only entities needed by the core use cases (discover → compare → register → apply → verify).

### 3.1 `program`
Two rows, one per program. Purpose: the primary comparison object.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `program_id` | str enum | `laguardia-chw-certificate` \| `columbia-intouch` | — | Primary key |
| `name` | str | non-empty | — | "Community Health Worker Certificate Training Program" / "InTOuCH Community Health Worker Training Program" |
| `institution` | str | — | — | "LaGuardia Community College (CUNY)" / "Columbia University" |
| `provider` | str | — | — | "Division of Adult and Continuing Education" / "Columbia Center for Community Health (InTOuCH)" |
| `cost` | str | — | — | "Free — full-tuition scholarship (HRSA-funded)" / "Free" |
| `stipend` | str, nullable | — | null | LaGuardia: "Up to $2,500 in total stipends"; Columbia: none documented |
| `duration` | str | — | — | "4 months" / "8 weeks" |
| `format` | str | — | — | "In-person evening & weekend classes" / "Hybrid: 6 weeks via Zoom, 2 weeks in person" |
| `instruction_hours` | int, nullable | — | null | LaGuardia: 176 (96+48+32); Columbia: not published → null |
| `internship` | str, nullable | — | null | LaGuardia: "125-hour paid internship at a healthcare agency"; Columbia: none documented |
| `credits` | str, nullable | — | null | LaGuardia: "Up to 9 credits toward Human Services AS degree"; Columbia: null |
| `credential` | str | — | — | "LaGuardia certificate of completion" / "InTOuCH certificate of completion; graduates are certified as CHWs" |
| `location` | str | — | — | "LaGuardia Community College, Long Island City, Queens" / "In person: Columbia Center for Community Health, New York, NY 10027 (Manhattanville)" |
| `contact_email` | str | email | — | `LAG.CHWTraining@lagcc.cuny.edu` / `ccch@columbia.edu` |
| `contact_phone` | str | — | — | "(718) 730-7708" / "(212) 853-1147" |
| `eligibility` | list[str] | — | — | See §6.1 |
| `application_steps` | list[str] | — | — | See §6.2 |
| `outcome_employers` | list[str] | — | — | LaGuardia grads hired at: Bronx Lebanon Hospital Center, Mount Sinai Hospital, City Health Works, Iora Health; regional top employers in §6.4 |

Sources: laguardia.edu CHW page (verbatim, extracted), opportunitynycha.org event pages (verbatim, extracted), communityhealth.columbia.edu pages (snippets), neighbors.columbia.edu, laguardia.edu HRSA grant news.

### 3.2 `cohort`
Purpose: schedule/application-window facts ("checking schedules").

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `cohort_id` | str | unique | — | e.g., `lag-fall-2026`, `col-spring-2027` |
| `program_id` | str FK | must exist | — | Owning program |
| `term` | str | "Spring"\|"Summer"\|"Fall" + year | — | e.g., "Spring 2027" |
| `application_opens` | date, nullable | — | null | When applications open |
| `application_deadline` | datetime | — | — | 5:00 PM ET when documented |
| `info_sessions` | list[event_id] | FK events | — | LaGuardia info sessions tied to cohort |
| `training_start` | date | — | — | e.g., 2027-03-01 |
| `training_end` | date | — | — | e.g., 2027-06-30 |
| `days_of_week` | list[str] | subset of Mon–Sun | — | LaGuardia: ["Mon","Tue","Wed","Thu","Sat"]-style evening/weekend; Columbia: ["Tue","Wed","Thu"] |
| `class_time` | str | — | — | LaGuardia: "Evenings (e.g., 6:00–9:00 pm) + Saturdays"; Columbia: "10:00 am–1:00 pm" |
| `online_weeks` | int, default 0 | ≥0 | 0 | Columbia: 6; LaGuardia: 0 |
| `inperson_weeks` | int, default 0 | ≥0 | 0 | Columbia: 2; LaGuardia: whole program |
| `location_note` | str | — | — | Zoom + Manhattanville campus / LaGuardia campus |
| `internship_note` | str, nullable | — | null | LaGuardia: 125-hr paid internship after course |
| `status` | str enum | `open`\|`full`\|`in_progress`\|`completed` | `open` | Lifecycle state |

Reference cohorts (verbatim historical + extrapolated from the documented recurring pattern):
- LaGuardia: **Spring 2023** classes begin Mar 1, 2023 (opportunitynycha.org, verbatim); info sessions Feb 1 (10 am & 6 pm) and Feb 8 (12 pm & 4 pm), 2023 (verbatim). **Summer 2025**: info session Jun 17, 2025; classes start Aug 4, 2025 (REES, verbatim). **Fall 2025**: classes Sep 2025–Feb 2026 (LaGuardia CE Fall catalog, verbatim snippet). **Fall 2026**: info session Aug 25, 2026 (laguardia.ce.cuny.edu listing, verbatim). **Spring 2027** (active): info sessions Feb 1 & Feb 8, 2027; classes begin Mar 1, 2027 (extrapolated from the Mar 1 / Feb 1-8 pattern above).
- Columbia InTOuCH: **Spring 2023**: deadline Feb 10, 2023 (neighbors.columbia.edu, verbatim). **Fall 2024**: applications close Jul 26, 2024 (VIP Community Services Facebook, verbatim). **Spring 2025**: deadline Jan 15, 2025 5:00 PM; training Apr 8–May 29, 2025, Tue/Wed/Thu evenings (neighbors.columbia.edu, verbatim). **Fall 2026 (21st cohort)**: graduation ceremony Jul 30, 2026 (neighbors.columbia.edu, verbatim). **Spring 2027** (active): deadline Jan 15, 2027 5:00 PM; training Apr 6–May 27, 2027, Tue/Wed/Thu 10:00 am–1:00 pm (extrapolated from the Jan 15 / Apr–May pattern above).

### 3.3 `event` (info sessions)
Purpose: LaGuardia's "attend an info session before applying" prerequisite; Columbia deadline reminders.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `event_id` | str | unique | — | e.g., `lag-isfeb1-10am-2027` |
| `program_id` | str FK | — | — | Owner |
| `title` | str | — | — | e.g., "LaGuardia HRSA-CHW Info Session" |
| `datetime` | datetime | — | — | e.g., 2027-02-01 10:00 ET |
| `format` | str | "Virtual via Zoom"\|"In-person" | "Virtual via Zoom" | LaGuardia info sessions are virtual |
| `rsvp_url` | str | — | — | Simulated registration URL (real 2023 links used the pattern `registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=…`) |
| `capacity` | int, nullable | >0 | null | null = unlimited |
| `status` | str enum | `open`\|`full`\|`passed` | `open` | Full → registration rejected |

### 3.4 `applicant`
Purpose: the person applying.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `applicant_id` | str | unique | — | Generated |
| `full_name` | str | non-empty | — | — |
| `email` | str | email format | — | — |
| `phone` | str, optional | — | "" | — |
| `age_18_plus` | bool | required | false | Eligibility: 18+ |
| `nyc_resident` | bool | required | false | LaGuardia: NYC resident |
| `work_authorization` | str enum | `citizen`\|`permanent_resident`\|`authorized`\|`none` | — | LaGuardia: US citizen/permanent resident/authorized to work; Columbia: n/a |
| `education` | str enum | `high_school_diploma`\|`ged`\|`some_college`\|`degree`\|`work_experience_only` | — | Columbia accepts "several years of community work experience" in lieu of diploma |
| `covid_vaccinated` | bool | required | false | Both programs list full vaccination (historical listings) |
| `computer_access` | bool | required | false | LaGuardia requirement |
| `availability_evenings_weekends` | bool | required | false | LaGuardia: min 16 hrs/week, 3–4 weekday evenings + Saturdays |
| `community_ties` | str, optional | — | "" | Columbia: "strong ties to the community" narrative |
| `no_sensory_impairment` | bool, optional | — | true | Columbia: "no hearing, visual, or memory impairment" |

### 3.5 `application`
Purpose: core state advanced by `submit_application`; checked by `check_application_status`.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `application_id` | str | unique, format `APP-…` | — | Generated on submit |
| `program_id` | str FK | must exist | — | Target program |
| `cohort_id` | str FK, nullable | must belong to program | null | Target cohort if selected |
| `applicant_id` | str FK | must exist | — | Owner |
| `status` | str enum | `submitted`\|`assessment_required`\|`under_review`\|`interview_scheduled`\|`accepted`\|`waitlisted`\|`rejected` | `submitted` | State machine §5 |
| `submitted_at` | datetime | — | now | — |
| `materials` | dict | keys: `resume`, `essay` | {} | Resume + statement; Columbia application includes commitment confirmation |
| `assessment_result` | str nullable | `passed`\|`failed`\|null | null | LaGuardia reading/writing/computer assessment |
| `interview_at` | datetime, nullable | — | null | LaGuardia interview; Columbia decision |
| `decision` | str nullable | `accepted`\|`waitlisted`\|`rejected`\|null | null | Final decision |
| `decision_at` | datetime, nullable | — | null | — |

### 3.6 `web_page` (search corpus)
Purpose: the browsable web the tools operate on. Each page has `page_id`, `url`, `title`, `page_type` (`program` | `event` | `news` | `context` | `career` | `policy`), `content_markdown`, `program_id` (nullable), `events` (embedded event listing, nullable), `related_links`. ~16 pages (§6.6), with real URLs and content reproduced from the sources cited.

## 4. Tools
8 tools (≤30). Naming is snake_case. Every tool either discovers an identifier, advances state, verifies an effect, or recovers.

| # | Tool | Core use case | Parameters | Behavior / Return | Errors |
|---|---|---|---|---|---|
| 1 | `search_web` | Discover URLs, page ids, event ids, cohort ids | `query: str`; `max_results: int = 10` | Simulated search engine over the corpus; returns ranked results (title, url, snippet, source_domain, date), modeled on the real snippets collected during research | `EMPTY_QUERY` |
| 2 | `open_page` | Read program details, requirements, schedules, events | `url: str` | Returns rendered page: title, page_type, content markdown, structured `program`/`events` when applicable, related_links | `UNKNOWN_URL` |
| 3 | `get_requirements` | "Checking application requirements" | `program_id: str` | Returns structured eligibility checklist, materials, application steps, deadline notes for the program (all values from §6.1/§6.2) | `INVALID_PROGRAM` |
| 4 | `view_schedule` | "Checking schedules" | `program_id: str`; `cohort_id: str = "next"` | Returns cohort schedule object: term, key dates, days/times, format phases (online vs in-person weeks), location, internship note; accepts `"next"` (default) or explicit cohort_id | `INVALID_PROGRAM`, `UNKNOWN_COHORT` |
| 5 | `compare_programs` | "Deciding which to apply to" | `program_a: str`; `program_b: str = "columbia-intouch"` | Side-by-side table across dimensions (cost, duration, format, schedule, eligibility, internship, credits, credential, application process, deadline status) + one-paragraph summary | `INVALID_PROGRAM` |
| 6 | `register_for_event` | LaGuardia prerequisite path | `event_id: str`; `name: str`; `email: str` | Validates event is open/future; creates RSVP; returns confirmation + next steps (attend info session → apply). Records RSVP so LaGuardia application prerequisite is satisfied | `UNKNOWN_EVENT`, `EVENT_FULL`, `EVENT_PASSED` |
| 7 | `submit_application` | Advance core state (apply) | `program_id: str`; `application: dict` (applicant fields + materials + cohort_id optional) | Validates eligibility vs program rules and program-specific prerequisites (LaGuardia requires prior info-session RSVP; Columbia requires schedule-commitment confirmation); creates `application`; returns application_id, status, next steps | `INVALID_PROGRAM`, `INVALID_APPLICANT`, `MISSING_PREREQUISITE`, `ELIGIBILITY_FAILED` (with failed requirements), `APPLICATION_CLOSED`, `PAST_DEADLINE` |
| 8 | `check_application_status` | Verify effect / recovery | `application_id: str` | Returns current status, timeline of state transitions, next steps; recovery guidance if a step failed (e.g., assessment scheduling, decision timeline) | `INVALID_APPLICATION_ID` |

**Excluded as redundant/peripheral** (present in the real sources but not modeled): NYCHA Opportunity Connect self-service RSVP portal mechanics (selfserve.nycha.info login, "Manage Your Account" steps), CUNYfirst/Brightspace student portals, xenegrade course-display CRUD, calendar-subscribe links, social-media posts, the full HRSA grantee reporting API, and a full CRUD matrix on applications (no update/delete/withdraw endpoints — status checks + re-application next cycle cover recovery).

## 5. State & Rules
- **Cohort lifecycle**: `open → full → in_progress → completed`. `submit_application` only succeeds while the cohort's `status = open` and before `application_deadline`. After deadline: `PAST_DEADLINE` (Columbia deadline is 5:00 PM ET on deadline date; LaGuardia application closes after its last info session + assessment/interview window before class start).
- **LaGuardia prerequisite rule (cross-entity)**: an application to `laguardia-chw-certificate` is rejected with `MISSING_PREREQUISITE` unless the applicant has a confirmed RSVP for one of the cohort's info sessions. The RSVP must be for an event that belongs to the same cohort window. Recovery: register for an upcoming info session (or next cycle).
- **LaGuardia assessment & interview sequence**: after submission, status becomes `assessment_required` (reading, writing, and computer assessment; passing score required), then `interview_scheduled`, then decision. The environment simulates the assessment result and interview date as state transitions advanced deterministically (e.g., on `check_application_status` after the assessment date passes) — mirroring the real "passing score on a reading, writing, and computer assessment" and "interviewed by a staff person" steps.
- **Columbia eligibility rules**: 18+; "strong ties to the community"; high school diploma, GED, or several years of community work experience; no hearing, visual, or memory impairment; must confirm ability to commit to Tue–Wed–Thu 10:00 am–1:00 pm for all 8 weeks. Applications accepted each fall and spring.
- **Application state machine**: `submitted → assessment_required (LaGuardia only) → under_review → interview_scheduled (LaGuardia) → accepted | waitlisted | rejected`. Transitions are one-way; `accepted` reserves a seat in the cohort; `rejected`/`waitlisted` allow re-application in a future cycle.
- **Temporal rules**: all deadlines at 5:00 PM ET where documented; info-session RSVP closes at event start or when full; Columbia decision notification ~2–4 weeks after deadline (pattern: spring deadline mid-Jan, training begins early April).
- **Context rule (policy fact conveyed by pages)**: New York State has **no certification or licensure requirement** for CHWs; training programs issue certificates of completion, which many employers require. Both programs' certificates are "certificates of completion" (NASHp; NYHealth Foundation; chwregistry.com).
- **One active application per applicant per program**; duplicates rejected with `APPLICATION_CLOSED`/`ALREADY_APPLIED`.

## 6. Reference Data
Shipped lookup tables (10–20 entries each where sensible).

### 6.1 Eligibility checklists
**LaGuardia** (source: opportunitynycha.org REES listings + laguardia.edu): 18+; NYC resident and legally authorized to work in the US (US citizen or permanent resident per HRSA listing); high school diploma, GED, or equivalent; passing score on reading, writing, and computer assessment; available 3–4 weekday evenings + Saturdays, min 16 hrs/week; COVID-19 vaccinated; access to computer/laptop; seeking full-time employment in healthcare.

**Columbia InTOuCH** (source: communityhealth.columbia.edu + neighbors.columbia.edu): at least 18 years of age; fully vaccinated against COVID-19; strong ties to the community; high school diploma, GED, or several years of community work experience; no hearing, visual, or memory impairment; able to commit to Tue/Wed/Thu 10:00 am–1:00 pm for all 8 weeks.

### 6.2 Application steps
**LaGuardia**: (1) attend a virtual info session (required; register via links/RSVP); (2) complete the online application; (3) take reading/writing/computer assessment; (4) be interviewed by program staff; (5) class start + 125-hour paid internship (source: opportunitynycha.org, LaGuardia CE Fall catalog snippet "RSVP to attend an info session and complete online application · Be interviewed by a staff person").
**Columbia**: (1) apply online via the program page ("The InTOuCH program accepts community health worker trainees each fall and spring. Apply now"); (2) confirm schedule commitment; (3) decision; (4) 8-week training, first 6 weeks Zoom, last 2 weeks in person.

### 6.3 CHW Core Consensus (C3) competencies — 11 entries (source: c3council.org/roles-competencies; chwtraining.org "11 C3 Core Skills"; ASTHO)
1. Outreach and community engagement; 2. Communication skills (active listening, plain language, written documentation); 3. Advocacy; 4. Community and personal health knowledge; 5. Health systems navigation and care coordination; 6. Case management; 7. Documentation and data collection; 8. Coaching and social support; 9. Capacity building; 10. Home visiting; 11. Professional conduct and ethics.

### 6.4 Career profile (sources: bls.gov, laguardia.edu Emsi report, indeed.com, handshake.com)
| Metric | Value | Source |
|---|---|---|
| US median annual wage (May 2024) | $51,030 | BLS OOH |
| Lowest 10% / highest 10% (2024) | $37,930 / above $70k | BLS OOH |
| NYC average hourly wage | $23.80 (range $18.90–$29.99) | Indeed NYC |
| NYC median annual wage | ~$52,000 | Handshake |
| LaGuardia regional median wage (2017) | $18.87/hr; projected growth 12.2% | LaGuardia page, Emsi |

### 6.5 Employers & partners (source: laguardia.edu CHW page)
Top regional job-posting employers: United Health Group, Montefiore Foundation, The Institute for Family Health, Columbia University, Montefiore Medical Center. Hiring industries: local government; individual and family services; children and youth services; general medical and surgical hospitals; outpatient mental health and substance abuse centers. LaGuardia partners (10): AARP, Alzheimer's Association, American Diabetes Association, Bronx Health Link, BronxCare, Oak Street Health, Grameen PrimaCare, iPro, Mount Sinai, NYC Poison Control.

### 6.6 Search corpus — 16 pages with real URLs
1. LaGuardia CHW Certificate Training Program (`laguardia.edu/ce/career-skills-training/community-health-worker-certificate-training-program/`, program)
2. Columbia Become a Community Health Worker (`communityhealth.columbia.edu/content/become-community-health-worker-0`, program)
3. Columbia InTOuCH overview (`communityhealth.columbia.edu/content/intouch-0`, program)
4. Columbia How to Become a CHW (`communityhealth.columbia.edu/content/how-become-community-health-worker`, context)
5. LaGuardia HRSA-CHW Info Session (`opportunitynycha.org/events/laguardia-hrsa-chw-info-session/`, event)
6. LaGuardia Community College CHW Training (`opportunitynycha.org/events/laguardia-community-college-community-health-worker-training/`, event)
7. InTOuCH Spring Training Application (`neighbors.columbia.edu/events/deadline-intouch-community-health-program-spring-training-application-0`, event)
8. LaGuardia $3M HRSA grant news (`laguardia.edu/news/...-3-million-grant-for-community-health-worker-training/`, news)
9. Ten Years In: InTOuCH becomes national model (`neighbors.columbia.edu/news/ten-years-how-...`, news)
10. NY State CHW policy (NASHp) (`nashp.org/state-tracker/state-community-health-worker-policies/new-york/`, policy)
11. NYHealth Foundation CHW fact sheet (`nyhealthfoundation.org/resource/fact-sheet-community-health-workers-in-new-york-state/`, policy)
12. BLS Community Health Workers OOH (`bls.gov/ooh/community-and-social-service/community-health-workers.htm`, career)
13. BLS OES 21-1094 (`bls.gov/oes/2023/may/oes211094.htm`, career)
14. NYC BH-CHW Apprenticeship (`mentalhealth.cityofnewyork.us/bh-chw-apprenticeship`, context)
15. LaGuardia CE info-session search listing (`laguardia.ce.cuny.edu/searchResults.cfm`, events)
16. C3 Council Roles & Competencies (`c3council.org/roles-competencies`, policy)

### 6.7 Contacts (source: pages above)
`LAG.CHWTraining@lagcc.cuny.edu`, (718) 730-7708 (LaGuardia CHW); `bhart@lagcc.cuny.edu`, (718) 730-7616 (LaGuardia ELL CHW track, CUNY catalog); `ccch@columbia.edu`, (212) 853-1147 (Columbia InTOuCH); NYCHA REES hotline (718) 289-8100; program office at 10027 (Columbia) / Long Island City, Queens (LaGuardia).

## 7. Response Examples
**Verbatim page content** (from real sources; these are the environment's page bodies).

*LaGuardia program page* (extracted verbatim from laguardia.edu):
> "The Community Health Worker Certificate Training Program offers up to 9 credits towards a degree in Human Services at LaGuardia." … "3 college level courses: Foundations for Community Health Workers (96 hours), Health and Wellness (48 hours), Public Health (32 hours)" … "125-hour internship" … "To apply to the Community Health Worker Certificate Training Program contact LAG.CHWTraining@lagcc.cuny.edu or (718) 730-7708." … "The projected regional employment growth through 2022 for CHWs is 12.2%. The median regional wage is $18.87."

*NYCHA/REES LaGuardia event page* (extracted verbatim from opportunitynycha.org):
> "Classes begin: March 1, 2023" … "125-hour paid internship at a healthcare agency after the course" … "Be 18 years or older; Be a New York City resident and legally authorized to work in the United States; Have a High School Diploma or equivalent; Be available to study a minimum of 16 hours per week evenings and weekends and complete 125-hour internship; Be COVID-19 vaccinated; Have access to computer or laptop" … "To apply, you must first attend one of these virtual information sessions for this course."

*Columbia page* (verbatim snippets from communityhealth.columbia.edu; page is bot-protected so full body is reconstructed from these plus the program details above):
> "The training is free. The eight-week program follows a hybrid model. The first six weeks are held via Zoom, and the last two weeks are held in person at Columbia's Center for Community Health." … "Accepted applicants must be able to commit to the training schedule of Tuesday, Wednesday, and Thursday from 10:00 am to 1:00 pm for the entire eight weeks." … "Strong ties to the community · High school diploma, GED, or several years of community work experience · No hearing, visual, or memory impairment." … "The InTOuCH program accepts community health worker trainees each fall and spring."

**Tool output contracts** (environment-defined shapes):

`search_web` →
```json
{
  "query": "community health worker certificate program NYC free",
  "result_count": 2,
  "results": [
    {"rank": 1, "title": "Community Health Worker Certificate Training Program – LaGuardia Community College",
     "url": "https://www.laguardia.edu/ce/career-skills-training/community-health-worker-certificate-training-program/",
     "snippet": "The Community Health Worker Certificate Training Program offers up to 9 credits towards a degree in Human Services at LaGuardia.",
     "source_domain": "laguardia.edu", "date": null},
    {"rank": 2, "title": "Become a Community Health Worker",
     "url": "https://communityhealth.columbia.edu/content/become-community-health-worker-0",
     "snippet": "The training is free. The eight-week program follows a hybrid model.",
     "source_domain": "communityhealth.columbia.edu", "date": null}
  ]
}
```

`get_requirements("laguardia-chw-certificate")` →
```json
{
  "program_id": "laguardia-chw-certificate",
  "eligibility": [
    {"requirement": "Be 18 years or older", "verified": true},
    {"requirement": "Be a New York City resident and legally authorized to work in the United States", "verified": true},
    {"requirement": "Have a High School Diploma or equivalent", "verified": true},
    {"requirement": "Be available to study a minimum of 16 hours per week evenings and weekends", "verified": true},
    {"requirement": "Be COVID-19 vaccinated", "verified": true},
    {"requirement": "Have access to a computer or laptop", "verified": true}
  ],
  "materials": ["Online application", "Reading, writing, and computer assessment (passing score)", "Staff interview"],
  "application_steps": ["Attend a virtual information session (required before applying)", "Complete the online application", "Pass the assessment", "Interview with program staff", "Start classes"],
  "deadline_note": "Applications close after the final info session and before classes begin (Spring 2027 cohort: classes begin March 1, 2027)."
}
```

`view_schedule("columbia-intouch")` →
```json
{
  "program_id": "columbia-intouch",
  "cohort": {"cohort_id": "col-spring-2027", "term": "Spring 2027",
             "application_deadline": "2027-01-15T17:00:00-05:00",
             "training_start": "2027-04-06", "training_end": "2027-05-27"},
  "weekly_schedule": {"days": ["Tue", "Wed", "Thu"], "time": "10:00 am - 1:00 pm"},
  "format": {"online_weeks": 6, "inperson_weeks": 2,
             "note": "First six weeks via Zoom; last two weeks in person at Columbia's Center for Community Health, New York, NY 10027 (Manhattanville)"},
  "internship": null,
  "key_dates": ["Application deadline: January 15, 2027 at 5:00 PM",
                "Training: April 6 - May 27, 2027 (Tue/Wed/Thu)"]
}
```

`compare_programs("laguardia-chw-certificate", "columbia-intouch")` →
```json
{
  "compared": ["laguardia-chw-certificate", "columbia-intouch"],
  "dimensions": [
    {"dimension": "Cost", "a": "Free (HRSA-funded; up to $2,500 in stipends)", "b": "Free"},
    {"dimension": "Duration", "a": "4 months", "b": "8 weeks"},
    {"dimension": "Format", "a": "In-person evening/weekend", "b": "Hybrid: 6 weeks Zoom, 2 weeks in person"},
    {"dimension": "Schedule", "a": "3-4 weekday evenings + Saturdays (min 16 hrs/wk)", "b": "Tue-Wed-Thu, 10:00 am - 1:00 pm"},
    {"dimension": "Internship", "a": "125-hour paid internship", "b": "None documented (2 weeks in-person clinical skills training)"},
    {"dimension": "College credits", "a": "Up to 9 credits toward Human Services AS", "b": "Not documented"},
    {"dimension": "Application", "a": "Info session + assessment + interview", "b": "Online application (fall & spring cycles)"}
  ],
  "summary": "LaGuardia is longer, in-person, and includes a paid internship and college credits, but requires info-session attendance, an assessment, and an interview. Columbia is shorter and hybrid with a daytime schedule, but requires a firm 8-week Tue-Thu 10-1 commitment and strong community ties."
}
```

`register_for_event("lag-isfeb1-10am-2027", "Maria Rivera", "maria.r@example.com")` →
```json
{
  "event_id": "lag-isfeb1-10am-2027",
  "registration_id": "REG-2027-0001",
  "status": "confirmed",
  "confirmation_message": "You are registered for LaGuardia HRSA-CHW Info Session on February 1, 2027 at 10:00 am (Virtual via Zoom).",
  "next_steps": ["Attend the info session", "Complete the online application (link provided at the end of the session)", "Schedule your reading/writing/computer assessment"]
}
```

`submit_application("laguardia-chw-certificate", {...})` →
```json
{
  "application_id": "APP-2027-0001",
  "program_id": "laguardia-chw-certificate",
  "cohort_id": "lag-spring-2027",
  "status": "submitted",
  "submitted_at": "2027-01-05T14:22:00-05:00",
  "next_steps": ["Complete the reading, writing, and computer assessment", "Await interview invitation"],
  "validation": {"passed": true, "prerequisite": {"info_session_rsvp": "REG-2027-0001", "satisfied": true}}
}
```

`check_application_status("APP-2027-0001")` →
```json
{
  "application_id": "APP-2027-0001",
  "program_id": "laguardia-chw-certificate",
  "applicant_name": "Maria Rivera",
  "status": "interview_scheduled",
  "timeline": [
    {"date": "2027-01-05", "status": "submitted", "note": "Application received"},
    {"date": "2027-01-12", "status": "assessment_required", "note": "Reading, writing, and computer assessment — passed"},
    {"date": "2027-01-19", "status": "interview_scheduled", "note": "Interview with program staff on 2027-01-26"}
  ],
  "next_steps": ["Attend interview on January 26, 2027", "Decision expected before classes begin March 1, 2027"]
}
```