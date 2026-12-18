1. **Direction**
SupplyChanges is the configuration-management member of SupplyChainTrace: an engineering-change desk that resolves a published change notice (ECN-2418) to a current item/revision/effectivity key and kills a stale revision lead, publishing exactly the facts the restricted where-used registry will accept. It fills the "what revision is legally current, and who is approved to make it" gap that neither the alert desk nor the inspection lab can answer.

2. **Overview**
The operator is a change-control analyst in Kestrel Aerostructures configuration management (Wichita, Kansas, opening clock 2026-07-20T14:00:00Z). Two connected workflows: (a) **resolve the change** — read the notice by its discovered number, or by the item+lot composite carried from the alert, and obtain item 2204-4412-03, revision C, effective 2026-07-15, change class *process*, disposition *quarantine-and-suspend*; (b) **retire the stale lead and name the approved sources** — ask for the supersession record of revision B (obsolete 2025-11-02, no current where-used) and for the approved manufacturing sources of revision C, which are exactly S-10392 Meridian Castings LLC and S-20771 Calder Precision, each with its own first-article date and lot prefix.

Terminology is grounded in configuration-management practice rather than in a reproduced vendor contract: MIL-HDBK-61A *Configuration Management Guidance* (engineering change proposal vs. engineering change order/notice, effectivity, configuration status accounting) and AS9100-series clause 8.5.6 "Control of changes" for the review/authorize/record discipline; AS9102 first-article inspection (Form 1 part-number accountability; a partial FAI is required when the manufacturing source or design changes) for the per-source approval-and-FAI record; SAP ERP Engineering Change Management (change master record with a valid-from date, object management records, supersession/follow-up material) and PTC Windchill effectivity plus change-management objects (change request / change notice / change task; date effectivity and unit/lot-serial effectivity) and Oracle Agile PLM change orders with affected/revised items, item revisions, lifecycle phases and manufacturer parts/AML for the shape of revision and source records. **No public OpenAPI/Swagger or SDK contract for any of these products was verified in this run (no network access), so every wire shape below is simulator-local; the member reproduces the *business semantics* of a change desk, not a vendor endpoint.** Scope is deliberately narrow: notices, revisions/effectivity, supersession, item-level approved sources, site identity. Excluded: where-used structures, inspection readings, mailbox content, receipt status, special-process (heat-treat/plating) approvals, and any enumeration or date-window worklist.

3. **Entities**

**Item** — a part number Kestrel controls. Fields: `item_number` (string, exact, dashed — e.g. 2204-4412-03), `description` (string), `unit_of_measure` (string, "EA"), `current_revision` (string, one letter). Present fixtures: 2204-4412-03 (pin, shank diameter 12.500 mm), 2204-4412-01 (cancelled obsolete substitute, §6), one unrelated bracket 3305-1120 that carries the namesake's approval. Dash numbers are *separate item numbers* with separate approval and FAI accountability (AS9102 Form 1 is per part number), which is the business basis for refusing to treat 2204-4412-01 as a revision of 2204-4412-03.

**ItemRevision** — one row per released revision of an item. Fields: `item_number`, `revision` (string), `status` (**{draft, effective, superseded, obsolete}**), `effective_on` (ISO date, no time), `ended_on` (ISO date or null), `released_by_change` (change number), `description` (string or null). Exactly one revision per item may be `effective` at the opening clock. Fixture: 2204-4412-03 Rev A superseded 2024-08-19; Rev B obsolete, ended 2025-11-02; Rev C effective 2026-07-15, `ended_on` null.

**SupersessionRecord** (the "obsolete substitute record") — the retirement record of one revision: `item_number`, `revision`, `status` (**{superseded, obsolete}**), `ended_on` (date), `successor` (object `{item_number, revision, effective_on}` **or null**), `reason` (**{superseded_by_new_revision, part_number_cancelled}**), `current_where_used` (boolean, evaluated as of the opening clock — a published flag, **not** a where-used structure), `superseding_change` (change number), `notes` (string or null). Recorded fixtures: 2204-4412-03 Rev B → `superseded_by_new_revision`, `ended_on` 2025-11-02, `successor` {2204-4412-03, C, 2026-07-15}, `current_where_used` false; 2204-4412-01 Rev B → `part_number_cancelled`, `ended_on` 2025-11-02, `successor` **null**, `current_where_used` false.

