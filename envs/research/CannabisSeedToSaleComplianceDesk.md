**Authoritative source relied upon (no web access):** the Metrc API documentation (api-metrc.com), which is the state-mandated regulatory-compliance tracking platform for legal cannabis used by state enforcement agencies (CO, CA, OR, MA, MD, NV, etc.), and the state Marijuana Enforcement Division rule frameworks it implements (e.g., Colorado 1 CCR 212-2 for testing/stability/destruction). All entities, endpoints, enums, response conventions and rules below trace to that source. Where a state rule window is cited (stability testing, destruction-response, testing hold), it is the state program rule encoded in the Metrc product.

---

## 1. Direction

**CannabisSeedToSaleComplianceDesk** — a single licensed cannabis cultivator-retailer's Metrc seed-to-sale regulatory-compliance desk. It fills the gap that no existing environment covers cannabis/regulated-retail operations or a state-mandated tracking-and-compliance system: it owns the full plant→harvest→package→lab-test→transfer→sale→destruction lifecycle of one vertically integrated operator, with every state advance gated by Metrc's test-hold, stability, expiry and destruction-response rules.

## 2. Overview

The desk is the operator's license-holder view of its state's Metrc instance. It owns a **Facility** (cultivation and retail licenses), its **Strains**, **Locations** (rooms), and **Items** (sellable product definitions). The core resource is the **Plant** lifecycle: plants are created in a **PlantBatch** (vegetative [Metrc `/plants/v1/vegetative/create`] or flowering [`/plants/v1/flowering/create`]), moved through growth phases, and harvested into a **Harvest** [`/harvests/v1/create`]. From harvest the operator creates **Packages** [`/packages/v1/create`], which are the unit of regulatory control: each package carries a `LabTestingState`; a package that has not passed its required tests is on **testing hold** and cannot be transferred or sold. **LabTestResults** drive that state (pass→sellable, fail→destroy). **Transfers** [`/transfers/v1/`] move packages to or from the facility with mandatory testing-hold quarantine on receive. **Sales** [`/sales/v1/transactions`] record retail transactions against tested packages only. **DestructionRequests** and **Waste** records close the lifecycle for failed or expired product and plant waste, each under a state response window. The operator works entirely inside the desk's state; all deadlines are derived on demand against the facility's simulated `today`.

## 3. Entities

- **Facility** — The desk's own licensed operating entity; identity and clock anchor. Fields: `facility_id` (int, autogen), `name` (str, unique Facility name), `license` (object License), `license_number` (str, e.g. `CO-CUL-2023-00001`), `type` (enum LicenseType: Cultivator/Manufacturer/Retailer/Testing Lab/Transporter), `is_active` (bool, true), `sort_order` (int), `today` (date, simulated current date), `policy_windows` (object — the state rule windows: `stability_test_days`, `test_hold_quarantine`, `destruction_response_days`, `transfer_receive_days`, `expiry_days_from_production`). *Source: Metrc GET `/facilities/v1/active`.*

- **License** — The state license attached to the facility. Fields: `id` (int), `number` (str), `type` (enum LicenseType), `business_name` (str), `licensee_type` (str), `effective_start_date` (datetime), `effective_end_date` (datetime|null), `is_active` (bool). *Source: Metrc `/facilities/v1/{id}` license object.*

- **Strain** — A cannabis strain. Fields: `id` (int), `name` (str, unique), `testing_status` (enum StrainTestingStatus: None/Required/NotRequired), `thc_level` (decimal), `cbd_level` (decimal), `indoor` (bool), `outdoor` (bool), `created_at`/`updated_at` (datetime). A `testing_status=Required` strain forces lab testing on its packages. *Source: GET `/strains/v1/active`; POST `/strains/v1/create`.*

- **Location** — A physical room/area within the facility, gating where plants and packages may be placed. Fields: `id` (int), `name` (str, unique Location name), `location_type_id` (int), `for_plant_batches` (bool), `for_plants` (bool), `harvesting_plant_batches` (bool), `harvesting_plants` (bool). *Source: GET `/locations/v1/active`; POST `/locations/v1/create`.*

