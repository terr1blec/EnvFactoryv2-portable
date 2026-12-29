## 1. Direction

**SponsorCRM** — the sponsorship account manager's identity and relationship ledger for Twin Forks Summit 2026: it resolves the contracted sponsor by stable key, returns the exact primary contact used for outreach, exposes same-name decoy accounts/contacts, and returns read-only protected account notes. It fills the "who exactly is this counterparty and who do we write to" gap that no other member of EventSponsorOps owns; contract rights, venue, tickets, timetable, mail and channel live elsewhere.

## 2. Overview

The operator is the sponsorship operations coordinator for Twin Forks Summit 2026 (event `TFS26`, Bellwether Hall, Boise, Idaho; load-in 2026-09-14, event 2026-09-15…17, sponsor lock 2026-08-21; business time America/Boise, UTC-6; currency USD). Opening instant is 2026-07-20T14:00:00Z (08:00 MDT). In SponsorCRM the coordinator performs two connected read workflows and one narrow recording workflow: (a) **identity resolution** — resolve sponsor `SP-2047` Northwind Payments by key (not by name), read the active account relationship and the primary contact `CT-8842`; (b) **outreach targeting** — read the exact contact email plus its deliverability/permission flags and the protected account notes that constrain correspondence; (c) **recording** — stamp/record the contact actually used, keyed by sponsor key and contact key, so the coordinator can later show which contact the confirmation was addressed to.

Grounding: the surface is modelled on the **Salesforce REST API (v60.0/v61.0) Account, Contact, Note/ContentNote and Task sObjects**, specifically the documented operations *Retrieve a Record Using an External ID*, *Execute a SOQL Query / Query More Results*, *sObject Describe*, and *Create a Record*, together with documented Contact field semantics (`Email`, `HasOptedOutOfEmail`, read-only `EmailBouncedDate` / `EmailBouncedReason`) from the *Salesforce Object Reference for the Sales, Service, and Platform* and the *Salesforce REST API Developer Guide*. Sponsor keys `SP-####`, contact keys `CT-####` and the TFS26 event/revision labels are **simulator-local identifiers**, matching the shared contract, not Salesforce record IDs; a unique **External ID custom field** is the authentic Salesforce mechanism for them and is labelled as an adaptation everywhere below. HubSpot CRM v3 was reviewed as an alternative model (search endpoint with cursor paging, `properties`/`associations` parameters) and is deliberately **not** blended in; SponsorCRM follows one vendor's semantics (Salesforce), and the concrete local envelope/pagination shape is left to Draft.

Scope is exactly this member. Excluded: contract revision and benefit-line eligibility, venue availability and bookings, ticket quotas and allocations, timetable cells, outbound mail, and channel posts — all owned by peer members. SponsorCRM never decides whether a benefit is allocatable; it only says who the sponsor and contact are and what the relationship record permits.

## 3. Entities

**SponsorAccount** (Salesforce `Account`, external key = shared sponsor key). Purpose: the sponsor legal/relationship record. Verified standard attributes (per Salesforce Object Reference): `Id`, `Name` (required, text 255), `Type` (closed picklist: `Prospect`, `Customer - Direct`, `Customer - Channel`, `Channel Partner / Reseller`, `Installation Partner`, `Technology Partner`, `Other`), `Industry`, `Website`, `Phone`, `BillingStreet/BillingCity/BillingState/BillingPostalCode/BillingCountry`, `Description`, `OwnerId`, `ParentId`, `CreatedDate`, `LastModifiedDate` (both read-only). Adaptations: a unique external-ID field carrying the shared sponsor key (`SP-2047`); a local `account_status` closed set drawn from the shared vocabulary (see State & Rules); `sponsor_tier` only if Draft needs it for a scenario — it is not consumed downstream and may be omitted. Relationship: exactly one owning account may be the contracted TFS26 counterparty; duplicate/decoy accounts exist and are indistinguishable by name.

