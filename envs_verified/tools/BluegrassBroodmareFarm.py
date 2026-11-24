"""Bluegrass Broodmare Farm - broodmare-manager console for the 2026 season and 2027 registration cycle."""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

FARM_ID = "FRM-001"
FARM_NAME = "Bluegrass Broodmare Farm"
SEASON_ID = "BRD-2026-KY"
REGISTRY_ID = "REG-ASH"
REGISTRY_FEE_ID = "REG-ASH-FOAL-FEE"
TIME_ZONE_NAME = "America/New_York"
DEFAULT_TIME = "2026-03-02T13:00:00+00:00"

BREEDING_METHODS = ("AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER")
ORDER_STATUSES = ("REQUESTED", "CANCELLED", "WITHDRAWN")
PRIORITIES = ("ROUTINE", "URGENT")
SEMEN_TYPES = ("FRESH_COOLED", "FROZEN")
SHIPPING_METHODS = ("COOLED_OVERNIGHT", "FROZEN_OVERNIGHT")
SHIPMENT_STATUSES = ("SHIPPED", "DELIVERED", "EXCEPTION", "CANCELLED")
BREEDING_RESULTS = ("INSEMINATED", "OVULATED", "NOT_BREED")
PREGNANCY_STATUSES = ("PENDING", "PREGNANT", "NOT_PREGNANT", "UNKNOWN")
REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
APPLICATION_STATUSES = ("SUBMITTED", "WITHDRAWN")
CERTIFICATE_STATUSES = ("REGISTERED", "CORRECTED", "VOID")
DRAFT_TYPES = ("SEMEN_ORDER", "REGISTRATION_APPLICATION")
REFERENCE_TYPES = ("MARE", "SEASON", "STALLION", "COUNTERPARTY", "REGISTRY_FEE")

_TERMINAL_STATUSES = ("CANCELLED", "WITHDRAWN")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _parse_calendar_date(field: str, value: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an ISO 8601 calendar date (YYYY-MM-DD)",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_argument", f"{field} is not a real calendar date: {value}", field)


def _parse_utc_instant(field: str, value: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be an ISO 8601 UTC date-time", field)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an ISO 8601 UTC date-time such as 2026-03-04T15:10:00Z",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _Refusal(
            "invalid_argument",
            f"{field} must carry a Z or +00:00 UTC offset",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def _new_york_date(instant: datetime) -> date:
    """America/New_York calendar date of a UTC instant (US DST rules, post-2007)."""
    year = instant.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(2, 0), tzinfo=timezone.utc) + timedelta(hours=5)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(2, 0), tzinfo=timezone.utc) + timedelta(hours=4)
    offset = -4 if dst_start <= instant < dst_end else -5
    return (instant + timedelta(hours=offset)).date()


class Mare(BaseModel):
    mare_id: str = Field(description="Business identifier of the broodmare, e.g. MARE-2026-0147.")
    registered_name: str = Field(description="Registered name, e.g. Rosewood Bell.")
    registration_number: str = Field(description="Breed registration number held by the farm for the mare.")
    date_of_birth: str = Field(description="Mare foaling date as an ISO 8601 calendar date (YYYY-MM-DD), America/New_York.")
    owner_farm_id: str = Field(default=FARM_ID, description="Owning farm reference; FRM-001 for every mare in this console.")


class BreedingSeason(BaseModel):
    season_id: str = Field(description="Season business identifier, BRD-2026-KY.")
    starts_on: str = Field(description="First day of the season as an ISO 8601 calendar date, America/New_York.")
    ends_on: str = Field(description="Last day of the season as an ISO 8601 calendar date, America/New_York.")
    time_zone: str = Field(default=TIME_ZONE_NAME, description="IANA zone of every calendar date and local deadline on the wires.")


class ReferenceAttributes(BaseModel):
    station_id: Optional[str] = Field(default=None, description="Stallion station owning a stallion, e.g. STN-004.")
    role: Optional[str] = Field(default=None, description="Counterparty role: own_farm, stallion_station, receiving_vet, embryo_lab or registry.")
    fee_amount: Optional[float] = Field(default=None, ge=0.0, description="USD amount of a REGISTRY_FEE row, e.g. 125.0.")
    currency: Optional[str] = Field(default=None, description="Currency of fee_amount, e.g. USD.")


class ReferenceEntry(BaseModel):
    reference_type: Literal["STALLION", "COUNTERPARTY", "REGISTRY_FEE"] = Field(description="STALLION, COUNTERPARTY or REGISTRY_FEE.")
    reference_id: str = Field(description="Reference identifier, e.g. STL-2026-0021, VET-012, REG-ASH or REG-ASH-FOAL-FEE.")
    display_name: str = Field(description="Human readable name, e.g. Cedar's Comet or American Sport Horse Registry.")
    attributes: ReferenceAttributes = Field(default_factory=ReferenceAttributes, description="Type-specific facts of the reference row.")