- **Item** — A sellable product definition (e.g. "Blue Dream Flower 1/8 oz"). Fields: `id` (int), `name` (str, unique), `product_category_type` (enum ProductCategoryType), `quantity_of_children` (decimal), `unit_of_measure` (enum UnitOfMeasure), `unit_thc_level`|`unit_cbd_level` (decimal), `unit_thc_level_unit_of_measure`/`unit_cbd_level_unit_of_measure` (enum: Percent), `is_used` (bool), `is_area_measured` (bool), `is_production_batch` (bool), `default_lab_testing_state` (enum LabTestingState). `is_production_batch=true` items require a production batch and trigger production-batch expiry. *Source: GET `/items/v1/active`; `/items/v1/categories`; POST `/items/v1/create`.*

- **ProductCategory** — Reference definition of a product category that drives lab-testing requirements. Fields: `category_type` (str), `product_category_type` (str), `quantity_type` (enum), `requires_harvest_weights` (bool), `requires_strain` (bool), `requires_condition` (bool), `default_lab_testing_state` (enum LabTestingState). *Source: GET `/items/v1/categories`.*

- **PlantBatch** — A batch of vegetative or flowering plants sharing a strain and location. Fields: `id` (int), `name` (str), `strain` (str), `location` (str), `plant_count` (int), `type` (enum GrowthPhase), `created_at`/`updated_at`. *Source: POST `/plants/v1/vegetative/create`, `/plants/v1/flowering/create`.*

- **Plant** — One tracked plant (or a counted group). Fields: `id` (int), `label` (str, unique plant label), `strain` (str), `room` (object `{Name,Id}`), `plant_batch_id` (int), `type` (enum GrowthPhase), `count` (int), `last_modified` (datetime). *Source: GET `/plants/v1/vegetative`, `/plants/v1/flowering`.*

- **Harvest** — The harvest of a plant batch, the origin of bulk packages. Fields: `id` (int), `name` (str, unique Harvest name), `strain` (str), `room` (object), `harvested_plants` (int), `total_harvest_wet_weight` (decimal, grams), `total_waste_weight` (decimal, grams), `plant_batch_id` (int), `harvest_type` (enum HarvestType: WholePlant/Cut). *Source: GET `/harvests/v1/active`; POST `/harvests/v1/create`.*

- **Package** — The central regulated unit: a testable/sellable container of product. Fields: `id` (int), `label` (str, unique package label), `item` (object `{Id,Name,ProductCategoryType}`), `package_type` (enum PackageType: Bulk/Product/PlantMaterial), `quantity` (decimal), `unit_of_measure` (enum), `lab_testing_state` (enum LabTestingState), `is_production_batch` (bool), `production_batch_id` (int|null), `strain` (str), `batch` (str, production batch name), `source_harvest_id` (int|null), `source_package_id` (int|null), `source_plant_id` (int|null), `patient_license_number` (str|null), `received_datetime` (datetime|null), `finish_date` (datetime|null), `is_on_hold` (bool), `is_quarantine` (bool), `area` (str), `expiration_date` (date|null), `created_at`/`updated_at` (datetime). *Source: GET `/packages/v1/active`; POST `/packages/v1/create`, `/packages/v1/adjust`, `/packages/v1/finish`.*

- **LabTest** — One required analysis type. Fields: `lab_test_id` (int), `name` (enum LabTestAnalysis), `result_passed` (bool), `result_date` (datetime). *Source: GET `/labtests/v1/analyses`.*

- **LabTestResult** — A recorded result on a package. Fields: `package_id` (int), `lab_test_result_id` (int), `lab_test_id` (int), `lab_test_name` (str), `notes` (str), `result` (enum PASS/FAIL), `status` (enum Complete), `result_date` (datetime), `strain` (str), `item` (str), `production_batch` (str|null). *Source: GET `/labtests/v1/results`; POST `/labtests/v1/record`.*

- **Transfer** — A manifest of packages moved between facilities. Fields: `id` (int), `manifest_number` (str, unique), `created_by` (str), `created_datetime` (datetime), `source_facility`/`source_facility_address` (object), `transfer_type` (enum TransferType: Standard/Return), `transfers` (array of TransferDelivery `{Id,DestinationFacility,Packages[]}`). *Source: GET `/transfers/v1/outgoing`, `/transfers/v1/incoming`; POST `/transfers/v1/`.*

