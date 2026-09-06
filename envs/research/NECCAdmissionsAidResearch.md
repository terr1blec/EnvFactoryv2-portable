# Web Research Environment: "Northeast Community College Admissions & Financial Aid Research" (NECC Research)

## 1. Direction

A web-research environment (browser + phone) where a user ("Steven") researches Northeast Community College's diesel/ag programs — Diesel Technology AAS (Truck & Ag concentrations), Mechanized Agriculture AAS, and the Ag Diesel Apprenticeship — compares curriculum, cost, and dealer hiring ties; pulls admission/placement-testing requirements; accesses the FAFSA/studentaid.gov site with its tax-document checklist; and confirms/submits applications for the NECC financial-aid pages and the Nebraska Career Scholarship. This fills the "prospective-student research pipeline" gap: no existing environment covers college program comparison plus aid application.

## 2. Overview

The environment reproduces, as a closed, faithful snapshot of the live web, the real pages a Nebraska prospective student would visit:
- **NECC program pages** (northeast.edu/degrees-and-programs/…): Diesel Technology AAS (Ag 71.5 credits / Truck 73.5 credits, 2 years, 1,000+ lab hours, 360-hour summer internship, dealer advisory committee), Mechanized Agriculture AAS (67–68 credits), Ag Diesel Apprenticeship ("Earn as you Learn," 403 classroom hours + ~2.5 years OJT, $17–$20/hr).
- **NECC admissions** (enrollment steps, transcripts, ACT/SAT/MAP/ACCUPLACER placement) and **Testing Center** (Remote ACCUPLACER rules).
- **NECC costs & aid**: Tuition & Fees (2025-26 and 2026-27 rates + Cost of Attendance budgets), FAFSA Application page (NECC school code 002556), Nebraska Career Scholarship page (up to $5,000/yr, application window Oct 1 2025 → priority Feb 1 2026 → final Sep 15 2026), Tools & Supplies (Diesel tool list $8,000–$11,500, tool vendors).
- **studentaid.gov**: the FAFSA® Checklist article (the tax-document/asset checklist).
- **Application destinations**: the free admission application (northeast.elluciancrmrecruit.com) and the NECC scholarship application (located in My Northeast, per the scholarship page).

Core resources: `Program`, `Course`, `DealerPartner` (advisory-committee hiring ties), `CostOfAttendance`, `ToolRequirement`, `Vendor`, `Scholarship`, `Deadline`, `Contact` (phone lines), `Page`, and `Application`. A browser tool surface (`navigate`, `web_search`, `read_page`, `list_links`, `follow_link`, `go_back`, `open_document`, `get_deadlines`, `compare_programs`) plus a phone surface (`call_phone`, `send_text`) and application tools (`open_application`, `fill_form_field`, `submit_application`) let Steven complete the whole research + application flow.

---

## 3. Entities

All fields below trace to the cited source pages. No field is invented.

### Page
Purpose: a reproduced web page in the closed site map; content is verbatim from the source.
- `url` (string, unique) — canonical URL (e.g., `https://northeast.edu/degrees-and-programs/diesel-technology`).
- `title` (string) — page `<h1>` (e.g., "Diesel Technology").
- `content` (markdown text) — verbatim body content (sections, FAQ, tables as markdown).
- `links` (array of {label, url}) — anchor text + href pairs, from the real page.
- `kind` (enum: `program`, `admissions`, `costs_aid`, `federal_aid`, `forms`, `catalog`) — for tool routing.

Sources: every extracted page below (see Response Examples).

### Program
Purpose: a Northeast Community College program of study.
- `id` (string) — slug, e.g. `diesel-technology-agriculture`.
- `name` (string) — e.g., "Diesel Technology: Agriculture, AAS".
- `degree_type` (enum: `AAS`, `Apprenticeship`).
- `concentration` (enum: `Agriculture`, `Truck`, `null`) — null for non-diesel programs.
- `duration_years` (number) — 2 for all AAS programs.
- `credit_hours` (number|null) — Ag 71.5, Truck 73.5, Mech Ag 67–68; null for apprenticeship (uses 403 classroom hours instead).
- `classroom_hours` (number|null) — 403 for apprenticeship.
- `delivery_mode` (string) — e.g., "In person; classes Monday–Thursday" (Diesel), "In person" (Mech Ag), "In-person on Norfolk campus; on-the-job training at an employer site" (Apprenticeship).
- `lab_hours` (string|null) — "over 1,000 hours" (Diesel).
- `internship_hours` (string|null) — "360-hour summer internship" (Diesel).
- `description` (text) — verbatim program blurb.
- `courses` (Course[]) — courses named on the page.
- `dealer_partners` (DealerPartner[]) — advisory-committee members ("dealer hiring ties").
- `program_guide_url` (string|null) — e.g., `https://northeast.edu/_documents/programs/diesel-agriculture-aas.pdf`.
- `related_programs` (string[]) — related-program links.
- `transfer_notes` (string|null) — "transfer up to 66 credits to Wayne State College" (Diesel only).
- `admission_notes` (string|null) — Diesel: "Enrollment in this program is limited and based on the date of completed requirements… Complete your application for admission"; Mech Ag: "The application for admission at Northeast is free."
- `tools_cost_estimate` (string|null) — Diesel AAS: "$8,000 - $11,500" (from Tools & Supplies page).

Sources: https://northeast.edu/degrees-and-programs/diesel-technology, /mechanized-agriculture, /ag-diesel-apprenticeship, /degrees-and-programs/tools-supplies-requirements.html.

