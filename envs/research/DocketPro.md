# Legal Practice Management & E-Filing Platform — Research Report

## 1. Existing-Environment Analysis

**Covered domains and their systems:**

| Domain | Systems | Depth |
|--------|---------|-------|
| Academic | LearnHub (Canvas LMS) | Deep — users, terms, courses, sections, enrollments, assignments, submissions, rubrics, grading |
| Code | DevPlatform (GitHub) | Deep — repos, branches, issues, PRs, workflows, releases, branch protection |
| Energy | GridFlow (DERM) | Deep — sites, solar/battery/EV/HVAC assets, DR programs, dispatch schedules, tariffs |
| Film | CinemaPro (movie theater booking) | Medium — movies, showtimes, seats, tickets, concessions, orders |
| Finance | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing (Stripe), SubManager, SubscriptionManagement (Stripe Billing) | Very deep — full payment lifecycle with 4+ variants |
| Gaming | GameStore (Steamworks) | Deep — apps, packages, players, achievements, items, market, workshop, sales |
| Health | HealthBridge (FHIR/EHR) | Deep — patients, practitioners, appointments, encounters, medications, observations, insurance, consent |
| IP | DnsManager (Route 53) | Deep — hosted zones, record sets, health checks, DNSSEC, CIDR collections |
| Resource | BucketManager (S3), CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM (AWS compute) | Deep — object storage, CDN, EC2, VPC, security groups |
| Security | IAManager (AWS IAM) | Deep — users, groups, roles, policies, permissions boundaries, simulation |
| Social Media | SocialConnect (X/Twitter) | Deep — posts, likes, reposts, bookmarks, DMs, spaces, lists, trends |
| Travel | ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard | Very deep — 11 environments across all travel verticals |

**Gaps identified:**

- **legal**: Completely uncovered domain. No environments exist.
- **environment**: Completely uncovered.
- **agriculture**: Completely uncovered.
- **business**: Completely uncovered (CRM, ERP, project management).

**Why legal is the most compelling gap:**

1. **Zero coverage** — no other domain among the 13 covered is as rich and entirely missing.
2. **Inherent complexity** — legal workflows have multi-entity state machines (case lifecycle: filed → served → discovery → motions → trial → judgment → appeal), cross-entity dependencies (conflict checks reference every contact and matter), temporal constraints (statutes of limitations, FRCP deadlines, court-imposed scheduling orders), financial rules (trust accounting/IOLTA with three-way reconciliation), and regulatory compliance (bar rules, ethical walls).
3. **Real-world APIs** — PACER/CM-ECF (federal court e-filing), Clio Manage API v4, Elite 3E API, MyCase Open API, Smokeball API, PracticePanther API — all provide rich, well-documented REST endpoints.
4. **Adjacency to existing domains** — legal practice management touches finance (trust accounting, billing), security (conflict checking, ethical walls), health (document management), and travel (court appearances as calendar events).

## 2. Proposed Research Directions

### Direction A: **DocketPro** — Legal Practice Management & E-Filing Platform
**Domain:** legal

A comprehensive platform that bridges law-firm practice management (matters, clients, time/billing, calendars, documents) with court case management (docketing, e-filing, case lifecycle). Modeled on Clio + PACER/CM-ECF.

### Direction B: **CarbonLedger** — Environmental Carbon Credit Marketplace
**Domain:** environment

A carbon offset and emissions tracking platform. Interesting but less complex state machines than legal.

### Direction C: **AgriManager** — Agricultural Farm Management Platform
**Domain:** agriculture

Crop planning, livestock tracking, supply chain management. Rich but more domain-specific than legal.

### ✦ Committed Direction: **DocketPro** (Legal)

**Why:** The legal domain offers the richest untapped complexity — multi-party configurations (plaintiff, defendant, attorneys, judges, third parties), multi-state case lifecycles, financial trust accounting with compliance rules, court-rule-based deadline calculation, conflict-of-interest ethics checks, and document-heavy docket management. The PACER/CM-ECF ecosystem from the US federal courts and the Clio legal practice management platform provide authentic, well-documented real-world APIs to model.

---

## 3. Overview

**DocketPro** is a legal practice management and court filing platform. It serves two interconnected user groups:

1. **Law Firms** — manage clients, matters (cases), contacts (parties, witnesses, experts, opposing counsel), time/expense tracking, trust accounting (IOLTA), billing/invoicing, calendar events (court appearances, deadlines), tasks, documents, and conflict-of-interest checks.
2. **Courts** — manage dockets (chronological case records), electronic filings, case lifecycle (civil, criminal, bankruptcy, appellate types), parties and attorneys of record, hearing scheduling, and orders/judgments.

**Core resources and their relationships:**

- **LawFirm** → has **Attorneys** (with bar numbers, practice areas)
- **Contact** (individuals and organizations: clients, opposing parties, witnesses, experts, judges, courts)
- **Matter** (the central entity — a legal case or engagement) → belongs to a **LawFirm**, has **Contacts** as parties/representatives, contains **DocketEntries**, **Documents**, **CalendarEvents**, **TimeEntries**, **Tasks**
- **ConflictCheck** → scans all Contacts and Matters for potential conflicts before accepting new business
- **TrustAccount** (IOLTA) → holds client funds, requires three-way reconciliation (bank statement, client ledger, trust journal)
- **Invoice** → generated from billable TimeEntries and Expenses on a Matter
- **Court**, **Judge**, **DocketEntry**, **Document** — court-side entities that mirror PACER/CM-ECF

---

## 4. Research Findings

### 4.1 PACER/CM-ECF (Federal Court System)
From pacer.uscourts.gov, uscourts.gov, developer resources:

- **Case types**: civil (cv), criminal (cr), bankruptcy (bk), appellate (ap), multi-district litigation (mdl)
- **Case lifecycle**: filed → (service → answer/motion → discovery → motions → pretrial → trial → judgment → appeal) or (dismissed / settled / default judgment)
- **Docket entries**: chronological log of every filing (complaint, answer, motion, order, notice, etc.) with standardized event codes and abbreviations
- **Civil case flow**: complaint filed → service of process → answer/motion to dismiss → case management conference → discovery → dispositive motions → pretrial → trial → judgment
- **FRCP deadlines**: 21 days to answer after service (FRCP 12), 30 days after close of discovery for summary judgment (FRCP 56), 3 additional days for electronic service (FRCP 6(d))
- **Nature of suit codes**: standardized categories (e.g., 190 — Contract: Other, 440 — Civil Rights: Other)
- **Bankruptcy chapters**: 7 (liquidation), 11 (reorganization), 13 (individual debt adjustment)
- **Authentication**: PACER Authentication API returns a token for automated access
- **PCL API**: search by case number, party name, nature of suit, date range, court type

