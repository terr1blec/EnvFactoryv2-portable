"""MeterFieldServiceDesk — the field-services system of record for Cedar Ridge Water Works.

Meter-as-asset inventory per service address, bimonthly route read cycles with their
validate/export gate, inbound AMI consumption alerts, and the dispatch lifecycle of field
service orders (re-read, leak, meter swap, accuracy test, connect/disconnect/restore) with
crews, appointments and completion records.  Every dated obligation is derived on demand
from the desk clock (``current_time``) and ``policy_windows`` — never stored.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------

DESK_OFFSET = "-04:00"

WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

SHIFT_START = time(7, 0)
SHIFT_END = time(15, 30)
SHIFT_HOURS = 8.5

PRIORITY_RANK = {"emergency": 0, "urgent": 1, "routine": 2, "program": 3}

APPOINTMENT_WINDOWS = {
    "am": ("08:00", "12:00"),
    "pm": ("12:00", "16:00"),
    "all_day": ("08:00", "16:00"),
    "SLOT_0800_1000": ("08:00", "10:00"),
    "SLOT_1000_1200": ("10:00", "12:00"),
    "SLOT_1200_1400": ("12:00", "14:00"),
    "SLOT_1400_1600": ("14:00", "16:00"),
    "NO_APPOINTMENT": (None, None),
}

CAPABILITY_TAGS = [
    "meter_reading", "meter_swap", "meter_setting", "meter_test", "endpoint_service",
    "remote_disconnect", "leak_detection", "acoustic_survey", "valve_exercise", "excavation",
    "confined_space", "service_line_inspection", "plumbing_repair", "traffic_control",
    "disinfection", "meter_shop_bench",
]

ORDER_TYPES = {
    "reread": {"label": "Meter re-read", "default_priority": "urgent", "sla_hours": 48,
               "required_capabilities": ["meter_reading"], "authorization_required": False,
               "produces_read": True, "meter_required": True},
    "high_consumption_check": {"label": "High consumption investigation", "default_priority": "urgent",
                               "sla_hours": 72, "required_capabilities": ["meter_reading", "leak_detection"],
                               "authorization_required": False, "produces_read": True, "meter_required": True},
    "leak_investigation": {"label": "Leak investigation", "default_priority": "urgent", "sla_hours": 24,
                           "required_capabilities": ["leak_detection"], "authorization_required": False,
                           "produces_read": False, "meter_required": True},
    "leak_repair": {"label": "Utility-side leak repair", "default_priority": "urgent", "sla_hours": 48,
                    "required_capabilities": ["excavation", "plumbing_repair"], "authorization_required": False,
                    "produces_read": False, "meter_required": False},
    "leak_recheck": {"label": "Customer-side leak recheck", "default_priority": "routine", "sla_hours": 336,
                     "required_capabilities": ["leak_detection"], "authorization_required": False,
                     "produces_read": False, "meter_required": False},
    "meter_accuracy_test": {"label": "Customer-requested accuracy test", "default_priority": "routine",
                            "sla_hours": 168, "required_capabilities": ["meter_test", "meter_swap"],
                            "authorization_required": False, "produces_read": True, "meter_required": True},
    "meter_swap": {"label": "Meter exchange", "default_priority": "routine", "sla_hours": 120,
                   "required_capabilities": ["meter_swap", "meter_setting"], "authorization_required": False,
                   "produces_read": True, "meter_required": True},
    "meter_installation": {"label": "New meter installation", "default_priority": "routine", "sla_hours": 120,
                           "required_capabilities": ["meter_setting"], "authorization_required": False,
                           "produces_read": True, "meter_required": False},
    "meter_removal": {"label": "Meter removal (vacancy/abandonment)", "default_priority": "routine",
                      "sla_hours": 168, "required_capabilities": ["meter_setting"],
                      "authorization_required": False, "produces_read": True, "meter_required": True},
    "endpoint_swap": {"label": "AMI/AMR endpoint replacement", "default_priority": "routine", "sla_hours": 168,
                      "required_capabilities": ["endpoint_service"], "authorization_required": False,
                      "produces_read": False, "meter_required": False},
    "turn_off": {"label": "Disconnect for non-payment or waste", "default_priority": "urgent", "sla_hours": 72,
                 "required_capabilities": ["remote_disconnect", "meter_setting"],
                 "authorization_required": True, "produces_read": True, "meter_required": True},
    "turn_on": {"label": "Restoration of service", "default_priority": "emergency", "sla_hours": 24,
                "required_capabilities": ["remote_disconnect", "meter_setting"],
                "authorization_required": True, "produces_read": True, "meter_required": True},
    "restricted_flow": {"label": "Restricted-flow device install", "default_priority": "urgent", "sla_hours": 72,
                        "required_capabilities": ["meter_setting", "remote_disconnect"],
                        "authorization_required": True, "produces_read": False, "meter_required": True},
    "final_read": {"label": "Final read at move-out", "default_priority": "routine", "sla_hours": 72,
                   "required_capabilities": ["meter_reading"], "authorization_required": False,
                   "produces_read": True, "meter_required": True},
    "curb_stop_inspection": {"label": "Curb stop/valve inspection", "default_priority": "routine",
                             "sla_hours": 336, "required_capabilities": ["valve_exercise", "excavation"],
                             "authorization_required": False, "produces_read": False, "meter_required": False},
    "valve_exercise": {"label": "Distribution valve exercise", "default_priority": "program", "sla_hours": 336,
                       "required_capabilities": ["valve_exercise"], "authorization_required": False,
                       "produces_read": False, "meter_required": False},
    "meter_damage_repair": {"label": "Damaged meter or vault repair", "default_priority": "urgent",
                            "sla_hours": 48, "required_capabilities": ["meter_setting", "confined_space"],
                            "authorization_required": False, "produces_read": False, "meter_required": True},
    "service_line_inspection": {"label": "Service line material verification", "default_priority": "program",
                                "sla_hours": 336, "required_capabilities": ["service_line_inspection"],
                                "authorization_required": False, "produces_read": False, "meter_required": False},
}

# order_type -> the read_type its completion record writes (None = no read produced)
ORDER_READ_TYPE = {
    "reread": "reread",
    "final_read": "final",
    "high_consumption_check": "actual",
    "meter_accuracy_test": "actual",
    "meter_installation": "initial",
    "meter_removal": "final",
    "meter_swap": "meter_change",
    "turn_off": "final",
    "turn_on": "initial",
}

READ_SOURCES = ["ami_network", "amr_drive_by", "handheld_route", "manual_field_entry",
                "customer_supplied", "estimated"]
READ_TYPES = ["actual", "estimated", "reread", "final", "initial", "no_read", "zero_use", "meter_change"]
READ_EXCEPTION_CODES = ["high_consumption", "low_consumption", "zero_consumption", "prior_read_higher",
                        "possible_rollover", "continuous_flow", "reverse_flow", "meter_stopped",
                        "out_of_range_increment", "missing_read", "unreadable_register",
                        "read_outside_window"]
ALERT_TYPES = {
    "continuous_flow": {"severity": "critical", "window_hours": 24},
    "high_consumption": {"severity": "warning", "window_hours": 24},
    "reverse_flow": {"severity": "warning", "window_hours": 24},
    "zero_consumption": {"severity": "info", "window_hours": 48},
    "meter_stopped": {"severity": "warning", "window_hours": 24},
    "endpoint_offline": {"severity": "warning", "window_hours": 72},
    "low_battery": {"severity": "info", "window_hours": 168},
    "tamper_detected": {"severity": "critical", "window_hours": 24},
}
ALERT_RESOLUTION_CODES = ["leak_found_utility_side", "leak_found_customer_side", "no_leak_found",
                          "meter_replaced", "endpoint_replaced", "seasonal_vacancy", "irrigation_seasonal",
                          "data_error_corrected", "customer_notified"]
COMPLETION_CODES = ["work_completed", "reread_obtained", "read_obtained", "meter_replaced",
                    "meter_tested_passed", "meter_tested_failed", "endpoint_replaced",
                    "service_disconnected", "service_restored", "flow_restricted",
                    "leak_repaired_utility_side", "leak_found_customer_side", "leak_not_found",
                    "damage_repaired", "valve_operated", "material_verified", "parts_needed",
                    "no_access", "customer_refused", "unsafe_condition", "address_not_found",
                    "meter_not_found", "abandoned_service", "authorization_missing"]
UNABLE_CODES = ["parts_needed", "no_access", "customer_refused", "unsafe_condition", "address_not_found",
                "meter_not_found", "abandoned_service", "authorization_missing"]
CANCELLATION_REASONS = ["customer_resolved", "duplicate_order", "order_entered_in_error",
                        "account_paid_prior_to_dispatch", "service_address_vacant", "emergency_priority_shift",
                        "customer_cancelled", "absorbed_by_related_order", "no_longer_required_by_billing",
                        "weather"]
METER_TYPES = ["positive_displacement", "multijet", "turbine", "compound", "propeller", "ultrasonic",
               "fire_service"]
METER_MODELS = [
    {"manufacturer": "Badger Meter", "model": "Recordall M25", "meter_type": "positive_displacement"},
    {"manufacturer": "Badger Meter", "model": "Recordall M35", "meter_type": "positive_displacement"},
    {"manufacturer": "Badger Meter", "model": "Recordall M120", "meter_type": "positive_displacement"},
    {"manufacturer": "Badger Meter", "model": "E-Series 3500", "meter_type": "ultrasonic"},
    {"manufacturer": "Sensus", "model": "SR-II", "meter_type": "positive_displacement"},
    {"manufacturer": "Sensus", "model": "iPERL", "meter_type": "ultrasonic"},
    {"manufacturer": "Sensus", "model": "OMNI R2", "meter_type": "compound"},
    {"manufacturer": "Neptune", "model": "T-10", "meter_type": "positive_displacement"},
    {"manufacturer": "Neptune", "model": "Mach 10", "meter_type": "turbine"},
    {"manufacturer": "Kamstrup", "model": "flowIQ 2100", "meter_type": "ultrasonic"},
    {"manufacturer": "Master Meter", "model": "Bottom Line", "meter_type": "multijet"},
    {"manufacturer": "Mueller/Hersey", "model": "MVR", "meter_type": "positive_displacement"},
]
ENDPOINT_TYPES = ["amr_radio", "ami_mesh", "ami_cellular", "ami_remote_disconnect", "manual_only"]
CREW_TYPES = ["meter_services", "field_service_leak", "distribution_maintenance", "valve_crew",
              "contractor_meter", "standby_emergency"]
SERVICE_ORDER_SOURCES = ["customer_contact_center", "billing_system", "collections", "ami_alert",
                         "field_discovery", "compliance_program", "preventive_program", "municipal_311"]
LEAK_LOCATION_CODES = ["meter_inlet", "meter_outlet", "meter_vault", "curb_stop", "customer_service_line",
                       "customer_plumbing_interior", "irrigation_system", "sprinkler_system",
                       "pool_fill_line", "fire_service_line", "distribution_main_main", "unknown"]
ERROR_CODES = ["VALIDATION_ERROR", "NOT_FOUND", "SERVICE_ADDRESS_NOT_FOUND", "METER_NOT_FOUND",
               "METER_NOT_IN_SERVICE", "METER_ALREADY_INSTALLED", "UNMETERED_ADDRESS",
               "DUPLICATE_SERIAL_NUMBER", "READ_CYCLE_NOT_FOUND", "READ_CYCLE_CLOSED",
               "READ_CYCLE_EXPORTED", "READ_CYCLE_NOT_EXPORTABLE", "CYCLE_OVERLAP_EXISTS",
               "ROUTE_SUSPENDED", "DUPLICATE_READ", "READ_BELOW_PRIOR", "READ_NOT_FOUND",
               "ALREADY_RESOLVED", "ALERT_NOT_FOUND", "ALERT_ALREADY_RESOLVED", "ALERT_NOT_ACTIONABLE",
               "SERVICE_ORDER_NOT_FOUND", "SERVICE_ORDER_TERMINAL", "ORDER_INVALID_TRANSITION",
               "ORDER_MISSING_AUTHORIZATION", "AUTHORIZATION_REQUIRED", "SHUTOFF_NOTICE_NOT_ELAPSED",
               "SHUTOFF_BLACKOUT_DAY", "NO_ACCESS_ATTEMPTS_EXHAUSTED", "FINAL_READ_REQUIRED",
               "FOLLOW_UP_REQUIRED", "CREW_NOT_AVAILABLE", "CREW_CAPABILITY_MISSING",
               "CREW_CAPACITY_EXCEEDED", "APPOINTMENT_CONFLICT", "APPOINTMENT_ON_HOLIDAY",
               "TOO_MANY_RESCHEDULES", "INSTALLED_METER_NOT_IN_STOCK", "INSTALLED_METER_TEST_OVERDUE",
               "METER_TEST_DATE_IN_FUTURE", "CANCELLATION_REASON_REQUIRED", "NOT_A_BUSINESS_DAY",
               "REFERENCE_TABLE_NOT_FOUND"]

HOLIDAYS_2026 = [
    {"date": "2026-01-01", "name": "New Year's Day", "observed": True},
    {"date": "2026-01-19", "name": "Martin Luther King Jr. Day", "observed": True},
    {"date": "2026-02-16", "name": "Presidents' Day", "observed": True},
    {"date": "2026-05-25", "name": "Memorial Day", "observed": True},
    {"date": "2026-06-19", "name": "Juneteenth", "observed": True},
    {"date": "2026-07-03", "name": "Independence Day (observed)", "observed": True},
    {"date": "2026-09-07", "name": "Labor Day", "observed": True},
    {"date": "2026-10-12", "name": "Columbus / Indigenous Peoples' Day", "observed": True},
    {"date": "2026-11-11", "name": "Veterans Day", "observed": True},
    {"date": "2026-11-26", "name": "Thanksgiving", "observed": True},
    {"date": "2026-11-27", "name": "Day after Thanksgiving", "observed": True},
    {"date": "2026-12-24", "name": "Christmas Eve", "observed": True},
    {"date": "2026-12-25", "name": "Christmas", "observed": True},
]

REFERENCE_DATA = {
    "order_types": [dict(code=code, **spec) for code, spec in ORDER_TYPES.items()],
    "read_sources": [{"code": c} for c in READ_SOURCES],
    "read_types": [{"code": c} for c in READ_TYPES],
    "read_exception_codes": [{"code": c} for c in READ_EXCEPTION_CODES],
    "alert_types": [dict(code=code, **spec) for code, spec in ALERT_TYPES.items()],
    "alert_resolution_codes": [{"code": c} for c in ALERT_RESOLUTION_CODES],
    "completion_codes": [{"code": c} for c in COMPLETION_CODES],
    "cancellation_reasons": [{"code": c} for c in CANCELLATION_REASONS],
    "meter_types": [{"code": c} for c in METER_TYPES],
    "meter_models": METER_MODELS,
    "endpoint_types": [{"code": c} for c in ENDPOINT_TYPES],
    "crew_types": [{"code": c} for c in CREW_TYPES],
    "capability_tags": [{"code": c} for c in CAPABILITY_TAGS],
    "appointment_windows": [
        {"code": "AM", "window_type": "am", "start": "08:00", "end": "12:00"},
        {"code": "PM", "window_type": "pm", "start": "12:00", "end": "16:00"},
        {"code": "SLOT_0800_1000", "window_type": "exact", "start": "08:00", "end": "10:00"},
        {"code": "SLOT_1000_1200", "window_type": "exact", "start": "10:00", "end": "12:00"},
        {"code": "SLOT_1200_1400", "window_type": "exact", "start": "12:00", "end": "14:00"},
        {"code": "SLOT_1400_1600", "window_type": "exact", "start": "14:00", "end": "16:00"},
        {"code": "ALL_DAY", "window_type": "all_day", "start": "08:00", "end": "16:00"},
        {"code": "NO_APPOINTMENT", "window_type": "no_appointment", "start": None, "end": None},
    ],
    "leak_location_codes": [{"code": c} for c in LEAK_LOCATION_CODES],
    "service_order_sources": [{"code": c} for c in SERVICE_ORDER_SOURCES],
    "error_codes": [{"code": c} for c in ERROR_CODES],
    "holiday_calendar": HOLIDAYS_2026,
}

# --------------------------------------------------------------------------------------
# Closed vocabularies
# --------------------------------------------------------------------------------------

AccountStatus = Literal["active", "final", "collections", "closed"]
PremiseType = Literal["residential", "commercial", "industrial", "municipal", "multi_family", "fire_service"]
AddressStatus = Literal["active", "active_unoccupied", "under_construction", "vacant_lot", "demolished"]
Occupancy = Literal["occupied", "vacant", "seasonal"]
ServiceStatus = Literal["in_service", "off_for_nonpayment", "off_customer_request", "off_vacant",
                        "restricted_flow", "pending_connection"]
ServiceLineMaterial = Literal["copper", "galvanized_steel", "lead", "brass", "HDPE", "PVC", "PEX", "unknown"]
CurbStopStatus = Literal["operable", "stiff", "inoperable", "buried_unknown"]
AccessRestriction = Literal["locked_gate", "dog_on_premises", "indoors_access_required",
                            "pit_cover_bolted", "key_required"]
MeterTypeCode = Literal["positive_displacement", "multijet", "turbine", "compound", "propeller",
                        "ultrasonic", "fire_service"]
RegisterUnits = Literal["gallons", "cubic_feet", "cubic_meters"]
MeterStatus = Literal["in_stock_new", "in_service", "removed_to_shop", "in_test_bench", "damaged",
                      "condemned_scrapped", "lost_or_stolen"]
MeterCondition = Literal["new", "serviceable", "marginal", "unserviceable"]
EndpointTypeCode = Literal["amr_radio", "ami_mesh", "ami_cellular", "ami_remote_disconnect", "manual_only"]
EndpointStatus = Literal["active", "offline", "low_battery", "failed", "removed", "replaced"]
RouteStatus = Literal["active", "suspended", "retired"]
CycleStatus = Literal["scheduled", "in_progress", "reads_complete", "validated", "exported"]
ReadSourceCode = Literal["ami_network", "amr_drive_by", "handheld_route", "manual_field_entry",
                         "customer_supplied", "estimated"]
ReadTypeCode = Literal["actual", "estimated", "reread", "final", "initial", "no_read", "zero_use",
                       "meter_change"]
ReadExceptionCode = Literal["high_consumption", "low_consumption", "zero_consumption", "prior_read_higher",
                            "possible_rollover", "continuous_flow", "reverse_flow", "meter_stopped",
                            "out_of_range_increment", "missing_read", "unreadable_register",
                            "read_outside_window"]
ReadStatus = Literal["pending", "exception", "validated", "exported", "superseded", "rejected"]
AlertTypeCode = Literal["continuous_flow", "high_consumption", "reverse_flow", "zero_consumption",
                        "meter_stopped", "endpoint_offline", "low_battery", "tamper_detected"]
AlertSourceCode = Literal["ami_network", "billing_analysis", "customer_report", "field_discovery"]
SeverityCode = Literal["info", "warning", "critical"]
AlertStatus = Literal["open", "under_review", "order_created", "resolved", "dismissed"]
OrderTypeCode = Literal["reread", "high_consumption_check", "leak_investigation", "leak_repair",
                        "leak_recheck", "meter_accuracy_test", "meter_swap", "meter_installation",
                        "meter_removal", "endpoint_swap", "turn_off", "turn_on", "restricted_flow",
                        "final_read", "curb_stop_inspection", "valve_exercise", "meter_damage_repair",
                        "service_line_inspection"]
PriorityCode = Literal["emergency", "urgent", "routine", "program"]
OrderSourceCode = Literal["customer_contact_center", "billing_system", "collections", "ami_alert",
                          "field_discovery", "compliance_program", "preventive_program", "municipal_311"]
OrderStatus = Literal["open", "assigned", "dispatched", "on_site", "completed", "unable_to_complete",
                      "cancelled"]
CompletionCode = Literal["work_completed", "reread_obtained", "read_obtained", "meter_replaced",
                         "meter_tested_passed", "meter_tested_failed", "endpoint_replaced",
                         "service_disconnected", "service_restored", "flow_restricted",
                         "leak_repaired_utility_side", "leak_found_customer_side", "leak_not_found",
                         "damage_repaired", "valve_operated", "material_verified", "parts_needed",
                         "no_access", "customer_refused", "unsafe_condition", "address_not_found",
                         "meter_not_found", "abandoned_service", "authorization_missing"]
CancellationReasonCode = Literal["customer_resolved", "duplicate_order", "order_entered_in_error",
                                 "account_paid_prior_to_dispatch", "service_address_vacant",
                                 "emergency_priority_shift", "customer_cancelled",
                                 "absorbed_by_related_order", "no_longer_required_by_billing", "weather"]
WindowTypeCode = Literal["am", "pm", "exact", "all_day", "no_appointment"]
AppointmentStatus = Literal["scheduled", "confirmed", "rescheduled", "met", "missed", "cancelled"]
NotificationChannel = Literal["phone", "email", "sms", "door_hanger"]
CrewTypeCode = Literal["meter_services", "field_service_leak", "distribution_maintenance", "valve_crew",
                       "contractor_meter", "standby_emergency"]
CrewStatusCode = Literal["on_duty", "off_duty", "on_leave", "standby"]
VehicleTypeCode = Literal["pickup", "service_truck", "vac_truck", "valve_truck"]
CapabilityCode = Literal["meter_reading", "meter_swap", "meter_setting", "meter_test", "endpoint_service",
                         "remote_disconnect", "leak_detection", "acoustic_survey", "valve_exercise",
                         "excavation", "confined_space", "service_line_inspection", "plumbing_repair",
                         "traffic_control", "disinfection", "meter_shop_bench"]
InstallationAction = Literal["install", "swap_in", "swap_out", "remove"]
InstallationReason = Literal["new_service", "meter_swap", "accuracy_failure", "stopped_meter",
                             "vacancy_removal", "damage", "program_replacement", "final_read_removal"]
TestTypeCode = Literal["bench", "field_test_kit", "removed_meter", "in_service_verification"]
TestReasonCode = Literal["periodic_program", "customer_complaint_high_bill", "customer_request",
                         "stopped_meter_report", "leak_survey_finding", "damage_investigation",
                         "post_repair_verification", "new_meter_acceptance"]
TestResultCode = Literal["passed", "failed_low_flow", "failed_normal_flow", "failed_high_flow",
                         "unable_to_test"]
TestDisposition = Literal["returned_to_service", "adjusted_and_reinstalled", "replaced",
                          "condemned_scrapped", "pending_replacement"]
LeakSideCode = Literal["utility", "customer", "unknown"]
EventEntityType = Literal["service_order", "appointment", "meter_read", "read_cycle", "consumption_alert",
                          "meter", "endpoint"]
EventTypeCode = Literal["order_created", "assigned", "rescheduled", "dispatched", "en_route", "on_site",
                        "no_access_attempt", "order_completed", "order_cancelled", "read_recorded",
                        "read_amended", "read_exception_resolved", "cycle_scheduled", "cycle_exported",
                        "meter_installed", "meter_removed", "endpoint_replaced", "alert_resolved",
                        "test_recorded"]


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------

class Holiday(BaseModel):
    """A utility holiday; blackout days for disconnects derive from it."""
    date: str = Field(default="", description="Holiday date (YYYY-MM-DD)")
    name: str = Field(default="", description="Holiday name")
    observed: bool = Field(default=True, description="Whether the utility observes the holiday")


class PolicyWindows(BaseModel):
    """Every SLA and window constant that a derived deadline reads."""
    read_window_days: int = Field(default=5, ge=1, description="Route read window length in days")
    read_export_deadline_days: int = Field(default=3, ge=0,
                                           description="Export-to-billing deadline after the window closes")
    order_response_hours: Dict[str, int] = Field(
        default={"emergency": 4, "urgent": 24, "routine": 72, "program": 168},
        description="Dispatch SLA hours by priority class")
    restoration_hours: int = Field(default=24, ge=1,
                                   description="Restore service within this many hours of the order")
    shutoff_notice_days: int = Field(default=10, ge=0,
                                     description="Minimum elapsed notice before a physical disconnect")
    shutoff_blackout_weekdays: List[str] = Field(default=["Friday"],
                                                 description="Weekdays on which disconnects are barred")
    no_access_attempts_max: int = Field(default=3, ge=1,
                                        description="Attempts allowed before an order may only be returned")
    returned_order_review_hours: int = Field(default=48, ge=1,
                                             description="Supervisor review clock for unable-to-complete orders")
    appointment_reminder_hours: int = Field(default=24, ge=0,
                                            description="Customer reminder lead time before a window")
    leak_investigation_hours: int = Field(default=24, ge=1, description="Leak investigation response window")
    active_leak_emergency_hours: int = Field(default=4, ge=1, description="Active-leak emergency response window")
    leak_recheck_days: int = Field(default=14, ge=1, description="Customer-side leak recheck follow-up window")
    leak_waste_threshold_gpd: float = Field(default=1000.0, ge=0,
                                            description="Customer-side leak flow above which a recheck is mandatory")
    high_consumption_multiplier: float = Field(default=2.5, ge=1,
                                               description="Trailing-average trigger for high-consumption screening")
    continuous_flow_hours: int = Field(default=24, ge=1,
                                       description="AMI consecutive-flow hours that raise a continuous-flow alert")
    meter_accuracy_tolerance_percent: float = Field(default=1.5, ge=0,
                                                    description="Default meter accuracy tolerance in percent")
    meter_test_interval_years: Dict[str, int] = Field(
        default={"0.625": 10, "0.75": 10, "1": 10, "1.5": 8, "2": 8, "3": 6, "4": 6, "6": 4, "8": 4},
        description="Periodic accuracy-test interval in years by meter size")
    endpoint_offline_days: int = Field(default=3, ge=1,
                                       description="Days without a transmission before an endpoint is offline")
    due_soon_days: int = Field(default=7, ge=0, description="Deadline due-soon band in days")
    register_rollover_prior_fraction: float = Field(
        default=0.9, gt=0, le=1,
        description="Prior register fraction above which a lower reading may be an explainable rollover")


class DeskProfile(BaseModel):
    """Singleton desk identity, clock and policy digest."""
    profile_id: str = Field(default="FSD-001", description="Desk identity")
    utility_name: str = Field(default="Cedar Ridge Water Works", description="Utility of record")
    pwsid: str = Field(default="NY3310742", pattern=r"^[A-Z]{2}\d{7}$",
                       description="Public water system id, cross-reference only")
    service_area_name: str = Field(default="Cedar Ridge / North Hollow Service Area",
                                   description="Territory served")
    account_count: int = Field(default=58412, ge=0, description="Total service accounts in the projection")
    metered_service_count: int = Field(default=57188, ge=0, description="Active metered services")
    base_currency: str = Field(default="USD", description="Money unit")
    reading_units: str = Field(default="gallons", description="Meter register unit")
    billing_units: str = Field(default="ccf", description="Converted unit used for export")
    gallons_per_ccf: float = Field(default=748.05, gt=0, description="Gallons per hundred cubic feet")
    time_zone: str = Field(default="America/New_York", description="Timestamp offset zone")
    billing_frequency_months: int = Field(default=2, ge=1, le=3, description="Bimonthly billing cycle")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows,
                                          description="All SLA/window constants")
    holiday_calendar: List[Holiday] = Field(default_factory=lambda: [Holiday(**h) for h in HOLIDAYS_2026],
                                            description="Utility holidays; blackout days derive from it")


class ServiceAddress(BaseModel):
    """The premise a crew drives to, with the shared billing projection and access facts."""
    service_address_id: str = Field(default="", pattern=r"^SA-\d{9}$", description="Premise id")
    account_id: str = Field(default="", pattern=r"^AC-\d{7}$", description="Billing account projection")
    customer_name: str = Field(default="", description="Account holder of record")
    account_status: AccountStatus = Field(default="active", description="Billing account status projection")
    premise_type: PremiseType = Field(default="residential", description="Occupancy class")
    street_number: str = Field(default="", description="Address line")
    street_name: str = Field(default="", description="Address line")
    street_suffix: str = Field(default="", description="Address line")
    unit: Optional[str] = Field(default=None, description="Unit, when applicable")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State")
    postal_code: str = Field(default="", description="Postal code")
    subdivision: str = Field(default="", description="Plat reference")
    lot_number: str = Field(default="", description="Plat reference")
    parcel_id: str = Field(default="", description="Plat reference")
    latitude: float = Field(default=0.0, ge=-90, le=90, description="Geocode latitude")
    longitude: float = Field(default=0.0, ge=-180, le=180, description="Geocode longitude")
    route_code: str = Field(default="", description="Read route (MeterRoute.route_code)")
    route_sequence: int = Field(default=0, ge=0, description="Walking order within the route")
    address_status: AddressStatus = Field(default="active", description="Premise lifecycle state")
    occupancy: Occupancy = Field(default="occupied", description="Occupancy, drives zero-use tolerance")
    service_status: ServiceStatus = Field(default="in_service", description="Water service state at the premise")
    service_line_size_inches: float = Field(default=0.75, ge=0.625, le=8,
                                            description="Service line size (AWWA M22)")
    service_line_material: ServiceLineMaterial = Field(default="unknown", description="Service line material")
    curb_stop_status: CurbStopStatus = Field(default="operable", description="Curb stop state (AWWA C800)")
    meter_id: Optional[str] = Field(default=None, description="Current in-service meter, when metered")
    access_notes: str = Field(default="", description="Gate code, meter location, dog")
    access_restrictions: List[AccessRestriction] = Field(default_factory=list,
                                                         description="Conditions that explain a no-access")
    last_read_date: str = Field(default="", description="Date of the last accepted read")
    last_read_value: float = Field(default=0.0, ge=0, description="Register value of the last accepted read")
    open_order_count: int = Field(default=0, ge=0, description="Open order workload view")
    created_at: str = Field(default="", description="Creation timestamp")
    updated_at: str = Field(default="", description="Last update timestamp")


class Meter(BaseModel):
    """The metering asset that is read, tested, swapped and retired."""
    meter_id: str = Field(default="", pattern=r"^MTR-\d{7}$", description="Asset id shared with billing")
    serial_number: str = Field(default="", description="Manufacturer serial, unique")
    manufacturer: str = Field(default="", description="Manufacturer (meter_models)")
    model: str = Field(default="", description="Model (meter_models)")
    meter_type: MeterTypeCode = Field(default="positive_displacement", description="Meter type")
    meter_size_inches: float = Field(default=0.625, gt=0, description="Meter size in inches")
    register_units: RegisterUnits = Field(default="gallons", description="Register unit")
    register_digits: int = Field(default=6, ge=5, le=9, description="Rollover capacity 10^digits")
    multiplier: float = Field(default=1.0, gt=0, description="Register-to-unit multiplier")
    service_address_id: Optional[str] = Field(default=None, description="Install location, null in stock")
    route_code: str = Field(default="", description="Inherited read route")
    route_sequence: int = Field(default=0, ge=0, description="Inherited route position")
    install_date: str = Field(default="", description="Current installation date")
    install_reading: float = Field(default=0.0, ge=0, description="Reading at installation (first baseline)")
    last_reading_date: str = Field(default="", description="Date of the last accepted read")
    last_reading_value: float = Field(default=0.0, ge=0, description="Value of the last accepted read")
    last_read_type: str = Field(default="", description="Nature of the last accepted read")
    status: MeterStatus = Field(default="in_stock_new", description="Asset state")
    condition: MeterCondition = Field(default="new", description="Shop grading")
    seal_number: str = Field(default="", description="Tamper seal identifier")
    seal_installed_date: str = Field(default="", description="Seal installation date")
    endpoint_id: Optional[str] = Field(default=None, description="Bound endpoint device")
    endpoint_type: EndpointTypeCode = Field(default="manual_only", description="Read acquisition channel")
    remote_shutoff_capable: bool = Field(default=False, description="Remote valve present")
    last_test_date: str = Field(default="", description="Date of the last accuracy test")
    next_test_due_date: str = Field(default="", description="Statutory test obligation date")
    test_interval_years: int = Field(default=10, ge=1, le=20, description="Program interval by size")
    purchase_date: str = Field(default="", description="Capital purchase date")
    purchase_cost_usd: float = Field(default=0.0, ge=0, description="Capital cost")
    notes: str = Field(default="", description="Free text")
    created_at: str = Field(default="", description="Creation timestamp")
    updated_at: str = Field(default="", description="Last update timestamp")


class EndpointDevice(BaseModel):
    """The AMI/AMR radio that is the read and alert source."""
    endpoint_id: str = Field(default="", pattern=r"^EP-\d{8}$", description="Device id")
    meter_id: str = Field(default="", description="Bound meter")
    manufacturer: str = Field(default="", description="Device manufacturer")
    model: str = Field(default="", description="Device model")
    serial_number: str = Field(default="", description="Device serial")
    endpoint_type: EndpointTypeCode = Field(default="amr_radio", description="Technology")
    install_date: str = Field(default="", description="Install date")
    firmware_version: str = Field(default="", description="Firmware version")
    transmit_interval_minutes: int = Field(default=1440, ge=1, description="Transmission interval")
    last_transmission_at: str = Field(default="", description="Last contact timestamp")
    signal_strength_dbm: int = Field(default=-80, ge=-120, le=-50, description="Signal strength in dBm")
    battery_level_percent: int = Field(default=100, ge=0, le=100, description="Battery state of charge")
    status: EndpointStatus = Field(default="active", description="Device state")
    last_alarm_code: str = Field(default="", description="Most recent alarm code")


class MeterRoute(BaseModel):
    """The route/book/cycle definition that scheduled read cycles hang from."""
    route_id: str = Field(default="", pattern=r"^RTE-\d{2}$", description="Route record id")
    route_code: str = Field(default="", pattern=r"^R\d{2}$", description="Route code (e.g. R14)")
    book_number: str = Field(default="", description="Book number")
    cycle_code: str = Field(default="", description="Billing cycle code")
    frequency_months: int = Field(default=2, ge=1, le=3, description="Months between reads")
    reads_per_year: int = Field(default=6, ge=1, description="Derived: 12 / frequency_months")
    sequence_from: int = Field(default=1, ge=1, description="Meter position range start")
    sequence_to: int = Field(default=1, ge=1, description="Meter position range end")
    meter_count: int = Field(default=0, ge=0, description="Route size")
    active_meter_count: int = Field(default=0, ge=0, description="In-service meters on the route")
    read_window_start_day: int = Field(default=1, ge=1, le=28, description="Day of month reads open")
    read_window_end_day: int = Field(default=5, ge=1, le=28, description="Day of month reads close")
    assigned_crew_id: str = Field(default="", description="Default crew")
    last_read_date: str = Field(default="", description="Cycle cursor")
    next_scheduled_read_date: str = Field(default="", description="Next read date; advances at export")
    status: RouteStatus = Field(default="active", description="Route lifecycle state")
    service_area_section: str = Field(default="", description="Service area section")


class ReadCycle(BaseModel):
    """One route x one period read run with the export gate that hands the batch to billing."""
    cycle_id: str = Field(default="", description="Cycle id (RC-YYYY-MM-R14)")
    route_id: str = Field(default="", description="Route record id")
    route_code: str = Field(default="", description="Route code")
    cycle_code: str = Field(default="", description="Billing cycle code")
    period_label: str = Field(default="", description="Period label, e.g. 2026-05/06")
    period_start: str = Field(default="", description="Service period start")
    period_end: str = Field(default="", description="Service period end")
    scheduled_read_date: str = Field(default="", description="Planned read day")
    read_window_start: str = Field(default="", description="Window open")
    read_window_end: str = Field(default="", description="Window close")
    export_due_date: str = Field(default="", description="Export-to-billing due date")
    status: CycleStatus = Field(default="scheduled", description="Cycle lifecycle state")
    reads_expected: int = Field(default=0, ge=0, description="In-service meters on the route at scheduling")
    reads_received: int = Field(default=0, ge=0, description="Reads recorded (distinct meters)")
    reads_estimated: int = Field(default=0, ge=0, description="Reads converted to estimates")
    exception_count: int = Field(default=0, ge=0, description="Reads carrying exception codes")
    unresolved_exception_count: int = Field(default=0, ge=0, description="Export blocker")
    exported_at: str = Field(default="", description="Timestamp set at export")
    billing_batch_reference: str = Field(default="", description="Batch reference handed to billing")
    closed_at: str = Field(default="", description="Timestamp the cycle closed")


class MeterRead(BaseModel):
    """The reading record the desk produces, screens and exports."""
    read_id: str = Field(default="", description="Read id (RD-YYYY-MM-NNNNNNN)")
    cycle_id: str = Field(default="", description="Read cycle the read belongs to")
    route_code: str = Field(default="", description="Route the read was taken on")
    service_address_id: str = Field(default="", description="Premise read")
    account_id: str = Field(default="", description="Billing account projection")
    meter_id: str = Field(default="", description="Meter read")
    read_date: str = Field(default="", description="Date the value was taken")
    read_source: ReadSourceCode = Field(default="ami_network", description="Acquisition channel")
    read_type: ReadTypeCode = Field(default="actual", description="Nature of the read")
    register_reading: float = Field(default=0.0, ge=0, description="Odometer value")
    prior_register_reading: float = Field(default=0.0, ge=0, description="Baseline register value used")
    prior_read_date: str = Field(default="", description="Baseline date")
    multiplier: float = Field(default=1.0, gt=0, description="Copied from the meter")
    consumption_units: float = Field(default=0.0, description="Gallons consumed")
    consumption_billing_units: float = Field(default=0.0, description="Consumption in ccf")
    reading_days: int = Field(default=0, ge=0, description="Days between the baseline and this read")
    average_daily_use_gallons: float = Field(default=0.0, ge=0, description="Consumption rate in gallons/day")
    expected_consumption: float = Field(default=0.0, ge=0, description="Trailing-average expectation in gallons")
    variance_percent: Optional[float] = Field(default=None, description="Deviation from the trailing average")
    exception_codes: List[ReadExceptionCode] = Field(default_factory=list, description="Screening flags")
    status: ReadStatus = Field(default="pending", description="Read lifecycle state")
    superseded_by_read_id: str = Field(default="", description="Amendment chain successor")
    service_order_id: str = Field(default="", description="Order that produced a special read")
    reader_crew_id: str = Field(default="", description="Attribution")
    entered_by: str = Field(default="", description="Attribution")
    resolution: str = Field(default="", description="How an exception was resolved")
    resolved_by: str = Field(default="", description="Who resolved the exception")
    resolution_notes: str = Field(default="", description="Why the exception was resolved that way")
    notes: str = Field(default="", description="Free text")
    created_at: str = Field(default="", description="Creation timestamp")
    updated_at: str = Field(default="", description="Last update timestamp")


class ConsumptionAlert(BaseModel):
    """Inbound AMI/analysis signal that becomes field work."""
    alert_id: str = Field(default="", description="Alert id (AL-YYYY-MM-NNNNNN)")
    meter_id: str = Field(default="", description="Subject meter")
    service_address_id: str = Field(default="", description="Subject premise")
    account_id: str = Field(default="", description="Billing account projection")
    alert_type: AlertTypeCode = Field(default="high_consumption", description="Signal type")
    detected_at: str = Field(default="", description="When the signal was raised")
    source: AlertSourceCode = Field(default="ami_network", description="Signal origin")
    severity: SeverityCode = Field(default="warning", description="Priority mapping")
    observed_value: float = Field(default=0.0, description="Observed evidence value")
    threshold: float = Field(default=0.0, description="Trigger threshold")
    window_hours: float = Field(default=24.0, ge=0, description="Evidence window")
    status: AlertStatus = Field(default="open", description="Alert lifecycle state")
    resolution_code: str = Field(default="", description="From alert_resolution_codes")
    service_order_id: str = Field(default="", description="Linked order when converted")
    resolved_at: str = Field(default="", description="Resolution timestamp")
    notes: str = Field(default="", description="Free text")


class PartUsed(BaseModel):
    """A material line consumed on a field call."""
    part_code: str = Field(default="", description="Stock code of the part")
    description: str = Field(default="", description="Part description")
    quantity: float = Field(default=0.0, ge=0, description="Quantity consumed")
    unit_cost_usd: float = Field(default=0.0, ge=0, description="Unit cost in USD")


class ServiceOrder(BaseModel):
    """The dispatch unit and core lifecycle object."""
    service_order_id: str = Field(default="", description="Order id (SO-NNNNNN)")
    order_number: str = Field(default="", description="Numeric order number")
    order_type: OrderTypeCode = Field(default="reread", description="What the crew does")
    priority: PriorityCode = Field(default="urgent", description="SLA class")
    service_order_source: OrderSourceCode = Field(default="customer_contact_center", description="Origin")
    status: OrderStatus = Field(default="open", description="Order lifecycle state")
    service_address_id: str = Field(default="", description="Subject premise")
    account_id: str = Field(default="", description="Billing account projection")
    meter_id: str = Field(default="", description="Subject meter")
    description: str = Field(default="", description="Free text")
    customer_reported_issue: str = Field(default="", description="Free text")
    customer_contact_name: str = Field(default="", description="Contact who reported the work")
    customer_contact_phone: str = Field(default="", description="Contact phone")
    requested_date: str = Field(default="", description="Earliest acceptable date")
    due_at: str = Field(default="", description="Derived created_at + SLA")
    scheduled_date: str = Field(default="", description="Dispatch date")
    appointment_window_start: str = Field(default="", description="Committed window start")
    appointment_window_end: str = Field(default="", description="Committed window end")
    appointment_type: WindowTypeCode = Field(default="no_appointment", description="Window class")
    assigned_crew_id: str = Field(default="", description="Dispatch crew")
    assigned_technician_id: str = Field(default="", description="Dispatch technician")
    required_capabilities: List[CapabilityCode] = Field(default_factory=list,
                                                        description="Derived from the order type")
    attempts_count: int = Field(default=0, ge=0, description="No-access attempts used")
    first_dispatch_at: str = Field(default="", description="First dispatch milestone")
    arrived_at: str = Field(default="", description="On-site milestone")
    completed_at: str = Field(default="", description="Completion milestone")
    cancelled_at: str = Field(default="", description="Cancellation milestone")
    completion_code: str = Field(default="", description="Outcome code from completion_codes")
    work_performed: str = Field(default="", description="Narrative of record")
    findings: str = Field(default="", description="Narrative of record")
    labor_hours: float = Field(default=0.0, ge=0, description="Labor consumed")
    parts_used: List[PartUsed] = Field(default_factory=list, description="Material used on the call")
    meter_read_id: str = Field(default="", description="Special read produced by the order")
    removed_meter_id: str = Field(default="", description="Swap/removal side")
    removed_meter_final_reading: Optional[float] = Field(default=None, description="Final reading removed")
    installed_meter_id: str = Field(default="", description="Swap/installation side")
    installed_meter_initial_reading: Optional[float] = Field(default=None, description="Initial reading installed")
    new_seal_number: str = Field(default="", description="Seal as installed")
    new_endpoint_id: str = Field(default="", description="Endpoint as installed")
    leak_location_code: str = Field(default="", description="Leak finding location")
    leak_side: str = Field(default="", description="utility, customer or unknown")
    leak_flow_gallons_per_day: Optional[float] = Field(default=None, ge=0, description="Measured leak flow")
    escalate_to_distribution_supervisor: bool = Field(default=False,
                                                      description="Set by an unrepaired customer-side recheck")
    authorization_reference: str = Field(default="", description="Required for turn_off/restricted_flow/turn_on")
    notice_served_date: str = Field(default="", description="Start of the disconnect notice clock")
    premise_contact_name: str = Field(default="", description="Who met the crew (disconnect evidence)")
    follow_up_required: bool = Field(default=False, description="Follow-up chain flag")
    follow_up_order_type: str = Field(default="", description="Follow-up order type")
    follow_up_order_id: str = Field(default="", description="Follow-up order id")
    follow_up_due_date: str = Field(default="", description="Follow-up deadline")
    related_order_id: str = Field(default="", description="Related order link")
    photo_refs: List[str] = Field(default_factory=list, description="Field evidence references")
    created_by: str = Field(default="", description="Attribution")
    created_at: str = Field(default="", description="Creation timestamp")
    updated_at: str = Field(default="", description="Last update timestamp")
    unable_to_complete_reason: str = Field(default="", description="Reason when returned unable to complete")


class Appointment(BaseModel):
    """The customer-facing time commitment with its own reminder and reschedule chain."""
    appointment_id: str = Field(default="", description="Appointment id (AP-YYYY-MM-NNNNN)")
    service_order_id: str = Field(default="", description="Order the commitment belongs to")
    appointment_date: str = Field(default="", description="Business day of the commitment")
    window_start: str = Field(default="", description="Window start timestamp")
    window_end: str = Field(default="", description="Window end timestamp")
    window_type: WindowTypeCode = Field(default="am", description="Window class")
    status: AppointmentStatus = Field(default="scheduled", description="Appointment lifecycle state")
    customer_notified: bool = Field(default=False, description="Reminder state")
    notification_channel: str = Field(default="", description="phone, email, sms or door_hanger")
    notified_at: str = Field(default="", description="Reminder timestamp")
    reminder_due_at: str = Field(default="", description="window_start - appointment_reminder_hours")
    rescheduled_from_appointment_id: str = Field(default="", description="Reschedule chain")
    reschedule_count: int = Field(default=0, ge=0, description="Prior reschedules on this chain")
    missed_reason: str = Field(default="", description="Required when the appointment is missed")


class Certification(BaseModel):
    """A crew certification with its expiry."""
    name: str = Field(default="", description="Certification name")
    expires_date: str = Field(default="", description="Expiry date")


class Crew(BaseModel):
    """The dispatchable resource whose availability, capability and capacity gate assignment."""
    crew_id: str = Field(default="", pattern=r"^CRW-\d{2}$", description="Crew id")
    crew_code: str = Field(default="", description="Short code")
    crew_name: str = Field(default="", description="Display name")
    crew_type: CrewTypeCode = Field(default="meter_services", description="Crew class")
    supervisor_name: str = Field(default="", description="Supervisor")
    home_yard: str = Field(default="", description="Depot")
    work_days: List[str] = Field(default_factory=list, description="Weekdays worked, e.g. Mon..Fri")
    shift_start: str = Field(default="07:00", description="Shift start (HH:MM)")
    shift_end: str = Field(default="15:30", description="Shift end (HH:MM)")
    capability_tags: List[CapabilityCode] = Field(default_factory=list, description="Held capability tags")
    certifications: List[Certification] = Field(default_factory=list, description="Held certifications")
    status: CrewStatusCode = Field(default="on_duty", description="Availability state")
    vehicle_id: str = Field(default="", description="Assigned vehicle")
    vehicle_type: VehicleTypeCode = Field(default="service_truck", description="Vehicle class")
    assigned_route_codes: List[str] = Field(default_factory=list, description="Read routes owned")
    max_daily_orders: int = Field(default=6, ge=1, description="Daily capacity")
    open_order_count: int = Field(default=0, ge=0, description="Current open load")
    scheduled_today_count: int = Field(default=0, ge=0, description="Orders scheduled today")


class MeterInstallationRecord(BaseModel):
    """Meter-at-address history; the audit trail for every install, removal and swap."""
    installation_id: str = Field(default="", description="Record id (MI-NNNNNNN)")
    service_address_id: str = Field(default="", description="Subject premise")
    meter_id: str = Field(default="", description="Subject meter")
    action: InstallationAction = Field(default="install", description="Direction of the move")
    effective_date: str = Field(default="", description="Effective date")
    initial_reading: float = Field(default=0.0, ge=0, description="Boundary reading at install")
    final_reading: float = Field(default=0.0, ge=0, description="Boundary reading at removal")
    seal_number: str = Field(default="", description="Seal as installed")
    endpoint_id: str = Field(default="", description="Endpoint as installed")
    performed_by_order_id: str = Field(default="", description="Attribution")
    performed_by_crew_id: str = Field(default="", description="Attribution")
    reason_code: InstallationReason = Field(default="new_service", description="Why the meter moved")
    notes: str = Field(default="", description="Free text")
    created_at: str = Field(default="", description="Creation timestamp")


class MeterTest(BaseModel):
    """Accuracy test under the periodic program or a customer request."""
    test_id: str = Field(default="", description="Test id (MT-YYYY-NNNNNN)")
    meter_id: str = Field(default="", description="Meter under test")
    service_address_id: str = Field(default="", description="Premise tested at")
    test_date: str = Field(default="", description="Date of the test")
    test_type: TestTypeCode = Field(default="bench", description="Test method")
    test_reason: TestReasonCode = Field(default="periodic_program", description="Test trigger")
    test_bench_id: str = Field(default="", description="Where the test was run")
    tested_by_crew_id: str = Field(default="", description="Crew that ran the test")
    tested_by: str = Field(default="", description="Technician that ran the test")
    flow_rates_tested_gpm: List[float] = Field(default_factory=list, description="Flow points tested")
    low_flow_accuracy_percent: Optional[float] = Field(default=None, description="Signed low-flow error")
    normal_flow_accuracy_percent: Optional[float] = Field(default=None, description="Signed normal-flow error")
    high_flow_accuracy_percent: Optional[float] = Field(default=None, description="Signed high-flow error")
    tolerance_percent: float = Field(default=1.5, ge=0, description="Tolerance applied to the result")
    result: TestResultCode = Field(default="passed", description="Determination")
    disposition: TestDisposition = Field(default="returned_to_service", description="Action taken")
    customer_requested: bool = Field(default=False, description="Customer-requested test flag")
    test_fee_usd: float = Field(default=0.0, ge=0, description="Fee charged for the test")
    fee_credited_to_customer: bool = Field(default=False,
                                           description="True when an inaccurate meter refunds the fee")
    replacement_order_id: str = Field(default="", description="Order minted on failure")
    certificate_number: str = Field(default="", description="Certificate of the test")
    notes: str = Field(default="", description="Free text")


class FieldServiceEvent(BaseModel):
    """Append-only proof of every state advance."""
    event_id: str = Field(default="", description="Event id (FS-NNNNNNNNNN)")
    entity_type: EventEntityType = Field(default="service_order", description="Subject entity class")
    entity_id: str = Field(default="", description="Subject id")
    service_order_id: str = Field(default="", description="Order context")
    meter_id: str = Field(default="", description="Meter context")
    event_type: EventTypeCode = Field(default="order_created", description="What happened")
    occurred_at: str = Field(default="", description="When it happened")
    actor_id: str = Field(default="", description="Crew or operator")
    notes: str = Field(default="", description="Free text")
    recorded_at: str = Field(default="", description="When it was recorded")


class MeterFieldServiceState(BaseModel):
    """Complete field-services state: identity, clock, policy and every record collection."""
    current_time: str = Field(default="2026-05-14T08:00:00-04:00",
                              description="Desk clock as an ISO-8601 timestamp; the runtime advances it")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Desk identity and policy digest")
    crews: Dict[str, Crew] = Field(default_factory=dict, description="Dispatchable crews by id")
    routes: Dict[str, MeterRoute] = Field(default_factory=dict, description="Read routes by route id")
    service_addresses: Dict[str, ServiceAddress] = Field(default_factory=dict, description="Premises by id")
    meters: Dict[str, Meter] = Field(default_factory=dict, description="Meter assets by id")
    endpoints: Dict[str, EndpointDevice] = Field(default_factory=dict, description="AMI/AMR devices by id")
    read_cycles: Dict[str, ReadCycle] = Field(default_factory=dict, description="Read cycles by id")
    meter_reads: Dict[str, MeterRead] = Field(default_factory=dict, description="Meter reads by id")
    installation_records: Dict[str, MeterInstallationRecord] = Field(default_factory=dict,
                                                                      description="Meter-at-address history")
    alerts: Dict[str, ConsumptionAlert] = Field(default_factory=dict, description="Consumption alerts by id")
    service_orders: Dict[str, ServiceOrder] = Field(default_factory=dict, description="Service orders by id")
    appointments: Dict[str, Appointment] = Field(default_factory=dict, description="Appointments by id")
    meter_tests: Dict[str, MeterTest] = Field(default_factory=dict, description="Accuracy tests by id")
    events: List[FieldServiceEvent] = Field(default_factory=list, description="Append-only event ledger")
    counters: Dict[str, int] = Field(default_factory=dict, description="ID allocators, last issued value")


DATABASE_SCHEMA = [
    Holiday,
    PolicyWindows,
    DeskProfile,
    ServiceAddress,
    Meter,
    EndpointDevice,
    MeterRoute,
    ReadCycle,
    MeterRead,
    ConsumptionAlert,
    PartUsed,
    ServiceOrder,
    Appointment,
    Certification,
    Crew,
    MeterInstallationRecord,
    MeterTest,
    FieldServiceEvent,
    MeterFieldServiceState,
]

# --------------------------------------------------------------------------------------
# Authoring policy and validation
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/profile",
        "/crews",
        "/routes",
        "/service_addresses",
        "/meters",
        "/endpoints",
        "/read_cycles",
        "/meter_reads",
        "/installation_records",
        "/alerts",
        "/service_orders",
        "/appointments",
        "/meter_tests",
        "/events",
        "/counters",
    ],
    "advance": ["/alerts", "/events", "/current_time"],
    "protected": [
        "/profile/profile_id",
        "/profile/pwsid",
        "/profile/utility_name",
        "/service_addresses/*/service_address_id",
        "/service_addresses/*/account_id",
        "/meters/*/meter_id",
        "/crews/*/crew_id",
        "/routes/*/route_id",
        "/routes/*/route_code",
    ],
    "collections": {
        "/meters": {"key": "meter_id", "counter": "/counters/meter_seq", "counter_prefix": "MTR-"},
        "/endpoints": {"key": "endpoint_id", "counter": "/counters/endpoint_seq", "counter_prefix": "EP-"},
        "/service_orders": {"key": "service_order_id", "counter": "/counters/order_seq",
                            "counter_prefix": "SO-"},
        "/installation_records": {"key": "installation_id", "counter": "/counters/installation_seq",
                                  "counter_prefix": "MI-"},
        "/service_addresses": {"key": "service_address_id"},
        "/routes": {"key": "route_id"},
        "/crews": {"key": "crew_id"},
        "/read_cycles": {"key": "cycle_id"},
        "/meter_reads": {"key": "read_id"},
        "/alerts": {"key": "alert_id"},
        "/appointments": {"key": "appointment_id"},
        "/meter_tests": {"key": "test_id"},
    },
}

_RECORD_COLLECTIONS = [
    ("meters", "meter_id"), ("service_addresses", "service_address_id"),
    ("service_orders", "service_order_id"), ("read_cycles", "cycle_id"),
    ("meter_reads", "read_id"), ("crews", "crew_id"), ("routes", "route_id"),
    ("alerts", "alert_id"), ("appointments", "appointment_id"),
    ("installation_records", "installation_id"), ("meter_tests", "test_id"),
    ("endpoints", "endpoint_id"),
]

_ADVANCE_FROZEN = [
    "meters", "service_addresses", "service_orders", "read_cycles", "meter_reads",
    "appointments", "installation_records", "meter_tests", "crews", "routes", "endpoints",
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a Seed/Advance authoring transition without mutating either input.

    Raises ValueError when a record identity would be rewritten, when a record would be
    deleted, when an advance rewrites committed operational history, or when the resulting
    state breaks a domain invariant (referential integrity, one in-service meter per
    address, or frozen reads on an exported cycle).
    """
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode must be 'seed' or 'advance'")
    b = before or {}
    a = after or {}

    for coll, key in _RECORD_COLLECTIONS:
        bcol = b.get(coll) or {}
        acol = a.get(coll) or {}
        for rid in bcol:
            if rid not in acol:
                raise ValueError(
                    f"/{coll}/{rid} would be deleted; records are never removed, "
                    f"only their status fields advance")
            row = acol[rid] or {}
            if str(row.get(key, "")) != str(rid):
                raise ValueError(
                    f"/{coll}/{rid}/{key} would be '{row.get(key)}' but the collection key is '{rid}'")

    if mode == "advance":
        for coll in _ADVANCE_FROZEN:
            bcol = b.get(coll) or {}
            acol = a.get(coll) or {}
            for rid, row in bcol.items():
                if rid in acol and acol[rid] != row:
                    raise ValueError(
                        f"/{coll}/{rid} is committed operational history; an advance may only write "
                        f"/alerts, /events and /current_time")

    meters = a.get("meters") or {}
    addresses = a.get("service_addresses") or {}
    orders = a.get("service_orders") or {}
    cycles = a.get("read_cycles") or {}
    reads = a.get("meter_reads") or {}

    for mid, m in meters.items():
        said = m.get("service_address_id")
        if said and said not in addresses:
            raise ValueError(
                f"/meters/{mid}/service_address_id='{said}' has no service address record; "
                f"a meter in service must point at an existing premise")
    for sid, sa in addresses.items():
        mid = sa.get("meter_id")
        if mid and mid not in meters:
            raise ValueError(
                f"/service_addresses/{sid}/meter_id='{mid}' has no meter record; "
                f"leave it null for an unmetered premise")
    in_service_by_address: Dict[str, str] = {}
    for mid, m in meters.items():
        if m.get("status") == "in_service" and m.get("service_address_id"):
            sid = m["service_address_id"]
            if sid in in_service_by_address:
                raise ValueError(
                    f"two meters are in_service at {sid}: {in_service_by_address[sid]} and {mid}; "
                    f"a swap must move {in_service_by_address[sid]} to removed_to_shop first")
            in_service_by_address[sid] = mid
    for sid, sa in addresses.items():
        mid = sa.get("meter_id")
        if mid and in_service_by_address.get(sid) != mid:
            raise ValueError(
                f"/service_addresses/{sid}/meter_id='{mid}' is not the in_service meter at that "
                f"address (found {in_service_by_address.get(sid)}); re-point the address and the meter together")
    for oid, o in orders.items():
        sid = o.get("service_address_id")
        if sid and sid not in addresses:
            raise ValueError(f"/service_orders/{oid}/service_address_id='{sid}' has no service address record")
    for aid, ap in (a.get("appointments") or {}).items():
        soid = ap.get("service_order_id")
        if soid and soid not in orders:
            raise ValueError(f"/appointments/{aid}/service_order_id='{soid}' has no service order record")
    for rid, r in reads.items():
        mid = r.get("meter_id")
        if mid and mid not in meters:
            raise ValueError(f"/meter_reads/{rid}/meter_id='{mid}' has no meter record")
        cid = r.get("cycle_id")
        if cid and cid not in cycles:
            raise ValueError(f"/meter_reads/{rid}/cycle_id='{cid}' has no read cycle record")
    for eid, ep in (a.get("endpoints") or {}).items():
        mid = ep.get("meter_id")
        if mid and mid not in meters:
            raise ValueError(f"/endpoints/{eid}/meter_id='{mid}' has no meter record")
    for rid, route in (a.get("routes") or {}).items():
        cid = route.get("assigned_crew_id")
        if cid and cid not in (a.get("crews") or {}):
            raise ValueError(f"/routes/{rid}/assigned_crew_id='{cid}' has no crew record")
    for cid, cyc in cycles.items():
        if cyc.get("status") == "exported":
            for rid, r in reads.items():
                if r.get("cycle_id") == cid and r.get("status") != "exported":
                    raise ValueError(
                        f"/meter_reads/{rid} belongs to exported cycle {cid} but its status is "
                        f"'{r.get('status')}'; exported reads are frozen at 'exported'")


