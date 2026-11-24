1. **Direction** — BadgerCourier is the physical-custody and delivery-evidence leg of the Driftless consortium’s ILL chain. It fills the gap between a lender’s ready-for-pickup dispatch and a borrower’s receipt, and between a borrower’s return dispatch and the lender’s receipt, without owning routing, patron, or license state.

2. **Overview** — The signed-in dispatch supervisor at Badger Courier (BCL-03), a regional library delivery service in the Driftless Region of Wisconsin, works the 2026–27 resource-sharing year. The operator imports Ridgeway Library’s versioned loan dispatch, records pickup and condition, exports a versioned delivery confirmation to Vernon Public Library, later imports Vernon’s versioned return dispatch, records return pickup, and exports a versioned return delivery to Ridgeway. Badger never routes requests, selects lenders, sets due dates, edits patron or catalog records, adjudicates damage charges, or orders digital licenses. No verifiable public API, OpenAPI document, SDK, or vendor response schema exists for BadgerCourier; it is a fictional ecosystem member. The authoritative interface is the fixed handoff contract in the supplied brief. The business basis is the ALA/RUSA Interlibrary Loan Code for the United States (2023) and Wisconsin library-delivery practice: the requesting library is responsible for borrowed material from the time it leaves the supplying library until it is returned and received, and damage or loss must be compensated in accordance with the lender’s preference ([RUSA ILL Code 2023, §4.9](https://www.ala.org/rusa/interlibrary-loan-code-united-states-explanatory-text); [OCLC quotation](https://help.oclc.org/Resource_Sharing/WorldShare_Interlibrary_Loan/Troubleshooting/What_is_OCLC's_lost_in_transit_payment_policy)). Wisconsin’s delivery network is label-driven and distinguishes network members from items that must be mailed; its routing labels carry Route To, For, Date, From, and Notes ([SCLS Shipping and Use Guidelines](https://www.scls.info/delivery/systempages/stateshipping.htm)). Badger’s records are custody records, not the physical item. At opening, no dispatch, return dispatch, delivery confirmation, or return delivery exists; the future wire examples are not seeded records.

3. **Entities**

The field names, types, and version identity below are fixed by the supplied BadgerCourier handoff contract. Badger holds received copies of peer wires and produces its own delivery wires; it does not redesign the payloads.

**3.1 Received loan dispatch** — Produced by Ridgeway Library and imported by Badger. It authorizes movement of one ILL item from the lender to the borrower. Ridgeway remains the owner of the record; Badger preserves every received version verbatim.

| Field | Type | Constraint and meaning |
|---|---|---|
| `dispatch_id` | string | Business key; fixed for the life of the dispatch. |
| `dispatch_version` | integer | Positive; starts at 1; highest version is current. |
| `prior_dispatch_version` | integer or null | Null on v1; otherwise the immediately preceding version. |
| `route_id` | string | Upstream route reference; fixed. |
| `route_version` | integer | Route version cited by Ridgeway. |
| `request_id` | string | Upstream request reference; fixed. |
| `request_version` | integer | Request version cited by Ridgeway. |
| `lender_library_id` | string | Producing library; RUL-02 in the supplied scenario. |
| `borrower_library_id` | string | Receiving library; VPL-01 in the supplied scenario. |
| `item_barcode` | string | Physical item identifier; fixed; preserve leading zeros. |
| `title_id` | string | Bibliographic identifier, not title text. |
| `dispatch_date` | string, `YYYY-MM-DD` | Calendar date in America/Chicago when the lender put the item into delivery. |
| `due_date` | string, `YYYY-MM-DD` | Calendar date in America/Chicago; preserved, not enforced by Badger. |
| `package_count` | integer | At least 1; number of packages in the dispatch. |
| `status` | enum | `READY_FOR_PICKUP` is the actionable state; `CANCELLED` is the terminal producer cancellation. |

Fixed under correction: `dispatch_id`, `route_id`, `request_id`, `item_barcode`. A mistyped `item_barcode` is not corrected by Badger; the producer must cancel the dispatch and reissue under a new `dispatch_id`.

**3.2 Received return dispatch** — Produced by Vernon Public Library and imported by Badger. It authorizes movement of the same item from the borrower back to the lender. Badger preserves every received version.

| Field | Type | Constraint and meaning |
|---|---|---|
| `return_id` | string | Business key; fixed. |
| `return_version` | integer | Positive; starts at 1; highest version is current. |
| `prior_return_version` | integer or null | Null on v1; otherwise the immediately preceding version. |
| `dispatch_id` | string | Original loan dispatch; fixed. |
| `dispatch_version` | integer | Loan-dispatch version cited by the borrower. |
| `request_id` | string | Original request reference; fixed. |
| `request_version` | integer | Request version cited by the borrower. |
| `item_barcode` | string | Must match the delivered item; fixed. |
| `returned_by_library_id` | string | Borrower; VPL-01 in the supplied scenario. |
| `return_date` | string, `YYYY-MM-DD` | Calendar date in America/Chicago when the borrower put the item into return delivery. |
| `package_count` | integer | At least 1. |
| `status` | enum | `READY_FOR_PICKUP` is actionable; `WITHDRAWN` is the terminal borrower withdrawal. |

Fixed under correction: `return_id`, `dispatch_id`, `request_id`, `item_barcode`.

**3.3 Loan delivery confirmation** — Produced by Badger and exported to Vernon Public Library. It is the evidence that Badger handed the item to the borrower and records the condition at that handoff.

| Field | Type | Constraint and meaning |
|---|---|---|
| `delivery_id` | string | Badger-allocated business key; fixed. |
| `delivery_version` | integer | Positive; starts at 1; highest version is current. |
| `prior_delivery_version` | integer or null | Null on v1; otherwise the immediately preceding version. |
| `dispatch_id` | string | Must match the delivered loan dispatch; fixed. |
| `dispatch_version` | integer | Dispatch version cited by Badger at export. |
| `request_id` | string | Must match the dispatch; fixed. |
| `request_version` | integer | Copied from the dispatch; Badger does not look up the current request. |
| `delivered_to_library_id` | string | Must equal the dispatch’s `borrower_library_id`; VPL-01 in the supplied scenario. |
| `delivered_at` | string, ISO 8601 UTC | Exact handoff instant, with `Z`. |
| `received_by` | string | Display label of the receiving desk, not a shared site code; non-empty. |
| `item_barcode` | string | Must equal the dispatch’s `item_barcode`; fixed. |
| `condition` | enum | `GOOD`, `DAMAGED`, or `MISSING`. |
| `status` | enum | `DELIVERED`. |

Fixed under correction: `delivery_id`, `dispatch_id`, `request_id`, `item_barcode`. Mutable by a new version: `delivered_at`, `received_by`, `condition`, `status`. `DELIVERED` means Badger handed off the consignment; `condition: MISSING` qualifies that the item itself was not present and is not a claim that the item was received.

**3.4 Return delivery** — Produced by Badger and exported to Ridgeway Library. It is the evidence that Badger returned the item to the lender and records the condition at that handoff.

| Field | Type | Constraint and meaning |
|---|---|---|
| `return_delivery_id` | string | Badger-allocated business key; fixed. |
| `return_delivery_version` | integer | Positive; starts at 1; highest version is current. |
| `prior_return_delivery_version` | integer or null | Null on v1; otherwise the immediately preceding version. |
| `return_id` | string | Must match the return dispatch; fixed. |
| `return_version` | integer | Return-dispatch version cited by Badger. |
| `dispatch_id` | string | Original loan dispatch; fixed; copied from the return dispatch. |
| `dispatch_version` | integer | Loan-dispatch version cited by the return dispatch. |
| `request_id` | string | Original request; fixed; copied from the return dispatch. |
| `request_version` | integer | Request version cited by the return dispatch. |
| `delivered_to_library_id` | string | Must equal the original loan dispatch’s `lender_library_id`; RUL-02 in the supplied scenario. |
| `delivered_at` | string, ISO 8601 UTC | Exact handoff instant, with `Z`. |
| `received_by` | string | Display label of the lender’s receiving desk; non-empty. |
| `item_barcode` | string | Must equal the return dispatch’s `item_barcode`; fixed. |
| `condition` | enum | `GOOD`, `DAMAGED`, or `MISSING`. |
| `status` | enum | `DELIVERED`. |

Fixed under correction: `return_delivery_id`, `return_id`, `dispatch_id`, `request_id`. Mutable by a new version: `delivered_at`, `received_by`, `condition`, `status`.

**3.5 Local custody record** — A simulator-local adaptation, not a shared wire. It captures the physical pickup that authorizes the later delivery export.

| Field | Type | Constraint and meaning |
|---|---|---|
| `subject_type` | local enum | `LOAN_DISPATCH` or `RETURN_DISPATCH`. |
| `subject_id` | string | `dispatch_id` or `return_id`. |
| `subject_version` | integer | Version in force at pickup. |
| `picked_up_at` | string, ISO 8601 UTC | Exact pickup instant. |
| `picked_up_from` | string | Display label of the lender or borrower desk; local. |
| `condition_at_pickup` | local enum | `GOOD` or `DAMAGED`; `MISSING` means no item to pick up. |
| `package_count_actual` | integer | Actual packages received; local. |
| `recorded_by` | string | Local staff or vehicle reference. |
| `notes` | string | Local exception notes, including package discrepancies. |

One pickup per dispatch or return. The local record is evidence, not a peer wire; it must never be presented as a change to the lender’s or borrower’s record.

**3.6 Wire boundary** — Badger’s wires carry only the supplied keys. Badger never receives `patron_token`, `pickup_location`, `title`, `author`, `format`, or `priority` on its dispatch or delivery wires; do not add them. `title_id` is on the loan dispatch only. `due_date` is on the loan dispatch only; the delivery confirmation has no due-date field. `package_count` is on the dispatch and return dispatch only; the delivery wires have no package-count field. The return delivery has no borrower field; its recipient is derived from the original loan dispatch’s lender. The shared brief makes `pickup_location` and `received_by` display labels, not shared site codes.

4. **Tools**

**Fixed handoff operations** — These names must be preserved because they are the declared handoffs.

- **`import_loan_dispatch`** — Accepts the full Ridgeway payload. It stores a received version and never mutates the producer’s values. Preconditions: required fields present; `dispatch_version` positive; `prior_dispatch_version` null on v1 or the immediately preceding version; `status` is `READY_FOR_PICKUP` or `CANCELLED`; library IDs are known; `package_count` is at least 1. Badger does not check route or request state because it holds no route or request records. Effect: the highest version becomes current; a later-arriving lower version is stored as historical but not current; no custody transfer occurs. Refusals: exact duplicate import returns a native error with no write; the same ID and version with different content is an immutable-version conflict with no write; malformed fields, unknown libraries, illegal status, or a bad prior-version link are refused. A later higher version that is `CANCELLED` blocks pickup and delivery.
- **`import_return_dispatch`** — Accepts the full Vernon payload. Preconditions: the referenced loan dispatch is known, and the cited `dispatch_version` is a version Badger actually received; a current `DELIVERED` loan delivery exists for the same `dispatch_id`, `request_id`, and `item_barcode`; return version and prior link are valid; `status` is `READY_FOR_PICKUP` or `WITHDRAWN`. Effect: stores the received return dispatch; highest version becomes current; no custody transfer. Refusals: no current delivered loan, unknown dispatch version, item-barcode mismatch, illegal status, duplicate exact import, or same-version conflict. This enforces the contract’s no-return-before-delivery rule and prevents a return against an item Badger never delivered.
- **`export_delivery_confirmation`** — Requires a current loan dispatch in `READY_FOR_PICKUP`, a recorded loan pickup, and either no current delivery or a correction based on the current delivery. Badger derives `dispatch_id`, the current `dispatch_version`, `request_id`, `request_version`, `delivered_to_library_id` from the dispatch’s borrower, and `item_barcode`; the operator supplies `delivered_at`, `received_by`, and `condition`. Effect: exports a `DELIVERED` wire to Vernon; custody passes to the borrower; the loan becomes locally delivered. Refusals: no pickup; dispatch not currently `READY_FOR_PICKUP`, including a cancelled dispatch; `delivered_at` before pickup, before `dispatch_date` in America/Chicago, or after the environment’s current time; empty `received_by`; invalid condition; barcode or library mismatch; duplicate export without a new version.
- **`export_return_delivery`** — Requires a current return dispatch in `READY_FOR_PICKUP`, a recorded return pickup, and a current `DELIVERED` loan delivery. Badger copies `return_id`, `return_version`, `dispatch_id`, `dispatch_version`, `request_id`, and `request_version` from the return dispatch; derives `delivered_to_library_id` from the original loan dispatch’s lender; and copies `item_barcode` from the return dispatch. The operator supplies `delivered_at`, `received_by`, and `condition`. Effect: exports a `DELIVERED` wire to Ridgeway; custody passes to the lender; the loan becomes locally returned. Refusals: return dispatch `WITHDRAWN`; no return pickup; no current delivered loan; `delivered_at` before return pickup, before `return_date` in America/Chicago, or after current time; barcode or library mismatch; duplicate export without a new version.

**Supporting local capabilities** — Draft chooses names and signatures.

- Record loan pickup and return pickup with timestamp, condition at pickup, actual package count, display location, and local staff or vehicle reference. Preconditions are a current actionable dispatch or return dispatch, no prior pickup, and a pickup date not before `dispatch_date` or `return_date` in America/Chicago. `MISSING` at pickup means no item is present, so no pickup and no delivery; a package-count mismatch is a local exception, not a change to the peer’s `package_count`.
- Prepare a delivery or return-delivery correction: create the next version of the same business ID, set the prior-version link, freeze the fixed keys, and allow correction of `delivered_at`, `received_by`, and `condition`. Export through the same fixed `export_delivery_confirmation` or `export_return_delivery` operation.
- Discard an unsent delivery draft: remove the local draft, consume no wire version, and leave any prior current version unchanged. A discarded draft is absent from the recipient.
- Record custody condition: local observation. If the delivery condition changes, it must be exported as a new delivery version; do not silently mutate an exported wire. If only the pickup condition is corrected, it remains a local audit change.
- Readback: list and get loan dispatches, return dispatches, delivery confirmations, and return deliveries by business ID and optional version. Get without a version returns the current version; get with a version returns that historical version. Lists should show current and historical versions, prior-version links, and all wire values, with local receipt or export timestamps outside the payload. Pagination and local error shapes are Draft’s choice.

5. **State and Rules**

**Currentness and immutability.** Each business ID is a version chain. The highest positive version is current; `prior_*_version` names the immediately preceding version and is null on v1; every later revision transmits all required fields, not only changed fields. Badger stores every received and exported version and never overwrites one. The same ID and version is immutable: an exact duplicate import returns a native error with no write, and the same ID and version with different content is a conflict with no write. A later-arriving lower version is stored for audit but is not current; it never displaces a higher version. A replaced record never becomes current again.

**Custody lifecycle.** The loan chain is: Ridgeway dispatch `READY_FOR_PICKUP`; Badger records pickup, so custody passes from lender to Badger; Badger exports loan delivery `DELIVERED`, so custody passes from Badger to Vernon; Vernon exports return dispatch `READY_FOR_PICKUP`; Badger records return pickup, so custody passes from borrower to Badger; Badger exports return delivery `DELIVERED`, so custody passes from Badger to Ridgeway. The return delivery is terminal for the loan. A route or dispatch is not physical delivery; only the delivery confirmation or return delivery transfers custody.

A cancellation or withdrawal before pickup is a current `CANCELLED` dispatch or `WITHDRAWN` return dispatch; Badger must not pick up or deliver against it, and no custody changes. A cancellation or withdrawal after pickup cannot be honored by exporting a delivery or return delivery against the cancelled record; the item remains in Badger’s custody and must be handled as a local exception or returned to its owner. The shared wires do not define a courier-initiated return, so Draft must not invent a peer wire for this case.

If the item is missing at pickup, Badger records no pickup and no delivery; the item was never in Badger’s custody. If the item is missing at delivery, Badger may export the delivery event with `condition: MISSING`; the consignment was handed off but the item was not present. The receiving library then follows its own lost-or-damaged procedure.

**Preconditions and transitions.** A loan delivery requires a current `READY_FOR_PICKUP` dispatch and a recorded pickup. A return dispatch requires a current `DELIVERED` loan delivery for the same dispatch, request, and barcode. A return delivery requires a current `READY_FOR_PICKUP` return dispatch and a recorded return pickup. Badger does not validate route or request status; it carries the supplied `route_version` and `request_version` references verbatim. It does not decide routing, lender selection, due dates, renewals, or library policy. `delivered_to_library_id` is derived and cannot contradict the dispatch. `item_barcode` must match the source record. The declared workflow models one item barcode per dispatch and one current delivery per loan; partial or multi-item deliveries are not representable in the fixed wire. `package_count` is a dispatch-level count, not a delivery-level count.

**Time and dates.** Wire timestamps are exact ISO 8601 UTC with `Z`; `dispatch_date`, `due_date`, and `return_date` are `YYYY-MM-DD` calendar dates in America/Chicago. Compare a pickup instant to a dispatch or return date by converting it to America/Chicago and taking the calendar date, using the IANA zone including daylight saving time, not a fixed offset. Pickup must not be before the relevant date. Delivery and return delivery must not be before their pickup and must not be after the environment’s current time. Do not add clock skew or a future-event tolerance. A future `dispatch_date` or `due_date` is a legitimate future attribute, not evidence that the event occurred. `due_date` is preserved but not enforced; a late return is still a legal return. A corrected `delivered_at` must satisfy the same ordering as the original; a corrected timestamp earlier than pickup is refused.

**Condition, damage, and missing items.** `condition` is the closed set `GOOD`, `DAMAGED`, `MISSING`. The delivery and return-delivery condition is the condition at handoff; the pickup condition is local evidence. The combination of pickup `GOOD` and delivery `DAMAGED` or `MISSING` is evidence that damage or loss occurred in transit. Wisconsin practice places the incoming check on the receiving library: circulation staff check incoming items for damage or missing parts, and damage that appears to have occurred in transit is reported immediately through the delivery network’s help process; a damage form is inserted in the item ([IFLS Damaged Items Procedure](https://iflsweb.org/knowledge-base/damaged-items-procedure/)). Badger records the condition but does not repair, bill, withdraw, or decide library policy. A later damage discovery is not a silent correction of the delivery condition; only a recording error may be corrected by a new delivery version. A post-delivery damage claim is an exception or dispute. `MISSING` at delivery is a delivery event with a missing item; the receiving library handles it under its lost-in-delivery process. The Wisconsin network’s lost-in-delivery list records barcode, owning library, item format, and notes ([SCLS Lost in Delivery](https://www.scls.info/delivery/laflist.htm)); Badger may mirror those details in a local exception record but must not add them to the fixed wire.

**Corrections and mistaken inputs.** Fixed keys on a delivery or return delivery cannot be corrected. A wrong `item_barcode`, `dispatch_id`, or `request_id` is a producer-side dispatch error: Ridgeway must cancel the dispatch and reissue under a new `dispatch_id`, and Badger refuses to deliver or confirm the inconsistent item. A wrong return barcode requires Vernon to withdraw and reissue the return under the correct dispatch; Badger refuses the mismatch. A wrong `delivered_at` is corrected by a new version of the same delivery or return-delivery ID with the corrected timestamp and prior-version link. A wrong `received_by` is corrected the same way; it is a display label, not a site code. A wrong `condition` is corrected the same way only if it was a recording error. A wrong `delivered_to_library_id` is not correctable because it is derived from the dispatch; a mismatch is refused. If a delivery was associated with the wrong dispatch, Badger cannot fix it by changing the fixed `dispatch_id`; it must retire the erroneous delivery locally and issue a new delivery under the correct dispatch. The shared contract defines no delivery-cancellation wire, so Badger must not send a `CANCELLED` delivery; Draft must choose a local retirement and readback treatment that does not mislead the recipient. An unsent draft is discarded with no wire and no version. A replaced record never becomes current again.

**Refusals and recovery.** Native errors should cover exact duplicate imports, immutable same-version conflicts, unknown predecessor versions, illegal status or transition, missing required fields, bad version or prior-version links, invalid enum values, time-ordering violations, barcode or library mismatches, no current actionable dispatch, no pickup, and no delivered loan for a return. Recovery paths are: re-import a legal later producer version; correct an outbound delivery with a new version; have the producer cancel and reissue a fixed-key-error dispatch or return; or handle post-pickup cancellation, misdelivery, and package discrepancies as local exceptions with readback. A caller assertion cannot contradict a known predecessor event: for example, a delivery cannot precede its pickup, a delivery cannot name a different borrower than the dispatch, and a return cannot precede the loan delivery.

**Source versus simulation.** Sourced business practice: the ILL Code’s responsibility-from-leaving-to-returned principle, Wisconsin’s routing-label and network-membership practice, the IFLS courier preparation rules (routing flag, paging slip inside the item, one loose rubber band, delivery bins), the IFLS damaged-item procedure, and the SCLS lost-in-delivery list. Simulator adaptations: the local pickup record, the status subsets used on Badger’s wires, the version-validation and duplicate rules, the timestamp-ordering rules, the pickup-condition concept, the package-count discrepancy treatment, the absence of a delivery-cancellation wire, and local retirement of a wrong-dispatch delivery. There is no vendor API contract to reproduce.

**Unresolved for Draft.** Draft must choose local tool names and signatures, whether to split outbound wires into draft and export steps, readback and pagination shapes, local error envelopes, and the local retirement treatment for a delivery that cites the wrong dispatch. Draft must also decide how to represent post-pickup cancellation or withdrawal, partial or multi-package handoffs, and the fact that the loan delivery wire does not carry `due_date` or `package_count`; none of these justifies adding fields to the fixed wire. This report recommends that `received_by` be correctable by a new version because it is not a fixed key and the contract’s “missing subjects” repair path implies it, that `MISSING` at pickup mean no pickup, and that `MISSING` at delivery be exported as a qualified delivery event.

6. **Reference Data**

Only VPL-01 and RUL-02 appear on Badger’s custody wires; BCL-03 is Badger’s own reference identity. DLC-01 and LUM-01 are shared reference records but are outside this member’s physical-custody workflows.

| `library_id` | `library_name` | Relevance to Badger |
|---|---|---|
| VPL-01 | Vernon Public Library | Borrower; produces return dispatches; receives loan delivery confirmations. |
| RUL-02 | Ridgeway Library | Lender; produces loan dispatches; receives return deliveries. |
| BCL-03 | Badger Courier | This member; produces delivery confirmations and return deliveries. |
| DLC-01 | Driftless Consortium | Coordinator; not a counterparty on Badger’s wires. |
| LUM-01 | Lumen Content | Digital vendor; outside physical custody. |

| Code or setting | Allowed values | Use |
|---|---|---|
| Dispatch status | `READY_FOR_PICKUP`, `CANCELLED` | Received loan dispatch; `CANCELLED` blocks pickup and delivery. |
| Return-dispatch status | `READY_FOR_PICKUP`, `WITHDRAWN` | Received return dispatch; `WITHDRAWN` blocks pickup and delivery. |
| Delivery status | `DELIVERED` | Both outbound delivery wires; no cancellation status is defined. |
| Condition | `GOOD`, `DAMAGED`, `MISSING` | Delivery and return-delivery handoff condition; pickup uses the local subset `GOOD` or `DAMAGED`. |
| Time zone | `America/Chicago` | Calendar dates on dispatch and return dispatch; compare pickup dates in this zone. |
| Currency | `USD` | No money fields on Badger’s wires; do not add one. |

`format` and `priority` are request or route attributes and are not on Badger’s dispatch or delivery wires; do not add them. The `SUBMITTED`, `ACTIVE`, and `EXPIRED` statuses belong to license records and must not be accepted on custody wires. No item catalog, patron record, or populated dispatch history is seeded. The future IDs in the supplied examples, including `DSP-2026-0088`, `DLV-2026-0201`, `RTN-2026-0063`, and `RDL-2026-0144`, are illustrative and must not be inserted as opening records. Optional local vehicle, driver, or route references are internal dispatch data, not shared site codes and not wire fields.

7. **Response Examples**

No verified source response shape exists. BadgerCourier is not a real product with a public API; the Wisconsin routing-label and delivery-practice pages are procedural business sources, not JSON API documentation. The authoritative wire shapes are the supplied handoff payloads: use the loan-dispatch, return-dispatch, delivery-confirmation, and return-delivery payloads verbatim, with their fixed keys, string-versus-integer types, null prior-version links, and `YYYY-MM-DD` dates. The relevant supplied examples are `DSP-2026-0088`, `DLV-2026-0201`, `RTN-2026-0063`, and `RDL-2026-0144`; they are future illustrations, not opening records. The request, route, license-order, and license-confirmation examples belong to peer members and are not Badger’s wire surface.

Local readback, list, pagination, and error JSON are Draft’s design. They should retain every received and exported wire value, expose all versions and prior-version links, identify the current version by the highest positive version, and distinguish an exact duplicate import error from an immutable same-version conflict and from an illegal transition. Do not invent a vendor response envelope, and do not replace the supplied handoff payloads with a new schema.