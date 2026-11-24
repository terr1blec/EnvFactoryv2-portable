"""HollisFarm — grower-side grain-marketing desk for the 2026 corn harvest near Argenta, Illinois.

The operator versions delivery appointments to Argenta Elevator, imports the elevator's scale
tickets and settlement statements, assigns delivered loads to Hollis Farm fields, and records and
voids payments received. Nothing here mints a lot, a sample, a ticket or a settlement, and no peer
record is ever edited in place.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


GROWER_ID = "GRW-0142"
GROWER_NAME = "Hollis Farm"
COMMODITY = "YELLOW_CORN"
ELEVATOR_SITE_ID = "ELEV-IL-0142"
ELEVATOR_NAME = "Argenta Elevator"
OPENING_INSTANT = "2026-10-05T13:00:00+00:00"

CENT = Decimal("0.01")
BUSHEL_LB = Decimal("56")

TICKET_FLAGS = (
    "WEIGHT_ARITHMETIC_MISMATCH",
    "BUSHEL_MISMATCH",
    "APPOINTMENT_UNKNOWN",
    "WEIGHED_AFTER_WITHDRAWAL",
    "PREDECESSOR_MISSING",
    "IDENTITY_MISMATCH",
)

SETTLEMENT_FLAGS = (
    "TICKET_VERSION_UNKNOWN",
    "TICKET_VOID",
    "TICKET_SUPERSEDED",
    "TICKET_EXCEPTION",
    "ISSUED_BEFORE_WEIGHED_AT",
    "NET_BUSHELS_MISMATCH",
    "GROSS_AMOUNT_MISMATCH",
    "NET_AMOUNT_MISMATCH",
    "PREDECESSOR_MISSING",
    "IDENTITY_MISMATCH",
    "NON_INCREASING_ISSUED_AT",
)


# ---------------------------------------------------------------------------
# refusals and small value helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal that leaves the whole state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


def _dec(value) -> Decimal:
    if isinstance(value, bool):
        return Decimal(int(value))
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, int):
        return Decimal(value)
    return Decimal(str(value))


def _money(value: Decimal) -> float:
    return float(value.quantize(CENT, rounding=ROUND_HALF_UP))


def _text(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("invalid_field", f"{field} must be a non-empty string.", field)
    return value


def _integer(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_field", f"{field} must be a JSON integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_field", f"{field} must be at least {minimum}.", field)
    return value


def _number(
    value,
    field: str,
    gt: Optional[Decimal] = None,
    ge: Optional[Decimal] = None,
    le: Optional[Decimal] = None,
    dp: Optional[int] = None,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_field", f"{field} must be a JSON number.", field)
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal("invalid_field", f"{field} must be a finite number.", field)
    d = _dec(value)
    if dp is not None and -d.as_tuple().exponent > dp:
        raise _Refusal(
            "invalid_precision",
            f"{field} must carry at most {dp} decimal place(s); received {value}.",
            field,
        )
    if gt is not None and not d > gt:
        raise _Refusal("invalid_field", f"{field} must be greater than {gt}.", field)
    if ge is not None and not d >= ge:
        raise _Refusal("invalid_field", f"{field} must be at least {ge}.", field)
    if le is not None and not d <= le:
        raise _Refusal("invalid_field", f"{field} must be at most {le}.", field)
    return d


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> int:
    first = date(year, month, 1)
    return 1 + ((weekday - first.weekday()) % 7) + 7 * (n - 1)


def _chicago_date(instant: datetime) -> date:
    utc = instant.astimezone(timezone.utc)
    year = utc.year
    dst_start = datetime(year, 3, _nth_weekday(year, 3, 6, 2), 8, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_weekday(year, 11, 6, 1), 7, 0, tzinfo=timezone.utc)
    offset = -5 if dst_start <= utc < dst_end else -6
    return (utc + timedelta(hours=offset)).date()


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal(
            "invalid_field",
            f"{field} must be a timezone-aware ISO 8601 instant.",
            field,
        )
    raw = value.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise _Refusal(
            "invalid_field",
            f"{field} must be a timezone-aware ISO 8601 instant.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal("invalid_field", f"{field} must include a timezone offset.", field)
    return parsed.astimezone(timezone.utc)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_field", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    raw = value.strip()
    if (
        len(raw) != 10
        or raw[4] != "-"
        or raw[7] != "-"
        or not raw[:4].isdigit()
        or not raw[5:7].isdigit()
        or not raw[8:].isdigit()
    ):
        raise _Refusal("invalid_field", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    try:
        return date(int(raw[:4]), int(raw[5:7]), int(raw[8:]))
    except ValueError:
        raise _Refusal("invalid_field", f"{field} is not a real calendar date: {value}.", field)


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class Truck(BaseModel):
    truck_id: str = Field(description="Local truck identifier such as TRK-HF-04.")
    description: str = Field(description="Human-readable truck description.")
    active: bool = Field(
        default=True,
        description="Whether the truck may be used by a new or corrected delivery appointment.",
    )


class FarmField(BaseModel):
    field_id: str = Field(description="Local field identifier such as FIELD-NORTH-80.")
    name: str = Field(description="Human-readable field name such as North 80.")
    crop_year: int = Field(description="Production year; 2026 for the opening rows.")
    active: bool = Field(
        default=True,
        description="Whether the field may receive a new or replacement load-origin assignment.",
    )


class DeliveryAppointment(BaseModel):
    appointment_id: str = Field(
        description="HollisFarm-minted APT-2026-#### identifier; immutable across versions."
    )
    appointment_version: int = Field(
        ge=1, description="Exported version number; the highest exported version is current."
    )
    grower_id: Literal["GRW-0142"] = Field(
        default=GROWER_ID, description="Fixed grower identifier GRW-0142 for Hollis Farm."
    )
    commodity: Literal["YELLOW_CORN"] = Field(
        default=COMMODITY, description="Fixed commodity literal YELLOW_CORN."
    )
    estimated_bushels: float = Field(
        gt=0,
        description="Estimated US bushels of 56 lb shelled corn; intent only, never a cap on tickets.",
    )
    unit: Literal["bu"] = Field(default="bu", description="Bushel unit literal 'bu'.")
    delivery_date: str = Field(
        description="America/Chicago calendar date YYYY-MM-DD for the intended delivery."
    )
    window: Literal["AM", "PM"] = Field(description="Delivery window AM or PM; intent only.")
    truck_id: str = Field(description="Local truck identifier used for the delivery.")
    status: Literal["SCHEDULED", "WITHDRAWN"] = Field(
        description="SCHEDULED intent or terminal WITHDRAWN intent."
    )
    predecessor_appointment_version: Optional[int] = Field(
        default=None,
        description="Null only on version 1; otherwise the immediately prior appointment_version.",
    )
    exported_at: Optional[str] = Field(
        default=None,
        description="Local instant this version was exported; null for the opening version.",
    )


class AppointmentDraft(BaseModel):
    draft_id: str = Field(description="Local draft identifier DFT-2026-#### minted on creation.")
    appointment_id: Optional[str] = Field(
        default=None,
        description="Null for a NEW draft until export mints APT-2026-####; else the existing id.",
    )
    mode: Literal["NEW", "CORRECTION", "WITHDRAWAL"] = Field(
        description="NEW, CORRECTION of a sent version, or WITHDRAWAL of a sent version."
    )
    base_version: Optional[int] = Field(
        default=None,
        description="Null for NEW; for CORRECTION or WITHDRAWAL the sent version being amended.",
    )
    delivery_date: Optional[str] = Field(
        default=None, description="Proposed America/Chicago date; null on WITHDRAWAL drafts."
    )
    window: Optional[Literal["AM", "PM"]] = Field(
        default=None, description="Proposed AM or PM window; null on WITHDRAWAL drafts."
    )
    truck_id: Optional[str] = Field(
        default=None, description="Proposed local truck identifier; null on WITHDRAWAL drafts."
    )
    estimated_bushels: Optional[float] = Field(
        default=None, description="Proposed positive US bushel estimate; null on WITHDRAWAL drafts."
    )
    status: Literal["ACTIVE", "EXPORTED"] = Field(
        default="ACTIVE", description="ACTIVE while editable, EXPORTED once a wire version exists."
    )
    created_at: str = Field(description="Local instant the draft was created.")
    updated_at: str = Field(description="Local instant of the latest draft change.")


class ScaleTicketVersion(BaseModel):
    ticket_id: str = Field(description="Elevator-minted ticket identifier echoed verbatim.")
    ticket_version: int = Field(ge=1, description="Received version number; highest is current.")
    appointment_id: str = Field(
        description="Appointment identifier cited by the ticket; immutable across versions."
    )
    grower_id: Literal["GRW-0142"] = Field(description="Must be GRW-0142.")
    lot_id: str = Field(description="Opaque elevator-minted lot identifier echoed verbatim.")
    commodity: Literal["YELLOW_CORN"] = Field(description="Fixed commodity literal YELLOW_CORN.")
    gross_weight_lb: int = Field(ge=0, description="Integer pounds on the scale.")
    tare_weight_lb: int = Field(ge=0, description="Integer pounds of the empty truck.")
    net_weight_lb: int = Field(
        ge=0, description="Integer pounds of grain; expected to equal gross minus tare."
    )
    net_bushels: float = Field(
        ge=0, description="US bushels of 56 lb shelled corn, two decimals."
    )
    moisture_percent: float = Field(ge=0, le=100, description="Moisture percent 0-100, one decimal.")
    test_weight_lb_bu: float = Field(gt=0, description="Test weight in lb/bu with one decimal.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        description="FINAL, CORRECTED or VOID; a VOID version retires the ticket."
    )
    predecessor_ticket_version: Optional[int] = Field(
        default=None,
        description="Null only on version 1; otherwise the immediately prior ticket_version.",
    )
    weighed_at: str = Field(
        description="Timezone-aware ISO 8601 instant of custody transfer; immutable across versions."
    )
    validation_state: Literal["VALID", "EXCEPTION"] = Field(
        default="VALID", description="Local validity marker; EXCEPTION when exception_flags is non-empty."
    )
    exception_flags: List[
        Literal[
            "WEIGHT_ARITHMETIC_MISMATCH",
            "BUSHEL_MISMATCH",
            "APPOINTMENT_UNKNOWN",
            "WEIGHED_AFTER_WITHDRAWAL",
            "PREDECESSOR_MISSING",
            "IDENTITY_MISMATCH",
        ]
    ] = Field(default_factory=list, description="Local stored defects for this received version.")
    received_at: str = Field(description="Local instant HollisFarm stored this version.")


class SettlementStatementVersion(BaseModel):
    settlement_id: str = Field(description="Elevator-minted settlement identifier echoed verbatim.")
    settlement_version: int = Field(ge=1, description="Received version number; highest is current.")
    grower_id: Literal["GRW-0142"] = Field(description="Must be GRW-0142 and immutable.")
    ticket_id: str = Field(description="Scale ticket identifier; immutable across versions.")
    ticket_version: int = Field(ge=1, description="Exact scale-ticket version this statement pays.")
    net_bushels: float = Field(ge=0, description="US bushels with two decimals; matches the ticket.")
    unit: Literal["bu"] = Field(default="bu", description="Bushel unit literal 'bu'.")
    price_per_bushel: float = Field(ge=0, description="USD per bushel with two decimals.")
    gross_amount: float = Field(ge=0, description="USD with two decimals; bushels times price.")
    drying_charge: float = Field(
        ge=0, description="USD drying charge with two decimals copied from the elevator statement."
    )
    net_amount: float = Field(description="USD with two decimals; gross amount minus drying charge.")
    currency: Literal["USD"] = Field(default="USD", description="Currency literal USD.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        description="FINAL, CORRECTED or VOID; a VOID version retires the payment obligation."
    )
    predecessor_settlement_version: Optional[int] = Field(
        default=None,
        description="Null only on version 1; otherwise the immediately prior settlement_version.",
    )
    issued_at: str = Field(description="Timezone-aware ISO 8601 instant this version was issued.")
    validation_state: Literal["VALID", "EXCEPTION"] = Field(
        default="VALID", description="Local validity marker; EXCEPTION when exception_flags is non-empty."
    )
    exception_flags: List[
        Literal[
            "TICKET_VERSION_UNKNOWN",
            "TICKET_VOID",
            "TICKET_SUPERSEDED",
            "TICKET_EXCEPTION",
            "ISSUED_BEFORE_WEIGHED_AT",
            "NET_BUSHELS_MISMATCH",
            "GROSS_AMOUNT_MISMATCH",
            "NET_AMOUNT_MISMATCH",
            "PREDECESSOR_MISSING",
            "IDENTITY_MISMATCH",
            "NON_INCREASING_ISSUED_AT",
        ]
    ] = Field(default_factory=list, description="Local stored defects for this received version.")
    received_at: str = Field(description="Local instant HollisFarm stored this version.")


class LoadOrigin(BaseModel):
    ticket_id: str = Field(description="Received scale-ticket identifier; the stable key of the load.")
    field_id: str = Field(description="Local field identifier that produced the load.")
    assigned_at: str = Field(description="Local instant this origin was assigned or replaced.")


class SettlementPayment(BaseModel):
    payment_id: str = Field(description="Local PAY-2026-#### identifier minted on posting.")
    settlement_id: str = Field(
        description="Settlement identifier paid; payments aggregate by this value, not by version."
    )
    settlement_version_at_payment: int = Field(
        ge=1, description="The settlement_version that was current when the payment was posted."
    )
    amount: float = Field(gt=0, description="USD amount greater than zero with two decimals.")
    received_on: str = Field(description="America/Chicago calendar date the money was received.")
    method: Literal["CHECK", "ACH", "WIRE"] = Field(description="CHECK, ACH or WIRE.")
    reference: str = Field(description="Check number, ACH trace or wire reference.")
    status: Literal["POSTED", "VOIDED"] = Field(
        default="POSTED", description="POSTED payment evidence or VOIDED correction record."
    )
    voided_at: Optional[str] = Field(
        default=None, description="Null while POSTED; local instant of voiding otherwise."
    )
    void_reason: Optional[str] = Field(
        default=None, description="Null while POSTED; retained reason after voiding."
    )


def _default_trucks() -> Dict[str, Truck]:
    return {
        "TRK-HF-04": Truck(
            truck_id="TRK-HF-04",
            description="Peterbilt 389 / Wilson hopper",
            active=True,
        ),
        "TRK-HF-02": Truck(
            truck_id="TRK-HF-02",
            description="Kenworth T880 / Timpte hopper",
            active=True,
        ),
        "TRK-HF-07": Truck(
            truck_id="TRK-HF-07",
            description="International HX / Wilson hopper",
            active=True,
        ),
        "TRK-HF-01": Truck(
            truck_id="TRK-HF-01",
            description="Inactive spare truck",
            active=False,
        ),
    }


def _default_fields() -> Dict[str, FarmField]:
    return {
        "FIELD-NORTH-80": FarmField(
            field_id="FIELD-NORTH-80", name="North 80", crop_year=2026, active=True
        ),
        "FIELD-RIVER-40": FarmField(
            field_id="FIELD-RIVER-40", name="River Bottom 40", crop_year=2026, active=True
        ),
        "FIELD-HOME-22": FarmField(
            field_id="FIELD-HOME-22", name="Home Place 22", crop_year=2026, active=True
        ),
        "FIELD-EAST-15": FarmField(
            field_id="FIELD-EAST-15", name="East 15", crop_year=2026, active=True
        ),
    }


def _default_appointments() -> Dict[str, DeliveryAppointment]:
    opening = DeliveryAppointment(
        appointment_id="APT-2026-0087",
        appointment_version=1,
        grower_id=GROWER_ID,
        commodity=COMMODITY,
        estimated_bushels=980.0,
        unit="bu",
        delivery_date="2026-10-06",
        window="AM",
        truck_id="TRK-HF-04",
        status="SCHEDULED",
        predecessor_appointment_version=None,
        exported_at=None,
    )
    return {"APT-2026-0087#1": opening}


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Current instant of this environment; every tool reads now from here.",
    )
    appointment_seq: int = Field(
        default=87, ge=0, description="Last issued APT-2026-#### sequence number."
    )
    draft_seq: int = Field(
        default=0, ge=0, description="Last issued DFT-2026-#### sequence number."
    )
    payment_seq: int = Field(
        default=0, ge=0, description="Last issued PAY-2026-#### sequence number."
    )
    trucks: Dict[str, Truck] = Field(
        default_factory=_default_trucks, description="Hollis Farm truck roster keyed by truck_id."
    )
    fields: Dict[str, FarmField] = Field(
        default_factory=_default_fields, description="Hollis Farm field rows keyed by field_id."
    )
    appointments: Dict[str, DeliveryAppointment] = Field(
        default_factory=_default_appointments,
        description="Exported delivery appointment versions keyed by '<appointment_id>#<version>'.",
    )
    appointment_drafts: Dict[str, AppointmentDraft] = Field(
        default_factory=dict, description="Local appointment drafts keyed by draft_id."
    )
    scale_tickets: Dict[str, ScaleTicketVersion] = Field(
        default_factory=dict,
        description="Received scale ticket versions keyed by '<ticket_id>#<version>'.",
    )
    settlement_statements: Dict[str, SettlementStatementVersion] = Field(
        default_factory=dict,
        description="Received settlement statement versions keyed by '<settlement_id>#<version>'.",
    )
    load_origins: Dict[str, LoadOrigin] = Field(
        default_factory=dict, description="Load origins keyed by ticket_id (one per load)."
    )
    settlement_payments: Dict[str, SettlementPayment] = Field(
        default_factory=dict, description="Local payment records keyed by payment_id."
    )


AUTHORING_POLICY = {
    "seed": [
        "/appointments",
        "/appointment_drafts",
        "/trucks",
        "/fields",
        "/scale_tickets",
        "/settlement_statements",
        "/load_origins",
        "/settlement_payments",
    ],
    "advance": ["/scale_tickets", "/settlement_statements"],
    "protected": [
        "/appointments/*/appointment_id",
        "/appointments/*/appointment_version",
        "/scale_tickets/*/ticket_id",
        "/scale_tickets/*/ticket_version",
        "/settlement_statements/*/settlement_id",
        "/settlement_statements/*/settlement_version",
        "/settlement_payments/*/payment_id",
        "/load_origins/*/ticket_id",
    ],
    "collections": {
        "/trucks": {"key": "truck_id"},
        "/fields": {"key": "field_id"},
        "/appointment_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DFT-2026-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/settlement_payments": {
            "key": "payment_id",
            "counter": "/payment_seq",
            "counter_prefix": "PAY-2026-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def _immutable_rows_unchanged(before: dict, after: dict, pointer: str, ignore=()) -> None:
    old = before.get(pointer) or {}
    new = after.get(pointer) or {}
    for key, row in old.items():
        if key not in new:
            raise ValueError(
                f"{pointer}/{key}: an already committed record may not be removed; "
                f"received versions are append-only."
            )
        kept = {k: v for k, v in row.items() if k not in ignore}
        got = {k: new[key].get(k) for k in kept}
        if kept != got:
            raise ValueError(
                f"{pointer}/{key}: an already committed record may not be rewritten; "
                f"expected {kept} but found {got}."
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants a Seed or Advance write must not break."""

    trucks = after.get("trucks") or {}
    fields = after.get("fields") or {}
    appointments = after.get("appointments") or {}
    drafts = after.get("appointment_drafts") or {}
    tickets = after.get("scale_tickets") or {}
    settlements = after.get("settlement_statements") or {}
    origins = after.get("load_origins") or {}
    payments = after.get("settlement_payments") or {}

    # exported appointments: identity, fixed copies, version chain, truck reference
    for key, row in appointments.items():
        aid = row.get("appointment_id")
        ver = row.get("appointment_version")
        if key != f"{aid}#{ver}":
            raise ValueError(
                f"appointments/{key}: key must be '<appointment_id>#<appointment_version>'; "
                f"got appointment_id={aid!r} appointment_version={ver!r}."
            )
        if row.get("grower_id") != GROWER_ID:
            raise ValueError(
                f"appointments/{key}: grower_id must be {GROWER_ID}, found {row.get('grower_id')!r}."
            )
        if row.get("commodity") != COMMODITY:
            raise ValueError(
                f"appointments/{key}: commodity must be {COMMODITY}, "
                f"found {row.get('commodity')!r}."
            )
        if row.get("unit") != "bu":
            raise ValueError(f"appointments/{key}: unit must be 'bu', found {row.get('unit')!r}.")
        if row.get("truck_id") not in trucks:
            raise ValueError(
                f"appointments/{key}: truck_id {row.get('truck_id')!r} must be one of "
                f"{sorted(trucks)}."
            )
        pred = row.get("predecessor_appointment_version")
        if ver == 1 and pred is not None:
            raise ValueError(f"appointments/{key}: version 1 must not name a predecessor.")
        if ver != 1 and pred != (ver or 0) - 1:
            raise ValueError(
                f"appointments/{key}: predecessor_appointment_version must be {ver - 1} "
                f"(or null on version 1), found {pred!r}."
            )

    # received tickets: key, fixed copies, version chain
    for key, row in tickets.items():
        tid = row.get("ticket_id")
        ver = row.get("ticket_version")
        if key != f"{tid}#{ver}":
            raise ValueError(
                f"scale_tickets/{key}: key must be '<ticket_id>#<ticket_version>'; "
                f"got ticket_id={tid!r} ticket_version={ver!r}."
            )
        if row.get("grower_id") != GROWER_ID:
            raise ValueError(
                f"scale_tickets/{key}: grower_id must be {GROWER_ID}, "
                f"found {row.get('grower_id')!r}."
            )
        if row.get("commodity") != COMMODITY:
            raise ValueError(
                f"scale_tickets/{key}: commodity must be {COMMODITY}, "
                f"found {row.get('commodity')!r}."
            )
        pred = row.get("predecessor_ticket_version")
        if ver == 1 and pred is not None:
            raise ValueError(f"scale_tickets/{key}: version 1 must not name a predecessor.")
        if ver != 1 and pred != (ver or 0) - 1:
            raise ValueError(
                f"scale_tickets/{key}: predecessor_ticket_version must be {ver - 1} "
                f"(or null on version 1), found {pred!r}."
            )
        if row.get("status") != "FINAL" and ver == 1:
            raise ValueError(f"scale_tickets/{key}: ticket version 1 must be FINAL.")

    # received settlements: key, fixed copies, version chain
    ticket_ids = {r.get("ticket_id") for r in tickets.values()}
    for key, row in settlements.items():
        sid = row.get("settlement_id")
        ver = row.get("settlement_version")
        if key != f"{sid}#{ver}":
            raise ValueError(
                f"settlement_statements/{key}: key must be "
                f"'<settlement_id>#<settlement_version>'; got settlement_id={sid!r} "
                f"settlement_version={ver!r}."
            )
        if row.get("grower_id") != GROWER_ID:
            raise ValueError(
                f"settlement_statements/{key}: grower_id must be {GROWER_ID}, "
                f"found {row.get('grower_id')!r}."
            )
        if row.get("unit") != "bu" or row.get("currency") != "USD":
            raise ValueError(
                f"settlement_statements/{key}: unit must be 'bu' and currency 'USD'."
            )
        pred = row.get("predecessor_settlement_version")
        if ver == 1 and pred is not None:
            raise ValueError(f"settlement_statements/{key}: version 1 must not name a predecessor.")
        if ver != 1 and pred != (ver or 0) - 1:
            raise ValueError(
                f"settlement_statements/{key}: predecessor_settlement_version must be {ver - 1} "
                f"(or null on version 1), found {pred!r}."
            )
        if row.get("status") != "FINAL" and ver == 1:
            raise ValueError(f"settlement_statements/{key}: settlement version 1 must be FINAL.")

    # load origins point at a received load and an existing field
    for ticket_id, origin in origins.items():
        if ticket_id != origin.get("ticket_id"):
            raise ValueError(
                f"load_origins/{ticket_id}: key must equal ticket_id "
                f"{origin.get('ticket_id')!r}."
            )
        if ticket_id not in ticket_ids:
            raise ValueError(
                f"load_origins/{ticket_id}: no received scale ticket carries ticket_id "
                f"{ticket_id!r}."
            )
        if origin.get("field_id") not in fields:
            raise ValueError(
                f"load_origins/{ticket_id}: field_id {origin.get('field_id')!r} must be one of "
                f"{sorted(fields)}."
            )

    # payments point at a held settlement and carry a positive amount
    settlement_ids = {r.get("settlement_id") for r in settlements.values()}
    for payment_id, payment in payments.items():
        if payment_id != payment.get("payment_id"):
            raise ValueError(
                f"settlement_payments/{payment_id}: key must equal payment_id "
                f"{payment.get('payment_id')!r}."
            )
        if payment.get("settlement_id") not in settlement_ids:
            raise ValueError(
                f"settlement_payments/{payment_id}: settlement_id "
                f"{payment.get('settlement_id')!r} has no received settlement statement."
            )
        amount = payment.get("amount")
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
            raise ValueError(
                f"settlement_payments/{payment_id}: amount must be a positive USD number, "
                f"found {amount!r}."
            )
        status = payment.get("status")
        if status not in ("POSTED", "VOIDED"):
            raise ValueError(
                f"settlement_payments/{payment_id}: status must be POSTED or VOIDED, "
                f"found {status!r}."
            )
        if status == "VOIDED" and not payment.get("void_reason"):
            raise ValueError(
                f"settlement_payments/{payment_id}: a VOIDED payment must retain a void_reason."
            )

    # drafts: an exported NEW draft must carry its minted appointment id
    for draft_id, draft in drafts.items():
        if draft_id != draft.get("draft_id"):
            raise ValueError(
                f"appointment_drafts/{draft_id}: key must equal draft_id {draft.get('draft_id')!r}."
            )
        if draft.get("status") == "EXPORTED" and not draft.get("appointment_id"):
            raise ValueError(
                f"appointment_drafts/{draft_id}: an EXPORTED draft must carry the appointment_id "
                f"it produced."
            )
        if draft.get("mode") in ("CORRECTION", "WITHDRAWAL") and not draft.get("appointment_id"):
            raise ValueError(
                f"appointment_drafts/{draft_id}: a {draft.get('mode')} draft must name its "
                f"appointment_id."
            )
        if draft.get("status") == "ACTIVE" and draft.get("truck_id") is not None:
            truck = trucks.get(draft.get("truck_id"))
            if truck is None:
                raise ValueError(
                    f"appointment_drafts/{draft_id}: truck_id {draft.get('truck_id')!r} must be one "
                    f"of {sorted(trucks)}."
                )

    # committed wire history is append-only
    _immutable_rows_unchanged(before, after, "appointments")
    _immutable_rows_unchanged(
        before, after, "scale_tickets", ignore=("validation_state", "exception_flags")
    )
    _immutable_rows_unchanged(
        before, after, "settlement_statements", ignore=("validation_state", "exception_flags")
    )