### Course
Purpose: a course named in a program's curriculum.
- `title` (string) — e.g., "Hydraulics", "Farm Welding", "Basic Preventative Maintenance".
- `program_id` (string) — owning program.
- `notes` (string|null) — context, e.g., "example course listed on program page" or "workforce training course in apprenticeship curriculum".

Sources: Diesel page course list ("Ag Electrical Systems, Hydraulics, Truck Engines and Fuel Systems"), Mech Ag page ("Farm Welding, Farm Electricity and Wiring, Irrigation and Equipment"), Apprenticeship page (9-course workforce-training list: Safety & Introduction to Diesel Technology Shop Procedures; Basic Preventative Maintenance; Contextualized Writing & Communication; Basic Electrical; Introduction to Mechanical Systems; Basic Hydraulics; Introduction to Electronics; Basic Air Conditioning; Dealer Specific Training).

### DealerPartner
Purpose: an industry advisory-committee member (dealer/employer) named on a program page = "dealer hiring ties."
- `name` (string) — e.g., "Nick Weber".
- `organization` (string) — e.g., "Cornhusker International Trucks".
- `program_id` (string) — which program's advisory committee.

Sources: Diesel page dealer list (13 members) and Mech Ag page advisory list (20 members), reproduced in Reference Data.

### CostOfAttendance
Purpose: tuition/fee rates and the financial-aid COA budget for a given academic year and residency.
- `academic_year` (string) — "2026-2027" or "2025-2026".
- `residency` (enum: `Nebraska Resident`, `Border State Resident`, `Non-Resident`).
- `tuition_per_credit_hour` (number) — 2026-27: $112.00 resident/border, $155.00 non-resident; 2025-26: $110.00/$110.00/$153.00.
- `fees_per_credit_hour` (number) — $21.00 both years.
- `annual_tuition` (number) — 30-credit basis: 2026-27 $3,360 (res/border) / $4,650 (non-res).
- `annual_fees` (number) — $630 (30 × $21).
- `books` (number) — 2026-27 $1,145 (res) / $1,142 (border & non-res); 2025-26 $1,356.
- `housing_and_food` (number) — 2026-27 $10,546; 2025-26 $10,211.
- `travel` (number) — 2026-27 $832; 2025-26 $562.
- `miscellaneous` (number) — $1,125 both years.
- `loan_fees` (number) — 2026-27 $53; 2025-26 $17.
- `total` (number) — 2026-27: $17,688 (res/border), $18,978 (non-res); 2025-26: $17,201 (res/border), $18,491 (non-res).

Source: https://northeast.edu/costs-aid/tuition/ (verbatim tables in Response Examples).

### ToolRequirement
Purpose: program tool/supply requirements from the Tools & Supplies page.
- `program_id` (string) — e.g., `diesel-technology`.
- `estimated_cost` (string) — Diesel AAS: "$8,000 - $11,500"; Automotive AAS: "$4,000-$10,000"; etc.
- `required_first_day` (bool) — true ("Tools Required First Day of Classes").
- `delivery_instruction` (string) — "Request tool vendor to deliver tools to Northeast Community College by August 17, 2026, first day of classes."
- `vendors` (Vendor[]) — authorized tool vendors by program.

Source: https://northeast.edu/degrees-and-programs/tools-supplies-requirements.html.

### Vendor
Purpose: an authorized tool vendor on the Tools & Supplies page.
- `name` (string) — e.g., "CORNWELL TOOLS".
- `contact` (string) — phone/email as printed (e.g., "402.750.9095 cell / wilsontool@telebeep.com").
- `programs` (string[]) — e.g., ["Automotive", "Auto Body", "Diesel"].

### Scholarship
Purpose: the Nebraska Career Scholarship as described on the NECC page.
- `name` (string) — "Nebraska Career Scholarship".
- `award_amount` (string) — "up to $5,000 per school year".
- `renewable` (string) — "renewable for up to three years"; certificate = 2 semesters, diploma = 3 semesters, degree = 6 semesters of funding.
- `academic_year` (string) — "2026-2027".
- `application_open` (date) — 2025-10-01.
- `priority_date` (date) — 2026-02-01.
- `final_deadline` (date) — 2026-09-15.
- `eligibility` (string[]) — Apply for admission; first-time or transfer student; Nebraska resident; enrolling in an approved program.
- `approved_programs` (string[]) — 15 programs (Reference Data).
- `covered_expenses` (string[]) — tuition, fees, required tools and equipment, books, room/board.
- `maintenance_rules` (string[]) — GPA ≥ 2.000; enrollment pace ≥ 67%; stay in approved program; advisor progress plan; career-related work experience before final semester; submit NE Career Scholarship Work Experience Summary + Timesheet Tracker before final semester or no final award.
- `contact` (Contact) — finaid@northeast.edu / (402) 844-7285.

Source: https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship.

### Contact
Purpose: a real campus phone/email line from the reproduced pages.
- `department` (string) — Admissions/Enrollment, Financial Aid Office, Testing Center, Apprenticeship Department, Northeast Service Center.
- `phone` (string) — e.g., "(402) 844-7575".
- `text_supported` (bool) — Admissions: true ("Call or text"); others false.
- `email` (string|null).
- `purpose` (string) — the scripted reason to call (from page text).

### Deadline
Purpose: a dated application/enrollment milestone from the pages.
- `label` (string) — e.g., "Nebraska Career Scholarship – Applications Open".
- `date` (date) — e.g., 2025-10-01.
- `scope` (enum: `scholarship`, `admissions`, `fafsa`, `registration`).
- `notes` (string|null).

