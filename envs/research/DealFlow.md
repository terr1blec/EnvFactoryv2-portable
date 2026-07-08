# Research Report: DealFlow — A Salesforce-Inspired CRM Environment

---

## 1. Existing-Environment Analysis

The current environment catalogue covers **13 domains** — some richly, some thinly, and three not at all.

**Well-covered domains:**
- **finance** (6 Stripe-like systems): PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement
- **travel** (11 systems): ActivityBooking, CarRental (×2), CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking (×2), RailConnect, TrainBooking, TravelGuard
- **resource/cloud** (5 AWS-like systems): BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM

**Moderately covered:**
- academic (LearnHub), code (DevPlatform), gaming (GameStore), health (HealthBridge), ip (DnsManager), legal (DocketPro), security (IAManager), social_media (SocialConnect), energy (GridFlow), film (CinemaPro)

**Completely uncovered domains:**
- **agriculture** — nothing
- **business** — nothing
- **environment** — nothing

**Gap identified:** The **business domain** is a glaring hole. The closest existing systems are financial (payments/subscriptions) and travel (booking), but there is no general-purpose enterprise platform for managing customers, sales pipelines, marketing campaigns, products, quotes, orders, or approval workflows. A CRM (Customer Relationship Management) system — the most ubiquitous enterprise software category — fills this gap naturally.

---

## 2. Proposed Research Directions

### Candidate A — **DealFlow** (CRM / Sales Cloud)
**Domain:** business
**Value:** CRM is the most widely deployed enterprise software model, with the richest documented API (Salesforce REST/SOAP). The lead-to-opportunity-to-order pipeline, hierarchical accounts, campaign attribution, approval processes, and forecasting provide extraordinary complexity.

### Candidate B — **StockFlow** (Inventory / Supply Chain)
**Domain:** business
**Value:** An inventory and supply-chain management system (modeled on NetSuite or SAP) covering warehouses, stock items, purchase orders, transfer orders, and stocktaking. Fewer entity types but heavy in transaction mathematics and status orchestration.

### Candidate C — **HarvestLink** (Precision Agriculture)
**Domain:** agriculture
**Value:** Farm management covering fields, crops, planting/harvest windows, IoT soil sensors, equipment telemetry, and regulatory compliance. Rich temporal and geospatial constraints.

### COMMITMENT: **DealFlow** (CRM / Sales Cloud)

**Why DealFlow:**
1. **Business is the largest uncovered domain** — and CRM is its cornerstone application.
2. **The Salesforce REST API is exceptionally well-documented** with dozens of standard objects, complex lifecycle state machines (lead conversion, opportunity stage progression, quote-to-order), multi-level approval workflows, and campaign attribution models.
3. **Rich cross-entity dependencies** — an Opportunity depends on Account and Contact; Quote depends on Opportunity and Pricebook; CampaignMember bridges marketing to sales; Products require PricebookEntry before they are sellable. This creates the multi-step, dependency-heavy scenarios that make benchmark environments valuable.
4. **Realistic business rules** — minimum/maximum discount thresholds requiring approval, stage probability affecting forecast calculations, lead conversion as an atomic multi-record transaction, pricebook prerequisite chains, campaign influence attribution — all model authentic business constraints.

---

## 3. Overview

**DealFlow** models a full CRM (Customer Relationship Management) platform inspired by the Salesforce Sales Cloud REST API. It covers the entire customer lifecycle from initial lead capture through marketing campaigns, opportunity management, quote-to-order, and post-sale service.

**Core workflow:**
1. **Marketing** → Create Campaigns and add Leads/Contacts as Campaign Members with status tracking.
2. **Lead Generation** → Capture Leads (unqualified prospects) from campaigns or direct entry.
3. **Lead Qualification** → Nurture leads through statuses, then **convert** them into Account + Contact + (optional) Opportunity atomically.
4. **Sales Pipeline** → Manage Opportunities through defined stages (Prospecting → Qualification → Needs Analysis → Proposal → Negotiation → Closed Won/Lost), each with probability percentages driving forecast calculations.
5. **Product & Pricing** → Maintain a Product catalog with PricebookEntries that link Products to Pricebooks.
6. **Quoting** → Generate Quotes from Opportunities, with Quote Line Items priced from the Pricebook.
7. **Ordering** → Convert won Opportunities into Orders.
8. **Activity Tracking** → Log Tasks and Events against Leads, Contacts, Accounts, and Opportunities.
9. **Approvals** → Submit records (e.g., high-discount Opportunities) through multi-step approval processes with designated approvers.

**Core resources and their relationships:**
```
Campaign ──┬── CampaignMember (Lead/Contact) ── Lead
           │
Lead ──(convert)──► Account + Contact + [Opportunity]
                                           │
Account ──┬── Contact                       │
          └── Opportunity ──┬── OpportunityLineItem ── PricebookEntry ── Product2
                            │                                    │
                            └── Quote ── QuoteLineItem ───────────┘
                                                      │
                                                      └── Order ── OrderItem

Opportunity ──(approval)──► ApprovalSubmission ──► ApprovalWorkItem
Task/Event ──► (activity tracking on any parent)
```

---

## 4. Research Findings

### Salesforce REST API Structure

The Salesforce REST API (version 60.0+) provides:
- **CRUD via `/services/data/v60.0/sobjects/{ObjectName}/{id}`** — POST (create), GET (retrieve), PATCH (update), DELETE
- **Query via `/services/data/v60.0/query?q={SOQL}`** — SELECT ... FROM ... WHERE ... LIMIT
- **Search via `/services/data/v60.0/search?q={SOSL}`** — full-text search
- **Lead conversion** available only through SOAP API or Apex `Database.convertLead()`, not standard REST CRUD
- **Approval processing** via `/process/approvals/` resources
- **Composite resources** for batch operations
- **Record counts** — synchronous queries return up to 2,000 records per call

### Key Object Lifecycles

**Lead Lifecycle:**
- Statuses: `Open - Not Contacted`, `Working - Contacted`, `Closed - Converted`, `Closed - Not Converted`
- Conversion is atomic: creates Account (or reuses existing), Contact (or reuses existing), and optionally an Opportunity
- After conversion: Lead becomes read-only; `IsConverted=true`, `ConvertedAccountId`, `ConvertedContactId`, `ConvertedOpportunityId` are populated
- Campaign Memberships migrate from Lead to the new Contact automatically

