"""Broad Creek Feed Mill (MILL-DE-04) — feed-mill supervisor console.

Member of the NanticokeBroiler ecosystem. This console owns the mill's own copy of the
ration-order intake, its versioned delivery tickets to Willow Bend Farm, and its weekly
delivered-tonnage / medication-withdrawal reports to live production. It owns no flock,
bird custody or settlement.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# public wire input aliases
# ---------------------------------------------------------------------------
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
OptDateStr = Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]]
OptDateTimeStr = Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]]


# ---------------------------------------------------------------------------
# refusals
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal that leaves the complete state unchanged."""

    def __init__(self, code, message, field=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self):
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _refuse(code, message, field=None):
    raise _Refusal(code, message, field)


# ---------------------------------------------------------------------------
# record keys and numeric helpers
# ---------------------------------------------------------------------------
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TON_QUANT = Decimal("0.000001")


def _order_key(order_id, order_version):
    return "{}|{}".format(order_id, order_version)


def _ticket_key(ticket_id, ticket_version):
    return "{}|{}".format(ticket_id, ticket_version)


def _report_key(report_id, report_version):
    return "{}|{}".format(report_id, report_version)


def _dec(value):
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _tons_sum(values):
    total = Decimal("0")
    for value in values:
        total += _dec(value)
    return float(total.quantize(_TON_QUANT, rounding=ROUND_HALF_UP))