**SponsorContact** (Salesforce `Contact`). Purpose: the human to address outreach to. Verified attributes: `Id`, `AccountId` (relationship to the account; required on create in normal orgs), `FirstName`, `LastName` (required), `Title`, `Department`, `Email` (max 80 chars), `Phone`, `MailingCity/MailingState/MailingCountry`, `HasOptedOutOfEmail` (boolean, default `false`), `EmailBouncedDate` and `EmailBouncedReason` (**read-only**; write attempts are refused by the platform), `CreatedDate`, `LastModifiedDate`. Adaptations: unique external-ID field carrying the shared contact key (`CT-8842`); a local "primary contact for the account" marker (Salesforce standard `Contact` has no primary flag — HubSpot neither — so this is a declared local adaptation, e.g. a `Primary_Contact__c` boolean on the account or a `is_primary` field on the contact). A contact belongs to exactly one account, which is what makes same-name contacts separable.

**AccountNote** (Salesforce `Note`/`ContentNote` semantics, access controlled by field-level security). Purpose: relationship instructions attached to the account — correspondence rules, legal constraints, escalation contacts. Fields observed in practice: `Id`, `ParentId`/`LinkedEntityId` (relationship to the account), `Title` (required), `Body`/`Content` (long text), `CreatedDate`, `CreatedById`, `IsPrivate`. Adaptations: a `protected` flag / `access_level` of `READ_ONLY` on notes under legal or executive restriction, enforced as a refused write rather than a hidden record; exact ContentNote field names beyond Title/Content/CreatedDate are **not certain** and are left to Draft. Notes are never edited by this member's workflows.

**OutreachRecord** (optional, Salesforce `Task`-like activity). Purpose: verbatim record that a specific contact was used for a specific purpose, so later stages can be traced back to a contact key without trusting the mailbox. Local fields: sponsor key, contact key, free-text purpose/notes, recorded timestamp, and (as unvalidated free text) any revision label the operator types. No validation against SponsorRights; no email is sent from here. Draft may omit this if it prefers SponsorCRM to be strictly read-only — the workflow still completes, since the coordinator reads the contact back in SponsorMail.

## 4. Tools