### 4.2 Clio Manage API v4 (Legal Practice Management)
From docs.developers.clio.com:

- **Matters**: central entity with description, client, status (open/pending/closed), practice area, open date, close date
- **Contacts**: people and companies with types (client, opposing party, witness, expert, judge, co-counsel)
- **Activities**: time entries (quantity in seconds, rate, billable/non-billable) and expense entries
- **Calendar Entries**: events with start/end, matter association, location, type (hearing, meeting, deadline, deposition)
- **Tasks**: name, description, due date, assignee, priority, matter association
- **Bills**: invoices with line items, state (draft/pending/paid/written_off), balance
- **Documents**: folders with file attachments, matter association
- **Trust Accounts**: bank accounts, transactions, running balances, matter associations
- **Conflict Checks**: search by name, company, keyword across all contacts and matters

### 4.3 Elite 3E API (Enterprise Legal Management)
From developerportal.elite.com:

- **Entity**: core person/organization record used as basis for Client, Timekeeper, Contact, Payor, Vendor
- **Matter**: rates, practice types, billing attorneys, descriptions, billing instructions
- **Time Entry**: task-based billing with phase/task/activity codes
- **Cost Entry**: expenses (copying, postage, travel)
- **Conflicts**: New Business Intake with customizable workflow routing, powerful search for potential conflicts
- **Client**: people and companies for whom services are performed

### 4.4 IOLTA / Trust Accounting Rules
From American Bar Association, state bar requirements:

- **Monthly reconciliation**: three-way — bank statement balance, client ledger total, trust account journal total
- **Retention**: 5-7 years of records
- **Overdraft notification**: banks must report overdrafts to state bar
- **Interest**: nominal/short-term funds go to IOLTA; client-benefitting funds go to non-IOLTA trust account
- **Designated licensee**: responsible attorney for each trust account
- **Client ledger**: must track each client's funds separately with running balance

### 4.5 Federal Rules of Civil Procedure Deadlines
From uscourts.gov, law.cornell.edu:

- **FRCP 6**: time computation — exclude triggering day, count all days, if last day falls on weekend/holiday → next business day; +3 days for electronic service
- **FRCP 12**: answer due 21 days after service; motion to dismiss due before answer
- **FRCP 26**: initial disclosures due 14 days after Rule 26(f) conference
- **FRCP 56**: summary judgment may be filed at any time until 30 days after close of discovery
- **Statutes of limitations**: vary by claim type (typically 2-6 years for civil)

---

## 5. Entities

### LawFirm
The organization that practices law.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| firm_id | string | Auto-generated prefix `frm_` | — | Unique firm identifier |
| name | string | 1-200 chars, unique | — | Law firm legal name |
| ein | string | 9 digits, format `XX-XXXXXXX` | — | Employer Identification Number / Tax ID |
| phone | string | E.164 format, max 20 chars | — | Main firm phone |
| address | dict | {line1, line2, city, state, postal_code, country} | — | Physical address |
| state_bar_id | string | 1-50 chars | — | State bar/regulator identifier |
| practice_areas | list[string] | Max 20 | [] | Areas of law practiced |
| is_active | boolean | — | true | Whether the firm is active |

### Attorney
A lawyer who works at a firm.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| attorney_id | string | Auto-generated prefix `atty_` | — | Unique attorney identifier |
| firm_id | string | FK to LawFirm | — | Employing firm |
| first_name | string | 1-100 chars | — | Given name |
| last_name | string | 1-100 chars | — | Family name |
| email | string | Valid email, max 512 chars | — | Professional email |
| phone | string | E.164 format | — | Direct phone line |
| bar_number | string | 1-20 chars, unique per state | — | State bar license number |
| bar_state | string | ISO 3166-2 state code | — | State where admitted to bar |
| practice_areas | list[string] | Max 10 | [] | Attorney's practice specialties |
| role | string | partner, associate, of_counsel, contract, paralegal | associate | Position at firm |
| is_active | boolean | — | true | Whether actively practicing |
| has_dea_number | boolean | — | false | Whether DEA-registered for controlled substances |
| created_at | string | ISO 8601 | — | When created |

### Contact
A person or organization related to legal matters (clients, opposing parties, witnesses, experts, judges, courts, co-counsel, etc.).
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| contact_id | string | Auto-generated prefix `cnt_` | — | Unique contact identifier |
| firm_id | string | FK to LawFirm | — | Firm that owns this contact |
| type | string | person, company | person | Whether individual or organization |
| first_name | string | 1-100 chars (required if person) | — | Given name for individuals |
| last_name | string | 1-100 chars (required if person) | — | Family name for individuals |
| company_name | string | 1-200 chars (required if company) | — | Organization name |
| email | string | Valid email, max 512 chars | — | Primary email |
| phone | string | E.164 format | — | Primary phone |
| address | dict | {line1, line2, city, state, postal_code, country} | — | Primary address |
| relationship_types | list[string] | client, opposing_party, witness, expert, judge, court, co_counsel, vendor, insurance, other | [] | Role(s) this contact plays |
| is_client | boolean | — | false | Convenience flag |
| is_opposing_party | boolean | — | false | Convenience flag |
| date_of_birth | string | ISO 8601, nullable | — | DOB for individuals |
| ssn_last_four | string | 4 digits, nullable | — | Last 4 of SSN (for conflicts) |
| notes | string | Max 5000 chars | "" | Freeform notes |
| is_active | boolean | — | true | Whether contact record is active |
| created_at | string | ISO 8601 | — | When created |

