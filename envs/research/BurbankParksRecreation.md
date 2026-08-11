# Burbank Parks & Recreation Site Coordination — Research Specification

## 1. Direction
An environment modeling the **City of Burbank Parks and Recreation / Community Services Department site-coordination workflow** for the **Community Arts Grant Program**: discovering Burbank venues, **scheduling a site visit**, **touring a Burbank community center with the department**, and **producing and signing the Venue Letter of Intent** required (recommended) for the grant application. This fills the "civic grant prep / facility coordination" gap — every fact below traces to burbankca.gov, burbankarts.com, or official program documents.

## 2. Overview
The Burbank Parks and Recreation Department (together with the Burbank Cultural Arts Commission) runs the Community Arts Grant Program, which awards **$1,000–$5,000** to Los Angeles County–based individual professional artists and nonprofit arts organizations for visual/performing arts projects **completed in the City of Burbank** between a fixed project period (e.g., **March 1, 2026 – February 28, 2027**). Applicants must identify a Burbank venue that is **open to the public during normal business hours and ADA-compliant**. To prepare, applicants engage the Department to (a) schedule **site visits** to venues, (b) **tour city-owned facilities** (community centers, creative arts center) led by department staff, and (c) obtain a **Venue Letter of Intent** — "A sample Venue Letter of Intent is available for use. A copy of an email or letter from the venue is also acceptable" — signed by the venue, stating the venue's intent to host the proposed project. The environment's core resources are: `applicant`, `project`, `venue`, `room`, `staff`, `site_visit`, `tour`, `venue_letter_of_intent`, and `grant_cycle`.

## 3. Entities

### applicant
Purpose: the grant applicant — an individual professional artist or a 501(c)(3) nonprofit arts organization.
- `applicant_id` (string, PK) — e.g., `APL-0001`
- `applicant_type` (enum: `individual_artist` | `nonprofit_organization`)
- `legal_name` (string) — artist name or organization legal name
- `contact_name` (string) — primary contact
- `email` (string) — grant staff contact is `communityartsgrant@burbankca.gov` (source: program page)
- `phone` (string)
- `mailing_address` (string)
- `city` (string) — must be Los Angeles County (source: "Applicants must be based in Los Angeles County.")
- `zip_code` (string) — Burbank residency credit: "located in Burbank as evidenced by mailing address for office, residence, or studio space"
- `is_burbank_based` (bool) — grants +5 Burbank Residency Credit
- `is_los_angeles_county_based` (bool, default true) — eligibility gate
- `is_21_or_older` (bool) — individuals only; "Individual artist applicants must be 21 years of age or older at the time of application submission"
- `years_practicing` (int) — individuals must show "working as a practicing artist for a minimum of two years"
- `nonprofit_mission` (string, nullable) — orgs: "established as a 501c3 non-profit with arts and culture as a primary mission"
- `public_programming_years` (int, nullable) — orgs: "must have at least two years of public programming experience"

### project
Purpose: the proposed arts project the applicant wants to fund and present at a Burbank venue.
- `project_id` (string, PK)
- `applicant_id` (string, FK → applicant)
- `title` (string)
- `discipline` (enum: `visual_arts` | `performing_arts` | `multi_disciplinary`) — "working in the visual arts and performing arts are invited to apply"
- `description` (text) — "creative, compelling, and cohesive project proposal"
- `planned_start_date` (date) — must fall inside grant project period
- `planned_end_date` (date)
- `culminating_public_event` (bool) — "Projects must provide a public benefit via an interactive component or culminating performance, exhibition, or event that is open to the general public."
- `target_audience` (string) — "directly serve Burbank residents, businesses, and visitors"
- `community_benefit` (text) — feeds the "Community Access and Impact (30 points)" criterion