# --------------------------------------------------------------------------------------
# Seed world
# --------------------------------------------------------------------------------------

def _seed_state() -> dict:
    """Build the default fixture: reference crews/routes plus a few realistic premises."""
    crews = {
        "CRW-01": {"crew_id": "CRW-01", "crew_code": "METER-01", "crew_name": "Meter Services 01",
                   "crew_type": "meter_services", "supervisor_name": "R. Doyle",
                   "home_yard": "North Hollow Yard", "work_days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                   "shift_start": "07:00", "shift_end": "15:30",
                   "capability_tags": ["meter_reading", "meter_swap", "meter_setting", "meter_test",
                                       "endpoint_service", "meter_shop_bench", "confined_space"],
                   "certifications": [{"name": "confined_space", "expires_date": "2027-03-01"}],
                   "status": "on_duty", "vehicle_id": "V-101", "vehicle_type": "service_truck",
                   "assigned_route_codes": ["R14"], "max_daily_orders": 8, "open_order_count": 1,
                   "scheduled_today_count": 0},
        "CRW-03": {"crew_id": "CRW-03", "crew_code": "DIST-03", "crew_name": "Distribution 03",
                   "crew_type": "distribution_maintenance", "supervisor_name": "P. Iyer",
                   "home_yard": "North Hollow Yard", "work_days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                   "shift_start": "07:00", "shift_end": "15:30",
                   "capability_tags": ["meter_setting", "remote_disconnect", "excavation", "traffic_control",
                                       "valve_exercise", "service_line_inspection"],
                   "certifications": [{"name": "traffic_control", "expires_date": "2026-12-31"}],
                   "status": "on_duty", "vehicle_id": "V-303", "vehicle_type": "valve_truck",
                   "assigned_route_codes": [], "max_daily_orders": 6, "open_order_count": 0,
                   "scheduled_today_count": 0},
        "CRW-06": {"crew_id": "CRW-06", "crew_code": "LEAK-06", "crew_name": "Leak Crew 06",
                   "crew_type": "field_service_leak", "supervisor_name": "M. Trejo",
                   "home_yard": "North Hollow Yard", "work_days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                   "shift_start": "07:00", "shift_end": "15:30",
                   "capability_tags": ["leak_detection", "excavation", "traffic_control", "plumbing_repair"],
                   "certifications": [{"name": "excavation_competent_person", "expires_date": "2027-01-15"}],
                   "status": "on_duty", "vehicle_id": "V-606", "vehicle_type": "vac_truck",
                   "assigned_route_codes": [], "max_daily_orders": 6, "open_order_count": 0,
                   "scheduled_today_count": 0},
        "CRW-09": {"crew_id": "CRW-09", "crew_code": "STBY-09", "crew_name": "Standby Emergency 09",
                   "crew_type": "standby_emergency", "supervisor_name": "A. Whitfield",
                   "home_yard": "North Hollow Yard",
                   "work_days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
                   "shift_start": "07:00", "shift_end": "15:30",
                   "capability_tags": ["remote_disconnect", "meter_setting", "leak_detection", "excavation",
                                       "meter_reading", "meter_swap"],
                   "certifications": [{"name": "confined_space", "expires_date": "2027-06-30"}],
                   "status": "standby", "vehicle_id": "V-909", "vehicle_type": "service_truck",
                   "assigned_route_codes": [], "max_daily_orders": 4, "open_order_count": 0,
                   "scheduled_today_count": 0},
        "CRW-14": {"crew_id": "CRW-14", "crew_code": "READ-14", "crew_name": "Route Read 14",
                   "crew_type": "meter_services", "supervisor_name": "J. Naidoo",
                   "home_yard": "North Hollow Yard", "work_days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
                   "shift_start": "07:00", "shift_end": "15:30",
                   "capability_tags": ["meter_reading"], "certifications": [],
                   "status": "on_duty", "vehicle_id": "V-140", "vehicle_type": "pickup",
                   "assigned_route_codes": ["R14", "R15"], "max_daily_orders": 12,
                   "open_order_count": 1, "scheduled_today_count": 1},
    }

    routes = {
        "RTE-14": {"route_id": "RTE-14", "route_code": "R14", "book_number": "B07", "cycle_code": "C03",
                   "frequency_months": 2, "reads_per_year": 6, "sequence_from": 1, "sequence_to": 80,
                   "meter_count": 3, "active_meter_count": 3, "read_window_start_day": 11,
                   "read_window_end_day": 15, "assigned_crew_id": "CRW-14",
                   "last_read_date": "2026-03-12", "next_scheduled_read_date": "2026-05-11",
                   "status": "active", "service_area_section": "North Hollow West"},
        "RTE-15": {"route_id": "RTE-15", "route_code": "R15", "book_number": "B08", "cycle_code": "C03",
                   "frequency_months": 2, "reads_per_year": 6, "sequence_from": 1, "sequence_to": 80,
                   "meter_count": 2, "active_meter_count": 2, "read_window_start_day": 11,
                   "read_window_end_day": 15, "assigned_crew_id": "CRW-14",
                   "last_read_date": "2026-03-12", "next_scheduled_read_date": "2026-05-11",
                   "status": "active", "service_area_section": "North Hollow East"},
    }

    addresses = {
        "SA-000012345": {"service_address_id": "SA-000012345", "account_id": "AC-1023948",
                         "customer_name": "D. Alvarez", "account_status": "active",
                         "premise_type": "residential", "street_number": "418", "street_name": "Fernwood",
                         "street_suffix": "Ln", "city": "Cedar Ridge", "state": "NY", "postal_code": "12418",
                         "subdivision": "Fernwood Acres", "lot_number": "14", "parcel_id": "NH-114-014",
                         "latitude": 42.1104, "longitude": -73.9012, "route_code": "R14",
                         "route_sequence": 62, "address_status": "active", "occupancy": "occupied",
                         "service_status": "in_service", "service_line_size_inches": 0.75,
                         "service_line_material": "copper", "curb_stop_status": "operable",
                         "meter_id": "MTR-4471982",
                         "access_notes": "Meter in basement, side entry; dog in yard.",
                         "access_restrictions": ["dog_on_premises"], "last_read_date": "2026-03-12",
                         "last_read_value": 402118.0, "created_at": "2019-08-06T09:00:00-04:00",
                         "updated_at": "2026-03-12T10:00:00-04:00"},
        "SA-000012401": {"service_address_id": "SA-000012401", "account_id": "AC-1023961",
                         "customer_name": "M. Okafor", "account_status": "active",
                         "premise_type": "residential", "street_number": "55", "street_name": "Quarry",
                         "street_suffix": "Rd", "city": "Cedar Ridge", "state": "NY", "postal_code": "12418",
                         "subdivision": "Fernwood Acres", "lot_number": "22", "parcel_id": "NH-114-022",
                         "latitude": 42.1109, "longitude": -73.8988, "route_code": "R14",
                         "route_sequence": 63, "address_status": "active", "occupancy": "occupied",
                         "service_status": "in_service", "service_line_size_inches": 0.75,
                         "service_line_material": "copper", "curb_stop_status": "operable",
                         "meter_id": "MTR-4472015", "access_notes": "Meter pit at curb, lid free.",
                         "access_restrictions": [], "last_read_date": "2026-03-12",
                         "last_read_value": 98177.0, "created_at": "2020-04-02T09:00:00-04:00",
                         "updated_at": "2026-03-12T10:05:00-04:00"},
        "SA-000012777": {"service_address_id": "SA-000012777", "account_id": "AC-1044112",
                         "customer_name": "T. Brennan", "account_status": "collections",
                         "premise_type": "residential", "street_number": "12", "street_name": "Crocus",
                         "street_suffix": "Ct", "city": "Cedar Ridge", "state": "NY", "postal_code": "12418",
                         "subdivision": "North Hollow", "lot_number": "7", "parcel_id": "NH-121-007",
                         "latitude": 42.1151, "longitude": -73.9044, "route_code": "R14",
                         "route_sequence": 70, "address_status": "active", "occupancy": "occupied",
                         "service_status": "in_service", "service_line_size_inches": 0.75,
                         "service_line_material": "galvanized_steel", "curb_stop_status": "stiff",
                         "meter_id": "MTR-4473110",
                         "access_notes": "Meter indoors, knock first; gate code 4412.",
                         "access_restrictions": ["locked_gate"], "last_read_date": "2026-03-12",
                         "last_read_value": 30500.0, "created_at": "2021-09-15T09:00:00-04:00",
                         "updated_at": "2026-03-12T10:10:00-04:00"},
        "SA-000014402": {"service_address_id": "SA-000014402", "account_id": "AC-1077810",
                         "customer_name": "L. Ferraro", "account_status": "active",
                         "premise_type": "residential", "street_number": "908", "street_name": "Birch Hill",
                         "street_suffix": "Rd", "city": "Cedar Ridge", "state": "NY", "postal_code": "12418",
                         "subdivision": "Birch Hill", "lot_number": "3", "parcel_id": "NH-133-003",
                         "latitude": 42.1202, "longitude": -73.8871, "route_code": "R15",
                         "route_sequence": 20, "address_status": "active", "occupancy": "occupied",
                         "service_status": "in_service", "service_line_size_inches": 0.75,
                         "service_line_material": "copper", "curb_stop_status": "operable",
                         "meter_id": "MTR-4474102", "access_notes": "Meter vault at driveway edge.",
                         "access_restrictions": ["pit_cover_bolted"], "last_read_date": "2026-03-12",
                         "last_read_value": 118000.0, "created_at": "2018-05-20T09:00:00-04:00",
                         "updated_at": "2026-03-12T10:15:00-04:00"},
        "SA-000015120": {"service_address_id": "SA-000015120", "account_id": "AC-1078100",
                         "customer_name": "S. Chen", "account_status": "active",
                         "premise_type": "commercial", "street_number": "30", "street_name": "Depot",
                         "street_suffix": "St", "city": "Cedar Ridge", "state": "NY", "postal_code": "12418",
                         "subdivision": "Depot District", "lot_number": "1", "parcel_id": "NH-140-001",
                         "latitude": 42.1188, "longitude": -73.8910, "route_code": "R15",
                         "route_sequence": 21, "address_status": "active", "occupancy": "occupied",
                         "service_status": "in_service", "service_line_size_inches": 2.0,
                         "service_line_material": "HDPE", "curb_stop_status": "operable",
                         "meter_id": "MTR-4475120", "access_notes": "Meter room off the loading dock.",
                         "access_restrictions": ["key_required"], "last_read_date": "2026-03-12",
                         "last_read_value": 640200.0, "created_at": "2022-07-01T09:00:00-04:00",
                         "updated_at": "2026-03-12T10:20:00-04:00"},
    }

    meters = {
        "MTR-4471982": {"meter_id": "MTR-4471982", "serial_number": "BM35-8840127",
                        "manufacturer": "Badger Meter", "model": "Recordall M35",
                        "meter_type": "positive_displacement", "meter_size_inches": 0.75,
                        "register_units": "gallons", "register_digits": 6, "multiplier": 1.0,
                        "service_address_id": "SA-000012345", "route_code": "R14", "route_sequence": 62,
                        "install_date": "2019-08-06", "install_reading": 118340.0,
                        "last_reading_date": "2026-03-12", "last_reading_value": 402118.0,
                        "last_read_type": "actual", "status": "in_service", "condition": "serviceable",
                        "seal_number": "SN-401188", "seal_installed_date": "2019-08-06",
                        "endpoint_id": "EP-88213045", "endpoint_type": "amr_radio",
                        "remote_shutoff_capable": False, "last_test_date": "2019-08-06",
                        "next_test_due_date": "2029-08-06", "test_interval_years": 10,
                        "purchase_date": "2019-06-01", "purchase_cost_usd": 180.0,
                        "created_at": "2019-06-01T09:00:00-04:00",
                        "updated_at": "2026-03-12T10:00:00-04:00"},
        "MTR-4472015": {"meter_id": "MTR-4472015", "serial_number": "BM25-8841090",
                        "manufacturer": "Badger Meter", "model": "Recordall M25",
                        "meter_type": "positive_displacement", "meter_size_inches": 0.625,
                        "register_units": "gallons", "register_digits": 6, "multiplier": 1.0,
                        "service_address_id": "SA-000012401", "route_code": "R14", "route_sequence": 63,
                        "install_date": "2020-04-02", "install_reading": 0.0,
                        "last_reading_date": "2026-03-12", "last_reading_value": 98177.0,
                        "last_read_type": "actual", "status": "in_service", "condition": "serviceable",
                        "seal_number": "SN-402015", "seal_installed_date": "2020-04-02",
                        "endpoint_id": "EP-88213110", "endpoint_type": "amr_radio",
                        "remote_shutoff_capable": False, "last_test_date": "2020-04-02",
                        "next_test_due_date": "2030-04-02", "test_interval_years": 10,
                        "purchase_date": "2020-03-10", "purchase_cost_usd": 165.0,
                        "created_at": "2020-03-10T09:00:00-04:00",
                        "updated_at": "2026-03-12T10:05:00-04:00"},
        "MTR-4473110": {"meter_id": "MTR-4473110", "serial_number": "SR2-4471180",
                        "manufacturer": "Sensus", "model": "SR-II",
                        "meter_type": "positive_displacement", "meter_size_inches": 0.75,
                        "register_units": "gallons", "register_digits": 6, "multiplier": 1.0,
                        "service_address_id": "SA-000012777", "route_code": "R14", "route_sequence": 70,
                        "install_date": "2021-09-15", "install_reading": 0.0,
                        "last_reading_date": "2026-03-12", "last_reading_value": 30500.0,
                        "last_read_type": "actual", "status": "in_service", "condition": "serviceable",
                        "seal_number": "SN-403110", "seal_installed_date": "2021-09-15",
                        "endpoint_id": "EP-88213220", "endpoint_type": "ami_mesh",
                        "remote_shutoff_capable": False, "last_test_date": "2021-09-15",
                        "next_test_due_date": "2031-09-15", "test_interval_years": 10,
                        "purchase_date": "2021-08-01", "purchase_cost_usd": 190.0,
                        "created_at": "2021-08-01T09:00:00-04:00",
                        "updated_at": "2026-03-12T10:10:00-04:00"},
        "MTR-4474102": {"meter_id": "MTR-4474102", "serial_number": "T10-2211004",
                        "manufacturer": "Neptune", "model": "T-10",
                        "meter_type": "positive_displacement", "meter_size_inches": 0.625,
                        "register_units": "gallons", "register_digits": 6, "multiplier": 1.0,
                        "service_address_id": "SA-000014402", "route_code": "R15", "route_sequence": 20,
                        "install_date": "2018-05-20", "install_reading": 0.0,
                        "last_reading_date": "2026-03-12", "last_reading_value": 118000.0,
                        "last_read_type": "actual", "status": "in_service", "condition": "serviceable",
                        "seal_number": "SN-404102", "seal_installed_date": "2018-05-20",
                        "endpoint_id": "EP-88214402", "endpoint_type": "ami_remote_disconnect",
                        "remote_shutoff_capable": True, "last_test_date": "2018-05-20",
                        "next_test_due_date": "2028-05-20", "test_interval_years": 10,
                        "purchase_date": "2018-04-01", "purchase_cost_usd": 240.0,
                        "created_at": "2018-04-01T09:00:00-04:00",
                        "updated_at": "2026-03-12T10:15:00-04:00"},
        "MTR-4475120": {"meter_id": "MTR-4475120", "serial_number": "OMNI-330911",
                        "manufacturer": "Sensus", "model": "OMNI R2",
                        "meter_type": "compound", "meter_size_inches": 2.0,
                        "register_units": "gallons", "register_digits": 8, "multiplier": 1.0,
                        "service_address_id": "SA-000015120", "route_code": "R15", "route_sequence": 21,
                        "install_date": "2022-07-01", "install_reading": 0.0,
                        "last_reading_date": "2026-03-12", "last_reading_value": 640200.0,
                        "last_read_type": "actual", "status": "in_service", "condition": "serviceable",
                        "seal_number": "SN-405120", "seal_installed_date": "2022-07-01",
                        "endpoint_id": "EP-88215120", "endpoint_type": "ami_cellular",
                        "remote_shutoff_capable": False, "last_test_date": "2022-07-01",
                        "next_test_due_date": "2030-07-01", "test_interval_years": 8,
                        "purchase_date": "2022-05-15", "purchase_cost_usd": 1250.0,
                        "created_at": "2022-05-15T09:00:00-04:00",
                        "updated_at": "2026-03-12T10:20:00-04:00"},
        "MTR-4499001": {"meter_id": "MTR-4499001", "serial_number": "BM35-9004118",
                        "manufacturer": "Badger Meter", "model": "Recordall M35",
                        "meter_type": "positive_displacement", "meter_size_inches": 0.75,
                        "register_units": "gallons", "register_digits": 6, "multiplier": 1.0,
                        "service_address_id": None, "route_code": "", "route_sequence": 0,
                        "install_date": "", "install_reading": 0.0, "last_reading_date": "",
                        "last_reading_value": 0.0, "last_read_type": "", "status": "in_stock_new",
                        "condition": "new", "seal_number": "", "seal_installed_date": "",
                        "endpoint_id": None, "endpoint_type": "manual_only",
                        "remote_shutoff_capable": False, "last_test_date": "2026-02-09",
                        "next_test_due_date": "2036-02-09", "test_interval_years": 10,
                        "purchase_date": "2026-02-09", "purchase_cost_usd": 195.0,
                        "notes": "Shop stock, new-meter acceptance certificate MT-2026-000000.",
                        "created_at": "2026-02-09T09:00:00-04:00",
                        "updated_at": "2026-02-09T09:00:00-04:00"},
    }

    endpoints = {
        "EP-88213045": {"endpoint_id": "EP-88213045", "meter_id": "MTR-4471982",
                        "manufacturer": "Badger Meter", "model": "ORION 100W", "serial_number": "OR-13045",
                        "endpoint_type": "amr_radio", "install_date": "2019-08-06",
                        "firmware_version": "2.14", "transmit_interval_minutes": 1440,
                        "last_transmission_at": "2026-05-09T22:00:00-04:00", "signal_strength_dbm": -78,
                        "battery_level_percent": 76, "status": "active", "last_alarm_code": ""},
        "EP-88213110": {"endpoint_id": "EP-88213110", "meter_id": "MTR-4472015",
                        "manufacturer": "Badger Meter", "model": "ORION 100W", "serial_number": "OR-13110",
                        "endpoint_type": "amr_radio", "install_date": "2020-04-02",
                        "firmware_version": "2.14", "transmit_interval_minutes": 1440,
                        "last_transmission_at": "2026-05-13T22:00:00-04:00", "signal_strength_dbm": -71,
                        "battery_level_percent": 88, "status": "active", "last_alarm_code": ""},
        "EP-88213220": {"endpoint_id": "EP-88213220", "meter_id": "MTR-4473110",
                        "manufacturer": "Sensus", "model": "FlexNet M6", "serial_number": "FN-13220",
                        "endpoint_type": "ami_mesh", "install_date": "2021-09-15",
                        "firmware_version": "4.02", "transmit_interval_minutes": 240,
                        "last_transmission_at": "2026-05-14T06:00:00-04:00", "signal_strength_dbm": -92,
                        "battery_level_percent": 61, "status": "active",
                        "last_alarm_code": "HIGH_CONSUMPTION"},
        "EP-88214402": {"endpoint_id": "EP-88214402", "meter_id": "MTR-4474102",
                        "manufacturer": "Sensus", "model": "FlexNet R-315", "serial_number": "FN-14402",
                        "endpoint_type": "ami_remote_disconnect", "install_date": "2018-05-20",
                        "firmware_version": "5.11", "transmit_interval_minutes": 240,
                        "last_transmission_at": "2026-05-14T05:00:00-04:00", "signal_strength_dbm": -85,
                        "battery_level_percent": 57, "status": "active",
                        "last_alarm_code": "CONTINUOUS_FLOW"},
        "EP-88215120": {"endpoint_id": "EP-88215120", "meter_id": "MTR-4475120",
                        "manufacturer": "Itron", "model": "100W", "serial_number": "IT-15120",
                        "endpoint_type": "ami_cellular", "install_date": "2022-07-01",
                        "firmware_version": "1.09", "transmit_interval_minutes": 60,
                        "last_transmission_at": "2026-05-10T04:00:00-04:00", "signal_strength_dbm": -104,
                        "battery_level_percent": 17, "status": "low_battery",
                        "last_alarm_code": "LOW_BATTERY"},
    }

    installs = {
        "MI-0091180": {"installation_id": "MI-0091180", "service_address_id": "SA-000012345",
                       "meter_id": "MTR-4471982", "action": "install", "effective_date": "2019-08-06",
                       "initial_reading": 118340.0, "final_reading": 0.0, "seal_number": "SN-401188",
                       "endpoint_id": "EP-88213045", "performed_by_order_id": "",
                       "performed_by_crew_id": "CRW-01", "reason_code": "new_service",
                       "notes": "Legacy paper order 090117; initial register set to shop acceptance reading.",
                       "created_at": "2019-08-06T11:00:00-04:00"},
        "MI-0091181": {"installation_id": "MI-0091181", "service_address_id": "SA-000012401",
                       "meter_id": "MTR-4472015", "action": "install", "effective_date": "2020-04-02",
                       "initial_reading": 0.0, "final_reading": 0.0, "seal_number": "SN-402015",
                       "endpoint_id": "EP-88213110", "performed_by_order_id": "",
                       "performed_by_crew_id": "CRW-01", "reason_code": "new_service",
                       "notes": "Legacy paper order 091244.",
                       "created_at": "2020-04-02T10:00:00-04:00"},
        "MI-0091182": {"installation_id": "MI-0091182", "service_address_id": "SA-000012777",
                       "meter_id": "MTR-4473110", "action": "install", "effective_date": "2021-09-15",
                       "initial_reading": 0.0, "final_reading": 0.0, "seal_number": "SN-403110",
                       "endpoint_id": "EP-88213220", "performed_by_order_id": "",
                       "performed_by_crew_id": "CRW-01", "reason_code": "program_replacement",
                       "notes": "Legacy paper order 098330; replaced an under-registering meter.",
                       "created_at": "2021-09-15T13:30:00-04:00"},
        "MI-0091183": {"installation_id": "MI-0091183", "service_address_id": "SA-000014402",
                       "meter_id": "MTR-4474102", "action": "install", "effective_date": "2018-05-20",
                       "initial_reading": 0.0, "final_reading": 0.0, "seal_number": "SN-404102",
                       "endpoint_id": "EP-88214402", "performed_by_order_id": "",
                       "performed_by_crew_id": "CRW-01", "reason_code": "new_service",
                       "notes": "Legacy paper order 081002.",
                       "created_at": "2018-05-20T10:30:00-04:00"},
        "MI-0091184": {"installation_id": "MI-0091184", "service_address_id": "SA-000015120",
                       "meter_id": "MTR-4475120", "action": "install", "effective_date": "2022-07-01",
                       "initial_reading": 0.0, "final_reading": 0.0, "seal_number": "SN-405120",
                       "endpoint_id": "EP-88215120", "performed_by_order_id": "",
                       "performed_by_crew_id": "CRW-01", "reason_code": "new_service",
                       "notes": "Legacy paper order 101880.",
                       "created_at": "2022-07-01T09:45:00-04:00"},
    }

    cycles = {
        "RC-2026-03-R14": {"cycle_id": "RC-2026-03-R14", "route_id": "RTE-14", "route_code": "R14",
                           "cycle_code": "C03", "period_label": "2026-03/04", "period_start": "2026-03-11",
                           "period_end": "2026-05-10", "scheduled_read_date": "2026-03-11",
                           "read_window_start": "2026-03-11", "read_window_end": "2026-03-15",
                           "export_due_date": "2026-03-18", "status": "exported", "reads_expected": 3,
                           "reads_received": 3, "reads_estimated": 0, "exception_count": 0,
                           "unresolved_exception_count": 0, "exported_at": "2026-03-17T11:05:00-04:00",
                           "billing_batch_reference": "BR-2026-03-C03-R14",
                           "closed_at": "2026-03-17T11:05:00-04:00"},
        "RC-2026-03-R15": {"cycle_id": "RC-2026-03-R15", "route_id": "RTE-15", "route_code": "R15",
                           "cycle_code": "C03", "period_label": "2026-03/04", "period_start": "2026-03-11",
                           "period_end": "2026-05-10", "scheduled_read_date": "2026-03-11",
                           "read_window_start": "2026-03-11", "read_window_end": "2026-03-15",
                           "export_due_date": "2026-03-18", "status": "exported", "reads_expected": 2,
                           "reads_received": 2, "reads_estimated": 0, "exception_count": 0,
                           "unresolved_exception_count": 0, "exported_at": "2026-03-17T11:06:00-04:00",
                           "billing_batch_reference": "BR-2026-03-C03-R15",
                           "closed_at": "2026-03-17T11:06:00-04:00"},
    }

    reads = {
        "RD-2026-03-0031188": {"read_id": "RD-2026-03-0031188", "cycle_id": "RC-2026-03-R14",
                               "route_code": "R14", "service_address_id": "SA-000012345",
                               "account_id": "AC-1023948", "meter_id": "MTR-4471982",
                               "read_date": "2026-03-12", "read_source": "amr_drive_by",
                               "read_type": "actual", "register_reading": 402118.0,
                               "prior_register_reading": 387838.0, "prior_read_date": "2026-01-09",
                               "multiplier": 1.0, "consumption_units": 14280.0,
                               "consumption_billing_units": 19.0, "reading_days": 62,
                               "average_daily_use_gallons": 230.3, "expected_consumption": 14000.0,
                               "variance_percent": 2.0, "exception_codes": [], "status": "exported",
                               "reader_crew_id": "CRW-14", "entered_by": "operator.jnaidoo",
                               "notes": "", "created_at": "2026-03-12T10:00:00-04:00",
                               "updated_at": "2026-03-17T11:05:00-04:00"},
        "RD-2026-03-0031189": {"read_id": "RD-2026-03-0031189", "cycle_id": "RC-2026-03-R14",
                               "route_code": "R14", "service_address_id": "SA-000012401",
                               "account_id": "AC-1023961", "meter_id": "MTR-4472015",
                               "read_date": "2026-03-12", "read_source": "amr_drive_by",
                               "read_type": "actual", "register_reading": 98177.0,
                               "prior_register_reading": 84237.0, "prior_read_date": "2026-01-09",
                               "multiplier": 1.0, "consumption_units": 13940.0,
                               "consumption_billing_units": 19.0, "reading_days": 62,
                               "average_daily_use_gallons": 224.8, "expected_consumption": 13900.0,
                               "variance_percent": 0.3, "exception_codes": [], "status": "exported",
                               "reader_crew_id": "CRW-14", "entered_by": "operator.jnaidoo",
                               "notes": "", "created_at": "2026-03-12T10:05:00-04:00",
                               "updated_at": "2026-03-17T11:05:00-04:00"},
        "RD-2026-03-0031190": {"read_id": "RD-2026-03-0031190", "cycle_id": "RC-2026-03-R14",
                               "route_code": "R14", "service_address_id": "SA-000012777",
                               "account_id": "AC-1044112", "meter_id": "MTR-4473110",
                               "read_date": "2026-03-12", "read_source": "ami_network",
                               "read_type": "actual", "register_reading": 30500.0,
                               "prior_register_reading": 27860.0, "prior_read_date": "2026-01-09",
                               "multiplier": 1.0, "consumption_units": 2640.0,
                               "consumption_billing_units": 4.0, "reading_days": 62,
                               "average_daily_use_gallons": 42.6, "expected_consumption": 2600.0,
                               "variance_percent": 1.5, "exception_codes": [], "status": "exported",
                               "reader_crew_id": "CRW-14", "entered_by": "operator.jnaidoo",
                               "notes": "", "created_at": "2026-03-12T10:10:00-04:00",
                               "updated_at": "2026-03-17T11:05:00-04:00"},
        "RD-2026-03-0031191": {"read_id": "RD-2026-03-0031191", "cycle_id": "RC-2026-03-R15",
                               "route_code": "R15", "service_address_id": "SA-000014402",
                               "account_id": "AC-1077810", "meter_id": "MTR-4474102",
                               "read_date": "2026-03-12", "read_source": "ami_network",
                               "read_type": "actual", "register_reading": 118000.0,
                               "prior_register_reading": 104600.0, "prior_read_date": "2026-01-09",
                               "multiplier": 1.0, "consumption_units": 13400.0,
                               "consumption_billing_units": 18.0, "reading_days": 62,
                               "average_daily_use_gallons": 216.1, "expected_consumption": 13300.0,
                               "variance_percent": 0.8, "exception_codes": [], "status": "exported",
                               "reader_crew_id": "CRW-14", "entered_by": "operator.jnaidoo",
                               "notes": "", "created_at": "2026-03-12T10:15:00-04:00",
                               "updated_at": "2026-03-17T11:06:00-04:00"},
        "RD-2026-03-0031192": {"read_id": "RD-2026-03-0031192", "cycle_id": "RC-2026-03-R15",
                               "route_code": "R15", "service_address_id": "SA-000015120",
                               "account_id": "AC-1078100", "meter_id": "MTR-4475120",
                               "read_date": "2026-03-12", "read_source": "ami_network",
                               "read_type": "actual", "register_reading": 640200.0,
                               "prior_register_reading": 610300.0, "prior_read_date": "2026-01-09",
                               "multiplier": 1.0, "consumption_units": 29900.0,
                               "consumption_billing_units": 40.0, "reading_days": 62,
                               "average_daily_use_gallons": 482.3, "expected_consumption": 29700.0,
                               "variance_percent": 0.7, "exception_codes": [], "status": "exported",
                               "reader_crew_id": "CRW-14", "entered_by": "operator.jnaidoo",
                               "notes": "", "created_at": "2026-03-12T10:20:00-04:00",
                               "updated_at": "2026-03-17T11:06:00-04:00"},
    }

    alerts = {
        "AL-2026-05-004418": {"alert_id": "AL-2026-05-004418", "meter_id": "MTR-4474102",
                              "service_address_id": "SA-000014402", "account_id": "AC-1077810",
                              "alert_type": "continuous_flow", "detected_at": "2026-05-13T02:00:00-04:00",
                              "source": "ami_network", "severity": "critical", "observed_value": 512.0,
                              "threshold": 24.0, "window_hours": 24.0, "status": "open",
                              "notes": "Meter intervals show continuous flow for 24 hours."},
        "AL-2026-05-004419": {"alert_id": "AL-2026-05-004419", "meter_id": "MTR-4475120",
                              "service_address_id": "SA-000015120", "account_id": "AC-1078100",
                              "alert_type": "endpoint_offline", "detected_at": "2026-05-12T04:00:00-04:00",
                              "source": "ami_network", "severity": "warning", "observed_value": 4.0,
                              "threshold": 3.0, "window_hours": 96.0, "status": "open",
                              "notes": "No transmission since 2026-05-10."},
        "AL-2026-05-004420": {"alert_id": "AL-2026-05-004420", "meter_id": "MTR-4473110",
                              "service_address_id": "SA-000012777", "account_id": "AC-1044112",
                              "alert_type": "high_consumption", "detected_at": "2026-05-13T04:00:00-04:00",
                              "source": "billing_analysis", "severity": "warning", "observed_value": 780.0,
                              "threshold": 300.0, "window_hours": 24.0, "status": "open",
                              "notes": "Daily use well above the trailing average."},
    }

    orders = {
        "SO-114842": {"service_order_id": "SO-114842", "order_number": "114842",
                      "order_type": "meter_swap", "priority": "routine",
                      "service_order_source": "field_discovery", "status": "open",
                      "service_address_id": "SA-000012345", "account_id": "AC-1023948",
                      "meter_id": "MTR-4471982",
                      "description": "Swap suspect under-registering meter found on route R14.",
                      "requested_date": "2026-04-22", "due_at": "2026-05-08T15:30:00-04:00",
                      "appointment_type": "no_appointment",
                      "required_capabilities": ["meter_swap", "meter_setting"],
                      "created_by": "operator.jnaidoo", "created_at": "2026-04-20T09:00:00-04:00",
                      "updated_at": "2026-04-20T09:00:00-04:00"},
        "SO-114906": {"service_order_id": "SO-114906", "order_number": "114906",
                      "order_type": "reread", "priority": "urgent",
                      "service_order_source": "billing_system", "status": "assigned",
                      "service_address_id": "SA-000012401", "account_id": "AC-1023961",
                      "meter_id": "MTR-4472015",
                      "description": "Customer disputes the March consumption; re-read requested.",
                      "customer_reported_issue": "Bill doubled versus the prior period.",
                      "due_at": "2026-05-15T15:30:00-04:00", "scheduled_date": "2026-05-15",
                      "appointment_window_start": "2026-05-15T08:00:00-04:00",
                      "appointment_window_end": "2026-05-15T12:00:00-04:00",
                      "appointment_type": "am", "assigned_crew_id": "CRW-14",
                      "required_capabilities": ["meter_reading"], "created_by": "operator.jnaidoo",
                      "created_at": "2026-05-13T08:00:00-04:00",
                      "updated_at": "2026-05-13T08:30:00-04:00"},
        "SO-114915": {"service_order_id": "SO-114915", "order_number": "114915",
                      "order_type": "leak_investigation", "priority": "urgent",
                      "service_order_source": "customer_contact_center", "status": "open",
                      "service_address_id": "SA-000014402", "account_id": "AC-1077810",
                      "meter_id": "MTR-4474102",
                      "description": "Customer reports water running in the yard near the meter vault.",
                      "customer_reported_issue": "Wet spot in the lawn, constant hiss.",
                      "due_at": "2026-05-14T09:00:00-04:00", "required_capabilities": ["leak_detection"],
                      "created_by": "operator.jnaidoo", "created_at": "2026-05-13T09:00:00-04:00",
                      "updated_at": "2026-05-13T09:00:00-04:00"},
    }

    appointments = {
        "AP-2026-05-00312": {"appointment_id": "AP-2026-05-00312", "service_order_id": "SO-114906",
                             "appointment_date": "2026-05-15",
                             "window_start": "2026-05-15T08:00:00-04:00",
                             "window_end": "2026-05-15T12:00:00-04:00", "window_type": "am",
                             "status": "scheduled", "customer_notified": False,
                             "reminder_due_at": "2026-05-14T08:00:00-04:00"},
    }

    events = [
        {"event_id": "FS-0000000001", "entity_type": "read_cycle", "entity_id": "RC-2026-03-R14",
         "event_type": "cycle_exported", "occurred_at": "2026-03-17T11:05:00-04:00",
         "actor_id": "operator.jnaidoo", "notes": "March batch handed to billing.",
         "recorded_at": "2026-03-17T11:05:00-04:00"},
        {"event_id": "FS-0000000002", "entity_type": "service_order", "entity_id": "SO-114906",
         "service_order_id": "SO-114906", "meter_id": "MTR-4472015", "event_type": "order_created",
         "occurred_at": "2026-05-13T08:00:00-04:00", "actor_id": "operator.jnaidoo",
         "notes": "Billing re-read request.", "recorded_at": "2026-05-13T08:00:00-04:00"},
        {"event_id": "FS-0000000003", "entity_type": "appointment", "entity_id": "AP-2026-05-00312",
         "service_order_id": "SO-114906", "event_type": "assigned",
         "occurred_at": "2026-05-13T08:30:00-04:00", "actor_id": "dispatcher.kwan",
         "notes": "Assigned to CRW-14, AM window.", "recorded_at": "2026-05-13T08:30:00-04:00"},
    ]

    counters = {
        "address_seq": 15120,
        "route_seq": 15,
        "crew_seq": 14,
        "meter_seq": 4499001,
        "endpoint_seq": 88215120,
        "order_seq": 114915,
        "appointment_seq": 312,
        "installation_seq": 91184,
        "test_seq": 0,
        "read_seq": 31192,
        "alert_seq": 4420,
        "event_seq": 3,
    }

    return {
        "current_time": "2026-05-14T08:00:00-04:00",
        "crews": crews,
        "routes": routes,
        "service_addresses": addresses,
        "meters": meters,
        "endpoints": endpoints,
        "read_cycles": cycles,
        "meter_reads": reads,
        "installation_records": installs,
        "alerts": alerts,
        "service_orders": orders,
        "appointments": appointments,
        "meter_tests": {},
        "events": events,
        "counters": counters,
    }