### Application
Purpose: an in-progress or submitted application in the environment.
- `id` (string, generated).
- `type` (enum: `admission`, `scholarship`).
- `status` (enum: `draft`, `submitted`, `under_review`, `accepted`, `rejected`).
- `program_id` (string|null) — chosen program (admission).
- `fields` (object) — entered form values.
- `submitted_at` (datetime|null).

---

## 4. Tools

14 tools. Every parameter and behavior traces to the sources below. Representative source endpoints/pages excluded as redundant: the entire NECC catalog PDF set (only the program-guide PDFs are exposed via `open_document`), My Northeast login flow (modeled as the scholarship application only), the full Ellucian CRM (modeled as the admission application form only), and peripheral pages (housing, meal plans, virtual tours) are not navigable destinations.

### Browser tools

**1. `navigate(url)`** — open a page in the browser.
- Params: `url` (string, required).
- Behavior: resolves `url` against the site map (URLs below). Sets current page; pushes history. Returns the rendered markdown content.
- Errors: `UnknownPageError` for any URL not in the site map (message: "The requested URL was not found on this server.").
- Site map (all verified sources):
  - `https://northeast.edu/degrees-and-programs/diesel-technology`
  - `https://northeast.edu/degrees-and-programs/mechanized-agriculture`
  - `https://northeast.edu/degrees-and-programs/ag-diesel-apprenticeship`
  - `https://northeast.edu/admissions/enrollment-steps`
  - `https://northeast.edu/support-services/academic-support/testing-center/accuplacer`
  - `https://northeast.edu/costs-aid/tuition/`
  - `https://northeast.edu/costs-aid/financial-aid/` (hub: FAFSA Application · Scholarships · Student Forms · Financial Aid FAQs · Helpful Resources · Request for Special Circumstance · Cost of Attendance · Award Notification · College Financing Plan · Personal Finance Basics · Consumer Information and Guidelines; contact finaid@northeast.edu / (402) 844-7285)
  - `https://northeast.edu/costs-aid/financial-aid/fafsa`
  - `https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship`
  - `https://northeast.edu/degrees-and-programs/tools-supplies-requirements.html`
  - `https://northeast.edu/academics/catalog`
  - `https://studentaid.gov/articles/things-you-need-for-fafsa/`
  - `https://northeast.elluciancrmrecruit.com/Apply/Account/Create` (admission application form)
  - `https://my.northeast.edu/` (scholarship application entry; shows "Northeast Community College scholarship application is located in My Northeast")

**2. `web_search(query)`** — search the simulated web.
- Params: `query` (string, required).
- Behavior: returns up to 10 results `{title, url, snippet}` drawn from the site map's indexed content. Queries for program names, ACCUPLACER, FAFSA, and Nebraska Career Scholarship surface the corresponding pages with their verbatim snippets (e.g., snippet "Students can begin submitting applications October 1, 2025. Application priority date is February 1, 2026. Final application deadline is September 15, 2026." → scholarship page).
- Errors: none (empty result set for unmatched queries).

**3. `read_page()`** — re-read the current page content (markdown).
- Params: none.
- Behavior: returns `{url, title, content}` of the current page.
- Errors: `NoPageOpenError` if no navigation yet.

**4. `list_links()`** — list navigable links on the current page.
- Params: none.
- Behavior: returns array of `{label, url}` for anchors in the current page content (e.g., on the Diesel page: "Diesel Technology: Agriculture, AAS" → PDF, "Diesel Technology: Truck, AAS" → PDF, "Automotive Technology, AAS, Diploma", "Welding Diploma, Certificate", "Truck Driver Training", "Costs & Aid", "Program Faculty", "Schedule a Campus Visit", "Start Your Application").
- Errors: `NoPageOpenError`.

**5. `follow_link(label)`** — click a link by its visible text.
- Params: `label` (string, required; substring match on anchor text).
- Behavior: navigates to the link's URL if it is in the site map; if it points to a program-guide PDF or tool-list PDF, opens it via `open_document`; otherwise returns the link target (e.g., `https://northeast.elluciancrmrecruit.com/Apply/Account/Create` opens the admission application).
- Errors: `LinkNotFoundError` ("No link labeled '…' on the current page").

**6. `go_back()`** — navigate back one step in history.
- Params: none. Errors: `HistoryEmptyError`.

**7. `open_document(doc_id)`** — open a reproduced program-guide or tool-list PDF as text.
- Params: `doc_id` (enum): `diesel-ag-aas`, `diesel-truck-aas`, `agriculture-mechanized-aas`, `diesel-tool-list`, `automotive-aas-tool-list`, `financial-aid-checklist`.
- Behavior: returns parsed document text (title, program description, credit total, course list where seeded from the real PDF; tool lists with estimated costs). Doc mapping: `diesel-ag-aas` → https://northeast.edu/_documents/programs/diesel-agriculture-aas.pdf (description verbatim: "Students will learn to repair and test diesel fuel systems, engines, hydraulic systems, electronic control systems, power trains, brakes, electrical systems…"); `diesel-tool-list` → https://northeast.edu/_documents/degrees-and-programs/tools/diesel-tool-list.pdf (Estimated Cost: $8,000 - $11,500).
- Errors: `UnknownDocumentError`.

