1. **Direction**
   **StanislausOrchardCoop** fills the grower-cooperative side of the supplied 2026 almond-bloom ecosystem: it turns member block demand into versioned pollination orders and accepts beekeeper performance only through current placement and county inspection-certificate evidence.

2. **Overview**
   StanislausOrchardCoop is the field-operations manager console for a grower cooperative in the Modesto–Ceres almond belt during the 2026 bloom. The operator owns member grower and block references plus pollination orders and service acceptances; it drafts, revises, cancels and exports orders to Golden Valley Apiaries, imports the beekeeper’s versioned placement confirmations and the Stanislaus County apiary office’s versioned inspection certificates, and records and exports a versioned service acceptance back to the beekeeper. This is a business adaptation, not a vendor API: California’s county apiary program supplies the registration and inspection context, and the Almond Board of California’s best-management practices supply industry density and colony-strength practice, while every versioned wire shape, status and correction rule comes from the supplied shared contract. The console does not inspect hives, test samples, hold hive custody, record pesticide applications or make payment; those remain peer responsibilities. At opening, `ORD-2026-014` v1 is issued and already sent to Golden Valley; no placement, certificate or acceptance exists.

3. **Entities**

   **Grower — cooperative-owned.** `grower_id` business key (`GROWER-SC-014`), `display_name` (`Riverbend Almond Growers`). One grower has many blocks. The cooperative may order only for its own member growers and blocks; a cited block must belong to the cited grower. Receipt of a peer wire does not create or edit a grower.

   **Block — cooperative-owned.** `block_id` business key (`BLOCK-SC-221`), `grower_id`, `display_name` (`Riverbend Block 221`), `acres` decimal (`38.5`). The block is the orchard unit; the order carries its own `acres` snapshot, so a later block-reference acre change does not silently rewrite an issued order. A correction to ordered acres is an order revision.

   **PollinationOrder — cooperative-owned, versioned.** Business key `order_id`; `version`; `supersedes_version`; `grower_id`; `block_id`; `acres` decimal; `hives_required` integer; `hive_density_per_acre` decimal; `placement_window_start` and `placement_window_end` local dates; `pesticide_restriction_start` and `pesticide_restriction_end` local dates; `order_status` `ISSUED|CANCELLED`; `issued_at` ISO 8601 UTC. A draft is unsent and has no wire; an exported version is immutable. Currentness is the highest version for that `order_id`. Opening `ORD-2026-014` v1 is exactly the supplied payload and is already sent to Golden Valley.

   **PlacementConfirmation — received, beekeeper-owned record.** Business key `placement_id`; `version`; `supersedes_version`; `order_id`; `order_version`; `grower_id`; `block_id`; `apiary_registration_id`; `apiary_lot_id`; `hives_placed` integer; `placed_at` ISO 8601 UTC; `placement_status` `ACTIVE|WITHDRAWN`. The cooperative holds a received copy, not Golden Valley’s database record. A placement confirmation is evidence of a placement event, not hive custody.

   **InspectionCertificate — received, county-owned record.** Business key `certificate_id`; `version`; `supersedes_version`; `placement_id`; `placement_version`; `order_id`; `order_version`; `apiary_registration_id`; `apiary_lot_id`; `inspection_date` local date; `colony_strength_avg` decimal frames of adult bees, non-null on an issued certificate; `pest_findings` array drawn from `VARROA_ABOVE_THRESHOLD`, `NOSEMA_ABOVE_THRESHOLD`, `PESTICIDE_RESIDUE_DETECTED`, `AMERICAN_FOULBROOD_SUSPECTED`; `certificate_status` `PASS|CONDITIONAL|FAIL|VOIDED`; `valid_until` local date; `next_action` `NONE|TREAT_AND_REINSPECT|REPLACE_HIVES|REMOVE_HIVES`; `lab_report_id` string or null; `issued_at` ISO 8601 UTC. The cooperative never receives the laboratory report itself—only this pointer—and must not recompute Varroa, Nosema or residue thresholds from laboratory values.

   **ServiceAcceptance — cooperative-owned, versioned.** Business key `acceptance_id`; `version`; `supersedes_version`; `order_id`; `order_version`; `placement_id`; `placement_version`; `certificate_id`; `certificate_version`; `decision` `ACCEPTED|ACCEPTED_WITH_CONDITIONS|REJECTED`; `reason_code` null for `ACCEPTED`, otherwise one of `COLONY_STRENGTH_BELOW_MINIMUM`, `PEST_FINDING_UNRESOLVED`, `PLACEMENT_INCOMPLETE`, `PESTICIDE_RESTRICTION_BREACH`; `reinspection_required_by` local date only for `ACCEPTED_WITH_CONDITIONS`, otherwise null; `acceptance_status` `FINAL|VOIDED`; `decided_at` ISO 8601 UTC. The acceptance cites exact predecessor versions and is neither payment nor a transfer of hives.

   **Local handoff/audit metadata.** Outbound recipient, handoff status and sent time; inbound received time; local database IDs; validation/audit flags. These stay outside the shared wire payload.