### venue
Purpose: a Burbank venue that can host the project. Source list: official "list of Burbank venues" (burbankarts.com/spaces-places/venue-rentals) plus the Parks & Facilities Directory.
- `venue_id` (string, PK)
- `name` (string)
- `address` (string) — e.g., "601 S. San Fernando Boulevard, Burbank, CA 91502"
- `zip_code` (string) — must be a Burbank zip (91501, 91502, 91503, 91504, 91505, 91506, 91507, 91508, 91510, 91521, 91522, 91523, 91526) per FAQ
- `venue_type` (enum) — from venue list: `art_gallery`, `hall`, `library`, `mall`, `recreation_center` (city), `studio`, `theater`, `place_of_worship`, `brewery`, `music_school`, `restaurant`, `banquet_hall`, `hotel`, `country_club`, `park` (city), `community_center` (city)
- `capacity` (int, nullable) — e.g., Colony Theatre capacity; Gary Marshall Theater capacity 130; LA Connection Comedy Theatre 80+
- `phone` (string)
- `email` (string, nullable)
- `contact_person` (string) — venue representative for LOI signature
- `is_city_owned` (bool) — city facilities coordinated through P&R Administrative Office, (818) 238-5300
- `open_to_public` (bool) — "as long as the venue is open to the public during normal business hours"
- `ada_compliant` (bool) — eligibility requirement
- `hours` (string) — e.g., Ovrom Community Center Mon–Thu 9am–9pm, Fri 9am–5pm, Sat 9am–4pm, Sun closed (Yelp listing); Betsy Lueke Mon–Thu 9am–9pm, Fri 9am–7pm, Sat 9am–1pm (official page)
- `reservation_notes` (text, nullable) — e.g., Boys & Girls Club rates; Lincoln Beer Company capacity 138; Starwest Studios rental starts at $1,200
- `website` (string, nullable)

### room
Purpose: a rentable/tourable space **inside a city-owned facility** (gym, community room, gallery, studio, classroom).
- `room_id` (string, PK)
- `facility_id` (string, FK → venue where is_city_owned)
- `room_name` (string) — e.g., "Art Gallery", "Pottery Studio", "Classroom", "Gym", "Community Room"
- `room_type` (enum: `gallery` | `studio` | `classroom` | `gym` | `community_room` | `multipurpose` | `auditorium` | `outdoor_space`)
- `permit_required` (bool) — "A permit must be issued for all Gym, Facility, and Community Room reservations."
- `permit_period_hours` (int, nullable) — "Permits are issued for a 2-hour period" (gym/community rooms) or 4-hour (park picnic areas)

Documented rooms/spaces: Betsy Lueke Creative Arts Center — "Pottery studio, classroom and art gallery"; hosts monthly gallery shows (official page + venue list). Ovrom Community Center/Park — "Basketball Court (lighted) | Picnic Tables | Playground | Restrooms" (official page); the community center is 7,025 sq ft housing programmed recreation (DEA project page). McCambridge Recreation Center and Olive/Mary Alvord Recreation Centers — indoor gyms (directory "Indoor Courts").

### staff
Purpose: Parks & Recreation / Community Services Department personnel who confirm site visits, lead tours, and sign letters for city-owned venues.
- `staff_id` (string, PK)
- `name` (string)
- `title` (string) — e.g., "Facility Coordinator", "Community Arts Grant Coordinator", "Community Services Manager"
- `division` (enum: `administration` | `recreation_services` | `community_services` | `landscape_forestry`) — the Department's four divisions
- `email` (string) — official channels: `communityartsgrant@burbankca.gov`, P&R Administrative Office (818) 238-5300
- `office_hours` (string) — "Monday - Friday 8:00 a.m. - 4:30 p.m. (appointments encouraged)"

### site_visit
Purpose: an appointment to visit a venue to assess it for the proposed project.
- `site_visit_id` (string, PK)
- `applicant_id` (string, FK)
- `venue_id` (string, FK)
- `project_id` (string, FK, nullable)
- `purpose` (string) — e.g., "Assess venue suitability for Community Arts Grant project"
- `preferred_dates` (array of date) — the applicant's requested dates
- `status` (enum: `requested` | `scheduled` | `completed` | `canceled`) — default `requested`
- `scheduled_date` (date, nullable) — set on confirm
- `scheduled_time` (string, nullable) — set on confirm
- `confirmed_by` (string, FK → staff, nullable)
- `notes` (text, nullable)
- `created_at` (datetime)

### tour
Purpose: a guided tour of a **city-owned facility** conducted with department staff — the "tour the Burbank community center with the department" step.
- `tour_id` (string, PK)
- `applicant_id` (string, FK)
- `facility_id` (string, FK → venue is_city_owned)
- `scheduled_at` (datetime)
- `staff_escort` (string, FK → staff)
- `status` (enum: `scheduled` | `in_progress` | `completed` | `canceled`) — default `scheduled`
- `rooms_visited` (array of room_id) — recorded during the tour
- `notes` (text) — observations (ADA access, capacity, load-in, etc.)
- `outcome` (string, nullable) — e.g., "Venue suitable; proceeding with Letter of Intent"

