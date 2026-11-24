"""Badger Courier (BCL-03) dispatch-supervisor environment for the Driftless consortium.

Badger holds no catalogs, patron records, route state or licenses: it stores the
versioned loan and return dispatches that peer libraries send it, records the local
physical pickups that transfer custody to the courier, and exports versioned loan
delivery confirmations and return deliveries back to those libraries.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata exists on normal hosts
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO_TZ = None


DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
INSTANT_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
CLOCK_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$"

OPENING_INSTANT = "2026-08-24T14:00:00+00:00"

# Shared consortium reference records relevant to this member.
LIBRARY_NAMES: Dict[str, str] = {
    "VPL-01": "Vernon Public Library",
    "RUL-02": "Ridgeway Library",
    "BCL-03": "Badger Courier",
}
COUNTERPARTY_IDS = ("VPL-01", "RUL-02")

LOAN_DISPATCH_WIRE_FIELDS = [
    "dispatch_id",
    "dispatch_version",
    "prior_dispatch_version",
    "route_id",
    "route_version",
    "request_id",
    "request_version",
    "lender_library_id",
    "borrower_library_id",
    "item_barcode",
    "title_id",
    "dispatch_date",
    "due_date",
    "package_count",
    "status",
]
LOAN_DISPATCH_FIXED_FIELDS = ["dispatch_id", "route_id", "request_id", "item_barcode"]

RETURN_DISPATCH_WIRE_FIELDS = [
    "return_id",
    "return_version",
    "prior_return_version",
    "dispatch_id",
    "dispatch_version",
    "request_id",
    "request_version",
    "item_barcode",
    "returned_by_library_id",
    "return_date",
    "package_count",
    "status",
]
RETURN_DISPATCH_FIXED_FIELDS = ["return_id", "dispatch_id", "request_id", "item_barcode"]

LOAN_DELIVERY_WIRE_FIELDS = [
    "delivery_id",
    "delivery_version",
    "prior_delivery_version",
    "dispatch_id",
    "dispatch_version",
    "request_id",
    "request_version",
    "delivered_to_library_id",
    "delivered_at",
    "received_by",
    "item_barcode",
    "condition",
    "status",
]

RETURN_DELIVERY_WIRE_FIELDS = [
    "return_delivery_id",
    "return_delivery_version",
    "prior_return_delivery_version",
    "return_id",
    "return_version",
    "dispatch_id",
    "dispatch_version",
    "request_id",
    "request_version",
    "delivered_to_library_id",
    "delivered_at",
    "received_by",
    "item_barcode",
    "condition",
    "status",
]

DispatchStatus = Literal["READY_FOR_PICKUP", "CANCELLED"]
ReturnDispatchStatus = Literal["READY_FOR_PICKUP", "WITHDRAWN"]
DeliveryStatus = Literal["DELIVERED"]
HandoffCondition = Literal["GOOD", "DAMAGED", "MISSING"]
PickupCondition = Literal["GOOD", "DAMAGED"]
LocalDeliveryState = Literal["EXPORTED", "RETIRED"]
RetirementReason = Literal["WRONG_DISPATCH", "MISDELIVERED", "DUPLICATE"]
SubjectKind = Literal["LOAN_DISPATCH", "RETURN_DISPATCH"]
ExceptionKind = Literal["POST_PICKUP_CANCELLATION", "POST_PICKUP_WITHDRAWAL"]
LibraryId = Literal["VPL-01", "RUL-02"]
PickupState = Literal["ACTIVE", "VOIDED"]
PickupVoidReason = Literal["WRONG_SUBJECT", "DUPLICATE", "RECORDED_IN_ERROR"]


# --------------------------------------------------------------------------- #
# time helpers
# --------------------------------------------------------------------------- #
def _parse_instant(text: str) -> datetime:
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7  # Monday=0 ... Sunday=6
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_date(moment: datetime) -> date:
    if _CHICAGO_TZ is not None:
        return moment.astimezone(_CHICAGO_TZ).date()
    utc = moment.astimezone(timezone.utc)
    dst_start = datetime.combine(
        _nth_sunday(utc.year, 3, 2), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=8)
    dst_end = datetime.combine(
        _nth_sunday(utc.year, 11, 1), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=7)
    offset = timedelta(hours=-5) if dst_start <= utc < dst_end else timedelta(hours=-6)
    return utc.astimezone(timezone(offset)).date()


# --------------------------------------------------------------------------- #
# refusals
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


def _as_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string", field)
    return value.strip()


def _as_int(value: object, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer", field)
    if value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}", field)
    return value


def _as_prior(value: object, field: str) -> Optional[int]:
    if value is None:
        return None
    return _as_int(value, field, 1)


def _as_enum(value: object, allowed: tuple, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if value not in allowed:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}",
            field,
        )
    return value


def _as_library(value: object, field: str) -> str:
    text = _as_text(value, field)
    if text not in COUNTERPARTY_IDS:
        raise _Refusal(
            "unknown_library",
            f"{field} must be one of {', '.join(COUNTERPARTY_IDS)}; got {text!r}",
            field,
        )
    return text


def _as_calendar_date(value: object, field: str) -> str:
    text = _as_text(value, field)
    try:
        if len(text) != 10 or text[4] != "-" or text[7] != "-":
            raise ValueError
        year = int(text[0:4])
        month = int(text[5:7])
        day = int(text[8:10])
        date(year, month, day)
    except ValueError:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a real calendar date in YYYY-MM-DD form; got {text!r}",
            field,
        )
    return text


def _as_instant(value: object, field: str) -> str:
    text = _as_text(value, field)
    if len(text) != 20 or text.endswith("Z") is False:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an ISO 8601 UTC instant of the form YYYY-MM-DDTHH:MM:SSZ; got {text!r}",
            field,
        )
    try:
        return _fmt_instant(_parse_instant(text))
    except ValueError:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an ISO 8601 UTC instant of the form YYYY-MM-DDTHH:MM:SSZ; got {text!r}",
            field,
        )


def _wire_values(record: BaseModel, fields: List[str]) -> Dict[str, object]:
    return {name: getattr(record, name) for name in fields}


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class ReceivedLoanDispatch(BaseModel):
    """One immutable received version of a Ridgeway Library loan dispatch wire."""

    dispatch_id: str = Field(default="", description="Ridgeway loan dispatch business key; fixed for the life of the dispatch.")
    dispatch_version: int = Field(default=1, ge=1, description="Positive version starting at 1; the highest stored version is current.")
    prior_dispatch_version: Optional[int] = Field(default=None, ge=1, description="Null on v1, otherwise the immediately preceding dispatch_version.")
    route_id: str = Field(default="", description="Upstream route reference from Ridgeway; fixed under correction.")
    route_version: int = Field(default=1, ge=1, description="Route version cited by Ridgeway; preserved verbatim.")
    request_id: str = Field(default="", description="Upstream ILL request reference; fixed under correction.")
    request_version: int = Field(default=1, ge=1, description="Request version cited by Ridgeway; preserved verbatim.")
    lender_library_id: LibraryId = Field(default="RUL-02", description="Producing library ID (VPL-01 or RUL-02).")
    borrower_library_id: LibraryId = Field(default="VPL-01", description="Receiving library ID (VPL-01 or RUL-02), distinct from the lender.")
    item_barcode: str = Field(default="", description="Physical item identifier; leading zeros preserved; fixed under correction.")
    title_id: str = Field(default="", description="Bibliographic identifier, not title text.")
    dispatch_date: str = Field(default="2026-08-24", pattern=DATE_PATTERN, description="YYYY-MM-DD America/Chicago date the lender put the item into delivery.")
    due_date: str = Field(default="2026-08-24", pattern=DATE_PATTERN, description="YYYY-MM-DD America/Chicago due date; preserved but never enforced by Badger.")
    package_count: int = Field(default=1, ge=1, description="Declared number of packages; dispatch-level count only.")
    status: DispatchStatus = Field(default="READY_FOR_PICKUP", description="READY_FOR_PICKUP (actionable) or CANCELLED (terminal).")
    received_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Local receipt timestamp in ISO 8601 UTC; outside the wire payload.")


class ReceivedReturnDispatch(BaseModel):
    """One immutable received version of a Vernon Public Library return dispatch wire."""

    return_id: str = Field(default="", description="Vernon return dispatch business key; fixed for the life of the return.")
    return_version: int = Field(default=1, ge=1, description="Positive version starting at 1; the highest stored version is current.")
    prior_return_version: Optional[int] = Field(default=None, ge=1, description="Null on v1, otherwise the immediately preceding return_version.")
    dispatch_id: str = Field(default="", description="Original loan dispatch ID known to Badger; fixed under correction.")
    dispatch_version: int = Field(default=1, ge=1, description="Loan-dispatch version cited by Vernon; must be a version Badger received.")
    request_id: str = Field(default="", description="Original ILL request reference; fixed under correction.")
    request_version: int = Field(default=1, ge=1, description="Request version cited by Vernon; preserved verbatim.")
    item_barcode: str = Field(default="", description="Returning physical item identifier; must match the delivered item; fixed under correction.")
    returned_by_library_id: LibraryId = Field(default="VPL-01", description="Borrower library ID; must equal the loan dispatch borrower.")
    return_date: str = Field(default="2026-08-24", pattern=DATE_PATTERN, description="YYYY-MM-DD America/Chicago date the borrower put the item into return delivery.")
    package_count: int = Field(default=1, ge=1, description="Declared number of packages; return-dispatch-level count only.")
    status: ReturnDispatchStatus = Field(default="READY_FOR_PICKUP", description="READY_FOR_PICKUP (actionable) or WITHDRAWN (terminal).")
    received_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Local receipt timestamp in ISO 8601 UTC; outside the wire payload.")


class LoanDeliveryConfirmation(BaseModel):
    """One immutable exported version of Badger's loan delivery confirmation wire."""

    delivery_id: str = Field(default="DLV-2026-0001", description="Badger-allocated business key; fixed for the life of the delivery.")
    delivery_version: int = Field(default=1, ge=1, description="Positive version starting at 1; the highest exported version is current.")
    prior_delivery_version: Optional[int] = Field(default=None, ge=1, description="Null on v1, otherwise the immediately preceding delivery_version.")
    dispatch_id: str = Field(default="", description="Delivered loan dispatch ID; fixed under correction.")
    dispatch_version: int = Field(default=1, ge=1, description="Loan-dispatch version in force at export.")
    request_id: str = Field(default="", description="ILL request ID copied from the dispatch; fixed under correction.")
    request_version: int = Field(default=1, ge=1, description="Request version copied from the dispatch at export.")
    delivered_to_library_id: LibraryId = Field(default="VPL-01", description="Derived from the dispatch borrower_library_id.")
    delivered_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Exact handoff instant in ISO 8601 UTC with Z.")
    received_by: str = Field(default="", description="Display label of the receiving desk; not a shared site code.")
    item_barcode: str = Field(default="", description="Delivered item identifier, derived from the dispatch; fixed under correction.")
    condition: HandoffCondition = Field(default="GOOD", description="GOOD, DAMAGED or MISSING condition at handoff.")
    status: DeliveryStatus = Field(default="DELIVERED", description="DELIVERED; no cancellation status exists on this wire.")
    local_state: LocalDeliveryState = Field(default="EXPORTED", description="EXPORTED or RETIRED local state; outside the wire payload.")
    exported_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Local export timestamp in ISO 8601 UTC; outside the wire payload.")
    retired_at: Optional[str] = Field(default=None, pattern=INSTANT_PATTERN, description="Null until retired; otherwise the local retirement timestamp.")
    retirement_reason: Optional[RetirementReason] = Field(default=None, description="Null until retirement; otherwise WRONG_DISPATCH, MISDELIVERED or DUPLICATE.")