4. **Tools**

   No verified vendor endpoint, OpenAPI document or SDK exists for this cooperative console. The necessary capabilities are:

   - **Reference readback.** List or get cooperative-owned growers and blocks, including the block’s grower and acreage. This is local reference readback, not a peer database lookup. If reference maintenance is exposed, it remains local and creates no handoff.
   - **Order drafting, revision, cancellation and export.** Assemble an unsent draft for a member grower/block, validate the order terms, and export the next version to Golden Valley. A cancellation is a new exported version with `order_status=CANCELLED`; a wrong grower or block identity requires a `CANCELLED` version of the old order plus a new `order_id`. Revision of block terms, acres, windows or pesticide restriction keeps `order_id` and uses a new version. The tool must refuse unknown or foreign blocks, invalid windows, nonpositive acreage/density, and any attempt to change identity under the same `order_id`. Export writes the order handoff; it does not assume the recipient has processed it.
   - **Placement-confirmation import.** Accept Golden Valley’s declared placement wire, preserve every received value verbatim, and record the receipt locally. Import does not create a placement on the beekeeper’s behalf and does not establish custody. A placement citing a superseded order version may be stored as history but cannot support acceptance until the current order version is consumed by a current placement.
   - **Inspection-certificate import.** Accept the county office’s declared certificate wire, preserve every received value verbatim, and record receipt. A certificate may arrive before its cited placement or may cite a placement version the cooperative has not received; it is stored, but acceptance remains blocked until the predecessor evidence is current and present. The tool must not create a laboratory-report record from `lab_report_id`.
   - **Service-acceptance preparation and export.** Assemble and validate an acceptance against the current order, current active placement and current operative certificate; derive the decision and reason under the rules below; export the versioned acceptance to Golden Valley. Revision of a decision or cited certificate version keeps `acceptance_id`; a wrong order or placement requires a `VOIDED` version plus a new `acceptance_id`. An unsent acceptance draft can be discarded with no wire.
   - **Readback and history.** Get and list orders, received placements, received certificates and acceptances by business ID and version, showing all historical versions, current/not-current status, and handoff state. Exact duplicate imports and version collisions follow the import-integrity rules below.