### Matter
The central entity — a legal case, engagement, or file.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| matter_id | string | Auto-generated prefix `mat_` | — | Unique matter identifier |
| firm_id | string | FK to LawFirm | — | Owning firm |
| display_number | string | Auto-generated format `YY-NNNNN` | — | Client-facing matter number |
| title | string | 1-500 chars | — | Matter title/description |
| type | string | civil, criminal, family, corporate, immigration, real_estate, estate_planning, bankruptcy, intellectual_property, employment, personal_injury, appeals, other | other | Practice area category |
| status | string | intake, active, pending, stayed, closed, archived | intake | Lifecycle state |
| open_date | string | ISO 8601 date | — | Date matter was opened |
| close_date | string | ISO 8601 date, nullable | — | Date matter was closed |
| statute_of_limitations_date | string | ISO 8601 date, nullable | — | SOL deadline for filing |
| court_id | string | FK to Court, nullable | — | Court where case is filed |
| judge_id | string | FK to Contact (type=judge), nullable | — | Assigned judge |
| case_number | string | 1-50 chars, nullable | — | Court case number (e.g., `1:24-cv-01234`) |
| lead_attorney_id | string | FK to Attorney | — | Primary responsible attorney |
| client_contact_id | string | FK to Contact | — | Primary client |
| opposing_party_contact_ids | list[string] | FK to Contact, max 50 | [] | Opposing parties |
| opposing_counsel_contact_ids | list[string] | FK to Contact, max 50 | [] | Opposing counsel |
| billing_method | string | hourly, flat_fee, contingency, retainer, pro_bono | hourly | How fees are charged |
| hourly_rate_cents | integer | 0-1000000 | 0 | Default hourly rate in cents |
| contingency_percentage | float | 0.0-100.0 | 0.0 | Contingency fee % |
| billable_status | string | billable, non_billable, pro_bono | billable | Default billing status |
| is_conflict_cleared | boolean | — | false | Whether conflict check passed |
| conflict_check_id | string | FK to ConflictCheck, nullable | — | Last conflict check reference |
| notes | string | Max 10000 chars | "" | Internal case notes |
| is_confidential | boolean | — | false | Whether matter is subject to protective order |
| created_at | string | ISO 8601 | — | When created |
| updated_at | string | ISO 8601 | — | Last modification |

### ContactMatterRole
Junction table — assigns contacts to matters with specific roles.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| contact_matter_role_id | string | Auto-generated | — | Unique identifier |
| matter_id | string | FK to Matter | — | Associated matter |
| contact_id | string | FK to Contact | — | Associated contact |
| role | string | client, plaintiff, defendant, third_party, witness, expert, judge, mediator, attorney_representing, co_counsel, guardian_ad_litem, insurance_adjuster, other | client | Contact's role in this matter |
| is_active | boolean | — | true | Whether role is current |

### DocketEntry
A chronological entry on a case docket — mirroring PACER/CM-ECF docket entries.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| docket_entry_id | string | Auto-generated prefix `dkt_` | — | Unique identifier |
| matter_id | string | FK to Matter | — | Parent matter |
| entry_number | integer | Auto-increment per matter, starts at 1 | — | Sequential docket number |
| entry_date | string | ISO 8601 date | — | Date of the entry |
| entry_type | string | complaint, answer, motion, order, notice, discovery, stipulation, judgment, appeal, filing, minute_entry, other | filing | Type of docket entry |
| title | string | 1-500 chars | — | Entry title/description |
| filed_by | string | 1-200 chars | — | Party/filer name |
| filed_by_contact_id | string | FK to Contact, nullable | — | Party reference |
| text | string | Max 10000 chars | "" | Free-text description |
| document_id | string | FK to Document, nullable | — | Filed document attached |
| is_sealed | boolean | — | false | Whether entry is under seal |
| created_at | string | ISO 8601 | — | When entered |

### Document
A filed document associated with a docket entry or matter.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| document_id | string | Auto-generated prefix `doc_` | — | Unique identifier |
| matter_id | string | FK to Matter | — | Parent matter |
| docket_entry_id | string | FK to DocketEntry, nullable | — | Associated docket entry |
| file_name | string | 1-255 chars with extension | — | Original filename |
| file_size_bytes | integer | 0-52428800 (50 MB) | 0 | File size |
| document_type | string | pleading, motion, order, brief, exhibit, correspondence, discovery, contract, will, evidence, other | other | Category of document |
| uploaded_by_attorney_id | string | FK to Attorney | — | Attorney who uploaded |
| uploaded_at | string | ISO 8601 | — | Upload timestamp |
| is_sealed | boolean | — | false | Whether document is under seal |

### CalendarEvent
Court appearances, deadlines, meetings, and other calendar items.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| event_id | string | Auto-generated prefix `evt_` | — | Unique identifier |
| matter_id | string | FK to Matter | — | Associated matter |
| title | string | 1-500 chars | — | Event title |
| event_type | string | hearing, trial, mediation, deposition, conference, deadline, meeting, appointment, other | other | Type of event |
| start_datetime | string | ISO 8601 datetime | — | When event starts |
| end_datetime | string | ISO 8601 datetime, after start | — | When event ends |
| all_day | boolean | — | false | All-day event flag |
| location | string | Max 500 chars | — | Courtroom, address, or virtual link |
| court_room | string | Max 100 chars, nullable | — | Specific courtroom number |
| assigned_attorney_id | string | FK to Attorney | — | Attorney responsible |
| is_court_ordered | boolean | — | false | Whether set by court order |
| reminder_minutes_before | integer | 0-43200 | 60 | Minutes before to send reminder |
| status | string | scheduled, confirmed, completed, cancelled, rescheduled, continued | scheduled | Calendar status |
| notes | string | Max 5000 chars | "" | Event notes |
| created_at | string | ISO 8601 | — | When created |

### TimeEntry
Billable or non-billable time recorded against a matter.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| time_entry_id | string | Auto-generated prefix `tme_` | — | Unique identifier |
| matter_id | string | FK to Matter | — | Associated matter |
| attorney_id | string | FK to Attorney | — | Timekeeper |
| date | string | ISO 8601 date | — | Date work was performed |
| description | string | Max 5000 chars | "" | Description of work |
| quantity_seconds | integer | 1-86400 (24 hours) | 0 | Duration in seconds |
| rate_cents | integer | 0-1000000 | 0 | Billing rate in cents |
| calculated_amount_cents | integer | quantity_seconds * rate_cents / 3600 | — | Computed fee in cents |
| billable | boolean | — | true | Whether billable to client |
| is_billed | boolean | — | false | Whether included on an invoice |
| invoice_id | string | FK to Invoice, nullable | — | Invoice containing this entry |
| created_at | string | ISO 8601 | — | When entered |

