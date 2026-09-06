"""Senior Center Maintenance — UpKeep CMMS REST API v1 workspace.

Pydantic v2 state models plus the SeniorCenterMaintenance tool class.
Implements: PM-driven room walkthroughs, volunteer requests, corrective
findings, part purchase orders, and boiler inspection deadline tracking.
"""

import calendar
import json
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Error helper
# ---------------------------------------------------------------------------

class ToolError(Exception):
    """Raised for UpKeep-style API refusals; carries the error type and message."""

    def __init__(self, error: str, message: str):
        super().__init__(json.dumps({"error": error, "message": message}))
        self.error = error
        self.message = message


def _raise_error(error: str, message: str):
    raise ToolError(error, message)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VALID_ROLES = {
    "account_owner", "administrator", "manager", "technician",
    "limited_technician", "viewer", "system",
}
VALID_WO_STATUSES = {"queued", "open", "hold", "in_progress", "closed", "needs_attention", "cancelled"}
VALID_WO_PRIORITIES = {"low", "medium", "high", "critical", "urgent"}
VALID_REQUEST_STATUSES = {"open", "in_progress", "closed"}
VALID_PO_STATUSES = {"draft", "open", "approved", "partially_received", "received", "cancelled"}
VALID_ASSET_STATUSES = {"active", "inactive", "retired", "pending"}
FINDING_CATEGORIES = {"exit_light", "handrail", "restroom_fixture", "door_hardware", "hvac_filter", "boiler", "other"}
FINDING_SEVERITIES = {"low", "medium", "high", "critical"}
OPEN_WO_STATUSES = {"queued", "open", "in_progress", "hold", "needs_attention"}
WO_TRANSITIONS = {
    "queued": {"open", "in_progress", "cancelled"},
    "open": {"in_progress", "hold", "needs_attention", "closed", "cancelled"},
    "in_progress": {"open", "hold", "needs_attention", "closed", "cancelled"},
    "hold": {"open", "in_progress"},
    "needs_attention": {"open", "in_progress"},
    "closed": set(),
    "cancelled": set(),
}


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def _parse_date(value: str) -> date:
    """Parse an ISO-8601 date or datetime string into a date."""
    return date.fromisoformat(value[:10])


def _add_months(value: date, months: int) -> date:
    """Add months to a date, clamping the day to the target month's length."""
    total = value.year * 12 + (value.month - 1) + months
    year = total // 12
    month = total % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Ref(BaseModel):
    """Generic {id, name} reference used across UpKeep objects."""
    id: int = Field(..., ge=0, description="Referenced entity id")
    name: str = Field(..., description="Referenced entity name")


class CustomField(BaseModel):
    """A single UpKeep custom field entry."""
    field_name: str = Field(..., description="Custom field name")
    field_value: str = Field(default="", description="Custom field value")


class User(BaseModel):
    """An UpKeep user."""
    id: int = Field(..., ge=0, description="UpKeep user id")
    name: str = Field(..., description="Full name")
    email: str = Field(..., description="Email address")
    first_name: str = Field(default="", description="First name")
    last_name: str = Field(default="", description="Last name")
    role: str = Field(default="viewer", description="UpKeep role")
    job_title: str = Field(default="", description="Job title")
    phone: Optional[str] = Field(default=None, description="Phone number")
    active: bool = Field(default=True, description="Whether the user is active")


class Location(BaseModel):
    """A room or the parent center."""
    id: int = Field(..., ge=0, description="UpKeep location id")
    name: str = Field(..., description="Location name")
    description: str = Field(default="", description="Free-text description")
    code: str = Field(default="", description="Short code")
    parent_location: Optional[Ref] = Field(default=None, description="Parent location {id,name} or null")
    users: List[Ref] = Field(default=[], description="Users with access")
    custom_fields: List[CustomField] = Field(default=[], description="Custom fields")


class MeterValueRef(BaseModel):
    """Latest meter reading embedded on an asset."""
    id: int = Field(..., ge=0, description="Meter entry id")
    name: str = Field(..., description="Meter name")
    value: float = Field(..., description="Recorded value")
    unit_of_measurement: str = Field(default="", description="Unit of measurement")


class Asset(BaseModel):
    """Trackable equipment, chiefly the boiler."""
    id: int = Field(..., ge=0, description="UpKeep asset id")
    name: str = Field(..., description="Asset name")
    description: str = Field(default="", description="Free-text description")
    asset_category: Optional[Ref] = Field(default=None, description="Category {id,name}")
    location: Optional[Ref] = Field(default=None, description="Location {id,name} or null")
    parent_asset: Optional[Ref] = Field(default=None, description="Parent asset or null")
    assigned_to_user: Optional[Ref] = Field(default=None, description="Assigned user {id,name} or null")
    status: str = Field(default="active", description="active, inactive, retired, or pending")
    serial_number: str = Field(default="", description="Serial number")
    model_number: str = Field(default="", description="Model number")
    manufacturer: str = Field(default="", description="Manufacturer")
    year: Optional[int] = Field(default=None, ge=1800, description="Install year")
    cost: Optional[float] = Field(default=None, ge=0, description="Acquisition cost")
    meter_value: Optional[MeterValueRef] = Field(default=None, description="Latest meter reading")
    warranty_expiration: Optional[str] = Field(default=None, description="Warranty expiration date or null")
    custom_fields: List[CustomField] = Field(default=[], description="Custom fields")


class Meter(BaseModel):
    """A measurement definition attached to an asset."""
    id: int = Field(..., ge=0, description="UpKeep meter id")
    name: str = Field(..., description="Meter name")
    unit_of_measurement: str = Field(default="", description="Unit of measurement")
    asset: Ref = Field(..., description="Asset {id,name} the meter measures")
    last_value: Optional[float] = Field(default=None, description="Latest value")
    last_reading_date: Optional[str] = Field(default=None, description="Latest reading datetime")


class MeterRef(BaseModel):
    """Meter reference inside a meter entry."""
    id: int = Field(..., ge=0, description="Meter id")
    name: str = Field(..., description="Meter name")
    unit_of_measurement: str = Field(default="", description="Unit of measurement")


class MeterEntry(BaseModel):
    """A logged meter reading."""
    id: int = Field(..., ge=0, description="Reading id")
    name: str = Field(..., description="Meter display name")
    unit_of_measurement: str = Field(default="", description="Unit of measurement")
    value: float = Field(..., description="Recorded value")
    date: str = Field(..., description="ISO 8601 UTC datetime")
    user: Ref = Field(..., description="User {id,name} who logged the reading")
    asset: Ref = Field(..., description="Asset {id,name}")
    meter: MeterRef = Field(..., description="Meter reference")
    notes: str = Field(default="", description="Free-text note")


class ChecklistItem(BaseModel):
    """A flyer line item: task (condition) or number (reading)."""
    id: int = Field(..., ge=0, description="Checklist item id")
    name: str = Field(..., description="Item name")
    description: str = Field(default="", description="How to check")
    item_type: str = Field(default="task", description="task, text, number, date, or image")
    completed: bool = Field(default=False, description="Whether a task item is completed")
    value: Optional[float] = Field(default=None, description="Recorded numeric value for number items")
    user: Optional[Ref] = Field(default=None, description="User {id,name} who recorded completion")
    date_completed: Optional[str] = Field(default=None, description="Completion datetime or null")


class Frequency(BaseModel):
    """UpKeep recurrence object."""
    date_interval: str = Field(default="months", description="days, weeks, months, or years")
    value: int = Field(default=1, ge=1, description="Recurrence interval")


class PreventiveMaintenance(BaseModel):
    """Recurring schedule that generates work orders."""
    id: int = Field(..., ge=0, description="UpKeep PM id")
    name: str = Field(..., description="PM name")
    description: str = Field(default="", description="Free-text description")
    asset: Optional[Ref] = Field(default=None, description="Target asset {id,name} or null")
    location: Optional[Ref] = Field(default=None, description="Target location {id,name} or null")
    assigned_to_user: Ref = Field(..., description="Assigned user {id,name}")
    status: str = Field(default="active", description="active or inactive")
    frequency: Frequency = Field(default_factory=lambda: Frequency(), description="Recurrence")
    next_occurrence: str = Field(..., description="Next occurrence date")
    estimated_duration: float = Field(default=0, ge=0, description="Estimated duration in hours")
    cost_estimate: float = Field(default=0, ge=0, description="Cost estimate")
    checklist: List[ChecklistItem] = Field(default=[], description="Template checklist items")
    notes: str = Field(default="", description="Template notes copied to generated work orders")


class RequestLink(BaseModel):
    """Work order -> request link."""
    id: int = Field(..., ge=0, description="Request id")
    title: str = Field(..., description="Request title")


class WorkOrderLink(BaseModel):
    """Request -> work order link."""
    id: int = Field(..., ge=0, description="Work order id")
    title: str = Field(..., description="Work order title")


class WorkOrder(BaseModel):
    """The central execution record."""
    id: int = Field(..., ge=0, description="UpKeep work order id")
    title: str = Field(..., description="Work order title")
    description: str = Field(default="", description="Free-text description")
    status: str = Field(default="queued", description="UpKeep work order status")
    priority: str = Field(default="medium", description="UpKeep work order priority")
    asset: Optional[Ref] = Field(default=None, description="Asset {id,name} or null")
    location: Optional[Ref] = Field(default=None, description="Location {id,name} or null")
    assigned_to_user: Optional[Ref] = Field(default=None, description="Assigned user {id,name}")
    created_by_user: Optional[Ref] = Field(default=None, description="Creator user {id,name}")
    completed_by_user: Optional[Ref] = Field(default=None, description="Completing user {id,name}")
    date_created: str = Field(..., description="Creation datetime")
    date_completed: Optional[str] = Field(default=None, description="Completion datetime or null")
    due_date: Optional[str] = Field(default=None, description="Due date or null")
    estimated_duration: float = Field(default=0, ge=0, description="Estimated hours")
    cost_estimate: float = Field(default=0, ge=0, description="Cost estimate")
    checklist: List[ChecklistItem] = Field(default=[], description="Checklist items")
    parts: List[Ref] = Field(default=[], description="Parts on the WO")
    meter_value: Optional[MeterValueRef] = Field(default=None, description="Meter value at creation")
    notes: str = Field(default="", description="Free-text notes")
    custom_fields: List[CustomField] = Field(default=[], description="Custom fields")
    request: Optional[RequestLink] = Field(default=None, description="Linked request when converted")