- **TransferDelivery** — One leg of a transfer to a destination facility, carrying the shipped packages. Fields: `id` (int), `destination_facility` (object), `recipient_facility_license_number` (str), `vehicle`/`driver` (str|null), `ship_date` (datetime), `received_datetime` (datetime|null), `packages` (array of `{PackageId,PackageLabel,Quantity,UnitOfMeasure}`). *Source: GET `/transfers/v1/{id}`.*

- **Sale** — A retail transaction line against one tested package. Fields: `sale_id` (int), `package_id` (int), `item` (str), `sale_date` (datetime), `quantity` (decimal), `unit_of_measure` (enum), `total_price` (decimal), `patient_license_number` (str|null), `transaction_type` (enum: Retail/Wholesale/Transfer). *Source: GET `/sales/v1/transactions/{date}`; POST `/sales/v1/transactions`.*

- **Waste** — Recorded plant waste (from harvest/manicure). Fields: `id` (int), `plant_waste_type` (enum WasteType: Whole plant/Parts of plant), `waste_date` (datetime), `strain` (str), `harvest_id` (int), `quantity` (decimal), `unit_of_measure` (enum). *Source: GET `/waste/v1/`.*

- **DestructionRequest** — The regulator-gated disposal of plants, packages or waste; carries a response window. Fields: `request_id` (int), `type` (enum: Plant/Package/Waste), `method` (str), `agent_type` (enum DestructionAgentType: Producer/Distributor/Lab/GovernmentAgency), `agent_license` (str), `entity_ref` (string — plant label/package label), `quantity_destroyed` (decimal), `reason_note` (str), `requested_at` (datetime), `response_due_at` (datetime, derived), `status` (enum: Pending/Approved/Denied/Completed). *Source: POST `/plants/v1/destroy/`, `/packages/v1/destroy/` and the state destruction-response rule.*

- **Deadline** — Derived (never stored) dated-obligation row: `deadline_id`, `category` (LabTestHold/StabilityTest/Expiry/TransferReceive/DestructionResponse/PatientHold/Inventory), `subject_type`/`subject_id`, `obligation`, `basis_at`, `due_at`, `hours_remaining`/`days_remaining`, `status`, `consequence`. *Source: the desk's `list_deadlines` derivation over state rules.*

- **ReferenceTable** — Controlled vocabularies and constants served by `get_reference_data` and used to validate every mutation. *Source: Metrc enums.*

## 4. Tools

> Metrc convention: POST mutations return HTTP 200 with an **empty body**; verification is done by re-reading the resource with a GET. Lists are returned as **plain JSON arrays** with camelCase fields (no paging envelope). Errors use the envelope below. Each tool below names its source Metrc endpoint.

1. `get_facility_profile` — Discovery/identity; returns the Facility with licenses, `today`, and the `policy_windows` that every derived deadline reads. Params: none. Returns: Facility object. Source: GET `/facilities/v1/active`.

2. `get_reference_data(table, query?, limit?)` — Serves the lookup tables (license types, growth phases, package types, lab testing states, units of measure, product categories, lab test analyses, transfer types, sale transaction types, waste types, destruction agent types, strain testing statuses, deadline rules). Params: `table` (str, required), `query` (str), `limit` (int). Returns: `{table, total_results, items[]}`. Errors: unknown table → 400.

3. `list_strains(active_only=true, name_query?, limit?)` — Discover strain ids before creating plants/packages. Returns array of Strain. Source: GET `/strains/v1/active`.

4. `create_strain(name, testing_status?, thc_level?, cbd_level?, indoor?, outdoor?)` — Register a strain. Returns HTTP 200 empty; verify via `list_strains`. Errors: duplicate name → 400. Source: POST `/strains/v1/create`.

5. `list_locations(active_only=true, location_type_id?, limit?)` — Discover location ids (rooms) before placing plants or packages. Source: GET `/locations/v1/active`.

6. `create_location(name, location_type_id, for_plants?, for_plant_batches?, harvesting?…)` — Create a room so plants/packages can be placed. Error: duplicate name → 400. Source: POST `/locations/v1/create`.

7. `list_items(active_only=true, product_category_type?, query?, limit?)` — Discover item ids and their `default_lab_testing_state` / `is_production_batch` before packaging. Source: GET `/items/v1/active`.