### venue_letter_of_intent
Purpose: the deliverable — the **signed Venue Letter of Intent** built from the official "sample Venue Letter of Intent template", or an acceptable alternative ("A copy of an email or letter from the venue is also acceptable").
- `letter_id` (string, PK)
- `project_id` (string, FK)
- `applicant_id` (string, FK)
- `venue_id` (string, FK)
- `format` (enum: `template` | `email` | `letter`) — default `template`
- `on_letterhead` (bool) — letterhead requirement (letters are written by the venue)
- `venue_representative_name` (string) — signer
- `venue_representative_title` (string)
- `intended_start_date` (date) — must be within grant project period
- `intended_end_date` (date)
- `project_description_excerpt` (text) — brief description of the project the venue agrees to host
- `status` (enum: `draft` | `pending_signature` | `signed` | `submitted`) — default `draft`
- `signed_at` (datetime, nullable)
- `document_url` (string, nullable) — the generated PDF/DOCX artifact
- `submitted_to_application` (bool, default false) — marks upload to the Jotform application

### grant_cycle
Purpose: the current official cycle's dates and rules (reference data, not user-editable).
- `cycle_id` (string, PK) — e.g., `2025`
- `opens_on` (date) — Tuesday, September 9, 2025
- `workshop_date` (datetime) — Wednesday, September 17, 2025 4:00pm–5:00pm
- `office_hours_workshop` (datetime) — Wednesday, October 1, 2025 11:00am
- `application_deadline` (datetime) — Friday, October 17, 2025 5:00pm PST
- `panel_review_window` (string) — "November 2025 - December 2025"
- `notification_week` (string) — "Week of January 5, 2026"
- `project_period_start` (date) — March 1, 2026
- `project_period_end` (date) — February 28, 2027
- `grant_min` (int) — 1000
- `grant_max` (int) — 5000
- `application_url` (string) — https://form.jotform.com/252298138360157

## 4. Tools

### list_venues
Params: `venue_type` (enum, optional), `is_city_owned` (bool, optional), `ada_compliant` (bool, optional), `zip_code` (string, optional), `open_to_public` (bool, optional).
Behavior: returns venues from the official Burbank venue list and Parks & Facilities Directory, filterable.
Return: `{ venues: [Venue...] }`.
Errors: `invalid_filter` for unknown venue_type.

### get_venue
Params: `venue_id` (string).
Return: full `venue` object including `rooms[]` when city-owned.
Errors: `not_found`.

### list_rooms
Params: `facility_id` (string).
Return: `{ facility, rooms: [Room...] }`.
Errors: `not_found`; `not_city_owned` if the venue is not city-owned.

### request_site_visit
Params: `applicant_id`, `venue_id`, `project_id` (optional), `purpose`, `preferred_dates` (array[date]).
Behavior: creates a `site_visit` in `requested` status. Enforces that preferred dates are not on a City-observed holiday and, for city-owned venues, fall within facility hours; for partner venues, within the venue's listed hours.
Return: created `site_visit`.
Errors: `applicant_not_found`, `venue_not_found`, `date_outside_booking_window`, `holiday_not_allowed`, `outside_facility_hours`.

### confirm_site_visit
Params: `site_visit_id`, `scheduled_date`, `scheduled_time`, `staff_id`.
Behavior: staff sets the confirmed slot; status → `scheduled`. (Appointments are made through the Parks & Recreation Administrative Office, 150 N. Third Street, (818) 238-5300.)
Return: updated `site_visit`.
Errors: `not_found`, `already_scheduled`, `outside_office_hours` (confirmations only Mon–Fri 8:00–4:30), `holiday_not_allowed`.

### complete_site_visit
Params: `site_visit_id`, `notes` (optional).
Behavior: status → `completed`; records notes.
Errors: `not_found`, `not_scheduled`.

### cancel_site_visit
Params: `site_visit_id`, `reason`.
Behavior: status → `canceled`.
Errors: `not_found`, `already_canceled`.

### schedule_tour
Params: `applicant_id`, `facility_id`, `scheduled_at` (datetime), `staff_id`.
Behavior: creates a guided `tour` of a city-owned facility with department staff escort; only city-owned venues are tour-able ("If you are interested in connecting with a city-owned space but are not sure who to contact, please email..." — the Department coordinates city spaces). Enforces facility hours and no City holidays.
Return: created `tour`.
Errors: `not_city_owned`, `outside_facility_hours`, `holiday_not_allowed`, `staff_unavailable`.

### record_tour_stop
Params: `tour_id`, `room_id`, `note` (optional).
Behavior: appends `room_id` to `tour.rooms_visited`; tour status → `in_progress`.
Errors: `not_found`, `not_scheduled`, `room_not_in_facility`.

### complete_tour
Params: `tour_id`, `outcome` (string), `notes` (optional).
Behavior: status → `completed`; stores outcome/notes.
Errors: `not_found`, `already_completed`.

