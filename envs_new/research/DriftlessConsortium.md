1. **Direction**

DriftlessConsortium is the consortium resource-sharing coordinator’s system for the 2026-27 Driftless resource-sharing year. It fills the coordination gap between a member library’s local ILL request and a lender’s dispatch queue, and between the consortium’s digital-package purchase and Lumen Content’s license confirmation, while holding neither physical items nor vendor files.

2. **Overview**

One signed-in operator, the consortium resource-sharing coordinator, works two connected workstreams from one console: (a) import Vernon Public Library’s versioned ILL request, select Ridgeway Library as lender, export a versioned route, and correct or withdraw that route as the request changes; and (b) draft and export a versioned license order for `PKG-DRIFTLESS-2026` to Lumen Content, then import Lumen’s versioned license confirmation.

The ILL vocabulary and transitions are grounded in ISO 18626:2021 and Project ReShare’s returnables model. The ALA RUSA *Interlibrary Loan Code for the United States with Explanatory Text* (2023) supplies the resource-sharing principles; Wisconsin’s 2021 ILL guidelines supply the service expectation; and Wis. Stat. § 43.30(1m) governs patron-identifying library records. Digital licensing follows real consortium practice (WiLS/WPLC, BC ELN) and ONIX-PL license expression.

No public API specification exists for this fictional consortium or for Lumen Content. The license order/confirmation JSON is therefore a simulator adaptation, not a Lumen endpoint; the supplied handoff contract is the authoritative wire. Scope exclusions: physical custody, dispatch/delivery/return, item barcodes, loan due dates, condition/seals, patron records beyond an opaque token, vendor file storage, usage statistics, member authentication, and other libraries’ catalogs.

3. **Entities**

The shared contract fixes names, types, units and identity rules. Local database IDs, audit metadata and UI layout are Draft’s.

**ILL request** — Vernon Public Library’s record; the consortium holds a read-only imported copy. It is the authority for title/format/deadline and for the patron token. Versions are per `request_id`.

| Field | Type | Contract |
|---|---|---|
| `request_id` | string | Business key; fixed under correction. |
| `request_version` | integer | Positive; highest version current. |
| `requesting_library_id` | string | Fixed; `VPL-01` in the opening record. |
| `requesting_library_name` | string | Display value; preserve the received wire value. |
| `pickup_location` | string | Display label such as `Main Circulation`; **not** a shared site code and not a route field. |
| `patron_token` | string | Opaque patron token; fixed under correction; never forwarded on the route. |
| `title_id` | string | Fixed; `OCLC-8842117` in the opening record. |
| `title`, `author` | string | Bibliographic display values; carried into the route. |
| `format` | enum | `BOOK`, `DVD`, `SCORE`, `MAP`, `KIT`. |
| `needed_by` | date | `YYYY-MM-DD` in `America/Chicago`; patron deadline. |
| `status` | enum | `PENDING` is routable; `WITHDRAWN` and `CANCELLED` are terminal for this record. |
| `prior_request_version` | integer or null | Null on v1; otherwise the immediately preceding request version. |

The consortium must not rewrite the received request `status` to `ROUTED` when it routes. `ROUTED` is the route’s status, not the request’s.

**Route** — the consortium’s record and its only ILL export. It authorizes Ridgeway Library to create a dispatch, but it is not a dispatch and carries no custody.

| Field | Type | Contract |
|---|---|---|
| `route_id` | string | Business key; fixed under correction. |
| `route_version` | integer | Positive; highest version current. |
| `request_id`, `request_version` | string, integer | Authority link to the exact current request version used at export. |
| `lender_library_id` | string | Fixed; `RUL-02` in the declared scenario. |
| `lender_library_name` | string | `Ridgeway Library`; copied from the member directory when composing the route. |
| `borrower_library_id` | string | Fixed; normally the request’s `requesting_library_id`. |
| `borrower_library_name` | string | Copied from the current request display value. |
| `title_id`, `title`, `author`, `format` | string / enum | Copied from the current request; do not let the operator override them. |
| `priority` | enum | `STANDARD` or `RUSH`; default `STANDARD`. |
| `needed_by` | date | Copied from the current request. |
| `status` | enum | `ROUTED` when active; `WITHDRAWN` or `CANCELLED` when terminal. |
| `prior_route_version` | integer or null | Null on v1; otherwise the immediately preceding route version. |