8. `create_item(name, product_category_type, unit_of_measure, unit_thc_level?, unit_thc_level_unit_of_measure?, is_production_batch?, default_lab_testing_state?, …)` — Define a sellable product. Error: unknown category/unit → 400. Source: POST `/items/v1/create`.

9. `create_plant_batch(type, plant_batch_name, strain, location, plant_count, primary_growth_phase?, …)` — Create a vegetative or flowering plant batch, establishing the batch that later stages harvest. Params: `type` (enum Vegetative|Flowering), `plant_batch_name` (str), `strain` (str), `location` (str), `plant_count` (int), `actual_date` (date, default today). Returns 200 empty; verify via `list_plants`. Errors: closed/unknown location → 400. Source: POST `/plants/v1/vegetative/create` or `/plants/v1/flowering/create`.

10. `list_plants(growth_phase?, room?, strain?, limit?)` — Discover plant ids/labels by phase before moving or harvesting. Returns array of Plant. Source: GET `/plants/v1/vegetative`, `/plants/v1/flowering`.

11. `move_plants_phase(plant_ids[], target_phase, actual_date?)` — Advance plants Vegetative→Flowering (and flowering room change). Returns 200 empty. Error: invalid phase transition → 400. Source: POST `/plants/v1/{id}/changegrowthphase`.

12. `create_harvest(plant_batch_id, strain, plant_count, harvested_wet_weight, harvest_type, waste_weight?, harvested_location?, actual_date?)` — Harvest a plant batch into a Harvest with total wet weight; dry trim moved later. Returns 200 empty. Error: batch already harvested → 400. Source: POST `/harvests/v1/create`.

13. `create_harvest_package(harvest_id, item_id, package_type, quantity, unit_of_measure, strain, location, lab_test_state?, production_batch?, …)` — Create a bulk/product package from a harvest; the item's/category's lab-testing requirement puts it on **testing hold** (`is_quarantine=true`) until tests pass. Returns 200 empty. Errors: item requires testing but no test submitted → package created TestRequired; quantity > harvest weight → 400. Source: POST `/packages/v1/create`.

14. `list_packages(state?, strain?, room?, source_harvest_id?, is_on_hold?, limit?)` — Inventory + work queue; discover package ids, labels, `lab_testing_state`, holds. Returns array of Package. Source: GET `/packages/v1/active`.

15. `get_package(package_id)` — Verification read of one package with its current `lab_testing_state`, holds, batch, expiry, test results folded in. Source: GET `/packages/v1/{id}`.

16. `adjust_package(source_package_id, new_quantity, adjust_quantity?, item_id?, new_label?, …)` — Split a package into a child package (product → pre-rolls, retail splits), inheriting testing state and lock. Returns 200 empty. Error: source on hold or finished → 400. Source: POST `/packages/v1/{id}/adjust`.

17. `finish_package(package_ids[])` — Finish a package (lock quantity, compute expiry for production-batch items), completing curing/drying state. Returns 200 empty. Error: package still on testing hold → 400. Source: POST `/packages/v1/finish`.

18. `submit_lab_test(package_id, lab_test_result_records[])` — Record lab test results (each PASS/FAIL) against a package via `LabTestResultRecords`. All required analyses passed → `TestPassed`, hold released; any FAIL → `TestFailed`, package quarantined and requires destruction/rework. Returns the updated package. Errors: not a required analysis for the package's category → 400; recording on a non-required package → 400. Source: POST `/labtests/v1/record`.

19. `list_lab_test_results(package_id?, strain?, item?, limit?)` — Read recorded results for packages, the verification that a package passed its tests. Returns array of LabTestResult. Source: GET `/labtests/v1/results`.

20. `list_packages_requiring_tests(strain?, item?, limit?)` — The **testing-hold queue**: packages with `LabTestingState` in (NotSubmitted/TestRequired/InProgress/TestFailed) that cannot yet be sold/transferred, plus the state's stability-testing obligation status. Returns array of Package with a derived `tests_pending[]` array naming the required analyses. Derived over package/category state (no single Metrc endpoint; the analyses come from GET `/labtests/v1/analyses`).

