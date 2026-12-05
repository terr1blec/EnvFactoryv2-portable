1. **Direction**
ClaimsDesk — the Hollis Street parcel shop's customer-service issue-report and return-authorisation console for Linden Hill, Dayton. It fills the gap between the carrier's delivered scan (CarrierLink/DeliveryDesk) and the returns counter (ReturnsDesk): nothing in the ecosystem yet owns the "one mug arrived cracked" report, the uphold/refuse decision, or the dated return authorisation that ReturnsDesk and OrderLedger require.

2. **Overview**
One signed-in operator — the shop's customer service agent — takes a recipient's damage report quoting the shop shipment reference, resolves that reference to the label facts the counter printed (declared contents, service, quoted USD amount, insurance, carrier tracking number), reads the carrier's delivered scan, records the evidence supplied, decides uphold or refuse against a closed reason catalog, and on uphold issues a return authorisation reference with a local deadline. Corrections, voiding a mis-keyed report, superseding a wrong decision, reissuing an expired authorisation and withdrawing one are all supported; no record is erased.

Business basis and API limitation: there is **no public vendor API for a neighbourhood parcel shop's damage-claim and return-authorisation desk**. The workflow is grounded in two authentic bodies of practice — carrier indemnity-claim rules (USPS *Domestic Mail Manual* 609, Domestic Indemnity Claims: 60-day filing window for insured mail and 90 days for Priority Mail Express, proof-of-value and damage/packaging photo evidence, retention of the item and packaging for inspection; UPS *Rate and Service Guide* / *Terms of Service* claim provisions: 9-month filing window, USD 100 default liability per domestic package, declared value up to USD 50,000) and ordinary retail Return Merchandise Authorisation (RMA) practice, where an authorisation number carries an expiry date and the return is refused if the goods do not match it. Everything here — reference formats, status catalogs, payload shapes, the exact filing and authorisation windows — is a **simulator-local adaptation**, not any carrier's or shop vendor's endpoint, and is left to Draft to shape. Scope excludes: the quote/label (ParcelCounter), collection booking and tracking publication (CarrierLink), the delivery-change decision (DeliveryDesk), the physical return acceptance (ReturnsDesk), and the refund/replacement money and order status (OrderLedger). ClaimsDesk never moves money and never confirms a return.

3. **Entities**

- **ShipmentFactRecord** — the claim desk's mirror of one printed label, keyed by **shipment_reference** (ParcelCounter's own key, *never* assumed to equal the tracking number). Resolved once from the counter's `get_shipment` read and stored as an immutable snapshot: `shipment_reference`, `order_reference` (e.g. FC-2291), `seller_name` (Fernwood Ceramics), `label_version`, `tracking_number`, `carrier`, `service_code`, `quoted_amount_usd` (decimal, USD), `insurance_amount_usd` (nullable), `declared_contents` (ordered list of item description + quantity), `declared_value_usd` (nullable), `label_printed_local_at`, `recorded_at_utc`, `supersedes_snapshot_id`. A replacement label version printed by the counter under the same shipment reference yields a **new** snapshot with a **new** tracking number; the earlier snapshot stays readable. Rationale: the shared contract fixes that a tracking number alone does not open a claim and that the shop shipment reference is the shop's key.
- **DeliveryEvidenceRecord** — the mirror of CarrierLink's tracking read for one `tracking_number`: `current_status` (collected / in transit / out for delivery / delivered / exception), `status_local_at`, `expected_local_delivery_date` (nullable date), `delivered_local_date` (nullable date), `delivered_local_time` (nullable HH:MM local), `delivered_recipient_name` (nullable), `read_at_utc`, `source_note`, `revision`. Only a record whose `current_status` is `delivered` with a non-null local date/time is delivery evidence for a damage claim; the delivered recipient name is the fact the shop compares against a non-transit-damage finding.
- **IssueReport** — the claim case, owning `claim_reference` (issued by ClaimsDesk). Fields: `claim_reference`, `shipment_reference`, `tracking_number` (as resolved), `label_version`, `order_reference`, `seller_name`, `issue_type` (closed code), `reported_by_name`, `reported_by_phone`, `reported_by_relationship` (`recipient` | `sender` | `other`), `reported_local_date` (date, America/New_York), `reported_at_utc`, `item_description`, `affected_quantity`, `report_note`, `status` (`open` | `upheld` | `refused` | `void`), `decision_version` (latest), `evidence_refs`, `revision`, `revisions`, `created_at_utc`, `updated_at_utc`. Exactly one **live** report per shipment reference at a time.
- **EvidenceItem** — `evidence_reference`, `claim_reference`, `kind` (closed code), `description`, `captured_local_date` (nullable), `recorded_at_utc`, `void` (bool), `void_reason_code`, `voided_at_utc`. Evidence is retained after voiding and cannot support a decision once voided.
- **ClaimDecision** — immutable numbered decision version on an issue report: `decision_version`, `claim_reference`, `outcome` (`upheld` | `refused`), `reason_code` (closed, kind-matched to outcome), `decision_note`, `decided_at_utc`, `cited_evidence_refs`, `delivered_evidence_snapshot` (delivered_local_date/time/recipient frozen at decision), `authorised_amount_usd` (nullable; uphold only), `authorised_items` (nullable; uphold only, quantities drawn from declared contents), `return_authorisation_reference` (nullable; uphold only), `supersedes_decision_version` (nullable).
- **ReturnAuthorisation** — owning `return_authorisation_reference` (issued by ClaimsDesk, the reference ReturnsDesk and OrderLedger cite). Fields: `return_authorisation_reference`, `claim_reference`, `shipment_reference`, `tracking_number`, `order_reference`, `authorised_items`, `authorised_amount_usd`, `issued_local_date`, `deadline_local_date`, `status` (`live` | `expired` | `withdrawn` | `superseded`), `supersedes_return_authorisation_reference` (nullable), `withdrawal_reason_code` (nullable), `issued_at_utc`, `updated_at_utc`. ReturnsDesk consumes `return_authorisation_reference`, `deadline_local_date` and the live/expired standing.
- **Reference tables** (see §6) — issue types, uphold and refusal reason codes, evidence kinds, and a service liability table. These are ClaimsDesk's own copies of governed catalogs; they are not the counter's pricing tables.