**8. `get_deadlines(scope)`** — list application/enrollment deadlines.
- Params: `scope` (enum, default `all`): `all`, `scholarship`, `admissions`, `fafsa`, `registration`.
- Behavior: returns the Deadline table filtered by scope (Reference Data). Grounded in: scholarship page ("Students can begin submitting applications October 1, 2025. Application priority date is February 1, 2026. Final application deadline is September 15, 2026."), enrollment-steps page ("Application Opens: October 1st each year… Priority Deadline: February 1st… Final Deadline: September 15th…", "Starting on October 1 of each year, students can complete the FAFSA…", "Your specific registration information will be sent out in April for the following fall semester and October for the following spring semester.").
- Errors: none.

**9. `compare_programs(program_ids)`** — side-by-side program comparison (serves "compare curriculum/cost/dealer hiring ties").
- Params: `program_ids` (array of string, 2–4 items; valid: `diesel-technology-agriculture`, `diesel-technology-truck`, `mechanized-agriculture`, `ag-diesel-apprenticeship`).
- Behavior: returns a comparison table: name, degree, duration, credits, delivery, lab/internship hours, tuition+COA anchor (2026-27 resident), tools cost, key courses, dealer/advisory partners, transfer notes, program guide. All values from Reference Data.
- Errors: `UnknownProgramError`; `TooManyProgramsError` (>4).

### Phone tools

**10. `call_phone(phone_number)`** — call a campus phone line.
- Params: `phone_number` (string, required; must match a Contact number).
- Behavior: returns a call transcript whose content is composed from the corresponding page. Lines:
  - `(402) 844-7575` — Admissions/Enrollment ("Call or text"). Script walks the Enrollment Steps: free application; send high school transcript to Admissions Office, P.O. Box 469, Norfolk, NE 68702-0469; submit ACT/SAT/MAP/Accuplacer scores; test scores required before registering; scholarship application opens Oct 1.
  - `(402) 844-7285` — Financial Aid Office (finaid@northeast.edu). Script covers FAFSA (opens Oct 1; NECC code 002556), Nebraska Career Scholarship deadlines and $5,000/yr award.
  - `(402) 844-7281` / `(402) 844-7708` — Testing Center (testing@northeast.edu). Script: application must be on file; staff create ACCUPLACER voucher; bring current photo ID, voucher, testing fee; not pass/fail; twice per semester; scores good 3 years.
  - `(402) 844-7299` / `(402) 844-7121` — Apprenticeship Department (apprenticeship@northeast.edu). Script: Earn-as-you-learn; $17.00–$20.00/hr plus bonuses; 403 classroom hours; National Apprenticeship Credential; EPA Section 609 MVAC Certification; NSC Forklift/Lift Truck Operator Training.
  - `(402) 844-4357` — Northeast Service Center (help@northeast.edu): help locating Collegewide ID or Claim Code for My Northeast.
- Errors: `UnknownNumberError` if not a listed line.

**11. `send_text(phone_number, message)`** — text the Admissions/Enrollment line.
- Params: `phone_number` (string, default `(402) 844-7575`), `message` (string, required).
- Behavior: only `(402) 844-7575` supports text (page: "Call or text: (402) 844-7575"). Returns a confirmation transcript repeating the message and noting an enrollment specialist will reply.
- Errors: `TextNotSupportedError` for other numbers.

### Application tools

**12. `open_application(app_type)`** — open an application form.
- Params: `app_type` (enum, required): `admission` | `scholarship`.
- Behavior: `admission` → opens the free application (northeast.elluciancrmrecruit.com/Apply/Account/Create), returning fields: First name, Last name, Email, Phone, Date of birth, Social Security number, High school / GED, Program of study (select: Diesel Technology: Agriculture AAS, Diesel Technology: Truck AAS, Mechanized Agriculture AAS, Ag Diesel Apprenticeship). `scholarship` → opens the NECC scholarship application (located in My Northeast), returning fields: Name, NECC student ID, Nebraska residency confirmation, First-time/Transfer status, Approved program of study, Email. Creates an `Application` in status `draft`.
- Errors: none.

**13. `fill_form_field(field, value)`** — fill a field on the open application.
- Params: `field` (string), `value` (string).
- Behavior: validates field name against the open form's fields; stores value; validates value format (e.g., SSN 9 digits, email contains @, program value must be in the approved list for scholarship).
- Errors: `NoFormOpenError`, `UnknownFieldError`, `InvalidValueError`.

**14. `submit_application()`** — submit the open application.
- Params: none.
- Behavior: validates all required fields; for `scholarship`, also validates the window (submissions only from 2025-10-01 through 2026-09-15; priority date 2026-02-01 is recorded) and eligibility (Nebraska resident, first-time/transfer, approved program, admission application on file). On success sets status `submitted` and returns a confirmation with next steps (e.g., "Scholarship recipients will be notified by the Northeast Financial Aid Office via email"; recipients must maintain GPA ≥ 2.000 and enrollment pace ≥ 67%; complete a career-related work experience prior to program completion; submit NE Career Scholarship Work Experience Summary and Timesheet Tracker before the final semester).
- Errors: `NoFormOpenError`, `MissingFieldsError`, `WindowClosedError` (before 2025-10-01 or after 2026-09-15), `EligibilityError` (non-resident, or program not on approved list).

---

## 5. State & Rules

### Site map / navigation
- The web is a closed set of pages (Section 4 site map). Only listed URLs resolve; all others → `UnknownPageError`. History is a stack; `go_back` pops it. Link following only works for anchors present in the current page's reproduced content.