No `item_barcode`, `due_date`, `package_count`, `condition`, custody timestamp or `received_by` belongs on this record. Those are Ridgeway/Badger/Vernon fields. A route is not physical delivery.

**License order** — the consortium’s purchase request to Lumen Content; the only license record the consortium exports. It contains package and commercial terms, not patron or title-level data.

| Field | Type | Contract |
|---|---|---|
| `license_order_id` | string | Business key; fixed under correction. |
| `license_order_version` | integer | Positive; highest version current. |
| `consortium_id` | string | Fixed; `DLC-01`. |
| `package_code` | string | Fixed under correction; `PKG-DRIFTLESS-2026` in the package offer. A different package needs a new `license_order_id`. |
| `title_count` | integer | Count of titles; positive integer. |
| `term_start`, `term_end` | date | `YYYY-MM-DD` in `America/Chicago`; start before end. |
| `annual_fee` | decimal | USD amount; no per-title calculation is defined. |
| `currency` | string | `USD`. |
| `status` | enum | `SUBMITTED` when active/confirmable; `CANCELLED` terminal. |
| `prior_license_order_version` | integer or null | Null on v1; otherwise the immediately preceding order version. |

**License** — Lumen Content’s confirmation, amendment or cancellation; read-only evidence in the consortium. The consortium holds the access URL and terms, not the vendor’s files.

| Field | Type | Contract |
|---|---|---|
| `license_id` | string | Business key; fixed under correction. |
| `license_version` | integer | Positive; highest version current. |
| `license_order_id`, `license_order_version` | string, integer | Authority link to the current `SUBMITTED` order version. |
| `consortium_id` | string | Fixed; `DLC-01`. |
| `package_code` | string | Fixed; must match the order. |
| `access_url` | string | Vendor access URL; preserve exactly. |
| `term_start`, `term_end` | date | Granted term in `America/Chicago`; do not overwrite from the order. |
| `authorized_copies` | integer | Granted integer count; do not assume it equals `title_count`. |
| `status` | enum | `ACTIVE`; `EXPIRED` or `CANCELLED` terminal. |
| `prior_license_version` | integer or null | Null on v1; otherwise the immediately preceding license version. |

Unsent route drafts and license-order drafts are local UI state: no shared business ID, no version, and no peer-visible record until export. Discarding one emits no wire.

4. **Tools**

No verified public API exists for the consortium or Lumen Content. The following are workflow capabilities; source-standard actions are noted where they illuminate the workflow, not claimed as this simulator’s endpoints. Draft may rename or merge them.

**Inbound ILL queue**

- **`import_ill_request`** — receives the exact VPL→DLC handoff payload. It stores the version, preserves every wire value, and does not auto-create a route. It refuses an exact duplicate, a same-version/different-payload conflict, a changed fixed field (`request_id`, `requesting_library_id`, `patron_token`, `title_id`), an invalid `prior_request_version`, or an invalid enum/type/date. A legal later version becomes current; a later-arriving lower version is retained as historical but not current.
- **`list_ill_requests` / `get_ill_request`** — readback by documented lookup arguments such as `request_id`, status and requesting library. `get_ill_request` returns the current record and all received versions, including lower later-arriving versions. There is no patron-name or patron-token search. The full received wire values remain visible to the authorized operator.

**Route preparation and export**

- **`prepare_route` or `save_route_draft`** — selects a current request, lender and priority and previews the route that would be exported. It writes no peer-visible record. The operator chooses `lender_library_id` and `priority`; all request-derived fields come from the current request version.
- **`export_routed_request`** — produces the exact DLC→RUL handoff. For a first export it allocates a new `route_id`, sets `route_version` to 1, `status` to `ROUTED`, `prior_route_version` to null, and copies the current request’s `request_id`, `request_version`, borrower identity, bibliographic values, `format` and `needed_by`. For a correction it keeps the same `route_id`, increments the version, links the immediately preceding route version, and re-transmits all required fields. It refuses a request that is not current or not `PENDING`, a `needed_by` already past in `America/Chicago`, a lender that is not an eligible member, a lender equal to the borrower, a format the lender’s policy does not cover, or a second active route for the same request.
- **`withdraw_route` / `cancel_route`** — creates a new version of the same route with a terminal status and prior-version link. A request that becomes `WITHDRAWN` produces a `WITHDRAWN` route; a request that becomes `CANCELLED` produces a `CANCELLED` route. A consortium-side retraction of a still-active route also uses `WITHDRAWN` and permits a new `route_id` if the request remains active. The terminal route is never reactivated. This action does not reverse custody already taken; it only prevents a future dispatch against a current `ROUTED` route.

