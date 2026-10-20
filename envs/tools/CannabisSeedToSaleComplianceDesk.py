from datetime import datetime, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference / enum data
# ---------------------------------------------------------------------------

LICENSE_TYPES = [
    "Medical Cultivation", "Medical Manufacturer", "Medical Retailer",
    "Testing Laboratory", "Transporter",
]
STRAIN_TESTING_STATUSES = ["None", "Required", "NotRequired"]
GROWTH_PHASES = ["Seedling", "Vegetative", "Flowering", "Harvesting"]
HARVEST_TYPES = ["WholePlant", "Cut"]
PACKAGE_TYPES = ["Bulk", "Product", "PlantMaterial"]
LAB_TESTING_STATES = [
    "NotSubmitted", "Submitting", "InProgress", "TestPassed", "TestFailed",
    "TestRequired", "TestSkipped", "Inactive",
]
QUANTITY_TYPES = ["WeightBased", "VolumeBased", "UnitBased", "CountBased"]
UNIT_OF_MEASURE = [
    "Grams", "Kilograms", "Pounds", "Ounces", "Each",
    "FluidOunces", "Liters", "Milliliters", "Milligrams",
]
PRODUCT_CATEGORY_TYPES = [
    "Flower", "Shake/Trim", "Infused Edible", "Infused Non-Edible",
    "Concentrate", "Pre-Roll", "Immature Plant", "Plant Material", "Other",
]
LAB_TEST_ANALYSES = [
    {"lab_test_id": 1, "name": "Cannabinoids"},
    {"lab_test_id": 2, "name": "Terpenes"},
    {"lab_test_id": 3, "name": "Residual Solvents"},
    {"lab_test_id": 4, "name": "Pesticides"},
    {"lab_test_id": 5, "name": "Heavy Metals"},
    {"lab_test_id": 6, "name": "Microbiology"},
    {"lab_test_id": 7, "name": "Mycotoxins"},
    {"lab_test_id": 8, "name": "Water Activity"},
    {"lab_test_id": 9, "name": "Moisture Content"},
]
LAB_TEST_RESULT_VALUES = ["PASS", "FAIL"]
TRANSFER_TYPES = ["Standard", "Return"]
DESTRUCTION_AGENT_TYPES = ["Producer", "Distributor", "Lab", "GovernmentAgency"]
PLANT_WASTE_TYPES = ["Whole plant", "Parts of plant"]
SALE_TRANSACTION_TYPES = ["Retail", "Wholesale", "Transfer"]
DEADLINE_CATEGORIES = [
    "LabTestHold", "StabilityTest", "Expiry", "TransferReceive",
    "DestructionResponse", "PatientHold", "Inventory",
]
LOCATION_TYPES = [
    {"id": 1, "name": "Vegetation"},
    {"id": 2, "name": "Flowering"},
    {"id": 3, "name": "Harvest"},
    {"id": 4, "name": "Storage"},
    {"id": 5, "name": "Processing"},
    {"id": 6, "name": "Retail Displays"},
    {"id": 7, "name": "Mother room"},
    {"id": 8, "name": "Vegetation Plant Waste"},
    {"id": 9, "name": "Flowering Plant Waste"},
    {"id": 10, "name": "Transfer"},
]

# Product categories reference, with testing requirements per category.
PRODUCT_CATEGORIES = {
    "Flower": {
        "category_type": "Flower", "product_category_type": "Flower",
        "quantity_type": "WeightBased", "requires_harvest_weights": True,
        "requires_strain": True, "requires_condition": False,
        "default_lab_testing_state": "TestRequired",
        "required_analyses": ["Cannabinoids", "Microbiology"],
        "stability": True,
    },
    "Shake/Trim": {
        "category_type": "Shake/Trim", "product_category_type": "Shake/Trim",
        "quantity_type": "WeightBased", "requires_harvest_weights": True,
        "requires_strain": True, "requires_condition": False,
        "default_lab_testing_state": "TestRequired",
        "required_analyses": ["Cannabinoids", "Microbiology"],
        "stability": True,
    },
    "Infused Edible": {
        "category_type": "Infused Edible", "product_category_type": "Infused Edible",
        "quantity_type": "WeightBased", "requires_harvest_weights": False,
        "requires_strain": False, "requires_condition": False,
        "default_lab_testing_state": "TestRequired",
        "required_analyses": ["Cannabinoids", "Microbiology", "Residual Solvents"],
        "stability": False,
    },
    "Infused Non-Edible": {
        "category_type": "Infused Non-Edible", "product_category_type": "Infused Non-Edible",
        "quantity_type": "WeightBased", "requires_harvest_weights": False,
        "requires_strain": False, "requires_condition": False,
        "default_lab_testing_state": "TestRequired",
        "required_analyses": ["Cannabinoids", "Microbiology", "Residual Solvents"],
        "stability": False,
    },
    "Concentrate": {
        "category_type": "Concentrate", "product_category_type": "Concentrate",
        "quantity_type": "WeightBased", "requires_harvest_weights": False,
        "requires_strain": False, "requires_condition": False,
        "default_lab_testing_state": "TestRequired",
        "required_analyses": ["Cannabinoids", "Residual Solvents", "Pesticides", "Heavy Metals"],
        "stability": False,
    },
    "Pre-Roll": {
        "category_type": "Pre-Roll", "product_category_type": "Pre-Roll",
        "quantity_type": "UnitBased", "requires_harvest_weights": False,
        "requires_strain": True, "requires_condition": False,
        "default_lab_testing_state": "TestRequired",
        "required_analyses": ["Cannabinoids", "Microbiology"],
        "stability": True,
    },
    "Immature Plant": {
        "category_type": "Immature Plant", "product_category_type": "Immature Plant",
        "quantity_type": "CountBased", "requires_harvest_weights": False,
        "requires_strain": True, "requires_condition": False,
        "default_lab_testing_state": "NotSubmitted",
        "required_analyses": [],
        "stability": True,
    },
    "Plant Material": {
        "category_type": "Plant Material", "product_category_type": "Plant Material",
        "quantity_type": "WeightBased", "requires_harvest_weights": False,
        "requires_strain": True, "requires_condition": False,
        "default_lab_testing_state": "TestRequired",
        "required_analyses": ["Cannabinoids", "Microbiology"],
        "stability": True,
    },
    "Other": {
        "category_type": "Other", "product_category_type": "Other",
        "quantity_type": "WeightBased", "requires_harvest_weights": False,
        "requires_strain": False, "requires_condition": False,
        "default_lab_testing_state": "NotSubmitted",
        "required_analyses": [],
        "stability": False,
    },
}


# ---------------------------------------------------------------------------
# Database Schema (Pydantic models)
# ---------------------------------------------------------------------------

class License(BaseModel):
    """The state license attached to the facility."""
    id: int = Field(..., ge=0, description="License identifier")
    number: str = Field(..., description="State license number")
    type: str = Field(..., description="LicenseType enum")
    business_name: str = Field(..., description="Business name on the license")
    licensee_type: str = Field(..., description="Type of licensee")
    effective_start_date: str = Field(..., description="Datetime the license became effective")
    effective_end_date: Optional[str] = Field(default=None, description="Datetime the license expires, or null")
    is_active: bool = Field(default=True, description="Whether the license is currently active")


class PolicyWindows(BaseModel):
    """State rule windows driving every derived deadline."""
    stability_test_days: int = Field(default=30, ge=0, description="Days within which stability test must complete")
    test_hold_quarantine: bool = Field(default=True, description="Whether untested packages are quarantined")
    destruction_response_days: int = Field(default=30, ge=0, description="Days for state agent to respond to destruction request")
    transfer_receive_days: int = Field(default=30, ge=0, description="Days to receive an inbound transfer")
    expiry_days_from_production: int = Field(default=90, ge=0, description="Days from finish_date to expiry for production-batch items")


class Facility(BaseModel):
    """The desk's own licensed operating entity; identity and clock anchor."""
    facility_id: int = Field(default=1, ge=0, description="Autogenerated unique facility identifier")
    name: str = Field(default="MedPharm Grown", description="Unique facility name")
    license: License = Field(..., description="The License object attached to the facility")
    license_number: str = Field(..., description="State license number")
    type: str = Field(..., description="LicenseType enum")
    is_active: bool = Field(default=True, description="Always true for this facility")
    sort_order: int = Field(default=0, description="Display sort order")
    policy_windows: PolicyWindows = Field(..., description="State rule windows")
    address: Optional[dict] = Field(default=None, description="Source facility address")


class Strain(BaseModel):
    """A cannabis strain defining the required testing status that forces lab testing."""
    id: int = Field(..., ge=0, description="Unique strain identifier")
    name: str = Field(..., description="Unique strain name")
    testing_status: str = Field(..., description="StrainTestingStatus enum")
    thc_level: Optional[float] = Field(default=None, ge=0, description="THC level in percent")
    cbd_level: Optional[float] = Field(default=None, ge=0, description="CBD level in percent")
    indoor: bool = Field(default=False, description="Whether grown indoors")
    outdoor: bool = Field(default=True, description="Whether grown outdoors")
    created_at: str = Field(..., description="Datetime the strain record was created")
    updated_at: str = Field(..., description="Datetime the strain record was last updated")
    is_active: bool = Field(default=True, description="Whether the strain is active")


class Location(BaseModel):
    """A physical room or area in the facility."""
    id: int = Field(..., ge=0, description="Unique location identifier")
    name: str = Field(..., description="Unique location name")
    location_type_id: int = Field(..., ge=1, description="Reference to location_type")
    for_plant_batches: bool = Field(default=False, description="Whether this location can host plant batches")
    for_plants: bool = Field(default=False, description="Whether this location can host individual plants")
    harvesting_plant_batches: bool = Field(default=False, description="Whether this location supports harvesting of plant batches")
    harvesting_plants: bool = Field(default=False, description="Whether this location supports harvesting of individual plants")
    is_active: bool = Field(default=True, description="Whether the location is active")


class Item(BaseModel):
    """A sellable product definition."""
    id: int = Field(..., ge=0, description="Unique item identifier")
    name: str = Field(..., description="Unique item name")
    product_category_type: str = Field(..., description="ProductCategoryType enum")
    quantity_of_children: float = Field(default=0.0, ge=0, description="Quantity of children for count-based items")
    unit_of_measure: str = Field(..., description="UnitOfMeasure enum")
    unit_thc_level: Optional[float] = Field(default=None, ge=0, description="THC level in percent")
    unit_cbd_level: Optional[float] = Field(default=None, ge=0, description="CBD level in percent")
    unit_thc_level_unit_of_measure: Optional[str] = Field(default="Percent", description="Unit for THC level")
    unit_cbd_level_unit_of_measure: Optional[str] = Field(default="Percent", description="Unit for CBD level")
    is_used: bool = Field(default=False, description="Whether this item has been used in a package")
    is_area_measured: bool = Field(default=False, description="Whether quantity is area measured")
    is_production_batch: bool = Field(default=False, description="If true, packaging requires a production batch and triggers expiry")
    default_lab_testing_state: str = Field(default="NotSubmitted", description="Default LabTestingState for packages of this item")
    is_active: bool = Field(default=True, description="Whether the item is active")


class PlantBatch(BaseModel):
    """A batch of vegetative or flowering plants."""
    id: int = Field(..., ge=0, description="Unique plant batch identifier")
    name: str = Field(..., description="Plant batch name")
    strain: str = Field(..., description="Strain name")
    location: str = Field(..., description="Location name")
    plant_count: int = Field(..., ge=0, description="Number of plants in the batch")
    type: str = Field(..., description="GrowthPhase enum: Vegetative, Flowering")
    created_at: str = Field(..., description="Datetime the batch was created")
    updated_at: str = Field(..., description="Datetime the batch was last updated")
    harvested: bool = Field(default=False, description="Whether the batch has been harvested")


