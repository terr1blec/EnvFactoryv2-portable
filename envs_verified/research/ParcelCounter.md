1. **Direction**
   ParcelCounter — the Hollis Street parcel-shop counter clerk's quote-and-label desk for local sellers: it records the parcel and its seller order reference, validates the recipient address, issues priced USD quotes per contracted service, prints versioned labels carrying the shop's own shipment reference *and* the carrier-assigned tracking number, and voids/replaces them without erasing any printed version.

2. **Overview**
   One operator (the counter clerk) works two connected workflows: (a) *intake → quote → label* for a seller's parcel — Fernwood Ceramics order `FC-2291`, a six-piece mug set for a Columbus, Ohio recipient, boxed but unquoted at 2026‑07‑20 10:00 America/New_York — and (b) *correction → void → replacement* when a printed label no longer matches the parcel, the typed address or the chosen service. The counter is the only place the parcel is weighed, measured, priced and labelled; delivery changes, tracking publication, claims and returns belong to the sibling members and are out of scope here.
   Grounding: the counter's pricing-and-labeling semantics follow multi-carrier shipping APIs — **EasyPost v2** (Parcels, Shipments, Rates, Postage Labels, Refunds, Addresses) and **Shippo** (`Shipments`, `Rates`, `Transactions`, `Refunds`, API version `2018-02-08`) — plus native carrier contracts: **USPS Web Tools** (Domestic Rate Calculator `RateV4`, Click‑N‑Ship/eVS label request), **UPS Rating and Shipping APIs** (`Rate`, `ShipmentRequest`), and **FedEx Ship Service** (`ProcessShipmentRequest`). Carrier limits and dimensional-weight divisors come from the **USPS Domestic Mail Manual** and the **UPS Rate and Service Guide**. No public specification defines this shop's own counter contract, so shop-side records, identifiers, statuses and refusals below are marked as simulation adaptations.

3. **Entities**

   **Seller order citation** — `order_reference` (seller-issued string, e.g. `FC-2291`), `seller_name` (`Fernwood Ceramics`), optional `seller_contact`. Owned by OrderLedger; ParcelCounter only cites it, one or more parcels per order. Not a source of money or status.

   **Recipient address** (destination) — `name`, `company` (nullable), `street1`, `street2` (nullable/omitted), `city`, `state` (2-letter USPS abbreviation per USPS Publication 28), `postal_code` (ZIP or ZIP+4), `country` (`US` only; ISO 3166‑1 alpha‑2), `phone` (nullable, required by some services/notifications), `email` (nullable). Carries an **address verification result**: `status` ∈ {`verified`, `corrected`, `unverified`, `failed`}, `messages[]` `{code, message}`, and `resolved_address` when corrected (EasyPost Address `verifications.delivery.status` / `verifications.zip4.status` with `E.*` codes; Shippo `Address` `validation_results`). The *typed* address and the *resolved* address are both retained.

   **Parcel measurement** — `weight_lb` (decimal, counter scale to 0.1 lb), `length_in`, `width_in`, `height_in` (decimal to 0.25 in), `packaging_code`, plus derived `girth_in = length + 2×(width + height)`, `volume_in3`, `dim_weight_lb = volume_in3 ÷ divisor`, `billable_weight_lb = max(weight_lb, dim_weight_lb)` where dimensional weight applies. Units are fixed by the shared facts (pounds, inches) even though EasyPost's Parcel `weight` defaults to **ounces** and UPS/FedEx/Shippo weight units are carrier-declared — conversion is a Draft concern.

   **Declared contents** — `description` (free text, e.g. "six-piece stoneware mug set"), `quantity` (nullable integer), `declared_value_usd` (decimal, drives optional insurance and is the fact ClaimsDesk later resolves). Immutable once a label is printed.

   **Quote** — `quote_reference` (shop-issued), link to the draft, `service_code`, `carrier`, `amount_usd` (decimal string, 2 dp), `currency` `USD`, `estimated_days` (integer, **nullable**), `guaranteed_delivery` (bool), optional `insurance_amount_usd`, `priced_snapshot` (measurement + address + declared value that produced the price), `status` ∈ {`active`, `used`, `expired`, `withdrawn`, `superseded`}, `created_at`, `expires_at`. Mirrors EasyPost Rate (`rate` string, `currency`, `delivery_days` nullable, `delivery_date_guaranteed`) and Shippo Rate (`amount` string, `estimated_days` nullable).

   **Parcel draft** (counter working record) — draft reference, seller order citation, recipient address + verification, parcel measurement, declared contents, optional service selection, current quote references, status {`draft`, `quoted`, `labeled`, `discarded`}. Only a draft may be edited; it becomes a shipment when a label is printed.

   **Shipment** — `shipment_reference` (shop-issued, unique, never reused; **distinct from** the carrier tracking number), seller order citation, current `active_label_version`, `status` ∈ {`labeled`, `voided`}. Holds the ordered label versions and their events.

   **Label version** (immutable once printed) — `version` (1..n), `shipment_reference`, `tracking_number` (carrier-assigned at purchase, e.g. `1Z…` or `9400…`), `carrier`, `service_code`, `quoted_amount_usd`, snapshots of declared contents, declared value, recipient address and parcel measurement, `label_artifact` {`format` ∈ {`PDF`,`PNG`,`ZPL`}, `size` `4x6`, `file_reference`, `sha256`, `printed_at`}, `supersedes_version` (nullable), `correction_reason_code` (nullable), and `void` {`status` ∈ {`none`,`submitted`,`voided`,`rejected`}, `reason_code`, `reason_note`, `requested_at`, `resolved_at`}. EasyPost models the artifact as `postage_label` (`label_url`, `label_pdf_url`, `label_zpl_url`, `label_size`, `label_date`, `label_file_type`) and the void as `refund_status` ∈ {`null`,`submitted`,`refunded`}; Shippo returns `label_url` and `tracking_number` on a `SUCCESS` Transaction.