ReShare’s requester-side states—supplier identified, request sent, cancel pending, cancelled, end of rota—are useful analogues, but the corresponding supplier actions (“will supply”, “mark shipped”, “complete request”) belong to Ridgeway and are out of scope here. The consortium does not send ISO 18626 supplying-agency messages.

**License ordering**

- **`save_license_order_draft`** — starts from the package offer, shows `package_code`, `title_count`, `term_start`, `term_end`, `annual_fee` and `currency`, and previews the order. It writes no peer-visible record. Discard is a valid recovery path.
- **`export_license_order`** — produces the exact DLC→LUM handoff. A first export allocates `license_order_id`, sets version 1, `status` `SUBMITTED`, prior null. A correction keeps the same ID, increments the version, links the prior order version, and re-transmits all fields; `package_code` and `consortium_id` cannot change. It refuses an invalid term window, non-positive count/fee, unsupported currency, a package mismatch, or a correction after an `ACTIVE` license confirmation already references that order version.
- **`cancel_license_order`** — writes a new version of the same order with `status` `CANCELLED`, prior link, and no further confirmation expected. It is available only while no `ACTIVE` license confirmation references the current order. A cancelled order is terminal; a new order needs a new `license_order_id`.
- **`import_license_confirmation`** — receives the exact LUM→DLC handoff. It verifies that the referenced order exists, is current, has `status` `SUBMITTED`, and that `license_order_version` equals the current order version; it verifies matching `consortium_id` and `package_code`. It stores v1 with null prior or a later version with the immediate prior link. It refuses an exact duplicate, a same-version/different-payload conflict, a stale order-version reference, a cancelled/non-current order, a second new `license_id` against an already-confirmed order version, or an invalid status/type/date. A later lower version is retained but not current.

**Readback and reference data**

- **`list_license_orders` / `get_license_order`; `list_license_confirmations` / `get_license_confirmation`** — current record plus all received versions, including historical lower versions. Lookup by `license_order_id` or `license_id`; the confirmation readback shows the order version it relies on.
- **`list_reference_data`** — returns the member/vendor directory, the lender policy row, package defaults and the shared closed vocabularies. It does not create business records.

ONIX-PL is a license-expression standard, not an order API; the order/confirmation envelope is local. The consortium’s license workflow is grounded in the real practice of consortia negotiating and administering digital licenses on behalf of members, not in a published Lumen API.

5. **State & Rules**

**5.1 Opening state and currentness** *(shared contract; not a vendor rule)*

At `2026-08-24T14:00:00Z` the only business record is `ILL-2026-0042` version 1, `PENDING`, with the exact supplied values. No route, dispatch, delivery, return, license order or license exists. The future IDs in the handoff examples—`RTE-2026-0117`, `DSP-2026-0088`, `DLV-2026-0201`, `RTN-2026-0063`, `RDL-2026-0144`, `LIC-2026-0031`, `LCN-2026-0087`—are illustrative and must not be seeded as opening records.

Currentness is per business ID: the highest version is current; a later-arriving lower version is stored and visible historical but is not current. An exact duplicate import is a native error with no write. A same-version/different-payload import is a version conflict and is refused. A later version must carry the immediately preceding version in its `prior_*` link and all required fields, not only changed fields. Fixed fields cannot change within a business ID. Version counters are independent across records: a first route may reference request version 2, and a first license may reference order version 2, if that is the current upstream version at export.

Terminal statuses are monotonic. Once a request, route, order or license reaches `WITHDRAWN`, `CANCELLED` or `EXPIRED`, a later version cannot restore an active state; use a new business ID. A replaced record never becomes current again.

**5.2 ILL routing lifecycle** *(sourced vocabulary; simulator routing policy)*