DATABASE_SCHEMA = [
    Truck,
    FarmField,
    DeliveryAppointment,
    AppointmentDraft,
    ScaleTicketVersion,
    SettlementStatementVersion,
    LoadOrigin,
    SettlementPayment,
    MainModel,
]


# ---------------------------------------------------------------------------
# serializers
# ---------------------------------------------------------------------------


def _appointment_wire(row: DeliveryAppointment) -> dict:
    return {
        "appointment_id": row.appointment_id,
        "appointment_version": row.appointment_version,
        "grower_id": row.grower_id,
        "commodity": row.commodity,
        "estimated_bushels": row.estimated_bushels,
        "unit": row.unit,
        "delivery_date": row.delivery_date,
        "window": row.window,
        "truck_id": row.truck_id,
        "status": row.status,
        "predecessor_appointment_version": row.predecessor_appointment_version,
    }


def _draft_out(draft: AppointmentDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "appointment_id": draft.appointment_id,
        "mode": draft.mode,
        "base_version": draft.base_version,
        "delivery_date": draft.delivery_date,
        "window": draft.window,
        "truck_id": draft.truck_id,
        "estimated_bushels": draft.estimated_bushels,
        "status": draft.status,
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
    }


def _ticket_wire(row: ScaleTicketVersion) -> dict:
    return {
        "ticket_id": row.ticket_id,
        "ticket_version": row.ticket_version,
        "appointment_id": row.appointment_id,
        "grower_id": row.grower_id,
        "lot_id": row.lot_id,
        "commodity": row.commodity,
        "gross_weight_lb": row.gross_weight_lb,
        "tare_weight_lb": row.tare_weight_lb,
        "net_weight_lb": row.net_weight_lb,
        "net_bushels": row.net_bushels,
        "moisture_percent": row.moisture_percent,
        "test_weight_lb_bu": row.test_weight_lb_bu,
        "status": row.status,
        "predecessor_ticket_version": row.predecessor_ticket_version,
        "weighed_at": row.weighed_at,
    }