class BreedingServiceOrder(BaseModel):
    breeding_order_id: str = Field(description="Stable business identifier of the order, e.g. BRD-2026-0017.")
    version: int = Field(ge=1, description="1 for the first sent version, incremented by every correction or cancellation.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="The immediately prior version; null on the first version.")
    season_id: str = Field(description="Derived season reference, BRD-2026-KY.")
    farm_id: str = Field(description="Derived owning farm reference, FRM-001.")
    mare_id: str = Field(description="Mare to be bred; must be an owned mare.")
    stallion_id: str = Field(description="Stallion reference, e.g. STL-2026-0021.")
    breeding_method: Literal["AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER"] = Field(description="AI_FRESH_COOLED, AI_FROZEN or LIVE_COVER.")
    planned_insemination_date: str = Field(description="Planned breeding date as an ISO 8601 calendar date (YYYY-MM-DD), America/New_York.")
    semen_order_id: str = Field(description="Semen order this booking expects; may name a semen order that is still an unsent draft.")
    status: Literal["REQUESTED", "CANCELLED", "WITHDRAWN"] = Field(description="REQUESTED, CANCELLED or WITHDRAWN; CANCELLED and WITHDRAWN are terminal.")
    priority: Literal["ROUTINE", "URGENT"] = Field(description="ROUTINE or URGENT.")
    requested_vet_id: str = Field(description="Receiving veterinarian reference; VET-012 for this season.")
    exported_at: str = Field(description="Local export timestamp as ISO 8601 UTC date-time; kept outside the wire.")


class SemenOrder(BaseModel):
    semen_order_id: str = Field(description="Stable business identifier, e.g. SEM-2026-0034.")
    version: int = Field(ge=1, description="1 or higher once exported.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="The immediately prior version; null on the first version.")
    season_id: str = Field(description="Derived season reference, BRD-2026-KY.")
    farm_id: str = Field(description="Derived owning farm reference, FRM-001.")
    mare_id: str = Field(description="Mare the doses are booked for.")
    stallion_id: str = Field(description="Stallion reference, e.g. STL-2026-0021.")
    collection_date: str = Field(description="Requested collection date as an ISO 8601 calendar date (YYYY-MM-DD), America/New_York.")
    doses_requested: int = Field(ge=1, description="Positive whole number of doses.")
    dose_unit: Literal["dose"] = Field(default="dose", description="Always 'dose'; derived at export.")
    semen_type: Literal["FRESH_COOLED", "FROZEN"] = Field(description="FRESH_COOLED or FROZEN.")
    shipping_method: Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"] = Field(description="COOLED_OVERNIGHT with FRESH_COOLED, FROZEN_OVERNIGHT with FROZEN.")
    receiving_vet_id: str = Field(description="Receiving veterinarian reference; VET-012 for this season.")
    status: Literal["REQUESTED", "CANCELLED", "WITHDRAWN"] = Field(description="REQUESTED, CANCELLED or WITHDRAWN; CANCELLED and WITHDRAWN are terminal.")
    requested_ship_date: str = Field(description="Requested ship date as an ISO 8601 calendar date (YYYY-MM-DD), America/New_York.")
    exported_at: str = Field(description="Local export timestamp as ISO 8601 UTC date-time; kept outside the wire.")


class SemenOrderDraft(BaseModel):
    semen_order_id: str = Field(description="Business identifier of the unsent draft, e.g. SEM-2026-0034.")
    mare_id: Optional[str] = Field(default=None, description="Mare the doses are booked for; unset until the manager supplies it.")
    stallion_id: Optional[str] = Field(default=None, description="Stallion reference; unset until supplied.")
    collection_date: Optional[str] = Field(default=None, description="Requested collection date (YYYY-MM-DD), America/New_York; validated at export.")
    doses_requested: Optional[int] = Field(default=None, description="Whole number of doses; validated positive at export.")
    dose_unit: Literal["dose"] = Field(default="dose", description="Always 'dose'; derived at export.")
    semen_type: Optional[Literal["FRESH_COOLED", "FROZEN"]] = Field(default=None, description="FRESH_COOLED or FROZEN.")
    shipping_method: Optional[Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"]] = Field(default=None, description="COOLED_OVERNIGHT or FROZEN_OVERNIGHT.")
    receiving_vet_id: Optional[str] = Field(default=None, description="Receiving veterinarian reference, VET-012.")
    requested_ship_date: Optional[str] = Field(default=None, description="Requested ship date (YYYY-MM-DD), America/New_York; validated at export.")
    updated_at: str = Field(description="Local timestamp of the last draft save as ISO 8601 UTC date-time; kept outside the wire.")


class ReceivedSemenShipment(BaseModel):
    semen_shipment_id: str = Field(description="Shipment business identifier, e.g. SHP-2026-0088.")
    version: int = Field(ge=1, description="Shipment wire version; corrections arrive as higher versions of the same ID.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior shipment version, null on the first.")
    semen_order_id: str = Field(description="Semen order the station shipped against.")
    semen_order_version: int = Field(ge=1, description="Exact semen order version the station evaluated.")
    stallion_id: str = Field(description="Stallion the doses came from.")
    mare_id: str = Field(description="Mare the doses are destined for.")
    collection_date: str = Field(description="Collection date reported by the station (YYYY-MM-DD), America/New_York.")
    doses_shipped: int = Field(description="Whole doses in the shipment.")
    dose_unit: Literal["dose"] = Field(default="dose", description="Always 'dose'.")
    shipped_at: str = Field(description="Dispatch instant as an ISO 8601 UTC date-time.")
    shipping_method: Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"] = Field(description="COOLED_OVERNIGHT or FROZEN_OVERNIGHT.")
    container_id: str = Field(description="Shipping container identifier, e.g. EQ-CONT-17.")
    temperature_c: float = Field(description="Container temperature in Celsius to one decimal, e.g. 5.0.")
    receiving_vet_id: str = Field(description="Vet the shipment was consigned to, VET-012.")
    status: Literal["SHIPPED", "DELIVERED", "EXCEPTION", "CANCELLED"] = Field(description="SHIPPED, DELIVERED, EXCEPTION or CANCELLED as reported by the station.")
    received_at: str = Field(description="Local import timestamp as ISO 8601 UTC date-time; kept outside the wire.")


class ReceivedBreedingReport(BaseModel):
    breeding_report_id: str = Field(description="Report business identifier, e.g. BRR-2026-0011.")
    version: int = Field(ge=1, description="Report wire version; measured-value corrections arrive as higher versions of the same ID.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior report version, null on the first.")
    breeding_order_id: str = Field(description="Breeding service order the report evaluates.")
    breeding_order_version: int = Field(ge=1, description="Exact breeding order version the report authorizes.")
    farm_id: str = Field(description="FRM-001; any other value is refused.")
    mare_id: str = Field(description="Owned mare examined.")
    exam_date: str = Field(description="Examination date as an ISO 8601 calendar date (YYYY-MM-DD), America/New_York.")
    follicle_size_mm: int = Field(description="Whole-millimetre follicle size at exam.")
    insemination_datetime: str = Field(description="Insemination instant as an ISO 8601 UTC date-time.")
    semen_shipment_id: str = Field(description="Shipment the vet recorded against.")
    semen_shipment_version: int = Field(ge=1, description="Exact shipment version the vet evaluated.")
    doses_used: int = Field(description="Whole doses used.")
    dose_unit: Literal["dose"] = Field(default="dose", description="Always 'dose'.")
    breeding_result: Literal["INSEMINATED", "OVULATED", "NOT_BREED"] = Field(description="INSEMINATED, OVULATED or NOT_BREED.")
    pregnancy_status: Literal["PENDING", "PREGNANT", "NOT_PREGNANT", "UNKNOWN"] = Field(description="PENDING, PREGNANT, NOT_PREGNANT or UNKNOWN.")
    embryo_report_id: Optional[str] = Field(default=None, description="Laboratory embryo report identifier; null means results not yet received.")
    embryo_report_version: Optional[int] = Field(default=None, ge=1, description="Embryo report version cited; null exactly when embryo_report_id is null.")
    next_exam_date: Optional[str] = Field(default=None, description="Next examination date (YYYY-MM-DD), America/New_York; null means not scheduled.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID; VOID is retained but not authoritative.")
    received_at: str = Field(description="Local import timestamp as ISO 8601 UTC date-time; kept outside the wire.")


class FoalingRecord(BaseModel):
    foal_id: str = Field(description="Foal business identifier allocated at foaling, e.g. FOAL-2027-0031.")
    foal_name: str = Field(description="Name submitted on the registration application, e.g. Rosewood Comet.")
    dam_id: str = Field(description="Dam of record, an owned mare; stays the donor mare even when a recipient carried the foal.")
    sire_id: str = Field(description="Sire; must equal the stallion of the breeding order version the cited report evaluates.")
    foaling_datetime: str = Field(description="Birth instant as ISO 8601 UTC date-time.")
    birth_date: str = Field(description="America/New_York calendar date (YYYY-MM-DD) derived from foaling_datetime.")
    breeding_report_id: str = Field(description="Received breeding report this record rests on.")
    created_at: str = Field(description="Local creation timestamp as ISO 8601 UTC date-time.")
    amended_at: Optional[str] = Field(default=None, description="Local timestamp of the last amendment as ISO 8601 UTC date-time, null if never amended.")


class RegistrationApplication(BaseModel):
    registration_application_id: str = Field(description="Stable business identifier, e.g. REG-2027-0007.")
    version: int = Field(ge=1, description="1 or higher once exported.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="Null on the first version or while a draft.")
    registry_id: str = Field(description="REG-ASH, derived from the registry reference.")
    farm_id: str = Field(description="FRM-001, derived.")
    foal_id: str = Field(description="Derived from the foaling record.")
    foal_name: str = Field(description="Derived from the foaling record.")
    sire_id: str = Field(description="Derived from the foaling record.")
    dam_id: str = Field(description="Derived from the foaling record; donor mare of record.")
    birth_date: str = Field(description="Derived from the foaling record's birth_date (YYYY-MM-DD), America/New_York.")
    breeding_method: Literal["AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER"] = Field(description="Derived from the breeding order version cited by the current breeding report.")
    embryo_report_id: str = Field(description="Derived from the current, non-VOID breeding report version.")
    embryo_report_version: int = Field(ge=1, description="Version of that embryo citation.")
    fee_amount: float = Field(ge=0.0, description="Registry foal fee in USD, derived from the REG-ASH fee reference.")
    currency: str = Field(description="USD.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal.")
    exported_at: str = Field(description="Local export timestamp as ISO 8601 UTC date-time; kept outside the wire.")


class RegistrationApplicationDraft(BaseModel):
    registration_application_id: str = Field(description="Business identifier of the unsent draft, e.g. REG-2027-0007.")
    registry_id: str = Field(description="REG-ASH, derived from the registry reference.")
    farm_id: str = Field(description="FRM-001, derived.")
    foal_id: str = Field(description="Derived from the foaling record.")
    foal_name: str = Field(description="Derived from the foaling record.")
    sire_id: str = Field(description="Derived from the foaling record.")
    dam_id: str = Field(description="Derived from the foaling record.")
    birth_date: str = Field(description="Derived birth date (YYYY-MM-DD), America/New_York.")
    breeding_method: Literal["AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER"] = Field(description="Derived from the cited breeding order version.")
    embryo_report_id: str = Field(description="Derived from the current, non-VOID breeding report version.")
    embryo_report_version: int = Field(ge=1, description="Version of that embryo citation.")
    fee_amount: float = Field(ge=0.0, description="Registry foal fee in USD.")
    currency: str = Field(description="USD.")
    status: Literal["SUBMITTED"] = Field(default="SUBMITTED", description="Draft export status; always SUBMITTED.")
    updated_at: str = Field(description="Local timestamp of the last draft save as ISO 8601 UTC date-time; kept outside the wire.")


class ReceivedRegistrationCertificate(BaseModel):
    registration_certificate_id: str = Field(description="Certificate business identifier, e.g. CERT-2027-0003.")
    version: int = Field(ge=1, description="Certificate wire version; corrections arrive as higher versions of the same ID.")
    predecessor_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior certificate version, null on the first.")
    registration_application_id: str = Field(description="Application the registry decided.")
    registration_application_version: int = Field(ge=1, description="Exact application version evaluated.")
    registry_id: str = Field(description="REG-ASH.")
    foal_id: str = Field(description="Registered foal.")
    foal_name: str = Field(description="Registered name.")
    sire_id: str = Field(description="Sire of record on the certificate.")
    dam_id: str = Field(description="Dam of record on the certificate.")
    registration_number: str = Field(description="Assigned registry number, e.g. ASH-2027-000431.")
    issued_date: str = Field(description="Issue date as an ISO 8601 calendar date (YYYY-MM-DD), America/New_York.")
    status: Literal["REGISTERED", "CORRECTED", "VOID"] = Field(description="REGISTERED, CORRECTED or VOID; VOID is retained as history.")
    received_at: str = Field(description="Local import timestamp as ISO 8601 UTC date-time; kept outside the wire.")


def _default_mares() -> Dict[str, Mare]:
    return {
        "MARE-2026-0147": Mare(
            mare_id="MARE-2026-0147",
            registered_name="Rosewood Bell",
            registration_number="ASH-2018-000214",
            date_of_birth="2018-04-12",
            owner_farm_id=FARM_ID,
        )
    }


def _default_seasons() -> Dict[str, BreedingSeason]:
    return {
        SEASON_ID: BreedingSeason(
            season_id=SEASON_ID,
            starts_on="2026-02-15",
            ends_on="2026-06-30",
            time_zone=TIME_ZONE_NAME,
        )
    }


def _default_reference_entries() -> Dict[str, ReferenceEntry]:
    rows = [
        ReferenceEntry(
            reference_type="COUNTERPARTY",
            reference_id=FARM_ID,
            display_name=FARM_NAME,
            attributes=ReferenceAttributes(role="own_farm"),
        ),
        ReferenceEntry(
            reference_type="COUNTERPARTY",
            reference_id="STN-004",
            display_name="Meadowview Stallion Station",
            attributes=ReferenceAttributes(role="stallion_station"),
        ),
        ReferenceEntry(
            reference_type="COUNTERPARTY",
            reference_id="VET-012",
            display_name="Heartland Equine Reproduction Veterinary Practice",
            attributes=ReferenceAttributes(role="receiving_vet"),
        ),
        ReferenceEntry(
            reference_type="COUNTERPARTY",
            reference_id="LAB-003",
            display_name="Pegasus Embryo Lab",
            attributes=ReferenceAttributes(role="embryo_lab"),
        ),
        ReferenceEntry(
            reference_type="COUNTERPARTY",
            reference_id=REGISTRY_ID,
            display_name="American Sport Horse Registry",
            attributes=ReferenceAttributes(role="registry"),
        ),
        ReferenceEntry(
            reference_type="STALLION",
            reference_id="STL-2026-0021",
            display_name="Cedar's Comet",
            attributes=ReferenceAttributes(station_id="STN-004"),
        ),
        ReferenceEntry(
            reference_type="REGISTRY_FEE",
            reference_id=REGISTRY_FEE_ID,
            display_name="American Sport Horse Registry foal registration fee",
            attributes=ReferenceAttributes(fee_amount=125.0, currency="USD"),
        ),
    ]
    return {row.reference_id: row for row in rows}


def _default_breeding_service_orders() -> Dict[str, List[BreedingServiceOrder]]:
    row = BreedingServiceOrder(
        breeding_order_id="BRD-2026-0017",
        version=1,
        predecessor_version=None,
        season_id=SEASON_ID,
        farm_id=FARM_ID,
        mare_id="MARE-2026-0147",
        stallion_id="STL-2026-0021",
        breeding_method="AI_FRESH_COOLED",
        planned_insemination_date="2026-03-04",
        semen_order_id="SEM-2026-0034",
        status="REQUESTED",
        priority="ROUTINE",
        requested_vet_id="VET-012",
        exported_at="2026-02-27T16:30:00+00:00",
    )
    return {"BRD-2026-0017": [row]}


def _default_semen_order_drafts() -> Dict[str, SemenOrderDraft]:
    row = SemenOrderDraft(
        semen_order_id="SEM-2026-0034",
        mare_id="MARE-2026-0147",
        stallion_id="STL-2026-0021",
        collection_date="2026-03-03",
        doses_requested=2,
        dose_unit="dose",
        semen_type="FRESH_COOLED",
        shipping_method="COOLED_OVERNIGHT",
        receiving_vet_id="VET-012",
        requested_ship_date="2026-03-03",
        updated_at=DEFAULT_TIME,
    )
    return {"SEM-2026-0034": row}


class BluegrassBroodmareFarmState(BaseModel):
    current_time: str = Field(default=DEFAULT_TIME, description="Current instant of this console as ISO 8601 UTC date-time.")
    farm_id: str = Field(default=FARM_ID, description="The farm this console speaks for, FRM-001.")
    mares: Dict[str, Mare] = Field(default_factory=_default_mares, description="Owned broodmares keyed by mare_id.")
    seasons: Dict[str, BreedingSeason] = Field(default_factory=_default_seasons, description="Breeding season reference rows keyed by season_id.")
    reference_entries: Dict[str, ReferenceEntry] = Field(default_factory=_default_reference_entries, description="Stallion, counterparty and registry fee reference rows keyed by reference_id.")
    breeding_service_orders: Dict[str, List[BreedingServiceOrder]] = Field(default_factory=_default_breeding_service_orders, description="Exported breeding service order versions per business ID, ascending by version.")
    semen_orders: Dict[str, List[SemenOrder]] = Field(default_factory=dict, description="Exported semen order versions per business ID, ascending by version.")
    semen_order_drafts: Dict[str, SemenOrderDraft] = Field(default_factory=_default_semen_order_drafts, description="Unsent semen order drafts keyed by semen_order_id.")
    received_semen_shipments: Dict[str, List[ReceivedSemenShipment]] = Field(default_factory=dict, description="Received semen shipment wire versions per business ID.")
    received_breeding_reports: Dict[str, List[ReceivedBreedingReport]] = Field(default_factory=dict, description="Received breeding report wire versions per business ID.")
    foaling_records: Dict[str, FoalingRecord] = Field(default_factory=dict, description="Local foaling records keyed by foal_id.")
    registration_applications: Dict[str, List[RegistrationApplication]] = Field(default_factory=dict, description="Exported registration application versions per business ID.")
    registration_application_drafts: Dict[str, RegistrationApplicationDraft] = Field(default_factory=dict, description="Unsent registration application drafts keyed by registration_application_id.")
    received_registration_certificates: Dict[str, List[ReceivedRegistrationCertificate]] = Field(default_factory=dict, description="Received registration certificate wire versions per business ID.")


AUTHORING_POLICY = {
    "seed": [
        "/mares",
        "/seasons",
        "/reference_entries",
        "/breeding_service_orders",
        "/semen_orders",
        "/semen_order_drafts",
    ],
    "advance": [
        "/received_semen_shipments",
        "/received_breeding_reports",
        "/received_registration_certificates",
    ],
    "protected": ["/current_time", "/farm_id"],
    "collections": {},
}


_VERSION_LOGS = {
    "breeding_service_orders": ("breeding_order_id", "breeding order"),
    "semen_orders": ("semen_order_id", "semen order"),
    "received_semen_shipments": ("semen_shipment_id", "semen shipment"),
    "received_breeding_reports": ("breeding_report_id", "breeding report"),
    "registration_applications": ("registration_application_id", "registration application"),
    "received_registration_certificates": ("registration_certificate_id", "registration certificate"),
}

_FROZEN_COLLECTIONS = (
    "mares",
    "seasons",
    "reference_entries",
    "breeding_service_orders",
    "semen_orders",
    "received_semen_shipments",
    "received_breeding_reports",
    "registration_applications",
    "received_registration_certificates",
)


def _iter_rows(collection_value):
    if isinstance(collection_value, list):
        for row in collection_value:
            yield str(row.get("version")), row
    else:
        yield "row", collection_value


def _reject_rewritten_history(before: dict, after: dict) -> None:
    for name in _FROZEN_COLLECTIONS:
        old = before.get(name) or {}
        new = after.get(name) or {}
        for key, old_rows in old.items():
            if key not in new:
                raise ValueError(f"{name}[{key}] was removed; committed rows are never deleted")
            new_rows = dict(_iter_rows(new[key]))
            for row_key, row in _iter_rows(old_rows):
                if row_key not in new_rows:
                    raise ValueError(
                        f"{name}[{key}] version {row_key} was removed; committed versions are never deleted"
                    )
                if new_rows[row_key] != row:
                    changed = sorted(k for k in row if new_rows[row_key].get(k) != row.get(k))
                    raise ValueError(
                        f"{name}[{key}] version {row_key} changed {', '.join(changed) or 'fields'}; "
                        "committed rows are immutable - author a new version instead"
                    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants every authored Seed/Advance state must keep."""
    _reject_rewritten_history(before, after)

    mares = after.get("mares") or {}
    seasons = after.get("seasons") or {}
    references = after.get("reference_entries") or {}
    stallion_ids = {k for k, row in references.items() if row.get("reference_type") == "STALLION"}
    semen_logs = after.get("semen_orders") or {}
    shipments = after.get("received_semen_shipments") or {}
    reports = after.get("received_breeding_reports") or {}
    orders = after.get("breeding_service_orders") or {}
    foalings = after.get("foaling_records") or {}
    applications = after.get("registration_applications") or {}

    window = None
    if seasons:
        season = seasons.get(SEASON_ID) or seasons[sorted(seasons)[0]]
        try:
            window = (date.fromisoformat(season["starts_on"]), date.fromisoformat(season["ends_on"]))
        except (KeyError, TypeError, ValueError):
            raise ValueError("seasons[...] starts_on/ends_on must be ISO 8601 calendar dates")

    def in_window(label: str, value) -> None:
        try:
            parsed = date.fromisoformat(value)
        except (TypeError, ValueError):
            raise ValueError(f"{label} {value!r} is not an ISO 8601 calendar date")
        if window and not (window[0] <= parsed <= window[1]):
            raise ValueError(f"{label} {value} falls outside season {window[0]}..{window[1]}")

    for business_id, versions in _VERSION_LOGS.items():
        logs = after.get(business_id) or {}
        id_field, label = versions
        for key in sorted(logs):
            rows = logs[key]
            if not isinstance(rows, list) or not rows:
                raise ValueError(f"{business_id}[{key}] holds no {label} versions; a first version is required")
            numbers = sorted(row.get("version") for row in rows)
            if numbers != list(range(1, len(numbers) + 1)):
                raise ValueError(
                    f"{business_id}[{key}] versions {numbers} are not a contiguous chain starting at 1"
                )
            for row in rows:
                number = row.get("version")
                expected = None if number == 1 else number - 1
                if row.get("predecessor_version") != expected:
                    raise ValueError(
                        f"{business_id}[{key}] version {number} has predecessor_version "
                        f"{row.get('predecessor_version')}; accepted value is {expected}"
                    )
                if row.get(id_field) != key:
                    raise ValueError(
                        f"{business_id}[{key}] version {number} carries {id_field} "
                        f"{row.get(id_field)}; it must equal the collection key {key}"
                    )

    for business_id, versions in orders.items():
        for row in versions:
            if row.get("mare_id") not in mares:
                raise ValueError(
                    f"breeding_service_orders[{business_id}] version {row.get('version')} names mare "
                    f"{row.get('mare_id')}; accepted values are the owned mares {sorted(mares)}"
                )
            if row.get("stallion_id") not in stallion_ids:
                raise ValueError(
                    f"breeding_service_orders[{business_id}] version {row.get('version')} names stallion "
                    f"{row.get('stallion_id')}; accepted values are the reference stallions {sorted(stallion_ids)}"
                )
            if row.get("season_id") not in seasons:
                raise ValueError(
                    f"breeding_service_orders[{business_id}] version {row.get('version')} names season "
                    f"{row.get('season_id')}; accepted values are {sorted(seasons)}"
                )
            in_window(
                f"breeding_service_orders[{business_id}] version {row.get('version')} planned_insemination_date",
                row.get("planned_insemination_date"),
            )

    for business_id, versions in semen_logs.items():
        for row in versions:
            if row.get("mare_id") not in mares:
                raise ValueError(
                    f"semen_orders[{business_id}] version {row.get('version')} names mare {row.get('mare_id')}; "
                    f"accepted values are the owned mares {sorted(mares)}"
                )
            if row.get("stallion_id") not in stallion_ids:
                raise ValueError(
                    f"semen_orders[{business_id}] version {row.get('version')} names stallion "
                    f"{row.get('stallion_id')}; accepted values are {sorted(stallion_ids)}"
                )
            in_window(f"semen_orders[{business_id}] version {row.get('version')} collection_date", row.get("collection_date"))
            in_window(
                f"semen_orders[{business_id}] version {row.get('version')} requested_ship_date",
                row.get("requested_ship_date"),
            )

    for business_id, versions in shipments.items():
        for row in versions:
            cited = semen_logs.get(row.get("semen_order_id")) or []
            if row.get("semen_order_version") not in {r.get("version") for r in cited}:
                raise ValueError(
                    f"received_semen_shipments[{business_id}] version {row.get('version')} cites semen order "
                    f"{row.get('semen_order_id')} version {row.get('semen_order_version')}, which is not exported"
                )

    for business_id, versions in reports.items():
        for row in versions:
            cited_order = orders.get(row.get("breeding_order_id")) or []
            if row.get("breeding_order_version") not in {r.get("version") for r in cited_order}:
                raise ValueError(
                    f"received_breeding_reports[{business_id}] version {row.get('version')} cites breeding order "
                    f"{row.get('breeding_order_id')} version {row.get('breeding_order_version')}, which is not exported"
                )
            cited_shipment = shipments.get(row.get("semen_shipment_id")) or []
            if row.get("semen_shipment_version") not in {r.get("version") for r in cited_shipment}:
                raise ValueError(
                    f"received_breeding_reports[{business_id}] version {row.get('version')} cites semen shipment "
                    f"{row.get('semen_shipment_id')} version {row.get('semen_shipment_version')}, which is not received"
                )
            if row.get("mare_id") not in mares:
                raise ValueError(
                    f"received_breeding_reports[{business_id}] version {row.get('version')} names mare "
                    f"{row.get('mare_id')}; accepted values are {sorted(mares)}"
                )

    for foal_id, row in foalings.items():
        if row.get("dam_id") not in mares:
            raise ValueError(
                f"foaling_records[{foal_id}] names dam {row.get('dam_id')}; accepted values are {sorted(mares)}"
            )
        report_versions = reports.get(row.get("breeding_report_id")) or []
        if not report_versions:
            raise ValueError(
                f"foaling_records[{foal_id}] names breeding report {row.get('breeding_report_id')}, "
                "which is not received"
            )
        try:
            instant = _parse_utc_instant("foaling_datetime", row.get("foaling_datetime"))
        except _Refusal as exc:
            raise ValueError(f"foaling_records[{foal_id}] foaling_datetime: {exc.payload['error']['message']}")
        if row.get("birth_date") != _new_york_date(instant).isoformat():
            raise ValueError(
                f"foaling_records[{foal_id}] birth_date {row.get('birth_date')} does not match the "
                f"America/New_York date {_new_york_date(instant).isoformat()} of its foaling_datetime"
            )

    for business_id, versions in applications.items():
        for row in versions:
            if row.get("foal_id") not in foalings:
                raise ValueError(
                    f"registration_applications[{business_id}] version {row.get('version')} names foal "
                    f"{row.get('foal_id')}; accepted values are {sorted(foalings)}"
                )

    certificates = after.get("received_registration_certificates") or {}
    for business_id, versions in certificates.items():
        for row in versions:
            cited = applications.get(row.get("registration_application_id")) or []
            if row.get("registration_application_version") not in {r.get("version") for r in cited}:
                raise ValueError(
                    f"received_registration_certificates[{business_id}] version {row.get('version')} cites "
                    f"application {row.get('registration_application_id')} version "
                    f"{row.get('registration_application_version')}, which is not exported"
                )


def advance(state: dict, new_time: str) -> dict:
    """Advance the console clock; this member defines no time-driven record transition."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


class BluegrassBroodmareFarm:
    """Bluegrass Broodmare Farm's broodmare-manager console (FRM-001)."""

    def __init__(self, config: dict):
        self.config = BluegrassBroodmareFarmState(**config)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _as_str(field: str, value) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_argument", f"{field} must be a string", field)
        return value

    @staticmethod
    def _as_int(field: str, value) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_argument", f"{field} must be an integer", field)
        return value

    @classmethod
    def _as_opt_int(cls, field: str, value) -> Optional[int]:
        if value is None:
            return None
        return cls._as_int(field, value)

    @classmethod
    def _as_opt_str(cls, field: str, value) -> Optional[str]:
        if value is None:
            return None
        return cls._as_str(field, value)

    @staticmethod
    def _as_number(field: str, value) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refusal("invalid_argument", f"{field} must be a number", field)
        number = float(value)
        if not math.isfinite(number):
            raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
        return number

    @staticmethod
    def _as_enum(field: str, value, allowed) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_argument", f"{field} must be a string", field)
        if value not in allowed:
            raise _Refusal("invalid_enum", f"{field} must be one of {', '.join(allowed)}", field)
        return value

    @staticmethod
    def _validation_error(exc: ValidationError) -> dict:
        detail = exc.errors()[0]
        loc = ".".join(str(part) for part in detail.get("loc", ())) or "record"
        return {
            "error": {
                "code": "invalid_argument",
                "message": f"{loc}: {detail.get('msg', 'invalid value')}",
                "field": loc,
            }
        }

    def _season(self) -> BreedingSeason:
        if not self.config.seasons:
            raise _Refusal("season_not_configured", "no breeding season reference row is configured", "season_id")
        row = self.config.seasons.get(SEASON_ID)
        if row is None:
            row = self.config.seasons[sorted(self.config.seasons)[0]]
        return row

    def _season_window(self):
        season = self._season()
        start = _parse_calendar_date("seasons.starts_on", season.starts_on)
        end = _parse_calendar_date("seasons.ends_on", season.ends_on)
        return season, start, end

    def _now(self) -> datetime:
        return _parse_utc_instant("current_time", self.config.current_time)

    def _require_owned_mare(self, field: str, mare_id: str) -> None:
        if mare_id not in self.config.mares:
            raise _Refusal(
                "unknown_mare",
                f"{field} {mare_id} is not an owned mare; accepted values are {sorted(self.config.mares)}",
                field,
            )

    def _require_stallion(self, field: str, stallion_id: str) -> None:
        entry = self.config.reference_entries.get(stallion_id)
        if entry is None or entry.reference_type != "STALLION":
            known = sorted(
                key for key, row in self.config.reference_entries.items() if row.reference_type == "STALLION"
            )
            raise _Refusal(
                "unknown_stallion",
                f"{field} {stallion_id} is not a reference stallion; accepted values are {known}",
                field,
            )

    def _require_vet(self, field: str, vet_id: str) -> None:
        entry = self.config.reference_entries.get(vet_id)
        if entry is None or entry.reference_type != "COUNTERPARTY" or entry.attributes.role != "receiving_vet":
            known = sorted(
                key for key, row in self.config.reference_entries.items() if row.attributes.role == "receiving_vet"
            )
            raise _Refusal(
                "invalid_vet",
                f"{field} {vet_id} is not a listed receiving veterinarian; accepted values are {known}",
                field,
            )

    def _registry_id(self) -> str:
        for key in sorted(self.config.reference_entries):
            row = self.config.reference_entries[key]
            if row.reference_type == "COUNTERPARTY" and row.attributes.role == "registry":
                return row.reference_id
        return REGISTRY_ID

    def _registry_fee(self):
        for key in sorted(self.config.reference_entries):
            row = self.config.reference_entries[key]
            if row.reference_type == "REGISTRY_FEE":
                amount = row.attributes.fee_amount
                currency = row.attributes.currency
                if amount is None or currency is None:
                    raise _Refusal(
                        "registry_fee_missing",
                        f"reference row {row.reference_id} carries no fee_amount/currency",
                        "fee_amount",
                    )
                return float(amount), currency
        raise _Refusal("registry_fee_missing", "no REGISTRY_FEE reference row is configured", "fee_amount")

    @staticmethod
    def _check_version_chain(versions, version: int, predecessor_version: Optional[int], business_id: str, label: str):
        if not versions:
            if version != 1:
                raise _Refusal(
                    "invalid_version",
                    f"{label} {business_id} has no exported version; version must be 1 with predecessor_version null",
                    "version",
                )
            if predecessor_version is not None:
                raise _Refusal(
                    "invalid_version",
                    f"{label} {business_id} is new; predecessor_version must be null",
                    "predecessor_version",
                )
            return None
        current = max(versions, key=lambda row: row.version)
        if current.status in _TERMINAL_STATUSES:
            raise _Refusal(
                "terminal_status",
                f"{label} {business_id} is {current.status} at version {current.version} and accepts no further "
                "version; book a fresh business ID instead",
                "version",
            )
        if predecessor_version != current.version:
            raise _Refusal(
                "invalid_version",
                f"predecessor_version must equal the current sent version {current.version}",
                "predecessor_version",
            )
        if version != current.version + 1:
            raise _Refusal(
                "invalid_version",
                f"version must be {current.version + 1}, the current sent version plus one",
                "version",
            )
        return current

    @staticmethod
    def _check_inbound_chain(versions, version: int, predecessor_version: Optional[int], business_id: str, label: str):
        if not versions:
            if version != 1 or predecessor_version is not None:
                raise _Refusal(
                    "invalid_version",
                    f"{label} {business_id} is new here; the first version must be 1 with predecessor_version null",
                    "version",
                )
            return
        current = max(versions, key=lambda row: row.version)
        if version != current.version + 1 or predecessor_version != current.version:
            raise _Refusal(
                "invalid_version",
                f"{label} {business_id} version {current.version} is current; the next accepted version is "
                f"{current.version + 1} with predecessor_version {current.version}",
                "version",
            )

    def _order_version(self, order_id: str, version: int):
        for row in self.config.breeding_service_orders.get(order_id) or []:
            if row.version == version:
                return row
        return None

    def _authoritative_report(self, report_id: str) -> ReceivedBreedingReport:
        versions = self.config.received_breeding_reports.get(report_id) or []
        if not versions:
            raise _Refusal(
                "unknown_breeding_report",
                f"breeding report {report_id} has not been received",
                "breeding_report_id",
            )
        return max(versions, key=lambda row: row.version)

    def _validate_foaling(self, dam_id: str, sire_id: str, foaling_instant: datetime, report_id: str):
        self._require_owned_mare("dam_id", dam_id)
        report = self._authoritative_report(report_id)
        if report.status == "VOID":
            raise _Refusal(
                "report_not_authoritative",
                f"current version of {report_id} is VOID",
                "breeding_report_id",
            )
        if report.breeding_result != "INSEMINATED":
            raise _Refusal(
                "report_not_inseminated",
                f"current version of {report_id} reports breeding_result {report.breeding_result}; "
                "INSEMINATED is required",
                "breeding_report_id",
            )
        if report.mare_id != dam_id:
            raise _Refusal(
                "dam_mismatch",
                f"{report_id} records mare {report.mare_id}, not {dam_id}",
                "dam_id",
            )
        order = self._order_version(report.breeding_order_id, report.breeding_order_version)
        if order is None:
            raise _Refusal(
                "unknown_order_citation",
                f"{report_id} cites breeding order {report.breeding_order_id} version "
                f"{report.breeding_order_version}, which was never exported",
                "breeding_report_id",
            )
        if order.stallion_id != sire_id:
            raise _Refusal(
                "sire_mismatch",
                f"sire_id must equal the stallion {order.stallion_id} on {order.breeding_order_id} "
                f"version {order.version}",
                "sire_id",
            )
        insemination = _parse_utc_instant("insemination_datetime", report.insemination_datetime)
        if foaling_instant < insemination:
            raise _Refusal(
                "invalid_causal_time",
                f"foaling_datetime precedes the insemination recorded on {report_id}",
                "foaling_datetime",
            )
        if foaling_instant > self._now():
            raise _Refusal(
                "invalid_causal_time",
                f"foaling_datetime must not be later than current_time {self.config.current_time}",
                "foaling_datetime",
            )
        return report, order

    def _derive_application(self, foal_id: str) -> dict:
        foal = self.config.foaling_records.get(foal_id)
        if foal is None:
            raise _Refusal("unknown_foaling_record", f"no foaling record {foal_id}", "foal_id")
        report = self._authoritative_report(foal.breeding_report_id)
        if report.status == "VOID":
            raise _Refusal(
                "report_not_authoritative",
                f"current version of {foal.breeding_report_id} is VOID",
                "foal_id",
            )
        if report.breeding_result != "INSEMINATED":
            raise _Refusal(
                "report_not_inseminated",
                f"current version of {foal.breeding_report_id} reports breeding_result "
                f"{report.breeding_result}; INSEMINATED is required",
                "foal_id",
            )
        if report.embryo_report_id is None or report.embryo_report_version is None:
            raise _Refusal(
                "embryo_results_missing",
                f"current version of {foal.breeding_report_id} carries no embryo_report_id yet",
                "foal_id",
            )
        order = self._order_version(report.breeding_order_id, report.breeding_order_version)
        if order is None:
            raise _Refusal(
                "unknown_order_citation",
                f"{foal.breeding_report_id} cites breeding order {report.breeding_order_id} version "
                f"{report.breeding_order_version}, which was never exported",
                "foal_id",
            )
        fee_amount, currency = self._registry_fee()
        return {
            "registry_id": self._registry_id(),
            "farm_id": self.config.farm_id,
            "foal_id": foal.foal_id,
            "foal_name": foal.foal_name,
            "sire_id": foal.sire_id,
            "dam_id": foal.dam_id,
            "birth_date": foal.birth_date,
            "breeding_method": order.breeding_method,
            "embryo_report_id": report.embryo_report_id,
            "embryo_report_version": report.embryo_report_version,
            "fee_amount": fee_amount,
            "currency": currency,
            "status": "SUBMITTED",
        }

    # ------------------------------------------------------------- serializers

    @staticmethod
    def _order_wire(row: BreedingServiceOrder) -> dict:
        return {
            "breeding_order_id": row.breeding_order_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "season_id": row.season_id,
            "farm_id": row.farm_id,
            "mare_id": row.mare_id,
            "stallion_id": row.stallion_id,
            "breeding_method": row.breeding_method,
            "planned_insemination_date": row.planned_insemination_date,
            "semen_order_id": row.semen_order_id,
            "status": row.status,
            "priority": row.priority,
            "requested_vet_id": row.requested_vet_id,
        }

    @staticmethod
    def _semen_wire(row: SemenOrder) -> dict:
        return {
            "semen_order_id": row.semen_order_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "season_id": row.season_id,
            "farm_id": row.farm_id,
            "mare_id": row.mare_id,
            "stallion_id": row.stallion_id,
            "collection_date": row.collection_date,
            "doses_requested": row.doses_requested,
            "dose_unit": row.dose_unit,
            "semen_type": row.semen_type,
            "shipping_method": row.shipping_method,
            "receiving_vet_id": row.receiving_vet_id,
            "status": row.status,
            "requested_ship_date": row.requested_ship_date,
        }

    @staticmethod
    def _shipment_wire(row: ReceivedSemenShipment) -> dict:
        return {
            "semen_shipment_id": row.semen_shipment_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "semen_order_id": row.semen_order_id,
            "semen_order_version": row.semen_order_version,
            "stallion_id": row.stallion_id,
            "mare_id": row.mare_id,
            "collection_date": row.collection_date,
            "doses_shipped": row.doses_shipped,
            "dose_unit": row.dose_unit,
            "shipped_at": row.shipped_at,
            "shipping_method": row.shipping_method,
            "container_id": row.container_id,
            "temperature_c": row.temperature_c,
            "receiving_vet_id": row.receiving_vet_id,
            "status": row.status,
        }

    @staticmethod
    def _report_wire(row: ReceivedBreedingReport) -> dict:
        return {
            "breeding_report_id": row.breeding_report_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "breeding_order_id": row.breeding_order_id,
            "breeding_order_version": row.breeding_order_version,
            "farm_id": row.farm_id,
            "mare_id": row.mare_id,
            "exam_date": row.exam_date,
            "follicle_size_mm": row.follicle_size_mm,
            "insemination_datetime": row.insemination_datetime,
            "semen_shipment_id": row.semen_shipment_id,
            "semen_shipment_version": row.semen_shipment_version,
            "doses_used": row.doses_used,
            "dose_unit": row.dose_unit,
            "breeding_result": row.breeding_result,
            "pregnancy_status": row.pregnancy_status,
            "embryo_report_id": row.embryo_report_id,
            "embryo_report_version": row.embryo_report_version,
            "next_exam_date": row.next_exam_date,
            "status": row.status,
        }

    @staticmethod
    def _application_wire(row: RegistrationApplication) -> dict:
        return {
            "registration_application_id": row.registration_application_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "registry_id": row.registry_id,
            "farm_id": row.farm_id,
            "foal_id": row.foal_id,
            "foal_name": row.foal_name,
            "sire_id": row.sire_id,
            "dam_id": row.dam_id,
            "birth_date": row.birth_date,
            "breeding_method": row.breeding_method,
            "embryo_report_id": row.embryo_report_id,
            "embryo_report_version": row.embryo_report_version,
            "fee_amount": row.fee_amount,
            "currency": row.currency,
            "status": row.status,
        }

    @staticmethod
    def _certificate_wire(row: ReceivedRegistrationCertificate) -> dict:
        return {
            "registration_certificate_id": row.registration_certificate_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "registration_application_id": row.registration_application_id,
            "registration_application_version": row.registration_application_version,
            "registry_id": row.registry_id,
            "foal_id": row.foal_id,
            "foal_name": row.foal_name,
            "sire_id": row.sire_id,
            "dam_id": row.dam_id,
            "registration_number": row.registration_number,
            "issued_date": row.issued_date,
            "status": row.status,
        }

    @staticmethod
    def _foaling_dict(row: FoalingRecord) -> dict:
        return {
            "foal_id": row.foal_id,
            "foal_name": row.foal_name,
            "dam_id": row.dam_id,
            "sire_id": row.sire_id,
            "foaling_datetime": row.foaling_datetime,
            "birth_date": row.birth_date,
            "breeding_report_id": row.breeding_report_id,
            "created_at": row.created_at,
            "amended_at": row.amended_at,
        }

    @staticmethod
    def _semen_draft_dict(row: SemenOrderDraft) -> dict:
        return {
            "semen_order_id": row.semen_order_id,
            "version": None,
            "predecessor_version": None,
            "mare_id": row.mare_id,
            "stallion_id": row.stallion_id,
            "collection_date": row.collection_date,
            "doses_requested": row.doses_requested,
            "dose_unit": row.dose_unit,
            "semen_type": row.semen_type,
            "shipping_method": row.shipping_method,
            "receiving_vet_id": row.receiving_vet_id,
            "requested_ship_date": row.requested_ship_date,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _application_draft_dict(row: RegistrationApplicationDraft) -> dict:
        return {
            "registration_application_id": row.registration_application_id,
            "version": None,
            "predecessor_version": None,
            "registry_id": row.registry_id,
            "farm_id": row.farm_id,
            "foal_id": row.foal_id,
            "foal_name": row.foal_name,
            "sire_id": row.sire_id,
            "dam_id": row.dam_id,
            "birth_date": row.birth_date,
            "breeding_method": row.breeding_method,
            "embryo_report_id": row.embryo_report_id,
            "embryo_report_version": row.embryo_report_version,
            "fee_amount": row.fee_amount,
            "currency": row.currency,
            "updated_at": row.updated_at,
        }

    # -------------------------------------------------------------- producers

    @tool
    def export_breeding_service_order(
        self,
        breeding_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        mare_id: str,
        stallion_id: str,
        breeding_method: Literal["AI_FRESH_COOLED", "AI_FROZEN", "LIVE_COVER"],
        planned_insemination_date: str,
        semen_order_id: str,
        status: Literal["REQUESTED", "CANCELLED", "WITHDRAWN"],
        priority: Literal["ROUTINE", "URGENT"],
        requested_vet_id: str,
    ) -> dict:
        """Send a breeding service order (a booked vet visit for one mare by one stallion) to VET-012, as a first, corrected or terminal version.

        The order is stored as an immutable version and is the only channel through which Heartland Equine
        Reproduction learns the booking. A CANCELLED or WITHDRAWN order is terminal: later versions are refused
        and a fresh business ID must be booked.

        Args:
            breeding_order_id: Order business identifier; reuse the existing ID for a correction version
                (BRD-2026-0017 is already exported as version 1).
            version: 1 for a first version, otherwise the stored current version plus one.
            predecessor_version: The immediately prior version; null only for a first version.
            mare_id: Owned mare to be bred, e.g. MARE-2026-0147.
            stallion_id: Reference stallion, e.g. STL-2026-0021 (Cedar's Comet at STN-004).
            breeding_method: AI_FRESH_COOLED, AI_FROZEN or LIVE_COVER.
            planned_insemination_date: America/New_York calendar date (YYYY-MM-DD) of the planned breeding,
                inside the 2026 season 2026-02-15..2026-06-30.
            semen_order_id: Semen order this booking depends on; it may still be an unsent draft.
            status: REQUESTED, CANCELLED or WITHDRAWN; CANCELLED and WITHDRAWN are terminal.
            priority: ROUTINE or URGENT.
            requested_vet_id: Requested receiving veterinarian; VET-012 for this season.

        Returns:
            The stored wire object with breeding_order_id, version, predecessor_version, season_id, farm_id,
            mare_id, stallion_id, breeding_method, planned_insemination_date, semen_order_id, status, priority
            and requested_vet_id, or an error envelope with code, message and field when refused.
        """
        try:
            order_id = self._as_str("breeding_order_id", breeding_order_id)
            version_no = self._as_int("version", version)
            predecessor = self._as_opt_int("predecessor_version", predecessor_version)
            mare = self._as_str("mare_id", mare_id)
            stallion = self._as_str("stallion_id", stallion_id)
            method = self._as_enum("breeding_method", breeding_method, BREEDING_METHODS)
            planned = self._as_str("planned_insemination_date", planned_insemination_date)
            semen_order = self._as_str("semen_order_id", semen_order_id)
            order_status = self._as_enum("status", status, ORDER_STATUSES)
            order_priority = self._as_enum("priority", priority, PRIORITIES)
            vet_id = self._as_str("requested_vet_id", requested_vet_id)

            self._require_owned_mare("mare_id", mare)
            self._require_stallion("stallion_id", stallion)
            self._require_vet("requested_vet_id", vet_id)
            season, season_start, season_end = self._season_window()
            planned_date = _parse_calendar_date("planned_insemination_date", planned)
            if not (season_start <= planned_date <= season_end):
                raise _Refusal(
                    "date_outside_season",
                    f"planned_insemination_date must fall between {season.starts_on} and {season.ends_on}",
                    "planned_insemination_date",
                )

            versions = self.config.breeding_service_orders.get(order_id) or []
            self._check_version_chain(versions, version_no, predecessor, order_id, "breeding order")

            row = BreedingServiceOrder(
                breeding_order_id=order_id,
                version=version_no,
                predecessor_version=predecessor,
                season_id=season.season_id,
                farm_id=self.config.farm_id,
                mare_id=mare,
                stallion_id=stallion,
                breeding_method=method,
                planned_insemination_date=planned_date.isoformat(),
                semen_order_id=semen_order,
                status=order_status,
                priority=order_priority,
                requested_vet_id=vet_id,
                exported_at=self.config.current_time,
            )
            updated = dict(self.config.breeding_service_orders)
            updated[order_id] = list(versions) + [row]
            self.config.breeding_service_orders = updated
            return self._order_wire(row)
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    @tool
    def save_semen_order_draft(
        self,
        semen_order_id: str,
        mare_id: Optional[str] = None,
        stallion_id: Optional[str] = None,
        collection_date: Optional[str] = None,
        doses_requested: Optional[int] = None,
        semen_type: Optional[Literal["FRESH_COOLED", "FROZEN"]] = None,
        shipping_method: Optional[Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"]] = None,
        receiving_vet_id: Optional[str] = None,
        requested_ship_date: Optional[str] = None,
    ) -> dict:
        """Create or edit the farm's unsent semen order draft so wrong values can be fixed before the wire is transmitted.

        Supplied fields overwrite the stored draft, omitted fields keep their stored value. Drafts are permissive:
        completeness, positive doses and the semen-type/shipping pairing are validated only by
        export_semen_order, so a known-wrong draft is never sent. No wire record is created.

        Args:
            semen_order_id: Business identifier of the semen order, e.g. SEM-2026-0034 (already drafted, unsent).
            mare_id: Mare the doses are booked for, e.g. MARE-2026-0147.
            stallion_id: Reference stallion, e.g. STL-2026-0021.
            collection_date: Requested America/New_York collection date (YYYY-MM-DD).
            doses_requested: Whole number of doses; must be positive to export.
            semen_type: FRESH_COOLED or FROZEN.
            shipping_method: COOLED_OVERNIGHT (with FRESH_COOLED) or FROZEN_OVERNIGHT (with FROZEN).
            receiving_vet_id: Receiving veterinarian, VET-012.
            requested_ship_date: Requested America/New_York ship date (YYYY-MM-DD).

        Returns:
            The stored draft with draft true, semen_order_id, mare_id, stallion_id, collection_date,
            doses_requested, dose_unit, semen_type, shipping_method, receiving_vet_id, requested_ship_date and
            the local updated_at, or an error envelope when the order is terminal or an argument is malformed.
        """
        try:
            order_id = self._as_str("semen_order_id", semen_order_id)
            updates = {
                "mare_id": self._as_opt_str("mare_id", mare_id),
                "stallion_id": self._as_opt_str("stallion_id", stallion_id),
                "semen_type": None if semen_type is None else self._as_enum("semen_type", semen_type, SEMEN_TYPES),
                "shipping_method": (
                    None
                    if shipping_method is None
                    else self._as_enum("shipping_method", shipping_method, SHIPPING_METHODS)
                ),
                "receiving_vet_id": self._as_opt_str("receiving_vet_id", receiving_vet_id),
            }
            if collection_date is not None:
                updates["collection_date"] = _parse_calendar_date("collection_date", collection_date).isoformat()
            if requested_ship_date is not None:
                updates["requested_ship_date"] = _parse_calendar_date(
                    "requested_ship_date", requested_ship_date
                ).isoformat()
            if doses_requested is not None:
                updates["doses_requested"] = self._as_int("doses_requested", doses_requested)

            versions = self.config.semen_orders.get(order_id) or []
            if versions:
                current = max(versions, key=lambda row: row.version)
                if current.status in _TERMINAL_STATUSES:
                    raise _Refusal(
                        "terminal_order",
                        f"semen order {order_id} is {current.status} and accepts no replacement draft",
                        "semen_order_id",
                    )

            existing = self.config.semen_order_drafts.get(order_id)
            base = existing.model_dump() if existing is not None else {"semen_order_id": order_id}
            merged = dict(base)
            for key, value in updates.items():
                if value is not None:
                    merged[key] = value
            merged["semen_order_id"] = order_id
            merged["dose_unit"] = "dose"
            merged["updated_at"] = self.config.current_time
            draft = SemenOrderDraft(**merged)

            updated = dict(self.config.semen_order_drafts)
            updated[order_id] = draft
            self.config.semen_order_drafts = updated

            payload = self._semen_draft_dict(draft)
            payload.pop("version")
            payload.pop("predecessor_version")
            payload["draft"] = True
            return payload
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    @tool
    def export_semen_order(
        self,
        semen_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["REQUESTED", "CANCELLED", "WITHDRAWN"] = "REQUESTED",
    ) -> dict:
        """Transmit the stored semen order draft to Meadowview Stallion Station, as a first, corrected or terminal version.

        REQUESTED exports the whole draft after validating completeness, positive doses, the semen-type/shipping
        pairing, season and current-date bounds and the reference mare, stallion and receiving vet. CANCELLED or
        WITHDRAWN carries the prior version's values forward, discards any lingering draft and is terminal.

        Args:
            semen_order_id: Business identifier of the drafted semen order, e.g. SEM-2026-0034.
            version: 1 for the first export, otherwise the stored current version plus one.
            predecessor_version: The immediately prior version; null only for a first export.
            status: REQUESTED (default), CANCELLED or WITHDRAWN; terminal values need a prior version.

        Returns:
            The stored wire object with semen_order_id, version, predecessor_version, season_id, farm_id,
            mare_id, stallion_id, collection_date, doses_requested, dose_unit, semen_type, shipping_method,
            receiving_vet_id, status and requested_ship_date, or an error envelope when refused.
        """
        try:
            order_id = self._as_str("semen_order_id", semen_order_id)
            version_no = self._as_int("version", version)
            predecessor = self._as_opt_int("predecessor_version", predecessor_version)
            order_status = self._as_enum("status", status, ORDER_STATUSES)

            versions = self.config.semen_orders.get(order_id) or []
            current = self._check_version_chain(versions, version_no, predecessor, order_id, "semen order")
            season, season_start, season_end = self._season_window()
            today = _new_york_date(self._now())
            drafts = dict(self.config.semen_order_drafts)

            if order_status == "REQUESTED":
                draft = drafts.get(order_id)
                if draft is None:
                    raise _Refusal("draft_missing", f"no unsent semen order draft {order_id}", "semen_order_id")
                required = (
                    "mare_id",
                    "stallion_id",
                    "collection_date",
                    "doses_requested",
                    "semen_type",
                    "shipping_method",
                    "receiving_vet_id",
                    "requested_ship_date",
                )
                missing = [field for field in required if getattr(draft, field) is None]
                if missing:
                    raise _Refusal(
                        "incomplete_draft",
                        f"draft {order_id} is missing {', '.join(missing)}; save those values before export",
                        missing[0],
                    )
                if draft.doses_requested <= 0:
                    raise _Refusal(
                        "invalid_doses",
                        f"doses_requested must be a positive whole number, got {draft.doses_requested}",
                        "doses_requested",
                    )
                if draft.semen_type == "FRESH_COOLED" and draft.shipping_method != "COOLED_OVERNIGHT":
                    raise _Refusal(
                        "semen_type_mismatch",
                        "FRESH_COOLED semen must ship COOLED_OVERNIGHT",
                        "shipping_method",
                    )
                if draft.semen_type == "FROZEN" and draft.shipping_method != "FROZEN_OVERNIGHT":
                    raise _Refusal(
                        "semen_type_mismatch",
                        "FROZEN semen must ship FROZEN_OVERNIGHT",
                        "shipping_method",
                    )
                self._require_owned_mare("mare_id", draft.mare_id)
                self._require_stallion("stallion_id", draft.stallion_id)
                self._require_vet("receiving_vet_id", draft.receiving_vet_id)
                collection = _parse_calendar_date("collection_date", draft.collection_date)
                ship_date = _parse_calendar_date("requested_ship_date", draft.requested_ship_date)
                for field, value in (("collection_date", collection), ("requested_ship_date", ship_date)):
                    if not (season_start <= value <= season_end):
                        raise _Refusal(
                            "date_outside_season",
                            f"{field} must fall between {season.starts_on} and {season.ends_on}",
                            field,
                        )
                    if value < today:
                        raise _Refusal(
                            "date_in_past",
                            f"{field} {value.isoformat()} is before the current America/New_York date "
                            f"{today.isoformat()}",
                            field,
                        )
                row = SemenOrder(
                    semen_order_id=order_id,
                    version=version_no,
                    predecessor_version=predecessor,
                    season_id=season.season_id,
                    farm_id=self.config.farm_id,
                    mare_id=draft.mare_id,
                    stallion_id=draft.stallion_id,
                    collection_date=collection.isoformat(),
                    doses_requested=draft.doses_requested,
                    dose_unit="dose",
                    semen_type=draft.semen_type,
                    shipping_method=draft.shipping_method,
                    receiving_vet_id=draft.receiving_vet_id,
                    status="REQUESTED",
                    requested_ship_date=ship_date.isoformat(),
                    exported_at=self.config.current_time,
                )
            else:
                if current is None:
                    raise _Refusal(
                        "missing_prior_version",
                        f"{order_status} needs an existing exported version of semen order {order_id}",
                        "status",
                    )
                row = SemenOrder(
                    semen_order_id=order_id,
                    version=version_no,
                    predecessor_version=predecessor,
                    season_id=current.season_id,
                    farm_id=current.farm_id,
                    mare_id=current.mare_id,
                    stallion_id=current.stallion_id,
                    collection_date=current.collection_date,
                    doses_requested=current.doses_requested,
                    dose_unit=current.dose_unit,
                    semen_type=current.semen_type,
                    shipping_method=current.shipping_method,
                    receiving_vet_id=current.receiving_vet_id,
                    status=order_status,
                    requested_ship_date=current.requested_ship_date,
                    exported_at=self.config.current_time,
                )

            updated_orders = dict(self.config.semen_orders)
            updated_orders[order_id] = list(versions) + [row]
            drafts.pop(order_id, None)
            self.config.semen_orders = updated_orders
            self.config.semen_order_drafts = drafts
            return self._semen_wire(row)
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    # ---------------------------------------------------------------- imports

    @tool
    def import_semen_shipment(
        self,
        semen_shipment_id: str,
        version: int,
        predecessor_version: Optional[int],
        semen_order_id: str,
        semen_order_version: int,
        stallion_id: str,
        mare_id: str,
        collection_date: str,
        doses_shipped: int,
        dose_unit: str,
        shipped_at: str,
        shipping_method: Literal["COOLED_OVERNIGHT", "FROZEN_OVERNIGHT"],
        container_id: str,
        temperature_c: float,
        receiving_vet_id: str,
        status: Literal["SHIPPED", "DELIVERED", "EXCEPTION", "CANCELLED"],
    ) -> dict:
        """Receive Meadowview Stallion Station's exact shipment wire, one immutable row per shipment version.

        The notice proves only that doses were released: it is not proof of receipt, insemination or a farm semen
        balance. The highest stored version is current and superseded versions stay readable. An exact duplicate,
        a conflicting re-use of a stored version, a broken version chain, an unknown semen order citation or a
        malformed enum, dose_unit or temperature is refused with no write.

        Args:
            semen_shipment_id: Shipment business identifier, e.g. SHP-2026-0088.
            version: Shipment version; 1 for the first, current plus one for a correction.
            predecessor_version: Immediately prior shipment version; null only with version 1.
            semen_order_id: Semen order the station shipped against; must be one this farm exported.
            semen_order_version: Exact exported semen order version evaluated.
            stallion_id: Stallion the doses came from.
            mare_id: Mare the doses are destined for.
            collection_date: America/New_York collection date (YYYY-MM-DD) reported by the station.
            doses_shipped: Whole doses in the shipment.
            dose_unit: Must be 'dose'.
            shipped_at: UTC ISO 8601 dispatch instant, e.g. 2026-03-03T14:20:00Z.
            shipping_method: COOLED_OVERNIGHT or FROZEN_OVERNIGHT.
            container_id: Shipping container identifier, e.g. EQ-CONT-17.
            temperature_c: Container temperature in Celsius to one decimal, e.g. 5.0.
            receiving_vet_id: Consigned veterinarian, VET-012.
            status: SHIPPED, DELIVERED, EXCEPTION or CANCELLED as reported by the station.

        Returns:
            The stored row with every wire field retained, plus current and the local received_at, or an error
            envelope naming the refused field.
        """
        try:
            shipment_id = self._as_str("semen_shipment_id", semen_shipment_id)
            version_no = self._as_int("version", version)
            predecessor = self._as_opt_int("predecessor_version", predecessor_version)
            order_id = self._as_str("semen_order_id", semen_order_id)
            order_version = self._as_int("semen_order_version", semen_order_version)
            stallion = self._as_str("stallion_id", stallion_id)
            mare = self._as_str("mare_id", mare_id)
            collection = _parse_calendar_date("collection_date", collection_date).isoformat()
            doses = self._as_int("doses_shipped", doses_shipped)
            unit = self._as_str("dose_unit", dose_unit)
            if unit != "dose":
                raise _Refusal("invalid_dose_unit", "dose_unit must be 'dose'", "dose_unit")
            shipped = self._as_str("shipped_at", shipped_at)
            _parse_utc_instant("shipped_at", shipped)
            method = self._as_enum("shipping_method", shipping_method, SHIPPING_METHODS)
            container = self._as_str("container_id", container_id)
            temperature = self._as_number("temperature_c", temperature_c)
            if Decimal(str(temperature)).as_tuple().exponent < -1:
                raise _Refusal(
                    "invalid_temperature",
                    f"temperature_c must carry at most one decimal, got {temperature_c}",
                    "temperature_c",
                )
            vet_id = self._as_str("receiving_vet_id", receiving_vet_id)
            shipment_status = self._as_enum("status", status, SHIPMENT_STATUSES)

            row = ReceivedSemenShipment(
                semen_shipment_id=shipment_id,
                version=version_no,
                predecessor_version=predecessor,
                semen_order_id=order_id,
                semen_order_version=order_version,
                stallion_id=stallion,
                mare_id=mare,
                collection_date=collection,
                doses_shipped=doses,
                dose_unit=unit,
                shipped_at=shipped,
                shipping_method=method,
                container_id=container,
                temperature_c=temperature,
                receiving_vet_id=vet_id,
                status=shipment_status,
                received_at=self.config.current_time,
            )
            incoming = self._shipment_wire(row)

            versions = self.config.received_semen_shipments.get(shipment_id) or []
            for stored in versions:
                if stored.version == version_no:
                    if self._shipment_wire(stored) == incoming:
                        raise _Refusal(
                            "duplicate_import",
                            f"semen shipment {shipment_id} version {version_no} is already stored with these values",
                            "version",
                        )
                    raise _Refusal(
                        "conflicting_version",
                        f"semen shipment {shipment_id} version {version_no} is already stored with different "
                        "values; send the correction as the next version",
                        "version",
                    )
            self._check_inbound_chain(versions, version_no, predecessor, shipment_id, "semen shipment")

            cited = self.config.semen_orders.get(order_id) or []
            if order_version not in {stored.version for stored in cited}:
                raise _Refusal(
                    "unknown_order_citation",
                    f"semen order {order_id} version {order_version} has not been exported by this farm",
                    "semen_order_version",
                )

            updated = dict(self.config.received_semen_shipments)
            updated[shipment_id] = list(versions) + [row]
            self.config.received_semen_shipments = updated

            payload = dict(incoming)
            payload["current"] = True
            payload["received_at"] = row.received_at
            return payload
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    @tool
    def import_breeding_report(
        self,
        breeding_report_id: str,
        version: int,
        predecessor_version: Optional[int],
        breeding_order_id: str,
        breeding_order_version: int,
        farm_id: str,
        mare_id: str,
        exam_date: str,
        follicle_size_mm: int,
        insemination_datetime: str,
        semen_shipment_id: str,
        semen_shipment_version: int,
        doses_used: int,
        dose_unit: str,
        breeding_result: Literal["INSEMINATED", "OVULATED", "NOT_BREED"],
        pregnancy_status: Literal["PENDING", "PREGNANT", "NOT_PREGNANT", "UNKNOWN"],
        embryo_report_id: Optional[str],
        embryo_report_version: Optional[int],
        next_exam_date: Optional[str],
        status: Literal["FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Receive the veterinarian's exact breeding report wire, one immutable row per report version.

        The report is the farm's evidence of an actual breeding and its only channel for the laboratory's
        embryo_report_id and version. A VOID current version is retained but non-authoritative. An exact
        duplicate, a conflicting re-use of a stored version, a broken chain, a CORRECTED or VOID first version,
        an unknown order or shipment citation, a farm_id other than FRM-001, an unowned mare or a malformed
        enum, dose_unit or date is refused with no write.

        Args:
            breeding_report_id: Report business identifier, e.g. BRR-2026-0011.
            version: Report version; 1 for the first, current plus one for a correction or void.
            predecessor_version: Immediately prior report version; null only with version 1.
            breeding_order_id: Breeding service order the report evaluates.
            breeding_order_version: Exact exported breeding order version the report authorizes.
            farm_id: Must be FRM-001.
            mare_id: Owned mare examined, e.g. MARE-2026-0147.
            exam_date: America/New_York examination date (YYYY-MM-DD).
            follicle_size_mm: Whole-millimetre follicle size, e.g. 42.
            insemination_datetime: UTC ISO 8601 insemination instant, e.g. 2026-03-04T15:10:00Z.
            semen_shipment_id: Shipment the vet recorded against; must already be received here.
            semen_shipment_version: Exact received shipment version evaluated.
            doses_used: Whole doses used.
            dose_unit: Must be 'dose'.
            breeding_result: INSEMINATED, OVULATED or NOT_BREED.
            pregnancy_status: PENDING, PREGNANT, NOT_PREGNANT or UNKNOWN.
            embryo_report_id: Embryo report identifier, or null when results have not been received.
            embryo_report_version: Embryo report version, null exactly when embryo_report_id is null.
            next_exam_date: America/New_York next examination date (YYYY-MM-DD), or null when not scheduled.
            status: FINAL, CORRECTED or VOID.

        Returns:
            The stored row with every wire field retained, plus current and the local received_at, or an error
            envelope naming the refused field.
        """
        try:
            report_id = self._as_str("breeding_report_id", breeding_report_id)
            version_no = self._as_int("version", version)
            predecessor = self._as_opt_int("predecessor_version", predecessor_version)
            order_id = self._as_str("breeding_order_id", breeding_order_id)
            order_version = self._as_int("breeding_order_version", breeding_order_version)
            farm = self._as_str("farm_id", farm_id)
            if farm != self.config.farm_id:
                raise _Refusal("invalid_farm", f"farm_id must be {self.config.farm_id}", "farm_id")
            mare = self._as_str("mare_id", mare_id)
            self._require_owned_mare("mare_id", mare)
            exam = _parse_calendar_date("exam_date", exam_date).isoformat()
            follicle = self._as_int("follicle_size_mm", follicle_size_mm)
            insemination = self._as_str("insemination_datetime", insemination_datetime)
            _parse_utc_instant("insemination_datetime", insemination)
            shipment_id = self._as_str("semen_shipment_id", semen_shipment_id)
            shipment_version = self._as_int("semen_shipment_version", semen_shipment_version)
            doses = self._as_int("doses_used", doses_used)
            unit = self._as_str("dose_unit", dose_unit)
            if unit != "dose":
                raise _Refusal("invalid_dose_unit", "dose_unit must be 'dose'", "dose_unit")
            result = self._as_enum("breeding_result", breeding_result, BREEDING_RESULTS)
            pregnancy = self._as_enum("pregnancy_status", pregnancy_status, PREGNANCY_STATUSES)
            embryo_id = self._as_opt_str("embryo_report_id", embryo_report_id)
            embryo_version = self._as_opt_int("embryo_report_version", embryo_report_version)
            if (embryo_id is None) != (embryo_version is None):
                field = "embryo_report_id" if embryo_id is None else "embryo_report_version"
                raise _Refusal(
                    "invalid_embryo_citation",
                    "embryo_report_id and embryo_report_version must both be set or both be null",
                    field,
                )
            next_exam = None
            if next_exam_date is not None:
                next_exam = _parse_calendar_date("next_exam_date", next_exam_date).isoformat()
            report_status = self._as_enum("status", status, REPORT_STATUSES)

            row = ReceivedBreedingReport(
                breeding_report_id=report_id,
                version=version_no,
                predecessor_version=predecessor,
                breeding_order_id=order_id,
                breeding_order_version=order_version,
                farm_id=farm,
                mare_id=mare,
                exam_date=exam,
                follicle_size_mm=follicle,
                insemination_datetime=insemination,
                semen_shipment_id=shipment_id,
                semen_shipment_version=shipment_version,
                doses_used=doses,
                dose_unit=unit,
                breeding_result=result,
                pregnancy_status=pregnancy,
                embryo_report_id=embryo_id,
                embryo_report_version=embryo_version,
                next_exam_date=next_exam,
                status=report_status,
                received_at=self.config.current_time,
            )
            incoming = self._report_wire(row)

            versions = self.config.received_breeding_reports.get(report_id) or []
            for stored in versions:
                if stored.version == version_no:
                    if self._report_wire(stored) == incoming:
                        raise _Refusal(
                            "duplicate_import",
                            f"breeding report {report_id} version {version_no} is already stored with these values",
                            "version",
                        )
                    raise _Refusal(
                        "conflicting_version",
                        f"breeding report {report_id} version {version_no} is already stored with different "
                        "values; send the correction as the next version",
                        "version",
                    )
            if not versions and report_status != "FINAL":
                raise _Refusal(
                    "invalid_version",
                    f"breeding report {report_id} has never been received; the first version must be FINAL, "
                    f"not {report_status}",
                    "status",
                )
            self._check_inbound_chain(versions, version_no, predecessor, report_id, "breeding report")

            if self._order_version(order_id, order_version) is None:
                raise _Refusal(
                    "unknown_order_citation",
                    f"breeding order {order_id} version {order_version} has not been exported by this farm",
                    "breeding_order_version",
                )
            shipment_versions = self.config.received_semen_shipments.get(shipment_id) or []
            if shipment_version not in {stored.version for stored in shipment_versions}:
                raise _Refusal(
                    "unknown_shipment_citation",
                    f"semen shipment {shipment_id} version {shipment_version} has not been received",
                    "semen_shipment_version",
                )

            updated = dict(self.config.received_breeding_reports)
            updated[report_id] = list(versions) + [row]
            self.config.received_breeding_reports = updated

            payload = dict(incoming)
            payload["current"] = True
            payload["received_at"] = row.received_at
            return payload
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    @tool
    def import_registration_certificate(
        self,
        registration_certificate_id: str,
        version: int,
        predecessor_version: Optional[int],
        registration_application_id: str,
        registration_application_version: int,
        registry_id: str,
        foal_id: str,
        foal_name: str,
        sire_id: str,
        dam_id: str,
        registration_number: str,
        issued_date: str,
        status: Literal["REGISTERED", "CORRECTED", "VOID"],
    ) -> dict:
        """Receive American Sport Horse Registry's exact certificate wire, one immutable row per certificate version.

        The certificate records the registry's decision against one exact application version; it is not proof of
        birth or custody. A VOID certificate is retained as history and the highest stored version is current. An
        exact duplicate, a conflicting re-use of a stored version, a broken chain, an unknown application
        citation, a registry other than REG-ASH or a malformed date is refused with no write.

        Args:
            registration_certificate_id: Certificate business identifier, e.g. CERT-2027-0003.
            version: Certificate version; 1 for the first, current plus one for a correction or void.
            predecessor_version: Immediately prior certificate version; null only with version 1.
            registration_application_id: Application the registry decided; must be one this farm exported.
            registration_application_version: Exact exported application version evaluated.
            registry_id: Must be REG-ASH.
            foal_id: Registered foal, e.g. FOAL-2027-0031.
            foal_name: Registered name, e.g. Rosewood Comet.
            sire_id: Sire on the certificate.
            dam_id: Dam on the certificate.
            registration_number: Assigned registry number, e.g. ASH-2027-000431.
            issued_date: America/New_York issue date (YYYY-MM-DD), e.g. 2027-05-15.
            status: REGISTERED, CORRECTED or VOID.

        Returns:
            The stored row with every wire field retained, plus current and the local received_at, or an error
            envelope naming the refused field.
        """
        try:
            certificate_id = self._as_str("registration_certificate_id", registration_certificate_id)
            version_no = self._as_int("version", version)
            predecessor = self._as_opt_int("predecessor_version", predecessor_version)
            application_id = self._as_str("registration_application_id", registration_application_id)
            application_version = self._as_int("registration_application_version", registration_application_version)
            registry = self._as_str("registry_id", registry_id)
            expected_registry = self._registry_id()
            if registry != expected_registry:
                raise _Refusal(
                    "invalid_registry",
                    f"registry_id must be {expected_registry}",
                    "registry_id",
                )
            foal = self._as_str("foal_id", foal_id)
            name = self._as_str("foal_name", foal_name)
            sire = self._as_str("sire_id", sire_id)
            dam = self._as_str("dam_id", dam_id)
            number = self._as_str("registration_number", registration_number)
            issued = _parse_calendar_date("issued_date", issued_date).isoformat()
            certificate_status = self._as_enum("status", status, CERTIFICATE_STATUSES)

            row = ReceivedRegistrationCertificate(
                registration_certificate_id=certificate_id,
                version=version_no,
                predecessor_version=predecessor,
                registration_application_id=application_id,
                registration_application_version=application_version,
                registry_id=registry,
                foal_id=foal,
                foal_name=name,
                sire_id=sire,
                dam_id=dam,
                registration_number=number,
                issued_date=issued,
                status=certificate_status,
                received_at=self.config.current_time,
            )
            incoming = self._certificate_wire(row)

            versions = self.config.received_registration_certificates.get(certificate_id) or []
            for stored in versions:
                if stored.version == version_no:
                    if self._certificate_wire(stored) == incoming:
                        raise _Refusal(
                            "duplicate_import",
                            f"registration certificate {certificate_id} version {version_no} is already stored "
                            "with these values",
                            "version",
                        )
                    raise _Refusal(
                        "conflicting_version",
                        f"registration certificate {certificate_id} version {version_no} is already stored with "
                        "different values; send the correction as the next version",
                        "version",
                    )
            self._check_inbound_chain(versions, version_no, predecessor, certificate_id, "registration certificate")

            cited = self.config.registration_applications.get(application_id) or []
            if application_version not in {stored.version for stored in cited}:
                raise _Refusal(
                    "unknown_application_citation",
                    f"registration application {application_id} version {application_version} has not been exported",
                    "registration_application_version",
                )

            updated = dict(self.config.received_registration_certificates)
            updated[certificate_id] = list(versions) + [row]
            self.config.received_registration_certificates = updated

            payload = dict(incoming)
            payload["current"] = True
            payload["received_at"] = row.received_at
            return payload
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    # ------------------------------------------------------ farm-side lifecycle

    @tool
    def record_foaling(
        self,
        foal_id: str,
        foal_name: str,
        dam_id: str,
        sire_id: str,
        foaling_datetime: str,
        breeding_report_id: str,
    ) -> dict:
        """Record the 2027 birth locally so a registration application can draw the foal identity and birth date from it.

        The record is farm evidence, not a registry or clinical finding. The dam must be an owned mare and the
        named breeding report's current version must not be VOID, must report INSEMINATED for that mare, and must
        cite a breeding order version whose stallion is the stated sire. The birth instant may not precede that
        report's insemination nor follow current_time; birth_date is derived in America/New_York.

        Args:
            foal_id: New foal business identifier, e.g. FOAL-2027-0031; must not already exist.
            foal_name: Name to appear on the registration application, e.g. Rosewood Comet.
            dam_id: Dam of record, an owned mare; stays the donor mare after embryo transfer.
            sire_id: Sire; must match the stallion of the breeding order version cited by the report.
            foaling_datetime: UTC ISO 8601 birth instant, e.g. 2027-04-22T06:35:00Z.
            breeding_report_id: Received breeding report this foaling rests on, e.g. BRR-2026-0011.

        Returns:
            The stored foaling record with foal_id, foal_name, dam_id, sire_id, foaling_datetime, derived
            birth_date, breeding_report_id, created_at and amended_at, or an error envelope when refused.
        """
        try:
            foal = self._as_str("foal_id", foal_id)
            name = self._as_str("foal_name", foal_name)
            dam = self._as_str("dam_id", dam_id)
            sire = self._as_str("sire_id", sire_id)
            instant_text = self._as_str("foaling_datetime", foaling_datetime)
            instant = _parse_utc_instant("foaling_datetime", instant_text)
            report_id = self._as_str("breeding_report_id", breeding_report_id)

            if foal in self.config.foaling_records:
                raise _Refusal(
                    "duplicate_foal_id",
                    f"foaling record {foal} already exists; amend it instead",
                    "foal_id",
                )
            self._validate_foaling(dam, sire, instant, report_id)

            row = FoalingRecord(
                foal_id=foal,
                foal_name=name,
                dam_id=dam,
                sire_id=sire,
                foaling_datetime=instant_text,
                birth_date=_new_york_date(instant).isoformat(),
                breeding_report_id=report_id,
                created_at=self.config.current_time,
                amended_at=None,
            )
            updated = dict(self.config.foaling_records)
            updated[foal] = row
            self.config.foaling_records = updated
            return self._foaling_dict(row)
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    @tool
    def amend_foaling_record(
        self,
        foal_id: str,
        foal_name: Optional[str] = None,
        sire_id: Optional[str] = None,
        foaling_datetime: Optional[str] = None,
        breeding_report_id: Optional[str] = None,
    ) -> dict:
        """Correct a local foaling record without rewriting any exported registration application version.

        Only the supplied fields change; birth_date is re-derived and every record_foaling check is re-applied to
        the complete resulting record. An exported application that no longer matches shows up as stale through
        list_registration_applications until the draft is re-saved and a higher application version is exported.

        Args:
            foal_id: Existing foaling record to amend, e.g. FOAL-2027-0031.
            foal_name: Corrected foal name; omitted keeps the stored value.
            sire_id: Corrected sire; omitted keeps the stored value.
            foaling_datetime: Corrected UTC ISO 8601 birth instant; omitted keeps the stored value.
            breeding_report_id: Replacement received breeding report, used when the vet retires a report as VOID
                and issues a new ID; omitted keeps the stored value.

        Returns:
            The amended foaling record with its derived birth_date, created_at and amended_at, or an error
            envelope when the foal is unknown or a causal check fails.
        """
        try:
            foal = self._as_str("foal_id", foal_id)
            existing = self.config.foaling_records.get(foal)
            if existing is None:
                raise _Refusal("unknown_foal", f"no foaling record {foal}", "foal_id")

            name = existing.foal_name if foal_name is None else self._as_str("foal_name", foal_name)
            sire = existing.sire_id if sire_id is None else self._as_str("sire_id", sire_id)
            report_id = (
                existing.breeding_report_id
                if breeding_report_id is None
                else self._as_str("breeding_report_id", breeding_report_id)
            )
            if foaling_datetime is None:
                instant_text = existing.foaling_datetime
            else:
                instant_text = self._as_str("foaling_datetime", foaling_datetime)
            instant = _parse_utc_instant("foaling_datetime", instant_text)

            self._validate_foaling(existing.dam_id, sire, instant, report_id)

            row = FoalingRecord(
                foal_id=foal,
                foal_name=name,
                dam_id=existing.dam_id,
                sire_id=sire,
                foaling_datetime=instant_text,
                birth_date=_new_york_date(instant).isoformat(),
                breeding_report_id=report_id,
                created_at=existing.created_at,
                amended_at=self.config.current_time,
            )
            updated = dict(self.config.foaling_records)
            updated[foal] = row
            self.config.foaling_records = updated
            return self._foaling_dict(row)
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    @tool
    def save_registration_application_draft(
        self,
        registration_application_id: str,
        foal_id: str,
    ) -> dict:
        """Build or refresh the registration application draft from farm evidence so the manager can review it before export.

        Every wire business field is derived: the foal identity and birth date from the foaling record, the
        breeding method from the breeding order version cited by that record's current non-VOID breeding report,
        the embryo citation from the same report, and the registry and fee from local reference rows. Re-saving
        replaces the draft snapshot; a withdrawn application accepts no draft.

        Args:
            registration_application_id: Business identifier of the application, e.g. REG-2027-0007.
            foal_id: Foaling record the application derives from, e.g. FOAL-2027-0031.

        Returns:
            The draft with draft true, registration_application_id, registry_id, farm_id, foal_id, foal_name,
            sire_id, dam_id, birth_date, breeding_method, embryo_report_id, embryo_report_version, fee_amount,
            currency and the local updated_at, or an error envelope when derivation is blocked.
        """
        try:
            application_id = self._as_str("registration_application_id", registration_application_id)
            foal = self._as_str("foal_id", foal_id)

            versions = self.config.registration_applications.get(application_id) or []
            if versions:
                current = max(versions, key=lambda row: row.version)
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "terminal_status",
                        f"registration application {application_id} is WITHDRAWN and accepts no further version",
                        "registration_application_id",
                    )

            derived = self._derive_application(foal)
            draft = RegistrationApplicationDraft(
                registration_application_id=application_id,
                registry_id=derived["registry_id"],
                farm_id=derived["farm_id"],
                foal_id=derived["foal_id"],
                foal_name=derived["foal_name"],
                sire_id=derived["sire_id"],
                dam_id=derived["dam_id"],
                birth_date=derived["birth_date"],
                breeding_method=derived["breeding_method"],
                embryo_report_id=derived["embryo_report_id"],
                embryo_report_version=derived["embryo_report_version"],
                fee_amount=derived["fee_amount"],
                currency=derived["currency"],
                status="SUBMITTED",
                updated_at=self.config.current_time,
            )
            updated = dict(self.config.registration_application_drafts)
            updated[application_id] = draft
            self.config.registration_application_drafts = updated

            payload = self._application_draft_dict(draft)
            payload.pop("version")
            payload.pop("predecessor_version")
            payload["draft"] = True
            return payload
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    @tool
    def export_registration_application(
        self,
        registration_application_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"] = "SUBMITTED",
    ) -> dict:
        """Send the derived registration application draft to American Sport Horse Registry, or withdraw it terminally.

        SUBMITTED exports the stored draft as the sixteen-key REG wire after re-deriving from farm evidence, so a
        draft left behind by an amended foaling record or a superseded embryo citation is refused until it is
        re-saved. WITHDRAWN carries the current version's values forward, discards any draft and is terminal; an
        export identical to the current version is refused.

        Args:
            registration_application_id: Business identifier of the drafted application, e.g. REG-2027-0007.
            version: 1 for the first export, otherwise the stored current version plus one.
            predecessor_version: The immediately prior version; null only for a first export.
            status: SUBMITTED (default) or WITHDRAWN.

        Returns:
            The stored wire object with registration_application_id, version, predecessor_version, registry_id,
            farm_id, foal_id, foal_name, sire_id, dam_id, birth_date, breeding_method, embryo_report_id,
            embryo_report_version, fee_amount, currency and status, or an error envelope when refused.
        """
        try:
            application_id = self._as_str("registration_application_id", registration_application_id)
            version_no = self._as_int("version", version)
            predecessor = self._as_opt_int("predecessor_version", predecessor_version)
            application_status = self._as_enum("status", status, APPLICATION_STATUSES)

            versions = self.config.registration_applications.get(application_id) or []
            current = self._check_version_chain(
                versions, version_no, predecessor, application_id, "registration application"
            )
            drafts = dict(self.config.registration_application_drafts)

            if application_status == "SUBMITTED":
                draft = drafts.get(application_id)
                if draft is None:
                    raise _Refusal(
                        "draft_missing",
                        f"no unsent registration application draft {application_id}; save the draft first",
                        "registration_application_id",
                    )
                derived = self._derive_application(draft.foal_id)
                if (draft.embryo_report_id, draft.embryo_report_version) != (
                    derived["embryo_report_id"],
                    derived["embryo_report_version"],
                ):
                    raise _Refusal(
                        "stale_embryo_citation",
                        f"draft cites {draft.embryo_report_id} version {draft.embryo_report_version} but "
                        f"{derived['embryo_report_id']} version {derived['embryo_report_version']} is current; "
                        "re-save the draft",
                        "registration_application_id",
                    )
                for field in (
                    "registry_id",
                    "farm_id",
                    "foal_id",
                    "foal_name",
                    "sire_id",
                    "dam_id",
                    "birth_date",
                    "breeding_method",
                    "fee_amount",
                    "currency",
                ):
                    if getattr(draft, field) != derived[field]:
                        raise _Refusal(
                            "stale_draft",
                            f"draft {field} {getattr(draft, field)!r} no longer matches farm evidence "
                            f"{derived[field]!r}; re-save the draft",
                            "registration_application_id",
                        )
                if current is not None:
                    current_wire = self._application_wire(current)
                    if all(current_wire[field] == derived[field] for field in derived):
                        raise _Refusal(
                            "duplicate_export",
                            f"registration application {application_id} version {current.version} already "
                            "carries these values",
                            "version",
                        )
                row = RegistrationApplication(
                    registration_application_id=application_id,
                    version=version_no,
                    predecessor_version=predecessor,
                    registry_id=derived["registry_id"],
                    farm_id=derived["farm_id"],
                    foal_id=derived["foal_id"],
                    foal_name=derived["foal_name"],
                    sire_id=derived["sire_id"],
                    dam_id=derived["dam_id"],
                    birth_date=derived["birth_date"],
                    breeding_method=derived["breeding_method"],
                    embryo_report_id=derived["embryo_report_id"],
                    embryo_report_version=derived["embryo_report_version"],
                    fee_amount=derived["fee_amount"],
                    currency=derived["currency"],
                    status="SUBMITTED",
                    exported_at=self.config.current_time,
                )
            else:
                if current is None:
                    raise _Refusal(
                        "missing_prior_version",
                        f"WITHDRAWN needs an existing exported version of registration application "
                        f"{application_id}",
                        "status",
                    )
                row = RegistrationApplication(
                    registration_application_id=application_id,
                    version=version_no,
                    predecessor_version=predecessor,
                    registry_id=current.registry_id,
                    farm_id=current.farm_id,
                    foal_id=current.foal_id,
                    foal_name=current.foal_name,
                    sire_id=current.sire_id,
                    dam_id=current.dam_id,
                    birth_date=current.birth_date,
                    breeding_method=current.breeding_method,
                    embryo_report_id=current.embryo_report_id,
                    embryo_report_version=current.embryo_report_version,
                    fee_amount=current.fee_amount,
                    currency=current.currency,
                    status="WITHDRAWN",
                    exported_at=self.config.current_time,
                )

            updated_versions = dict(self.config.registration_applications)
            updated_versions[application_id] = list(versions) + [row]
            drafts.pop(application_id, None)
            self.config.registration_applications = updated_versions
            self.config.registration_application_drafts = drafts
            return self._application_wire(row)
        except _Refusal as exc:
            return exc.payload
        except ValidationError as exc:
            return self._validation_error(exc)

    @tool
    def discard_draft(
        self,
        draft_type: Literal["SEMEN_ORDER", "REGISTRATION_APPLICATION"],
        draft_id: str,
    ) -> dict:
        """Throw away an unsent local draft that will never be transmitted, without touching any wire record.

        Exported versions of the same business ID are untouched and no wire or audit record is created.

        Args:
            draft_type: SEMEN_ORDER or REGISTRATION_APPLICATION.
            draft_id: semen_order_id or registration_application_id of the unsent draft.

        Returns:
            discarded true with draft_type and draft_id, or a draft_not_found error envelope.
        """
        try:
            kind = self._as_enum("draft_type", draft_type, DRAFT_TYPES)
            identifier = self._as_str("draft_id", draft_id)
            if kind == "SEMEN_ORDER":
                store = dict(self.config.semen_order_drafts)
            else:
                store = dict(self.config.registration_application_drafts)
            if identifier not in store:
                raise _Refusal(
                    "draft_not_found",
                    f"no unsent draft {identifier}",
                    "draft_id",
                )
            store.pop(identifier)
            if kind == "SEMEN_ORDER":
                self.config.semen_order_drafts = store
            else:
                self.config.registration_application_drafts = store
            return {"discarded": True, "draft_type": kind, "draft_id": identifier}
        except _Refusal as exc:
            return exc.payload

    # ----------------------------------------------------------------- reads

    @staticmethod
    def _filter_str(field: str, value) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise _Refusal("invalid_filter", f"{field} must be a string", field)
        return value

    @staticmethod
    def _filter_bool(field: str, value) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("invalid_filter", f"{field} must be a boolean", field)
        return value

    @tool
    def list_breeding_service_orders(
        self,
        breeding_order_id: Optional[str] = None,
        mare_id: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Read every breeding service order version this farm has exported.

        Args:
            breeding_order_id: Restrict to one order ID, e.g. BRD-2026-0017.
            mare_id: Restrict to orders for one mare.
            include_superseded: True returns every version, false (default) only the current version of each ID.

        Returns:
            Orders under 'orders' with every wire field, the local exported_at and current, plus count; the list is
            empty when nothing matches.
        """
        try:
            order_filter = self._filter_str("breeding_order_id", breeding_order_id)
            mare_filter = self._filter_str("mare_id", mare_id)
            include_all = self._filter_bool("include_superseded", include_superseded)

            rows = []
            for key in sorted(self.config.breeding_service_orders):
                versions = sorted(self.config.breeding_service_orders[key], key=lambda row: row.version)
                if not versions:
                    continue
                current = versions[-1].version
                for row in versions:
                    if order_filter is not None and row.breeding_order_id != order_filter:
                        continue
                    if mare_filter is not None and row.mare_id != mare_filter:
                        continue
                    if not include_all and row.version != current:
                        continue
                    payload = self._order_wire(row)
                    payload["exported_at"] = row.exported_at
                    payload["current"] = row.version == current
                    rows.append(payload)
            return {"orders": rows, "count": len(rows)}
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_semen_orders(
        self,
        semen_order_id: Optional[str] = None,
        mare_id: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Read the farm's semen order drafts and every exported semen order version.

        Args:
            semen_order_id: Restrict to one semen order ID, e.g. SEM-2026-0034.
            mare_id: Restrict to semen orders for one mare.
            include_superseded: True returns every exported version, false (default) only the current one;
                drafts are always listed in full.

        Returns:
            Drafts under 'drafts' with version and predecessor_version null, and exported versions under 'orders'
            with every wire field, exported_at and current; both lists are empty when nothing matches.
        """
        try:
            order_filter = self._filter_str("semen_order_id", semen_order_id)
            mare_filter = self._filter_str("mare_id", mare_id)
            include_all = self._filter_bool("include_superseded", include_superseded)

            drafts = []
            for key in sorted(self.config.semen_order_drafts):
                draft = self.config.semen_order_drafts[key]
                if order_filter is not None and draft.semen_order_id != order_filter:
                    continue
                if mare_filter is not None and draft.mare_id != mare_filter:
                    continue
                drafts.append(self._semen_draft_dict(draft))

            rows = []
            for key in sorted(self.config.semen_orders):
                versions = sorted(self.config.semen_orders[key], key=lambda row: row.version)
                if not versions:
                    continue
                current = versions[-1].version
                for row in versions:
                    if order_filter is not None and row.semen_order_id != order_filter:
                        continue
                    if mare_filter is not None and row.mare_id != mare_filter:
                        continue
                    if not include_all and row.version != current:
                        continue
                    payload = self._semen_wire(row)
                    payload["exported_at"] = row.exported_at
                    payload["current"] = row.version == current
                    rows.append(payload)
            return {"drafts": drafts, "orders": rows}
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_semen_shipments(
        self,
        semen_shipment_id: Optional[str] = None,
        semen_order_id: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Read the semen shipment notices the farm has received, as exact copies of the station's wire.

        Args:
            semen_shipment_id: Restrict to one shipment ID, e.g. SHP-2026-0088.
            semen_order_id: Restrict to shipments against one semen order.
            include_superseded: True returns every version, false (default) only the current version of each ID.

        Returns:
            Shipments under 'semen_shipments' with every wire field as received, the local received_at and
            current, plus count; the list is empty when nothing matches.
        """
        try:
            shipment_filter = self._filter_str("semen_shipment_id", semen_shipment_id)
            order_filter = self._filter_str("semen_order_id", semen_order_id)
            include_all = self._filter_bool("include_superseded", include_superseded)

            rows = []
            for key in sorted(self.config.received_semen_shipments):
                versions = sorted(self.config.received_semen_shipments[key], key=lambda row: row.version)
                if not versions:
                    continue
                current = versions[-1].version
                for row in versions:
                    if shipment_filter is not None and row.semen_shipment_id != shipment_filter:
                        continue
                    if order_filter is not None and row.semen_order_id != order_filter:
                        continue
                    if not include_all and row.version != current:
                        continue
                    payload = self._shipment_wire(row)
                    payload["received_at"] = row.received_at
                    payload["current"] = row.version == current
                    rows.append(payload)
            return {"semen_shipments": rows, "count": len(rows)}
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_breeding_reports(
        self,
        breeding_report_id: Optional[str] = None,
        mare_id: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Read the veterinary breeding reports the farm has received, including the embryo citation to register against.

        Args:
            breeding_report_id: Restrict to one report ID, e.g. BRR-2026-0011.
            mare_id: Restrict to reports for one mare.
            include_superseded: True returns every version, false (default) only the current version of each ID.

        Returns:
            Reports under 'breeding_reports' with every wire field as received, the local received_at and current,
            plus count; a current VOID version stays readable and the list is empty when nothing matches.
        """
        try:
            report_filter = self._filter_str("breeding_report_id", breeding_report_id)
            mare_filter = self._filter_str("mare_id", mare_id)
            include_all = self._filter_bool("include_superseded", include_superseded)

            rows = []
            for key in sorted(self.config.received_breeding_reports):
                versions = sorted(self.config.received_breeding_reports[key], key=lambda row: row.version)
                if not versions:
                    continue
                current = versions[-1].version
                for row in versions:
                    if report_filter is not None and row.breeding_report_id != report_filter:
                        continue
                    if mare_filter is not None and row.mare_id != mare_filter:
                        continue
                    if not include_all and row.version != current:
                        continue
                    payload = self._report_wire(row)
                    payload["received_at"] = row.received_at
                    payload["current"] = row.version == current
                    rows.append(payload)
            return {"breeding_reports": rows, "count": len(rows)}
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_foaling_records(
        self,
        foal_id: Optional[str] = None,
        dam_id: Optional[str] = None,
    ) -> dict:
        """Read the farm's foaling records, including the derived birth date and the breeding report each one rests on.

        Args:
            foal_id: Restrict to one foal, e.g. FOAL-2027-0031.
            dam_id: Restrict to foals out of one mare.

        Returns:
            Records under 'foaling_records' with foal_id, foal_name, dam_id, sire_id, foaling_datetime, derived
            birth_date, breeding_report_id, created_at and amended_at, plus count.
        """
        try:
            foal_filter = self._filter_str("foal_id", foal_id)
            dam_filter = self._filter_str("dam_id", dam_id)

            rows = []
            for key in sorted(self.config.foaling_records):
                row = self.config.foaling_records[key]
                if foal_filter is not None and row.foal_id != foal_filter:
                    continue
                if dam_filter is not None and row.dam_id != dam_filter:
                    continue
                rows.append(self._foaling_dict(row))
            return {"foaling_records": rows, "count": len(rows)}
        except _Refusal as exc:
            return exc.payload

    def _application_is_stale(self, row: RegistrationApplication) -> bool:
        try:
            derived = self._derive_application(row.foal_id)
        except _Refusal:
            return True
        for field in ("foal_name", "sire_id", "dam_id", "birth_date", "embryo_report_id", "embryo_report_version"):
            if getattr(row, field) != derived[field]:
                return True
        return False

    @tool
    def list_registration_applications(
        self,
        registration_application_id: Optional[str] = None,
        foal_id: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Read the registration application drafts and every exported version, flagging versions left stale by later evidence.

        Args:
            registration_application_id: Restrict to one application ID, e.g. REG-2027-0007.
            foal_id: Restrict to applications for one foal.
            include_superseded: True returns every exported version, false (default) only the current one;
                drafts are always listed.

        Returns:
            Drafts under 'drafts' and exported versions under 'applications' with every wire field, exported_at,
            current and stale_against_foaling_record; the stale flag is true when the version no longer matches
            farm evidence, so the draft must be re-saved and a higher version exported.
        """
        try:
            application_filter = self._filter_str("registration_application_id", registration_application_id)
            foal_filter = self._filter_str("foal_id", foal_id)
            include_all = self._filter_bool("include_superseded", include_superseded)

            drafts = []
            for key in sorted(self.config.registration_application_drafts):
                draft = self.config.registration_application_drafts[key]
                if application_filter is not None and draft.registration_application_id != application_filter:
                    continue
                if foal_filter is not None and draft.foal_id != foal_filter:
                    continue
                drafts.append(self._application_draft_dict(draft))

            rows = []
            for key in sorted(self.config.registration_applications):
                versions = sorted(self.config.registration_applications[key], key=lambda row: row.version)
                if not versions:
                    continue
                current = versions[-1].version
                for row in versions:
                    if application_filter is not None and row.registration_application_id != application_filter:
                        continue
                    if foal_filter is not None and row.foal_id != foal_filter:
                        continue
                    if not include_all and row.version != current:
                        continue
                    payload = self._application_wire(row)
                    payload["exported_at"] = row.exported_at
                    payload["stale_against_foaling_record"] = self._application_is_stale(row)
                    payload["current"] = row.version == current
                    rows.append(payload)
            return {"drafts": drafts, "applications": rows}
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_registration_certificates(
        self,
        registration_certificate_id: Optional[str] = None,
        foal_id: Optional[str] = None,
        include_superseded: bool = False,
    ) -> dict:
        """Read the registry certificates the farm has received, as exact copies of the registry's wire.

        Args:
            registration_certificate_id: Restrict to one certificate ID, e.g. CERT-2027-0003.
            foal_id: Restrict to certificates for one foal.
            include_superseded: True returns every version, false (default) only the current version of each ID.

        Returns:
            Certificates under 'registration_certificates' with every wire field as received, the local
            received_at and current, plus count; a VOID certificate stays readable as history.
        """
        try:
            certificate_filter = self._filter_str("registration_certificate_id", registration_certificate_id)
            foal_filter = self._filter_str("foal_id", foal_id)
            include_all = self._filter_bool("include_superseded", include_superseded)

            rows = []
            for key in sorted(self.config.received_registration_certificates):
                versions = sorted(self.config.received_registration_certificates[key], key=lambda row: row.version)
                if not versions:
                    continue
                current = versions[-1].version
                for row in versions:
                    if certificate_filter is not None and row.registration_certificate_id != certificate_filter:
                        continue
                    if foal_filter is not None and row.foal_id != foal_filter:
                        continue
                    if not include_all and row.version != current:
                        continue
                    payload = self._certificate_wire(row)
                    payload["received_at"] = row.received_at
                    payload["current"] = row.version == current
                    rows.append(payload)
            return {"registration_certificates": rows, "count": len(rows)}
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_reference_data(
        self,
        reference_type: Optional[
            Literal["MARE", "SEASON", "STALLION", "COUNTERPARTY", "REGISTRY_FEE"]
        ] = None,
    ) -> dict:
        """Read the farm's own reference rows: mares, the 2026 season, stallions, counterparties and the registry fee.

        Args:
            reference_type: MARE, SEASON, STALLION, COUNTERPARTY or REGISTRY_FEE; omit to return every group.

        Returns:
            For one group, reference_type, entries and count - mares carry mare_id, registered_name,
            registration_number, date_of_birth and owner_farm_id, the season carries season_id, starts_on, ends_on
            and time_zone, and the remaining groups carry reference_id, display_name and attributes. Omitting the
            group returns reference_type ALL with the groups map and a total count.
        """
        try:
            if reference_type is None:
                chosen = None
            else:
                if not isinstance(reference_type, str) or reference_type not in REFERENCE_TYPES:
                    raise _Refusal(
                        "invalid_reference_type",
                        f"reference_type must be one of {', '.join(REFERENCE_TYPES)}",
                        "reference_type",
                    )
                chosen = reference_type

            mare_entries = [
                {
                    "mare_id": self.config.mares[key].mare_id,
                    "registered_name": self.config.mares[key].registered_name,
                    "registration_number": self.config.mares[key].registration_number,
                    "date_of_birth": self.config.mares[key].date_of_birth,
                    "owner_farm_id": self.config.mares[key].owner_farm_id,
                }
                for key in sorted(self.config.mares)
            ]
            season_entries = [
                {
                    "season_id": self.config.seasons[key].season_id,
                    "starts_on": self.config.seasons[key].starts_on,
                    "ends_on": self.config.seasons[key].ends_on,
                    "time_zone": self.config.seasons[key].time_zone,
                }
                for key in sorted(self.config.seasons)
            ]
            entry_groups = {
                "STALLION": [],
                "COUNTERPARTY": [],
                "REGISTRY_FEE": [],
            }
            for key in sorted(self.config.reference_entries):
                row = self.config.reference_entries[key]
                entry_groups[row.reference_type].append(
                    {
                        "reference_id": row.reference_id,
                        "display_name": row.display_name,
                        "attributes": row.attributes.model_dump(exclude_none=True),
                    }
                )

            groups = {
                "MARE": mare_entries,
                "SEASON": season_entries,
                "STALLION": entry_groups["STALLION"],
                "COUNTERPARTY": entry_groups["COUNTERPARTY"],
                "REGISTRY_FEE": entry_groups["REGISTRY_FEE"],
            }
            if chosen is not None:
                return {"reference_type": chosen, "entries": groups[chosen], "count": len(groups[chosen])}
            return {
                "reference_type": "ALL",
                "groups": groups,
                "count": sum(len(entries) for entries in groups.values()),
            }
        except _Refusal as exc:
            return exc.payload


DATABASE_SCHEMA = [
    Mare,
    BreedingSeason,
    ReferenceEntry,
    BreedingServiceOrder,
    SemenOrder,
    SemenOrderDraft,
    ReceivedSemenShipment,
    ReceivedBreedingReport,
    FoalingRecord,
    RegistrationApplication,
    RegistrationApplicationDraft,
    ReceivedRegistrationCertificate,
    BluegrassBroodmareFarmState,
]

TOOL_CLASS = BluegrassBroodmareFarm