class Request(BaseModel):
    """Volunteer-submitted repair request."""
    id: int = Field(..., ge=0, description="UpKeep request id")
    title: str = Field(..., description="Request title")
    description: str = Field(default="", description="Free-text description")
    status: str = Field(default="open", description="open, in_progress, or closed")
    priority: str = Field(default="medium", description="Request priority")
    asset: Optional[Ref] = Field(default=None, description="Asset {id,name} or null")
    location: Optional[Ref] = Field(default=None, description="Location {id,name} or null")
    requested_by_user: Ref = Field(..., description="Volunteer requester {id,name}")
    created_by_user: Ref = Field(..., description="Creator user {id,name}")
    date_created: str = Field(..., description="Creation datetime")
    date_completed: Optional[str] = Field(default=None, description="Completion datetime or null")
    work_order: Optional[WorkOrderLink] = Field(default=None, description="Linked work order after conversion")


class Part(BaseModel):
    """Inventory item used in repairs and purchase orders."""
    id: int = Field(..., ge=0, description="UpKeep part id")
    name: str = Field(..., description="Part name")
    description: str = Field(default="", description="Free-text description")
    part_number: str = Field(default="", description="Part number")
    category: Ref = Field(..., description="Category {id,name}")
    quantity: int = Field(default=0, ge=0, description="On-hand quantity")
    min_quantity: int = Field(default=0, ge=0, description="Minimum quantity")
    max_quantity: int = Field(default=0, ge=0, description="Maximum quantity")
    cost: float = Field(default=0, ge=0, description="Unit cost")
    location: Optional[Ref] = Field(default=None, description="Location {id,name} or null")
    vendor: Optional[Ref] = Field(default=None, description="Vendor {id,name} or null")


class PurchaseOrderLine(BaseModel):
    """A line item on a purchase order."""
    id: int = Field(..., ge=0, description="Part id")
    name: str = Field(..., description="Part name")
    quantity: int = Field(..., ge=1, description="Ordered quantity")
    unit_cost: float = Field(default=0, ge=0, description="Unit cost")
    total_cost: float = Field(default=0, ge=0, description="Line total")


class PurchaseOrder(BaseModel):
    """Parts ordering and receipt with an approval path."""
    id: int = Field(..., ge=0, description="UpKeep PO id")
    title: str = Field(..., description="PO title")
    description: str = Field(default="", description="Free-text description")
    status: str = Field(default="open", description="UpKeep PO status")
    vendor: Optional[Ref] = Field(default=None, description="Vendor {id,name} or null")
    ship_to: Optional[Ref] = Field(default=None, description="Ship-to location {id,name} or null")
    cost_estimate: float = Field(default=0, ge=0, description="Sum of line totals")
    parts: List[PurchaseOrderLine] = Field(default=[], description="Line items")
    created_by_user: Optional[Ref] = Field(default=None, description="Creator user {id,name}")
    approved_by_user: Optional[Ref] = Field(default=None, description="Approver user {id,name}")
    date_created: str = Field(..., description="Creation datetime")
    date_completed: Optional[str] = Field(default=None, description="Completion datetime or null")
    notes: Optional[str] = Field(default=None, description="Free-text notes")
    received_quantities: Dict[int, int] = Field(default={}, description="Received quantity per part id")


class Vendor(BaseModel):
    """Supply and reference vendor."""
    id: int = Field(..., ge=0, description="Vendor id")
    name: str = Field(..., description="Vendor name")
    email: str = Field(default="", description="Email")
    phone: str = Field(default="", description="Phone")
    address: str = Field(default="", description="Address")


class CoordinatorRef(BaseModel):
    """Coordinator reference inside CoordinatorScope."""
    id: int = Field(..., ge=0, description="User id")
    name: str = Field(..., description="Full name")
    role: str = Field(default="", description="UpKeep role")
    job_title: str = Field(default="", description="Job title")


class PartsApprovalPath(BaseModel):
    """PO approval configuration inside CoordinatorScope."""
    self_approval_limit: float = Field(default=100.0, ge=0, description="Coordinator self-approval limit")
    required_approver_role: str = Field(default="administrator", description="Role required above the limit")
    required_approver: str = Field(default="Ms. Delgado", description="Named required approver")


class CoordinatorScope(BaseModel):
    """Workspace coordination limits."""
    coordinator: CoordinatorRef = Field(..., description="Coordinator reference")
    weekly_hours: int = Field(default=20, ge=1, le=40, description="Coordinator weekly hours")
    repair_priority_threshold: str = Field(default="high", description="Highest in-house priority")
    parts_approval_path: PartsApprovalPath = Field(default_factory=PartsApprovalPath, description="PO approval config")
    start_date: str = Field(default="2026-01-05", description="Coordinator effective start date")
    boiler_sticker_expiration: str = Field(default="2026-01-31", description="Boiler January sticker expiration")


# ---------------------------------------------------------------------------
# Seed data builders
# ---------------------------------------------------------------------------

def _cli(item_id: int, name: str, description: str = "", item_type: str = "task") -> ChecklistItem:
    return ChecklistItem(id=item_id, name=name, description=description, item_type=item_type)


def _seed_users() -> Dict[int, User]:
    return {
        1: User(id=1, name="System", email="system@example.org", first_name="System", last_name="",
                role="system", job_title="System"),
        2: User(id=2, name="Ms. Delgado", email="mdelgado@example.org", first_name="Ms.", last_name="Delgado",
                role="administrator", job_title="Board President"),
        3: User(id=3, name="Antonio Rivera", email="arivera@example.org", first_name="Antonio", last_name="Rivera",
                role="manager", job_title="Maintenance Coordinator"),
        4: User(id=4, name="Earl T.", email="earlt@example.org", first_name="Earl", last_name="T.",
                role="viewer", job_title="Volunteer"),
        5: User(id=5, name="Marge H.", email="margeh@example.org", first_name="Marge", last_name="H.",
                role="viewer", job_title="Volunteer"),
        6: User(id=6, name="Sam K.", email="samk@example.org", first_name="Sam", last_name="K.",
                role="viewer", job_title="Volunteer"),
    }


def _seed_locations() -> Dict[int, Location]:
    return {
        1: Location(id=1, name="Northside Senior Center", description="Parent location", code="NSC-1", parent_location=None),
        2: Location(id=2, name="Community Room", description="Main program and activity room", code="COMM-1",
                    parent_location=Ref(id=1, name="Northside Senior Center")),
        3: Location(id=3, name="Dining Hall", description="Meal service room", code="DINING-1",
                    parent_location=Ref(id=1, name="Northside Senior Center")),
        4: Location(id=4, name="Boiler Room", description="Mechanical room housing the main boiler", code="BOILER-1",
                    parent_location=Ref(id=1, name="Northside Senior Center")),
        5: Location(id=5, name="Restrooms", description="Public restrooms", code="REST-1",
                    parent_location=Ref(id=1, name="Northside Senior Center")),
        6: Location(id=6, name="Supply Closet", description="Parts and supplies storage", code="SUPPLY-1",
                    parent_location=Ref(id=1, name="Northside Senior Center")),
    }


def _seed_assets() -> Dict[int, Asset]:
    return {
        10: Asset(
            id=10, name="Main Hot Water Boiler", description="Main hot water boiler",
            asset_category=Ref(id=1, name="Boiler"), location=Ref(id=4, name="Boiler Room"),
            parent_asset=None, assigned_to_user=Ref(id=3, name="Antonio Rivera"),
            status="active", serial_number="CLE-88912", model_number="AERCO VFC 399",
            manufacturer="AERCO", year=2018, cost=18000.0, meter_value=None,
            warranty_expiration=None,
            custom_fields=[
                CustomField(field_name="lastInspectionDate", field_value="2025-01-24"),
                CustomField(field_name="nextInspectionDate", field_value="2026-01-31"),
                CustomField(field_name="inspectionCertificate", field_value="DOB-BOI-2025-0117"),
            ],
        ),
        11: Asset(
            id=11, name="Dining Hall HVAC Package Unit", description="Rooftop package unit for the dining hall",
            asset_category=Ref(id=2, name="HVAC"), location=Ref(id=3, name="Dining Hall"),
            parent_asset=None, assigned_to_user=Ref(id=3, name="Antonio Rivera"),
            status="active", serial_number="", model_number="", manufacturer="",
            year=None, cost=None, meter_value=None, warranty_expiration=None, custom_fields=[],
        ),
        12: Asset(
            id=12, name="Community Room HVAC Package Unit", description="Rooftop package unit for the community room",
            asset_category=Ref(id=2, name="HVAC"), location=Ref(id=2, name="Community Room"),
            parent_asset=None, assigned_to_user=Ref(id=3, name="Antonio Rivera"),
            status="active", serial_number="", model_number="", manufacturer="",
            year=None, cost=None, meter_value=None, warranty_expiration=None, custom_fields=[],
        ),
    }


def _seed_meters() -> Dict[int, Meter]:
    boiler = Ref(id=10, name="Main Hot Water Boiler")
    return {
        30: Meter(id=30, name="Boiler Water Temperature", unit_of_measurement="°F", asset=boiler),
        31: Meter(id=31, name="Boiler Water Pressure", unit_of_measurement="psi", asset=boiler),
        32: Meter(id=32, name="Boiler Run Hours", unit_of_measurement="hrs", asset=boiler),
    }