**ChangeNotice** — the engineering change notice. Fields: `change_number` (string, exact), `title`, `status` (**{in_review, published, closed, cancelled}**; local catalogue, ECN-2418 = published), `change_class` (**{design, process, supplier}**, closed — ECN-2418 = process), `disposition_class` (**{use-as-is, rework, scrap, quarantine-and-suspend}** closed, **nullable** for configuration-only notices — ECN-2418 = quarantine-and-suspend), `published_on` (date), `affected_items` (array of `{item_number, revision, prior_revision (string|null), effective_on (date), affected_lots: [{lot_code, site_code}]}`), `linked_alert_refs` (array of strings — ["NCR-26-0118"]), `linked_case_refs` (array of strings — ["CASE-26-0074"]), `summary` (free text, explicitly **not** a join key). ECN-2418's affected item is 2204-4412-03 / C / prior B / effective 2026-07-15 with affected lot MC-24-0618 at site S-10392 — the composite that lets the operator recognise the same case downstream.

**SourceApproval** — one row per (item, revision, site). Fields: `item_number`, `revision`, `site_code`, `process_scope` (string, e.g. "casting and machining", "machining"), `lot_prefix` (string, "MC-", "CP-"), `first_article` (`{approved_on: date, type: "full"|"partial", report_ref: string}`), `approval_ended_on` (date or null). Fixtures: 2204-4412-03 Rev C → S-10392 (MC-, casting and machining, partial FAI) and S-20771 (CP-, machining, full FAI approved **2026-06-30** — fixed by shared facts); 2204-4412-03 Rev B → S-10392 only, `approval_ended_on` 2025-11-02.

**SupplierSite** — the legal entity behind a site code. Fields: `site_code`, `legal_name`, `city`, `state`, `country`, `legal_entity_ref` (local opaque string), `approvals` (array of `{item_number, revision, process, first_article_approved_on, approval_status}`). This is where the namesake is disambiguated: S-10392 Meridian Castings LLC (Wichita, KS) vs. S-11902 Meridian Castings Ltd. (Springfield, MO), separate legal entities, the latter approved only for 3305-1120 Rev A — an independent business attribute, not a name match.

4. **Tools**
All reads; **this member has no write operation and therefore no drafts to cover** — its published facts are already-released evidence, and the only consequential action downstream operators take is to reuse the key. Six exact-key reads (≤ 8 budget). No list, no date-window queue, no name search, no wildcard. Public descriptions must state the key *schema* ("engineering change notice number as carried by the alert record"), never a fixture value.

1. **Get a change notice by number** — input `change_number` (string, exact). Primary path from the alert's `change_ref`. Returns the ChangeNotice record including affected items, effectivity, disposition class and linked alert/case refs. Refuses blank or partial numbers generically.
2. **Resolve a notice by item and lot** — inputs `item_number` **and** `lot_code` (both required, exact, exact-match pair). Recovery path when the operator holds the alert payload but not the change number. Returns 0 or more notice **summaries** (change_number, status, change_class, disposition_class, published_on, item_number, revision, effective_on, lot_code) for that precise lot only. (2204-4412-03, MC-24-0618) → ECN-2418; (2204-4412-01, MC-24-0577) → the 2025 cancellation notice; (2204-4412-03, CP-25-0314) → nothing. Missing either argument, a partial lot ("MC-24"), or a wildcard is refused with the same generic message.
3. **Revision history of an item** — input `item_number` (exact). Returns the bounded revision ladder for that one item with status/effective_on/ended_on/released_by_change, so the operator can prove only Rev C is current and see the Rev A→B→C dates. Refuses anything that is not one exact item number.
4. **Supersession record of one revision** — inputs `item_number`, `revision` (both exact). Returns the SupersessionRecord, including `successor` nullability. This is where the stale lead dies: (2204-4412-01, B) returns an obsolete, successor-less record; a stale (2204-4412-03, B) returns the successor with its 2026-07-15 effectivity.
5. **Approved sources of one revision** — inputs `item_number`, `revision` (both exact). Returns the SourceApproval rows for that revision only (site code, legal name, process scope, lot prefix, first-article date/type/report ref, approval end date). Rev C → exactly two rows; Rev B → one row ended 2025-11-02. No approval from a prior revision is inherited.
6. **Inspect one supplier site** — input `site_code` (exact). Returns identity (legal name, city/state/country, legal-entity ref) plus the full approval list for that site. Used to inspect exclusions independently (S-11902 has no approval for the pin) and to refuse a site that is not in this register without revealing what is.

5. **State & Rules**