21. `create_transfer(transfer_type, destination_facility_license_number, package_ids[], planned_ship_date?, …)` — Create a manifest shipping tested packages out. Errors: any package not `TestPassed` or on hold/expired → 400 (transfer refused). Source: POST `/transfers/v1/`.

22. `list_transfers(direction=outgoing|incoming, source_or_dest_facility_ids[], status?, limit?)` — Discover manifest ids and confirm what was shipped/received. Returns array of Transfer. Source: GET `/transfers/v1/outgoing`, `/transfers/v1/incoming`.

23. `receive_transfer_delivery(transfer_id, delivery_id, received_datetime?, packages_adjustments[])` — Accept an inbound manifest; untested incoming packages are quarantined (testing hold) on receipt and may not be moved/resold until tested. Returns 200 empty. Errors: receiving after the state receive window → 400. Source: POST `/transfers/v1/{id}/deliveries`.

24. `create_sale(sale_date, sale_transactions[])` — Record retail transactions against tested, non-held packages, decrementing package quantity. Errors: package not `TestPassed` or on hold/expired → 400 (sale refused); quantity exceeds available → 400. Source: POST `/sales/v1/transactions`.

25. `destroy_plants(plant_ids[], quantity_destroyed?, reason_note, actual_date?)` — Destroy plants with a state-gated destruction request; requires approved response before completion. Returns 200 empty. Source: POST `/plants/v1/destroy/`.

26. `destroy_package(package_ids[], quantity_destroyed, reason_note, actual_date?, method?)` — Destroy failed/expired package quantity, opening the destruction request / waste record. Errors: destroying a `TestPassed` saleable package without a valid reason code → 400. Source: POST `/packages/v1/destroy/`.

27. `list_destruction_requests(status?, type?, opened_since?, limit?)` — The destruction-response queue: destruction requests awaiting the state agent's ruling within the response window. Returns array of DestructionRequest with `response_due_at`. Source: derived over the destroy endpoints and state response rule.

28. `list_deadlines(category?, subject_id?, horizon_days?, include_overdue?)` — The derived dated-obligation inventory across all packages, transfers and destruction requests (testing holds, stability-test deadlines, expiry, transfer-receive windows, destruction-response windows, patient holds). Returns array of Deadline.

29. `check_compliance(facility_id?, horizon_days?, include_ok?)` — The audit gate recomputing every clock and rule, emitting violations/warnings: untested package sold/transferred, overdue stability test, expired package still in inventory, overdue destruction response, unreceived manifest. Returns `{violations[], warnings[], metrics{total_packages, on_hold_count, test_failed_count, expired_count, destroy_pending_count}}`.

**Representative source operations excluded as peripheral/redundant:** Metrc's full CRUD matrix (rename strains/items/locations, deactivate, harvest-name lookups, `GET /plantbatches/v1/…` history, per-plant additives, patient-specific endpoints, wholesale/transfer sale reporting, the entire per-license admin surface, `/sales/v1/customers` patient management, and the many thin getters) are omitted because they duplicate reads, serve admin-only bookkeeping, or fall outside the core regulated lifecycle.

## 5. State & Rules

**Package `LabTestingState` machine** (Metrc enum): `NotSubmitted → Submitting → InProgress → TestPassed | TestFailed`, with `TestRequired` (set at create when the item/category `default_lab_testing_state` is `TestRequired` or the strain requires testing) and `TestSkipped`/`Inactive` for exempt/retired packages. Transitions are driven by `submit_lab_test`.

**Testing hold (the core rule):** A package whose state is anything other than `TestPassed` (or an allowed `TestSkipped`) is on hold: `is_on_hold=true`, `is_quarantine=true`, and it **cannot be transferred** (`create_transfer` refuses), **cannot be sold** (`create_sale` refuses), and **cannot be finished**. Only recording the last required analysis as PASS releases the hold.

**Required analyses:** Each product category and strain determines the analysis set (cannabinoids, terpenes, residual solvents, pesticides, heavy metals, microbial, mycotoxins, water activity, moisture). `list_packages_requiring_tests` reports any pending required analysis.

**Stability testing (state rule, e.g., flower):** Flower/immature product must complete stability (microbial) testing within the state's stability window — 30 days from packaging (Colorado 1 CCR 212-2) — else the package becomes a `TestRequired`/expiry violation and is blocked from sale. Computed from package `created_at`/finish date against `policy_windows.stability_test_days`.