class Plant(BaseModel):
    """One tracked plant or counted group."""
    id: int = Field(..., ge=0, description="Unique plant identifier")
    label: str = Field(..., description="Unique plant label")
    strain: str = Field(..., description="Strain name")
    room: dict = Field(..., description="Object with Name and Id of the containing location")
    plant_batch_id: int = Field(..., ge=0, description="Id of the containing plant batch")
    type: str = Field(..., description="GrowthPhase enum")
    count: int = Field(default=1, ge=0, description="Number of plants this record represents")
    last_modified: str = Field(..., description="Datetime the plant was last modified")
    destroyed: bool = Field(default=False, description="Whether the plant has been destroyed")


class Harvest(BaseModel):
    """The harvest of a plant batch; the origin of bulk packages."""
    id: int = Field(..., ge=0, description="Unique harvest identifier")
    name: str = Field(..., description="Unique harvest name")
    strain: str = Field(..., description="Strain name")
    room: dict = Field(..., description="Object with Name and Id of the harvest location")
    harvested_plants: int = Field(..., ge=0, description="Number of plants harvested")
    total_harvest_wet_weight: float = Field(..., ge=0, description="Total wet weight in grams")
    total_waste_weight: float = Field(default=0.0, ge=0, description="Total waste weight in grams")
    plant_batch_id: int = Field(..., ge=0, description="Id of the plant batch harvested")
    harvest_type: str = Field(..., description="HarvestType enum")
    packaged_weight: float = Field(default=0.0, ge=0, description="Weight already packaged from this harvest")


class Package(BaseModel):
    """The central regulated unit whose LabTestingState gates every downstream operation."""
    id: int = Field(..., ge=0, description="Unique package identifier")
    label: str = Field(..., description="Unique package label")
    item: dict = Field(..., description="Object with Id, Name, ProductCategoryType")
    package_type: str = Field(..., description="PackageType enum")
    quantity: float = Field(..., ge=0, description="Available quantity; decremented by sales, splits, and destruction")
    unit_of_measure: str = Field(..., description="UnitOfMeasure enum")
    lab_testing_state: str = Field(..., description="LabTestingState enum")
    is_production_batch: bool = Field(default=False, description="Whether the package is part of a production batch")
    production_batch_id: Optional[int] = Field(default=None, description="Id of the production batch, or null")
    strain: str = Field(..., description="Strain name")
    batch: str = Field(default="", description="Production batch name")
    source_harvest_id: Optional[int] = Field(default=None, description="Id of the origin harvest, or null")
    source_package_id: Optional[int] = Field(default=None, description="Id of the parent package if split, or null")
    source_plant_id: Optional[int] = Field(default=None, description="Id of the source plant, or null")
    patient_license_number: Optional[str] = Field(default=None, description="Patient license number for medical packages, or null")
    received_datetime: Optional[str] = Field(default=None, description="Datetime the package was received, or null")
    finish_date: Optional[str] = Field(default=None, description="Datetime the package was finished, or null")
    is_on_hold: bool = Field(default=False, description="True when the package is on a testing hold or quarantine")
    is_quarantine: bool = Field(default=False, description="True when the package is quarantined pending tests")
    area: str = Field(default="", description="Location area for the package")
    expiration_date: Optional[str] = Field(default=None, description="Expiry date for production-batch items, or null")
    created_at: str = Field(..., description="Datetime the package was created")
    updated_at: str = Field(..., description="Datetime the package was last updated")
    is_inbound: bool = Field(default=False, description="Whether the package arrived via an inbound transfer")


class LabTestResult(BaseModel):
    """A recorded lab test result on a package."""
    package_id: int = Field(..., ge=0, description="Id of the tested package")
    lab_test_result_id: int = Field(..., ge=0, description="Unique lab test result identifier")
    lab_test_id: int = Field(..., ge=0, description="Id of the lab test analysis")
    lab_test_name: str = Field(..., description="Name of the analysis")
    notes: Optional[str] = Field(default=None, description="Free-text notes about the analysis")
    result: str = Field(..., description="PASS or FAIL")
    status: str = Field(default="Complete", description="Complete")
    result_date: str = Field(..., description="Datetime the result was recorded")
    strain: str = Field(..., description="Strain of the tested package")
    item: str = Field(..., description="Item name of the tested package")
    production_batch: Optional[str] = Field(default=None, description="Production batch name, or null")


class TransferPackageRef(BaseModel):
    """A package line within a transfer delivery."""
    PackageId: int = Field(..., ge=0, description="Package id")
    PackageLabel: str = Field(..., description="Package label")
    Quantity: float = Field(..., ge=0, description="Shipped quantity")
    UnitOfMeasure: str = Field(..., description="UnitOfMeasure enum")
    ItemId: Optional[int] = Field(default=None, description="Shipped item id")
    ItemName: Optional[str] = Field(default=None, description="Shipped item name")
    ProductCategoryType: Optional[str] = Field(default=None, description="Shipped item category")
    Strain: Optional[str] = Field(default=None, description="Shipped strain name")


class TransferDelivery(BaseModel):
    """One leg of a transfer to a destination facility."""
    id: int = Field(..., ge=0, description="Unique transfer delivery identifier")
    destination_facility: dict = Field(..., description="Object with FacilityId and FacilityName")
    recipient_facility_license_number: Optional[str] = Field(default=None, description="License number of the recipient")
    vehicle: Optional[str] = Field(default=None, description="Vehicle identifier, or null")
    driver: Optional[str] = Field(default=None, description="Driver name, or null")
    ship_date: str = Field(..., description="Datetime the shipment left")
    received_datetime: Optional[str] = Field(default=None, description="Datetime the shipment was received, or null")
    packages: List[TransferPackageRef] = Field(default_factory=list, description="Packages in this delivery")


class Transfer(BaseModel):
    """A manifest of packages shipped between facilities."""
    id: int = Field(..., ge=0, description="Unique transfer manifest identifier")
    manifest_number: str = Field(..., description="Unique manifest number")
    created_by: str = Field(default="Operator Admin", description="User who created the manifest")
    created_datetime: str = Field(..., description="Datetime the manifest was created")
    source_facility: dict = Field(..., description="Object with FacilityId and FacilityName")
    source_facility_address: Optional[dict] = Field(default=None, description="Address object of the source facility")
    transfer_type: str = Field(..., description="TransferType enum")
    transfers: List[TransferDelivery] = Field(default_factory=list, description="Array of TransferDelivery objects")


class Sale(BaseModel):
    """A retail transaction line against one tested package."""
    sale_id: int = Field(..., ge=0, description="Unique sale line identifier")
    package_id: int = Field(..., ge=0, description="Id of the sold package")
    item: str = Field(..., description="Item name of the sold package")
    sale_date: str = Field(..., description="Datetime of the sale")
    quantity: float = Field(..., ge=0, description="Quantity sold")
    unit_of_measure: str = Field(..., description="UnitOfMeasure enum")
    total_price: float = Field(..., ge=0, description="Total price of the sale line")
    patient_license_number: Optional[str] = Field(default=None, description="Patient license number, or null")
    transaction_type: str = Field(..., description="SaleTransactionType enum")


class Waste(BaseModel):
    """Recorded plant waste from harvest or destruction."""
    id: int = Field(..., ge=0, description="Unique waste record identifier")
    plant_waste_type: str = Field(..., description="WasteType enum")
    waste_date: str = Field(..., description="Datetime the waste was recorded")
    strain: str = Field(..., description="Strain name of the waste")
    harvest_id: Optional[int] = Field(default=None, description="Id of the origin harvest, or null")
    quantity: float = Field(..., ge=0, description="Quantity of waste")
    unit_of_measure: str = Field(..., description="UnitOfMeasure enum")


class DestructionRequest(BaseModel):
    """The regulator-gated disposal of plants, packages or waste."""
    request_id: int = Field(..., ge=0, description="Unique destruction request identifier")
    type: str = Field(..., description="Plant, Package, or Waste")
    method: Optional[str] = Field(default=None, description="Destruction method")
    agent_type: str = Field(default="Producer", description="DestructionAgentType enum")
    agent_license: str = Field(..., description="License number of the destruction agent")
    entity_ref: str = Field(..., description="Plant label or package label being destroyed")
    quantity_destroyed: float = Field(..., ge=0, description="Quantity destroyed")
    reason_note: str = Field(..., description="Reason for destruction")
    requested_at: str = Field(..., description="Datetime the request was opened")
    response_due_at: str = Field(..., description="Datetime by which the state agent must respond")
    status: str = Field(default="Pending", description="Pending, Approved, Denied, or Completed")
    subject_id: Optional[int] = Field(default=None, description="Id of the subject record")


class MainModel(BaseModel):
    """Top-level scenario model holding the full state."""
    current_time: str = Field(default="2024-03-01T00:00:00Z", description="Current time as an ISO-8601 string")
    facility: Facility = Field(
        default_factory=lambda: Facility(
            facility_id=1,
            name="MedPharm Grown",
            license=License(
                id=1, number="CO-CUL-2023-00001", type="Medical Cultivation",
                business_name="MedPharm Grown", licensee_type="Cultivator",
                effective_start_date="2023-01-01T00:00:00+00:00",
                effective_end_date=None, is_active=True,
            ),
            license_number="CO-CUL-2023-00001",
            type="Cultivator",
            is_active=True,
            sort_order=0,
            policy_windows=PolicyWindows(),
            address={"Address1": "100 Green Way", "City": "Denver", "State": "CO", "Zip": "80202"},
        ),
        description="The facility object carrying identity and policy windows",
    )
    next_strain_id: int = Field(default=100, ge=0, description="Next strain id")
    next_location_id: int = Field(default=100, ge=0, description="Next location id")
    next_item_id: int = Field(default=100, ge=0, description="Next item id")
    next_plant_batch_id: int = Field(default=100, ge=0, description="Next plant batch id")
    next_plant_id: int = Field(default=1000, ge=0, description="Next plant id")
    next_harvest_id: int = Field(default=100, ge=0, description="Next harvest id")
    next_package_id: int = Field(default=1500, ge=0, description="Next package id")
    next_transfer_id: int = Field(default=400, ge=0, description="Next transfer manifest id")
    next_transfer_delivery_id: int = Field(default=5000, ge=0, description="Next transfer delivery id")
    next_sale_id: int = Field(default=2000, ge=0, description="Next sale line id")
    next_waste_id: int = Field(default=100, ge=0, description="Next waste record id")
    next_destruction_request_id: int = Field(default=100, ge=0, description="Next destruction request id")
    next_lab_test_result_id: int = Field(default=1000, ge=0, description="Next lab test result id")
    next_production_batch_seq: int = Field(default=1, ge=0, description="Next production batch sequence")
    strains: Dict[int, Strain] = Field(default_factory=dict, description="Strains keyed by id")
    locations: Dict[int, Location] = Field(default_factory=dict, description="Locations keyed by id")
    items: Dict[int, Item] = Field(default_factory=dict, description="Items keyed by id")
    plant_batches: Dict[int, PlantBatch] = Field(default_factory=dict, description="Plant batches keyed by id")
    plants: Dict[int, Plant] = Field(default_factory=dict, description="Plants keyed by id")
    harvests: Dict[int, Harvest] = Field(default_factory=dict, description="Harvests keyed by id")
    packages: Dict[int, Package] = Field(default_factory=dict, description="Packages keyed by id")
    lab_test_results: Dict[int, LabTestResult] = Field(default_factory=dict, description="Lab test results keyed by id")
    transfers: Dict[int, Transfer] = Field(default_factory=dict, description="Transfer manifests keyed by id")
    sales: Dict[int, Sale] = Field(default_factory=dict, description="Sale lines keyed by id")
    waste: Dict[int, Waste] = Field(default_factory=dict, description="Waste records keyed by id")
    destruction_requests: Dict[int, DestructionRequest] = Field(default_factory=dict, description="Destruction requests keyed by id")
    destination_facilities: Dict[str, dict] = Field(default_factory=dict, description="Known destination facilities keyed by license number")