### Expense
Out-of-pocket costs incurred on a matter.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| expense_id | string | Auto-generated prefix `exp_` | — | Unique identifier |
| matter_id | string | FK to Matter | — | Associated matter |
| attorney_id | string | FK to Attorney | — | Attorney who incurred |
| date | string | ISO 8601 date | — | Date of expense |
| description | string | Max 2000 chars | "" | What the expense was for |
| amount_cents | integer | 1-10000000 | 0 | Cost in cents |
| expense_type | string | filing_fee, service_fee, travel, copying, postage, expert_witness, court_reporter, investigation, other | other | Category |
| billable | boolean | — | true | Whether billable to client |
| is_billed | boolean | — | false | Whether on an invoice |
| invoice_id | string | FK to Invoice, nullable | — | Invoice reference |

### Invoice
A bill sent to a client for legal services and expenses.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| invoice_id | string | Auto-generated prefix `inv_` | — | Unique identifier |
| firm_id | string | FK to LawFirm | — | Billing firm |
| matter_id | string | FK to Matter | — | Matter billed |
| contact_id | string | FK to Contact (client) | — | Client billed |
| invoice_number | string | Auto-generated format `INV-YYYY-NNNNNN` | — | Display invoice number |
| status | string | draft, pending, sent, partially_paid, paid, written_off, void | draft | Lifecycle state |
| subtotal_cents | integer | >= 0 | 0 | Sum of all line items |
| tax_cents | integer | >= 0 | 0 | Tax amount |
| total_cents | integer | subtotal + tax | 0 | Total invoice amount |
| balance_due_cents | integer | total - payments | 0 | Outstanding balance |
| issued_date | string | ISO 8601 date, nullable | — | When sent to client |
| due_date | string | ISO 8601 date, nullable | — | Payment due date |
| paid_date | string | ISO 8601 date, nullable | — | Date fully paid |
| notes | string | Max 2000 chars | "" | Invoice memo |
| created_at | string | ISO 8601 | — | When created |

### TrustAccount (IOLTA)
A bank account holding client funds in trust, subject to bar regulations.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| trust_account_id | string | Auto-generated prefix `trs_` | — | Unique identifier |
| firm_id | string | FK to LawFirm | — | Owning firm |
| account_name | string | 1-200 chars | — | Bank account name |
| account_number_last_four | string | 4 digits | — | Last 4 digits of bank account |
| bank_name | string | 1-200 chars | — | Financial institution name |
| is_iolta | boolean | — | true | Whether this is an IOLTA account |
| current_balance_cents | integer | >= 0 | 0 | Total trust balance in cents |
| designated_licensee_id | string | FK to Attorney | — | Responsible attorney |
| status | string | active, closed | active | Account status |
| last_reconciliation_date | string | ISO 8601 date, nullable | — | Last three-way reconciliation |
| created_at | string | ISO 8601 | — | When opened |

### TrustTransaction
Individual entry in a trust account ledger.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| trust_transaction_id | string | Auto-generated prefix `trt_` | — | Unique identifier |
| trust_account_id | string | FK to TrustAccount | — | Parent account |
| matter_id | string | FK to Matter, nullable | — | Client matter (must have, unless general) |
| contact_id | string | FK to Contact (client) | — | Client whose funds are held |
| transaction_type | string | deposit, withdrawal, disbursement, transfer, interest, fee_reversal | deposit | Direction of funds |
| amount_cents | integer | > 0 | 0 | Transaction amount |
| running_balance_cents | integer | >= 0 | — | Balance after transaction |
| description | string | Max 1000 chars | "" | What the transaction is for |
| transaction_date | string | ISO 8601 date | — | Date of transaction |
| reference | string | Max 100 chars, nullable | — | Check number or reference |
| is_reconciled | boolean | — | false | Whether included in reconciliation |
| created_at | string | ISO 8601 | — | When recorded |

### ConflictCheck
A conflict-of-interest search against all firm contacts and matters.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| conflict_check_id | string | Auto-generated prefix `cnf_` | — | Unique identifier |
| firm_id | string | FK to LawFirm | — | Firm running the check |
| initiated_by_attorney_id | string | FK to Attorney | — | Attorney who requested |
| search_terms | list[dict] | [{type: person|company|keyword, first_name?, last_name?, company_name?, value?}] | — | What was searched |
| status | string | pending, in_progress, completed, expired | pending | Check lifecycle |
| result_summary | string | no_conflicts, potential_conflict_found, requires_review, error | — | Overall outcome |
| potential_matches | list[dict] | [{contact_id, matter_id?, match_type, match_field, confidence}] | [] | Matches found |
| conflict_status | string | cleared, flagged, escalated, waived | — | Resolution status |
| resolved_by_attorney_id | string | FK to Attorney, nullable | — | Who resolved the conflict |
| resolution_notes | string | Max 5000 chars | "" | Notes on resolution |
| expires_at | string | ISO 8601 datetime (3 days after creation) | — | When check auto-closes |
| created_at | string | ISO 8601 | — | When initiated |

### Task
A to-do item on a matter.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| task_id | string | Auto-generated prefix `tsk_` | — | Unique identifier |
| matter_id | string | FK to Matter | — | Associated matter |
| title | string | 1-500 chars | — | Task name |
| description | string | Max 5000 chars | "" | Detailed description |
| priority | integer | 1 (highest) - 5 (lowest) | 3 | Urgency level |
| status | string | not_started, in_progress, completed, cancelled, deferred | not_started | Completion state |
| assignee_attorney_id | string | FK to Attorney | — | Who is responsible |
| due_datetime | string | ISO 8601 datetime, nullable | — | Deadline |
| completed_at | string | ISO 8601 datetime, nullable | — | When completed |
| is_deadline_critical | boolean | — | false | Whether this is a court-ordered deadline |
| created_at | string | ISO 8601 | — | When created |