- **Effectivity is date-based.** `effective_on` / `ended_on` are calendar dates in America/Chicago business time with no time component; this member performs no timezone conversion and no µm/mm conversion. A revision is current when `effective_on ≤ opening date` and `ended_on` is null.
- **Effectivity may precede publication — do not enforce an order.** ECN-2418 is published 2026-07-17 with `effective_on` 2026-07-15 (both fixed). A rule requiring publication ≤ effectivity would contradict the fixture; state this explicitly in the model.
- **No date-derived revision rule for the lot.** The inspection lot MC-24-0618 was received 2026-07-14, one day before Rev C's effectivity, yet the case is keyed to Rev C. Do not build a rule that infers a lot's build revision from receipt date vs. effectivity; the notice's `affected_lots` entry is what scopes the lot to the change, and where-used exposure is read against *current* configuration. (Fixture tension, flagged for Draft: represent it, don't resolve it by inventing a revision.)
- **Obsolete is not "no successor gap".** 2204-4412-03 Rev B ends 2025-11-02 while Rev C becomes effective 2026-07-15; the item had no production-effective revision in between (withdrawn at cutover). No rule may require `ended_on` to equal the successor's `effective_on`.
- **One current revision per item**, one approval row per (item, revision, site); approvals do not carry forward to a new revision and do not carry across dash numbers (AS9102 per-part-number accountability).
- **First-article dates are independent attributes, not derived.** Calder's FAI (2026-06-30) precedes Rev C's effectivity (2026-07-15) in the fixed facts; therefore no ordering rule may be enforced between `first_article.approved_on` and `effective_on`. FAI date and lot prefix exist to *disambiguate sources*, alongside an independent business attribute (legal entity, process scope).
- **Publication immutability.** A published notice is immutable source evidence; a wrong key used downstream is corrected by re-reading the notice, not by editing it. The member exposes no mutation, so no partial/unsent state exists.
- **Correction/replacement of stale evidence.** Three documented dead ends, each with an alternate path: (i) the alert's free-text `suspect_configuration` "2204-4412-01 Rev B" → the cancellation record with `successor: null` (no path forward); recovery is the alert payload's `change_ref` or the item+lot composite. (ii) A stale `revision: "B"` against the real item → obsolete record whose successor is Rev C with its effectivity; recovery is Rev C. (iii) A mistaken site S-11902 → identity/approval scope shows no approval for the pin; recovery is the source list of Rev C.
- **Refusal discipline (anti-enumeration).** Every read refuses blank, wildcard (`*`, `%`, `?`), partial or missing keys with one identical generic message carrying no existence hint, no suggestion, no "did you mean", and no distinction between "not found" and "not permitted". Codes are compared after trimming with no case normalization of values beyond letter case of codes; no fuzzy, prefix or substring matching anywhere. No operation returns the full set of notices, items or sites.
- **Identity and scope.** The caller's assertions cannot override recorded facts: there is no write, so a claim that a different lot or site is in scope simply has no effect on what the reads return.
- **Boundaries.** The member cannot state where-used relationships, assembly membership, plating/heat-treat routing, inspection readings/limits, mailbox events or acknowledgment status; questions phrased in those terms get "not in this register", not a guessed value.

6. **Reference Data**

*Enums (closed; use verbatim).*
| Enum | Values | Workflow need |
| --- | --- | --- |
| change_class | design, process, supplier | ECN-2418 = process (fixed) |
| disposition_class | use-as-is, rework, scrap, quarantine-and-suspend (nullable) | ECN-2418 = quarantine-and-suspend (fixed); null on configuration-only notices such as the 2025 cancellation |
| notice status | in_review, published, closed, cancelled (local catalogue) | ECN-2418 published 2026-07-17 (fixed); 2025 cancellation notice closed |
| revision status | draft, effective, superseded, obsolete | one effective revision per item |
| supersession reason | superseded_by_new_revision, part_number_cancelled | distinguishes the real prior revision from the cancelled substitute |
| FAI type | full, partial | AS9102 partial-FAI trigger on source/design change |

*Item and revision register (dates marked † are local choices; the brief fixes only the ones named in §3).*
| Item | Description | Revision | Status | effective_on | ended_on | Released by |
| --- | --- | --- | --- | --- | --- | --- |
| 2204-4412-03 | PIN, SHANK DIA 12.500 | C | effective | 2026-07-15 (fixed) | null | ECN-2418 (fixed) |
| 2204-4412-03 | | B | obsolete | 2024-09-03† | 2025-11-02 (fixed) | ECN-2019† |
| 2204-4412-03 | | A | superseded | 2022-05-10† | 2024-08-19 (fixed) | ECN-1744† |
| 2204-4412-01 | PIN, SHANK DIA 12.500 — cancelled configuration | B | obsolete | 2023-02-14† | 2025-11-02 (fixed) | ECN-2091† (published 2025-11-02†) |
| 3305-1120 | BRACKET, CABLE CLAMP | A | effective | 2025-06-02† | null | ECN-2064† |

