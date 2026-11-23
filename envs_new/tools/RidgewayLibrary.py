"""Ridgeway Library (RUL-02) access-services environment for the Driftless Consortium.

Ridgeway imports consortium-routed ILL requests, exports versioned loan dispatches to
Badger Courier, imports courier return deliveries and records local check-in, condition
and custody for its own catalog copies.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Closed vocabularies and shared constants
# --------------------------------------------------------------------------- #

FORMATS = ("BOOK", "DVD", "SCORE", "MAP", "KIT")
PRIORITIES = ("STANDARD", "RUSH")
CONDITIONS = ("GOOD", "DAMAGED", "MISSING")
ROUTE_STATUSES = ("ROUTED", "WITHDRAWN", "CANCELLED", "EXPIRED")
DISPATCH_STATUSES = ("READY_FOR_PICKUP", "CANCELLED")
RECEIPT_STATUSES = ("ACTIVE", "STALE", "SUPERSEDED", "VOIDED")

RIDGEWAY_LIBRARY_ID = "RUL-02"
RIDGEWAY_LIBRARY_NAME = "Ridgeway Library"
COURIER_LIBRARY_ID = "BCL-03"
CONSORTIUM_LIBRARY_ID = "DLC-01"
LENDING_POLICY_ID = "RUL-02-LENDING"

INITIAL_TIME = "2026-08-24T14:00:00Z"


# --------------------------------------------------------------------------- #
# Pure helpers: errors, validation, calendar arithmetic
# --------------------------------------------------------------------------- #

class _ToolError(Exception):
    """Internal controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("INVALID_FIELD", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("INVALID_FIELD", f"{field} must be an integer, got {value!r}.", field)
    return value


def _require_positive_int(value: object, field: str) -> int:
    number = _require_int(value, field)
    if number < 1:
        raise _ToolError("INVALID_FIELD", f"{field} must be a positive integer, got {number}.", field)
    return number


def _optional_text(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_text(value, field)


def _parse_date_field(value: object, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise _ToolError(
            "INVALID_DATE",
            f"{field} must be a calendar date in YYYY-MM-DD format, got {value!r}.",
            field,
        )
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise _ToolError(
            "INVALID_DATE",
            f"{field} {value!r} is not a valid calendar date; supply YYYY-MM-DD.",
            field,
        )


def _parse_instant_field(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} {value!r} is not an ISO 8601 timestamp; supply e.g. 2026-10-26T14:05:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC offset, e.g. 2026-10-26T14:05:00Z.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_local(instant: datetime) -> datetime:
    """Convert a UTC instant to America/Chicago wall time using the US DST rule."""
    year = instant.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2).day, 8, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1).day, 7, 0, tzinfo=timezone.utc)
    if dst_start <= instant < dst_end:
        return instant.astimezone(timezone(timedelta(hours=-5)))
    return instant.astimezone(timezone(timedelta(hours=-6)))


def _chicago_today(now_iso: str) -> date:
    return _chicago_local(_parse_instant_field(now_iso, "current_time")).date()


def _route_key(route_id: str, version: int) -> str:
    return f"{route_id}#{version}"


def _dispatch_key(dispatch_id: str, version: int) -> str:
    return f"{dispatch_id}#{version}"


def _delivery_key(return_delivery_id: str, version: int) -> str:
    return f"{return_delivery_id}#{version}"


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #

class Library(BaseModel):
    library_id: Literal["DLC-01", "VPL-01", "RUL-02", "BCL-03", "LUM-01"] = Field(
        ..., description="Shared partner identifier."
    )
    name: str = Field(..., description="Display name used on wires, e.g. Ridgeway Library.")
    kind: Literal[
        "CONSORTIUM", "PUBLIC_LIBRARY", "UNIVERSITY_LIBRARY", "COURIER", "VENDOR"
    ] = Field(..., description="Role class of the partner.")


class LendingPolicy(BaseModel):
    policy_id: str = Field(..., description="Local policy identifier, RUL-02-LENDING.")
    loan_period_days: int = Field(..., ge=1, description="Default loan period in America/Chicago calendar days.")
    renewals_permitted: bool = Field(..., description="False; this scope has no renewal wire.")
    non_circulating_formats: List[Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"]] = Field(
        ..., description="Format values excluded from lending."
    )
    default_package_count: int = Field(..., ge=1, description="Default number of physical packages per dispatch.")
    packaging_instructions: str = Field(..., description="Local courier packaging text.")


class CatalogCopy(BaseModel):
    item_barcode: str = Field(..., description="Ridgeway item identifier; travels on dispatch and return wires.")
    title_id: str = Field(..., description="Bibliographic identifier, e.g. OCLC-8842117.")
    title: str = Field(..., description="Catalog title.")
    author: str = Field(..., description="Catalog author.")
    format: Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"] = Field(..., description="Item format.")
    shelving_location: str = Field(..., description="Local shelving location.")
    circulating: bool = Field(
        ...,
        description=(
            "True only for copies eligible under lending policy; a damaged-review hold keeps this true "
            "while circulation_status is WITHDRAWN_REVIEW."
        ),
    )
    baseline_condition: Literal["GOOD", "DAMAGED"] = Field(
        ..., description="Condition noted before shipment."
    )
    circulation_status: Literal["CIRCULATING", "NON_CIRCULATING", "WITHDRAWN_REVIEW"] = Field(
        ...,
        description=(
            "Local circulation state of the copy: CIRCULATING and WITHDRAWN_REVIEW (damaged-review "
            "hold released by release_copy_to_circulation) for lending-eligible copies, "
            "NON_CIRCULATING otherwise."
        ),
    )
    custody_state: Literal["IN_LIBRARY", "OUT_ON_DISPATCH", "MISSING_EXCEPTION"] = Field(
        ..., description="Where the physical item is, from Ridgeway's point of view."
    )
    open_dispatch_id: Optional[str] = Field(
        default=None, description="Dispatch holding the copy out of Ridgeway custody, or null."
    )
    last_return_delivery_id: Optional[str] = Field(
        default=None, description="Most recent return delivery applied to this copy, or null."
    )


def _seed_libraries() -> Dict[str, Library]:
    rows = [
        Library(library_id=CONSORTIUM_LIBRARY_ID, name="Driftless Consortium", kind="CONSORTIUM"),
        Library(library_id="VPL-01", name="Vernon Public Library", kind="PUBLIC_LIBRARY"),
        Library(library_id=RIDGEWAY_LIBRARY_ID, name=RIDGEWAY_LIBRARY_NAME, kind="UNIVERSITY_LIBRARY"),
        Library(library_id=COURIER_LIBRARY_ID, name="Badger Courier", kind="COURIER"),
        Library(library_id="LUM-01", name="Lumen Content", kind="VENDOR"),
    ]
    return {row.library_id: row for row in rows}


def _seed_lending_policies() -> Dict[str, LendingPolicy]:
    policy = LendingPolicy(
        policy_id=LENDING_POLICY_ID,
        loan_period_days=28,
        renewals_permitted=False,
        non_circulating_formats=["SCORE", "MAP"],
        default_package_count=1,
        packaging_instructions=(
            "Bin-ready bundle; one loose rubber band; routing flag; ILL paging slip folded inside."
        ),
    )
    return {policy.policy_id: policy}


def _seed_catalog_copies() -> Dict[str, CatalogCopy]:
    rows = [
        CatalogCopy(
            item_barcode="39084012345678",
            title_id="OCLC-8842117",
            title="The Driftless Reader",
            author="Maya Kessler",
            format="BOOK",
            shelving_location="Access Services stacks",
            circulating=True,
            baseline_condition="GOOD",
            circulation_status="CIRCULATING",
            custody_state="IN_LIBRARY",
        ),
        CatalogCopy(
            item_barcode="39084012345679",
            title_id="OCLC-8842117",
            title="The Driftless Reader",
            author="Maya Kessler",
            format="BOOK",
            shelving_location="Access Services stacks",
            circulating=True,
            baseline_condition="GOOD",
            circulation_status="CIRCULATING",
            custody_state="IN_LIBRARY",
        ),
        CatalogCopy(
            item_barcode="39084012345001",
            title_id="OCLC-9922001",
            title="Vernon County Stories",
            author="Ellen Rusk",
            format="DVD",
            shelving_location="Media Collection",
            circulating=True,
            baseline_condition="GOOD",
            circulation_status="CIRCULATING",
            custody_state="IN_LIBRARY",
        ),
        CatalogCopy(
            item_barcode="39084012345002",
            title_id="OCLC-6633003",
            title="Wisconsin Geology Kit",
            author="Driftless Learning Collaborative",
            format="KIT",
            shelving_location="Youth Services",
            circulating=True,
            baseline_condition="GOOD",
            circulation_status="CIRCULATING",
            custody_state="IN_LIBRARY",
        ),
        CatalogCopy(
            item_barcode="39084012345999",
            title_id="OCLC-7712345",
            title="Driftless Area Topographic Survey",
            author="Wisconsin Geological Survey",
            format="MAP",
            shelving_location="Map Collection",
            circulating=False,
            baseline_condition="GOOD",
            circulation_status="NON_CIRCULATING",
            custody_state="IN_LIBRARY",
        ),
        CatalogCopy(
            item_barcode="39084012345003",
            title_id="OCLC-5511004",
            title="Prairie Songbook",
            author="Coulee Choral Society",
            format="SCORE",
            shelving_location="Music Collection",
            circulating=False,
            baseline_condition="GOOD",
            circulation_status="NON_CIRCULATING",
            custody_state="IN_LIBRARY",
        ),
    ]
    return {row.item_barcode: row for row in rows}


class RoutedRequest(BaseModel):
    route_id: str = Field(..., description="Consortium route business identifier, e.g. RTE-2026-0117.")
    route_version: int = Field(..., ge=1, description="Positive version of route_id; the highest received version is current.")
    request_id: str = Field(..., description="Consortium ILL request identifier, e.g. ILL-2026-0042.")
    request_version: int = Field(..., ge=1, description="Version of request_id known to the route.")
    lender_library_id: str = Field(..., description="Lender library identifier; Ridgeway accepts only RUL-02.")
    lender_library_name: str = Field(..., description="Lender display name.")
    borrower_library_id: str = Field(..., description="Borrower library identifier carried onto dispatches.")
    borrower_library_name: str = Field(..., description="Borrower display name.")
    title_id: str = Field(..., description="Requested bibliographic identifier, e.g. OCLC-8842117.")
    title: str = Field(..., description="Requested title.")
    author: str = Field(..., description="Requested author.")
    format: Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"] = Field(..., description="Requested format.")
    priority: Literal["STANDARD", "RUSH"] = Field(..., description="Consortium priority; not a due-date input.")
    needed_by: str = Field(..., description="America/Chicago calendar date wanted by the borrower; informational only.")
    status: Literal["ROUTED", "WITHDRAWN", "CANCELLED", "EXPIRED"] = Field(
        ..., description="Route status; only a current ROUTED version may be dispatched against."
    )
    prior_route_version: Optional[int] = Field(default=None, description="Immediately preceding route_version, null on v1.")
    received_at: str = Field(..., description="UTC instant at which Ridgeway imported this version.")
    is_current: bool = Field(..., description="True only for the highest received version of this route_id.")