### Court
A court where cases are filed and heard.
| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| court_id | string | Auto-generated prefix `crt_` | — | Unique identifier |
| name | string | 1-300 chars | — | Full court name |
| court_type | string | federal_district, federal_appellate, federal_bankruptcy, federal_supreme, state_supreme, state_appellate, state_trial, state_family, state_probate, state_municipal, administrative | federal_district | Jurisdiction type |
| circuit | string | 1-50 chars, nullable | — | Federal circuit (e.g., Ninth Circuit) |
| district | string | 1-100 chars, nullable | — | District name (e.g., Northern District of California) |
| location | string | Max 500 chars | — | City, State |
| is_active | boolean | — | true | Whether court is operational |

---

## 6. Tools

### Firm & Attorney Management

**create_law_firm** — Creates a new law firm. Validates name uniqueness and EIN format. Returns LawFirm object.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| name | string | — | Law firm legal name (1-200 chars, unique) |
| ein | string | — | Employer Identification Number (XX-XXXXXXX) |
| phone | string | — | Main phone |
| address | dict | — | Physical address |
| state_bar_id | string | — | State bar identifier |
| practice_areas | list[string] | [] | Areas of law |

**create_attorney** — Creates an attorney at a firm. Bar number validated for uniqueness per state. Returns Attorney.

**update_attorney** — Updates mutable attorney fields.

**list_attorneys** — Paginated list, filtered by firm_id, practice_area, is_active.

### Contact Management

**create_contact** — Creates a person or company contact. Validates type, name fields. Returns Contact.

**update_contact** — Updates mutable fields. Cannot change type between person/company.

**search_contacts** — Full-text search across name, company_name, email, phone. Paginated.

**list_matter_contacts** — Lists contacts with their roles for a given matter. Paginated.

**add_contact_to_matter** — Associates a contact with a matter in a specific role. Returns ContactMatterRole. Fails if duplicate role assignment exists.

**remove_contact_from_matter** — Removes a contact-role association from a matter.

### Matter Management

**create_matter** — Creates a new matter in `intake` status. Validates firm, lead attorney, and client contact exist. Triggers a ConflictCheck if `is_conflict_cleared` is false. Auto-generates display_number. Returns Matter with ConflictCheck reference.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| firm_id | string | — | Owning firm |
| title | string | — | Matter title |
| type | string | other | Practice area |
| lead_attorney_id | string | — | Responsible attorney |
| client_contact_id | string | — | Primary client |
| opposing_party_contact_ids | list[string] | [] | Opposing parties |
| billing_method | string | hourly | Fee arrangement |
| hourly_rate_cents | integer | 0 | Default rate |
| court_id | string | null | Court where filed |
| case_number | string | null | Court case number |
| statute_of_limitations_date | string | null | SOL deadline |
| notes | string | "" | Internal notes |

**get_matter** — Returns full Matter with summary counts (docket entries, documents, time entries, calendar events, tasks, trust balance).

**update_matter_status** — Transitions matter status per state machine. See Rules section for transitions. Returns updated Matter.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| matter_id | string | — | Target matter |
| status | string | — | New status (intake/active/pending/stayed/closed/archived) |
| close_date | string | null | Required if status=closed |

**list_matters** — Paginated list with filters by firm, status, type, attorney, client, date range.

**delete_matter** — Soft-deletes (archives) a matter. Fails if there are unbilled TimeEntries or outstanding trust balances.

### Docket & Document Management

**create_docket_entry** — Adds a docket entry to a matter. Auto-increments entry_number. If a document is attached, creates the Document record. Returns DocketEntry.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| matter_id | string | — | Parent matter |
| entry_date | string | — | Date of entry |
| entry_type | string | filing | Type of docket entry |
| title | string | — | Entry description |
| filed_by | string | "" | Filer name |
| filed_by_contact_id | string | null | Filer reference |
| text | string | "" | Free text |
| is_sealed | boolean | false | Sealed flag |

**list_docket_entries** — Paginated, chronological list for a matter. Filtered by entry_type, date range.

**upload_document** — Uploads a document to a matter, optionally linked to a docket entry. Validates file size (max 50 MB). Returns Document.

**list_documents** — Paginated list for a matter, filtered by document_type.

### Calendar Events

**create_calendar_event** — Creates a calendar event on a matter. Validates start before end, no overlapping events for same attorney (unless all_day). Returns CalendarEvent.

**update_calendar_event_status** — Transitions calendar event status (scheduled → confirmed → completed; scheduled → cancelled). Rescheduled events create updated start/end times.

**list_calendar_events** — Filtered by matter, attorney, date range, event_type, status.

### Time & Expense Tracking

**create_time_entry** — Records billable/non-billable time. Validates quantity_seconds <= 86400 and attorney belongs to the matter's firm. Auto-calculates amount. Returns TimeEntry.

**create_expense** — Records an expense on a matter. Returns Expense.

**list_matter_time_entries** — Lists all time entries for a matter, with optional billable/invoice filters.

### Invoicing

**generate_invoice** — Generates an invoice from unbilled TimeEntries and Expenses on a matter. Transitions status to `draft`. Returns Invoice with all line items.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| matter_id | string | — | Matter to bill |
| include_time_entries_from | string | null | Start date for time entries |
| include_time_entries_to | string | null | End date for time entries |
| notes | string | "" | Invoice memo |

**send_invoice** — Transitions invoice from `draft` to `sent`, sets issued_date. Fails if invoice is already sent, paid, or void.

**record_invoice_payment** — Records a payment on an invoice. If total payment = balance_due, marks as `paid`. Partial payment = `partially_paid`.

**void_invoice** — Voids an invoice. All time entries and expenses become unbilled again.

### Trust Accounting

**create_trust_account** — Creates an IOLTA trust account. Records designated licensee. Returns TrustAccount.

**record_trust_deposit** — Records a client deposit into trust. Validates trust_account is active, amount > 0. Updates running balance. Fails if deposit would cause negative balance for any other client on same account.

**record_trust_disbursement** — Records a disbursement from trust. Validates sufficient balance for that client's ledger. Fails with insufficient_funds if running_balance - amount < 0.

**reconcile_trust_account** — Performs three-way reconciliation: checks that (bank_statement_balance == sum_of_client_ledgers == trust_journal_balance). Reports any discrepancies. Updates last_reconciliation_date.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| trust_account_id | string | — | Account to reconcile |
| bank_statement_balance_cents | integer | — | Per bank statement |
| statement_date | string | — | Statement date |
| unreconciled_difference_cents | integer | 0 | Allowed variance (for timing) |