**Expiry:** Packages on `is_production_batch=true` items (or with `expiration_date`) expire `policy_windows.expiry_days_from_production` days from `finish_date`; an expired package cannot be transferred or sold and appears as a `destroy_package` candidate.

**Production batch:** Packaging an `is_production_batch` item without a production batch id/name is refused; the batch ties child packages to one expiry.

**Transfer receiving:** Inbound manifests must be received within `policy_windows.transfer_receive_days`; untested incoming packages enter quarantine on receipt and inherit the testing hold until `TestPassed`.

**Sales:** A sale line requires `LabTestingState=TestPassed`, non-held, non-expired, and quantity within the package's available quantity; a sale decrements the package quantity (and `adjust_package` is the only path to create a child for retail splits).

**Destruction request window:** Destroying plants or packages opens a state-gated destruction request; the state agent must respond within `policy_windows.destruction_response_days` (30-day convention) before the destruction is `Completed`. Failing/expired product that is neither destroyed nor re-tested appears as `TestFailed`/expired inventory blocking full compliance.

**Lab-test-result discipline:** Recording a FAIL does not immediately force destruction — a re-test (rework) is allowed only within the state's re-test rule; otherwise the package must be destroyed. Unresolved `TestFailed` packages count against `check_compliance` as `test_failed_count`.

**Password/hold integrity:** `adjust_package` and `create_harvest_package` inherit the source's hold and testing state; a child of a held source is itself held, blocking the common laundering path of splitting held product to sell.

## 6. Reference Data

- **`license_type`**: Medical Cultivation, Medical Manufacturer, Medical Retailer, Testing Laboratory, Transporter.
- **`strain_testing_status`**: None, Required, NotRequired.
- **`growth_phase`**: Seedling, Vegetative, Flowering, Harvesting.
- **`harvest_type`**: WholePlant, Cut.
- **`package_type`**: Bulk, Product, PlantMaterial.
- **`lab_testing_state`**: NotSubmitted, Submitting, InProgress, TestPassed, TestFailed, TestRequired, TestSkipped, Inactive.
- **`quantity_type`** (product category): WeightBased, VolumeBased, UnitBased, CountBased.
- **`unit_of_measure`**: Grams, Kilograms, Pounds, Ounces, Each, FluidOunces, Liters, Milliliters, Milligrams.
- **`product_category_type`**: Flower, Shake/Trim, Infused Edible, Infused Non-Edible, Concentrate, Pre-Roll, Immature Plant, Plant Material, Other.
- **`lab_test_analysis`**: Cannabinoids, Terpenes, Residual Solvents, Pesticides, Heavy Metals, Microbiology, Mycotoxins, Water Activity, Moisture Content.
- **`lab_test_result`**: PASS, FAIL.
- **`transfer_type`**: Standard, Return.
- **`destruction_agent_type`**: Producer, Distributor, Lab, GovernmentAgency.
- **`plant_waste_type`**: Whole plant, Parts of plant.
- **`sale_transaction_type`**: Retail, Wholesale, Transfer.
- **`deadline_category`**: LabTestHold, StabilityTest, Expiry, TransferReceive, DestructionResponse, PatientHold, Inventory.
- **`location_type`**: Vegetation, Flowering, Harvest, Storage, Processing, Retail Displays (10 realistic entries).

## 7. Response Examples

**POST create response convention** (e.g., `create_plant_batch`, `create_strain`, `create_harvest`, `create_package`, `adjust_package`, `create_transfer`, `create_sale`, `destroy_*`): Metrc returns `HTTP 200` with an **empty body**; the desk instructs callers to verify with the relevant GET.

**GET /facilities/v1/active → list envelope** (returns a JSON array of facilities):
```json
[
  {
    "Name": "MedPharm Grown",
    "License": {
      "Id": 1,
      "Number": "CO-CUL-2023-00001",
      "EffectiveStartDate": "2023-01-01T00:00:00+00:00",
      "EffectiveEndDate": null,
      "Type": "Medical Cultivation"
    },
    "Type": "Cultivator",
    "IsActive": true,
    "SortOrder": 0
  }
]
```