class LoanDispatch(BaseModel):
    dispatch_id: str = Field(..., description="Ridgeway dispatch business identifier, e.g. DSP-2026-0088.")
    dispatch_version: int = Field(..., ge=1, description="Positive version of dispatch_id; highest is current.")
    route_id: str = Field(..., description="Fixed route identifier this dispatch fills.")
    route_version: int = Field(..., ge=1, description="Route version carried by this dispatch version.")
    request_id: str = Field(..., description="Fixed consortium request identifier.")
    request_version: int = Field(..., ge=1, description="Request version carried by this dispatch version.")
    lender_library_id: str = Field(..., description="RUL-02, derived from the route.")
    borrower_library_id: str = Field(..., description="Borrower library identifier, derived from the route.")
    item_barcode: str = Field(..., description="Fixed Ridgeway catalog copy barcode.")
    title_id: str = Field(..., description="Bibliographic identifier of the dispatched copy.")
    dispatch_date: str = Field(..., description="America/Chicago calendar date the package is prepared for courier pickup.")
    due_date: str = Field(..., description="America/Chicago calendar date due at the borrower; strictly after dispatch_date.")
    package_count: int = Field(..., ge=1, description="Positive count of physical packages in the dispatch.")
    status: Literal["READY_FOR_PICKUP", "CANCELLED"] = Field(..., description="Dispatch status; CANCELLED is terminal.")
    prior_dispatch_version: Optional[int] = Field(default=None, description="Immediately preceding dispatch_version, null on v1.")
    exported_at: str = Field(..., description="UTC instant at which this dispatch version was produced.")
    is_current: bool = Field(..., description="True only for the highest version of this dispatch_id.")


class ReturnDelivery(BaseModel):
    return_delivery_id: str = Field(..., description="Badger Courier business identifier, e.g. RDL-2026-0144.")
    return_delivery_version: int = Field(..., ge=1, description="Positive version of return_delivery_id; highest is current.")
    return_id: str = Field(..., description="Vernon-to-courier return dispatch identifier carried verbatim.")
    return_version: int = Field(..., ge=1, description="Version of return_id carried verbatim.")
    dispatch_id: str = Field(..., description="Ridgeway dispatch identifier this return delivery references.")
    dispatch_version: int = Field(..., ge=1, description="Dispatch version the courier references; may lag Ridgeway's current version.")
    request_id: str = Field(..., description="Consortium request identifier carried on the return delivery.")
    request_version: int = Field(..., ge=1, description="Request version carried on the return delivery.")
    delivered_to_library_id: str = Field(..., description="RUL-02; Ridgeway accepts only returns addressed to it.")
    delivered_at: str = Field(..., description="ISO 8601 UTC timestamp of courier delivery back to Ridgeway.")
    received_by: str = Field(..., description="Display label of the receiving desk, not a site code.")
    item_barcode: str = Field(..., description="Barcode of the item the courier returned.")
    condition: Literal["GOOD", "DAMAGED", "MISSING"] = Field(..., description="Condition reported by the courier.")
    status: Literal["DELIVERED"] = Field(..., description="DELIVERED for an accepted return-delivery attestation.")
    prior_return_delivery_version: Optional[int] = Field(
        default=None, description="Immediately preceding return_delivery_version, null on v1."
    )
    received_at: str = Field(..., description="UTC instant at which Ridgeway imported this version.")
    is_current: bool = Field(..., description="True only for the highest version of this return_delivery_id.")
    dispatch_found: bool = Field(..., description="True when the referenced dispatch_id exists in any stored dispatch version.")
    dispatch_version_mismatch: bool = Field(..., description="True when the referenced dispatch_version differs from the dispatch's current version.")
    barcode_mismatch_with_dispatch: bool = Field(..., description="True when the returned barcode differs from the dispatch's barcode.")


class ReturnReceipt(BaseModel):
    receipt_id: str = Field(..., description="Local receipt identifier, e.g. RCP-2026-0001.")
    return_delivery_id: str = Field(..., description="Return delivery checked in.")
    return_delivery_version: int = Field(..., ge=1, description="Current return_delivery_version consumed by this receipt.")
    dispatch_id: str = Field(..., description="Dispatch matched by the return delivery.")
    dispatch_version: int = Field(..., ge=1, description="Dispatch version carried by the return delivery.")
    request_id: str = Field(..., description="Request identifier carried by the return delivery.")
    request_version: int = Field(..., ge=1, description="Request version carried by the return delivery.")
    item_barcode: str = Field(..., description="Barcode reported by the courier.")
    condition: Literal["GOOD", "DAMAGED", "MISSING"] = Field(..., description="Condition reported by the courier.")
    disposition: Literal[
        "RETURNED_TO_CIRCULATION",
        "DAMAGED_REVIEW",
        "MISSING_EXCEPTION",
        "BARCODE_MISMATCH_EXCEPTION",
        "CANCELLED_DISPATCH_RETURN",
    ] = Field(..., description="Local check-in decision applied to the copy.")
    custody_restored: bool = Field(..., description="True when the copy returned to Ridgeway custody.")
    loan_closed: bool = Field(..., description="True only when a matching GOOD or DAMAGED return closes the loan.")
    dispatch_version_mismatch: bool = Field(..., description="True when the return delivery referenced an older dispatch version.")
    barcode_mismatch: bool = Field(..., description="True when the returned barcode differs from the dispatch's barcode.")
    checked_in_at: str = Field(..., description="UTC instant of the local receipt.")
    status: Literal["ACTIVE", "STALE", "SUPERSEDED", "VOIDED"] = Field(..., description="Receipt lifecycle status.")
    supersedes_receipt_id: Optional[str] = Field(default=None, description="Stale receipt replaced by this receipt, or null.")
    previous_custody_state: Optional[str] = Field(default=None, description="Custody snapshot used only by void_return_receipt.")
    previous_circulation_status: Optional[str] = Field(default=None, description="Circulation snapshot used only by void_return_receipt.")
    previous_open_dispatch_id: Optional[str] = Field(default=None, description="Open-dispatch snapshot used only by void_return_receipt.")
    previous_last_return_delivery_id: Optional[str] = Field(default=None, description="Last-return-delivery snapshot used only by void_return_receipt.")


class MainModel(BaseModel):
    current_time: str = Field(
        default=INITIAL_TIME,
        description="Current UTC instant used to stamp every record and to judge America/Chicago calendar dates.",
    )
    libraries: Dict[str, Library] = Field(default_factory=_seed_libraries, description="Shared partner identities keyed by library_id.")
    lending_policies: Dict[str, LendingPolicy] = Field(default_factory=_seed_lending_policies, description="Ridgeway lending policies keyed by policy_id.")
    catalog_copies: Dict[str, CatalogCopy] = Field(default_factory=_seed_catalog_copies, description="Ridgeway catalog copies keyed by item_barcode.")
    routed_requests: Dict[str, RoutedRequest] = Field(default_factory=dict, description="Imported route versions keyed by route_id#version.")
    loan_dispatches: Dict[str, LoanDispatch] = Field(default_factory=dict, description="Exported dispatch versions keyed by dispatch_id#version.")
    return_deliveries: Dict[str, ReturnDelivery] = Field(default_factory=dict, description="Imported return-delivery versions keyed by return_delivery_id#version.")
    return_receipts: Dict[str, ReturnReceipt] = Field(default_factory=dict, description="Local check-in receipts keyed by receipt_id.")
    dispatch_seq: int = Field(default=0, ge=0, description="Last dispatch sequence number issued by Ridgeway.")
    receipt_seq: int = Field(default=0, ge=0, description="Last local receipt sequence number issued by Ridgeway.")


# --------------------------------------------------------------------------- #
# Authoring policy and domain invariants
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": ["/libraries", "/lending_policies", "/catalog_copies"],
    "advance": ["/routed_requests", "/return_deliveries"],
    "protected": ["/current_time", "/dispatch_seq", "/receipt_seq"],
    "collections": {"/catalog_copies": {"key": "item_barcode"}},
}