**get_client_trust_balance** — Returns the trust balance for a specific client (sum of deposits - disbursements).

### Conflict Checking

**run_conflict_check** — Performs a conflict-of-interest search against all contacts and matters in the firm. Searches by person name (first+last), company name, phone, email, and address. Returns matches sorted by confidence score. Creates ConflictCheck record.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| firm_id | string | — | Firm to search |
| search_terms | list[dict] | — | Terms to search (persons, companies, keywords) |
| initiated_by_attorney_id | string | — | Who requested |

**resolve_conflict_check** — Marks a conflict check as cleared, flagged, escalated, or waived. If cleared, updates all associated matters' `is_conflict_cleared` to true.

**get_conflict_check** — Returns a conflict check with all potential matches.

### Court Operations

**create_court** — Creates a new court record.

**list_courts** — Paginated list, filtered by court_type.

### Task Management

**create_task** — Creates a task on a matter. Returns Task.

**update_task_status** — Transitions task status (not_started → in_progress → completed; any → cancelled).

**list_tasks** — Filtered by matter, assignee, status, priority, due date range.

---

## 7. Complexity Design

### Resource Lifecycles & State Machines

**Matter State Machine:**
```
intake ──(accept)──► active ──(hold)──► pending ──(resume)──► active
  │                    │                    │
  │                    ├──(stay_ordered)──► stayed ──(lift_stay)──► active
  │                    │
  ├──(reject)──► archived (terminal)
  │                    │
  └────────────────────► closed ──(reopen)──► active
                            │
                            └──► archived (terminal, 90 days after closed)
```

Transitions:
- `intake → active`: conflict check must be `cleared`; at least one client Contact must exist
- `intake → archived`: only allowed if no time entries exist and no trust balance
- `active → closed`: all time entries must be billed; trust balance for all clients must be zero
- `active → stayed`: requires a court order reference (court_id + case_number must be set)
- `closed → active`: only within 90 days of close_date; requires reason
- `closed → archived`: only after 90 days since close_date

### Rules

**R1 (Conflict-Check Prerequisite):** A matter cannot transition from `intake` to `active` unless a completed ConflictCheck exists for the matter's client, opposing parties, and opposing counsel with status `cleared` or `waived`. If the check has `potential_conflict_found`, the matter is blocked until an attorney with `partner` role resolves it.

**R2 (Trust-Account Three-Way Reconciliation):** A trust account must be reconciled monthly. If 35 days have passed since `last_reconciliation_date`, all disbursements from that account are blocked until reconciliation is performed. Reconciliation requires that bank_statement_balance == sum of all client ledger balances == trust journal sum. Any discrepancy > $1.00 (100 cents) must be flagged as an `unreconciled_difference` and prevents closure of the reconciliation until resolved.

**R3 (Client-Fund Segregation):** A trust disbursement for Client A cannot be approved if Client A's individual ledger balance (total deposits minus total disbursements) is less than the disbursement amount, even if the overall trust account has sufficient funds. Running balances per client must never go negative.

**R4 (Statute of Limitations Deadline Guard):** When a matter has a `statute_of_limitations_date` and the current date is within 30 days of that date, any attempt to change the matter's lead attorney generates a mandatory warning. If the SOL date has passed and the matter status is not `closed` or `archived`, the matter is automatically flagged with an `overdue_sol` alert visible on the matter and any docket entry creation is blocked.

**R5 (Invoice State Restrictions):** An invoice in `paid` status cannot be modified or have its line items changed. An invoice in `sent` status cannot have new line items added — corrections require voiding and regenerating. Voiding an invoice (`void` status) resets all associated TimeEntries and Expenses to `is_billed = false` so they can be re-invoiced.

**R6 (Court Deadline Computation):** When creating a CalendarEvent of type `hearing` or `conference` with a `court_room` set, the system must enforce that opposing counsel contacts are notified (simulated by requiring at least one `opposing_counsel_contact_id` on the matter). Court-ordered events cannot be cancelled — they require an `update_calendar_event_status` with a `rescheduled` transition and must reference a new event.

**R7 (Intake Hold for Pro Bono):** A matter with `billing_method = pro_bono` requires a partner-level attorney approval (tracked via a required `approving_attorney_id` field on the ConflictCheck resolution). Without this approval, the matter cannot leave `intake` status.

**R8 (Matter Archival):** A matter with outstanding (unbilled, non-zero) time entries or expenses cannot be archived. A matter with any trust balance (any client with non-zero running balance) cannot be archived. Archival requires the matter to have been in `closed` status for at least 90 days.

### Dependencies

**D1 (Create Matter → Conflict Check):** `create_matter` with a client contact automatically invokes `run_conflict_check` if the matter's `is_conflict_cleared` is false. The returned Matter includes the new ConflictCheck ID. The matter stays in `intake` until the check is resolved.

**D2 (Docket Entry → Matter Active State):** `create_docket_entry` requires the matter to be in `active` or `pending` status. If the matter is `stayed`, only entries of type `order` (lifting the stay) are permitted.

**D3 (Time Entry → Attorney on Firm):** `create_time_entry` validates that the `attorney_id` belongs to the same firm as the matter's `firm_id`. An attorney who is `is_active = false` cannot create time entries.

**D4 (Invoice → TimeEntry/Expense):** `generate_invoice` collects all unbilled (`is_billed = false`), billable (`billable = true`) TimeEntries and Expenses for the matter. Once the invoice is created (status `draft`), those items' `is_billed` flag is set to `true` and their `invoice_id` references the new invoice. If the invoice is voided, those flags revert.

**D5 (Contact Role → Conflict Search Scope):** When `run_conflict_check` is executed, the search scope automatically includes all contacts that share the same `company_name`, `phone`, or `email` as the search terms, plus all matters where those matching contacts appear in any role. This models how real conflict checking surfaces indirect connections.

**D6 (Trust Disbursement → Ledger Balance):** `record_trust_disbursement` first calculates the client's effective trust balance (sum of all `deposit` transactions minus sum of all `disbursement` transactions for that `contact_id` on that account). If the disbursement exceeds the available balance, the operation fails with `insufficient_funds`.

