1. **Direction**

VernonPublicLibrary is the borrowing-side interlibrary-loan desk for a Wisconsin public library in the Driftless Consortium. It fills the missing borrower seat: it turns local patron requests into versioned consortium wires, records courier delivery, and returns the item through a versioned return dispatch without routing requests or operating the courier’s custody chain.

2. **Overview**

One signed-in operator—the interlibrary-loan librarian at Vernon Public Library (VPL-01)—works two connected workflows. First, the librarian creates a local patron request, exports it to the Driftless Consortium (`export_ill_request` → `import_ill_request`), corrects mutable terms such as `needed_by` or `pickup_location`, or withdraws and reissues it when a fixed identity field was mistyped. Second, the librarian imports Badger Courier’s delivery confirmation (`export_delivery_confirmation` → `import_delivery_confirmation`) and exports a return dispatch (`export_return_dispatch` → `import_return_dispatch`) once the item is ready to go back.

The business basis is Wisconsin public-library ILL practice: WISCAT is the state’s resource-sharing platform, with the Wisconsin Department of Public Instruction coordinating ILL and acting as a clearinghouse ([DPI, Interlibrary Loan and WISCAT](https://dpi.wi.gov/libraries/wiscat-ill)). The behavioral code is the ALA/RUSA *Interlibrary Loan Code for the United States* (2016), especially §§4.2, 4.9, 4.12 and 4.15 ([ALA ILL Code text](https://swift.cvlsites.org/knowledge-base/policies/interlibrary-loan-code-for-the-united-states/)). Patron confidentiality is governed by Wis. Stat. §43.30 ([statute](https://docs.legis.wisconsin.gov/statutes/statutes/43/30); quoted in [Arpin Public Library policy](https://www.arpinpl.org/confidentiality-patron-records)).

No public WISCAT OpenAPI, SDK, or response specification was located. OCLC Tipasa documentation is used only to confirm field semantics—`Need Before` as the date the item is wanted, `Pickup Location` as a display label with an internal registry ID, and patron `ID` distinct from patron name ([OCLC Tipasa request fields](https://help-de.oclc.org/Resource_Sharing/Tipasa/Document_Delivery/Document_Delivery_request_fields)). It is not VPL’s product contract. The versioned JSON wires are the supplied consortium contract, not WISCAT, ISO 10160/10161, or a vendor API.

Scope exclusions: no lender selection or routing, no courier dispatch/custody-chain operation, no consortium queue, no digital-license ordering, no vendor files, no external catalog lookup or live webhook. All dates use America/Chicago; all wire timestamps are ISO 8601 UTC; no money fields are used by this member.

3. **Entities**

**IllRequest** — VPL-owned borrowing request and the request wire sent to DLC-01. One business ID is one request; versions are successive wire states. Required fields are exactly the supplied payload: `request_id` (string), `request_version` (integer), `requesting_library_id` (string; VPL-01), `requesting_library_name` (string), `pickup_location` (display label string), `patron_token` (opaque string), `title_id` (bibliographic identifier string; the example is an OCLC number), `title`, `author`, `format` (`BOOK|DVD|SCORE|MAP|KIT`), `needed_by` (`YYYY-MM-DD` in America/Chicago), `status`, and `prior_request_version` (integer or null).

The supplied contract fixes `request_id`, `requesting_library_id`, `patron_token`, and `title_id` under correction. `needed_by`, `pickup_location`, and `status` are mutable through a new version. The contract does not declare `title`, `author`, or `format` immutable, but a mistyped `title_id` is handled by withdrawal and reissue under a new `request_id`, not by editing identity in place. Draft should not add fixed fields beyond the supplied contract.

**Request draft** — local, unsent working record. It is editable and discardable without any wire effect. It is not visible to DLC-01 and has no business version. Once exported, changes require a new request version or a withdrawal/reissue.

**DeliveryConfirmation** — Badger Courier-owned record imported by VPL. Fields are exactly: `delivery_id`, `delivery_version`, `dispatch_id`, `dispatch_version`, `request_id`, `request_version`, `delivered_to_library_id`, `delivered_at` (ISO 8601 UTC), `received_by` (display label), `item_barcode` (string; no length or checksum rule is supplied), `condition` (`GOOD|DAMAGED|MISSING`), `status` (`DELIVERED`), and `prior_delivery_version` (integer or null). VPL preserves every received version; the highest `delivery_version` is current. VPL does not edit this record.

**ReturnDispatch** — VPL-owned return wire sent to Badger Courier. Fields are exactly: `return_id`, `return_version`, `dispatch_id`, `dispatch_version`, `request_id`, `request_version`, `item_barcode`, `returned_by_library_id` (VPL-01), `return_date` (`YYYY-MM-DD` in America/Chicago), `package_count` (positive integer), `status`, and `prior_return_version` (integer or null). The supplied contract fixes `return_id`, `dispatch_id`, `request_id`, and `item_barcode`. `return_date`, `package_count`, and `status` are mutable through a new version. `returned_by_library_id` is not listed as fixed, but a correction must not assert a different returning library.

**PatronToken** — VPL-local opaque token, e.g. `PT-7F3A`. It maps internally to a local patron account; the name and contact details are not on the request, delivery, or return wires. ALA §4.2 specifically discourages putting a user’s name on a request and recommends identification numbers or codes instead. Wis. Stat. §43.30(1m) restricts disclosure of records indicating who borrowed or used library materials except to authorized library staff, the patron, qualifying parents/guardians, other libraries for borrowing under the statutory conditions, or by court order. A token therefore must not be reused for a different patron.

**Local due-date term** — the delivery confirmation carries no `due_date`, and VPL does not import Ridgeway’s loan dispatch. The due date must be captured locally from the lender’s item slip/band. It is a local loan-term attribute, not a new wire field. The ALA Code defines the due date as the date by which the item is due to be checked in at the requesting library for return to the supplier (§4.12). Do not derive it from `needed_by`; `needed_by` is the patron’s desired receipt date, not the loan due date.

4. **Tools**

**Fixed handoff operations.** These names and `payload_path: []` are fixed by the shared contract and must not be renamed or extended.

- **`export_ill_request`** — VPL → DLC-01 (`import_ill_request`). Produces the complete request wire. First export: `request_version: 1`, `status: "PENDING"`, `prior_request_version: null`. A correction: next sequential version, all required fields (not only changed ones), `prior_request_version` naming the immediately preceding version, fixed fields unchanged. A withdrawal: next version with `status: "WITHDRAWN"` and the prior-version link. The same operation is the only request-wire producer; there is no separate correction endpoint. Refuse a correction that changes a fixed field, a version that is not the next current version, or a withdrawal of an already-withdrawn request. A mistyped `title_id` or `patron_token` is not corrected here; the request must be withdrawn and a new `request_id` issued.
- **`export_return_dispatch`** — VPL → Badger Courier (`import_return_dispatch`). Produces the complete return wire. First export: `return_version: 1`, `status: "READY_FOR_PICKUP"`, `prior_return_version: null`. Later corrections/cancellations use the same `return_id` with the next version and prior-version link. The export is notification to the courier; it is not itself proof of physical pickup or custody transfer.
- **`import_delivery_confirmation`** — Badger Courier → VPL (`export_delivery_confirmation`). Accepts the complete delivery wire. An exact duplicate import must return a native error and write nothing. A higher version of the same `delivery_id` becomes current; a later-arriving lower version is retained but is not current. The importer must not rewrite the peer’s values or create a return automatically.

**Supporting local operations (Draft chooses names/signatures):**

- **Create/update request draft** — captures `patron_token`, `title_id`, `title`, `author`, `format`, `needed_by`, and `pickup_location`. Validate the token is active and known locally; validate `format` against the closed enum; validate `needed_by` as a calendar date. No external catalog lookup or WISCAT/OCLC resolution is required.
- **Discard request draft** — removes an unsent local draft only; no wire, no withdrawal, no version.
- **Prepare request withdrawal** — creates the next request version with `status: "WITHDRAWN"` and the prior link. Withdrawal is terminal for that `request_id`; it must not later be exported as `PENDING` again. If a current delivery already exists, use the return workflow rather than pretending the request never arrived.
- **Reissue after fixed-field error** — after withdrawing the old request, create a fresh request with a new `request_id`, `request_version: 1`, `prior_request_version: null`, and the corrected `title_id` or `patron_token`. Never reuse the old request ID for a different patron or title identity.
- **Create/update return-dispatch draft** — permitted only after a current `DELIVERED` delivery for the request. The `item_barcode` must match that delivery; `returned_by_library_id` is VPL-01; `return_date` is an America/Chicago calendar date; `package_count` is a positive integer. Default status is `READY_FOR_PICKUP`. No wire is produced until export.
- **Correct return dispatch** — new version of the same `return_id`, all fields, prior-version link. Fixed fields unchanged. Correct `return_date` or `package_count` this way. A changed `item_barcode` is a new physical handoff and cannot be a correction of the same `return_id`; cancel the return and issue a new `return_id` with the correct barcode.
- **Cancel return dispatch** — new version with `status: "CANCELLED"`. The shared contract provides no courier pickup acknowledgment to VPL, so an exported cancellation is only a record-level cancellation; it cannot prove the courier did not pick up the item. Draft should either restrict cancellation to unsent drafts or state this limitation explicitly. This is an unresolved local-policy point.
- **Maintain patron token** — create/deactivate a local opaque token and keep its local patron mapping private. Refuse duplicate token values and reuse for another patron. A token is not a shared site code and must not appear on courier wires.
- **Readback** — list/get requests with all versions, delivery confirmations, return dispatches, and local tokens. Lookup by `request_id`, `delivery_id`, or `return_id` must retain every received wire value and distinguish current from historical versions. Local database IDs may differ from business IDs. Shared readback uses the token, not the patron’s name.

5. **State & Rules**

**Opening state.** At `2026-08-24T14:00:00Z`, VPL holds the supplied opening request `ILL-2026-0042` v1: `requesting_library_id` VPL-01, `pickup_location` Main Circulation, `patron_token` PT-7F3A, `title_id` OCLC-8842117, `title` The Driftless Reader, `author` Maya Kessler, `format` BOOK, `needed_by` 2026-10-15, `status` PENDING, `prior_request_version` null. It has been exported to DLC-01. DLC holds it inbound and has not routed it. No route, loan dispatch, delivery confirmation, return dispatch, return delivery, license order, or license confirmation exists. Do not seed the illustrative future records `DLV-2026-0201`, `RTN-2026-0063`, or `RDL-2026-0144`; they are future examples, not opening events.

**Version and currentness.** Each business ID has a positive integer version starting at 1; the highest version is current. A later-arriving lower version is preserved but is not current. `prior_*_version` names the immediately preceding version of the same business ID and is null on v1. Later revisions carry all required fields, not only changed fields. A replaced version never becomes current again. A withdrawal is terminal for that request ID; a reissue uses a new request ID. Exact duplicate imports are errors without writes; a successful no-op acknowledgment is not a substitute for that error.

**Request lifecycle.** Local draft → exported `PENDING` → optionally `WITHDRAWN`, or delivery receipt → return workflow. VPL does not produce `ROUTED` or `READY_FOR_PICKUP` request states; it does not know DLC’s routing decision until a later peer record says so, and it receives no route record. An imported delivery is authoritative for physical receipt, but it does not silently rewrite the exported request wire. If Draft exposes a local derived state such as “awaiting delivery,” “received,” or “return dispatched,” it must not claim a route or dispatch state VPL never received.

**Corrections and mistaken inputs.** `needed_by` and `pickup_location` are corrected by a new request version with the prior link. A mistyped `title_id` or `patron_token` requires withdrawal and a new `request_id`. An unsent draft can simply be edited or discarded. A mistyped `return_date` or `package_count` is corrected by a new return version with the prior link. A mistyped `item_barcode` on a return cannot be corrected in place; cancel the return and issue a new `return_id`. A mistyped `delivered_at` is Badger’s correction: a new version of the same `delivery_id` with the corrected UTC timestamp and prior-version link. VPL must accept that later version and must not edit the peer record itself.

**Delivery import and return eligibility.** A return may be dispatched only after a current `DELIVERED` delivery for the request, with the same `item_barcode` and `returned_by_library_id` VPL-01. The delivery may reference an older `request_version` than VPL’s current request version, because that is the version the courier’s dispatch was based on; do not reject it solely for that reason. VPL cannot verify Badger’s internal prerequisite that the courier delivered against a current `READY_FOR_PICKUP` dispatch, because VPL holds no dispatch record. Accept a legal Badger wire for a known VPL request. If a delivery arrives after a withdrawal, record it and use the return path; do not reopen the withdrawn request.

**Due date and physical responsibility.** ALA §4.9 makes the requesting library responsible for borrowed material from the time it leaves the supplier until it is returned to and received by the supplier, and §4.12 requires honoring the supplier’s due date. Because the delivery wire has no due date, VPL must capture it locally from the lender’s paperwork. A later correction to Ridgeway’s dispatch due date is invisible to VPL; do not invent a due-date wire or infer one from `needed_by`. ALA §4.15 requires packaging that prevents damage or loss; `package_count` records the number of packages but is not a condition field.

**Return dispatch semantics.** `export_return_dispatch` is not custody transfer. Physical custody passes from borrower to courier at return pickup under the shared facts, but VPL receives no pickup acknowledgment and no return-delivery record. VPL therefore cannot confirm that Ridgeway received the item; local status should say “return dispatched,” not “returned to lender.” The return dispatch has no `condition` field; condition on the return leg belongs to Badger’s return delivery, which VPL does not see. Do not add a condition field to the return dispatch.

**Reference versions.** A return dispatch carries `dispatch_id`/`dispatch_version` and `request_id`/`request_version`. VPL knows only the versions present on the delivery it received. Which request version a return should carry when the request was corrected after delivery is not specified by the supplied contract. Draft should use the version referenced by the delivery/dispatch being returned, preserve it, and document the choice rather than silently substituting the latest request version. The same caution applies to a later Ridgeway dispatch correction that VPL never received.

**Privacy.** The request wire carries only `patron_token`, never a name or contact detail. Delivery and return wires carry no patron token. Local token resolution is operator-only. Do not expose patron identity in shared readback, list output, or courier-facing records. This implements ALA §4.2 and Wis. Stat. §43.30(1m).

**Peer corrections.** VPL cannot correct DLC route records, Ridgeway dispatch records, or Badger delivery records. It may accept a higher version of a delivery from Badger and retain all versions. Local edits never silently change peer records. A delivery correction that arrives after a return dispatch may require operator review; the contract does not give VPL a tool to retract a courier event.

**Clarification, not a blocking conflict.** The responsibility line says VPL “does not route requests or take custody,” while the shared custody facts say custody passes to the borrower at delivery confirmation and from the borrower at return pickup. Read together, VPL records receipt and return handoff but does not operate or assert the courier’s transit custody chain. The software does not itself take custody; the library does. No wire or workflow in this report asks VPL to route or to act as courier.

6. **Reference Data**

| Code | Name | Role for VPL |
|---|---|---|
| DLC-01 | Driftless Consortium | Recipient of `export_ill_request`; router and license orderer. VPL does not hold its queue. |
| VPL-01 | Vernon Public Library | This operator; `requesting_library_id` and `returned_by_library_id`. |
| RUL-02 | Ridgeway Library | Potential lender; not on VPL’s request wire and not a VPL tool target. |
| BCL-03 | Badger Courier | Producer of delivery confirmations; recipient of VPL return dispatches. |
| LUM-01 | Lumen Content | Digital-content vendor; out of scope for VPL. |

| Local pickup label | Status |
|---|---|
| Main Circulation | Evidenced by the opening request; local display label, not a shared site code. |
| Other VPL service points | Local configuration only; do not validate against a shared site catalog. |

| Vocabulary | Values used or relevant |
|---|---|
| `format` | `BOOK`, `DVD`, `SCORE`, `MAP`, `KIT` |
| Request/return `status` | `PENDING`, `WITHDRAWN`, `READY_FOR_PICKUP`, `DELIVERED`, `RETURNED`, `CANCELLED`; `ROUTED`, `SUBMITTED`, `ACTIVE`, `EXPIRED` belong to other members’ wires and are not produced by VPL. |
| `condition` | `GOOD`, `DAMAGED`, `MISSING` (delivery confirmation only). |
| `priority` | `STANDARD`, `RUSH` (route metadata; VPL does not produce it and must not add it to the request wire). |

`PT-7F3A` is the local patron token on the opening request, not a reference code. It must resolve only inside VPL’s patron-token registry and must not be reused for another patron. No other patron tokens, due dates, or item barcodes are fixed by the opening facts; future values in the supplied examples are illustrative and must be created through the normal workflow at the proper time.

7. **Response Examples**

No verified source response shape is available. Targeted search found no public WISCAT/OpenAPI/SDK or courier API specification; WISCAT’s deployment version and API are not publicly documented, and Badger Courier and the consortium wires are fictional. Therefore this report does not reproduce a vendor response envelope, pagination shape, or error JSON, and Draft must not attribute one to WISCAT or OCLC.

The only fixed wire shapes are the supplied handoff payloads, including the opening `ILL-2026-0042` v1 and the future illustrative route, dispatch, delivery, return, return-delivery, and license examples. Refer to those payloads directly; do not copy their future events into opening state. `export_ill_request`, `export_return_dispatch`, and `import_delivery_confirmation` all use `payload_path: []`, so the entire payload is the wire.

Draft owns the local readback/list/error JSON. It must preserve every received wire value and version history, distinguish current from historical versions, and keep local audit/routing metadata outside the shared payload. The OCLC Tipasa page documents UI field labels and meanings, not an API response, so it is field evidence only—not a response example.