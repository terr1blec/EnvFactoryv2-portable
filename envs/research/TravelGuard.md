# TravelGuard — GDS-Inspired Travel Insurance Marketplace

## 1. Existing-Environment Analysis

The three existing environments all operate in the **travel** domain and follow a GDS-inspired marketplace pattern:

| Environment | Core Service | Search → Price → Book → Manage Lifecycle |
|---|---|---|
| **FlightHub** | Flight booking (Amadeus GDS) | search_flights → price_flight_offer → create_booking → ticket_order / cancel_order / modify_ancillaries |
| **HotelBooking** | Hotel reservation | search_hotels → check_rate → create_booking → get_booking / modify_booking / cancel_booking |
| **CarRental** | Car rental (GDS vehicle booking) | search_vehicles → get_vehicle_details / check_availability → create_booking → modify_booking / cancel_booking |

**Gaps identified:**

1. **Counterparts** — Every trip that involves flights, hotels, or car rentals implies a need for travel insurance. Travelers buying a flight + hotel package naturally need trip protection. This is the most direct gap: insurance as the logical companion product.

2. **Adjacent systems** — Beyond booking, there are travel-adjacent services wholly unrepresented: travel insurance, visa/document management, airport lounge booking, ground transport, and baggage tracking.

3. **Complexity gap** — Insurance introduces entirely different kinds of complexity: risk assessment (underwriting), coverage hierarchies, sub-limits and deductibles, policy exclusions, pre-existing condition rules, cooling-off periods, and claims processing with document requirements. This is richer and more regulatory than the "book and cancel" lifecycle.

4. **Domain coverage** — All three existing environments are pure *travel booking/reservation*. Insurance adds a risk-transfer and post-purchase service layer (claims) that no existing environment touches.

## 2. Proposed Research Directions & Commitment

### Candidate Directions

| Direction | Domain | Rationale |
|---|---|---|
| **TravelGuard** (Travel Insurance) | travel | Direct counterpart to all three existing systems. Every flight, hotel, or car rental booking can be paired with a travel protection plan. Insurance introduces underwriting rules, coverage hierarchies, deductibles, exclusions, and claims processing — realistic complexity that no existing environment covers. |
| **RailBooking** (Train Ticketing) | travel | A fourth major travel vertical absent from the set. Complex fare structures, seat maps, station codes, cross-border rail, and rail passes. But overlaps significantly with FlightHub's booking lifecycle pattern. |
| **TripPlanner** (Multi-Product Itinerary) | travel | Aggregates flight+hotel+car+insurance into a single booking flow. Compelling but risks scope creep and too much overlap with existing environments. |

### Commitment: **TravelGuard**