**D7 (Calendar Event → Attorney Availability):** `create_calendar_event` checks that the assigned attorney has no overlapping non-all-day events in the same date/time window. An overlap within 15 minutes of the start or end is considered a conflict. Court-ordered events (is_court_ordered=true) override this check but generate a warning.

**D8 (Close Matter → Zero Trust Balance):** `update_matter_status(status=closed)` checks that every client associated with the matter has a zero trust balance (via `get_client_trust_balance`). If any client has outstanding trust funds, the transition is blocked with a message listing which clients have balances and suggesting a refund disbursement.

### Constraints

**C1 (Contact Name Fields):** For `type=person`: `first_name` (1-100 chars) and `last_name` (1-100 chars) are both required. For `type=company`: `company_name` (1-200 chars) is required. Attempting to create a `person` contact without `last_name` fails.

**C2 (Matter Display Number Uniqueness):** Matter display numbers follow the format `YY-NNNNN` where YY is the last two digits of the year and NNNNN is a zero-padded sequential integer. Numbers are unique per firm per year — the sequence resets annually.

**C3 (Invoice Number Uniqueness):** Invoice numbers follow `INV-YYYY-NNNNNN` format, unique per firm. YYYY is the year the invoice is generated. Max 100,000 invoices per firm per year.

**C4 (Time Entry Maximum):** A single time entry cannot exceed 24 hours (86,400 seconds). A single attorney cannot log more than 24 hours of billable time across all matters on the same calendar date.

**C5 (Rate Range):** Billing rates must be between $0 and $10,000 per hour (0 to 1,000,000 cents). Flat fee matters have a maximum of $1,000,000 (100,000,000 cents).

**C6 (Conflict Check Expiry):** A ConflictCheck auto-expires 3 days after creation (expires_at). An expired check cannot be resolved — a new check must be run. This models the real Clio behavior where conflict checks automatically close after 3 days.

**C7 (Document Size):** Maximum document upload is 50 MB (52,428,800 bytes). Supported extensions: .pdf, .doc, .docx, .xls, .xlsx, .jpg, .jpeg, .png, .tif, .tiff, .txt. Attempts to upload larger files or unsupported types fail.

**C8 (Docket Entry Attachment):** A docket entry can have at most one attached document (representing the primary filing). Multiple documents for a single entry must be linked to the entry as separate docket entries with a suffix notation (e.g., entry 12, 12-1, 12-2).

**C9 (Trust Account Minimum):** A trust account cannot have only one attorney as designated licensee if that attorney leaves the firm. Transfer of designated licensee must happen within 30 days, or the account is automatically `closed`.

**C10 (Matter Party Limits):** A single matter can have at most 10 plaintiffs, 10 defendants, 5 attorneys of record per side, and 3 third-party defendants.

---

## 8. Reference Data

### Nature of Suit Codes (Civil)
| Code | Description |
|------|-------------|
| 110 | Contract: Insurance |
| 120 | Contract: Marine |
| 140 | Contract: Negotiable Instrument |
| 150 | Contract: Recovery of Overpayment |
| 151 | Contract: Medicare Act |
| 152 | Contract: Recovery of Defaulted Student Loan |
| 153 | Contract: Recovery of Overpayment of Veteran's Benefits |
| 190 | Contract: Other Contract |
| 195 | Contract: Franchise |
| 196 | Contract: Stockholder's Suit |
| 210 | Torts: Airplane |
| 220 | Torts: Assault, Libel & Slander |
| 230 | Torts: False Imprisonment |
| 240 | Torts: Products Liability |
| 245 | Torts: Negligence - Product Liability |
| 310 | Personal Property: Conversion |
| 320 | Personal Property: Fraud |
| 330 | Personal Property: RICO |
| 340 | Personal Property: Maritime |
| 350 | Personal Property: Motor Vehicle |
| 360 | Personal Property: Other |
| 410 | Civil Rights: Employment |
| 440 | Civil Rights: Other |
| 442 | Civil Rights: Jobs |
| 443 | Civil Rights: Housing/Accommodations |
| 444 | Civil Rights: Welfare |
| 445 | Civil Rights: Voting |
| 510 | Prisoner Petition: Motions to Vacate Sentence |
| 530 | Prisoner Petition: Habeas Corpus |
| 540 | Prisoner Petition: Mandamus & Other |
| 550 | Prisoner Petition: Civil Rights |
| 555 | Prisoner Petition: Prison Condition |
| 710 | Labor: Fair Labor Standards Act |
| 720 | Labor: Labor/Management Relations |
| 730 | Labor: Labor Management Reporting & Disclosure |
| 740 | Labor: Railway Labor Act |
| 790 | Labor: Other |
| 791 | Labor: Employee Retirement Income Security Act (ERISA) |
| 820 | Property Rights: Copyright |
| 830 | Property Rights: Patent |
| 840 | Property Rights: Trademark |
| 850 | Securities/Commodities/Exchange |
| 861 | Social Security: Health Insurance (Medicare) |
| 862 | Social Security: Black Lung |
| 863 | Social Security: DIWS |
| 864 | Social Security: SSID Title XVI |
| 865 | Social Security: RSI |
| 871 | Taxes: IRS-Third Party |
| 890 | Other Statutes: Commerce ICC Rates |
| 891 | Other Statutes: Agriculture Acts |
| 892 | Other Statutes: Economic Stabilization |
| 893 | Other Statutes: Environmental Matters |
| 894 | Other Statutes: Energy Allocation |
| 895 | Other Statutes: Freedom of Information Act |
| 900 | Other Statutes: Appeal of Fee Determination |
| 950 | Other Statutes: Constitutionality of State Statutes |

### Bankruptcy Chapters
| Chapter | Name | Description |
|---------|------|-------------|
| 7 | Liquidation | Individual/business asset liquidation |
| 9 | Municipality Adjustment | Municipal debt adjustment |
| 11 | Reorganization | Business reorganization |
| 12 | Family Farmer/Fisherman | Adjusted debt for family farms |
| 13 | Individual Debt Adjustment | Wage earner repayment plan |
| 15 | Ancillary/Cross-Border | International bankruptcy proceedings |