### Program data rules
- Diesel Technology AAS: Ag = 71.5 credits, Truck = 73.5 credits; 2 years; over 1,000 hours lab-based training; each concentration includes a 360-hour summer internship; classes Monday–Thursday, in person; **limited enrollment based on the date of completed requirements** for acceptance; transfer up to 66 credits to Wayne State College for a bachelor's in Technology (all per the Diesel page).
- Mechanized Agriculture AAS: 67–68 credits, 2 years, in person; application for admission is free (per page).
- Ag Diesel Apprenticeship: 403 hours classroom instruction + ~2.5 years on-the-job learning; coursework completed in the first year — classes begin 3 days/week during June and July; subsequent courses held 4–5 sequential days in December and March; all classes in-person at Norfolk campus; pay $17.00–$20.00/hr (plus bonuses); credentials on completion: National Apprenticeship Credential, NSC Forklift/Lift Truck Operator Training, EPA Section 609 MVAC Certification, plus dealership training (per page).

### Placement-testing rules (Admissions/Enrollment Steps + Testing Center pages)
- Submit ACT, SAT, MAP, or ACCUPLACER scores to the Admissions Office. If no current scores, contact the Testing Center to schedule a MAP test; **scores are good for up to five years**. Test scores are required before registering for classes and are used to place into the correct math and English levels.
- Remote ACCUPLACER: an application must be on file; Northeast staff create an ACCUPLACER testing voucher; to test you need a current photo ID, testing voucher, and the institution's testing fee. Not timed; **not a pass/fail test**; scores identify strengths/needs and are used for initial placement in English and math. Students may take ACCUPLACER **twice a semester**; **scores are good for three years**.

### FAFSA rules (NECC FAFSA page + studentaid.gov checklist)
- FAFSA opens **October 1** each year for the following academic year. Uses **prior-prior year** tax information (two years prior); IRS tax data is used to calculate the Student Aid Index (SAI), range **–1500 to 999999** (negative SAI = higher need).
- Required info before applying: FSA username/password (student and contributor); Federal Tax Returns and W-2s; current net worth of all businesses and/or farms; child support received from the last complete calendar year. **NECC federal school code is 002556.**
- FAFSA is completed in 2 parts (student, then contributor(s)); without completed signatures the FAFSA rejects. Consent to transfer federal tax info into the FAFSA is **required for federal aid eligibility** — without consent the student is not eligible for federal student aid even if tax info is manually entered.
- FAFSA Submission Summary (FSS): available within 1–3 days of filing; shows SAI in the upper-right; it is **not a financial aid offer**.
- Enrollment status (credits attempted per semester): Full-time 12+, Three-quarter 9–11, Half 6–8, Less-than-half 5 or fewer. Aid is prorated by enrollment status; all aid split equally fall/spring. Pell Grant awarded first, scholarships next, then supplemental grants and Federal Work-Study; Federal Direct Loans added last. First-time borrowers must complete a Master Promissory Note (MPN) and Loan Entrance Counseling.
- Outside scholarships over $300 are split between the two semesters; total aid cannot exceed Cost of Attendance.

### Nebraska Career Scholarship rules (NECC scholarship page)
- Award up to $5,000 per school year; renewable up to three years (certificate = 2 semesters; diploma = 3 semesters; degree = 6 semesters of funding).
- **2026-27 window: applications may be submitted starting October 1, 2025; priority date February 1, 2026; final deadline September 15, 2026.** The application is the NECC scholarship application located in My Northeast; an admission application must be on file.
- Eligibility: first-time student (first enrollment in any postsecondary institution after high school graduation/GED) or transfer student (has one or more college credits, no prior credential, continuous enrollment transfer); Nebraska resident; enrolled in an approved program (Reference Data).
- Renewal/ongoing eligibility: cumulative GPA ≥ 2.000; enrollment pace ≥ 67%; remain in an approved program; meet with advisor to create a progress plan; complete a career-related work experience (20–40-hour cooperative internship course or micro-internship) prior to the final semester; submit the NE Career Scholarship Work Experience Summary and NE Career Timesheet Tracker prior to the start of the final semester — otherwise no final award and no funds disbursed.
- Qualifying expenses: tuition, fees, required tools and equipment, books, room/board. Only Nebraska residents eligible. Changing to a non-approved program ends the scholarship the following term.

### Application lifecycle
- `draft` → (fill required fields) → `submitted` → `under_review` → `accepted` | `rejected`.
- Admission application: free; no window gate (per "The application for admission at Northeast is free").
- Scholarship application: window-gated (Oct 1 2025 – Sep 15 2026); eligibility-gated (residency, first-time/transfer, approved program, admission app on file). Notifications are sent by the Northeast Financial Aid Office via email.

### Cost rules (Tuition & Fees page)
- 2026-27: Resident & Border State (IA, SD, WY, CO, KS, MO) $112.00/credit hour; Non-Resident $155.00/credit hour; Fees $21.00/credit hour.
- 2025-26: Resident & Border $110.00; Non-Resident $153.00; Fees $21.00.
- COA totals (30 credit hours basis): 2026-27 $17,688 (res/border) / $18,978 (non-res); 2025-26 $17,201 (res/border) / $18,491 (non-res).
- Online classes are not charged more (per page: "We also don't charge more for online classes").
- Diesel AAS tool list: Estimated Cost $8,000–$11,500, required first day of classes; "Request tool vendor to deliver tools to Northeast Community College by August 17, 2026, first day of classes." (Tools & Supplies page.)

### Phone rules
- Only the Admissions/Enrollment line (402) 844-7575 accepts text ("Call or text"). Calls to any listed number return the scripted transcript for that department; unlisted numbers error.

---

## 6. Reference Data