DATABASE_SCHEMA = [
    License, PolicyWindows, Facility, Strain, Location, Item, PlantBatch,
    Plant, Harvest, Package, LabTestResult, TransferPackageRef,
    TransferDelivery, Transfer, Sale, Waste, DestructionRequest, MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/strains", "/locations", "/items", "/plant_batches", "/plants",
        "/harvests", "/packages", "/lab_test_results", "/transfers", "/sales",
        "/waste", "/destruction_requests", "/destination_facilities",
        "/next_strain_id", "/next_location_id", "/next_item_id",
        "/next_plant_batch_id", "/next_plant_id", "/next_harvest_id",
        "/next_package_id", "/next_transfer_id", "/next_transfer_delivery_id",
        "/next_sale_id", "/next_waste_id", "/next_destruction_request_id",
        "/next_lab_test_result_id", "/next_production_batch_seq",
    ],
    "advance": [
        "/current_time", "/facility/policy_windows",
        "/next_production_batch_seq",
    ],
    "protected": [
        "/facility", "/facility/facility_id", "/facility/name",
        "/facility/license", "/facility/license_number", "/facility/type",
        "/facility/is_active", "/facility/sort_order",
        "/packages/*/label", "/plants/*/label", "/strains/*/id",
        "/locations/*/id", "/items/*/id", "/plant_batches/*/id",
        "/harvests/*/id", "/packages/*/id", "/transfers/*/id",
        "/sales/*/sale_id", "/waste/*/id", "/destruction_requests/*/request_id",
    ],
    "collections": {
        "/strains": {"key": "id", "counter": "/next_strain_id"},
        "/locations": {"key": "id", "counter": "/next_location_id"},
        "/items": {"key": "id", "counter": "/next_item_id"},
        "/plant_batches": {"key": "id", "counter": "/next_plant_batch_id"},
        "/plants": {"key": "id", "counter": "/next_plant_id"},
        "/harvests": {"key": "id", "counter": "/next_harvest_id"},
        "/packages": {"key": "id", "counter": "/next_package_id"},
        "/lab_test_results": {"key": "lab_test_result_id", "counter": "/next_lab_test_result_id"},
        "/transfers": {"key": "id", "counter": "/next_transfer_id"},
        "/sales": {"key": "sale_id", "counter": "/next_sale_id"},
        "/waste": {"key": "id", "counter": "/next_waste_id"},
        "/destruction_requests": {"key": "request_id", "counter": "/next_destruction_request_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants across author edits."""
    if mode == "advance":
        return


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

def _parse_dt(value):
    """Parse an ISO-8601 string to datetime."""
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


def _fmt_dt(dt):
    """Format a datetime as an ISO-8601 string with Z suffix."""
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class CannabisSeedToSaleComplianceDesk:
    """A single licensed cannabis cultivator-retailer's Metrc seed-to-sale compliance desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        merged = dict(config)
        # Default facility so an empty-dict world still carries identity and policy windows
        if "facility" not in merged:
            merged["facility"] = {
                "facility_id": 1,
                "name": "MedPharm Grown",
                "license": {
                    "id": 1,
                    "number": "CO-CUL-2023-00001",
                    "type": "Medical Cultivation",
                    "business_name": "MedPharm Grown",
                    "licensee_type": "Cultivator",
                    "effective_start_date": "2023-01-01T00:00:00+00:00",
                    "effective_end_date": None,
                    "is_active": True,
                },
                "license_number": "CO-CUL-2023-00001",
                "type": "Cultivator",
                "is_active": True,
                "sort_order": 0,
                "policy_windows": {
                    "stability_test_days": 30,
                    "test_hold_quarantine": True,
                    "destruction_response_days": 30,
                    "transfer_receive_days": 30,
                    "expiry_days_from_production": 90,
                },
                "address": {"Address1": "100 Green Way", "City": "Denver", "State": "CO", "Zip": "80202"},
            }
        # Seed reference fixtures if none present so the default world can run a full lifecycle
        if not merged.get("strains"):
            merged.setdefault("next_strain_id", 100)
            merged["strains"] = {
                12: {
                    "id": 12, "name": "Blue Dream", "testing_status": "Required",
                    "thc_level": 20.4, "cbd_level": 0.2, "indoor": True, "outdoor": True,
                    "created_at": "2024-01-10T14:23:19Z",
                    "updated_at": "2024-01-10T14:23:19Z", "is_active": True,
                },
                13: {
                    "id": 13, "name": "OG Kush", "testing_status": "None",
                    "thc_level": 18.1, "cbd_level": 0.1, "indoor": True, "outdoor": False,
                    "created_at": "2024-01-11T10:00:00Z",
                    "updated_at": "2024-01-11T10:00:00Z", "is_active": True,
                },
            }
        if not merged.get("locations"):
            merged.setdefault("next_location_id", 100)
            merged["locations"] = {
                1: {"id": 1, "name": "Veg Room A", "location_type_id": 1,
                    "for_plants": True, "for_plant_batches": True},
                5: {"id": 5, "name": "Flower Room A", "location_type_id": 2,
                    "for_plants": True, "for_plant_batches": True},
                6: {"id": 6, "name": "Flower Processing", "location_type_id": 5,
                    "for_plants": False, "for_plant_batches": False},
            }
        if not merged.get("items"):
            merged.setdefault("next_item_id", 100)
            merged["items"] = {
                88: {"id": 88, "name": "Blue Dream Flower 1/8 oz",
                    "product_category_type": "Flower", "unit_of_measure": "Grams",
                    "unit_thc_level": 20.4, "unit_cbd_level": 0.2,
                    "default_lab_testing_state": "TestRequired", "quantity_of_children": 0.0},
                90: {"id": 90, "name": "Blue Dream Pre-Roll 1g",
                    "product_category_type": "Pre-Roll", "unit_of_measure": "Each",
                    "unit_thc_level": 20.4, "unit_cbd_level": 0.2,
                    "default_lab_testing_state": "TestRequired", "quantity_of_children": 1.0},
            }
        if not merged.get("destination_facilities"):
            merged["destination_facilities"] = {
                "CO-CUL-2023-00002": {
                    "facility_id": 2, "name": "MedPharm Retail", "license_number": "CO-CUL-2023-00002",
                }
            }
        # Seed one inbound transfer so receive_transfer_delivery and incoming listing are reachable on the default world
        if not merged.get("transfers"):
            merged.setdefault("next_transfer_id", 400)
            merged.setdefault("next_transfer_delivery_id", 5000)
            merged["transfers"] = {
                401: {
                    "id": 401,
                    "manifest_number": "0000000401",
                    "created_by": "Partner Facility",
                    "created_datetime": "2024-02-25T10:00:00Z",
                    "source_facility": {"FacilityId": 2, "FacilityName": "MedPharm Retail"},
                    "source_facility_address": {"Address1": "1 Retail Row", "City": "Denver", "State": "CO", "Zip": "80202"},
                    "transfer_type": "Standard",
                    "transfers": [
                        {
                            "id": 5001,
                            "destination_facility": {"FacilityId": 1, "FacilityName": "MedPharm Grown"},
                            "recipient_facility_license_number": "CO-CUL-2023-00001",
                            "vehicle": "Van 2", "driver": "K. Sender",
                            "ship_date": "2024-02-25T10:00:00Z",
                            "received_datetime": None,
                            "packages": [
                                {"PackageId": 950, "PackageLabel": "1A4FF0100000022000009500",
                                 "Quantity": 28.0, "UnitOfMeasure": "Grams",
                                 "ItemId": 88, "ItemName": "Blue Dream Flower 1/8 oz",
                                 "ProductCategoryType": "Flower", "Strain": "Blue Dream"}
                            ],
                        }
                    ],
                }
            }
        self.config = MainModel(**merged)

    # --- helpers ----------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _parse_now(self):
        return _parse_dt(self._now())

    def _today_date_str(self) -> str:
        return _parse_dt(self._now()).date().isoformat()

    def _policy(self):
        return self.config.facility.policy_windows

    def _add_days(self, dt_str: str, days: int) -> str:
        return _fmt_dt(_parse_dt(dt_str) + timedelta(days=days))

    def _hours_between(self, from_dt: str, to_dt: str) -> float:
        return (_parse_dt(to_dt) - _parse_dt(from_dt)).total_seconds() / 3600.0

    def _days_between(self, from_dt: str, to_dt: str) -> float:
        return self._hours_between(from_dt, to_dt) / 24.0

    def _category_required_analyses(self, category: str) -> List[str]:
        cat = PRODUCT_CATEGORIES.get(category, {})
        return list(cat.get("required_analyses", []))

    def _category_default_state(self, category: str) -> str:
        cat = PRODUCT_CATEGORIES.get(category, {})
        return cat.get("default_lab_testing_state", "NotSubmitted")

    def _category_stability(self, category: str) -> bool:
        cat = PRODUCT_CATEGORIES.get(category, {})
        return bool(cat.get("stability", False))

    def _strain_requires_testing(self, strain_name: str) -> bool:
        for s in self.config.strains.values():
            if s.name == strain_name and s.testing_status == "Required":
                return True
        return False

    def _package_required_analyses(self, package: Package) -> List[str]:
        """The set of required analysis names for the given package."""
        req = set(self._category_required_analyses(package.item.get("ProductCategoryType", "")))
        # Strain Required forces testing even if category doesn't list analyses
        if not req and self._strain_requires_testing(package.strain):
            req = set(["Cannabinoids", "Microbiology"])
        return sorted(req)

    def _analysis_id_by_name(self, name: str) -> int:
        for a in LAB_TEST_ANALYSES:
            if a["name"] == name:
                return a["lab_test_id"]
        return 0

    def _recorded_passed_analyses(self, package_id: int) -> set:
        passed = set()
        for r in self.config.lab_test_results.values():
            if r.package_id == package_id and r.result == "PASS":
                passed.add(r.lab_test_name)
        return passed

    def _is_expired(self, package: Package) -> bool:
        if package.expiration_date:
            expiry = _parse_dt(package.expiration_date)
            if self._parse_now() >= expiry:
                return True
        return False

    def _is_on_hold(self, package: Package) -> bool:
        return package.lab_testing_state not in ("TestPassed", "TestSkipped")

    def _refresh_hold(self, package: Package) -> None:
        hold = self._is_on_hold(package)
        package.is_on_hold = hold
        package.is_quarantine = hold or False

    def _next_package_label(self) -> str:
        return "1A4FF010000002200000%04d" % self.config.next_package_id

    def _next_plant_label(self) -> str:
        return "1A4FF010000002200000%04d" % self.config.next_plant_id

    def _production_batch_name(self) -> str:
        seq = self.config.next_production_batch_seq
        self.config.next_production_batch_seq += 1
        today = self._today_date_str().replace("-", "")
        return f"PB{today}-{seq:02d}"

    def _package_item_block(self, item: Item) -> dict:
        cat = PRODUCT_CATEGORIES.get(item.product_category_type, {})
        return {
            "Id": item.id,
            "Name": item.name,
            "ProductCategoryType": item.product_category_type,
            "ProductCategoryName": cat.get("product_category_type", item.product_category_type),
        }

    def _package_to_dict(self, package: Package) -> dict:
        d = package.model_dump()
        d["tests_pending"] = self._pending_analyses(package)
        return d

    def _pending_analyses(self, package: Package) -> List[str]:
        if package.lab_testing_state in ("TestPassed", "TestSkipped", "Inactive"):
            return []
        req = self._package_required_analyses(package)
        passed = self._recorded_passed_analyses(package.id)
        return [a for a in req if a not in passed]

    def _error(self, message: str, code: int = 400) -> dict:
        return {"Message": message, "StatusCode": code}

    def _resolve_location(self, name: str):
        for loc in self.config.locations.values():
            if loc.name == name:
                return loc
        return None

    def _resolve_strain(self, name: str):
        for s in self.config.strains.values():
            if s.name == name:
                return s
        return None

    def _resolve_item(self, name: str):
        for it in self.config.items.values():
            if it.name == name:
                return it
        return None

    def _transfer_derived(self, transfer: Transfer) -> dict:
        return transfer.model_dump()

    # --- Discovery tools --------------------------------------------------

    @tool
    def get_facility_profile(self) -> dict:
        """Return the facility with license, today, and policy windows.

        Args:
            None

        Returns:
            The Facility object.
        """
        facility = self.config.facility
        data = facility.model_dump()
        data["today"] = self._today_date_str()
        return data

    @tool
    def get_reference_data(self, table: str, query: Optional[str] = None,
                           limit: Optional[int] = None) -> dict:
        """Serve controlled vocabularies and constants.

        Args:
            table: Lookup table name.
            query: Optional search substring.
            limit: Maximum items to return.

        Returns:
            {table, total_results, items[]}.
        """
        tables = {
            "license_type": [{"id": i + 1, "name": t} for i, t in enumerate(LICENSE_TYPES)],
            "strain_testing_status": [{"name": t} for t in STRAIN_TESTING_STATUSES],
            "growth_phase": [{"name": t} for t in GROWTH_PHASES],
            "harvest_type": [{"name": t} for t in HARVEST_TYPES],
            "package_type": [{"name": t} for t in PACKAGE_TYPES],
            "lab_testing_state": [{"name": t} for t in LAB_TESTING_STATES],
            "quantity_type": [{"name": t} for t in QUANTITY_TYPES],
            "unit_of_measure": [{"name": t} for t in UNIT_OF_MEASURE],
            "product_category_type": [{"name": t} for t in PRODUCT_CATEGORY_TYPES],
            "lab_test_analysis": list(LAB_TEST_ANALYSES),
            "lab_test_result": [{"name": t} for t in LAB_TEST_RESULT_VALUES],
            "transfer_type": [{"name": t} for t in TRANSFER_TYPES],
            "destruction_agent_type": [{"name": t} for t in DESTRUCTION_AGENT_TYPES],
            "plant_waste_type": [{"name": t} for t in PLANT_WASTE_TYPES],
            "sale_transaction_type": [{"name": t} for t in SALE_TRANSACTION_TYPES],
            "deadline_category": [{"name": t} for t in DEADLINE_CATEGORIES],
            "location_type": [{"id": t["id"], "name": t["name"]} for t in LOCATION_TYPES],
        }
        if table not in tables:
            return self._error(f"Unknown reference table '{table}'")
        items = tables[table]
        if query:
            items = [i for i in items if query.lower() in str(i.get("name", "")).lower()]
        total = len(items)
        if limit is not None and limit >= 0:
            items = items[:limit]
        return {"table": table, "total_results": total, "items": items}

    @tool
    def list_strains(self, active_only: bool = True, name_query: Optional[str] = None,
                     limit: Optional[int] = None) -> list:
        """Discover strain ids and testing_status.

        Args:
            active_only: Only return active strains.
            name_query: Search substring for strain name.
            limit: Maximum strains to return.

        Returns:
            Array of Strain.
        """
        rows = [s for s in self.config.strains.values()]
        if active_only:
            rows = [s for s in rows if s.is_active]
        if name_query:
            rows = [s for s in rows if name_query.lower() in s.name.lower()]
        rows.sort(key=lambda s: s.id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [s.model_dump() for s in rows]

    @tool
    def create_strain(self, name: str, testing_status: str = "None",
                      thc_level: Optional[float] = None, cbd_level: Optional[float] = None,
                      indoor: bool = False, outdoor: bool = True) -> dict:
        """Register a strain.

        Args:
            name: Unique strain name.
            testing_status: StrainTestingStatus enum.
            thc_level: THC level in percent.
            cbd_level: CBD level in percent.
            indoor: Whether grown indoors.
            outdoor: Whether grown outdoors.

        Returns:
            Empty dict (HTTP 200); verify via list_strains.
        """
        if testing_status not in STRAIN_TESTING_STATUSES:
            return self._error(f"Strain testing status '{testing_status}' is not valid.")
        if thc_level is not None and thc_level < 0:
            return self._error("thc_level must be non-negative.")
        if cbd_level is not None and cbd_level < 0:
            return self._error("cbd_level must be non-negative.")
        for s in self.config.strains.values():
            if s.name == name:
                return self._error(f"A strain with the name '{name}' already exists.")
        sid = self.config.next_strain_id
        self.config.next_strain_id += 1
        now = self._now()
        strain = Strain(
            id=sid, name=name, testing_status=testing_status,
            thc_level=thc_level, cbd_level=cbd_level,
            indoor=indoor, outdoor=outdoor, created_at=now, updated_at=now,
        )
        self.config.strains[sid] = strain
        return {}

    @tool
    def list_locations(self, active_only: bool = True, location_type_id: Optional[int] = None,
                       limit: Optional[int] = None) -> list:
        """Discover location ids and room capability flags.

        Args:
            active_only: Only return active locations.
            location_type_id: Filter by location type.
            limit: Maximum locations to return.

        Returns:
            Array of Location.
        """
        rows = [l for l in self.config.locations.values()]
        if active_only:
            rows = [l for l in rows if l.is_active]
        if location_type_id is not None:
            rows = [l for l in rows if l.location_type_id == location_type_id]
        rows.sort(key=lambda l: l.id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [l.model_dump() for l in rows]

    @tool
    def create_location(self, name: str, location_type_id: int, for_plants: bool = False,
                        for_plant_batches: bool = False, harvesting_plants: bool = False,
                        harvesting_plant_batches: bool = False) -> dict:
        """Create a room so plants and packages can be placed.

        Args:
            name: Unique location name.
            location_type_id: Reference to location_type table.
            for_plants: Whether the location can host individual plants.
            for_plant_batches: Whether the location can host plant batches.
            harvesting_plants: Whether this location supports plant harvesting.
            harvesting_plant_batches: Whether this location supports plant-batch harvesting.

        Returns:
            Empty dict (HTTP 200); verify via list_locations.
        """
        for l in self.config.locations.values():
            if l.name == name:
                return self._error(f"A location with the name '{name}' already exists.")
        if not any(location_type_id == t["id"] for t in LOCATION_TYPES):
            return self._error(f"Location type id '{location_type_id}' is not valid.")
        lid = self.config.next_location_id
        self.config.next_location_id += 1
        self.config.locations[lid] = Location(
            id=lid, name=name, location_type_id=location_type_id,
            for_plants=for_plants, for_plant_batches=for_plant_batches,
            harvesting_plants=harvesting_plants,
            harvesting_plant_batches=harvesting_plant_batches,
        )
        return {}

    @tool
    def list_items(self, active_only: bool = True, product_category_type: Optional[str] = None,
                   query: Optional[str] = None, limit: Optional[int] = None) -> list:
        """Discover item ids, default_lab_testing_state, and is_production_batch.

        Args:
            active_only: Only return active items.
            product_category_type: Filter by ProductCategoryType.
            query: Search substring for item name.
            limit: Maximum items to return.

        Returns:
            Array of Item.
        """
        rows = [i for i in self.config.items.values()]
        if active_only:
            rows = [i for i in rows if i.is_active]
        if product_category_type:
            rows = [i for i in rows if i.product_category_type == product_category_type]
        if query:
            rows = [i for i in rows if query.lower() in i.name.lower()]
        rows.sort(key=lambda i: i.id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [i.model_dump() for i in rows]

    @tool
    def create_item(self, name: str, product_category_type: str, unit_of_measure: str,
                    unit_thc_level: Optional[float] = None, unit_thc_level_unit_of_measure: str = "Percent",
                    unit_cbd_level: Optional[float] = None, unit_cbd_level_unit_of_measure: str = "Percent",
                    is_production_batch: bool = False,
                    default_lab_testing_state: str = "NotSubmitted") -> dict:
        """Define a sellable product.

        Args:
            name: Unique item name.
            product_category_type: ProductCategoryType enum.
            unit_of_measure: UnitOfMeasure enum.
            unit_thc_level: THC level in percent.
            unit_thc_level_unit_of_measure: Percent.
            unit_cbd_level: CBD level in percent.
            unit_cbd_level_unit_of_measure: Percent.
            is_production_batch: If true, packaging requires a production batch and triggers expiry.
            default_lab_testing_state: Default LabTestingState.

        Returns:
            Empty dict (HTTP 200); verify via list_items.
        """
        if product_category_type not in PRODUCT_CATEGORY_TYPES:
            return self._error(f"Product category type '{product_category_type}' is not valid.")
        if unit_of_measure not in UNIT_OF_MEASURE:
            return self._error(f"Unit of measure '{unit_of_measure}' is not valid.")
        if default_lab_testing_state not in ("TestRequired", "NotSubmitted"):
            return self._error(f"Default lab testing state '{default_lab_testing_state}' is not valid.")
        if unit_thc_level is not None and unit_thc_level < 0:
            return self._error("unit_thc_level must be non-negative.")
        if unit_cbd_level is not None and unit_cbd_level < 0:
            return self._error("unit_cbd_level must be non-negative.")
        for i in self.config.items.values():
            if i.name == name:
                return self._error(f"An item with the name '{name}' already exists.")
        iid = self.config.next_item_id
        self.config.next_item_id += 1
        self.config.items[iid] = Item(
            id=iid, name=name, product_category_type=product_category_type,
            unit_of_measure=unit_of_measure,
            unit_thc_level=unit_thc_level,
            unit_thc_level_unit_of_measure=unit_thc_level_unit_of_measure,
            unit_cbd_level=unit_cbd_level,
            unit_cbd_level_unit_of_measure=unit_cbd_level_unit_of_measure,
            is_production_batch=is_production_batch,
            default_lab_testing_state=default_lab_testing_state,
        )
        return {}

    # --- Plants -----------------------------------------------------------

    @tool
    def create_plant_batch(self, type: str, plant_batch_name: str, strain: str,
                           location: str, plant_count: int,
                           primary_growth_phase: Optional[str] = None,
                           actual_date: Optional[str] = None) -> dict:
        """Create a vegetative or flowering plant batch.

        Args:
            type: GrowthPhase: Vegetative or Flowering.
            plant_batch_name: Name of the plant batch.
            strain: Strain name.
            location: Location name.
            plant_count: Number of plants in the batch.
            primary_growth_phase: Primary growth phase for flowering batches.
            actual_date: Date of the planting, defaults to today.

        Returns:
            Empty dict (HTTP 200); verify via list_plants.
        """
        if type not in ("Vegetative", "Flowering"):
            return self._error(f"Growth phase '{type}' is not valid.")
        loc = self._resolve_location(location)
        if loc is None:
            return self._error(f"Location '{location}' was not found.")
        if not loc.for_plant_batches:
            return self._error(f"Location '{location}' is closed for plant batches.")
        if self._resolve_strain(strain) is None:
            return self._error(f"Strain '{strain}' was not found.")
        if plant_count is None or plant_count < 1:
            return self._error("plant_count must be a positive integer.")
        bid = self.config.next_plant_batch_id
        self.config.next_plant_batch_id += 1
        now = self._now()
        self.config.plant_batches[bid] = PlantBatch(
            id=bid, name=plant_batch_name, strain=strain, location=location,
            plant_count=plant_count, type=type, created_at=now, updated_at=now,
        )
        # Create individual plant records
        for _ in range(plant_count):
            pid = self.config.next_plant_id
            self.config.next_plant_id += 1
            self.config.plants[pid] = Plant(
                id=pid, label=self._next_plant_label_for(pid), strain=strain,
                room={"Name": location, "Id": loc.id},
                plant_batch_id=bid, type=type, count=1,
                last_modified=now,
            )
        return {}

    def _next_plant_label_for(self, pid: int) -> str:
        return "1A4FF010000002200000%04d" % pid

    @tool
    def list_plants(self, growth_phase: Optional[str] = None, room: Optional[str] = None,
                    strain: Optional[str] = None, limit: Optional[int] = None) -> list:
        """Discover plant ids and labels by growth phase.

        Args:
            growth_phase: GrowthPhase: Vegetative or Flowering.
            room: Room name filter.
            strain: Strain name filter.
            limit: Maximum plants to return.

        Returns:
            Array of Plant.
        """
        rows = [p for p in self.config.plants.values() if not p.destroyed]
        if growth_phase:
            rows = [p for p in rows if p.type == growth_phase]
        if room:
            rows = [p for p in rows if p.room.get("Name") == room]
        if strain:
            rows = [p for p in rows if p.strain == strain]
        rows.sort(key=lambda p: p.id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [p.model_dump() for p in rows]

    @tool
    def move_plants_phase(self, plant_ids: List[int], target_phase: str,
                          actual_date: Optional[str] = None) -> dict:
        """Advance plants from Vegetative to Flowering.

        Args:
            plant_ids: List of plant ids to move.
            target_phase: Target GrowthPhase (Flowering).
            actual_date: Date of the move, defaults to today.

        Returns:
            Empty dict (HTTP 200); verify via list_plants.
        """
        if target_phase != "Flowering":
            return self._error(f"Plants cannot transition to '{target_phase}'.")
        for pid in plant_ids:
            plant = self.config.plants.get(pid)
            if plant is None or plant.destroyed:
                return self._error(f"Plant {pid} was not found.")
            if plant.type == "Flowering":
                continue
            if plant.type != "Vegetative":
                return self._error(f"Plants cannot transition from {plant.type} to Flowering.")
        now = self._now()
        for pid in plant_ids:
            plant = self.config.plants[pid]
            plant.type = "Flowering"
            plant.last_modified = now
        return {}

    @tool
    def create_harvest(self, plant_batch_id: int, strain: str, plant_count: int,
                       harvested_wet_weight: float, harvest_type: str,
                       waste_weight: float = 0.0, harvested_location: Optional[str] = None,
                       actual_date: Optional[str] = None) -> dict:
        """Harvest a plant batch into a Harvest record.

        Args:
            plant_batch_id: Id of the plant batch to harvest.
            strain: Strain name.
            plant_count: Number of plants harvested.
            harvested_wet_weight: Total wet weight in grams.
            harvest_type: HarvestType: WholePlant or Cut.
            waste_weight: Waste weight in grams, creates a Waste record.
            harvested_location: Location where the harvest happened.
            actual_date: Date of the harvest, defaults to today.

        Returns:
            Empty dict (HTTP 200); verify via create_harvest_package.
        """
        if harvest_type not in HARVEST_TYPES:
            return self._error(f"Harvest type '{harvest_type}' is not valid.")
        batch = self.config.plant_batches.get(plant_batch_id)
        if batch is None:
            return self._error(f"Plant batch {plant_batch_id} was not found.")
        if batch.harvested:
            return self._error(f"Plant batch {plant_batch_id} has already been harvested.")
        if batch.strain != strain:
            return self._error(f"Plant batch {plant_batch_id} is strain '{batch.strain}', not '{strain}'.")
        if plant_count is None or plant_count < 1 or plant_count > batch.plant_count:
            return self._error(f"plant_count must be between 1 and {batch.plant_count}.")
        if harvested_wet_weight is None or harvested_wet_weight < 0:
            return self._error("harvested_wet_weight must be non-negative.")
        if waste_weight is None or waste_weight < 0:
            return self._error("waste_weight must be non-negative.")
        if harvested_location is not None and self._resolve_location(harvested_location) is None:
            return self._error(f"Location '{harvested_location}' was not found.")
        now = self._now()
        loc_name = harvested_location or batch.location
        loc = self._resolve_location(loc_name)
        hid = self.config.next_harvest_id
        self.config.next_harvest_id += 1
        self.config.harvests[hid] = Harvest(
            id=hid, name=f"H-{hid:04d}", strain=strain,
            room={"Name": loc_name, "Id": loc.id if loc else None},
            harvested_plants=plant_count,
            total_harvest_wet_weight=harvested_wet_weight,
            total_waste_weight=waste_weight,
            plant_batch_id=plant_batch_id, harvest_type=harvest_type,
        )
        batch.harvested = True
        batch.updated_at = now
        # Move the batch's plants to Harvesting/harvested state
        for p in self.config.plants.values():
            if p.plant_batch_id == plant_batch_id and not p.destroyed:
                p.type = "Harvesting"
                p.last_modified = now
        # Waste record for waste_weight
        if waste_weight and waste_weight > 0:
            wid = self.config.next_waste_id
            self.config.next_waste_id += 1
            self.config.waste[wid] = Waste(
                id=wid, plant_waste_type="Parts of plant", waste_date=now,
                strain=strain, harvest_id=hid, quantity=waste_weight,
                unit_of_measure="Grams",
            )
        return {}

    # --- Packages ---------------------------------------------------------

    @tool
    def create_harvest_package(self, harvest_id: int, item_id: int, package_type: str,
                               quantity: float, unit_of_measure: str, strain: str,
                               location: str, lab_test_state: Optional[str] = None,
                               production_batch: Optional[str] = None) -> dict:
        """Create a bulk or product package from a harvest.

        Args:
            harvest_id: Id of the source harvest.
            item_id: Id of the product item.
            package_type: PackageType: Bulk or Product.
            quantity: Quantity in unit_of_measure.
            unit_of_measure: UnitOfMeasure enum.
            strain: Strain name.
            location: Location name.
            lab_test_state: Overrides default testing state when allowed.
            production_batch: Production batch name or id, required for production-batch items.

        Returns:
            Empty dict (HTTP 200); verify via list_packages.
        """
        if package_type not in ("Bulk", "Product"):
            return self._error(f"Package type '{package_type}' is not valid.")
        if unit_of_measure not in UNIT_OF_MEASURE:
            return self._error(f"Unit of measure '{unit_of_measure}' is not valid.")
        harvest = self.config.harvests.get(harvest_id)
        if harvest is None:
            return self._error(f"Harvest {harvest_id} was not found.")
        item = self.config.items.get(item_id)
        if item is None:
            return self._error(f"Item {item_id} was not found.")
        if harvest.strain != strain:
            return self._error(f"Harvest {harvest_id} is strain '{harvest.strain}', not '{strain}'.")
        loc = self._resolve_location(location)
        if loc is None:
            return self._error(f"Location '{location}' was not found.")
        if quantity is None or quantity <= 0:
            return self._error("quantity must be positive.")
        remaining = harvest.total_harvest_wet_weight - harvest.packaged_weight
        if quantity > remaining:
            return self._error(
                f"Quantity {quantity} exceeds the harvest's remaining wet weight {remaining:.2f}g.")
        if item.is_production_batch and not production_batch:
            return self._error(f"Item '{item.name}' requires a production batch.")
        # Determine testing state
        state = lab_test_state
        if state is None:
            if item.default_lab_testing_state == "TestRequired" or \
               self._category_default_state(item.product_category_type) == "TestRequired" or \
               self._strain_requires_testing(strain):
                state = "TestRequired"
            else:
                state = "NotSubmitted"
        if state not in LAB_TESTING_STATES:
            return self._error(f"Lab testing state '{state}' is not valid.")
        on_hold = state not in ("TestPassed", "TestSkipped")
        now = self._now()
        pid = self.config.next_package_id
        self.config.next_package_id += 1
        production_batch_id = None
        batch_name = ""
        if item.is_production_batch:
            production_batch_id = self.config.next_production_batch_seq
            batch_name = production_batch
            self.config.next_production_batch_seq += 1
        self.config.packages[pid] = Package(
            id=pid, label=self._next_package_label_for(pid),
            item=self._package_item_block(item),
            package_type=package_type, quantity=quantity,
            unit_of_measure=unit_of_measure, lab_testing_state=state,
            is_production_batch=item.is_production_batch,
            production_batch_id=production_batch_id,
            strain=strain, batch=batch_name,
            source_harvest_id=harvest_id,
            is_on_hold=on_hold, is_quarantine=on_hold,
            area=location, created_at=now, updated_at=now,
        )
        harvest.packaged_weight += quantity
        item.is_used = True
        return {}

    def _next_package_label_for(self, pid: int) -> str:
        return "1A4FF010000002200000%04d" % pid

    @tool
    def list_packages(self, state: Optional[str] = None, strain: Optional[str] = None,
                      room: Optional[str] = None, source_harvest_id: Optional[int] = None,
                      is_on_hold: Optional[bool] = None, limit: Optional[int] = None) -> list:
        """Inventory and work queue: discover package ids, labels, and holds.

        Args:
            state: Filter by LabTestingState.
            strain: Filter by strain name.
            room: Filter by area/location.
            source_harvest_id: Filter by origin harvest.
            is_on_hold: Filter by hold status.
            limit: Maximum packages to return.

        Returns:
            Array of Package.
        """
        rows = [p for p in self.config.packages.values()]
        if state:
            rows = [p for p in rows if p.lab_testing_state == state]
        if strain:
            rows = [p for p in rows if p.strain == strain]
        if room:
            rows = [p for p in rows if p.area == room]
        if source_harvest_id is not None:
            rows = [p for p in rows if p.source_harvest_id == source_harvest_id]
        if is_on_hold is not None:
            rows = [p for p in rows if p.is_on_hold == is_on_hold]
        rows.sort(key=lambda p: p.id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [self._package_to_dict(p) for p in rows]

    @tool
    def get_package(self, package_id: int) -> dict:
        """Verification read of one package with full current state.

        Args:
            package_id: Id of the package to read.

        Returns:
            The full Package object.
        """
        package = self.config.packages.get(package_id)
        if package is None:
            return self._error(f"Package {package_id} was not found.", 404)
        return self._package_to_dict(package)

    @tool
    def adjust_package(self, source_package_id: int, new_quantity: float,
                       adjust_quantity: Optional[float] = None,
                       item_id: Optional[int] = None, new_label: Optional[str] = None) -> dict:
        """Split a package into a child package.

        Args:
            source_package_id: Id of the package to split.
            new_quantity: New quantity of the source package after the split.
            adjust_quantity: Quantity moved into the child package.
            item_id: Item id for the child package, if different.
            new_label: Label prefix for the child package.

        Returns:
            Empty dict (HTTP 200); verify via list_packages.
        """
        src = self.config.packages.get(source_package_id)
        if src is None:
            return self._error(f"Package {source_package_id} was not found.", 404)
        if self._is_on_hold(src):
            return self._error(
                f"Package {src.label} is on a testing hold and cannot be adjusted.")
        if src.finish_date:
            return self._error(f"Package {src.label} is finished and cannot be adjusted.")
        if new_quantity is None or new_quantity < 0:
            return self._error("new_quantity must be non-negative.")
        if new_quantity > src.quantity:
            return self._error(
                f"new_quantity {new_quantity} exceeds source quantity {src.quantity}.")
        child_qty = src.quantity - new_quantity
        if adjust_quantity is not None:
            if adjust_quantity < 0:
                return self._error("adjust_quantity must be non-negative.")
            child_qty = adjust_quantity
            new_qty = src.quantity - child_qty
            if new_qty < 0:
                return self._error("adjust_quantity exceeds source quantity.")
            new_quantity = new_qty
        if child_qty <= 0:
            return self._error("adjust_quantity must be positive.")
        item = self.config.items.get(src.item.get("Id"))
        if item_id is not None:
            item = self.config.items.get(item_id)
            if item is None:
                return self._error(f"Item {item_id} was not found.")
        now = self._now()
        pid = self.config.next_package_id
        self.config.next_package_id += 1
        src.quantity = round(new_quantity, 4)
        src.updated_at = now
        child_item_block = item.model_dump() if item else src.item
        child_block = {
            "Id": child_item_block.get("id", src.item.get("Id")),
            "Name": child_item_block.get("name", src.item.get("Name")),
            "ProductCategoryType": child_item_block.get("product_category_type", src.item.get("ProductCategoryType")),
            "ProductCategoryName": child_item_block.get("product_category_type", src.item.get("ProductCategoryType")),
        }
        self.config.packages[pid] = Package(
            id=pid, label=self._next_package_label_for(pid),
            item=child_block,
            package_type=src.package_type, quantity=child_qty,
            unit_of_measure=src.unit_of_measure,
            lab_testing_state=src.lab_testing_state,
            is_production_batch=src.is_production_batch,
            production_batch_id=src.production_batch_id,
            strain=src.strain, batch=src.batch,
            source_harvest_id=src.source_harvest_id,
            source_package_id=source_package_id,
            patient_license_number=src.patient_license_number,
            received_datetime=src.received_datetime,
            finish_date=src.finish_date,
            is_on_hold=src.is_on_hold, is_quarantine=src.is_quarantine,
            area=src.area, expiration_date=src.expiration_date,
            created_at=now, updated_at=now,
        )
        return {}

    @tool
    def finish_package(self, package_ids: List[int]) -> dict:
        """Lock a package's quantity and compute expiry for production-batch items.

        Args:
            package_ids: List of package ids to finish.

        Returns:
            Empty dict (HTTP 200); verify via get_package.
        """
        for pid in package_ids:
            pkg = self.config.packages.get(pid)
            if pkg is None:
                return self._error(f"Package {pid} was not found.", 404)
            if self._is_on_hold(pkg):
                return self._error(
                    f"Package {pkg.label} is on a testing hold and cannot be finished.")
            if pkg.expiration_date is None and pkg.is_production_batch:
                finish = self._now()
                pkg.finish_date = finish
                pkg.expiration_date = self._add_days(
                    finish, self._policy().expiry_days_from_production)
            elif pkg.finish_date is None:
                pkg.finish_date = self._now()
            pkg.updated_at = self._now()
        return {}

    @tool
    def submit_lab_test(self, package_id: int, lab_test_result_records: List[dict]) -> dict:
        """Record lab test results, advancing the package's testing state.

        Args:
            package_id: Id of the package being tested.
            lab_test_result_records: List of objects with lab_test_id, result, notes, result_date.

        Returns:
            The updated package.
        """
        package = self.config.packages.get(package_id)
        if package is None:
            return self._error(f"Package {package_id} was not found.", 404)
        required = self._package_required_analyses(package)
        if not required:
            return self._error(
                f"Package {package.label} does not require lab testing.")
        if not lab_test_result_records:
            return self._error("lab_test_result_records must not be empty.")
        # Validate all records before writing
        parsed = []
        for rec in lab_test_result_records:
            if not isinstance(rec, dict):
                return self._error("Each lab test result record must be an object.")
            lab_test_id = rec.get("lab_test_id")
            result = rec.get("result")
            if result not in LAB_TEST_RESULT_VALUES:
                return self._error(f"Lab test result '{result}' is not valid.")
            name = None
            for a in LAB_TEST_ANALYSES:
                if a["lab_test_id"] == lab_test_id:
                    name = a["name"]
                    break
            if name is None:
                return self._error(f"Lab test {lab_test_id} was not found.")
            if name not in required:
                return self._error(
                    f"Lab test {lab_test_id} is not a required analysis for this package's category.")
            parsed.append((lab_test_id, name, result, rec.get("notes")))
        now = self._now()
        any_fail = False
        for lab_test_id, name, result, notes in parsed:
            rid = self.config.next_lab_test_result_id
            self.config.next_lab_test_result_id += 1
            self.config.lab_test_results[rid] = LabTestResult(
                package_id=package_id, lab_test_result_id=rid,
                lab_test_id=lab_test_id, lab_test_name=name,
                notes=notes, result=result, result_date=now,
                strain=package.strain, item=package.item.get("Name"),
                production_batch=package.batch if package.batch else None,
            )
            if result == "FAIL":
                any_fail = True
        if any_fail:
            package.lab_testing_state = "TestFailed"
            package.is_on_hold = True
            package.is_quarantine = True
        else:
            passed = self._recorded_passed_analyses(package_id)
            if all(a in passed for a in required):
                package.lab_testing_state = "TestPassed"
                package.is_on_hold = False
                package.is_quarantine = False
            else:
                package.lab_testing_state = "InProgress"
                package.is_on_hold = True
                package.is_quarantine = True
        # Incoming package: clear inbound quarantine hold via test requirement only if required analyses make sense
        package.updated_at = now
        return self._package_to_dict(package)

    @tool
    def list_lab_test_results(self, package_id: Optional[int] = None,
                              strain: Optional[str] = None, item: Optional[str] = None,
                              limit: Optional[int] = None) -> list:
        """Read recorded results for packages.

        Args:
            package_id: Filter by package id.
            strain: Filter by strain name.
            item: Filter by item name.
            limit: Maximum results to return.

        Returns:
            Array of LabTestResult.
        """
        rows = [r for r in self.config.lab_test_results.values()]
        if package_id is not None:
            rows = [r for r in rows if r.package_id == package_id]
        if strain:
            rows = [r for r in rows if r.strain == strain]
        if item:
            rows = [r for r in rows if r.item == item]
        rows.sort(key=lambda r: r.lab_test_result_id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [r.model_dump() for r in rows]

    @tool
    def list_packages_requiring_tests(self, strain: Optional[str] = None,
                                      item: Optional[str] = None,
                                      limit: Optional[int] = None) -> list:
        """The testing-hold work queue.

        Args:
            strain: Filter by strain name.
            item: Filter by item name.
            limit: Maximum packages to return.

        Returns:
            Array of Package with derived tests_pending[].
        """
        hold_states = ("NotSubmitted", "TestRequired", "InProgress", "TestFailed")
        rows = [p for p in self.config.packages.values()
                if p.lab_testing_state in hold_states]
        if strain:
            rows = [p for p in rows if p.strain == strain]
        if item:
            rows = [p for p in rows if p.item.get("Name") == item]
        rows.sort(key=lambda p: p.id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [self._package_to_dict(p) for p in rows]

    # --- Transfers --------------------------------------------------------

    @tool
    def create_transfer(self, transfer_type: str, destination_facility_license_number: str,
                        package_ids: List[int], planned_ship_date: Optional[str] = None) -> dict:
        """Create a manifest shipping tested packages to a destination facility.

        Args:
            transfer_type: TransferType: Standard or Return.
            destination_facility_license_number: License number of the destination facility.
            package_ids: List of package ids to ship.
            planned_ship_date: Planned shipment date, defaults to today.

        Returns:
            Empty dict (HTTP 200); verify via list_transfers.
        """
        if transfer_type not in TRANSFER_TYPES:
            return self._error(f"Transfer type '{transfer_type}' is not valid.")
        dest = self.config.destination_facilities.get(destination_facility_license_number)
        if dest is None:
            return self._error(
                f"Destination facility license '{destination_facility_license_number}' is not a known license.")
        if not package_ids:
            return self._error("package_ids must not be empty.")
        # Validate all packages before writing
        for pid in package_ids:
            pkg = self.config.packages.get(pid)
            if pkg is None:
                return self._error(f"Package {pid} was not found.", 404)
            if self._is_on_hold(pkg):
                return self._error(
                    f"Package {pkg.label} is currently on a testing hold and cannot be transferred until it passes all required lab tests.")
            if self._is_expired(pkg):
                return self._error(
                    f"Package {pkg.label} is expired and cannot be transferred.")
            if pkg.quantity <= 0:
                return self._error(f"Package {pkg.label} has no available quantity to transfer.")
        ship_date = planned_ship_date or self._now()
        try:
            _parse_dt(ship_date)
        except Exception:
            return self._error(f"Invalid planned_ship_date '{ship_date}'.")
        now = self._now()
        tid = self.config.next_transfer_id
        self.config.next_transfer_id += 1
        did = self.config.next_transfer_delivery_id
        self.config.next_transfer_delivery_id += 1
        packages_ref = [
            TransferPackageRef(
                PackageId=pid,
                PackageLabel=self.config.packages[pid].label,
                Quantity=self.config.packages[pid].quantity,
                UnitOfMeasure=self.config.packages[pid].unit_of_measure,
                ItemId=self.config.packages[pid].item.get("Id"),
                ItemName=self.config.packages[pid].item.get("Name"),
                ProductCategoryType=self.config.packages[pid].item.get("ProductCategoryType"),
                Strain=self.config.packages[pid].strain,
            )
            for pid in package_ids
        ]
        delivery = TransferDelivery(
            id=did,
            destination_facility={
                "FacilityId": dest.get("facility_id", 2),
                "FacilityName": dest.get("name", "Destination"),
            },
            recipient_facility_license_number=destination_facility_license_number,
            vehicle="Van 3", driver="J. Driver", ship_date=ship_date,
            packages=packages_ref,
        )
        self.config.transfers[tid] = Transfer(
            id=tid, manifest_number="%010d" % tid,
            created_datetime=now,
            source_facility={
                "FacilityId": self.config.facility.facility_id,
                "FacilityName": self.config.facility.name,
            },
            source_facility_address=self.config.facility.address,
            transfer_type=transfer_type, transfers=[delivery],
        )
        return {}

    @tool
    def list_destination_facilities(self, query: Optional[str] = None,
                                    limit: Optional[int] = None) -> list:
        """Discover destination facility license numbers to use for outgoing transfers.

        Args:
            query: Search substring for name or license number.
            limit: Maximum facilities to return.

        Returns:
            Array of destination facilities.
        """
        rows = list(self.config.destination_facilities.values())
        if query:
            q = query.lower()
            rows = [f for f in rows
                    if q in str(f.get("name", "")).lower() or
                    q in str(f.get("license_number", "")).lower()]
        rows.sort(key=lambda f: str(f.get("license_number", "")))
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return rows

    @tool
    def list_transfers(self, direction: Optional[str] = None,
                       source_or_dest_facility_ids: Optional[List[int]] = None,
                       status: Optional[str] = None, limit: Optional[int] = None) -> list:
        """Discover manifest and delivery ids.

        Args:
            direction: outgoing or incoming.
            source_or_dest_facility_ids: Filter by source or destination facility ids.
            status: Filter by delivery status (shipped, received).
            limit: Maximum transfers to return.

        Returns:
            Array of Transfer.
        """
        rows = list(self.config.transfers.values())
        my_id = self.config.facility.facility_id
        if direction == "outgoing":
            rows = [t for t in rows if t.source_facility.get("FacilityId") == my_id]
        elif direction == "incoming":
            rows = [t for t in rows if t.source_facility.get("FacilityId") != my_id]
        elif direction is not None:
            return self._error(f"Unknown direction '{direction}'. Use 'outgoing' or 'incoming'.")
        if source_or_dest_facility_ids:
            ids = set(source_or_dest_facility_ids)
            rows = [t for t in rows
                    if t.source_facility.get("FacilityId") in ids or
                    any(d.destination_facility.get("FacilityId") in ids for d in t.transfers)]
        if status:
            s = status.lower()
            rows = [t for t in rows
                    if any((d.received_datetime is not None) == (s == "received") for d in t.transfers)]
        rows.sort(key=lambda t: t.id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [t.model_dump() for t in rows]

    @tool
    def get_transfer(self, transfer_id: int) -> dict:
        """Read one transfer manifest in full.

        Args:
            transfer_id: Id of the transfer to read.

        Returns:
            The full Transfer object.
        """
        transfer = self.config.transfers.get(transfer_id)
        if transfer is None:
            return self._error(f"Transfer {transfer_id} was not found.", 404)
        return transfer.model_dump()

    @tool
    def receive_transfer_delivery(self, transfer_id: int, delivery_id: int,
                                  received_datetime: Optional[str] = None,
                                  packages_adjustments: Optional[List[dict]] = None) -> dict:
        """Accept an inbound manifest's delivery.

        Args:
            transfer_id: Id of the transfer manifest.
            delivery_id: Id of the delivery leg to receive.
            received_datetime: Datetime of receipt, defaults to now.
            packages_adjustments: Optional quantity adjustments per package.

        Returns:
            Empty dict (HTTP 200).
        """
        transfer = self.config.transfers.get(transfer_id)
        if transfer is None:
            return self._error(f"Transfer {transfer_id} was not found.", 404)
        delivery = None
        for d in transfer.transfers:
            if d.id == delivery_id:
                delivery = d
                break
        if delivery is None:
            return self._error(f"Delivery {delivery_id} was not found.", 404)
        if delivery.received_datetime:
            return self._error(f"Delivery {delivery_id} has already been received.")
        ship = _parse_dt(delivery.ship_date)
        # ---- validate the full request before any write ----
        fmt_received = received_datetime or self._now()
        try:
            receive_dt = _parse_dt(fmt_received)
        except Exception:
            return self._error(f"Invalid received_datetime '{fmt_received}'.")
        window_end = ship + timedelta(days=self._policy().transfer_receive_days)
        if receive_dt > window_end:
            return self._error(
                f"Manifest {transfer_id} delivery {delivery_id} is past the state receive window and can no longer be received.")
        adj_map = {}
        if packages_adjustments:
            for adj in packages_adjustments:
                if not isinstance(adj, dict):
                    return self._error("Each packages_adjustments entry must be an object.")
                pid = adj.get("PackageId") or adj.get("package_id")
                qty = adj.get("Quantity", adj.get("quantity"))
                if pid is not None and (qty is None or qty < 0):
                    return self._error(f"Invalid quantity adjustment for package {pid}.")
                if pid is not None and qty is not None:
                    adj_map[pid] = qty
        # ---- commit ----
        delivery.received_datetime = fmt_received
        for pref in delivery.packages:
            pkg = self.config.packages.get(pref.PackageId)
            if pkg is None:
                # Preserve the shipped item and strain so the inbound package carries
                # a real required-analysis set that submit_lab_test can release.
                strain = getattr(pref, "Strain", None) or ""
                item_name = getattr(pref, "ItemName", None)
                item = self._resolve_item(item_name) if item_name else None
                if item is not None:
                    cat = item.product_category_type
                    item_block = self._package_item_block(item)
                else:
                    cat = getattr(pref, "ProductCategoryType", None) or "Other"
                    item_block = {
                        "Id": getattr(pref, "ItemId", None),
                        "Name": item_name or "Inbound Product",
                        "ProductCategoryType": cat,
                        "ProductCategoryName": cat,
                    }
                pid = self.config.next_package_id
                self.config.next_package_id += 1
                pkg = Package(
                    id=pid, label=pref.PackageLabel,
                    item=item_block,
                    package_type="Product", quantity=pref.Quantity,
                    unit_of_measure=pref.UnitOfMeasure,
                    lab_testing_state=self._category_default_state(cat),
                    strain=strain, batch="", is_on_hold=True, is_quarantine=True,
                    area="Storage", created_at=self._now(), updated_at=self._now(),
                    is_inbound=True, received_datetime=fmt_received,
                )
                self.config.packages[pid] = pkg
            if pref.PackageId in adj_map:
                pkg.quantity = round(adj_map[pref.PackageId], 4)
            if pkg.lab_testing_state != "TestPassed" and pkg.lab_testing_state != "TestSkipped":
                pkg.is_on_hold = True
                pkg.is_quarantine = True
                pkg.lab_testing_state = pkg.lab_testing_state or "NotSubmitted"
            pkg.received_datetime = fmt_received
            pkg.is_inbound = True
            pkg.updated_at = self._now()
        return {}

    # --- Sales ------------------------------------------------------------

    @tool
    def create_sale(self, sale_date: str, sale_transactions: List[dict]) -> dict:
        """Record retail transactions against tested packages.

        Args:
            sale_date: Date of the sale.
            sale_transactions: List of objects with package_id, quantity, total_price, patient_license_number, transaction_type.

        Returns:
            Empty dict (HTTP 200); verify via get_package quantity.
        """
        if not sale_transactions:
            return self._error("sale_transactions must not be empty.")
        try:
            _parse_dt(sale_date)
        except Exception:
            return self._error(f"Invalid sale_date '{sale_date}'.")
        # Validate all before writing
        lines = []
        for tx in sale_transactions:
            if not isinstance(tx, dict):
                return self._error("Each sale transaction must be an object.")
            pid = tx.get("package_id") or tx.get("PackageId")
            qty = tx.get("quantity") or tx.get("Quantity")
            price = tx.get("total_price") or tx.get("TotalPrice") or 0.0
            patient = tx.get("patient_license_number")
            ttype = tx.get("transaction_type") or tx.get("TransactionType") or "Retail"
            if ttype not in SALE_TRANSACTION_TYPES:
                return self._error(f"Sale transaction type '{ttype}' is not valid.")
            pkg = self.config.packages.get(pid)
            if pkg is None:
                return self._error(f"Package {pid} was not found.", 404)
            if self._is_on_hold(pkg):
                return self._error(
                    f"Package {pkg.label} is currently on a testing hold and cannot be sold until it passes all required lab tests.")
            if self._is_expired(pkg):
                return self._error(
                    f"Package {pkg.label} is expired and cannot be sold.")
            if qty is None or qty <= 0:
                return self._error(f"Sale quantity for package {pid} must be positive.")
            if qty > pkg.quantity:
                return self._error(
                    f"Sale quantity {qty} exceeds available quantity {pkg.quantity} for package {pkg.label}.")
            lines.append((pkg, qty, price, patient, ttype))
        now = self._now()
        sale_dt = sale_date
        for pkg, qty, price, patient, ttype in lines:
            sid = self.config.next_sale_id
            self.config.next_sale_id += 1
            self.config.sales[sid] = Sale(
                sale_id=sid, package_id=pkg.id, item=pkg.item.get("Name"),
                sale_date=sale_dt, quantity=qty,
                unit_of_measure=pkg.unit_of_measure,
                total_price=price, patient_license_number=patient,
                transaction_type=ttype,
            )
            pkg.quantity = round(pkg.quantity - qty, 4)
            pkg.updated_at = now
        return {}

    # --- Destruction ------------------------------------------------------

    @tool
    def destroy_plants(self, plant_ids: List[int], quantity_destroyed: Optional[float] = None,
                       reason_note: str = "", actual_date: Optional[str] = None) -> dict:
        """Destroy plants, opening a destruction request.

        Args:
            plant_ids: List of plant ids to destroy.
            quantity_destroyed: Quantity of plant material destroyed.
            reason_note: Reason for destruction.
            actual_date: Date of destruction, defaults to today.

        Returns:
            Empty dict (HTTP 200); verify via list_destruction_requests.
        """
        if not plant_ids:
            return self._error("plant_ids must not be empty.")
        if not reason_note:
            return self._error("reason_note is required for plant destruction.")
        if quantity_destroyed is not None and quantity_destroyed <= 0:
            return self._error("quantity_destroyed must be positive.")
        plants = []
        for pid in plant_ids:
            plant = self.config.plants.get(pid)
            if plant is None or plant.destroyed:
                return self._error(f"Plant {pid} was not found or is not in a destroyable state.")
            if plant.type == "Harvesting":
                return self._error(f"Plant {pid} has been harvested and cannot be destroyed as a plant.")
            plants.append(plant)
        now = self._now()
        for plant in plants:
            rid = self.config.next_destruction_request_id
            self.config.next_destruction_request_id += 1
            self.config.destruction_requests[rid] = DestructionRequest(
                request_id=rid, type="Plant", method="Grinding",
                agent_type="Producer",
                agent_license=self.config.facility.license_number,
                entity_ref=plant.label,
                quantity_destroyed=quantity_destroyed or 1.0,
                reason_note=reason_note, requested_at=now,
                response_due_at=self._add_days(
                    now, self._policy().destruction_response_days),
                subject_id=plant.id,
            )
            plant.destroyed = True
            plant.last_modified = now
        return {}

    @tool
    def destroy_package(self, package_ids: List[int], quantity_destroyed: float,
                        reason_note: str = "", actual_date: Optional[str] = None,
                        method: Optional[str] = None) -> dict:
        """Destroy failed or expired package quantity.

        Args:
            package_ids: List of package ids to destroy quantity from.
            quantity_destroyed: Quantity to destroy.
            reason_note: Reason for destruction.
            actual_date: Date of destruction, defaults to today.
            method: Destruction method.

        Returns:
            Empty dict (HTTP 200); verify via list_packages.
        """
        if not package_ids:
            return self._error("package_ids must not be empty.")
        if quantity_destroyed is None or quantity_destroyed <= 0:
            return self._error("quantity_destroyed must be positive.")
        packages = []
        for pid in package_ids:
            pkg = self.config.packages.get(pid)
            if pkg is None:
                return self._error(f"Package {pid} was not found.", 404)
            if quantity_destroyed > pkg.quantity:
                return self._error(
                    f"quantity_destroyed {quantity_destroyed} exceeds available {pkg.quantity} for package {pkg.label}.")
            if pkg.lab_testing_state in ("TestPassed", "TestSkipped") and not self._is_expired(pkg):
                return self._error(
                    f"Package {pkg.label} has passed lab tests and is not expired; a valid destruction reason is required.")
            packages.append(pkg)
        now = self._now()
        for pkg in packages:
            rid = self.config.next_destruction_request_id
            self.config.next_destruction_request_id += 1
            self.config.destruction_requests[rid] = DestructionRequest(
                request_id=rid, type="Package", method=method or "Grinding",
                agent_type="Producer",
                agent_license=self.config.facility.license_number,
                entity_ref=pkg.label,
                quantity_destroyed=quantity_destroyed,
                reason_note=reason_note or "Destroyed per state rule",
                requested_at=now,
                response_due_at=self._add_days(
                    now, self._policy().destruction_response_days),
                subject_id=pkg.id,
            )
            pkg.quantity = round(pkg.quantity - quantity_destroyed, 4)
            pkg.updated_at = now
            # Waste record
            wid = self.config.next_waste_id
            self.config.next_waste_id += 1
            self.config.waste[wid] = Waste(
                id=wid, plant_waste_type="Parts of plant", waste_date=now,
                strain=pkg.strain, harvest_id=pkg.source_harvest_id,
                quantity=quantity_destroyed, unit_of_measure=pkg.unit_of_measure,
            )
        return {}

    @tool
    def list_destruction_requests(self, status: Optional[str] = None,
                                  type: Optional[str] = None,
                                  opened_since: Optional[str] = None,
                                  limit: Optional[int] = None) -> list:
        """The destruction-response queue.

        Args:
            status: Filter by status: Pending, Approved, Denied, Completed.
            type: Filter by type: Plant, Package, Waste.
            opened_since: Only requests opened on or after this datetime.
            limit: Maximum requests to return.

        Returns:
            Array of DestructionRequest with response_due_at.
        """
        now = self._parse_now()
        rows = []
        for req in self.config.destruction_requests.values():
            due = _parse_dt(req.response_due_at)
            if req.status == "Pending" and now >= due:
                req.status = "Completed"
            rows.append(req)
        if status:
            rows = [r for r in rows if r.status == status]
        if type:
            rows = [r for r in rows if r.type == type]
        if opened_since:
            try:
                opened = _parse_dt(opened_since)
            except Exception:
                return self._error(f"Invalid opened_since '{opened_since}'.")
            rows = [r for r in rows if _parse_dt(r.requested_at) >= opened]
        rows.sort(key=lambda r: r.request_id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [r.model_dump() for r in rows]

    @tool
    def list_waste(self, strain: Optional[str] = None, limit: Optional[int] = None) -> list:
        """List recorded waste records.

        Args:
            strain: Filter by strain name.
            limit: Maximum records to return.

        Returns:
            Array of Waste.
        """
        rows = [w for w in self.config.waste.values()]
        if strain:
            rows = [w for w in rows if w.strain == strain]
        rows.sort(key=lambda w: w.id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [w.model_dump() for w in rows]

    @tool
    def list_sales(self, package_id: Optional[int] = None, limit: Optional[int] = None) -> list:
        """List recorded sale lines.

        Args:
            package_id: Filter by package id.
            limit: Maximum sales to return.

        Returns:
            Array of Sale.
        """
        rows = list(self.config.sales.values())
        if package_id is not None:
            rows = [r for r in rows if r.package_id == package_id]
        rows.sort(key=lambda r: r.sale_id)
        if limit is not None and limit >= 0:
            rows = rows[:limit]
        return [r.model_dump() for r in rows]

    # --- Deadlines & compliance ------------------------------------------

    def _build_deadline(self, deadline_id, category, subject_type, subject_id,
                        obligation, basis_at, due_at, consequence) -> dict:
        now = self._parse_now()
        due = _parse_dt(due_at)
        hours = self._hours_between(self._now(), due_at)
        status = "complete"
        if now < due:
            status = "pending"
        elif now >= due:
            status = "overdue"
        return {
            "deadline_id": deadline_id,
            "category": category,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "obligation": obligation,
            "basis_at": basis_at,
            "due_at": due_at,
            "hours_remaining": round(hours, 1),
            "days_remaining": round(hours / 24.0, 1),
            "status": status,
            "consequence": consequence,
        }

    @tool
    def list_deadlines(self, category: Optional[str] = None,
                       subject_id: Optional[int] = None,
                       horizon_days: Optional[int] = None,
                       include_overdue: bool = False) -> list:
        """The derived dated-obligation inventory.

        Args:
            category: Filter by DeadlineCategory.
            subject_id: Filter by subject record id.
            horizon_days: Only include deadlines due within this many days.
            include_overdue: Include overdue deadlines.

        Returns:
            Array of Deadline.
        """
        now = self._parse_now()
        policy = self._policy()
        deadlines = []

        today_str = self._today_date_str()
        for pid, pkg in self.config.packages.items():
            if self._is_on_hold(pkg):
                deadlines.append(self._build_deadline(
                    f"dl-{pid}-labhold", "LabTestHold", "package", pid,
                    f"Submit and pass all required lab tests before selling or transferring package",
                    pkg.created_at, pkg.created_at,
                    "Package cannot be sold or transferred while on testing hold"))
            # Stability
            if self._category_stability(pkg.item.get("ProductCategoryType", "")):
                basis = pkg.created_at
                due = self._add_days(basis, policy.stability_test_days)
                passed_analyses = self._recorded_passed_analyses(pid)
                if "Microbiology" not in passed_analyses:
                    deadlines.append(self._build_deadline(
                        f"dl-{pid}-stability", "StabilityTest", "package", pid,
                        "Submit and pass required stability (microbial) lab test",
                        basis, due,
                        "Package becomes blocked from sale; regulator testing-hold violation"))
            # Expiry
            if pkg.expiration_date:
                deadlines.append(self._build_deadline(
                    f"dl-{pid}-expiry", "Expiry", "package", pid,
                    "Package expires and must be destroyed or sold before expiry",
                    pkg.finish_date or pkg.created_at, pkg.expiration_date,
                    "Expired package cannot be transferred or sold; must be destroyed"))
        # Transfers
        for tid, transfer in self.config.transfers.items():
            for delivery in transfer.transfers:
                if delivery.received_datetime is None:
                    due = self._add_days(delivery.ship_date, policy.transfer_receive_days)
                    deadlines.append(self._build_deadline(
                        f"dl-{tid}-{delivery.id}-receive", "TransferReceive",
                        "transfer", tid,
                        "Receive the inbound transfer delivery before the state window closes",
                        delivery.ship_date, due,
                        "Delivery past receive window can no longer be received; compliance violation"))
        # Destruction requests
        for req in self.config.destruction_requests.values():
            if req.status in ("Pending", "Approved"):
                deadlines.append(self._build_deadline(
                    f"dl-dr-{req.request_id}-response", "DestructionResponse",
                    "destruction_request", req.request_id,
                    f"State agent must respond to {req.type} destruction request",
                    req.requested_at, req.response_due_at,
                    "Unresolved destruction request counts as a compliance violation"))
        # Filter
        if category:
            deadlines = [d for d in deadlines if d["category"] == category]
        if subject_id is not None:
            deadlines = [d for d in deadlines if d["subject_id"] == subject_id]
        if not include_overdue:
            deadlines = [d for d in deadlines if d["status"] != "overdue"]
        elif horizon_days is not None:
            pass
        if horizon_days is not None:
            deadlines = [d for d in deadlines
                         if d["days_remaining"] <= horizon_days or d["status"] == "overdue"]
        deadlines.sort(key=lambda d: d["due_at"])
        return deadlines

    @tool
    def check_compliance(self, facility_id: Optional[int] = None,
                         horizon_days: Optional[int] = None,
                         include_ok: bool = False) -> dict:
        """The audit gate recomputing every clock and state rule.

        Args:
            facility_id: Facility to audit.
            horizon_days: Only consider deadlines within this horizon.
            include_ok: Include passing checks in the output.

        Returns:
            {violations[], warnings[], metrics{...}}.
        """
        deadlines = self.list_deadlines(
            horizon_days=horizon_days, include_overdue=True)
        violations = []
        warnings = []
        now = self._parse_now()
        policy = self._policy()
        today_str = self._today_date_str()

        # Overdue deadlines become violations
        for d in deadlines:
            if d["status"] == "overdue":
                if d["category"] == "StabilityTest":
                    violations.append({
                        "kind": "overdue_stability",
                        "package_id": d["subject_id"],
                        "label": self._label_for_subject(d),
                        "due_at": d["due_at"],
                        "message": "Stability test overdue; package blocked from sale",
                    })
                elif d["category"] == "Expiry":
                    violations.append({
                        "kind": "expired_inventory",
                        "package_id": d["subject_id"],
                        "label": self._label_for_subject(d),
                        "expiration_date": d["due_at"],
                        "message": "Package expired and still in inventory",
                    })
                elif d["category"] == "TransferReceive":
                    violations.append({
                        "kind": "unreceived_manifest",
                        "transfer_id": d["subject_id"],
                        "due_at": d["due_at"],
                        "message": "Inbound manifest past receive window and not received",
                    })
                elif d["category"] == "DestructionResponse":
                    violations.append({
                        "kind": "overdue_destruction_response",
                        "request_id": d["subject_id"],
                        "due_at": d["due_at"],
                        "message": "Destruction response overdue; unresolved request",
                    })
            elif d["category"] in ("StabilityTest", "Expiry", "TransferReceive", "DestructionResponse") and d["days_remaining"] <= 30:
                warnings.append({
                    "kind": "approaching_" + d["category"].lower(),
                    "message": f"{d['obligation']} due in {d['days_remaining']:.1f} days",
                    "due_at": d["due_at"],
                    "subject_id": d["subject_id"],
                })

        # Package metrics
        packages = list(self.config.packages.values())
        total = len(packages)
        on_hold = sum(1 for p in packages if self._is_on_hold(p))
        test_failed = sum(1 for p in packages if p.lab_testing_state == "TestFailed")
        expired = sum(1 for p in packages if self._is_expired(p))
        destroy_pending = sum(1 for r in self.config.destruction_requests.values()
                              if r.status in ("Pending", "Approved"))
        # Expired inventory violation (not already via deadline if no expiry deadline stored for non-prod)
        for p in packages:
            if self._is_expired(p) and not any(
                    v.get("kind") == "expired_inventory" and v.get("package_id") == p.id
                    for v in violations):
                violations.append({
                    "kind": "expired_inventory",
                    "package_id": p.id,
                    "label": p.label,
                    "expiration_date": p.expiration_date,
                    "message": "Package expired and still in inventory",
                })
        # test_failed inventory
        for p in packages:
            if p.lab_testing_state == "TestFailed":
                violations.append({
                    "kind": "test_failed_inventory",
                    "package_id": p.id,
                    "label": p.label,
                    "message": "Package failed lab testing and must be destroyed or reworked",
                })
        return {
            "violations": violations,
            "warnings": warnings,
            "metrics": {
                "total_packages": total,
                "on_hold_count": on_hold,
                "test_failed_count": test_failed,
                "expired_count": expired,
                "destroy_pending_count": destroy_pending,
            },
        }

    def _label_for_subject(self, deadline) -> str:
        sid = deadline["subject_id"]
        if deadline["subject_type"] == "package":
            p = self.config.packages.get(sid)
            return p.label if p else ""
        if deadline["subject_type"] == "transfer":
            t = self.config.transfers.get(sid)
            return t.manifest_number if t else ""
        if deadline["subject_type"] == "destruction_request":
            r = self.config.destruction_requests.get(sid)
            return r.entity_ref if r else ""
        return ""


TOOL_CLASS = CannabisSeedToSaleComplianceDesk