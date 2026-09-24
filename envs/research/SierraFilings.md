# SierraFilings — A California Secretary of State bizfile Online-style Business Formation Environment

## 1. Direction
SierraFilings reproduces the California Secretary of State (SOS) **bizfile Online** business-filing portal — entity name availability search, the $70 **LLC-1 Articles of Organization** filing, name reservation, the $20 **LLC-12 Statement of Information** obligation, and the IRS **EIN (Form SS-4)** setup — for a founder forming a single-member consulting LLC. It fills the catalogue's gap of **government business-registration / entity-formation filings** (existing legal environments cover courts, licences, contracts, and health claims, but no state business registry).

## 2. Overview
The environment is a faithful reproduction of the real California LLC-formation workflow. The agent plays a founder on bizfile Online: (1) create a portal account; (2) run a **Business Search** / name-availability check against the SOS registry — remembering the search is only *preliminary*, never a guarantee; (3) optionally **reserve a name** ($10, 60 days); (4) complete the **LLC-1** online filing workflow (submitter info → entity name → principal/mailing addresses → agent for service of process → management → review & signature → processing fees) and pay the **$70** fee; (5) receive the filed entity record (12-character entity number beginning with "B", status **Active**, registration date = filing date); (6) stay on top of the **LLC-12** Statement of Information ($20, due within 90 days, then biennial) or risk **SOS Suspended**; and (7) apply for the **EIN** at the IRS (Form SS-4 online: responsible party with valid SSN/ITIN, single-member LLC = disregarded entity, reason "Started new business", one EIN per responsible party per day). Core entities are the portal **Account**, the SOS **EntityRecord** registry (searchable and extended by each successful filing), **NameReservation**, the **LLC1Filing** (the in-progress/filed Articles), **StatementOfInformation**, and the **EinApplication**. Hidden-but-deterministic rules (name distinguishability decided only at filing time, agent/address requirements, payment-honored → **SOS Canceled**, the 90-day SI deadline → suspension, and the EIN one-per-day / responsible-party validation) must be discovered by probing.

## 3. Entities