**Why TravelGuard?** It is the only direction that:
- Serves as a **natural cross-sell companion** to all three existing environments (you wouldn't pair a rail booking with a car rental, but insurance pairs with everything).
- Introduces **fundamentally new complexity** — underwriting risk assessment, coverage sub-limits, pre-existing condition rules, claims processing with document verification — that challenges the agent with reasoning beyond "find the cheapest option."
- Follows the same **GDS distribution model** as the existing environments: Amadeus Insurance Web Services, AXA Partners APIs, and Allianz API Connect all operate as insurance aggregators/distributors for travel sellers.
- Has a **full lifecycle beyond purchase**: policies can be amended, cancelled (cooling-off), and — most importantly — **claimed against**, which is a multi-step document-heavy workflow unlike anything in the existing set.

## 3. Overview

**TravelGuard** is a GDS-style travel insurance distribution platform. It allows agents and OTAs to:

1. **Search** available insurance plans from multiple providers based on trip parameters.
2. **Quote** a specific plan — this triggers underwriting and returns a priced premium with full coverage breakdowns, limits, and exclusions.
3. **Bind/Issue** a policy — purchase the insurance, generating a policy number and certificate.
4. **Manage** policies — retrieve details, cancel within cooling-off periods, amend coverage.
5. **File claims** — submit claims against an in-force policy with supporting documents, track claim status through adjudication.

**Core resources and their relationships:**

```
InsuranceProvider (1) ──→ (many) InsurancePlan
InsurancePlan (1) ──→ (many) CoverageBenefit
InsurancePlan (1) ──→ (many) DestinationZone (where coverage applies)
Traveler (many) ──→ (1) PolicyQuote
PolicyQuote (1) ──→ (1) InsurancePlan
PolicyQuote (1) ──→ (1) TravelInsurancePolicy (after binding)
TravelInsurancePolicy (1) ──→ (many) Claim
Claim (1) ──→ (many) ClaimDocument
```

## 4. Research Findings

### 4.1 The GDS Travel Insurance Distribution Model

Travel insurance is distributed through the same GDS infrastructure as flights and hotels. **Amadeus Insurance Web Services** provides XML messaging that lets front-office systems communicate with insurance providers connected to Amadeus. Key access points:

- **Amadeus Insurance Shopping API** — request a list of priced products matching customer parameters.
- **Amadeus Insurance Booking API** — book/issue a selected insurance product.
- **INBSYS International** — dedicated insurance distribution platform integrated with all three major GDSs (Amadeus A-TA, Sabre TiBi, Travelport TiBi).

The **Open Travel Alliance (OTA)** specifies standard XML schemas: `OTA_InsuranceQuoteRQ`, `OTA_InsuranceBookRQ`, `OTA_InsuranceQuoteRS`, `OTA_InsuranceBookRS` with entities like `InsCoverageDetail`, `CoverageRequirements`, `CoveredTravelers`, `InsuranceCustomer`, `PlanCost`.

### 4.2 Major Insurance Providers

| Provider | Plan Tiers | Coverage Types | API Style |
|---|---|---|---|
| **AXA Partners** | Explorer (OnTrip, Standard, Select, Elite, North America) | Trip cancellation, interruption, delay, medical expenses ($100K), evacuation ($150K), baggage ($1K), AD&D | REST API (Sales, Policy Management, Claims & Services endpoints) |
| **AIG Travel Guard** | Deluxe, Preferred, Essential | Trip cancellation, medical, evacuation, baggage, CFAR, rental vehicle damage | SOAP/XML plus partner APIs |
| **Allianz Travel** | OneTrip (Premier, Prime, Basic), AllTrips (Executive, Prime, Basic) | Trip cancellation, interruption, medical, baggage, hospital liability | REST API (JSON/XML content negotiation) |
| **World Nomads** | Standard, Explorer (200+ adventure activities) | Trip cancellation, delay, medical, evacuation, rental car damage, extreme sports | Partner API |

### 4.3 Coverage Types (Industry Standard)

| Coverage Type | Typical Limits | Description |
|---|---|---|
| Trip Cancellation | 100% of insured trip cost | Reimburses prepaid non-refundable costs if trip cancelled for covered reason |
| Trip Interruption | 100-150% of insured trip cost | Reimburses unused portion + additional transport home if trip cut short |
| Trip Delay | $1,000-$2,000 ($200/day after 6-12 hrs) | Expenses during covered delays |
| Emergency Medical | $50K-$250K | Hospital/doctor treatment abroad |
| Medical Evacuation | $100K-$500K | Transport to adequate facility or repatriation |
| Baggage Loss | $500-$3,000 | Lost/stolen/damaged belongings (per-item sub-limits) |
| Baggage Delay | $200-$500 (after 12-24 hrs) | Essentials during delayed baggage |
| Cancel For Any Reason (CFAR) | 50-75% of trip cost | Optional upgrade, must buy within 14-21 days of initial trip payment |
| Accidental Death & Dismemberment | $10K-$25K | Lump sum for covered accident |
| Change Fee | $100-$150 | Fee waiver if trip changed for covered reason |

### 4.4 Premium Calculation Factors

Premium ≈ Base Rate × (Age Factor × Destination Risk × Duration × Coverage Level × Number of Travelers) + Taxes

Key factors by weight:
1. **Trip cost** — the primary driver (4-12% of total trip cost typical)
2. **Traveler age** — rates increase significantly after age 60-65
3. **Destination** — risk zones (Zone 1 = low risk like Western Europe/Japan, Zone 2 = medium, Zone 3 = high risk)
4. **Trip duration** — longer = more exposure = higher premium
5. **Coverage level** — higher limits and CFAR add-ons increase cost
6. **Number of travelers** — family plans vs individual

### 4.5 Claims Process

Standard claim workflow:
1. **Notice** — Claimant notifies insurer within specified period (typically 30-90 days of incident)
2. **Documentation** — Required varies by claim type:
   - Trip cancellation: cancellation notices, receipts, proof of non-refundable expenses, medical certificates
   - Medical: doctor reports, hospital bills, prescription receipts
   - Baggage: police report (theft), airline property irregularity report, receipts for essentials
   - Trip delay: airline delay certificate, receipts for meals/lodging
3. **Adjudication** — Insurer reviews against policy terms, applies deductibles and sub-limits
4. **Settlement** — Approval/rejection, payment issued

### 4.6 Underwriting Rules & Exclusions

- **Pre-existing condition exclusion**: Medical conditions existing 60-180 days before purchase are excluded unless waiver is obtained by purchasing within 14-21 days of initial trip deposit
- **Age caps**: Many plans have max entry age (e.g., 75-85) or apply surcharges for seniors
- **Geographic exclusions**: Countries under government "do not travel" advisories may be excluded
- **Activity exclusions**: Extreme sports, unguided backcountry travel, etc.
- **Cooling-off period**: 14-30 days (varies by jurisdiction) — policy can be cancelled for full refund if no claim has been filed
- **Alcohol/drug exclusion**: Claims related to intoxication not covered
- **War/terrorism exclusion**: Standard exclusion in most policies

## 5. Entities

### InsuranceProvider
**Purpose**: Represents an insurance carrier offering plans through the platform (e.g., AXA, AIG, Allianz).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| code | string | 2-5 uppercase chars, unique | - | Provider code (e.g., "AXA", "AIG", "ALZ") |
| name | string | max 100 chars | - | Full legal name |
| rating | string | One of: AAA, AA+, AA, AA-, A+, A, A-, BBB+ | "A" | Financial strength rating |
| contact_phone | string | E.164 format | - | Customer service number |
| website | string | Valid URL | - | Provider website |
| active | boolean | - | true | Whether provider is currently on-platform |

### InsurancePlan
**Purpose**: A specific insurance product/plan offered by a provider, with a defined set of coverage benefits.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| code | string | Unique, max 20 chars | - | Plan code (e.g., "EXPLORER_STD") |
| provider_code | string | FK to InsuranceProvider | - | Parent provider |
| name | string | max 100 chars | - | Display name (e.g., "Explorer Standard") |
| description | string | max 2000 chars | - | Marketing description |
| tier | string | One of: BASIC, STANDARD, PREMIUM, ELITE | "STANDARD" | Plan tier level |
| type | string | One of: SINGLE_TRIP, ANNUAL_MULTI_TRIP | - | Trip frequency covered |
| max_trip_duration_days | integer | 1-365 | 90 | Maximum days per trip covered |
| max_trip_cost | float | 0-250000 | 50000 | Maximum trip cost covered |
| max_covered_age | integer | 18-120 | 75 | Maximum age at purchase |
| min_covered_age | integer | 0-120 | 0 | Minimum age at purchase |
| cfar_available | boolean | - | false | Whether CFAR upgrade is offered |
| cfar_refund_pct | float | 0.0-75.0 | 0.0 | % of trip cost CFAR reimburses (if available) |
| cfar_purchase_window_days | integer | 0-30 | 14 | Days from initial payment to buy CFAR |
| pre_existing_waiver_window_days | integer | 0-30 | 15 | Days from initial payment to get pre-existing condition waiver |
| cooling_off_days | integer | 0-30 | 14 | Days policy can be cancelled for full refund |
| currency | string | ISO 4217 | "USD" | Pricing currency |
| base_premium_rate | float | 0.0-100.0 | 5.5 | Base rate as % of trip cost |
| active | boolean | - | true | Whether plan is currently bookable |

### CoverageBenefit
**Purpose**: A specific coverage type within an insurance plan, with its limits, sub-limits, and deductible.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Auto-generated UUID | - | Unique identifier |
| plan_code | string | FK to InsurancePlan | - | Parent plan |
| coverage_type | string | Enum: TRIP_CANCELLATION, TRIP_INTERRUPTION, TRIP_DELAY, MEDICAL_EXPENSES, MEDICAL_EVACUATION, BAGGAGE_LOSS, BAGGAGE_DELAY, AD_D, CHANGE_FEE, CFAR | - | Type of coverage |
| name | string | max 100 chars | - | Display name |
| description | string | max 500 chars | - | What this benefit covers |
| limit_amount | float | 0.0-1000000.0 | - | Maximum benefit amount per occurrence |
| limit_type | string | One of: FIXED, PERCENT_OF_TRIP_COST, PER_DAY | "FIXED" | How the limit is denominated |
| limit_unit | string | For PER_DAY: "DAY", else null | null | Unit for per-day limits |
| deductible_amount | float | 0.0-10000.0 | 0.0 | Amount deducted from each claim |
| deductible_type | string | One of: NONE, PER_CLAIM, PER_DAY, WAITING_PERIOD | "NONE" | Deductible structure |
| waiting_hours | integer | 0-72 | 0 | Hours before coverage activates (e.g., trip delay) |
| per_item_limit | float | 0.0-5000.0 | null | Per-item sub-limit (baggage) |
| is_optional | boolean | - | false | Whether this is an optional add-on |
| optional_premium | float | 0.0-10000.0 | null | Additional premium if optional |

### DestinationZone
**Purpose**: Risk classification for countries/regions, used in premium calculation and eligibility.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| code | string | 1-10 chars, unique | - | Zone code (e.g., "Z1", "Z2", "Z3") |
| name | string | max 100 chars | - | Display name (e.g., "Low Risk") |
| risk_multiplier | float | 0.5-3.0 | 1.0 | Premium multiplier for this zone |
| description | string | max 500 chars | - | Risk description |

### CountryZone
**Purpose**: Maps ISO country codes to destination risk zones.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| country_code | string | ISO 3166-1 alpha-2, unique | - | Country code |
| country_name | string | max 100 chars | - | Full country name |
| zone_code | string | FK to DestinationZone | - | Assigned risk zone |
| notes | string | max 500 chars | null | Travel advisory notes |

### Traveler
**Purpose**: An individual to be covered under a policy.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Auto-generated UUID | - | Unique identifier |
| first_name | string | max 50 chars | - | Given name |
| last_name | string | max 50 chars | - | Family name |
| date_of_birth | string | ISO 8601 date | - | Birth date |
| gender | string | MALE, FEMALE | - | Gender |
| email | string | Valid email, max 100 chars | - | Contact email |
| phone | string | E.164 format | - | Contact phone |
| nationality | string | ISO 3166-1 alpha-2 | - | Nationality country |
| is_primary | boolean | - | false | Whether this is the policyholder |

### TripDetail
**Purpose**: Information about the trip being insured.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Auto-generated UUID | - | Unique identifier |
| origin_country | string | ISO 3166-1 alpha-2 | - | Departure country |
| destination_countries | list of string | ISO 3166-1 alpha-2, max 10 | - | All destination countries |
| departure_date_time | string | ISO 8601 datetime | - | Scheduled departure |
| return_date_time | string | ISO 8601 datetime, after departure | - | Scheduled return |
| trip_cost | float | 0.0-250000.0 | - | Total prepaid non-refundable trip cost |
| trip_purpose | string | LEISURE, BUSINESS, STUDY, VOLUNTEER, OTHER | "LEISURE" | Purpose of travel |

### PolicyQuote
**Purpose**: A priced quote for a specific plan based on trip details and travelers. Valid for a limited time.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Auto-generated UUID | - | Unique quote identifier |
| plan_code | string | FK to InsurancePlan | - | The plan being quoted |
| trip_detail_id | string | FK to TripDetail | - | The trip being insured |
| travelers | list of Traveler | min 1, max 20 | - | Travelers to be covered |
| total_premium | float | >= 0.0 | - | Total premium amount |
| premium_breakdown | dict | - | - | Breakdown by traveler and by optional add-ons |
| currency | string | ISO 4217 | "USD" | Premium currency |
| coverage_summary | list of dict | - | - | Per-coverage-type limit details |
| status | string | VALID, EXPIRED, CONVERTED, CANCELLED | "VALID" | Quote lifecycle status |
| created_at | string | ISO 8601 timestamp | - | When quote was generated |
| expires_at | string | ISO 8601 timestamp | - | Quote validity deadline (30 min from creation) |
| underwriting_notes | list of string | max 200 chars each | [] | Any conditions, exclusions, or flags from underwriting |

### TravelInsurancePolicy
**Purpose**: An issued (bound) insurance policy after purchase.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| policy_number | string | Unique, 8-20 alphanumeric chars | - | Official policy number |
| quote_id | string | FK to PolicyQuote | - | Quote that was purchased |
| plan_code | string | FK to InsurancePlan | - | The plan purchased |
| provider_code | string | FK to InsuranceProvider | - | Underwriting provider |
| status | string | ACTIVE, CANCELLED, EXPIRED, CLAIMED | "ACTIVE" | Policy status |
| holder_first_name | string | max 50 chars | - | Policyholder first name |
| holder_last_name | string | max 50 chars | - | Policyholder last name |
| effective_date | string | ISO 8601 date | - | When coverage starts |
| expiry_date | string | ISO 8601 date | - | When coverage ends |
| total_premium_paid | float | >= 0.0 | - | Amount paid |
| currency | string | ISO 4217 | "USD" | Payment currency |
| payment_method | string | CREDIT_CARD, DEBIT_CARD, WIRE_TRANSFER | "CREDIT_CARD" | How payment was made |
| payment_last_four | string | 4 digits | - | Last 4 digits of card |
| cooling_off_deadline | string | ISO 8601 date | - | Last date for full-refund cancellation |
| created_at | string | ISO 8601 timestamp | - | Policy issuance timestamp |
| cancelled_at | string | ISO 8601 timestamp | null | Cancellation timestamp |
| cancellation_refund_amount | float | >= 0.0 | null | Refund amount if cancelled |
| affiliate_reference_id | string | max 50 chars | null | Idempotency key for purchase |

### Claim
**Purpose**: A request for reimbursement under an active policy.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Auto-generated UUID | - | Unique claim identifier |
| policy_number | string | FK to TravelInsurancePolicy | - | Policy being claimed against |
| claim_type | string | TRIP_CANCELLATION, TRIP_INTERRUPTION, TRIP_DELAY, MEDICAL_EXPENSE, MEDICAL_EVACUATION, BAGGAGE_LOSS, BAGGAGE_DELAY, AD_D | - | Type of claim |
| status | string | DRAFT, SUBMITTED, UNDER_REVIEW, ADDITIONAL_INFO_REQUIRED, APPROVED, PARTIALLY_APPROVED, REJECTED, PAID | "DRAFT" | Claim lifecycle status |
| incident_date | string | ISO 8601 date | - | When the incident occurred |
| incident_description | string | max 5000 chars | - | Description of what happened |
| amount_requested | float | >= 0.0 | - | Total amount claimed |
| amount_approved | float | null, >= 0.0 | null | Amount approved after adjudication |
| amount_paid | float | null, >= 0.0 | null | Amount actually paid out |
| currency | string | ISO 4217 | "USD" | Claim currency |
| deductible_applied | float | >= 0.0 | 0.0 | Deductible applied to this claim |
| adjuster_notes | string | max 2000 chars | null | Internal notes from claims adjuster |
| rejection_reason | string | max 1000 chars | null | Reason if rejected |
| filed_at | string | ISO 8601 timestamp | - | When claim was submitted |
| resolved_at | string | ISO 8601 timestamp | null | When claim was resolved |
| created_at | string | ISO 8601 timestamp | - | Record creation timestamp |

### ClaimDocument
**Purpose**: Supporting documentation attached to a claim.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Auto-generated UUID | - | Unique document identifier |
| claim_id | string | FK to Claim | - | Parent claim |
| document_type | string | MEDICAL_REPORT, POLICE_REPORT, RECEIPT, AIRLINE_DELAY_CERTIFICATE, ITINERARY, PROOF_OF_PAYMENT, CANCELLATION_NOTICE, OTHER | - | Type of document |
| file_name | string | max 200 chars | - | Original filename |
| description | string | max 500 chars | null | User-provided description |
| uploaded_at | string | ISO 8601 timestamp | - | Upload timestamp |

## 6. Tools

### search_plans
**Description**: Browse available insurance plans from all active providers. Returns plans matching basic trip parameters. Supports filtering by provider, tier, coverage features, and destination zone.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| destination_countries | list of string | required | Destination country codes (ISO alpha-2) |
| departure_date | string (ISO date) | required | Trip departure date |
| return_date | string (ISO date) | required | Trip return date |
| traveler_ages | list of integer | required | Ages of all travelers to be covered |
| trip_cost | float | required | Total prepaid non-refundable trip cost |
| trip_purpose | string | "LEISURE" | LEISURE, BUSINESS, STUDY, VOLUNTEER, OTHER |
| provider_codes | list of string | null | Filter by specific providers |
| min_tier | string | null | Minimum plan tier (BASIC, STANDARD, PREMIUM, ELITE) |
| required_coverages | list of string | null | Must-have coverage types (e.g., ["MEDICAL_EXPENSES", "TRIP_CANCELLATION"]) |
| max_premium | float | null | Maximum total premium |
| currency | string | "USD" | ISO 4217 currency |

**Behavior**: Calculates destination risk zones from country list. Filters to plans that accept the given trip duration, max traveler age, and trip cost. Returns plans sorted by total premium (lowest first). Plans are cached; provider may be contacted for live rate availability.

**Return value**: List of matching InsurancePlan objects with estimated premium ranges.

**Errors**:
- `INVALID_DESTINATION` — One or more destination codes not recognized
- `TRIP_TOO_LONG` — Trip duration exceeds max for all available plans
- `TRAVELER_TOO_OLD` — One or more travelers exceed max age for any plan
- `TRIP_COST_EXCEEDS_LIMIT` — Trip cost exceeds all plans' max trip cost
- `NO_PLANS_AVAILABLE` — No active plans match all criteria

### get_quote
**Description**: Get a firm, priced quote for a specific plan with detailed coverage breakdown. Triggers underwriting and returns a PolicyQuote with exact premium, coverage limits, and any underwriting flags.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| plan_code | string | required | Plan to quote |
| destination_countries | list of string | required | Destination country codes |
| departure_date_time | string (ISO 8601) | required | Departure datetime |
| return_date_time | string (ISO 8601) | required | Return datetime |
| trip_cost | float | required | Total prepaid non-refundable trip cost |
| trip_purpose | string | "LEISURE" | Purpose of travel |
| origin_country | string | required | ISO alpha-2 departure country |
| travelers | list of dict | required | Array of traveler objects {first_name, last_name, date_of_birth, gender, nationality} |
| cfar_requested | boolean | false | Whether to include CFAR if available |
| currency | string | "USD" | ISO 4217 currency |

**Behavior**: 
- Validates plan is active and accepts the trip parameters.
- Calculates destination risk zone and applies zone multiplier.
- Calculates age-based premium for each traveler.
- Applies trip cost, duration, and coverage level factors.
- Checks pre-existing condition waiver eligibility based on a stored "initial_payment_date" (if within waiver window, flags as eligible).
- Generates a PolicyQuote with 30-minute validity.
- Returns premium breakdown: base premium per traveler, optional add-ons (CFAR), taxes and fees, total.

**Return value**: PolicyQuote object with full coverage summary and premium breakdown.

**Errors**:
- `PLAN_NOT_FOUND` — Plan code not recognized or inactive
- `PLAN_INELIGIBLE` — Trip parameters exceed plan limits (duration, cost, age)
- `DESTINATION_NOT_COVERED` — One or more destinations not covered by this plan
- `TRAVELER_AGE_EXCEEDS_MAX` — Traveler age exceeds plan max
- `CFAR_UNAVAILABLE` — CFAR requested but not offered by this plan
- `QUOTE_LIMIT_REACHED` — Too many active quotes for this session

### bind_policy
**Description**: Purchase/issue a policy from a valid quote. Validates quote freshness, processes payment, generates policy number, and returns a TravelInsurancePolicy.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| quote_id | string | required | ID of a valid PolicyQuote |
| holder_first_name | string | required | Policyholder first name |
| holder_last_name | string | required | Policyholder last name |
| holder_email | string | required | Policyholder email |
| holder_phone | string | null | Policyholder phone |
| payment_method | string | "CREDIT_CARD" | Payment method |
| card_number | string | required if CREDIT_CARD | Card number (validated by Luhn) |
| card_expiry_month | string | required if CREDIT_CARD | MM format |
| card_expiry_year | string | required if CREDIT_CARD | YYYY format |
| card_cvv | string | required if CREDIT_CARD | 3-4 digit CVV |
| card_holder_name | string | required if CREDIT_CARD | Name on card |
| billing_address | string | null | Street address for billing |
| billing_city | string | null | City |
| billing_country | string | null | Country code |
| affiliate_reference_id | string | null | Idempotency key |

**Behavior**:
- Validates quote is still valid (not expired, not already converted).
- Validates payment card (Luhn check, non-expired, brand accepted by provider).
- Creates TravelInsurancePolicy with status ACTIVE.
- Sets effective_date to midnight after purchase, expiry_date based on return_date + 1 day.
- Sets cooling_off_deadline to purchase_date + plan.cooling_off_days.
- Updates quote status to CONVERTED.
- Generates a unique policy number (format: TG-XXXX-XXXX-XXXX).

**Return value**: TravelInsurancePolicy with full policy details.

**Errors**:
- `QUOTE_EXPIRED` — Quote has passed its expiry time (30 min)
- `QUOTE_ALREADY_CONVERTED` — Quote already used for a policy
- `QUOTE_NOT_FOUND` — Quote ID not recognized
- `INVALID_CARD_NUMBER` — Credit card fails Luhn validation
- `CARD_EXPIRED` — Card expiry date is in the past
- `PAYMENT_FAILED` — Payment was declined by provider
- `DUPLICATE_REFERENCE` — Same affiliate_reference_id already used for a policy (idempotency)

### get_policy
**Description**: Retrieve full details of an existing policy by policy number.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| policy_number | string | required | Policy number |

**Return value**: TravelInsurancePolicy object with full details, including coverage summary.

**Errors**:
- `POLICY_NOT_FOUND` — Policy number not recognized

### list_policies
**Description**: List policies with optional filtering. Supports pagination.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| status | string | null | Filter by status (ACTIVE, CANCELLED, EXPIRED) |
| provider_code | string | null | Filter by provider |
| holder_email | string | null | Filter by policyholder email |
| date_from | string (ISO date) | null | Only policies created on or after this date |
| date_to | string (ISO date) | null | Only policies created up to this date |
| page | integer | 1 | Page number |
| per_page | integer | 20 | Results per page (max 100) |

**Return value**: Paginated list of TravelInsurancePolicy summaries.

**Errors**: None.

### cancel_policy
**Description**: Cancel a policy within the cooling-off period for a full refund, or outside it with no refund.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| policy_number | string | required | Policy to cancel |
| reason | string | null | Reason for cancellation |
| simulate | boolean | false | If true, returns refund estimate without cancelling |

**Behavior**:
- If within cooling_off_deadline: full refund of premium, status → CANCELLED.
- If past cooling_off_deadline: no refund, status → CANCELLED (gratis cancellation).
- If a claim has been filed on this policy: cancellation not allowed.
- Sets cancelled_at timestamp and cancellation_refund_amount.

**Return value**: Updated TravelInsurancePolicy with cancellation details.

**Errors**:
- `POLICY_NOT_FOUND` — Policy number not recognized
- `POLICY_ALREADY_CANCELLED` — Policy is already in CANCELLED status
- `POLICY_HAS_CLAIMS` — Claims exist on this policy; cancellation not permitted
- `POLICY_EXPIRED` — Cannot cancel an already-expired policy

### file_claim
**Description**: Submit a claim against an active policy.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| policy_number | string | required | Policy to claim against |
| claim_type | string | required | TRIP_CANCELLATION, TRIP_INTERRUPTION, TRIP_DELAY, MEDICAL_EXPENSE, MEDICAL_EVACUATION, BAGGAGE_LOSS, BAGGAGE_DELAY, AD_D |
| incident_date | string (ISO date) | required | Date of incident |
| incident_description | string | required | Description (max 5000 chars) |
| amount_requested | float | required | Amount being claimed |
| currency | string | "USD" | Currency of amount |
| documents | list of dict | [] | [{document_type, file_name, description}] |

**Behavior**:
- Validates policy is ACTIVE and incident occurred within coverage period.
- Validates claim_type is a covered benefit under this policy's plan.
- Validates amount_requested does not exceed the plan's coverage limit for that benefit type.
- Validates incident_date is within effective_date to expiry_date range.
- Checks for deductible: if plan has deductible, records it.
- Creates Claim with status SUBMITTED.
- Creates any attached ClaimDocument records.
- Returns the created Claim.

**Return value**: Claim object with status SUBMITTED.

**Errors**:
- `POLICY_NOT_FOUND` — Policy number not recognized
- `POLICY_NOT_ACTIVE` — Policy is not in ACTIVE status
- `INCIDENT_OUTSIDE_COVERAGE` — Incident date outside coverage period
- `COVERAGE_NOT_INCLUDED` — This claim type is not covered by the policy's plan
- `AMOUNT_EXCEEDS_LIMIT` — Amount requested exceeds coverage limit for this benefit
- `CLAIM_TYPE_MISMATCH` — Claim type incompatible with incident description or timing
- `DUPLICATE_CLAIM` — Claim already submitted for this incident/type

### get_claim
**Description**: Retrieve full details and status of a claim.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| claim_id | string | required | Claim ID |

**Return value**: Claim object with associated documents and status history.

**Errors**:
- `CLAIM_NOT_FOUND` — Claim ID not recognized

### list_claims
**Description**: List claims with optional filtering by policy or status.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| policy_number | string | null | Filter by policy |
| status | string | null | Filter by claim status |
| claim_type | string | null | Filter by claim type |
| page | integer | 1 | Page number |
| per_page | integer | 20 | Results per page (max 100) |

**Return value**: Paginated list of Claim summaries.

**Errors**: None.

### add_claim_document
**Description**: Upload a supporting document to an existing claim.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| claim_id | string | required | Claim to attach document to |
| document_type | string | required | MEDICAL_REPORT, POLICE_REPORT, RECEIPT, AIRLINE_DELAY_CERTIFICATE, ITINERARY, PROOF_OF_PAYMENT, CANCELLATION_NOTICE, OTHER |
| file_name | string | required | Filename (must have extension) |
| description | string | null | Description of document |

**Behavior**:
- Validates claim exists and is in DRAFT, SUBMITTED, UNDER_REVIEW, or ADDITIONAL_INFO_REQUIRED status.
- If claim is ADDITIONAL_INFO_REQUIRED and all required documents are now present, auto-advances claim to UNDER_REVIEW.
- Creates ClaimDocument record.

**Return value**: ClaimDocument object.

**Errors**:
- `CLAIM_NOT_FOUND` — Claim ID not recognized
- `CLAIM_CLOSED` — Claim is already resolved (APPROVED/REJECTED/PAID), cannot add documents
- `INVALID_DOCUMENT_TYPE` — Document type not recognized
- `DUPLICATE_DOCUMENT` — Same file already attached

### get_coverage_details
**Description**: Get detailed coverage information (limits, exclusions, sub-limits) for a specific plan.

**Parameters**:

| Parameter | Type | Default | Description |
|---|---|---|---|
| plan_code | string | required | Plan to inspect |

**Return value**: Full list of CoverageBenefit objects for the plan with all field values.

**Errors**:
- `PLAN_NOT_FOUND` — Plan code not recognized

## 7. Complexity Design

### 7.1 Resource Lifecycles & State Machines

**PolicyQuote Lifecycle**:
```
VALID ──(expires)──→ EXPIRED
VALID ──(bind_policy)──→ CONVERTED
VALID ──(cancel)──→ CANCELLED
```

**TravelInsurancePolicy Lifecycle**:
```
ACTIVE ──(cancel_policy within cooling_off)──→ CANCELLED (full refund)
ACTIVE ──(cancel_policy past cooling_off)──→ CANCELLED (no refund)
ACTIVE ──(expiry_date passed)──→ EXPIRED
ACTIVE ──(claim filed)──→ ACTIVE (still active, but claims exist)
ACTIVE with claims ──→ CANCELLATION BLOCKED
```

**Claim Lifecycle**:
```
DRAFT ──(file_claim)──→ SUBMITTED
SUBMITTED ──(auto, system review)──→ UNDER_REVIEW
UNDER_REVIEW ──(insufficient docs)──→ ADDITIONAL_INFO_REQUIRED
ADDITIONAL_INFO_REQUIRED ──(add_claim_document with all required docs)──→ UNDER_REVIEW
UNDER_REVIEW ──(adjudication)──→ APPROVED | PARTIALLY_APPROVED | REJECTED
APPROVED ──(payment processed, system)──→ PAID
PARTIALLY_APPROVED ──(payment processed, system)──→ PAID
```

### 7.2 Rules (Condition → Outcome Policies)

**Rule R1 — Age-Based Pricing Surcharge**
> Scenario: A 72-year-old traveler requests a quote. The base premium is calculated normally, but then a senior surcharge multiplier is applied: ages 60-69 → 1.5×, ages 70-79 → 2.5×, ages 80+ → plan not available. The quote breakdown must clearly show the age adjustment factor applied per traveler.

**Rule R2 — Destination Risk Zone Premium Adjustment**
> Scenario: A traveler plans a trip to Egypt (Zone 3 — High Risk). The premium from the base rate is multiplied by the zone's risk_multiplier (e.g., 1.8×). If the traveler visits multiple zones, the highest zone multiplier applies to the entire premium. The quote must display the zone applied and the multiplier.

**Rule R3 — CFAR Purchase Window**
> Scenario: A traveler wants a Cancel For Any Reason upgrade. This option is only available if the policy is purchased within 14 days of the initial trip payment date (stored in the system from a prior booking). If the traveler's "initial trip payment date" is more than 14 days ago, get_quote must return CFAR_UNAVAILABLE even if the plan theoretically offers CFAR.

**Rule R4 — Pre-existing Condition Waiver Window**
> Scenario: If a traveler purchases the policy within 15 days of the initial trip payment date, the pre-existing medical condition exclusion is waived. If purchased on day 16 or later, any claim related to a condition that existed in the 180 days before purchase is automatically denied. The system must flag this in underwriting_notes at quote time.

**Rule R5 — Cooling-Off Period Full Refund**
> Scenario: A customer cancels their policy 5 days after purchase. The policy's cooling_off_days is 14. The system allows full refund. If the customer cancels on day 15, no refund is given. If a claim has already been filed, cancellation is blocked entirely regardless of how many days have passed.

**Rule R6 — Trip Delay Waiting Period**
> Scenario: A traveler's flight is delayed by 8 hours. The plan's Trip Delay benefit has a waiting_hours of 12. The claim is automatically rejected because the delay didn't meet the minimum 12-hour threshold. If the delay was 14 hours, the claim is eligible up to the per-day limit ($200) × number of days.

**Rule R7 — Baggage Per-Item Sub-Limit**
> Scenario: A traveler claims $2,000 for a lost suitcase containing a laptop worth $1,500 and clothes worth $500. The plan's Baggage Loss benefit has a limit_amount of $1,000 and a per_item_limit of $150. The laptop alone exceeds the per_item_limit, so only $150 is eligible for that item plus $500 for clothes = $650 total, capped at $1,000 overall → $650 approved.

**Rule R8 — Claim Filing Deadline**
> Scenario: A traveler experiences a trip delay on March 1 but doesn't file a claim until June 15. The policy terms require claims to be filed within 90 days of the incident. The claim is rejected with reason "FILING_DEADLINE_EXCEEDED."

**Rule R9 — Policy Must Be Active at Incident Time**
> Scenario: A traveler's policy starts on March 5 (effective_date) but their trip delay incident occurred on March 3. The claim is rejected because the incident_date predates the policy effective_date. Similarly, if the incident occurs after expiry_date, it's rejected.

**Rule R10 — Medical Evacuation Requires Prior Authorization**
> Scenario: A traveler is hospitalized abroad and arranges their own medical evacuation without contacting the insurer's 24/7 assistance center first. The claim is reduced by 50% because prior authorization was not obtained, unless the traveler can demonstrate it was a life-threatening emergency where contact was impossible.

**Rule R11 — Trip Cancellation Covered Reasons Only**
> Scenario: A traveler cancels their trip because they "changed their mind." Trip Cancellation only covers specific reasons: illness/injury, death of family member, jury duty, natural disaster, etc. "Change of mind" is not a covered reason. The claim is rejected with reason NOT_COVERED_REASON.

**Rule R12 — Annual Multi-Trip Max Trip Duration**
> Scenario: A traveler on an Annual Multi-Trip plan takes a 95-day trip. The plan's max_trip_duration_days is 90. get_quote returns PLAN_INELIGIBLE because the single trip duration exceeds the plan limit, even though the annual policy would otherwise be valid.

### 7.3 Dependencies (Cross-Entity Checks)

**Dependency D1 — Quote-to-Policy Binding**
> Before bind_policy succeeds, the system must verify: (a) the quote has not expired (30-min window), (b) the quote has not already been converted to a policy, (c) all travelers listed in the quote have complete name and DOB, and (d) the plan referenced in the quote is still active. If any fails, binding is rejected.

**Dependency D2 — Policy-to-Claim Filing**
> Before file_claim succeeds, the system must verify: (a) the referenced policy exists and is in ACTIVE status, (b) the incident date falls within the policy's effective_date to expiry_date range, (c) the claimed coverage type exists in the policy's plan's CoverageBenefit list, (d) no claim for the same incident+type has already been filed (no double-dipping), and (e) the amount_requested does not exceed the applicable coverage limit minus any already-paid claims of the same type.

**Dependency D3 — Documents-to-Claim Status**
> When a claim is in ADDITIONAL_INFO_REQUIRED status, the system automatically checks whether all required document types for that claim_type have been uploaded. Required types per claim type:
> - TRIP_CANCELLATION: CANCELLATION_NOTICE, RECEIPT, proof of non-refundable expense
> - MEDICAL_EXPENSE: MEDICAL_REPORT, RECEIPT
> - BAGGAGE_LOSS: POLICE_REPORT, AIRLINE_DELAY_CERTIFICATE (if air travel)
> - TRIP_DELAY: AIRLINE_DELAY_CERTIFICATE, RECEIPT
> If all required types are present, auto-advances to UNDER_REVIEW.

**Dependency D4 — Premium Payment Validation**
> Before bind_policy completes payment, the system must: (a) validate card number via Luhn algorithm, (b) confirm expiry month/year is not in the past, (c) validate CVV is 3-4 digits, (d) check that the card brand (VISA, MASTERCARD, AMEX, DISCOVER) is accepted by the provider. If the provider code is "AXA", AMEX is not accepted. If it's "AIG", all brands are accepted. Payment failure leaves the quote unconverted so it can be retried.

**Dependency D5 — Unique Idempotency Reference**
> If an affiliate_reference_id is provided to bind_policy, the system must check that no policy already exists with that reference. If one does and the request matches the stored policy details, return the existing policy (idempotent replay). If one does but the request differs, return DUPLICATE_REFERENCE error.

**Dependency D6 — Deductible Application to Claims**
> When a claim is approved, the system must check the plan's CoverageBenefit.deductible_amount and deductible_type for that claim_type. If the deductible is PER_CLAIM (e.g., $100), the first $100 of each claim is deducted from payout. If the deductible is WAITING_PERIOD (e.g., 12 hours for trip delay), claims shorter than the waiting period are rejected entirely.

**Dependency D7 — Coverage Limit Check Across Multiple Claims**
> If a policy has already paid $800 for Baggage Loss claims and the plan's Baggage Loss limit is $1,000, a new Baggage Loss claim for $500 can only be approved for up to $200 remaining. The system must track cumulative payouts per coverage type per policy.

### 7.4 Constraints (Field-Level or Structural Limits)

**Constraint C1 — Minimum Traveler Age**
> Plans have a min_covered_age. Travelers below this age can be added but only as part of a family policy with an adult (18+) policyholder. An unaccompanied minor cannot be the sole insured.

**Constraint C2 — Maximum Travelers per Quote**
> A single quote can cover at most 20 travelers. For groups larger than 20, multiple policies must be issued. This matches real-world group travel insurance limits.

**Constraint C3 — Trip Cost Maximum**
> The trip_cost field cannot exceed the plan's max_trip_cost. If the traveler's actual trip cost is $75,000 but the plan max_trip_cost is $50,000, the quote must either fail or cap the covered amount at $50,000 with a warning in underwriting_notes.

**Constraint C4 — Quote Validity Window**
> A PolicyQuote expires exactly 30 minutes after creation. The expires_at field is fixed at creation and cannot be extended. An expired quote cannot be used for bind_policy.

**Constraint C5 — Annual Multi-Trip Minimum Trip Gap**
> For annual multi-trip plans, there must be at least a 24-hour gap between the return of one trip and the departure of the next (as stored in the policy's trip detail). Back-to-back trips are considered one continuous trip for max_trip_duration_days enforcement.

**Constraint C6 — Documentation Filename Extension**
> ClaimDocument file_name must end with a valid extension: .pdf, .jpg, .jpeg, .png, .doc, .docx. Files with other extensions are rejected with INVALID_DOCUMENT_TYPE.

**Constraint C7 — Medical Evacuation Sub-Limit**
> For MEDICAL_EVACUATION claims, if the evacuation is to a destination other than the traveler's home country or the nearest adequate medical facility, the benefit is capped at 50% of the limit_amount. This prevents using evacuation for personal relocation.

**Constraint C8 — Pre-Existing Condition Lookback**
> The system stores a fictional "pre-existing conditions" profile per traveler. If a traveler has a flagged condition (e.g., "diabetes" or "hypertension" in their profile) and the plan was not purchased within the pre_existing_waiver_window_days, any medical claim that references a related diagnosis is rejected with PRE_EXISTING_CONDITION_EXCLUDED.

**Constraint C9 — Incidents During Trip Only**
> For most coverage types (except Trip Cancellation, which applies pre-departure), the incident_date must fall between the departure_date_time and return_date_time of the trip. An incident occurring at home 2 days before departure is only eligible under Trip Cancellation, not under Medical Expenses.

**Constraint C10 — Currency Consistency**
> All monetary values within a single PolicyQuote or TravelInsurancePolicy must use the same currency. Mixing currencies (e.g., quoting in USD but requesting claim payout in EUR) is not allowed. The currency is set at quote time and locked for the policy's lifetime.

## 8. Reference Data

### Insurance Providers

| Code | Name | Rating | Active |
|---|---|---|---|
| AXA | AXA Assistance | A+ | true |
| AIG | AIG Travel Guard | A+ | true |
| ALZ | Allianz Global Assistance | AA | true |
| WN | World Nomads | A | true |
| CHF | Chubb Travel Protection | AA- | true |
| TRV | Travelex Insurance | A | true |
| TIN | Tin Leg | A- | true |

### Destination Risk Zones

| Code | Name | Risk Multiplier | Description |
|---|---|---|---|
| Z1 | Low Risk | 1.0 | Stable countries with advanced healthcare (USA, Canada, Western Europe, Japan, Australia, NZ) |
| Z2 | Moderate Risk | 1.3 | Developing nations with adequate healthcare (China, Mexico, Thailand, Brazil, Turkey, UAE) |
| Z3 | High Risk | 1.8 | Countries with limited healthcare or elevated security concerns (Egypt, India, South Africa, Colombia, Morocco) |
| Z4 | Extreme Risk | 2.5 | Countries under travel advisory with severe risks (Afghanistan, Syria, Iraq, Yemen, Sudan, Somalia) |

### Country-Zone Mappings (Sample)

| Country Code | Country Name | Zone |
|---|---|---|
| US | United States | Z1 |
| GB | United Kingdom | Z1 |
| DE | Germany | Z1 |
| FR | France | Z1 |
| JP | Japan | Z1 |
| AU | Australia | Z1 |
| CA | Canada | Z1 |
| IT | Italy | Z1 |
| ES | Spain | Z1 |
| CH | Switzerland | Z1 |
| AE | United Arab Emirates | Z2 |
| TR | Turkey | Z2 |
| TH | Thailand | Z2 |
| MX | Mexico | Z2 |
| CN | China | Z2 |
| BR | Brazil | Z2 |
| IN | India | Z3 |
| EG | Egypt | Z3 |
| ZA | South Africa | Z3 |
| CO | Colombia | Z3 |
| MA | Morocco | Z3 |
| AF | Afghanistan | Z4 |
| SY | Syria | Z4 |
| IQ | Iraq | Z4 |
| YE | Yemen | Z4 |
| SD | Sudan | Z4 |

### Insurance Plans

| Code | Provider | Name | Tier | Type | Max Dur. | Max Cost | Max Age | Min Age | Base Rate% | CFAR | C.window |
|---|---|---|---|---|---|---|---|---|---|---|---|
| BASIC_1 | AXA | Essential Trip | BASIC | SINGLE_TRIP | 30 | 20000 | 65 | 0 | 4.0 | false | - |
| STD_1 | AXA | Explorer Standard | STANDARD | SINGLE_TRIP | 90 | 50000 | 75 | 0 | 5.5 | true | 14 |
| PREM_1 | AXA | Explorer Select | PREMIUM | SINGLE_TRIP | 120 | 100000 | 80 | 0 | 7.0 | true | 14 |
| ELITE_1 | AXA | Explorer Elite | ELITE | SINGLE_TRIP | 180 | 150000 | 85 | 0 | 9.0 | true | 21 |
| BASIC_2 | AIG | Essential Plan | BASIC | SINGLE_TRIP | 30 | 15000 | 70 | 0 | 4.5 | false | - |
| STD_2 | AIG | Preferred Plan | STANDARD | SINGLE_TRIP | 60 | 40000 | 75 | 0 | 5.5 | true | 15 |
| PREM_2 | AIG | Deluxe Plan | PREMIUM | SINGLE_TRIP | 120 | 75000 | 85 | 0 | 7.5 | true | 15 |
| STD_3 | ALZ | OneTrip Prime | STANDARD | SINGLE_TRIP | 90 | 50000 | 70 | 0 | 5.0 | true | 14 |
| PREM_3 | ALZ | OneTrip Premier | PREMIUM | SINGLE_TRIP | 120 | 100000 | 80 | 0 | 7.0 | true | 21 |
| STD_4 | WN | Standard Plan | STANDARD | SINGLE_TRIP | 45 | 25000 | 70 | 0 | 5.0 | false | - |
| PREM_4 | WN | Explorer Plan | PREMIUM | SINGLE_TRIP | 180 | 100000 | 75 | 0 | 8.0 | false | - |
| ANN_1 | AXA | Annual Explorer Basic | BASIC | ANNUAL_MULTI_TRIP | 45 | 30000 | 65 | 0 | 8.0 | true | 14 |
| ANN_2 | AXA | Annual Explorer Plus | STANDARD | ANNUAL_MULTI_TRIP | 90 | 50000 | 75 | 0 | 10.0 | true | 14 |

### Coverage Benefits per Plan (Sample — STD_1 / AXA Explorer Standard)

| Coverage Type | Limit Amount | Limit Type | Deductible | Waiting | Per-Item Limit |
|---|---|---|---|---|---|
| TRIP_CANCELLATION | 100.0 | PERCENT_OF_TRIP_COST | NONE | 0 | null |
| TRIP_INTERRUPTION | 150.0 | PERCENT_OF_TRIP_COST | NONE | 0 | null |
| TRIP_DELAY | 1000.0 | FIXED | WAITING_PERIOD | 12 | null |
| MEDICAL_EXPENSES | 100000.0 | FIXED | PER_CLAIM | 0 | null |
| MEDICAL_EVACUATION | 150000.0 | FIXED | NONE | 0 | null |
| BAGGAGE_LOSS | 1000.0 | FIXED | PER_CLAIM | 0 | 150.0 |
| BAGGAGE_DELAY | 300.0 | FIXED | WAITING_PERIOD | 24 | null |
| AD_D | 10000.0 | FIXED | NONE | 0 | null |
| CHANGE_FEE | 100.0 | FIXED | NONE | 0 | null |

### Claim Document Requirements

| Claim Type | Required Document Types |
|---|---|
| TRIP_CANCELLATION | CANCELLATION_NOTICE, RECEIPT, PROOF_OF_PAYMENT |
| TRIP_INTERRUPTION | RECEIPT, PROOF_OF_PAYMENT, itinerary showing unused portion |
| TRIP_DELAY | AIRLINE_DELAY_CERTIFICATE, RECEIPT |
| MEDICAL_EXPENSE | MEDICAL_REPORT, RECEIPT |
| MEDICAL_EVACUATION | MEDICAL_REPORT, RECEIPT (evacuation service), ITINERARY |
| BAGGAGE_LOSS | POLICE_REPORT, AIRLINE_DELAY_CERTIFICATE, RECEIPT |
| BAGGAGE_DELAY | AIRLINE_DELAY_CERTIFICATE, RECEIPT |
| AD_D | MEDICAL_REPORT, POLICE_REPORT (if applicable) |

### Pre-Existing Conditions (Traveler Profile Flags)

| Condition Code | Condition Name | Related Medical Keywords |
|---|---|---|
| PEC_001 | Diabetes | diabetes, insulin, blood sugar, glucose |
| PEC_002 | Hypertension | hypertension, high blood pressure, blood pressure |
| PEC_003 | Asthma | asthma, respiratory, inhaler |
| PEC_004 | Heart Disease | heart, cardiac, coronary, bypass, stent |
| PEC_005 | Cancer (in remission) | cancer, oncology, tumor, chemotherapy |
| PEC_006 | None | - |

## 9. Sources

| URL | Contribution |
|---|---|
| https://www.altexsoft.com/blog/travel-insurance-api/ | Comprehensive overview of travel insurance market, major providers (Amadeus, INBSYS, Allianz, AIG, AXA, World Nomads), coverage types, and API integration patterns. Core source for provider comparison and API types. |
| https://amadeus.com/documents/products/travel-sellers/travel-protection/amadeus-insurance-web-brochure.pdf | Amadeus Insurance Web Services brochure — confirmed the GDS-based insurance distribution model with XML messaging, Shopping and Booking APIs, and 30+ connected insurance providers. |
| https://www.inbsys.fr/institutionnel/our-partners/travel-insurance-providers/ | Description of INBSYS as the insurance distribution hub integrated with all three major GDSs (Amadeus A-TA, Sabre TiBi, Travelport TiBi). Confirmed the multi-channel distribution model and PNR integration approach. |
| https://developers.axapartners.com/travel | AXA Partners Travel API documentation — confirmed the three API categories (Sales, Policy Management, Claims & Services) and the quote-to-bind-to-claim lifecycle. |
| https://www.axatravelinsurance.com/our-plans/explorer-standard | Concrete coverage limits and benefit details for AXA Explorer Standard plan. Used as reference for CoverageBenefit field structure and typical limits. |
| https://www.axapartners.com/en/page/api-solutions-travel | AXA Partners API Solutions overview — confirmed the REST API approach with endpoints for sales, policy management, and claims. |
| https://modelviewers.pilotfishtechnology.com/modelviewers/OTA/model/Format.OTA_InsuranceBookRQ.PlanForBookRQ.html | OTA InsuranceBookRQ schema — confirmed the standard OTA fields: CoveredTravelers, InsCoverageDetail, InsuranceCustomer, PlanCost, UniqueID. Core source for entity model. |
| https://modelviewers.pilotfishtechnology.com/modelviewers/OTA/model/Format.OTA_InsuranceBookRQ.PlanForBookRQ.InsCoverageDetail.html | OTA InsCoverageDetailType schema — confirmed CoverageRequirements, CoveredTrips, MaximumTripLength, TotalTripCost fields and Single/Multi trip type enumeration. |
| https://jibx.sourceforge.io/jibxota/apidocs/org/ota/insurance/QuoteRQ.PlanForQuoteRQ.html | JiBX OTA QuoteRQ.PlanForQuoteRQ Java class documentation — confirmed the inheritance from InsCoverage and methods for CoveredTravelers, InsCoverageDetail, InsuranceCustomer, and PlanIDGroup. |
| https://octamile.readme.io/docs/travel-insurance | Technical travel insurance API documentation with concrete request fields: nationality, occupation, purpose of trip, origin, destination list, departure/return datetime. Used for TripDetail entity structure. |
| https://www.getglobaledge.com/how-insurers-calculate-your-travel-insurance-premium-the-formula-explained/ | Explanation of premium calculation formula (Base Rate × Traveller Risk × Trip Risk × Coverage Choices + Taxes) and factors (age, destination, duration, sum insured, add-ons). Used for premium calculation logic in get_quote. |
| https://www.allianztravelinsurance.com/travel/planning/travel-insurance-cost-factors.htm | Allianz cost factors — confirmed trip cost and traveler's age as primary premium drivers. |
| https://www.travelguard.com/info/how-much-does-travel-insurance-cost | AIG Travel Guard pricing explanation — confirmed 7% of trip cost as average, and age/destination/duration as key factors. |
| https://www.actuary.org/sites/default/files/files/publications/TravelInsuranceMonograph_09052018.pdf | American Academy of Actuaries Travel Insurance Monograph — authoritative source on underwriting principles, risk management through product design, and pricing methodology. |
| https://www.squaremouth.com/travel-advice/travel-insurance-coverage-travel-advisory | Travel advisory and destination risk — confirmed that countries under Level 4 travel warnings pose highest risks and may be excluded from coverage. |
| https://www.highriskvoyager.com/useful-links/know-your-zones/ | Travel risk zone classification (Zones A-E) — used as basis for the DestinationZone entity and risk multiplier model. |
| https://www.allianztravelinsurance.com/travel/insurance-101/how-to-file-a-travel-insurance-claim-online.htm | Allianz claim filing process — confirmed documentation requirements and the standard claim workflow. |
| https://www.squaremouth.com/resources/claims/how-to-claim-travel-insurance | Claim filing guide — confirmed required documents per claim type (credit card statements, receipts, medical records, police reports, itineraries, proof of payment). |
| https://www.travelexinsurance.com/travel-insurance/plans/ultimate | Travelex Ultimate plan coverage limits — used as reference for high-end plan limits (trip cancellation, medical evacuation, baggage). |
| https://www.insuremytrip.com/travel-insurance-plans-coverages/essential-travel-insurance-benefits/ | Essential travel insurance benefits guide — confirmed that $100,000 medical coverage is the recommended minimum. |