def _check_version_chain(
    after_collection: dict,
    before_collection: dict,
    label: str,
    id_field: str,
    version_field: str,
    prior_field: str,
    fixed_fields: Tuple[str, ...],
) -> None:
    for key in sorted(after_collection):
        row = after_collection[key] or {}
        version = row.get(version_field)
        prior = row.get(prior_field)
        if version == 1:
            if prior is not None:
                raise ValueError(
                    f"{label}[{key}].{prior_field}: must be null when {version_field} is 1; got {prior!r}."
                )
        elif prior != version - 1:
            raise ValueError(
                f"{label}[{key}].{prior_field}: must be {version - 1} when {version_field} is {version}; got {prior!r}."
            )
    for key in sorted(before_collection):
        if key not in after_collection:
            raise ValueError(f"{label}[{key}]: committed evidence cannot be removed.")
        old = before_collection[key] or {}
        new = after_collection[key] or {}
        for field_name in (id_field, version_field, prior_field) + fixed_fields:
            if new.get(field_name) != old.get(field_name):
                raise ValueError(
                    f"{label}[{key}].{field_name}: committed evidence is immutable; {field_name} must stay "
                    f"{old.get(field_name)!r}, got {new.get(field_name)!r}."
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored state without mutating either input."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}.")

    libraries = after.get("libraries", {}) or {}
    if RIDGEWAY_LIBRARY_ID not in libraries:
        raise ValueError(
            "libraries: Ridgeway Library RUL-02 must exist; add /libraries/RUL-02 with "
            "name 'Ridgeway Library' and kind 'UNIVERSITY_LIBRARY'."
        )
    if COURIER_LIBRARY_ID not in libraries:
        raise ValueError(
            "libraries: Badger Courier BCL-03 must exist; add /libraries/BCL-03 with "
            "name 'Badger Courier' and kind 'COURIER'."
        )

    policies = after.get("lending_policies", {}) or {}
    excluded: List[str] = []
    for policy_id in sorted(policies):
        excluded = list((policies[policy_id] or {}).get("non_circulating_formats", []) or [])
        break

    dispatches = after.get("loan_dispatches", {}) or {}
    dispatches_by_id: Dict[str, List[dict]] = {}
    for key in sorted(dispatches):
        row = dispatches[key] or {}
        dispatches_by_id.setdefault(row.get("dispatch_id"), []).append(row)

    copies = after.get("catalog_copies", {}) or {}
    for barcode in sorted(copies):
        copy = copies[barcode] or {}
        fmt = copy.get("format")
        circulating = bool(copy.get("circulating"))
        circulation_status = copy.get("circulation_status")
        custody_state = copy.get("custody_state")
        open_dispatch_id = copy.get("open_dispatch_id")
        if fmt in excluded and circulating:
            raise ValueError(
                f"catalog_copies[{barcode}].circulating: format {fmt} is excluded by lending policy "
                f"{LENDING_POLICY_ID}, so circulating must be false with circulation_status "
                f"'NON_CIRCULATING'; got circulating=true."
            )
        if circulating and circulation_status not in ("CIRCULATING", "WITHDRAWN_REVIEW"):
            raise ValueError(
                f"catalog_copies[{barcode}].circulation_status: a circulating copy must be "
                f"'CIRCULATING' or 'WITHDRAWN_REVIEW' (the temporary damaged-review hold cleared by "
                f"release_copy_to_circulation); got {circulation_status!r}."
            )
        if not circulating and circulation_status == "CIRCULATING":
            raise ValueError(
                f"catalog_copies[{barcode}].circulation_status: a non-circulating copy cannot be "
                f"'CIRCULATING'; accepted values are 'NON_CIRCULATING' or 'WITHDRAWN_REVIEW'."
            )
        if custody_state == "IN_LIBRARY" and open_dispatch_id is not None:
            raise ValueError(
                f"catalog_copies[{barcode}].open_dispatch_id: a copy in IN_LIBRARY custody must have "
                f"open_dispatch_id null, got {open_dispatch_id!r}."
            )
        if open_dispatch_id is not None:
            rows = dispatches_by_id.get(open_dispatch_id)
            if not rows:
                raise ValueError(
                    f"catalog_copies[{barcode}].open_dispatch_id: {open_dispatch_id!r} has no dispatch "
                    f"row; author the dispatch first or set it to null."
                )
            if any(row.get("item_barcode") != barcode for row in rows):
                raise ValueError(
                    f"catalog_copies[{barcode}].open_dispatch_id: dispatch {open_dispatch_id} carries a "
                    f"different item_barcode; use a dispatch whose item_barcode is {barcode}."
                )

    if mode == "advance":
        routes = after.get("routed_requests", {}) or {}
        for key in sorted(routes):
            row = routes[key] or {}
            if row.get("lender_library_id") != RIDGEWAY_LIBRARY_ID:
                raise ValueError(
                    f"routed_requests[{key}].lender_library_id: Ridgeway stores only routes naming it as "
                    f"lender; accepted value is {RIDGEWAY_LIBRARY_ID}, got {row.get('lender_library_id')!r}."
                )
        _check_version_chain(
            routes,
            before.get("routed_requests", {}) or {},
            "routed_requests",
            "route_id",
            "route_version",
            "prior_route_version",
            ("request_id", "lender_library_id", "borrower_library_id"),
        )
        _check_version_chain(
            after.get("return_deliveries", {}) or {},
            before.get("return_deliveries", {}) or {},
            "return_deliveries",
            "return_delivery_id",
            "return_delivery_version",
            "prior_return_delivery_version",
            ("return_id", "dispatch_id", "request_id", "item_barcode"),
        )


# --------------------------------------------------------------------------- #
# Response serializers
# --------------------------------------------------------------------------- #

def _route_wire(rec: RoutedRequest) -> dict:
    return {
        "route_id": rec.route_id,
        "route_version": rec.route_version,
        "request_id": rec.request_id,
        "request_version": rec.request_version,
        "lender_library_id": rec.lender_library_id,
        "lender_library_name": rec.lender_library_name,
        "borrower_library_id": rec.borrower_library_id,
        "borrower_library_name": rec.borrower_library_name,
        "title_id": rec.title_id,
        "title": rec.title,
        "author": rec.author,
        "format": rec.format,
        "priority": rec.priority,
        "needed_by": rec.needed_by,
        "status": rec.status,
        "prior_route_version": rec.prior_route_version,
    }


def _dispatch_wire(rec: LoanDispatch) -> dict:
    return {
        "dispatch_id": rec.dispatch_id,
        "dispatch_version": rec.dispatch_version,
        "route_id": rec.route_id,
        "route_version": rec.route_version,
        "request_id": rec.request_id,
        "request_version": rec.request_version,
        "lender_library_id": rec.lender_library_id,
        "borrower_library_id": rec.borrower_library_id,
        "item_barcode": rec.item_barcode,
        "title_id": rec.title_id,
        "dispatch_date": rec.dispatch_date,
        "due_date": rec.due_date,
        "package_count": rec.package_count,
        "status": rec.status,
        "prior_dispatch_version": rec.prior_dispatch_version,
    }


def _delivery_wire(rec: ReturnDelivery) -> dict:
    return {
        "return_delivery_id": rec.return_delivery_id,
        "return_delivery_version": rec.return_delivery_version,
        "return_id": rec.return_id,
        "return_version": rec.return_version,
        "dispatch_id": rec.dispatch_id,
        "dispatch_version": rec.dispatch_version,
        "request_id": rec.request_id,
        "request_version": rec.request_version,
        "delivered_to_library_id": rec.delivered_to_library_id,
        "delivered_at": rec.delivered_at,
        "received_by": rec.received_by,
        "item_barcode": rec.item_barcode,
        "condition": rec.condition,
        "status": rec.status,
        "prior_return_delivery_version": rec.prior_return_delivery_version,
    }


def _receipt_public(rec: ReturnReceipt) -> dict:
    return {
        "receipt_id": rec.receipt_id,
        "return_delivery_id": rec.return_delivery_id,
        "return_delivery_version": rec.return_delivery_version,
        "dispatch_id": rec.dispatch_id,
        "dispatch_version": rec.dispatch_version,
        "request_id": rec.request_id,
        "request_version": rec.request_version,
        "item_barcode": rec.item_barcode,
        "condition": rec.condition,
        "disposition": rec.disposition,
        "custody_restored": rec.custody_restored,
        "loan_closed": rec.loan_closed,
        "dispatch_version_mismatch": rec.dispatch_version_mismatch,
        "barcode_mismatch": rec.barcode_mismatch,
        "checked_in_at": rec.checked_in_at,
        "status": rec.status,
        "supersedes_receipt_id": rec.supersedes_receipt_id,
    }


def _copy_public(rec: CatalogCopy) -> dict:
    return {
        "item_barcode": rec.item_barcode,
        "title_id": rec.title_id,
        "title": rec.title,
        "author": rec.author,
        "format": rec.format,
        "shelving_location": rec.shelving_location,
        "circulating": rec.circulating,
        "baseline_condition": rec.baseline_condition,
        "circulation_status": rec.circulation_status,
        "custody_state": rec.custody_state,
        "open_dispatch_id": rec.open_dispatch_id,
        "last_return_delivery_id": rec.last_return_delivery_id,
    }


def _validated(state: MainModel) -> MainModel:
    return MainModel(**state.model_dump())


def _allocate_dispatch_id(state: MainModel) -> str:
    taken = {row.dispatch_id for row in state.loan_dispatches.values()}
    seq = state.dispatch_seq
    while True:
        seq += 1
        candidate = f"DSP-2026-{seq:04d}"
        if candidate not in taken:
            state.dispatch_seq = seq
            return candidate


def _allocate_receipt_id(state: MainModel) -> str:
    taken = {row.receipt_id for row in state.return_receipts.values()}
    seq = state.receipt_seq
    while True:
        seq += 1
        candidate = f"RCP-2026-{seq:04d}"
        if candidate not in taken:
            state.receipt_seq = seq
            return candidate