# --------------------------------------------------------------------------------------
# Pure date/time helpers
# --------------------------------------------------------------------------------------

def _parse_date(value) -> Optional[date]:
    """Parse an ISO-8601 date or timestamp into a date, or None."""
    if value is None or value == "":
        return None
    text = str(value)
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _parse_dt(value) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp into a naive desk-local datetime, or None."""
    if value is None or value == "":
        return None
    text = str(value)
    try:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), time(0, 0))
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.replace(tzinfo=None)
    return parsed


def _fmt_dt(value: datetime) -> str:
    """Render a naive datetime as the desk's ISO-8601 timestamp."""
    return value.strftime("%Y-%m-%dT%H:%M:%S") + DESK_OFFSET


def _add_months(value: date, months: int) -> date:
    """Add whole months to a date, clamping the day to the month end."""
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class MeterFieldServiceDesk:
    """Field-services desk for Cedar Ridge Water Works."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in ``self.config``."""
        seed = _seed_state()
        data = dict(seed)
        for key, value in (config or {}).items():
            data[key] = value
        self.config = MeterFieldServiceState(**data)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> datetime:
        parsed = _parse_dt(self.config.current_time)
        return parsed if parsed is not None else datetime(2026, 5, 14, 8, 0, 0)

    def _today(self) -> date:
        return self._now().date()

    def _now_str(self) -> str:
        return _fmt_dt(self._now())

    def _policy(self) -> PolicyWindows:
        return self.config.profile.policy_windows

    def _err(self, code: str, message: str, http_status: int = 400, details: Optional[list] = None,
             **extra) -> dict:
        payload = {"code": code, "message": message, "http_status": http_status}
        if details:
            payload["details"] = details
        payload.update(extra)
        return {"success": False, "error": payload}

    def _invalid(self, field: str, issue: str, rule: str = "") -> dict:
        detail = {"field": field, "issue": issue}
        if rule:
            detail["rule"] = rule
        return self._err("VALIDATION_ERROR", "Request validation failed.", 422, [detail])

    def _holiday_dates(self) -> set:
        return {h.date for h in self.config.profile.holiday_calendar if h.observed}

    def _is_holiday(self, day: date) -> bool:
        return day.isoformat() in self._holiday_dates()

    def _is_business_day(self, day: date) -> bool:
        return day.weekday() < 5 and not self._is_holiday(day)

    def _next_business_day(self, day: date) -> date:
        cursor = day
        for _ in range(30):
            if self._is_business_day(cursor):
                return cursor
            cursor = cursor + timedelta(days=1)
        return cursor

    def _blackout_reason(self, day: date) -> str:
        if day.weekday() == 4:
            return "Friday"
        if self._is_holiday(day):
            return f"utility holiday on {day.isoformat()}"
        nxt = day + timedelta(days=1)
        while nxt.weekday() >= 5:
            nxt = nxt + timedelta(days=1)
        if self._is_holiday(nxt):
            return f"business day before the {nxt.isoformat()} holiday"
        return ""

    def _add_business_hours(self, start: datetime, hours: float) -> datetime:
        """Advance by business hours Mon-Fri 07:00-15:30, holidays excluded."""
        cursor = start
        remaining = float(hours)
        for _ in range(4000):
            if remaining <= 0:
                break
            if not self._is_business_day(cursor.date()):
                cursor = datetime.combine(cursor.date() + timedelta(days=1), SHIFT_START)
                continue
            window_start = datetime.combine(cursor.date(), SHIFT_START)
            window_end = datetime.combine(cursor.date(), SHIFT_END)
            if cursor < window_start:
                cursor = window_start
            if cursor >= window_end:
                cursor = datetime.combine(cursor.date() + timedelta(days=1), SHIFT_START)
                continue
            available = (window_end - cursor).total_seconds() / 3600.0
            if available >= remaining:
                cursor = cursor + timedelta(hours=remaining)
                remaining = 0.0
            else:
                remaining -= available
                cursor = datetime.combine(cursor.date() + timedelta(days=1), SHIFT_START)
        return cursor

    def _sla_due(self, order_type: str, priority: str, created: datetime) -> datetime:
        spec = ORDER_TYPES.get(order_type) or {}
        hours = float(spec.get("sla_hours", 24))
        if priority == "emergency":
            return created + timedelta(hours=hours)
        return self._add_business_hours(created, hours)

    def _alloc(self, key: str, prefix: str, width: int, taken) -> str:
        number = int(self.config.counters.get(key, 0))
        for _ in range(100000):
            number += 1
            candidate = f"{prefix}{number:0{width}d}"
            if candidate not in taken:
                self.config.counters[key] = number
                return candidate
        raise ValueError(f"no free identifier available for {key}")

    def _event(self, entity_type: str, entity_id: str, event_type: str, occurred_at: str,
               actor_id: str = "operator.field", notes: str = "", service_order_id: str = "",
               meter_id: str = "") -> FieldServiceEvent:
        event = FieldServiceEvent(
            event_id=self._alloc("event_seq", "FS-", 10, {e.event_id for e in self.config.events}),
            entity_type=entity_type, entity_id=entity_id, service_order_id=service_order_id,
            meter_id=meter_id, event_type=event_type, occurred_at=occurred_at or self._now_str(),
            actor_id=actor_id, notes=notes, recorded_at=self._now_str())
        self.config.events.append(event)
        return event

    def _open_order_count(self, service_address_id: str) -> int:
        return sum(1 for o in self.config.service_orders.values()
                   if o.service_address_id == service_address_id
                   and o.status in ("open", "assigned", "dispatched", "on_site"))

    def _cycle_reads(self, cycle_id: str) -> List[MeterRead]:
        return sorted([r for r in self.config.meter_reads.values() if r.cycle_id == cycle_id],
                      key=lambda r: (r.read_date, r.read_id))

    def _counted_reads(self, cycle_id: str) -> List[MeterRead]:
        return [r for r in self._cycle_reads(cycle_id) if r.status not in ("superseded", "rejected")]

    def _cycle_stats(self, cycle: ReadCycle) -> dict:
        counted = self._counted_reads(cycle.cycle_id)
        meters_read = sorted({r.meter_id for r in counted})
        unresolved = [r for r in counted if r.status == "exception"]
        # no_read placeholders must be estimated, re-read or amended before billing.
        no_reads = [r for r in counted if r.read_type == "no_read" and r.status != "exception"]
        exceptions = [r for r in counted if r.exception_codes]
        summary: Dict[str, int] = {}
        for read in counted:
            for code in read.exception_codes:
                summary[code] = summary.get(code, 0) + 1
        expected_meters = self._route_meter_ids(cycle.route_code)
        missing = [m for m in expected_meters if m not in meters_read]
        manual_missing = []
        for mid in expected_meters:
            meter = self.config.meters.get(mid)
            if meter is None or meter.endpoint_type != "manual_only" or mid in meters_read:
                continue
            in_window = any(
                r.meter_id == mid and cycle.read_window_start <= r.read_date <= cycle.read_window_end
                for r in counted)
            if not in_window:
                manual_missing.append(mid)
        reasons = []
        if unresolved:
            reasons.append(f"{len(unresolved)} unresolved exceptions")
        if no_reads:
            reasons.append(f"{len(no_reads)} no_read placeholder reads have no billable value")
        if missing:
            reasons.append(f"{len(missing)} meters have neither a read nor an accepted estimate")
        if manual_missing:
            reasons.append(f"{len(manual_missing)} manual-only meters have no in-window read")
        return {
            "reads_expected": len(expected_meters) if expected_meters else cycle.reads_expected,
            "reads_received": len(meters_read),
            "reads_estimated": len([r for r in counted if r.read_type == "estimated"]),
            "exception_count": len(exceptions),
            "unresolved_exception_count": len(unresolved),
            "exception_summary": [{"code": code, "count": summary[code]} for code in sorted(summary)],
            "exportable": cycle.status != "exported" and not reasons,
            "blocking_reasons": reasons,
            "unresolved_read_ids": sorted(r.read_id for r in unresolved),
            "no_read_ids": sorted(r.read_id for r in no_reads),
            "missing_meter_ids": sorted(missing),
        }

    def _route_meter_ids(self, route_code: str) -> List[str]:
        return sorted(m.meter_id for m in self.config.meters.values()
                      if m.route_code == route_code and m.status == "in_service")

    def _open_cycle_for_route(self, route_code: str) -> Optional[ReadCycle]:
        candidates = [c for c in self.config.read_cycles.values()
                      if c.route_code == route_code and c.status != "exported"]
        candidates.sort(key=lambda c: c.cycle_id)
        return candidates[0] if candidates else None

    def _read_prior(self, meter: Meter, exclude: Optional[dict] = None) -> Tuple[float, str]:
        """Return the baseline register value and date for the next read of a meter."""
        exclude = exclude or {}
        priors = [r for r in self.config.meter_reads.values()
                  if r.meter_id == meter.meter_id and r.status not in ("superseded", "rejected")]
        priors.sort(key=lambda r: (r.read_date, r.read_id))
        for read in reversed(priors):
            if read.read_id in exclude:
                continue
            return float(read.register_reading), read.read_date
        return float(meter.install_reading), meter.install_date or ""

    def _trailing_average(self, meter_id: str, exclude: Optional[dict] = None) -> float:
        exclude = exclude or {}
        priors = [r for r in self.config.meter_reads.values()
                  if r.meter_id == meter_id and r.status not in ("superseded", "rejected")
                  and r.read_id not in exclude and r.consumption_units >= 0]
        priors.sort(key=lambda r: (r.read_date, r.read_id))
        recent = priors[-3:]
        total_gallons = sum(r.consumption_units for r in recent)
        total_days = sum(max(1, r.reading_days) for r in recent)
        if total_days <= 0:
            return 0.0
        return total_gallons / total_days

    def _compute_read(self, meter: Meter, address: Optional[ServiceAddress], cycle: Optional[ReadCycle],
                      read_date: date, register_reading: float, read_source: str, read_type: str,
                      prior_value: float, prior_date: str) -> Tuple[Optional[dict], Optional[dict]]:
        """Pure consumption screening; returns (fields, error)."""
        consumption = (register_reading - prior_value) * meter.multiplier
        if register_reading < prior_value:
            capacity = float(10 ** meter.register_digits)
            fraction = (prior_value / capacity) if capacity else 0.0
            if fraction >= self._policy().register_rollover_prior_fraction:
                consumption = (capacity - prior_value + register_reading) * meter.multiplier
            else:
                return None, self._err(
                    "READ_BELOW_PRIOR",
                    "Register reading is lower than the prior reading and is not an explainable "
                    "full-register rollover.",
                    409,
                    [{"field": "register_reading",
                      "issue": f"{register_reading:g} is below prior reading {prior_value:g} on a "
                               f"{meter.register_digits}-digit register "
                               f"(rollover capacity {int(capacity):,}).",
                      "rule": "R3 rollover"},
                     {"field": "prior_register_reading",
                      "issue": f"Baseline dated {prior_date or 'unknown'}.", "rule": "R2 baseline"}],
                    suggested_action="create a reread service order or resolve_read_exception with "
                                     "resolution=create_reread_order")
        if read_type == "meter_change":
            consumption = 0.0
        prior_dt = _parse_date(prior_date)
        reading_days = 0
        if prior_dt is not None and read_date is not None:
            reading_days = max(0, (read_date - prior_dt).days)
        average_daily = (consumption / reading_days) if reading_days > 0 else 0.0
        trailing = self._trailing_average(meter.meter_id)
        expected = trailing * reading_days if reading_days > 0 else 0.0
        variance = None
        if expected > 0:
            variance = round((consumption - expected) / expected * 100.0, 1)

        codes: List[str] = []
        if read_type != "meter_change":
            if cycle is not None and read_date is not None and not (
                    cycle.read_window_start <= read_date.isoformat() <= cycle.read_window_end):
                codes.append("read_outside_window")
            if consumption == 0 and read_type == "actual" and address is not None \
                    and address.occupancy == "occupied":
                codes.append("zero_consumption")
            elif expected > 0 and consumption > self._policy().high_consumption_multiplier * expected:
                codes.append("high_consumption")
            elif expected <= 0 and prior_value > 0 and consumption > 0:
                recent = [r for r in self.config.meter_reads.values()
                          if r.meter_id == meter.meter_id and r.status not in ("superseded", "rejected")]
                if recent:
                    best = max(recent, key=lambda r: (r.read_date, r.read_id))
                    if best.consumption_units > 0 and consumption > 3.0 * best.consumption_units:
                        codes.append("high_consumption")
            open_flow = [a for a in self.config.alerts.values()
                         if a.meter_id == meter.meter_id and a.alert_type == "continuous_flow"
                         and a.status in ("open", "under_review")]
            if open_flow:
                codes.append("continuous_flow")

        gallons = round(consumption, 2)
        ccf = round(gallons / self.config.profile.gallons_per_ccf)
        fields = {
            "read_date": read_date.isoformat() if read_date else "",
            "read_source": read_source,
            "read_type": read_type,
            "register_reading": float(register_reading),
            "prior_register_reading": float(prior_value),
            "prior_read_date": prior_date,
            "multiplier": float(meter.multiplier),
            "consumption_units": gallons,
            "consumption_billing_units": float(ccf),
            "reading_days": reading_days,
            "average_daily_use_gallons": round(average_daily, 1),
            "expected_consumption": round(expected, 2),
            "variance_percent": variance,
            "exception_codes": codes,
            "status": "exception" if codes else "pending",
        }
        return fields, None

    def _commit_read(self, meter: Meter, address: Optional[ServiceAddress], cycle: Optional[ReadCycle],
                     fields: dict, service_order_id: str = "", notes: str = "",
                     entered_by: str = "operator.field", reader_crew_id: str = "") -> MeterRead:
        read_date = fields["read_date"]
        month_part = read_date[:7] if read_date else self._today().strftime("%Y-%m")
        read_id = self._alloc("read_seq", f"RD-{month_part}-", 7, set(self.config.meter_reads.keys()))
        read = MeterRead(
            read_id=read_id,
            cycle_id=cycle.cycle_id if cycle else "",
            route_code=meter.route_code,
            service_address_id=meter.service_address_id or (address.service_address_id if address else ""),
            account_id=address.account_id if address else "",
            meter_id=meter.meter_id,
            service_order_id=service_order_id,
            reader_crew_id=reader_crew_id,
            entered_by=entered_by,
            notes=notes,
            created_at=self._now_str(),
            updated_at=self._now_str(),
            **fields)
        self.config.meter_reads[read_id] = read
        meter.last_reading_date = read.read_date
        meter.last_reading_value = float(read.register_reading)
        meter.last_read_type = read.read_type
        meter.updated_at = self._now_str()
        if address is not None:
            address.last_read_date = read.read_date
            address.last_read_value = float(read.register_reading)
            address.updated_at = self._now_str()
        if cycle is not None:
            stats = self._cycle_stats(cycle)
            cycle.reads_received = stats["reads_received"]
            cycle.reads_estimated = stats["reads_estimated"]
            cycle.exception_count = stats["exception_count"]
            cycle.unresolved_exception_count = stats["unresolved_exception_count"]
            if cycle.status in ("scheduled", "in_progress"):
                if stats["reads_received"] >= stats["reads_expected"] and stats["unresolved_exception_count"] == 0:
                    cycle.status = "validated"
                else:
                    cycle.status = "in_progress"
            elif cycle.status == "reads_complete" and stats["unresolved_exception_count"] == 0 \
                    and stats["reads_received"] >= stats["reads_expected"]:
                cycle.status = "validated"
        self._event("meter_read", read.read_id, "read_recorded", self._now_str(),
                    actor_id=entered_by, notes=f"Meter {meter.meter_id} read {read.register_reading:g}",
                    service_order_id=service_order_id, meter_id=meter.meter_id)
        return read

    def _resolve_cycle_after_change(self, cycle: ReadCycle) -> None:
        stats = self._cycle_stats(cycle)
        cycle.reads_received = stats["reads_received"]
        cycle.reads_estimated = stats["reads_estimated"]
        cycle.exception_count = stats["exception_count"]
        cycle.unresolved_exception_count = stats["unresolved_exception_count"]
        if cycle.status in ("scheduled", "in_progress", "reads_complete"):
            if stats["unresolved_exception_count"] == 0 and stats["reads_received"] >= stats["reads_expected"]:
                cycle.status = "validated"
            elif cycle.status == "scheduled":
                cycle.status = "in_progress"
            elif stats["reads_received"] > 0:
                cycle.status = "reads_complete"

    # ------------------------------------------------------------------ profile & reference

    @tool
    def get_field_service_profile(self) -> dict:
        """Return the desk identity, policy windows and holiday calendar, with today derived
        from the desk clock.

        Returns:
            Dictionary with the singleton profile, its policy_windows and holiday_calendar, and
            today computed from current_time.
        """
        data = self.config.profile.model_dump()
        data["today"] = self._today().isoformat()
        return data

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None,
                           limit: int = 50) -> dict:
        """Look up a closed vocabulary used to validate inputs and interpret results.

        Args:
            table: Reference table name, e.g. order_types.
            query: Optional fuzzy filter over the rendered items.
            limit: Maximum number of items returned.

        Returns:
            Dictionary with the table name, the query, the total match count and the items.
        """
        if not table or table not in REFERENCE_DATA:
            return self._err("REFERENCE_TABLE_NOT_FOUND", "Unknown reference table.", 404)
        items = list(REFERENCE_DATA[table])
        if query:
            needle = str(query).lower()
            items = [item for item in items if needle in str(item).lower()]
        total = len(items)
        if limit is None or limit < 0:
            return self._invalid("limit", "limit must be zero or greater")
        return {"table": table, "query": query, "total_results": total, "items": items[:limit]}

    # ------------------------------------------------------------------ addresses & meters

    @tool
    def list_service_addresses(self, query: Optional[str] = None, route_code: Optional[str] = None,
                               address_status: Optional[str] = None, service_status: Optional[str] = None,
                               account_status: Optional[str] = None,
                               access_restrictions: Optional[str] = None, limit: int = 25,
                               offset: int = 0) -> dict:
        """List service addresses (premises) with their meter and open-order workload.

        Args:
            query: Fuzzy match over address, customer name, account id and premise id.
            route_code: Filter by read route.
            address_status: Filter by premise lifecycle state.
            service_status: Filter by water service state.
            account_status: Filter by billing account status.
            access_restrictions: Filter to premises carrying this access restriction.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary page envelope with address summaries.
        """
        if limit is None or limit < 1 or offset is None or offset < 0:
            return self._invalid("limit", "limit must be >= 1 and offset >= 0")
        rows = []
        for address in sorted(self.config.service_addresses.values(),
                              key=lambda a: a.service_address_id):
            if route_code and address.route_code != route_code:
                continue
            if address_status and address.address_status != address_status:
                continue
            if service_status and address.service_status != service_status:
                continue
            if account_status and address.account_status != account_status:
                continue
            if access_restrictions and access_restrictions not in address.access_restrictions:
                continue
            if query:
                haystack = " ".join([
                    address.service_address_id, address.account_id, address.customer_name,
                    address.street_number, address.street_name, address.street_suffix,
                    address.unit or "", address.city, address.postal_code,
                ]).lower()
                if str(query).lower() not in haystack:
                    continue
            rows.append({
                "service_address_id": address.service_address_id,
                "account_id": address.account_id,
                "customer_name": address.customer_name,
                "service_status": address.service_status,
                "address_status": address.address_status,
                "occupancy": address.occupancy,
                "route_code": address.route_code,
                "route_sequence": address.route_sequence,
                "meter_id": address.meter_id,
                "last_read_date": address.last_read_date,
                "open_order_count": self._open_order_count(address.service_address_id),
            })
        total = len(rows)
        return {"total": total, "limit": limit, "offset": offset, "items": rows[offset:offset + limit]}

    @tool
    def get_service_address(self, service_address_id: Optional[str] = None) -> dict:
        """Read back a premise with the id of its current meter, its endpoint, recent reads,
        open orders, next appointment and derived deadlines.

        The meter record itself is not embedded: the result carries the meter_id reference, which
        get_meter resolves.

        Args:
            service_address_id: Premise id from an address list.

        Returns:
            Dictionary with the address and its meter_id reference, endpoint, recent reads,
            open orders, next appointment and deadlines.
        """
        address = self.config.service_addresses.get(service_address_id or "")
        if address is None:
            return self._err("SERVICE_ADDRESS_NOT_FOUND", "No service address with that id.", 404)
        data = address.model_dump()
        data["address"] = {
            "street_number": address.street_number, "street_name": address.street_name,
            "street_suffix": address.street_suffix, "unit": address.unit, "city": address.city,
            "state": address.state, "postal_code": address.postal_code,
        }
        data["open_order_count"] = self._open_order_count(address.service_address_id)
        data["meter_id"] = address.meter_id
        meter = self.config.meters.get(address.meter_id or "")
        endpoint = None
        if meter is not None and meter.endpoint_id:
            device = self.config.endpoints.get(meter.endpoint_id)
            endpoint = device.model_dump() if device else None
        data["endpoint"] = endpoint
        reads = sorted([r for r in self.config.meter_reads.values()
                        if r.service_address_id == address.service_address_id],
                       key=lambda r: (r.read_date, r.read_id), reverse=True)[:6]
        data["recent_reads"] = [r.model_dump() for r in reads]
        orders = sorted([o for o in self.config.service_orders.values()
                         if o.service_address_id == address.service_address_id
                         and o.status in ("open", "assigned", "dispatched", "on_site")],
                        key=lambda o: (o.due_at, o.service_order_id))
        data["open_orders"] = [{
            "service_order_id": o.service_order_id, "order_type": o.order_type, "status": o.status,
            "scheduled_date": o.scheduled_date, "due_at": o.due_at,
        } for o in orders]
        appointments = sorted([a for a in self.config.appointments.values()
                               if a.status in ("scheduled", "confirmed")
                               and a.service_order_id in {o.service_order_id for o in orders}],
                              key=lambda a: (a.window_start, a.appointment_id))
        data["next_appointment"] = appointments[0].model_dump() if appointments else None
        rows = self._collect_deadlines()
        keep = {address.service_address_id, address.meter_id or ""}
        keep |= {o.service_order_id for o in orders}
        keep |= {r.read_id for r in reads}
        for appointment in appointments:
            keep.add(appointment.appointment_id)
        data["deadlines"] = [self._deadline_row(r) for r in rows
                             if r["subject_id"] in keep][:10]
        return data

    @tool
    def list_meters(self, route_code: Optional[str] = None, status: Optional[str] = None,
                    meter_type: Optional[str] = None, meter_size_inches: Optional[float] = None,
                    endpoint_type: Optional[str] = None, test_due_before: Optional[str] = None,
                    installed_before: Optional[str] = None, limit: int = 25, offset: int = 0) -> dict:
        """List meter assets: the asset worklist and the periodic-test-program queue.

        Args:
            route_code: Filter by read route.
            status: Filter by meter status.
            meter_type: Filter by meter type.
            meter_size_inches: Filter by meter size.
            endpoint_type: Filter by endpoint technology.
            test_due_before: Only meters whose next test is due on or before this date.
            installed_before: Only meters installed on or before this date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary page envelope with meter summaries.
        """
        if limit is None or limit < 1 or offset is None or offset < 0:
            return self._invalid("limit", "limit must be >= 1 and offset >= 0")
        due_bound = _parse_date(test_due_before) if test_due_before is not None else None
        if test_due_before is not None and due_bound is None:
            return self._invalid("test_due_before", "test_due_before must be an ISO-8601 date")
        installed_bound = _parse_date(installed_before) if installed_before is not None else None
        if installed_before is not None and installed_bound is None:
            return self._invalid("installed_before", "installed_before must be an ISO-8601 date")
        rows = []
        for meter in sorted(self.config.meters.values(), key=lambda m: m.meter_id):
            if route_code and meter.route_code != route_code:
                continue
            if status and meter.status != status:
                continue
            if meter_type and meter.meter_type != meter_type:
                continue
            if meter_size_inches is not None and float(meter.meter_size_inches) != float(meter_size_inches):
                continue
            if endpoint_type and meter.endpoint_type != endpoint_type:
                continue
            if due_bound is not None:
                due = _parse_date(meter.next_test_due_date)
                if due is None or due > due_bound:
                    continue
            if installed_bound is not None:
                installed = _parse_date(meter.install_date)
                if installed is None or installed > installed_bound:
                    continue
            rows.append({
                "meter_id": meter.meter_id, "serial_number": meter.serial_number,
                "manufacturer": meter.manufacturer, "model": meter.model,
                "meter_type": meter.meter_type, "meter_size_inches": meter.meter_size_inches,
                "status": meter.status, "condition": meter.condition,
                "service_address_id": meter.service_address_id, "route_code": meter.route_code,
                "endpoint_type": meter.endpoint_type, "install_date": meter.install_date,
                "last_reading_date": meter.last_reading_date,
                "last_reading_value": meter.last_reading_value,
                "next_test_due_date": meter.next_test_due_date,
            })
        total = len(rows)
        return {"total": total, "limit": limit, "offset": offset, "items": rows[offset:offset + limit]}

    @tool
    def get_meter(self, meter_id: Optional[str] = None) -> dict:
        """Read back one meter with its endpoint, installation history, reads, tests and test-due
        deadline.

        Args:
            meter_id: Meter id from an address or meter list.

        Returns:
            Dictionary with the meter aggregate.
        """
        meter = self.config.meters.get(meter_id or "")
        if meter is None:
            return self._err("METER_NOT_FOUND", "No meter with that id.", 404)
        data = meter.model_dump()
        device = self.config.endpoints.get(meter.endpoint_id or "")
        data["endpoint"] = device.model_dump() if device else None
        records = sorted([i for i in self.config.installation_records.values()
                          if i.meter_id == meter.meter_id],
                         key=lambda i: (i.effective_date, i.installation_id), reverse=True)
        data["current_installation"] = records[0].model_dump() if records else None
        data["installation_history"] = [i.model_dump() for i in records[1:6]]
        reads = sorted([r for r in self.config.meter_reads.values() if r.meter_id == meter.meter_id],
                       key=lambda r: (r.read_date, r.read_id), reverse=True)[:12]
        data["recent_reads"] = [r.model_dump() for r in reads]
        tests = sorted([t for t in self.config.meter_tests.values() if t.meter_id == meter.meter_id],
                       key=lambda t: (t.test_date, t.test_id), reverse=True)
        data["tests"] = [t.model_dump() for t in tests]
        data["deadlines"] = [self._deadline_row(r) for r in self._collect_deadlines()
                             if r["subject_type"] == "meter" and r["subject_id"] == meter.meter_id]
        return data

    @tool
    def add_meter_to_inventory(self, serial_number: Optional[str] = None,
                               manufacturer: Optional[str] = None, model: Optional[str] = None,
                               meter_type: Optional[str] = None,
                               meter_size_inches: Optional[float] = None,
                               register_units: str = "gallons", register_digits: int = 6,
                               multiplier: float = 1.0, purchase_date: Optional[str] = None,
                               purchase_cost_usd: Optional[float] = None, initial_reading: float = 0.0,
                               test_certificate_number: Optional[str] = None,
                               notes: Optional[str] = None) -> dict:
        """Receive a new meter into the shop so a swap or installation order can fit it.

        Args:
            serial_number: Manufacturer serial, must be unique.
            manufacturer: Manufacturer from meter_models.
            model: Model from meter_models.
            meter_type: Meter type code.
            meter_size_inches: Meter size in inches.
            register_units: Register unit (gallons, cubic_feet, cubic_meters).
            register_digits: Rollover digits, 5 to 9.
            multiplier: Register-to-unit multiplier, greater than zero.
            purchase_date: Capital purchase date (default today).
            purchase_cost_usd: Capital cost.
            initial_reading: Starting register value.
            test_certificate_number: New-meter acceptance certificate.
            notes: Free text.

        Returns:
            Dictionary with the created meter, or an error envelope.
        """
        if not serial_number:
            return self._invalid("serial_number", "serial_number is required")
        for existing in self.config.meters.values():
            if existing.serial_number == serial_number:
                return self._err("DUPLICATE_SERIAL_NUMBER",
                                 "A meter with that serial number already exists.", 409,
                                 [{"field": "serial_number",
                                   "issue": f"{serial_number} is bound to {existing.meter_id}."}])
        if meter_type not in METER_TYPES:
            return self._invalid("meter_type", f"'{meter_type}' is not a valid meter_type.",
                                 "reference_data.meter_types")
        if meter_size_inches is None or float(meter_size_inches) <= 0:
            return self._invalid("meter_size_inches", "meter_size_inches must be greater than zero")
        if register_units not in ("gallons", "cubic_feet", "cubic_meters"):
            return self._invalid("register_units", "register_units must be gallons, cubic_feet or cubic_meters")
        if not isinstance(register_digits, int) or register_digits < 5 or register_digits > 9:
            return self._invalid("register_digits", "register_digits must be an integer between 5 and 9")
        if multiplier is None or float(multiplier) <= 0:
            return self._invalid("multiplier", "multiplier must be greater than zero")
        if initial_reading is None or float(initial_reading) < 0:
            return self._invalid("initial_reading", "initial_reading must be zero or greater")
        if purchase_cost_usd is not None and float(purchase_cost_usd) < 0:
            return self._invalid("purchase_cost_usd", "purchase_cost_usd must be zero or greater")
        bought = _parse_date(purchase_date) if purchase_date else self._today()
        if bought is None:
            return self._invalid("purchase_date", "purchase_date must be an ISO-8601 date")
        if bought > self._today():
            return self._invalid("purchase_date", "purchase_date may not be in the future")

        interval = self._test_interval_years(float(meter_size_inches))
        next_due = _add_months(bought, interval * 12)
        meter_id = self._alloc("meter_seq", "MTR-", 7, set(self.config.meters.keys()))
        meter = Meter(
            meter_id=meter_id, serial_number=serial_number, manufacturer=manufacturer or "",
            model=model or "", meter_type=meter_type, meter_size_inches=float(meter_size_inches),
            register_units=register_units, register_digits=register_digits,
            multiplier=float(multiplier), install_reading=float(initial_reading),
            status="in_stock_new", condition="new", last_test_date=bought.isoformat(),
            next_test_due_date=next_due.isoformat(), test_interval_years=interval,
            purchase_date=bought.isoformat(),
            purchase_cost_usd=float(purchase_cost_usd) if purchase_cost_usd is not None else 0.0,
            notes=notes or "", created_at=self._now_str(), updated_at=self._now_str())
        self.config.meters[meter_id] = meter
        if test_certificate_number:
            test_id = self._alloc("test_seq", f"MT-{self._today().year}-", 6,
                                  set(self.config.meter_tests.keys()))
            self.config.meter_tests[test_id] = MeterTest(
                test_id=test_id, meter_id=meter_id, test_date=bought.isoformat(),
                test_type="bench", test_reason="new_meter_acceptance", result="passed",
                disposition="pending_replacement", tolerance_percent=self._tolerance(float(meter_size_inches)),
                certificate_number=test_certificate_number, tested_by="meter_shop_bench",
                notes="New-meter acceptance test recorded with the shop receipt.")
            self._event("meter", meter_id, "test_recorded", self._now_str(),
                        actor_id="meter_shop_bench", notes="New meter received into inventory.",
                        meter_id=meter_id)
        return meter.model_dump()

    def _test_interval_years(self, size: float) -> int:
        table = self._policy().meter_test_interval_years
        key = f"{size:g}"
        if key in table:
            return int(table[key])
        for candidate in sorted(table, key=lambda k: float(k)):
            if abs(float(candidate) - size) < 1e-9:
                return int(table[candidate])
        return 10

    def _tolerance(self, size: float) -> float:
        base = float(self._policy().meter_accuracy_tolerance_percent)
        return 2.0 if size >= 2 else base

    # ------------------------------------------------------------------ read cycles

    @tool
    def list_meter_routes(self, cycle_code: Optional[str] = None, frequency_months: Optional[int] = None,
                          status: Optional[str] = None, crew_id: Optional[str] = None,
                          next_read_before: Optional[str] = None, limit: int = 25, offset: int = 0) -> dict:
        """List read routes with their cycle and next-read view.

        Args:
            cycle_code: Filter by billing cycle code.
            frequency_months: Filter by read frequency.
            status: Filter by route status.
            crew_id: Filter by default crew.
            next_read_before: Only routes due on or before this date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary page envelope with route rows.
        """
        if limit is None or limit < 1 or offset is None or offset < 0:
            return self._invalid("limit", "limit must be >= 1 and offset >= 0")
        bound = _parse_date(next_read_before) if next_read_before is not None else None
        if next_read_before is not None and bound is None:
            return self._invalid("next_read_before", "next_read_before must be an ISO-8601 date")
        rows = []
        for route in sorted(self.config.routes.values(), key=lambda r: r.route_code):
            if cycle_code and route.cycle_code != cycle_code:
                continue
            if frequency_months is not None and route.frequency_months != frequency_months:
                continue
            if status and route.status != status:
                continue
            if crew_id and route.assigned_crew_id != crew_id:
                continue
            due = _parse_date(route.next_scheduled_read_date)
            if bound is not None:
                if due is None or due > bound:
                    continue
            row = route.model_dump()
            row["reads_per_year"] = max(1, 12 // max(1, route.frequency_months))
            row["active_meter_count"] = len(self._route_meter_ids(route.route_code))
            rows.append(row)
        total = len(rows)
        return {"total": total, "limit": limit, "offset": offset, "items": rows[offset:offset + limit]}

    @tool
    def schedule_read_cycle(self, route_code: Optional[str] = None,
                            scheduled_read_date: Optional[str] = None, read_window_days: int = 5,
                            period_start: Optional[str] = None,
                            assigned_crew_id: Optional[str] = None) -> dict:
        """Open a route x period read cycle so its read-window and export clocks start.

        Args:
            route_code: Route to read.
            scheduled_read_date: Planned read day (defaults to the route cursor).
            read_window_days: Number of days the read window stays open.
            period_start: Service period start (defaults to the scheduled read date).
            assigned_crew_id: Crew for the cycle (defaults to the route crew).

        Returns:
            Dictionary with the created cycle, or an error envelope.
        """
        route = None
        for candidate in self.config.routes.values():
            if candidate.route_code == (route_code or ""):
                route = candidate
                break
        if route is None:
            return self._err("NOT_FOUND", "No meter route with that route code.", 404,
                             [{"field": "route_code", "issue": f"'{route_code}' is not a known route."}])
        if route.status != "active":
            return self._err("ROUTE_SUSPENDED", "A suspended or retired route cannot be scheduled.", 409,
                             [{"field": "route_code", "issue": f"{route.route_code} is {route.status}.",
                               "rule": "MeterRoute.status"}])
        if read_window_days is None or read_window_days < 1:
            return self._invalid("read_window_days", "read_window_days must be >= 1")
        scheduled = _parse_date(scheduled_read_date) if scheduled_read_date is not None else \
            _parse_date(route.next_scheduled_read_date)
        if scheduled is None:
            return self._invalid("scheduled_read_date", "scheduled_read_date must be an ISO-8601 date")
        if not self._is_business_day(scheduled):
            return self._err("NOT_A_BUSINESS_DAY",
                             "A read cycle must start on a working business day.", 409,
                             [{"field": "scheduled_read_date",
                               "issue": f"{scheduled.isoformat()} is a weekend day or a utility holiday.",
                               "rule": "holiday_calendar"}])
        open_cycle = self._open_cycle_for_route(route.route_code)
        if open_cycle is not None:
            return self._err("CYCLE_OVERLAP_EXISTS", "An open cycle already exists for this route.", 409,
                             [{"field": "route_code",
                               "issue": f"{open_cycle.cycle_id} is not yet exported.",
                               "rule": "R5 cycle lifecycle"}])
        meter_ids = self._route_meter_ids(route.route_code)
        if not meter_ids:
            return self._err("NO_ACTIVE_METERS_ON_ROUTE",
                             "The route has no in-service meters to read.", 409,
                             [{"field": "route_code",
                               "issue": f"{route.route_code} has no in-service meters."}])
        period_begin = _parse_date(period_start) if period_start is not None else scheduled
        if period_begin is None:
            return self._invalid("period_start", "period_start must be an ISO-8601 date")
        period_close = _add_months(period_begin, route.frequency_months) - timedelta(days=1)
        label_month = _add_months(period_begin.replace(day=1), 1)
        period_label = f"{period_begin.strftime('%Y-%m')}/{label_month.strftime('%m')}"
        window_end = scheduled + timedelta(days=read_window_days - 1)
        export_due = self._next_business_day(window_end + timedelta(days=self._policy().read_export_deadline_days))
        base_id = f"RC-{scheduled.strftime('%Y-%m')}-{route.route_code}"
        cycle_id = base_id
        suffix = 2
        while cycle_id in self.config.read_cycles:
            cycle_id = f"{base_id}-{suffix}"
            suffix += 1
        crew = assigned_crew_id or route.assigned_crew_id
        cycle = ReadCycle(
            cycle_id=cycle_id, route_id=route.route_id, route_code=route.route_code,
            cycle_code=route.cycle_code, period_label=period_label,
            period_start=period_begin.isoformat(), period_end=period_close.isoformat(),
            scheduled_read_date=scheduled.isoformat(), read_window_start=scheduled.isoformat(),
            read_window_end=window_end.isoformat(), export_due_date=export_due.isoformat(),
            status="scheduled", reads_expected=len(meter_ids), reads_received=0, reads_estimated=0,
            exception_count=0, unresolved_exception_count=0)
        self.config.read_cycles[cycle_id] = cycle
        self._event("read_cycle", cycle_id, "cycle_scheduled", self._now_str(),
                    notes=f"Cycle opened for {route.route_code} on {scheduled.isoformat()}.")
        data = cycle.model_dump()
        data["assigned_crew_id"] = crew
        data["created_at"] = self._now_str()
        return data

    @tool
    def get_read_cycle(self, cycle_id: Optional[str] = None) -> dict:
        """Return read-cycle progress and export readiness.

        Args:
            cycle_id: Cycle id.

        Returns:
            Dictionary with progress counts, the exception summary and exportability.
        """
        cycle = self.config.read_cycles.get(cycle_id or "")
        if cycle is None:
            return self._err("READ_CYCLE_NOT_FOUND", "No read cycle with that id.", 404)
        data = cycle.model_dump()
        if cycle.status == "exported":
            data["exception_summary"] = []
            data["exportable"] = False
            data["blocking_reasons"] = ["already exported to billing"]
            data["blocking_subjects"] = {"read_ids": [], "missing_meter_ids": []}
            return data
        stats = self._cycle_stats(cycle)
        data.update({k: v for k, v in stats.items()
                     if k not in ("unresolved_read_ids", "missing_meter_ids", "no_read_ids")})
        data["blocking_subjects"] = {"read_ids": stats["unresolved_read_ids"] + stats["no_read_ids"],
                                     "missing_meter_ids": stats["missing_meter_ids"]}
        return data

    @tool
    def list_meter_reads(self, cycle_id: Optional[str] = None, route_code: Optional[str] = None,
                         service_address_id: Optional[str] = None, meter_id: Optional[str] = None,
                         read_type: Optional[str] = None, status: Optional[str] = None,
                         exception_code: Optional[str] = None, read_date_from: Optional[str] = None,
                         read_date_to: Optional[str] = None, limit: int = 25, offset: int = 0) -> dict:
        """List meter reads: the read worklist and audit trail.

        Args:
            cycle_id: Filter by read cycle.
            route_code: Filter by route.
            service_address_id: Filter by premise.
            meter_id: Filter by meter.
            read_type: Filter by read type.
            status: Filter by read status.
            exception_code: Filter by exception code.
            read_date_from: Range start.
            read_date_to: Range end.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary page envelope with read rows.
        """
        if limit is None or limit < 1 or offset is None or offset < 0:
            return self._invalid("limit", "limit must be >= 1 and offset >= 0")
        start = _parse_date(read_date_from) if read_date_from is not None else None
        end = _parse_date(read_date_to) if read_date_to is not None else None
        if read_date_from is not None and start is None:
            return self._invalid("read_date_from", "read_date_from must be an ISO-8601 date")
        if read_date_to is not None and end is None:
            return self._invalid("read_date_to", "read_date_to must be an ISO-8601 date")
        rows = []
        for read in sorted(self.config.meter_reads.values(), key=lambda r: (r.read_date, r.read_id)):
            if cycle_id and read.cycle_id != cycle_id:
                continue
            if route_code and read.route_code != route_code:
                continue
            if service_address_id and read.service_address_id != service_address_id:
                continue
            if meter_id and read.meter_id != meter_id:
                continue
            if read_type and read.read_type != read_type:
                continue
            if status and read.status != status:
                continue
            if exception_code and exception_code not in read.exception_codes:
                continue
            if start is not None and (_parse_date(read.read_date) or date.min) < start:
                continue
            if end is not None and (_parse_date(read.read_date) or date.max) > end:
                continue
            rows.append(read.model_dump())
        total = len(rows)
        return {"total": total, "limit": limit, "offset": offset, "cycle_id": cycle_id,
                "items": rows[offset:offset + limit]}

    @tool
    def record_meter_read(self, cycle_id: Optional[str] = None, meter_id: Optional[str] = None,
                          read_date: Optional[str] = None, register_reading: Optional[float] = None,
                          read_source: str = "ami_network", read_type: str = "actual",
                          service_order_id: Optional[str] = None, notes: Optional[str] = None,
                          readings: Optional[List[dict]] = None) -> dict:
        """Record a screened consumption read for a cycle, singly or as an AMI head-end batch.

        Args:
            cycle_id: Cycle the read belongs to.
            meter_id: Meter read, for the single-read form.
            read_date: Date the value was taken.
            register_reading: Odometer value.
            read_source: Acquisition channel.
            read_type: Nature of the read.
            service_order_id: Order that produced a special read.
            notes: Free text.
            readings: Batch of meter_id, register_reading, read_date, read_source and read_type.

        Returns:
            Dictionary with the recorded read (or reads) and the updated cycle progress.
        """
        if read_source not in READ_SOURCES:
            return self._invalid("read_source",
                                 f"'{read_source}' is not a valid read_source. "
                                 f"Valid values: {', '.join(READ_SOURCES)}.",
                                 "reference_data.read_sources")
        if read_type not in READ_TYPES:
            return self._invalid("read_type",
                                 f"'{read_type}' is not a valid read_type. "
                                 f"Valid values: {', '.join(READ_TYPES)}.",
                                 "reference_data.read_types")
        cycle = None
        if cycle_id:
            cycle = self.config.read_cycles.get(cycle_id)
            if cycle is None:
                return self._err("READ_CYCLE_NOT_FOUND", "No read cycle with that id.", 404)
            if cycle.status == "exported":
                return self._err("READ_CYCLE_EXPORTED",
                                 "The cycle has been exported to billing and is immutable.", 409,
                                 [{"field": "cycle_id",
                                   "issue": f"{cycle.cycle_id} was exported at {cycle.exported_at}.",
                                   "rule": "R5 export freeze"}])

        if readings:
            if not isinstance(readings, list) or not readings:
                return self._invalid("readings", "readings must be a non-empty list")
            if cycle is None:
                return self._invalid("cycle_id", "cycle_id is required for a head-end batch import")
            planned = []
            pending: Dict[str, Tuple[float, str]] = {}
            seen: Dict[str, int] = {}
            for index, entry in enumerate(readings):
                if not isinstance(entry, dict):
                    return self._invalid("readings", f"entry {index} must be an object")
                entry_meter_id = entry.get("meter_id")
                entry_value = entry.get("register_reading")
                entry_date = _parse_date(entry.get("read_date"))
                entry_source = entry.get("read_source") or read_source
                entry_type = entry.get("read_type") or read_type
                if not entry_meter_id:
                    return self._invalid("readings", f"entry {index} is missing meter_id")
                if entry_value is None or float(entry_value) < 0:
                    return self._invalid("readings",
                                         f"entry {index} register_reading must be zero or greater")
                if entry_date is None:
                    return self._invalid("readings",
                                         f"entry {index} read_date must be an ISO-8601 date")
                if entry_source not in READ_SOURCES:
                    return self._invalid(
                        "readings",
                        f"entry {index} read_source '{entry_source}' is not a valid read_source. "
                        f"Valid values: {', '.join(READ_SOURCES)}.",
                        "reference_data.read_sources")
                if entry_type not in READ_TYPES:
                    return self._invalid(
                        "readings",
                        f"entry {index} read_type '{entry_type}' is not a valid read_type. "
                        f"Valid values: {', '.join(READ_TYPES)}.",
                        "reference_data.read_types")
                meter = self.config.meters.get(entry_meter_id)
                if meter is None:
                    return self._err("METER_NOT_FOUND", f"No meter {entry_meter_id}.", 404)
                if meter.status != "in_service":
                    return self._err("METER_NOT_IN_SERVICE",
                                     f"Meter {entry_meter_id} is {meter.status}, not in service.", 409)
                if seen.get(entry_meter_id, 0) > 0:
                    return self._err("DUPLICATE_READ",
                                     f"Meter {entry_meter_id} appears twice in this batch.", 409)
                if self._duplicate_read(cycle, entry_meter_id):
                    return self._err("DUPLICATE_READ",
                                     f"Meter {entry_meter_id} already has a read in {cycle.cycle_id}.",
                                     409)
                seen[entry_meter_id] = 1
                address = self.config.service_addresses.get(meter.service_address_id or "")
                if entry_meter_id in pending:
                    prior_value, prior_date = pending[entry_meter_id]
                else:
                    prior_value, prior_date = self._read_prior(meter)
                fields, error = self._compute_read(meter, address, cycle, entry_date,
                                                   float(entry_value), entry_source, entry_type,
                                                   prior_value, prior_date)
                if error is not None:
                    return error
                pending[entry_meter_id] = (float(entry_value), entry_date.isoformat())
                planned.append((meter, address, fields))
            results = []
            for meter, address, fields in planned:
                read = self._commit_read(meter, address, cycle, fields,
                                         service_order_id=service_order_id or "", notes=notes or "")
                results.append(read.model_dump())
            self._resolve_cycle_after_change(cycle)
            stats = self._cycle_stats(cycle)
            return {"cycle_id": cycle.cycle_id, "read_count": len(results),
                    "reads_received": stats["reads_received"], "reads_expected": stats["reads_expected"],
                    "unresolved_exception_count": stats["unresolved_exception_count"],
                    "reads": results}

        if not meter_id:
            return self._invalid("meter_id", "meter_id or a readings batch is required")
        if register_reading is None or float(register_reading) < 0:
            return self._invalid("register_reading", "register_reading must be zero or greater")
        parsed_date = _parse_date(read_date)
        if parsed_date is None:
            return self._invalid("read_date", "read_date must be an ISO-8601 date")
        if register_reading and float(register_reading) >= 10 ** 9:
            return self._invalid("register_reading", "register_reading exceeds any supported register")
        meter = self.config.meters.get(meter_id)
        if meter is None:
            return self._err("METER_NOT_FOUND", "No meter with that id.", 404)
        if meter.status != "in_service" and not service_order_id:
            return self._err("METER_NOT_IN_SERVICE",
                             f"Meter {meter_id} is {meter.status}, not in service.", 409,
                             [{"field": "meter_id", "issue": f"status is {meter.status}."}])
        if cycle is None and meter.route_code:
            cycle = self._open_cycle_for_route(meter.route_code)
        address = self.config.service_addresses.get(meter.service_address_id or "")
        if cycle is not None and not service_order_id and self._duplicate_read(cycle, meter_id):
            return self._err("DUPLICATE_READ",
                             f"Meter {meter_id} already has a read in {cycle.cycle_id}.", 409,
                             [{"field": "meter_id",
                               "issue": f"a pending read already exists for cycle {cycle.cycle_id}; "
                                        f"use amend_meter_read to correct it."}])
        prior_value, prior_date = self._read_prior(meter)
        fields, error = self._compute_read(meter, address, cycle, parsed_date, float(register_reading),
                                           read_source, read_type, prior_value, prior_date)
        if error is not None:
            return error
        read = self._commit_read(meter, address, cycle, fields, service_order_id=service_order_id or "",
                                 notes=notes or "")
        result = read.model_dump()
        if cycle is not None:
            stats = self._cycle_stats(cycle)
            result["cycle"] = {
                "cycle_id": cycle.cycle_id, "status": cycle.status,
                "reads_received": stats["reads_received"], "reads_expected": stats["reads_expected"],
                "unresolved_exception_count": stats["unresolved_exception_count"],
            }
        return result

    def _duplicate_read(self, cycle: ReadCycle, meter_id: str) -> bool:
        return any(r.cycle_id == cycle.cycle_id and r.meter_id == meter_id
                   and r.status not in ("superseded", "rejected")
                   for r in self.config.meter_reads.values())

    @tool
    def amend_meter_read(self, read_id: Optional[str] = None, register_reading: Optional[float] = None,
                         read_date: Optional[str] = None, read_type: Optional[str] = None,
                         reason: Optional[str] = None) -> dict:
        """Correct a reading before export by superseding it and recording the replacement.

        Args:
            read_id: Read to correct.
            register_reading: Corrected odometer value.
            read_date: Corrected read date.
            read_type: Corrected read type.
            reason: Why the read is superseded.

        Returns:
            Dictionary with the replacement read and cycle progress, or an error envelope.
        """
        read = self.config.meter_reads.get(read_id or "")
        if read is None:
            return self._err("READ_NOT_FOUND", "No meter read with that id.", 404)
        cycle = self.config.read_cycles.get(read.cycle_id)
        if cycle is not None and cycle.status == "exported":
            return self._err("READ_CYCLE_EXPORTED",
                             "Reads are immutable after the cycle is exported.", 409,
                             [{"field": "cycle_id",
                               "issue": f"{cycle.cycle_id} already exported at {cycle.exported_at}.",
                               "rule": "R5 export freeze"}])
        if read.status in ("superseded", "rejected"):
            return self._err("ALREADY_RESOLVED", "This read has already been superseded.", 409)
        if register_reading is None or float(register_reading) < 0:
            return self._invalid("register_reading", "register_reading must be zero or greater")
        parsed_date = _parse_date(read_date) if read_date is not None else _parse_date(read.read_date)
        if parsed_date is None:
            return self._invalid("read_date", "read_date must be an ISO-8601 date")
        new_type = read_type or read.read_type
        if new_type not in READ_TYPES:
            return self._invalid("read_type",
                                 f"'{new_type}' is not a valid read_type. "
                                 f"Valid values: {', '.join(READ_TYPES)}.",
                                 "reference_data.read_types")
        meter = self.config.meters.get(read.meter_id)
        if meter is None:
            return self._err("METER_NOT_FOUND", "The read references a meter that is not present.", 404)
        address = self.config.service_addresses.get(read.service_address_id or "")
        prior_value, prior_date = self._read_prior(meter, exclude={read.read_id})
        fields, error = self._compute_read(meter, address, cycle, parsed_date, float(register_reading),
                                           read.read_source, new_type, prior_value, prior_date)
        if error is not None:
            return error
        replacement = self._commit_read(meter, address, cycle, fields,
                                        service_order_id=read.service_order_id,
                                        notes=reason or f"Amendment of {read.read_id}")
        read.status = "superseded"
        read.superseded_by_read_id = replacement.read_id
        read.updated_at = self._now_str()
        self._event("meter_read", replacement.read_id, "read_amended", self._now_str(),
                    notes=reason or f"Supersedes {read.read_id}", meter_id=read.meter_id)
        if cycle is not None:
            self._resolve_cycle_after_change(cycle)
            stats = self._cycle_stats(cycle)
            return {"read_id": replacement.read_id, "superseded_by_read_id": "",
                    "supersedes_read_id": read.read_id,
                    "register_reading": replacement.register_reading,
                    "consumption_units": replacement.consumption_units,
                    "consumption_billing_units": replacement.consumption_billing_units,
                    "exception_codes": list(replacement.exception_codes),
                    "status": replacement.status,
                    "cycle": {"cycle_id": cycle.cycle_id, "status": cycle.status,
                              "unresolved_exception_count": stats["unresolved_exception_count"]}}
        return {"read_id": replacement.read_id, "supersedes_read_id": read.read_id,
                "register_reading": replacement.register_reading,
                "consumption_units": replacement.consumption_units,
                "exception_codes": list(replacement.exception_codes),
                "status": replacement.status, "cycle": None}

    @tool
    def resolve_read_exception(self, read_id: Optional[str] = None, resolution: Optional[str] = None,
                               notes: Optional[str] = None) -> dict:
        """Resolve a flagged read by accepting it, estimating it, or ordering a re-read.

        Args:
            read_id: Read to resolve.
            resolution: accept, estimate or create_reread_order.
            notes: Justification for the resolution.

        Returns:
            Dictionary with the resolved read and cycle progress, or an error envelope.
        """
        read = self.config.meter_reads.get(read_id or "")
        if read is None:
            return self._err("READ_NOT_FOUND", "No meter read with that id.", 404)
        cycle = self.config.read_cycles.get(read.cycle_id)
        if cycle is not None and cycle.status == "exported":
            return self._err("READ_CYCLE_EXPORTED",
                             "Reads are immutable after the cycle is exported.", 409,
                             [{"field": "cycle_id",
                               "issue": f"{cycle.cycle_id} already exported at {cycle.exported_at}.",
                               "rule": "R5 export freeze"}])
        if not read.exception_codes or read.status in ("validated", "exported", "superseded", "rejected"):
            return self._err("ALREADY_RESOLVED", "This read exception has already been resolved.", 409)
        if resolution not in ("accept", "estimate", "create_reread_order"):
            return self._invalid("resolution", "resolution must be accept, estimate or create_reread_order")
        # A no_read placeholder carries no value, so it cannot be accepted as a valid read.
        if resolution == "accept" and read.read_type == "no_read":
            return self._err("NO_READ_NOT_ACCEPTABLE",
                             "A no_read placeholder has no usable value; it cannot be accepted.", 409,
                             [{"field": "resolution",
                               "issue": f"{read.read_id} is a no_read; estimate it, order a re-read or "
                                        f"amend it with an actual value.", "rule": "R5 export gate"}])
        if resolution == "create_reread_order":
            meter = self.config.meters.get(read.meter_id)
            if meter is None or not meter.service_address_id:
                return self._err("METER_NOT_FOUND", "The read references a meter with no premise.", 404)
            ok, created = self._create_order(
                order_type="reread", service_address_id=meter.service_address_id,
                priority="urgent", source="field_discovery",
                description=f"Re-read requested to resolve {read.read_id} "
                            f"({', '.join(read.exception_codes)}).",
                meter_id=meter.meter_id, related_order_id="",
                created_by="operator.field")
            if not ok:
                return created
            read.status = "rejected"
            read.resolution = "create_reread_order"
            read.resolved_by = "operator.field"
            read.resolution_notes = notes or ""
            read.service_order_id = created["service_order_id"]
            read.updated_at = self._now_str()
            self._event("meter_read", read.read_id, "read_exception_resolved", self._now_str(),
                        notes=notes or "re-read ordered", meter_id=read.meter_id,
                        service_order_id=created["service_order_id"])
            result = {"read_id": read.read_id, "status": read.status, "read_type": read.read_type,
                      "resolved_by": "operator.field", "resolution_notes": notes or "",
                      "service_order": created}
            if cycle is not None:
                self._resolve_cycle_after_change(cycle)
                result["cycle"] = {"cycle_id": cycle.cycle_id, "status": cycle.status,
                                   "unresolved_exception_count": cycle.unresolved_exception_count}
            return result
        read.status = "validated"
        read.resolution = resolution
        read.resolved_by = "operator.field"
        read.resolution_notes = notes or ""
        if resolution == "estimate":
            read.read_type = "estimated"
            read.notes = (read.notes + " | estimated").strip(" |")
        read.updated_at = self._now_str()
        self._event("meter_read", read.read_id, "read_exception_resolved", self._now_str(),
                    notes=notes or resolution, meter_id=read.meter_id)
        result = {"read_id": read.read_id, "status": read.status, "read_type": read.read_type,
                  "resolved_by": "operator.field", "resolution_notes": notes or "",
                  "service_order": None}
        if cycle is not None:
            self._resolve_cycle_after_change(cycle)
            result["cycle"] = {"cycle_id": cycle.cycle_id, "status": cycle.status,
                               "unresolved_exception_count": cycle.unresolved_exception_count}
        return result

    @tool
    def export_read_cycle(self, cycle_id: Optional[str] = None, export_date: Optional[str] = None) -> dict:
        """Validate the batch, lock every read, hand it to billing and roll the route cursor.

        Args:
            cycle_id: Cycle to export.
            export_date: Export date (defaults to the desk date).

        Returns:
            Dictionary with the exported cycle summary, or an error envelope.
        """
        cycle = self.config.read_cycles.get(cycle_id or "")
        if cycle is None:
            return self._err("READ_CYCLE_NOT_FOUND", "No read cycle with that id.", 404)
        if cycle.status == "exported":
            return self._err("ALREADY_EXPORTED", "That cycle has already been exported.", 409,
                             [{"field": "cycle_id",
                               "issue": f"exported at {cycle.exported_at}."}])
        parsed_export = _parse_date(export_date) if export_date is not None else self._today()
        if parsed_export is None:
            return self._invalid("export_date", "export_date must be an ISO-8601 date")
        stats = self._cycle_stats(cycle)
        if not stats["exportable"]:
            details = []
            if stats["unresolved_exception_count"]:
                details.append({"field": "unresolved_exception_count",
                                "issue": f"{stats['unresolved_exception_count']} reads still carry "
                                         f"unresolved exceptions.", "rule": "R5 export gate"})
            if stats["no_read_ids"]:
                details.append({"field": "read_type",
                                "issue": f"{len(stats['no_read_ids'])} reads are no_read placeholders "
                                         f"with no billable value.", "rule": "R5 export gate"})
            if stats["missing_meter_ids"]:
                details.append({"field": "reads_received",
                                "issue": f"{stats['reads_received']} of {stats['reads_expected']} "
                                         f"expected reads received; "
                                         f"{len(stats['missing_meter_ids'])} meters have neither a read "
                                         f"nor an accepted estimate.", "rule": "R5 export gate"})
            return self._err("READ_CYCLE_NOT_EXPORTABLE",
                             "The read cycle cannot be exported while reads are unresolved or missing.",
                             409, details,
                             blocking_subjects={"read_ids": stats["unresolved_read_ids"] + stats["no_read_ids"],
                                                "missing_meter_ids": stats["missing_meter_ids"]})
        counted = self._counted_reads(cycle.cycle_id)
        for read in counted:
            read.status = "exported"
            read.updated_at = self._now_str()
        cycle.status = "exported"
        cycle.reads_received = stats["reads_received"]
        cycle.reads_estimated = stats["reads_estimated"]
        cycle.exception_count = stats["exception_count"]
        cycle.unresolved_exception_count = 0
        cycle.exported_at = self._now_str()
        cycle.closed_at = self._now_str()
        cycle.billing_batch_reference = f"BR-{parsed_export.strftime('%Y-%m')}-{cycle.cycle_code}-{cycle.route_code}"
        route = None
        for candidate in self.config.routes.values():
            if candidate.route_code == cycle.route_code:
                route = candidate
                break
        next_date = ""
        next_cycle_id = ""
        if route is not None:
            route.last_read_date = cycle.scheduled_read_date
            advanced = _add_months(_parse_date(cycle.scheduled_read_date) or parsed_export,
                                   route.frequency_months)
            advanced = self._next_business_day(advanced)
            route.next_scheduled_read_date = advanced.isoformat()
            next_date = route.next_scheduled_read_date
            next_cycle_id = f"RC-{advanced.strftime('%Y-%m')}-{route.route_code}"
        self._event("read_cycle", cycle.cycle_id, "cycle_exported", self._now_str(),
                    notes=f"Batch {cycle.billing_batch_reference} handed to billing.")
        return {
            "cycle_id": cycle.cycle_id, "route_code": cycle.route_code, "status": cycle.status,
            "reads_expected": cycle.reads_expected, "reads_received": cycle.reads_received,
            "reads_estimated": cycle.reads_estimated, "exception_count": cycle.exception_count,
            "unresolved_exception_count": 0, "exported_at": cycle.exported_at,
            "billing_batch_reference": cycle.billing_batch_reference,
            "route_next_scheduled_read_date": next_date, "next_cycle_id": next_cycle_id,
        }

    # ------------------------------------------------------------------ alerts

    @tool
    def list_consumption_alerts(self, alert_type: Optional[str] = None, status: Optional[str] = None,
                                severity: Optional[str] = None, meter_id: Optional[str] = None,
                                service_address_id: Optional[str] = None,
                                detected_from: Optional[str] = None, detected_to: Optional[str] = None,
                                limit: int = 25, offset: int = 0) -> dict:
        """List the inbound AMI/analysis alert queue.

        Args:
            alert_type: Filter by alert type.
            status: Filter by alert status.
            severity: Filter by severity.
            meter_id: Filter by meter.
            service_address_id: Filter by premise.
            detected_from: Range start.
            detected_to: Range end.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary page envelope with alert rows.
        """
        if limit is None or limit < 1 or offset is None or offset < 0:
            return self._invalid("limit", "limit must be >= 1 and offset >= 0")
        start = _parse_date(detected_from) if detected_from is not None else None
        end = _parse_date(detected_to) if detected_to is not None else None
        if detected_from is not None and start is None:
            return self._invalid("detected_from", "detected_from must be an ISO-8601 date")
        if detected_to is not None and end is None:
            return self._invalid("detected_to", "detected_to must be an ISO-8601 date")
        rows = []
        for alert in sorted(self.config.alerts.values(), key=lambda a: (a.detected_at, a.alert_id)):
            if alert_type and alert.alert_type != alert_type:
                continue
            if status and alert.status != status:
                continue
            if severity and alert.severity != severity:
                continue
            if meter_id and alert.meter_id != meter_id:
                continue
            if service_address_id and alert.service_address_id != service_address_id:
                continue
            when = _parse_date(alert.detected_at) or date.min
            if start is not None and when < start:
                continue
            if end is not None and when > end:
                continue
            rows.append(alert.model_dump())
        total = len(rows)
        return {"total": total, "limit": limit, "offset": offset, "items": rows[offset:offset + limit]}

    @tool
    def resolve_consumption_alert(self, alert_id: Optional[str] = None, resolution: Optional[str] = None,
                                  order_type: str = "leak_investigation", priority: Optional[str] = None,
                                  resolution_code: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Act on an inbound signal: mint and link the field order it requires, or close it.

        Args:
            alert_id: Alert to act on.
            resolution: create_service_order, dismiss or resolve_at_meter.
            order_type: Order type to mint when creating an order.
            priority: Priority for the minted order.
            resolution_code: Reason code from alert_resolution_codes.
            notes: Free text.

        Returns:
            Dictionary with the updated alert, or an error envelope.
        """
        alert = self.config.alerts.get(alert_id or "")
        if alert is None:
            return self._err("ALERT_NOT_FOUND", "No consumption alert with that id.", 404)
        if alert.status in ("resolved", "dismissed", "order_created"):
            return self._err("ALERT_ALREADY_RESOLVED", "That alert has already been acted on.", 409)
        if resolution not in ("create_service_order", "dismiss", "resolve_at_meter"):
            return self._invalid("resolution",
                                 "resolution must be create_service_order, dismiss or resolve_at_meter")
        endpoint_alert = alert.alert_type in ("endpoint_offline", "low_battery")
        if resolution_code and resolution_code not in ALERT_RESOLUTION_CODES:
            return self._invalid("resolution_code",
                                 f"'{resolution_code}' is not a valid alert resolution code.",
                                 "reference_data.alert_resolution_codes")
        if resolution == "create_service_order":
            if endpoint_alert and order_type != "endpoint_swap":
                return self._err("ALERT_NOT_ACTIONABLE",
                                 "An endpoint health alert must become an endpoint_swap order.", 409,
                                 [{"field": "order_type",
                                   "issue": f"{alert.alert_type} must become an endpoint_swap order or be "
                                            f"dismissed.", "rule": "R15 endpoint health"}])
            if not endpoint_alert and order_type == "endpoint_swap":
                return self._err("ALERT_NOT_ACTIONABLE",
                                 "An endpoint_swap order does not address a consumption signal.", 409,
                                 [{"field": "order_type",
                                   "issue": f"{alert.alert_type} needs a consumption or leak order."}])
            ok, created = self._create_order(
                order_type=order_type, service_address_id=alert.service_address_id,
                priority=priority, source="ami_alert",
                description=f"AMI alert {alert.alert_id} ({alert.alert_type}).",
                meter_id=alert.meter_id, created_by="operator.field")
            if not ok:
                return created
            alert.status = "order_created"
            alert.service_order_id = created["service_order_id"]
            alert.resolution_code = resolution_code or ""
            alert.notes = notes or alert.notes
            self._event("consumption_alert", alert.alert_id, "order_resolved" if False else "alert_resolved",
                        self._now_str(), notes=f"Order {created['service_order_id']} created.",
                        service_order_id=created["service_order_id"], meter_id=alert.meter_id)
            return {"alert_id": alert.alert_id, "status": alert.status,
                    "resolution_code": alert.resolution_code,
                    "service_order_id": alert.service_order_id, "service_order": created}
        if endpoint_alert and resolution == "resolve_at_meter":
            return self._err("ALERT_NOT_ACTIONABLE",
                             "This alert type cannot be closed at the meter.", 409,
                             [{"field": "resolution",
                               "issue": f"{alert.alert_type} must become an endpoint_swap order or be "
                                        f"dismissed.", "rule": "R15 endpoint health"}])
        if resolution == "resolve_at_meter" and not resolution_code:
            return self._invalid("resolution_code",
                                 "resolution_code is required when resolving an alert at the meter.")
        alert.status = "resolved" if resolution == "resolve_at_meter" else "dismissed"
        alert.resolution_code = resolution_code or ""
        alert.resolved_at = self._now_str()
        alert.notes = notes or alert.notes
        self._event("consumption_alert", alert.alert_id, "alert_resolved", self._now_str(),
                    notes=notes or alert.status, meter_id=alert.meter_id)
        return {"alert_id": alert.alert_id, "status": alert.status,
                "resolution_code": alert.resolution_code, "service_order_id": "",
                "resolved_at": alert.resolved_at}

    # ------------------------------------------------------------------ crews & orders

    @tool
    def list_crews(self, crew_type: Optional[str] = None, status: Optional[str] = None,
                   capability: Optional[str] = None, work_date: Optional[str] = None,
                   limit: int = 25, offset: int = 0) -> dict:
        """List dispatchable crews with capabilities, capacity and current load.

        Args:
            crew_type: Filter by crew class.
            status: Filter by availability.
            capability: Only crews holding this capability tag.
            work_date: Only crews scheduled to work on this date.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary page envelope with crew rows.
        """
        if limit is None or limit < 1 or offset is None or offset < 0:
            return self._invalid("limit", "limit must be >= 1 and offset >= 0")
        wanted_day = _parse_date(work_date) if work_date is not None else None
        if work_date is not None and wanted_day is None:
            return self._invalid("work_date", "work_date must be an ISO-8601 date")
        rows = []
        for crew in sorted(self.config.crews.values(), key=lambda c: c.crew_id):
            if crew_type and crew.crew_type != crew_type:
                continue
            if status and crew.status != status:
                continue
            if capability and capability not in crew.capability_tags:
                continue
            if wanted_day is not None and WEEKDAY_NAMES[wanted_day.weekday()] not in crew.work_days:
                continue
            row = crew.model_dump()
            row["open_order_count"] = sum(
                1 for o in self.config.service_orders.values()
                if o.assigned_crew_id == crew.crew_id
                and o.status in ("assigned", "dispatched", "on_site"))
            row["scheduled_today_count"] = sum(
                1 for o in self.config.service_orders.values()
                if o.assigned_crew_id == crew.crew_id and o.scheduled_date == self._today().isoformat()
                and o.status in ("assigned", "dispatched", "on_site"))
            rows.append(row)
        total = len(rows)
        return {"total": total, "limit": limit, "offset": offset, "items": rows[offset:offset + limit]}

    def _create_order(self, order_type: str, service_address_id: str, priority: Optional[str] = None,
                      source: str = "field_discovery", description: str = "",
                      requested_date: Optional[str] = None, meter_id: Optional[str] = None,
                      customer_contact_name: str = "", customer_contact_phone: str = "",
                      appointment_type: str = "no_appointment", authorization_reference: str = "",
                      notice_served_date: Optional[str] = None, related_order_id: str = "",
                      created_by: str = "operator.field") -> Tuple[bool, dict]:
        """Shared order minting used by every workflow that opens field work."""
        spec = ORDER_TYPES.get(order_type)
        if spec is None:
            return False, self._invalid("order_type", f"'{order_type}' is not a valid order_type.",
                                        "reference_data.order_types")
        address = self.config.service_addresses.get(service_address_id or "")
        if address is None:
            return False, self._err("SERVICE_ADDRESS_NOT_FOUND",
                                    "No service address with that id.", 404,
                                    [{"field": "service_address_id",
                                      "issue": f"'{service_address_id}' is not a known premise."}])
        resolved_priority = priority or spec["default_priority"]
        if resolved_priority not in PRIORITY_RANK:
            return False, self._invalid("priority",
                                        "priority must be one of emergency, urgent, routine, program.")
        if source not in SERVICE_ORDER_SOURCES:
            return False, self._invalid("service_order_source",
                                        f"'{source}' is not a valid service_order_source.",
                                        "reference_data.service_order_sources")
        if appointment_type not in ("am", "pm", "exact", "all_day", "no_appointment"):
            return False, self._invalid("appointment_type",
                                        "appointment_type must be am, pm, exact, all_day or no_appointment.")
        parsed_requested = _parse_date(requested_date) if requested_date is not None else None
        if requested_date is not None and parsed_requested is None:
            return False, self._invalid("requested_date", "requested_date must be an ISO-8601 date")
        parsed_notice = _parse_date(notice_served_date) if notice_served_date is not None else None
        if notice_served_date is not None and parsed_notice is None:
            return False, self._invalid("notice_served_date", "notice_served_date must be an ISO-8601 date")
        if spec["authorization_required"] and not authorization_reference:
            return False, self._err("AUTHORIZATION_REQUIRED",
                                    "This order type requires an authorization reference.", 409,
                                    [{"field": "authorization_reference",
                                      "issue": f"{order_type} requires an AUTH-DAT/AUTH-PMT reference.",
                                      "rule": "order_types.authorization"}])
        resolved_meter = meter_id or address.meter_id or ""
        if spec["meter_required"] and not resolved_meter:
            return False, self._err("UNMETERED_ADDRESS",
                                    "This order type requires a metered premise.", 409,
                                    [{"field": "meter_id",
                                      "issue": f"{address.service_address_id} carries no meter."}])
        if resolved_meter and resolved_meter not in self.config.meters:
            return False, self._err("METER_NOT_FOUND", "No meter with that id.", 404)
        if related_order_id and related_order_id not in self.config.service_orders:
            return False, self._err("SERVICE_ORDER_NOT_FOUND", "No service order with that id.", 404,
                                    [{"field": "related_order_id",
                                      "issue": f"'{related_order_id}' is not a known order."}])
        created = self._now()
        order_id = self._alloc("order_seq", "SO-", 6, set(self.config.service_orders.keys()))
        order = ServiceOrder(
            service_order_id=order_id, order_number=order_id.split("-")[1], order_type=order_type,
            priority=resolved_priority, service_order_source=source, status="open",
            service_address_id=address.service_address_id, account_id=address.account_id,
            meter_id=resolved_meter, description=description, customer_contact_name=customer_contact_name,
            customer_contact_phone=customer_contact_phone,
            requested_date=parsed_requested.isoformat() if parsed_requested else "",
            due_at=_fmt_dt(self._sla_due(order_type, resolved_priority, created)),
            appointment_type=appointment_type,
            required_capabilities=list(spec["required_capabilities"]),
            authorization_reference=authorization_reference,
            notice_served_date=parsed_notice.isoformat() if parsed_notice else "",
            related_order_id=related_order_id, created_by=created_by, created_at=self._now_str(),
            updated_at=self._now_str())
        self.config.service_orders[order_id] = order
        self._event("service_order", order_id, "order_created", self._now_str(),
                    actor_id=created_by, notes=description or order_type,
                    service_order_id=order_id, meter_id=resolved_meter)
        return True, order.model_dump()

    @tool
    def create_service_order(self, order_type: Optional[str] = None, service_address_id: Optional[str] = None,
                             priority: Optional[str] = None, service_order_source: Optional[str] = None,
                             description: Optional[str] = None, requested_date: Optional[str] = None,
                             meter_id: Optional[str] = None, customer_contact_name: Optional[str] = None,
                             customer_contact_phone: Optional[str] = None,
                             appointment_type: Optional[str] = None,
                             authorization_reference: Optional[str] = None,
                             notice_served_date: Optional[str] = None,
                             related_order_id: Optional[str] = None) -> dict:
        """Open a field order and start its SLA clock.

        Args:
            order_type: One of the order_types reference codes.
            service_address_id: Subject premise.
            priority: Priority; defaults from the order type table.
            service_order_source: Origin of the request.
            description: Free text.
            requested_date: Earliest acceptable date.
            meter_id: Meter; defaults to the address's current meter.
            customer_contact_name: Contact who reported the work.
            customer_contact_phone: Contact phone.
            appointment_type: am, pm, exact, all_day or no_appointment.
            authorization_reference: Required for turn_off, restricted_flow and turn_on.
            notice_served_date: Start of the disconnect notice clock.
            related_order_id: Link to a related order.

        Returns:
            Dictionary with the created order and its SLA deadline, or an error envelope.
        """
        ok, result = self._create_order(
            order_type=order_type or "", service_address_id=service_address_id or "",
            priority=priority, source=service_order_source or "customer_contact_center",
            description=description or "", requested_date=requested_date, meter_id=meter_id,
            customer_contact_name=customer_contact_name or "",
            customer_contact_phone=customer_contact_phone or "",
            appointment_type=appointment_type or "no_appointment",
            authorization_reference=authorization_reference or "",
            notice_served_date=notice_served_date, related_order_id=related_order_id or "",
            created_by="operator.field")
        if not ok:
            return result
        order = self.config.service_orders[result["service_order_id"]]
        result["deadline"] = self._deadline_row(self._order_sla_deadline(order))
        return result

    @tool
    def list_service_orders(self, status: Optional[str] = None, order_type: Optional[str] = None,
                            priority: Optional[str] = None, crew_id: Optional[str] = None,
                            service_address_id: Optional[str] = None, scheduled_date: Optional[str] = None,
                            overdue_only: Optional[bool] = None, unassigned_only: Optional[bool] = None,
                            created_from: Optional[str] = None, created_to: Optional[str] = None,
                            limit: int = 25, offset: int = 0) -> dict:
        """List service orders sorted by priority then due time.

        Args:
            status: Filter by order status.
            order_type: Filter by order type.
            priority: Filter by priority.
            crew_id: Filter by assigned crew.
            service_address_id: Filter by premise.
            scheduled_date: Filter by dispatch date.
            overdue_only: Only orders past due_at.
            unassigned_only: Only orders with no crew.
            created_from: Range start.
            created_to: Range end.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary page envelope with order rows.
        """
        if limit is None or limit < 1 or offset is None or offset < 0:
            return self._invalid("limit", "limit must be >= 1 and offset >= 0")
        start = _parse_date(created_from) if created_from is not None else None
        end = _parse_date(created_to) if created_to is not None else None
        if created_from is not None and start is None:
            return self._invalid("created_from", "created_from must be an ISO-8601 date")
        if created_to is not None and end is None:
            return self._invalid("created_to", "created_to must be an ISO-8601 date")
        parsed_scheduled = _parse_date(scheduled_date) if scheduled_date is not None else None
        if scheduled_date is not None and parsed_scheduled is None:
            return self._invalid("scheduled_date", "scheduled_date must be an ISO-8601 date")
        now = self._now_str()
        rows = []
        for order in self.config.service_orders.values():
            if status and order.status != status:
                continue
            if order_type and order.order_type != order_type:
                continue
            if priority and order.priority != priority:
                continue
            if crew_id and order.assigned_crew_id != crew_id:
                continue
            if service_address_id and order.service_address_id != service_address_id:
                continue
            if parsed_scheduled is not None and order.scheduled_date != parsed_scheduled.isoformat():
                continue
            if overdue_only:
                due = _parse_dt(order.due_at)
                if due is None or order.status in ("completed", "cancelled", "unable_to_complete"):
                    continue
                if _fmt_dt(due) >= now:
                    continue
            if unassigned_only and order.assigned_crew_id:
                continue
            when = _parse_date(order.created_at) or date.min
            if start is not None and when < start:
                continue
            if end is not None and when > end:
                continue
            rows.append({
                "service_order_id": order.service_order_id, "order_number": order.order_number,
                "order_type": order.order_type, "priority": order.priority, "status": order.status,
                "service_address_id": order.service_address_id, "account_id": order.account_id,
                "meter_id": order.meter_id, "scheduled_date": order.scheduled_date,
                "appointment_window_start": order.appointment_window_start,
                "appointment_window_end": order.appointment_window_end,
                "assigned_crew_id": order.assigned_crew_id, "due_at": order.due_at,
                "attempts_count": order.attempts_count, "created_at": order.created_at,
            })
        rows.sort(key=lambda r: (PRIORITY_RANK.get(r["priority"], 9), r["due_at"], r["service_order_id"]))
        total = len(rows)
        return {"total": total, "limit": limit, "offset": offset, "items": rows[offset:offset + limit]}

    @tool
    def get_service_order(self, service_order_id: Optional[str] = None) -> dict:
        """Read back one order with the ids of its appointments, its events, detail and derived
        deadline.

        Appointments are separate records: the result carries appointment_ids in window/order
        sequence (empty when the order has none) and get_appointment resolves each appointment.

        Args:
            service_order_id: Order id.

        Returns:
            Dictionary with the order aggregate and its appointment_ids, or an error envelope.
        """
        order = self.config.service_orders.get(service_order_id or "")
        if order is None:
            return self._err("SERVICE_ORDER_NOT_FOUND", "No service order with that id.", 404)
        data = order.model_dump()
        appointments = sorted([a for a in self.config.appointments.values()
                               if a.service_order_id == order.service_order_id],
                              key=lambda a: (a.window_start, a.appointment_id))
        data["appointment_ids"] = [a.appointment_id for a in appointments]
        events = sorted([e for e in self.config.events if e.service_order_id == order.service_order_id],
                        key=lambda e: (e.occurred_at, e.event_id))
        data["events"] = [e.model_dump() for e in events]
        read = self.config.meter_reads.get(order.meter_read_id or "")
        data["meter_read"] = read.model_dump() if read else None
        follow_up = self.config.service_orders.get(order.follow_up_order_id or "")
        data["follow_up"] = {
            "follow_up_required": order.follow_up_required,
            "follow_up_order_type": order.follow_up_order_type,
            "follow_up_order_id": order.follow_up_order_id,
            "follow_up_due_date": order.follow_up_due_date,
            "follow_up_status": follow_up.status if follow_up else "",
        }
        data["related_order_id"] = order.related_order_id
        data["deadline"] = self._deadline_row(self._order_sla_deadline(order))
        return data

    @tool
    def get_appointment(self, appointment_id: Optional[str] = None) -> dict:
        """Read back one appointment record: the customer-facing commitment created by
        assign_service_order or reschedule_service_order.

        Args:
            appointment_id: Appointment id taken from an order's appointment_ids list.

        Returns:
            Dictionary with the appointment record (window, status, notification and reschedule
            chain), or an error envelope.
        """
        appointment = self.config.appointments.get(appointment_id or "")
        if appointment is None:
            return self._err("NOT_FOUND", "No appointment with that id.", 404,
                             [{"field": "appointment_id",
                               "issue": f"'{appointment_id}' is not a known appointment."}])
        return appointment.model_dump()

    @tool
    def assign_service_order(self, service_order_id: Optional[str] = None, crew_id: Optional[str] = None,
                             scheduled_date: Optional[str] = None, window_type: Optional[str] = None,
                             appointment_window_start: Optional[str] = None,
                             appointment_window_end: Optional[str] = None,
                             technician_id: Optional[str] = None) -> dict:
        """Dispatch an open order to a capable, available crew and create its appointment.

        Args:
            service_order_id: Order to dispatch.
            crew_id: Target crew.
            scheduled_date: Dispatch date.
            window_type: am, pm, exact or all_day.
            appointment_window_start: Explicit window start timestamp.
            appointment_window_end: Explicit window end timestamp.
            technician_id: Named technician.

        Returns:
            Dictionary with the assigned order and appointment, or an error envelope.
        """
        order = self.config.service_orders.get(service_order_id or "")
        if order is None:
            return self._err("SERVICE_ORDER_NOT_FOUND", "No service order with that id.", 404)
        if order.status in ("completed", "unable_to_complete", "cancelled"):
            return self._err("SERVICE_ORDER_TERMINAL", f"A {order.status} order cannot be assigned.", 409,
                             [{"field": "status", "issue": f"{order.status} is terminal.",
                               "rule": "ServiceOrder lifecycle"}])
        if order.status != "open":
            return self._err("ORDER_INVALID_TRANSITION",
                             f"An order in status {order.status} cannot be re-dispatched.", 409,
                             [{"field": "status",
                               "issue": f"assignment requires status open, found {order.status}."}])
        crew = self.config.crews.get(crew_id or "")
        if crew is None:
            return self._err("CREW_NOT_AVAILABLE", "No crew with that id.", 409,
                             [{"field": "crew_id", "issue": f"'{crew_id}' is not a known crew."}])
        parsed_date = _parse_date(scheduled_date)
        if parsed_date is None:
            return self._invalid("scheduled_date", "scheduled_date must be an ISO-8601 date")
        day_name = WEEKDAY_NAMES[parsed_date.weekday()]
        working_day = self._is_business_day(parsed_date)
        if not working_day:
            if order.priority != "emergency" or crew.crew_type != "standby_emergency":
                return self._err("APPOINTMENT_ON_HOLIDAY",
                                 "Non-emergency work may only be booked on a working business day.", 409,
                                 [{"field": "scheduled_date",
                                   "issue": f"{parsed_date.isoformat()} is a weekend day or utility holiday; "
                                            f"only emergency work may book onto the standby crew.",
                                   "rule": "R11 appointments"}])
        if crew.status != "on_duty" and not (order.priority == "emergency" and crew.status == "standby"):
            return self._err("CREW_NOT_AVAILABLE", "The selected crew is not available.", 409,
                             [{"field": "crew_id",
                               "issue": f"{crew.crew_id} is {crew.status}.", "rule": "R12 crew assignment"}])
        if day_name not in crew.work_days:
            return self._err("CREW_NOT_AVAILABLE", "The crew does not work that weekday.", 409,
                             [{"field": "scheduled_date",
                               "issue": f"{crew.crew_id} works {', '.join(crew.work_days)}; "
                                        f"{parsed_date.isoformat()} is a {day_name}.", "rule": "R12"}])
        missing = [c for c in order.required_capabilities if c not in crew.capability_tags]
        if missing:
            return self._err("CREW_CAPABILITY_MISSING",
                             "The selected crew does not hold every required capability.", 409,
                             [{"field": "crew_id",
                               "issue": f"{crew.crew_id} lacks {', '.join(missing)}.",
                               "rule": "R12 crew assignment"}])
        load = sum(1 for o in self.config.service_orders.values()
                   if o.assigned_crew_id == crew.crew_id and o.scheduled_date == parsed_date.isoformat()
                   and o.status in ("assigned", "dispatched", "on_site"))
        if load >= crew.max_daily_orders:
            return self._err("CREW_CAPACITY_EXCEEDED", "The crew is already at capacity for that day.", 409,
                             [{"field": "scheduled_date",
                               "issue": f"{crew.crew_id} already has {load} of {crew.max_daily_orders} "
                                        f"orders on {parsed_date.isoformat()}.", "rule": "R12"}])
        window = self._resolve_window(window_type, appointment_window_start, appointment_window_end,
                                      parsed_date)
        if isinstance(window, dict):
            return window
        start_dt, end_dt, resolved_type = window
        for existing in self.config.appointments.values():
            if existing.status not in ("scheduled", "confirmed"):
                continue
            owner = self.config.service_orders.get(existing.service_order_id)
            if owner is None or owner.assigned_crew_id != crew.crew_id:
                continue
            other_start = _parse_dt(existing.window_start)
            other_end = _parse_dt(existing.window_end)
            if other_start is None or other_end is None:
                continue
            if start_dt < other_end and other_start < end_dt:
                return self._err("APPOINTMENT_CONFLICT",
                                 "The crew already has an overlapping appointment window.", 409,
                                 [{"field": "appointment_window_start",
                                   "issue": f"{crew.crew_id} is booked {existing.window_start} to "
                                            f"{existing.window_end}.", "rule": "R12 window conflict"}])
        appointment_id = self._alloc("appointment_seq", f"AP-{parsed_date.strftime('%Y-%m')}-", 5,
                                     set(self.config.appointments.keys()))
        reminder = start_dt - timedelta(hours=self._policy().appointment_reminder_hours)
        appointment = Appointment(
            appointment_id=appointment_id, service_order_id=order.service_order_id,
            appointment_date=parsed_date.isoformat(), window_start=_fmt_dt(start_dt),
            window_end=_fmt_dt(end_dt), window_type=resolved_type, status="scheduled",
            reminder_due_at=_fmt_dt(reminder))
        self.config.appointments[appointment_id] = appointment
        order.status = "assigned"
        order.assigned_crew_id = crew.crew_id
        order.assigned_technician_id = technician_id or ""
        order.scheduled_date = parsed_date.isoformat()
        order.appointment_window_start = appointment.window_start
        order.appointment_window_end = appointment.window_end
        order.appointment_type = resolved_type
        order.updated_at = self._now_str()
        self._event("service_order", order.service_order_id, "assigned", self._now_str(),
                    actor_id="dispatcher.field",
                    notes=f"Assigned to {crew.crew_id} on {parsed_date.isoformat()}.",
                    service_order_id=order.service_order_id, meter_id=order.meter_id)
        return {"service_order_id": order.service_order_id, "status": order.status,
                "assigned_crew_id": crew.crew_id, "assigned_technician_id": order.assigned_technician_id,
                "scheduled_date": order.scheduled_date, "appointment": appointment.model_dump()}

    def _resolve_window(self, window_type: Optional[str], start: Optional[str], end: Optional[str],
                        day: date):
        if window_type is None and start and end:
            window_type = "exact"
        if window_type not in ("am", "pm", "exact", "all_day"):
            return self._invalid("window_type", "window_type must be am, pm, exact or all_day.")
        if window_type == "exact":
            if not start or not end:
                return self._invalid("appointment_window_start",
                                     "an exact window requires appointment_window_start and "
                                     "appointment_window_end.")
            start_dt = _parse_dt(start)
            end_dt = _parse_dt(end)
            if start_dt is None or end_dt is None:
                return self._invalid("appointment_window_start",
                                     "window timestamps must be ISO-8601 timestamps.")
            if end_dt <= start_dt:
                return self._invalid("appointment_window_end",
                                     "the window end must be after the window start.")
            return start_dt, end_dt, window_type
        if start or end:
            if window_type not in ("am", "pm", "all_day"):
                return self._invalid("window_type", "window_type is not valid for an explicit window.")
            if window_type != "exact" and (not start or not end):
                return self._invalid("window_type",
                                     "am, pm and all_day windows must be given as start and end.")
        hours = APPOINTMENT_WINDOWS.get(window_type)
        if hours is None:
            return self._invalid("window_type", "window_type is not a known appointment window.")
        start_dt = datetime.combine(day, time.fromisoformat(hours[0]))
        end_dt = datetime.combine(day, time.fromisoformat(hours[1]))
        if start and end:
            provided_start = _parse_dt(start)
            provided_end = _parse_dt(end)
            if provided_start is None or provided_end is None or provided_end <= provided_start:
                return self._invalid("appointment_window_start",
                                     "window timestamps must be ordered ISO-8601 timestamps.")
            start_dt, end_dt = provided_start, provided_end
        return start_dt, end_dt, window_type

    @tool
    def reschedule_service_order(self, service_order_id: Optional[str] = None,
                                 new_scheduled_date: Optional[str] = None,
                                 window_type: Optional[str] = None, reason: Optional[str] = None,
                                 supervisor_override: bool = False) -> dict:
        """Amend the customer-facing commitment, superseding the prior appointment.

        Args:
            service_order_id: Order to reschedule.
            new_scheduled_date: New dispatch date.
            window_type: New window class.
            reason: Reason for the reschedule.
            supervisor_override: Permits a third reschedule.

        Returns:
            Dictionary with the successor appointment, or an error envelope.
        """
        order = self.config.service_orders.get(service_order_id or "")
        if order is None:
            return self._err("SERVICE_ORDER_NOT_FOUND", "No service order with that id.", 404)
        if order.status in ("completed", "unable_to_complete", "cancelled"):
            return self._err("SERVICE_ORDER_TERMINAL", f"A {order.status} order cannot be rescheduled.",
                             409, [{"field": "status", "issue": f"{order.status} is terminal."}])
        if order.status not in ("assigned", "dispatched", "on_site"):
            return self._err("ORDER_INVALID_TRANSITION",
                             "Only an assigned or dispatched order can be rescheduled.", 409,
                             [{"field": "status",
                               "issue": f"rescheduling requires an appointment; status is {order.status}."}])
        parsed_date = _parse_date(new_scheduled_date)
        if parsed_date is None:
            return self._invalid("new_scheduled_date", "new_scheduled_date must be an ISO-8601 date")
        if not self._is_business_day(parsed_date):
            return self._err("APPOINTMENT_ON_HOLIDAY",
                             "Appointments may only be booked on a working business day.", 409,
                             [{"field": "new_scheduled_date",
                               "issue": f"{parsed_date.isoformat()} is a weekend day or utility holiday.",
                               "rule": "R11 appointments"}])
        current = None
        for candidate in sorted(self.config.appointments.values(),
                                key=lambda a: (a.window_start, a.appointment_id), reverse=True):
            if candidate.service_order_id == order.service_order_id and candidate.status in (
                    "scheduled", "confirmed", "missed"):
                current = candidate
                break
        if current is None:
            return self._err("ORDER_INVALID_TRANSITION",
                             "The order has no appointment to reschedule.", 409,
                             [{"field": "service_order_id",
                               "issue": "assign the order before rescheduling it."}])
        count = current.reschedule_count + 1
        if count >= 3 and not supervisor_override:
            return self._err("TOO_MANY_RESCHEDULES",
                             "A third reschedule requires supervisor override.", 409,
                             [{"field": "reschedule_count",
                               "issue": f"{current.reschedule_count} prior reschedules.",
                               "rule": "R11 appointments"}])
        crew = self.config.crews.get(order.assigned_crew_id)
        window = self._resolve_window(window_type or current.window_type, None, None, parsed_date)
        if isinstance(window, dict):
            return window
        start_dt, end_dt, resolved_type = window
        if crew is not None:
            for existing in self.config.appointments.values():
                if existing.appointment_id == current.appointment_id:
                    continue
                if existing.status not in ("scheduled", "confirmed"):
                    continue
                owner = self.config.service_orders.get(existing.service_order_id)
                if owner is None or owner.assigned_crew_id != crew.crew_id:
                    continue
                other_start = _parse_dt(existing.window_start)
                other_end = _parse_dt(existing.window_end)
                if other_start is None or other_end is None:
                    continue
                if start_dt < other_end and other_start < end_dt:
                    return self._err("APPOINTMENT_CONFLICT",
                                     "The crew already has an overlapping appointment window.", 409,
                                     [{"field": "new_scheduled_date",
                                       "issue": f"{crew.crew_id} is booked {existing.window_start} to "
                                                f"{existing.window_end}."}])
        appointment_id = self._alloc("appointment_seq", f"AP-{parsed_date.strftime('%Y-%m')}-", 5,
                                     set(self.config.appointments.keys()))
        appointment = Appointment(
            appointment_id=appointment_id, service_order_id=order.service_order_id,
            appointment_date=parsed_date.isoformat(), window_start=_fmt_dt(start_dt),
            window_end=_fmt_dt(end_dt), window_type=resolved_type, status="scheduled",
            reminder_due_at=_fmt_dt(start_dt - timedelta(hours=self._policy().appointment_reminder_hours)),
            rescheduled_from_appointment_id=current.appointment_id, reschedule_count=count)
        self.config.appointments[appointment_id] = appointment
        current.status = "rescheduled"
        current.missed_reason = reason or current.missed_reason
        order.scheduled_date = parsed_date.isoformat()
        order.appointment_window_start = appointment.window_start
        order.appointment_window_end = appointment.window_end
        order.appointment_type = resolved_type
        order.updated_at = self._now_str()
        self._event("appointment", appointment_id, "rescheduled", self._now_str(),
                    notes=reason or "rescheduled", service_order_id=order.service_order_id)
        return {"service_order_id": order.service_order_id, "status": order.status,
                "appointment": appointment.model_dump()}

    @tool
    def record_service_order_progress(self, service_order_id: Optional[str] = None,
                                      event_type: Optional[str] = None, occurred_at: Optional[str] = None,
                                      notes: Optional[str] = None,
                                      door_hanger_left: Optional[bool] = None,
                                      premise_contact_name: Optional[str] = None) -> dict:
        """Append a field progress event or no-access attempt to an order.

        Args:
            service_order_id: Order to advance.
            event_type: dispatched, en_route, on_site or no_access_attempt.
            occurred_at: When it happened (defaults to the desk clock).
            notes: Free text.
            door_hanger_left: Whether a door hanger was left (required for a no-access attempt).
            premise_contact_name: Who was met.

        Returns:
            Dictionary with the recorded event and order state, or an error envelope.
        """
        order = self.config.service_orders.get(service_order_id or "")
        if order is None:
            return self._err("SERVICE_ORDER_NOT_FOUND", "No service order with that id.", 404)
        if order.status in ("completed", "unable_to_complete", "cancelled"):
            return self._err("SERVICE_ORDER_TERMINAL", f"A {order.status} order cannot progress.", 409,
                             [{"field": "status", "issue": f"{order.status} is terminal."}])
        allowed = ("dispatched", "en_route", "on_site", "no_access_attempt")
        if event_type not in allowed:
            return self._invalid(
                "event_type",
                "event_type must be one of dispatched, en_route, on_site, no_access_attempt.")
        when = _parse_dt(occurred_at) if occurred_at is not None else self._now()
        if when is None:
            return self._invalid("occurred_at", "occurred_at must be an ISO-8601 timestamp")
        if event_type in ("dispatched", "en_route", "on_site", "no_access_attempt") \
                and order.status == "open":
            return self._err("ORDER_INVALID_TRANSITION",
                             "The order must be assigned before field progress is recorded.", 409,
                             [{"field": "status",
                               "issue": "assign the order to a crew first.", "rule": "ServiceOrder lifecycle"}])
        if event_type == "on_site" and order.status not in ("assigned", "dispatched", "on_site"):
            return self._err("ORDER_INVALID_TRANSITION", "on_site follows a dispatch.", 409)
        if event_type == "no_access_attempt":
            if door_hanger_left is not True:
                return self._invalid("door_hanger_left",
                                     "door_hanger_left must be true to record a no-access attempt.")
            maximum = self._policy().no_access_attempts_max
            if order.attempts_count >= maximum:
                return self._err("NO_ACCESS_ATTEMPTS_EXHAUSTED",
                                 "No further no-access attempts are permitted.", 409,
                                 [{"field": "attempts_count",
                                   "issue": f"{order.attempts_count} of {maximum} attempts used.",
                                   "rule": "policy_windows.no_access_attempts_max"}])
            prior_dates = {(_parse_date(e.occurred_at) or date.min).isoformat()
                           for e in self.config.events
                           if e.service_order_id == order.service_order_id
                           and e.event_type == "no_access_attempt"}
            if when.date().isoformat() in prior_dates:
                return self._err("ORDER_INVALID_TRANSITION",
                                 "Only one no-access attempt may be recorded per day.", 409,
                                 [{"field": "occurred_at",
                                   "issue": f"an attempt was already recorded on {when.date().isoformat()}.",
                                   "rule": "R10 no-access attempts"}])
            order.attempts_count += 1
        if event_type == "dispatched":
            same_day = any(e.event_type == "dispatched" and e.service_order_id == order.service_order_id
                           and (_parse_date(e.occurred_at) or date.min) == when.date()
                           for e in self.config.events)
            if same_day:
                return self._err("ORDER_INVALID_TRANSITION",
                                 "Only one dispatch may be recorded per dispatch day.", 409,
                                 [{"field": "occurred_at",
                                   "issue": f"the order was already dispatched on "
                                            f"{when.date().isoformat()}."}])
            order.status = "dispatched"
            if not order.first_dispatch_at:
                order.first_dispatch_at = _fmt_dt(when)
        elif event_type == "on_site":
            order.status = "on_site"
            order.arrived_at = _fmt_dt(when)
        if premise_contact_name:
            order.premise_contact_name = premise_contact_name
        order.updated_at = self._now_str()
        appointment_status = ""
        current = None
        for candidate in sorted(self.config.appointments.values(),
                                key=lambda a: (a.window_start, a.appointment_id), reverse=True):
            if candidate.service_order_id == order.service_order_id and candidate.status in (
                    "scheduled", "confirmed"):
                current = candidate
                break
        if current is not None:
            window_end = _parse_dt(current.window_end)
            if event_type == "on_site":
                current.status = "met"
            elif event_type == "no_access_attempt" and window_end is not None and when > window_end:
                current.status = "missed"
                current.missed_reason = notes or "no access during the appointment window"
            appointment_status = current.status
        event = self._event("service_order", order.service_order_id, event_type, _fmt_dt(when),
                            notes=notes or "", service_order_id=order.service_order_id,
                            meter_id=order.meter_id)
        return {"service_order_id": order.service_order_id, "status": order.status,
                "event": {"event_id": event.event_id, "event_type": event.event_type,
                          "occurred_at": event.occurred_at},
                "attempts_count": order.attempts_count,
                "appointment_status": appointment_status}

    @tool
    def complete_service_order(self, service_order_id: Optional[str] = None,
                               completion_code: Optional[str] = None,
                               completed_at: Optional[str] = None, work_performed: Optional[str] = None,
                               findings: Optional[str] = None, labor_hours: Optional[float] = None,
                               parts_used: Optional[List[dict]] = None,
                               premise_contact_name: Optional[str] = None,
                               meter_read: Optional[dict] = None,
                               removed_meter_final_reading: Optional[float] = None,
                               installed_meter_id: Optional[str] = None,
                               installed_meter_initial_reading: Optional[float] = None,
                               new_seal_number: Optional[str] = None,
                               new_endpoint_id: Optional[str] = None,
                               leak_location_code: Optional[str] = None, leak_side: Optional[str] = None,
                               leak_flow_gallons_per_day: Optional[float] = None,
                               follow_up_order_type: Optional[str] = None,
                               unable_to_complete_reason: Optional[str] = None,
                               photo_refs: Optional[List[str]] = None) -> dict:
        """Close an order with its completion record: special read, meter swap, disconnect,
        restoration or leak finding.

        Args:
            service_order_id: Order to complete.
            completion_code: Outcome code from completion_codes.
            completed_at: Completion timestamp (defaults to the desk clock).
            work_performed: Narrative of record.
            findings: Narrative of record.
            labor_hours: Labor consumed.
            parts_used: Material used, as part_code, description, quantity and unit_cost_usd.
            premise_contact_name: Who met the crew.
            meter_read: register_reading and read_date for the special read.
            removed_meter_final_reading: Final reading of the meter being removed.
            installed_meter_id: Meter being installed by a swap or installation.
            installed_meter_initial_reading: Initial reading of the installed meter.
            new_seal_number: Seal as installed.
            new_endpoint_id: Endpoint as installed.
            leak_location_code: Leak finding location.
            leak_side: utility, customer or unknown.
            leak_flow_gallons_per_day: Measured leak flow.
            follow_up_order_type: Follow-up order to create.
            unable_to_complete_reason: Required when the order is returned.
            photo_refs: Field evidence references.

        Returns:
            Dictionary with the completion record, or an error envelope.
        """
        order = self.config.service_orders.get(service_order_id or "")
        if order is None:
            return self._err("SERVICE_ORDER_NOT_FOUND", "No service order with that id.", 404)
        if order.status in ("completed", "unable_to_complete", "cancelled"):
            return self._err("SERVICE_ORDER_TERMINAL", f"A {order.status} order cannot be completed.", 409,
                             [{"field": "status", "issue": f"{order.status} is terminal.",
                               "rule": "ServiceOrder lifecycle"}])
        if completion_code not in COMPLETION_CODES:
            return self._invalid("completion_code",
                                 f"'{completion_code}' is not a valid completion_code.",
                                 "reference_data.completion_codes")
        when = _parse_dt(completed_at) if completed_at is not None else self._now()
        if when is None:
            return self._invalid("completed_at", "completed_at must be an ISO-8601 timestamp")
        if labor_hours is not None and float(labor_hours) < 0:
            return self._invalid("labor_hours", "labor_hours must be zero or greater")
        if parts_used is not None:
            if not isinstance(parts_used, list):
                return self._invalid("parts_used", "parts_used must be a list of part objects")
            for index, part in enumerate(parts_used):
                if not isinstance(part, dict):
                    return self._invalid("parts_used", f"entry {index} must be an object")
        address = self.config.service_addresses.get(order.service_address_id or "")
        if address is None:
            return self._err("SERVICE_ADDRESS_NOT_FOUND", "The order premise no longer exists.", 404)
        unable = completion_code in UNABLE_CODES
        maximum_attempts = self._policy().no_access_attempts_max
        # Every request-level check runs before the first write so a refusal never mutates state.
        if new_endpoint_id and new_endpoint_id not in self.config.endpoints:
            return self._err("NOT_FOUND", "No endpoint with that id.", 404,
                             [{"field": "new_endpoint_id",
                               "issue": f"'{new_endpoint_id}' is not a known endpoint."}])
        if not unable and order.order_type == "endpoint_swap" and not new_endpoint_id:
            return self._invalid("new_endpoint_id", "an endpoint_swap requires new_endpoint_id.")
        if removed_meter_final_reading is not None:
            try:
                final_value = float(removed_meter_final_reading)
            except (TypeError, ValueError):
                return self._invalid("removed_meter_final_reading",
                                     "removed_meter_final_reading must be a number.")
            if final_value < 0:
                return self._invalid("removed_meter_final_reading",
                                     "removed_meter_final_reading must be zero or greater.")
        if installed_meter_initial_reading is not None:
            try:
                initial_value = float(installed_meter_initial_reading)
            except (TypeError, ValueError):
                return self._invalid("installed_meter_initial_reading",
                                     "installed_meter_initial_reading must be a number.")
            if initial_value < 0:
                return self._invalid("installed_meter_initial_reading",
                                     "installed_meter_initial_reading must be zero or greater.")
        if leak_flow_gallons_per_day is not None:
            try:
                flow_value = float(leak_flow_gallons_per_day)
            except (TypeError, ValueError):
                return self._invalid("leak_flow_gallons_per_day",
                                     "leak_flow_gallons_per_day must be a number.")
            if flow_value < 0:
                return self._invalid("leak_flow_gallons_per_day",
                                     "leak_flow_gallons_per_day must be zero or greater.")
        if not unable and order.attempts_count >= maximum_attempts:
            return self._err("NO_ACCESS_ATTEMPTS_EXHAUSTED",
                             "All no-access attempts are used; the order may only be returned unable to "
                             "complete or cancelled.", 409,
                             [{"field": "attempts_count",
                               "issue": f"{order.attempts_count} of {maximum_attempts} attempts used.",
                               "rule": "policy_windows.no_access_attempts_max"}])
        if unable and not (unable_to_complete_reason or "").strip():
            return self._invalid("unable_to_complete_reason",
                                 "unable_to_complete_reason is required when the order is returned.")
        policy = self._policy()
        meter = self.config.meters.get(order.meter_id or "")
        read_fields = None
        swap_out_meter = None
        swap_in_meter = None
        installation_rows = []
        follow_up_created = {}
        now_str = self._now_str()

        read_type = ORDER_READ_TYPE.get(order.order_type)
        if not unable and read_type is not None and order.order_type not in ("meter_swap",
                                                                             "meter_installation"):
            if not isinstance(meter_read, dict) or meter_read.get("register_reading") is None:
                code = "FINAL_READ_REQUIRED" if order.order_type == "turn_off" else "VALIDATION_ERROR"
                if code == "FINAL_READ_REQUIRED":
                    return self._err("FINAL_READ_REQUIRED",
                                     "A turn-off requires the final meter read.", 409,
                                     [{"field": "meter_read",
                                       "issue": "supply meter_read.register_reading and meter_read.read_date.",
                                       "rule": "R8 disconnect gating"}])
                return self._invalid("meter_read",
                                     f"{order.order_type} must record its special read; supply "
                                     f"meter_read.register_reading and meter_read.read_date.")
            try:
                supplied_reading = float(meter_read.get("register_reading"))
            except (TypeError, ValueError):
                return self._invalid("meter_read",
                                     "meter_read.register_reading must be a number.")
            if supplied_reading < 0:
                return self._invalid("meter_read", "register_reading must be zero or greater")
            supplied_read_date = meter_read.get("read_date")
            read_date = _parse_date(supplied_read_date) if supplied_read_date is not None \
                else _parse_date(when.isoformat())
            if read_date is None:
                return self._invalid("meter_read", "read_date must be an ISO-8601 date")
            if meter is None:
                return self._err("METER_NOT_FOUND", "The order has no meter to read.", 404)

        if not unable and order.order_type == "meter_swap":
            if not installed_meter_id:
                return self._invalid("installed_meter_id", "a meter_swap requires installed_meter_id.")
            swap_in_meter = self.config.meters.get(installed_meter_id)
            if swap_in_meter is None:
                return self._err("METER_NOT_FOUND", "No meter with that id.", 404)
            if swap_in_meter.service_address_id and swap_in_meter.status == "in_service":
                return self._err("METER_ALREADY_INSTALLED",
                                 "That meter is already installed at a premise.", 409,
                                 [{"field": "installed_meter_id",
                                   "issue": f"{installed_meter_id} is in_service at "
                                            f"{swap_in_meter.service_address_id}.", "rule": "R6/R7"}])
            if swap_in_meter.status not in ("in_stock_new", "removed_to_shop"):
                return self._err("INSTALLED_METER_NOT_IN_STOCK",
                                 "Only a new or shop-refurbished meter may be installed.", 409,
                                 [{"field": "installed_meter_id",
                                   "issue": f"{installed_meter_id} is {swap_in_meter.status}.",
                                   "rule": "R7 swaps"}])
            if swap_in_meter.status == "removed_to_shop" and swap_in_meter.condition not in (
                    "serviceable", "new"):
                return self._err("INSTALLED_METER_NOT_IN_STOCK",
                                 "A shop meter must be graded serviceable before it is reinstalled.", 409,
                                 [{"field": "installed_meter_id",
                                   "issue": f"{installed_meter_id} is graded {swap_in_meter.condition}."}])
            due = _parse_date(swap_in_meter.next_test_due_date)
            if due is None or due <= self._today():
                return self._err("INSTALLED_METER_TEST_OVERDUE",
                                 "The meter's periodic accuracy test is overdue and it may not be "
                                 "installed.", 409,
                                 [{"field": "installed_meter_id",
                                   "issue": f"{installed_meter_id} test due "
                                            f"{swap_in_meter.next_test_due_date or 'unknown'}; "
                                            f"today is {self._today().isoformat()}.",
                                   "rule": "R7 swaps / R14 meter testing"}])
            swap_out_meter = meter
            if swap_out_meter is None:
                return self._err("METER_NOT_FOUND", "The order has no meter to remove.", 404)
        if not unable and order.order_type == "meter_installation":
            if address.meter_id and self.config.meters.get(address.meter_id) is not None \
                    and self.config.meters[address.meter_id].status == "in_service":
                return self._err("METER_ALREADY_INSTALLED",
                                 "The premise already carries an in-service meter; use a meter_swap.", 409,
                                 [{"field": "service_address_id",
                                   "issue": f"{address.service_address_id} is metered by "
                                            f"{address.meter_id}.", "rule": "R6 one meter per address"}])
            if not installed_meter_id:
                return self._invalid("installed_meter_id",
                                     "a meter_installation requires installed_meter_id.")
            swap_in_meter = self.config.meters.get(installed_meter_id)
            if swap_in_meter is None:
                return self._err("METER_NOT_FOUND", "No meter with that id.", 404)
            if swap_in_meter.status not in ("in_stock_new", "removed_to_shop"):
                return self._err("INSTALLED_METER_NOT_IN_STOCK",
                                 "Only a new or shop-refurbished meter may be installed.", 409,
                                 [{"field": "installed_meter_id",
                                   "issue": f"{installed_meter_id} is {swap_in_meter.status}."}])
            due = _parse_date(swap_in_meter.next_test_due_date)
            if due is None or due <= self._today():
                return self._err("INSTALLED_METER_TEST_OVERDUE",
                                 "The meter's periodic accuracy test is overdue and it may not be "
                                 "installed.", 409,
                                 [{"field": "installed_meter_id",
                                   "issue": f"{installed_meter_id} test due "
                                            f"{swap_in_meter.next_test_due_date or 'unknown'}."}])
        if not unable and order.order_type == "meter_removal" and meter is None:
            return self._err("METER_NOT_FOUND", "The order has no meter to remove.", 404)

        if not unable and order.order_type in ("turn_off", "restricted_flow"):
            if not order.authorization_reference:
                return self._err("ORDER_MISSING_AUTHORIZATION",
                                 "A disconnect or restricted-flow completion requires an authorization "
                                 "reference.", 409,
                                 [{"field": "authorization_reference",
                                   "issue": "the order was created without an authorization reference.",
                                   "rule": "R8/R9"}])
        if not unable and order.order_type == "turn_off":
            notice = _parse_date(order.notice_served_date)
            if notice is None:
                return self._err("SHUTOFF_NOTICE_NOT_ELAPSED",
                                 "Physical disconnection requires an elapsed notice clock.", 409,
                                 [{"field": "notice_served_date",
                                   "issue": "no notice date is recorded on the order.",
                                   "rule": "policy_windows.shutoff_notice_days"}])
            elapsed = (when.date() - notice).days
            if elapsed < policy.shutoff_notice_days:
                return self._err("SHUTOFF_NOTICE_NOT_ELAPSED",
                                 f"Physical disconnection requires at least "
                                 f"{policy.shutoff_notice_days} calendar days of elapsed notice.", 409,
                                 [{"field": "notice_served_date",
                                   "issue": f"notice served {notice.isoformat()} gives {elapsed} days at "
                                            f"{when.date().isoformat()}; "
                                            f"{policy.shutoff_notice_days} required.",
                                   "rule": "policy_windows.shutoff_notice_days"}])
            blackout = self._blackout_reason(when.date())
            if blackout:
                return self._err("SHUTOFF_BLACKOUT_DAY",
                                 "Disconnect orders may not be completed on a Friday or the business day "
                                 "before a utility holiday.", 409,
                                 [{"field": "completed_at",
                                   "issue": f"{when.date().isoformat()} is a {blackout}.",
                                   "rule": "policy_windows.shutoff_blackout_weekdays"}])
            remote = meter is not None and meter.endpoint_type == "ami_remote_disconnect"
            if not (premise_contact_name or order.premise_contact_name) and address.occupancy != "vacant" \
                    and not remote:
                return self._invalid("premise_contact_name",
                                     "premise_contact_name is required for a physical disconnect unless the "
                                     "premise is vacant or the endpoint is remote-disconnect capable.")
        if not unable and order.order_type == "turn_on":
            created_at = _parse_dt(order.created_at)
            if created_at is not None:
                hours = (when - created_at).total_seconds() / 3600.0
                if hours > policy.restoration_hours:
                    return self._err("ORDER_INVALID_TRANSITION",
                                     f"A restoration must complete within {policy.restoration_hours} hours "
                                     f"of the order being created.", 409,
                                     [{"field": "completed_at",
                                       "issue": f"{hours:.1f} hours have elapsed since "
                                                f"{order.created_at}.",
                                       "rule": "policy_windows.restoration_hours"}])
        follow_up_type = follow_up_order_type or ""
        if not unable and follow_up_type:
            follow_spec = ORDER_TYPES.get(follow_up_type)
            if follow_spec is None:
                return self._invalid("follow_up_order_type",
                                     f"'{follow_up_type}' is not a valid order_type.",
                                     "reference_data.order_types")
            if follow_spec["authorization_required"]:
                return self._invalid("follow_up_order_type",
                                     "a follow-up order must not require an authorization reference.")
            if follow_spec["meter_required"] and not (order.meter_id or address.meter_id):
                return self._err("UNMETERED_ADDRESS",
                                 "This follow-up order type requires a metered premise.", 409,
                                 [{"field": "follow_up_order_type",
                                   "issue": f"{follow_up_type} needs a meter at the premise.",
                                   "rule": "order_types.meter_required"}])
        if not unable and order.order_type == "leak_investigation":
            if leak_side not in ("utility", "customer", "unknown"):
                return self._invalid("leak_side", "leak_side must be utility, customer or unknown.")
            if not leak_location_code:
                return self._invalid("leak_location_code",
                                     "leak_location_code is required to complete a leak investigation.")
            if leak_location_code not in LEAK_LOCATION_CODES:
                return self._invalid("leak_location_code",
                                     f"'{leak_location_code}' is not a valid leak_location_code.",
                                     "reference_data.leak_location_codes")
            threshold = policy.leak_waste_threshold_gpd
            if leak_side == "utility":
                if follow_up_type and follow_up_type != "leak_repair":
                    return self._invalid("follow_up_order_type",
                                         "a utility-side leak follow-up must be a leak_repair order.")
                follow_up_type = "leak_repair"
            elif leak_side == "customer":
                if leak_flow_gallons_per_day is None:
                    return self._invalid("leak_flow_gallons_per_day",
                                         "a customer-side leak finding requires leak_flow_gallons_per_day.")
                if float(leak_flow_gallons_per_day) > threshold and follow_up_type != "leak_recheck":
                    return self._err("FOLLOW_UP_REQUIRED",
                                     "A customer-side leak above the waste threshold requires a leak_recheck "
                                     "follow-up.", 409,
                                     [{"field": "follow_up_order_type",
                                       "issue": f"{float(leak_flow_gallons_per_day):.0f} gpd exceeds the "
                                                f"{threshold:.0f} gpd threshold; create a leak_recheck "
                                                f"{policy.leak_recheck_days} days out.",
                                       "rule": "R13 leaks"}])
        if not unable and order.order_type == "leak_recheck":
            if leak_flow_gallons_per_day is not None \
                    and float(leak_flow_gallons_per_day) > policy.leak_waste_threshold_gpd:
                order.escalate_to_distribution_supervisor = True

        built_parts: List[PartUsed] = []
        if parts_used:
            for index, part in enumerate(parts_used):
                if not isinstance(part, dict):
                    return self._invalid("parts_used", f"entry {index} must be an object")
                quantity = part.get("quantity", 0)
                cost = part.get("unit_cost_usd", 0)
                if not isinstance(quantity, (int, float)) or float(quantity) < 0:
                    return self._invalid("parts_used",
                                         f"entry {index} quantity must be a number zero or greater")
                if not isinstance(cost, (int, float)) or float(cost) < 0:
                    return self._invalid("parts_used",
                                         f"entry {index} unit_cost_usd must be a number zero or greater")
                built_parts.append(PartUsed(
                    part_code=str(part.get("part_code", "")),
                    description=str(part.get("description", "")),
                    quantity=float(quantity), unit_cost_usd=float(cost)))

        # ---- all gates cleared: commit ----------------------------------------------------

        # special read
        if not unable and read_type is not None and order.order_type in (
                "reread", "final_read", "high_consumption_check", "meter_accuracy_test",
                "meter_removal", "turn_off", "turn_on"):
            supplied_read_date = meter_read.get("read_date")
            read_date = _parse_date(supplied_read_date) if supplied_read_date is not None \
                else _parse_date(when.isoformat())
            raw_value = float(meter_read.get("register_reading"))
            cycle = self._open_cycle_for_route(meter.route_code) if meter is not None else None
            prior_value, prior_date = self._read_prior(meter)
            fields, error = self._compute_read(meter, address, cycle, read_date, raw_value, "manual_field_entry",
                                               read_type, prior_value, prior_date)
            if error is not None:
                return error
            fields["status"] = "pending"
            if cycle is None and fields.get("exception_codes"):
                fields["exception_codes"] = []
            read = self._commit_read(meter, address, cycle, fields,
                                     service_order_id=order.service_order_id,
                                     notes=f"Special read from {order.service_order_id}",
                                     reader_crew_id=order.assigned_crew_id or "")
            order.meter_read_id = read.read_id
            read_fields = read.model_dump()

        if not unable and order.order_type in ("meter_swap", "meter_installation") \
                and swap_in_meter is not None:
            initial = installed_meter_initial_reading
            if initial is None:
                initial = float(swap_in_meter.install_reading or 0.0)
            if float(initial) < 0:
                return self._invalid("installed_meter_initial_reading",
                                     "installed_meter_initial_reading must be zero or greater.")
            effective = when.date().isoformat()
            if order.order_type == "meter_swap" and swap_out_meter is not None:
                final_reading = removed_meter_final_reading
                if final_reading is None:
                    final_reading = float(swap_out_meter.last_reading_value or 0.0)
                if float(final_reading) < 0:
                    return self._invalid("removed_meter_final_reading",
                                         "removed_meter_final_reading must be zero or greater.")
                cycle = self._open_cycle_for_route(swap_out_meter.route_code)
                fields = {
                    "read_date": effective, "read_source": "manual_field_entry",
                    "read_type": "meter_change", "register_reading": float(final_reading),
                    "prior_register_reading": float(final_reading), "prior_read_date": order.created_at[:10],
                    "multiplier": float(swap_out_meter.multiplier), "consumption_units": 0.0,
                    "consumption_billing_units": 0.0, "reading_days": 0,
                    "average_daily_use_gallons": 0.0, "expected_consumption": 0.0,
                    "variance_percent": None, "exception_codes": [], "status": "pending",
                }
                read = self._commit_read(swap_out_meter, address, cycle, fields,
                                         service_order_id=order.service_order_id,
                                         notes="Meter change boundary read",
                                         reader_crew_id=order.assigned_crew_id or "")
                order.meter_read_id = read.read_id
                read_fields = read.model_dump()
                swap_out_meter.status = "removed_to_shop"
                swap_out_meter.service_address_id = None
                swap_out_meter.route_code = ""
                swap_out_meter.route_sequence = 0
                swap_out_meter.updated_at = now_str
                order.removed_meter_id = swap_out_meter.meter_id
                order.removed_meter_final_reading = float(final_reading)
                installation_rows.append(self._installation_row(
                    address.service_address_id, swap_out_meter.meter_id, "swap_out", effective,
                    0.0, float(final_reading), swap_out_meter.seal_number, swap_out_meter.endpoint_id or "",
                    order, "meter_swap"))
            swap_in_meter.status = "in_service"
            swap_in_meter.service_address_id = address.service_address_id
            swap_in_meter.route_code = address.route_code
            swap_in_meter.route_sequence = address.route_sequence
            swap_in_meter.install_date = effective
            swap_in_meter.install_reading = float(initial)
            swap_in_meter.last_reading_date = effective
            swap_in_meter.last_reading_value = float(initial)
            swap_in_meter.last_read_type = "initial"
            swap_in_meter.condition = "new" if swap_in_meter.condition == "new" else "serviceable"
            if new_seal_number:
                swap_in_meter.seal_number = new_seal_number
            swap_in_meter.seal_installed_date = effective
            if order.order_type == "meter_swap" and swap_out_meter is not None:
                old_endpoint = self.config.endpoints.get(swap_out_meter.endpoint_id or "")
                if new_endpoint_id:
                    replacement = self.config.endpoints.get(new_endpoint_id)
                    if replacement is None:
                        return self._err("NOT_FOUND", "No endpoint with that id.", 404,
                                         [{"field": "new_endpoint_id",
                                           "issue": f"'{new_endpoint_id}' is not a known endpoint."}])
                    if old_endpoint is not None:
                        old_endpoint.status = "replaced"
                        old_endpoint.meter_id = ""
                    replacement.meter_id = swap_in_meter.meter_id
                    replacement.status = "active"
                    swap_in_meter.endpoint_id = replacement.endpoint_id
                    swap_in_meter.endpoint_type = replacement.endpoint_type
                    swap_in_meter.remote_shutoff_capable = \
                        replacement.endpoint_type == "ami_remote_disconnect"
                    self._event("endpoint", replacement.endpoint_id, "endpoint_replaced", now_str,
                                notes=f"Bound to {swap_in_meter.meter_id}",
                                service_order_id=order.service_order_id)
                    order.new_endpoint_id = replacement.endpoint_id
                elif old_endpoint is not None:
                    old_endpoint.meter_id = swap_in_meter.meter_id
                    swap_in_meter.endpoint_id = old_endpoint.endpoint_id
                    swap_in_meter.endpoint_type = old_endpoint.endpoint_type
                    swap_in_meter.remote_shutoff_capable = \
                        old_endpoint.endpoint_type == "ami_remote_disconnect"
            elif new_endpoint_id:
                replacement = self.config.endpoints.get(new_endpoint_id)
                if replacement is None:
                    return self._err("NOT_FOUND", "No endpoint with that id.", 404,
                                     [{"field": "new_endpoint_id",
                                       "issue": f"'{new_endpoint_id}' is not a known endpoint."}])
                replacement.meter_id = swap_in_meter.meter_id
                replacement.status = "active"
                swap_in_meter.endpoint_id = replacement.endpoint_id
                swap_in_meter.endpoint_type = replacement.endpoint_type
                swap_in_meter.remote_shutoff_capable = replacement.endpoint_type == "ami_remote_disconnect"
                order.new_endpoint_id = replacement.endpoint_id
            swap_in_meter.updated_at = now_str
            address.meter_id = swap_in_meter.meter_id
            address.updated_at = now_str
            order.installed_meter_id = swap_in_meter.meter_id
            order.installed_meter_initial_reading = float(initial)
            order.new_seal_number = new_seal_number or swap_in_meter.seal_number
            installation_rows.append(self._installation_row(
                address.service_address_id, swap_in_meter.meter_id,
                "swap_in" if order.order_type == "meter_swap" else "install", effective,
                float(initial), 0.0, order.new_seal_number, swap_in_meter.endpoint_id or "",
                order, "meter_swap" if order.order_type == "meter_swap" else "new_service"))
            if order.order_type == "meter_swap":
                self._event("meter", swap_out_meter.meter_id, "meter_removed", now_str,
                            notes=f"Removed by {order.service_order_id}",
                            service_order_id=order.service_order_id, meter_id=swap_out_meter.meter_id)
            self._event("meter", swap_in_meter.meter_id, "meter_installed", now_str,
                        notes=f"Installed by {order.service_order_id}",
                        service_order_id=order.service_order_id, meter_id=swap_in_meter.meter_id)

        if not unable and order.order_type == "meter_removal" and meter is not None:
            effective = when.date().isoformat()
            final_reading = removed_meter_final_reading
            if final_reading is None:
                final_reading = float(meter.last_reading_value or 0.0)
            installation_rows.append(self._installation_row(
                address.service_address_id, meter.meter_id, "remove", effective, 0.0,
                float(final_reading), meter.seal_number, meter.endpoint_id or "", order,
                "vacancy_removal"))
            meter.status = "removed_to_shop"
            meter.service_address_id = None
            meter.route_code = ""
            meter.route_sequence = 0
            meter.updated_at = now_str
            address.meter_id = None
            address.service_status = "off_vacant"
            address.updated_at = now_str
            order.removed_meter_id = meter.meter_id
            order.removed_meter_final_reading = float(final_reading)
            self._event("meter", meter.meter_id, "meter_removed", now_str,
                        notes=f"Removed by {order.service_order_id}",
                        service_order_id=order.service_order_id, meter_id=meter.meter_id)

        if not unable and order.order_type == "turn_off":
            if order.service_order_source == "collections" or address.account_status == "collections":
                address.service_status = "off_for_nonpayment"
            else:
                address.service_status = "off_customer_request"
            if premise_contact_name:
                order.premise_contact_name = premise_contact_name
            address.updated_at = now_str
        if not unable and order.order_type == "restricted_flow":
            address.service_status = "restricted_flow"
            address.updated_at = now_str
        if not unable and order.order_type == "turn_on":
            address.service_status = "in_service"
            address.updated_at = now_str

        if not unable and order.order_type == "endpoint_swap":
            if not new_endpoint_id:
                return self._invalid("new_endpoint_id", "an endpoint_swap requires new_endpoint_id.")
            replacement = self.config.endpoints.get(new_endpoint_id)
            if replacement is None:
                return self._err("NOT_FOUND", "No endpoint with that id.", 404,
                                 [{"field": "new_endpoint_id",
                                   "issue": f"'{new_endpoint_id}' is not a known endpoint."}])
            if meter is not None:
                previous = self.config.endpoints.get(meter.endpoint_id or "")
                if previous is not None:
                    previous.status = "replaced"
                    previous.meter_id = ""
                replacement.meter_id = meter.meter_id
                replacement.status = "active"
                meter.endpoint_id = replacement.endpoint_id
                meter.endpoint_type = replacement.endpoint_type
                meter.remote_shutoff_capable = replacement.endpoint_type == "ami_remote_disconnect"
                meter.updated_at = now_str
                order.new_endpoint_id = replacement.endpoint_id
                self._event("endpoint", replacement.endpoint_id, "endpoint_replaced", now_str,
                            notes=f"Bound to {meter.meter_id}", service_order_id=order.service_order_id)

        order.completion_code = completion_code
        order.work_performed = work_performed or ""
        order.findings = findings or ""
        order.labor_hours = float(labor_hours) if labor_hours is not None else 0.0
        order.parts_used = built_parts
        order.photo_refs = list(photo_refs) if photo_refs else []
        order.completed_at = _fmt_dt(when)
        order.updated_at = now_str
        if premise_contact_name:
            order.premise_contact_name = premise_contact_name
        if leak_location_code:
            order.leak_location_code = leak_location_code
        if leak_side:
            order.leak_side = leak_side
        if leak_flow_gallons_per_day is not None:
            order.leak_flow_gallons_per_day = float(leak_flow_gallons_per_day)

        if unable:
            order.status = "unable_to_complete"
            order.unable_to_complete_reason = unable_to_complete_reason or ""
        else:
            order.status = "completed"

        for appointment in self.config.appointments.values():
            if appointment.service_order_id == order.service_order_id \
                    and appointment.status in ("scheduled", "confirmed"):
                appointment.status = "met"

        if not unable and follow_up_type:
            if follow_up_type == "leak_recheck":
                due_date = (when.date() + timedelta(days=policy.leak_recheck_days))
            elif follow_up_type == "leak_repair":
                due_date = self._sla_due("leak_repair", "urgent", when).date()
            else:
                due_date = self._sla_due(follow_up_type, "urgent", when).date()
            effective_type = follow_up_type
            ok, created = self._create_order(
                order_type=effective_type, service_address_id=order.service_address_id,
                priority=None, source="field_discovery",
                description=f"Follow-up to {order.service_order_id} ({order.order_type}).",
                meter_id=order.meter_id, related_order_id=order.service_order_id,
                created_by="operator.field")
            if not ok:
                if order.order_type == "leak_investigation" and order.leak_side == "utility":
                    return self._err("FOLLOW_UP_REQUIRED",
                                     "A utility-side leak completion requires its leak_repair follow-up.", 409,
                                     [{"field": "follow_up_order_type",
                                       "issue": created.get("error", {}).get("message", "follow-up could not "
                                                                                        "be created."),
                                       "rule": "R13 leaks"}])
                return created
            order.follow_up_required = True
            order.follow_up_order_type = effective_type
            order.follow_up_order_id = created["service_order_id"]
            order.follow_up_due_date = due_date.isoformat()
            follow_up_created = created

        if unable:
            self._event("service_order", order.service_order_id, "order_completed", now_str,
                        notes=f"returned unable to complete: {completion_code}",
                        service_order_id=order.service_order_id, meter_id=order.meter_id)
        else:
            self._event("service_order", order.service_order_id, "order_completed", now_str,
                        notes=f"{completion_code}: {work_performed or ''}".strip(),
                        service_order_id=order.service_order_id, meter_id=order.meter_id)

        result = {
            "service_order_id": order.service_order_id, "status": order.status,
            "order_type": order.order_type, "completion_code": completion_code,
            "completed_at": order.completed_at,
            "labor_hours": order.labor_hours,
            "work_performed": order.work_performed, "findings": order.findings,
            "premise_contact_name": order.premise_contact_name,
            "meter_read": read_fields,
            "installation_records": [r.installation_id for r in installation_rows],
            "follow_up": follow_up_created or None,
            "service_address": {
                "service_address_id": address.service_address_id,
                "service_status": address.service_status,
                "meter_id": address.meter_id,
            },
        }
        if order.removed_meter_id:
            removed = self.config.meters.get(order.removed_meter_id)
            result["removed_meter"] = {
                "meter_id": order.removed_meter_id,
                "final_reading": order.removed_meter_final_reading,
                "status": removed.status if removed else "",
            }
        if order.installed_meter_id:
            installed = self.config.meters.get(order.installed_meter_id)
            result["installed_meter"] = {
                "meter_id": order.installed_meter_id,
                "initial_reading": order.installed_meter_initial_reading,
                "next_test_due_date": installed.next_test_due_date if installed else "",
                "status": installed.status if installed else "",
            }
        if order.new_seal_number:
            result["new_seal_number"] = order.new_seal_number
        if unable:
            result["unable_to_complete_reason"] = order.unable_to_complete_reason
        return result

    def _installation_row(self, service_address_id: str, meter_id: str, action: str,
                          effective_date: str, initial_reading: float, final_reading: float,
                          seal_number: str, endpoint_id: str, order: ServiceOrder,
                          reason_code: str) -> MeterInstallationRecord:
        installation_id = self._alloc("installation_seq", "MI-", 7,
                                      set(self.config.installation_records.keys()))
        record = MeterInstallationRecord(
            installation_id=installation_id, service_address_id=service_address_id,
            meter_id=meter_id, action=action, effective_date=effective_date,
            initial_reading=float(initial_reading), final_reading=float(final_reading),
            seal_number=seal_number or "", endpoint_id=endpoint_id or "",
            performed_by_order_id=order.service_order_id,
            performed_by_crew_id=order.assigned_crew_id or "", reason_code=reason_code,
            notes=f"Recorded by {order.service_order_id}", created_at=self._now_str())
        self.config.installation_records[installation_id] = record
        return record

    @tool
    def cancel_service_order(self, service_order_id: Optional[str] = None,
                             reason_code: Optional[str] = None, notes: Optional[str] = None,
                             cancelled_at: Optional[str] = None) -> dict:
        """Void an order that should not be worked.

        Args:
            service_order_id: Order to cancel.
            reason_code: Reason from cancellation_reasons.
            notes: Free text.
            cancelled_at: Cancellation timestamp.

        Returns:
            Dictionary with the cancelled order, or an error envelope.
        """
        order = self.config.service_orders.get(service_order_id or "")
        if order is None:
            return self._err("SERVICE_ORDER_NOT_FOUND", "No service order with that id.", 404)
        if order.status in ("completed", "unable_to_complete", "cancelled"):
            return self._err("SERVICE_ORDER_TERMINAL", f"A {order.status} order cannot be cancelled.", 409,
                             [{"field": "status", "issue": f"{order.status} is terminal.",
                               "rule": "ServiceOrder lifecycle"}])
        if order.status not in ("open", "assigned", "dispatched"):
            return self._err("ORDER_INVALID_TRANSITION",
                             f"An order in status {order.status} cannot be cancelled.", 409,
                             [{"field": "status", "issue": f"cancellation is allowed from open, assigned or "
                                                           f"dispatched; found {order.status}."}])
        if not reason_code:
            return self._err("CANCELLATION_REASON_REQUIRED",
                             "A cancellation reason code is required.", 409,
                             [{"field": "reason_code",
                               "issue": "supply a code from cancellation_reasons."}])
        if reason_code not in CANCELLATION_REASONS:
            return self._invalid("reason_code", f"'{reason_code}' is not a valid cancellation reason.",
                                 "reference_data.cancellation_reasons")
        when = _parse_dt(cancelled_at) if cancelled_at is not None else self._now()
        if when is None:
            return self._invalid("cancelled_at", "cancelled_at must be an ISO-8601 timestamp")
        order.status = "cancelled"
        order.cancelled_at = _fmt_dt(when)
        order.updated_at = self._now_str()
        cancelled_appointments = []
        for appointment in self.config.appointments.values():
            if appointment.service_order_id == order.service_order_id \
                    and appointment.status in ("scheduled", "confirmed"):
                appointment.status = "cancelled"
                cancelled_appointments.append(appointment.model_dump())
        self._event("service_order", order.service_order_id, "order_cancelled", _fmt_dt(when),
                    notes=f"{reason_code}: {notes or ''}".strip(),
                    service_order_id=order.service_order_id, meter_id=order.meter_id)
        current = cancelled_appointments[0] if cancelled_appointments else None
        return {"service_order_id": order.service_order_id, "status": order.status,
                "cancelled_at": order.cancelled_at, "reason_code": reason_code,
                "appointment": current}

    @tool
    def record_meter_test(self, meter_id: Optional[str] = None, test_date: Optional[str] = None,
                          test_type: Optional[str] = None, test_reason: Optional[str] = None,
                          flow_rates_tested_gpm: Optional[List[float]] = None,
                          low_flow_accuracy_percent: Optional[float] = None,
                          normal_flow_accuracy_percent: Optional[float] = None,
                          high_flow_accuracy_percent: Optional[float] = None,
                          result: Optional[str] = None, disposition: Optional[str] = None,
                          test_bench_id: Optional[str] = None, tested_by: Optional[str] = None,
                          certificate_number: Optional[str] = None, customer_requested: bool = False,
                          test_fee_usd: Optional[float] = None,
                          create_replacement_order: Optional[bool] = None,
                          notes: Optional[str] = None) -> dict:
        """Record an accuracy test, update the meter's statutory test dates and start a
        replacement when it fails.

        Args:
            meter_id: Meter under test.
            test_date: Date of the test.
            test_type: bench, field_test_kit, removed_meter or in_service_verification.
            test_reason: Trigger for the test.
            flow_rates_tested_gpm: Flow points tested in gallons per minute.
            low_flow_accuracy_percent: Signed low-flow error.
            normal_flow_accuracy_percent: Signed normal-flow error.
            high_flow_accuracy_percent: Signed high-flow error.
            result: passed, failed_low_flow, failed_normal_flow, failed_high_flow or unable_to_test.
            disposition: returned_to_service, adjusted_and_reinstalled, replaced,
                condemned_scrapped or pending_replacement.
            test_bench_id: Where the test was run.
            tested_by: Who ran the test.
            certificate_number: Test certificate.
            customer_requested: Whether the customer requested the test.
            test_fee_usd: Fee charged for the test.
            create_replacement_order: Create a meter_swap order on a failing result.
            notes: Free text.

        Returns:
            Dictionary with the recorded test and the meter state, or an error envelope.
        """
        meter = self.config.meters.get(meter_id or "")
        if meter is None:
            return self._err("METER_NOT_FOUND", "No meter with that id.", 404)
        parsed_date = _parse_date(test_date) if test_date is not None else self._today()
        if parsed_date is None:
            return self._invalid("test_date", "test_date must be an ISO-8601 date")
        if parsed_date > self._today():
            return self._err("METER_TEST_DATE_IN_FUTURE", "A test date may not be in the future.", 422,
                             [{"field": "test_date",
                               "issue": f"{parsed_date.isoformat()} is after the desk date "
                                        f"{self._today().isoformat()}.", "rule": "R14 meter testing"}])
        if test_type not in ("bench", "field_test_kit", "removed_meter", "in_service_verification"):
            return self._invalid("test_type", f"'{test_type}' is not a valid test_type.",
                                 "reference_data.test_types")
        if test_reason not in ("periodic_program", "customer_complaint_high_bill", "customer_request",
                               "stopped_meter_report", "leak_survey_finding", "damage_investigation",
                               "post_repair_verification", "new_meter_acceptance"):
            return self._invalid("test_reason", f"'{test_reason}' is not a valid test_reason.")
        if result not in ("passed", "failed_low_flow", "failed_normal_flow", "failed_high_flow",
                          "unable_to_test"):
            return self._invalid("result", f"'{result}' is not a valid test result.")
        if disposition not in ("returned_to_service", "adjusted_and_reinstalled", "replaced",
                               "condemned_scrapped", "pending_replacement"):
            return self._invalid("disposition", f"'{disposition}' is not a valid disposition.")
        tolerance = self._tolerance(float(meter.meter_size_inches))
        failed = result.startswith("failed")
        if failed:
            readings = [v for v in (low_flow_accuracy_percent, normal_flow_accuracy_percent,
                                    high_flow_accuracy_percent) if v is not None]
            if not readings:
                return self._err("TOLERANCE_MISSING",
                                 "A failing result requires the measured flow accuracies.", 409,
                                 [{"field": "low_flow_accuracy_percent",
                                   "issue": "supply at least one flow accuracy percent."}])
        if test_fee_usd is not None and float(test_fee_usd) < 0:
            return self._invalid("test_fee_usd", "test_fee_usd must be zero or greater")
        if flow_rates_tested_gpm is not None:
            if not isinstance(flow_rates_tested_gpm, list) or any(
                    not isinstance(v, (int, float)) for v in flow_rates_tested_gpm):
                return self._invalid("flow_rates_tested_gpm",
                                     "flow_rates_tested_gpm must be a list of numbers.")
        if failed and disposition not in ("replaced", "condemned_scrapped", "pending_replacement"):
            return self._invalid("disposition",
                                 "a meter outside tolerance must be replaced, condemned or pending "
                                 "replacement.")
        should_create = create_replacement_order if create_replacement_order is not None else failed
        replacement = {}
        if failed and should_create and meter.service_address_id:
            ok, created = self._create_order(
                order_type="meter_swap", service_address_id=meter.service_address_id,
                priority=None, source="preventive_program",
                description=f"Meter accuracy failure recorded on {parsed_date.isoformat()} "
                            f"({result}).",
                meter_id=meter.meter_id, created_by="operator.field")
            if not ok:
                return created
            replacement = created
        test_id = self._alloc("test_seq", f"MT-{parsed_date.year}-", 6,
                              set(self.config.meter_tests.keys()))
        interval = self._test_interval_years(float(meter.meter_size_inches))
        next_due = _add_months(parsed_date, interval * 12)
        record = MeterTest(
            test_id=test_id, meter_id=meter.meter_id,
            service_address_id=meter.service_address_id or "", test_date=parsed_date.isoformat(),
            test_type=test_type, test_reason=test_reason, test_bench_id=test_bench_id or "",
            tested_by=tested_by or "", flow_rates_tested_gpm=list(flow_rates_tested_gpm or []),
            low_flow_accuracy_percent=low_flow_accuracy_percent,
            normal_flow_accuracy_percent=normal_flow_accuracy_percent,
            high_flow_accuracy_percent=high_flow_accuracy_percent, tolerance_percent=tolerance,
            result=result, disposition=disposition, customer_requested=bool(customer_requested),
            test_fee_usd=float(test_fee_usd) if test_fee_usd is not None else 0.0,
            fee_credited_to_customer=bool(customer_requested and failed),
            replacement_order_id=replacement.get("service_order_id", ""),
            certificate_number=certificate_number or "", notes=notes or "")
        self.config.meter_tests[test_id] = record
        meter.last_test_date = parsed_date.isoformat()
        meter.next_test_due_date = next_due.isoformat()
        meter.test_interval_years = interval
        if disposition == "condemned_scrapped":
            meter.status = "condemned_scrapped"
            meter.condition = "unserviceable"
        elif failed:
            if meter.service_address_id:
                meter.condition = "unserviceable"
            else:
                meter.status = "in_test_bench"
                meter.condition = "unserviceable"
        elif meter.status == "in_test_bench":
            meter.status = "in_service" if meter.service_address_id else "removed_to_shop"
            meter.condition = "serviceable"
        meter.updated_at = self._now_str()
        self._event("meter", meter.meter_id, "test_recorded", self._now_str(),
                    actor_id=tested_by or "meter_shop_bench", notes=f"{result}/{disposition}",
                    service_order_id=replacement.get("service_order_id", ""), meter_id=meter.meter_id)
        return {
            "test_id": test_id, "meter_id": meter.meter_id, "test_date": record.test_date,
            "result": result, "disposition": disposition, "tolerance_percent": tolerance,
            "customer_requested": record.customer_requested,
            "fee_credited_to_customer": record.fee_credited_to_customer,
            "meter": {"last_test_date": meter.last_test_date,
                      "next_test_due_date": meter.next_test_due_date, "status": meter.status,
                      "condition": meter.condition},
            "replacement_order_id": record.replacement_order_id,
            "replacement_order": replacement or None,
        }

    # ------------------------------------------------------------------ deadlines & audit

    def _order_route_code(self, order: ServiceOrder) -> str:
        meter = self.config.meters.get(order.meter_id or "")
        if meter is not None and meter.route_code:
            return meter.route_code
        address = self.config.service_addresses.get(order.service_address_id or "")
        return address.route_code if address is not None else ""

    def _order_sla_deadline(self, order: ServiceOrder) -> dict:
        due = _parse_dt(order.due_at)
        now = self._now()
        basis = order.due_at
        route = self._order_route_code(order)
        if due is None:
            return {"category": "service_order_sla", "subject_type": "service_order",
                    "subject_id": order.service_order_id, "obligation": "Dispatch within SLA",
                    "basis_field": "due_at", "basis_at": basis, "due_at": basis,
                    "days_remaining": 0, "hours_remaining": 0,
                    "status": "on_track" if order.status not in ("completed",) else "met",
                    "consequence": "A missed SLA is a compliance violation",
                    "citation": f"order_types.{order.order_type}.sla_hours",
                    "_route_code": route, "_crew_id": order.assigned_crew_id}
        hours = int((due - now).total_seconds() // 3600)
        if order.status in ("completed", "unable_to_complete", "cancelled"):
            status = "met"
        elif due < now:
            status = "overdue"
        elif (due - now).days <= self._policy().due_soon_days:
            status = "due_soon"
        else:
            status = "on_track"
        return {"category": "service_order_sla", "subject_type": "service_order",
                "subject_id": order.service_order_id,
                "obligation": f"{order.priority} {order.order_type} within SLA",
                "basis_field": "due_at", "basis_at": basis, "due_at": basis,
                "days_remaining": (due.date() - now.date()).days, "hours_remaining": hours,
                "status": status,
                "consequence": "A missed SLA is a compliance violation",
                "citation": f"order_types.{order.order_type}.sla_hours",
                "_route_code": route, "_crew_id": order.assigned_crew_id}

    def _collect_deadlines(self) -> List[dict]:
        """Recompute every dated obligation from the clock and policy."""
        now = self._now()
        today = now.date()
        rows: List[dict] = []
        policy = self._policy()
        due_soon = policy.due_soon_days

        def add(category, subject_type, subject_id, obligation, basis_field, basis_at, due_at,
                consequence, citation, route_code="", crew_id=""):
            due_dt = _parse_dt(due_at)
            if due_dt is None:
                due_date = _parse_date(due_at)
                due_dt = datetime.combine(due_date, SHIFT_END) if due_date else None
            if due_dt is None:
                return
            hours = int((due_dt - now).total_seconds() // 3600)
            if due_dt < now:
                status = "overdue"
            elif (due_dt.date() - today).days <= due_soon:
                status = "due_soon"
            else:
                status = "on_track"
            rows.append({"category": category, "subject_type": subject_type, "subject_id": subject_id,
                         "obligation": obligation, "basis_field": basis_field, "basis_at": basis_at,
                         "due_at": due_at, "days_remaining": (due_dt.date() - today).days,
                         "hours_remaining": hours, "status": status, "consequence": consequence,
                         "citation": citation, "_route_code": route_code, "_crew_id": crew_id})

        for cycle in sorted(self.config.read_cycles.values(), key=lambda c: c.cycle_id):
            if cycle.status == "exported":
                continue
            add("read_window_close", "read_cycle", cycle.cycle_id,
                f"Complete {cycle.route_code} reads for period {cycle.period_label}",
                "read_window_end", cycle.read_window_end, cycle.read_window_end,
                "Missed reads push the route to the next cycle and delay billing",
                "policy_windows.read_window_days", route_code=cycle.route_code)
            add("read_export_due", "read_cycle", cycle.cycle_id,
                "Export validated reads to billing", "export_due_date", cycle.export_due_date,
                cycle.export_due_date, "Late export delays the bimonthly billing run",
                "policy_windows.read_export_deadline_days", route_code=cycle.route_code)
            for read in self._counted_reads(cycle.cycle_id):
                if read.status != "exception":
                    continue
                add("unresolved_read_exception", "meter_read", read.read_id,
                    f"Resolve {'/'.join(read.exception_codes)} exception before billing export",
                    "status", cycle.export_due_date, cycle.export_due_date,
                    "The whole route cannot be exported while an exception is open",
                    "R5 export gate", route_code=cycle.route_code)
        for order in sorted(self.config.service_orders.values(), key=lambda o: o.service_order_id):
            if order.status in ("completed", "unable_to_complete", "cancelled"):
                continue
            rows.append(self._sla_row_only(order))
            if order.order_type == "turn_on":
                created = _parse_dt(order.created_at)
                if created is not None:
                    add("restoration_sla", "service_order", order.service_order_id,
                        "Restore service within the restoration window", "created_at",
                        order.created_at, _fmt_dt(created + timedelta(hours=policy.restoration_hours)),
                        "Restorations outside the window must be re-authorized",
                        "policy_windows.restoration_hours", route_code=self._order_route_code(order),
                        crew_id=order.assigned_crew_id)
            if order.attempts_count > 0:
                add("no_access_followup", "service_order", order.service_order_id,
                    f"No-access attempt {order.attempts_count} of "
                    f"{policy.no_access_attempts_max} needs a follow-up visit",
                    "attempts_count", str(order.attempts_count), order.due_at,
                    "After the permitted attempts the order may only be returned",
                    "policy_windows.no_access_attempts_max",
                    route_code=self._order_route_code(order), crew_id=order.assigned_crew_id)
        for order in sorted(self.config.service_orders.values(), key=lambda o: o.service_order_id):
            if order.status == "unable_to_complete" and order.completed_at:
                base = _parse_dt(order.completed_at)
                if base is not None:
                    add("returned_order_review", "service_order", order.service_order_id,
                        "Supervisor review of a returned order", "completed_at", order.completed_at,
                        _fmt_dt(base + timedelta(hours=policy.returned_order_review_hours)),
                        "Unreviewed returns accumulate as open work",
                        "policy_windows.returned_order_review_hours",
                        route_code=self._order_route_code(order), crew_id=order.assigned_crew_id)
            if order.follow_up_required and order.follow_up_due_date:
                add("leak_followup_due", "service_order", order.service_order_id,
                    f"{order.follow_up_order_type} follow-up to {order.service_order_id}",
                    "follow_up_due_date", order.follow_up_due_date, order.follow_up_due_date,
                    "An unrepaired leak escalates to the distribution supervisor",
                    "policy_windows.leak_recheck_days", crew_id=order.assigned_crew_id)
        for appointment in sorted(self.config.appointments.values(), key=lambda a: a.appointment_id):
            if appointment.status in ("scheduled", "confirmed") and not appointment.customer_notified:
                add("appointment_reminder", "appointment", appointment.appointment_id,
                    "Send the customer appointment reminder", "reminder_due_at",
                    appointment.reminder_due_at, appointment.reminder_due_at,
                    "An unreminded customer is likely to miss the window",
                    "policy_windows.appointment_reminder_hours")
            if appointment.status == "missed":
                base = _parse_dt(appointment.appointment_date) or now
                add("appointment_missed_followup", "appointment", appointment.appointment_id,
                    "Reschedule a missed appointment within one business day", "appointment_date",
                    appointment.appointment_date, _fmt_dt(base + timedelta(days=1)),
                    "The order becomes unable to complete if it is not rescheduled",
                    "R11 appointments")
        for meter in sorted(self.config.meters.values(), key=lambda m: m.meter_id):
            if meter.status == "in_service" and meter.next_test_due_date:
                interval = self._test_interval_years(float(meter.meter_size_inches))
                add("meter_test_due", "meter", meter.meter_id,
                    f"Periodic accuracy test ({meter.meter_size_inches:g} in., {interval}-year interval)",
                    "next_test_due_date", meter.next_test_due_date, meter.next_test_due_date,
                    "The meter may not be reinstalled in service past its test due date",
                    "policy_windows.meter_test_interval_years", route_code=meter.route_code)
        for device in sorted(self.config.endpoints.values(), key=lambda e: e.endpoint_id):
            if device.status in ("removed", "replaced", "failed"):
                continue
            last = _parse_dt(device.last_transmission_at)
            if last is None:
                continue
            due = last + timedelta(days=policy.endpoint_offline_days)
            if due <= now or device.battery_level_percent < 20:
                add("endpoint_health", "endpoint", device.endpoint_id,
                    "Restore endpoint telemetry or replace the device", "last_transmission_at",
                    device.last_transmission_at, _fmt_dt(due),
                    "An offline endpoint blocks reads and alerts",
                    "policy_windows.endpoint_offline_days")
        for alert in sorted(self.config.alerts.values(), key=lambda a: a.alert_id):
            if alert.status not in ("open", "under_review"):
                continue
            detected = _parse_dt(alert.detected_at)
            if detected is None:
                continue
            window = float(alert.window_hours or 24)
            add("consumption_alert_open", "consumption_alert", alert.alert_id,
                f"Act on the open {alert.alert_type} alert", "detected_at", alert.detected_at,
                _fmt_dt(detected + timedelta(hours=window)),
                "An unworked alert becomes a leak or a lost-revenue claim",
                "R13 leaks")
        for route in sorted(self.config.routes.values(), key=lambda r: r.route_code):
            if route.status != "active":
                continue
            if self._open_cycle_for_route(route.route_code) is not None:
                continue
            add("cycle_not_scheduled", "read_cycle", f"ROUTE-{route.route_code}",
                f"Schedule the {route.route_code} read cycle", "next_scheduled_read_date",
                route.next_scheduled_read_date, route.next_scheduled_read_date,
                "The route slips to the next billing period",
                "R16 route cursor", route_code=route.route_code, crew_id=route.assigned_crew_id)
        rows.sort(key=lambda r: (r["due_at"], r["category"], r["subject_id"]))
        return rows

    def _sla_row_only(self, order: ServiceOrder) -> dict:
        deadline = self._order_sla_deadline(order)
        return deadline

    def _deadline_row(self, row: dict) -> dict:
        cleaned = {k: v for k, v in row.items() if not k.startswith("_")}
        return cleaned

    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_type: Optional[str] = None,
                       subject_id: Optional[str] = None, route_code: Optional[str] = None,
                       crew_id: Optional[str] = None, horizon_days: int = 14,
                       include_overdue: bool = True, limit: int = 50) -> dict:
        """Recompute the dated-obligation inventory across every clock the desk runs.

        Args:
            category: Filter by deadline category.
            subject_type: Filter by subject entity class.
            subject_id: Filter by subject id.
            route_code: Filter by read route.
            crew_id: Filter by crew.
            horizon_days: Forward horizon in days.
            include_overdue: Include obligations already past due.
            limit: Maximum rows returned.

        Returns:
            Dictionary with the deadline rows, each carrying its citation and consequence.
        """
        if horizon_days is None or horizon_days < 0:
            return self._invalid("horizon_days", "horizon_days must be zero or greater")
        if limit is None or limit < 1:
            return self._invalid("limit", "limit must be >= 1")
        horizon_end = self._today() + timedelta(days=horizon_days)
        rows = self._collect_deadlines()
        selected = []
        for row in rows:
            if category and row["category"] != category:
                continue
            if subject_type and row["subject_type"] != subject_type:
                continue
            if subject_id and row["subject_id"] != subject_id:
                continue
            if route_code and row.get("_route_code") != route_code:
                continue
            if crew_id and row.get("_crew_id") != crew_id:
                continue
            due = _parse_date(row["due_at"])
            overdue = row["status"] == "overdue"
            if overdue and not include_overdue:
                continue
            if not overdue and (due is None or due > horizon_end):
                continue
            selected.append(row)
        selected = selected[:limit]
        out = []
        for index, row in enumerate(selected, start=1):
            payload = self._deadline_row(row)
            payload["deadline_id"] = f"DL-{index:04d}"
            out.append(payload)
        return {"generated_at": self._now_str(), "as_of_date": self._today().isoformat(),
                "horizon_days": horizon_days, "total": len(out), "deadlines": out}

    @tool
    def check_field_service_compliance(self, as_of_date: Optional[str] = None,
                                       route_code: Optional[str] = None, crew_id: Optional[str] = None,
                                       service_address_id: Optional[str] = None,
                                       service_order_id: Optional[str] = None,
                                       horizon_days: int = 14) -> dict:
        """Recompute every clock and cross-check the desk records for violations and warnings.

        Args:
            as_of_date: Audit date (defaults to the desk date).
            route_code: Scope to a read route.
            crew_id: Scope to a crew.
            service_address_id: Scope to a premise.
            service_order_id: Scope to an order.
            horizon_days: Forward horizon for warnings.

        Returns:
            Dictionary with violations, warnings and a passed flag.
        """
        as_of = _parse_date(as_of_date) if as_of_date is not None else self._today()
        if as_of is None:
            return self._invalid("as_of_date", "as_of_date must be an ISO-8601 date")
        if horizon_days is None or horizon_days < 0:
            return self._invalid("horizon_days", "horizon_days must be zero or greater")
        policy = self._policy()
        violations = []
        warnings = []

        def order_in_scope(order: ServiceOrder) -> bool:
            if route_code:
                meter = self.config.meters.get(order.meter_id or "")
                address = self.config.service_addresses.get(order.service_address_id or "")
                route = meter.route_code if meter is not None else (
                    address.route_code if address is not None else "")
                if route != route_code:
                    return False
            if crew_id and order.assigned_crew_id != crew_id:
                return False
            if service_address_id and order.service_address_id != service_address_id:
                return False
            if service_order_id and order.service_order_id != service_order_id:
                return False
            return True

        for cycle in sorted(self.config.read_cycles.values(), key=lambda c: c.cycle_id):
            if route_code and cycle.route_code != route_code:
                continue
            stats = self._cycle_stats(cycle)
            if cycle.status != "exported":
                due = _parse_date(cycle.export_due_date)
                if due is not None and due < as_of:
                    violations.append({
                        "code": "CYCLE_PAST_EXPORT_DUE", "subject_type": "read_cycle",
                        "subject_id": cycle.cycle_id,
                        "detail": f"{cycle.cycle_id} was due for export on {cycle.export_due_date} and "
                                  f"is still {cycle.status}.",
                        "citation": "policy_windows.read_export_deadline_days",
                        "remedy": "resolve every exception and export the cycle."})
                if stats["unresolved_exception_count"]:
                    violations.append({
                        "code": "UNRESOLVED_READ_EXCEPTION", "subject_type": "read_cycle",
                        "subject_id": cycle.cycle_id,
                        "detail": f"{stats['unresolved_exception_count']} reads carry unresolved "
                                  f"exceptions; the cycle cannot be exported.",
                        "citation": "R5 export gate",
                        "remedy": "resolve_read_exception per read, or create a reread order."})
                window_end = _parse_date(cycle.read_window_end)
                if window_end is not None and window_end < as_of and stats["missing_meter_ids"]:
                    violations.append({
                        "code": "MISSING_READ_AT_WINDOW_CLOSE", "subject_type": "read_cycle",
                        "subject_id": cycle.cycle_id,
                        "detail": f"{len(stats['missing_meter_ids'])} in-service meters on "
                                  f"{cycle.route_code} have no read after the window closed on "
                                  f"{cycle.read_window_end}.",
                        "citation": "policy_windows.read_window_days",
                        "remedy": "record the missing reads or an accepted estimate."})
            for read in self._counted_reads(cycle.cycle_id):
                read_day = _parse_date(read.read_date)
                if read_day is None:
                    continue
                if not (cycle.read_window_start <= read.read_date <= cycle.read_window_end) \
                        and read.status not in ("exported",):
                    warnings.append({
                        "code": "READ_OUTSIDE_WINDOW", "subject_type": "meter_read",
                        "subject_id": read.read_id,
                        "detail": f"read dated {read.read_date} is outside "
                                  f"{cycle.read_window_start}..{cycle.read_window_end}.",
                        "citation": "policy_windows.read_window_days"})

        for order in sorted(self.config.service_orders.values(), key=lambda o: o.service_order_id):
            if not order_in_scope(order):
                continue
            if order.status in ("completed", "unable_to_complete", "cancelled"):
                if order.status == "completed" and order.order_type == "turn_off":
                    completed = _parse_date(order.completed_at)
                    if completed is not None:
                        blackout = self._blackout_reason(completed)
                        if blackout:
                            violations.append({
                                "code": "DISCONNECT_BLACKOUT_RISK", "subject_type": "service_order",
                                "subject_id": order.service_order_id,
                                "detail": f"disconnect completed {completed.isoformat()} which is a "
                                          f"{blackout}.",
                                "citation": "policy_windows.shutoff_blackout_weekdays",
                                "remedy": "reconnect and re-notice, or document the exception."})
                        notice = _parse_date(order.notice_served_date)
                        if notice is not None and (completed - notice).days < policy.shutoff_notice_days:
                            violations.append({
                                "code": "DISCONNECT_NOTICE_SHORT", "subject_type": "service_order",
                                "subject_id": order.service_order_id,
                                "detail": f"notice served {notice.isoformat()}, disconnected "
                                          f"{completed.isoformat()}: "
                                          f"{(completed - notice).days} days.",
                                "citation": "policy_windows.shutoff_notice_days",
                                "remedy": "restore service and re-notice."})
                if order.status == "completed" and order.order_type == "leak_investigation" \
                        and order.leak_side == "customer" \
                        and (order.leak_flow_gallons_per_day or 0) > policy.leak_waste_threshold_gpd \
                        and not order.follow_up_order_id:
                    violations.append({
                        "code": "LEAK_FOLLOWUP_MISSING", "subject_type": "service_order",
                        "subject_id": order.service_order_id,
                        "detail": "customer-side leak above the waste threshold completed without a "
                                  "leak_recheck follow-up.",
                        "citation": "R13 leaks", "remedy": "create the leak_recheck order."})
                if order.status == "unable_to_complete" and order.completed_at:
                    base = _parse_dt(order.completed_at)
                    if base is not None and base + timedelta(
                            hours=policy.returned_order_review_hours) < self._now():
                        violations.append({
                            "code": "RETURNED_ORDER_UNREVIEWED", "subject_type": "service_order",
                            "subject_id": order.service_order_id,
                            "detail": f"returned unable to complete at {order.completed_at} with no "
                                      f"supervisor review inside "
                                      f"{policy.returned_order_review_hours} hours.",
                            "citation": "policy_windows.returned_order_review_hours",
                            "remedy": "review the return and open a follow-up or close the work."})
                continue
            if route_code and self._order_route_code(order) != route_code:
                continue
            due = _parse_dt(order.due_at)
            if due is not None and due.date() < as_of:
                violations.append({
                    "code": "ORDER_PAST_SLA", "subject_type": "service_order",
                    "subject_id": order.service_order_id,
                    "detail": f"{order.priority} {order.order_type} due {order.due_at}, still "
                              f"{order.status}.",
                    "citation": f"order_types.{order.order_type}.sla_hours",
                    "remedy": "assign and dispatch, or cancel with a reason code."})
            elif not order.assigned_crew_id:
                warnings.append({
                    "code": "ORDER_UNASSIGNED", "subject_type": "service_order",
                    "subject_id": order.service_order_id,
                    "detail": f"{order.order_type} has no crew assigned; due {order.due_at}.",
                    "citation": "R12 crew assignment"})

        for appointment in sorted(self.config.appointments.values(), key=lambda a: a.appointment_id):
            order = self.config.service_orders.get(appointment.service_order_id)
            if order is None or not order_in_scope(order):
                continue
            if appointment.status in ("scheduled", "confirmed") and not appointment.customer_notified:
                reminder = _parse_dt(appointment.reminder_due_at)
                if reminder is not None and reminder <= self._now():
                    warnings.append({
                        "code": "REMINDER_NOT_SENT", "subject_type": "appointment",
                        "subject_id": appointment.appointment_id,
                        "detail": f"window starts {appointment.window_start}; the reminder was due "
                                  f"{appointment.reminder_due_at}.",
                        "citation": "policy_windows.appointment_reminder_hours"})
            if appointment.status == "missed" and order.status not in ("completed", "cancelled",
                                                                       "unable_to_complete"):
                violations.append({
                    "code": "MISSED_APPOINTMENT_NOT_RESCHEDULED", "subject_type": "appointment",
                    "subject_id": appointment.appointment_id,
                    "detail": f"missed on {appointment.appointment_date} and the order is still "
                              f"{order.status}.",
                    "citation": "R11 appointments",
                    "remedy": "reschedule within one business day or return the order."})

        for meter in sorted(self.config.meters.values(), key=lambda m: m.meter_id):
            if route_code and meter.route_code != route_code:
                continue
            if service_address_id and meter.service_address_id != service_address_id:
                continue
            due = _parse_date(meter.next_test_due_date)
            if meter.status == "in_service" and due is not None and due < as_of:
                violations.append({
                    "code": "METER_PAST_TEST_DUE", "subject_type": "meter", "subject_id": meter.meter_id,
                    "detail": f"in service with a periodic test due {meter.next_test_due_date}.",
                    "citation": "policy_windows.meter_test_interval_years",
                    "remedy": "remove the meter for testing before any reinstallation."})
            endpoint = self.config.endpoints.get(meter.endpoint_id or "")
            if endpoint is None or endpoint.status in ("removed", "replaced", "failed"):
                continue
            last = _parse_dt(endpoint.last_transmission_at)
            if last is not None and (self._now() - last).days > policy.endpoint_offline_days:
                warnings.append({
                    "code": "ENDPOINT_OFFLINE", "subject_type": "endpoint",
                    "subject_id": endpoint.endpoint_id,
                    "detail": f"no transmission since {endpoint.last_transmission_at}.",
                    "citation": "policy_windows.endpoint_offline_days"})
            if endpoint.battery_level_percent < 20:
                warnings.append({
                    "code": "ENDPOINT_LOW_BATTERY", "subject_type": "endpoint",
                    "subject_id": endpoint.endpoint_id,
                    "detail": f"battery at {endpoint.battery_level_percent}%.",
                    "citation": "R15 endpoint health"})

        for address in sorted(self.config.service_addresses.values(),
                              key=lambda a: a.service_address_id):
            if route_code and address.route_code != route_code:
                continue
            if service_address_id and address.service_address_id != service_address_id:
                continue
            if address.service_status != "in_service":
                continue
            if not address.meter_id:
                violations.append({
                    "code": "ADDRESS_WITHOUT_METER", "subject_type": "service_address",
                    "subject_id": address.service_address_id,
                    "detail": "in-service premises with no meter bound.",
                    "citation": "R6 one meter per address",
                    "remedy": "install a meter or set the service status off."})
            else:
                meter = self.config.meters.get(address.meter_id)
                if meter is None or meter.status != "in_service":
                    violations.append({
                        "code": "ADDRESS_METER_NOT_IN_SERVICE", "subject_type": "service_address",
                        "subject_id": address.service_address_id,
                        "detail": f"premise points at {address.meter_id} which is "
                                  f"{meter.status if meter else 'missing'}.",
                        "citation": "R6 one meter per address",
                        "remedy": "re-point the premise or restore the meter."})

        for alert in sorted(self.config.alerts.values(), key=lambda a: a.alert_id):
            if alert.status in ("open", "under_review"):
                warnings.append({
                    "code": "CONSUMPTION_ALERT_OPEN", "subject_type": "consumption_alert",
                    "subject_id": alert.alert_id,
                    "detail": f"{alert.alert_type} raised {alert.detected_at} is still {alert.status}.",
                    "citation": "R13 leaks"})

        return {
            "as_of_date": as_of.isoformat(),
            "scope": {"route_code": route_code, "crew_id": crew_id,
                      "service_address_id": service_address_id, "service_order_id": service_order_id},
            "passed": not violations,
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = MeterFieldServiceDesk