class ReturnDelivery(BaseModel):
    """One immutable exported version of Badger's return delivery wire to the lender."""

    return_delivery_id: str = Field(default="RDL-2026-0001", description="Badger-allocated business key; fixed for the life of the return delivery.")
    return_delivery_version: int = Field(default=1, ge=1, description="Positive version starting at 1; the highest exported version is current.")
    prior_return_delivery_version: Optional[int] = Field(default=None, ge=1, description="Null on v1, otherwise the immediately preceding return_delivery_version.")
    return_id: str = Field(default="", description="Return dispatch ID; fixed under correction.")
    return_version: int = Field(default=1, ge=1, description="Return-dispatch version in force at export.")
    dispatch_id: str = Field(default="", description="Original loan dispatch ID copied from the return dispatch; fixed under correction.")
    dispatch_version: int = Field(default=1, ge=1, description="Loan-dispatch version cited by the return dispatch.")
    request_id: str = Field(default="", description="Original ILL request ID copied from the return dispatch; fixed under correction.")
    request_version: int = Field(default=1, ge=1, description="Request version cited by the return dispatch.")
    delivered_to_library_id: LibraryId = Field(default="RUL-02", description="Derived from the original loan dispatch lender_library_id.")
    delivered_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Exact return handoff instant in ISO 8601 UTC with Z.")
    received_by: str = Field(default="", description="Display label of the lender receiving desk; not a shared site code.")
    item_barcode: str = Field(default="", description="Returned item identifier copied from the return dispatch; fixed under correction.")
    condition: HandoffCondition = Field(default="GOOD", description="GOOD, DAMAGED or MISSING condition at return handoff.")
    status: DeliveryStatus = Field(default="DELIVERED", description="DELIVERED; no cancellation status exists on this wire.")
    local_state: LocalDeliveryState = Field(default="EXPORTED", description="EXPORTED or RETIRED local state; outside the wire payload.")
    exported_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Local export timestamp in ISO 8601 UTC; outside the wire payload.")
    retired_at: Optional[str] = Field(default=None, pattern=INSTANT_PATTERN, description="Null until retired; otherwise the local retirement timestamp.")
    retirement_reason: Optional[RetirementReason] = Field(default=None, description="Null until retirement; otherwise WRONG_DISPATCH, MISDELIVERED or DUPLICATE.")


class CustodyPickup(BaseModel):
    """Simulator-local evidence of one physical pickup from a lender or borrower."""

    pickup_id: str = Field(default="PUP-2026-0001", description="Local Badger pickup key in the form PUP-YYYY-NNNN; fixed for the life of the pickup.")
    subject_type: SubjectKind = Field(default="LOAN_DISPATCH", description="LOAN_DISPATCH or RETURN_DISPATCH; fixed after creation.")
    subject_id: str = Field(default="", description="dispatch_id for a loan pickup or return_id for a return pickup.")
    subject_version: int = Field(default=1, ge=1, description="Source dispatch or return-dispatch version in force at pickup.")
    picked_up_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Exact pickup instant in ISO 8601 UTC with Z.")
    picked_up_from: str = Field(default="", description="Display label of the pickup desk; local, not a shared site code.")
    condition_at_pickup: PickupCondition = Field(default="GOOD", description="GOOD or DAMAGED local pickup condition.")
    package_count_actual: int = Field(default=1, ge=1, description="Actual packages received at pickup.")
    recorded_by: str = Field(default="", description="Local staff, vehicle or dispatch reference; not a wire field.")
    recorded_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Local creation timestamp in ISO 8601 UTC.")
    amended_at: Optional[str] = Field(default=None, pattern=INSTANT_PATTERN, description="Null until amended; otherwise the latest local amendment timestamp.")
    local_state: PickupState = Field(default="ACTIVE", description="ACTIVE authorizes an outbound delivery; VOIDED is retained audit that authorizes nothing.")
    voided_at: Optional[str] = Field(default=None, pattern=INSTANT_PATTERN, description="Null until void_custody_pickup; otherwise the local void timestamp.")
    void_reason: Optional[PickupVoidReason] = Field(default=None, description="Null until void; otherwise WRONG_SUBJECT, DUPLICATE or RECORDED_IN_ERROR.")


class CustodyException(BaseModel):
    """Local immutable record of a post-pickup cancellation or withdrawal."""

    exception_id: str = Field(default="CEX-2026-0001", description="Local Badger exception key in the form CEX-YYYY-NNNN.")
    subject_type: SubjectKind = Field(default="LOAN_DISPATCH", description="LOAN_DISPATCH or RETURN_DISPATCH.")
    subject_id: str = Field(default="", description="dispatch_id or return_id whose custody is stranded.")
    subject_version: int = Field(default=1, ge=1, description="Current source version at detection.")
    kind: ExceptionKind = Field(default="POST_PICKUP_CANCELLATION", description="POST_PICKUP_CANCELLATION or POST_PICKUP_WITHDRAWAL.")
    recorded_at: str = Field(default="2026-08-24T14:00:00Z", pattern=INSTANT_PATTERN, description="Local detection timestamp in ISO 8601 UTC.")


class BadgerCourierState(BaseModel):
    """Complete Badger Courier state; an empty dict yields a valid opening state."""

    current_time: str = Field(default=OPENING_INSTANT, pattern=CLOCK_PATTERN, description="Environment clock in ISO 8601 UTC; owned and advanced by the runtime.")
    loan_dispatch_versions: Dict[str, ReceivedLoanDispatch] = Field(default_factory=dict, description="Received loan dispatch versions keyed by '<dispatch_id>#<dispatch_version>'.")
    return_dispatch_versions: Dict[str, ReceivedReturnDispatch] = Field(default_factory=dict, description="Received return dispatch versions keyed by '<return_id>#<return_version>'.")
    delivery_versions: Dict[str, LoanDeliveryConfirmation] = Field(default_factory=dict, description="Exported loan delivery versions keyed by '<delivery_id>#<delivery_version>'.")
    return_delivery_versions: Dict[str, ReturnDelivery] = Field(default_factory=dict, description="Exported return delivery versions keyed by '<return_delivery_id>#<return_delivery_version>'.")
    pickups: Dict[str, CustodyPickup] = Field(default_factory=dict, description="Local custody pickups keyed by pickup_id; at most one ACTIVE pickup exists per subject.")
    custody_exceptions: Dict[str, CustodyException] = Field(default_factory=dict, description="Local custody exceptions keyed by exception_id.")
    pickup_seq: int = Field(default=0, ge=0, description="Last pickup ID suffix issued by Badger.")
    delivery_seq: int = Field(default=0, ge=0, description="Last loan-delivery ID suffix issued by Badger.")
    return_delivery_seq: int = Field(default=0, ge=0, description="Last return-delivery ID suffix issued by Badger.")
    exception_seq: int = Field(default=0, ge=0, description="Last custody-exception ID suffix issued by Badger.")


DATABASE_SCHEMA = [
    ReceivedLoanDispatch,
    ReceivedReturnDispatch,
    LoanDeliveryConfirmation,
    ReturnDelivery,
    CustodyPickup,
    CustodyException,
    BadgerCourierState,
]


AUTHORING_POLICY = {
    "seed": [
        "/loan_dispatch_versions",
        "/return_dispatch_versions",
        "/delivery_versions",
        "/return_delivery_versions",
        "/pickups",
        "/custody_exceptions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/pickup_seq",
        "/delivery_seq",
        "/return_delivery_seq",
        "/exception_seq",
    ],
    "collections": {
        "/pickups": {
            "key": "pickup_id",
            "counter": "/pickup_seq",
            "counter_pattern": r"^PUP-\d{4}-(\d+)$",
        },
        "/custody_exceptions": {
            "key": "exception_id",
            "counter": "/exception_seq",
            "counter_pattern": r"^CEX-\d{4}-(\d+)$",
        }
    },
}