def _restore_copy_snapshot(state: MainModel, receipt: ReturnReceipt) -> None:
    if receipt.previous_custody_state is None:
        return
    copy = state.catalog_copies.get(receipt.item_barcode)
    if copy is None:
        return
    copy.custody_state = receipt.previous_custody_state
    if receipt.previous_circulation_status is not None:
        copy.circulation_status = receipt.previous_circulation_status
    copy.open_dispatch_id = receipt.previous_open_dispatch_id
    copy.last_return_delivery_id = receipt.previous_last_return_delivery_id


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class RidgewayLibrary:
    """Ridgeway Library access-services desk for the Driftless Consortium."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ----------------------------- helpers ----------------------------- #

    def _lending_policy(self) -> LendingPolicy:
        for policy_id in sorted(self.config.lending_policies):
            return self.config.lending_policies[policy_id]
        raise _ToolError(
            "POLICY_MISSING",
            f"Ridgeway has no lending policy; restore {LENDING_POLICY_ID} in lending_policies.",
            "policy_id",
        )

    def _current_route(self, route_id: str) -> Optional[RoutedRequest]:
        rows = [row for row in self.config.routed_requests.values() if row.route_id == route_id]
        if not rows:
            return None
        rows.sort(key=lambda row: row.route_version)
        return rows[-1]

    def _dispatch_versions(self, dispatch_id: str) -> List[LoanDispatch]:
        rows = [row for row in self.config.loan_dispatches.values() if row.dispatch_id == dispatch_id]
        rows.sort(key=lambda row: row.dispatch_version)
        return rows

    def _delivery_versions(self, return_delivery_id: str) -> List[ReturnDelivery]:
        rows = [
            row
            for row in self.config.return_deliveries.values()
            if row.return_delivery_id == return_delivery_id
        ]
        rows.sort(key=lambda row: row.return_delivery_version)
        return rows

    def _current_dispatch_id_for_route(self, route_id: str) -> Optional[str]:
        open_ids: List[str] = []
        seen: List[str] = []
        for row in self.config.loan_dispatches.values():
            if row.dispatch_id not in seen:
                seen.append(row.dispatch_id)
        for dispatch_id in sorted(seen):
            versions = self._dispatch_versions(dispatch_id)
            if not versions:
                continue
            current = versions[-1]
            if current.route_id == route_id and current.status == "READY_FOR_PICKUP":
                open_ids.append(dispatch_id)
        return open_ids[0] if open_ids else None

    def _delivery_flags(self, rec: ReturnDelivery) -> Tuple[bool, bool, bool]:
        versions = self._dispatch_versions(rec.dispatch_id)
        if not versions:
            return False, False, False
        current = versions[-1]
        return (
            True,
            rec.dispatch_version != current.dispatch_version,
            rec.item_barcode != current.item_barcode,
        )

    def _delivery_row(self, rec: ReturnDelivery) -> dict:
        row = _delivery_wire(rec)
        found, version_mismatch, barcode_mismatch = self._delivery_flags(rec)
        row.update(
            {
                "received_at": rec.received_at,
                "is_current": rec.is_current,
                "dispatch_found": found,
                "dispatch_version_mismatch": version_mismatch,
                "barcode_mismatch_with_dispatch": barcode_mismatch,
            }
        )
        return row

    # ------------------------- inbound route wire ---------------------- #

    @tool
    def import_routed_request(
        self,
        route_id: str,
        route_version: int,
        request_id: str,
        request_version: int,
        lender_library_id: str,
        lender_library_name: str,
        borrower_library_id: str,
        borrower_library_name: str,
        title_id: str,
        title: str,
        author: str,
        format: Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"],
        priority: Literal["STANDARD", "RUSH"],
        needed_by: str,
        status: Literal["ROUTED", "WITHDRAWN", "CANCELLED", "EXPIRED"],
        prior_route_version: Optional[int] = None,
    ) -> dict:
        """Receive Driftless Consortium's versioned routed-request wire into Ridgeway's evidence store.

        Accepts the complete route wire as flat arguments and stores that version verbatim. The
        highest route_version received for a route_id becomes current; a later-arriving lower
        version is stored but is not current. Ridgeway accepts only routes whose
        lender_library_id is RUL-02, and the fixed keys request_id, lender_library_id and
        borrower_library_id must not change between versions.

        Args:
            route_id: Consortium route business identifier, e.g. RTE-2026-0117.
            route_version: Positive version of route_id; the highest received version is current.
            request_id: Consortium ILL request identifier, e.g. ILL-2026-0042.
            request_version: Positive version of request_id known to the route.
            lender_library_id: Lender library identifier; must be RUL-02.
            lender_library_name: Lender display name, e.g. Ridgeway Library.
            borrower_library_id: Borrower library identifier, e.g. VPL-01.
            borrower_library_name: Borrower display name, e.g. Vernon Public Library.
            title_id: Requested bibliographic identifier, e.g. OCLC-8842117.
            title: Requested title.
            author: Requested author.
            format: One of BOOK, DVD, SCORE, MAP, KIT.
            priority: STANDARD or RUSH; consortium context only.
            needed_by: America/Chicago calendar date YYYY-MM-DD; informational only.
            status: ROUTED, WITHDRAWN, CANCELLED or EXPIRED.
            prior_route_version: Immediately preceding route_version; null on v1.

        Returns:
            The stored route wire fields plus received_at and is_current. Use is_current to confirm
            the version that export_loan_dispatch will accept.
        """
        try:
            route_text = _require_text(route_id, "route_id")
            version = _require_positive_int(route_version, "route_version")
            request_text = _require_text(request_id, "request_id")
            request_ver = _require_positive_int(request_version, "request_version")
            lender_text = _require_text(lender_library_id, "lender_library_id")
            lender_name = _require_text(lender_library_name, "lender_library_name")
            borrower_text = _require_text(borrower_library_id, "borrower_library_id")
            borrower_name = _require_text(borrower_library_name, "borrower_library_name")
            title_id_text = _require_text(title_id, "title_id")
            title_text = _require_text(title, "title")
            author_text = _require_text(author, "author")
            needed_by_date = _parse_date_field(needed_by, "needed_by")

            if format not in FORMATS:
                raise _ToolError(
                    "INVALID_FORMAT",
                    f"format must be one of {', '.join(FORMATS)}; got {format!r}.",
                    "format",
                )
            if priority not in PRIORITIES:
                raise _ToolError(
                    "INVALID_PRIORITY",
                    f"priority must be one of {', '.join(PRIORITIES)}; got {priority!r}.",
                    "priority",
                )
            if status not in ROUTE_STATUSES:
                raise _ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(ROUTE_STATUSES)}; got {status!r}.",
                    "status",
                )
            if lender_text != RIDGEWAY_LIBRARY_ID:
                raise _ToolError(
                    "NOT_RIDGEWAY_LENDER",
                    f"Ridgeway accepts only routes naming it as lender; lender_library_id must be "
                    f"{RIDGEWAY_LIBRARY_ID}, got {lender_text!r}.",
                    "lender_library_id",
                )
            borrower = self.config.libraries.get(borrower_text)
            if borrower is None or borrower.kind not in ("PUBLIC_LIBRARY", "UNIVERSITY_LIBRARY"):
                raise _ToolError(
                    "UNKNOWN_BORROWER_LIBRARY",
                    f"borrower_library_id {borrower_text!r} is not a consortium member library; supply a "
                    f"library_id from list_reference_data such as VPL-01.",
                    "borrower_library_id",
                )

            if version == 1:
                if prior_route_version is not None:
                    raise _ToolError(
                        "INVALID_PRIOR_VERSION",
                        f"prior_route_version must be null when route_version is 1; got "
                        f"{prior_route_version!r}.",
                        "prior_route_version",
                    )
                prior = None
            else:
                prior = _require_int(prior_route_version, "prior_route_version")
                if prior != version - 1:
                    raise _ToolError(
                        "INVALID_PRIOR_VERSION",
                        f"prior_route_version must be {version - 1} when route_version is {version}; got "
                        f"{prior}.",
                        "prior_route_version",
                    )

            for existing in self.config.routed_requests.values():
                if existing.route_id != route_text:
                    continue
                if existing.route_version == version:
                    raise _ToolError(
                        "DUPLICATE_VERSION",
                        f"Route {route_text} version {version} has already been received.",
                        "route_version",
                    )
                if existing.request_id != request_text:
                    raise _ToolError(
                        "FIXED_FIELD_MISMATCH",
                        f"request_id is fixed at {existing.request_id} for route {route_text}; got "
                        f"{request_text!r}.",
                        "request_id",
                    )
                if existing.borrower_library_id != borrower_text:
                    raise _ToolError(
                        "FIXED_FIELD_MISMATCH",
                        f"borrower_library_id is fixed at {existing.borrower_library_id} for route "
                        f"{route_text}; got {borrower_text!r}.",
                        "borrower_library_id",
                    )

            candidate = self.config.model_copy(deep=True)
            candidate.routed_requests[_route_key(route_text, version)] = RoutedRequest(
                route_id=route_text,
                route_version=version,
                request_id=request_text,
                request_version=request_ver,
                lender_library_id=lender_text,
                lender_library_name=lender_name,
                borrower_library_id=borrower_text,
                borrower_library_name=borrower_name,
                title_id=title_id_text,
                title=title_text,
                author=author_text,
                format=format,
                priority=priority,
                needed_by=needed_by_date.isoformat(),
                status=status,
                prior_route_version=prior,
                received_at=candidate.current_time,
                is_current=True,
            )
            highest = 0
            for row in candidate.routed_requests.values():
                if row.route_id == route_text and row.route_version > highest:
                    highest = row.route_version
            for row in candidate.routed_requests.values():
                if row.route_id == route_text:
                    row.is_current = row.route_version == highest

            candidate = _validated(candidate)
            self.config = candidate
            stored = self.config.routed_requests[_route_key(route_text, version)]
            response = _route_wire(stored)
            response["received_at"] = stored.received_at
            response["is_current"] = stored.is_current
            return response
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            return _error(
                "INVALID_FIELD",
                f"The supplied values do not form a valid route record: {first.get('msg', 'invalid value')}.",
                None,
            )

    @tool
    def list_routed_requests(
        self,
        route_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> dict:
        """Read stored route versions by route_id or request_id.

        Returns every stored version ordered by route_id and route_version, each with its wire
        fields, the import stamp, currentness, and the current READY_FOR_PICKUP dispatch for that
        route (null when none). Filters combine with AND; reads never write.

        Args:
            route_id: Exact route business identifier to filter, e.g. RTE-2026-0117.
            request_id: Exact consortium request identifier to filter, e.g. ILL-2026-0042.

        Returns:
            A routes array of route rows plus total. Each row's is_current flags the version that
            export_loan_dispatch will accept, and current_dispatch_id shows any open dispatch.
        """
        try:
            route_filter = _optional_text(route_id, "route_id")
            request_filter = _optional_text(request_id, "request_id")
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)

        rows = [
            row
            for row in self.config.routed_requests.values()
            if (route_filter is None or row.route_id == route_filter)
            and (request_filter is None or row.request_id == request_filter)
        ]
        rows.sort(key=lambda row: (row.route_id, row.route_version))
        output = []
        for row in rows:
            item = _route_wire(row)
            item["received_at"] = row.received_at
            item["is_current"] = row.is_current
            item["current_dispatch_id"] = self._current_dispatch_id_for_route(row.route_id)
            output.append(item)
        return {"routes": output, "total": len(output)}

    # ------------------------- outbound dispatch wire ------------------ #

    @tool
    def export_loan_dispatch(
        self,
        route_id: str,
        item_barcode: str,
        dispatch_date: str,
        dispatch_id: Optional[str] = None,
        due_date: Optional[str] = None,
        package_count: Optional[int] = None,
        status: Optional[Literal["READY_FOR_PICKUP", "CANCELLED"]] = None,
    ) -> dict:
        """Export a versioned loan dispatch to Badger Courier for a current ROUTED route.

        Omit dispatch_id to create version 1 for a current ROUTED route assigned to RUL-02 and a
        circulating, in-library copy matching the route's title and format; the copy then leaves
        Ridgeway custody. Supply dispatch_id to issue the next complete version: mutable fields
        (dispatch_date, due_date, package_count, status) are corrected that way, while route_id and
        item_barcode are fixed. status CANCELLED cancels the dispatch terminally and releases the
        copy, but only when no return delivery exists for it; a mistyped barcode is repaired by
        cancelling and exporting a new dispatch_id.

        Args:
            route_id: Route business identifier; source is list_routed_requests.
            item_barcode: Ridgeway catalog copy barcode; source is list_catalog_copies.
            dispatch_date: America/Chicago date YYYY-MM-DD the package is prepared for pickup; not after today.
            dispatch_id: Omit to create a dispatch; supply an existing dispatch_id for a new version.
            due_date: America/Chicago date YYYY-MM-DD; omit to default to dispatch_date + 28 days on
                v1 or to retain the current due_date on a revision.
            package_count: Positive package count; omit to default to 1 on v1 or retain the current count.
            status: READY_FOR_PICKUP or CANCELLED; CANCELLED is terminal.

        Returns:
            The dispatch wire for the new version (dispatch_id, dispatch_version, prior_dispatch_version,
            terms and status). Read it back with list_loan_dispatches to see custody.
        """
        try:
            route_text = _require_text(route_id, "route_id")
            barcode = _require_text(item_barcode, "item_barcode")
            dispatch_date_value = _parse_date_field(dispatch_date, "dispatch_date")
            due_date_value = None if due_date is None else _parse_date_field(due_date, "due_date")
            package_value = (
                None if package_count is None else _require_positive_int(package_count, "package_count")
            )
            if status is not None and status not in DISPATCH_STATUSES:
                raise _ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(DISPATCH_STATUSES)}; got {status!r}.",
                    "status",
                )
            existing_id = _optional_text(dispatch_id, "dispatch_id")
            if existing_id is None:
                return self._export_new_dispatch(
                    route_text, barcode, dispatch_date_value, due_date_value, package_value, status
                )
            return self._export_dispatch_revision(
                existing_id, route_text, barcode, dispatch_date_value, due_date_value, package_value, status
            )
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            return _error(
                "INVALID_FIELD",
                f"The supplied values do not form a valid dispatch record: {first.get('msg', 'invalid value')}.",
                None,
            )

    def _export_new_dispatch(
        self,
        route_id: str,
        item_barcode: str,
        dispatch_date: date,
        due_date: Optional[date],
        package_count: Optional[int],
        status: Optional[str],
    ) -> dict:
        if status == "CANCELLED":
            raise _ToolError(
                "INVALID_STATUS",
                "A new dispatch is exported with status READY_FOR_PICKUP; cancel an existing dispatch in "
                "a later version instead.",
                "status",
            )
        route = self._current_route(route_id)
        if route is None:
            raise _ToolError(
                "UNKNOWN_ROUTE",
                f"No routed request with route_id {route_id!r} has been imported; import the "
                f"consortium's route wire first.",
                "route_id",
            )
        if route.status != "ROUTED":
            raise _ToolError(
                "ROUTE_NOT_CURRENT_ROUTED",
                f"The current version {route.route_version} of route {route_id} has status {route.status}; "
                f"a dispatch requires the current version to be ROUTED.",
                "route_id",
            )
        if route.lender_library_id != RIDGEWAY_LIBRARY_ID:
            raise _ToolError(
                "NOT_RIDGEWAY_LENDER",
                f"Route {route_id} does not name {RIDGEWAY_LIBRARY_ID} as lender; got "
                f"{route.lender_library_id!r}.",
                "route_id",
            )
        existing_dispatch = self._current_dispatch_id_for_route(route_id)
        if existing_dispatch is not None:
            raise _ToolError(
                "ROUTE_ALREADY_DISPATCHED",
                f"Route {route_id} already has current READY_FOR_PICKUP dispatch {existing_dispatch}; "
                f"cancel it before dispatching the route again.",
                "route_id",
            )
        copy = self.config.catalog_copies.get(item_barcode)
        if copy is None:
            raise _ToolError(
                "UNKNOWN_ITEM_BARCODE",
                f"item_barcode {item_barcode!r} is not a Ridgeway catalog copy; choose one from "
                f"list_catalog_copies.",
                "item_barcode",
            )
        policy = self._lending_policy()
        if (
            not copy.circulating
            or copy.circulation_status != "CIRCULATING"
            or copy.format in policy.non_circulating_formats
        ):
            raise _ToolError(
                "COPY_NOT_CIRCULATING",
                f"Catalog copy {item_barcode} is {copy.circulation_status} in format {copy.format}; only a "
                f"copy with circulation_status CIRCULATING whose format is not excluded by policy "
                f"{policy.policy_id} can be lent.",
                "item_barcode",
            )
        if copy.custody_state != "IN_LIBRARY" or copy.open_dispatch_id is not None:
            detail = (
                f" on open dispatch {copy.open_dispatch_id}" if copy.open_dispatch_id else ""
            )
            raise _ToolError(
                "COPY_NOT_AVAILABLE",
                f"Catalog copy {item_barcode} is {copy.custody_state}{detail}; only a copy in Ridgeway "
                f"custody with no open dispatch can be dispatched.",
                "item_barcode",
            )
        if copy.title_id != route.title_id:
            raise _ToolError(
                "TITLE_MISMATCH",
                f"Catalog copy {item_barcode} carries title_id {copy.title_id} but route {route_id} "
                f"requests {route.title_id}.",
                "item_barcode",
            )
        if copy.format != route.format:
            raise _ToolError(
                "FORMAT_MISMATCH",
                f"Catalog copy {item_barcode} is format {copy.format} but route {route_id} requests "
                f"{route.format}.",
                "item_barcode",
            )
        today = _chicago_today(self.config.current_time)
        if dispatch_date > today:
            raise _ToolError(
                "DISPATCH_DATE_IN_FUTURE",
                f"dispatch_date {dispatch_date.isoformat()} is after today {today.isoformat()} in "
                f"America/Chicago; a package cannot be prepared for pickup in the future.",
                "dispatch_date",
            )
        effective_due = (
            dispatch_date + timedelta(days=policy.loan_period_days) if due_date is None else due_date
        )
        if effective_due <= dispatch_date:
            raise _ToolError(
                "INVALID_DUE_DATE",
                f"due_date {effective_due.isoformat()} must be strictly after dispatch_date "
                f"{dispatch_date.isoformat()}.",
                "due_date",
            )
        effective_packages = policy.default_package_count if package_count is None else package_count

        candidate = self.config.model_copy(deep=True)
        new_id = _allocate_dispatch_id(candidate)
        record = LoanDispatch(
            dispatch_id=new_id,
            dispatch_version=1,
            route_id=route.route_id,
            route_version=route.route_version,
            request_id=route.request_id,
            request_version=route.request_version,
            lender_library_id=route.lender_library_id,
            borrower_library_id=route.borrower_library_id,
            item_barcode=copy.item_barcode,
            title_id=copy.title_id,
            dispatch_date=dispatch_date.isoformat(),
            due_date=effective_due.isoformat(),
            package_count=effective_packages,
            status="READY_FOR_PICKUP",
            prior_dispatch_version=None,
            exported_at=candidate.current_time,
            is_current=True,
        )
        candidate.loan_dispatches[_dispatch_key(new_id, 1)] = record
        updated_copy = candidate.catalog_copies[copy.item_barcode]
        updated_copy.custody_state = "OUT_ON_DISPATCH"
        updated_copy.open_dispatch_id = new_id

        candidate = _validated(candidate)
        self.config = candidate
        return _dispatch_wire(self.config.loan_dispatches[_dispatch_key(new_id, 1)])

    def _export_dispatch_revision(
        self,
        dispatch_id: str,
        route_id: str,
        item_barcode: str,
        dispatch_date: date,
        due_date: Optional[date],
        package_count: Optional[int],
        status: Optional[str],
    ) -> dict:
        versions = self._dispatch_versions(dispatch_id)
        if not versions:
            raise _ToolError(
                "UNKNOWN_DISPATCH",
                f"No dispatch with dispatch_id {dispatch_id!r} has been exported; omit dispatch_id to "
                f"create a new one.",
                "dispatch_id",
            )
        current = versions[-1]
        if current.status == "CANCELLED":
            raise _ToolError(
                "DISPATCH_TERMINAL",
                f"Dispatch {dispatch_id} is CANCELLED and accepts no further versions; export a new "
                f"dispatch_id if the item must still be lent.",
                "dispatch_id",
            )
        if route_id != current.route_id:
            raise _ToolError(
                "FIXED_FIELD_MISMATCH",
                f"route_id is fixed at {current.route_id} for dispatch {dispatch_id}; got {route_id!r}.",
                "route_id",
            )
        if item_barcode != current.item_barcode:
            raise _ToolError(
                "FIXED_FIELD_MISMATCH",
                f"item_barcode is fixed at {current.item_barcode} for dispatch {dispatch_id}; a wrong "
                f"barcode is repaired by cancelling this dispatch and exporting a new dispatch_id.",
                "item_barcode",
            )

        candidate = self.config.model_copy(deep=True)
        new_version = current.dispatch_version + 1
        key = _dispatch_key(dispatch_id, new_version)

        if status == "CANCELLED":
            for delivery in candidate.return_deliveries.values():
                if delivery.dispatch_id == dispatch_id:
                    raise _ToolError(
                        "CANCEL_AFTER_RETURN",
                        f"Return delivery {delivery.return_delivery_id} has already been received for "
                        f"dispatch {dispatch_id}; check the loan in instead of cancelling it.",
                        "status",
                    )
            if dispatch_date.isoformat() != current.dispatch_date:
                raise _ToolError(
                    "MUTABLE_FIELD_ON_CANCEL",
                    f"A cancellation version keeps dispatch_date {current.dispatch_date}; got "
                    f"{dispatch_date.isoformat()}.",
                    "dispatch_date",
                )
            if due_date is not None and due_date.isoformat() != current.due_date:
                raise _ToolError(
                    "MUTABLE_FIELD_ON_CANCEL",
                    f"A cancellation version keeps due_date {current.due_date}; got {due_date.isoformat()}.",
                    "due_date",
                )
            if package_count is not None and package_count != current.package_count:
                raise _ToolError(
                    "MUTABLE_FIELD_ON_CANCEL",
                    f"A cancellation version keeps package_count {current.package_count}; got "
                    f"{package_count}.",
                    "package_count",
                )
            record = LoanDispatch(
                dispatch_id=current.dispatch_id,
                dispatch_version=new_version,
                route_id=current.route_id,
                route_version=current.route_version,
                request_id=current.request_id,
                request_version=current.request_version,
                lender_library_id=current.lender_library_id,
                borrower_library_id=current.borrower_library_id,
                item_barcode=current.item_barcode,
                title_id=current.title_id,
                dispatch_date=current.dispatch_date,
                due_date=current.due_date,
                package_count=current.package_count,
                status="CANCELLED",
                prior_dispatch_version=current.dispatch_version,
                exported_at=candidate.current_time,
                is_current=True,
            )
            candidate.loan_dispatches[key] = record
            for row in candidate.loan_dispatches.values():
                if row.dispatch_id == dispatch_id:
                    row.is_current = row.dispatch_version == new_version
            released = candidate.catalog_copies.get(current.item_barcode)
            if released is not None and released.open_dispatch_id == dispatch_id:
                released.custody_state = "IN_LIBRARY"
                released.open_dispatch_id = None
            candidate = _validated(candidate)
            self.config = candidate
            return _dispatch_wire(self.config.loan_dispatches[key])

        route = self._current_route(current.route_id)
        if route is None or route.status != "ROUTED":
            found = "no stored route" if route is None else f"status {route.status}"
            raise _ToolError(
                "ROUTE_NOT_CURRENT_ROUTED",
                f"The current route version for {current.route_id} has {found}; a further "
                f"READY_FOR_PICKUP version requires the route to still be ROUTED.",
                "route_id",
            )
        if route.lender_library_id != RIDGEWAY_LIBRARY_ID:
            raise _ToolError(
                "NOT_RIDGEWAY_LENDER",
                f"Route {current.route_id} does not name {RIDGEWAY_LIBRARY_ID} as lender; got "
                f"{route.lender_library_id!r}.",
                "route_id",
            )
        today = _chicago_today(self.config.current_time)
        if dispatch_date > today:
            raise _ToolError(
                "DISPATCH_DATE_IN_FUTURE",
                f"dispatch_date {dispatch_date.isoformat()} is after today {today.isoformat()} in "
                f"America/Chicago.",
                "dispatch_date",
            )
        effective_due = _parse_date_field(current.due_date, "due_date") if due_date is None else due_date
        if effective_due <= dispatch_date:
            raise _ToolError(
                "INVALID_DUE_DATE",
                f"due_date {effective_due.isoformat()} must be strictly after dispatch_date "
                f"{dispatch_date.isoformat()}.",
                "due_date",
            )
        effective_packages = current.package_count if package_count is None else package_count
        record = LoanDispatch(
            dispatch_id=current.dispatch_id,
            dispatch_version=new_version,
            route_id=current.route_id,
            route_version=route.route_version,
            request_id=current.request_id,
            request_version=route.request_version,
            lender_library_id=current.lender_library_id,
            borrower_library_id=current.borrower_library_id,
            item_barcode=current.item_barcode,
            title_id=current.title_id,
            dispatch_date=dispatch_date.isoformat(),
            due_date=effective_due.isoformat(),
            package_count=effective_packages,
            status="READY_FOR_PICKUP",
            prior_dispatch_version=current.dispatch_version,
            exported_at=candidate.current_time,
            is_current=True,
        )
        candidate.loan_dispatches[key] = record
        for row in candidate.loan_dispatches.values():
            if row.dispatch_id == dispatch_id:
                row.is_current = row.dispatch_version == new_version
        candidate = _validated(candidate)
        self.config = candidate
        return _dispatch_wire(self.config.loan_dispatches[key])

    @tool
    def list_loan_dispatches(
        self,
        dispatch_id: Optional[str] = None,
        route_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> dict:
        """Read stored dispatch versions by dispatch_id, route_id or request_id.

        Returns every stored version ordered by dispatch_id and dispatch_version, each with its wire
        fields, the export stamp, currentness, and the linked catalog copy's custody state. Filters
        combine with AND; reads never write.

        Args:
            dispatch_id: Exact dispatch business identifier to filter, e.g. DSP-2026-0088.
            route_id: Exact route identifier to filter, e.g. RTE-2026-0117.
            request_id: Exact consortium request identifier to filter, e.g. ILL-2026-0042.

        Returns:
            A dispatches array of dispatch rows plus total. is_current flags the version couriers and
            receipts treat as authoritative; copy_custody_state shows where the item is.
        """
        try:
            dispatch_filter = _optional_text(dispatch_id, "dispatch_id")
            route_filter = _optional_text(route_id, "route_id")
            request_filter = _optional_text(request_id, "request_id")
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)

        rows = [
            row
            for row in self.config.loan_dispatches.values()
            if (dispatch_filter is None or row.dispatch_id == dispatch_filter)
            and (route_filter is None or row.route_id == route_filter)
            and (request_filter is None or row.request_id == request_filter)
        ]
        rows.sort(key=lambda row: (row.dispatch_id, row.dispatch_version))
        output = []
        for row in rows:
            item = _dispatch_wire(row)
            item["exported_at"] = row.exported_at
            item["is_current"] = row.is_current
            copy = self.config.catalog_copies.get(row.item_barcode)
            item["copy_custody_state"] = copy.custody_state if copy is not None else None
            output.append(item)
        return {"dispatches": output, "total": len(output)}

    # ------------------------- inbound return wire --------------------- #

    @tool
    def import_return_delivery(
        self,
        return_delivery_id: str,
        return_delivery_version: int,
        return_id: str,
        return_version: int,
        dispatch_id: str,
        dispatch_version: int,
        request_id: str,
        request_version: int,
        delivered_to_library_id: str,
        delivered_at: str,
        received_by: str,
        item_barcode: str,
        condition: Literal["GOOD", "DAMAGED", "MISSING"],
        status: Literal["DELIVERED"],
        prior_return_delivery_version: Optional[int] = None,
    ) -> dict:
        """Receive Badger Courier's versioned return-delivery wire into Ridgeway's evidence store.

        Stores the attestation verbatim; the highest return_delivery_version is current and a
        later-arriving lower version is kept but not current. Ridgeway accepts only deliveries
        addressed to RUL-02, only DELIVERED status, and only delivered_at not later than the current
        time; dispatch and barcode mismatches are flagged rather than rejected, and the fixed keys of
        a return_delivery_id cannot change between versions. Importing a new current version marks
        any ACTIVE local receipt for that return delivery STALE. Copies are not touched.

        Args:
            return_delivery_id: Courier business identifier, e.g. RDL-2026-0144.
            return_delivery_version: Positive version of return_delivery_id.
            return_id: Vernon-to-courier return dispatch identifier, carried verbatim.
            return_version: Positive version of return_id, carried verbatim.
            dispatch_id: Ridgeway dispatch identifier the delivery references.
            dispatch_version: Dispatch version the courier references; may lag Ridgeway's current one.
            request_id: Consortium request identifier carried on the wire.
            request_version: Positive version of request_id carried on the wire.
            delivered_to_library_id: Must be RUL-02.
            delivered_at: ISO 8601 UTC timestamp, e.g. 2026-10-26T14:05:00Z; not later than now.
            received_by: Display label of the receiving desk, e.g. Access Services.
            item_barcode: Barcode of the returned item.
            condition: GOOD, DAMAGED or MISSING.
            status: DELIVERED.
            prior_return_delivery_version: Immediately preceding version; null on v1.

        Returns:
            The stored wire fields plus received_at, is_current, dispatch_found,
            dispatch_version_mismatch and barcode_mismatch_with_dispatch, which tell the caller whether
            record_return_receipt can close a clean loan.
        """
        try:
            delivery_id = _require_text(return_delivery_id, "return_delivery_id")
            version = _require_positive_int(return_delivery_version, "return_delivery_version")
            return_text = _require_text(return_id, "return_id")
            return_ver = _require_positive_int(return_version, "return_version")
            dispatch_text = _require_text(dispatch_id, "dispatch_id")
            dispatch_ver = _require_positive_int(dispatch_version, "dispatch_version")
            request_text = _require_text(request_id, "request_id")
            request_ver = _require_positive_int(request_version, "request_version")
            addressed_to = _require_text(delivered_to_library_id, "delivered_to_library_id")
            delivered_instant = _parse_instant_field(delivered_at, "delivered_at")
            receiver = _require_text(received_by, "received_by")
            barcode = _require_text(item_barcode, "item_barcode")

            if addressed_to != RIDGEWAY_LIBRARY_ID:
                raise _ToolError(
                    "MISDELIVERED_RETURN",
                    f"The return delivery is not addressed to {RIDGEWAY_LIBRARY_ID}; "
                    f"delivered_to_library_id is {addressed_to!r}.",
                    "delivered_to_library_id",
                )
            if status != "DELIVERED":
                raise _ToolError(
                    "INVALID_STATUS",
                    f"status must be DELIVERED for a return-delivery attestation; got {status!r}.",
                    "status",
                )
            if condition not in CONDITIONS:
                raise _ToolError(
                    "INVALID_CONDITION",
                    f"condition must be one of {', '.join(CONDITIONS)}; got {condition!r}.",
                    "condition",
                )
            if delivered_instant > _parse_instant_field(self.config.current_time, "current_time"):
                raise _ToolError(
                    "DELIVERED_AT_IN_FUTURE",
                    f"delivered_at {delivered_at} is later than the current time "
                    f"{self.config.current_time}; the courier cannot attest a future delivery.",
                    "delivered_at",
                )

            if version == 1:
                if prior_return_delivery_version is not None:
                    raise _ToolError(
                        "INVALID_PRIOR_VERSION",
                        f"prior_return_delivery_version must be null when return_delivery_version is 1; "
                        f"got {prior_return_delivery_version!r}.",
                        "prior_return_delivery_version",
                    )
                prior = None
            else:
                prior = _require_int(prior_return_delivery_version, "prior_return_delivery_version")
                if prior != version - 1:
                    raise _ToolError(
                        "INVALID_PRIOR_VERSION",
                        f"prior_return_delivery_version must be {version - 1} when "
                        f"return_delivery_version is {version}; got {prior}.",
                        "prior_return_delivery_version",
                    )

            for existing in self.config.return_deliveries.values():
                if existing.return_delivery_id != delivery_id:
                    continue
                if existing.return_delivery_version == version:
                    raise _ToolError(
                        "DUPLICATE_VERSION",
                        f"Return delivery {delivery_id} version {version} has already been received.",
                        "return_delivery_version",
                    )
                fixed = (
                    ("return_id", existing.return_id, return_text),
                    ("dispatch_id", existing.dispatch_id, dispatch_text),
                    ("request_id", existing.request_id, request_text),
                    ("item_barcode", existing.item_barcode, barcode),
                )
                for field_name, stored_value, new_value in fixed:
                    if stored_value != new_value:
                        raise _ToolError(
                            "FIXED_FIELD_MISMATCH",
                            f"{field_name} is fixed at {stored_value} for return delivery {delivery_id}; "
                            f"got {new_value!r}.",
                            field_name,
                        )

            candidate = self.config.model_copy(deep=True)
            candidate.return_deliveries[_delivery_key(delivery_id, version)] = ReturnDelivery(
                return_delivery_id=delivery_id,
                return_delivery_version=version,
                return_id=return_text,
                return_version=return_ver,
                dispatch_id=dispatch_text,
                dispatch_version=dispatch_ver,
                request_id=request_text,
                request_version=request_ver,
                delivered_to_library_id=addressed_to,
                delivered_at=delivered_at,
                received_by=receiver,
                item_barcode=barcode,
                condition=condition,
                status="DELIVERED",
                prior_return_delivery_version=prior,
                received_at=candidate.current_time,
                is_current=True,
                dispatch_found=False,
                dispatch_version_mismatch=False,
                barcode_mismatch_with_dispatch=False,
            )
            highest = 0
            for row in candidate.return_deliveries.values():
                if row.return_delivery_id == delivery_id and row.return_delivery_version > highest:
                    highest = row.return_delivery_version
            for row in candidate.return_deliveries.values():
                if row.return_delivery_id == delivery_id:
                    row.is_current = row.return_delivery_version == highest

            candidate = _validated(candidate)
            self.config = candidate
            stored = self.config.return_deliveries[_delivery_key(delivery_id, version)]

            if stored.is_current:
                refreshed = self.config.model_copy(deep=True)
                for receipt in refreshed.return_receipts.values():
                    if receipt.return_delivery_id == delivery_id and receipt.status == "ACTIVE":
                        receipt.status = "STALE"
                self.config = _validated(refreshed)

            stored = self.config.return_deliveries[_delivery_key(delivery_id, version)]
            return self._delivery_row(stored)
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            return _error(
                "INVALID_FIELD",
                f"The supplied values do not form a valid return-delivery record: "
                f"{first.get('msg', 'invalid value')}.",
                None,
            )

    @tool
    def list_return_deliveries(
        self,
        return_delivery_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> dict:
        """Read stored return-delivery versions by return_delivery_id, dispatch_id or request_id.

        Returns every stored version ordered by return_delivery_id and return_delivery_version with
        its wire fields, import stamp, currentness and the three discrepancy flags. Flags are
        recomputed against the dispatch's current version on every read; reads never write.

        Args:
            return_delivery_id: Exact courier business identifier to filter, e.g. RDL-2026-0144.
            dispatch_id: Exact dispatch identifier carried on the wire, e.g. DSP-2026-0088.
            request_id: Exact consortium request identifier to filter, e.g. ILL-2026-0042.

        Returns:
            A return_deliveries array of delivery rows plus total. Only an is_current DELIVERED row
            can be checked in with record_return_receipt.
        """
        try:
            delivery_filter = _optional_text(return_delivery_id, "return_delivery_id")
            dispatch_filter = _optional_text(dispatch_id, "dispatch_id")
            request_filter = _optional_text(request_id, "request_id")
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)

        rows = [
            row
            for row in self.config.return_deliveries.values()
            if (delivery_filter is None or row.return_delivery_id == delivery_filter)
            and (dispatch_filter is None or row.dispatch_id == dispatch_filter)
            and (request_filter is None or row.request_id == request_filter)
        ]
        rows.sort(key=lambda row: (row.return_delivery_id, row.return_delivery_version))
        return {"return_deliveries": [self._delivery_row(row) for row in rows], "total": len(rows)}

    # ------------------------- local check-in -------------------------- #

    @tool
    def record_return_receipt(self, return_delivery_id: str) -> dict:
        """Check in the current version of a return delivery and apply its condition disposition.

        Consumes only the current version of the return delivery. GOOD restores custody and closes
        the loan with the copy circulating; DAMAGED restores custody and closes the loan with the copy
        held in WITHDRAWN_REVIEW; MISSING leaves the copy as a MISSING_EXCEPTION with the loan open. A
        barcode mismatch, or a return against a cancelled dispatch, is recorded as an exception
        without closing a clean loan. An ACTIVE receipt for the same dispatch must be voided first; a
        STALE receipt for the same return delivery is superseded.

        Args:
            return_delivery_id: Return delivery business identifier; source is list_return_deliveries.

        Returns:
            The receipt with its disposition, custody_restored and loan_closed flags, status ACTIVE
            and supersedes_receipt_id. Use list_catalog_copies to see the copy's new custody.
        """
        try:
            delivery_id = _require_text(return_delivery_id, "return_delivery_id")
            versions = self._delivery_versions(delivery_id)
            if not versions:
                raise _ToolError(
                    "UNKNOWN_RETURN_DELIVERY",
                    f"No return delivery with return_delivery_id {delivery_id!r} has been imported.",
                    "return_delivery_id",
                )
            current = versions[-1]
            if current.status != "DELIVERED":
                raise _ToolError(
                    "INVALID_DELIVERY_STATUS",
                    f"Return delivery {delivery_id} has status {current.status}; only DELIVERED "
                    f"attestations can be checked in.",
                    "return_delivery_id",
                )
            dispatch_versions = self._dispatch_versions(current.dispatch_id)
            if not dispatch_versions:
                raise _ToolError(
                    "DISPATCH_NOT_FOUND",
                    f"Return delivery {delivery_id} references dispatch {current.dispatch_id}, which "
                    f"Ridgeway has not exported.",
                    "return_delivery_id",
                )
            dispatch_current = dispatch_versions[-1]

            active = [
                row
                for row in self.config.return_receipts.values()
                if row.dispatch_id == current.dispatch_id and row.status == "ACTIVE"
            ]
            active.sort(key=lambda row: (row.checked_in_at, row.receipt_id))
            if active:
                raise _ToolError(
                    "RECEIPT_EXISTS",
                    f"An ACTIVE receipt ({active[0].receipt_id}) already exists for dispatch "
                    f"{current.dispatch_id}; void it before recording another.",
                    "return_delivery_id",
                )
            stale_conflict = [
                row
                for row in self.config.return_receipts.values()
                if row.dispatch_id == current.dispatch_id
                and row.status == "STALE"
                and row.return_delivery_id != delivery_id
            ]
            stale_conflict.sort(key=lambda row: (row.checked_in_at, row.receipt_id))
            if stale_conflict:
                raise _ToolError(
                    "STALE_RECEIPT_EXISTS",
                    f"Stale receipt {stale_conflict[0].receipt_id} for return delivery "
                    f"{stale_conflict[0].return_delivery_id} still holds dispatch {current.dispatch_id}; "
                    f"void it before checking in {delivery_id}.",
                    "return_delivery_id",
                )
            stale_same = [
                row
                for row in self.config.return_receipts.values()
                if row.return_delivery_id == delivery_id and row.status == "STALE"
            ]
            stale_same.sort(key=lambda row: (row.checked_in_at, row.receipt_id))

            barcode_mismatch = current.item_barcode != dispatch_current.item_barcode
            version_mismatch = current.dispatch_version != dispatch_current.dispatch_version

            candidate = self.config.model_copy(deep=True)
            superseded_id: Optional[str] = None
            for stale in stale_same:
                restored = candidate.return_receipts[stale.receipt_id]
                _restore_copy_snapshot(candidate, restored)
                restored.status = "SUPERSEDED"
                superseded_id = restored.receipt_id

            copy = candidate.catalog_copies.get(current.item_barcode)
            previous_custody: Optional[str] = None
            previous_circulation: Optional[str] = None
            previous_open_dispatch: Optional[str] = None
            previous_last_delivery: Optional[str] = None
            custody_restored = False
            loan_closed = False

            if dispatch_current.status == "CANCELLED":
                disposition = "CANCELLED_DISPATCH_RETURN"
                if not barcode_mismatch and copy is not None:
                    previous_custody = copy.custody_state
                    previous_circulation = copy.circulation_status
                    previous_open_dispatch = copy.open_dispatch_id
                    previous_last_delivery = copy.last_return_delivery_id
                    if current.condition == "GOOD":
                        copy.custody_state = "IN_LIBRARY"
                        copy.circulation_status = "CIRCULATING"
                        copy.open_dispatch_id = (
                            None
                            if copy.open_dispatch_id in (None, current.dispatch_id)
                            else copy.open_dispatch_id
                        )
                        custody_restored = True
                    elif current.condition == "DAMAGED":
                        copy.custody_state = "IN_LIBRARY"
                        copy.circulation_status = "WITHDRAWN_REVIEW"
                        copy.open_dispatch_id = (
                            None
                            if copy.open_dispatch_id in (None, current.dispatch_id)
                            else copy.open_dispatch_id
                        )
                        custody_restored = True
                    else:
                        copy.custody_state = "MISSING_EXCEPTION"
                    copy.last_return_delivery_id = delivery_id
            elif barcode_mismatch:
                disposition = "BARCODE_MISMATCH_EXCEPTION"
            elif current.condition == "MISSING":
                disposition = "MISSING_EXCEPTION"
                if copy is not None:
                    previous_custody = copy.custody_state
                    previous_circulation = copy.circulation_status
                    previous_open_dispatch = copy.open_dispatch_id
                    previous_last_delivery = copy.last_return_delivery_id
                    copy.custody_state = "MISSING_EXCEPTION"
                    copy.last_return_delivery_id = delivery_id
            elif current.condition == "DAMAGED":
                disposition = "DAMAGED_REVIEW"
                custody_restored = True
                loan_closed = True
                if copy is not None:
                    previous_custody = copy.custody_state
                    previous_circulation = copy.circulation_status
                    previous_open_dispatch = copy.open_dispatch_id
                    previous_last_delivery = copy.last_return_delivery_id
                    copy.custody_state = "IN_LIBRARY"
                    copy.circulation_status = "WITHDRAWN_REVIEW"
                    copy.open_dispatch_id = None
                    copy.last_return_delivery_id = delivery_id
            else:
                disposition = "RETURNED_TO_CIRCULATION"
                custody_restored = True
                loan_closed = True
                if copy is not None:
                    previous_custody = copy.custody_state
                    previous_circulation = copy.circulation_status
                    previous_open_dispatch = copy.open_dispatch_id
                    previous_last_delivery = copy.last_return_delivery_id
                    copy.custody_state = "IN_LIBRARY"
                    copy.circulation_status = "CIRCULATING"
                    copy.open_dispatch_id = None
                    copy.last_return_delivery_id = delivery_id

            receipt_id = _allocate_receipt_id(candidate)
            receipt = ReturnReceipt(
                receipt_id=receipt_id,
                return_delivery_id=current.return_delivery_id,
                return_delivery_version=current.return_delivery_version,
                dispatch_id=current.dispatch_id,
                dispatch_version=current.dispatch_version,
                request_id=current.request_id,
                request_version=current.request_version,
                item_barcode=current.item_barcode,
                condition=current.condition,
                disposition=disposition,
                custody_restored=custody_restored,
                loan_closed=loan_closed,
                dispatch_version_mismatch=version_mismatch,
                barcode_mismatch=barcode_mismatch,
                checked_in_at=candidate.current_time,
                status="ACTIVE",
                supersedes_receipt_id=superseded_id,
                previous_custody_state=previous_custody,
                previous_circulation_status=previous_circulation,
                previous_open_dispatch_id=previous_open_dispatch,
                previous_last_return_delivery_id=previous_last_delivery,
            )
            candidate.return_receipts[receipt_id] = receipt

            candidate = _validated(candidate)
            self.config = candidate
            return _receipt_public(self.config.return_receipts[receipt_id])
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            return _error(
                "INVALID_FIELD",
                f"The check-in does not form a valid receipt: {first.get('msg', 'invalid value')}.",
                None,
            )

    @tool
    def void_return_receipt(self, receipt_id: str) -> dict:
        """Void a mistaken local check-in and restore the catalog copy's pre-receipt custody.

        The receipt must be ACTIVE or STALE; SUPERSEDED and VOIDED receipts are refused. The linked
        copy is restored to the custody, circulation, open-dispatch and last-return-delivery values
        captured when the receipt was recorded, and the receipt becomes VOIDED. Peer wires are never
        edited and no wire is produced.

        Args:
            receipt_id: Local receipt identifier; source is list_return_receipts, e.g. RCP-2026-0001.

        Returns:
            The receipt with status VOIDED and its original check-in decision. The copy's restored
            custody is visible through list_catalog_copies.
        """
        try:
            receipt_text = _require_text(receipt_id, "receipt_id")
            receipt = self.config.return_receipts.get(receipt_text)
            if receipt is None:
                raise _ToolError(
                    "UNKNOWN_RECEIPT",
                    f"No local receipt with receipt_id {receipt_text!r} exists; read "
                    f"list_return_receipts for recorded receipts.",
                    "receipt_id",
                )
            if receipt.status not in ("ACTIVE", "STALE"):
                raise _ToolError(
                    "RECEIPT_NOT_ACTIVE",
                    f"Receipt {receipt_text} has status {receipt.status}; only ACTIVE or STALE receipts "
                    f"can be voided.",
                    "receipt_id",
                )
            candidate = self.config.model_copy(deep=True)
            target = candidate.return_receipts[receipt_text]
            _restore_copy_snapshot(candidate, target)
            target.status = "VOIDED"
            candidate = _validated(candidate)
            self.config = candidate
            return _receipt_public(self.config.return_receipts[receipt_text])
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            return _error(
                "INVALID_FIELD",
                f"The void does not form a valid receipt: {first.get('msg', 'invalid value')}.",
                None,
            )

    @tool
    def list_return_receipts(
        self,
        receipt_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        return_delivery_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "STALE", "SUPERSEDED", "VOIDED"]] = None,
    ) -> dict:
        """Read local return receipts by receipt_id, dispatch_id, return_delivery_id or status.

        Returns matching receipts ordered by checked_in_at with the check-in decision, its custody
        and loan flags, the discrepancy flags, and the receipt lifecycle status. Filters combine with
        AND; reads never write.

        Args:
            receipt_id: Exact local receipt identifier to filter, e.g. RCP-2026-0001.
            dispatch_id: Exact dispatch identifier checked in against, e.g. DSP-2026-0088.
            return_delivery_id: Exact return delivery identifier consumed, e.g. RDL-2026-0144.
            status: ACTIVE, STALE, SUPERSEDED or VOIDED.

        Returns:
            A receipts array of receipt rows plus total. Only ACTIVE receipts still hold their custody
            decision; STALE ones must be re-recorded or voided.
        """
        try:
            receipt_filter = _optional_text(receipt_id, "receipt_id")
            dispatch_filter = _optional_text(dispatch_id, "dispatch_id")
            delivery_filter = _optional_text(return_delivery_id, "return_delivery_id")
            if status is not None and status not in RECEIPT_STATUSES:
                raise _ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(RECEIPT_STATUSES)}; got {status!r}.",
                    "status",
                )
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)

        rows = [
            row
            for row in self.config.return_receipts.values()
            if (receipt_filter is None or row.receipt_id == receipt_filter)
            and (dispatch_filter is None or row.dispatch_id == dispatch_filter)
            and (delivery_filter is None or row.return_delivery_id == delivery_filter)
            and (status is None or row.status == status)
        ]
        rows.sort(key=lambda row: (row.checked_in_at, row.receipt_id))
        return {"receipts": [_receipt_public(row) for row in rows], "total": len(rows)}

    # ------------------------- catalog and reference ------------------- #

    @tool
    def list_catalog_copies(
        self,
        item_barcode: Optional[str] = None,
        title_id: Optional[str] = None,
        custody_state: Optional[Literal["IN_LIBRARY", "OUT_ON_DISPATCH", "MISSING_EXCEPTION"]] = None,
        circulating: Optional[bool] = None,
    ) -> dict:
        """Read Ridgeway catalog copies with their lending eligibility and current custody position.

        Returns matching copies ordered by item_barcode, including the baseline condition noted before
        shipment, circulation status, custody state, the open dispatch holding the item and the last
        return delivery applied. Filters combine with AND; reads never write.

        Args:
            item_barcode: Exact Ridgeway item barcode to filter, e.g. 39084012345678.
            title_id: Exact bibliographic identifier to filter, e.g. OCLC-8842117.
            custody_state: IN_LIBRARY, OUT_ON_DISPATCH or MISSING_EXCEPTION.
            circulating: True for lending-eligible copies only, false for non-circulating copies only.

        Returns:
            A copies array of catalog rows plus total; this is the custody read for copies exposed on
            open dispatches or held in review.
        """
        try:
            barcode_filter = _optional_text(item_barcode, "item_barcode")
            title_filter = _optional_text(title_id, "title_id")
            if custody_state is not None and custody_state not in (
                "IN_LIBRARY",
                "OUT_ON_DISPATCH",
                "MISSING_EXCEPTION",
            ):
                raise _ToolError(
                    "INVALID_FIELD",
                    "custody_state must be IN_LIBRARY, OUT_ON_DISPATCH or MISSING_EXCEPTION; got "
                    f"{custody_state!r}.",
                    "custody_state",
                )
            if circulating is not None and not isinstance(circulating, bool):
                raise _ToolError(
                    "INVALID_FIELD", "circulating must be true or false.", "circulating"
                )
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)

        rows = [
            row
            for row in self.config.catalog_copies.values()
            if (barcode_filter is None or row.item_barcode == barcode_filter)
            and (title_filter is None or row.title_id == title_filter)
            and (custody_state is None or row.custody_state == custody_state)
            and (circulating is None or row.circulating == circulating)
        ]
        rows.sort(key=lambda row: row.item_barcode)
        return {"copies": [_copy_public(row) for row in rows], "total": len(rows)}

    @tool
    def release_copy_to_circulation(self, item_barcode: str) -> dict:
        """Clear a DAMAGED-review hold on a Ridgeway catalog copy after local review.

        The copy must be in IN_LIBRARY custody with circulation_status WITHDRAWN_REVIEW; it then
        becomes CIRCULATING and lendable again. No dispatch, return delivery or receipt changes and
        no wire is produced.

        Args:
            item_barcode: Ridgeway catalog copy barcode; source is list_catalog_copies.

        Returns:
            The updated copy with circulation_status CIRCULATING, its custody state and its last
            return delivery for audit.
        """
        try:
            barcode = _require_text(item_barcode, "item_barcode")
            copy = self.config.catalog_copies.get(barcode)
            if copy is None:
                raise _ToolError(
                    "UNKNOWN_ITEM_BARCODE",
                    f"item_barcode {barcode!r} is not a Ridgeway catalog copy; choose one from "
                    f"list_catalog_copies.",
                    "item_barcode",
                )
            if copy.custody_state != "IN_LIBRARY":
                raise _ToolError(
                    "COPY_NOT_IN_LIBRARY",
                    f"Catalog copy {barcode} is {copy.custody_state}; only a copy in Ridgeway custody can "
                    f"be released to circulation.",
                    "item_barcode",
                )
            if copy.circulation_status != "WITHDRAWN_REVIEW":
                raise _ToolError(
                    "COPY_NOT_IN_REVIEW",
                    f"Catalog copy {barcode} has circulation_status {copy.circulation_status}; only a "
                    f"copy in WITHDRAWN_REVIEW can be released.",
                    "item_barcode",
                )
            candidate = self.config.model_copy(deep=True)
            candidate.catalog_copies[barcode].circulation_status = "CIRCULATING"
            candidate = _validated(candidate)
            self.config = candidate
            return _copy_public(self.config.catalog_copies[barcode])
        except _ToolError as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            return _error(
                "INVALID_FIELD",
                f"The release does not form a valid catalog copy: {first.get('msg', 'invalid value')}.",
                None,
            )

    @tool
    def list_reference_data(self) -> dict:
        """Read the static partner identities and Ridgeway's lending policy.

        Returns every shared library identity (DLC-01, VPL-01, RUL-02, BCL-03, LUM-01) with its kind,
        and Ridgeway's single lending policy with the loan period, renewal rule, excluded formats,
        default package count and courier packaging instructions. Reads never write.

        Returns:
            An object with a libraries array ordered by library_id and the lending_policy used to
            default dispatch terms and judge lending eligibility.
        """
        libraries = [
            {"library_id": key, "name": self.config.libraries[key].name, "kind": self.config.libraries[key].kind}
            for key in sorted(self.config.libraries)
        ]
        policy = self._lending_policy()
        return {
            "libraries": libraries,
            "lending_policy": {
                "policy_id": policy.policy_id,
                "loan_period_days": policy.loan_period_days,
                "renewals_permitted": policy.renewals_permitted,
                "non_circulating_formats": list(policy.non_circulating_formats),
                "default_package_count": policy.default_package_count,
                "packaging_instructions": policy.packaging_instructions,
            },
        }


DATABASE_SCHEMA = [
    Library,
    LendingPolicy,
    CatalogCopy,
    RoutedRequest,
    LoanDispatch,
    ReturnDelivery,
    ReturnReceipt,
    MainModel,
]

TOOL_CLASS = RidgewayLibrary