### 3.1 Account
The bizfile Online user account ([bizfile Online first-time user flow](https://bizfileonline.sos.ca.gov/); [BIZFILE-HELP §2.5 "Okta Password Reset"]).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| account_id | string | auto, prefix `acc_`, immutable | Portal account identifier. |
| email | string | unique, valid email format | Login identifier; receives filing confirmations. |
| password | string | 8–128 chars | Credential (stored hashed). |
| first_name | string | 1–50 | Submitter's given name. |
| last_name | string | 1–50 | Submitter's surname. |
| phone | string | 10 digits | Contact phone used on the Submission Cover Sheet ([LLC-1]). |
| created_at | string | ISO 8601, immutable | Account creation timestamp. |

### 3.2 EntityRecord
One abstract of a business entity of record with the SOS — the searchable registry row that also grows when the agent's LLC-1 is filed. Field names and semantics follow the **BE Public Search API** guide and the **Business Search FAQ** field descriptions ([BE-API §4, Appendix A]; [BS-FAQ]).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| entity_number | string | LLC/LP: 12-digit numeric (legacy) **or** 12-char starting with `B` (new registrations); Corp: `C` + 7 digits ([BS-FAQ]; [BIZFILE]) | The identification number assigned at registration. |
| entity_name | string | 1–200, exact registered name | Legal name of the entity. |
| entity_type | string | `LLC`, `Stock Corporation - CA`, `Limited Partnership`, `Foreign LLC`, … | Entity kind. |
| status | string | picklist from §6.2 | Current status (Active, Suspended, Dissolved, …). |
| registration_date | string | ISO date | Date the entity registered/converted in California ([BS-FAQ]). |
| jurisdiction | string | e.g. `California` | State/country of organization ([BS-FAQ]). |
| agent_for_service_of_process | string | nullable | Name of the individual or registered corporate agent ([BS-FAQ]). |
| agent_address | string | CA street address, no P.O. Box | Agent's physical CA street address. |
| entity_address | string | street address | Executive office address ([BS-FAQ]). |
| entity_mailing_address | string | nullable | Mailing address if different ([BS-FAQ]). |
| llc_management | string | `ALL_MEMBERS`, `MANAGER`, `MULTIPLE_MANAGERS`; null for non-LLC | LLC management structure ([BS-FAQ]). |
| filing_history | list[dict] | `[{filing_type, file_date}]` | Timeline of filings (Articles, Amendment, SI, …) ([BE-API "record_history"]). |
| statements_of_information | list[dict] | `[{doc_type: SI-COMPLETE\|SI-NO CHANGE, file_date}]` | Last filed SOI documents ([BS-FAQ]). |
| is_payment_honored | boolean | default true | False ⇒ status becomes `Canceled`/`SOS Canceled` ([BS-FAQ]). |

### 3.3 NameReservation
A 60-day LLC name reservation ($10), filed online ([NAME-RES]; [GOV-12190](a)).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| reservation_id | string | auto, prefix `res_` | Reservation identifier. |
| account_id | string | FK Account | Applicant. |
| applicant_name | string | 1–100 | Name of applicant or party for whose benefit reserved ([NAME-RES]). |
| proposed_names | list[string] | 1–3 names, order of preference | The Name Reservation Request allows up to three proposed names ([name reservation form]). |
| granted_name | string | nullable | The SOS grants only one name per reservation ([California Registered Agent guide]). |
| status | string | `ACTIVE`/`EXPIRED`/`CANCELED` | Lifecycle. |
| reservation_date | string | ISO date | Filing date. |
| expires_on | string | ISO date = reservation_date + 60 days | Reservation period ([NAME-RES]). |
| renewal_blocked_until | string | ISO date | Enforces "not for consecutive 60-day periods; at least 1 day between" ([NAME-RES]). |
| fee_paid | float | 10.00 | Reservation fee ([GOV-12190](a)). |

### 3.4 LLC1Filing
The Articles of Organization (Form LLC-1) filing, modeled on the online workflow (Select Form → Submitter Information → Entity Name → Save Draft → Copy Address → Agent for Service of Process → Future File/Effective Date → Attachments → Review & Signature → Processing Fees → Preview → Missing Fields) ([BIZFILE-HELP §7]; [LLC-1]).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| filing_id | string | auto, prefix `fil_` | Filing identifier. |
| account_id | string | FK Account | Submitter. |
| form_code | string | `LLC-1` | Form type. |
| status | string | `DRAFT`/`SUBMITTED`/`PAYMENT_PENDING`/`FILED`/`REJECTED`/`CANCELED` | Filing lifecycle. |
| submitter_first_name / _last_name / _phone / _email | string | required | Submitter Information ([BIZFILE-HELP §7.2]). |
| entity_name | string | required | Proposed LLC name; must contain an LLC identifier; "LLC" will be added if not included ([LLC-1 item 1]). |
| principal_street_address | string | required; **no P.O. Box** | Initial street address of principal office ([LLC-1 item 2a]). |
| principal_city / _state / _zip | string | city no abbreviations; state `CA` | Principal office city/state/zip ([LLC-1 item 2a]). |
| mailing_street_address / _city / _state / _zip | string | optional; P.O. Box **allowed** here | Initial mailing address if different ([LLC-1 item 2b]). |
| agent_type | string | `INDIVIDUAL` or `CORPORATION` | Service of process: provide either individual **or** corporation ([LLC-1 item 3]). |
| agent_first_name / _middle_name / _last_name / _suffix | string | required if INDIVIDUAL | Agent's full name ([LLC-1 item 3a]). |
| agent_street_address / _city / _state / _zip | string | required if INDIVIDUAL; no P.O. Box; state CA | Agent's CA street address ([LLC-1 item 3b]). |
| agent_corporate_name | string | required if CORPORATION; mutually exclusive with individual fields | California registered corporate agent's name ([LLC-1 item 3c]). |
| management | string | `ONE_MANAGER`/`MORE_THAN_ONE_MANAGER`/`ALL_MEMBERS` | Select only one box ([LLC-1 item 4]). |
| purpose_statement | string | fixed text (see §6.1) | Item 5 purpose statement, not alterable ([LLC-1 item 5]). |
| organizer_signature | boolean | required to file | "By signing, I affirm under penalty of perjury…" ([LLC-1 item 6]). |
| fee_due | float | 70.00 | Filing fee ([GOV-12190](b)). |
| certified_copy_requested | boolean | default false | +$5.00 certified copy fee (optional) ([LLC-1]; [LLC-1-INSTR]). |
| online_expedite_requested | boolean | default false | Service Option – Online Expedite ([BIZFILE-HELP §7.11.3]). |
| payment_method | string | `CARD`/`ACH` | Processing fees page ([BIZFILE-HELP §7.11]). |
| payment_honored | boolean | default true | Payment honored by financial institution; failure ⇒ canceled ([BS-FAQ]). |
| rejection_reason | string | nullable | Set when REJECTED. |
| file_date | string | ISO date; nullable | File/effective date of the Articles (registration date). |
| created_at | string | ISO 8601 | Creation timestamp. |

### 3.5 StatementOfInformation
The LLC Statement of Information (Form LLC-12) — $20, due within 90 days of registration, then biennial ([LLC12]; [GOV-12190](k)).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| si_id | string | auto, prefix `si_` | SOI identifier. |
| entity_number | string | FK EntityRecord | Entity filing the SOI. |
| filing_type | string | `INITIAL`/`PERIODIC`/`AMENDMENT` | Initial = due 90 days from registration; periodic = biennial ([LLC12]). |
| status | string | `DUE`/`ON_TIME`/`OVERDUE`/`FILED` | Deadline tracking. |
| due_date | string | ISO date | Initial: registration + 90 days; periodic: registration month every 2 years ([LLC12]). |
| fee_due | float | 20.00 | Filing fee ([GOV-12190](k)). |
| members_managers | list[dict] | `[{name, address}]` | Managers or members with addresses (SOI workflow step "Members and Managers", [BIZFILE-HELP §8.3]). |
| type_of_business | string | 1–200 | Short description of the business ([BIZFILE-HELP §8.4]). |
| email_notification_preference | string | `EMAIL`/`USPS` | Email notification selection ([BIZFILE-HELP §8.5]). |
| labor_judgment | boolean | required | "Are there any outstanding labor judgments?" question in the online SOI ([Collective bizfile SOI walkthrough]). |
| filed_date | string | ISO date; nullable | Set when FILED. |

### 3.6 EinApplication
The IRS online EIN application (Form SS-4), completed at irs.gov/ein after the entity is formed ([SS4]; [EIN]).
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| ein_application_id | string | auto, prefix `ein_` | Application identifier. |
| entity_number | string | FK EntityRecord; must be formed & Active first | "If you are creating a legal entity (LLC, partnership, corporation), register it with your state before you apply for an EIN." ([EIN]) |
| legal_name | string | must match entity_name exactly | Line 1 — legal name exactly as it appears on formation documents ([SS4 Line 1]). |
| trade_name | string | optional | Line 2 — DBA if different ([SS4 Line 2]). |
| responsible_party_name | string | required, natural person | Lines 7a–7b — the individual who owns/controls the entity; must be an individual, not an entity ([SS4 Lines 7a–7b]). |
| responsible_party_tin | string | SSN or ITIN format; validated | Line 7b — responsible party's SSN/ITIN ([SS4 Lines 7a–7b]; [EIN]). |
| llc_member_count | integer | default 1 | Line 8b — number of LLC members (single-member ⇒ 1) ([SS4 Line 8b]). |
| llc_organized_in_us | boolean | default true | Line 8c ([SS4 Line 8c]). |
| entity_type | string | `OTHER_DISREGARDED_ENTITY`/`PARTNERSHIP`/`CORPORATION_1120`/`CORPORATION_1120S`/… | Line 9a — single-member LLC defaults to "Other: disregarded entity" ([SS4 Line 9a]; [LLC12/SS4 instructions]). |
| reason_for_applying | string | `STARTED_NEW_BUSINESS` + business type | Line 10 — "Started new business (specify type)" ([SS4 Line 10]). |
| business_type | string | e.g. `Consulting` | Type of business being started (Line 10). |
| date_business_started | string | ISO date; must equal registration_date | Line 11 — the LLC's approval/registration date ([SS4 Line 11]; LLCU guide). |
| closing_month | string | default `December` | Line 12 — closing month of accounting year ([SS4 Line 12]). |
| employees_agricultural / _household / _other | integer | default 0 | Line 13 — highest number of employees expected in next 12 months; -0- if none ([SS4 Line 13]). |
| first_wages_date | string | `N/A` if no employees | Line 15 ([SS4 Line 15]). |
| principal_activity | string | picklist from §6.5 | Line 16 — one box ([SS4 Line 16]). |
| principal_line_description | string | required, 1–200 | Line 17 — describe services/products (e.g., "Management consulting services") ([SS4 Line 17]). |
| previously_assigned_ein | boolean + previous_ein | default false | Line 18 — has the entity on line 1 ever received an EIN? ([SS4 Line 18]). |
| status | string | `DRAFT`/`SUBMITTED`/`ASSIGNED`/`REJECTED` | Application lifecycle. |
| assigned_ein | string | `XX-XXXXXXX`; nullable | EIN assigned at successful completion ([SS4: "EIN is a 9-digit number (for example, 12-3456789)"]). |
| confirmation_notice | string | nullable | EIN assignment notice / CP 575-style confirmation ([SS4 "How To Apply"; LLCU]). |
| session_active | boolean | default true | The online session expires after 15 minutes of inactivity ([SS4; Shopify SS-4 guide]). |
| created_at | string | ISO 8601 | Creation timestamp. |

## 4. Tools

### 4.1 create_account(email, password, first_name, last_name, phone)
Registers a bizfile Online account. **Errors:** `EMAIL_TAKEN`, `INVALID_EMAIL`, `WEAK_PASSWORD`. **Return:** Account. Source: bizfile Online account creation flow ([BIZFILE]).

### 4.2 search_business_entities(search_term?, entity_number?, begins_with?, max_results?)
Read-only Business Search. Mirrors the BE Public Search API `BusinessEntityKeywordSearch` / `BusinessEntityDetails` endpoints ([BE-API §4]): by entity number returns a single EntityRecord; by name returns entities whose names **contain** (or, with `begins_with=true`, **start with**) the term — capped at **150** results ("Returns the top 150 entities…" [BE-API]). Return the registry rows as in §7.1. **Errors:** `INVALID_QUERY` (HTTP 400-equivalent; [BE-API error codes]).

### 4.3 get_entity_details(entity_number)
Returns the full EntityRecord including `filing_history` and `statements_of_information`. Read-only. **Errors:** `ENTITY_NOT_FOUND`. Source: [BE-API §4.1]; [BS-FAQ].

### 4.4 check_name_availability(entity_name)
Preliminary, free name check. Returns: whether the name contains an acceptable LLC identifier; any restricted words; exact/similar matches against **like entities only** (LLC names are checked only against other LLCs of record or reserved — not corporations, not trademarks, not fictitious business names; [NAME-RES]); and the statutory disclaimer that the Business Search "is only a preliminary search and **not** intended to serve as a formal name availability search" ([NAME-RES]). **Return:** §7.2. **Errors:** `INVALID_NAME_FORMAT`.

### 4.5 reserve_name(applicant_name, proposed_names)
Files a Name Reservation Request online ([NAME-RES]). Fee **$10** ([GOV-12190](a)); reservation valid **60 days**; grants exactly **one** name from up to three proposals; cannot be renewed for consecutive 60-day periods (at least 1 day between reservation periods) ([NAME-RES]). **Errors:** `ALL_NAMES_UNAVAILABLE`, `CONSECUTIVE_RESERVATION`, `INVALID_NAMES`. **Return:** NameReservation (§7.3).

### 4.6 create_llc1_draft(submitter info, entity_name, principal address, mailing address, agent fields, management)
Starts a Form LLC-1 filing in `DRAFT` status, following the online workflow steps (Select Form → Submitter → Entity Name → Addresses → Agent → Management) ([BIZFILE-HELP §7.1–7.6]; [LLC-1]). Validation on entry: name contains an LLC identifier, no restricted words; principal office is a street address (no P.O. Box); agent is either a complete individual (CA street address) or a corporate agent, not both. **Errors:** `INVALID_NAME`, `RESTRICTED_WORD`, `P_O_BOX_PRINCIPAL_ADDRESS`, `MISSING_AGENT`, `AGENT_ADDRESS_INVALID`, `INVALID_MANAGEMENT`.

### 4.7 preview_filing(filing_id)
Renders the Filing Preview and reports any **Missing Fields** (online steps "Preview Form" / "Missing Fields", [BIZFILE-HELP §7.12–7.13]). Read-only.

### 4.8 submit_llc1_filing(filing_id, organizer_signature, payment_method, payment_authorized, certified_copy_requested=false, online_expedite_requested=false)
Submits the Articles and pays the **$70** fee (plus optional $5 certified copy; optional expedite fee) ([GOV-12190](b); [BIZFILE-HELP §7.11]). This is the point where the SOS performs its **final name review**: even a name that cleared the preliminary search is REJECTED here if it is not "distinguishable in the records" or is "likely to mislead the public" ([NAME-RES], SB 522). On success the filing becomes `FILED`, the entity appears in the registry with a new **12-character entity number beginning with "B"**, `status=Active`, `registration_date = file_date` ([BIZFILE]); the initial Statement of Information obligation is created (due 90 days later, [LLC12]); a **Business Entity Filing Acknowledgment** is returned. If payment is not honored, the filing is `CANCELED` and, if already recorded, the entity status becomes `SOS Canceled` ("canceled… because the payment for the filing fee was not honored", [BS-FAQ]). **Errors:** `NAME_NOT_DISTINGUISHABLE`, `RESTRICTED_WORD`, `MISSING_FIELDS`, `PAYMENT_DECLINED`, `SIGNATURE_REQUIRED`, `INVALID_PAYMENT`.

### 4.9 get_filing_status(filing_id) / list_filings(account_id)
Read-only filing queue ("My Work Queue", [BIZFILE-HELP §5]).

### 4.10 file_statement_of_information(entity_number, members_managers, type_of_business, email_notification_preference, labor_judgment, payment_authorized)
Files the **LLC-12** ($20, [GOV-12190](k)) online — the real online SI workflow: Privacy Warning → Submitter → Entity Details → Business Address → Manager(s)/Member(s) → Agent for Service of Process → Type of Business & Email Notifications → CEO → Labor Judgment → Review & Signature → Processing Fee → File Online ([Collective bizfile SOI walkthrough]; [BIZFILE-HELP §8]). Allowed only while the entity's status is Active or Suspended/Forfeited ("In order to file Form LLC-12, the status of the LLC must be active or suspended/forfeited", [LLC12]). **Errors:** `ENTITY_NOT_ELIGIBLE`, `PAYMENT_DECLINED`, `MISSING_FIELDS`.

### 4.11 get_compliance_summary(entity_number)
Read-only dashboard: entity status and standing (SOS/FTB standing fields, [sosbusiness-search guide]), SI due date and status, EIN status, and the note that the LLC may owe the **$800 minimum franchise tax** to the California Franchise Tax Board ("LLCs may have to pay minimum $800 tax to the California Franchise Tax Board each year", [LLC-1]; due 15th day of the 4th month after formation, [creditdonkey/FTB]).

### 4.12 apply_for_ein(entity_number, responsible_party_name, responsible_party_tin, llc_member_count=1, llc_organized_in_us=true, entity_type, reason_for_applying, business_type, date_business_started, closing_month=December, employees=(0,0,0), first_wages_date=N/A, principal_activity, principal_line_description, previously_assigned_ein=false)
Completes the IRS online EIN application ([EIN]; [SS4]). Validations that mirror the real system:
- The entity must already be formed with the state ("form your entity through your state before you apply for an EIN", [EIN]).
- `legal_name` is the registered name (locked to `entity_name`; a mismatch fails — IRS "name control" validation, [SS4 Line 1]; [EIN]).
- The responsible party **must be an individual** with a valid SSN/ITIN; an entity/EIN is rejected ([SS4 Lines 7a–7b]).
- **One EIN per responsible party per business day** across all methods ([IRM 21.7.13]; [EIN]).
- Online availability window: Mon–Fri 6 a.m.–1 a.m. ET, Sat 6 a.m.–9 p.m. ET, Sun 6 p.m.–12 a.m. ET ([EIN]); session expires after 15 minutes of inactivity ([SS4]; Shopify SS-4 guide).
- A single-member LLC default classification is **"Other: disregarded entity"** on line 9a ([SS4 Line 9a]).
- `date_business_started` must equal the entity's registration/effective date ([SS4 Line 11]).
On success the application is `ASSIGNED`, `assigned_ein` is set (9-digit `XX-XXXXXXX`), and an EIN assignment notice (CP 575-style) is generated; the EIN may be used immediately ([SS4]; [EIN]). **Errors:** `ENTITY_NOT_FORMED`, `ENTITY_NOT_ACTIVE`, `RESPONSIBLE_PARTY_NOT_INDIVIDUAL`, `TIN_INVALID` (name/ID mismatch, e.g., IRS "Error 101"), `EIN_LIMIT_REACHED`, `SESSION_EXPIRED` (after 15 min), `APPLICATION_OUTSIDE_HOURS`, `DUPLICATE_EIN` (line 18 yes + previous EIN).

### 4.13 get_ein_status(ein_application_id)
Read-only EIN application status; returns assigned EIN and confirmation notice once `ASSIGNED`.

### 4.14 advance_time(days)
Advances the environment day-clock (1–90). Emits events: name reservation expiry at day 60; SI due-date crossing; **SOS Suspended** when the initial SI remains unfiled past its deadline (suspension "for failure to file the required Statement of Information", [BS-FAQ] — the environment uses a 60-day grace after the due date, per the LLC-12 instruction that status must be active *or* suspended/forfeited); reservation renewal-window unlocking. Returns `{date, events[]}`.

## 5. State & Rules

### 5.1 LLC name rules (filing-time enforcement)
- The name must contain an LLC identifier: "LLC", "L.L.C.", "Limited Liability Company", "Limited Liability Co.", "Ltd. Liability Company", or "Ltd Liability Co."; the SOS will add "LLC" if not included ([LLC-1 item 1]; [LLC-1-INSTR] citing Corporations Code §17701.08).
- The name may **not** include: bank, trust, trustee, incorporated, inc., corporation, corp., insurer, insurance company, or any words suggesting the LLC issues insurance policies ([LLC-1-INSTR]; TRUiC naming guide).
- Since Jan 1, 2021 (SB 522), names must be **"distinguishable in the records"** from other LLCs of record or reserved, and **not likely to mislead the public** ([NAME-RES]).
- Names are checked **only against like entities** (LLC vs. LLC), not against trademarks/service marks or fictitious business names ([NAME-RES]).
- **The Business Search is preliminary only**; final review happens when the formation document is filed ([NAME-RES]). This is the environment's central discovery rule: `check_name_availability` can say "clear" while `submit_llc1_filing` rejects on distinguishability (phonetic similarity, added "the", "and"↔"&", pluralization, etc. ([LegalClarity])).

### 5.2 Agent for service of process
Either an **individual** (must reside in California with a physical CA street address; no P.O. Box) or a **registered corporate agent** qualified under Corporations Code §1505; the LLC cannot be its own agent ([LLC-1 item 3]; [BS-FAQ]).

### 5.3 LLC-1 filing lifecycle
`DRAFT → SUBMITTED → PAYMENT_PENDING → FILED` (or `REJECTED` on validation/name failure, or `CANCELED` when the fee payment is not honored — entity then shows **SOS Canceled** status ([BS-FAQ])). Filing fee $70 ([GOV-12190](b)). Online submissions are given priority; filing date = registration date ([BIZFILE-HELP]; [LLC-1]).

### 5.4 New entity numbering
Newly registered LLCs, corporations, and LPs receive a **12-character entity number starting with "B"**; legacy LLC/LP numbers are 12-digit numeric; corporations are `C` + 7 digits ([BIZFILE]; [BS-FAQ]). Searches must include the "B" for new IDs ([BIZFILE]).

### 5.5 Statement of Information obligation
Initial LLC-12 due **within 90 days** of registration (Corp Code §17702.09(a), [LLC12]); $20 fee ([GOV-12190](k)); thereafter **biennial** during the registration month plus the preceding 5 months ([LLC12]). Failure to file the required SOI ⇒ **SOS Suspended** ("suspended by the Secretary of State for failure to file the required Statement of Information", [BS-FAQ]); an SOS-suspended entity may still file an SOI to be revived ([LLC12]; [BS-FAQ]).

### 5.6 EIN rules
- Free; online only when the principal place of business is in the U.S./territories; one EIN per responsible party per day (all methods) ([EIN]; [IRM 21.7.13]).
- Responsible party = individual owning/controlling the entity, with SSN or ITIN ([SS4 Lines 7a–7b]).
- Entity formed in-state first; legal name must match formation documents exactly ([EIN]; [SS4 Line 1]).
- Single-member LLC ⇒ line 9a "Other (specify): disregarded entity"; reason "Started new business (specify type)"; date business started = registration date ([SS4]).
- Online session expires after 15 minutes of inactivity; availability hours as in §4.12 ([EIN]; [SS4]).

### 5.7 Cross-entity and temporal rules
- A name reservation blocks filing by anyone else under the same or too-similar LLC name while active; the reservation expires after 60 days and cannot be renewed consecutively ([NAME-RES]).
- An entity cannot apply for an EIN before it is formed and Active ([EIN]).
- Filing an LLC-1 automatically creates the initial SOI obligation (due +90 days) ([LLC12]).

## 6. Reference Data

### 6.1 Fixed purpose statement (LLC-1 item 5 — do not alter)
"The purpose of the limited liability company is to engage in any lawful act or activity for which a limited liability company may be organized under the California Revised Uniform Limited Liability Company Act." ([LLC-1 item 5])

### 6.2 Entity status picklist (from Business Search FAQ)
`Active`, `Canceled` (payment not honored — corporations), `SOS Canceled` (payment not honored — LLC/LP), `Suspended`/`Forfeited`, `SOS Suspended`/`SOS Forfeited`, `FTB Suspended`/`FTB Forfeited`, `SOS/FTB Suspended`/`SOS/FTB Forfeited`, `Dissolved`, `Surrender`, `Pending Cancel`, `Merged Out`, `Converted-Out`, `Term Expired`, `Inactive` ([BS-FAQ]).

### 6.3 Seed entity registry (15 entries for the search index; realistic, conflict-prone)
| Entity Name | Entity Number | Type | Status | Registration |
|---|---|---|---|---|
| Summit Consulting LLC | 201612345678 | LLC | Active | 2016-03-14 |
| Pacific Crest Consulting, LLC | 201812345678 | LLC | Active | 2018-06-02 |
| Golden Gate Consulting Group LLC | 201912345678 | LLC | FTB Forfeited | 2019-11-21 |
| Bay Area Business Advisors LLC | 202012345678 | LLC | SOS/FTB Suspended | 2020-02-10 |
| Redwood Strategy LLC | 202112345678 | LLC | Dissolved | 2021-08-30 |
| Coastline Consulting LLC | 202212345678 | LLC | Active | 2022-01-19 |
| Sierra Advisory Group LLC | 202312345678 | LLC | Active | 2023-05-08 |
| Mission Peak Consulting LLC | 202412345678 | LLC | Active | 2024-09-15 |
| Blue Sky Management Consulting LLC | B12345678901 | LLC | Active | 2025-04-03 |
| Innovate Consulting Solutions LLC | B12345678902 | LLC | Active | 2025-12-11 |
| Legacy Consulting LLC | 201712345678 | LLC | SOS Canceled | 2017-07-25 |
| West Coast Consulting, LLC | 201512345678 | LLC | Suspended | 2015-10-05 |
| Summit Consulting Inc. | C1234567 | Stock Corporation - CA | Active | 2010-02-01 |
| Nimbus Consulting LLC | RES-2026-0001 | Reserved name | (reservation) | 2026-01-10 |
| Acme Consulting LLC | 201414141414 | Foreign LLC | Active | 2014-04-04 |

**Puzzle affordances:** "Summit Consulting LLC" (Active) blocks a new "Summit Consulting LLC"; "Summit Consulting Inc." does **not** block "Summit Consulting LLC" (like-entity rule); "Legacy Consulting LLC" is SOS Canceled but still of record for distinguishability; "Nimbus Consulting LLC" is reserved. (Fields per [BS-FAQ]; entity-number formats per [BS-FAQ]/[BIZFILE]; like-entity rule per [NAME-RES].)

### 6.4 Fee schedule (California Gov. Code §12190 + instructions)
Name reservation $10 · LLC-1 Articles of Organization $70 · LLC-12 Statement of Information $20 · Certificate of correction $30 · Amendment $30 · Restated articles $30 · Certified copy $5 · Copy $1 first page + $0.50/attachment · In-person counter special handling $15 ([GOV-12190]; [LLC-1-INSTR]).

### 6.5 SS-4 line 16 principal-activity picklist
`Construction`, `Real estate`, `Rental & leasing`, `Manufacturing`, `Transportation & warehousing`, `Finance & insurance`, `Health care & social assistance`, `Accommodation & food service`, `Wholesale—agent/broker`, `Wholesale—other`, `Retail`, `Other (specify)` ([SS4 Line 16]). For a consulting firm: `Other (specify)` → "Management consulting services" (NAICS 5416 family).

### 6.6 SS-4 line 9a entity-type picklist (LLC-relevant)
`Sole proprietor (SSN)`, `Partnership`, `Corporation (enter form number to be filed)`, `Personal service corporation`, `Other nonprofit organization (specify)`, `Estate (SSN of decedent)`, `Trust (TIN of grantor)`, `Plan administrator (TIN)`, `Church or church-controlled organization`, `REMIC`, `State/local government`, `Federal government`, `Farmers' cooperative`, `Indian tribal governments/enterprises`, `Other (specify)` — single-member LLC ⇒ `Other`: "disregarded entity" ([SS4 Line 9a]).

### 6.7 SS-4 line 10 reasons
`Started new business (specify type)`, `Hired employees`, `Banking purpose (specify purpose)`, `Changed type of organization (specify new type)`, `Purchased going business`, `Created a trust (specify type)`, `Created a pension plan (specify type)`, `Compliance with IRS withholding regulations`, `Other (specify)` ([SS4 Line 10]).

## 7. Response Examples

### 7.1 search_business_entities — keyword hit list
Shape follows the BE Public Search API keyword search return ([BE-API §4.2]) with fields from the Business Search FAQ ([BS-FAQ]):
```json
{
  "search_term": "Summit Consulting",
  "begins_with": false,
  "result_count": 2,
  "results": [
    {
      "entity_number": "201612345678",
      "entity_name": "SUMMIT CONSULTING LLC",
      "entity_type": "Limited Liability Company",
      "status": "Active",
      "registration_date": "2016-03-14",
      "jurisdiction": "California",
      "agent_for_service_of_process": "John R. Smith",
      "entity_address": "1200 Market Street, San Francisco, CA 94102"
    },
    {
      "entity_number": "C1234567",
      "entity_name": "SUMMIT CONSULTING INC.",
      "entity_type": "Stock Corporation - CA",
      "status": "Active",
      "registration_date": "2010-02-01",
      "jurisdiction": "California",
      "agent_for_service_of_process": "CT Corporation System",
      "entity_address": "818 W Seventh St, Los Angeles, CA 90017"
    }
  ],
  "note": "Search is capped at 150 entities (BE Public Search API). The Business Search is only a preliminary search and is not intended to serve as a formal name availability search."
}
```

### 7.2 check_name_availability("Summit Consulting LLC")
```json
{
  "proposed_name": "Summit Consulting LLC",
  "has_valid_llc_identifier": true,
  "restricted_words_found": [],
  "exact_match": {
    "entity_number": "201612345678",
    "entity_name": "SUMMIT CONSULTING LLC",
    "status": "Active"
  },
  "similar_matches": [
    {"entity_name": "SUMMIT CONSULTING INC.", "entity_number": "C1234567", "status": "Active", "conflicts": false, "reason": "Names are checked only against like entities (LLC names are checked against LLC names, not corporations)."}
  ],
  "preliminary_verdict": "UNAVAILABLE - EXACT MATCH",
  "disclaimer": "This Business Search is only a preliminary search and is NOT a formal name availability search. Names are fully reviewed for compliance (distinguishable in the records; not likely to mislead the public) at the time the Articles of Organization are submitted for filing."
}
```
(Like-entity rule and disclaimer per [NAME-RES].)

### 7.3 reserve_name — success
```json
{
  "reservation_id": "res_0001",
  "applicant_name": "Alex Rivera",
  "proposed_names": ["Golden Gate Consulting LLC", "Bay Bridge Advisory LLC", "Fog City Strategy LLC"],
  "granted_name": "Golden Gate Consulting LLC",
  "status": "ACTIVE",
  "reservation_date": "2026-02-03",
  "expires_on": "2026-04-04",
  "renewal_blocked_until": "2026-04-05",
  "fee_paid": 10.0,
  "note": "A name can be reserved for 60 days; the reservation can be renewed to the same party but NOT for consecutive 60-day periods (at least 1 day between)."
}
```
([NAME-RES]; [GOV-12190](a).)

### 7.4 submit_llc1_filing — success (Business Entity Filing Acknowledgment)
```json
{
  "filing_id": "fil_0042",
  "form_code": "LLC-1",
  "status": "FILED",
  "entity_number": "B12345678912",
  "entity_name": "GOLDEN GATE CONSULTING LLC",
  "file_date": "2026-02-10",
  "registration_date": "2026-02-10",
  "management": "ALL_MEMBERS",
  "agent_for_service_of_process": "Alex Rivera",
  "agent_address": "450 Bryant Street, San Francisco, CA 94107",
  "fees": {
    "filing_fee": 70.0,
    "certified_copy_fee": 5.0,
    "online_expedite_fee": 0.0,
    "total": 75.0
  },
  "acknowledgment": {
    "type": "Business Entity Filing Acknowledgment",
    "message": "The Articles of Organization for GOLDEN GATE CONSULTING LLC were FILED on 02/10/2026. Newly registered LLCs receive a 12-character entity number beginning with 'B'. The entity's status is Active. Note: LLCs may have to pay a minimum $800 tax to the California Franchise Tax Board each year.",
    "initial_soi_due": "2026-05-11"
  }
}
```
(Form contents/fees [LLC-1]; filing fee [GOV-12190](b); acknowledgment workflow [BIZFILE-HELP §7.9–7.13]; new "B" number [BIZFILE]; FTB note [LLC-1]; initial SI due +90 days [LLC12].)

### 7.5 submit_llc1_filing — rejection at final name review
```json
{
  "filing_id": "fil_0043",
  "status": "REJECTED",
  "rejection_reason": "NAME_NOT_DISTINGUISHABLE",
  "detail": "The proposed name 'SUMMIT CONSULTING LLC' is not distinguishable in the records from 'SUMMIT CONSULTING LLC' (201612345678, Active). Names are reviewed for compliance at the time documents are submitted for filing; a preliminary search does not guarantee acceptance.",
  "suggestion": "Consider a name with a genuinely distinctive element; adding or removing 'the', changing 'and' to '&', or merely changing punctuation does not make a name distinguishable."
}
```
([NAME-RES]; [LegalClarity].)

### 7.6 apply_for_ein — success (CP 575-style confirmation)
```json
{
  "ein_application_id": "ein_0007",
  "entity_number": "B12345678912",
  "legal_name": "Golden Gate Consulting LLC",
  "responsible_party_name": "Alex Rivera",
  "llc_member_count": 1,
  "entity_type": "OTHER (Disregarded entity)",
  "reason_for_applying": "Started new business (specify type): Consulting",
  "date_business_started": "2026-02-10",
  "status": "ASSIGNED",
  "assigned_ein": "26-1234567",
  "confirmation_notice": {
    "title": "EIN Confirmation Notice (CP 575)",
    "ein": "26-1234567",
    "legal_name": "Golden Gate Consulting LLC",
    "responsible_party": "Alex Rivera (SOLE MBR)",
    "address": "450 Bryant Street, San Francisco, CA 94107",
    "note": "Your Employer Identification Number (EIN) is assigned for tax filing and reporting purposes. The EIN may be used immediately. Keep this notice for your records; it is often required to open a business bank account."
  }
}
```
(EIN format and notice [SS4]; responsible-party/sole-member display per IRS guidance; entity-first and one-per-day rules [EIN], [IRM 21.7.13].)

### 7.7 get_compliance_summary
```json
{
  "entity_number": "B12345678912",
  "entity_name": "GOLDEN GATE CONSULTING LLC",
  "status": "Active",
  "standing": {"sos": "Good", "ftb": "Good", "agent": "Good", "vcfcf": "Good"},
  "statement_of_information": {
    "status": "ON_TIME",
    "due_date": "2026-05-11",
    "fee": 20.0,
    "note": "Initial Statement of Information (LLC-12) due within 90 days of registration; biennial thereafter."
  },
  "ein": {"status": "ASSIGNED", "ein": "26-1234567"},
  "next_obligations": [
    "File LLC-12 Statement of Information by 2026-05-11 ($20).",
    "Note: minimum $800 annual franchise tax is due to the California Franchise Tax Board by the 15th day of the 4th month after formation (not a Secretary of State filing)."
  ]
}
```
([LLC12]; [LLC-1]; standing-field guidance from bizfile entity profile.)

---
**Primary sources:** Form LLC-1 (REV 11/2023) — bpd.cdn.sos.ca.gov/llc/forms/llc-1.pdf · LLC-1 Instructions — formfiles.justia.com/pdf/california/0811/12.pdf · Cal. Gov. Code §12190 (leginfo.legislature.ca.gov) · SOS Name Reservations page (sos.ca.gov/business-programs/business-entities/name-reservations) · BE Public Search API Guide v1.0.4 (calicodev.sos.ca.gov) · Business Search FAQ/Field & Status Definitions (sos.ca.gov/business-programs/business-entities/cbs-field-status-definitions) · bizfile Online Help Guide v1.03 (bpd.cdn.sos.ca.gov/ucc/ucc-online-help.pdf) · bizfile homepage (sos.ca.gov/business-programs/bizfile) · LLC-12 Instructions (formfiles.justia.com/pdf/california/0810/73.pdf) · IRS Form SS-4 (Rev. 12-2025) + Instructions (irs.gov/pub/irs-pdf/fss4.pdf; irs.gov/instructions/iss4) · IRS EIN page (irs.gov/businesses/employer-identification-number) · IRS IRM 21.7.13 · Collective LLC SOI bizfile walkthrough (help.collective.com).