### cancel_tour
Params: `tour_id`, `reason`.
Behavior: status → `canceled`.
Errors: `not_found`, `already_canceled`.

### generate_venue_letter
Params: `project_id`, `venue_id`, `format` (enum, default `template`), `on_letterhead` (bool), `venue_representative_name`, `venue_representative_title`, `intended_start_date`, `intended_end_date`, `project_description_excerpt`.
Behavior: renders the Venue Letter of Intent from the official sample template fields (see Response Examples) and creates a `venue_letter_of_intent` in `draft`; returns the rendered letter text plus `document_url`.
Errors: `project_not_found`, `venue_not_found`, `venue_not_open_to_public`, `venue_not_ada_compliant`, `dates_outside_project_period` (must be within the grant cycle's project period), `zip_not_burbank`.

### sign_venue_letter
Params: `letter_id`, `signed_by_name`, `signed_by_title`, `on_behalf_of` (venue name), `signed_at` (datetime, default now).
Behavior: status → `signed`; records signature. For city-owned venues the signer must be department staff or a facility manager.
Errors: `not_found`, `already_signed`, `signer_required`.

### get_venue_letter
Params: `letter_id`.
Return: full letter object including rendered body text.
Errors: `not_found`.

### check_letter_compliance
Params: `letter_id`.
Behavior: validates against grant rules: venue `open_to_public` + `ada_compliant`; Burbank zip; intended dates within project period; `format` in template/email/letter; `status` == signed. Returns a report of pass/fail per rule (FAQ: letter "optional, it is highly recommended"; guidelines: "A copy of an email or letter from the venue is also acceptable").
Return: `{ compliant: bool, checks: [{rule, passed, message}] }`.
Errors: `not_found`.

### list_site_visits / list_tours / list_letters
Params: `applicant_id`, `status` (optional).
Return: arrays of the respective entities.
Errors: `applicant_not_found`.

### get_grant_cycle
Params: none (or `cycle_id`).
Return: current `grant_cycle` with all important dates.

## 5. State & Rules

### Site visit lifecycle
`requested → scheduled → completed | canceled` (terminal states: `completed`, `canceled`). Only `scheduled` visits can be completed. `request_site_visit` may be called only for dates within the reservation booking window: "Reservations can be made three (3) months in advance and no later than two (2) weeks or 10 business days in advance" (park-permits page); confirmations by staff only during Reservation Office Hours **Mon–Fri 8:00 a.m.–4:30 p.m.**; **no permits/site visits on City Observed Holidays** ("The Parks and Recreation Department does not issue park/facility reservation permits on City Observed Holidays").

### Tour rules
- Tours are only for **city-owned facilities** under Parks & Recreation/Community Services.
- Tours require a staff escort and scheduled appointment ("Monday - Friday 8:00 a.m. - 4:30 p.m. (appointments encouraged)").
- Tours must fall within the facility's posted hours (e.g., Ovrom Community Center Mon–Thu 9am–9pm, Fri 9am–5pm, Sat 9am–4pm; Betsy Lueke Mon–Thu 9am–9pm, Fri 9am–7pm, Sat 9am–1pm).
- Park property use is otherwise limited: "it is unlawful to be in the parks between 10:00 p.m. and 6:00 a.m." without a permit (BMC 5-3-410) — outdoor areas toured between sunrise and sunset.

### Venue Letter of Intent rules
- Letter is written **by the venue** and signed by the venue representative; the model also captures the applicant's signature block (Culver City analog: "Venue Letter of Intent – signed by applicant and venue representative").
- Accepted formats: the official **sample Venue Letter of Intent template**, **or** "A copy of an email or letter from the venue" (guidelines).
- Required content: venue identity/letterhead, applicant/project identification, the project the venue agrees to host, intended dates, signature + name + title + date.
- **Optional but highly recommended** (FAQ 2025: "While a venue letter of intent is optional, it is highly recommended."), though the application upload list lists "Venue Letter of Intent" as a required upload for both applicant types — implement as: missing letter sets `check_letter_compliance` to a warning, not a hard block.
- The venue must be **open to the public during normal business hours** and **ADA-compliant**.
- Intended dates must fall within the grant project period (March 1, 2026 – February 28, 2027 for the 2025 cycle).
- Venue must be in a Burbank zip code; projects "must be completed in the City of Burbank" (zip list 91501–91526 per FAQ).
- For city-owned venues, the letter is signed by the department/facility representative (P&R Administrative Office, (818) 238-5300).

### Grant cycle temporal rules (2025 cycle, source: program page)
- Applications due **Friday, October 17, 2025, no later than 5pm PST** — `generate_venue_letter`/`submit` after deadline fails.
- Panel review November–December 2025; notification week of January 5, 2026.
- Project period **March 1, 2026 – February 28, 2027** — all `intended_start_date`/`intended_end_date` must be within this window.
- Staff "cannot guarantee a response for questions sent after Monday, October 13, 2025" (applies to `confirm_site_visit`/`schedule_tour` requests made late in the cycle).

### Eligibility gates (applied by applicant/project creation)
- Applicants based in LA County; projects completed in Burbank serving Burbank residents/businesses/visitors.
- Individuals: 21+, ≥2 years practicing.
- Organizations: 501(c)(3) with arts/culture primary mission, ≥2 years public programming.
- "Only one application per project will be accepted"; "City of Burbank elected and appointed officials, employees and immediate family members are not eligible to apply."

## 6. Reference Data

### 6.1 Venue reference table (10–20 entries; source: burbankarts.com/spaces-places/venue-rentals + Parks & Facilities Directory)
| name | address | zip | venue_type | capacity | is_city_owned | open_to_public | ada | notes |
|---|---|---|---|---|---|---|---|---|
| Betsy Lueke Creative Arts Center Gallery | 1100 W. Clark Ave | 91506 | art_gallery | – | true | true | true | "Pottery studio, classroom and art gallery"; (818) 238-5397 |
| Boys and Girls Club of Burbank | 300 E. Angeleno Ave | 91502 | hall | – | false | true | true | Gym $70–100/hr; Warner Bros. Performing Arts Center; (818) 842-9333 |
| Buena Vista Branch Public Library | 300 N Buena Vista St | 91505 | library | – | true (City) | true | true | Meeting Room application; (818) 238-5551 |
| The Colony Theatre | 555 N 3rd St | 91502 | theater | – | false | true | true | rentals@colonytheatre.org; (818) 558-7000 |
| First Christian Church | 221 South Sixth Street | 91501 | place_of_worship | – | false | true | true | 2 Halls, Chapel, Lounge Room, Classroom; (818) 845-7459 |
| First Presbyterian Church of Burbank | 521 E Olive Ave | 91501 | place_of_worship | – | false | true | true | Courtyard, Large Auditorium w/stage, classrooms; (818) 842-5103 |
| Gary Marshall Theater | 4252 Riverside Drive | 91505 | theater | 130 | false | true | true | Screen/projector available; (818) 955-8004 |
| LA Connection Comedy Theatre | 3435 W Magnolia Blvd | 91505 | theater | 80+ | false | true | true | (818) 710-1320 ext. 3 |
| Lincoln Beer Company | 3083 N. Lima St. | 91504 | brewery | 138 | false | true | true | Indoor/outdoor, A/V; (818) 861-7169 |
| Ovrom Community Center | 601 S. San Fernando Boulevard | 91502 | community_center | – | true | true | true | Basketball Court (lighted), Picnic Tables, Playground, Restrooms; (818) 238-5435 |
| McCambridge Recreation Center | 1515 N. Glenoaks Boulevard | 91504 | recreation_center | – | true | true | true | Gym; (818) 238-5378 |
| Olive Recreation Center | 1111 W. Olive Avenue | 91506 | recreation_center | – | true | true | true | Gym; (818) 238-5385 |
| Mary Alvord Recreation Center | 3201 W. Verdugo Avenue | 91505 | recreation_center | – | true | true | true | Previously Verdugo Recreation Center; (818) 238-5390 |
| Salit Conservatory of Music | 1001 W Riverside Dr | 91506 | music_school | 120 | false | true | true | 2,000 sq ft recital hall; (818) 967-7952 |
| Stough Canyon Park | 1335 Lockheed View Drive | 91504 | park | – | true | true | true | Grantee venue 2024; Nature Center (818) 238-5440 |
| Stu Space Burbank | 820 N. Hollywood Way | 91505 | studio | 100 | false | true | true | 1,900 sq ft; rates start $160/hr |
| The Victory Theatre Center | 3326 West Victory Blvd | 91505 | theater | 93 | false | true | true | Big Victory 93, Little Victory 48; (818) 841-4404 |
| Burbank Town Center | 201 E Magnolia Blvd | 91502 | mall | – | false | true | true | Indoor and outdoor space; (818) 566-8556 |

### 6.2 Grant cycle table (2025 cycle)
| milestone | date/time |
|---|---|
| Grant Opportunity Opens | Tuesday, September 9, 2025 |
| Application Workshop | Wednesday, September 17, 2025 4:00pm–5:00pm |
| Office Hours Workshop/Q&A | Wednesday, October 1, 2025 11:00am |
| Applications Due | Friday, October 17, 2025, 5pm PST |
| Panel Review | November 2025 – December 2025 |
| Grant Recipient Notification | Week of January 5, 2026 |
| Project Period | March 1, 2026 – February 28, 2027 |

### 6.3 Review criteria (source: program page)
| criterion | points |
|---|---|
| Artistic Quality and Merit | 40 |
| Community Access and Impact | 30 |
| Project Viability/Managerial and Fiscal Competence | 20 |
| Cultural Equity & Inclusion | 10 |
| Burbank Residency Credit (automatic if Burbank-based) | 5 |

### 6.4 Required uploads by applicant type (source: program page)
- **Individual Artist Uploads**: Proof of Residency (if claiming Burbank resident credit); Artist Resume/CV; **Venue Letter of Intent**; Two high quality work samples (video, audio, or images); Support Materials (optional, max 2).
- **Non-Profit Arts Organization Uploads**: Proof of Nonprofit Status IRS 501c3 letter; Board of Directors List; Most recent fiscal year Organizational Financial Statement; CA Secretary of State Active Nonprofit Status Screenshot; **Venue Letter of Intent**; Two high quality work samples; Support Materials (optional, max 2).

### 6.5 Burbank zip codes (source: FAQs PDF)
`91501, 91502, 91503, 91504, 91505, 91506, 91507, 91508, 91510, 91521, 91522, 91523, 91526`.

### 6.6 Documented rooms/spaces for city-owned facilities
- Betsy Lueke Creative Arts Center: `art_gallery` (monthly exhibits), `pottery_studio`, `classroom` (official venue listing).
- Ovrom Community Center/Park: `basketball_court` (lighted), `picnic_tables`, `playground`, `restrooms` (official page); 7,025 sq ft community center (DEA project page).
- McCambridge Recreation Center: `gym` (indoor courts directory), `community_room` (permit list).
- Olive Recreation Center, Mary Alvord Recreation Center: `gym` (indoor courts directory).

## 7. Response Examples

### 7.1 Verbatim source excerpts (authentic, for reference)
From the Community Arts Grant Program page (burbankca.gov/web/parks-recreation/burbank-community-arts-grant-program):
```
Individual Artist Uploads
- Proof of Residency (if claiming Burbank resident credit)
- Artist Resume/CV
- Venue Letter of Intent
- Two high quality work samples (video, audio, or images) of the project
- Support Materials (optional – max 2 articles, reviews, marketing materials, etc)

Non-Profit Arts Organization Uploads
- Proof of Nonprofit Status IRS 501c3 letter
- Board of Directors List (including officers, professional affiliation, and number of years on the board)
- Most recent fiscal year Organizational Financial Statement
- CA Secretary of State Active Nonprofit Status Screenshot
- Venue Letter of Intent
- Two high quality work samples (video, audio, or images) of the project
- Support Materials (optional – max 2 articles, reviews, marketing materials, etc)
```
From the guidelines PDF (indexed text): `A sample Venue Letter of Intent is available for use. A copy of an email or letter from the venue is also acceptable. PART 3 INSTRUCTIONS:`
From the FAQs 2025 (indexed text): `Q. I am not able to get a hold of my preferred venue. Is a Venue Letter required to apply? ... While a venue letter of intent is optional, it is highly recommended.`
From the application page: `The Community Arts Grant Program welcomes projects that take place in a variety of public spaces, including but not limited to community spaces, parks, places of worship, and local businesses as long as the venue is open to the public during normal business hours and ADA-compliant.`

### 7.2 `list_venues` response
```json
{
  "count": 3,
  "venues": [
    {
      "venue_id": "VEN-OVROM-0001",
      "name": "Ovrom Community Center",
      "address": "601 S. San Fernando Boulevard",
      "zip_code": "91502",
      "venue_type": "community_center",
      "capacity": null,
      "phone": "(818) 238-5435",
      "is_city_owned": true,
      "open_to_public": true,
      "ada_compliant": true,
      "hours": "Mon-Thu 9:00am-9:00pm; Fri 9:00am-5:00pm; Sat 9:00am-4:00pm; Sun Closed",
      "reservation_notes": "Basketball Court (lighted) | Picnic Tables | Playground | Restrooms. Park permits via Parks and Recreation Administrative Office, 150 N. Third Street, (818) 238-5300.",
      "rooms": [
        {"room_id": "RM-OVROM-01", "room_name": "Community Center", "room_type": "multipurpose", "permit_required": true, "permit_period_hours": 2},
        {"room_id": "RM-OVROM-02", "room_name": "Basketball Court (lighted)", "room_type": "outdoor_space", "permit_required": false, "permit_period_hours": 4}
      ]
    },
    {
      "venue_id": "VEN-BLUEKE-0002",
      "name": "Betsy Lueke Creative Arts Center Gallery",
      "address": "1100 W. Clark Avenue",
      "zip_code": "91506",
      "venue_type": "art_gallery",
      "capacity": null,
      "phone": "(818) 238-5397",
      "is_city_owned": true,
      "open_to_public": true,
      "ada_compliant": true,
      "hours": "Mon-Thu 9:00am-9:00pm; Fri 9:00am-7:00pm; Sat 9:00am-1:00pm",
      "reservation_notes": "Pottery studio, classroom and art gallery; hosts monthly gallery shows.",
      "rooms": [
        {"room_id": "RM-BLUEKE-01", "room_name": "Art Gallery", "room_type": "gallery", "permit_required": false, "permit_period_hours": null},
        {"room_id": "RM-BLUEKE-02", "room_name": "Pottery Studio", "room_type": "studio", "permit_required": true, "permit_period_hours": 2},
        {"room_id": "RM-BLUEKE-03", "room_name": "Classroom", "room_type": "classroom", "permit_required": true, "permit_period_hours": 2}
      ]
    },
    {
      "venue_id": "VEN-COLONY-0003",
      "name": "The Colony Theatre",
      "address": "555 N. 3rd St",
      "zip_code": "91502",
      "venue_type": "theater",
      "capacity": null,
      "phone": "(818) 558-7000",
      "is_city_owned": false,
      "open_to_public": true,
      "ada_compliant": true,
      "hours": "Varies by performance schedule",
      "reservation_notes": "Rental questionnaire online; email rentals@colonytheatre.org."
    }
  ]
}
```

### 7.3 `request_site_visit` → `confirm_site_visit`
```json
// POST request_site_visit
{
  "site_visit_id": "SV-1042",
  "applicant_id": "APL-0001",
  "venue_id": "VEN-OVROM-0001",
  "project_id": "PRJ-0007",
  "purpose": "Assess community center gallery space for the 'Burbank Film Frames' exhibition series",
  "preferred_dates": ["2025-09-25", "2025-09-26"],
  "status": "requested",
  "scheduled_date": null,
  "scheduled_time": null,
  "confirmed_by": null,
  "notes": null,
  "created_at": "2025-09-15T10:12:00Z"
}

// POST confirm_site_visit {site_visit_id:"SV-1042", scheduled_date:"2025-09-25", scheduled_time:"10:00 AM", staff_id:"STF-031"}
{
  "site_visit_id": "SV-1042",
  "status": "scheduled",
  "scheduled_date": "2025-09-25",
  "scheduled_time": "10:00 AM",
  "confirmed_by": "STF-031",
  "message": "Confirmed. Appointments are coordinated through the Parks and Recreation Administrative Office, 150 N. Third Street, (818) 238-5300."
}
```

### 7.4 `schedule_tour` + `record_tour_stop` + `complete_tour`
```json
// POST schedule_tour {applicant_id:"APL-0001", facility_id:"VEN-OVROM-0001", scheduled_at:"2025-09-25T10:00:00-07:00", staff_id:"STF-031"}
{
  "tour_id": "TR-0088",
  "applicant_id": "APL-0001",
  "facility_id": "VEN-OVROM-0001",
  "facility_name": "Ovrom Community Center",
  "scheduled_at": "2025-09-25T10:00:00-07:00",
  "staff_escort": "STF-031",
  "status": "scheduled",
  "rooms_visited": [],
  "notes": null,
  "outcome": null
}

// POST record_tour_stop {tour_id:"TR-0088", room_id:"RM-OVROM-01", note:"7,025 sq ft; good sightlines for a film screening"}
// POST record_tour_stop {tour_id:"TR-0088", room_id:"RM-OVROM-02", note:"Lighted basketball court; could host outdoor installation"}
// POST complete_tour {tour_id:"TR-0088", outcome:"Venue suitable", notes:"Accessible entry; staff will sign Venue Letter of Intent."}
{
  "tour_id": "TR-0088",
  "status": "completed",
  "rooms_visited": ["RM-OVROM-01", "RM-OVROM-02"],
  "outcome": "Venue suitable",
  "notes": "Accessible entry; staff will sign Venue Letter of Intent."
}
```

### 7.5 `generate_venue_letter` — rendered Venue Letter of Intent
The generated artifact reproduces the official **sample Venue Letter of Intent template** (burbankca.gov/documents/d/parks-recreation/venue-letter-of-intent-template, DOCX). The template's fillable fields, as reproduced by the environment:
```json
{
  "letter_id": "LOI-0301",
  "project_id": "PRJ-0007",
  "applicant_id": "APL-0001",
  "venue_id": "VEN-OVROM-0001",
  "format": "template",
  "on_letterhead": true,
  "venue_representative_name": "M. Rivera",
  "venue_representative_title": "Facility Coordinator, Parks and Recreation",
  "intended_start_date": "2026-05-01",
  "intended_end_date": "2026-05-31",
  "status": "draft",
  "rendered_letter": "--- VENUE LETTER OF INTENT ---\n[VENUE LETTERHEAD]\nCity of Burbank Parks and Recreation Department\nRobert R. Ovrom Community Center\n601 S. San Fernando Boulevard, Burbank, CA 91502\n(818) 238-5435\n\nDate: September 25, 2025\n\nRe: Letter of Intent to Host [PROJECT TITLE] — Community Arts Grant Application\n\nTo Whom It May Concern:\n\n[VENUE NAME] confirms its intent to host [PROJECT TITLE] by [APPLICANT NAME], scheduled for the period [INTENDED START DATE] through [INTENDED END DATE] at [VENUE ADDRESS].\n\nThe project will be open to the general public during normal business hours and the venue is ADA-compliant. This letter is submitted in support of the applicant's City of Burbank Community Arts Grant application.\n\nSincerely,\n\n________________________\n[VENUE REPRESENTATIVE NAME]\n[VENUE REPRESENTATIVE TITLE]\nDate: ________________________\n\nApplicant acknowledgment:\n________________________\n[APPLICANT NAME]\n"
}
```

### 7.6 `sign_venue_letter` + `check_letter_compliance`
```json
// POST sign_venue_letter {letter_id:"LOI-0301", signed_by_name:"M. Rivera", signed_by_title:"Facility Coordinator, Parks and Recreation", on_behalf_of:"Ovrom Community Center", signed_at:"2025-09-25T15:30:00-07:00"}
{
  "letter_id": "LOI-0301",
  "status": "signed",
  "signed_at": "2025-09-25T15:30:00-07:00",
  "document_url": "https://api.burbank.example/letters/LOI-0301.pdf"
}

// POST check_letter_compliance {letter_id:"LOI-0301"}
{
  "letter_id": "LOI-0301",
  "compliant": true,
  "checks": [
    {"rule": "venue_open_to_public", "passed": true},
    {"rule": "venue_ada_compliant", "passed": true},
    {"rule": "venue_in_burbank_zip", "passed": true, "zip_code": "91502"},
    {"rule": "dates_within_project_period", "passed": true, "project_period": "2026-03-01..2027-02-28"},
    {"rule": "format_acceptable", "passed": true, "format": "template"},
    {"rule": "signed_by_venue_representative", "passed": true}
  ]
}
```

### 7.7 `get_grant_cycle` response
```json
{
  "cycle_id": "2025",
  "opens_on": "2025-09-09",
  "workshop_date": "2025-09-17T16:00:00-07:00",
  "office_hours_workshop": "2025-10-01T11:00:00-07:00",
  "application_deadline": "2025-10-17T17:00:00-07:00",
  "panel_review_window": "November 2025 - December 2025",
  "notification_week": "Week of January 5, 2026",
  "project_period_start": "2026-03-01",
  "project_period_end": "2027-02-28",
  "grant_min": 1000,
  "grant_max": 5000,
  "application_url": "https://form.jotform.com/252298138360157"
}
```

---
**Primary sources**: City of Burbank — Community Arts Grant Program page (burbankca.gov/web/parks-recreation/burbank-community-arts-grant-program); Community Arts Grant Application page (…/community-arts-grant-application); Grant Guidelines PDF (…/burbank-community-arts-grant_guidelines-2-pdf); FAQs 2025 (…/FAQs+2025+.pdf); Park Reservations & Permits (…/park-permits); Parks & Facilities Directory (…/parks-and-facilities-directory); Robert R. Ovrom Community Center page; Rent a Public Facility (burbankca.gov/facilities-for-public-reservation); Burbank Arts venue rentals list (burbankarts.com/spaces-places/venue-rentals); Project Budget Template PDF; Culver City Performing Arts Grant guidelines (analog for the "signed by applicant and venue representative" signature block). Note: the official Venue Letter of Intent template is distributed as a DOCX whose body text is not web-indexed; this spec reproduces its documented field set and the guidelines' acceptance language verbatim where available.