def _ticket_out(row: ScaleTicketVersion) -> dict:
    out = _ticket_wire(row)
    out["validation_state"] = row.validation_state
    out["exception_flags"] = list(row.exception_flags)
    out["received_at"] = row.received_at
    return out


def _settlement_wire(row: SettlementStatementVersion) -> dict:
    return {
        "settlement_id": row.settlement_id,
        "settlement_version": row.settlement_version,
        "grower_id": row.grower_id,
        "ticket_id": row.ticket_id,
        "ticket_version": row.ticket_version,
        "net_bushels": row.net_bushels,
        "unit": row.unit,
        "price_per_bushel": row.price_per_bushel,
        "gross_amount": row.gross_amount,
        "drying_charge": row.drying_charge,
        "net_amount": row.net_amount,
        "currency": row.currency,
        "status": row.status,
        "predecessor_settlement_version": row.predecessor_settlement_version,
        "issued_at": row.issued_at,
    }


def _settlement_out(row: SettlementStatementVersion) -> dict:
    out = _settlement_wire(row)
    out["validation_state"] = row.validation_state
    out["exception_flags"] = list(row.exception_flags)
    out["received_at"] = row.received_at
    return out


def _payment_out(row: SettlementPayment) -> dict:
    return {
        "payment_id": row.payment_id,
        "settlement_id": row.settlement_id,
        "settlement_version_at_payment": row.settlement_version_at_payment,
        "amount": row.amount,
        "received_on": row.received_on,
        "method": row.method,
        "reference": row.reference,
        "status": row.status,
        "voided_at": row.voided_at,
        "void_reason": row.void_reason,
    }


def _truck_out(row: Truck) -> dict:
    return {"truck_id": row.truck_id, "description": row.description, "active": row.active}


def _field_out(row: FarmField) -> dict:
    return {
        "field_id": row.field_id,
        "name": row.name,
        "crop_year": row.crop_year,
        "active": row.active,
    }


def _same_ticket(a: ScaleTicketVersion, b: ScaleTicketVersion) -> bool:
    left = _ticket_wire(a)
    right = _ticket_wire(b)
    left.pop("weighed_at")
    right.pop("weighed_at")
    if left != right:
        return False
    return _parse_instant(a.weighed_at, "weighed_at") == _parse_instant(b.weighed_at, "weighed_at")