### Programs
| id | name | degree | credits/hours | delivery | lab/internship | tools cost | transfer |
|---|---|---|---|---|---|---|---|
| diesel-technology-agriculture | Diesel Technology: Agriculture, AAS | AAS | 71.5 | In person, Mon–Thu | 1,000+ lab hrs; 360-hr summer internship | $8,000–$11,500 | up to 66 cr → Wayne State College |
| diesel-technology-truck | Diesel Technology: Truck, AAS | AAS | 73.5 | In person, Mon–Thu | 1,000+ lab hrs; 360-hr summer internship | $8,000–$11,500 | up to 66 cr → Wayne State College |
| mechanized-agriculture | Mechanized Agriculture, AAS | AAS | 67–68 | In person | internship component; NACTA competition | — | — |
| ag-diesel-apprenticeship | Ag Diesel Apprenticeship | Apprenticeship | 403 classroom hrs; ~2.5 yrs OJT | In-person Norfolk + employer site | paid OJT; $17–$20/hr + bonuses | — | National Apprenticeship Credential; EPA 609 MVAC Cert; NSC Forklift |

### Diesel Technology dealer advisory committee (dealer hiring ties) — 13 members
Nick Weber (Cornhusker International Trucks), Gary Donnar (Cummins Central Power, LLC), Chad Dorcey (Titan Machinery), Bill Fehringer (Green Line Inc.), Bryce Dennis (Manzer Equipment Inc.), Jason Cook (Dinkel Implement Co.), Dale Kavan (Norfolk Truck Center), Dennis Zimmerer (Peterbilt), Jim Eskens (Ziegler Cat), Eddie Myrick/Bill McKay (RDO), Nick Folkers (Folkers Brothers Garage), James Wordekemper (Affiliated Carriers, Inc.).

