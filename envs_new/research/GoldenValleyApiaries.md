1. **Direction**  
   **GoldenValleyApiaries** is the migratory beekeeper’s operations console for the 2026 Stanislaus County almond bloom. It fills the execution-and-custody gap between the cooperative’s pollination order and the county’s inspection certificate: receive orders, commit or withdraw hive placements, and receive certificates and service acceptances.

2. **Overview**  
   The signed-in operator is Golden Valley Apiaries’ operations manager in the Modesto–Ceres almond belt. The two connected workflows are: (1) process the cooperative’s versioned pollination order, then create, correct or withdraw a versioned hive-placement confirmation sent to both the cooperative and the Stanislaus County apiary office; and (2) receive the county’s versioned inspection certificates and the cooperative’s versioned service acceptances, retaining every received version for audit. California requires apiary registration with the county agricultural commissioner and permits county colony-strength inspections, often requested as an independent third-party check for pollination contracts ([Stanislaus County Agricultural Commissioner](https://www.stanag.org/apiary-program-information.shtm); [Cal. Food & Agric. Code § 29043](https://california.public.law/codes/food_and_agricultural_code_section_29043)). Almond industry guidance commonly uses two hives per acre, averaging eight frames of bees with a six-frame minimum ([Almond Board of California](https://www.almonds.org/almond-industry/industry-news/preparing-your-orchard-honey-bee-arrival)). No public API or vendor product specification was verified for this beekeeper’s order/placement/inspection workflow; the fixed tool names and payloads are the ecosystem contract, not vendor endpoints. The member does not inspect hives, issue certificates, test samples, issue orders or acceptances, move hives to another custodian, or handle payment. The county’s published colony-strength inspection is a requested third-party contract service, not a statutory PASS/FAIL license; the contract’s `certificate_status`, `valid_until`, `next_action` and certificate versioning are simulator adaptations.

3. **Entities**

   **ApiaryRegistrationReference — read-only, county-held**  
   - `apiary_registration_id`: string; shared value `API-SC-2026-0148`; display name exactly “Golden Valley Apiaries Stanislaus apiary registration.”  
   - The county is authoritative; Golden Valley cites the registration but does not issue or amend it. California apiary registration is filed with the county where the apiary is located ([FAC § 29043](https://california.public.law/codes/food_and_agricultural_code_section_29043)); Stanislaus County currently charges a $10 annual registration fee and requires relocated colonies to be reported within 72 hours ([Stanislaus County](https://www.stanag.org/apiary-program-information.shtm)).  
   - The registration is not an apiary lot and does not itself establish hive count or placement eligibility.

   **ApiaryLot — beekeeper-owned**  
   - `apiary_lot_id`: string; shared value `LOT-GV-07`; display name exactly “Golden Valley Lot 07.”  
   - Required relationship: the lot belongs to Golden Valley and maps to `apiary_registration_id` `API-SC-2026-0148`. A lot is the beekeeper’s inventory/source group for a placement; it is not a county registration, a grower block, or a legal land parcel.  
   - Local attributes such as yard label, operational status and hive roster are unverified local model details. `LOT-GV-07` must have enough serviceable hives to support any placement drawn from it.

   **HiveRecord — beekeeper-owned local record**  
   - Local hive or pallet identifier; `apiary_lot_id`; serviceability/assignment status; optional local strength estimate and notes.  
   - These records support the integer `hives_placed` count but are not transmitted individually. `hives_placed` counts hives, not pallets; pallet grouping is local only. Individual hive IDs are not peer-visible and must not be invented as wire fields.

   **PollinationOrder — cooperative-owned, imported**  
   - Business ID `order_id`; positive integer `version`; `supersedes_version` (null for v1, otherwise immediately prior version).  
   - `grower_id`, `block_id`; decimal `acres`; integer `hives_required`; decimal `hive_density_per_acre` (hives per acre); local dates `placement_window_start`, `placement_window_end`, `pesticide_restriction_start`, `pesticide_restriction_end`; `order_status` (`ISSUED` or `CANCELLED`); UTC timestamp `issued_at`.  
   - Currentness is the highest version for the `order_id`; all lower versions remain in audit. The order’s full fixed opening payload is the contract’s `ORD-2026-014` v1 and must be preserved exactly once received.  
   - `hives_required` is the order demand, not a rule that `hives_placed` must equal it. The supplied future placement example uses 80 hives against 77 required, so equality is not a valid constraint. The example’s 38.5 acres × 2.0 hives/acre = 77 is consistent with the common two-hive-per-acre guidance cited above, but Golden Valley does not recompute or reject an order merely because its arithmetic differs.

   **PlacementConfirmation — beekeeper-owned, exported**  
   - Business ID `placement_id`; positive integer `version`; `supersedes_version`; `order_id` and integer `order_version` consumed; `grower_id`, `block_id`; `apiary_registration_id`, `apiary_lot_id`; integer `hives_placed`; UTC timestamp `placed_at`; `placement_status` (`ACTIVE` or `WITHDRAWN`).  
   - The same payload and version go to both the cooperative and the county apiary office. Currentness is the highest version for the `placement_id`; lower versions remain in audit.  
   - A placement records where Golden Valley’s hives are placed for pollination; it does not transfer hive custody. Hives remain in Golden Valley’s custody throughout.

   **InspectionCertificate — county-owned, imported**  
   - Business ID `certificate_id`; positive integer `version`; `supersedes_version`; `placement_id` and `placement_version` consumed; `order_id` and `order_version`; `apiary_registration_id`, `apiary_lot_id`; local date `inspection_date`; decimal `colony_strength_avg` in frames of adult bees and non-null on an issued certificate; `pest_findings` array drawn from `VARROA_ABOVE_THRESHOLD`, `NOSEMA_ABOVE_THRESHOLD`, `PESTICIDE_RESIDUE_DETECTED`, `AMERICAN_FOULBROOD_SUSPECTED` (empty means no finding); `certificate_status` (`PASS`, `CONDITIONAL`, `FAIL`, `VOIDED`); local date `valid_until`; `next_action` (`NONE`, `TREAT_AND_REINSPECT`, `REPLACE_HIVES`, `REMOVE_HIVES`); nullable string `lab_report_id`; UTC timestamp `issued_at`.  
   - `lab_report_id` is a string only when a laboratory report is cited, otherwise null. The beekeeper does not receive the laboratory report and must treat the ID as opaque; it must not infer `varroa_mites_per_100_bees`, `nosema_spores_million` or `pesticide_residue_ppm` from the certificate.  
   - The numeric thresholds behind `VARROA_ABOVE_THRESHOLD` and `NOSEMA_ABOVE_THRESHOLD` are not part of the shared contract. Published Varroa action thresholds vary (commonly 2–5 mites per 100 adult bees), so Golden Valley must accept the county/lab determination rather than recompute it ([Honey Bee Health Coalition](https://honeybeehealthcoalition.org/wp-content/uploads/2016/03/HBHC-Guide_Varroa_Interactive_BW_23FEB2016.pdf)). `PESTICIDE_RESIDUE_DETECTED` is likewise a finding, not a numeric residue value.

   **ServiceAcceptance — cooperative-owned, imported**  
   - Business ID `acceptance_id`; positive integer `version`; `supersedes_version`; `order_id` and `order_version`; `placement_id` and `placement_version`; `certificate_id` and `certificate_version`; `decision` (`ACCEPTED`, `ACCEPTED_WITH_CONDITIONS`, `REJECTED`); nullable `reason_code`; nullable local date `reinspection_required_by`; `acceptance_status` (`FINAL` or `VOIDED`); UTC timestamp `decided_at`.  
   - `reason_code` is null only for `ACCEPTED`; otherwise it must be one of `COLONY_STRENGTH_BELOW_MINIMUM`, `PEST_FINDING_UNRESOLVED`, `PLACEMENT_INCOMPLETE`, `PESTICIDE_RESTRICTION_BREACH`. `reinspection_required_by` is a local date only for `ACCEPTED_WITH_CONDITIONS`, otherwise null.  
   - An acceptance is a service decision, not payment and not a transfer of hives. It cites the exact current certificate version at decision time.

4. **Tools**

   **Fixed inbound handoff: `import_pollination_order`**  
   - Receives the cooperative’s complete order payload over the declared handoff. Preserve every wire value, including `order_id`, `version`, `supersedes_version`, grower/block, acres, required hives, density, local-date windows, status and `issued_at`.  
   - Same-`order_id` versions may change block, acres, placement window or pesticide-restriction dates; they must not change `grower_id` or `block_id`. A different grower/block identity requires a new `order_id` and a `CANCELLED` version of the old order; the recipient refuses a same-ID version that attempts the identity change.  
   - An exact duplicate import returns a native error without any write. A legal lower version received after a higher version is retained for audit but does not become current. A legal new version that changes no effective current field is accepted with a receipt, not refused.

   **Fixed outbound handoff: `export_placement_confirmation`**  
   - Produces a new placement version to both the cooperative and the county apiary office using the same payload. Preconditions: a current `ISSUED` order for the same grower/block; the consumed `order_version` was current at `placed_at`; the lot is Golden Valley’s and maps to `API-SC-2026-0148`; `hives_placed` is a positive integer supported by the lot’s local hive roster.  
   - `placed_at` is UTC. Its local date should fall within the order’s placement window; if Draft treats an out-of-window placement as a refusal, it must require a corrected order version rather than silently moving the event time. The pesticide-restriction dates do not bar placement: the supplied example places hives on 2026-02-20, inside the 2026-02-19 to 2026-03-15 restriction window. Those dates are the grower’s pesticide-use commitment, not a beekeeper placement blackout.  
   - A hive-count correction keeps the same `placement_id`, creates the next version and preserves the original `placed_at`. A wrong order, block, apiary lot or placement event time requires a `WITHDRAWN` version of the old placement and a new `placement_id`. A status-only withdrawal is a new version of the same `placement_id`; a withdrawn placement authorizes no new inspection and is terminal for that placement lineage.  
   - Once exported, the beekeeper cannot silently edit the peer record. A correction or withdrawal must be exported to both recipients over the same handoff. Local withdrawal reasons, delivery status and database IDs stay outside the wire.

   **Fixed inbound handoff: `import_inspection_certificate`**  
   - Receives the county’s certificate payload. Preserve every version and value, including `certificate_status`, `valid_until`, `next_action`, `pest_findings` and nullable `lab_report_id`.  
   - Validate that the cited placement/order references are Golden Valley records or received versions, and that the inspection date does not precede the placement’s local date. Do not require the laboratory report itself; it is not part of this handoff.  
   - A certificate is evidence, not a command to move hives. `TREAT_AND_REINSPECT`, `REPLACE_HIVES` and `REMOVE_HIVES` may be reflected in local tasks, but no certificate wire is emitted back to the county by this member. A `VOIDED` current certificate cannot support an acceptance; a certificate is not a quarantine or phytosanitary certificate.

   **Fixed inbound handoff: `import_service_acceptance`**  
   - Receives the cooperative’s acceptance payload. Preserve every version, including `decision`, `reason_code`, `reinspection_required_by`, `acceptance_status` and all cited versions.  
   - Validate the closed reason-code/date rules above. If the cited certificate is on file, it must have been the current certificate version at `decided_at`; a known higher version issued before `decided_at` makes the acceptance stale and must be refused. If the certificate is not yet on file, preserve the legal wire with a local unresolved-reference flag rather than fabricating the certificate; do not mark it verified until the certificate arrives.  
   - An acceptance correction keeps `acceptance_id` when the decision or cited current certificate version changes; a wrong order or placement requires a `VOIDED` version of the old acceptance and a new `acceptance_id`.

   **Local record and readback capabilities**  
   - Maintain apiary lots and hive records; create, edit and discard an unsent placement draft; export a placement version; read orders, placements, certificates and acceptances by business ID and optional version; list current records and full version history; show delivery status to each recipient.  
   - Readback must retain all wire values through documented lookup arguments. Local database IDs, pagination, list envelopes and error bodies are unverified; Draft chooses them. No inspection-request, laboratory-order, certificate-issuance, acceptance-issuance or payment tool belongs to this member.

5. **State & Rules**

   **Opening state at `2026-02-18T16:00:00Z`**  
   - The cooperative has sent `ORD-2026-014` v1; the handoff is sent/unprocessed. Golden Valley must expose it as an unprocessed inbound item with the contract’s complete payload, not as an already-acted-on order and not as a reference row. Once imported, the received order preserves every value exactly.  
   - No placement, certificate, sample order, laboratory report or service acceptance exists at opening. All handoffs other than the order handoff are unsent. Do not seed `PLC-2026-0031`, `CERT-2026-0074`, `ACC-2026-0019`, `SMP-2026-0042` or `LBR-2026-0217`; those are future illustrative business IDs, not opening records or reference catalogs.  
   - `LOT-GV-07` and `API-SC-2026-0148` exist as local/reference data. The lot needs a feasible serviceable-hive inventory for the 77-hive order; the exact local hive count is a fixture choice, not a shared wire value.

   **Source-grounded operating context versus local rules**  
   - California’s registration requirement, the $10 annual Stanislaus fee, 72-hour relocation reporting, BeeWhere/pesticide-notification context and county colony-strength inspections by request are verified public facts ([Stanislaus County](https://www.stanag.org/apiary-program-information.shtm); [CDPR](https://www.cdpr.ca.gov/species-protection/pollinator-protection/)). They explain why the placement goes to the county and why colony strength matters; they do not make the county certificate a statutory PASS/FAIL license.  
   - The two-hives-per-acre and eight-frame-average/six-frame-minimum guidance is industry guidance, not a hard eligibility rule ([Almond Board](https://www.almonds.org/almond-industry/industry-news/preparing-your-orchard-honey-bee-arrival)). Golden Valley may use it for local readiness, but it must not override the county’s certificate values.  
   - The ecosystem’s versioning, status catalogs, `valid_until`, `next_action`, reason codes and correction rules are simulator-local. No vendor API error codes or pagination behavior is asserted.

   **Version and currentness**  
   - Every business ID starts at version 1 with `supersedes_version` null; version N>1 must supersede N-1. Currentness is the highest version for that business ID, regardless of receipt order. All lower versions remain readable in audit.  
   - A new version must arrive over the declared handoff; no local edit silently updates a peer. Exact duplicate imports error without a write. Do not reject a legal lower version merely because a higher version is already current; store it for audit.  
   - Same-ID identity changes are invalid: an order version cannot change grower/block; a certificate version cannot change placement or inspection date; an acceptance version cannot change order or placement; a placement version cannot change order, block, lot or `placed_at`.

   **Placement lifecycle and authority**  
   - A placement consumes an exact `order_version`. The safest reading of the contract is to evaluate order currentness at `placed_at`: the cited order version must be the highest version issued at or before the placement event. A later order version does not retroactively rewrite an already-performed placement, but any new placement must consume the then-current order version.  
   - An `ISSUED` order authorizes a placement; a `CANCELLED` current order blocks new placements. Cancellation does not automatically withdraw an existing placement; the contract does not state that transition, so do not invent it.  
   - The placement must match the order’s `grower_id` and `block_id`, and the lot must belong to Golden Valley and cite `API-SC-2026-0148`. `hives_placed` is a positive integer; it need not equal `hives_required`. Under-placement treatment is not specified, so do not invent an exact-match or minimum rule beyond the local feasibility check.  
   - A placement is a location/placement assertion, not custody. The grower does not acquire the hives; the county and laboratory never acquire the hives. A certificate is not physical completion of pollination, and an acceptance is not a hive transfer.

   **Certificate intake**  
   - A certificate consumes an exact current placement version. The county issues certificates only for placements it inspected; Golden Valley cannot issue or amend one.  
   - Validate required non-null `colony_strength_avg` on an issued certificate, the `pest_findings` vocabulary and the `next_action`/`certificate_status` vocabularies. Do not recompute pest findings from missing laboratory values.  
   - `valid_until` is a local date. The contract does not state that an expired certificate is ineligible for acceptance; the only express acceptance gate is “current certificate version.” Treat any expiry gate as a local policy, not a shared rule.  
   - A current `VOIDED` certificate is unusable as acceptance evidence. A certificate correction may keep `certificate_id` for corrected findings, status or cited laboratory report; a wrong placement or inspection date requires a `VOIDED` version of the old certificate and a new `certificate_id`. Existing historical certificates remain audit evidence.

   **Acceptance intake**  
   - An acceptance cites the exact current certificate version at `decided_at`. If a higher certificate version was issued before `decided_at`, the acceptance is stale and must be refused. If the certificate is missing locally, preserve the acceptance as unresolved rather than fabricating its predecessor.  
   - A `VOIDED` acceptance retires that acceptance version; a current `FINAL` acceptance is read-only evidence. A correction may keep `acceptance_id` for a changed decision or cited certificate version; a wrong order or placement requires a new `acceptance_id` and a `VOIDED` version of the old one.  
   - The beekeeper never adjudicates the cooperative’s decision, reason code or reinspection date. `PESTICIDE_RESTRICTION_BREACH` is a cooperative reason code, not a Golden Valley finding.

   **Time, units and nulls**  
   - Calendar dates—placement windows, pesticide-restriction dates, inspection dates, `valid_until`, `reinspection_required_by`—are evaluated in `America/Los_Angeles`. Wire timestamps `issued_at`, `placed_at` and `decided_at` are ISO 8601 UTC. Compare local dates by converting UTC event times to the shared zone; do not introduce clock skew or early-processing tolerance.  
   - Acres and `hive_density_per_acre` are decimals; hives are integers; `colony_strength_avg` is decimal frames of adult bees. Null is meaningful: `supersedes_version` null only for v1/no predecessor; `lab_report_id` null when no laboratory report is cited; `reason_code` null only for `ACCEPTED`; `reinspection_required_by` null except for `ACCEPTED_WITH_CONDITIONS`. Preserve nulls; do not omit required keys.

   **Refusals, recovery and correction coverage**  
   - Refuse malformed payloads, unknown enum values, wrong types/units, missing required keys, unknown or wrong-owner lot/registration references, placements against a cancelled order, same-ID identity changes, stale acceptances and exact duplicate imports.  
   - An unsent placement draft is absent from both peers and may be edited or discarded without a version. A sent placement cannot be edited locally; correct it by a new version or withdraw it and issue a new `placement_id`. Never dispatch a known-wrong original merely to preserve a version count.  
   - A legal import that changes no current state—such as a late lower version stored only for audit—is a successful receipt, not a refusal. Only the exact duplicate case is the specified native error.

6. **Reference Data**

   | ID | Display value / meaning | Owner | Use |
   |---|---|---|---|
   | `GROWER-SC-014` | Riverbend Almond Growers | StanislausOrchardCoop | Order/placement/certificate/acceptance identity |
   | `BLOCK-SC-221` | Riverbend Block 221 | StanislausOrchardCoop | Order/placement/certificate block identity |
   | `API-SC-2026-0148` | Golden Valley Apiaries Stanislaus apiary registration | StanislausApiaryOffice | Cited on placements and certificates; read-only locally |
   | `LOT-GV-07` | Golden Valley Lot 07 | GoldenValleyApiaries | Source lot for placements; maps to `API-SC-2026-0148` |

   The cooperative’s order and acceptance data and the county’s certificate data arrive only through the declared import tools; they are not live shared tables. The beekeeper’s local hive roster is mutable local reference/inventory data, not a peer-owned catalog. Test codes (`VARROA`, `NOSEMA`, `PESTICIDE_RESIDUE`) and sample types belong to the laboratory’s handoff, not Golden Valley’s wire intake; do not seed them as local eligibility data. The common two-hive-per-acre and eight-frame/ six-frame guidance is advisory context, not a closed eligibility catalog.

7. **Response Examples**  
   No verified vendor API response shape exists for this member’s workflow. The authoritative wire shapes are the fixed handoff examples in the supplied contract: the opening `ORD-2026-014` v1 inbound order, and the future placement, certificate and acceptance examples. Those future IDs are illustrative events, not opening records or reference rows, and their values must not be treated as already received. Local readback, list, pagination and native-error JSON are unverified simulator details; Draft should define them while preserving the fixed wire keys, types, nullability, enums, units, version identities and correction rules above.