**Opportunity Lifecycle:**
- Standard stages (Type=Open): Prospecting (10%), Qualification (20%), Needs Analysis (40%), Value Proposition (60%), Id. Decision Makers (70%), Perception Analysis (80%), Proposal/Price Quote (90%), Negotiation/Review (95%)
- Terminal stages (Type=Closed): Closed Won (100%), Closed Lost (0%)
- Stage changes generate `OpportunityHistory` records for auditing
- `Probability` is auto-set from the stage but can be manually overridden
- `Expected Revenue = Amount × Probability`
- `ForecastCategory` is tied to stage (Pipeline, Best Case, Commit, Closed, Omitted)
- Opportunities can have Products (OpportunityLineItem) only through a Pricebook

**Account Lifecycle:**
- Types: Prospect, Customer - Direct, Customer - Channel, Partner, Competitor, etc.
- Hierarchical via `ParentId` (self-referencing lookup, max 500 levels deep in theory but practically limited)
- Account hierarchy enables rollup reporting and territory assignment

**Quote-to-Order:**
- A Quote (statuses: Draft, In Review, Approved, Rejected, Presented, Ordered) is created from an Opportunity
- Quote Line Items reference PricebookEntry and carry Quantity/UnitPrice/Discount/TotalPrice
- When a Quote is "Ordered", an Order record is created with OrderItems
- Order statuses: Draft, Activated, Completed, Canceled