### Mechanized Agriculture advisory committee — 20 members
Brandon Christiansen (BC Farms), Ron Coufal (Beef Feedlot Owner/Farm Operator), Brian Coufal (Beef Feedlot Owner/Farm Operator), Ivan Lentsch (Precision Planting), Aaron Sauser (Lindsay Corporation), Jim Miller (Jim Miller Farm), Dennis Smydra (AKRS), Kathy Neidig (Neidig Farms Cattle Company), Van Neidig (Neidig Farms Cattle Company), David Brunsing (Midwest Bank), Kyle Schmit (Manzer Equipment), Dakota Buss (Hefty Seed), Conner Buss (Farming), Jason Kvols (Farm Bureau), Logan McKeon (Wolken Seed), Philip Swantek (Hoegemeyer Seed), Cassie Heithold (Helena), Chance Lambrecht (CVA), Rob Thomas (Farmer's Pride).

### Tool vendors relevant to Diesel (from Tools & Supplies page)
CORNWELL TOOLS — Brent Wilson, 55316 Jo-Ann Dr, Norfolk, NE 68701, 402.750.9095 cell, wilsontool@telebeep.com — Automotive, Auto Body, Diesel. MAC TOOLS — Cameron Meyer, 719 East Nebraska St., Pierce, NE 68767, 402.750.4754 cell — Automotive, Auto Body, Diesel. NAPA AUTO & TRUCK PARTS — Nicholas Murdock, 400 East Omaha, Norfolk, NE 68701, 402.379.4888 — Automotive, Auto Body, Diesel. SNAP-ON TOOLS — Danny Roth, 216 N F St., Milford, NE 68405, 402.499.0087 cell — Automotive, Auto Body, Diesel.

### Tuition & Cost of Attendance
| Year | Residency | Tuition/credit hr | Annual tuition (30 cr) | Fees | Books | Housing/Food | Travel | Misc | Loan fees | Total |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-27 | NE Resident / Border (IA,SD,WY,CO,KS,MO) | $112.00 | $3,360 | $630 | $1,145 | $10,546 | $832 | $1,125 | $53 | $17,688 |
| 2026-27 | Non-Resident | $155.00 | $4,650 | $630 | $1,142 | $10,546 | $832 | $1,125 | $53 | $18,978 |
| 2025-26 | NE Resident / Border | $110.00 | $3,300 | $630 | $1,356 | $10,211 | $562 | $1,125 | $17 | $17,201 |
| 2025-26 | Non-Resident | $153.00 | $4,590 | $630 | $1,356 | $10,211 | $562 | $1,125 | $17 | $18,491 |

### Phone / contact directory
| Department | Phone | Text? | Email | Purpose (from page) |
|---|---|---|---|---|
| Admissions / Enrollment Specialist | (402) 844-7575 | Yes | enroll@northeast.edu | Enrollment steps, transcripts, placement scores |
| Financial Aid Office | (402) 844-7285 | No | finaid@northeast.edu | FAFSA, scholarships, award notifications; calendly.com/neccfinaid |
| Testing Center | (402) 844-7281 / (402) 844-7708 | No | testing@northeast.edu | Remote ACCUPLACER vouchers and scheduling |
| Apprenticeship Department | (402) 844-7299 / (402) 844-7121 | No | apprenticeship@northeast.edu | Ag Diesel Apprenticeship start info |
| Northeast Service Center | (402) 844-4357 | No | help@northeast.edu | My Northeast Claim Code / Collegewide ID help |

### Nebraska Career Scholarship — approved programs at NECC (15)
Accounting; Automotive Technology; Business Administration; Business; Business Diploma; Diesel Technology; Electrical Construction and Control; Electromechanical Technology; Health Information Management Systems; Heating, Ventilation, and Air Conditioning; Information Technology; Paramedic; Plumbing; Welding; (page also lists Drafting and Machining and Manufacturing Automation in the FAQ; keep the page's program list as authoritative: Accounting, Business Administration, Business, Business Diploma, Diesel Technology, Drafting, Electrical Construction and Control, Electromechanical Technology, Health Information Management Systems, HVAC, Information Technology, Machining and Manufacturing Automation, Paramedic, Plumbing, Welding).

### Deadlines
| Label | Date | Scope |
|---|---|---|
| NECC Scholarship Application opens (2026-27) | Oct 1, 2025 | scholarship |
| NECC Scholarship Application priority date | Feb 1, 2026 | scholarship |
| NECC Scholarship Application final deadline | Sep 15, 2026 | scholarship |
| General scholarship application opens (each year) | Oct 1 | scholarship |
| General scholarship priority deadline (each year) | Feb 1 | scholarship |
| General scholarship final deadline (current year) | Sep 15 | scholarship |
| FAFSA opens for following academic year | Oct 1 | fafsa |
| Registration info sent (fall semester) | April | registration |
| Registration info sent (spring semester) | October | registration |
| Tool delivery by first day of classes | Aug 17, 2026 | admissions |

### FAFSA checklist items (studentaid.gov — "FAFSA® Checklist: What Students Need")
1. Your StudentAid.gov account (SSN required to create, unless a citizen of the Freely Associated States; contributors each need their own).
2. Your contributor information (spouse if married & not filing jointly; one parent for dependent students — use "Who's My FAFSA Parent?" wizard).
3. Your federal income tax return (accessible online) — you and contributors must provide consent for IRS transfer even if no tax return was filed; without consent → not eligible for federal student aid.
4. Records of your child support received.
5. Records of your assets (cash/checking/savings balances; net worth of businesses/farms; investments — chart distinguishes investments vs. non-investments: home, cash accounts, ABLE accounts, life insurance/retirement plans, UGMA/UTMA where student is custodian but not owner, business/farm value are NOT investments).
6. List of schools you're interested in attending (up to 20 schools on the online form; state aid may require a particular order).
Note: NECC FAFSA page adds — FSA username/password; Federal Tax Returns and W-2s; net worth of businesses/farms; child support received; NECC code 002556.

### ACCUPLACER facts (Testing Center page)
- Application must be on file before testing. Photo ID + testing voucher + institution testing fee required. Not timed; not pass/fail; used for initial placement in English and math. May take twice per semester; scores good for three years. Remote testing: Northeast staff create the voucher; ACCUPLACER emails testing info to Northeast, the other institution, and the student. Next-Generation ACCUPLACER is the skill-area reference (accuplacer.collegeboard.org/educator/next-generation).

---

## 7. Response Examples

The environment's page responses must reproduce the source pages' content. Below are verbatim excerpts that the Draft agent should embed as `Page.content` (full page text in the source extraction above is the authoritative body).

### `navigate("https://northeast.edu/degrees-and-programs/diesel-technology")` → content (verbatim excerpt)
```
# Diesel Technology

Northeast Community College's Diesel Technology Associate of Applied Science Degree program offers students two in-demand concentration options—Agriculture and Truck—both designed to provide the hands-on training and technical knowledge needed to succeed in today's diesel service industry.

Whether you choose to focus on agricultural equipment or diesel-powered trucks, you'll receive over 1,000 hours of lab-based training, working directly with the engines, systems, and tools used in the field. The program blends classroom instruction with practical experience, covering diesel engines, fuel systems, electrical components, power trains, hydraulics, air conditioning systems, and more.

Each concentration includes a 360-hour summer internship, giving students the opportunity to apply what they've learned in real-world settings. Courses in finance, safety, welding, communication, and computers ensure you graduate with a well-rounded skill set.

## Program Details
2 years (Ag Concentration: 71.5 credits, Truck Concentration: 73.5 credits)
Classes Monday-Thursday, In person
Enrollment in this program is limited and based on the date of completed requirements for acceptance into this program. Complete your application for admission.

[Diesel Technology: Agriculture, Associate of Applied Science (AAS)](https://northeast.edu/_documents/programs/diesel-agriculture-aas.pdf)
[Diesel Technology: Truck, Associate of Applied Science (AAS)](https://northeast.edu/_documents/programs/diesel-truck-aas.pdf)

Nick Weber, Cornhusker International Trucks
Gary Donnar, Cummins Central Power, LLC
Chad Dorcey, Titan Machinery
... [13 advisory members]
```

### `navigate("https://northeast.edu/costs-aid/tuition/")` → content (verbatim excerpt)
```
## 2026-2027 Tuition and Fees
Resident Tuition: $112.00/credit hour
Border State (IA, SD, WY, CO, KS, MO) Resident Tuition: $112.00/credit hour
Non-Resident Tuition: $155.00/credit hour
Fees: $21.00/credit hour

## Financial Aid Cost of Attendance Budget
(dollar amounts based on 2026-2027 academic year) *Totals based on 30 credit hours*
Nebraska Resident | Border State Resident | Non-Resident
Tuition $3,360 | $3,360 | $4,650
Fees $630 | $630 | $630
Loan Fees (if applicable) $53 | $53 | $53
Books (est.) $1,145 | $1,142 | $1,142
Living Expenses - On Campus Housing and Food* $10,546 | $10,546 | $10,546
Travel $832 | $832 | $832
Miscellaneous $1,125 | $1,125 | $1,125
Total $17,688 | $17,688 | $18,978
```

### `navigate("https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship")` → content (verbatim excerpt)
```
Northeast Community College, in a collaborative effort with the Nebraska Department of Economic Development, is offering scholarships to first-time and transfer students pursuing degrees in programs of study leading to high wage, high skill, and high demand careers. Awards up to $5,000 per school year are available. The scholarship is renewable for up to three years for students who remain eligible.

### Application and Eligibility
To be eligible for funding for the 2026-2027 academic year, you must complete the Northeast Community College Scholarship application and have a current application on file with the admission office. The Northeast Community College scholarship application is located in My Northeast. Students can begin submitting applications October 1, 2025. Application priority date is February 1, 2026. Final application deadline is September 15, 2026.

### Eligibility Requirements
- Apply for Admission
- First-time student or transfer student
- Nebraska resident
- Enrolling in an approved program in the following areas of study: Accounting, Automotive Technology, Business Administration, Business, Business Diploma, Diesel Technology, Electrical Construction and Control, Electromechanical Technology, Health Information Management Systems, Heating, Ventilation, and Air Conditioning, Information Technology, Paramedic, Plumbing, Welding
```

### `navigate("https://studentaid.gov/articles/things-you-need-for-fafsa/")` → content (verbatim excerpt)
```
# FAFSA® Checklist: What Students Need
Get ready now to complete the FAFSA form at fafsa.gov. Here's what you'll need to access and complete your form:
- Your StudentAid.gov account
- Your contributor information
- Your federal income tax return (accessible online)
- Records of your child support received
- Records of your assets
- List of schools you're interested in attending

Note: If you have any contributors participating on your FAFSA form, they'll also need items 1, 3, 4, and 5 in the list above.
...
If you or your contributors don't provide consent and approval to have federal tax information transferred into the FAFSA® form, you won't be eligible for federal student aid.
...
You can list up to 20 schools on the online FAFSA form.
```

### `navigate("https://northeast.edu/support-services/academic-support/testing-center/accuplacer")` → content (verbatim excerpt)
```
Is the ACCUPLACER timed? The ACCUPLACER is a comprehensive computer-adaptive test. The time required to complete the test varies according to each individual's needs and abilities.

Is it possible to fail the assessment? The ACCUPLACER is not a pass/fail test. The scores will identify students' strengths and needs, and will be used for initial placement in English and math courses. Students are permitted to take the ACCUPLACER test twice a semester, and their scores will be good for three years.
```

### `web_search("Nebraska Career Scholarship application deadline")` → output shape
```json
{
  "results": [
    {
      "title": "Nebraska Career Scholarship - Northeast Community College",
      "url": "https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship",
      "snippet": "Students can begin submitting applications October 1, 2025. Application priority date is February 1, 2026. Final application deadline is September 15, 2026."
    }
  ]
}
```

### `compare_programs(["diesel-technology-agriculture", "diesel-technology-truck", "mechanized-agriculture", "ag-diesel-apprenticeship"])` → output shape
```json
{
  "comparison": [
    {"program": "Diesel Technology: Agriculture, AAS", "degree": "AAS", "duration": "2 years", "credits": "71.5", "delivery": "In person, Mon-Thu", "lab": "1,000+ hrs; 360-hr summer internship", "tools_cost": "$8,000 - $11,500", "dealer_partners": 13, "transfer": "up to 66 credits to Wayne State College"},
    {"program": "Diesel Technology: Truck, AAS", "degree": "AAS", "duration": "2 years", "credits": "73.5", "delivery": "In person, Mon-Thu", "lab": "1,000+ hrs; 360-hr summer internship", "tools_cost": "$8,000 - $11,500", "dealer_partners": 13, "transfer": "up to 66 credits to Wayne State College"},
    {"program": "Mechanized Agriculture, AAS", "degree": "AAS", "duration": "2 years", "credits": "67-68", "delivery": "In person", "lab": "internship component", "tools_cost": null, "dealer_partners": 20, "transfer": null},
    {"program": "Ag Diesel Apprenticeship", "degree": "Apprenticeship", "duration": "~2.5 years", "credits": "403 classroom hrs", "delivery": "In-person Norfolk + employer site", "lab": "paid OJT", "tools_cost": null, "dealer_partners": null, "transfer": "National Apprenticeship Credential, EPA 609 MVAC Cert, NSC Forklift Training"}
  ]
}
```

### `call_phone("(402) 844-7285")` → transcript shape
```
Financial Aid Office. How can I help you?
The FAFSA is your annual application for financial aid. Starting October 1 of each year, you can complete the FAFSA for the following academic year at studentaid.gov. Northeast's federal school code is 002556. For the Nebraska Career Scholarship, awards are up to $5,000 per school year and the application opens October 1, 2025, with a priority date of February 1, 2026, and a final deadline of September 15, 2026. You can email finaid@northeast.edu or schedule an appointment at calendly.com/neccfinaid.
```

### `submit_application()` (scholarship, within window, eligible) → output shape
```json
{
  "application_id": "APP-2026-0042",
  "type": "scholarship",
  "status": "submitted",
  "submitted_at": "2025-10-15T09:12:00-05:00",
  "message": "Your Nebraska Career Scholarship application has been submitted. Scholarship recipients will be notified by the Northeast Financial Aid Office via email. To maintain eligibility you must maintain a cumulative GPA of at least 2.000, maintain an enrollment pace of 67% or higher, continue enrollment in an approved program, and complete a career-related work experience prior to your final semester. Recipients must submit the NE Career Scholarship Work Experience Summary and NE Career Timesheet Tracker before the start of the final semester or no final award will be disbursed."
}
```
`submit_application()` before 2025-10-01 → error `WindowClosedError` ("Students can begin submitting applications October 1, 2025.").