4. **Tools** (capabilities; names, signatures, defaults and envelopes are Draft's)
   - Reference/discovery: `get_reference_data` (service catalog, packaging, void reasons, verification codes, limits); `list_parcel_drafts`; `get_parcel_draft`; `get_quote`; `list_shipments` (filters: seller order reference, tracking number, recipient name, status, printed date range); `get_shipment` (the read ClaimsDesk/CarrierLink rely on: resolves the shop shipment reference to the active label's tracking number, declared contents, service, quoted USD amount, printed artifact and version/void history); `list_label_versions`.
   - Intake: `create_parcel_draft` (seller order reference + seller name, recipient address, weight_lb, dimensions_in, packaging, declared contents/value) — refuses non-US destinations, non-positive weights/dimensions, and duplicate open drafts for the same order reference + recipient; `update_parcel_draft` (only while `draft`/`quoted`; invalidates quotes priced from the old snapshot); `discard_parcel_draft` (unprinted only; the record stays readable as discarded).
   - Address: `validate_recipient_address` (carrier-style verification; returns `verified`/`corrected` with `resolved_address`, `unverified`, or `failed` with `E.*`-style codes; never silently rewrites the typed address).
   - Pricing: `quote_shipment` (one draft + service selection or all eligible services → one quote per service with USD amount, nullable estimated days, expiry); `withdraw_quote` (reason-coded; a withdrawn or expired quote can never be printed).
   - Labeling: `print_label` (draft + `active` quote → issues the shop shipment reference, buys the label, records carrier tracking number, creates label version 1 with artifact checksum and printed instant) — refuses a stale/withdrawn/expired quote, a quote whose snapshot no longer matches the draft, an address that failed verification, and an over-limit parcel.
   - Correction/void: `void_label` (version + reason code + note; submits the carrier refund/void request, sets `void.status = submitted`; the printed version and its tracking number remain readable); `record_void_outcome` (carrier answer `voided` or `rejected` with reason, resolved_at); `reprint_label` (prints a replacement version against the same shipment reference with a new carrier tracking number, citing the voided/void-submitted prior version and a correction reason).
   - Out of scope by responsibility: no tool records delivery changes, tracking events, claims, return authorisations or returns; the clerk cannot assert a tracking number, a delivery date or a delivered status.

5. **State & Rules**
   - **Time/place** [brief-fixed] America/New_York (EDT, UTC−4) at opening `2026-07-20T14:00:00+00:00` = 10:00 local, counter open 09:00–18:00 Mon–Sat; all money USD, weights lb, dimensions in.
   - **Identity** [brief-fixed] The shop shipment reference is issued by ParcelCounter at label print and is never the carrier tracking number; both travel with the case. The tracking number is carrier-assigned at purchase and cannot be entered by the clerk.
   - **Pricing validity** [documented] Carrier rates are tied to a specific address + parcel + service; EasyPost rates belong to the created Shipment and are not a standing price list, and Shippo returns rate objects per shipment. [simulation choice] Therefore each quote stores its priced snapshot, and any draft edit supersedes outstanding quotes; quotes expire 24 h after creation (or at counter close, whichever is earlier) and printing an expired/withdrawn/superseded quote is refused.
   - **Billable weight** [documented] Dimensional weight uses divisor **139** (UPS/FedEx, in³ per lb) and **166** for USPS retail-style services applying DIM above 1 ft³; billable weight = greater of actual and dimensional. [simulation choice] Which divisor applies per service entry is fixed in the service catalog.
   - **Limits** [documented] USPS services cap at 70 lb and length+girth 130 in; UPS Ground caps at 150 lb, 108 in length and 165 in length+girth. [simulation choice] The shop's counter refuses quotes above the selected service's cap and above 150 lb overall, and refuses international destinations.
   - **Address gate** [simulation choice informed by carrier verification] A label may be printed only when verification is `verified` or `corrected`; `unverified` may print only for services that accept it, `failed` never prints. The typed address stays in the record beside the carrier-resolved one.
   - **Label immutability and correction** [brief-fixed + documented] Printed versions are never edited or deleted. A wrong weight, dimension, typed address, service, duplicate purchase or unusable label is corrected by voiding the printed version and printing a replacement version under the same shipment reference with a new tracking number. Voiding is asynchronous: `submitted` until the carrier answers `voided` or `rejected` (EasyPost `refund_status` `submitted` → `refunded`; USPS/UPS apply their own unused-label refund windows). A rejected void leaves the original version as the active label.
   - **Recipient-initiated delivery changes** [brief-fixed] Are DeliveryDesk's decision and never cause a counter reprint; the counter does not reprint to express a move or an eligible address change. If a change were to require a new label, that path is outside this member and must be raised as a downstream gap, not silently handled here.
   - **Downstream handoffs** [brief-fixed] The clerk passes only the active label's carrier tracking number to CarrierLink; ClaimsDesk resolves the *shop shipment reference* (never a tracking number alone) to label facts; a superseded/voided tracking number must never be presented as the current one. ParcelCounter asserts nothing about collection, delivery, claims or returns.
   - **Opening case** [brief-fixed] At 14:00Z nothing is quoted or labelled. `FC-2291`'s mug set, declared contents and Columbus destination are given; **weight, dimensions, packaging, service and price are not** and must be captured at the counter. Whether a pre-filled unquoted draft is seeded is a Draft choice; it may not carry invented measurements or a price.

6. **Reference Data**
   *Service catalog* [simulation-local codes; real carrier mappings illustrative only] — needed by `quote_shipment`, `print_label` and limit checks. Representative entries:

   | code | carrier service (illustrative mapping) | est. days | max lb | dim divisor |
   |---|---|---|---|---|
   | `GROUND` | UPS Ground (service code `03`) | 3–5 | 150 | 139 |
   | `TWO_DAY` | UPS 2nd Day Air (`02`), guaranteed | 2 | 150 | 139 |
   | `NEXT_DAY` | UPS Next Day Air (`01`), guaranteed | 1 | 150 | 139 |
   | `PRIORITY_MAIL` | USPS Priority Mail | 1–3 | 70 | 166 |
   | `GROUND_ADVANTAGE` | USPS Ground Advantage | 2–5 | 70 | 166 |

   *Packaging* — `OWN_BOX` (customer box, dimensions required), `SHOP_BOX_S/M/L` (predefined inner dimensions), `PADDED_ENVELOPE` (weight-only, thickness ignored); USPS flat-rate boxes are priced independently of weight up to their cap (USPS DMM). *Void reason codes* — `WRONG_WEIGHT`, `WRONG_DIMENSIONS`, `WRONG_ADDRESS`, `WRONG_SERVICE`, `DUPLICATE_LABEL`, `LABEL_UNUSABLE`, `OTHER` (note required for `OTHER`). *Verification message codes* — `E.ADDRESS.NOT_FOUND`, `E.HOUSE_NUMBER.MISSING`, `E.STREET.MISSING`, `E.CITY.STATE.MISMATCH`, `E.ZIP.NOT_FOUND`, `E.COUNTRY.NOT_SUPPORTED` (EasyPost-style). *Declared-value/insurance caps* [documented ranges, local cap a Draft choice] — carrier included liability typically USD 100; additional insurance purchasable to USD 5,000 (USPS) / 50,000 (UPS); the shop's counter cap should be set explicitly. *Shop profile* — origin Hollis Street, Linden Hill, Dayton, Ohio (street number, ZIP and phone are Draft fixtures; `45402` is only representative), one carrier account whose depot is CarrierLink. No customer or order fixture database is required here: the only seller-owned record is the cited `FC-2291` order reference.

7. **Response Examples**
   Shapes below are documented source shapes (from the EasyPost and Shippo API references); they are **not** this simulator's envelopes, and nullable/omitted fields matter: rate `delivery_days`/`estimated_days` may be `null`, `postage_label`/`tracking_code`/`refund_status` are `null` before purchase, and money is a **string** decimal.

   EasyPost `POST /v2/shipments` (rates truncated; parcel weight in **ounces**, dimensions in inches):
   ```json
   {"id":"shp_…","object":"Shipment","status":"created",
    "to_address":{"id":"adr_…","name":"…","street1":"…","city":"Columbus","state":"OH","zip":"43215","country":"US","residential":true},
    "parcel":{"id":"prcl_…","length":12.0,"width":10.0,"height":8.0,"weight":198.4,"predefined_package":null},
    "rates":[{"id":"rate_…","carrier":"USPS","service":"GroundAdvantage","rate":"9.85","currency":"USD","retail_rate":"10.60","list_rate":"9.85","delivery_days":3,"delivery_date":null,"delivery_date_guaranteed":false}],
    "selected_rate":null,"postage_label":null,"tracking_code":null,"refund_status":null}
   ```
   EasyPost `POST /v2/shipments/{id}/buy` (adds; `refund_status` becomes `"submitted"` then `"refunded"` after a refund request):
   ```json
   {"status":"purchased","tracking_code":"9400111899223197428490",
    "selected_rate":{"id":"rate_…","rate":"9.85","currency":"USD","service":"GroundAdvantage"},
    "postage_label":{"id":"pl_…","label_date":"2026-07-20T14:10:00Z","label_size":"4x6","label_file_type":"image/png","label_url":"https://…","label_pdf_url":"https://…","label_zpl_url":null},
    "refund_status":null}
   ```
   Shippo `POST /transactions/`:
   ```json
   {"object_id":"…","status":"SUCCESS","tracking_number":"…","label_url":"https://…",
    "rate":{"amount":"9.85","currency":"USD","provider":"USPS","servicelevel_name":"USPS Ground Advantage","servicelevel_token":"usps_ground_advantage","estimated_days":3}}
   ```
   Shippo failure: `{"status":"ERROR","messages":[{"source":"USPS","code":"…","text":"…"}]}`. UPS native equivalents: `RatedShipment.Service.Code` `"03"` with `TotalCharges.MonetaryValue`/`CurrencyCode` `"USD"` and `GuaranteedDelivery.BusinessDaysInTransit`; `ShipmentResults.ShipmentIdentificationNumber`, `PackageResults.TrackingNumber` and base64 `LabelImage.GraphicImage` with `LabelImageFormat.Code` `"PDF"`.

   **Unresolved / left to Draft:** this shop's own JSON envelopes, shipment-reference format, draft/quote/shipment identifier schemes, event-list shape, pagination and error codes are unverified (no public spec exists); the opening draft for `FC-2291` (if seeded) must contain no invented weight, dimensions, service or price, and every money value, void outcome and tracking number must be produced through the workflows above.