Relationships: ShipmentFactRecord 1—* IssueReport (via shipment_reference, one live at a time); IssueReport 1—* EvidenceItem; IssueReport 1—* ClaimDecision (versions); ClaimDecision 0..1—1 ReturnAuthorisation per uphold version.

4. **Tools**
No verified source API exists; the following are the workflow capabilities with established information requirements and preconditions. Local names, signatures and envelopes are Draft's.

- **Mirroring the two upstream facts.** (a) Record the label facts resolved from the counter by `shipment_reference` — declared contents, service code, carrier, tracking number, quoted USD amount, insurance amount, label version, order reference — as an immutable snapshot; refuse if the shipment reference does not resolve, and refuse silently accepting a caller-supplied tracking number that contradicts the resolved label. (b) Record the carrier tracking read by `tracking_number` — current status, expected local delivery date, delivered local date/time and recipient name, read instant — superseding the previous read. Both are read-only mirrors: the desk never writes tracking.
- **`check_claim_eligibility`** — the pre-decision preview by shipment reference: is the shipment delivered, is the reported local date inside the filing window, does the reported item appear in the declared contents, what liability ceiling applies to the service and insurance, which evidence kinds are still missing, and which refusal code would fire. Answers without creating anything.
- **`create_issue_report`** — opens the case from `shipment_reference`, issue type, reported-by details, reported local date, item description and affected quantity; issues `claim_reference`. Refuses when the shipment reference is unresolved, when a live report already exists on that shipment, when the reported date precedes the delivered timestamp, or when the reported date is in the future.
- **`update_issue_report`** — corrects an open report's header facts (issue type, reporter, reported local date, item, quantity, note) with a reason, appending a revision; refuses after a decision unless the decision is first superseded.
- **`void_issue_report`** — closes a report opened against the wrong shipment reference or in error, with a reason code; issues no authorisation and frees the shipment for a corrected report.
- **`add_evidence` / `void_evidence`** — record a described evidence item of a closed kind against the claim, and void one recorded in error while keeping it readable.
- **`uphold_claim`** — decides uphold with a reason code, cites the evidence, freezes the delivered evidence snapshot, computes the authorised ceiling and items from the mirrored label facts, and issues the ReturnAuthorisation with its local deadline. Refuses without delivery evidence, with no evidence of damage, or when the reported item is not in the declared contents (those are refuse paths, not uphold paths).
- **`refuse_claim`** — decides refuse with a closed reason code and note; issues no authorisation reference.
- **`supersede_decision`** — records a new decision version replacing an earlier one (for example an uphold overturned to a refusal when the packaging is found intact); a superseding refusal withdraws the live authorisation and marks it superseded. The earlier version stays readable.
- **`get_return_authorisation`** — the read ReturnsDesk and OrderLedger rely on: reference, claim, shipment reference, tracking number, authorised items, authorised amount USD, issued and deadline local dates, and the computed standing (`live` / `expired` / `withdrawn` / `superseded`) as at the current local date.
- **`reissue_return_authorisation`** — issues a replacement authorisation under the same claim when the deadline passed before the goods came back or the authorised items must be corrected; supersedes the earlier reference, keeps it readable, and issues a new deadline.
- **`withdraw_return_authorisation`** — releases a live authorisation at the recipient's request or on new evidence, with a reason code; the claim's decision version is superseded separately if the outcome itself no longer stands.
- **`get_claim` / `list_claims`** — readback by claim reference (report, evidence, decision versions, authorisation chain, revisions) and discovery by shipment reference, order reference, tracking number, status, issue type or reported date range.
- **`get_shipment_claim_standing`** — the counter's read by shop shipment reference: the resolved label facts in force, the delivered facts, the live claim, the latest decision and the live authorisation standing.
- **`list_claim_events`** — append-only audit of reports, evidence, decisions, authorisation issues, reissues, withdrawals and voids.
- **`get_reference_data`** — every closed catalog below, plus the local filing-window and authorisation-validity policy values.