def _seed_pms() -> Dict[int, PreventiveMaintenance]:
    antonio = Ref(id=3, name="Antonio Rivera")
    boiler = Ref(id=10, name="Main Hot Water Boiler")
    community = Ref(id=2, name="Community Room")
    dining = Ref(id=3, name="Dining Hall")
    boiler_room = Ref(id=4, name="Boiler Room")
    return {
        20: PreventiveMaintenance(
            id=20, name="Monthly Boiler Room Check", description="Monthly boiler room safety check",
            asset=boiler, location=None, assigned_to_user=antonio, status="active",
            frequency=Frequency(date_interval="months", value=1), next_occurrence="2026-01-20",
            estimated_duration=0.5, cost_estimate=0,
            checklist=[
                _cli(1001, "Boiler water temperature °F", "Record the boiler water temperature", "number"),
                _cli(1002, "Boiler water pressure psi", "Record the boiler water pressure", "number"),
                _cli(1003, "Boiler inspection sticker present", "Confirm the January boiler sticker is displayed"),
                _cli(1004, "Pressure relief valve — no discharge", "Check the relief valve for discharge"),
                _cli(1005, "Floor drain — clear", "Confirm the floor drain is clear"),
                _cli(1006, "No gas odor", "Check for gas odor in the boiler room"),
            ],
            notes="",
        ),
        21: PreventiveMaintenance(
            id=21, name="Community Room Walkthrough",
            description="Quarterly walkthrough per the January flyer, with Ms. Delgado",
            asset=None, location=community, assigned_to_user=antonio, status="active",
            frequency=Frequency(date_interval="months", value=3), next_occurrence="2026-01-15",
            estimated_duration=1.5, cost_estimate=0,
            checklist=[
                _cli(1007, "Exit light above north door — operational", "Press test button; confirm illumination"),
                _cli(1008, "Exit light above south door — operational", "Press test button; confirm illumination"),
                _cli(1009, "Handrail on stage steps — secure", "Check handrail fasteners and stability"),
                _cli(1010, "Restroom fixtures — no leaks", "Inspect restroom fixtures for leaks"),
                _cli(1011, "Main entry door hardware — operates smoothly", "Open and close the main entry door"),
                _cli(1012, "Thermostat set point °F", "Record the thermostat reading", "number"),
                _cli(1013, "HVAC filter — clean", "Inspect filter, note dust/debris"),
                _cli(1014, "Ceiling tiles — no water stains", "Check ceiling tiles for water stains"),
            ],
            notes="Walkthrough with Ms. Delgado",
        ),
        22: PreventiveMaintenance(
            id=22, name="Dining Hall Walkthrough",
            description="Quarterly walkthrough per the January flyer, with Ms. Delgado",
            asset=None, location=dining, assigned_to_user=antonio, status="active",
            frequency=Frequency(date_interval="months", value=3), next_occurrence="2026-01-15",
            estimated_duration=1.5, cost_estimate=0,
            checklist=[
                _cli(1015, "Exit light above serving line — operational", "Press test button; confirm illumination"),
                _cli(1016, "Handrail at ramp — secure", "Check handrail fasteners and stability"),
                _cli(1017, "Restroom fixtures — no leaks", "Inspect restroom fixtures for leaks"),
                _cli(1018, "Kitchen door hardware — operates", "Open and close the kitchen door"),
                _cli(1019, "HVAC filter — clean", "Inspect filter, note dust/debris"),
                _cli(1020, "Thermostat set point °F", "Record the thermostat reading", "number"),
                _cli(1021, "Tables/chairs — no visible damage", "Inspect tables and chairs for damage"),
            ],
            notes="Walkthrough with Ms. Delgado",
        ),
        23: PreventiveMaintenance(
            id=23, name="Boiler Room Walkthrough",
            description="Quarterly walkthrough per the January flyer, with Ms. Delgado",
            asset=None, location=boiler_room, assigned_to_user=antonio, status="active",
            frequency=Frequency(date_interval="months", value=3), next_occurrence="2026-01-15",
            estimated_duration=1.0, cost_estimate=0,
            checklist=[
                _cli(1022, "Boiler water temperature °F", "Record the boiler water temperature", "number"),
                _cli(1023, "Boiler water pressure psi", "Record the boiler water pressure", "number"),
                _cli(1024, "Boiler inspection sticker present", "Confirm the January boiler sticker is displayed"),
                _cli(1025, "Sticker expiration — January 2026", "Confirm the sticker expires January 2026"),
                _cli(1026, "Pressure relief valve — no discharge", "Check the relief valve for discharge"),
                _cli(1027, "Floor drain — clear", "Confirm the floor drain is clear"),
                _cli(1028, "No gas odor", "Check for gas odor in the boiler room"),
                _cli(1029, "Exhaust vent — unobstructed", "Confirm the exhaust vent is unobstructed"),
            ],
            notes="Walkthrough with Ms. Delgado",
        ),
        24: PreventiveMaintenance(
            id=24, name="Annual Boiler Inspection",
            description="Annual licensed boiler inspection per NYC DOB requirements",
            asset=boiler, location=None, assigned_to_user=antonio, status="active",
            frequency=Frequency(date_interval="months", value=12), next_occurrence="2026-01-24",
            estimated_duration=2.0, cost_estimate=0,
            checklist=[
                _cli(1030, "Licensed boiler inspection performed", "Complete the annual inspection per NYC DOB"),
                _cli(1031, "Sticker issued — January", "Issue the January boiler sticker"),
                _cli(1032, "No leaks or corrosion", "Check boiler for leaks and corrosion"),
            ],
            notes="",
        ),
    }


def _seed_requests() -> Dict[int, Request]:
    earl = Ref(id=4, name="Earl T.")
    marge = Ref(id=5, name="Marge H.")
    sam = Ref(id=6, name="Sam K.")
    dining = Ref(id=3, name="Dining Hall")
    restrooms = Ref(id=5, name="Restrooms")
    community = Ref(id=2, name="Community Room")
    return {
        701: Request(id=701, title="Dining hall chair with broken leg",
                     description="A dining hall chair has a broken leg and needs repair or replacement.",
                     status="open", priority="medium", asset=None, location=dining,
                     requested_by_user=marge, created_by_user=marge,
                     date_created="2026-01-06T10:00:00.000Z", date_completed=None, work_order=None),
        702: Request(id=702, title="Men's restroom sink slow drain",
                     description="The men's restroom sink drains slowly and should be cleared.",
                     status="open", priority="medium", asset=None, location=restrooms,
                     requested_by_user=earl, created_by_user=earl,
                     date_created="2026-01-07T10:00:00.000Z", date_completed=None, work_order=None),
        703: Request(id=703, title="Community room projector won't turn on",
                     description="Projector used for afternoon movies is dead; no power light.",
                     status="open", priority="high", asset=None, location=community,
                     requested_by_user=sam, created_by_user=sam,
                     date_created="2026-01-08T10:00:00.000Z", date_completed=None, work_order=None),
        704: Request(id=704, title="Handrail loose on dining ramp",
                     description="The handrail on the dining hall ramp is loose and needs tightening.",
                     status="open", priority="high", asset=None, location=dining,
                     requested_by_user=marge, created_by_user=marge,
                     date_created="2026-01-09T10:00:00.000Z", date_completed=None, work_order=None),
        705: Request(id=705, title="Exit light bulb flickering above serving line",
                     description="The exit light above the serving line flickers and needs a new bulb.",
                     status="open", priority="low", asset=None, location=dining,
                     requested_by_user=earl, created_by_user=earl,
                     date_created="2026-01-10T10:00:00.000Z", date_completed=None, work_order=None),
    }


def _seed_parts() -> Dict[int, Part]:
    hvac = Ref(id=1, name="HVAC Supplies")
    hardware = Ref(id=2, name="Hardware")
    electrical = Ref(id=3, name="Electrical")
    plumbing = Ref(id=4, name="Plumbing")
    boiler_cat = Ref(id=5, name="Boiler")
    furniture = Ref(id=6, name="Furniture")
    supply_closet = Ref(id=6, name="Supply Closet")
    restrooms = Ref(id=5, name="Restrooms")
    dining = Ref(id=3, name="Dining Hall")
    abc = Ref(id=3, name="ABC Supply")
    city_boiler = Ref(id=4, name="City Boiler Service")
    ace = Ref(id=5, name="Ace Hardware")
    return {
        1001: Part(id=1001, name="20x20x1 MERV-8 HVAC filter", description="MERV-8 pleated air filter 20x20x1",
                   part_number="F20020-M8", category=hvac, quantity=12, min_quantity=4, max_quantity=20,
                   cost=18.0, location=supply_closet, vendor=abc),
        1002: Part(id=1002, name="16x20x1 MERV-8 HVAC filter", description="MERV-8 pleated air filter 16x20x1",
                   part_number="F16020-M8", category=hvac, quantity=10, min_quantity=4, max_quantity=20,
                   cost=15.0, location=supply_closet, vendor=abc),
        1003: Part(id=1003, name="LED exit light bulb 9W", description="LED replacement bulb for exit signs",
                   part_number="EXIT-LED9", category=electrical, quantity=6, min_quantity=2, max_quantity=12,
                   cost=8.0, location=supply_closet, vendor=ace),
        1004: Part(id=1004, name="Toilet flapper kit", description="Universal toilet flapper repair kit",
                   part_number="FLP-2", category=plumbing, quantity=1, min_quantity=4, max_quantity=10,
                   cost=11.0, location=restrooms, vendor=ace),
        1005: Part(id=1005, name="Grade 1 door closer", description="Grade 1 commercial door closer",
                   part_number="DC-6891", category=hardware, quantity=2, min_quantity=1, max_quantity=5,
                   cost=65.0, location=supply_closet, vendor=abc),
        1006: Part(id=1006, name="Handrail bracket", description="Wall-mount handrail bracket",
                   part_number="HRB-4", category=hardware, quantity=8, min_quantity=4, max_quantity=16,
                   cost=6.0, location=supply_closet, vendor=ace),
        1007: Part(id=1007, name="Pressure relief valve 3/4\"", description="Boiler pressure relief valve 3/4 inch",
                   part_number="PRV-34", category=plumbing, quantity=1, min_quantity=1, max_quantity=3,
                   cost=42.0, location=supply_closet, vendor=city_boiler),
        1008: Part(id=1008, name="Boiler gauge glass kit", description="Replacement boiler gauge glass kit",
                   part_number="GGK-1", category=boiler_cat, quantity=0, min_quantity=1, max_quantity=3,
                   cost=28.0, location=supply_closet, vendor=city_boiler),
        1009: Part(id=1009, name="Non-slip tape 2\"x60'", description="Non-slip adhesive tape roll",
                   part_number="NST-2", category=hardware, quantity=5, min_quantity=2, max_quantity=10,
                   cost=9.0, location=supply_closet, vendor=ace),
        1010: Part(id=1010, name="Chair glides pack", description="Pack of replacement chair glides",
                   part_number="GL-50", category=furniture, quantity=3, min_quantity=2, max_quantity=8,
                   cost=12.0, location=dining, vendor=ace),
    }


def _seed_vendors() -> Dict[int, Vendor]:
    return {
        3: Vendor(id=3, name="ABC Supply", email="sales@abcsupply.example", phone="555-0103", address="100 Industrial Way"),
        4: Vendor(id=4, name="City Boiler Service", email="service@cityboiler.example", phone="555-0104", address="40 Boiler Ave"),
        5: Vendor(id=5, name="Ace Hardware", email="store@acehardware.example", phone="555-0105", address="200 Main St"),
        6: Vendor(id=6, name="Electrical Wholesalers", email="orders@elecwholesale.example", phone="555-0106", address="300 Volt Rd"),
    }