**GET /strains/v1/active → list body**:
```json
[
  {
    "Id": 12,
    "Name": "Blue Dream",
    "TestingStatus": "Required",
    "ThcLevel": 20.4,
    "CbdLevel": 0.2,
    "Indoor": true,
    "Outdoor": true,
    "CreatedAt": "2024-01-10T14:23:19Z",
    "UpdatedAt": "2024-01-10T14:23:19Z"
  }
]
```

**GET /packages/v1/active → list body** (success/verification):
```json
[
  {
    "Id": 1500,
    "Label": "1A4FF0100000022000003301",
    "Item": { "Id": 88, "Name": "Blue Dream Flower 1/8 oz", "ProductCategoryType": "Flower", "ProductCategoryName": "Flower" },
    "PackageType": "Product",
    "Quantity": 56.0,
    "UnitOfMeasure": "Grams",
    "LabTestingState": "InProgress",
    "IsProductionBatch": false,
    "ProductionBatchId": null,
    "Strain": "Blue Dream",
    "Batch": "PB20240214-01",
    "SourceHarvestId": 91,
    "PatientLicenseNumber": null,
    "ReceivedDateTime": "2024-02-15T10:00:00Z",
    "FinishDate": null,
    "IsOnHold": true,
    "IsQuarantine": true,
    "Area": "Flower Processing",
    "ExpirationDate": null,
    "CreatedAt": "2024-02-15T10:00:00Z",
    "UpdatedAt": "2024-02-15T10:05:00Z"
  }
]
```

**GET /labtests/v1/results → list body** (verification a package passed):
```json
[
  {
    "PackageId": 1500,
    "LabTestResultId": 641,
    "LabTestId": 7,
    "LabTestName": "Potency",
    "Notes": "THC 22.1%, total active 23.0%",
    "Result": "PASS",
    "Status": "Complete",
    "ResultDate": "2024-02-18T11:00:00Z",
    "Strain": "Blue Dream",
    "Item": "Blue Dream Flower 1/8 oz",
    "ProductionBatch": null
  }
]
```

**GET /transfers/v1/outgoing → list body**:
```json
[
  {
    "Id": 401,
    "ManifestNumber": "0000000401",
    "CreatedBy": "Operator Admin",
    "CreatedDateTime": "2024-02-20T15:00:00Z",
    "SourceFacility": { "FacilityId": 1, "FacilityName": "MedPharm Grown" },
    "SourceFacilityAddress": { "Address1": "100 Green Way", "City": "Denver", "State": "CO", "Zip": "80202" },
    "TransferType": "Standard",
    "Transfers": [
      {
        "Id": 4010,
        "DestinationFacility": { "FacilityId": 2, "FacilityName": "MedPharm Retail" },
        "Packages": [ { "PackageId": 1500, "PackageLabel": "1A4FF0100000022000003301", "Quantity": 56.0, "UnitOfMeasure": "Grams" } ]
      }
    ]
  }
]
```

**GET /sales/v1/transactions/2024-03-01 → list body**:
```json
[
  {
    "SaleId": 2050,
    "PackageId": 1621,
    "Item": "Blue Dream Flower 1/8 oz",
    "SaleDate": "2024-03-01T16:30:00Z",
    "Quantity": 3.5,
    "UnitOfMeasure": "Grams",
    "TotalPrice": 35.00,
    "PatientLicenseNumber": "MED-88231",
    "TransactionType": "Retail"
  }
]
```

**Error envelope** (Metrc convention, returned by any refused mutation, e.g. selling a held package):
```json
{
  "Message": "Package 1A4FF0100000022000003301 is currently on a testing hold and cannot be sold until it passes all required lab tests.",
  "StatusCode": 400
}
```

**`list_deadlines` derived row**:
```json
{
  "deadline_id": "dl-1500-stability",
  "category": "StabilityTest",
  "subject_type": "package",
  "subject_id": 1500,
  "obligation": "Submit and pass required stability (microbial) lab test on flower package",
  "basis_at": "2024-02-15T10:00:00Z",
  "due_at": "2024-03-16T10:00:00Z",
  "hours_remaining": 72,
  "status": "pending",
  "consequence": "Package becomes TestRequired/blocked from sale; regulator testing-hold violation"
}
```