def _same_settlement(a: SettlementStatementVersion, b: SettlementStatementVersion) -> bool:
    left = _settlement_wire(a)
    right = _settlement_wire(b)
    left.pop("issued_at")
    right.pop("issued_at")
    if left != right:
        return False
    return _parse_instant(a.issued_at, "issued_at") == _parse_instant(b.issued_at, "issued_at")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class HollisFarm:
    """Grower-side grain-marketing desk of Hollis Farm (GRW-0142)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self, state: MainModel) -> datetime:
        return _parse_instant(state.current_time, "current_time")

    def _appointment_version_rows(self, state: MainModel, appointment_id: str):
        return {
            row.appointment_version: row
            for row in state.appointments.values()
            if row.appointment_id == appointment_id
        }

    def _ticket_version_rows(self, state: MainModel, ticket_id: str):
        return {
            row.ticket_version: row
            for row in state.scale_tickets.values()
            if row.ticket_id == ticket_id
        }

    def _settlement_version_rows(self, state: MainModel, settlement_id: str):
        return {
            row.settlement_version: row
            for row in state.settlement_statements.values()
            if row.settlement_id == settlement_id
        }

    def _ticket_ids_for_appointment(self, state: MainModel, appointment_id: str) -> List[str]:
        return sorted(
            {
                row.ticket_id
                for row in state.scale_tickets.values()
                if row.appointment_id == appointment_id
            }
        )

    def _active_drafts_for(self, state: MainModel, appointment_id: str):
        return sorted(
            (
                draft
                for draft in state.appointment_drafts.values()
                if draft.status == "ACTIVE" and draft.appointment_id == appointment_id
            ),
            key=lambda draft: draft.draft_id,
        )

    def _id_taken(self, state: MainModel, candidate: str) -> bool:
        if candidate in state.appointment_drafts:
            return True
        if candidate in state.settlement_payments:
            return True
        for row in state.appointments.values():
            if row.appointment_id == candidate:
                return True
        return False

    def _mint(self, state: MainModel, prefix: str, counter_field: str, width: int):
        seq = getattr(state, counter_field)
        while True:
            seq += 1
            candidate = f"{prefix}{seq:0{width}d}"
            if not self._id_taken(state, candidate):
                return seq, candidate

    def _paid_to_date(self, state: MainModel, settlement_id: str) -> Decimal:
        total = Decimal("0")
        for payment in state.settlement_payments.values():
            if payment.settlement_id == settlement_id and payment.status == "POSTED":
                total += _dec(payment.amount)
        return total

    def _validate_draft_values(self, state, delivery_date, window, truck_id, estimated_bushels):
        _parse_date(delivery_date, "delivery_date")
        today = _chicago_date(self._now(state))
        received_date = _parse_date(delivery_date, "delivery_date")
        if received_date < today:
            raise _Refusal(
                "past_delivery_date",
                f"delivery_date {delivery_date} is before today {today.isoformat()} in "
                f"America/Chicago.",
                "delivery_date",
            )
        if window not in ("AM", "PM"):
            raise _Refusal("invalid_window", "window must be AM or PM.", "window")
        truck_key = _text(truck_id, "truck_id")
        truck = state.trucks.get(truck_key)
        if truck is None:
            raise _Refusal(
                "unknown_truck",
                f"Truck {truck_key} is not in the local truck roster; known ids are "
                f"{sorted(state.trucks)}.",
                "truck_id",
            )
        if not truck.active:
            raise _Refusal("inactive_truck", f"Truck {truck_key} is inactive.", "truck_id")
        bushels = _number(estimated_bushels, "estimated_bushels", gt=Decimal("0"))
        return delivery_date, window, truck_key, float(bushels)

    def _ticket_flags(self, state, candidate: ScaleTicketVersion, versions) -> List[str]:
        others = [row for ver, row in versions.items() if ver != candidate.ticket_version]
        predecessor = versions.get(candidate.ticket_version - 1)

        appointment_rows = self._appointment_version_rows(state, candidate.appointment_id)
        appointment_unknown = not appointment_rows
        withdrawn = False
        if appointment_rows:
            withdrawn = appointment_rows[max(appointment_rows)].status == "WITHDRAWN"

        identity_clash = False
        for other in others:
            if (
                other.appointment_id != candidate.appointment_id
                or other.lot_id != candidate.lot_id
                or other.commodity != candidate.commodity
                or _parse_instant(other.weighed_at, "weighed_at")
                != _parse_instant(candidate.weighed_at, "weighed_at")
            ):
                identity_clash = True
                break

        expected_bushels = (
            Decimal(candidate.net_weight_lb) / BUSHEL_LB
        ).quantize(CENT, rounding=ROUND_HALF_UP)

        checks = {
            "WEIGHT_ARITHMETIC_MISMATCH": candidate.net_weight_lb
            != candidate.gross_weight_lb - candidate.tare_weight_lb,
            "BUSHEL_MISMATCH": _dec(candidate.net_bushels) != expected_bushels,
            "APPOINTMENT_UNKNOWN": appointment_unknown,
            "WEIGHED_AFTER_WITHDRAWAL": withdrawn,
            "PREDECESSOR_MISSING": candidate.ticket_version > 1 and predecessor is None,
            "IDENTITY_MISMATCH": identity_clash,
        }
        return [flag for flag in TICKET_FLAGS if checks[flag]]

    def _settlement_flags(self, state, candidate, others) -> List[str]:
        ticket_rows = self._ticket_version_rows(state, candidate.ticket_id)
        cited = ticket_rows.get(candidate.ticket_version)
        predecessor = others.get(candidate.settlement_version - 1)

        ticket_void = cited is not None and cited.status == "VOID"
        ticket_superseded = bool(ticket_rows) and max(ticket_rows) != candidate.ticket_version
        ticket_exception = cited is not None and cited.validation_state != "VALID"

        net_bushels_mismatch = False
        gross_mismatch = False
        issued_before_weighed = False
        if cited is not None:
            net_bushels_mismatch = _dec(cited.net_bushels) != _dec(candidate.net_bushels)
            expected_gross = (
                _dec(cited.net_bushels) * _dec(candidate.price_per_bushel)
            ).quantize(CENT, rounding=ROUND_HALF_UP)
            gross_mismatch = expected_gross != _dec(candidate.gross_amount)
            issued_before_weighed = _parse_instant(
                candidate.issued_at, "issued_at"
            ) < _parse_instant(cited.weighed_at, "weighed_at")

        identity_clash = any(
            other.grower_id != candidate.grower_id or other.ticket_id != candidate.ticket_id
            for other in others.values()
        )
        non_increasing = False
        if candidate.settlement_version > 1 and predecessor is not None:
            non_increasing = _parse_instant(
                candidate.issued_at, "issued_at"
            ) <= _parse_instant(predecessor.issued_at, "issued_at")

        checks = {
            "TICKET_VERSION_UNKNOWN": cited is None,
            "TICKET_VOID": ticket_void,
            "TICKET_SUPERSEDED": ticket_superseded,
            "TICKET_EXCEPTION": ticket_exception,
            "ISSUED_BEFORE_WEIGHED_AT": issued_before_weighed,
            "NET_BUSHELS_MISMATCH": net_bushels_mismatch,
            "GROSS_AMOUNT_MISMATCH": gross_mismatch,
            "NET_AMOUNT_MISMATCH": _dec(candidate.net_amount)
            != _dec(candidate.gross_amount) - _dec(candidate.drying_charge),
            "PREDECESSOR_MISSING": candidate.settlement_version > 1 and predecessor is None,
            "IDENTITY_MISMATCH": identity_clash,
            "NON_INCREASING_ISSUED_AT": non_increasing,
        }
        return [flag for flag in SETTLEMENT_FLAGS if checks[flag]]

    def _revalidate_tickets(self, state: MainModel, ticket_id: str) -> None:
        """Recompute the stored local flags of every held version of one ticket."""

        versions = self._ticket_version_rows(state, ticket_id)
        for version in sorted(versions):
            row = versions[version]
            flags = self._ticket_flags(state, row, versions)
            state.scale_tickets[f"{ticket_id}#{version}"] = row.model_copy(
                update={
                    "exception_flags": flags,
                    "validation_state": "EXCEPTION" if flags else "VALID",
                }
            )

    def _revalidate_settlements(self, state: MainModel) -> None:
        for key, row in list(state.settlement_statements.items()):
            others = {
                other.settlement_version: other
                for other_key, other in state.settlement_statements.items()
                if other.settlement_id == row.settlement_id and other_key != key
            }
            flags = self._settlement_flags(state, row, others)
            state.settlement_statements[key] = row.model_copy(
                update={
                    "exception_flags": flags,
                    "validation_state": "EXCEPTION" if flags else "VALID",
                }
            )

    # -- appointment drafting ----------------------------------------------

    @tool
    def create_appointment_draft(
        self,
        mode: Literal["NEW", "CORRECTION", "WITHDRAWAL"],
        appointment_id: Optional[str] = None,
        base_version: Optional[int] = None,
        delivery_date: Optional[str] = None,
        window: Optional[Literal["AM", "PM"]] = None,
        truck_id: Optional[str] = None,
        estimated_bushels: Optional[float] = None,
    ) -> dict:
        """Start an editable local appointment draft; no wire version exists until export.

        Args:
            mode: NEW for a fresh appointment, CORRECTION of a sent version, or WITHDRAWAL of a
                sent version. A withdrawal is terminal intent and copies the base fields unchanged.
            appointment_id: Existing APT-2026-#### for CORRECTION or WITHDRAWAL; omit or null for NEW.
            base_version: Current exported appointment_version for CORRECTION or WITHDRAWAL; omit or
                null for NEW.
            delivery_date: America/Chicago date YYYY-MM-DD on or after today; required for NEW,
                optional for CORRECTION (omitted fields copy the base version), omitted for WITHDRAWAL.
            window: AM or PM; required for NEW, optional for CORRECTION, omitted for WITHDRAWAL.
            truck_id: Active local truck identifier; required for NEW, optional for CORRECTION,
                omitted for WITHDRAWAL.
            estimated_bushels: Positive US bushel estimate; required for NEW, optional for
                CORRECTION, omitted for WITHDRAWAL.

        Returns:
            The draft object with draft_id, mode, base_version, proposed fields, status ACTIVE and
            created_at/updated_at; export_delivery_appointment consumes it.
        """
        try:
            state = self.config.model_copy(deep=True)
            if mode not in ("NEW", "CORRECTION", "WITHDRAWAL"):
                raise _Refusal(
                    "invalid_mode",
                    "mode must be NEW, CORRECTION or WITHDRAWAL.",
                    "mode",
                )

            if mode == "NEW":
                if appointment_id is not None or base_version is not None:
                    raise _Refusal(
                        "invalid_request",
                        "A NEW draft must not set appointment_id or base_version.",
                        "appointment_id",
                    )
                for name, value in (
                    ("delivery_date", delivery_date),
                    ("window", window),
                    ("truck_id", truck_id),
                    ("estimated_bushels", estimated_bushels),
                ):
                    if value is None:
                        raise _Refusal(
                            "missing_field",
                            f"A NEW draft requires {name}.",
                            name,
                        )
                eff_date, eff_window, eff_truck, eff_bushels = self._validate_draft_values(
                    state, delivery_date, window, truck_id, estimated_bushels
                )
                draft_appointment_id = None
                draft_base_version = None

            else:
                target = _text(appointment_id, "appointment_id")
                if base_version is None:
                    raise _Refusal(
                        "missing_field",
                        f"A {mode} draft requires base_version.",
                        "base_version",
                    )
                base = _integer(base_version, "base_version", minimum=1)
                rows = self._appointment_version_rows(state, target)
                if not rows:
                    raise _Refusal(
                        "unknown_appointment",
                        f"Appointment {target} has no exported version.",
                        "appointment_id",
                    )
                current_version = max(rows)
                if base != current_version:
                    raise _Refusal(
                        "stale_base_version",
                        f"Appointment {target} current version is {current_version}, "
                        f"not {base}.",
                        "base_version",
                    )
                base_row = rows[current_version]
                if base_row.status == "WITHDRAWN":
                    raise _Refusal(
                        "terminal_withdrawn",
                        f"Appointment {target} version {current_version} is WITHDRAWN and terminal; "
                        f"create a new appointment instead.",
                        "appointment_id",
                    )
                citing = self._ticket_ids_for_appointment(state, target)
                if citing:
                    raise _Refusal(
                        "appointment_already_weighed",
                        f"Appointment {target} is already cited by scale ticket(s) "
                        f"{citing}; no further appointment version may be exported.",
                        "appointment_id",
                    )
                existing = self._active_drafts_for(state, target)
                if existing:
                    raise _Refusal(
                        "active_draft_exists",
                        f"Appointment {target} already has active draft "
                        f"{existing[0].draft_id}.",
                        "appointment_id",
                    )

                if mode == "WITHDRAWAL":
                    if any(
                        value is not None
                        for value in (delivery_date, window, truck_id, estimated_bushels)
                    ):
                        raise _Refusal(
                            "override_not_allowed",
                            "A WITHDRAWAL draft copies delivery_date, window, truck_id and "
                            "estimated_bushels from the base version and accepts no overrides.",
                            None,
                        )
                    eff_date = eff_window = eff_truck = eff_bushels = None
                else:
                    eff_date, eff_window, eff_truck, eff_bushels = self._validate_draft_values(
                        state,
                        base_row.delivery_date if delivery_date is None else delivery_date,
                        base_row.window if window is None else window,
                        base_row.truck_id if truck_id is None else truck_id,
                        base_row.estimated_bushels
                        if estimated_bushels is None
                        else estimated_bushels,
                    )
                draft_appointment_id = target
                draft_base_version = base

            seq, draft_id = self._mint(state, "DFT-2026-", "draft_seq", 4)
            state.draft_seq = seq
            draft = AppointmentDraft(
                draft_id=draft_id,
                appointment_id=draft_appointment_id,
                mode=mode,
                base_version=draft_base_version,
                delivery_date=eff_date,
                window=eff_window,
                truck_id=eff_truck,
                estimated_bushels=eff_bushels,
                status="ACTIVE",
                created_at=state.current_time,
                updated_at=state.current_time,
            )
            state.appointment_drafts[draft_id] = draft
            self.config = state
            return _draft_out(draft)
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def update_appointment_draft(
        self,
        draft_id: str,
        delivery_date: Optional[str] = None,
        window: Optional[Literal["AM", "PM"]] = None,
        truck_id: Optional[str] = None,
        estimated_bushels: Optional[float] = None,
    ) -> dict:
        """Change the proposed wire fields of an active NEW or CORRECTION draft before export.

        Args:
            draft_id: Draft identifier returned by create_appointment_draft.
            delivery_date: New America/Chicago date YYYY-MM-DD on or after today; omit to keep the
                current draft value.
            window: New AM or PM window; omit to keep the current draft value.
            truck_id: New active local truck identifier; omit to keep the current draft value.
            estimated_bushels: New positive US bushel estimate; omit to keep the current draft value.

        Returns:
            The updated draft object with a refreshed updated_at; WITHDRAWAL, EXPORTED and unknown
            drafts are refused.
        """
        try:
            state = self.config.model_copy(deep=True)
            key = _text(draft_id, "draft_id")
            draft = state.appointment_drafts.get(key)
            if draft is None:
                raise _Refusal("unknown_draft", f"Draft {key} does not exist.", "draft_id")
            if draft.status != "ACTIVE":
                raise _Refusal(
                    "draft_not_active",
                    f"Draft {key} is {draft.status} and can no longer be edited.",
                    "draft_id",
                )
            if draft.mode == "WITHDRAWAL":
                raise _Refusal(
                    "withdrawal_not_editable",
                    f"Draft {key} is a WITHDRAWAL and copies the base version fields unchanged.",
                    "draft_id",
                )

            eff_date, eff_window, eff_truck, eff_bushels = self._validate_draft_values(
                state,
                draft.delivery_date if delivery_date is None else delivery_date,
                draft.window if window is None else window,
                draft.truck_id if truck_id is None else truck_id,
                draft.estimated_bushels if estimated_bushels is None else estimated_bushels,
            )
            if draft.appointment_id is not None:
                rows = self._appointment_version_rows(state, draft.appointment_id)
                if not rows:
                    raise _Refusal(
                        "unknown_appointment",
                        f"Appointment {draft.appointment_id} has no exported version.",
                        "appointment_id",
                    )
                if rows[max(rows)].status == "WITHDRAWN":
                    raise _Refusal(
                        "terminal_withdrawn",
                        f"Appointment {draft.appointment_id} is WITHDRAWN and terminal.",
                        "appointment_id",
                    )
                citing = self._ticket_ids_for_appointment(state, draft.appointment_id)
                if citing:
                    raise _Refusal(
                        "appointment_already_weighed",
                        f"Appointment {draft.appointment_id} is already cited by scale ticket(s) "
                        f"{citing}.",
                        "appointment_id",
                    )

            updated = draft.model_copy(
                update={
                    "delivery_date": eff_date,
                    "window": eff_window,
                    "truck_id": eff_truck,
                    "estimated_bushels": eff_bushels,
                    "updated_at": state.current_time,
                }
            )
            state.appointment_drafts[key] = updated
            self.config = state
            return _draft_out(updated)
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def discard_appointment_draft(self, draft_id: str) -> dict:
        """Delete an unsent active draft so it can never be exported and consumes no identifier.

        Args:
            draft_id: Active draft identifier to remove.

        Returns:
            The removed draft object; a discarded draft has no later readback. Unknown and exported
            drafts are refused.
        """
        try:
            state = self.config.model_copy(deep=True)
            key = _text(draft_id, "draft_id")
            draft = state.appointment_drafts.get(key)
            if draft is None:
                raise _Refusal("unknown_draft", f"Draft {key} does not exist.", "draft_id")
            if draft.status != "ACTIVE":
                raise _Refusal(
                    "draft_not_active",
                    f"Draft {key} is {draft.status}; only an active draft can be discarded.",
                    "draft_id",
                )
            payload = _draft_out(draft)
            del state.appointment_drafts[key]
            self.config = state
            return payload
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def export_delivery_appointment(self, draft_id: str) -> dict:
        """Export one active draft as the next immutable delivery_appointment wire version.

        Args:
            draft_id: Active draft identifier to convert into the next wire version.

        Returns:
            The exact eleven-key delivery_appointment payload for Argenta Elevator, including
            appointment_id, appointment_version, predecessor_appointment_version and status; the
            draft is retained as EXPORTED and no peer is contacted.
        """
        try:
            state = self.config.model_copy(deep=True)
            key = _text(draft_id, "draft_id")
            draft = state.appointment_drafts.get(key)
            if draft is None:
                raise _Refusal("unknown_draft", f"Draft {key} does not exist.", "draft_id")
            if draft.status != "ACTIVE":
                raise _Refusal(
                    "draft_not_active",
                    f"Draft {key} is {draft.status}; only an active draft can be exported.",
                    "draft_id",
                )

            if draft.mode == "NEW":
                eff_date, eff_window, eff_truck, eff_bushels = self._validate_draft_values(
                    state, draft.delivery_date, draft.window, draft.truck_id,
                    draft.estimated_bushels,
                )
                seq, appointment_id = self._mint(state, "APT-2026-", "appointment_seq", 4)
                state.appointment_seq = seq
                version = 1
                predecessor = None
                status = "SCHEDULED"
            else:
                target = draft.appointment_id
                rows = self._appointment_version_rows(state, target)
                if not rows:
                    raise _Refusal(
                        "unknown_appointment",
                        f"Appointment {target} has no exported version.",
                        "appointment_id",
                    )
                current_version = max(rows)
                if draft.base_version != current_version:
                    raise _Refusal(
                        "stale_base_version",
                        f"Appointment {target} current version is {current_version}, not "
                        f"{draft.base_version}.",
                        "base_version",
                    )
                base_row = rows[current_version]
                if base_row.status == "WITHDRAWN":
                    raise _Refusal(
                        "terminal_withdrawn",
                        f"Appointment {target} version {current_version} is WITHDRAWN and "
                        f"terminal; no later version may be exported.",
                        "appointment_id",
                    )
                citing = self._ticket_ids_for_appointment(state, target)
                if citing:
                    raise _Refusal(
                        "appointment_already_weighed",
                        f"Appointment {target} is already cited by scale ticket(s) {citing}; "
                        f"custody has occurred and no further version may be exported.",
                        "appointment_id",
                    )
                appointment_id = target
                version = current_version + 1
                predecessor = current_version
                if draft.mode == "WITHDRAWAL":
                    eff_date = base_row.delivery_date
                    eff_window = base_row.window
                    eff_truck = base_row.truck_id
                    eff_bushels = base_row.estimated_bushels
                    status = "WITHDRAWN"
                else:
                    eff_date, eff_window, eff_truck, eff_bushels = self._validate_draft_values(
                        state, draft.delivery_date, draft.window, draft.truck_id,
                        draft.estimated_bushels,
                    )
                    status = "SCHEDULED"

            row = DeliveryAppointment(
                appointment_id=appointment_id,
                appointment_version=version,
                grower_id=GROWER_ID,
                commodity=COMMODITY,
                estimated_bushels=eff_bushels,
                unit="bu",
                delivery_date=eff_date,
                window=eff_window,
                truck_id=eff_truck,
                status=status,
                predecessor_appointment_version=predecessor,
                exported_at=state.current_time,
            )
            state.appointments[f"{appointment_id}#{version}"] = row
            state.appointment_drafts[key] = draft.model_copy(
                update={
                    "status": "EXPORTED",
                    "appointment_id": appointment_id,
                    "updated_at": state.current_time,
                }
            )
            self.config = state
            return _appointment_wire(row)
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def list_appointments(
        self,
        delivery_date: Optional[str] = None,
        status: Optional[Literal["SCHEDULED", "WITHDRAWN"]] = None,
        truck_id: Optional[str] = None,
    ) -> dict:
        """List the current exported appointment version of every held appointment.

        Args:
            delivery_date: Optional America/Chicago date filter YYYY-MM-DD on the current version.
            status: Optional filter SCHEDULED or WITHDRAWN.
            truck_id: Optional local truck identifier filter on the current version.

        Returns:
            items, each holding the current wire fields plus ticket_ids citing the appointment;
            withdrawn appointments remain readable and there is no pagination.
        """
        try:
            state = self.config
            if delivery_date is not None:
                _parse_date(delivery_date, "delivery_date")
            if status is not None and status not in ("SCHEDULED", "WITHDRAWN"):
                raise _Refusal(
                    "invalid_filter", "status must be SCHEDULED or WITHDRAWN.", "status"
                )
            if truck_id is not None:
                _text(truck_id, "truck_id")

            current_rows = {}
            for row in state.appointments.values():
                held = current_rows.get(row.appointment_id)
                if held is None or row.appointment_version > held.appointment_version:
                    current_rows[row.appointment_id] = row

            items = []
            for appointment_id in sorted(current_rows):
                row = current_rows[appointment_id]
                if delivery_date is not None and row.delivery_date != delivery_date:
                    continue
                if status is not None and row.status != status:
                    continue
                if truck_id is not None and row.truck_id != truck_id:
                    continue
                item = _appointment_wire(row)
                item["ticket_ids"] = self._ticket_ids_for_appointment(state, appointment_id)
                items.append(item)
            return {"items": items}
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def get_appointment(self, appointment_id: str) -> dict:
        """Read one appointment with every exported version, current marker, drafts and tickets.

        Args:
            appointment_id: Appointment identifier such as APT-2026-0087.

        Returns:
            appointment_id, current_version, withdrawn, active_draft or null, drafts retained after
            export, ticket_ids citing the appointment, and versions ordered by version number.
        """
        try:
            state = self.config
            target = _text(appointment_id, "appointment_id")
            rows = self._appointment_version_rows(state, target)
            if not rows:
                raise _Refusal(
                    "unknown_appointment",
                    f"Appointment {target} has no exported version.",
                    "appointment_id",
                )
            current_version = max(rows)
            drafts = sorted(
                (
                    draft
                    for draft in state.appointment_drafts.values()
                    if draft.appointment_id == target
                ),
                key=lambda draft: draft.draft_id,
            )
            active = [draft for draft in drafts if draft.status == "ACTIVE"]
            return {
                "appointment_id": target,
                "current_version": current_version,
                "withdrawn": rows[current_version].status == "WITHDRAWN",
                "active_draft": _draft_out(active[0]) if active else None,
                "drafts": [_draft_out(draft) for draft in drafts],
                "ticket_ids": self._ticket_ids_for_appointment(state, target),
                "versions": [_appointment_wire(rows[ver]) for ver in sorted(rows)],
            }
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    # -- inbound scale tickets ---------------------------------------------

    @tool
    def import_scale_ticket(
        self,
        ticket_id: str,
        ticket_version: int,
        appointment_id: str,
        grower_id: str,
        lot_id: str,
        commodity: str,
        gross_weight_lb: int,
        tare_weight_lb: int,
        net_weight_lb: int,
        net_bushels: float,
        moisture_percent: float,
        test_weight_lb_bu: float,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        predecessor_ticket_version: Optional[int],
        weighed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive an Argenta Elevator scale_ticket payload as authoritative weight and moisture.

        Args:
            ticket_id: Elevator-minted ticket identifier, echoed verbatim and immutable.
            ticket_version: Version number at least 1; the highest received version becomes current.
            appointment_id: Appointment identifier the ticket cites; no appointment version is
                inferred.
            grower_id: Must be GRW-0142.
            lot_id: Opaque elevator-minted lot identifier, echoed verbatim.
            commodity: Must be YELLOW_CORN.
            gross_weight_lb: Integer pounds on the scale.
            tare_weight_lb: Integer pounds of the empty truck.
            net_weight_lb: Integer pounds of grain; checked against gross minus tare.
            net_bushels: US bushels of 56 lb shelled corn, two decimals; checked against weight/56.
            moisture_percent: Moisture percent 0-100 with one decimal.
            test_weight_lb_bu: Test weight lb/bu with one decimal.
            status: FINAL on version 1; CORRECTED or VOID on later versions.
            predecessor_ticket_version: Null only on version 1; later versions must name
                ticket_version minus 1.
            weighed_at: Timezone-aware ISO 8601 custody instant, not later than the current time.

        Returns:
            The stored version with every wire field plus validation_state, exception_flags,
            received_at and current_version; well-formed arithmetic or link defects are stored as
            EXCEPTION rather than rewritten.
        """
        try:
            state = self.config.model_copy(deep=True)
            tid = _text(ticket_id, "ticket_id")
            tver = _integer(ticket_version, "ticket_version", minimum=1)
            appointment = _text(appointment_id, "appointment_id")
            if grower_id != GROWER_ID:
                raise _Refusal(
                    "wrong_grower",
                    f"grower_id must be {GROWER_ID} for {GROWER_NAME}; received {grower_id!r}.",
                    "grower_id",
                )
            lot = _text(lot_id, "lot_id")
            if commodity != COMMODITY:
                raise _Refusal(
                    "invalid_commodity",
                    f"commodity must be {COMMODITY}; received {commodity!r}.",
                    "commodity",
                )
            gross = _integer(gross_weight_lb, "gross_weight_lb", minimum=1)
            tare = _integer(tare_weight_lb, "tare_weight_lb", minimum=0)
            net = _integer(net_weight_lb, "net_weight_lb", minimum=0)
            bushels = _number(net_bushels, "net_bushels", ge=Decimal("0"), dp=2)
            moisture = _number(
                moisture_percent,
                "moisture_percent",
                ge=Decimal("0"),
                le=Decimal("100"),
                dp=1,
            )
            test_weight = _number(
                test_weight_lb_bu, "test_weight_lb_bu", gt=Decimal("0"), dp=1
            )
            if status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "invalid_status", "status must be FINAL, CORRECTED or VOID.", "status"
                )
            weighed = _parse_instant(weighed_at, "weighed_at")
            if weighed > self._now(state):
                raise _Refusal(
                    "future_weighed_at",
                    f"weighed_at {weighed_at} is later than the current time "
                    f"{state.current_time}.",
                    "weighed_at",
                )

            if tver == 1:
                if status != "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        "Scale ticket version 1 must be FINAL.",
                        "status",
                    )
                if predecessor_ticket_version is not None:
                    raise _Refusal(
                        "invalid_predecessor",
                        "Version 1 must not name a predecessor ticket version.",
                        "predecessor_ticket_version",
                    )
                predecessor = None
            else:
                if status == "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"Version {tver} must be CORRECTED or VOID, not FINAL.",
                        "status",
                    )
                predecessor = _integer(
                    predecessor_ticket_version,
                    "predecessor_ticket_version",
                    minimum=1,
                )
                if predecessor != tver - 1:
                    raise _Refusal(
                        "invalid_predecessor",
                        f"Version {tver} must name predecessor ticket version {tver - 1}; "
                        f"received {predecessor}.",
                        "predecessor_ticket_version",
                    )

            versions = self._ticket_version_rows(state, tid)
            if versions:
                current_version = max(versions)
                if versions[current_version].status == "VOID" and tver > current_version:
                    raise _Refusal(
                        "ticket_void_terminal",
                        f"Ticket {tid} version {current_version} is VOID and terminal; no later "
                        f"version is accepted.",
                        "ticket_version",
                    )

            candidate = ScaleTicketVersion(
                ticket_id=tid,
                ticket_version=tver,
                appointment_id=appointment,
                grower_id=GROWER_ID,
                lot_id=lot,
                commodity=COMMODITY,
                gross_weight_lb=gross,
                tare_weight_lb=tare,
                net_weight_lb=net,
                net_bushels=float(bushels),
                moisture_percent=float(moisture),
                test_weight_lb_bu=float(test_weight),
                status=status,
                predecessor_ticket_version=predecessor,
                weighed_at=weighed_at,
                received_at=state.current_time,
            )

            held = versions.get(tver)
            if held is not None:
                if _same_ticket(held, candidate):
                    raise _Refusal(
                        "duplicate_ticket_version",
                        f"Ticket {tid} version {tver} is already held with identical content.",
                        "ticket_version",
                    )
                raise _Refusal(
                    "version_collision",
                    f"Ticket {tid} version {tver} is already held with different content; a held "
                    f"version is never overwritten.",
                    "ticket_version",
                )

            predecessor_row = versions.get(tver - 1)
            if predecessor_row is not None:
                if (
                    candidate.appointment_id != predecessor_row.appointment_id
                    or candidate.lot_id != predecessor_row.lot_id
                    or candidate.commodity != predecessor_row.commodity
                    or _parse_instant(candidate.weighed_at, "weighed_at")
                    != _parse_instant(predecessor_row.weighed_at, "weighed_at")
                ):
                    raise _Refusal(
                        "identity_mismatch",
                        f"Ticket {tid} version {tver} must keep appointment_id "
                        f"{predecessor_row.appointment_id}, lot_id {predecessor_row.lot_id}, "
                        f"commodity {predecessor_row.commodity} and weighed_at "
                        f"{predecessor_row.weighed_at} of version {predecessor_row.ticket_version}.",
                        "ticket_version",
                    )

            flags = self._ticket_flags(state, candidate, versions)
            stored = candidate.model_copy(
                update={
                    "exception_flags": flags,
                    "validation_state": "EXCEPTION" if flags else "VALID",
                }
            )
            state.scale_tickets[f"{tid}#{tver}"] = stored
            self._revalidate_tickets(state, tid)
            self._revalidate_settlements(state)
            stored = state.scale_tickets[f"{tid}#{tver}"]
            current_version = max(
                row.ticket_version
                for row in state.scale_tickets.values()
                if row.ticket_id == tid
            )
            payload = _ticket_out(stored)
            payload["current_version"] = current_version
            self.config = state
            return payload
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def list_scale_tickets(
        self,
        appointment_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        weighed_on: Optional[str] = None,
    ) -> dict:
        """List the current received version of each held scale ticket.

        Args:
            appointment_id: Optional appointment identifier filter.
            lot_id: Optional elevator lot identifier filter.
            status: Optional current-version filter FINAL, CORRECTED or VOID.
            weighed_on: Optional America/Chicago date filter YYYY-MM-DD on weighed_at.

        Returns:
            items, each holding the current wire fields plus validation_state, exception_flags,
            received_at and the assigned field_id or null; voided tickets remain readable.
        """
        try:
            state = self.config
            if appointment_id is not None:
                _text(appointment_id, "appointment_id")
            if lot_id is not None:
                _text(lot_id, "lot_id")
            if status is not None and status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "invalid_filter", "status must be FINAL, CORRECTED or VOID.", "status"
                )
            wanted_date = None
            if weighed_on is not None:
                wanted_date = _parse_date(weighed_on, "weighed_on")

            current_rows = {}
            for row in state.scale_tickets.values():
                held = current_rows.get(row.ticket_id)
                if held is None or row.ticket_version > held.ticket_version:
                    current_rows[row.ticket_id] = row

            items = []
            for ticket_id in sorted(current_rows):
                row = current_rows[ticket_id]
                if appointment_id is not None and row.appointment_id != appointment_id:
                    continue
                if lot_id is not None and row.lot_id != lot_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if wanted_date is not None:
                    if _chicago_date(_parse_instant(row.weighed_at, "weighed_at")) != wanted_date:
                        continue
                item = _ticket_out(row)
                origin = state.load_origins.get(ticket_id)
                item["field_id"] = origin.field_id if origin else None
                items.append(item)
            return {"items": items}
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def get_scale_ticket(self, ticket_id: str) -> dict:
        """Read one scale ticket with every held version, current marker, origin and settlements.

        Args:
            ticket_id: Elevator-minted ticket identifier such as TKT-2026-0412.

        Returns:
            ticket_id, current_version, assigned field_id or null, settlement_ids citing the ticket,
            and versions ordered by version number with local validation evidence per version.
        """
        try:
            state = self.config
            tid = _text(ticket_id, "ticket_id")
            rows = self._ticket_version_rows(state, tid)
            if not rows:
                raise _Refusal(
                    "unknown_ticket", f"Ticket {tid} has no received version.", "ticket_id"
                )
            origin = state.load_origins.get(tid)
            settlement_ids = sorted(
                {
                    row.settlement_id
                    for row in state.settlement_statements.values()
                    if row.ticket_id == tid
                }
            )
            return {
                "ticket_id": tid,
                "current_version": max(rows),
                "field_id": origin.field_id if origin else None,
                "settlement_ids": settlement_ids,
                "versions": [_ticket_out(rows[ver]) for ver in sorted(rows)],
            }
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    # -- inbound settlements -----------------------------------------------

    @tool
    def import_settlement_statement(
        self,
        settlement_id: str,
        settlement_version: int,
        grower_id: str,
        ticket_id: str,
        ticket_version: int,
        net_bushels: float,
        unit: str,
        price_per_bushel: float,
        gross_amount: float,
        drying_charge: float,
        net_amount: float,
        currency: str,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        predecessor_settlement_version: Optional[int],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive an Argenta Elevator settlement_statement payload for reconciliation.

        Args:
            settlement_id: Elevator-minted settlement identifier, echoed verbatim and immutable.
            settlement_version: Version number at least 1; the highest received version is current.
            grower_id: Must be GRW-0142.
            ticket_id: Scale ticket identifier paid; immutable across versions.
            ticket_version: Exact scale-ticket version this statement relies on.
            net_bushels: US bushels with two decimals; checked against the cited ticket version.
            unit: Literal bu.
            price_per_bushel: USD per bushel with two decimals.
            gross_amount: USD with two decimals; checked against bushels times price.
            drying_charge: USD with two decimals copied from the elevator statement, never
                recomputed here.
            net_amount: USD with two decimals; checked against gross amount minus drying charge.
            currency: Literal USD.
            status: FINAL on version 1; CORRECTED or VOID on later versions.
            predecessor_settlement_version: Null only on version 1; later versions must name
                settlement_version minus 1.
            issued_at: Timezone-aware ISO 8601 issuance instant, not later than the current time and
                not earlier than weighed_at of the exact ticket version cited.

        Returns:
            The stored version with every wire field plus validation_state, exception_flags,
            received_at and current_version; inconsistent but well-formed statements, including one
            issued before the cited load was weighed, are stored as EXCEPTION and never rewritten.
        """
        try:
            state = self.config.model_copy(deep=True)
            sid = _text(settlement_id, "settlement_id")
            sver = _integer(settlement_version, "settlement_version", minimum=1)
            if grower_id != GROWER_ID:
                raise _Refusal(
                    "wrong_grower",
                    f"grower_id must be {GROWER_ID} for {GROWER_NAME}; received {grower_id!r}.",
                    "grower_id",
                )
            tid = _text(ticket_id, "ticket_id")
            tver = _integer(ticket_version, "ticket_version", minimum=1)
            bushels = _number(net_bushels, "net_bushels", ge=Decimal("0"), dp=2)
            if unit != "bu":
                raise _Refusal("invalid_unit", "unit must be the literal 'bu'.", "unit")
            price = _number(price_per_bushel, "price_per_bushel", ge=Decimal("0"), dp=2)
            gross = _number(gross_amount, "gross_amount", ge=Decimal("0"), dp=2)
            drying = _number(drying_charge, "drying_charge", ge=Decimal("0"), dp=2)
            net_amount_value = _number(net_amount, "net_amount", dp=2)
            if currency != "USD":
                raise _Refusal("invalid_currency", "currency must be the literal 'USD'.", "currency")
            if status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "invalid_status", "status must be FINAL, CORRECTED or VOID.", "status"
                )
            issued = _parse_instant(issued_at, "issued_at")
            if issued > self._now(state):
                raise _Refusal(
                    "future_issued_at",
                    f"issued_at {issued_at} is later than the current time {state.current_time}.",
                    "issued_at",
                )

            if sver == 1:
                if status != "FINAL":
                    raise _Refusal(
                        "invalid_status", "Settlement version 1 must be FINAL.", "status"
                    )
                if predecessor_settlement_version is not None:
                    raise _Refusal(
                        "invalid_predecessor",
                        "Version 1 must not name a predecessor settlement version.",
                        "predecessor_settlement_version",
                    )
                predecessor = None
            else:
                if status == "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"Version {sver} must be CORRECTED or VOID, not FINAL.",
                        "status",
                    )
                predecessor = _integer(
                    predecessor_settlement_version,
                    "predecessor_settlement_version",
                    minimum=1,
                )
                if predecessor != sver - 1:
                    raise _Refusal(
                        "invalid_predecessor",
                        f"Version {sver} must name predecessor settlement version {sver - 1}; "
                        f"received {predecessor}.",
                        "predecessor_settlement_version",
                    )

            versions = self._settlement_version_rows(state, sid)
            if versions:
                current_version = max(versions)
                if versions[current_version].status == "VOID" and sver > current_version:
                    raise _Refusal(
                        "settlement_void_terminal",
                        f"Settlement {sid} version {current_version} is VOID and terminal; no "
                        f"later version is accepted.",
                        "settlement_version",
                    )

            candidate = SettlementStatementVersion(
                settlement_id=sid,
                settlement_version=sver,
                grower_id=GROWER_ID,
                ticket_id=tid,
                ticket_version=tver,
                net_bushels=float(bushels),
                unit="bu",
                price_per_bushel=float(price),
                gross_amount=float(gross),
                drying_charge=float(drying),
                net_amount=float(net_amount_value),
                currency="USD",
                status=status,
                predecessor_settlement_version=predecessor,
                issued_at=issued_at,
                received_at=state.current_time,
            )

            held = versions.get(sver)
            if held is not None:
                if _same_settlement(held, candidate):
                    raise _Refusal(
                        "duplicate_settlement_version",
                        f"Settlement {sid} version {sver} is already held with identical content.",
                        "settlement_version",
                    )
                raise _Refusal(
                    "version_collision",
                    f"Settlement {sid} version {sver} is already held with different content; a "
                    f"held version is never overwritten.",
                    "settlement_version",
                )

            predecessor_row = versions.get(sver - 1)
            if predecessor_row is not None:
                if (
                    candidate.grower_id != predecessor_row.grower_id
                    or candidate.ticket_id != predecessor_row.ticket_id
                ):
                    raise _Refusal(
                        "identity_mismatch",
                        f"Settlement {sid} version {sver} must keep grower_id "
                        f"{predecessor_row.grower_id} and ticket_id {predecessor_row.ticket_id} of "
                        f"version {predecessor_row.settlement_version}.",
                        "settlement_version",
                    )

            flags = self._settlement_flags(state, candidate, versions)
            stored = candidate.model_copy(
                update={
                    "exception_flags": flags,
                    "validation_state": "EXCEPTION" if flags else "VALID",
                }
            )
            state.settlement_statements[f"{sid}#{sver}"] = stored
            current_version = max(
                row.settlement_version
                for row in state.settlement_statements.values()
                if row.settlement_id == sid
            )
            payload = _settlement_out(stored)
            payload["current_version"] = current_version
            self.config = state
            return payload
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def list_settlement_statements(
        self,
        ticket_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        issued_on: Optional[str] = None,
    ) -> dict:
        """List the current received version of each settlement statement for reconciliation.

        Args:
            ticket_id: Optional scale-ticket identifier filter.
            status: Optional current-version filter FINAL, CORRECTED or VOID.
            issued_on: Optional America/Chicago date filter YYYY-MM-DD on issued_at.

        Returns:
            items, each holding the current wire fields plus validation evidence, the cited ticket's
            current_version and status, paid_to_date, balance_due (negative means overpayment) and
            refund_due.
        """
        try:
            state = self.config
            if ticket_id is not None:
                _text(ticket_id, "ticket_id")
            if status is not None and status not in ("FINAL", "CORRECTED", "VOID"):
                raise _Refusal(
                    "invalid_filter", "status must be FINAL, CORRECTED or VOID.", "status"
                )
            wanted_date = None
            if issued_on is not None:
                wanted_date = _parse_date(issued_on, "issued_on")

            current_rows = {}
            for row in state.settlement_statements.values():
                held = current_rows.get(row.settlement_id)
                if held is None or row.settlement_version > held.settlement_version:
                    current_rows[row.settlement_id] = row

            items = []
            for settlement_id in sorted(current_rows):
                row = current_rows[settlement_id]
                if ticket_id is not None and row.ticket_id != ticket_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if wanted_date is not None:
                    if _chicago_date(_parse_instant(row.issued_at, "issued_at")) != wanted_date:
                        continue
                ticket_rows = self._ticket_version_rows(state, row.ticket_id)
                cited = ticket_rows.get(row.ticket_version)
                paid = self._paid_to_date(state, settlement_id)
                if row.status == "VOID":
                    balance = Decimal("0")
                    refund = paid
                else:
                    balance = _dec(row.net_amount) - paid
                    refund = Decimal("0")
                item = _settlement_out(row)
                item["ticket_current_version"] = max(ticket_rows) if ticket_rows else None
                item["ticket_status"] = cited.status if cited else None
                item["paid_to_date"] = _money(paid)
                item["balance_due"] = _money(balance)
                item["refund_due"] = _money(refund)
                items.append(item)
            return {"items": items}
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def get_settlement_statement(self, settlement_id: str) -> dict:
        """Read one settlement with every version, validation, ticket currentness and payments.

        Args:
            settlement_id: Elevator-minted settlement identifier such as SET-2026-0311.

        Returns:
            settlement_id, current_version, the cited ticket's current_version and status,
            payment_ids, paid_to_date, balance_due, refund_due and versions ordered by version
            number with local validation evidence per version.
        """
        try:
            state = self.config
            sid = _text(settlement_id, "settlement_id")
            rows = self._settlement_version_rows(state, sid)
            if not rows:
                raise _Refusal(
                    "unknown_settlement",
                    f"Settlement {sid} has no received version.",
                    "settlement_id",
                )
            current_version = max(rows)
            current = rows[current_version]
            ticket_rows = self._ticket_version_rows(state, current.ticket_id)
            cited = ticket_rows.get(current.ticket_version)
            paid = self._paid_to_date(state, sid)
            if current.status == "VOID":
                balance = Decimal("0")
                refund = paid
            else:
                balance = _dec(current.net_amount) - paid
                refund = Decimal("0")
            payment_ids = sorted(
                payment.payment_id
                for payment in state.settlement_payments.values()
                if payment.settlement_id == sid
            )
            return {
                "settlement_id": sid,
                "current_version": current_version,
                "ticket_current_version": max(ticket_rows) if ticket_rows else None,
                "ticket_status": cited.status if cited else None,
                "payment_ids": payment_ids,
                "paid_to_date": _money(paid),
                "balance_due": _money(balance),
                "refund_due": _money(refund),
                "versions": [_settlement_out(rows[ver]) for ver in sorted(rows)],
            }
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    # -- payments -----------------------------------------------------------

    @tool
    def record_settlement_payment(
        self,
        settlement_id: str,
        settlement_version: int,
        amount: float,
        received_on: str,
        method: Literal["CHECK", "ACH", "WIRE"],
        reference: str,
    ) -> dict:
        """Record money actually received against the current settlement version.

        Args:
            settlement_id: Settlement identifier being paid.
            settlement_version: Must equal the current settlement_version at call time.
            amount: USD amount greater than zero with two decimals.
            received_on: America/Chicago date YYYY-MM-DD the money was received; not before the
                settlement issue date and not after today.
            method: CHECK, ACH or WIRE.
            reference: Check number, ACH trace or wire reference.

        Returns:
            The posted payment with payment_id, settlement_version_at_payment, amount, method,
            reference, status POSTED and null voided_at/void_reason; overpayment and stale records
            are refused without writing.
        """
        try:
            state = self.config.model_copy(deep=True)
            sid = _text(settlement_id, "settlement_id")
            sver = _integer(settlement_version, "settlement_version", minimum=1)
            rows = self._settlement_version_rows(state, sid)
            if not rows:
                raise _Refusal(
                    "unknown_settlement",
                    f"Settlement {sid} has no received version.",
                    "settlement_id",
                )
            current_version = max(rows)
            if sver != current_version:
                raise _Refusal(
                    "settlement_version_not_current",
                    f"Settlement {sid} current version is {current_version}, not {sver}.",
                    "settlement_version",
                )
            current = rows[current_version]
            if current.status == "VOID":
                raise _Refusal(
                    "settlement_void",
                    f"Settlement {sid} version {current_version} is VOID; no payment may be "
                    f"recorded.",
                    "settlement_id",
                )
            if current.validation_state != "VALID":
                raise _Refusal(
                    "settlement_exception",
                    f"Settlement {sid} version {current_version} is stored with exceptions "
                    f"{list(current.exception_flags)}; payments are blocked until Argenta Elevator "
                    f"issues a corrected or VOID version.",
                    "settlement_id",
                )

            ticket_rows = self._ticket_version_rows(state, current.ticket_id)
            cited = ticket_rows.get(current.ticket_version)
            if cited is None:
                raise _Refusal(
                    "ticket_version_unknown",
                    f"Settlement {sid} cites ticket {current.ticket_id} version "
                    f"{current.ticket_version}, which has not been received.",
                    "ticket_id",
                )
            if cited.status == "VOID":
                raise _Refusal(
                    "ticket_void",
                    f"Ticket {cited.ticket_id} version {cited.ticket_version} is VOID; a voided "
                    f"ticket cannot back a payment.",
                    "ticket_id",
                )
            if cited.validation_state != "VALID":
                raise _Refusal(
                    "ticket_exception",
                    f"Ticket {cited.ticket_id} version {cited.ticket_version} is stored with "
                    f"exceptions {list(cited.exception_flags)} and cannot back a payment.",
                    "ticket_id",
                )
            if max(ticket_rows) != current.ticket_version:
                raise _Refusal(
                    "ticket_version_superseded",
                    f"Ticket {cited.ticket_id} current version is {max(ticket_rows)} but settlement "
                    f"{sid} cites version {current.ticket_version}.",
                    "ticket_id",
                )

            value = _number(amount, "amount", gt=Decimal("0"), dp=2)
            received = _parse_date(received_on, "received_on")
            issued_date = _chicago_date(_parse_instant(current.issued_at, "issued_at"))
            if received < issued_date:
                raise _Refusal(
                    "received_before_issue",
                    f"received_on {received_on} is before settlement {sid} version "
                    f"{current_version} was issued on {issued_date.isoformat()}.",
                    "received_on",
                )
            today = _chicago_date(self._now(state))
            if received > today:
                raise _Refusal(
                    "future_received_on",
                    f"received_on {received_on} is after today {today.isoformat()} in "
                    f"America/Chicago.",
                    "received_on",
                )
            if method not in ("CHECK", "ACH", "WIRE"):
                raise _Refusal("invalid_method", "method must be CHECK, ACH or WIRE.", "method")
            ref = _text(reference, "reference")

            paid = self._paid_to_date(state, sid)
            if paid + value > _dec(current.net_amount):
                raise _Refusal(
                    "overpayment",
                    f"Payment of {value} exceeds the current settlement balance; posted "
                    f"{_money(paid)} of net amount {current.net_amount} for {sid}.",
                    "amount",
                )

            seq, payment_id = self._mint(state, "PAY-2026-", "payment_seq", 4)
            state.payment_seq = seq
            payment = SettlementPayment(
                payment_id=payment_id,
                settlement_id=sid,
                settlement_version_at_payment=sver,
                amount=float(value),
                received_on=received_on,
                method=method,
                reference=ref,
                status="POSTED",
                voided_at=None,
                void_reason=None,
            )
            state.settlement_payments[payment_id] = payment
            self.config = state
            return _payment_out(payment)
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def void_settlement_payment(self, payment_id: str, void_reason: str) -> dict:
        """Void a posted payment without deleting it so a replacement payment can be recorded.

        Args:
            payment_id: Local PAY-2026-#### identifier to void.
            void_reason: Required non-empty reason retained on the voided payment.

        Returns:
            The updated payment with status VOIDED, voided_at set to the current time and the
            retained void_reason; unknown or already voided payments are refused.
        """
        try:
            state = self.config.model_copy(deep=True)
            key = _text(payment_id, "payment_id")
            payment = state.settlement_payments.get(key)
            if payment is None:
                raise _Refusal("unknown_payment", f"Payment {key} does not exist.", "payment_id")
            if payment.status == "VOIDED":
                raise _Refusal(
                    "payment_already_voided",
                    f"Payment {key} is already VOIDED.",
                    "payment_id",
                )
            reason = _text(void_reason, "void_reason")
            updated = payment.model_copy(
                update={
                    "status": "VOIDED",
                    "voided_at": state.current_time,
                    "void_reason": reason,
                }
            )
            state.settlement_payments[key] = updated
            self.config = state
            return _payment_out(updated)
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def list_settlement_payments(
        self,
        settlement_id: Optional[str] = None,
        status: Optional[Literal["POSTED", "VOIDED"]] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
    ) -> dict:
        """List local settlement payments by settlement, status or inclusive received-date range.

        Args:
            settlement_id: Optional settlement identifier filter.
            status: Optional filter POSTED or VOIDED.
            received_from: Optional inclusive America/Chicago start date YYYY-MM-DD on received_on.
            received_to: Optional inclusive America/Chicago end date YYYY-MM-DD on received_on.

        Returns:
            items, each holding every payment field; VOIDED payments remain readable and there is no
            pagination.
        """
        try:
            state = self.config
            if settlement_id is not None:
                _text(settlement_id, "settlement_id")
            if status is not None and status not in ("POSTED", "VOIDED"):
                raise _Refusal("invalid_filter", "status must be POSTED or VOIDED.", "status")
            start = _parse_date(received_from, "received_from") if received_from else None
            end = _parse_date(received_to, "received_to") if received_to else None
            items = []
            for payment_id in sorted(state.settlement_payments):
                payment = state.settlement_payments[payment_id]
                if settlement_id is not None and payment.settlement_id != settlement_id:
                    continue
                if status is not None and payment.status != status:
                    continue
                received = _parse_date(payment.received_on, "received_on")
                if start is not None and received < start:
                    continue
                if end is not None and received > end:
                    continue
                items.append(_payment_out(payment))
            return {"items": items}
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    # -- local references ---------------------------------------------------

    @tool
    def save_truck(self, truck_id: str, description: str, active: bool) -> dict:
        """Create or update a local truck record used when drafting and exporting appointments.

        Args:
            truck_id: Local truck identifier such as TRK-HF-04.
            description: Human-readable truck description.
            active: Whether the truck may be used by a new or corrected appointment; false
                deactivates the truck without deleting it.

        Returns:
            The stored truck with truck_id, description and active; historical appointments citing
            an inactive truck stay readable.
        """
        try:
            state = self.config.model_copy(deep=True)
            key = _text(truck_id, "truck_id")
            if not isinstance(description, str):
                raise _Refusal(
                    "invalid_field", "description must be a string.", "description"
                )
            if not isinstance(active, bool):
                raise _Refusal("invalid_field", "active must be a boolean.", "active")
            truck = Truck(truck_id=key, description=description, active=active)
            state.trucks[key] = truck
            self.config = state
            return _truck_out(truck)
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def list_trucks(self) -> dict:
        """List the local truck roster with status so an appointment can name an active truck.

        Returns:
            items, each holding truck_id, description and active, ordered by truck_id; inactive
            trucks are listed so they can be reactivated.
        """
        try:
            state = self.config
            return {
                "items": [_truck_out(state.trucks[key]) for key in sorted(state.trucks)]
            }
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def save_field(self, field_id: str, name: str, crop_year: int, active: bool) -> dict:
        """Create or update a local field record used when assigning delivered loads to land.

        Args:
            field_id: Local field identifier such as FIELD-NORTH-80.
            name: Human-readable field name such as North 80.
            crop_year: Production year, 2026 for the opening rows.
            active: Whether the field may receive a new or replacement load origin; false
                deactivates the field without deleting it.

        Returns:
            The stored field with field_id, name, crop_year and active; existing load origins on a
            deactivated field stay readable.
        """
        try:
            state = self.config.model_copy(deep=True)
            key = _text(field_id, "field_id")
            if not isinstance(name, str):
                raise _Refusal("invalid_field", "name must be a string.", "name")
            year = _integer(crop_year, "crop_year", minimum=1900)
            if not isinstance(active, bool):
                raise _Refusal("invalid_field", "active must be a boolean.", "active")
            field = FarmField(field_id=key, name=name, crop_year=year, active=active)
            state.fields[key] = field
            self.config = state
            return _field_out(field)
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def list_fields(self) -> dict:
        """List the local field rows so a delivered load can be assigned to its producing land.

        Returns:
            items, each holding field_id, name, crop_year and active, ordered by field_id; inactive
            fields are listed so they can be reactivated.
        """
        try:
            state = self.config
            return {
                "items": [_field_out(state.fields[key]) for key in sorted(state.fields)]
            }
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }

    @tool
    def assign_load_field(self, ticket_id: str, field_id: str) -> dict:
        """Assign or correct the Hollis Farm field that produced a received load.

        Args:
            ticket_id: Received scale-ticket identifier whose physical origin is being assigned.
            field_id: Active local field identifier that produced the load.

        Returns:
            The stored origin with ticket_id, field_id, assigned_at and previous_field_id or null;
            the link is keyed by ticket_id so later ticket corrections keep the origin, and no
            elevator wire record is touched.
        """
        try:
            state = self.config.model_copy(deep=True)
            tid = _text(ticket_id, "ticket_id")
            rows = self._ticket_version_rows(state, tid)
            if not rows:
                raise _Refusal(
                    "unknown_ticket", f"Ticket {tid} has no received version.", "ticket_id"
                )
            key = _text(field_id, "field_id")
            field = state.fields.get(key)
            if field is None:
                raise _Refusal(
                    "unknown_field",
                    f"Field {key} is not in the local field roster; known ids are "
                    f"{sorted(state.fields)}.",
                    "field_id",
                )
            if not field.active:
                raise _Refusal("inactive_field", f"Field {key} is inactive.", "field_id")
            previous = state.load_origins.get(tid)
            origin = LoadOrigin(
                ticket_id=tid, field_id=key, assigned_at=state.current_time
            )
            state.load_origins[tid] = origin
            self.config = state
            return {
                "ticket_id": origin.ticket_id,
                "field_id": origin.field_id,
                "assigned_at": origin.assigned_at,
                "previous_field_id": previous.field_id if previous else None,
            }
        except _Refusal as refusal:
            return refusal.envelope()
        except Exception as exc:  # pragma: no cover - defensive
            return {
                "success": False,
                "error": {"code": "invalid_request", "message": str(exc), "field": None},
            }


TOOL_CLASS = HollisFarm