def _tons_equal(left, right):
    return _dec(left).quantize(_TON_QUANT, rounding=ROUND_HALF_UP) == _dec(
        right
    ).quantize(_TON_QUANT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# calendar / instant helpers (America/New_York, no wall clock)
# ---------------------------------------------------------------------------
def _nth_sunday(year, month, n):
    first = date(year, month, 1)
    return 1 + ((6 - first.weekday()) % 7) + 7 * (n - 1)


def _ny_utc_offset(utc_dt):
    """Return -4 (EDT) or -5 (EST) for a timezone-aware UTC instant."""
    start = datetime(
        utc_dt.year, 3, _nth_sunday(utc_dt.year, 3, 2), 7, 0, tzinfo=timezone.utc
    )
    end = datetime(
        utc_dt.year, 11, _nth_sunday(utc_dt.year, 11, 1), 6, 0, tzinfo=timezone.utc
    )
    return -4 if start <= utc_dt < end else -5


def _ny_date(utc_dt):
    return (utc_dt + timedelta(hours=_ny_utc_offset(utc_dt))).date()


def _fmt_instant(utc_dt):
    utc_dt = utc_dt.astimezone(timezone.utc)
    text = utc_dt.strftime("%Y-%m-%dT%H:%M:%S")
    if utc_dt.microsecond:
        text += ".{:06d}".format(utc_dt.microsecond)
    return text + "Z"


def _parse_date_arg(value, field):
    if not isinstance(value, str):
        _refuse(
            "invalid_argument",
            field + " must be an ISO 8601 calendar date string (YYYY-MM-DD)",
            field,
        )
    if not _DATE_RE.match(value):
        _refuse(
            "invalid_date",
            field + " must be a calendar date in YYYY-MM-DD form, got " + repr(value),
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        _refuse("invalid_date", field + " is not a real calendar date: " + value, field)


def _parse_instant_arg(value, field):
    if not isinstance(value, str):
        _refuse(
            "invalid_argument",
            field + " must be a timezone-aware ISO 8601 date-time string",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _refuse(
            "invalid_date_time",
            field + " is not an ISO 8601 date-time: " + repr(value),
            field,
        )
    if parsed.tzinfo is None:
        _refuse(
            "invalid_date_time",
            field + " must carry a timezone offset (for example 2026-09-07T13:00:00Z)",
            field,
        )
    return parsed.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# argument type guards (the tool manager does not coerce)
# ---------------------------------------------------------------------------
def _str_arg(value, field):
    if not isinstance(value, str):
        _refuse("invalid_argument", field + " must be a string", field)
    if value == "":
        _refuse("invalid_argument", field + " must not be empty", field)
    return value


def _text_arg(value, field):
    if not isinstance(value, str):
        _refuse("invalid_argument", field + " must be a string", field)
    return value


def _int_arg(value, field, minimum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("invalid_argument", field + " must be an integer", field)
    if minimum is not None and value < minimum:
        _refuse("invalid_argument", field + " must be >= {}".format(minimum), field)
    return value


def _num_arg(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("invalid_argument", field + " must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        _refuse("invalid_argument", field + " must be a finite number", field)
    return number


def _bool_arg(value, field):
    if value is None:
        return False
    if not isinstance(value, bool):
        _refuse("invalid_argument", field + " must be true or false", field)
    return value


def _choice_arg(value, allowed, field):
    if not isinstance(value, str) or value not in allowed:
        _refuse(
            "invalid_argument",
            field + " must be one of " + ", ".join(allowed) + ", got " + repr(value),
            field,
        )
    return value


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------
class FlockReference(BaseModel):
    flock_id: str = Field(description="Flock identifier shared across the complex.")
    grower_id: str = Field(description="Grower that houses the flock.")
    house_ids: List[str] = Field(description="Houses assigned to the flock at placement.")


class MedicationReference(BaseModel):
    code: str = Field(description="Medication code used on orders and tickets.")
    label_withdrawal_days: int = Field(
        ge=0, description="Label withdrawal period shown for reference only."
    )
    medicated: bool = Field(description="True for a medicated feed code.")


class MillReference(BaseModel):
    mill_id: str = Field(default="MILL-DE-04", description="Feed mill identifier.")
    complex_id: str = Field(default="NTK-04", description="Nanticoke complex identifier.")
    time_zone: str = Field(
        default="America/New_York",
        description="IANA zone governing delivery dates, weeks and withdrawal arithmetic.",
    )
    grower_id: str = Field(default="GROWER-0142", description="Contract grower identifier.")
    grower_name: str = Field(default="Willow Bend Farm", description="Grower farm name.")
    county: str = Field(default="Sussex County", description="Grower county.")
    state: str = Field(default="Delaware", description="Grower state.")
    house_ids: List[str] = Field(
        default_factory=lambda: ["HOUSE-1", "HOUSE-2", "HOUSE-3", "HOUSE-4"],
        description="Grower house identifiers.",
    )
    plant_establishment: str = Field(
        default="P-0142",
        description="Shared plant establishment row; not used on mill wires.",
    )
    flocks: List[FlockReference] = Field(
        default_factory=lambda: [
            FlockReference(
                flock_id="FLK-2026-0142",
                grower_id="GROWER-0142",
                house_ids=["HOUSE-1", "HOUSE-2"],
            )
        ],
        description="Flock context rows available to the mill.",
    )
    ration_codes: List[str] = Field(
        default_factory=lambda: ["STARTER-2", "GROWER-1", "GROWER-2-MED"],
        description="Ration codes the mill can produce.",
    )
    medication_codes: List[MedicationReference] = Field(
        default_factory=lambda: [
            MedicationReference(
                code="OXYTETRACYCLINE-50", label_withdrawal_days=5, medicated=True
            )
        ],
        description="Medication codes; non-medicated feed is represented by null.",
    )
    truck_ids: List[str] = Field(
        default_factory=lambda: ["TRK-27"], description="Mill truck identifiers."
    )
    driver_ids: List[str] = Field(
        default_factory=lambda: ["DRV-118"], description="Mill driver identifiers."
    )


class FeedOrder(BaseModel):
    order_id: str = Field(description="Producer's ration order identifier.")
    order_version: int = Field(ge=1, description="Producer's version number.")
    status: Literal["ISSUED", "CORRECTED", "CANCELLED"] = Field(
        description="Order status as received; CANCELLED is terminal."
    )
    supersedes_version: Optional[int] = Field(
        description="Predecessor order_version, or null when none."
    )
    flock_id: str = Field(description="Flock the ration order applies to.")
    grower_id: str = Field(description="Grower receiving the feed.")
    ration_code: str = Field(description="Ration code from the producer.")
    quantity_tons: float = Field(
        ge=0, allow_inf_nan=False, description="Ordered quantity in US short tons."
    )
    delivery_window_start: str = Field(description="First acceptable delivery date.")
    delivery_window_end: str = Field(description="Last acceptable delivery date.")
    medication_code: Optional[str] = Field(
        description="Medication code, or null for non-medicated feed."
    )
    withdrawal_days: int = Field(
        ge=0, description="Label-derived withdrawal days; 0 when non-medicated."
    )
    delivery_instruction: str = Field(description="Producer's free-text instruction.")
    issued_at: str = Field(description="Producer's issuance instant.")
    local_processing_status: Literal["RECEIVED", "SCHEDULED"] = Field(
        default="RECEIVED", description="Mill-local scheduling state; never sent back."
    )
    scheduled_at: Optional[str] = Field(
        default=None, description="Mill-local instant of first scheduling, else null."
    )


class FeedDeliveryTicket(BaseModel):
    ticket_id: str = Field(description="Mill-allocated ticket identifier.")
    ticket_version: int = Field(ge=1, description="Version number for this ticket_id.")
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(
        description="Ticket status; VOID is terminal for this ticket_id."
    )
    supersedes_version: Optional[int] = Field(
        description="Prior ticket_version, or null when none."
    )
    replaces_ticket_id: Optional[str] = Field(
        description="Voided ticket_id replaced by this ticket, or null."
    )
    void_reason: Optional[str] = Field(description="Reason for a VOID version, else null.")
    order_id: str = Field(description="Feed order cited by this ticket.")
    order_version: int = Field(ge=1, description="Exact order version cited.")
    flock_id: str = Field(description="Flock fed by this load; copied from the order.")
    grower_id: str = Field(description="Grower receiving the load; copied from the order.")
    house_ids: List[str] = Field(description="Houses receiving the load.")
    ration_code: str = Field(description="Ration code; copied from the cited order version.")
    quantity_tons: float = Field(
        ge=0, allow_inf_nan=False, description="Actual delivered quantity in US short tons."
    )
    medication_code: Optional[str] = Field(
        description="Medication code; copied from the cited order version, or null."
    )
    withdrawal_days: int = Field(
        ge=0, description="Withdrawal days; copied from the cited order version."
    )
    delivery_date: str = Field(description="America/New_York calendar delivery date.")
    delivered_at: str = Field(description="Timezone-aware delivery instant.")
    truck_id: str = Field(description="Mill truck identifier.")
    driver_id: str = Field(description="Driver identifier.")
    issued_at: str = Field(description="Mill's issuance instant.")


class FeedDeliveryReportDraft(BaseModel):
    report_id: str = Field(description="Locally allocated report identifier.")
    flock_id: str = Field(description="Flock covered by the draft.")
    grower_id: str = Field(description="Grower derived from flock reference data.")
    week_ending_date: str = Field(description="Saturday week-ending date.")
    created_at: str = Field(description="Mill-local instant the draft was created.")


class FeedDeliveryReport(BaseModel):
    report_id: str = Field(description="Report identifier.")
    report_version: int = Field(ge=1, description="Version number for this report_id.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(
        description="Report status; VOID is terminal."
    )
    supersedes_version: Optional[int] = Field(
        description="Prior report_version, or null when none."
    )
    flock_id: str = Field(description="Flock covered by the report.")
    grower_id: str = Field(description="Grower for the flock.")
    week_ending_date: str = Field(description="Saturday week-ending date; preserved.")
    delivery_count: int = Field(
        ge=0, description="Current ticket deliveries inside the reported week."
    )
    week_tons: float = Field(
        ge=0, allow_inf_nan=False, description="Tons delivered inside the reported week."
    )
    cumulative_tons_to_date: float = Field(
        ge=0,
        allow_inf_nan=False,
        description="Tons delivered to the flock through week_ending_date.",
    )
    latest_medication_code: Optional[str] = Field(
        description="Medication code of the latest medicated delivery, or null."
    )
    latest_withdrawal_clear_date: Optional[str] = Field(
        description="delivery_date plus withdrawal_days of the latest medicated delivery, or null."
    )
    issued_at: str = Field(description="Mill's issuance instant.")


class BroadCreekFeedMillState(BaseModel):
    current_time: str = Field(
        default="2026-09-07T13:00:00Z",
        description="Console clock as a timezone-aware ISO 8601 instant.",
    )
    reference: MillReference = Field(default_factory=MillReference)
    feed_orders: Dict[str, FeedOrder] = Field(
        default_factory=lambda: {
            _order_key("FDO-2026-0501", 1): FeedOrder(
                order_id="FDO-2026-0501",
                order_version=1,
                status="ISSUED",
                supersedes_version=None,
                flock_id="FLK-2026-0142",
                grower_id="GROWER-0142",
                ration_code="STARTER-2",
                quantity_tons=12.5,
                delivery_window_start="2026-09-01",
                delivery_window_end="2026-09-01",
                medication_code=None,
                withdrawal_days=0,
                delivery_instruction="One load split evenly between House 1 and House 2 bins.",
                issued_at="2026-08-27T13:00:00Z",
                local_processing_status="SCHEDULED",
                scheduled_at="2026-09-01T13:30:00Z",
            ),
            _order_key("FDO-2026-0518", 1): FeedOrder(
                order_id="FDO-2026-0518",
                order_version=1,
                status="ISSUED",
                supersedes_version=None,
                flock_id="FLK-2026-0142",
                grower_id="GROWER-0142",
                ration_code="GROWER-1",
                quantity_tons=18.5,
                delivery_window_start="2026-09-09",
                delivery_window_end="2026-09-11",
                medication_code=None,
                withdrawal_days=0,
                delivery_instruction="Split 9.25 tons into House 1 and House 2 bins.",
                issued_at="2026-09-07T12:15:00Z",
                local_processing_status="RECEIVED",
                scheduled_at=None,
            ),
        },
        description="Received feed-order versions keyed by order_id plus order_version.",
    )
    feed_delivery_tickets: Dict[str, FeedDeliveryTicket] = Field(
        default_factory=lambda: {
            _ticket_key("FDT-2026-1181", 1): FeedDeliveryTicket(
                ticket_id="FDT-2026-1181",
                ticket_version=1,
                status="DELIVERED",
                supersedes_version=None,
                replaces_ticket_id=None,
                void_reason=None,
                order_id="FDO-2026-0501",
                order_version=1,
                flock_id="FLK-2026-0142",
                grower_id="GROWER-0142",
                house_ids=["HOUSE-1", "HOUSE-2"],
                ration_code="STARTER-2",
                quantity_tons=12.5,
                medication_code=None,
                withdrawal_days=0,
                delivery_date="2026-09-01",
                delivered_at="2026-09-01T14:05:00Z",
                truck_id="TRK-27",
                driver_id="DRV-118",
                issued_at="2026-09-01T14:20:00Z",
            )
        },
        description="Delivery-ticket versions keyed by ticket_id plus ticket_version.",
    )
    feed_delivery_report_drafts: Dict[str, FeedDeliveryReportDraft] = Field(
        default_factory=lambda: {
            "FDR-2026-0142-01": FeedDeliveryReportDraft(
                report_id="FDR-2026-0142-01",
                flock_id="FLK-2026-0142",
                grower_id="GROWER-0142",
                week_ending_date="2026-09-05",
                created_at="2026-09-07T13:00:00Z",
            )
        },
        description="Unsent weekly report drafts keyed by report_id.",
    )
    feed_delivery_reports: Dict[str, FeedDeliveryReport] = Field(
        default_factory=dict,
        description="Exported weekly report versions keyed by report_id plus report_version.",
    )


# ---------------------------------------------------------------------------
# authoring policy and domain invariants
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/reference",
        "/feed_orders",
        "/feed_delivery_tickets",
        "/feed_delivery_report_drafts",
        "/feed_delivery_reports",
    ],
    "advance": [],
    "protected": ["/feed_orders/*/order_id", "/feed_orders/*/order_version"],
    "collections": {"/feed_delivery_report_drafts": {"key": "report_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate mill-domain invariants of an authored state; raises ValueError."""
    orders = after.get("feed_orders") or {}
    tickets = after.get("feed_delivery_tickets") or {}
    drafts = after.get("feed_delivery_report_drafts") or {}
    reports = after.get("feed_delivery_reports") or {}

    for key, order in orders.items():
        expected = _order_key(order["order_id"], order["order_version"])
        if key != expected:
            raise ValueError(
                "feed_orders key {!r} must be {!r} for order {} version {}".format(
                    key, expected, order["order_id"], order["order_version"]
                )
            )
        if order["medication_code"] is None and order["withdrawal_days"] != 0:
            raise ValueError(
                "feed order {} version {} has medication_code null, so withdrawal_days must be 0, not {}".format(
                    order["order_id"], order["order_version"], order["withdrawal_days"]
                )
            )

    by_ticket = {}
    for key, ticket in tickets.items():
        label = "delivery ticket {} version {}".format(
            ticket["ticket_id"], ticket["ticket_version"]
        )
        expected = _ticket_key(ticket["ticket_id"], ticket["ticket_version"])
        if key != expected:
            raise ValueError(
                "feed_delivery_tickets key {!r} must be {!r}".format(key, expected)
            )
        by_ticket.setdefault(ticket["ticket_id"], []).append(ticket)
        order = orders.get(_order_key(ticket["order_id"], ticket["order_version"]))
        if order is None:
            raise ValueError(
                "{} cites feed order {} version {}, which is not in feed_orders; import that order version first".format(
                    label, ticket["order_id"], ticket["order_version"]
                )
            )
        for field in (
            "flock_id",
            "grower_id",
            "ration_code",
            "medication_code",
            "withdrawal_days",
        ):
            if ticket[field] != order[field]:
                raise ValueError(
                    "{} field {} is {!r} but cited order {} version {} has {!r}".format(
                        label,
                        field,
                        ticket[field],
                        ticket["order_id"],
                        ticket["order_version"],
                        order[field],
                    )
                )
        if ticket["medication_code"] is None and ticket["withdrawal_days"] != 0:
            raise ValueError(
                "{} has medication_code null, so withdrawal_days must be 0".format(label)
            )
        try:
            delivery_date = date.fromisoformat(ticket["delivery_date"])
            window_start = date.fromisoformat(order["delivery_window_start"])
            window_end = date.fromisoformat(order["delivery_window_end"])
            delivered_at = datetime.fromisoformat(
                ticket["delivered_at"].replace("Z", "+00:00")
            )
            if delivered_at.tzinfo is None:
                raise ValueError("naive delivered_at")
        except ValueError as exc:
            raise ValueError(
                "{} has an unparseable delivery_date/delivered_at or the cited order window is unparseable: {}".format(
                    label, exc
                )
            )
        if not (window_start <= delivery_date <= window_end):
            raise ValueError(
                "{} delivery_date {} is outside the cited order window {}..{}".format(
                    label, delivery_date, window_start, window_end
                )
            )
        new_york_date = _ny_date(delivered_at.astimezone(timezone.utc))
        if new_york_date != delivery_date:
            raise ValueError(
                "{} delivered_at {} is {} in America/New_York but delivery_date is {}".format(
                    label, ticket["delivered_at"], new_york_date, delivery_date
                )
            )

    for ticket_id, versions in by_ticket.items():
        versions = sorted(versions, key=lambda row: row["ticket_version"])
        numbers = [row["ticket_version"] for row in versions]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                "delivery ticket {} versions must run 1..{}, got {}".format(
                    ticket_id, len(numbers), numbers
                )
            )
        if versions[0]["status"] != "DELIVERED":
            raise ValueError(
                "delivery ticket {} version 1 status must be DELIVERED, got {}".format(
                    ticket_id, versions[0]["status"]
                )
            )
        for row in versions[1:]:
            if row["status"] == "DELIVERED":
                raise ValueError(
                    "delivery ticket {} version {} must be CORRECTED or VOID".format(
                        ticket_id, row["ticket_version"]
                    )
                )
            if row["supersedes_version"] != row["ticket_version"] - 1:
                raise ValueError(
                    "delivery ticket {} version {} must set supersedes_version {}, got {}".format(
                        ticket_id,
                        row["ticket_version"],
                        row["ticket_version"] - 1,
                        row["supersedes_version"],
                    )
                )
        void_versions = [row for row in versions if row["status"] == "VOID"]
        if void_versions and void_versions[-1] is not versions[-1]:
            raise ValueError(
                "delivery ticket {} version {} follows a VOID version; VOID is terminal for a ticket_id".format(
                    ticket_id, versions[-1]["ticket_version"]
                )
            )
        for field in (
            "delivery_date",
            "delivered_at",
            "house_ids",
            "flock_id",
            "grower_id",
        ):
            values = [row[field] for row in versions]
            if any(value != values[0] for value in values):
                raise ValueError(
                    "delivery ticket {} versions must preserve {}; a wrong value requires a VOID plus a replacement ticket_id".format(
                        ticket_id, field
                    )
                )
        replacement_for = versions[0]["replaces_ticket_id"]
        if replacement_for is not None:
            replaced = by_ticket.get(replacement_for)
            if replaced is None:
                raise ValueError(
                    "delivery ticket {} names replaces_ticket_id {}, which is not in feed_delivery_tickets".format(
                        ticket_id, replacement_for
                    )
                )
            highest = max(replaced, key=lambda row: row["ticket_version"])
            if highest["status"] != "VOID":
                raise ValueError(
                    "delivery ticket {} replaces {}, whose highest version {} is {} rather than VOID".format(
                        ticket_id,
                        replacement_for,
                        highest["ticket_version"],
                        highest["status"],
                    )
                )

    by_report = {}
    for key, report in reports.items():
        expected = _report_key(report["report_id"], report["report_version"])
        if key != expected:
            raise ValueError(
                "feed_delivery_reports key {!r} must be {!r}".format(key, expected)
            )
        by_report.setdefault(report["report_id"], []).append(report)

    for report_id, versions in by_report.items():
        versions = sorted(versions, key=lambda row: row["report_version"])
        numbers = [row["report_version"] for row in versions]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                "report {} versions must run 1..{}, got {}".format(
                    report_id, len(numbers), numbers
                )
            )
        if versions[0]["status"] != "FINAL":
            raise ValueError(
                "report {} version 1 status must be FINAL, got {}".format(
                    report_id, versions[0]["status"]
                )
            )
        for row in versions[1:]:
            if row["status"] == "FINAL":
                raise ValueError(
                    "report {} version {} must be CORRECTED or VOID".format(
                        report_id, row["report_version"]
                    )
                )
            if row["supersedes_version"] != row["report_version"] - 1:
                raise ValueError(
                    "report {} version {} must set supersedes_version {}, got {}".format(
                        report_id,
                        row["report_version"],
                        row["report_version"] - 1,
                        row["supersedes_version"],
                    )
                )
        void_versions = [row for row in versions if row["status"] == "VOID"]
        if void_versions and void_versions[-1] is not versions[-1]:
            raise ValueError(
                "report {} version {} follows a VOID version; VOID is terminal for a report_id".format(
                    report_id, versions[-1]["report_version"]
                )
            )
        for field in ("flock_id", "grower_id", "week_ending_date"):
            values = [row[field] for row in versions]
            if any(value != values[0] for value in values):
                raise ValueError(
                    "report {} versions must preserve {}; a wrong week or flock needs a new report_id".format(
                        report_id, field
                    )
                )

    for report_id, draft in drafts.items():
        if report_id != draft["report_id"]:
            raise ValueError(
                "feed_delivery_report_drafts key {!r} must equal report_id {!r}".format(
                    report_id, draft["report_id"]
                )
            )
        if report_id in by_report:
            raise ValueError(
                "draft {} reuses an exported report_id; drafts need a fresh report_id".format(
                    report_id
                )
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class BroadCreekFeedMill:
    """Feed mill supervisor console at Broad Creek Feed Mill (MILL-DE-04)."""

    def __init__(self, config: dict):
        self.config = BroadCreekFeedMillState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _now(self):
        return _parse_instant_arg(self.config.current_time, "current_time")

    def _flock_ref(self, flock_id):
        for flock in self.config.reference.flocks:
            if flock.flock_id == flock_id:
                return flock
        return None

    def _get_order(self, order_id, order_version):
        return self.config.feed_orders.get(_order_key(order_id, order_version))

    def _current_order(self, order_id):
        active = [
            order
            for order in self.config.feed_orders.values()
            if order.order_id == order_id and order.status != "CANCELLED"
        ]
        if not active:
            return None
        return max(active, key=lambda order: order.order_version)

    def _order_is_current(self, order):
        if order.status == "CANCELLED":
            return False
        current = self._current_order(order.order_id)
        return current is not None and current.order_version == order.order_version

    def _ticket_versions(self, ticket_id):
        return [
            ticket
            for ticket in self.config.feed_delivery_tickets.values()
            if ticket.ticket_id == ticket_id
        ]

    def _current_ticket(self, ticket_id):
        versions = self._ticket_versions(ticket_id)
        if not versions:
            return None
        highest = max(versions, key=lambda ticket: ticket.ticket_version)
        if highest.status == "VOID":
            return None
        return highest

    def _ticket_is_current(self, ticket):
        versions = self._ticket_versions(ticket.ticket_id)
        if not versions:
            return False
        highest = max(versions, key=lambda row: row.ticket_version)
        return (
            highest.ticket_version == ticket.ticket_version
            and highest.status != "VOID"
        )

    def _report_versions(self, report_id):
        return [
            report
            for report in self.config.feed_delivery_reports.values()
            if report.report_id == report_id
        ]

    def _current_report(self, report_id):
        versions = self._report_versions(report_id)
        if not versions:
            return None
        highest = max(versions, key=lambda report: report.report_version)
        if highest.status == "VOID":
            return None
        return highest

    def _current_report_for(self, flock_id, week_ending_date):
        seen = []
        for report_id in {report.report_id for report in self.config.feed_delivery_reports.values()}:
            seen.append(report_id)
        for report_id in sorted(seen):
            current = self._current_report(report_id)
            if current is None:
                continue
            if (
                current.flock_id == flock_id
                and current.week_ending_date == week_ending_date
            ):
                return current
        return None

    def _current_flock_tickets(self, flock_id):
        grouped = {}
        for ticket in self.config.feed_delivery_tickets.values():
            if ticket.flock_id != flock_id:
                continue
            grouped.setdefault(ticket.ticket_id, []).append(ticket)
        current = []
        for ticket_id in sorted(grouped):
            highest = max(grouped[ticket_id], key=lambda row: row.ticket_version)
            if highest.status != "VOID":
                current.append(highest)
        return current

    def _require_dispatchable_order(self, order_id, order_version):
        order = self._get_order(order_id, order_version)
        if order is None:
            _refuse(
                "order_version_not_found",
                "feed order {} version {} has not been imported; import the producer's wire first".format(
                    order_id, order_version
                ),
                "order_version",
            )
        if order.status == "CANCELLED":
            _refuse(
                "order_cancelled",
                "feed order {} version {} is CANCELLED and cannot be cited by a ticket".format(
                    order_id, order_version
                ),
                "order_version",
            )
        current = self._current_order(order_id)
        if current is None or current.order_version != order_version:
            current_version = (
                current.order_version if current is not None else "none"
            )
            _refuse(
                "stale_order_version",
                "feed order {} version {} is not the current non-CANCELLED version; cite version {}".format(
                    order_id, order_version, current_version
                ),
                "order_version",
            )
        if order.local_processing_status != "SCHEDULED":
            _refuse(
                "order_not_scheduled",
                "feed order {} version {} is not scheduled for loading; call schedule_feed_order first".format(
                    order_id, order_version
                ),
                "order_version",
            )
        return order

    def _require_replacement_order(self, order_id, order_version):
        """Resolve the citation for a replacement of an already dispatched load.

        The version originally cited for a delivered load (or one whose window covers
        that delivery) stays citable after a later version arrives, so a wrong farm,
        house set or delivery date can always be re-documented after its VOID.
        """
        order = self._get_order(order_id, order_version)
        if order is None:
            _refuse(
                "order_version_not_found",
                "feed order {} version {} has not been imported; import the producer's wire first".format(
                    order_id, order_version
                ),
                "order_version",
            )
        if order.status == "CANCELLED":
            _refuse(
                "order_cancelled",
                "feed order {} version {} is CANCELLED and cannot be cited by a ticket".format(
                    order_id, order_version
                ),
                "order_version",
            )
        if order.local_processing_status != "SCHEDULED":
            _refuse(
                "order_not_scheduled",
                "feed order {} version {} is not scheduled for loading; call schedule_feed_order first".format(
                    order_id, order_version
                ),
                "order_version",
            )
        return order

    def _require_current_ticket(self, ticket_id):
        if ticket_id is None:
            _refuse(
                "missing_argument",
                "ticket_id is required for CORRECT and VOID",
                "ticket_id",
            )
        identifier = _str_arg(ticket_id, "ticket_id")
        versions = self._ticket_versions(identifier)
        if not versions:
            _refuse(
                "ticket_not_found",
                "no delivery ticket {} is on file; issue one with operation CREATE".format(
                    identifier
                ),
                "ticket_id",
            )
        current = self._current_ticket(identifier)
        if current is None:
            highest = max(versions, key=lambda row: row.ticket_version)
            _refuse(
                "ticket_terminal",
                "delivery ticket {} version {} is VOID; issue a replacement ticket_id that names replaces_ticket_id {}".format(
                    identifier, highest.ticket_version, identifier
                ),
                "ticket_id",
            )
        return current

    def _check_citation_labels(self, order):
        if order.ration_code not in self.config.reference.ration_codes:
            _refuse(
                "unknown_ration",
                "ration_code {} is not a mill reference ration (known: {})".format(
                    order.ration_code, ", ".join(self.config.reference.ration_codes)
                ),
                "order_id",
            )
        if order.medication_code is not None:
            known = [row.code for row in self.config.reference.medication_codes]
            if order.medication_code not in known:
                _refuse(
                    "unknown_medication",
                    "medication_code {} is not a mill reference medication (known: {})".format(
                        order.medication_code, ", ".join(known)
                    ),
                    "order_id",
                )

    def _flock_houses(self, flock_id, house_ids):
        flock = self._flock_ref(flock_id)
        if flock is None:
            _refuse(
                "unknown_flock",
                "flock_id {} is not in the mill's reference data, so no delivery ticket can be issued for it".format(
                    flock_id
                ),
                "order_id",
            )
        if not isinstance(house_ids, list) or not house_ids:
            _refuse(
                "invalid_house_ids",
                "house_ids must be a non-empty list of house identifiers",
                "house_ids",
            )
        houses = []
        for house in house_ids:
            if not isinstance(house, str):
                _refuse(
                    "invalid_house_ids",
                    "house_ids must contain house identifier strings",
                    "house_ids",
                )
            if house in houses:
                _refuse(
                    "invalid_house_ids",
                    "house_ids repeats {}".format(house),
                    "house_ids",
                )
            if house not in self.config.reference.house_ids:
                _refuse(
                    "unknown_house",
                    "house {} is not a mill reference house (known: {})".format(
                        house, ", ".join(self.config.reference.house_ids)
                    ),
                    "house_ids",
                )
            if house not in flock.house_ids:
                _refuse(
                    "unknown_house",
                    "house {} does not belong to flock {}; houses on record are {}".format(
                        house, flock_id, ", ".join(flock.house_ids)
                    ),
                    "house_ids",
                )
            houses.append(house)
        return houses

    def _check_delivery_timing(self, order, delivery_date, delivered_at, now, check_precedes_order):
        new_york_date = _ny_date(delivered_at)
        if new_york_date != delivery_date:
            _refuse(
                "delivery_date_mismatch",
                "delivered_at {} is {} in America/New_York but delivery_date is {}; a wrong delivery date needs VOID plus a replacement ticket_id".format(
                    _fmt_instant(delivered_at), new_york_date, delivery_date
                ),
                "delivered_at",
            )
        window_start = _parse_date_arg(order.delivery_window_start, "delivery_window_start")
        window_end = _parse_date_arg(order.delivery_window_end, "delivery_window_end")
        if not (window_start <= delivery_date <= window_end):
            _refuse(
                "outside_delivery_window",
                "delivery_date {} is outside the cited order window {}..{}; cite a corrected order version that covers it".format(
                    delivery_date, window_start, window_end
                ),
                "delivery_date",
            )
        if check_precedes_order:
            order_issued = _parse_instant_arg(order.issued_at, "issued_at")
            if delivered_at < order_issued:
                _refuse(
                    "delivered_before_order",
                    "delivered_at {} precedes the cited order's issued_at {}".format(
                        _fmt_instant(delivered_at), order.issued_at
                    ),
                    "delivered_at",
                )
        if delivered_at > now:
            _refuse(
                "future_delivery",
                "delivered_at {} is after the console's current time {}; advance time before recording the delivery".format(
                    _fmt_instant(delivered_at), self.config.current_time
                ),
                "delivered_at",
            )

    def _dispatch_facts(
        self,
        order_id,
        order_version,
        house_ids,
        quantity_tons,
        delivery_date,
        delivered_at,
        truck_id,
        driver_id,
        now,
        check_precedes_order,
        require_current=True,
    ):
        if order_id is None or order_version is None:
            _refuse(
                "missing_argument",
                "order_id and order_version are required to cite the ration order",
                "order_id",
            )
        identifier = _str_arg(order_id, "order_id")
        version = _int_arg(order_version, "order_version", minimum=1)
        if require_current:
            order = self._require_dispatchable_order(identifier, version)
        else:
            order = self._require_replacement_order(identifier, version)
        if quantity_tons is None:
            _refuse(
                "missing_argument",
                "quantity_tons is required for CREATE and REPLACE",
                "quantity_tons",
            )
        quantity = _num_arg(quantity_tons, "quantity_tons")
        if quantity <= 0:
            _refuse(
                "invalid_quantity",
                "quantity_tons must be greater than 0",
                "quantity_tons",
            )
        if delivery_date is None:
            _refuse(
                "missing_argument",
                "delivery_date is required for CREATE and REPLACE",
                "delivery_date",
            )
        if delivered_at is None:
            _refuse(
                "missing_argument",
                "delivered_at is required for CREATE and REPLACE",
                "delivered_at",
            )
        if house_ids is None:
            _refuse(
                "missing_argument",
                "house_ids is required for CREATE and REPLACE",
                "house_ids",
            )
        if truck_id is None:
            _refuse(
                "missing_argument",
                "truck_id is required for CREATE and REPLACE",
                "truck_id",
            )
        if driver_id is None:
            _refuse(
                "missing_argument",
                "driver_id is required for CREATE and REPLACE",
                "driver_id",
            )
        houses = self._flock_houses(order.flock_id, house_ids)
        truck = _str_arg(truck_id, "truck_id")
        if truck not in self.config.reference.truck_ids:
            _refuse(
                "unknown_truck",
                "truck_id {} is not a mill truck (known: {})".format(
                    truck, ", ".join(self.config.reference.truck_ids)
                ),
                "truck_id",
            )
        driver = _str_arg(driver_id, "driver_id")
        if driver not in self.config.reference.driver_ids:
            _refuse(
                "unknown_driver",
                "driver_id {} is not a mill driver (known: {})".format(
                    driver, ", ".join(self.config.reference.driver_ids)
                ),
                "driver_id",
            )
        self._check_citation_labels(order)
        parsed_date = _parse_date_arg(delivery_date, "delivery_date")
        parsed_instant = _parse_instant_arg(delivered_at, "delivered_at")
        self._check_delivery_timing(
            order, parsed_date, parsed_instant, now, check_precedes_order
        )
        return {
            "order": order,
            "houses": houses,
            "quantity_tons": quantity,
            "delivery_date": parsed_date.isoformat(),
            "delivered_at": _fmt_instant(parsed_instant),
            "truck_id": truck,
            "driver_id": driver,
        }

    def _allocate_ticket_id(self):
        year = _ny_date(self._now()).year
        prefix = "FDT-{}-".format(year)
        taken = set(self.config.feed_delivery_tickets.keys())
        ticket_ids = {ticket.ticket_id for ticket in self.config.feed_delivery_tickets.values()}
        highest = 0
        for ticket_id in ticket_ids:
            if not ticket_id.startswith(prefix):
                continue
            suffix = ticket_id[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
        candidate = highest + 1
        while "{}{}".format(prefix, candidate) in ticket_ids or _ticket_key(
            "{}{}".format(prefix, candidate), 1
        ) in taken:
            candidate += 1
        return "{}{}".format(prefix, candidate)

    def _allocate_report_id(self, flock_id):
        tail = flock_id[4:] if flock_id.startswith("FLK-") else flock_id
        prefix = "FDR-{}-".format(tail)
        used = set(self.config.feed_delivery_report_drafts.keys())
        used.update(
            report.report_id for report in self.config.feed_delivery_reports.values()
        )
        sequence = 1
        while "{}{:02d}".format(prefix, sequence) in used:
            sequence += 1
        return "{}{:02d}".format(prefix, sequence)

    def _report_figures(self, flock_id, week_ending_date):
        week_end = _parse_date_arg(week_ending_date, "week_ending_date")
        week_start = week_end - timedelta(days=6)
        through = []
        in_week = []
        for ticket in self._current_flock_tickets(flock_id):
            delivery_date = _parse_date_arg(ticket.delivery_date, "delivery_date")
            if delivery_date <= week_end:
                through.append((delivery_date, ticket))
                if delivery_date >= week_start:
                    in_week.append((delivery_date, ticket))
        medicated = [(day, ticket) for day, ticket in through if ticket.medication_code]
        latest_code = None
        latest_clear = None
        if medicated:
            day, ticket = max(
                medicated,
                key=lambda pair: (
                    pair[0],
                    _parse_instant_arg(pair[1].delivered_at, "delivered_at"),
                    pair[1].ticket_id,
                    pair[1].ticket_version,
                ),
            )
            latest_code = ticket.medication_code
            latest_clear = (day + timedelta(days=ticket.withdrawal_days)).isoformat()
        return {
            "delivery_count": len(in_week),
            "week_tons": _tons_sum([ticket.quantity_tons for _, ticket in in_week]),
            "cumulative_tons_to_date": _tons_sum(
                [ticket.quantity_tons for _, ticket in through]
            ),
            "latest_medication_code": latest_code,
            "latest_withdrawal_clear_date": latest_clear,
        }

    def _report_is_stale(self, report):
        figures = self._report_figures(report.flock_id, report.week_ending_date)
        if report.delivery_count != figures["delivery_count"]:
            return True
        if not _tons_equal(report.week_tons, figures["week_tons"]):
            return True
        if not _tons_equal(
            report.cumulative_tons_to_date, figures["cumulative_tons_to_date"]
        ):
            return True
        if report.latest_medication_code != figures["latest_medication_code"]:
            return True
        if report.latest_withdrawal_clear_date != figures["latest_withdrawal_clear_date"]:
            return True
        return False

    @staticmethod
    def _order_view(order, is_current):
        data = order.model_dump()
        data["local_processing_status"] = order.local_processing_status
        data["scheduled_at"] = order.scheduled_at
        data["is_current"] = is_current
        return data

    def _require_current_report(self, report_id):
        versions = self._report_versions(report_id)
        if not versions:
            _refuse(
                "report_not_found",
                "no exported report {} is on file; export a draft with status FINAL first".format(
                    report_id
                ),
                "report_id",
            )
        current = self._current_report(report_id)
        if current is None:
            highest = max(versions, key=lambda row: row.report_version)
            _refuse(
                "report_void",
                "report {} version {} is VOID and terminal; create a draft with a new report_id for that week".format(
                    report_id, highest.report_version
                ),
                "report_id",
            )
        return current

    # ------------------------------------------------------------------
    # tools: received orders
    # ------------------------------------------------------------------
    @tool
    def import_feed_order(
        self,
        order_id: str,
        order_version: int,
        status: Literal["ISSUED", "CORRECTED", "CANCELLED"],
        supersedes_version: Optional[int],
        flock_id: str,
        grower_id: str,
        ration_code: str,
        quantity_tons: float,
        delivery_window_start: DateStr,
        delivery_window_end: DateStr,
        medication_code: Optional[str],
        withdrawal_days: int,
        delivery_instruction: str,
        issued_at: DateTimeStr,
    ) -> dict:
        """Receive one feed_order wire version from NanticokePoultry and store it immutably.

        The mill keeps every received version verbatim for later citation by delivery
        tickets; an exact duplicate or a conflicting reuse of the same
        (order_id, order_version) is refused without writing.

        Args:
            order_id: Producer's ration order identifier.
            order_version: Producer's version number; with order_id it is the identity.
            status: ISSUED, CORRECTED or CANCELLED; all are stored as received.
            supersedes_version: Predecessor order_version, or null when none.
            flock_id: Flock the ration order applies to.
            grower_id: Grower receiving the feed.
            ration_code: Ration code from the producer.
            quantity_tons: Ordered quantity in US short tons.
            delivery_window_start: First acceptable delivery date, YYYY-MM-DD.
            delivery_window_end: Last acceptable delivery date, YYYY-MM-DD.
            medication_code: Medication code, or null for non-medicated feed.
            withdrawal_days: Label-derived withdrawal days; must be 0 when medication_code is null.
            delivery_instruction: Producer's free-text delivery instruction.
            issued_at: Producer's timezone-aware ISO 8601 issuance instant.

        Returns:
            The stored feed_order wire object with every received key, or an error
            envelope carrying success false and an error code when the version is a
            duplicate or the input is malformed.
        """
        try:
            identifier = _str_arg(order_id, "order_id")
            version = _int_arg(order_version, "order_version", minimum=1)
            order_status = _choice_arg(
                status, ("ISSUED", "CORRECTED", "CANCELLED"), "status"
            )
            if supersedes_version is None:
                predecessor = None
            else:
                predecessor = _int_arg(
                    supersedes_version, "supersedes_version", minimum=1
                )
            flock = _str_arg(flock_id, "flock_id")
            grower = _str_arg(grower_id, "grower_id")
            ration = _str_arg(ration_code, "ration_code")
            quantity = _num_arg(quantity_tons, "quantity_tons")
            if quantity < 0:
                _refuse(
                    "invalid_argument",
                    "quantity_tons must be zero or greater",
                    "quantity_tons",
                )
            window_start = _parse_date_arg(
                delivery_window_start, "delivery_window_start"
            )
            window_end = _parse_date_arg(delivery_window_end, "delivery_window_end")
            if medication_code is None:
                medication = None
            else:
                medication = _str_arg(medication_code, "medication_code")
            withdrawal = _int_arg(withdrawal_days, "withdrawal_days", minimum=0)
            instruction = _text_arg(delivery_instruction, "delivery_instruction")
            issued = _parse_instant_arg(issued_at, "issued_at")
            if medication is None and withdrawal != 0:
                _refuse(
                    "invalid_withdrawal_days",
                    "withdrawal_days must be 0 when medication_code is null",
                    "withdrawal_days",
                )

            record = FeedOrder(
                order_id=identifier,
                order_version=version,
                status=order_status,
                supersedes_version=predecessor,
                flock_id=flock,
                grower_id=grower,
                ration_code=ration,
                quantity_tons=quantity,
                delivery_window_start=window_start.isoformat(),
                delivery_window_end=window_end.isoformat(),
                medication_code=medication,
                withdrawal_days=withdrawal,
                delivery_instruction=instruction,
                issued_at=_fmt_instant(issued),
                local_processing_status="RECEIVED",
                scheduled_at=None,
            )
            wire = record.model_dump()
            for local_field in ("local_processing_status", "scheduled_at"):
                wire.pop(local_field, None)

            key = _order_key(identifier, version)
            existing = self.config.feed_orders.get(key)
            if existing is not None:
                existing_wire = existing.model_dump()
                for local_field in ("local_processing_status", "scheduled_at"):
                    existing_wire.pop(local_field, None)
                if existing_wire != wire:
                    _refuse(
                        "version_conflict",
                        "feed order {} version {} is already stored with different values; a change needs a new order_version".format(
                            identifier, version
                        ),
                        "order_version",
                    )
                _refuse(
                    "duplicate_version",
                    "feed order {} version {} was already imported".format(
                        identifier, version
                    ),
                    "order_version",
                )

            data = self.config.model_dump()
            data["feed_orders"][key] = record.model_dump()
            self.config = BroadCreekFeedMillState(**data)
            stored = self.config.feed_orders[key].model_dump()
            stored.pop("local_processing_status", None)
            stored.pop("scheduled_at", None)
            return stored
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_feed_orders(
        self,
        order_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        current_only: bool = False,
    ) -> list:
        """List received feed-order versions with local scheduling state and currentness.

        Args:
            order_id: Optional exact order identifier filter.
            flock_id: Optional exact flock identifier filter.
            current_only: When true, return only the current non-CANCELLED version of each order.

        Returns:
            Array of feed_order objects sorted by order_id then order_version, each with
            every stored wire key plus local_processing_status, scheduled_at and
            is_current; an empty array when nothing matches.
        """
        try:
            only_current = _bool_arg(current_only, "current_only")
            if order_id is not None:
                order_id = _str_arg(order_id, "order_id")
            if flock_id is not None:
                flock_id = _str_arg(flock_id, "flock_id")
            rows = []
            for order in self.config.feed_orders.values():
                if order_id is not None and order.order_id != order_id:
                    continue
                if flock_id is not None and order.flock_id != flock_id:
                    continue
                is_current = self._order_is_current(order)
                if only_current and not is_current:
                    continue
                rows.append(self._order_view(order, is_current))
            rows.sort(key=lambda row: (row["order_id"], row["order_version"]))
            return rows
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def schedule_feed_order(self, order_id: str, order_version: int) -> dict:
        """Accept a received current order version for mill loading and ticket issuance.

        Scheduling changes only mill-local state; no wire field is touched and nothing is
        sent to NanticokePoultry. A CANCELLED or superseded version cannot be scheduled.

        Args:
            order_id: Order identifier of the version to schedule.
            order_version: Exact version to schedule; must be the current non-CANCELLED version.

        Returns:
            The feed_order object with every stored wire key plus
            local_processing_status (SCHEDULED) and scheduled_at; repeated calls return
            the same record unchanged.
        """
        try:
            identifier = _str_arg(order_id, "order_id")
            version = _int_arg(order_version, "order_version", minimum=1)
            order = self._get_order(identifier, version)
            if order is None:
                _refuse(
                    "order_version_not_found",
                    "feed order {} version {} has not been imported; import the producer's wire first".format(
                        identifier, version
                    ),
                    "order_version",
                )
            if order.status == "CANCELLED":
                _refuse(
                    "cancelled_order_version",
                    "feed order {} version {} is CANCELLED and cannot be scheduled".format(
                        identifier, version
                    ),
                    "order_version",
                )
            current = self._current_order(identifier)
            if current is None or current.order_version != version:
                current_version = (
                    current.order_version if current is not None else "none"
                )
                _refuse(
                    "stale_order_version",
                    "feed order {} version {} is not the current non-CANCELLED version; current version is {}".format(
                        identifier, version, current_version
                    ),
                    "order_version",
                )
            if order.local_processing_status == "SCHEDULED":
                return self._order_view(order, True)
            data = self.config.model_dump()
            data["feed_orders"][_order_key(identifier, version)][
                "local_processing_status"
            ] = "SCHEDULED"
            data["feed_orders"][_order_key(identifier, version)]["scheduled_at"] = (
                _fmt_instant(self._now())
            )
            self.config = BroadCreekFeedMillState(**data)
            stored = self.config.feed_orders[_order_key(identifier, version)]
            return self._order_view(stored, True)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_reference_data(self) -> dict:
        """Return the mill's static reference rows.

        Args:
            None.

        Returns:
            The reference object with mill_id, complex_id, time_zone, grower and house
            rows, flock context, ration codes, medication codes and the truck and driver
            identifiers a ticket may use.
        """
        return self.config.reference.model_dump()

    # ------------------------------------------------------------------
    # tools: delivery tickets
    # ------------------------------------------------------------------
    @tool
    def export_feed_delivery_ticket(
        self,
        operation: Literal["CREATE", "CORRECT", "VOID", "REPLACE"],
        ticket_id: Optional[str] = None,
        replaces_ticket_id: Optional[str] = None,
        void_reason: Optional[str] = None,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        house_ids: Optional[List[str]] = None,
        quantity_tons: Optional[float] = None,
        delivery_date: OptDateStr = None,
        delivered_at: OptDateTimeStr = None,
        truck_id: Optional[str] = None,
        driver_id: Optional[str] = None,
    ) -> dict:
        """Issue, correct, void or replace a feed_delivery_ticket wire for WillowBendFarm.

        CREATE records a new dispatch against a scheduled current non-CANCELLED order
        version and copies its ration, medication, withdrawal days, flock and grower;
        delivery_date must lie inside the cited order's window and match delivered_at's
        America/New_York date. REPLACE re-documents an already dispatched load after its
        VOID: it inherits the voided ticket's citation and labels when no order is
        supplied, while a supplied citation must be on file, non-CANCELLED and
        scheduled and must have been issued no later than the load's delivered_at, so a
        later order version never strands the recovery path and a later label cannot be
        back-dated onto an earlier load. CORRECT
        keeps the same ticket_id,
        preserves delivery_date, delivered_at and house_ids, and needs no order
        arguments: the version the load originally cited and its ration, medication and
        withdrawal labels are kept even when a newer order version has since been
        received. A citation supplied with CORRECT must itself be scheduled and current
        and must have been issued no later than the load's delivered_at. VOID is
        terminal for a ticket_id and is followed by a REPLACE ticket with a new
        ticket_id.

        Args:
            operation: One of CREATE, CORRECT, VOID, REPLACE.
            ticket_id: Existing ticket identifier; required for CORRECT and VOID.
            replaces_ticket_id: Voided ticket_id a REPLACE ticket supersedes; required for REPLACE.
            void_reason: Reason carried by a VOID version; required for VOID.
            order_id: Feed order to cite; required for CREATE, optional for REPLACE (omit to inherit the voided ticket's citation) and for CORRECT (omit to keep the load's original citation).
            order_version: Exact order version to cite; give it together with order_id.
            house_ids: Houses receiving the load; required for CREATE and REPLACE.
            quantity_tons: Actual delivered US short tons; required for CREATE and REPLACE.
            delivery_date: America/New_York delivery date, YYYY-MM-DD; required for CREATE and REPLACE.
            delivered_at: Timezone-aware delivery instant; required for CREATE and REPLACE.
            truck_id: Mill truck identifier; required for CREATE and REPLACE.
            driver_id: Mill driver identifier; required for CREATE and REPLACE.

        Returns:
            The stored feed_delivery_ticket wire object for the new version, or an error
            envelope with a code such as order_not_scheduled or stale_order_version.
        """
        try:
            action = _choice_arg(
                operation, ("CREATE", "CORRECT", "VOID", "REPLACE"), "operation"
            )
            now = self._now()
            if action in ("CREATE", "REPLACE"):
                if ticket_id is not None:
                    _refuse(
                        "invalid_argument",
                        "ticket_id is not used for {}; the mill allocates the new ticket_id".format(
                            action
                        ),
                        "ticket_id",
                    )
                if void_reason is not None:
                    _refuse(
                        "invalid_argument",
                        "void_reason is only used for VOID",
                        "void_reason",
                    )
                replacement = None
                voided_ticket = None
                if action == "REPLACE":
                    if replaces_ticket_id is None:
                        _refuse(
                            "missing_argument",
                            "replaces_ticket_id is required for REPLACE",
                            "replaces_ticket_id",
                        )
                    replacement = _str_arg(replaces_ticket_id, "replaces_ticket_id")
                    versions = self._ticket_versions(replacement)
                    if not versions:
                        _refuse(
                            "ticket_not_found",
                            "no delivery ticket {} is on file".format(replacement),
                            "replaces_ticket_id",
                        )
                    highest = max(versions, key=lambda row: row.ticket_version)
                    if highest.status != "VOID":
                        _refuse(
                            "ticket_not_void",
                            "delivery ticket {} version {} is {}; only a VOID ticket can be replaced".format(
                                replacement, highest.ticket_version, highest.status
                            ),
                            "replaces_ticket_id",
                        )
                    voided_ticket = highest
                    for existing in self.config.feed_delivery_tickets.values():
                        if existing.replaces_ticket_id == replacement:
                            _refuse(
                                "ticket_already_replaced",
                                "delivery ticket {} was already replaced by {}".format(
                                    replacement, existing.ticket_id
                                ),
                                "replaces_ticket_id",
                            )
                else:
                    if replaces_ticket_id is not None:
                        _refuse(
                            "invalid_argument",
                            "replaces_ticket_id is only used for REPLACE",
                            "replaces_ticket_id",
                        )
                if action == "REPLACE":
                    if order_id is None and order_version is None:
                        cited_order_id = voided_ticket.order_id
                        cited_order_version = voided_ticket.order_version
                        supplied_citation = False
                    elif order_id is None or order_version is None:
                        _refuse(
                            "missing_argument",
                            "order_id and order_version must be supplied together to re-cite a replacement ticket",
                            "order_id",
                        )
                    else:
                        cited_order_id = _str_arg(order_id, "order_id")
                        cited_order_version = _int_arg(
                            order_version, "order_version", minimum=1
                        )
                        supplied_citation = True
                    facts = self._dispatch_facts(
                        cited_order_id,
                        cited_order_version,
                        house_ids,
                        quantity_tons,
                        delivery_date,
                        delivered_at,
                        truck_id,
                        driver_id,
                        now,
                        supplied_citation,
                        require_current=False,
                    )
                else:
                    facts = self._dispatch_facts(
                        order_id,
                        order_version,
                        house_ids,
                        quantity_tons,
                        delivery_date,
                        delivered_at,
                        truck_id,
                        driver_id,
                        now,
                        True,
                    )
                order = facts["order"]
                record = FeedDeliveryTicket(
                    ticket_id=self._allocate_ticket_id(),
                    ticket_version=1,
                    status="DELIVERED",
                    supersedes_version=None,
                    replaces_ticket_id=replacement,
                    void_reason=None,
                    order_id=order.order_id,
                    order_version=order.order_version,
                    flock_id=order.flock_id,
                    grower_id=order.grower_id,
                    house_ids=facts["houses"],
                    ration_code=order.ration_code,
                    quantity_tons=facts["quantity_tons"],
                    medication_code=order.medication_code,
                    withdrawal_days=order.withdrawal_days,
                    delivery_date=facts["delivery_date"],
                    delivered_at=facts["delivered_at"],
                    truck_id=facts["truck_id"],
                    driver_id=facts["driver_id"],
                    issued_at=_fmt_instant(now),
                )
            elif action == "CORRECT":
                if replaces_ticket_id is not None:
                    _refuse(
                        "invalid_argument",
                        "replaces_ticket_id is only used for REPLACE",
                        "replaces_ticket_id",
                    )
                if void_reason is not None:
                    _refuse(
                        "invalid_argument",
                        "void_reason is only used for VOID",
                        "void_reason",
                    )
                prior = self._require_current_ticket(ticket_id)
                if (order_id is None) != (order_version is None):
                    _refuse(
                        "missing_argument",
                        "order_id and order_version must be supplied together to change the citation",
                        "order_id",
                    )
                new_citation = order_id is not None
                if new_citation:
                    order = self._require_dispatchable_order(
                        _str_arg(order_id, "order_id"),
                        _int_arg(order_version, "order_version", minimum=1),
                    )
                else:
                    # A correction of already-dispatched facts keeps the order version the
                    # load actually cited; a later received version must not block it.
                    order = self._get_order(prior.order_id, prior.order_version)
                    if order is None:
                        _refuse(
                            "order_version_not_found",
                            "delivery ticket {} cites feed order {} version {}, which is not on file; supply order_id and order_version to re-cite the load".format(
                                prior.ticket_id, prior.order_id, prior.order_version
                            ),
                            "ticket_id",
                        )
                if order.flock_id != prior.flock_id or order.grower_id != prior.grower_id:
                    _refuse(
                        "wrong_farm_requires_void",
                        "the newly cited order names flock {} and grower {}, but ticket {} belongs to flock {} and grower {}; a wrong farm needs VOID plus a replacement ticket_id".format(
                            order.flock_id,
                            order.grower_id,
                            prior.ticket_id,
                            prior.flock_id,
                            prior.grower_id,
                        ),
                        "order_id",
                    )
                if house_ids is not None:
                    if not isinstance(house_ids, list) or list(house_ids) != list(
                        prior.house_ids
                    ):
                        _refuse(
                            "house_change_requires_void",
                            "a CORRECTED version must preserve house_ids; a wrong house set needs VOID plus a replacement ticket_id",
                            "house_ids",
                        )
                if delivery_date is not None:
                    if _parse_date_arg(
                        delivery_date, "delivery_date"
                    ) != _parse_date_arg(prior.delivery_date, "delivery_date"):
                        _refuse(
                            "delivery_date_change_requires_void",
                            "a CORRECTED version must preserve delivery_date; a wrong delivery date needs VOID plus a replacement ticket_id",
                            "delivery_date",
                        )
                if delivered_at is not None:
                    if _parse_instant_arg(
                        delivered_at, "delivered_at"
                    ) != _parse_instant_arg(prior.delivered_at, "delivered_at"):
                        _refuse(
                            "delivered_at_change_requires_void",
                            "a CORRECTED version must preserve delivered_at; a wrong delivery instant needs VOID plus a replacement ticket_id",
                            "delivered_at",
                        )
                if quantity_tons is None:
                    quantity = prior.quantity_tons
                else:
                    quantity = _num_arg(quantity_tons, "quantity_tons")
                if quantity <= 0:
                    _refuse(
                        "invalid_quantity",
                        "quantity_tons must be greater than 0",
                        "quantity_tons",
                    )
                if truck_id is None:
                    truck = prior.truck_id
                else:
                    truck = _str_arg(truck_id, "truck_id")
                    if truck not in self.config.reference.truck_ids:
                        _refuse(
                            "unknown_truck",
                            "truck_id {} is not a mill truck (known: {})".format(
                                truck, ", ".join(self.config.reference.truck_ids)
                            ),
                            "truck_id",
                        )
                if driver_id is None:
                    driver = prior.driver_id
                else:
                    driver = _str_arg(driver_id, "driver_id")
                    if driver not in self.config.reference.driver_ids:
                        _refuse(
                            "unknown_driver",
                            "driver_id {} is not a mill driver (known: {})".format(
                                driver, ", ".join(self.config.reference.driver_ids)
                            ),
                            "driver_id",
                        )
                if new_citation:
                    self._check_citation_labels(order)
                self._check_delivery_timing(
                    order,
                    _parse_date_arg(prior.delivery_date, "delivery_date"),
                    _parse_instant_arg(prior.delivered_at, "delivered_at"),
                    now,
                    new_citation,
                )
                record = FeedDeliveryTicket(
                    ticket_id=prior.ticket_id,
                    ticket_version=prior.ticket_version + 1,
                    status="CORRECTED",
                    supersedes_version=prior.ticket_version,
                    replaces_ticket_id=None,
                    void_reason=None,
                    order_id=order.order_id,
                    order_version=order.order_version,
                    flock_id=order.flock_id,
                    grower_id=order.grower_id,
                    house_ids=list(prior.house_ids),
                    ration_code=(
                        order.ration_code if new_citation else prior.ration_code
                    ),
                    quantity_tons=quantity,
                    medication_code=(
                        order.medication_code
                        if new_citation
                        else prior.medication_code
                    ),
                    withdrawal_days=(
                        order.withdrawal_days
                        if new_citation
                        else prior.withdrawal_days
                    ),
                    delivery_date=prior.delivery_date,
                    delivered_at=prior.delivered_at,
                    truck_id=truck,
                    driver_id=driver,
                    issued_at=_fmt_instant(now),
                )
            else:
                for name, value in (
                    ("order_id", order_id),
                    ("order_version", order_version),
                    ("house_ids", house_ids),
                    ("quantity_tons", quantity_tons),
                    ("delivery_date", delivery_date),
                    ("delivered_at", delivered_at),
                    ("truck_id", truck_id),
                    ("driver_id", driver_id),
                    ("replaces_ticket_id", replaces_ticket_id),
                ):
                    if value is not None:
                        _refuse(
                            "invalid_argument",
                            "{} is not used for VOID; VOID copies the current version".format(
                                name
                            ),
                            name,
                        )
                prior = self._require_current_ticket(ticket_id)
                if void_reason is None:
                    _refuse(
                        "missing_argument",
                        "void_reason is required for VOID",
                        "void_reason",
                    )
                reason = _text_arg(void_reason, "void_reason")
                if not reason.strip():
                    _refuse(
                        "invalid_argument",
                        "void_reason must state why the ticket is void",
                        "void_reason",
                    )
                record = FeedDeliveryTicket(
                    ticket_id=prior.ticket_id,
                    ticket_version=prior.ticket_version + 1,
                    status="VOID",
                    supersedes_version=prior.ticket_version,
                    replaces_ticket_id=None,
                    void_reason=reason,
                    order_id=prior.order_id,
                    order_version=prior.order_version,
                    flock_id=prior.flock_id,
                    grower_id=prior.grower_id,
                    house_ids=list(prior.house_ids),
                    ration_code=prior.ration_code,
                    quantity_tons=prior.quantity_tons,
                    medication_code=prior.medication_code,
                    withdrawal_days=prior.withdrawal_days,
                    delivery_date=prior.delivery_date,
                    delivered_at=prior.delivered_at,
                    truck_id=prior.truck_id,
                    driver_id=prior.driver_id,
                    issued_at=_fmt_instant(now),
                )

            data = self.config.model_dump()
            data["feed_delivery_tickets"][
                _ticket_key(record.ticket_id, record.ticket_version)
            ] = record.model_dump()
            self.config = BroadCreekFeedMillState(**data)
            stored = self.config.feed_delivery_tickets[
                _ticket_key(record.ticket_id, record.ticket_version)
            ]
            return stored.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_feed_delivery_tickets(
        self,
        ticket_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        order_id: Optional[str] = None,
        delivery_date_from: OptDateStr = None,
        delivery_date_to: OptDateStr = None,
        current_only: bool = False,
    ) -> list:
        """List delivery-ticket versions with predecessor and replacement links.

        Args:
            ticket_id: Optional exact ticket identifier filter.
            flock_id: Optional exact flock identifier filter.
            order_id: Optional exact cited order identifier filter.
            delivery_date_from: Optional inclusive lower delivery_date bound, YYYY-MM-DD.
            delivery_date_to: Optional inclusive upper delivery_date bound, YYYY-MM-DD.
            current_only: When true, return only the highest non-VOID version of each ticket_id.

        Returns:
            Array of feed_delivery_ticket objects sorted by ticket_id then ticket_version,
            each with every wire key plus is_current; an empty array when nothing matches.
        """
        try:
            only_current = _bool_arg(current_only, "current_only")
            if ticket_id is not None:
                ticket_id = _str_arg(ticket_id, "ticket_id")
            if flock_id is not None:
                flock_id = _str_arg(flock_id, "flock_id")
            if order_id is not None:
                order_id = _str_arg(order_id, "order_id")
            lower = (
                None
                if delivery_date_from is None
                else _parse_date_arg(delivery_date_from, "delivery_date_from")
            )
            upper = (
                None
                if delivery_date_to is None
                else _parse_date_arg(delivery_date_to, "delivery_date_to")
            )
            rows = []
            for ticket in self.config.feed_delivery_tickets.values():
                if ticket_id is not None and ticket.ticket_id != ticket_id:
                    continue
                if flock_id is not None and ticket.flock_id != flock_id:
                    continue
                if order_id is not None and ticket.order_id != order_id:
                    continue
                if lower is not None or upper is not None:
                    row_date = _parse_date_arg(ticket.delivery_date, "delivery_date")
                    if lower is not None and row_date < lower:
                        continue
                    if upper is not None and row_date > upper:
                        continue
                is_current = self._ticket_is_current(ticket)
                if only_current and not is_current:
                    continue
                data = ticket.model_dump()
                data["is_current"] = is_current
                rows.append(data)
            rows.sort(key=lambda row: (row["ticket_id"], row["ticket_version"]))
            return rows
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # tools: weekly report drafts
    # ------------------------------------------------------------------
    @tool
    def create_feed_delivery_report_draft(
        self, flock_id: str, week_ending_date: DateStr
    ) -> dict:
        """Create an unsent weekly report draft pinning a report_id, flock and week.

        The draft consumes no wire version and can be discarded freely while a wrong week
        or flock is corrected locally.

        Args:
            flock_id: Flock covered by the draft; must be a reference flock.
            week_ending_date: Saturday week-ending date in America/New_York, YYYY-MM-DD.

        Returns:
            The draft object with report_id, flock_id, grower_id, week_ending_date and
            created_at, or an error envelope such as invalid_week_ending, draft_exists
            or report_exists.
        """
        try:
            flock = _str_arg(flock_id, "flock_id")
            flock_ref = self._flock_ref(flock)
            if flock_ref is None:
                _refuse(
                    "unknown_flock",
                    "flock_id {} is not in the mill's reference data".format(flock),
                    "flock_id",
                )
            week_end = _parse_date_arg(week_ending_date, "week_ending_date")
            if week_end.weekday() != 5:
                _refuse(
                    "invalid_week_ending",
                    "week_ending_date must be a Saturday; {} is a {}".format(
                        week_end.isoformat(), week_end.strftime("%A")
                    ),
                    "week_ending_date",
                )
            for draft in self.config.feed_delivery_report_drafts.values():
                if (
                    draft.flock_id == flock
                    and draft.week_ending_date == week_end.isoformat()
                ):
                    _refuse(
                        "draft_exists",
                        "draft {} already covers flock {} for the week ending {}".format(
                            draft.report_id, flock, week_end.isoformat()
                        ),
                        "week_ending_date",
                    )
            existing = self._current_report_for(flock, week_end.isoformat())
            if existing is not None:
                _refuse(
                    "report_exists",
                    "current report {} version {} already covers flock {} for the week ending {}".format(
                        existing.report_id,
                        existing.report_version,
                        flock,
                        week_end.isoformat(),
                    ),
                    "week_ending_date",
                )
            draft = FeedDeliveryReportDraft(
                report_id=self._allocate_report_id(flock),
                flock_id=flock,
                grower_id=flock_ref.grower_id,
                week_ending_date=week_end.isoformat(),
                created_at=_fmt_instant(self._now()),
            )
            data = self.config.model_dump()
            data["feed_delivery_report_drafts"][draft.report_id] = draft.model_dump()
            self.config = BroadCreekFeedMillState(**data)
            return self.config.feed_delivery_report_drafts[draft.report_id].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_feed_delivery_report_draft(self, report_id: str) -> dict:
        """Delete an unsent weekly report draft without consuming a wire version.

        Args:
            report_id: Report identifier of the unsent draft to discard.

        Returns:
            An object with report_id and discarded true, or an error envelope with code
            draft_not_found when no draft carries that identifier.
        """
        try:
            identifier = _str_arg(report_id, "report_id")
            if identifier not in self.config.feed_delivery_report_drafts:
                _refuse(
                    "draft_not_found",
                    "no unsent draft exists for report_id {}".format(identifier),
                    "report_id",
                )
            data = self.config.model_dump()
            del data["feed_delivery_report_drafts"][identifier]
            self.config = BroadCreekFeedMillState(**data)
            return {"report_id": identifier, "discarded": True}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def preview_feed_delivery_report(self, report_id: str) -> dict:
        """Compute a candidate weekly report and its export validity without writing.

        Figures come from the current (highest non-VOID) delivery tickets of the flock:
        deliveries inside the seven-day week ending week_ending_date, cumulative tons
        through that date, and the latest medicated delivery's code with its clear date.

        Args:
            report_id: Draft or current exported report identifier to preview.

        Returns:
            Candidate report fields (report_version, status, supersedes_version, flock,
            week, delivery_count, week_tons, cumulative_tons_to_date, medication and
            withdrawal-clear evidence) plus valid and issues; nothing is written.
        """
        try:
            identifier = _str_arg(report_id, "report_id")
            draft = self.config.feed_delivery_report_drafts.get(identifier)
            issues = []
            if draft is not None:
                flock = draft.flock_id
                grower = draft.grower_id
                week = draft.week_ending_date
                candidate_status = "FINAL"
                candidate_version = 1
                supersedes = None
                if self._current_report_for(flock, week) is not None:
                    issues.append(
                        "a current report already exists for this flock and week; FINAL would be refused"
                    )
            else:
                current = self._current_report(identifier)
                if current is None:
                    if self._report_versions(identifier):
                        _refuse(
                            "report_void",
                            "report {} is VOID and terminal; create a draft with a new report_id".format(
                                identifier
                            ),
                            "report_id",
                        )
                    _refuse(
                        "report_not_found",
                        "report_id {} is neither an unsent draft nor an exported report".format(
                            identifier
                        ),
                        "report_id",
                    )
                flock = current.flock_id
                grower = current.grower_id
                week = current.week_ending_date
                candidate_status = "CORRECTED"
                candidate_version = current.report_version + 1
                supersedes = current.report_version
            figures = self._report_figures(flock, week)
            return {
                "report_id": identifier,
                "report_version": candidate_version,
                "status": candidate_status,
                "supersedes_version": supersedes,
                "flock_id": flock,
                "grower_id": grower,
                "week_ending_date": week,
                "delivery_count": figures["delivery_count"],
                "week_tons": figures["week_tons"],
                "cumulative_tons_to_date": figures["cumulative_tons_to_date"],
                "latest_medication_code": figures["latest_medication_code"],
                "latest_withdrawal_clear_date": figures[
                    "latest_withdrawal_clear_date"
                ],
                "valid": not issues,
                "issues": issues,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_feed_delivery_report(
        self, report_id: str, status: Literal["FINAL", "CORRECTED", "VOID"]
    ) -> dict:
        """Export a FINAL, CORRECTED or VOID feed_delivery_report wire to NanticokePoultry.

        FINAL consumes an unsent draft and requires that no current report already covers
        that flock and week. CORRECTED and VOID create the next version of a current
        non-VOID report; CORRECTED recomputes tonnes and withdrawal evidence from the
        current tickets and preserves week_ending_date, while VOID is terminal.

        Args:
            report_id: Draft identifier for FINAL, or existing report identifier for CORRECTED and VOID.
            status: One of FINAL, CORRECTED, VOID.

        Returns:
            The stored feed_delivery_report wire object for the new version, or an error
            envelope such as draft_not_found, report_exists or report_not_found.
        """
        try:
            identifier = _str_arg(report_id, "report_id")
            report_status = _choice_arg(
                status, ("FINAL", "CORRECTED", "VOID"), "status"
            )
            now = _fmt_instant(self._now())
            data = self.config.model_dump()
            if report_status == "FINAL":
                draft = self.config.feed_delivery_report_drafts.get(identifier)
                if draft is None:
                    if self._report_versions(identifier):
                        _refuse(
                            "draft_not_found",
                            "report {} is already exported; use CORRECTED or VOID".format(
                                identifier
                            ),
                            "report_id",
                        )
                    _refuse(
                        "draft_not_found",
                        "no unsent draft exists for report_id {}; create one with create_feed_delivery_report_draft".format(
                            identifier
                        ),
                        "report_id",
                    )
                existing = self._current_report_for(
                    draft.flock_id, draft.week_ending_date
                )
                if existing is not None:
                    _refuse(
                        "report_exists",
                        "current report {} version {} already covers flock {} for the week ending {}".format(
                            existing.report_id,
                            existing.report_version,
                            draft.flock_id,
                            draft.week_ending_date,
                        ),
                        "report_id",
                    )
                figures = self._report_figures(draft.flock_id, draft.week_ending_date)
                record = FeedDeliveryReport(
                    report_id=identifier,
                    report_version=1,
                    status="FINAL",
                    supersedes_version=None,
                    flock_id=draft.flock_id,
                    grower_id=draft.grower_id,
                    week_ending_date=draft.week_ending_date,
                    delivery_count=figures["delivery_count"],
                    week_tons=figures["week_tons"],
                    cumulative_tons_to_date=figures["cumulative_tons_to_date"],
                    latest_medication_code=figures["latest_medication_code"],
                    latest_withdrawal_clear_date=figures[
                        "latest_withdrawal_clear_date"
                    ],
                    issued_at=now,
                )
                del data["feed_delivery_report_drafts"][identifier]
            elif report_status == "CORRECTED":
                current = self._require_current_report(identifier)
                figures = self._report_figures(
                    current.flock_id, current.week_ending_date
                )
                record = FeedDeliveryReport(
                    report_id=identifier,
                    report_version=current.report_version + 1,
                    status="CORRECTED",
                    supersedes_version=current.report_version,
                    flock_id=current.flock_id,
                    grower_id=current.grower_id,
                    week_ending_date=current.week_ending_date,
                    delivery_count=figures["delivery_count"],
                    week_tons=figures["week_tons"],
                    cumulative_tons_to_date=figures["cumulative_tons_to_date"],
                    latest_medication_code=figures["latest_medication_code"],
                    latest_withdrawal_clear_date=figures[
                        "latest_withdrawal_clear_date"
                    ],
                    issued_at=now,
                )
            else:
                current = self._require_current_report(identifier)
                record = FeedDeliveryReport(
                    report_id=identifier,
                    report_version=current.report_version + 1,
                    status="VOID",
                    supersedes_version=current.report_version,
                    flock_id=current.flock_id,
                    grower_id=current.grower_id,
                    week_ending_date=current.week_ending_date,
                    delivery_count=current.delivery_count,
                    week_tons=current.week_tons,
                    cumulative_tons_to_date=current.cumulative_tons_to_date,
                    latest_medication_code=current.latest_medication_code,
                    latest_withdrawal_clear_date=current.latest_withdrawal_clear_date,
                    issued_at=now,
                )
            data["feed_delivery_reports"][
                _report_key(record.report_id, record.report_version)
            ] = record.model_dump()
            self.config = BroadCreekFeedMillState(**data)
            stored = self.config.feed_delivery_reports[
                _report_key(record.report_id, record.report_version)
            ]
            return stored.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_feed_delivery_reports(
        self,
        report_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        week_ending_date: OptDateStr = None,
        current_only: bool = False,
    ) -> list:
        """List exported weekly report versions with currentness and staleness.

        Args:
            report_id: Optional exact report identifier filter.
            flock_id: Optional exact flock identifier filter.
            week_ending_date: Optional exact week-ending date filter, YYYY-MM-DD.
            current_only: When true, return only the highest non-VOID version of each report_id.

        Returns:
            Array of feed_delivery_report objects sorted by report_id then report_version,
            each with every wire key plus is_current and is_stale (derived from the current
            ticket set); an empty array when nothing matches.
        """
        try:
            only_current = _bool_arg(current_only, "current_only")
            if report_id is not None:
                report_id = _str_arg(report_id, "report_id")
            if flock_id is not None:
                flock_id = _str_arg(flock_id, "flock_id")
            if week_ending_date is not None:
                week_ending_date = _parse_date_arg(
                    week_ending_date, "week_ending_date"
                ).isoformat()
            rows = []
            for report in self.config.feed_delivery_reports.values():
                if report_id is not None and report.report_id != report_id:
                    continue
                if flock_id is not None and report.flock_id != flock_id:
                    continue
                if (
                    week_ending_date is not None
                    and report.week_ending_date != week_ending_date
                ):
                    continue
                is_current = self._is_current_report(report)
                if only_current and not is_current:
                    continue
                data = report.model_dump()
                data["is_current"] = is_current
                data["is_stale"] = (
                    self._report_is_stale(report) if is_current else False
                )
                rows.append(data)
            rows.sort(key=lambda row: (row["report_id"], row["report_version"]))
            return rows
        except _Refusal as exc:
            return exc.envelope()

    def _is_current_report(self, report):
        versions = self._report_versions(report.report_id)
        if not versions:
            return False
        highest = max(versions, key=lambda row: row.report_version)
        return (
            highest.report_version == report.report_version
            and highest.status != "VOID"
        )

    @tool
    def list_feed_delivery_report_drafts(
        self,
        report_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        week_ending_date: OptDateStr = None,
    ) -> list:
        """List unsent weekly report drafts so an operator can preview or discard them.

        Args:
            report_id: Optional exact draft report identifier filter.
            flock_id: Optional exact flock identifier filter.
            week_ending_date: Optional exact week-ending date filter, YYYY-MM-DD.

        Returns:
            Array of draft objects with report_id, flock_id, grower_id,
            week_ending_date and created_at, sorted by report_id; an empty array when
            nothing matches.
        """
        try:
            if report_id is not None:
                report_id = _str_arg(report_id, "report_id")
            if flock_id is not None:
                flock_id = _str_arg(flock_id, "flock_id")
            if week_ending_date is not None:
                week_ending_date = _parse_date_arg(
                    week_ending_date, "week_ending_date"
                ).isoformat()
            rows = []
            for draft in self.config.feed_delivery_report_drafts.values():
                if report_id is not None and draft.report_id != report_id:
                    continue
                if flock_id is not None and draft.flock_id != flock_id:
                    continue
                if (
                    week_ending_date is not None
                    and draft.week_ending_date != week_ending_date
                ):
                    continue
                rows.append(draft.model_dump())
            rows.sort(key=lambda row: row["report_id"])
            return rows
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    FlockReference,
    MedicationReference,
    MillReference,
    FeedOrder,
    FeedDeliveryTicket,
    FeedDeliveryReportDraft,
    FeedDeliveryReport,
    BroadCreekFeedMillState,
]

TOOL_CLASS = BroadCreekFeedMill