### Common Court Abbreviations (District)
| Code | Court Name |
|------|-----------|
| cacd | C.D. California (Los Angeles) |
| cand | N.D. California (San Francisco) |
| casd | S.D. California (San Diego) |
| dcd | District of Columbia |
| flmd | M.D. Florida (Tampa) |
| flsd | S.D. Florida (Miami) |
| ilnd | N.D. Illinois (Chicago) |
| ma | District of Massachusetts |
| mdd | District of Maryland |
| njd | District of New Jersey |
| nysd | S.D. New York (Manhattan) |
| nyed | E.D. New York (Brooklyn) |
| paed | E.D. Pennsylvania (Philadelphia) |
| txnd | N.D. Texas (Dallas) |
| txwd | W.D. Texas (Austin/San Antonio) |
| txed | E.D. Texas (Tyler) |

### Docket Entry Types (CM/ECF Standard)
| Code | Description |
|------|-------------|
| cmp | Complaint |
| ans | Answer |
| amdcmp | Amended Complaint |
| mot | Motion (Generic) |
| motdism | Motion to Dismiss |
| motmsj | Motion for Summary Judgment |
| motcmp | Motion to Compel |
| resp | Response to Motion |
| order | Order |
| jgm | Judgment |
| notice | Notice (Generic) |
| discov | Discovery |
| stip | Stipulation |
| minutes | Minute Entry |
| appeal | Notice of Appeal |
| subpoena | Subpoena |
| sched | Scheduling Order |
| sealcs | Order Sealing Case |
| staycs | Order Staying Case |
| ropncs | Order Reopening Case |

### Practice Areas
| Code | Name |
|------|------|
| civil_litigation | Civil Litigation |
| criminal_defense | Criminal Defense |
| family_law | Family Law |
| estate_planning | Estate Planning & Probate |
| real_estate | Real Estate |
| corporate | Corporate & Business |
| immigration | Immigration |
| intellectual_property | Intellectual Property |
| employment | Employment & Labor |
| personal_injury | Personal Injury |
| bankruptcy | Bankruptcy |
| tax | Tax Law |
| appeals | Appeals |
| medical_malpractice | Medical Malpractice |
| environmental | Environmental Law |
| securities | Securities Law |

---

## 9. Sources

| URL | Contribution |
|-----|-------------|
| https://pacer.uscourts.gov/file-case/developer-resources | PACER/CM-ECF developer resources, authentication API, case lookup API overview |
| https://pacer.uscourts.gov/sites/default/files/files/PCL-API-Document_3.pdf | PCL API user guide — searchable case fields, court types, nature of suit codes, party search, batch jobs, pagination |
| https://free.law/pdf/PACER-API-Documentation.pdf | PCL query API — field lists, download formats, search parameters by court type (civil, criminal, bankruptcy, appellate, MDL) |
| https://www.uscourts.gov/about-federal-courts/types-cases/civil-cases | Types of federal cases: civil, criminal, bankruptcy; jurisdiction overview |
| https://www.flmd.uscourts.gov/civil-case-flowchart | Civil case flowchart — complaint → service → answer → discovery → motions → trial → judgment |
| https://www.law.cornell.edu/rules/frcp/rule_56 | FRCP Rule 56 — summary judgment timing (30 days after close of discovery) |
| https://deadlinecalculator.org/federal-rules-of-civil-procedure-deadline/ | FRCP deadline computation guide — FRCP 6 (time counting), FRCP 12 (pleading deadlines), FRCP 6(d) (+3 days for electronic service) |
| https://docs.developers.clio.com/clio-manage/api-reference/ | Clio API v4 — matters, contacts, activities (time/expense), calendar entries, tasks, bills, documents, trust accounts, conflict checks |
| https://github.com/api-evangelist/clio | Clio capabilities summary — 100+ resource types, OAuth 2.0, webhooks, pagination, filtering |
| https://developerportal.elite.com/doc/3e-rest-api/core-resources | Elite 3E API — entity (person/organization), client, matter, time entry, cost entry, conflicts, attachment |
| https://github.com/api-evangelist/mycase | MyCase Open API — cases, contacts, case stages, events, tasks, documents |
| https://github.com/api-evangelist/administrative-office-of-the-u-s-courts | AO US Courts API index — PACER authentication and case locator |
| https://help.clio.com/hc/en-us/articles/35286010477979-Conflict-Checks-in-Clio-Manage-and-Clio-Grow | Conflict check workflow — search parameters, statuses, expiration (3 days), resolution options |
| https://imanage.com/imanage-products/risk-compliance/conflicts-intake/ | iManage Conflicts & Intake — conflicts checking, clearance workflows, business intake, corporate intelligence, sanctions monitoring |
| https://www.americanbar.org/groups/law_practice/resources/law-technology-today/2024/a-guide-to-ensuring-iolta-account-compliance/ | IOLTA compliance guide — monthly reconciliation, three-way matching, record retention, overdraft notification |
| https://disbo.com/iolta-compliance/state-rules | 50-state IOLTA rules — reconciliation frequency (monthly), retention (5-7 years), overdraft notice, interest remittance |
| https://www.calbar.ca.gov/legal-professionals/maintaining-compliance/client-trust-accounting-iolta/client-trust-account-guidelines-attorneys | California trust account guidelines — designated licensee, monthly reconciliation format, three-way reconciliation requirements |
| https://www.mycase.com/blog/law-firm-financial-management/iolta-account/ | IOLTA account best practices — separate accounts, client ledger rules, withdrawal restrictions |
| https://kscourts.gov/KSCourts/media/KsCourts/eCourt/Updates/Attorney_Document_List.pdf | Civil court document filing codes — 200+ standardized document types from affidavits to subpoenas |
| https://www.azd.uscourts.gov/sites/azd/files/docketabbrev.pdf | Standard docket text abbreviations from AZ District Court — 300+ abbreviated docket entry codes |
| https://docs.smokeball.com/docs/api-docs/voyymdyjn5yp3-matters | Smokeball matters API — matter types, contacts (person/company), staff assignment, representative options |
| https://api-docs.lawvu.com/api/matters-api/lawvu-matters.openapi.md | LawVu matters API — matter categories, creation schema, file upload, matter users, fields, invoices |
| https://app.practicepanther.com/content/apidocs/index.html | PracticePanther API — OAuth 2.0 flow, entities for legal practice management |