*Source approvals.*
| Item | Rev | Site | Process scope | Lot prefix | FAI approved_on | FAI type | approval_ended_on |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2204-4412-03 | C | S-10392 | casting and machining | MC- | 2026-06-18† | partial | null |
| 2204-4412-03 | C | S-20771 | machining | CP- | 2026-06-30 (fixed) | full | null |
| 2204-4412-03 | B | S-10392 | casting and machining | MC- | 2024-08-20† | partial | 2025-11-02 (fixed) |
| 3305-1120 | A | S-11902 | machining | ML- | 2025-05-12† | full | null |

*Supplier sites.*
| site_code | legal_name | City, State | Register note |
| --- | --- | --- | --- |
| S-10392 | Meridian Castings LLC | Wichita, KS | approved source, pin Rev C and Rev B (ended) |
| S-20771 | Calder Precision | Newton, KS | approved second source, pin Rev C only |
| S-11902 | Meridian Castings Ltd. | Springfield, MO | namesake, separate legal entity, no pin approval |
| S-45011* | Northline Plating | Wichita, KS | *optional / normally absent* — no item-level approval for the pin; routing is SupplyBOM's fact |

Prerequisite data needed for a reachable opening: the three 2204-4412-03 revisions, the two Rev C approvals, the 2025 cancellation record and notice, ECN-2418 with its affected lot MC-24-0618 / S-10392, and the two Meridian site identities. **Deliberate scope decision:** S-30418 Apex Heat Treat and S-45011 Northline Plating are *not* item-level manufacturing sources for 2204-4412-03 (the brief assigns Apex to the inspection process certification and Northline to the HSG-44 routing), so they are absent from this register — the member cannot disclose them, and a lookup for them returns the generic refusal with no hint. Static lookup codes (enums) are fixed; peer-owned or mutable records (lots, inspections, cases, mail, receipts) never arrive here.

7. **Response Examples**
No vendor response was verified in this run; the wire envelope, JSON key names, list/pagination and error bodies for these reads are left to Draft. What is fixed is the *published payload* already supplied by the shared contract — referenced, not restated: `{"item_number":"2204-4412-03","revision":"C","effective_on":"2026-07-15","disposition_class":"quarantine-and-suspend"}`, whose field names/types/values SupplyChanges produces and SupplyBOM consumes. The read contracts that must hold (types from §3):

| Read | Consequential fields and nullability |
| --- | --- |
| notice by number | `change_number: str`, `status: str`, `change_class: str`, `disposition_class: str \| null`, `published_on: date`, `affected_items[].{item_number: str, revision: str, prior_revision: str \| null, effective_on: date, affected_lots[].{lot_code: str, site_code: str}}`, `linked_alert_refs: str[]`, `linked_case_refs: str[]` |
| notice by item+lot | summaries only: `change_number`, `status`, `change_class`, `disposition_class`, `published_on`, `item_number`, `revision`, `effective_on`, `lot_code`; empty result is a plain no-record answer, never a suggestion |
| revision history | `item_number`, `revisions[].{revision: str, status: str, effective_on: date, ended_on: date \| null, released_by_change: str}` |
| supersession | `item_number`, `revision`, `status`, `ended_on: date`, `successor: {item_number, revision, effective_on} \| null`, `reason: str`, `current_where_used: bool`, `superseding_change: str` |
| approved sources | `item_number`, `revision`, `sources[].{site_code: str, legal_name: str, process_scope: str, lot_prefix: str, first_article: {approved_on: date, type: str, report_ref: str}, approval_ended_on: date \| null}` |
| site | `site_code`, `legal_name`, `city`, `state`, `country`, `approvals[].{item_number, revision, process, first_article_approved_on, approval_status}` |
| any refusal | one generic body, identical across missing/blank/wildcard/partial/unknown, no echo of candidate values, no existence or near-miss hint |

Independent checks after the main workflow: re-reading ECN-2418 returns byte-identical facts (immutability); the Rev C source list is exactly {S-10392, S-20771}; S-11902's approval list contains no 2204-4412-03 entry; (2204-4412-01, B) is obsolete with `successor: null`; (2204-4412-01, lot MC-24-0577) resolves only to the closed 2025 notice; (2204-4412-03, lot CP-25-0314) resolves to nothing; and no operation anywhere in the member returns S-30418 or S-45011.