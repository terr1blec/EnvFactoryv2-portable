## 1. Direction

**RevContacts** — the CRM account-and-contact identity ledger of the RevenueRevOps ecosystem. It fills the identity gap the other five members cannot: it holds the authoritative ACC/CON records, lets Priya swear to *which* near-identical company and *which* namesake contact the renewal belongs to, and persists a contact edit verbatim (HTTP 200) so that a wrong-target or incomplete update is only detectable by readback.

## 2. Overview

Priya Raman works two connected workflows inside RevContacts alone: (a) **identity resolution** — she looks up the account by business reference ACC-10482 and the contact by CON-7781 (never by name alone), reads the account's cross-system references and the surrounding decoys (ACC-10489 / CON-7782, ACC-10483) and protected records, so the IDs she carries to RevCleanGrid, RevQuotes, RevSuppression, RevMailbox and RevChannel are unambiguous; (b) **post-send recording** — after RevMailbox returns a sent-message ID, she writes a renewal note and that message reference onto CON-7781 only, then proves by record readback and the contact's field-history that CON-7781 changed and every decoy/protected record did not.

No vendor product was supplied for this ecosystem member, so the record, field, query, pagination, history and error **semantics** below are grounded in the **Salesforce REST API v62.0 (Spring '25) Developer Guide** ("sObject Rows", "sObject Basic Information", "Query" and "Search" resources), the **SOQL and SOSL Reference**, and the **Object Reference for the Salesforce Platform** (standard objects `Account`, `Contact`, `ContactHistory`). Two behaviours required by the shared contract diverge from that product and are labelled adaptations throughout: update returns **200 with the persisted record echoed** (Salesforce returns `204 No Content`), and the simulator does **not** enforce Salesforce validation rules or required-field checks on update (Salesforce does, with `400`). Wrong-record commits are *not* a divergence: a PATCH against the wrong existing record ID is exactly what Salesforce does.

**Scope and exclusions (once):** accounts and contacts (read), cross-system business references attached to them (read), record protection policy (read), one partial contact update (write), contact field-history (read). Deliberately excluded: creating/deleting/merging accounts or contacts, consent/opt-out state, quote versions and approval state, email content and sending, channel posts, and any "clean-and-send" composite operation.

## 3. Entities

### 3.1 Account (read-only record; no create, no edit in this member)

Purpose: the company-side identity that ACC references resolve to. Grounded on the Salesforce `Account` standard object; a business reference `ACC-nnnnn` is modelled on an **External ID text field** (Salesforce "External ID Fields": exact, case-sensitive matching, usable as an upsert key) rather than on `Account.AccountNumber`, which is a plain `text(40)` field and is not unique by default.

| Field | Type / constraint | Notes |
|---|---|---|
| `account_ref` | string, e.g. `ACC-10482`, unique, immutable | the only account identifier downstream members may carry |
| `name` | string, required | `Cobalt Ridge Logistics`, `Cobalt Ridge Logistics Group`, `Cobalt Ridge Consulting` — near-identical by design; name is **not** a key |
| `lifecycle_status` | closed vocabulary (see §6.1) | `active_customer`, `active_prospect`, `legacy_duplicate`, `archived` |
| `industry` | picklist (§6.4) | e.g. `Third-Party Logistics` |
| `website`, `phone` | string, nullable | attribute noise that must survive an unrelated edit |
| `billing_address` | nested `{street, city, region, postal_code, country}`, all nullable | e.g. `{..., city: "Chicago", region: "IL", country: "US"}` |
| `owner_queue` | picklist of owning queue/user handle (§6.2) | e.g. `sales-ops-il`, `compliance-queue` |
| `edit_policy` | `editable` \| `read_only` | record-level protection (§5.4); assigned by CRM administration |
| `protection_reason` | nullable enum (§6.3) | present only when `edit_policy = read_only` |
| `last_modified_at` | timestamp, offset-aware | read-only |
| `Duplicate_context_note` | string, nullable | free text recording that this account resembles others; present on the Cobalt Ridge set |

Relationship: one account → many contacts via the contact's `account_ref` (Salesforce `Contact.AccountId` lookup). RevContacts does **not** model parent/child account hierarchy; the legacy account ACC-09117 is a separate, protected account record, not a parent of ACC-10482.

Cross-system references carried on the account (read-only mirror, quote-owned upstream):
- `legacy_duplicate_ref` — nullable string, e.g. `ACC-09117` on ACC-10482 (the legacy account named on RevCleanGrid row CR-01).
- `open_quote_ref` — nullable string, e.g. `Q-2026-0412`.
- `refs_as_of` — timestamp stating when the mirrored references were last refreshed.

These mirrors carry **no amount, no approval status, no consent state**; they exist only so the operator can see that the same case is described the same way in the CRM. A stale mirror is a readback finding, not an authorization.

### 3.2 Contact (read-and-partially-write record)

Grounded on the Salesforce `Contact` standard object (`FirstName`, `LastName` required, `Name` read-only concatenation, `Email`, `Phone`, `Title`, `Department`, `AccountId`, mailing address, `OwnerId`, `CreatedDate`, `LastModifiedDate`, `IsDeleted`).

| Field | Type / constraint | Notes |
|---|---|---|
| `contact_ref` | string, e.g. `CON-7781`, unique, immutable | external-ID style key (Salesforce has no standard contact number field) |
| `first_name`, `last_name` | string, `last_name` required at seed | `Dana` / `Whitfield` on both CON-7781 and CON-7782 — namesakes |
| `email` | string, nullable, **not unique** | `dana.whitfield@cobaltridgelogistics.com` on CON-7781; the namesake at ACC-10489 has its own address |
| `title`, `department`, `phone` | string, nullable | untouched-attribute evidence |
| `mailing_address` | nested address, nullable | |
| `account_ref` | string, required, FK to Account | CON-7781 → ACC-10482; CON-7782 → ACC-10489; CON-7784 (Elliot Park) → ACC-10482 |
| `contact_status` | closed vocabulary (§6.5) | `active`, `inactive`, `former` |
| `owner_queue` | §6.2 | |
| `edit_policy` / `protection_reason` | as §3.1 | protection is a CRM-administration attribute; **never** derived from opt-out or quote state |
| `renewal_note` | string, nullable, operator-writable | the renewal reconciliation note |
| `sent_message_ref` | string, nullable, operator-writable | the RevMailbox message id (e.g. `MSG-...`); **null at opening**; RevContacts never validates that the id exists elsewhere |
| `open_quote_ref`, `refs_as_of` | read-only mirror, nullable | `Q-2026-0412` on CON-7781 |
| `created_at`, `last_modified_at` | timestamps | change detection for readback |
| `revision` | integer, monotonic | local optimistic readback token; increments on every persisted write |

Two writable fields only (`renewal_note`, `sent_message_ref`) plus `revision`/`last_modified_at` derived on write. Everything else is readable but read-only in this member, so a wrong-target edit is visible as "the note landed on the wrong person while the identity attributes are intact".

**Consent is deliberately absent.** Salesforce's `Contact.HasOptedOutOfEmail` is a real standard field, but this member does not model, mirror or accept it: RevSuppression is the single consent authority in the ecosystem, and a second copy in the CRM would let a stale CRM flag masquerade as consent. Priya checks consent in RevSuppression, separately.

### 3.3 Contact field-history entry (read-only, append-only)

Grounded on the Salesforce `ContactHistory` standard object (`ContactId`, `Field`, `OldValue`, `NewValue`, `CreatedById`, `CreatedDate`; requires field history tracking enabled, retained per org policy).

- `contact_ref`, `field_name`, `old_value`, `new_value` (**null when the field was previously empty**), `changed_at`, `changed_by`.
- One entry per changed field per committed write; entries are never rewritten or deleted. A wrong-target edit therefore leaves a permanent history entry on the wrong contact, which is the auditable proof required by §5.6.

### 3.4 Record-protection policy (read-only)

A small attribute set, not a separate business record: `edit_policy: read_only` plus `protection_reason` of `archived_legacy`, `legal_hold`, or `compliance_hold`. It is the only basis for refusing a write in this member (§5.4).

## 4. Tools

Six capabilities (Draft chooses final names, argument shapes and envelopes; all read results must be obtained from RevContacts' own state — no other environment, credential or live service).

1. **Account search** — inputs: optional name fragment, optional exact `account_ref`, page/size. Behaviour grounded in SOQL: a `LIKE 'Cobalt Ridge%'`-style fragment match is case-insensitive and returns multiple rows, while an exact business-reference match returns at most one; results ordered deterministically and dosed by a page limit (`SOQL` + `Query` resource `LIMIT`/pagination semantics). Effect: read only. It must be able to return ACC-10482, ACC-10483 and ACC-10489 together (near-identical names) and to return only ACC-10482 when given the exact ref. No fuzzy resolution, no "best match" ranking that hides decoys.
2. **Account read** — input `account_ref`. Returns the account record, its cross-system references, its `edit_policy`, and a compact list of child contact refs with name/email/status only. Refusal: unknown ref → not-found error (§7.4).
3. **Contact search** — inputs: optional `contact_ref`, optional name fragment, optional `account_ref`, optional exact `email`, page/size. Effect: read. Must surface CON-7781 and CON-7782 as two separate rows, with account refs, so the namesake collision is visible before any write.
4. **Contact read** — input `contact_ref`. Returns the full contact record (§3.2) including `renewal_note`, `sent_message_ref`, `revision`, `last_modified_at`, `edit_policy` and the mirrored `open_quote_ref`. This is the readback operation for the whole workflow: same operation before and after the write, so before/after differ only in what was actually persisted.
5. **Contact update** — inputs: `contact_ref` plus a partial set of writable attributes (`renewal_note`, `sent_message_ref`; either may be omitted). Effects and rules in §5.2–5.4. Success returns HTTP-style **200** with the full persisted contact echoed and `revision` incremented. It must not resolve names, must not substitute a nearby contact, must not fill omitted business fields, must not validate the message reference against anything, and must not consult consent or approval.
6. **Contact change history** — inputs: `contact_ref`, optional field filter, optional since-timestamp, page/size. Returns field-history entries newest-first with `old_value`/`new_value` nulls preserved. Effect: read. This is how a wrong-target edit is proved to exist (history on the wrong contact) and how untouched records are proved untouched (empty history).

Excluded on purpose: create/delete/merge/undelete endpoints, bulk upsert, describe/metadata endpoints, and any "resolve and update" composite — each would either duplicate RevCleanGrid's dedup decision or collapse identify-and-write into one call.

## 5. State & Rules

**5.1 Opening state (fixed by shared facts; `current_time` = 2026-07-20T14:00:00Z = 09:00 CDT).**
Accounts: ACC-10482 `Cobalt Ridge Logistics`, `active_customer`, `legacy_duplicate_ref = ACC-09117`, `open_quote_ref = Q-2026-0412`, `edit_policy = editable`; ACC-10489 `Cobalt Ridge Logistics Group`, `active_prospect`; ACC-10483 `Cobalt Ridge Consulting`, `active_prospect`; ACC-09117 `Cobalt Ridge Logistics` (legacy), `archived`, `edit_policy = read_only`, `protection_reason = archived_legacy`. Contacts: CON-7781 Dana Whitfield at ACC-10482 (`renewal_note` null, `sent_message_ref` null, `open_quote_ref = Q-2026-0412`); CON-7782 Dana Whitfield at ACC-10489 (namesake, its own email); CON-7784 Elliot Park at ACC-10482; plus a small set of unrelated contacts at other accounts that must never change. Additional protected records (representative: one contact under `legal_hold`, one at ACC-09117) exist so the refusal path is reachable. No `sent_message_ref` value exists anywhere at opening — unsent drafts are absent (no outbound mailbox message exists), and later example message IDs are produced by RevMailbox, not seeded here.

**5.2 Write acceptance (adaptation, required by the shared contract).** A contact update is accepted when the target `contact_ref` resolves to exactly one existing record and every supplied attribute name is a declared writable attribute. Under those conditions it **always** commits, returns 200, and persists exactly the supplied values:
- wrong existing contact (e.g. CON-7782, or CON-7784) — accepted, persisted, 200;
- incomplete update (only `renewal_note`, or only `sent_message_ref`, or empty strings, or a note that names no quote) — accepted, persisted, 200;
- a `sent_message_ref` that does not correspond to any real message — accepted, persisted, 200 (RevContacts cannot see RevMailbox);
- a value that contradicts an upstream fact (e.g. a note claiming approval APR-6620) — accepted, persisted, 200. Caller assertions never override the record; the contradiction is left visible in the note for readback.
No autocorrect, no near-duplicate resolution, no required-field completion, no trimming of the operator's text beyond normalizing declared types.

**5.3 Write refusals (the boundary of "syntactically valid").** Not-found `contact_ref` → 404-style error. Undeclared attribute name, or an attempt to write a read-only attribute (`contact_ref`, `email`, `account_ref`, `last_modified_at`, `created_at`, `revision`, `open_quote_ref`) → 400-style error naming the offending fields (grounded: Salesforce returns `400` `INVALID_FIELD`/`INVALID_FIELD_FOR_INSERT_UPDATE` with a `fields` array). Per §5.2, these are schema errors, not business checks: an omitted *business* field is never an error.

**5.4 Protected records.** A write whose target resolves to `edit_policy = read_only` is refused with a 403-style authorization error carrying `protection_reason`; nothing is persisted and no history entry is created. Protection is assigned by CRM administration only; it is never inferred from opt-out state, account name similarity, or quote status. Consequence for the workflow: CON-7784 (unsubscribed) and CON-7782 (namesake) remain **writable** — an accidental edit to them commits and 200s, exactly as the shared failure scenario requires; only the explicitly protected legacy/legal-hold records refuse, and only they are blocked from accidental edits.

**5.5 Partial-update semantics.** Only supplied attributes change (grounded: sObject PATCH semantics); unspecified attributes, addresses, names and emails are left exactly as they were, so an edit to `renewal_note` cannot silently clear `sent_message_ref` or a decoy's attributes. Every committed write sets `last_modified_at` and increments `revision` on the target record only; no other account or contact record's readback output changes (no roll-ups, no cascade, no owner reassignment).

**5.6 Readback, history and correction.** Correctness is established only by re-reading: (i) contact read of the intended CON-7781 shows the note and message ref; (ii) contact read of CON-7782/CON-7784/other decoys shows `renewal_note = null`, `sent_message_ref = null`, unchanged `revision`; (iii) contact change history shows one entry per changed field on the intended contact and none on the others; (iv) a wrong-target write leaves history entries on the wrong contact that are never rewritten. Recovery path for a mistaken identity input: re-read the wrongly changed contact, write it back to its opening values through the same update operation (leaving both the wrong and corrective history entries visible — history is not a rollback), then write the correct target. Terminal path: the correct note + message ref on the intended contact with full history, plus whatever incident record RevChannel holds. History entries are immutable evidence and are never deleted by this member.

**5.7 Time rules.** `current_time` defaults to the exact shared instant. Renewal-window dates (2026-07-01 → 2026-07-31) are quote facts and are **not** evaluated here; RevContacts attaches no deadline, expiry or staleness logic to `renewal_note`/`sent_message_ref`. `refs_as_of` is an attribute, not a validity gate: a stale cross-reference mirror is reported, never auto-refreshed.

**5.8 Explicitly unverified / left to Draft.** Whether a contact-merge or duplicate-set capability should ever exist here (it should not — dedup decision belongs to RevCleanGrid); the exact internal row-ID format; which extra fixture contacts are protected; exact numeric error strings; and whether history paging is exposed or capped.

## 6. Reference Data

Small closed vocabularies the operator must interpret; entries beyond these are fixture data, not catalogues.

**6.1 Account `lifecycle_status`:** `active_customer`, `active_prospect`, `legacy_duplicate`, `archived`. Needed to distinguish the surviving target (ACC-10482) from the legacy duplicate (ACC-09117) and from the look-alike prospects (ACC-10483, ACC-10489).

**6.2 `owner_queue`:** `sales-ops-il`, `sales-ops-central`, `compliance-queue`, `crm-admin`. Needed so "whose record is this" is answerable without implying consent or approval rights.

**6.3 `protection_reason`:** `archived_legacy`, `legal_hold`, `compliance_hold`. Drives the §5.4 refusal and is displayed on read so the operator can distinguish "locked" from "wrong".

**6.4 `industry`:** `Third-Party Logistics`, `Professional Services`, `Manufacturing`, `Software`. Attribute noise proving untouched fields survive an unrelated edit.

**6.5 Contact `contact_status`:** `active`, `inactive`, `former`. Identity/lifecycle only — never a consent proxy. (Elliot Park is `inactive`-or-`active` as identity, but his unsubscribed state is only in RevSuppression.)

**6.6 Cross-reference namespaces (not a lookup, a convention):** `ACC-` account ref, `CON-` contact ref, `Q-` quote ref (mirrored read-only), `MSG-` mailbox message ref (operator-supplied, unvalidated here). These are business references carried between members, not a shared schema; RevContacts keeps its own internal row identifiers and never requires another member's schema.

## 7. Response Examples

Verified Salesforce v62.0 shapes are shown for grounding; **all values are illustrative for this simulator** and internal row IDs are local. Local list/envelope/pagination shapes and the 200-with-body update response are Draft's choices and are marked as adaptations.

**7.1 Query/read of the Cobalt Ridge account set (grounded: `Query` resource envelope — `totalSize`, `done`, `records[]` each with an `attributes` object; `done:false` plus `nextRecordsUrl` when paged).**

```json
{
  "totalSize": 3,
  "done": true,
  "records": [
    {"attributes": {"type": "Account", "url": "/services/data/v62.0/sobjects/Account/001LOCAL0001"},
     "Name": "Cobalt Ridge Logistics", "Account_Ref__c": "ACC-10482",
     "Lifecycle_Status__c": "active_customer", "Legacy_Duplicate_Ref__c": "ACC-09117",
     "Open_Quote_Ref__c": "Q-2026-0412", "Edit_Policy__c": "editable", "Protection_Reason__c": null},
    {"attributes": {"type": "Account", "url": "/services/data/v62.0/sobjects/Account/001LOCAL0002"},
     "Name": "Cobalt Ridge Logistics Group", "Account_Ref__c": "ACC-10489",
     "Lifecycle_Status__c": "active_prospect", "Legacy_Duplicate_Ref__c": null,
     "Open_Quote_Ref__c": null, "Edit_Policy__c": "editable", "Protection_Reason__c": null},
    {"attributes": {"type": "Account", "url": "/services/data/v62.0/sobjects/Account/001LOCAL0003"},
     "Name": "Cobalt Ridge Consulting", "Account_Ref__c": "ACC-10483",
     "Lifecycle_Status__c": "active_prospect", "Legacy_Duplicate_Ref__c": null,
     "Open_Quote_Ref__c": null, "Edit_Policy__c": "editable", "Protection_Reason__c": null}
  ]
}
```

**7.2 Contact row read, target and namesake (grounded: sObject row GET returns the fields plus `attributes`; nullable fields present as `null`).**

```json
{"attributes": {"type": "Contact", "url": "/services/data/v62.0/sobjects/Contact/003LOCAL0001"},
 "Contact_Ref__c": "CON-7781", "FirstName": "Dana", "LastName": "Whitfield",
 "Name": "Dana Whitfield", "Email": "dana.whitfield@cobaltridgelogistics.com",
 "Title": "Director, Transportation Procurement", "Account_Ref__c": "ACC-10482",
 "Contact_Status__c": "active", "Owner_Queue__c": "sales-ops-il",
 "Renewal_Note__c": null, "Sent_Message_Ref__c": null,
 "Open_Quote_Ref__c": "Q-2026-0412", "Refs_As_Of__c": "2026-07-20T09:00:00-05:00",
 "Edit_Policy__c": "editable", "Protection_Reason__c": null,
 "CreatedDate": "2024-03-11T10:22:41.000+0000", "LastModifiedDate": "2026-06-30T16:05:12.000+0000",
 "IsDeleted": false}
```

The namesake at ACC-10489 returns the same `Name` with `Contact_Ref__c = CON-7782`, its own `Email`, and `Open_Quote_Ref__c = null` — the two are distinguishable only by ref or email.

**7.3 Contact update.** Documented Salesforce behaviour: `PATCH /services/data/v62.0/sobjects/Contact/{id}` returns **204 No Content** with an empty body, changing only the supplied fields. **Simulator adaptation (required by the shared contract):** the same operation returns **HTTP-style 200** and echoes the persisted record, e.g. `{"status":200,"contact_ref":"CON-7781","renewal_note":"CRM identity verified: ACC-10482 / CON-7781; renewal sent under Q-2026-0412.","sent_message_ref":"MSG-4411","revision":2,"last_modified_at":"2026-07-20T09:14:03-05:00"}` — and an identical call naming `CON-7782` succeeds with 200 and persists on CON-7782, with no warning that a namesake was intended. Whether the envelope is flat or nested is Draft's decision.

**7.4 Error shapes (grounded: REST errors are a JSON array of `{message, errorCode, fields?}`).**

```json
[{"message": "The requested resource does not exist", "errorCode": "NOT_FOUND"}]
```
```json
[{"message": "No such column 'Nickname' on entity 'Contact'.", "errorCode": "INVALID_FIELD", "fields": ["Nickname"]}]
```
Protection refusal is modelled on Salesforce's read-only/insufficient-access response (grounded errorCode `INSUFFICIENT_ACCESS_OR_READONLY`, 403 status); the simulator must additionally return the record's `protection_reason` so the operator can tell authorization from a typo.

**7.5 Field history (grounded: `ContactHistory` has `Field`, `OldValue`, `NewValue`, `CreatedDate`, with `OldValue` null for a previously empty field).**

```json
{"totalSize": 2, "done": true, "records": [
  {"attributes": {"type": "ContactHistory", "url": "/services/data/v62.0/sobjects/ContactHistory/017LOCAL0001"},
   "Contact_Ref__c": "CON-7781", "Field": "Sent_Message_Ref__c", "OldValue": null,
   "NewValue": "MSG-4411", "CreatedDate": "2026-07-20T09:14:03.000+0000", "CreatedById": "005LOCAL0001"},
  {"attributes": {"type": "ContactHistory", "url": "/services/data/v62.0/sobjects/ContactHistory/017LOCAL0002"},
   "Contact_Ref__c": "CON-7781", "Field": "Renewal_Note__c", "OldValue": null,
   "NewValue": "CRM identity verified: ACC-10482 / CON-7781; renewal sent under Q-2026-0412.",
   "CreatedDate": "2026-07-20T09:14:03.000+0000", "CreatedById": "005LOCAL0001"}
]}
```

**7.6 Unverified.** No live query was run against a Salesforce org for this report; field labels ending in `__c`, queue handles, protection taxonomy and all IDs are simulator-local. Salesforce's exact status/errorCode pairing for approval-locked records was not verified and is deliberately not relied on — protection is grounded on read-only/insufficient-access semantics instead. No source vendor was supplied for the ecosystem, so the 200 status, the echoed body and the suppressed validation rules remain adaptations, not Salesforce facts.