def _rows(state: dict, name: str) -> Dict[str, dict]:
    value = state.get(name) or {}
    return value if isinstance(value, dict) else {}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring that breaks version immutability or custody links."""

    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}")

    for collection in (
        "loan_dispatch_versions",
        "return_dispatch_versions",
        "delivery_versions",
        "return_delivery_versions",
        "pickups",
        "custody_exceptions",
    ):
        previous = _rows(before, collection)
        current = _rows(after, collection)
        for key, row in previous.items():
            if key not in current:
                raise ValueError(
                    f"/{collection}/{key} is committed history and cannot be removed; "
                    "append a new version instead"
                )
            if current[key] != row:
                raise ValueError(
                    f"/{collection}/{key} is an immutable record and cannot be changed in place; "
                    "append a new version instead"
                )

    loan = _rows(after, "loan_dispatch_versions")
    returns = _rows(after, "return_dispatch_versions")
    deliveries = _rows(after, "delivery_versions")
    return_deliveries = _rows(after, "return_delivery_versions")
    pickups = _rows(after, "pickups")
    exceptions = _rows(after, "custody_exceptions")

    for key, row in loan.items():
        expected = f"{row.get('dispatch_id')}#{row.get('dispatch_version')}"
        if key != expected:
            raise ValueError(f"/loan_dispatch_versions/{key} must be keyed as '{expected}'")
        version = row.get("dispatch_version")
        prior = row.get("prior_dispatch_version")
        if version == 1 and prior is not None:
            raise ValueError(f"loan dispatch {row.get('dispatch_id')} v1 must have prior_dispatch_version null, got {prior!r}")
        if version != 1 and prior != (version - 1):
            raise ValueError(
                f"loan dispatch {row.get('dispatch_id')} v{version} must have prior_dispatch_version {version - 1}, got {prior!r}"
            )

    for key, row in returns.items():
        expected = f"{row.get('return_id')}#{row.get('return_version')}"
        if key != expected:
            raise ValueError(f"/return_dispatch_versions/{key} must be keyed as '{expected}'")
        version = row.get("return_version")
        prior = row.get("prior_return_version")
        if version == 1 and prior is not None:
            raise ValueError(f"return dispatch {row.get('return_id')} v1 must have prior_return_version null, got {prior!r}")
        if version != 1 and prior != (version - 1):
            raise ValueError(
                f"return dispatch {row.get('return_id')} v{version} must have prior_return_version {version - 1}, got {prior!r}"
            )
        dispatch_key = f"{row.get('dispatch_id')}#{row.get('dispatch_version')}"
        dispatch = loan.get(dispatch_key)
        if dispatch is None:
            raise ValueError(
                f"return dispatch {row.get('return_id')} cites loan dispatch {row.get('dispatch_id')} "
                f"v{row.get('dispatch_version')}, which is not in state"
            )
        if row.get("item_barcode") != dispatch.get("item_barcode"):
            raise ValueError(
                f"return dispatch {row.get('return_id')} item_barcode {row.get('item_barcode')!r} must match "
                f"loan dispatch {row.get('dispatch_id')} item_barcode {dispatch.get('item_barcode')!r}"
            )

    for key, row in deliveries.items():
        expected = f"{row.get('delivery_id')}#{row.get('delivery_version')}"
        if key != expected:
            raise ValueError(f"/delivery_versions/{key} must be keyed as '{expected}'")
        dispatch_key = f"{row.get('dispatch_id')}#{row.get('dispatch_version')}"
        dispatch = loan.get(dispatch_key)
        if dispatch is None:
            raise ValueError(
                f"delivery {row.get('delivery_id')} cites loan dispatch {row.get('dispatch_id')} "
                f"v{row.get('dispatch_version')}, which is not in state"
            )
        if row.get("item_barcode") != dispatch.get("item_barcode"):
            raise ValueError(
                f"delivery {row.get('delivery_id')} item_barcode {row.get('item_barcode')!r} must match "
                f"dispatch {row.get('dispatch_id')} item_barcode {dispatch.get('item_barcode')!r}"
            )
        if row.get("delivered_to_library_id") != dispatch.get("borrower_library_id"):
            raise ValueError(
                f"delivery {row.get('delivery_id')} delivered_to_library_id {row.get('delivered_to_library_id')!r} "
                f"must equal dispatch {row.get('dispatch_id')} borrower_library_id {dispatch.get('borrower_library_id')!r}"
            )

    for key, row in return_deliveries.items():
        expected = f"{row.get('return_delivery_id')}#{row.get('return_delivery_version')}"
        if key != expected:
            raise ValueError(f"/return_delivery_versions/{key} must be keyed as '{expected}'")
        return_key = f"{row.get('return_id')}#{row.get('return_version')}"
        source = returns.get(return_key)
        if source is None:
            raise ValueError(
                f"return delivery {row.get('return_delivery_id')} cites return dispatch "
                f"{row.get('return_id')} v{row.get('return_version')}, which is not in state"
            )
        if row.get("item_barcode") != source.get("item_barcode"):
            raise ValueError(
                f"return delivery {row.get('return_delivery_id')} item_barcode {row.get('item_barcode')!r} must match "
                f"return dispatch {row.get('return_id')} item_barcode {source.get('item_barcode')!r}"
            )

    active_subjects: Dict[str, str] = {}
    for key, row in pickups.items():
        if key != row.get("pickup_id"):
            raise ValueError(
                f"/pickups/{key} must be keyed by its pickup_id {row.get('pickup_id')!r}"
            )
        if row.get("subject_type") == "LOAN_DISPATCH":
            found = any(r.get("dispatch_id") == row.get("subject_id") for r in loan.values())
            if not found:
                raise ValueError(f"pickup {key} subject_id {row.get('subject_id')!r} is not a received loan dispatch")
        else:
            found = any(r.get("return_id") == row.get("subject_id") for r in returns.values())
            if not found:
                raise ValueError(f"pickup {key} subject_id {row.get('subject_id')!r} is not a received return dispatch")
        state = row.get("local_state")
        if state == "VOIDED":
            if not row.get("voided_at") or row.get("void_reason") is None:
                raise ValueError(
                    f"pickup {key} is VOIDED, so voided_at and void_reason are required"
                )
        elif state == "ACTIVE":
            if row.get("voided_at") is not None or row.get("void_reason") is not None:
                raise ValueError(
                    f"pickup {key} is ACTIVE, so voided_at and void_reason must stay null; "
                    "void it instead of pre-stamping a void"
                )
            subject_key = f"{row.get('subject_type')}:{row.get('subject_id')}"
            if subject_key in active_subjects:
                raise ValueError(
                    f"pickup {key} is a second ACTIVE pickup for {subject_key}; pickup "
                    f"{active_subjects[subject_key]} is already ACTIVE, so void one first"
                )
            active_subjects[subject_key] = key
        else:
            raise ValueError(f"pickup {key} local_state must be ACTIVE or VOIDED, got {state!r}")

    for key, row in exceptions.items():
        if key != row.get("exception_id"):
            raise ValueError(f"/custody_exceptions/{key} must be keyed by its exception_id {row.get('exception_id')!r}")
        expected_kind = (
            "POST_PICKUP_CANCELLATION"
            if row.get("subject_type") == "LOAN_DISPATCH"
            else "POST_PICKUP_WITHDRAWAL"
        )
        if row.get("kind") != expected_kind:
            raise ValueError(
                f"custody exception {key} kind {row.get('kind')!r} must be {expected_kind!r} "
                f"for subject_type {row.get('subject_type')!r}"
            )


class BadgerCourier:
    """Badger Courier's dispatch-supervisor workspace."""

    def __init__(self, config: dict) -> None:
        self.config = BadgerCourierState(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_wire(self) -> str:
        return _fmt_instant(self._now())

    def _loan_versions(self, dispatch_id: str) -> List[ReceivedLoanDispatch]:
        return [r for r in self.config.loan_dispatch_versions.values() if r.dispatch_id == dispatch_id]

    def _current_loan(self, dispatch_id: str) -> Optional[ReceivedLoanDispatch]:
        rows = self._loan_versions(dispatch_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.dispatch_version)

    def _return_versions(self, return_id: str) -> List[ReceivedReturnDispatch]:
        return [r for r in self.config.return_dispatch_versions.values() if r.return_id == return_id]

    def _current_return(self, return_id: str) -> Optional[ReceivedReturnDispatch]:
        rows = self._return_versions(return_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.return_version)

    def _delivery_versions(self, delivery_id: str) -> List[LoanDeliveryConfirmation]:
        return [r for r in self.config.delivery_versions.values() if r.delivery_id == delivery_id]

    def _current_delivery(self, delivery_id: str) -> Optional[LoanDeliveryConfirmation]:
        rows = self._delivery_versions(delivery_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.delivery_version)

    def _return_delivery_versions(self, return_delivery_id: str) -> List[ReturnDelivery]:
        return [r for r in self.config.return_delivery_versions.values() if r.return_delivery_id == return_delivery_id]

    def _current_return_delivery(self, return_delivery_id: str) -> Optional[ReturnDelivery]:
        rows = self._return_delivery_versions(return_delivery_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.return_delivery_version)

    def _all_current_return_dispatches(self) -> List[ReceivedReturnDispatch]:
        ids = sorted({r.return_id for r in self.config.return_dispatch_versions.values()})
        rows = [self._current_return(rid) for rid in ids]
        return [r for r in rows if r is not None]

    def _all_current_deliveries(self) -> List[LoanDeliveryConfirmation]:
        ids = sorted({r.delivery_id for r in self.config.delivery_versions.values()})
        rows = [self._current_delivery(did) for did in ids]
        return [r for r in rows if r is not None]

    def _all_current_return_deliveries(self) -> List[ReturnDelivery]:
        ids = sorted({r.return_delivery_id for r in self.config.return_delivery_versions.values()})
        rows = [self._current_return_delivery(rid) for rid in ids]
        return [r for r in rows if r is not None]

    def _live_loan_delivery(
        self, dispatch_id: str, request_id: Optional[str] = None, item_barcode: Optional[str] = None
    ) -> Optional[LoanDeliveryConfirmation]:
        for row in self._all_current_deliveries():
            if row.local_state != "EXPORTED":
                continue
            if row.dispatch_id != dispatch_id:
                continue
            if request_id is not None and row.request_id != request_id:
                continue
            if item_barcode is not None and row.item_barcode != item_barcode:
                continue
            return row
        return None

    def _live_return_delivery(self, return_id: str) -> Optional[ReturnDelivery]:
        for row in self._all_current_return_deliveries():
            if row.local_state == "EXPORTED" and row.return_id == return_id:
                return row
        return None

    def _alloc_delivery_id(self) -> str:
        taken = {r.delivery_id for r in self.config.delivery_versions.values()}
        seq = self.config.delivery_seq
        year = self._now().year
        while True:
            seq += 1
            candidate = f"DLV-{year}-{seq:04d}"
            if candidate not in taken:
                break
        self.config.delivery_seq = seq
        return candidate

    def _alloc_return_delivery_id(self) -> str:
        taken = {r.return_delivery_id for r in self.config.return_delivery_versions.values()}
        seq = self.config.return_delivery_seq
        year = self._now().year
        while True:
            seq += 1
            candidate = f"RDL-{year}-{seq:04d}"
            if candidate not in taken:
                break
        self.config.return_delivery_seq = seq
        return candidate

    def _pickup_id_candidate(self) -> Tuple[str, int]:
        taken = set(self.config.pickups.keys())
        seq = self.config.pickup_seq
        year = self._now().year
        while True:
            seq += 1
            candidate = f"PUP-{year}-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _active_pickup(
        self, subject_type: str, subject_id: str
    ) -> Optional[CustodyPickup]:
        for key in sorted(self.config.pickups.keys()):
            pickup = self.config.pickups[key]
            if (
                pickup.subject_type == subject_type
                and pickup.subject_id == subject_id
                and pickup.local_state == "ACTIVE"
            ):
                return pickup
        return None

    def _pickups_for_subject(
        self, subject_type: str, subject_id: str
    ) -> List[CustodyPickup]:
        return [
            self.config.pickups[key]
            for key in sorted(self.config.pickups.keys())
            if self.config.pickups[key].subject_type == subject_type
            and self.config.pickups[key].subject_id == subject_id
        ]

    def _has_subject_outbound(self, subject_type: str, subject_id: str) -> bool:
        if subject_type == "LOAN_DISPATCH":
            return self._live_loan_delivery(subject_id) is not None
        return self._live_return_delivery(subject_id) is not None

    def _loan_delivery_instants(self, dispatch_id: str) -> List[str]:
        return [
            row.delivered_at
            for row in self._all_current_deliveries()
            if row.dispatch_id == dispatch_id and row.local_state == "EXPORTED"
        ]

    def _return_delivery_instants(self, return_id: str) -> List[str]:
        return [
            row.delivered_at
            for row in self._all_current_return_deliveries()
            if row.return_id == return_id and row.local_state == "EXPORTED"
        ]

    def _check_source_date(
        self, subject_type: str, subject_id: str, field_name: str, source_date: str
    ) -> None:
        """Refuse a source date that would move past already recorded custody events."""
        new_date = date.fromisoformat(source_date)
        for pickup in self._pickups_for_subject(subject_type, subject_id):
            if pickup.local_state != "ACTIVE":
                continue
            event_date = _chicago_date(_parse_instant(pickup.picked_up_at))
            if event_date < new_date:
                raise _Refusal(
                    "time_order_violation",
                    f"{field_name} {source_date} would be after the America/Chicago date "
                    f"{event_date.isoformat()} of ACTIVE pickup {pickup.pickup_id} "
                    f"(picked_up_at {pickup.picked_up_at}) for {subject_type} {subject_id}; "
                    f"{field_name} must be on or before that pickup date",
                    field_name,
                )
        instants = (
            self._loan_delivery_instants(subject_id)
            if subject_type == "LOAN_DISPATCH"
            else self._return_delivery_instants(subject_id)
        )
        for delivered_at in instants:
            event_date = _chicago_date(_parse_instant(delivered_at))
            if event_date < new_date:
                raise _Refusal(
                    "time_order_violation",
                    f"{field_name} {source_date} would be after the America/Chicago date "
                    f"{event_date.isoformat()} of the exported handoff at {delivered_at} for "
                    f"{subject_type} {subject_id}; {field_name} must be on or before that date",
                    field_name,
                )

    def _alloc_exception_id(self) -> str:
        taken = set(self.config.custody_exceptions.keys())
        seq = self.config.exception_seq
        year = self._now().year
        while True:
            seq += 1
            candidate = f"CEX-{year}-{seq:04d}"
            if candidate not in taken:
                break
        self.config.exception_seq = seq
        return candidate

    def _maybe_create_exception(
        self, subject_type: str, subject_id: str, subject_version: int, kind: str
    ) -> None:
        if self._active_pickup(subject_type, subject_id) is None:
            return
        if self._has_subject_outbound(subject_type, subject_id):
            return
        if subject_type == "LOAN_DISPATCH":
            current = self._current_loan(subject_id)
            if current is None or current.status != "CANCELLED":
                return
            if current.dispatch_version != subject_version:
                return
        else:
            current = self._current_return(subject_id)
            if current is None or current.status != "WITHDRAWN":
                return
            if current.return_version != subject_version:
                return
        for existing in self.config.custody_exceptions.values():
            if existing.subject_type == subject_type and existing.subject_id == subject_id:
                return
        exception_id = self._alloc_exception_id()
        self.config.custody_exceptions[exception_id] = CustodyException(
            exception_id=exception_id,
            subject_type=subject_type,
            subject_id=subject_id,
            subject_version=subject_version,
            kind=kind,
            recorded_at=self._now_wire(),
        )

    def _has_exception(self, subject_type: str, subject_id: str) -> bool:
        return any(
            e.subject_type == subject_type and e.subject_id == subject_id
            for e in self.config.custody_exceptions.values()
        )

    # ------------------------------------------------------------------ #
    # views
    # ------------------------------------------------------------------ #
    def _loan_dispatch_view(self, record: ReceivedLoanDispatch) -> dict:
        current = self._current_loan(record.dispatch_id)
        current_version = current.dispatch_version if current else record.dispatch_version
        view = _wire_values(record, LOAN_DISPATCH_WIRE_FIELDS)
        view["received_at"] = record.received_at
        view["is_current"] = record.dispatch_version == current_version
        view["current_version"] = current_version
        return view

    def _return_dispatch_view(self, record: ReceivedReturnDispatch) -> dict:
        current = self._current_return(record.return_id)
        current_version = current.return_version if current else record.return_version
        view = _wire_values(record, RETURN_DISPATCH_WIRE_FIELDS)
        view["received_at"] = record.received_at
        view["is_current"] = record.return_version == current_version
        view["current_version"] = current_version
        return view

    def _delivery_view(self, record: LoanDeliveryConfirmation) -> dict:
        current = self._current_delivery(record.delivery_id)
        current_version = current.delivery_version if current else record.delivery_version
        view = _wire_values(record, LOAN_DELIVERY_WIRE_FIELDS)
        view["exported_at"] = record.exported_at
        view["local_state"] = record.local_state
        view["retired_at"] = record.retired_at
        view["retirement_reason"] = record.retirement_reason
        view["is_current"] = record.delivery_version == current_version
        view["current_version"] = current_version
        return view

    def _return_delivery_view(self, record: ReturnDelivery) -> dict:
        current = self._current_return_delivery(record.return_delivery_id)
        current_version = current.return_delivery_version if current else record.return_delivery_version
        view = _wire_values(record, RETURN_DELIVERY_WIRE_FIELDS)
        view["exported_at"] = record.exported_at
        view["local_state"] = record.local_state
        view["retired_at"] = record.retired_at
        view["retirement_reason"] = record.retirement_reason
        view["is_current"] = record.return_delivery_version == current_version
        view["current_version"] = current_version
        return view

    def _pickup_view(self, pickup: CustodyPickup) -> dict:
        source = (
            self._current_loan(pickup.subject_id)
            if pickup.subject_type == "LOAN_DISPATCH"
            else self._current_return(pickup.subject_id)
        )
        declared = source.package_count if source is not None else None
        return {
            "pickup_id": pickup.pickup_id,
            "subject_type": pickup.subject_type,
            "subject_id": pickup.subject_id,
            "subject_version": pickup.subject_version,
            "picked_up_at": pickup.picked_up_at,
            "picked_up_from": pickup.picked_up_from,
            "condition_at_pickup": pickup.condition_at_pickup,
            "package_count_actual": pickup.package_count_actual,
            "recorded_by": pickup.recorded_by,
            "recorded_at": pickup.recorded_at,
            "amended_at": pickup.amended_at,
            "local_state": pickup.local_state,
            "voided_at": pickup.voided_at,
            "void_reason": pickup.void_reason,
            "declared_package_count": declared,
            "package_count_matches": declared is not None and declared == pickup.package_count_actual,
        }

    def _exception_view(self, record: CustodyException) -> dict:
        return {
            "exception_id": record.exception_id,
            "subject_type": record.subject_type,
            "subject_id": record.subject_id,
            "subject_version": record.subject_version,
            "kind": record.kind,
            "recorded_at": record.recorded_at,
            "blocks_export": True,
        }

    # ------------------------------------------------------------------ #
    # inbound wires
    # ------------------------------------------------------------------ #
    @tool
    def import_loan_dispatch(
        self,
        dispatch_id: str,
        dispatch_version: int,
        prior_dispatch_version: Optional[int],
        route_id: str,
        route_version: int,
        request_id: str,
        request_version: int,
        lender_library_id: str,
        borrower_library_id: str,
        item_barcode: str,
        title_id: str,
        dispatch_date: str,
        due_date: str,
        package_count: int,
        status: Literal["READY_FOR_PICKUP", "CANCELLED"],
    ) -> dict:
        """Import one version of Ridgeway Library's loan dispatch wire.

        Stores the received version verbatim; the highest dispatch_version becomes current
        and a later-arriving lower version stays readable history. No custody transfer
        occurs on import. An exact duplicate import and a same-version content conflict are
        both refused without any write.

        Args:
            dispatch_id: Ridgeway loan dispatch business key, fixed for the life of the dispatch.
            dispatch_version: Positive version starting at 1.
            prior_dispatch_version: Null for version 1, otherwise exactly version - 1.
            route_id: Upstream route reference; fixed for this dispatch.
            route_version: Route version cited by Ridgeway, preserved verbatim.
            request_id: Upstream ILL request reference; fixed for this dispatch.
            request_version: Request version cited by Ridgeway, preserved verbatim.
            lender_library_id: VPL-01 or RUL-02; must differ from borrower_library_id.
            borrower_library_id: VPL-01 or RUL-02; must differ from lender_library_id.
            item_barcode: Physical item identifier as a string; leading zeros preserved and fixed.
            title_id: Bibliographic identifier, not title text.
            dispatch_date: YYYY-MM-DD America/Chicago date the lender released the item.
            due_date: YYYY-MM-DD America/Chicago due date, preserved but not enforced.
            package_count: Declared package count, at least 1.
            status: READY_FOR_PICKUP or CANCELLED (terminal for the dispatch_id).

        Returns:
            The stored loan-dispatch wire object exactly as received, including
            prior_dispatch_version, or an error object with code duplicate_import,
            immutable_version_conflict, illegal_transition, invalid_prior_version,
            time_order_violation, fixed_field_conflict, unknown_library or invalid_argument.
            A version that would become current is refused when its dispatch_date would fall
            after the America/Chicago date of an ACTIVE pickup or an exported delivery handoff.
        """
        try:
            values = {
                "dispatch_id": _as_text(dispatch_id, "dispatch_id"),
                "dispatch_version": _as_int(dispatch_version, "dispatch_version", 1),
                "prior_dispatch_version": _as_prior(prior_dispatch_version, "prior_dispatch_version"),
                "route_id": _as_text(route_id, "route_id"),
                "route_version": _as_int(route_version, "route_version", 1),
                "request_id": _as_text(request_id, "request_id"),
                "request_version": _as_int(request_version, "request_version", 1),
                "lender_library_id": _as_library(lender_library_id, "lender_library_id"),
                "borrower_library_id": _as_library(borrower_library_id, "borrower_library_id"),
                "item_barcode": _as_text(item_barcode, "item_barcode"),
                "title_id": _as_text(title_id, "title_id"),
                "dispatch_date": _as_calendar_date(dispatch_date, "dispatch_date"),
                "due_date": _as_calendar_date(due_date, "due_date"),
                "package_count": _as_int(package_count, "package_count", 1),
                "status": _as_enum(status, ("READY_FOR_PICKUP", "CANCELLED"), "status"),
            }
            if values["lender_library_id"] == values["borrower_library_id"]:
                raise _Refusal(
                    "invalid_argument",
                    "lender_library_id and borrower_library_id must identify different libraries",
                    "borrower_library_id",
                )

            version = values["dispatch_version"]
            if version == 1:
                if values["prior_dispatch_version"] is not None:
                    raise _Refusal(
                        "invalid_prior_version",
                        f"prior_dispatch_version must be null on version 1 of dispatch_id {values['dispatch_id']}",
                        "prior_dispatch_version",
                    )
            elif values["prior_dispatch_version"] != version - 1:
                raise _Refusal(
                    "invalid_prior_version",
                    f"prior_dispatch_version must be {version - 1} for version {version} of "
                    f"dispatch_id {values['dispatch_id']}; got {values['prior_dispatch_version']!r}",
                    "prior_dispatch_version",
                )

            key = f"{values['dispatch_id']}#{version}"
            stored = self.config.loan_dispatch_versions.get(key)
            if stored is not None:
                if _wire_values(stored, LOAN_DISPATCH_WIRE_FIELDS) == values:
                    raise _Refusal(
                        "duplicate_import",
                        f"Exact duplicate import for dispatch_id {values['dispatch_id']} version {version}",
                        "dispatch_id",
                    )
                raise _Refusal(
                    "immutable_version_conflict",
                    f"dispatch_id {values['dispatch_id']} version {version} was already received with "
                    "different wire values; a received version is immutable, so Ridgeway must send a "
                    "higher dispatch_version",
                    "dispatch_version",
                )

            rows = self._loan_versions(values["dispatch_id"])
            for row in rows:
                for name in LOAN_DISPATCH_FIXED_FIELDS:
                    if values[name] != getattr(row, name):
                        raise _Refusal(
                            "fixed_field_conflict",
                            f"{name} is fixed for dispatch_id {values['dispatch_id']}: version "
                            f"{row.dispatch_version} has {getattr(row, name)!r} but this version sends "
                            f"{values[name]!r}; Ridgeway must cancel and reissue under a new dispatch_id",
                            name,
                        )
            if values["status"] == "READY_FOR_PICKUP":
                cancelled = [
                    r for r in rows
                    if r.status == "CANCELLED" and r.dispatch_version < version
                ]
                if cancelled:
                    raise _Refusal(
                        "illegal_transition",
                        f"dispatch_id {values['dispatch_id']} was cancelled at version "
                        f"{cancelled[0].dispatch_version}; version {version} cannot return it to "
                        "READY_FOR_PICKUP",
                        "status",
                    )

            current_version = max((r.dispatch_version for r in rows), default=0)
            if version >= current_version:
                self._check_source_date(
                    "LOAN_DISPATCH", values["dispatch_id"], "dispatch_date", values["dispatch_date"]
                )

            record = ReceivedLoanDispatch(**values, received_at=self._now_wire())
            self.config.loan_dispatch_versions[key] = record
            if record.status == "CANCELLED":
                self._maybe_create_exception(
                    "LOAN_DISPATCH", record.dispatch_id, record.dispatch_version,
                    "POST_PICKUP_CANCELLATION",
                )
            return _wire_values(record, LOAN_DISPATCH_WIRE_FIELDS)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"loan dispatch rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    @tool
    def import_return_dispatch(
        self,
        return_id: str,
        return_version: int,
        prior_return_version: Optional[int],
        dispatch_id: str,
        dispatch_version: int,
        request_id: str,
        request_version: int,
        item_barcode: str,
        returned_by_library_id: str,
        return_date: str,
        package_count: int,
        status: Literal["READY_FOR_PICKUP", "WITHDRAWN"],
    ) -> dict:
        """Import one version of Vernon Public Library's return dispatch wire.

        Accepted only when the cited loan dispatch version was received and a current
        non-retired DELIVERED loan delivery exists for the same dispatch_id, request_id and
        item_barcode. No custody transfer occurs on import; a WITHDRAWN version is terminal.

        Args:
            return_id: Vernon return dispatch business key, fixed for the life of the return.
            return_version: Positive version starting at 1.
            prior_return_version: Null for version 1, otherwise exactly version - 1.
            dispatch_id: Original loan dispatch ID that Badger received.
            dispatch_version: Loan-dispatch version cited by Vernon; must have been received.
            request_id: Original ILL request reference; fixed for this return.
            request_version: Request version cited by Vernon, preserved verbatim.
            item_barcode: Returning item identifier; must match the delivered item and the loan dispatch.
            returned_by_library_id: VPL-01 or RUL-02; must equal the loan dispatch borrower.
            return_date: YYYY-MM-DD America/Chicago date the borrower released the item.
            package_count: Declared package count, at least 1.
            status: READY_FOR_PICKUP or WITHDRAWN (terminal for the return_id).

        Returns:
            The stored return-dispatch wire object exactly as received, including
            prior_return_version, or an error object with code delivered_loan_required,
            dispatch_not_found, duplicate_import, immutable_version_conflict,
            illegal_transition, time_order_violation, library_mismatch,
            fixed_field_conflict or invalid_argument. A version that would become current is
            refused when its return_date would fall after the America/Chicago date of an ACTIVE
            return pickup or an exported return delivery handoff.
        """
        try:
            values = {
                "return_id": _as_text(return_id, "return_id"),
                "return_version": _as_int(return_version, "return_version", 1),
                "prior_return_version": _as_prior(prior_return_version, "prior_return_version"),
                "dispatch_id": _as_text(dispatch_id, "dispatch_id"),
                "dispatch_version": _as_int(dispatch_version, "dispatch_version", 1),
                "request_id": _as_text(request_id, "request_id"),
                "request_version": _as_int(request_version, "request_version", 1),
                "item_barcode": _as_text(item_barcode, "item_barcode"),
                "returned_by_library_id": _as_library(returned_by_library_id, "returned_by_library_id"),
                "return_date": _as_calendar_date(return_date, "return_date"),
                "package_count": _as_int(package_count, "package_count", 1),
                "status": _as_enum(status, ("READY_FOR_PICKUP", "WITHDRAWN"), "status"),
            }

            version = values["return_version"]
            if version == 1:
                if values["prior_return_version"] is not None:
                    raise _Refusal(
                        "invalid_prior_version",
                        f"prior_return_version must be null on version 1 of return_id {values['return_id']}",
                        "prior_return_version",
                    )
            elif values["prior_return_version"] != version - 1:
                raise _Refusal(
                    "invalid_prior_version",
                    f"prior_return_version must be {version - 1} for version {version} of "
                    f"return_id {values['return_id']}; got {values['prior_return_version']!r}",
                    "prior_return_version",
                )

            key = f"{values['return_id']}#{version}"
            stored = self.config.return_dispatch_versions.get(key)
            if stored is not None:
                if _wire_values(stored, RETURN_DISPATCH_WIRE_FIELDS) == values:
                    raise _Refusal(
                        "duplicate_import",
                        f"Exact duplicate import for return_id {values['return_id']} version {version}",
                        "return_id",
                    )
                raise _Refusal(
                    "immutable_version_conflict",
                    f"return_id {values['return_id']} version {version} was already received with "
                    "different wire values; a received version is immutable, so Vernon must send a "
                    "higher return_version",
                    "return_version",
                )

            rows = self._return_versions(values["return_id"])
            for row in rows:
                for name in RETURN_DISPATCH_FIXED_FIELDS:
                    if values[name] != getattr(row, name):
                        raise _Refusal(
                            "fixed_field_conflict",
                            f"{name} is fixed for return_id {values['return_id']}: version "
                            f"{row.return_version} has {getattr(row, name)!r} but this version sends "
                            f"{values[name]!r}; Vernon must withdraw and reissue under a new return_id",
                            name,
                        )

            dispatch_rows = self._loan_versions(values["dispatch_id"])
            if not dispatch_rows:
                raise _Refusal(
                    "dispatch_not_found",
                    f"loan dispatch {values['dispatch_id']} has not been received from Ridgeway, so "
                    f"return_id {values['return_id']} cannot be accepted",
                    "dispatch_id",
                )
            cited = next(
                (r for r in dispatch_rows if r.dispatch_version == values["dispatch_version"]), None
            )
            if cited is None:
                raise _Refusal(
                    "dispatch_not_found",
                    f"dispatch_id {values['dispatch_id']} version {values['dispatch_version']} was never "
                    f"received; known versions are {sorted(r.dispatch_version for r in dispatch_rows)}",
                    "dispatch_version",
                )

            delivery = self._live_loan_delivery(
                values["dispatch_id"], values["request_id"], values["item_barcode"]
            )
            if delivery is None:
                raise _Refusal(
                    "delivered_loan_required",
                    f"no current non-retired DELIVERED loan delivery exists for dispatch_id "
                    f"{values['dispatch_id']}, request_id {values['request_id']} and item_barcode "
                    f"{values['item_barcode']}; Badger cannot accept a return for an item it never delivered",
                    "dispatch_id",
                )
            if values["returned_by_library_id"] != cited.borrower_library_id:
                raise _Refusal(
                    "library_mismatch",
                    f"returned_by_library_id {values['returned_by_library_id']!r} must equal loan dispatch "
                    f"{values['dispatch_id']} v{cited.dispatch_version} borrower_library_id "
                    f"{cited.borrower_library_id!r}",
                    "returned_by_library_id",
                )
            if values["returned_by_library_id"] != delivery.delivered_to_library_id:
                raise _Refusal(
                    "library_mismatch",
                    f"returned_by_library_id {values['returned_by_library_id']!r} must equal delivery "
                    f"{delivery.delivery_id} delivered_to_library_id {delivery.delivered_to_library_id!r}",
                    "returned_by_library_id",
                )
            if date.fromisoformat(values["return_date"]) < _chicago_date(
                _parse_instant(delivery.delivered_at)
            ):
                raise _Refusal(
                    "time_order_violation",
                    f"return_date {values['return_date']} must not be before the America/Chicago date of "
                    f"loan delivery {delivery.delivery_id} delivered_at {delivery.delivered_at}",
                    "return_date",
                )

            if values["status"] == "READY_FOR_PICKUP":
                withdrawn = [
                    r for r in rows
                    if r.status == "WITHDRAWN" and r.return_version < version
                ]
                if withdrawn:
                    raise _Refusal(
                        "illegal_transition",
                        f"return_id {values['return_id']} was withdrawn at version "
                        f"{withdrawn[0].return_version}; version {version} cannot return it to "
                        "READY_FOR_PICKUP",
                        "status",
                    )

            current_version = max((r.return_version for r in rows), default=0)
            if version >= current_version:
                self._check_source_date(
                    "RETURN_DISPATCH", values["return_id"], "return_date", values["return_date"]
                )

            record = ReceivedReturnDispatch(**values, received_at=self._now_wire())
            self.config.return_dispatch_versions[key] = record
            if record.status == "WITHDRAWN":
                self._maybe_create_exception(
                    "RETURN_DISPATCH", record.return_id, record.return_version,
                    "POST_PICKUP_WITHDRAWAL",
                )
            return _wire_values(record, RETURN_DISPATCH_WIRE_FIELDS)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"return dispatch rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    # ------------------------------------------------------------------ #
    # local pickup evidence
    # ------------------------------------------------------------------ #
    @tool
    def record_loan_pickup(
        self,
        dispatch_id: str,
        picked_up_at: str,
        picked_up_from: str,
        condition_at_pickup: Literal["GOOD", "DAMAGED"],
        package_count_actual: int,
        recorded_by: str,
    ) -> dict:
        """Record the physical pickup of a current READY_FOR_PICKUP loan dispatch.

        Custody passes from Ridgeway Library to Badger Courier at pickup, which authorizes
        a loan delivery confirmation. At most one ACTIVE pickup exists per dispatch, and a
        VOIDED pickup is retained audit; the pickup instant must not be after the environment
        clock and its America/Chicago date must not be before the dispatch dispatch_date.

        Args:
            dispatch_id: Loan dispatch ID from import_loan_dispatch or list_loan_dispatches.
            picked_up_at: Exact pickup instant as YYYY-MM-DDTHH:MM:SSZ, at or before current_time.
            picked_up_from: Display label of the lender desk; not a shared site code.
            condition_at_pickup: GOOD or DAMAGED; MISSING means no item is present and is refused.
            package_count_actual: Actual packages received, at least 1.
            recorded_by: Local staff, vehicle or dispatch reference.

        Returns:
            The stored pickup with its new pickup_id, local_state ACTIVE, void fields null,
            derived declared_package_count and package_count_matches, or an error object with
            code dispatch_not_found, dispatch_not_ready, pickup_exists, time_order_violation or
            invalid_argument.
        """
        try:
            dispatch_id = _as_text(dispatch_id, "dispatch_id")
            picked_up_at = _as_instant(picked_up_at, "picked_up_at")
            picked_up_from = _as_text(picked_up_from, "picked_up_from")
            recorded_by = _as_text(recorded_by, "recorded_by")
            condition_at_pickup = _as_enum(
                condition_at_pickup, ("GOOD", "DAMAGED"), "condition_at_pickup"
            )
            package_count_actual = _as_int(package_count_actual, "package_count_actual", 1)

            current = self._current_loan(dispatch_id)
            if current is None:
                raise _Refusal(
                    "dispatch_not_found",
                    f"loan dispatch {dispatch_id} has not been received from Ridgeway",
                    "dispatch_id",
                )
            if current.status != "READY_FOR_PICKUP":
                raise _Refusal(
                    "dispatch_not_ready",
                    f"loan dispatch {dispatch_id} is {current.status} at version "
                    f"{current.dispatch_version}; only a current READY_FOR_PICKUP dispatch can be picked up",
                    "dispatch_id",
                )
            if self._active_pickup("LOAN_DISPATCH", dispatch_id) is not None:
                raise _Refusal(
                    "pickup_exists",
                    f"an ACTIVE loan pickup is already recorded for dispatch_id {dispatch_id}; use "
                    "amend_custody_pickup to correct it or void_custody_pickup to retire it",
                    "dispatch_id",
                )
            picked = _parse_instant(picked_up_at)
            if picked > self._now():
                raise _Refusal(
                    "time_order_violation",
                    f"picked_up_at {picked_up_at} must be at or before current_time "
                    f"{self._now_wire()}",
                    "picked_up_at",
                )
            if _chicago_date(picked) < date.fromisoformat(current.dispatch_date):
                raise _Refusal(
                    "time_order_violation",
                    f"picked_up_at {picked_up_at} is before dispatch_date {current.dispatch_date} "
                    "in America/Chicago",
                    "picked_up_at",
                )

            pickup_id, new_seq = self._pickup_id_candidate()
            record = CustodyPickup(
                pickup_id=pickup_id,
                subject_type="LOAN_DISPATCH",
                subject_id=dispatch_id,
                subject_version=current.dispatch_version,
                picked_up_at=picked_up_at,
                picked_up_from=picked_up_from,
                condition_at_pickup=condition_at_pickup,
                package_count_actual=package_count_actual,
                recorded_by=recorded_by,
                recorded_at=self._now_wire(),
                amended_at=None,
                local_state="ACTIVE",
                voided_at=None,
                void_reason=None,
            )
            self.config.pickups[pickup_id] = record
            self.config.pickup_seq = new_seq
            return self._pickup_view(record)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"pickup rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    @tool
    def record_return_pickup(
        self,
        return_id: str,
        picked_up_at: str,
        picked_up_from: str,
        condition_at_pickup: Literal["GOOD", "DAMAGED"],
        package_count_actual: int,
        recorded_by: str,
    ) -> dict:
        """Record the physical pickup of a current READY_FOR_PICKUP return dispatch.

        Custody passes from the borrower back to Badger Courier at pickup, which authorizes a
        return delivery. At most one ACTIVE pickup exists per return, and a VOIDED pickup is
        retained audit; the pickup instant must not be after the environment clock and its
        America/Chicago date must not be before the return_date.

        Args:
            return_id: Return dispatch ID from import_return_dispatch or list_return_dispatches.
            picked_up_at: Exact pickup instant as YYYY-MM-DDTHH:MM:SSZ, at or before current_time.
            picked_up_from: Display label of the borrower desk; not a shared site code.
            condition_at_pickup: GOOD or DAMAGED; MISSING means no item is present and is refused.
            package_count_actual: Actual packages received, at least 1.
            recorded_by: Local staff, vehicle or dispatch reference.

        Returns:
            The stored pickup with its new pickup_id, local_state ACTIVE, void fields null,
            derived declared_package_count and package_count_matches, or an error object with
            code return_dispatch_not_found, return_not_ready, pickup_exists, time_order_violation
            or invalid_argument.
        """
        try:
            return_id = _as_text(return_id, "return_id")
            picked_up_at = _as_instant(picked_up_at, "picked_up_at")
            picked_up_from = _as_text(picked_up_from, "picked_up_from")
            recorded_by = _as_text(recorded_by, "recorded_by")
            condition_at_pickup = _as_enum(
                condition_at_pickup, ("GOOD", "DAMAGED"), "condition_at_pickup"
            )
            package_count_actual = _as_int(package_count_actual, "package_count_actual", 1)

            current = self._current_return(return_id)
            if current is None:
                raise _Refusal(
                    "return_dispatch_not_found",
                    f"return dispatch {return_id} has not been received from Vernon Public Library",
                    "return_id",
                )
            if current.status != "READY_FOR_PICKUP":
                raise _Refusal(
                    "return_not_ready",
                    f"return dispatch {return_id} is {current.status} at version "
                    f"{current.return_version}; only a current READY_FOR_PICKUP return can be picked up",
                    "return_id",
                )
            if self._active_pickup("RETURN_DISPATCH", return_id) is not None:
                raise _Refusal(
                    "pickup_exists",
                    f"an ACTIVE return pickup is already recorded for return_id {return_id}; use "
                    "amend_custody_pickup to correct it or void_custody_pickup to retire it",
                    "return_id",
                )
            picked = _parse_instant(picked_up_at)
            if picked > self._now():
                raise _Refusal(
                    "time_order_violation",
                    f"picked_up_at {picked_up_at} must be at or before current_time "
                    f"{self._now_wire()}",
                    "picked_up_at",
                )
            if _chicago_date(picked) < date.fromisoformat(current.return_date):
                raise _Refusal(
                    "time_order_violation",
                    f"picked_up_at {picked_up_at} is before return_date {current.return_date} "
                    "in America/Chicago",
                    "picked_up_at",
                )

            pickup_id, new_seq = self._pickup_id_candidate()
            record = CustodyPickup(
                pickup_id=pickup_id,
                subject_type="RETURN_DISPATCH",
                subject_id=return_id,
                subject_version=current.return_version,
                picked_up_at=picked_up_at,
                picked_up_from=picked_up_from,
                condition_at_pickup=condition_at_pickup,
                package_count_actual=package_count_actual,
                recorded_by=recorded_by,
                recorded_at=self._now_wire(),
                amended_at=None,
                local_state="ACTIVE",
                voided_at=None,
                void_reason=None,
            )
            self.config.pickups[pickup_id] = record
            self.config.pickup_seq = new_seq
            return self._pickup_view(record)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"pickup rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    # ------------------------------------------------------------------ #
    # outbound wires
    # ------------------------------------------------------------------ #
    @tool
    def export_delivery_confirmation(
        self,
        dispatch_id: str,
        delivered_at: str,
        received_by: str,
        condition: Literal["GOOD", "DAMAGED", "MISSING"],
        delivery_id: Optional[str] = None,
    ) -> dict:
        """Export the loan delivery confirmation wire to Vernon Public Library.

        Requires a current READY_FOR_PICKUP loan dispatch with a recorded loan pickup. Badger
        derives dispatch_id, dispatch_version, request_id, request_version,
        delivered_to_library_id and item_barcode from the dispatch; the caller supplies the
        handoff instant, receiving desk label and handoff condition. Custody passes to the
        borrower when the wire is exported.

        Args:
            dispatch_id: Loan dispatch ID with a recorded pickup.
            delivered_at: Exact handoff instant as YYYY-MM-DDTHH:MM:SSZ; at or after the pickup
                and at or before current_time.
            received_by: Display label of the receiving desk; non-empty, not a shared site code.
            condition: GOOD, DAMAGED or MISSING condition at handoff.
            delivery_id: Omit for the first export; supply the current loan delivery ID from
                list_delivery_confirmations to export a corrected next version.

        Returns:
            The exported delivery wire version including prior_delivery_version, or an error
            object with code dispatch_not_ready, no_recorded_pickup, duplicate_export,
            delivery_not_found, time_order_violation or invalid_argument.
        """
        try:
            dispatch_id = _as_text(dispatch_id, "dispatch_id")
            delivered_at = _as_instant(delivered_at, "delivered_at")
            received_by = _as_text(received_by, "received_by")
            condition = _as_enum(condition, ("GOOD", "DAMAGED", "MISSING"), "condition")
            correction_id = None if delivery_id is None else _as_text(delivery_id, "delivery_id")

            current = self._current_loan(dispatch_id)
            if current is None:
                raise _Refusal(
                    "dispatch_not_found",
                    f"loan dispatch {dispatch_id} has not been received from Ridgeway",
                    "dispatch_id",
                )
            if current.status != "READY_FOR_PICKUP":
                raise _Refusal(
                    "dispatch_not_ready",
                    f"loan dispatch {dispatch_id} is {current.status} at version "
                    f"{current.dispatch_version}; a cancelled dispatch cannot be delivered",
                    "dispatch_id",
                )
            if self._has_exception("LOAN_DISPATCH", dispatch_id):
                raise _Refusal(
                    "dispatch_not_ready",
                    f"loan dispatch {dispatch_id} was cancelled after Badger picked it up; the item "
                    "remains in Badger custody as a local exception and no delivery can be exported",
                    "dispatch_id",
                )
            pickup = self._active_pickup("LOAN_DISPATCH", dispatch_id)
            if pickup is None:
                raise _Refusal(
                    "no_recorded_pickup",
                    f"no ACTIVE loan pickup is recorded for dispatch_id {dispatch_id}; "
                    "record_loan_pickup must be called before a delivery confirmation can be exported",
                    "dispatch_id",
                )

            handed_off = _parse_instant(delivered_at)
            if handed_off > self._now():
                raise _Refusal(
                    "time_order_violation",
                    f"delivered_at {delivered_at} is after current_time {self._now_wire()}",
                    "delivered_at",
                )
            if handed_off < _parse_instant(pickup.picked_up_at):
                raise _Refusal(
                    "time_order_violation",
                    f"delivered_at {delivered_at} is before the pickup instant "
                    f"{pickup.picked_up_at} for dispatch_id {dispatch_id}",
                    "delivered_at",
                )
            if _chicago_date(handed_off) < date.fromisoformat(current.dispatch_date):
                raise _Refusal(
                    "time_order_violation",
                    f"delivered_at {delivered_at} is before dispatch_date {current.dispatch_date} "
                    "in America/Chicago",
                    "delivered_at",
                )

            existing = self._live_loan_delivery(dispatch_id)
            if correction_id is None:
                if existing is not None:
                    raise _Refusal(
                        "duplicate_export",
                        f"loan delivery {existing.delivery_id} v{existing.delivery_version} is already "
                        f"current and exported for dispatch_id {dispatch_id}; supply delivery_id to "
                        "export a corrected version",
                        "dispatch_id",
                    )
                new_id = self._alloc_delivery_id()
                new_version = 1
                prior_version: Optional[int] = None
            else:
                rows = self._delivery_versions(correction_id)
                if not rows:
                    raise _Refusal(
                        "delivery_not_found",
                        f"loan delivery {correction_id} has not been exported",
                        "delivery_id",
                    )
                latest = max(rows, key=lambda r: r.delivery_version)
                if latest.dispatch_id != dispatch_id:
                    raise _Refusal(
                        "delivery_not_current",
                        f"loan delivery {correction_id} v{latest.delivery_version} belongs to dispatch_id "
                        f"{latest.dispatch_id!r}, not {dispatch_id!r}; a delivery cannot be moved to "
                        "another dispatch",
                        "delivery_id",
                    )
                if latest.local_state != "EXPORTED":
                    raise _Refusal(
                        "delivery_retired",
                        f"loan delivery {correction_id} v{latest.delivery_version} is {latest.local_state} "
                        "and cannot be corrected; export a new delivery instead",
                        "delivery_id",
                    )
                new_id = latest.delivery_id
                new_version = latest.delivery_version + 1
                prior_version = latest.delivery_version

            for open_return in self._all_current_return_dispatches():
                if open_return.dispatch_id != dispatch_id:
                    continue
                if open_return.item_barcode != current.item_barcode:
                    continue
                if open_return.status != "READY_FOR_PICKUP":
                    continue
                if _chicago_date(handed_off) > date.fromisoformat(open_return.return_date):
                    raise _Refusal(
                        "time_order_violation",
                        f"delivered_at {delivered_at} is after return_id {open_return.return_id} "
                        f"return_date {open_return.return_date} in America/Chicago; the return must be "
                        "withdrawn before the loan delivery can be corrected past that date",
                        "delivered_at",
                    )

            record = LoanDeliveryConfirmation(
                delivery_id=new_id,
                delivery_version=new_version,
                prior_delivery_version=prior_version,
                dispatch_id=current.dispatch_id,
                dispatch_version=current.dispatch_version,
                request_id=current.request_id,
                request_version=current.request_version,
                delivered_to_library_id=current.borrower_library_id,
                delivered_at=delivered_at,
                received_by=received_by,
                item_barcode=current.item_barcode,
                condition=condition,
                status="DELIVERED",
                local_state="EXPORTED",
                exported_at=self._now_wire(),
                retired_at=None,
                retirement_reason=None,
            )
            self.config.delivery_versions[f"{new_id}#{new_version}"] = record
            return _wire_values(record, LOAN_DELIVERY_WIRE_FIELDS)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"delivery confirmation rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    @tool
    def export_return_delivery(
        self,
        return_id: str,
        delivered_at: str,
        received_by: str,
        condition: Literal["GOOD", "DAMAGED", "MISSING"],
        return_delivery_id: Optional[str] = None,
    ) -> dict:
        """Export the return delivery wire to Ridgeway Library.

        Requires a current READY_FOR_PICKUP return dispatch, a recorded return pickup and a
        current non-retired DELIVERED loan delivery for the same dispatch, request and barcode.
        Badger copies the return-dispatch references and the item barcode, derives
        delivered_to_library_id from the original loan dispatch lender, and the caller supplies
        the handoff instant, receiving desk label and condition. Custody passes to the lender.

        Args:
            return_id: Return dispatch ID with a recorded return pickup.
            delivered_at: Exact return handoff instant as YYYY-MM-DDTHH:MM:SSZ; at or after the
                pickup and at or before current_time.
            received_by: Display label of the lender receiving desk; non-empty.
            condition: GOOD, DAMAGED or MISSING condition at return handoff.
            return_delivery_id: Omit for the first export; supply the current return delivery ID
                from list_return_deliveries to export a corrected next version.

        Returns:
            The exported return delivery wire version including prior_return_delivery_version,
            or an error object with code return_not_ready, no_recorded_pickup,
            delivered_loan_required, duplicate_export, return_delivery_not_found,
            time_order_violation or invalid_argument.
        """
        try:
            return_id = _as_text(return_id, "return_id")
            delivered_at = _as_instant(delivered_at, "delivered_at")
            received_by = _as_text(received_by, "received_by")
            condition = _as_enum(condition, ("GOOD", "DAMAGED", "MISSING"), "condition")
            correction_id = (
                None if return_delivery_id is None else _as_text(return_delivery_id, "return_delivery_id")
            )

            current = self._current_return(return_id)
            if current is None:
                raise _Refusal(
                    "return_dispatch_not_found",
                    f"return dispatch {return_id} has not been received from Vernon Public Library",
                    "return_id",
                )
            if current.status != "READY_FOR_PICKUP":
                raise _Refusal(
                    "return_not_ready",
                    f"return dispatch {return_id} is {current.status} at version "
                    f"{current.return_version}; a withdrawn return cannot be delivered",
                    "return_id",
                )
            if self._has_exception("RETURN_DISPATCH", return_id):
                raise _Refusal(
                    "return_not_ready",
                    f"return dispatch {return_id} was withdrawn after Badger picked it up; the item "
                    "remains in Badger custody as a local exception and no return delivery can be exported",
                    "return_id",
                )
            pickup = self._active_pickup("RETURN_DISPATCH", return_id)
            if pickup is None:
                raise _Refusal(
                    "no_recorded_pickup",
                    f"no ACTIVE return pickup is recorded for return_id {return_id}; "
                    "record_return_pickup must be called before a return delivery can be exported",
                    "return_id",
                )
            delivery = self._live_loan_delivery(
                current.dispatch_id, current.request_id, current.item_barcode
            )
            if delivery is None:
                raise _Refusal(
                    "delivered_loan_required",
                    f"no current non-retired DELIVERED loan delivery exists for dispatch_id "
                    f"{current.dispatch_id}, request_id {current.request_id} and item_barcode "
                    f"{current.item_barcode}",
                    "return_id",
                )

            handed_off = _parse_instant(delivered_at)
            if handed_off > self._now():
                raise _Refusal(
                    "time_order_violation",
                    f"delivered_at {delivered_at} is after current_time {self._now_wire()}",
                    "delivered_at",
                )
            if handed_off < _parse_instant(pickup.picked_up_at):
                raise _Refusal(
                    "time_order_violation",
                    f"delivered_at {delivered_at} is before the return pickup instant "
                    f"{pickup.picked_up_at} for return_id {return_id}",
                    "delivered_at",
                )
            if _chicago_date(handed_off) < date.fromisoformat(current.return_date):
                raise _Refusal(
                    "time_order_violation",
                    f"delivered_at {delivered_at} is before return_date {current.return_date} "
                    "in America/Chicago",
                    "delivered_at",
                )

            loan_dispatch = self._current_loan(current.dispatch_id)
            cited = next(
                (
                    r for r in self._loan_versions(current.dispatch_id)
                    if r.dispatch_version == current.dispatch_version
                ),
                None,
            )
            lender_source = cited if cited is not None else loan_dispatch
            if lender_source is None:
                raise _Refusal(
                    "dispatch_not_found",
                    f"loan dispatch {current.dispatch_id} referenced by return_id {return_id} is not in state",
                    "dispatch_id",
                )

            existing = self._live_return_delivery(return_id)
            if correction_id is None:
                if existing is not None:
                    raise _Refusal(
                        "duplicate_export",
                        f"return delivery {existing.return_delivery_id} v"
                        f"{existing.return_delivery_version} is already current and exported for "
                        f"return_id {return_id}; supply return_delivery_id to export a corrected version",
                        "return_id",
                    )
                new_id = self._alloc_return_delivery_id()
                new_version = 1
                prior_version: Optional[int] = None
            else:
                rows = self._return_delivery_versions(correction_id)
                if not rows:
                    raise _Refusal(
                        "return_delivery_not_found",
                        f"return delivery {correction_id} has not been exported",
                        "return_delivery_id",
                    )
                latest = max(rows, key=lambda r: r.return_delivery_version)
                if latest.return_id != return_id:
                    raise _Refusal(
                        "return_delivery_not_current",
                        f"return delivery {correction_id} v{latest.return_delivery_version} belongs to "
                        f"return_id {latest.return_id!r}, not {return_id!r}",
                        "return_delivery_id",
                    )
                if latest.local_state != "EXPORTED":
                    raise _Refusal(
                        "return_delivery_retired",
                        f"return delivery {correction_id} v{latest.return_delivery_version} is "
                        f"{latest.local_state} and cannot be corrected; export a new return delivery instead",
                        "return_delivery_id",
                    )
                new_id = latest.return_delivery_id
                new_version = latest.return_delivery_version + 1
                prior_version = latest.return_delivery_version

            record = ReturnDelivery(
                return_delivery_id=new_id,
                return_delivery_version=new_version,
                prior_return_delivery_version=prior_version,
                return_id=current.return_id,
                return_version=current.return_version,
                dispatch_id=current.dispatch_id,
                dispatch_version=current.dispatch_version,
                request_id=current.request_id,
                request_version=current.request_version,
                delivered_to_library_id=lender_source.lender_library_id,
                delivered_at=delivered_at,
                received_by=received_by,
                item_barcode=current.item_barcode,
                condition=condition,
                status="DELIVERED",
                local_state="EXPORTED",
                exported_at=self._now_wire(),
                retired_at=None,
                retirement_reason=None,
            )
            self.config.return_delivery_versions[f"{new_id}#{new_version}"] = record
            return _wire_values(record, RETURN_DELIVERY_WIRE_FIELDS)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"return delivery rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    # ------------------------------------------------------------------ #
    # local maintenance
    # ------------------------------------------------------------------ #
    @tool
    def amend_custody_pickup(
        self,
        subject_type: Literal["LOAN_DISPATCH", "RETURN_DISPATCH"],
        subject_id: str,
        picked_up_at: Optional[str] = None,
        picked_up_from: Optional[str] = None,
        condition_at_pickup: Optional[Literal["GOOD", "DAMAGED"]] = None,
        package_count_actual: Optional[int] = None,
        recorded_by: Optional[str] = None,
    ) -> dict:
        """Correct local pickup evidence without changing any peer wire or exported delivery.

        Supply at least one field to change. The pickup is updated in place and its amended_at
        is stamped with current_time; a corrected pickup instant must stay at or before
        current_time, on or after the source dispatch or return date in America/Chicago, and not
        after any already exported delivery for the same subject. Only an ACTIVE pickup can be
        amended; a mistaken subject is retired with void_custody_pickup and a new pickup is
        recorded under the correct dispatch or return.

        Args:
            subject_type: LOAN_DISPATCH or RETURN_DISPATCH.
            subject_id: dispatch_id or return_id whose ACTIVE pickup is being corrected.
            picked_up_at: Corrected pickup instant as YYYY-MM-DDTHH:MM:SSZ.
            picked_up_from: Corrected display label of the pickup desk.
            condition_at_pickup: Corrected pickup condition, GOOD or DAMAGED.
            package_count_actual: Corrected actual package count, at least 1.
            recorded_by: Corrected local staff, vehicle or dispatch reference.

        Returns:
            The amended pickup with its pickup_id, local_state, void fields, derived
            declared_package_count and package_count_matches, or an error object with code
            pickup_not_found, pickup_not_active, time_order_violation or invalid_argument.
        """
        try:
            subject_type = _as_enum(
                subject_type, ("LOAN_DISPATCH", "RETURN_DISPATCH"), "subject_type"
            )
            subject_id = _as_text(subject_id, "subject_id")
            pickup = self._active_pickup(subject_type, subject_id)
            if pickup is None:
                voided = [
                    p for p in self._pickups_for_subject(subject_type, subject_id)
                    if p.local_state == "VOIDED"
                ]
                if voided:
                    raise _Refusal(
                        "pickup_not_active",
                        f"the pickup for {subject_type} {subject_id} is VOIDED (pickup_id "
                        f"{voided[0].pickup_id}); a voided pickup cannot be amended, so record a "
                        "new pickup under the correct dispatch or return instead",
                        "subject_id",
                    )
                raise _Refusal(
                    "pickup_not_found",
                    f"no custody pickup is recorded for {subject_type} {subject_id}",
                    "subject_id",
                )

            updates: Dict[str, object] = {}
            if picked_up_at is not None:
                updates["picked_up_at"] = _as_instant(picked_up_at, "picked_up_at")
            if picked_up_from is not None:
                updates["picked_up_from"] = _as_text(picked_up_from, "picked_up_from")
            if condition_at_pickup is not None:
                updates["condition_at_pickup"] = _as_enum(
                    condition_at_pickup, ("GOOD", "DAMAGED"), "condition_at_pickup"
                )
            if package_count_actual is not None:
                updates["package_count_actual"] = _as_int(
                    package_count_actual, "package_count_actual", 1
                )
            if recorded_by is not None:
                updates["recorded_by"] = _as_text(recorded_by, "recorded_by")
            if not updates:
                raise _Refusal(
                    "invalid_argument",
                    "supply at least one of picked_up_at, picked_up_from, condition_at_pickup, "
                    "package_count_actual or recorded_by",
                )

            if subject_type == "LOAN_DISPATCH":
                source = self._current_loan(subject_id)
                source_date = source.dispatch_date if source is not None else None
                outbound = self._live_loan_delivery(subject_id)
                outbound_at = outbound.delivered_at if outbound is not None else None
            else:
                source = self._current_return(subject_id)
                source_date = source.return_date if source is not None else None
                outbound = self._live_return_delivery(subject_id)
                outbound_at = outbound.delivered_at if outbound is not None else None

            if "picked_up_at" in updates:
                instant_text = str(updates["picked_up_at"])
                instant = _parse_instant(instant_text)
                if instant > self._now():
                    raise _Refusal(
                        "time_order_violation",
                        f"picked_up_at {instant_text} must be at or before current_time "
                        f"{self._now_wire()}",
                        "picked_up_at",
                    )
                if source_date is not None and _chicago_date(instant) < date.fromisoformat(source_date):
                    raise _Refusal(
                        "time_order_violation",
                        f"picked_up_at {instant_text} is before the source date {source_date} "
                        "in America/Chicago",
                        "picked_up_at",
                    )
                if outbound_at is not None and instant > _parse_instant(outbound_at):
                    raise _Refusal(
                        "time_order_violation",
                        f"picked_up_at {instant_text} is after the exported handoff instant "
                        f"{outbound_at} for {subject_type} {subject_id}",
                        "picked_up_at",
                    )

            merged = pickup.model_dump()
            merged.update(updates)
            merged["amended_at"] = self._now_wire()
            amended = CustodyPickup(**merged)
            self.config.pickups[pickup.pickup_id] = amended
            return self._pickup_view(amended)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"pickup amendment rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    @tool
    def void_custody_pickup(
        self,
        pickup_id: str,
        reason: Literal["WRONG_SUBJECT", "DUPLICATE", "RECORDED_IN_ERROR"],
    ) -> dict:
        """Void a mis-keyed ACTIVE pickup with audit, freeing its subject for a new pickup.

        The voided record keeps its original subject, pickup details, void timestamp and void
        reason as local audit, blocks nothing, and no cancellation wire is sent. If a current
        non-retired loan or return delivery already exists for the pickup's subject,
        retire_outbound_delivery must be used first, after which this pickup can be voided and
        the correct dispatch or return receives a new ACTIVE pickup.

        Args:
            pickup_id: Local pickup key PUP-YYYY-NNNN from record_loan_pickup,
                record_return_pickup, amend_custody_pickup or get_custody_pickup.
            reason: WRONG_SUBJECT, DUPLICATE or RECORDED_IN_ERROR.

        Returns:
            The stored pickup with local_state VOIDED, voided_at, void_reason, all original
            pickup and subject fields, derived declared_package_count and package_count_matches,
            or an error object with code pickup_not_found, pickup_not_active,
            retirement_blocked or invalid_argument.
        """
        try:
            pickup_id = _as_text(pickup_id, "pickup_id")
            reason = _as_enum(
                reason, ("WRONG_SUBJECT", "DUPLICATE", "RECORDED_IN_ERROR"), "reason"
            )
            pickup = self.config.pickups.get(pickup_id)
            if pickup is None:
                raise _Refusal(
                    "pickup_not_found",
                    f"pickup {pickup_id} does not exist; read pickup keys with get_custody_pickup",
                    "pickup_id",
                )
            if pickup.local_state != "ACTIVE":
                raise _Refusal(
                    "pickup_not_active",
                    f"pickup {pickup_id} is already {pickup.local_state} with reason "
                    f"{pickup.void_reason!r} and cannot be voided again",
                    "pickup_id",
                )
            if self._has_subject_outbound(pickup.subject_type, pickup.subject_id):
                raise _Refusal(
                    "retirement_blocked",
                    f"pickup {pickup_id} cannot be voided while a current non-retired outbound "
                    f"delivery exists for {pickup.subject_type} {pickup.subject_id}; retire that "
                    "delivery with retire_outbound_delivery first",
                    "pickup_id",
                )

            merged = pickup.model_dump()
            merged.update(
                local_state="VOIDED", voided_at=self._now_wire(), void_reason=reason
            )
            voided = CustodyPickup(**merged)
            self.config.pickups[pickup_id] = voided
            return self._pickup_view(voided)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"pickup void rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    @tool
    def retire_outbound_delivery(
        self,
        delivery_type: Literal["LOAN_DELIVERY", "RETURN_DELIVERY"],
        delivery_id: str,
        reason: Literal["WRONG_DISPATCH", "MISDELIVERED", "DUPLICATE"],
    ) -> dict:
        """Locally retire an exported delivery or return delivery without sending a cancellation.

        The wire values are unchanged and the record stays readable through the corresponding get
        and list tools, but a retired record no longer satisfies any custody precondition. A loan
        delivery cannot be retired while a current READY_FOR_PICKUP return dispatch for the same
        loan dispatch, request and item barcode exists, or while a current non-retired return
        delivery depends on it.

        Args:
            delivery_type: LOAN_DELIVERY or RETURN_DELIVERY.
            delivery_id: Current delivery_id or return_delivery_id from the corresponding list tool.
            reason: WRONG_DISPATCH, MISDELIVERED or DUPLICATE.

        Returns:
            The stored record with its wire values plus local_state RETIRED, retired_at,
            retirement_reason, is_current and current_version, or an error object with code
            delivery_not_found, already_retired, retirement_blocked or invalid_argument.
        """
        try:
            delivery_type = _as_enum(
                delivery_type, ("LOAN_DELIVERY", "RETURN_DELIVERY"), "delivery_type"
            )
            delivery_id = _as_text(delivery_id, "delivery_id")
            reason = _as_enum(
                reason, ("WRONG_DISPATCH", "MISDELIVERED", "DUPLICATE"), "reason"
            )
            stamped = self._now_wire()

            if delivery_type == "LOAN_DELIVERY":
                latest = self._current_delivery(delivery_id)
                if latest is None:
                    raise _Refusal(
                        "delivery_not_found",
                        f"loan delivery {delivery_id} has not been exported",
                        "delivery_id",
                    )
                if latest.local_state != "EXPORTED":
                    raise _Refusal(
                        "already_retired",
                        f"loan delivery {delivery_id} v{latest.delivery_version} is already "
                        f"{latest.local_state} with reason {latest.retirement_reason!r}",
                        "delivery_id",
                    )
                for open_return in self._all_current_return_dispatches():
                    if (
                        open_return.status == "READY_FOR_PICKUP"
                        and open_return.dispatch_id == latest.dispatch_id
                        and open_return.item_barcode == latest.item_barcode
                    ):
                        raise _Refusal(
                            "retirement_blocked",
                            f"loan delivery {delivery_id} cannot be retired while return dispatch "
                            f"{open_return.return_id} v{open_return.return_version} is current and "
                            "READY_FOR_PICKUP; import its withdrawal first",
                            "delivery_id",
                        )
                for dependent in self._all_current_return_deliveries():
                    if (
                        dependent.local_state == "EXPORTED"
                        and dependent.dispatch_id == latest.dispatch_id
                        and dependent.item_barcode == latest.item_barcode
                    ):
                        raise _Refusal(
                            "retirement_blocked",
                            f"loan delivery {delivery_id} cannot be retired while return delivery "
                            f"{dependent.return_delivery_id} v{dependent.return_delivery_version} "
                            "depends on it; retire that return delivery first",
                            "delivery_id",
                        )
                merged = latest.model_dump()
                merged.update(
                    local_state="RETIRED", retired_at=stamped, retirement_reason=reason
                )
                updated = LoanDeliveryConfirmation(**merged)
                self.config.delivery_versions[
                    f"{delivery_id}#{updated.delivery_version}"
                ] = updated
                return self._delivery_view(updated)

            latest_return = self._current_return_delivery(delivery_id)
            if latest_return is None:
                raise _Refusal(
                    "return_delivery_not_found",
                    f"return delivery {delivery_id} has not been exported",
                    "delivery_id",
                )
            if latest_return.local_state != "EXPORTED":
                raise _Refusal(
                    "already_retired",
                    f"return delivery {delivery_id} v{latest_return.return_delivery_version} is "
                    f"already {latest_return.local_state} with reason "
                    f"{latest_return.retirement_reason!r}",
                    "delivery_id",
                )
            merged = latest_return.model_dump()
            merged.update(local_state="RETIRED", retired_at=stamped, retirement_reason=reason)
            updated_return = ReturnDelivery(**merged)
            self.config.return_delivery_versions[
                f"{delivery_id}#{updated_return.return_delivery_version}"
            ] = updated_return
            return self._return_delivery_view(updated_return)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return _Refusal("invalid_argument", f"retirement rejected: {exc.errors()[0].get('msg', 'invalid value')}").envelope()

    # ------------------------------------------------------------------ #
    # reads
    # ------------------------------------------------------------------ #
    @tool
    def get_loan_dispatch(self, dispatch_id: str, dispatch_version: Optional[int] = None) -> dict:
        """Read one stored version of a received Ridgeway loan dispatch.

        Args:
            dispatch_id: Loan dispatch business key from import_loan_dispatch.
            dispatch_version: Optional stored version; omit to read the current highest version.

        Returns:
            Every loan-dispatch wire value plus received_at, is_current and current_version, or an
            error object with code dispatch_not_found.
        """
        try:
            dispatch_id = _as_text(dispatch_id, "dispatch_id")
            rows = self._loan_versions(dispatch_id)
            if not rows:
                raise _Refusal(
                    "dispatch_not_found",
                    f"loan dispatch {dispatch_id} has not been received from Ridgeway",
                    "dispatch_id",
                )
            if dispatch_version is None:
                record = max(rows, key=lambda r: r.dispatch_version)
            else:
                wanted = _as_int(dispatch_version, "dispatch_version", 1)
                record = next((r for r in rows if r.dispatch_version == wanted), None)
                if record is None:
                    raise _Refusal(
                        "dispatch_not_found",
                        f"loan dispatch {dispatch_id} version {wanted} was never received; stored "
                        f"versions are {sorted(r.dispatch_version for r in rows)}",
                        "dispatch_version",
                    )
            return self._loan_dispatch_view(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_loan_dispatches(self, limit: int = 50, offset: int = 0) -> dict:
        """List current and historical received loan dispatch versions.

        Args:
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Object with items ordered by dispatch_id and descending dispatch_version, each holding
            every wire value plus received_at, is_current and current_version, and the paging
            fields total, limit and offset.
        """
        try:
            limit = _as_int(limit, "limit", 1)
            offset = _as_int(offset, "offset", 0)
            if limit > 200:
                raise _Refusal("invalid_argument", "limit must be between 1 and 200", "limit")
            rows = sorted(
                self.config.loan_dispatch_versions.values(),
                key=lambda r: (r.dispatch_id, -r.dispatch_version),
            )
            page = rows[offset: offset + limit]
            return {
                "items": [self._loan_dispatch_view(r) for r in page],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_return_dispatch(self, return_id: str, return_version: Optional[int] = None) -> dict:
        """Read one stored version of a received Vernon return dispatch.

        Args:
            return_id: Return dispatch business key from import_return_dispatch.
            return_version: Optional stored version; omit to read the current highest version.

        Returns:
            Every return-dispatch wire value plus received_at, is_current and current_version, or
            an error object with code return_dispatch_not_found.
        """
        try:
            return_id = _as_text(return_id, "return_id")
            rows = self._return_versions(return_id)
            if not rows:
                raise _Refusal(
                    "return_dispatch_not_found",
                    f"return dispatch {return_id} has not been received from Vernon Public Library",
                    "return_id",
                )
            if return_version is None:
                record = max(rows, key=lambda r: r.return_version)
            else:
                wanted = _as_int(return_version, "return_version", 1)
                record = next((r for r in rows if r.return_version == wanted), None)
                if record is None:
                    raise _Refusal(
                        "return_dispatch_not_found",
                        f"return dispatch {return_id} version {wanted} was never received; stored "
                        f"versions are {sorted(r.return_version for r in rows)}",
                        "return_version",
                    )
            return self._return_dispatch_view(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_return_dispatches(self, limit: int = 50, offset: int = 0) -> dict:
        """List current and historical received return dispatch versions.

        Args:
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Object with items ordered by return_id and descending return_version, each holding every
            wire value plus received_at, is_current and current_version, and the paging fields
            total, limit and offset.
        """
        try:
            limit = _as_int(limit, "limit", 1)
            offset = _as_int(offset, "offset", 0)
            if limit > 200:
                raise _Refusal("invalid_argument", "limit must be between 1 and 200", "limit")
            rows = sorted(
                self.config.return_dispatch_versions.values(),
                key=lambda r: (r.return_id, -r.return_version),
            )
            page = rows[offset: offset + limit]
            return {
                "items": [self._return_dispatch_view(r) for r in page],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_delivery_confirmation(
        self, delivery_id: str, delivery_version: Optional[int] = None
    ) -> dict:
        """Read one exported version of a loan delivery confirmation.

        Args:
            delivery_id: Loan delivery business key from export_delivery_confirmation.
            delivery_version: Optional stored version; omit to read the current highest version.

        Returns:
            Every loan-delivery wire value plus exported_at, local_state, retired_at,
            retirement_reason, is_current and current_version, or an error object with code
            delivery_not_found.
        """
        try:
            delivery_id = _as_text(delivery_id, "delivery_id")
            rows = self._delivery_versions(delivery_id)
            if not rows:
                raise _Refusal(
                    "delivery_not_found",
                    f"loan delivery {delivery_id} has not been exported",
                    "delivery_id",
                )
            if delivery_version is None:
                record = max(rows, key=lambda r: r.delivery_version)
            else:
                wanted = _as_int(delivery_version, "delivery_version", 1)
                record = next((r for r in rows if r.delivery_version == wanted), None)
                if record is None:
                    raise _Refusal(
                        "delivery_not_found",
                        f"loan delivery {delivery_id} version {wanted} was never exported; stored "
                        f"versions are {sorted(r.delivery_version for r in rows)}",
                        "delivery_version",
                    )
            return self._delivery_view(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_delivery_confirmations(self, limit: int = 50, offset: int = 0) -> dict:
        """List current and historical exported loan delivery versions.

        Args:
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Object with items ordered by delivery_id and descending delivery_version, each holding
            every wire value plus exported_at, local_state, retired_at, retirement_reason,
            is_current and current_version, and the paging fields total, limit and offset.
        """
        try:
            limit = _as_int(limit, "limit", 1)
            offset = _as_int(offset, "offset", 0)
            if limit > 200:
                raise _Refusal("invalid_argument", "limit must be between 1 and 200", "limit")
            rows = sorted(
                self.config.delivery_versions.values(),
                key=lambda r: (r.delivery_id, -r.delivery_version),
            )
            page = rows[offset: offset + limit]
            return {
                "items": [self._delivery_view(r) for r in page],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_return_delivery(
        self, return_delivery_id: str, return_delivery_version: Optional[int] = None
    ) -> dict:
        """Read one exported version of a return delivery.

        Args:
            return_delivery_id: Return delivery business key from export_return_delivery.
            return_delivery_version: Optional stored version; omit to read the current highest version.

        Returns:
            Every return-delivery wire value plus exported_at, local_state, retired_at,
            retirement_reason, is_current and current_version, or an error object with code
            return_delivery_not_found.
        """
        try:
            return_delivery_id = _as_text(return_delivery_id, "return_delivery_id")
            rows = self._return_delivery_versions(return_delivery_id)
            if not rows:
                raise _Refusal(
                    "return_delivery_not_found",
                    f"return delivery {return_delivery_id} has not been exported",
                    "return_delivery_id",
                )
            if return_delivery_version is None:
                record = max(rows, key=lambda r: r.return_delivery_version)
            else:
                wanted = _as_int(return_delivery_version, "return_delivery_version", 1)
                record = next(
                    (r for r in rows if r.return_delivery_version == wanted), None
                )
                if record is None:
                    raise _Refusal(
                        "return_delivery_not_found",
                        f"return delivery {return_delivery_id} version {wanted} was never exported; "
                        f"stored versions are "
                        f"{sorted(r.return_delivery_version for r in rows)}",
                        "return_delivery_version",
                    )
            return self._return_delivery_view(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_return_deliveries(self, limit: int = 50, offset: int = 0) -> dict:
        """List current and historical exported return delivery versions.

        Args:
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Object with items ordered by return_delivery_id and descending
            return_delivery_version, each holding every wire value plus exported_at, local_state,
            retired_at, retirement_reason, is_current and current_version, and the paging fields
            total, limit and offset.
        """
        try:
            limit = _as_int(limit, "limit", 1)
            offset = _as_int(offset, "offset", 0)
            if limit > 200:
                raise _Refusal("invalid_argument", "limit must be between 1 and 200", "limit")
            rows = sorted(
                self.config.return_delivery_versions.values(),
                key=lambda r: (r.return_delivery_id, -r.return_delivery_version),
            )
            page = rows[offset: offset + limit]
            return {
                "items": [self._return_delivery_view(r) for r in page],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_custody_pickup(
        self,
        subject_type: Optional[Literal["LOAN_DISPATCH", "RETURN_DISPATCH"]] = None,
        subject_id: Optional[str] = None,
        pickup_id: Optional[str] = None,
    ) -> dict:
        """Read a custody pickup by pickup_id, or the ACTIVE pickup for a subject.

        Args:
            subject_type: LOAN_DISPATCH or RETURN_DISPATCH; required when pickup_id is omitted.
            subject_id: dispatch_id or return_id; required when pickup_id is omitted.
            pickup_id: Local pickup key PUP-YYYY-NNNN; when supplied, returns that record whether
                ACTIVE or VOIDED and the subject arguments are ignored.

        Returns:
            The pickup fields plus local_state, voided_at, void_reason, declared_package_count
            from the current source record and package_count_matches, or an error object with
            code pickup_not_found or invalid_argument. A subject with only VOIDED pickups must be
            read by pickup_id.
        """
        try:
            if pickup_id is not None:
                wanted = _as_text(pickup_id, "pickup_id")
                pickup = self.config.pickups.get(wanted)
                if pickup is None:
                    raise _Refusal(
                        "pickup_not_found",
                        f"pickup {wanted} does not exist",
                        "pickup_id",
                    )
                return self._pickup_view(pickup)

            if subject_type is None or subject_id is None:
                raise _Refusal(
                    "invalid_argument",
                    "supply pickup_id, or both subject_type and subject_id",
                    "subject_type" if subject_type is None else "subject_id",
                )
            resolved_type = _as_enum(
                subject_type, ("LOAN_DISPATCH", "RETURN_DISPATCH"), "subject_type"
            )
            resolved_id = _as_text(subject_id, "subject_id")
            pickup = self._active_pickup(resolved_type, resolved_id)
            if pickup is None:
                raise _Refusal(
                    "pickup_not_found",
                    f"no ACTIVE custody pickup is recorded for {resolved_type} {resolved_id}; "
                    "voided pickups are readable by pickup_id",
                    "subject_id",
                )
            return self._pickup_view(pickup)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_custody_exceptions(
        self,
        subject_type: Optional[Literal["LOAN_DISPATCH", "RETURN_DISPATCH"]] = None,
        subject_id: Optional[str] = None,
        kind: Optional[Literal["POST_PICKUP_CANCELLATION", "POST_PICKUP_WITHDRAWAL"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local post-pickup cancellation or withdrawal exceptions.

        Args:
            subject_type: Optional filter, LOAN_DISPATCH or RETURN_DISPATCH.
            subject_id: Optional filter by dispatch_id or return_id.
            kind: Optional filter, POST_PICKUP_CANCELLATION or POST_PICKUP_WITHDRAWAL.
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Object with items ordered by exception_id, each holding exception_id, subject_type,
            subject_id, subject_version, kind, recorded_at and blocks_export true, and the paging
            fields total, limit and offset.
        """
        try:
            if subject_type is not None:
                subject_type = _as_enum(
                    subject_type, ("LOAN_DISPATCH", "RETURN_DISPATCH"), "subject_type"
                )
            if subject_id is not None:
                subject_id = _as_text(subject_id, "subject_id")
            if kind is not None:
                kind = _as_enum(
                    kind,
                    ("POST_PICKUP_CANCELLATION", "POST_PICKUP_WITHDRAWAL"),
                    "kind",
                )
            limit = _as_int(limit, "limit", 1)
            offset = _as_int(offset, "offset", 0)
            if limit > 200:
                raise _Refusal("invalid_argument", "limit must be between 1 and 200", "limit")
            rows = sorted(
                self.config.custody_exceptions.values(), key=lambda r: r.exception_id
            )
            if subject_type is not None:
                rows = [r for r in rows if r.subject_type == subject_type]
            if subject_id is not None:
                rows = [r for r in rows if r.subject_id == subject_id]
            if kind is not None:
                rows = [r for r in rows if r.kind == kind]
            page = rows[offset: offset + limit]
            return {
                "items": [self._exception_view(r) for r in page],
                "total": len(rows),
                "limit": limit,
                "offset": offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = BadgerCourier