5. **State & Rules**

*Prerequisites and time.* ClaimsDesk opens with no shipment facts, no delivery evidence, no claims and no authorisations; the FC-2291 parcel has no quote or label at 10:00 EDT on Monday 20 July 2026, so nothing here can exist until the counter prints a label and the carrier publishes a delivered scan. All dates are America/New_York local dates; `initial_time` is 2026-07-20T14:00:00Z = 10:00 EDT. No tolerance for future events: a delivered timestamp later than the current instant cannot be mirrored or used.

*Reference resolution.* A claim is keyed to `shipment_reference` and resolves through the mirrored label snapshot to `tracking_number`; a tracking number alone never opens a claim (shared contract). If the counter voids and replaces the label, the snapshot in force at the delivered scan is the one the claim uses, and a claim already decided against a superseded tracking number is corrected by superseding the decision and re-resolving the snapshot, not by editing history.

*Delivery evidence.* An uphold requires a mirrored `delivered` status with a non-null local date and time. A report taken before delivery, or while the status is only out-for-delivery/exception, is refused with `shipment_not_delivered` (the recipient may reopen later); the delivered local date is also the anchor for the filing window and for any non-transit-damage comparison.

*Filing window (simulator-local policy).* A damage or missing-contents report must be reported within **14 calendar days** of the delivered local date, inclusive. Carrier outer limits are noted for the record — USPS DMM 609 allows 60 days from mailing for insured mail and 90 days for Priority Mail Express; UPS allows 9 months from delivery — but the shop's shorter counter policy governs here; this is an explicit local choice, not a carrier rule. Outside the window: refuse with `outside_claim_window`.

*Content matching.* The reported item and quantity must appear in the label's `declared_contents`. A report about an item that is not declared is refused with `contents_not_as_declared`; the recipient may correct the report to a declared item and resubmit. ClaimsDesk never re-declares contents — that is the counter's label fact.

*Liability ceiling (uphold amount).* `authorised_amount_usd` = min(quoted_amount_usd, coverage ceiling), where the ceiling is the service's included liability plus any purchased insurance, from the reference liability table (USPS Priority Mail and Priority Mail Express include USD 100; UPS domestic services default to USD 100; insured/declared value caps at USD 5,000 for USPS and USD 50,000 for UPS — carrier facts, moderate confidence, see §6). The ceiling is an **authorisation** figure only; the refund or replacement amount in USD and the resulting order status belong to OrderLedger.

*One live claim per shipment.* A second report on a shipment with a live claim is refused with `duplicate_claim`; a voided report frees the shipment.

*Decision immutability and correction.* Decisions are numbered and never edited: a wrong outcome is replaced by a superseding version (`transit_damage_confirmed` upheld → `not_transit_damage` refused, or vice versa). An upheld decision whose cited evidence is later voided must be superseded or supported by replacement evidence before it can stand. Voiding the sole evidence item and leaving the uphold in force is not a supported state.