5. **State & Rules**

   **5.1 Version and import integrity.**
   - Every versioned wire is identified by its business ID; `version` starts at 1, and `supersedes_version` is the immediately prior version or null only for version 1. Currentness is the highest version for that business ID; lower versions remain in audit.
   - A new version must arrive over the same declared handoff. No local edit silently updates a peer.
   - An exact duplicate import—same producer, same business ID, same version and identical payload—returns a native error and writes nothing. A same-ID/same-version import with different values is a version collision and is refused. A higher version becomes current; an unseen lower version is preserved as history but does not become current.
   - Received wire values are preserved verbatim. The cooperative may attach local receipt/validation metadata outside the payload, but must not rewrite, normalize or “correct” a peer’s values.

   **5.2 Order lifecycle and calculation.**
   - Draft → exported `ISSUED` version → optional later `ISSUED` revision or `CANCELLED` version. Only the current `ISSUED` order version authorizes a placement. A current `CANCELLED` version authorizes none.
   - The cooperative computes `hives_required` from `acres × hive_density_per_acre` when drafting. The opening record is exact: `38.5 × 2.0 = 77`. The shared brief does not specify rounding for a non-integral product; Draft must choose and document a deterministic rule rather than silently changing the opening value.
   - A default density of `2.0` hives per acre is a local default informed by the Almond Board of California’s common-practice recommendation of about two hives per acre for mature almond orchards ([Almond Board BMP](https://www.almonds.org/sites/default/files/honey_bee_best_management_practices_for_ca_almonds%5B1%5D.pdf)). It is not a statutory rate.
   - Placement and pesticide-restriction windows are local calendar dates in `America/Los_Angeles`; each window’s end must not precede its start. The pesticide restriction window is a contractual no-application period, not a placement blackout: the opening placement on 2026-02-20 falls inside both windows and is expected. California’s county registration/BeeWhere system supports advance notice of planned pesticide applications within one mile of colony locations ([Stanislaus County Agricultural Commissioner](https://www.stanag.org/apiary-program-information.shtm)), but the reviewed sources do not establish a statutory almond-bloom spray ban.
   - A wrong grower or block identity is not corrected under the same `order_id`: export a `CANCELLED` version of the old order and create a new order with a new `order_id`. Changes to block terms, acres, placement window or pesticide restriction keep `order_id` and use a new version.

   **5.3 Placement authorization.**
   - A placement supports acceptance only when it is the current version for its `placement_id`, is `ACTIVE`, cites the current `order_id`/`order_version`, and names the same grower and block as that order.
   - The cooperative should treat a `placed_at` whose local date falls outside the current order’s placement window as a placement deficiency; the only available reason code is `PLACEMENT_INCOMPLETE`, so the acceptance is rejected or held until the order window is revised. This is a local application of the order term, not a separately stated statutory rule.
   - If an order is revised, an existing placement citing the prior order version is no longer current authorization. The beekeeper must send a replacement placement version, or withdraw and reissue under a new `placement_id` if the order, block, apiary lot or placement event time is wrong. The cooperative never edits or creates the beekeeper’s placement.
   - Hives remain in Golden Valley’s custody throughout. A placement confirmation is evidence, not custody.

   **5.4 Certificate eligibility.**
   - A certificate is issued by the county office after a physical inspection; the cooperative does not inspect hives or test samples. County apiary law authorizes inspection of apiaries with notice and allows the beekeeper or representative to be present for internal hive inspection ([FAC §29201](https://california.public.law/codes/food_and_agricultural_code_section_29201)); registration is filed with the county commissioner ([FAC §29043](https://california.public.law/codes/food_and_agricultural_code_section_29043)). The county’s colony-strength inspection is offered as an independent third-party service at grower or beekeeper request ([Stanislaus County Agricultural Commissioner](https://www.stanag.org/apiary-program-information.shtm)).
   - A certificate supports acceptance only when its cited placement version is the current `ACTIVE` placement, the certificate’s own version is current for its `certificate_id`, `certificate_status` is not `VOIDED`, and the acceptance’s `decided_at` local date is not after `valid_until`.
   - A certificate citing a superseded placement is historical and cannot support acceptance. A certificate that arrives before its placement is stored but remains ineligible until the placement is received and current.
   - The shared `certificate_status`, `pest_findings` and `next_action` values are a simulation adaptation of the county inspection result, not a published county certificate schema. The cooperative consumes the county’s findings; it does not recalculate them from the laboratory report.
   - The brief does not define how to choose among multiple certificate IDs for one placement (for example, an initial conditional certificate and a later reinspection certificate). Draft should adopt a deterministic rule—normally the operative certificate is the latest non-voided certificate issued for the current placement, and an older `PASS` must not override a newer `CONDITIONAL` or `FAIL`. This is an unresolved currentness detail.

   **5.5 Acceptance decision and reason.**
   A deterministic local policy consistent with the supplied statuses is:

   | Operative certificate status | Decision | `reason_code` | `reinspection_required_by` |
   |---|---|---|---|
   | `PASS` | `ACCEPTED` | null | null |
   | `CONDITIONAL` | `ACCEPTED_WITH_CONDITIONS` | derived, non-null | required local date |
   | `FAIL` | `REJECTED` | derived, non-null | null |
   | `VOIDED` | no acceptance | — | — |

   Gate failures override the status mapping: if `hives_placed < hives_required`, the acceptance is `REJECTED` with `PLACEMENT_INCOMPLETE` even if the certificate is `PASS`. If the brief permits multiple placements for one order, completeness must be evaluated across the current active placements; the brief does not state that cardinality and Draft must settle it.

   Reason derivation, in order:
   1. Short placement → `PLACEMENT_INCOMPLETE`.
   2. `PESTICIDE_RESIDUE_DETECTED` in `pest_findings` → `PESTICIDE_RESTRICTION_BREACH`.
   3. `colony_strength_avg < 8.0` → `COLONY_STRENGTH_BELOW_MINIMUM`.
   4. Any other pest finding or `next_action != NONE` → `PEST_FINDING_UNRESOLVED`.
   5. If the certificate is `CONDITIONAL` or `FAIL` but no permitted reason can be derived, the cooperative must refuse to export and wait for a corrected certificate; it must not invent a reason code.

   The `8.0`-frame acceptance minimum is a local policy informed by the Almond Board BMP’s eight-frame average ([Almond Board BMP](https://www.almonds.org/sites/default/files/honey_bee_best_management_practices_for_ca_almonds%5B1%5D.pdf)), not a statutory threshold. The county’s `certificate_status` remains its inspection determination.

   `reinspection_required_by` is required only for `ACCEPTED_WITH_CONDITIONS` and is null otherwise. The brief sets no interval; Draft should require an operator-supplied or policy-derived local date. A recommended local consistency rule is that it not exceed the cited certificate’s `valid_until`—the illustrative future acceptance uses 2026-03-05 within a 2026-03-15 validity—but this is not a sourced statutory deadline.

   `decided_at` is UTC and must not precede the cited certificate’s `issued_at`, the placement’s `placed_at`, or the opening instant. An exported acceptance is `FINAL` unless it is a voiding version; a `VOIDED` version preserves the prior decision/reason values but authorizes nothing.

   **5.6 Corrections and recovery.**
   - **Order:** block/acres/window/pesticide changes → new version under the same `order_id`; wrong grower/block identity → `CANCELLED` old order + new `order_id`.
   - **Acceptance:** decision or cited current certificate version changes → new version under the same `acceptance_id`; wrong order or placement → `VOIDED` version of the old acceptance + new `acceptance_id`.
   - **Unsent drafts:** discard locally; no wire and no peer awareness.
   - **Peer evidence:** the cooperative cannot correct a placement or certificate. It preserves the peer’s version and waits for the peer’s `WITHDRAWN`, `VOIDED`, corrected or replacement wire. If a placement is withdrawn or a certificate is corrected/voided, any acceptance relying on it becomes stale; the cooperative must revise or void the acceptance rather than silently leaving it operative.
   - **Certificate replacement ambiguity:** the brief explicitly permits keeping `acceptance_id` when the decision or cited current certificate version changes, and requires a new `acceptance_id` for a wrong order or placement. It does not explicitly state whether replacing a voided certificate with a new `certificate_id`—same order and placement—keeps the old `acceptance_id`. Draft should keep the acceptance ID when only the certificate evidence changes and document the choice; if the certificate was voided because the placement was wrong, the wrong-placement rule controls and a new `acceptance_id` is required.
   - **Cancellation after acceptance:** cancelling an order or withdrawing a placement after a final acceptance makes the acceptance’s predecessor evidence stale. The brief does not define an automatic cascade; Draft should require a linked acceptance revision or void rather than leaving a final acceptance operative.
   - **No payment or custody:** acceptance does not make payment and does not transfer hives. The shared currency is USD, but neither the order nor the acceptance wire carries a monetary amount; do not add price or payment fields.

6. **Reference Data**

   **Cooperative-owned reference rows**

   | ID | Display name | Relationship/use |
   |---|---|---|
   | `GROWER-SC-014` | Riverbend Almond Growers | Member grower; cited by orders and blocks |
   | `BLOCK-SC-221` | Riverbend Block 221 | Grower `GROWER-SC-014`; 38.5 acres; orchard unit for orders |

   **Peer-owned identifiers cited on received wires (read-only, not cooperative reference rows)**

   | ID | Display name | Owner/arrival path |
   |---|---|---|
   | `API-SC-2026-0148` | Golden Valley Apiaries Stanislaus apiary registration | Stanislaus County apiary office; appears on placement and certificate wires |
   | `LOT-GV-07` | Golden Valley Lot 07 | Golden Valley Apiaries; appears on placement and certificate wires |

   These peer-owned identifiers are not eligibility catalogs and are not editable by the cooperative. Later business IDs appearing in wires—`ORD-…`, `PLC-…`, `CERT-…`, `ACC-…`—are records, not reference rows.

   **Local policy parameters**

   | Parameter | Value | Basis |
   |---|---|---|
   | Default hive density | 2.0 hives/acre | Local default informed by Almond Board BMP common practice; not statutory |
   | Acceptance minimum colony strength | 8.0 frames of adult bees | Local acceptance policy informed by the BMP’s eight-frame average; county certificate status remains authoritative |

   No laboratory test-code table is needed because the cooperative never orders or receives laboratory tests; it only sees the certificate’s `lab_report_id` pointer.

7. **Response Examples**

   No public API, OpenAPI document, SDK or verified response envelope exists for this cooperative console. The only fixed wire shapes are the shared handoff payloads in the supplied contract. `ORD-2026-014` v1 is an opening fact and is already sent; the placement, sample, laboratory-report and acceptance payloads in the brief are illustrative future records, not opening presence. Do not copy, replace or extend those wire shapes. Local record, list, pagination and error JSON is left to Draft. The certificate’s `lab_report_id` is only a string pointer; the cooperative has no laboratory-report response to display.