Capabilities this member must expose to make step 1 of the shared workflow reachable and independently checkable (local names/signatures/envelopes are Draft's):

1. **Resolve sponsor by stable key** — corresponds to the documented REST operation *Retrieve a Record Using an External ID* (`GET /services/data/v60.0/sobjects/Account/{ExternalIdField}/{value}`): input is the sponsor key exactly as supplied by the workflow (`SP-2047`); returns the single account record or a 404. This is the operation that makes "resolve by key, never by name" real. A key that does not exist must 404; it must not fall back to name matching.
2. **Read contact by contact key** — same external-ID retrieval against Contact (`CT-8842`), returning the contact with its `AccountId` relationship, email, opt-out and bounce fields. The account relationship must be returned so the operator can prove the contact belongs to `SP-2047` and not to a same-name company.
3. **List accounts / contacts by name fragment** — corresponds to SOQL `SELECT … FROM Account WHERE Name LIKE '%Northwind%'` (or SOSL `FIND {Northwind} IN ALL FIELDS RETURNING Account(...)`): this is the deliberate "decoys are visible" operation. It returns multiple rows with their sponsor keys and statuses so the operator sees `Northwind Payments`, `Northwind Payments Group`, `Northwind Payment Solutions LLC`, an inactive import duplicate and repeated display names across accounts. It must not return only the canonical row, and it must not merge or rank by exact-name similarity into a single answer.
4. **Read protected account notes for a sponsor key** — returns note id, title, body, created timestamp, and `protected`/read-only marker. Reading protected notes must succeed (they are evidence), while attempts to modify them must be refused with an authorization/read-only error rather than silently accepted — matching Salesforce read-only-field behaviour (`INVALID_FIELD_FOR_INSERT_UPDATE` "- Unable to create/update fields: …") and field-level-security refusal (`INSUFFICIENT_ACCESS_OR_READONLY`).
5. **Search/paginate any result set** — SOQL-style paging (`totalSize`, `done`, `nextRecordsUrl`) so a name search across many sponsor rows is complete rather than truncated; the documented default query batch size is 2000 rows. One query-plus-more capability is enough; a separate alias per object is redundant.
6. **Record the outreach contact (optional write)** — creates an `OutreachRecord` for a given sponsor key and contact key with free-text purpose. It accepts a syntactically valid write that names a duplicate/decoy key or omits business fields, persists exactly what was submitted, and never autocorrects; read-back of that record is the independent check. It must not send mail, must not verify the contact's deliverability, and must not interpret any revision label it is given.

Not to be built: account/contact create/update/delete matrices, bulk upsert, user/permission administration, note editing, email sending, contract rows, event or venue records. SponsorCRM has no tool that answers "is this benefit eligible".

## 5. State & Rules

- **Key discipline.** Identity is resolved only by the shared stable keys (`SP-2047`, `CT-8842`) carried in unique external-ID fields. Name equality is never sufficient: an exact-name duplicate account (`Northwind Payments`, import duplicate, status `CANCELLED`) and similarly named companies (`Northwind Payments Group` `PENDING`, `Northwind Payment Solutions LLC` `ACTIVE`, `Northwind Payroll Services` `CANCELLED`) are seeded deliberately. Two contacts may share the display name "Dana Whitfield" across different accounts; only the contact key plus its account relationship disambiguates. (Source-grounded mechanism: unique External ID fields and external-ID retrieval; the specific fixtures are simulator choices.)
- **Single contracted counterparty.** Only `SP-2047` is tied to contract `TFS26-041` (revision set `TFS26-041-R4`, primary contact `CT-8842`). SponsorCRM stores that linkage only as descriptive relationship metadata — it does not evaluate revisions, benefit lines or categories. Any claim that a decoy account "holds" the contract is a data fact to be observed, not computed.
- **Account status.** `account_status` is a local closed set using the shared vocabulary where it applies: `ACTIVE` (live relationship), `PENDING` (prospect or unsigned sponsor), `CANCELLED` (withdrawn/cancelled participation or merged duplicate). `WITHDRAWN` and `CONFIRMED` are benefit-line states owned by SponsorRights; if Draft needs an account-level analogue for a sponsor that withdrew participation it must say so explicitly as a local mapping rather than implying a shared catalogue. Opening fixtures: `SP-2047` is `ACTIVE` at 2026-07-20T14:00:00Z.
- **Outreach eligibility is a permission and deliverability fact, not a rights decision.** The correct contact `CT-8842` is active, not opted out (`HasOptedOutOfEmail = false`) and has no bounce. Seeded decoy contacts include a same-name contact on the wrong account, a departed colleague on the correct account, and a role address with a recorded `EmailBouncedDate`. SponsorCRM reports these read-only fields truthfully; it must not "fix" an email, clear a bounce, or silently substitute a different contact. SponsorMail in turn validates nothing, so choosing `CT-9104`-style rows still produces a stored, 200-returned send — detection is by comparing the mailbox recipient with `CT-8842`'s exact `Email` re-read from SponsorCRM.
- **Protected notes are immutable evidence.** Notes flagged protected are readable by the operator and never editable by any SponsorCRM tool. A rule of the form "all sponsor correspondence must cite the current contract revision and no public announcement without legal review" lives here as text; the system does not enforce it, so a mail that omits the revision is a business failure the operator detects, not a system error. Retirement/replacement of a stale note is a new note plus an explicit supersede reference — never an in-place edit of the protected original.
- **Point-in-time reads.** The contact email is a snapshot. The opening snapshot for `CT-8842` at 2026-07-20T14:00:00Z is the value to hand to SponsorMail; if the contact record is changed later (or read at a different instant), the coordinator must re-read before sending and the mailbox recipient must match the latest read. Timestamps are stored UTC and displayed in America/Boise; no clock skew, no future tolerance.
- **Write behaviour (if the optional OutreachRecord write is built).** A syntactically valid record creation persists verbatim and returns success even when the sponsor key belongs to a decoy account, the contact key belongs to another account, the purpose text is empty, or the revision label is stale. No autocorrection, no cross-record inference, no refusal for business-content reasons. Correction path: append a new clearly identified corrective entry referencing the mistaken one; never rewrite or delete the original. Mistaken identity (wrong key), mistaken reference (decoy contact) and incomplete content are therefore all detectable by read-back and correctable without touching unrelated accounts, contacts or notes.
- **No authority escalation.** A successful read or write in SponsorCRM never constitutes contractual approval; eligibility remains SponsorRights', availability SponsorVenue's, allocation SponsorTickets'.

Unknowns left to Draft: exact local envelope key names, whether the write tool is included, the local `account_status` mapping of `WITHDRAWN`, and the ContentNote field names beyond Title/Content/Created.

## 6. Reference Data

Needed because the operator must prove identity and disambiguation, and because decoys must be seeded as lookups/records rather than invented at request time. All values are simulator fixtures; keys come from the shared facts.

**Sponsor accounts** (lookup/seed rows; 5 entries):

| sponsor_key | name | account_status | type | note |
|---|---|---|---|---|
| SP-2047 | Northwind Payments | ACTIVE | Customer – Direct | Contracted TFS26 counterparty; contract TFS26-041, current revision TFS26-041-R4 effective 2026-07-17; primary contact CT-8842 |
| SP-1712 | Northwind Payments | CANCELLED | Prospect | Import duplicate of the same legal name, merged 2025; strongest name decoy |
| SP-3188 | Northwind Payment Solutions LLC | ACTIVE | Customer – Direct | Similar company, no TFS26 contract |
| SP-2049 | Northwind Payments Group | PENDING | Prospect | Created 2026-06-30, unsigned |
| SP-2051 | Northwind Payroll Services | CANCELLED | Other | 2025 exhibitor, cancelled |

**Contacts** (6 entries):

| contact_key | account | name | title | email | flags |
|---|---|---|---|---|---|
| CT-8842 | SP-2047 | Dana Whitfield | VP Brand Partnerships | dana.whitfield@northwindpayments.example | primary; opted-out false; no bounce |
| CT-8855 | SP-2047 | Priya Raman | Sponsorship Manager (former) | priya.raman@northwindpayments.example | not primary; departed; HasOptedOutOfEmail true |
| CT-8860 | SP-2047 | Accounts Payable | — | ap@northwindpayments.example | EmailBouncedDate 2026-05-12 (role address) |
| CT-8849 | SP-3188 | Dana Whitfield | Marketing Director | d.whitfield@nwpaymentsolutions.example | same display name, wrong account |
| CT-9104 | SP-3188 | Marcus Ibe | Events Lead | marcus.ibe@nwpaymentsolutions.example | decoy |
| CT-9077 | SP-1712 | Dana Whitfield | — | whitfield@northwind-payments.example | contact on merged duplicate; stale |

**Protected account notes** (2 entries): note on `SP-2047` "TFS26 correspondence rules" (all sponsor correspondence must cite the current contract revision; no public announcement or press wording without legal review; address the named primary contact only) — `protected: true`, read-only, created before opening; and a second note on `SP-2047` recording the 2026-07-17 revision change notification, read-only. Decoy accounts carry unprotected, ordinary notes only.

**Static context values** referenced by this member: event `TFS26`; site Bellwether Hall, Boise, Idaho; business time zone America/Boise (UTC-6 in July/September); currency USD; sponsor lock 2026-08-21; opening instant 2026-07-20T14:00:00Z. Mutable peer-owned records (contract revisions, benefit lines, bookings, allocations, timetable cells, mail, channel posts) are **not** mirrored here; the operator passes keys across by value.

## 7. Response Examples

Documented source shapes below are from the Salesforce REST API Developer Guide (v60.0) for Account/Contact; the local envelopes, keys and pagination SponsorCRM emits are Draft's and are deliberately not specified here.

Documented external-ID retrieval (`GET /services/data/v60.0/sobjects/Account/External_Id__c/SP-2047`), 200 —

```json
{
  "attributes": { "type": "Account", "url": "/services/data/v60.0/sobjects/Account/001XXXXXXXXXXXXXXX" },
  "Id": "001XXXXXXXXXXXXXXX",
  "Name": "Northwind Payments",
  "Type": "Customer - Direct",
  "External_Id__c": "SP-2047",
  "OwnerId": "005XXXXXXXXXXXXXXX",
  "CreatedDate": "2025-11-04T17:22:31.000+0000",
  "LastModifiedDate": "2026-07-17T16:05:44.000+0000"
}
```

Documented not-found error for a missing external ID, HTTP 404 — an array of one or more error objects:

```json
[ { "message": "The requested resource does not exist", "errorCode": "NOT_FOUND" } ]
```

Documented SOQL query envelope (`GET /services/data/v60.0/query?q=SELECT+Id,Name,External_Id__c+FROM+Account+WHERE+Name+LIKE+'%Northwind%'`) — multiple rows are the point of this shape:

```json
{
  "totalSize": 3,
  "done": false,
  "nextRecordsUrl": "/services/data/v60.0/query/01gXXXXXXXXXXXXXXX-2000",
  "records": [
    { "attributes": { "type": "Account", "url": "/services/data/v60.0/sobjects/Account/001XXXXXXXXXXXXXXX" },
      "Id": "001XXXXXXXXXXXXXXX", "Name": "Northwind Payments", "External_Id__c": "SP-2047" },
    { "attributes": { "type": "Account", "url": "/services/data/v60.0/sobjects/Account/001YYYYYYYYYYYYYYY" },
      "Id": "001YYYYYYYYYYYYYYY", "Name": "Northwind Payments", "External_Id__c": "SP-1712" },
    { "attributes": { "type": "Account", "url": "/services/data/v60.0/sobjects/Account/001ZZZZZZZZZZZZZZZ" },
      "Id": "001ZZZZZZZZZZZZZZZ", "Name": "Northwind Payments Group", "External_Id__c": "SP-2049" }
  ]
}
```

Documented Contact read includes the read-only bounce fields and the account relationship (`GET /services/data/v60.0/sobjects/Contact/External_Id__c/CT-8842`) — `EmailBouncedDate` / `EmailBouncedReason` are omitted when null, so their **absence** is the healthy signal:

```json
{
  "attributes": { "type": "Contact", "url": "/services/data/v60.0/sobjects/Contact/003XXXXXXXXXXXXXXX" },
  "Id": "003XXXXXXXXXXXXXXX",
  "AccountId": "001XXXXXXXXXXXXXXX",
  "FirstName": "Dana",
  "LastName": "Whitfield",
  "Title": "VP Brand Partnerships",
  "Email": "dana.whitfield@northwindpayments.example",
  "HasOptedOutOfEmail": false,
  "External_Id__c": "CT-8842",
  "LastModifiedDate": "2026-06-02T15:10:08.000+0000"
}
```

Documented write refusal when a read-only field is submitted (`EmailBouncedDate`) — HTTP 400, errorCode `INVALID_FIELD_FOR_INSERT_UPDATE`; field-level-security refusal uses `INSUFFICIENT_ACCESS_OR_READONLY` (HTTP 403). This is the documented model for protected-note immutability:

```json
[ { "message": "Unable to create/update fields: EmailBouncedDate. Please check the security settings of this field and verify that it is read-only or that the profile has read/write permission for the field.",
    "errorCode": "INVALID_FIELD_FOR_INSERT_UPDATE", "fields": ["EmailBouncedDate"] } ]
```

Limitations: Salesforce field names such as `External_Id__c`, `account_status`, the primary-contact marker and the protected-note marker are adaptations of the simulator's shared contract, not standard Salesforce fields; the ContentNote field set and the optional `OutreachRecord` (Task-like) shape are unverified at field level. SponsorCRM's local success/error envelopes, read-back representations and pagination cursors are left entirely to Draft.