*Authorisation lifecycle.* Uphold issues a `live` authorisation with `deadline_local_date` = issued local date + **14 calendar days** (local policy). It is live through the deadline inclusive; on any read after the deadline it reports `expired` and ReturnsDesk must not accept it. Expired or withdrawn authorisations are replaced by `reissue_return_authorisation`, which issues a new reference and deadline and marks the old one `superseded`. A superseding refusal decision withdraws the live authorisation (`superseded`). ClaimsDesk never confirms, records the condition of, or refuses the physical return — ReturnsDesk owns that, and OrderLedger adjusts an order only against a confirmed return reference, never against a claim, tracking number or delivery-change record.

*Mistaken inputs covered.* Wrong shipment reference at intake (void the report, open a corrected one); wrong tracking number mirrored (supersede the delivery-evidence read with the corrected one and re-check eligibility); mis-stated reported date or item (correct the open report); a mis-keyed issue type (correct the report, or supersede a decision taken on it); an authorisation issued with the wrong items or amount (reissue, keeping the old readable); an authorisation released before goods came back (withdraw). Unsent drafts are absent from the desk; a claim exists only once created.

6. **Reference Data**

All values below are prerequisite lookups the operator reads rather than guesses; a few representative entries each, not exhaustive fixture data. Service liability figures are carrier facts (USPS *Domestic Mail Manual* 609 / Priority Mail insurance inclusions; UPS *Rate and Service Guide* claims and liability provisions) as I recall them without web access — Draft should treat the numbers as the shop's mirrored table and mark them unverified where it matters. The counters and windows are simulator-local policy.

| Issue type | Meaning | Notes |
|---|---|---|
| `damaged_in_transit` | Item broken or crushed in transit | the FC-2291 cracked mug case |
| `missing_contents` | Package delivered short of declared pieces | six-piece set arriving with fewer |
| `wrong_contents` | Delivered item is not the declared item | refuse path, not transit damage |
| `not_delivered` | Reported as undelivered | refused here; belongs to tracking/delivery-change |

| Refusal reason code | Applies when |
|---|---|
| `outside_claim_window` | Reported later than 14 days after delivered local date |
| `shipment_not_delivered` | No delivered scan mirrored |
| `contents_not_as_declared` | Reported item not in the label's declared contents |
| `not_transit_damage` | Packaging intact / condition inconsistent with the delivered evidence |
| `insufficient_evidence` | No damage evidence recorded |
| `duplicate_claim` | Live claim already open on the shipment |
| `wrong_shipment_reference` | Report opened against the wrong shop reference |

| Uphold reason code | Meaning |
|---|---|
| `transit_damage_confirmed` | Break consistent with handling, packaging and delivered evidence |
| `packaging_failure` | Carrier packaging/handling failure established |
| `contents_missing_in_transit` | Declared pieces missing with package intact on arrival |

| Evidence kind | Meaning |
|---|---|
| `photo_damage` | Photo of the broken item |
| `photo_packaging` | Photo of outer box and inner packing |
| `photo_label` | Photo of the shop label showing the tracking number |
| `proof_of_purchase` | Seller order/receipt evidence of value |
| `written_statement` | Recipient's written account of unpacking |
| `carrier_inspection` | Carrier inspection or exception note |

| Service (liability table) | Carrier | Included liability USD | Insurable | Max insured USD |
|---|---|---|---|---|
| `USPS_PRIORITY_MAIL` | USPS | 100 | yes | 5,000 |
| `USPS_PRIORITY_MAIL_EXPRESS` | USPS | 100 | yes | 5,000 |
| `UPS_GROUND` | UPS | 100 | yes | 50,000 |
| `UPS_2ND_DAY_AIR` | UPS | 100 | yes | 50,000 |

Policy values: filing window 14 calendar days from delivered local date; authorisation validity 14 calendar days from issue; timezone America/New_York; currency USD.

No person, order or shipment fixtures are listed: FC-2291's shipment reference, tracking number and delivered timestamp are created by the counter and the carrier during the workflow, and the desk starts empty.

7. **Response Examples**

No verified source response shapes exist for this member: there is no public API for shop-side damage claims or return authorisations, and the carrier documents cited govern indemnity claims between carrier and shipper, not a counter's console. So no JSON is reproduced here; record, list, pagination and error envelopes are Draft's, and the established business fields and consequences above (shipment reference resolution, delivered-evidence snapshot, decision versions, `return_authorisation_reference` with `deadline_local_date` and live/expired standing) are what Draft must preserve on the wire. The two shared upstream handoffs are ParcelCounter's shipment read (keyed by `shipment_reference`) and CarrierLink's tracking read (keyed by `tracking_number`); ClaimsDesk consumes both and re-exposes neither as its own identity.