The source standards describe a request/supply chain, not a sale. ISO 18626’s supplying-agency message uses statuses such as `RequestReceived`, `ExpectToSupply`, `WillSupply`, `Loaned`, `Overdue`, `Recalled`, `RetryPossible`, `Unfilled`, `CopyCompleted`, `LoanCompleted`, `CompletedWithoutReturn` and `Cancelled`, with `DueDate` and `ItemId` among its fields ([Danish ISO 18626 profile, §3.5](https://biblstandard.dk/ill/dk/docs/Danish_ISO_18626_profile_for_ILL_transactions.htm)). Project ReShare’s returnables model similarly distinguishes supplier identified, request sent, expects to supply, shipped, in local circulation, returned, complete, cancel pending, cancelled and end of rota ([ReShare Returnables](https://openlibraryfoundation.atlassian.net/wiki/spaces/PR/pages/3197599751/Returnables)). The ALA RUSA ILL Code establishes the cooperative principles behind those transactions ([ALA RUSA, 2023](https://www.ala.org/rusa/interlibrary-loan-code-united-states-explanatory-text)).

The consortium occupies the requester-side supplier-identification/request-sent step. It does not ship, receive, check in, recall or assess overdue items. A route may be exported only when:

- the request is current and `PENDING`;
- the request’s `needed_by` has not already passed in `America/Chicago`;
- the lender is an active member other than the borrower;
- the lender’s local policy covers the request’s `format`.

The operator chooses the lender and `priority` (default `STANDARD`). The route copies the request’s `request_id`, `request_version`, borrower identity, `title_id`, `title`, `author`, `format` and `needed_by`. The operator cannot override those values, and cannot add `item_barcode`, `due_date`, `package_count`, `condition` or custody fields.

A route is one-to-one with the selected lender. The first route for a request gets a new `route_id`, version 1, `status` `ROUTED`, prior null. If the request later advances—for example, `needed_by` changes from `2026-10-15` to `2026-10-22`—the route must be re-exported as a new version of the same `route_id`, with the current `request_version` and a prior-route link, before it is treated as the current authority. If the request changes a fixed field such as `title_id` or `patron_token`, the consortium must refuse the correction; VPL must withdraw the request and reissue under a new `request_id`. The old route, if any, is withdrawn.

A request that becomes `WITHDRAWN` or `CANCELLED` produces a new terminal route version. If the route had already been exported, the cancellation prevents a *future* dispatch against a current `ROUTED` route; it does not unwind custody that has already passed, and the consortium has no dispatch/delivery record with which to reverse it. If the operator selected the wrong lender, `lender_library_id` is fixed: withdraw the route and issue a new `route_id`; do not edit the lender on the existing route. This mirrors the shared rule that a mistyped `item_barcode` is corrected by cancelling the dispatch and reissuing under a new `dispatch_id`.

The declared handoffs contain **no Ridgeway→DLC unfilled/decline response**, no holdings/availability feed, and no dispatch/delivery/return to the consortium. Therefore this member cannot model a next-lender rota, an `Unfilled` outcome, or an `End of rota` transition from local assertion. Route export is the end of this member’s ILL write path; due dates and custody belong to Ridgeway/Badger/Vernon. Do not invent a lender response or seed a dispatch.

Wisconsin’s 2021 ILL guidelines describe a timely lender response, usually within four working days ([Wisconsin DPI, 2021](https://dpi.wi.gov/media/55521/download?inline)). That is a service expectation, not an automatic state transition: this system does not auto-cancel or auto-expire on the fifth day. Commercial systems do age requests against the Need Before date ([OCLC WorldShare ILL request aging](https://help-de.oclc.org/Resource_Sharing/WorldShare_Interlibrary_Loan/Reference/Request_Aging)); this simulator treats `needed_by` as a routing deadline but leaves the terminal action to the operator.

**5.3 License order and confirmation lifecycle** *(consortium practice; simulator envelope)*

Real consortia negotiate and administer digital licenses on behalf of members: WiLS serves as project manager for the Wisconsin Public Library Consortium’s digital library ([WPLC](https://wplc.info/about/)), and BC ELN negotiates license terms on behalf of partner libraries, with offers and renewals handled through its licensing system ([BC ELN](https://www.bceln.ca/licensed-resources/licences-terms/export)). ONIX-PL is the standard for encoding license content, including authorized users and permitted uses ([NISO](https://www.niso.org/niso-io/2014/12/onix-publications-licenses)). Lumen Content’s exact order/confirmation API is not public; the JSON envelope here is a local commercial adaptation.

An order starts as an unsent draft from the package offer. The operator may adjust `title_count`, `term_start`, `term_end` and `annual_fee` before export, provided the term start precedes the end, counts are positive integers, and currency is `USD`. There is no per-title price formula: `annual_fee` is an entered decimal, and `authorized_copies` is a granted count, not necessarily equal to `title_count`.

On export, the first order gets a new `license_order_id`, version 1, `status` `SUBMITTED`, prior null. A correction keeps the same ID, increments the version, links the immediately preceding order version, and re-transmits all fields; `package_code` and `consortium_id` are fixed. A correction or cancellation is refused once an `ACTIVE` license confirmation references that order version. At that point, changes must arrive as a new license version from Lumen (an amendment or cancellation), or the consortium must place a new order for a different package. This guard keeps the authority chain from pointing a current license at a superseded order.

Lumen confirms only against a current `SUBMITTED` order. The confirmation must reference the current order version; its `license_order_id`, `consortium_id` and `package_code` must match. A first confirmation creates a new `license_id`, version 1, prior null. Later amendments or cancellations use the same `license_id`, increment the version, link the immediately preceding license version, and re-transmit all fields. The granted `term_start`, `term_end`, `access_url` and `authorized_copies` are preserved from Lumen; do not overwrite them from the order merely because they differ. `ACTIVE` is valid even when `term_start` is in the future—the supplied example’s term begins `2026-09-01`, after the opening instant. The license does not become `EXPIRED` automatically at `term_end`; only a Lumen `EXPIRED` version changes the status. Readback may show a derived “in term” indicator, but must not rewrite the received status.

The consortium does not hold vendor files. It stores `access_url` and the granted terms as evidence; it does not provision access, host content, authenticate member users, or download files.

**5.4 Patron privacy** *(sourced confidentiality; simulator implementation)*

Wis. Stat. § 43.30(1m) protects records of a library supported in whole or in part by public funds that indicate the identity of an individual who borrows or uses the library’s documents, materials, resources or services; disclosure is limited to court order, persons acting within the scope of library administration, persons authorized by the individual, custodial parents, libraries under the statute, and law enforcement under the statute ([Wis. Stat. § 43.30(1m)](https://codes.findlaw.com/wi/cultural-institutions-ch-42-to-44/wi-st-43-30/)). ILL records are within that confidentiality principle.

Accordingly, `patron_token` is an opaque token, not a name or contact record. The consortium does not maintain patron profiles, does not offer lookup by patron token or patron name, and does not add a patron field to the route. The route payload has no patron key. Readback is for the authorized operator; request data is not exported to Lumen, and the license order contains no patron or title-level data.

**5.5 Time and dates** *(shared contract)*

Wire calendar dates are `YYYY-MM-DD` in `America/Chicago`; any wire timestamps are ISO 8601 UTC. The opening instant is exactly `2026-08-24T14:00:00Z`. There is no clock skew and no future-event tolerance: a future `needed_by` or future license term start is a legitimate future attribute, not an event to process early. The opening `needed_by` is `2026-10-15`; the package term is `2026-09-01` through `2027-08-31`. The selected wires contain no event timestamp or subject field; local `received_at`/`exported_at` audit metadata stays outside the payload.

**5.6 Refusals, corrections and recovery**

- Unknown or non-current request/order/license identifiers, or a stale upstream version, are refused without writing.
- A fixed-field change, a bad prior-version link, an exact duplicate import, a same-version/different-payload conflict, or an invalid type/date/enum/money value is refused without writing.
- A route cannot be exported for a terminal request, a passed `needed_by`, an ineligible lender, a format the lender does not cover, or a second active route for the same request.
- An order cannot be exported with an invalid term, non-positive count/fee, unsupported currency, or changed `package_code`; it cannot be corrected or cancelled after an `ACTIVE` confirmation references that version.
- A license confirmation against a non-current, non-`SUBMITTED` order version is refused. A terminal route/order/license cannot be reactivated; use a new business ID.
- Recovery paths: discard an unsent draft; withdraw a route and issue a new `route_id` for a wrong lender; cancel an unconfirmed order and issue a new `license_order_id` for a wrong package; withdraw and reissue a request for a wrong `title_id` or `patron_token`; accept a new Lumen license version for a post-confirmation amendment or cancellation.

**5.7 Conflict check and limitations**

No material contract conflict was found. The shared status enum is global; `READY_FOR_PICKUP`, `DELIVERED` and `RETURNED` are downstream dispatch/delivery statuses and are not route or request statuses in this member. The one true external gap is that the supplied handoffs declare no lender response or holdings feed, so a next-lender rota and an `Unfilled` outcome cannot be modeled here without inventing a peer message. The other gap is the absence of a public Lumen API; the license envelope remains a simulator adaptation, not a vendor contract.

6. **Reference Data**

**Directory parties** — needed by routing (lender/borrower identity) and licensing (consortium/vendor identity). These are directory records, not wire-created business records.

| Party ID | Name | Role | Usable as lender? | Notes |
|---|---|---|---|---|
| `DLC-01` | Driftless Consortium | Coordinator / licensee | No | Holds no physical items or vendor files. |
| `VPL-01` | Vernon Public Library | Borrower / requester | No | Owns patron tokens and the pickup display label. |
| `RUL-02` | Ridgeway Library | Lender | Yes | Receives routed requests and creates dispatches locally. |
| `BCL-03` | Badger Courier | Courier | No | Out of scope for this member; no custody records here. |
| `LUM-01` | Lumen Content | Digital-content vendor | No | Confirms licenses; no files held by the consortium. |

**Lender policy** — needed to decide whether a route is eligible. This is the declared scenario, not a closed universe of libraries; only the DLC→RUL lender handoff is declared.

| Library ID | Returnable lending | Formats | Default priority |
|---|---|---|---|
| `RUL-02` | Yes | `BOOK` | `STANDARD` |

No item-level holdings or availability data is supplied. This environment therefore routes at the member/format-policy level, not by a live shelf check. ReShare’s shared-inventory model shows how a real consortium can add an `illPolicy` of “Will lend”/“Will not lend” ([ReShare Integration Guide](https://openlibraryfoundation.atlassian.net/wiki/spaces/PR/pages/2540732417/ReShare+Integration+Guide)); that is a useful future extension, not part of this wire contract.

**Package offer** — needed to draft the license order. Values are defaults drawn from the supplied future example, not an opening order.

| Package code | Display name | Default title count | Default annual fee | Currency | Default term start | Default term end |
|---|---|---|---|---|---|---|
| `PKG-DRIFTLESS-2026` | Driftless Digital Package 2026-27 | 1200 | 48500.00 | `USD` | 2026-09-01 | 2027-08-31 |

The package row is reference data, not a license order. `LIC-2026-0031` and `LCN-2026-0087` are illustrative future IDs and must not be seeded. A new package is a new `package_code`, not a new version of an existing order.

**Closed vocabularies** — use the shared values verbatim: `format` = `BOOK`, `DVD`, `SCORE`, `MAP`, `KIT`; `priority` = `STANDARD`, `RUSH`; request status = `PENDING`, `WITHDRAWN`, `CANCELLED`; route status = `ROUTED`, `WITHDRAWN`, `CANCELLED`; license-order status = `SUBMITTED`, `CANCELLED`; license status = `ACTIVE`, `EXPIRED`, `CANCELLED`. The broader shared status enum is not a license to use custody statuses on records this member does not own.

7. **Response Examples**

No verified public response envelope exists for the fictional Driftless Consortium or for Lumen Content. The authoritative JSON is the supplied handoff contract; this report does not reproduce or replace its payloads. ISO 18626 and ReShare are XML/state-model sources, not this environment’s response schema. Local readback, list, draft and error JSON is therefore left to Draft.

The supplied handoffs relevant to this member are:

| Handoff | Producer → recipient | Opening presence |
|---|---|---|
| ILL request | `VernonPublicLibrary` → `DriftlessConsortium` | Present: `ILL-2026-0042` v1, `PENDING` |
| Routed request | `DriftlessConsortium` → `RidgewayLibrary` | Absent |
| License order | `DriftlessConsortium` → `LumenContent` | Absent |
| License confirmation | `LumenContent` → `DriftlessConsortium` | Absent |

The dispatch, delivery, return and return-delivery handoffs are outside this member’s responsibility and must not be created or seeded here. Future wire values such as `RTE-2026-0117`, `LIC-2026-0031` and `LCN-2026-0087` are illustrative; only `ILL-2026-0042` v1 is an opening business record.