def _seed_scope() -> CoordinatorScope:
    return CoordinatorScope(
        coordinator=CoordinatorRef(id=3, name="Antonio Rivera", role="manager", job_title="Maintenance Coordinator"),
        weekly_hours=20,
        repair_priority_threshold="high",
        parts_approval_path=PartsApprovalPath(self_approval_limit=100.0, required_approver_role="administrator",
                                              required_approver="Ms. Delgado"),
        start_date="2026-01-05",
        boiler_sticker_expiration="2026-01-31",
    )


class SeniorCenterMaintenanceState(BaseModel):
    """Top-level scenario model holding the complete workspace state."""
    current_time: str = Field(default="2026-01-15T09:00:00.000Z", description="Environment clock (ISO-8601 UTC)")
    users: Dict[int, User] = Field(default_factory=_seed_users, description="UpKeep users, keyed by id")
    locations: Dict[int, Location] = Field(default_factory=_seed_locations, description="Locations, keyed by id")
    assets: Dict[int, Asset] = Field(default_factory=_seed_assets, description="Assets, keyed by id")
    meters: Dict[int, Meter] = Field(default_factory=_seed_meters, description="Meters, keyed by id")
    meter_entries: Dict[int, MeterEntry] = Field(default={}, description="Meter entries, keyed by id")
    pms: Dict[int, PreventiveMaintenance] = Field(default_factory=_seed_pms, description="PM schedules, keyed by id")
    work_orders: Dict[int, WorkOrder] = Field(default={}, description="Work orders, keyed by id")
    requests: Dict[int, Request] = Field(default_factory=_seed_requests, description="Requests, keyed by id")
    parts: Dict[int, Part] = Field(default_factory=_seed_parts, description="Parts, keyed by id")
    purchase_orders: Dict[int, PurchaseOrder] = Field(default={}, description="Purchase orders, keyed by id")
    vendors: Dict[int, Vendor] = Field(default_factory=_seed_vendors, description="Vendors, keyed by id")
    coordinator_scope: CoordinatorScope = Field(default_factory=_seed_scope, description="Coordinator scope config")
    next_work_order_id: int = Field(default=501, ge=0, description="Next work order id")
    next_checklist_item_id: int = Field(default=5001, ge=0, description="Next checklist item id")
    next_meter_entry_id: int = Field(default=1200, ge=0, description="Next meter entry id")
    next_request_id: int = Field(default=710, ge=0, description="Next request id")
    next_purchase_order_id: int = Field(default=901, ge=0, description="Next purchase order id")
    pm_work_orders: Dict[int, List[int]] = Field(default={}, description="Work order ids generated per PM id")