**Approval Process:**
- Records are submitted for approval via `submit()` or UI button
- Approval steps define: entry criteria, approver assignment (manager/queue/user), actions on approval/rejection
- Key objects: `ApprovalSubmission` (the request), `ApprovalWorkItem` (the approver's task)
- Records are locked during approval (cannot be edited)
- Multi-step: sequential or parallel, with jump/recall logic

**Campaign & CampaignMember:**
- Campaign types: Email, Webinar, Trade Show, Content, etc.
- Campaign statuses: Planned, In Progress, Completed, Aborted
- CampaignMember is the junction between Campaign and Lead or Contact
- Member Status per campaign (e.g., Sent, Responded, Registered, Attended, Purchased)
- `HasResponded` boolean determines response counting
- Campaign rollups: `NumberOfLeads`, `NumberOfContacts`, `NumberOfResponses`, `TotalAmountAllOpportunities`, `TotalAmountWonOpportunities`

### Field-Level Constraints
- `Name` is required on Account, Opportunity, Campaign, Product2, Pricebook2, Quote
- `LastName` and `Company` are required on Lead (Company is the firmographic anchor)
- `AccountId` is optional on Opportunity but required for quoting
- Standard picklists have defined value sets (Industry, LeadSource, Account.Type, etc.)
- Currency fields have precision (18 digits, 2 decimal places) by default
- TextArea fields max 32KB (Description) or 255 chars (standard string fields)
- `CloseDate` on Opportunity is a required field
- `StageName` on Opportunity is required; probability is auto-computed

---

## 5. Entities

### 1. User
**Purpose:** Represents a CRM user who owns records and performs actions.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| user_id | string | Auto-generated, prefix `usr_` | — | Unique identifier |
| username | string | 3-80 chars, alphanumeric, unique | — | Login name |
| first_name | string | 1-50 chars | — | Given name |
| last_name | string | 1-50 chars | — | Family name |
| email | string | Valid email format, unique | — | Email address |
| is_active | boolean | — | true | Whether user can log in |
| manager_id | string | FK to User, nullable | null | User's manager for approval routing |
| profile_id | string | FK to Profile, nullable | "Standard User" | Permission profile |

### 2. Profile
**Purpose:** Defines a set of permissions and record-type access.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| profile_id | string | Auto-generated, prefix `pro_` | — | Unique identifier |
| name | string | 1-100 chars, unique | — | Profile name |
| permissions | dict | — | {} | Key permissions (e.g., convert_leads, export_reports) |

### 3. Account
**Purpose:** Represents a company, organization, or household that is a customer, prospect, partner, or competitor.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| account_id | string | Auto-generated, prefix `acc_` | — | Unique identifier |
| name | string | 1-255 chars, required | — | Account name |
| type | string | Picklist: Prospect/Customer-Direct/Customer-Channel/Partner/Competitor/Other | "Prospect" | Account classification |
| industry | string | Picklist from reference data, nullable | null | Industry vertical |
| annual_revenue | float | ≥ 0, nullable | null | Estimated annual revenue |
| number_of_employees | integer | ≥ 0, nullable | null | Employee count |
| billing_street | string | 1-255 chars, nullable | null | Billing street address |
| billing_city | string | 1-50 chars, nullable | null | Billing city |
| billing_state | string | 2-char state code, nullable | null | Billing state |
| billing_postal_code | string | 5-10 chars, nullable | null | Billing postal code |
| billing_country | string | ISO 3166-1 alpha-2, nullable | null | Billing country |
| phone | string | 10-20 chars, nullable | null | Primary phone |
| website | string | Valid URL, max 255 chars, nullable | null | Company website |
| parent_id | string | FK to Account, self-referential, nullable | null | Parent account in hierarchy |
| owner_id | string | FK to User | — | Record owner |
| description | string | Max 32,000 chars | "" | Account description |
| is_active | boolean | — | true | Whether account is active |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 4. Contact
**Purpose:** Represents an individual person associated with one or more accounts.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| contact_id | string | Auto-generated, prefix `con_` | — | Unique identifier |
| account_id | string | FK to Account, required | — | Primary account |
| first_name | string | 1-50 chars, required | — | Given name |
| last_name | string | 1-50 chars, required | — | Family name |
| email | string | Valid email, max 80 chars, nullable | null | Email address |
| phone | string | 10-20 chars, nullable | null | Phone number |
| title | string | 1-128 chars, nullable | null | Job title |
| department | string | 1-100 chars, nullable | null | Department |
| birthdate | string | ISO 8601 date, must be in past, nullable | null | Date of birth |
| lead_source | string | Picklist from reference data, nullable | null | Original source |
| reports_to_id | string | FK to Contact, nullable | null | Manager contact |
| owner_id | string | FK to User | — | Record owner |
| is_active | boolean | — | true | Whether contact is active |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 5. Lead
**Purpose:** Represents an unqualified prospect before conversion to a full customer record.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| lead_id | string | Auto-generated, prefix `lea_` | — | Unique identifier |
| first_name | string | 1-50 chars, nullable | null | Given name |
| last_name | string | 1-50 chars, required | — | Family name |
| company | string | 1-255 chars, required | — | Lead's company |
| status | string | Picklist: Open-Not Contacted/Working-Contacted/Closed-Converted/Closed-Not Converted | "Open-Not Contacted" | Lead status |
| email | string | Valid email, max 80 chars, nullable | null | Email |
| phone | string | 10-20 chars, nullable | null | Phone |
| title | string | 1-128 chars, nullable | null | Job title |
| industry | string | Picklist from reference data, nullable | null | Lead's industry |
| annual_revenue | float | ≥ 0, nullable | null | Lead's company revenue |
| lead_source | string | Picklist: Web/Phone Referral/Purchased List/Partner/Other | "Other" | Where lead came from |
| rating | string | Picklist: Hot/Warm/Cold, nullable | null | Lead rating |
| is_converted | boolean | Read-only | false | Whether lead has been converted |
| converted_account_id | string | FK to Account, read-only, nullable | null | Account created during conversion |
| converted_contact_id | string | FK to Contact, read-only, nullable | null | Contact created during conversion |
| converted_opportunity_id | string | FK to Opportunity, read-only, nullable | null | Opportunity created during conversion |
| converted_date | string | ISO 8601 date, read-only, nullable | null | When lead was converted |
| owner_id | string | FK to User | — | Record owner |
| description | string | Max 32,000 chars | "" | Lead description |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 6. Opportunity
**Purpose:** Represents a potential sale or pending deal in the pipeline.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| opportunity_id | string | Auto-generated, prefix `opp_` | — | Unique identifier |
| name | string | 1-255 chars, required | — | Opportunity name |
| account_id | string | FK to Account, nullable | null | Related account |
| stage_name | string | Picklist from sales process (required) | "Prospecting" | Current stage in pipeline |
| close_date | string | ISO 8601 date, required | — | Expected close date |
| amount | float | ≥ 0, nullable | null | Estimated deal amount |
| probability | float | 0-100, read-only unless overridden | Computed from stage | Win probability percentage |
| expected_revenue | float | Computed (Amount × Probability), read-only | Computed | Weighted forecast value |
| forecast_category | string | Pipeline/Best Case/Commit/Closed/Omitted | Computed from stage | Forecast grouping |
| lead_source | string | Picklist from reference data, nullable | null | Original source |
| type | string | Picklist: New Business/Existing Business/Upgrade | "New Business" | Opportunity type |
| next_step | string | Max 255 chars, nullable | null | Description of next action |
| is_closed | boolean | Computed from stage, read-only | false | Whether stage type is Closed |
| is_won | boolean | Computed from stage, read-only | false | Whether stage is Closed Won |
| owner_id | string | FK to User | — | Record owner |
| pricebook2_id | string | FK to Pricebook2, nullable | null | Price book used for products |
| synced_quote_id | string | FK to Quote, nullable | null | Primary quote synced to opp |
| description | string | Max 32,000 chars | "" | Description |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 7. OpportunityLineItem
**Purpose:** Represents a product added to an opportunity, with pricing from the pricebook.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| opportunity_line_item_id | string | Auto-generated, prefix `oli_` | — | Unique identifier |
| opportunity_id | string | FK to Opportunity, required | — | Parent opportunity |
| pricebook_entry_id | string | FK to PricebookEntry, required | — | Pricebook entry providing the price |
| product2_id | string | FK to Product2 (denormalized) | — | The product |
| quantity | float | > 0, required | 1 | Number of units |
| unit_price | float | ≥ 0, required | — | Price per unit from pricebook |
| total_price | float | Computed (quantity × unit_price), read-only | Computed | Line total |
| discount_percent | float | 0-100, nullable | 0 | Discount percentage applied |
| description | string | Max 255 chars | "" | Line item description |

### 8. Product2
**Purpose:** Represents a sellable product in the catalog.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| product2_id | string | Auto-generated, prefix `prd_` | — | Unique identifier |
| name | string | 1-255 chars, required | — | Product name |
| product_code | string | 1-100 chars, unique | — | Stock-keeping code |
| description | string | Max 32,000 chars | "" | Product description |
| is_active | boolean | — | true | Whether product is sellable |
| family | string | Picklist from reference data, nullable | null | Product family/category |

### 9. Pricebook2
**Purpose:** Represents a price book that groups product prices.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| pricebook2_id | string | Auto-generated, prefix `pb_` | — | Unique identifier |
| name | string | 1-255 chars, required | — | Price book name |
| description | string | Max 32,000 chars | "" | Description |
| is_active | boolean | — | true | Whether price book is active |
| is_standard | boolean | Read-only | false | Whether this is the standard price book |

### 10. PricebookEntry
**Purpose:** Links a product to a price book with a specific price. A product must have an entry in the standard price book before it can appear in custom price books.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| pricebook_entry_id | string | Auto-generated, prefix `pbe_` | — | Unique identifier |
| pricebook2_id | string | FK to Pricebook2, required | — | Parent price book |
| product2_id | string | FK to Product2, required | — | The product |
| unit_price | float | > 0, required | — | Price for this product in this price book |
| is_active | boolean | — | true | Whether this entry is active |
| use_standard_price | boolean | — | false | Whether to use standard price book's price |

### 11. Quote
**Purpose:** Represents a formal price quotation sent to a customer.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| quote_id | string | Auto-generated, prefix `qte_` | — | Unique identifier |
| name | string | 1-255 chars, required | — | Quote name |
| opportunity_id | string | FK to Opportunity, required | — | Source opportunity |
| pricebook2_id | string | FK to Pricebook2, required | — | Price book used |
| status | string | Picklist: Draft/In Review/Approved/Rejected/Presented/Ordered | "Draft" | Quote status |
| grand_total | float | Computed, read-only | Computed | Sum of all line totals |
| discount_percent | float | 0-100, nullable | 0 | Overall discount percent |
| billing_street | string | Max 255 chars, nullable | null | Billing address |
| billing_city | string | Max 50 chars, nullable | null | Billing city |
| billing_state | string | 2-char state code, nullable | null | Billing state |
| billing_postal_code | string | 5-10 chars, nullable | null | Billing postal code |
| billing_country | string | ISO alpha-2, nullable | null | Billing country |
| description | string | Max 32,000 chars | "" | Quote notes |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 12. QuoteLineItem
**Purpose:** A single product line on a quote.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| quote_line_item_id | string | Auto-generated, prefix `qli_` | — | Unique identifier |
| quote_id | string | FK to Quote, required | — | Parent quote |
| pricebook_entry_id | string | FK to PricebookEntry, required | — | Price source |
| product2_id | string | FK to Product2 (denormalized) | — | The product |
| quantity | float | > 0, required | 1 | Quantity |
| unit_price | float | ≥ 0, required | — | Unit price |
| total_price | float | Computed, read-only | Computed | Line total |
| discount_percent | float | 0-100, nullable | 0 | Discount |

### 13. Order
**Purpose:** Represents a customer order, typically created from a won opportunity or an approved quote.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| order_id | string | Auto-generated, prefix `ord_` | — | Unique identifier |
| account_id | string | FK to Account, required | — | Customer account |
| opportunity_id | string | FK to Opportunity, nullable | null | Source opportunity |
| quote_id | string | FK to Quote, nullable | null | Source quote |
| status | string | Picklist: Draft/Activated/Completed/Canceled | "Draft" | Order lifecycle |
| effective_date | string | ISO 8601 date, required | — | Order effective date |
| total_amount | float | Computed, read-only | Computed | Order total |
| description | string | Max 32,000 chars | "" | Description |
| activated_at | string | ISO 8601, nullable | null | When activated |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 14. Campaign
**Purpose:** Represents a marketing initiative (email blast, webinar, trade show, etc.).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| campaign_id | string | Auto-generated, prefix `cmp_` | — | Unique identifier |
| name | string | 1-255 chars, required | — | Campaign name |
| type | string | Picklist: Email/Webinar/Trade Show/Content/Other | "Other" | Campaign type |
| status | string | Picklist: Planned/In Progress/Completed/Aborted | "Planned" | Campaign status |
| start_date | string | ISO 8601 date, nullable | null | Campaign start |
| end_date | string | ISO 8601 date, after start, nullable | null | Campaign end |
| budgeted_cost | float | ≥ 0, nullable | null | Planned cost |
| actual_cost | float | ≥ 0, nullable | null | Actual cost |
| expected_revenue | float | ≥ 0, nullable | null | Expected revenue |
| expected_response | float | 0-100, nullable | null | Expected response rate % |
| owner_id | string | FK to User | — | Campaign owner |
| description | string | Max 32,000 chars | "" | Description |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 15. CampaignMember
**Purpose:** Junction object linking a Lead or Contact to a Campaign.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| campaign_member_id | string | Auto-generated, prefix `cmb_` | — | Unique identifier |
| campaign_id | string | FK to Campaign, required | — | Parent campaign |
| lead_id | string | FK to Lead, nullable (mutually exclusive with contact_id) | null | Linked lead |
| contact_id | string | FK to Contact, nullable (mutually exclusive with lead_id) | null | Linked contact |
| status | string | Picklist defined per campaign (e.g., Sent/Responded/Purchased) | "Sent" | Member's current status |
| has_responded | boolean | — | false | Whether member has responded |
| response_date | string | ISO 8601 date, nullable | null | When member responded |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 16. Task
**Purpose:** Represents a to-do activity tracked against a CRM record.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| task_id | string | Auto-generated, prefix `tsk_` | — | Unique identifier |
| subject | string | 1-255 chars, required | — | Task subject |
| status | string | Picklist: Not Started/In Progress/Completed/Deferred | "Not Started" | Task status |
| priority | string | Picklist: High/Normal/Low | "Normal" | Priority |
| who_id | string | FK to Lead or Contact, nullable | null | Who this task relates to |
| what_id | string | FK to Account/Opportunity/etc., nullable | null | What record this relates to |
| activity_date | string | ISO 8601 date, nullable | null | Due date |
| description | string | Max 32,000 chars | "" | Task details |
| owner_id | string | FK to User | — | Task owner |
| is_closed | boolean | — | false | Whether completed |
| created_at | string | ISO 8601 | — | Creation timestamp |

### 17. ApprovalSubmission
**Purpose:** Represents a record that has been submitted for approval.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| approval_submission_id | string | Auto-generated, prefix `aps_` | — | Unique identifier |
| target_object_type | string | e.g., "Opportunity" | — | Type of record submitted |
| target_record_id | string | FK to the submitted record | — | The record being approved |
| status | string | Picklist: Pending/Approved/Rejected/Recalled | "Pending" | Overall approval status |
| submitted_by_id | string | FK to User | — | Who submitted |
| approver_id | string | FK to User, nullable | null | Current/assigned approver |
| comments | string | Max 32,000 chars | "" | Submission comments |
| is_locked | boolean | — | true | Whether the target record is locked |
| created_at | string | ISO 8601 | — | Creation timestamp |

---

## 6. Tools

### Account Tools

**create_account**
- **Parameters:** name (required), type, industry, annual_revenue, number_of_employees, billing_street, billing_city, billing_state, billing_postal_code, billing_country, phone, website, parent_id, owner_id, description
- **Behavior:** Creates a new Account. If parent_id is provided, validates it references an existing Account (no circular reference). Type defaults to "Prospect". Owner defaults to the acting user.
- **Returns:** Account object with generated account_id.
- **Errors:** DuplicateName (name already exists), InvalidParentId, InvalidOwnerId

**get_account**
- **Parameters:** account_id
- **Returns:** Full Account object.

**update_account**
- **Parameters:** account_id, plus any mutable fields.
- **Behavior:** Updates mutable fields. Cannot change parent_id to create circular reference (account being its own ancestor).
- **Returns:** Updated Account object.

**delete_account**
- **Parameters:** account_id
- **Behavior:** Fails if account has any Contacts, Opportunities, or Orders. Soft-deletes (sets is_active=false).
- **Returns:** Success confirmation.

**list_accounts**
- **Parameters:** page, per_page, type, industry, parent_id, owner_id
- **Returns:** Paginated list of Account objects.

### Contact Tools

**create_contact**
- **Parameters:** account_id (required), first_name, last_name, email, phone, title, department, birthdate, lead_source, reports_to_id, owner_id
- **Behavior:** Creates a new Contact under the specified Account. Validates account exists and is active.
- **Returns:** Contact object.
- **Errors:** InvalidAccountId, DuplicateEmail, InvalidReportsToId

**get_contact**
- **Parameters:** contact_id
- **Returns:** Full Contact object.

**update_contact**
- **Parameters:** contact_id, plus mutable fields.
- **Returns:** Updated Contact object.

**delete_contact**
- **Parameters:** contact_id
- **Returns:** Success confirmation.

**list_contacts**
- **Parameters:** page, per_page, account_id, email, owner_id
- **Returns:** Paginated list of Contact objects.

### Lead Tools

**create_lead**
- **Parameters:** first_name, last_name (required), company (required), status, email, phone, title, industry, annual_revenue, lead_source, rating, owner_id, description
- **Behavior:** Creates a new Lead in specified status (default "Open-Not Contacted").
- **Returns:** Lead object.
- **Errors:** DuplicateEmail, InvalidOwnerId

**get_lead**
- **Parameters:** lead_id
- **Returns:** Full Lead object.

**update_lead**
- **Parameters:** lead_id, plus mutable fields. Status changes validated against allowed transitions.
- **Behavior:** Once a Lead is converted (is_converted=true), only limited fields can be updated.
- **Returns:** Updated Lead object.

**delete_lead**
- **Parameters:** lead_id
- **Behavior:** Fails if lead is already converted (is_converted=true).
- **Returns:** Success confirmation.

**list_leads**
- **Parameters:** page, per_page, status, lead_source, owner_id, is_converted
- **Returns:** Paginated list of Lead objects.

**convert_lead** *(complex operation)*
- **Parameters:** lead_id, account_id (optional — reuse existing), contact_id (optional — reuse existing), create_opportunity (boolean, default true), opportunity_name (optional), opportunity_stage (optional), opportunity_close_date (optional), converted_status (required — a "Closed-Converted" status value)
- **Behavior:** 
  1. Validates lead is not already converted.
  2. If account_id not provided: creates a new Account with `Name=Lead.Company`, copies address, industry, phone, website from Lead.
  3. If contact_id not provided: creates a new Contact under the Account, maps first_name, last_name, email, phone, title from Lead.
  4. If create_opportunity=true: creates an Opportunity linked to the Account, with name (default "Company - Lead LastName"), stage, close_date.
  5. Populates `OpportunityContactRole` linking the Contact to the Opportunity as primary.
  6. Migrates any CampaignMembers from Lead to Contact.
  7. Sets lead's `is_converted=true`, populates converted_account_id, converted_contact_id, converted_opportunity_id, converted_date.
  8. This is an atomic operation — all-or-nothing.
- **Returns:** Dict with account_id, contact_id, opportunity_id (or null), lead_id, success.
- **Errors:** LeadAlreadyConverted, InvalidAccountId, InvalidContactId, InvalidConvertedStatus, MissingRequiredField

### Opportunity Tools

**create_opportunity**
- **Parameters:** name (required), account_id, stage_name (required, default "Prospecting"), close_date (required), amount, lead_source, type, next_step, owner_id, pricebook2_id, description
- **Behavior:** Creates Opportunity. Sets probability and forecast_category based on stage_name. If amount and probability are set, computes expected_revenue.
- **Returns:** Opportunity object.
- **Errors:** InvalidAccountId, InvalidStageName (not in sales process), CloseDateInPast

**get_opportunity**
- **Parameters:** opportunity_id
- **Returns:** Full Opportunity object with computed fields (probability, expected_revenue, is_closed, is_won).

**update_opportunity**
- **Parameters:** opportunity_id, plus mutable fields.
- **Behavior:** Changing stage_name auto-updates probability, forecast_category, is_closed, is_won. If amount is changed and probability is set, expected_revenue is recalculated. Cannot update a locked opportunity (under approval).
- **Returns:** Updated Opportunity object.

**delete_opportunity**
- **Parameters:** opportunity_id
- **Behavior:** Fails if opportunity has any Quotes or Orders. Fails if under active approval.
- **Returns:** Success confirmation.

**list_opportunities**
- **Parameters:** page, per_page, account_id, stage_name, owner_id, is_closed, close_date_from, close_date_to
- **Returns:** Paginated list of Opportunity objects.

**add_product_to_opportunity**
- **Parameters:** opportunity_id, pricebook_entry_id, quantity, unit_price (optional, overrides pricebook), discount_percent, description
- **Behavior:** Adds a product line item to the opportunity. Validates opportunity has a pricebook2_id set. Validates pricebook_entry_id belongs to that pricebook. If unit_price not provided, uses the pricebook entry's unit_price.
- **Returns:** OpportunityLineItem object.
- **Errors:** OpportunityHasNoPricebook, InvalidPricebookEntry, PricebookMismatch

**get_opportunity_products**
- **Parameters:** opportunity_id
- **Returns:** List of OpportunityLineItem objects.

**update_opportunity_product**
- **Parameters:** opportunity_line_item_id, quantity, unit_price, discount_percent, description
- **Returns:** Updated OpportunityLineItem object.

**remove_opportunity_product**
- **Parameters:** opportunity_line_item_id
- **Returns:** Success confirmation.

**compute_forecast**
- **Parameters:** owner_id, period (YYYY-MM format), stage_filter (optional)
- **Behavior:** Computes forecast summary for a user/territory for the given period: total_pipeline_amount, weighted_amount, commit_amount, closed_won_amount, closed_lost_count.
- **Returns:** Dict with forecast metrics.

### Product & Pricebook Tools

**create_product**
- **Parameters:** name (required), product_code (required), description, is_active, family
- **Behavior:** Creates a product. After creation, automatically creates a PricebookEntry in the Standard Pricebook (requires unit_price to be provided as additional parameter). Product must have standard pricebook entry before it can be added to custom pricebooks.
- **Returns:** Product2 object.
- **Errors:** DuplicateProductCode, MissingStandardPrice

**get_product**
- **Parameters:** product2_id
- **Returns:** Full Product2 object.

**update_product**
- **Parameters:** product2_id, plus mutable fields.
- **Returns:** Updated Product2 object.

**list_products**
- **Parameters:** page, per_page, family, is_active
- **Returns:** Paginated list of Product2 objects.

**create_pricebook**
- **Parameters:** name (required), description, is_active
- **Behavior:** Creates a pricebook. The "Standard Price Book" is a system-managed singleton created automatically if it doesn't exist. Custom pricebooks can be created freely.
- **Returns:** Pricebook2 object.
- **Errors:** DuplicateName

**get_pricebook**
- **Parameters:** pricebook2_id
- **Returns:** Pricebook2 object with entry count.

**add_pricebook_entry**
- **Parameters:** pricebook2_id, product2_id, unit_price (required), is_active, use_standard_price
- **Behavior:** Adds a product to a pricebook. If pricebook2_id is not the standard pricebook, validates that the product already has an active entry in the standard pricebook. If use_standard_price=true, unit_price is ignored and the standard price is used.
- **Returns:** PricebookEntry object.
- **Errors:** ProductNotInStandardPricebook, DuplicateEntry, InvalidPricebookId

**list_pricebook_entries**
- **Parameters:** pricebook2_id, product2_id, is_active
- **Returns:** List of PricebookEntry objects.

### Quote Tools

**create_quote**
- **Parameters:** opportunity_id (required), name, pricebook2_id (required), status, description
- **Behavior:** Creates a Quote linked to the Opportunity. Copies billing address from Opportunity's Account. If synced_quote_id is not already set on the opportunity, optionally sets it.
- **Returns:** Quote object.
- **Errors:** InvalidOpportunityId, InvalidPricebookId, OpportunityNotWonForOrderedStatus

**get_quote**
- **Parameters:** quote_id
- **Returns:** Quote object with grand_total computed.

**update_quote_status**
- **Parameters:** quote_id, status (required), optional field updates
- **Behavior:** Status transitions validated. "Ordered" status requires the opportunity to be Closed Won (or sets it). "Approved" may trigger approval workflow requirements. Cannot go from "Ordered" back to "Draft".
- **Returns:** Updated Quote object.
- **Errors:** InvalidTransition, OpportunityNotReady

**add_quote_line_item**
- **Parameters:** quote_id, pricebook_entry_id, quantity, unit_price, discount_percent
- **Behavior:** Adds a line item to the quote. Price must come from the quote's pricebook's entries.
- **Returns:** QuoteLineItem object.

**list_quote_line_items**
- **Parameters:** quote_id
- **Returns:** List of QuoteLineItem objects.

**create_order_from_quote**
- **Parameters:** quote_id
- **Behavior:** Creates an Order from an approved/ordered Quote. Copies line items as OrderItems. Sets Order status to "Draft". Sets quote status to "Ordered".
- **Returns:** Order object.
- **Errors:** QuoteNotApproved, QuoteAlreadyOrdered

### Campaign Tools

**create_campaign**
- **Parameters:** name (required), type, status, start_date, end_date, budgeted_cost, actual_cost, expected_revenue, expected_response, owner_id, description
- **Returns:** Campaign object.

**get_campaign**
- **Parameters:** campaign_id
- **Returns:** Campaign with computed rollup counts (members, responses).

**update_campaign**
- **Parameters:** campaign_id, plus mutable fields.
- **Returns:** Updated Campaign object.

**list_campaigns**
- **Parameters:** page, per_page, type, status, owner_id
- **Returns:** Paginated list.

**add_campaign_member**
- **Parameters:** campaign_id, lead_id or contact_id (exactly one), status
- **Behavior:** Adds a lead or contact to a campaign. Validates (campaign_id, lead_id) or (campaign_id, contact_id) uniqueness. If contact_id is provided and the same person exists as a Lead campaign member (detected by matching email), the record is updated instead.
- **Returns:** CampaignMember object.
- **Errors:** DuplicateMember, InvalidCampaignId, InvalidLeadId, InvalidContactId

**update_campaign_member_status**
- **Parameters:** campaign_member_id, status
- **Behavior:** Updates status. If status has `has_responded=true` and previous status had `has_responded=false`, sets `has_responded=true` and `response_date` to today.
- **Returns:** Updated CampaignMember object.

**list_campaign_members**
- **Parameters:** campaign_id, status, has_responded
- **Returns:** Paginated list.

### Activity Tools

**create_task**
- **Parameters:** subject (required), status, priority, who_id, what_id, activity_date, description, owner_id
- **Behavior:** Validates who_id references a Lead or Contact. Validates what_id references a supported object type.
- **Returns:** Task object.

**update_task**
- **Parameters:** task_id, plus mutable fields.
- **Returns:** Updated Task object.

**list_tasks**
- **Parameters:** page, per_page, who_id, what_id, status, owner_id, is_closed
- **Returns:** Paginated list.

### Approval Tools

**submit_for_approval**
- **Parameters:** target_object_type (required), target_record_id (required), comments, approver_id (optional)
- **Behavior:** Submits a record for approval. Creates ApprovalSubmission in "Pending" status. Locks the target record (prevents edits). If approver_id is provided, assigns that specific user; otherwise uses the record owner's manager from manager_id. If no manager is configured, uses a default queue.
- **Returns:** ApprovalSubmission object.
- **Errors:** AlreadySubmitted, NoApproverAvailable, LockedRecordNotFound

**approve_record**
- **Parameters:** approval_submission_id, comments
- **Behavior:** Approves the submission. Sets status to "Approved". Unlocks the target record.
- **Returns:** Updated ApprovalSubmission object.

**reject_record**
- **Parameters:** approval_submission_id, comments
- **Behavior:** Rejects the submission. Sets status to "Rejected". Unlocks the target record.
- **Returns:** Updated ApprovalSubmission object.

**recall_approval**
- **Parameters:** approval_submission_id
- **Behavior:** Recalls a pending approval request. Sets status to "Recalled". Unlocks the target record. Only the submitter can recall.
- **Returns:** Updated ApprovalSubmission object.

**get_approval_submission**
- **Parameters:** approval_submission_id
- **Returns:** Full ApprovalSubmission object.

---

## 7. Complexity Design

### Resource Lifecycles & State Machines

**Lead Lifecycle:**
```
Open-Not Contacted ──► Working-Contacted ──► Closed-Converted
     │                      │                      │
     │                      └──► Closed-Not Converted
     └────────────────────► Closed-Not Converted
```
- Once `Closed-Converted`: Lead becomes read-only; is_converted=true, conversion IDs populated
- Backward transitions allowed: from Working-Contacted to Open-Not Contacted
- Cannot transition from Closed-Converted to any other state
- Closed-Not Converted can be reopened to Working-Contacted

**Account Lifecycle:**
```
Active ──► Inactive
```
- Hierarchical: Parent accounts cannot be inactivated if they have active child accounts
- ParentId change validated: no circular references (Account A → Account B → Account C → Account A)

**Opportunity Lifecycle (Stage Machine):**
```
Prospecting (10%) ──► Qualification (20%) ──► Needs Analysis (40%) ──► Value Proposition (60%)
     │                                                        │
     └─────────────────────────────────── Closed Lost (0%) ────┘
                                                
Value Proposition ──► Id. Decision Makers (70%) ──► Perception Analysis (80%)
                                                         │
                                 ┌─────────────────────────┘
                                 ▼
                    Proposal/Price Quote (90%) ──► Negotiation/Review (95%)
                                                            │
                                              ┌─────────────┤
                                              ▼             ▼
                                       Closed Won (100%)  Closed Lost (0%)
```
- Stages can be skipped forwards (e.g., from Prospecting to Needs Analysis)
- Cannot move backwards except within "Open" stages (some orgs restrict this)
- Closed Won and Closed Lost are terminal: no transitions out
- Probability auto-set from stage unless manually overridden; override persists across stage changes

**Quote Lifecycle:**
```
Draft ──► In Review ──► Approved ──► Presented ──► Ordered
                 │            │
                 └── Rejected ─┘
```
- Draft → In Review: requires at least one QuoteLineItem
- In Review → Approved: may require approval submission
- Approved → Presented: marks quote ready for customer
- Presented → Ordered: creates Order; requires Opportunity to be Closed Won
- Rejected can go back to Draft for revisions

**Order Lifecycle:**
```
Draft ──► Activated ──► Completed ──► [Canceled]
```
- Draft → Activated: locks order for editing
- Activated → Completed: fulfillment complete
- Activated → Canceled: cancel order (partial refund logic optional)
- Once Completed, cannot be changed

**Campaign Lifecycle:**
```
Planned ──► In Progress ──► Completed
     │                        │
     └── Aborted ─────────────┘
```

### Rules

**R1 — Lead Conversion Atomicity Rule:** Converting a Lead is an all-or-nothing transaction. If any part fails (creating Account, Contact, or Opportunity; migrating CampaignMembers), the entire operation rolls back. The Lead remains unconverted with no orphaned records.

**R2 — Pricebook Prerequisite Chain:** A product (Product2) must have an active PricebookEntry in the Standard Price Book (is_standard=true) before it can be added to any custom price book. Attempting to add a product entry to a non-standard pricebook without a standard pricebook entry fails with `ProductNotInStandardPricebook`.

**R3 — Opportunity Pricebook Constraint:** Before any product (OpportunityLineItem) can be added to an Opportunity, the Opportunity must have a `pricebook2_id` set. All line items must reference PricebookEntry records belonging to that same Pricebook. Mixing products from different pricebooks on the same opportunity is prohibited.

**R4 — Approval Locking:** When a record is submitted for approval, it becomes locked (is_locked=true). While locked, all update operations on the record fail with `RecordLocked`. Only approve, reject, or recall can unlock it.

**R5 — Discount Approval Threshold:** If a discount on an Opportunity or Quote exceeds 40%, the record must go through an approval process before the discount can be applied. Creating/updating a line item or quote with discount_percent > 40 without an approved submission generates an error.

**R6 — Campaign Member Uniqueness:** A given Lead or Contact may appear in a Campaign only once. The combination (campaign_id, lead_id) or (campaign_id, contact_id) must be unique. If the Lead converts to a Contact and the Contact later attempts to join the same campaign, the existing CampaignMember is updated rather than duplicated.

**R7 — Order from Quote:** An Order can only be created from a Quote with status "Presented" or "Ordered". Creating the Order sets the Quote status to "Ordered" and creates OrderItems from the QuoteLineItems. The associated Opportunity must be Closed Won.

**R8 — Account Parent Hierarchy Constraint:** An Account cannot be its own ancestor. The parent_id chain must not create a cycle. Max depth of hierarchy: 500 levels.

**R9 — Stage-CloseDate Synchronization:** When an Opportunity is set to Closed Won or Closed Lost, its close_date is automatically frozen (further updates to close_date are rejected). The system records the close_date as the date of stage change if not already set.

### Dependencies

**D1 — create_contact → requires valid Account:** A Contact cannot exist without an Account. The `account_id` must reference an existing, active Account. Deleting an Account is blocked if it has active Contacts.

**D2 — convert_lead → Account/Opportunity dependency:** Lead conversion creates or reuses an Account. If reusing an existing Account (account_id provided), that Account must exist. If create_opportunity=true, a valid stage and close_date must be derivable.

**D3 — add_product_to_opportunity → Pricebook and Product dependency:** Before a product can be added, the Opportunity must have a Pricebook. The PricebookEntry must exist for that product in that Pricebook. The Product must be active.

**D4 — create_quote → Opportunity dependency:** A Quote must reference an Opportunity. The Opportunity's Account becomes the default billing account for the Quote.

**D5 — create_order_from_quote → Quote/Opportunity dependency:** The Quote must exist with status "Presented" or "Ordered". The associated Opportunity must be in "Closed Won" stage. Creating the Order updates both the Quote status and locks further modifications.

**D6 — campaign_member → Campaign and Lead/Contact dependency:** Each CampaignMember links exactly one Campaign to exactly one Lead or Contact (not both). On Lead conversion, existing CampaignMembers for the Lead automatically migrate their `lead_id` → `contact_id` reference.

**D7 — approval_submission → target record dependency:** The target record must exist and not already be under active approval. A record can have only one active approval submission at a time. The target object type must be approval-enabled.

**D8 — add_pricebook_entry (custom) → standard Pricebook dependency:** A product must have a PricebookEntry in the Standard Pricebook before it can appear in any custom pricebook.

### Constraints

**C1 — Field Length Limits:** Standard string fields (name, first_name, last_name, city, etc.) are limited to 255 characters maximum. Currency fields have 18-digit precision. Description/textarea fields max 32,000 characters.

**C2 — Account Name Uniqueness:** Account names must be case-insensitive unique (no two accounts with "Acme Corp" and "acme corp").

**C3 — Product Code Uniqueness:** Product codes (product_code) must be unique across all products.

**C4 — Opportunity Close Date:** Must not be more than 10 years in the past. For new opportunities, close_date cannot be more than 90 days in the past (allowing for retroactive entry).

**C5 — Max Line Items:** An Opportunity or Quote may have a maximum of 200 line items. A Quote Line Item may have a discount up to 100%.

**C6 — Discount Cap:** Discount percentages on OpportunityLineItem and QuoteLineItem are capped at 90% without requiring system admin override. Over 90% is rejected outright.

**C7 — Pipeline Stage Count:** A sales process must have at least 3 stages and at most 10 stages. At least one stage must be of Type "Closed Won" and one of Type "Closed Lost".

**C8 — Campaign Member Statuses:** Each Campaign may define up to 10 custom member statuses. At least one status must have `has_responded=true`.

**C9 — Quote Line Item Pricing:** The unit_price on a QuoteLineItem must be ≥ 0 and cannot exceed 100× the pricebook entry's unit_price without approval.

**C10 — Lead Conversion Data Preservation:** After conversion, the Lead record's custom field data is mapped to the new Account, Contact, and Opportunity according to field mappings. Unmapped fields lose their data — they are not carried over.

**C11 — Max Approval Steps:** An approval process can have at most 10 sequential steps (approvers in chain).

**C12 — Owner Assignment:** A user can own at most 10,000 records (cumulative across all object types) to prevent system performance degradation.

---

## 8. Reference Data

### Lead Status Values
| Status | IsConverted Category | Description |
|---|---|---|
| Open - Not Contacted | Open | New lead, no outreach yet |
| Working - Contacted | Open | Outreach in progress |
| Closed - Converted | Converted | Lead successfully converted |
| Closed - Not Converted | Converted | Lead disqualified |

### Opportunity Stage Values (Default Sales Process)
| Stage Name | Type | Probability | Forecast Category |
|---|---|---|---|
| Prospecting | Open | 10% | Pipeline |
| Qualification | Open | 20% | Pipeline |
| Needs Analysis | Open | 40% | Pipeline |
| Value Proposition | Open | 60% | Best Case |
| Id. Decision Makers | Open | 70% | Best Case |
| Perception Analysis | Open | 80% | Commit |
| Proposal/Price Quote | Open | 90% | Commit |
| Negotiation/Review | Open | 95% | Commit |
| Closed Won | Closed Won | 100% | Closed |
| Closed Lost | Closed Lost | 0% | Omitted |

### Industry Picklist Values
Agriculture, Apparel, Banking, Biotechnology, Chemicals, Communications, Construction, Consulting, Education, Electronics, Energy, Engineering, Entertainment, Environmental, Finance, Food & Beverage, Government, Healthcare, Hospitality, Insurance, Legal, Manufacturing, Media, Not for Profit, Pharmaceuticals, Real Estate, Retail, Software, Technology, Telecommunications, Transportation, Utilities, Other

### Lead Source Picklist Values
Web, Phone Referral, Purchased List, Partner, Trade Show, Email, Webinar, Conference, Other

### Account Type Picklist Values
Prospect, Customer - Direct, Customer - Channel, Partner, Competitor, Influencer, Other

### Product Family Picklist Values
Hardware, Software, Services, Subscription, Consumable, Accessory, Other

### Campaign Type Picklist Values
Email, Webinar, Trade Show, Content, Social Media, Direct Mail, Event, Other

### Campaign Status Values
Planned, In Progress, Completed, Aborted

### Campaign Member Default Status Values (per campaign)
| Status | Has Responded |
|---|---|
| Sent | false |
| Opened | false |
| Responded | true |
| Registered | true |
| Attended | true |
| Purchased | true |
| Declined | false |
| Bounced | false |

### Task Status Values
Not Started, In Progress, Completed, Deferred

### Task Priority Values
High, Normal, Low

### Quote Status Values
Draft, In Review, Approved, Rejected, Presented, Ordered

### Order Status Values
Draft, Activated, Completed, Canceled

### Country Codes (Billing)
US, CA, GB, DE, FR, JP, AU, IN, BR, MX, SG, NL, SE, CH, IT, ES, NZ, HK, KR, ZA

### Sample Products (Standard Pricebook)
| Product Code | Name | Family | Unit Price |
|---|---|---|---|
| PRO-SaaS-Basic | Basic SaaS Subscription | Subscription | 99.00 |
| PRO-SaaS-Pro | Pro SaaS Subscription | Subscription | 299.00 |
| PRO-SaaS-Enterprise | Enterprise SaaS Subscription | Subscription | 999.00 |
| HW-SRV-100 | Edge Server 100 | Hardware | 2499.00 |
| HW-SRV-200 | Edge Server 200 | Hardware | 4999.00 |
| HW-RTR-X | Network Router X | Hardware | 799.00 |
| SW-LIC-BASE | Base License | Software | 149.00 |
| SW-LIC-PREMIUM | Premium License | Software | 499.00 |
| SVC-ONBOARD | Onboarding Service | Services | 1500.00 |
| SVC-TRAINING | Team Training | Services | 2999.00 |
| SVC-CONSULT-DAY | Consulting Day | Services | 1999.00 |
| SUB-SUPPORT-B | Basic Support (1yr) | Subscription | 499.00 |
| SUB-SUPPORT-P | Premium Support (1yr) | Subscription | 1499.00 |
| ACC-CABLE-KIT | Cable Accessory Kit | Accessory | 49.00 |
| ACC-MOUNT-KIT | Mounting Kit | Accessory | 79.00 |

---

## 9. Sources

| URL | Contribution |
|---|---|
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_lead.htm | Lead object field reference, conversion fields, status values |
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_opportunity.htm | Opportunity object, stage names, probability, forecast category, field definitions |
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_account.htm | Account object, parent hierarchy via ParentId, type and industry picklists |
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_contact.htm | Contact object, relationship to Account, ReportsTo hierarchy |
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_campaign.htm | Campaign object, statuses, rollup fields (NumberOfLeads, NumberOfResponses) |
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_campaignmember.htm | CampaignMember junction object, status per campaign, HasResponded flag |
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_opportunitylineitem.htm | OpportunityLineItem, relationship to PricebookEntry |
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_quote.htm | Quote object, statuses, relationship to Opportunity |
| https://developer.salesforce.com/docs/atlas.en-us.object_reference.meta/object_reference/sforce_api_objects_quotelineitem.htm | QuoteLineItem, relationship to PricebookEntry and OpportunityLineItemId |
| https://developer.salesforce.com/docs/atlas.en-us.api.meta/api/sforce_api_calls_convertlead.htm | LeadConvert/convertLead() call details, field mappings, conversion rules |
| https://www.octavehq.com/post/salesforce-lead-conversion-process-automation | Comprehensive lead conversion walkthrough — Account/Contact/Opportunity creation, field mapping, CampaignMember migration |
| https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/api_rest/resources_list.htm | REST API resource listing — CRUD endpoints, query, search |
| https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/api_rest/using_resources_working_with_records.htm | Working with records — create, update, delete, upsert patterns |
| https://salesforce.rest/ | REST API reference summary with endpoint examples |
| https://ascendix.com/blog/salesforce-opportunity-stages/ | Opportunity stages, probability percentages, stage-to-forecast mapping |
| https://www.salesforceben.com/salesforce-opportunity-best-practices/ | Stage configuration, probability, forecast category best practices |
| https://www.weflow.ai/blog/salesforce-opportunity-management | Default stage table (9 stages), forecast categories, field breakdown |
| https://medium.com/@rahulmadupu5/understand-the-relation-between-opportunity-opportunityproduct-pricebook-pricebookentry-and-5384a97c85a8 | ERD relationships between Opportunity, OpportunityLineItem, PricebookEntry, Product2, Pricebook2 |
| https://salesforcedictionary.com/terms/price-book-entry | PricebookEntry, Standard Price Book prerequisite, UseStandardPrice flag |
| https://salesforcedictionary.com/terms/campaign-member | CampaignMember details — Lead vs Contact split, HasResponded, migration on conversion |
| https://www.salesforceben.com/salesforce-spring-25-release-new-flow-approval-process-capabilities/ | Flow Approval Orchestration — stages, steps, ApprovalSubmission, ApprovalWorkItem objects |
| https://trailhead.salesforce.com/content/learn/modules/business_process_automation/build-an-approval-process | Approval process setup — entry criteria, approver assignment, approval/rejection actions |
| https://developer.salesforce.com/docs/atlas.en-us.sfFieldRef.meta/sfFieldRef/salesforce_field_reference_Lead.htm | Lead field reference (comprehensive field list with types, lengths) |
| https://developer.salesforce.com/docs/atlas.en-us.api_meta.meta/api_meta/standardvalueset_names.htm | Standard picklist value set names for Industry, LeadSource, AccountType, etc. |
| https://help.salesforce.com/s/articleView?id=sales.account_parent.htm&language=en_US&type=5 | Account hierarchy considerations, ParentId rules |
| https://www.leandata.com/blog/parent-account-salesforce-hierarchy-limitations/ | Parent account hierarchy depth limitations |
| https://developer.salesforce.com/docs/platform/data-models/guide/customer.html | Customer data model — Account, Contact, Lead relationship diagrams |