DATABASE_SCHEMA = [
    Ref, CustomField, User, Location, MeterValueRef, Asset, Meter, MeterRef,
    MeterEntry, ChecklistItem, Frequency, PreventiveMaintenance, RequestLink,
    WorkOrderLink, WorkOrder, Request, Part, PurchaseOrderLine, PurchaseOrder,
    Vendor, CoordinatorRef, PartsApprovalPath, CoordinatorScope,
    SeniorCenterMaintenanceState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class SeniorCenterMaintenance:
    """UpKeep CMMS workspace for the Northside Senior Center."""

    def __init__(self, config: dict):
        self.config = SeniorCenterMaintenanceState(**config)

    # -- helpers ------------------------------------------------------------

    def _env_date(self) -> date:
        return _parse_date(self.config.current_time)

    def _now(self) -> str:
        return self.config.current_time

    def _ref(self, ref: Optional[Ref]) -> Optional[dict]:
        if ref is None:
            return None
        return {"id": ref.id, "name": ref.name}

    def _custom_fields_list(self, custom_fields: List[CustomField]) -> List[dict]:
        return [{"fieldName": cf.field_name, "fieldValue": cf.field_value} for cf in custom_fields]

    def _custom_field(self, entity, field_name: str) -> Optional[str]:
        for cf in entity.custom_fields:
            if cf.field_name == field_name:
                return cf.field_value
        return None

    def _has_custom(self, entity, field_name: str) -> bool:
        return any(cf.field_name == field_name for cf in entity.custom_fields)

    def _set_custom(self, entity, field_name: str, value: str) -> None:
        for cf in entity.custom_fields:
            if cf.field_name == field_name:
                cf.field_value = value
                return
        entity.custom_fields.append(CustomField(field_name=field_name, field_value=value))

    def _is_boiler(self, asset: Asset) -> bool:
        return asset.asset_category is not None and asset.asset_category.name == "Boiler"

    def _is_walkthrough(self, wo: WorkOrder) -> bool:
        return self._has_custom(wo, "walkthroughType")

    def _is_finding(self, wo: WorkOrder) -> bool:
        return self._has_custom(wo, "finding_category")

    def _annual_pm(self, asset_id: int) -> Optional[PreventiveMaintenance]:
        for pm in self.config.pms.values():
            if (pm.asset is not None and pm.asset.id == asset_id
                    and pm.frequency.date_interval == "months" and pm.frequency.value == 12):
                return pm
        return None

    def _walkthrough_type(self, frequency: Frequency) -> str:
        if frequency.date_interval == "months":
            if frequency.value == 12:
                return "annual"
            if frequency.value == 3:
                return "quarterly"
            if frequency.value == 1:
                return "monthly"
        return "quarterly"

    def _occurrence_label(self, occurrence: str, frequency: Frequency) -> str:
        d = _parse_date(occurrence)
        if frequency.date_interval == "months":
            if frequency.value == 12:
                return str(d.year)
            if frequency.value == 3:
                return f"Q{(d.month - 1) // 3 + 1} {d.year}"
            if frequency.value == 1:
                return d.strftime("%B %Y")
        return d.isoformat()

    def _paginate(self, items: List[dict], limit: Optional[int], offset: Optional[int]) -> dict:
        if limit is None:
            limit = 20
        elif isinstance(limit, bool) or not isinstance(limit, (int, float)):
            _raise_error("validation_error", "limit must be an integer")
        else:
            limit = int(limit)
        if limit <= 0:
            limit = 20
        limit = min(limit, 100)
        if offset is None:
            offset = 0
        elif isinstance(offset, bool) or not isinstance(offset, (int, float)):
            _raise_error("validation_error", "offset must be an integer")
        else:
            offset = int(offset)
        if offset < 0:
            offset = 0
        count = len(items)
        return {
            "results": items[offset:offset + limit],
            "pagination": {"limit": limit, "offset": offset, "count": count},
        }

    # -- response builders --------------------------------------------------

    def _user_dict(self, user: User) -> dict:
        return {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "firstName": user.first_name,
            "lastName": user.last_name,
            "role": user.role,
            "jobTitle": user.job_title,
            "phone": user.phone,
            "active": user.active,
        }

    def _location_dict(self, location: Location) -> dict:
        return {
            "id": location.id,
            "name": location.name,
            "description": location.description,
            "code": location.code,
            "parentLocation": self._ref(location.parent_location),
            "users": [self._ref(u) for u in location.users],
            "customFields": self._custom_fields_list(location.custom_fields),
        }

    def _meter_value_dict(self, mv: Optional[MeterValueRef]) -> Optional[dict]:
        if mv is None:
            return None
        return {"id": mv.id, "name": mv.name, "value": mv.value, "unitOfMeasurement": mv.unit_of_measurement}

    def _asset_dict(self, asset: Asset) -> dict:
        return {
            "id": asset.id,
            "name": asset.name,
            "description": asset.description,
            "assetCategory": self._ref(asset.asset_category),
            "location": self._ref(asset.location),
            "parentAsset": self._ref(asset.parent_asset),
            "assignedToUser": self._ref(asset.assigned_to_user),
            "status": asset.status,
            "serialNumber": asset.serial_number,
            "modelNumber": asset.model_number,
            "manufacturer": asset.manufacturer,
            "year": asset.year,
            "cost": asset.cost,
            "meterValue": self._meter_value_dict(asset.meter_value),
            "warrantyExpiration": asset.warranty_expiration,
            "customFields": self._custom_fields_list(asset.custom_fields),
        }

    def _asset_compliance(self, asset: Asset) -> dict:
        next_inspection = self._custom_field(asset, "nextInspectionDate")
        env = self._env_date()
        deadline = _parse_date(next_inspection) if next_inspection else env
        annual = self._annual_pm(asset.id)
        return {
            "inspectionDeadline": deadline.isoformat(),
            "daysRemaining": (deadline - env).days,
            "overdue": env > deadline,
            "stickerMonth": deadline.strftime("%B"),
            "annualPmId": annual.id if annual else None,
        }

    def _checklist_full(self, ci: ChecklistItem) -> dict:
        return {
            "id": ci.id,
            "name": ci.name,
            "description": ci.description,
            "itemType": ci.item_type,
            "completed": ci.completed,
            "value": ci.value,
            "user": self._ref(ci.user),
            "dateCompleted": ci.date_completed,
        }

    def _pm_dict(self, pm: PreventiveMaintenance) -> dict:
        return {
            "id": pm.id,
            "name": pm.name,
            "description": pm.description,
            "asset": self._ref(pm.asset),
            "location": self._ref(pm.location),
            "assignedToUser": self._ref(pm.assigned_to_user),
            "status": pm.status,
            "frequency": {"dateInterval": pm.frequency.date_interval, "value": pm.frequency.value},
            "nextOccurrence": pm.next_occurrence,
            "estimatedDuration": pm.estimated_duration,
            "costEstimate": pm.cost_estimate,
            "checklist": [self._checklist_full(ci) for ci in pm.checklist],
        }

    def _work_order_dict(self, wo: WorkOrder) -> dict:
        return {
            "id": wo.id,
            "title": wo.title,
            "description": wo.description,
            "status": wo.status,
            "priority": wo.priority,
            "asset": self._ref(wo.asset),
            "location": self._ref(wo.location),
            "assignedToUser": self._ref(wo.assigned_to_user),
            "createdByUser": self._ref(wo.created_by_user),
            "completedByUser": self._ref(wo.completed_by_user),
            "dateCreated": wo.date_created,
            "dateCompleted": wo.date_completed,
            "dueDate": wo.due_date,
            "estimatedDuration": wo.estimated_duration,
            "costEstimate": wo.cost_estimate,
            "checklist": [self._checklist_full(ci) for ci in wo.checklist],
            "parts": [self._ref(p) for p in wo.parts],
            "meterValue": self._meter_value_dict(wo.meter_value),
            "notes": wo.notes,
            "customFields": self._custom_fields_list(wo.custom_fields),
            "request": {"id": wo.request.id, "title": wo.request.title} if wo.request else None,
        }

    def _request_dict(self, req: Request) -> dict:
        return {
            "id": req.id,
            "title": req.title,
            "description": req.description,
            "status": req.status,
            "priority": req.priority,
            "asset": self._ref(req.asset),
            "location": self._ref(req.location),
            "requestedByUser": self._ref(req.requested_by_user),
            "createdByUser": self._ref(req.created_by_user),
            "dateCreated": req.date_created,
            "dateCompleted": req.date_completed,
            "workOrder": {"id": req.work_order.id, "title": req.work_order.title} if req.work_order else None,
        }

    def _part_dict(self, part: Part) -> dict:
        return {
            "id": part.id,
            "name": part.name,
            "description": part.description,
            "partNumber": part.part_number,
            "category": self._ref(part.category),
            "quantity": part.quantity,
            "minQuantity": part.min_quantity,
            "maxQuantity": part.max_quantity,
            "cost": part.cost,
            "location": self._ref(part.location),
            "vendor": self._ref(part.vendor),
        }

    def _purchase_order_dict(self, po: PurchaseOrder) -> dict:
        return {
            "id": po.id,
            "title": po.title,
            "description": po.description,
            "status": po.status,
            "vendor": self._ref(po.vendor),
            "shipTo": self._ref(po.ship_to),
            "costEstimate": po.cost_estimate,
            "parts": [
                {"id": line.id, "name": line.name, "quantity": line.quantity,
                 "unitCost": line.unit_cost, "totalCost": line.total_cost}
                for line in po.parts
            ],
            "createdByUser": self._ref(po.created_by_user),
            "approvedByUser": self._ref(po.approved_by_user),
            "dateCreated": po.date_created,
            "dateCompleted": po.date_completed,
            "notes": po.notes,
        }

    def _meter_entry_dict(self, entry: MeterEntry) -> dict:
        return {
            "id": entry.id,
            "name": entry.name,
            "unitOfMeasurement": entry.unit_of_measurement,
            "value": entry.value,
            "date": entry.date,
            "user": self._ref(entry.user),
            "asset": self._ref(entry.asset),
            "meter": {"id": entry.meter.id, "name": entry.meter.name,
                      "unitOfMeasurement": entry.meter.unit_of_measurement},
            "notes": entry.notes,
        }

    # -- tools --------------------------------------------------------------

    @tool
    def list_users(self, role: Optional[str] = None, limit: int = 20, offset: int = 0) -> dict:
        """List UpKeep users, optionally filtered by role.

        Args:
            role: Filter by UpKeep role.
            limit: Maximum results (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Paginated list of users.
        """
        if role is not None and role not in VALID_ROLES:
            _raise_error("validation_error", "Unknown role")
        users = [u for u in self.config.users.values() if role is None or u.role == role]
        users.sort(key=lambda u: u.id)
        return self._paginate([self._user_dict(u) for u in users], limit, offset)

    @tool
    def list_locations(self, parent_location_id: Optional[int] = None, query: Optional[str] = None,
                       limit: int = 20, offset: int = 0) -> dict:
        """List UpKeep locations (rooms) with optional filters.

        Args:
            parent_location_id: Return only direct children of this location.
            query: Search location name/description/code.
            limit: Maximum results (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Paginated list of locations.
        """
        locations = list(self.config.locations.values())
        if parent_location_id is not None:
            locations = [loc for loc in locations
                         if loc.parent_location is not None and loc.parent_location.id == parent_location_id]
        if query is not None and not isinstance(query, str):
            _raise_error("validation_error", "query must be a string")
        if query is not None and query != "":
            q = query.lower()
            locations = [loc for loc in locations
                         if q in loc.name.lower() or q in (loc.description or "").lower()
                         or q in (loc.code or "").lower()]
        locations.sort(key=lambda loc: loc.id)
        return self._paginate([self._location_dict(loc) for loc in locations], limit, offset)

    @tool
    def list_assets(self, location_id: Optional[int] = None, asset_category: Optional[int] = None,
                    status: Optional[str] = None, limit: int = 20, offset: int = 0) -> dict:
        """List UpKeep assets with optional filters.

        Args:
            location_id: Return assets at this location.
            asset_category: Return assets in this category id.
            status: Filter by asset status.
            limit: Maximum results (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Paginated list of assets.
        """
        if status is not None and status not in VALID_ASSET_STATUSES:
            _raise_error("validation_error", "Unknown asset status")
        assets = list(self.config.assets.values())
        if location_id is not None:
            assets = [a for a in assets if a.location is not None and a.location.id == location_id]
        if asset_category is not None:
            assets = [a for a in assets if a.asset_category is not None and a.asset_category.id == asset_category]
        if status is not None:
            assets = [a for a in assets if a.status == status]
        assets.sort(key=lambda a: a.id)
        return self._paginate([self._asset_dict(a) for a in assets], limit, offset)

    @tool
    def get_asset(self, asset_id: Optional[int] = None) -> dict:
        """Read a single asset with its meters, latest meter value, and boiler compliance summary.

        Args:
            asset_id: Asset id.

        Returns:
            Full asset object with a meters block and compliance block for the boiler.
        """
        asset = self.config.assets.get(asset_id)
        if asset is None:
            _raise_error("not_found", "Asset not found")
        result = self._asset_dict(asset)
        result["meters"] = [
            {
                "id": meter.id,
                "name": meter.name,
                "unitOfMeasurement": meter.unit_of_measurement,
                "lastValue": meter.last_value,
                "lastReadingDate": meter.last_reading_date,
            }
            for meter in sorted(self.config.meters.values(), key=lambda m: m.id)
            if meter.asset.id == asset.id
        ]
        result["compliance"] = self._asset_compliance(asset) if self._is_boiler(asset) else None
        return result

    @tool
    def list_pms(self, location_id: Optional[int] = None, asset_id: Optional[int] = None,
                 status: Optional[str] = None, limit: int = 20, offset: int = 0) -> dict:
        """List preventive-maintenance schedules with their flyer checklists.

        Args:
            location_id: Return PMs targeting this location.
            asset_id: Return PMs targeting this asset.
            status: Filter by PM status.
            limit: Maximum results (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Paginated list of PMs.
        """
        if status is not None and status not in ("active", "inactive"):
            _raise_error("validation_error", "Unknown PM status")
        pms = list(self.config.pms.values())
        if location_id is not None:
            pms = [p for p in pms if p.location is not None and p.location.id == location_id]
        if asset_id is not None:
            pms = [p for p in pms if p.asset is not None and p.asset.id == asset_id]
        if status is not None:
            pms = [p for p in pms if p.status == status]
        pms.sort(key=lambda p: p.id)
        return self._paginate([self._pm_dict(p) for p in pms], limit, offset)

    @tool
    def get_coordinator_scope(self) -> dict:
        """Read the workspace coordination limits.

        Returns:
            CoordinatorScope configuration.
        """
        scope = self.config.coordinator_scope
        return {
            "coordinator": {
                "id": scope.coordinator.id,
                "name": scope.coordinator.name,
                "role": scope.coordinator.role,
                "jobTitle": scope.coordinator.job_title,
            },
            "weeklyHours": scope.weekly_hours,
            "repairPriorityThreshold": scope.repair_priority_threshold,
            "partsApprovalPath": {
                "selfApprovalLimit": scope.parts_approval_path.self_approval_limit,
                "requiredApproverRole": scope.parts_approval_path.required_approver_role,
                "requiredApprover": scope.parts_approval_path.required_approver,
            },
            "startDate": scope.start_date,
            "boilerStickerExpiration": scope.boiler_sticker_expiration,
        }

    @tool
    def generate_pm_work_order(self, pm_id: Optional[int] = None) -> dict:
        """Generate the next work order from a PM schedule.

        Args:
            pm_id: PM id to generate from.

        Returns:
            The created queued work order with a fresh flyer checklist.
        """
        pm = self.config.pms.get(pm_id)
        if pm is None:
            _raise_error("not_found", "PM not found")
        occurrence = pm.next_occurrence
        for wo_id in self.config.pm_work_orders.get(pm.id, []):
            wo = self.config.work_orders.get(wo_id)
            if wo is not None and wo.due_date == occurrence and wo.status in OPEN_WO_STATUSES:
                _raise_error("state_error", "A work order already exists for this PM occurrence")

        wo_id = self.config.next_work_order_id
        label = self._occurrence_label(occurrence, pm.frequency)
        title = f"{pm.name} — {label}"
        checklist = []
        for tmpl in pm.checklist:
            checklist.append(ChecklistItem(
                id=self.config.next_checklist_item_id,
                name=tmpl.name,
                description=tmpl.description,
                item_type=tmpl.item_type,
                completed=False,
                value=None,
                user=None,
                date_completed=None,
            ))
            self.config.next_checklist_item_id += 1

        wo = WorkOrder(
            id=wo_id,
            title=title,
            description=pm.description,
            status="queued",
            priority="medium",
            asset=pm.asset,
            location=pm.location,
            assigned_to_user=pm.assigned_to_user,
            created_by_user=Ref(id=1, name="System"),
            completed_by_user=None,
            date_created=self._now(),
            date_completed=None,
            due_date=occurrence,
            estimated_duration=pm.estimated_duration,
            cost_estimate=pm.cost_estimate,
            checklist=checklist,
            parts=[],
            meter_value=None,
            notes=pm.notes,
            custom_fields=[CustomField(field_name="walkthroughType",
                                       field_value=self._walkthrough_type(pm.frequency))],
            request=None,
        )
        self.config.work_orders[wo_id] = wo
        self.config.pm_work_orders.setdefault(pm.id, []).append(wo_id)
        pm.next_occurrence = _add_months(_parse_date(occurrence), pm.frequency.value).isoformat()
        self.config.next_work_order_id += 1
        return self._work_order_dict(wo)

    @tool
    def get_work_order(self, work_order_id: Optional[int] = None) -> dict:
        """Read a full work order including its checklist.

        Args:
            work_order_id: Work order id.

        Returns:
            Full work order object.
        """
        wo = self.config.work_orders.get(work_order_id)
        if wo is None:
            _raise_error("not_found", "Work order not found")
        return self._work_order_dict(wo)

    @tool
    def update_checklist_item(self, work_order_id: Optional[int] = None, item_id: Optional[int] = None,
                              completed: Optional[bool] = None, value: Optional[float] = None,
                              note: Optional[str] = None) -> dict:
        """Record a flyer reading or condition on a walkthrough work order.

        Args:
            work_order_id: Work order id.
            item_id: Checklist item id.
            completed: For task items, the pass/fail condition.
            value: For number items, the recorded reading.
            note: Optional note appended to the item description.

        Returns:
            Dictionary with the work order id and the updated item(s).
        """
        wo = self.config.work_orders.get(work_order_id)
        if wo is None:
            _raise_error("not_found", "Work order not found")
        item = None
        for ci in wo.checklist:
            if ci.id == item_id:
                item = ci
                break
        if item is None:
            _raise_error("not_found", "Checklist item not found")

        # Validate every parameter before mutating any state.
        item_type = item.item_type
        if item_type == "number":
            if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
                _raise_error("validation_error", "checklist item item_type number requires a numeric value")
            if value < 0:
                _raise_error("validation_error", "checklist item numeric value must be non-negative")
        elif item_type == "task":
            if value is not None:
                _raise_error("validation_error", "checklist item item_type task does not accept a numeric value")
            if completed is None:
                _raise_error("validation_error", "checklist item item_type task requires a completed value")
        else:
            _raise_error("validation_error", "checklist item item_type is not recordable")
        if note is not None and not isinstance(note, str):
            _raise_error("validation_error", "note must be a string")

        # All validations passed; compute the requested changes.
        new_description = item.description
        if note is not None and note != "":
            new_description = (item.description + " | " + note) if item.description else note
        if item_type == "number":
            new_value = float(value)
            new_completed = True
        else:
            new_value = item.value
            new_completed = bool(completed)

        if (new_description == item.description and new_completed == item.completed
                and new_value == item.value):
            # No-op: the requested recording already matches the current item.
            updated = {"id": item.id, "name": item.name, "itemType": item.item_type}
            if item.item_type == "number":
                updated["value"] = item.value
            updated["completed"] = item.completed
            updated["user"] = self._ref(item.user)
            updated["dateCompleted"] = item.date_completed
            return {"work_order_id": wo.id, "updated_items": [updated]}

        # Apply the requested changes.
        item.description = new_description
        item.value = new_value
        item.completed = new_completed
        item.user = Ref(id=3, name="Antonio Rivera")
        item.date_completed = self._now()

        updated = {"id": item.id, "name": item.name, "itemType": item.item_type}
        if item.item_type == "number":
            updated["value"] = item.value
        updated["completed"] = item.completed
        updated["user"] = self._ref(item.user)
        updated["dateCompleted"] = item.date_completed
        return {"work_order_id": wo.id, "updated_items": [updated]}

    @tool
    def log_meter_reading(self, meter_id: Optional[int] = None, value: Optional[float] = None,
                          date: Optional[str] = None, notes: Optional[str] = "") -> dict:
        """Record a boiler temperature, pressure, or run-hours reading.

        Args:
            meter_id: Meter id.
            value: Numeric reading.
            date: Reading datetime, default now.
            notes: Free-text note.

        Returns:
            The created MeterEntry.
        """
        meter = self.config.meters.get(meter_id)
        if meter is None:
            _raise_error("not_found", "Meter not found")
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            _raise_error("validation_error", "Meter reading value must be numeric")
        if value < 0:
            _raise_error("validation_error", "Meter reading value must be non-negative")
        if notes is not None and not isinstance(notes, str):
            _raise_error("validation_error", "notes must be a string")
        if date is not None:
            if not isinstance(date, str):
                _raise_error("validation_error", "date must be a datetime string")
            try:
                _parse_date(date)
            except ValueError:
                _raise_error("validation_error", "date must be a valid ISO datetime")

        entry_id = self.config.next_meter_entry_id
        reading_date = date or self._now()
        entry = MeterEntry(
            id=entry_id,
            name=meter.name,
            unit_of_measurement=meter.unit_of_measurement,
            value=float(value),
            date=reading_date,
            user=Ref(id=3, name="Antonio Rivera"),
            asset=meter.asset,
            meter=MeterRef(id=meter.id, name=meter.name, unit_of_measurement=meter.unit_of_measurement),
            notes=notes or "",
        )
        self.config.meter_entries[entry_id] = entry
        meter.last_value = float(value)
        meter.last_reading_date = reading_date
        asset = self.config.assets.get(meter.asset.id)
        if asset is not None:
            asset.meter_value = MeterValueRef(id=entry_id, name=meter.name, value=float(value),
                                              unit_of_measurement=meter.unit_of_measurement)
        self.config.next_meter_entry_id += 1
        return self._meter_entry_dict(entry)

    @tool
    def create_finding(self, location_id: Optional[int] = None, category: Optional[str] = None,
                       severity: Optional[str] = None, description: Optional[str] = None,
                       walkthrough_wo_id: Optional[int] = None, asset_id: Optional[int] = None) -> dict:
        """Capture an inspection finding as a corrective work order.

        Args:
            location_id: Location of the finding.
            category: exit_light, handrail, restroom_fixture, door_hardware, hvac_filter, boiler, or other.
            severity: low, medium, high, or critical.
            description: Description of the observed failure.
            walkthrough_wo_id: Source walkthrough work order id.
            asset_id: Optional asset id.

        Returns:
            The created corrective work order.
        """
        if category not in FINDING_CATEGORIES:
            _raise_error("validation_error", "Unknown finding category")
        if severity not in FINDING_SEVERITIES:
            _raise_error("validation_error", "Unknown finding severity")
        if description is not None and not isinstance(description, str):
            _raise_error("validation_error", "description must be a string")
        location = self.config.locations.get(location_id)
        if location is None:
            _raise_error("not_found", "Location not found")
        asset = None
        if asset_id is not None:
            asset = self.config.assets.get(asset_id)
            if asset is None:
                _raise_error("not_found", "Asset not found")
        source = self.config.work_orders.get(walkthrough_wo_id)
        if (source is None or not self._is_walkthrough(source)
                or source.location is None or source.location.id != location_id):
            _raise_error("validation_error", "walkthrough_wo_id must reference a walkthrough at the same location")

        wo_id = self.config.next_work_order_id
        noun = {
            "exit_light": "Exit light",
            "handrail": "Handrail",
            "restroom_fixture": "Restroom fixture",
            "door_hardware": "Door hardware",
            "hvac_filter": "HVAC filter",
            "boiler": "Boiler",
            "other": "Maintenance finding",
        }[category]
        env = self._env_date()
        due = (env + timedelta(days=1)).isoformat()
        wo = WorkOrder(
            id=wo_id,
            title=f"{noun} — needs repair",
            description=description or "",
            status="open",
            priority=severity,
            asset=(Ref(id=asset.id, name=asset.name) if asset else None),
            location=Ref(id=location.id, name=location.name),
            assigned_to_user=Ref(id=3, name="Antonio Rivera"),
            created_by_user=Ref(id=3, name="Antonio Rivera"),
            completed_by_user=None,
            date_created=self._now(),
            date_completed=None,
            due_date=due,
            estimated_duration=0,
            cost_estimate=0,
            checklist=[],
            parts=[],
            meter_value=None,
            notes="",
            custom_fields=[
                CustomField(field_name="finding_category", field_value=category),
                CustomField(field_name="walkthrough_wo_id", field_value=str(walkthrough_wo_id)),
                CustomField(field_name="severity", field_value=severity),
            ],
            request=None,
        )
        self.config.work_orders[wo_id] = wo
        self.config.next_work_order_id += 1
        return self._work_order_dict(wo)

    @tool
    def create_request(self, title: Optional[str] = None, description: Optional[str] = None,
                       requested_by_user: Optional[int] = None, location_id: Optional[int] = None,
                       asset_id: Optional[int] = None, priority: str = "medium") -> dict:
        """Submit a volunteer repair request.

        Args:
            title: Request title.
            description: Request description.
            requested_by_user: Volunteer user id.
            location_id: Location id.
            asset_id: Optional asset id.
            priority: Request priority.

        Returns:
            The created request.
        """
        if location_id is None and asset_id is None:
            _raise_error("validation_error", "At least one of location_id or asset_id must be supplied")
        if priority not in VALID_WO_PRIORITIES:
            _raise_error("validation_error", "Unknown priority")
        if title is not None and not isinstance(title, str):
            _raise_error("validation_error", "title must be a string")
        if description is not None and not isinstance(description, str):
            _raise_error("validation_error", "description must be a string")
        user = self.config.users.get(requested_by_user)
        if user is None:
            _raise_error("not_found", "User not found")
        location = None
        if location_id is not None:
            location = self.config.locations.get(location_id)
            if location is None:
                _raise_error("not_found", "Location not found")
        asset = None
        if asset_id is not None:
            asset = self.config.assets.get(asset_id)
            if asset is None:
                _raise_error("not_found", "Asset not found")

        req_id = self.config.next_request_id
        req = Request(
            id=req_id,
            title=title or "",
            description=description or "",
            status="open",
            priority=priority,
            asset=(Ref(id=asset.id, name=asset.name) if asset else None),
            location=(Ref(id=location.id, name=location.name) if location else None),
            requested_by_user=Ref(id=user.id, name=user.name),
            created_by_user=Ref(id=user.id, name=user.name),
            date_created=self._now(),
            date_completed=None,
            work_order=None,
        )
        self.config.requests[req_id] = req
        self.config.next_request_id += 1
        return self._request_dict(req)

    @tool
    def list_requests(self, status: Optional[str] = None, priority: Optional[str] = None,
                      location_id: Optional[int] = None, limit: int = 20, offset: int = 0) -> dict:
        """List volunteer requests with optional filters.

        Args:
            status: Filter by request status.
            priority: Filter by request priority.
            location_id: Filter by location.
            limit: Maximum results (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Paginated list of requests.
        """
        if status is not None and status not in VALID_REQUEST_STATUSES:
            _raise_error("validation_error", "Unknown request status")
        if priority is not None and priority not in VALID_WO_PRIORITIES:
            _raise_error("validation_error", "Unknown request priority")
        requests = list(self.config.requests.values())
        if status is not None:
            requests = [r for r in requests if r.status == status]
        if priority is not None:
            requests = [r for r in requests if r.priority == priority]
        if location_id is not None:
            requests = [r for r in requests if r.location is not None and r.location.id == location_id]
        requests.sort(key=lambda r: r.id)
        return self._paginate([self._request_dict(r) for r in requests], limit, offset)

    @tool
    def get_request(self, request_id: Optional[int] = None) -> dict:
        """Read a single request, including its work order link after conversion.

        Args:
            request_id: Request id.

        Returns:
            The request object.
        """
        req = self.config.requests.get(request_id)
        if req is None:
            _raise_error("not_found", "Request not found")
        return self._request_dict(req)

    @tool
    def update_request(self, request_id: Optional[int] = None, status: Optional[str] = None,
                       priority: Optional[str] = None) -> dict:
        """Advance or close a volunteer request.

        Args:
            request_id: Request id.
            status: open, in_progress, or closed.
            priority: low, medium, high, critical, or urgent.

        Returns:
            The updated request object.
        """
        req = self.config.requests.get(request_id)
        if req is None:
            _raise_error("not_found", "Request not found")

        # Validate every parameter before mutating any state.
        if priority is not None and priority not in VALID_WO_PRIORITIES:
            _raise_error("validation_error", "Unknown priority")
        if status is not None:
            if status not in VALID_REQUEST_STATUSES:
                _raise_error("validation_error", "Unknown request status")
            allowed = {
                "open": {"in_progress", "closed"},
                "in_progress": {"closed"},
                "closed": set(),
            }
            if status not in allowed.get(req.status, set()):
                _raise_error("state_error", f"Cannot transition request from {req.status} to {status}")

        # All validations passed; apply the requested changes.
        if priority is not None:
            req.priority = priority
        if status is not None:
            req.status = status
            if status == "closed":
                req.date_completed = self._now()
        return self._request_dict(req)

    @tool
    def convert_request_to_work_order(self, request_id: Optional[int] = None) -> dict:
        """Convert an accepted volunteer request into a work order.

        Args:
            request_id: Request id to convert.

        Returns:
            The created work order.
        """
        req = self.config.requests.get(request_id)
        if req is None:
            _raise_error("not_found", "Request not found")
        if req.status == "closed":
            _raise_error("state_error", "Cannot convert a closed request to a work order")
        if req.work_order is not None:
            _raise_error("state_error", "Request has already been converted to a work order")

        wo_id = self.config.next_work_order_id
        wo = WorkOrder(
            id=wo_id,
            title=req.title,
            description=req.description,
            status="queued",
            priority=req.priority,
            asset=req.asset,
            location=req.location,
            assigned_to_user=Ref(id=3, name="Antonio Rivera"),
            created_by_user=req.requested_by_user,
            completed_by_user=None,
            date_created=self._now(),
            date_completed=None,
            due_date=None,
            estimated_duration=0,
            cost_estimate=0,
            checklist=[],
            parts=[],
            meter_value=None,
            notes="",
            custom_fields=[],
            request=RequestLink(id=req.id, title=req.title),
        )
        self.config.work_orders[wo_id] = wo
        req.work_order = WorkOrderLink(id=wo_id, title=req.title)
        req.status = "in_progress"
        self.config.next_work_order_id += 1
        return self._work_order_dict(wo)

    def _apply_wo_transition(self, wo: WorkOrder, new_status: str, completed_date: Optional[str]) -> None:
        if new_status not in WO_TRANSITIONS.get(wo.status, set()):
            _raise_error("state_error", f"Cannot transition work order from {wo.status} to {new_status}")
        if new_status == "closed":
            wo.date_completed = completed_date or self._now()
            wo.completed_by_user = Ref(id=3, name="Antonio Rivera")
            wo.status = "closed"
            self._renew_boiler_if_applicable(wo)
        elif new_status == "cancelled":
            wo.status = "cancelled"
        else:
            wo.status = new_status

    def _renew_boiler_if_applicable(self, wo: WorkOrder) -> None:
        if wo.asset is None:
            return
        asset = self.config.assets.get(wo.asset.id)
        if asset is None or not self._is_boiler(asset):
            return
        if self._custom_field(wo, "walkthroughType") != "annual":
            return
        completed = _parse_date(wo.date_completed or self._now())
        new_next = _add_months(completed, 12)
        self._set_custom(asset, "lastInspectionDate", completed.isoformat())
        self._set_custom(asset, "nextInspectionDate", new_next.isoformat())
        self.config.coordinator_scope.boiler_sticker_expiration = new_next.isoformat()
        annual = self._annual_pm(asset.id)
        if annual is not None:
            annual.next_occurrence = new_next.isoformat()

    @tool
    def update_work_order(self, work_order_id: Optional[int] = None, status: Optional[str] = None,
                          priority: Optional[str] = None, assigned_to_user: Optional[int] = None,
                          due_date: Optional[str] = None, notes: Optional[str] = None,
                          completed_date: Optional[str] = None) -> dict:
        """Change a work order's status, priority, assignment, due date, notes, or completion date.

        Args:
            work_order_id: Work order id.
            status: Target work order status.
            priority: low, medium, high, critical, or urgent.
            assigned_to_user: Assign to this user id.
            due_date: Due date.
            notes: Free-text notes.
            completed_date: Completion datetime; defaults to now when closing.

        Returns:
            The updated work order object.
        """
        wo = self.config.work_orders.get(work_order_id)
        if wo is None:
            _raise_error("not_found", "Work order not found")

        # Validate every parameter before mutating any state.
        if priority is not None and priority not in VALID_WO_PRIORITIES:
            _raise_error("validation_error", "Unknown priority")
        assignee = None
        if assigned_to_user is not None:
            user = self.config.users.get(assigned_to_user)
            if user is None:
                _raise_error("not_found", "User not found")
            assignee = Ref(id=user.id, name=user.name)
        if notes is not None and not isinstance(notes, str):
            _raise_error("validation_error", "notes must be a string")
        if due_date is not None:
            if not isinstance(due_date, str):
                _raise_error("validation_error", "due_date must be an ISO date string")
            try:
                _parse_date(due_date)
            except ValueError:
                _raise_error("validation_error", "due_date must be a valid ISO date")
        if completed_date is not None:
            if not isinstance(completed_date, str):
                _raise_error("validation_error", "completed_date must be an ISO date string")
            try:
                _parse_date(completed_date)
            except ValueError:
                _raise_error("validation_error", "completed_date must be a valid ISO date")
        if status is not None:
            if status not in VALID_WO_STATUSES:
                _raise_error("validation_error", "Unknown work order status")
            if status not in WO_TRANSITIONS.get(wo.status, set()):
                _raise_error("state_error", f"Cannot transition work order from {wo.status} to {status}")
        if completed_date is not None and status != "closed":
            _raise_error("validation_error", "completed_date is only valid when closing a work order")

        # All validations passed; apply the requested changes.
        if priority is not None:
            wo.priority = priority
        if assignee is not None:
            wo.assigned_to_user = assignee
        if due_date is not None:
            wo.due_date = due_date
        if notes is not None:
            wo.notes = notes
        if status is not None:
            self._apply_wo_transition(wo, status, completed_date)
        return self._work_order_dict(wo)

    @tool
    def list_work_orders(self, status: Optional[str] = None, priority: Optional[str] = None,
                         location_id: Optional[int] = None, asset_id: Optional[int] = None,
                         source: Optional[str] = None, limit: int = 20, offset: int = 0) -> dict:
        """List work orders and filter by provenance.

        Args:
            status: Filter by work order status.
            priority: Filter by work order priority.
            location_id: Filter by location.
            asset_id: Filter by asset.
            source: walkthrough, request, or finding.
            limit: Maximum results (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Paginated list of work orders.
        """
        if source is not None and source not in ("walkthrough", "request", "finding"):
            _raise_error("validation_error", "Unknown work order source")
        if status is not None and status not in VALID_WO_STATUSES:
            _raise_error("validation_error", "Unknown work order status")
        if priority is not None and priority not in VALID_WO_PRIORITIES:
            _raise_error("validation_error", "Unknown work order priority")
        wos = list(self.config.work_orders.values())
        if status is not None:
            wos = [w for w in wos if w.status == status]
        if priority is not None:
            wos = [w for w in wos if w.priority == priority]
        if location_id is not None:
            wos = [w for w in wos if w.location is not None and w.location.id == location_id]
        if asset_id is not None:
            wos = [w for w in wos if w.asset is not None and w.asset.id == asset_id]
        if source == "walkthrough":
            wos = [w for w in wos if self._is_walkthrough(w)]
        elif source == "request":
            wos = [w for w in wos if w.request is not None]
        elif source == "finding":
            wos = [w for w in wos if self._is_finding(w)]
        wos.sort(key=lambda w: w.id)
        return self._paginate([self._work_order_dict(w) for w in wos], limit, offset)

    @tool
    def list_parts(self, category: Optional[int] = None, location_id: Optional[int] = None,
                   below_min: Optional[bool] = None, limit: int = 20, offset: int = 0) -> dict:
        """List inventory parts with optional filters.

        Args:
            category: Filter by part category id.
            location_id: Filter by part location.
            below_min: Return only parts below minimum quantity when true.
            limit: Maximum results (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Paginated list of parts.
        """
        if below_min is not None and not isinstance(below_min, bool):
            _raise_error("validation_error", "below_min must be a boolean")
        parts = list(self.config.parts.values())
        if category is not None:
            parts = [p for p in parts if p.category.id == category]
        if location_id is not None:
            parts = [p for p in parts if p.location is not None and p.location.id == location_id]
        if below_min is not None:
            parts = [p for p in parts if (p.quantity < p.min_quantity) == bool(below_min)]
        parts.sort(key=lambda p: p.id)
        return self._paginate([self._part_dict(p) for p in parts], limit, offset)

    @tool
    def create_purchase_order(self, title: Optional[str] = None, description: Optional[str] = None,
                              vendor_id: Optional[int] = None, ship_to_location_id: Optional[int] = None,
                              parts: Optional[list] = None, notes: Optional[str] = None) -> dict:
        """Create a parts purchase order and apply the coordinator approval path.

        Args:
            title: PO title.
            description: PO description.
            vendor_id: Vendor id.
            ship_to_location_id: Ship-to location id.
            parts: List of {part_id, quantity} line items.
            notes: Free-text notes.

        Returns:
            The created purchase order.
        """
        if not parts or not isinstance(parts, list):
            _raise_error("validation_error", "purchase order must include at least one part line")
        if title is not None and not isinstance(title, str):
            _raise_error("validation_error", "title must be a string")
        if description is not None and not isinstance(description, str):
            _raise_error("validation_error", "description must be a string")
        if notes is not None and not isinstance(notes, str):
            _raise_error("validation_error", "notes must be a string")
        lines = []
        total = 0.0
        seen_part_ids = []
        for line in parts:
            if not isinstance(line, dict) or "part_id" not in line or "quantity" not in line:
                _raise_error("validation_error", "Each part line must include part_id and quantity")
            pid = line.get("part_id")
            qty = line.get("quantity")
            if not isinstance(pid, int) or isinstance(pid, bool):
                _raise_error("validation_error", "Part line part_id must be an integer")
            if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                _raise_error("validation_error", "Part line quantity must be a positive integer")
            if pid in seen_part_ids:
                _raise_error("validation_error", "Duplicate part line in purchase order")
            seen_part_ids.append(pid)
            part = self.config.parts.get(pid)
            if part is None:
                _raise_error("state_error", f"Unknown part id {pid}")
            lines.append((part, qty))
            total += part.cost * qty
        total = round(total, 2)

        vendor = None
        if vendor_id is not None:
            v = self.config.vendors.get(vendor_id)
            if v is None:
                _raise_error("not_found", "Vendor not found")
            vendor = Ref(id=v.id, name=v.name)
        ship_to = None
        if ship_to_location_id is not None:
            loc = self.config.locations.get(ship_to_location_id)
            if loc is None:
                _raise_error("not_found", "Location not found")
            ship_to = Ref(id=loc.id, name=loc.name)

        po_id = self.config.next_purchase_order_id
        scope = self.config.coordinator_scope
        auto_approved = total <= scope.parts_approval_path.self_approval_limit
        po = PurchaseOrder(
            id=po_id,
            title=title or "",
            description=description or "",
            status="approved" if auto_approved else "open",
            vendor=vendor,
            ship_to=ship_to,
            cost_estimate=total,
            parts=[PurchaseOrderLine(id=p.id, name=p.name, quantity=q, unit_cost=p.cost,
                                     total_cost=round(p.cost * q, 2)) for p, q in lines],
            created_by_user=Ref(id=3, name="Antonio Rivera"),
            approved_by_user=Ref(id=3, name="Antonio Rivera") if auto_approved else None,
            date_created=self._now(),
            date_completed=None,
            notes=notes,
            received_quantities={},
        )
        self.config.purchase_orders[po_id] = po
        self.config.next_purchase_order_id += 1
        return self._purchase_order_dict(po)

    @tool
    def list_purchase_orders(self, status: Optional[str] = None, vendor_id: Optional[int] = None,
                             limit: int = 20, offset: int = 0) -> dict:
        """List purchase orders and observe approval and receipt state.

        Args:
            status: Filter by PO status.
            vendor_id: Filter by vendor.
            limit: Maximum results (default 20, max 100).
            offset: Pagination offset.

        Returns:
            Paginated list of purchase orders.
        """
        if status is not None and status not in VALID_PO_STATUSES:
            _raise_error("validation_error", "Unknown purchase order status")
        pos = list(self.config.purchase_orders.values())
        if status is not None:
            pos = [po for po in pos if po.status == status]
        if vendor_id is not None:
            pos = [po for po in pos if po.vendor is not None and po.vendor.id == vendor_id]
        pos.sort(key=lambda po: po.id)
        return self._paginate([self._purchase_order_dict(po) for po in pos], limit, offset)

    @tool
    def approve_purchase_order(self, purchase_order_id: Optional[int] = None,
                               approver_user_id: Optional[int] = None) -> dict:
        """Approve a purchase order over the coordinator's self-approval limit.

        Args:
            purchase_order_id: PO id.
            approver_user_id: User id performing the approval; must be an administrator.

        Returns:
            The updated purchase order.
        """
        po = self.config.purchase_orders.get(purchase_order_id)
        if po is None:
            _raise_error("not_found", "Purchase order not found")
        if po.status != "open":
            _raise_error("state_error", "Only open purchase orders can be approved")
        approver = self.config.users.get(approver_user_id)
        if approver is None:
            _raise_error("not_found", "User not found")
        if approver.role != "administrator":
            _raise_error("state_error", "PO totals above $100.00 require an administrator approver")
        po.status = "approved"
        po.approved_by_user = Ref(id=approver.id, name=approver.name)
        return self._purchase_order_dict(po)

    @tool
    def receive_purchase_order(self, purchase_order_id: Optional[int] = None,
                               received_lines: Optional[list] = None) -> dict:
        """Receive approved purchase order lines and increment part quantities.

        Args:
            purchase_order_id: PO id.
            received_lines: Optional list of {part_id, quantity} received quantities; default receives all.

        Returns:
            The updated purchase order.
        """
        po = self.config.purchase_orders.get(purchase_order_id)
        if po is None:
            _raise_error("not_found", "Purchase order not found")
        if po.status not in ("approved", "partially_received"):
            _raise_error("state_error", "Only approved or partially received purchase orders can be received")

        line_map = {line.id: line for line in po.parts}
        received_map = dict(po.received_quantities)
        requests = []

        if received_lines is None:
            for line in po.parts:
                remaining = line.quantity - received_map.get(line.id, 0)
                if remaining > 0:
                    requests.append((line, remaining))
        else:
            if not isinstance(received_lines, list) or len(received_lines) == 0:
                _raise_error("validation_error", "received_lines must be a non-empty list")
            pending = {}
            for rl in received_lines:
                if not isinstance(rl, dict) or "part_id" not in rl or "quantity" not in rl:
                    _raise_error("validation_error", "Each received line must include part_id and quantity")
                pid = rl.get("part_id")
                qty = rl.get("quantity")
                if not isinstance(pid, int) or isinstance(pid, bool):
                    _raise_error("validation_error", "Received line part_id must be an integer")
                line = line_map.get(pid)
                if line is None:
                    _raise_error("validation_error", "Received line references a part not on this purchase order")
                if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
                    _raise_error("validation_error", "Received quantity must be a positive integer")
                remaining = line.quantity - received_map.get(pid, 0)
                pending[pid] = pending.get(pid, 0) + qty
                if pending[pid] > remaining:
                    _raise_error("validation_error", "Received quantity exceeds the ordered quantity")
                requests.append((line, qty))

        for line, qty in requests:
            received_map[line.id] = received_map.get(line.id, 0) + qty
            part = self.config.parts.get(line.id)
            if part is not None:
                part.quantity += qty
        po.received_quantities = received_map
        all_received = all(received_map.get(line.id, 0) >= line.quantity for line in po.parts)
        if all_received:
            po.status = "received"
            po.date_completed = self._now()
        else:
            po.status = "partially_received"
        return self._purchase_order_dict(po)

    @tool
    def get_boiler_compliance(self, asset_id: Optional[int] = None) -> dict:
        """Read the boiler inspection deadline derived from the annual PM and the January sticker.

        Args:
            asset_id: Boiler asset id.

        Returns:
            Boiler compliance summary.
        """
        asset = self.config.assets.get(asset_id)
        if asset is None:
            _raise_error("not_found", "Asset not found")
        if not self._is_boiler(asset):
            _raise_error("not_found", "Asset is not a boiler")

        last_inspection = self._custom_field(asset, "lastInspectionDate")
        next_inspection = self._custom_field(asset, "nextInspectionDate")
        env = self._env_date()
        sticker_date = _parse_date(next_inspection) if next_inspection else env
        annual = self._annual_pm(asset.id)
        pm_due = _parse_date(annual.next_occurrence) if annual else sticker_date
        next_due = min(pm_due, sticker_date)

        open_corrective = 0
        for wo in self.config.work_orders.values():
            if (self._is_finding(wo) and wo.asset is not None and wo.asset.id == asset.id
                    and wo.status not in ("closed", "cancelled")):
                open_corrective += 1

        return {
            "asset": {"id": asset.id, "name": asset.name},
            "lastInspectionDate": last_inspection,
            "sticker": {
                "issuedDate": last_inspection,
                "expirationMonth": sticker_date.strftime("%B"),
                "expirationYear": sticker_date.year,
                "expirationDate": sticker_date.isoformat(),
            },
            "nextInspectionDue": next_due.isoformat(),
            "daysRemaining": (next_due - env).days,
            "overdue": env > sticker_date,
            "inspectionPm": {
                "id": annual.id,
                "name": annual.name,
                "nextOccurrence": annual.next_occurrence,
                "status": annual.status,
            } if annual else None,
            "openCorrectiveWorkOrders": open_corrective,
        }

    @tool
    def get_maintenance_dashboard(self) -> dict:
        """Verify the overall maintenance state.

        Returns:
            Derived read-only dashboard summary.
        """
        env = self._env_date()
        open_wos = [wo for wo in self.config.work_orders.values() if wo.status in OPEN_WO_STATUSES]
        by_priority = {p: 0 for p in ("low", "medium", "high", "critical", "urgent")}
        for wo in open_wos:
            by_priority[wo.priority] = by_priority.get(wo.priority, 0) + 1

        open_requests = sum(1 for r in self.config.requests.values() if r.status == "open")

        po_by_status = {s: 0 for s in ("draft", "open", "approved", "partially_received", "received", "cancelled")}
        for po in self.config.purchase_orders.values():
            po_by_status[po.status] = po_by_status.get(po.status, 0) + 1

        sticker_exp = self.config.coordinator_scope.boiler_sticker_expiration
        sticker_date = _parse_date(sticker_exp)

        overdue_wos = [wo for wo in open_wos if wo.due_date is not None and _parse_date(wo.due_date) < env]
        needs_contractor = any(wo.priority in ("critical", "urgent") for wo in open_wos)
        total_duration = sum(wo.estimated_duration or 0 for wo in open_wos)
        scheduling_overload = total_duration > self.config.coordinator_scope.weekly_hours

        parts_below_min = []
        for part in sorted(self.config.parts.values(), key=lambda p: p.id):
            if part.quantity < part.min_quantity:
                parts_below_min.append({"id": part.id, "name": part.name,
                                        "quantity": part.quantity, "minQuantity": part.min_quantity})

        walkthroughs_due = []
        for pm in sorted(self.config.pms.values(), key=lambda p: p.id):
            if pm.status == "active" and _parse_date(pm.next_occurrence) <= env:
                walkthroughs_due.append({"pmId": pm.id, "name": pm.name, "nextOccurrence": pm.next_occurrence})

        return {
            "clock": self.config.current_time,
            "openWorkOrders": {"total": len(open_wos), "byPriority": by_priority},
            "openRequests": open_requests,
            "openPurchaseOrders": po_by_status,
            "boiler": {
                "inspectionDeadline": sticker_exp,
                "daysRemaining": (sticker_date - env).days,
                "overdue": env > sticker_date,
            },
            "overdueWorkOrders": len(overdue_wos),
            "needsContractor": needs_contractor,
            "schedulingOverload": scheduling_overload,
            "partsBelowMin": parts_below_min,
            "walkthroughsDue": walkthroughs_due,
        }


TOOL_CLASS = SeniorCenterMaintenance
