"""Driftless Consortium resource-sharing coordinator environment.

The consortium imports member ILL requests, exports versioned routes to lending
libraries, and issues versioned digital license orders to Lumen Content while
importing Lumen's license confirmations. It holds no physical items and no
vendor files.
"""

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.utils.decorator import tool

CHICAGO = ZoneInfo("America/Chicago")
CONSORTIUM_ID = "DLC-01"
OPENING_TIME = "2026-08-24T14:00:00+00:00"

FormatEnum = Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"]
PriorityEnum = Literal["STANDARD", "RUSH"]
RequestStatusEnum = Literal["PENDING", "WITHDRAWN", "CANCELLED"]
RouteStatusEnum = Literal["ROUTED", "WITHDRAWN", "CANCELLED"]
OrderStatusEnum = Literal["SUBMITTED", "CANCELLED"]
LicenseStatusEnum = Literal["ACTIVE", "EXPIRED", "CANCELLED"]
PartyRoleEnum = Literal["COORDINATOR", "BORROWER", "LENDER", "COURIER", "VENDOR"]

FORMAT_VALUES = ("BOOK", "DVD", "SCORE", "MAP", "KIT")
PRIORITY_VALUES = ("STANDARD", "RUSH")
REQUEST_STATUS_VALUES = ("PENDING", "WITHDRAWN", "CANCELLED")
ROUTE_STATUS_VALUES = ("ROUTED", "WITHDRAWN", "CANCELLED")
ORDER_STATUS_VALUES = ("SUBMITTED", "CANCELLED")
LICENSE_STATUS_VALUES = ("ACTIVE", "EXPIRED", "CANCELLED")
TERMINAL_REQUEST_VALUES = ("WITHDRAWN", "CANCELLED")
TERMINAL_ROUTE_VALUES = ("WITHDRAWN", "CANCELLED")
TERMINAL_ORDER_VALUES = ("CANCELLED",)
TERMINAL_LICENSE_VALUES = ("EXPIRED", "CANCELLED")


# --------------------------------------------------------------------------- #
# Small pure helpers
# --------------------------------------------------------------------------- #
def _refusal(code: str, message: str, field: str) -> dict:
    """Build the consortium's native error envelope."""
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_date(value) -> Optional[date]:
    """Strictly parse a YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == text else None


def _parse_money(value) -> Optional[Decimal]:
    """Convert a JSON number to a 2-decimal USD amount without binary-float math."""
    if not _is_number(value):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_instant(value: str) -> datetime:
    """Parse an ISO 8601 instant that must carry an offset."""
    if not isinstance(value, str):
        raise ValueError("current_time must be an ISO 8601 string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("current_time must include a UTC offset")
    return parsed.astimezone(timezone.utc)


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #
class IllRequest(BaseModel):
    """One stored version of an imported Vernon Public Library ILL request."""

    record_key: str = Field(
        description="Storage key of this stored version, formatted '<request_id>::v<request_version>'."
    )
    request_id: str = Field(
        description="Vernon Public Library's request business key, e.g. ILL-2026-0042; fixed under correction."
    )
    request_version: int = Field(
        ge=1, description="Positive version of this request_id; the highest stored version is current."
    )
    requesting_library_id: str = Field(
        description="Borrowing library code from the received wire, e.g. VPL-01; fixed under correction."
    )
    requesting_library_name: str = Field(
        description="Borrowing library display name preserved exactly from the received wire."
    )
    pickup_location: str = Field(
        description="Vernon's pickup display label such as Main Circulation; never a site code and never routed."
    )
    patron_token: str = Field(
        description="Opaque patron token from the received wire; shown only to the coordinator and never exported."
    )
    title_id: str = Field(
        description="Bibliographic identifier from the received wire, e.g. OCLC-8842117; fixed under correction."
    )
    title: str = Field(description="Bibliographic display title carried into the route.")
    author: str = Field(description="Bibliographic display author carried into the route.")
    format: FormatEnum = Field(
        description="BOOK, DVD, SCORE, MAP or KIT; decides lender eligibility and is copied to the route."
    )
    needed_by: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Patron deadline as YYYY-MM-DD in America/Chicago; copied to the route and used as routing deadline.",
    )
    status: RequestStatusEnum = Field(
        description="PENDING (routable), WITHDRAWN or CANCELLED (terminal for this request_id)."
    )
    prior_request_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately preceding request_version; null on version 1."
    )


class Route(BaseModel):
    """One stored version of a consortium route exported to a lending library."""

    record_key: str = Field(
        description="Storage key of this stored version, formatted '<route_id>::v<route_version>'."
    )
    route_id: str = Field(
        description="Business key allocated as RTE-<Chicago year>-<4 digits>, e.g. RTE-2026-0117; fixed under correction."
    )
    route_version: int = Field(
        ge=1, description="Positive version of this route_id; the highest stored version is current."
    )
    request_id: str = Field(description="The routed request's business key; fixed under correction.")
    request_version: int = Field(
        ge=1, description="Request version that was current when this route version was exported."
    )
    lender_library_id: str = Field(
        description="Lending library code chosen from the directory; fixed under correction."
    )
    lender_library_name: str = Field(description="Lender display name copied from the directory at export.")
    borrower_library_id: str = Field(
        description="Copied from the current request's requesting_library_id; fixed on the route."
    )
    borrower_library_name: str = Field(
        description="Copied from the current request's requesting_library_name."
    )
    title_id: str = Field(description="Copied from the current request version.")
    title: str = Field(description="Copied from the current request version.")
    author: str = Field(description="Copied from the current request version.")
    format: FormatEnum = Field(description="Copied from the current request version.")
    priority: PriorityEnum = Field(
        description="STANDARD or RUSH chosen by the operator at export and preserved across withdrawal versions."
    )
    needed_by: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Copied from the current request version as YYYY-MM-DD in America/Chicago.",
    )
    status: RouteStatusEnum = Field(
        description="ROUTED while active; WITHDRAWN or CANCELLED terminal. Never reactivated."
    )
    prior_route_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately preceding route_version; null on version 1."
    )


class LicenseOrder(BaseModel):
    """One stored version of a digital package order exported to Lumen Content."""

    record_key: str = Field(
        description="Storage key of this stored version, formatted '<license_order_id>::v<license_order_version>'."
    )
    license_order_id: str = Field(
        description="Business key allocated as LIC-<Chicago year>-<4 digits>, e.g. LIC-2026-0031; fixed under correction."
    )
    license_order_version: int = Field(
        ge=1, description="Positive version of this license_order_id; the highest stored version is current."
    )
    consortium_id: str = Field(description="Always DLC-01, the coordinator's own identity; fixed under correction.")
    package_code: str = Field(
        description="Package being purchased, e.g. PKG-DRIFTLESS-2026; must match a package offer and is fixed under correction."
    )
    title_count: int = Field(ge=1, description="Positive count of titles covered by the order.")
    term_start: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Term start as YYYY-MM-DD in America/Chicago; must precede term_end.",
    )
    term_end: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Term end as YYYY-MM-DD in America/Chicago.",
    )
    annual_fee: float = Field(
        description="Positive USD decimal amount entered by the operator, e.g. 48500.0; no per-title calculation applies."
    )
    currency: str = Field(description="Order currency; USD only.")
    status: OrderStatusEnum = Field(
        description="SUBMITTED while active and confirmable; CANCELLED terminal."
    )
    prior_license_order_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately preceding license_order_version; null on version 1."
    )

    @model_validator(mode="after")
    def _check_term(self) -> "LicenseOrder":
        if _parse_date(self.term_start) is None or _parse_date(self.term_end) is None:
            raise ValueError("term_start and term_end must be YYYY-MM-DD calendar dates")
        if not self.term_start < self.term_end:
            raise ValueError(
                f"term_start {self.term_start} must be before term_end {self.term_end}"
            )
        return self


class License(BaseModel):
    """One stored version of a Lumen Content license confirmation, amendment or cancellation."""

    record_key: str = Field(
        description="Storage key of this stored version, formatted '<license_id>::v<license_version>'."
    )
    license_id: str = Field(description="Lumen's license business key, e.g. LCN-2026-0087; fixed under correction.")
    license_version: int = Field(
        ge=1, description="Positive version of this license_id; the highest stored version is current."
    )
    license_order_id: str = Field(description="The order this license confirms; fixed under correction.")
    license_order_version: int = Field(
        ge=1, description="The order version cited by this license version."
    )
    consortium_id: str = Field(description="Licensee code that must match the referenced order; fixed under correction.")
    package_code: str = Field(description="Package code that must match the referenced order; fixed under correction.")
    access_url: str = Field(
        description="Vendor access URL preserved exactly; the consortium stores it as evidence but hosts no files."
    )
    term_start: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Granted term start as YYYY-MM-DD in America/Chicago; never overwritten from the order.",
    )
    term_end: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Granted term end as YYYY-MM-DD in America/Chicago; not an automatic expiry trigger.",
    )
    authorized_copies: int = Field(ge=1, description="Granted positive copy count from Lumen.")
    status: LicenseStatusEnum = Field(description="ACTIVE, or terminal EXPIRED or CANCELLED.")
    prior_license_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately preceding license_version; null on version 1."
    )

    @model_validator(mode="after")
    def _check_term(self) -> "License":
        if _parse_date(self.term_start) is None or _parse_date(self.term_end) is None:
            raise ValueError("term_start and term_end must be YYYY-MM-DD calendar dates")
        if not self.term_start < self.term_end:
            raise ValueError(
                f"term_start {self.term_start} must be before term_end {self.term_end}"
            )
        return self


class DirectoryParty(BaseModel):
    """Member or vendor directory row used to resolve identities and lender eligibility."""

    party_id: str = Field(description="Directory code, e.g. RUL-02.")
    name: str = Field(description="Display name copied into exports, e.g. Ridgeway Library.")
    role: PartyRoleEnum = Field(
        description="COORDINATOR, BORROWER, LENDER, COURIER or VENDOR; only a LENDER can be routed to."
    )
    active: bool = Field(description="Whether the party may currently be selected; an inactive lender is refused.")


class LenderPolicy(BaseModel):
    """Per-library lending policy deciding which formats a lender accepts."""

    library_id: str = Field(description="Directory code of the lending library, e.g. RUL-02.")
    returnable_lending: bool = Field(
        description="Whether the library lends returnable items at all; false makes it ineligible for routing."
    )
    formats: List[FormatEnum] = Field(
        description="Format enums the library covers, e.g. [\"BOOK\"]; a request whose format is absent is refused."
    )
    default_priority: PriorityEnum = Field(
        description="STANDARD or RUSH shown as the suggested priority for this lender."
    )


class PackageOffer(BaseModel):
    """Digital package offer supplying defaults for a license order."""

    package_code: str = Field(description="Package identifier, e.g. PKG-DRIFTLESS-2026.")
    display_name: str = Field(description="Human-readable package name, e.g. Driftless Digital Package 2026-27.")
    default_title_count: int = Field(ge=1, description="Suggested title count for a new order (1200).")
    default_annual_fee: float = Field(description="Suggested annual fee in USD (48500.0).")
    currency: str = Field(description="Order currency, USD.")
    default_term_start: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Suggested term start, e.g. 2026-09-01."
    )
    default_term_end: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Suggested term end, e.g. 2027-08-31."
    )


def _opening_ill_requests() -> Dict[str, IllRequest]:
    """The single request Vernon Public Library had already exported at the opening instant."""
    record = IllRequest(
        record_key="ILL-2026-0042::v1",
        request_id="ILL-2026-0042",
        request_version=1,
        requesting_library_id="VPL-01",
        requesting_library_name="Vernon Public Library",
        pickup_location="Main Circulation",
        patron_token="PT-7F3A",
        title_id="OCLC-8842117",
        title="The Driftless Reader",
        author="Maya Kessler",
        format="BOOK",
        needed_by="2026-10-15",
        status="PENDING",
        prior_request_version=None,
    )
    return {record.record_key: record}


def _seed_directory() -> Dict[str, DirectoryParty]:
    rows = [
        DirectoryParty(party_id="DLC-01", name="Driftless Consortium", role="COORDINATOR", active=True),
        DirectoryParty(party_id="VPL-01", name="Vernon Public Library", role="BORROWER", active=True),
        DirectoryParty(party_id="RUL-02", name="Ridgeway Library", role="LENDER", active=True),
        DirectoryParty(party_id="BCL-03", name="Badger Courier", role="COURIER", active=True),
        DirectoryParty(party_id="LUM-01", name="Lumen Content", role="VENDOR", active=True),
    ]
    return {row.party_id: row for row in rows}


def _seed_lender_policies() -> Dict[str, LenderPolicy]:
    row = LenderPolicy(
        library_id="RUL-02",
        returnable_lending=True,
        formats=["BOOK"],
        default_priority="STANDARD",
    )
    return {row.library_id: row}


def _seed_package_offers() -> Dict[str, PackageOffer]:
    row = PackageOffer(
        package_code="PKG-DRIFTLESS-2026",
        display_name="Driftless Digital Package 2026-27",
        default_title_count=1200,
        default_annual_fee=48500.00,
        currency="USD",
        default_term_start="2026-09-01",
        default_term_end="2027-08-31",
    )
    return {row.package_code: row}


class MainModel(BaseModel):
    """Complete consortium console state."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Current instant in ISO 8601 UTC; every tool stamps records and reads 'now' from it.",
    )
    ill_requests: Dict[str, IllRequest] = Field(
        default_factory=_opening_ill_requests,
        description="Imported ILL request versions keyed by '<request_id>::v<request_version>'.",
    )
    routes: Dict[str, Route] = Field(
        default_factory=dict,
        description="Exported route versions keyed by '<route_id>::v<route_version>'.",
    )
    license_orders: Dict[str, LicenseOrder] = Field(
        default_factory=dict,
        description="Exported license order versions keyed by '<license_order_id>::v<license_order_version>'.",
    )
    licenses: Dict[str, License] = Field(
        default_factory=dict,
        description="Imported Lumen license versions keyed by '<license_id>::v<license_version>'.",
    )
    directory: Dict[str, DirectoryParty] = Field(
        default_factory=_seed_directory,
        description="Member and vendor directory rows keyed by party_id.",
    )
    lender_policies: Dict[str, LenderPolicy] = Field(
        default_factory=_seed_lender_policies,
        description="Lender format policies keyed by library_id.",
    )
    package_offers: Dict[str, PackageOffer] = Field(
        default_factory=_seed_package_offers,
        description="Digital package offers keyed by package_code.",
    )
    route_seq: Dict[str, int] = Field(
        default_factory=lambda: {"2026": 116},
        description="Last issued route number per Chicago year; the next RTE-<year>-<nnnn> is value + 1.",
    )
    license_order_seq: Dict[str, int] = Field(
        default_factory=lambda: {"2026": 30},
        description="Last issued license order number per Chicago year; the next LIC-<year>-<nnnn> is value + 1.",
    )

    @field_validator("current_time")
    @classmethod
    def _validate_current_time(cls, value: str) -> str:
        _parse_instant(value)
        return value


AUTHORING_POLICY = {
    "seed": [
        "/ill_requests",
        "/routes",
        "/license_orders",
        "/licenses",
        "/directory",
        "/lender_policies",
        "/package_offers",
    ],
    "advance": ["/licenses"],
    "protected": [
        "/current_time",
        "/ill_requests/*/record_key",
        "/ill_requests/*/request_id",
        "/ill_requests/*/request_version",
        "/ill_requests/*/prior_request_version",
        "/routes/*/record_key",
        "/routes/*/route_id",
        "/routes/*/route_version",
        "/routes/*/prior_route_version",
        "/license_orders/*/record_key",
        "/license_orders/*/license_order_id",
        "/license_orders/*/license_order_version",
        "/license_orders/*/prior_license_order_version",
        "/licenses/*/record_key",
        "/licenses/*/license_id",
        "/licenses/*/license_version",
        "/licenses/*/prior_license_version",
    ],
    # Version rows are keyed by their composite storage key; route and license
    # order numbers are allocated by the route_seq / license_order_seq counters
    # rather than by scanning a version collection, so no collection counter is
    # declared here.
    "collections": {
        "/ill_requests": {"key": "record_key"},
        "/routes": {"key": "record_key"},
        "/license_orders": {"key": "record_key"},
        "/licenses": {"key": "record_key"},
        "/directory": {"key": "party_id"},
        "/lender_policies": {"key": "library_id"},
        "/package_offers": {"key": "package_code"},
    },
}


def _check_version_chain(label: str, rows: list, version_field: str, prior_field: str) -> None:
    """Every stored version must link the immediately preceding version, which must be stored."""
    stored = {getattr(row, version_field) for row in rows}
    for row in rows:
        version = getattr(row, version_field)
        prior = getattr(row, prior_field)
        if version == 1:
            if prior is not None:
                raise ValueError(
                    f"{label} version 1 field {prior_field} must be null, got {prior}."
                )
            continue
        if prior != version - 1:
            raise ValueError(
                f"{label} version {version} field {prior_field} is {prior}; "
                f"it must link the immediately preceding version {version - 1}."
            )
        if version - 1 not in stored:
            raise ValueError(
                f"{label} version {version} links version {version - 1}, which is not stored."
            )


def _check_terminal_series(
    label: str, rows: list, version_field: str, status_field: str, terminal_values: tuple
) -> None:
    """A terminal status may never be left by a later version of the same business id."""
    terminal_version = None
    for row in rows:
        version = getattr(row, version_field)
        status = getattr(row, status_field)
        if terminal_version is not None:
            raise ValueError(
                f"{label} version {version} is stored after terminal version "
                f"{terminal_version}; a terminal record can never be revised or reactivated."
            )
        if status in terminal_values:
            terminal_version = version


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the consortium state."""
    try:
        state = MainModel(**after)
    except ValidationError as exc:
        raise ValueError(
            f"Authored state does not satisfy the DriftlessConsortium schema: {exc}"
        ) from None

    if mode == "advance":
        before_state = before or {}
        after_state = after or {}
        for field_name in ("ill_requests", "routes", "license_orders", "licenses"):
            previous = before_state.get(field_name) or {}
            current = after_state.get(field_name) or {}
            for key, row in previous.items():
                if key not in current:
                    raise ValueError(
                        f"Advance must not delete the committed record /{field_name}/{key}."
                    )
                if current[key] != row:
                    raise ValueError(
                        f"Advance must not rewrite the committed record /{field_name}/{key}."
                    )

    requests_by_id: Dict[str, List[IllRequest]] = {}
    for key, row in state.ill_requests.items():
        expected = f"{row.request_id}::v{row.request_version}"
        if key != expected:
            raise ValueError(
                f"/ill_requests/{key} must be stored under {expected!r}; record_key must equal the storage key."
            )
        requests_by_id.setdefault(row.request_id, []).append(row)

    for request_id, rows in requests_by_id.items():
        rows.sort(key=lambda r: r.request_version)
        if rows[0].request_version != 1:
            raise ValueError(
                f"Request {request_id} must keep a stored version 1 record; the lowest stored version is "
                f"{rows[0].request_version}."
            )
        _check_version_chain(f"Request {request_id}", rows, "request_version", "prior_request_version")
        first = rows[0]
        for row in rows:
            for field_name, fixed_value in (
                ("requesting_library_id", first.requesting_library_id),
                ("patron_token", first.patron_token),
                ("title_id", first.title_id),
            ):
                value = getattr(row, field_name)
                if value != fixed_value:
                    raise ValueError(
                        f"Request {request_id} version {row.request_version} field {field_name} is "
                        f"{value!r}; it is fixed at the version 1 value {fixed_value!r}."
                    )
        _check_terminal_series(
            f"Request {request_id}",
            rows,
            "request_version",
            "status",
            TERMINAL_REQUEST_VALUES,
        )

    routes_by_id: Dict[str, List[Route]] = {}
    for key, row in state.routes.items():
        expected = f"{row.route_id}::v{row.route_version}"
        if key != expected:
            raise ValueError(
                f"/routes/{key} must be stored under {expected!r}; record_key must equal the storage key."
            )
        routes_by_id.setdefault(row.route_id, []).append(row)

    for route_id, rows in routes_by_id.items():
        rows.sort(key=lambda r: r.route_version)
        if rows[0].route_version != 1:
            raise ValueError(
                f"Route {route_id} must keep a stored version 1 record; the lowest stored version is "
                f"{rows[0].route_version}."
            )
        _check_version_chain(f"Route {route_id}", rows, "route_version", "prior_route_version")
        _check_terminal_series(
            f"Route {route_id}", rows, "route_version", "status", TERMINAL_ROUTE_VALUES
        )
        for row in rows:
            request_rows = requests_by_id.get(row.request_id)
            if not request_rows:
                raise ValueError(
                    f"Route {route_id} version {row.route_version} field request_id is "
                    f"{row.request_id!r}; no imported request with that id exists."
                )
            authority = next(
                (r for r in request_rows if r.request_version == row.request_version), None
            )
            if authority is None:
                raise ValueError(
                    f"Route {route_id} version {row.route_version} field request_version is "
                    f"{row.request_version}; that request version of {row.request_id} is not stored."
                )
            for route_field, request_field in (
                ("borrower_library_id", "requesting_library_id"),
                ("title_id", "title_id"),
                ("title", "title"),
                ("author", "author"),
                ("format", "format"),
                ("needed_by", "needed_by"),
            ):
                route_value = getattr(row, route_field)
                request_value = getattr(authority, request_field)
                if route_value != request_value:
                    raise ValueError(
                        f"Route {route_id} version {row.route_version} field {route_field} is "
                        f"{route_value!r}; it must copy request {row.request_id} version "
                        f"{row.request_version} value {request_value!r}."
                    )
            lender = state.directory.get(row.lender_library_id)
            if lender is None or lender.role != "LENDER":
                raise ValueError(
                    f"Route {route_id} version {row.route_version} field lender_library_id is "
                    f"{row.lender_library_id!r}; no LENDER party with that id exists in the directory."
                )

    orders_by_id: Dict[str, List[LicenseOrder]] = {}
    for key, row in state.license_orders.items():
        expected = f"{row.license_order_id}::v{row.license_order_version}"
        if key != expected:
            raise ValueError(
                f"/license_orders/{key} must be stored under {expected!r}; record_key must equal the storage key."
            )
        orders_by_id.setdefault(row.license_order_id, []).append(row)

    for order_id, rows in orders_by_id.items():
        rows.sort(key=lambda r: r.license_order_version)
        if rows[0].license_order_version != 1:
            raise ValueError(
                f"License order {order_id} must keep a stored version 1 record; the lowest stored version is "
                f"{rows[0].license_order_version}."
            )
        _check_version_chain(
            f"License order {order_id}", rows, "license_order_version", "prior_license_order_version"
        )
        _check_terminal_series(
            f"License order {order_id}",
            rows,
            "license_order_version",
            "status",
            TERMINAL_ORDER_VALUES,
        )
        for row in rows:
            if row.consortium_id != CONSORTIUM_ID:
                raise ValueError(
                    f"License order {order_id} version {row.license_order_version} field consortium_id is "
                    f"{row.consortium_id!r}; it must be {CONSORTIUM_ID!r}."
                )
            if row.package_code not in state.package_offers:
                raise ValueError(
                    f"License order {order_id} version {row.license_order_version} field package_code is "
                    f"{row.package_code!r}; accepted values are "
                    f"{sorted(state.package_offers)}."
                )

    licenses_by_id: Dict[str, List[License]] = {}
    for key, row in state.licenses.items():
        expected = f"{row.license_id}::v{row.license_version}"
        if key != expected:
            raise ValueError(
                f"/licenses/{key} must be stored under {expected!r}; record_key must equal the storage key."
            )
        licenses_by_id.setdefault(row.license_id, []).append(row)

    for license_id, rows in licenses_by_id.items():
        rows.sort(key=lambda r: r.license_version)
        if rows[0].license_version != 1:
            raise ValueError(
                f"License {license_id} must keep a stored version 1 record; the lowest stored version is "
                f"{rows[0].license_version}."
            )
        _check_version_chain(f"License {license_id}", rows, "license_version", "prior_license_version")
        _check_terminal_series(
            f"License {license_id}", rows, "license_version", "status", TERMINAL_LICENSE_VALUES
        )
        for row in rows:
            order_rows = orders_by_id.get(row.license_order_id)
            if not order_rows:
                raise ValueError(
                    f"License {license_id} version {row.license_version} field license_order_id is "
                    f"{row.license_order_id!r}; no exported order with that id exists."
                )
            cited = next(
                (o for o in order_rows if o.license_order_version == row.license_order_version), None
            )
            if cited is None:
                raise ValueError(
                    f"License {license_id} version {row.license_version} field license_order_version is "
                    f"{row.license_order_version}; that order version of {row.license_order_id} is not stored."
                )
            if row.consortium_id != cited.consortium_id:
                raise ValueError(
                    f"License {license_id} version {row.license_version} field consortium_id is "
                    f"{row.consortium_id!r}; order {row.license_order_id} version "
                    f"{cited.license_order_version} is for {cited.consortium_id!r}."
                )
            if row.package_code != cited.package_code:
                raise ValueError(
                    f"License {license_id} version {row.license_version} field package_code is "
                    f"{row.package_code!r}; order {row.license_order_id} version "
                    f"{cited.license_order_version} is for {cited.package_code!r}."
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class DriftlessConsortium:
    """The consortium resource-sharing coordinator's console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers (not agent-facing)
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time).astimezone(CHICAGO)

    def _today(self) -> date:
        return self._now().date()

    def _chicago_year(self) -> int:
        return self._now().year

    def _request_versions(self, request_id: str) -> List[IllRequest]:
        rows = [r for r in self.config.ill_requests.values() if r.request_id == request_id]
        rows.sort(key=lambda r: r.request_version)
        return rows

    def _route_versions(self, route_id: str) -> List[Route]:
        rows = [r for r in self.config.routes.values() if r.route_id == route_id]
        rows.sort(key=lambda r: r.route_version)
        return rows

    def _order_versions(self, license_order_id: str) -> List[LicenseOrder]:
        rows = [r for r in self.config.license_orders.values() if r.license_order_id == license_order_id]
        rows.sort(key=lambda r: r.license_order_version)
        return rows

    def _license_versions(self, license_id: str) -> List[License]:
        rows = [r for r in self.config.licenses.values() if r.license_id == license_id]
        rows.sort(key=lambda r: r.license_version)
        return rows

    def _current_request_ids(self) -> List[str]:
        return sorted({r.request_id for r in self.config.ill_requests.values()})

    def _current_route_ids(self) -> List[str]:
        return sorted({r.route_id for r in self.config.routes.values()})

    def _current_order_ids(self) -> List[str]:
        return sorted({r.license_order_id for r in self.config.license_orders.values()})

    def _current_license_ids(self) -> List[str]:
        return sorted({r.license_id for r in self.config.licenses.values()})

    def _current_licenses(self) -> List[License]:
        return [self._license_versions(lid)[-1] for lid in self._current_license_ids()]

    def _blocking_license(self, order_id: str, order_version: int) -> Optional[License]:
        for license_row in self._current_licenses():
            if (
                license_row.license_order_id == order_id
                and license_row.license_order_version == order_version
                and license_row.status == "ACTIVE"
            ):
                return license_row
        return None

    def _alloc_route_id(self):
        year = self._chicago_year()
        key = str(year)
        seq = int(self.config.route_seq.get(key, 0))
        taken = {row.route_id for row in self.config.routes.values()}
        while True:
            seq += 1
            candidate = f"RTE-{year}-{seq:04d}"
            if candidate not in taken:
                return candidate, key, seq

    def _alloc_order_id(self):
        year = self._chicago_year()
        key = str(year)
        seq = int(self.config.license_order_seq.get(key, 0))
        taken = {row.license_order_id for row in self.config.license_orders.values()}
        while True:
            seq += 1
            candidate = f"LIC-{year}-{seq:04d}"
            if candidate not in taken:
                return candidate, key, seq

    @staticmethod
    def _request_wire(row: IllRequest) -> dict:
        return {
            "request_id": row.request_id,
            "request_version": row.request_version,
            "requesting_library_id": row.requesting_library_id,
            "requesting_library_name": row.requesting_library_name,
            "pickup_location": row.pickup_location,
            "patron_token": row.patron_token,
            "title_id": row.title_id,
            "title": row.title,
            "author": row.author,
            "format": row.format,
            "needed_by": row.needed_by,
            "status": row.status,
            "prior_request_version": row.prior_request_version,
        }

    @staticmethod
    def _route_wire(row: Route) -> dict:
        return {
            "route_id": row.route_id,
            "route_version": row.route_version,
            "request_id": row.request_id,
            "request_version": row.request_version,
            "lender_library_id": row.lender_library_id,
            "lender_library_name": row.lender_library_name,
            "borrower_library_id": row.borrower_library_id,
            "borrower_library_name": row.borrower_library_name,
            "title_id": row.title_id,
            "title": row.title,
            "author": row.author,
            "format": row.format,
            "priority": row.priority,
            "needed_by": row.needed_by,
            "status": row.status,
            "prior_route_version": row.prior_route_version,
        }

    @staticmethod
    def _order_wire(row: LicenseOrder) -> dict:
        return {
            "license_order_id": row.license_order_id,
            "license_order_version": row.license_order_version,
            "consortium_id": row.consortium_id,
            "package_code": row.package_code,
            "title_count": row.title_count,
            "term_start": row.term_start,
            "term_end": row.term_end,
            "annual_fee": row.annual_fee,
            "currency": row.currency,
            "status": row.status,
            "prior_license_order_version": row.prior_license_order_version,
        }

    @staticmethod
    def _license_wire(row: License) -> dict:
        return {
            "license_id": row.license_id,
            "license_version": row.license_version,
            "license_order_id": row.license_order_id,
            "license_order_version": row.license_order_version,
            "consortium_id": row.consortium_id,
            "package_code": row.package_code,
            "access_url": row.access_url,
            "term_start": row.term_start,
            "term_end": row.term_end,
            "authorized_copies": row.authorized_copies,
            "status": row.status,
            "prior_license_version": row.prior_license_version,
        }

    def _in_term(self, term_start: str, term_end: str) -> bool:
        today = self._today()
        start = _parse_date(term_start)
        end = _parse_date(term_end)
        if start is None or end is None:
            return False
        return start <= today <= end

    @staticmethod
    def _check_paging(limit, offset) -> Optional[dict]:
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _refusal("invalid_limit", "limit must be an integer from 1 to 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _refusal("invalid_offset", "offset must be a non-negative integer.", "offset")
        return None

    # ------------------------------------------------------------------ #
    # Inbound ILL queue
    # ------------------------------------------------------------------ #
    @tool
    def import_ill_request(
        self,
        request_id: str,
        request_version: int,
        requesting_library_id: str,
        requesting_library_name: str,
        pickup_location: str,
        patron_token: str,
        title_id: str,
        title: str,
        author: str,
        format: Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"],
        needed_by: str,
        status: Literal["PENDING", "WITHDRAWN", "CANCELLED"],
        prior_request_version: Optional[int],
    ) -> dict:
        """Import one version of Vernon Public Library's ILL request handoff into the inbound queue.

        Stores the record exactly as received and never creates or changes a route. A new
        request_id must arrive at version 1 with a null prior link and status PENDING; a later
        version must be the current version plus one and link it, and must repeat every field.
        Vernon's fixed fields cannot change, and no version may follow a terminal one.

        Args:
            request_id: Business key of the request, e.g. ILL-2026-0042.
            request_version: Positive version of this request_id; 1 for a new request.
            requesting_library_id: Borrowing library code such as VPL-01.
            requesting_library_name: Borrowing library display name, e.g. Vernon Public Library.
            pickup_location: Vernon's pickup display label such as Main Circulation.
            patron_token: Opaque patron token such as PT-7F3A, fixed for the request_id.
            title_id: Bibliographic identifier such as OCLC-8842117, fixed for the request_id.
            title: Bibliographic display title.
            author: Bibliographic display author.
            format: One of BOOK, DVD, SCORE, MAP, KIT.
            needed_by: Patron deadline as YYYY-MM-DD in America/Chicago, e.g. 2026-10-15.
            status: PENDING, WITHDRAWN or CANCELLED; a first version must be PENDING.
            prior_request_version: Immediately preceding request version, or null on version 1.

        Returns:
            The stored request wire record, or a refusal error naming the offending field. No route is created.
        """
        for field_name, value in (
            ("request_id", request_id),
            ("requesting_library_id", requesting_library_id),
            ("requesting_library_name", requesting_library_name),
            ("pickup_location", pickup_location),
            ("patron_token", patron_token),
            ("title_id", title_id),
            ("title", title),
            ("author", author),
        ):
            if not _is_text(value):
                return _refusal("invalid_type", f"{field_name} must be a non-empty string.", field_name)
        if not _is_int(request_version) or request_version < 1:
            return _refusal(
                "invalid_version", "request_version must be a positive integer.", "request_version"
            )
        if format not in FORMAT_VALUES:
            return _refusal(
                "invalid_format", "format must be one of BOOK, DVD, SCORE, MAP, KIT.", "format"
            )
        if status not in REQUEST_STATUS_VALUES:
            return _refusal(
                "invalid_status",
                "status must be one of PENDING, WITHDRAWN, CANCELLED.",
                "status",
            )
        if _parse_date(needed_by) is None:
            return _refusal(
                "invalid_date", "needed_by must be a calendar date formatted YYYY-MM-DD.", "needed_by"
            )
        prior = prior_request_version
        if isinstance(prior, str) and prior.strip().lower() == "null":
            prior = None
        if prior is not None and (not _is_int(prior) or prior < 1):
            return _refusal(
                "invalid_prior_version",
                "prior_request_version must be a positive integer or null.",
                "prior_request_version",
            )

        incoming = {
            "request_id": request_id,
            "request_version": request_version,
            "requesting_library_id": requesting_library_id,
            "requesting_library_name": requesting_library_name,
            "pickup_location": pickup_location,
            "patron_token": patron_token,
            "title_id": title_id,
            "title": title,
            "author": author,
            "format": format,
            "needed_by": needed_by,
            "status": status,
            "prior_request_version": prior,
        }

        versions = self._request_versions(request_id)
        if not versions:
            if request_version != 1:
                return _refusal(
                    "invalid_version",
                    f"Request {request_id} has not been imported; a new request must arrive at version 1.",
                    "request_version",
                )
            if prior is not None:
                return _refusal(
                    "invalid_prior_version",
                    f"Request {request_id} version 1 must have prior_request_version null.",
                    "prior_request_version",
                )
            if status != "PENDING":
                return _refusal(
                    "invalid_status",
                    f"Request {request_id} version 1 must be PENDING; a new request cannot arrive {status}.",
                    "status",
                )
        else:
            current = versions[-1]
            existing = next((r for r in versions if r.request_version == request_version), None)
            if existing is not None:
                if self._request_wire(existing) == incoming:
                    return _refusal(
                        "duplicate_import",
                        f"Request {request_id} version {request_version} has already been imported "
                        "with identical values.",
                        "request_version",
                    )
                return _refusal(
                    "version_conflict",
                    f"Request {request_id} version {request_version} was already imported with "
                    "different values.",
                    "request_version",
                )
            if current.status in TERMINAL_REQUEST_VALUES:
                return _refusal(
                    "terminal_record",
                    f"Request {request_id} is already {current.status} at version "
                    f"{current.request_version}; no later import can revise it. Vernon must withdraw "
                    "and reissue under a new request_id.",
                    "request_id",
                )
            first = versions[0]
            if (
                requesting_library_id != first.requesting_library_id
                or patron_token != first.patron_token
                or title_id != first.title_id
            ):
                return _refusal(
                    "fixed_field_change",
                    f"Request {request_id} version 1 fixes requesting_library_id "
                    f"{first.requesting_library_id}, patron_token {first.patron_token} and title_id "
                    f"{first.title_id}; a mistyped title_id or patron_token requires a withdrawal and "
                    "a new request_id.",
                    "title_id",
                )
            if request_version < current.request_version:
                if request_version == 1:
                    if prior is not None:
                        return _refusal(
                            "invalid_prior_version",
                            f"Request {request_id} version 1 must have prior_request_version null.",
                            "prior_request_version",
                        )
                elif prior != request_version - 1 or not any(
                    r.request_version == request_version - 1 for r in versions
                ):
                    return _refusal(
                        "invalid_prior_version",
                        f"Request {request_id} version {request_version} must link the immediately "
                        f"preceding version {request_version - 1}, which must be stored.",
                        "prior_request_version",
                    )
            elif request_version == current.request_version + 1:
                if prior != current.request_version:
                    return _refusal(
                        "invalid_prior_version",
                        f"Request {request_id} version {request_version} must carry "
                        f"prior_request_version {current.request_version}.",
                        "prior_request_version",
                    )
            else:
                return _refusal(
                    "invalid_prior_version",
                    f"Request {request_id} is at version {current.request_version}; the next "
                    f"acceptable version is {current.request_version + 1} "
                    f"(or a stored historical version).",
                    "request_version",
                )

        try:
            stored = IllRequest(
                record_key=f"{request_id}::v{request_version}",
                request_id=request_id,
                request_version=request_version,
                requesting_library_id=requesting_library_id,
                requesting_library_name=requesting_library_name,
                pickup_location=pickup_location,
                patron_token=patron_token,
                title_id=title_id,
                title=title,
                author=author,
                format=format,
                needed_by=needed_by,
                status=status,
                prior_request_version=prior,
            )
        except ValidationError as exc:
            return _refusal("invalid_record", f"Request {request_id} was refused: {exc}", "request_id")
        self.config.ill_requests[stored.record_key] = stored
        return self._request_wire(stored)

    @tool
    def list_ill_requests(
        self,
        requesting_library_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current version of each imported ILL request in the inbound queue.

        Read-only discovery: no lookup by patron token or patron name exists. Filters with an
        unknown value simply match nothing.

        Args:
            requesting_library_id: Restrict to one borrowing library code such as VPL-01.
            status: Restrict to PENDING, WITHDRAWN or CANCELLED.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            Dict with items (current request wire records), total, limit and offset; use request_id
            next with get_ill_request, export_routed_request or withdraw_route.
        """
        paging_error = self._check_paging(limit, offset)
        if paging_error:
            return paging_error
        for field_name, value in (
            ("requesting_library_id", requesting_library_id),
            ("status", status),
        ):
            if value is not None and not isinstance(value, str):
                return _refusal("invalid_type", f"{field_name} must be a string.", field_name)

        matched: List[dict] = []
        for request_id in self._current_request_ids():
            current = self._request_versions(request_id)[-1]
            if requesting_library_id is not None and current.requesting_library_id != requesting_library_id:
                continue
            if status is not None and current.status != status:
                continue
            matched.append(self._request_wire(current))
        return {
            "items": matched[offset : offset + limit],
            "total": len(matched),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_ill_request(self, request_id: str) -> dict:
        """Read one imported request: its current version plus every stored version.

        Args:
            request_id: Business key to read, e.g. ILL-2026-0042.

        Returns:
            Dict with request_id, current_version and versions sorted newest first, each carrying
            every received wire field, including a later-arriving lower version kept as history.
        """
        if not _is_text(request_id):
            return _refusal("invalid_type", "request_id must be a non-empty string.", "request_id")
        versions = self._request_versions(request_id)
        if not versions:
            return _refusal(
                "unknown_request", f"Request {request_id} has not been imported.", "request_id"
            )
        return {
            "request_id": request_id,
            "current_version": versions[-1].request_version,
            "versions": [self._request_wire(row) for row in reversed(versions)],
        }

    # ------------------------------------------------------------------ #
    # Route preparation and export
    # ------------------------------------------------------------------ #
    @tool
    def export_routed_request(
        self,
        request_id: str,
        lender_library_id: str,
        priority: Literal["STANDARD", "RUSH"] = "STANDARD",
        route_id: Optional[str] = None,
    ) -> dict:
        """Export the DLC -> lending library routed-request handoff, as a first route or a correction.

        Routes only a current PENDING request whose needed_by has not passed in America/Chicago,
        to an active LENDER party other than the borrower whose policy covers the request format.
        Every request-derived field is copied from the current request version and the request
        itself is never modified. Omit route_id for a first export; supply the current route_id to
        re-transmit the route at the next version after the request changes.

        Args:
            request_id: Request to route, e.g. ILL-2026-0042.
            lender_library_id: Lender code from the directory, e.g. RUL-02.
            priority: STANDARD or RUSH; defaults to STANDARD.
            route_id: Omit to allocate a new route_id; supply the current route_id to correct it.

        Returns:
            The exported route wire record (route_id, route_version, request_version, status,
            needed_by, prior_route_version); pass route_id to get_route or withdraw_route.
        """
        if not _is_text(request_id):
            return _refusal("invalid_type", "request_id must be a non-empty string.", "request_id")
        if not _is_text(lender_library_id):
            return _refusal(
                "invalid_type", "lender_library_id must be a non-empty string.", "lender_library_id"
            )
        if route_id is not None and not _is_text(route_id):
            return _refusal("invalid_type", "route_id must be a non-empty string.", "route_id")
        if priority not in PRIORITY_VALUES:
            return _refusal("invalid_priority", "priority must be STANDARD or RUSH.", "priority")

        versions = self._request_versions(request_id)
        if not versions:
            return _refusal(
                "unknown_request", f"Request {request_id} has not been imported.", "request_id"
            )
        request = versions[-1]
        if request.status != "PENDING":
            return _refusal(
                "request_not_routable",
                f"Request {request_id} version {request.request_version} is {request.status}; only a "
                "current PENDING request can be routed.",
                "request_id",
            )
        if request.needed_by < self._today().isoformat():
            return _refusal(
                "needed_by_passed",
                f"Request {request_id} needed_by {request.needed_by} is before "
                f"{self._today().isoformat()} in America/Chicago.",
                "request_id",
            )

        lender = self.config.directory.get(lender_library_id)
        if lender is None or lender.role != "LENDER" or not lender.active:
            return _refusal(
                "ineligible_lender",
                f"{lender_library_id} is not an active LENDING party in the member directory.",
                "lender_library_id",
            )
        if lender_library_id == request.requesting_library_id:
            return _refusal(
                "ineligible_lender",
                f"Lender {lender_library_id} is the requesting library of record for {request_id}.",
                "lender_library_id",
            )
        policy = self.config.lender_policies.get(lender_library_id)
        if policy is None or not policy.returnable_lending:
            return _refusal(
                "format_not_covered",
                f"{lender_library_id} has no returnable lending policy row.",
                "lender_library_id",
            )
        if request.format not in policy.formats:
            return _refusal(
                "format_not_covered",
                f"{lender_library_id} does not lend format {request.format}; it covers "
                f"{', '.join(policy.formats)}.",
                "lender_library_id",
            )

        if route_id is None:
            for existing_id in self._current_route_ids():
                current_route = self._route_versions(existing_id)[-1]
                if current_route.request_id == request_id and current_route.status == "ROUTED":
                    return _refusal(
                        "active_route_exists",
                        f"Request {request_id} already has a ROUTED route {existing_id}; pass its "
                        "route_id to export a correction.",
                        "route_id",
                    )
            new_route_id, year_key, seq_value = self._alloc_route_id()
            route_version = 1
            prior = None
        else:
            route_versions = self._route_versions(route_id)
            if not route_versions:
                return _refusal(
                    "unknown_route", f"Route {route_id} has not been exported.", "route_id"
                )
            current_route = route_versions[-1]
            if current_route.status != "ROUTED":
                return _refusal(
                    "route_terminal",
                    f"Route {route_id} is already {current_route.status} at version "
                    f"{current_route.route_version} and cannot be revised.",
                    "route_id",
                )
            if current_route.request_id != request_id:
                return _refusal(
                    "fixed_field_change",
                    f"Route {route_id} routes request {current_route.request_id}; request_id is fixed "
                    "on a route, so export the route for its own request.",
                    "request_id",
                )
            if current_route.lender_library_id != lender_library_id:
                return _refusal(
                    "fixed_field_change",
                    f"Route {route_id} is assigned to lender {current_route.lender_library_id}; the "
                    "lender is fixed, so withdraw it and export a new route_id.",
                    "lender_library_id",
                )
            new_route_id = route_id
            year_key = None
            seq_value = None
            route_version = current_route.route_version + 1
            prior = current_route.route_version

        record_key = f"{new_route_id}::v{route_version}"
        try:
            route = Route(
                record_key=record_key,
                route_id=new_route_id,
                route_version=route_version,
                request_id=request.request_id,
                request_version=request.request_version,
                lender_library_id=lender.party_id,
                lender_library_name=lender.name,
                borrower_library_id=request.requesting_library_id,
                borrower_library_name=request.requesting_library_name,
                title_id=request.title_id,
                title=request.title,
                author=request.author,
                format=request.format,
                priority=priority,
                needed_by=request.needed_by,
                status="ROUTED",
                prior_route_version=prior,
            )
        except ValidationError as exc:
            return _refusal(
                "invalid_record", f"Route for {request_id} was refused: {exc}", "request_id"
            )

        self.config.routes[route.record_key] = route
        if year_key is not None and seq_value is not None:
            self.config.route_seq[year_key] = seq_value
        return self._route_wire(route)

    @tool
    def withdraw_route(self, route_id: str) -> dict:
        """Retire the current ROUTED version of a route by writing a terminal version of it.

        Writes CANCELLED when the request's current version is CANCELLED and WITHDRAWN otherwise
        (a withdrawn request, or a consortium-side retraction of still-PENDING work). Lender,
        borrower and priority are kept from the current route version while request_version,
        bibliographic values and needed_by come from the current request version. No dispatch or
        delivery is created or reversed; the terminal route only stops authorizing a future one.

        Args:
            route_id: Route to retire, from export_routed_request, list_routes or get_route.

        Returns:
            The new terminal route wire record with prior_route_version linking the previous
            version; a request that is still PENDING may be routed again under a new route_id.
        """
        if not _is_text(route_id):
            return _refusal("invalid_type", "route_id must be a non-empty string.", "route_id")
        versions = self._route_versions(route_id)
        if not versions:
            return _refusal("unknown_route", f"Route {route_id} has not been exported.", "route_id")
        current_route = versions[-1]
        if current_route.status != "ROUTED":
            return _refusal(
                "route_terminal",
                f"Route {route_id} is already {current_route.status} and cannot be revised.",
                "route_id",
            )
        request_versions = self._request_versions(current_route.request_id)
        if not request_versions:
            return _refusal(
                "unknown_request",
                f"Route {route_id} cites request {current_route.request_id}, which is not imported.",
                "route_id",
            )
        request = request_versions[-1]
        terminal_status = "CANCELLED" if request.status == "CANCELLED" else "WITHDRAWN"

        record_key = f"{route_id}::v{current_route.route_version + 1}"
        try:
            route = Route(
                record_key=record_key,
                route_id=route_id,
                route_version=current_route.route_version + 1,
                request_id=current_route.request_id,
                request_version=request.request_version,
                lender_library_id=current_route.lender_library_id,
                lender_library_name=current_route.lender_library_name,
                borrower_library_id=current_route.borrower_library_id,
                borrower_library_name=current_route.borrower_library_name,
                title_id=request.title_id,
                title=request.title,
                author=request.author,
                format=request.format,
                priority=current_route.priority,
                needed_by=request.needed_by,
                status=terminal_status,
                prior_route_version=current_route.route_version,
            )
        except ValidationError as exc:
            return _refusal(
                "invalid_record", f"Withdrawal of route {route_id} was refused: {exc}", "route_id"
            )
        self.config.routes[route.record_key] = route
        return self._route_wire(route)

    @tool
    def list_routes(
        self,
        request_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current version of each exported route.

        Read-only discovery of what each lending library currently holds authority for. Filters
        with an unknown value simply match nothing.

        Args:
            request_id: Restrict to routes of one request, e.g. ILL-2026-0042.
            status: Restrict to ROUTED, WITHDRAWN or CANCELLED.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            Dict with items (current route wire records), total, limit and offset; use route_id
            next with get_route, withdraw_route or export_routed_request.
        """
        paging_error = self._check_paging(limit, offset)
        if paging_error:
            return paging_error
        for field_name, value in (("request_id", request_id), ("status", status)):
            if value is not None and not isinstance(value, str):
                return _refusal("invalid_type", f"{field_name} must be a string.", field_name)

        matched: List[dict] = []
        for route_key in self._current_route_ids():
            current = self._route_versions(route_key)[-1]
            if request_id is not None and current.request_id != request_id:
                continue
            if status is not None and current.status != status:
                continue
            matched.append(self._route_wire(current))
        return {
            "items": matched[offset : offset + limit],
            "total": len(matched),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_route(self, route_id: str) -> dict:
        """Read one route: its current version plus every stored version.

        Args:
            route_id: Business key to read, e.g. RTE-2026-0117.

        Returns:
            Dict with route_id, current_version and versions sorted newest first, each showing the
            request_version it relied on and every other exported wire field.
        """
        if not _is_text(route_id):
            return _refusal("invalid_type", "route_id must be a non-empty string.", "route_id")
        versions = self._route_versions(route_id)
        if not versions:
            return _refusal("unknown_route", f"Route {route_id} has not been exported.", "route_id")
        return {
            "route_id": route_id,
            "current_version": versions[-1].route_version,
            "versions": [self._route_wire(row) for row in reversed(versions)],
        }

    # ------------------------------------------------------------------ #
    # License ordering
    # ------------------------------------------------------------------ #
    @tool
    def export_license_order(
        self,
        package_code: str,
        title_count: int,
        term_start: str,
        term_end: str,
        annual_fee: float,
        currency: str = "USD",
        license_order_id: Optional[str] = None,
    ) -> dict:
        """Export the DLC -> Lumen Content license-order handoff, as a first order or a correction.

        The package must exist in the package offers, title_count and annual_fee must be positive,
        currency must be USD, and term_start must precede term_end. Omit license_order_id for a
        first SUBMITTED order; supply the current id to re-transmit every field at the next version.
        package_code and consortium_id are fixed, and a correction is refused once an ACTIVE Lumen
        license cites the current order version.

        Args:
            package_code: Package to purchase, e.g. PKG-DRIFTLESS-2026; fixed on an existing order.
            title_count: Positive count of titles covered.
            term_start: Term start as YYYY-MM-DD in America/Chicago, e.g. 2026-09-01.
            term_end: Term end as YYYY-MM-DD after term_start, e.g. 2027-08-31.
            annual_fee: Positive USD decimal amount, e.g. 48500.00; no per-title calculation applies.
            currency: USD only; defaults to USD.
            license_order_id: Omit to allocate a new id; supply the current id to correct it.

        Returns:
            The exported order wire record (license_order_id, license_order_version, status,
            prior_license_order_version); cite that version when checking Lumen's confirmation.
        """
        if not _is_text(package_code):
            return _refusal("invalid_type", "package_code must be a non-empty string.", "package_code")
        if not _is_int(title_count) or title_count < 1:
            return _refusal(
                "invalid_title_count", "title_count must be a positive integer.", "title_count"
            )
        if not _is_text(currency):
            return _refusal("invalid_type", "currency must be a non-empty string.", "currency")
        if _parse_date(term_start) is None:
            return _refusal(
                "invalid_term", "term_start must be a calendar date formatted YYYY-MM-DD.", "term_start"
            )
        if _parse_date(term_end) is None:
            return _refusal(
                "invalid_term", "term_end must be a calendar date formatted YYYY-MM-DD.", "term_end"
            )
        if not term_start < term_end:
            return _refusal(
                "invalid_term",
                f"term_start {term_start} must be before term_end {term_end}.",
                "term_end",
            )
        amount = _parse_money(annual_fee)
        if amount is None or amount <= 0:
            return _refusal(
                "invalid_annual_fee",
                "annual_fee must be a positive, finite USD decimal amount.",
                "annual_fee",
            )
        if license_order_id is not None and not _is_text(license_order_id):
            return _refusal(
                "invalid_type", "license_order_id must be a non-empty string.", "license_order_id"
            )

        offer = self.config.package_offers.get(package_code)
        if offer is None:
            return _refusal(
                "unknown_package",
                f"Package {package_code} is not offered; accepted values are "
                f"{sorted(self.config.package_offers)}.",
                "package_code",
            )
        if currency != "USD" or currency != offer.currency:
            return _refusal(
                "unsupported_currency",
                f"Currency {currency} is not supported; orders are placed in {offer.currency}.",
                "currency",
            )

        if license_order_id is None:
            new_order_id, year_key, seq_value = self._alloc_order_id()
            order_version = 1
            prior = None
        else:
            order_versions = self._order_versions(license_order_id)
            if not order_versions:
                return _refusal(
                    "unknown_order",
                    f"License order {license_order_id} has not been exported.",
                    "license_order_id",
                )
            current_order = order_versions[-1]
            if current_order.status != "SUBMITTED":
                return _refusal(
                    "terminal_order",
                    f"License order {license_order_id} is already {current_order.status} and cannot "
                    "be revised; a new order needs a new license_order_id.",
                    "license_order_id",
                )
            if current_order.package_code != package_code:
                return _refusal(
                    "fixed_field_change",
                    f"License order {license_order_id} buys package {current_order.package_code}; "
                    "package_code is fixed, so place a new order for a different package.",
                    "package_code",
                )
            blocking = self._blocking_license(
                license_order_id, current_order.license_order_version
            )
            if blocking is not None:
                return _refusal(
                    "license_confirmed",
                    f"License {blocking.license_id} is ACTIVE against order {license_order_id} "
                    f"version {current_order.license_order_version}; changes must arrive as a new "
                    "license version from Lumen.",
                    "license_order_id",
                )
            new_order_id = license_order_id
            year_key = None
            seq_value = None
            order_version = current_order.license_order_version + 1
            prior = current_order.license_order_version

        record_key = f"{new_order_id}::v{order_version}"
        try:
            order = LicenseOrder(
                record_key=record_key,
                license_order_id=new_order_id,
                license_order_version=order_version,
                consortium_id=CONSORTIUM_ID,
                package_code=package_code,
                title_count=title_count,
                term_start=term_start,
                term_end=term_end,
                annual_fee=float(amount),
                currency=currency,
                status="SUBMITTED",
                prior_license_order_version=prior,
            )
        except ValidationError as exc:
            return _refusal(
                "invalid_record",
                f"License order for {package_code} was refused: {exc}",
                "package_code",
            )

        self.config.license_orders[order.record_key] = order
        if year_key is not None and seq_value is not None:
            self.config.license_order_seq[year_key] = seq_value
        return self._order_wire(order)

    @tool
    def cancel_license_order(self, license_order_id: str) -> dict:
        """Terminate an unconfirmed license order by writing a CANCELLED version of it.

        Available only while the order's current version is SUBMITTED and no current ACTIVE
        Lumen license cites it; every other field is re-transmitted unchanged. A cancelled order
        is terminal, so a new order needs a new license_order_id.

        Args:
            license_order_id: Order to cancel, from export_license_order, list_license_orders or get_license_order.

        Returns:
            The cancelled order wire record with status CANCELLED and prior_license_order_version
            linking the previously current version.
        """
        if not _is_text(license_order_id):
            return _refusal(
                "invalid_type", "license_order_id must be a non-empty string.", "license_order_id"
            )
        versions = self._order_versions(license_order_id)
        if not versions:
            return _refusal(
                "unknown_order",
                f"License order {license_order_id} has not been exported.",
                "license_order_id",
            )
        current_order = versions[-1]
        if current_order.status != "SUBMITTED":
            return _refusal(
                "terminal_order",
                f"License order {license_order_id} is already {current_order.status} and cannot be cancelled again.",
                "license_order_id",
            )
        blocking = self._blocking_license(license_order_id, current_order.license_order_version)
        if blocking is not None:
            return _refusal(
                "license_confirmed",
                f"Order {license_order_id} version {current_order.license_order_version} is already "
                f"confirmed by ACTIVE license {blocking.license_id}.",
                "license_order_id",
            )

        record_key = f"{license_order_id}::v{current_order.license_order_version + 1}"
        try:
            order = LicenseOrder(
                record_key=record_key,
                license_order_id=license_order_id,
                license_order_version=current_order.license_order_version + 1,
                consortium_id=current_order.consortium_id,
                package_code=current_order.package_code,
                title_count=current_order.title_count,
                term_start=current_order.term_start,
                term_end=current_order.term_end,
                annual_fee=current_order.annual_fee,
                currency=current_order.currency,
                status="CANCELLED",
                prior_license_order_version=current_order.license_order_version,
            )
        except ValidationError as exc:
            return _refusal(
                "invalid_record",
                f"Cancellation of order {license_order_id} was refused: {exc}",
                "license_order_id",
            )
        self.config.license_orders[order.record_key] = order
        return self._order_wire(order)

    @tool
    def import_license_confirmation(
        self,
        license_id: str,
        license_version: int,
        license_order_id: str,
        license_order_version: int,
        consortium_id: str,
        package_code: str,
        access_url: str,
        term_start: str,
        term_end: str,
        authorized_copies: int,
        status: Literal["ACTIVE", "EXPIRED", "CANCELLED"],
        prior_license_version: Optional[int],
    ) -> dict:
        """Import one Lumen Content license confirmation, amendment or cancellation handoff.

        The cited order must exist, be current at license_order_version and be SUBMITTED, and the
        consortium and package must match it. A new license_id arrives at version 1 with a null
        prior link and may not duplicate an order version another license already confirms; a later
        version must be the current version plus one, link it, repeat every field and cannot follow
        a terminal status. Granted terms, access URL and copy count are stored exactly as sent.

        Args:
            license_id: Lumen's license business key, e.g. LCN-2026-0087.
            license_version: Positive version of this license_id; 1 for a first confirmation.
            license_order_id: Order being confirmed, e.g. LIC-2026-0031, fixed for the license_id.
            license_order_version: Order version cited; must equal the order's current version.
            consortium_id: Licensee code, DLC-01, matching the order.
            package_code: Package code matching the order, e.g. PKG-DRIFTLESS-2026.
            access_url: Vendor access URL preserved exactly.
            term_start: Granted term start as YYYY-MM-DD in America/Chicago.
            term_end: Granted term end as YYYY-MM-DD after term_start.
            authorized_copies: Granted positive copy count from Lumen.
            status: ACTIVE, EXPIRED or CANCELLED.
            prior_license_version: Immediately preceding license version, or null on version 1.

        Returns:
            The stored license wire record exactly as received, or a refusal naming the offending field.
        """
        for field_name, value in (
            ("license_id", license_id),
            ("license_order_id", license_order_id),
            ("consortium_id", consortium_id),
            ("package_code", package_code),
            ("access_url", access_url),
        ):
            if not _is_text(value):
                return _refusal("invalid_type", f"{field_name} must be a non-empty string.", field_name)
        if not _is_int(license_version) or license_version < 1:
            return _refusal(
                "invalid_version", "license_version must be a positive integer.", "license_version"
            )
        if not _is_int(license_order_version) or license_order_version < 1:
            return _refusal(
                "invalid_version",
                "license_order_version must be a positive integer.",
                "license_order_version",
            )
        if not _is_int(authorized_copies) or authorized_copies < 1:
            return _refusal(
                "invalid_authorized_copies",
                "authorized_copies must be a positive integer.",
                "authorized_copies",
            )
        if status not in LICENSE_STATUS_VALUES:
            return _refusal(
                "invalid_status", "status must be one of ACTIVE, EXPIRED, CANCELLED.", "status"
            )
        if _parse_date(term_start) is None:
            return _refusal(
                "invalid_term", "term_start must be a calendar date formatted YYYY-MM-DD.", "term_start"
            )
        if _parse_date(term_end) is None:
            return _refusal(
                "invalid_term", "term_end must be a calendar date formatted YYYY-MM-DD.", "term_end"
            )
        if not term_start < term_end:
            return _refusal(
                "invalid_term", f"term_start {term_start} must be before term_end {term_end}.", "term_end"
            )
        prior = prior_license_version
        if isinstance(prior, str) and prior.strip().lower() == "null":
            prior = None
        if prior is not None and (not _is_int(prior) or prior < 1):
            return _refusal(
                "invalid_prior_version",
                "prior_license_version must be a positive integer or null.",
                "prior_license_version",
            )

        order_versions = self._order_versions(license_order_id)
        if not order_versions:
            return _refusal(
                "unknown_order",
                f"License order {license_order_id} has not been exported by the consortium.",
                "license_order_id",
            )
        order = order_versions[-1]
        if order.license_order_version != license_order_version:
            return _refusal(
                "stale_order_version",
                f"Order {license_order_id} is at version {order.license_order_version}; the "
                f"confirmation cites version {license_order_version}.",
                "license_order_version",
            )
        if order.status != "SUBMITTED":
            return _refusal(
                "order_not_submittable",
                f"Order {license_order_id} version {order.license_order_version} is {order.status}; "
                "Lumen confirms only a current SUBMITTED order.",
                "license_order_id",
            )
        if consortium_id != order.consortium_id or package_code != order.package_code:
            return _refusal(
                "order_mismatch",
                f"Order {license_order_id} is for consortium {order.consortium_id} package "
                f"{order.package_code}.",
                "package_code",
            )

        incoming = {
            "license_id": license_id,
            "license_version": license_version,
            "license_order_id": license_order_id,
            "license_order_version": license_order_version,
            "consortium_id": consortium_id,
            "package_code": package_code,
            "access_url": access_url,
            "term_start": term_start,
            "term_end": term_end,
            "authorized_copies": authorized_copies,
            "status": status,
            "prior_license_version": prior,
        }

        versions = self._license_versions(license_id)
        if not versions:
            if license_version != 1:
                return _refusal(
                    "invalid_version",
                    f"License {license_id} has not been received; a new license must arrive at version 1.",
                    "license_version",
                )
            if prior is not None:
                return _refusal(
                    "invalid_prior_version",
                    f"License {license_id} version 1 must have prior_license_version null.",
                    "prior_license_version",
                )
            for row in self.config.licenses.values():
                if (
                    row.license_order_id == license_order_id
                    and row.license_order_version == license_order_version
                ):
                    return _refusal(
                        "order_already_confirmed",
                        f"Order {license_order_id} version {license_order_version} is already "
                        f"confirmed by license {row.license_id}.",
                        "license_order_id",
                    )
        else:
            current = versions[-1]
            existing = next((r for r in versions if r.license_version == license_version), None)
            if existing is not None:
                if self._license_wire(existing) == incoming:
                    return _refusal(
                        "duplicate_import",
                        f"License {license_id} version {license_version} has already been imported "
                        "with identical values.",
                        "license_version",
                    )
                return _refusal(
                    "version_conflict",
                    f"License {license_id} version {license_version} was already imported with "
                    "different values.",
                    "license_version",
                )
            if current.status in TERMINAL_LICENSE_VALUES:
                return _refusal(
                    "terminal_record",
                    f"License {license_id} is already {current.status} at version "
                    f"{current.license_version}; a later version cannot reactivate it under the same "
                    "license_id.",
                    "license_id",
                )
            first = versions[0]
            if (
                license_order_id != first.license_order_id
                or consortium_id != first.consortium_id
                or package_code != first.package_code
            ):
                return _refusal(
                    "fixed_field_change",
                    f"License {license_id} version 1 fixes license_order_id "
                    f"{first.license_order_id}, consortium_id {first.consortium_id} and package_code "
                    f"{first.package_code}.",
                    "package_code",
                )
            if license_version < current.license_version:
                if license_version == 1:
                    if prior is not None:
                        return _refusal(
                            "invalid_prior_version",
                            f"License {license_id} version 1 must have prior_license_version null.",
                            "prior_license_version",
                        )
                elif prior != license_version - 1 or not any(
                    r.license_version == license_version - 1 for r in versions
                ):
                    return _refusal(
                        "invalid_prior_version",
                        f"License {license_id} version {license_version} must link the immediately "
                        f"preceding version {license_version - 1}, which must be stored.",
                        "prior_license_version",
                    )
            elif license_version == current.license_version + 1:
                if prior != current.license_version:
                    return _refusal(
                        "invalid_prior_version",
                        f"License {license_id} version {license_version} must carry "
                        f"prior_license_version {current.license_version}.",
                        "prior_license_version",
                    )
            else:
                return _refusal(
                    "invalid_prior_version",
                    f"License {license_id} is at version {current.license_version}; the next "
                    f"acceptable version is {current.license_version + 1} (or a stored historical "
                    "version).",
                    "license_version",
                )

        record_key = f"{license_id}::v{license_version}"
        try:
            license_row = License(
                record_key=record_key,
                license_id=license_id,
                license_version=license_version,
                license_order_id=license_order_id,
                license_order_version=license_order_version,
                consortium_id=consortium_id,
                package_code=package_code,
                access_url=access_url,
                term_start=term_start,
                term_end=term_end,
                authorized_copies=authorized_copies,
                status=status,
                prior_license_version=prior,
            )
        except ValidationError as exc:
            return _refusal(
                "invalid_record", f"License {license_id} was refused: {exc}", "license_id"
            )
        self.config.licenses[license_row.record_key] = license_row
        return self._license_wire(license_row)

    @tool
    def list_license_orders(
        self,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current version of each license order the consortium has exported.

        Read-only discovery so the coordinator can correct, cancel or await confirmation. A status
        filter with an unknown value simply matches nothing.

        Args:
            status: Restrict to SUBMITTED or CANCELLED.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            Dict with items (current order wire records), total, limit and offset; use
            license_order_id next with get_license_order, cancel_license_order or export_license_order.
        """
        paging_error = self._check_paging(limit, offset)
        if paging_error:
            return paging_error
        if status is not None and not isinstance(status, str):
            return _refusal("invalid_type", "status must be a string.", "status")

        matched: List[dict] = []
        for order_key in self._current_order_ids():
            current = self._order_versions(order_key)[-1]
            if status is not None and current.status != status:
                continue
            matched.append(self._order_wire(current))
        return {
            "items": matched[offset : offset + limit],
            "total": len(matched),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_license_order(self, license_order_id: str) -> dict:
        """Read one license order: its current version plus every stored version.

        Args:
            license_order_id: Business key to read, e.g. LIC-2026-0031.

        Returns:
            Dict with license_order_id, current_version and versions sorted newest first, each
            carrying every exported wire field so corrections stay auditable.
        """
        if not _is_text(license_order_id):
            return _refusal(
                "invalid_type", "license_order_id must be a non-empty string.", "license_order_id"
            )
        versions = self._order_versions(license_order_id)
        if not versions:
            return _refusal(
                "unknown_order",
                f"License order {license_order_id} has not been exported.",
                "license_order_id",
            )
        return {
            "license_order_id": license_order_id,
            "current_version": versions[-1].license_order_version,
            "versions": [self._order_wire(row) for row in reversed(versions)],
        }

    @tool
    def list_license_confirmations(
        self,
        license_order_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current version of each Lumen license received, with a derived in-term flag.

        Read-only discovery; in_term is computed from current_time for the response only and is
        never stored, and a license status is never rewritten at term end. Filters with an unknown
        value simply match nothing.

        Args:
            license_order_id: Restrict to licenses citing one order, e.g. LIC-2026-0031.
            status: Restrict to ACTIVE, EXPIRED or CANCELLED.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Number of matching records to skip; defaults to 0.

        Returns:
            Dict with items (current license wire records plus in_term), total, limit and offset;
            use license_id next with get_license_confirmation.
        """
        paging_error = self._check_paging(limit, offset)
        if paging_error:
            return paging_error
        for field_name, value in (("license_order_id", license_order_id), ("status", status)):
            if value is not None and not isinstance(value, str):
                return _refusal("invalid_type", f"{field_name} must be a string.", field_name)

        matched: List[dict] = []
        for license_key in self._current_license_ids():
            current = self._license_versions(license_key)[-1]
            if license_order_id is not None and current.license_order_id != license_order_id:
                continue
            if status is not None and current.status != status:
                continue
            item = self._license_wire(current)
            item["in_term"] = self._in_term(current.term_start, current.term_end)
            matched.append(item)
        return {
            "items": matched[offset : offset + limit],
            "total": len(matched),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_license_confirmation(self, license_id: str) -> dict:
        """Read one Lumen license: its current version plus every stored version.

        Args:
            license_id: Lumen license key to read, e.g. LCN-2026-0087.

        Returns:
            Dict with license_id, current_version, a derived in_term for the current version
            (computed from current_time, never stored) and versions sorted newest first, each
            showing the order version it relied on.
        """
        if not _is_text(license_id):
            return _refusal("invalid_type", "license_id must be a non-empty string.", "license_id")
        versions = self._license_versions(license_id)
        if not versions:
            return _refusal(
                "unknown_license", f"License {license_id} has not been received.", "license_id"
            )
        current = versions[-1]
        return {
            "license_id": license_id,
            "current_version": current.license_version,
            "in_term": self._in_term(current.term_start, current.term_end),
            "versions": [self._license_wire(row) for row in reversed(versions)],
        }

    # ------------------------------------------------------------------ #
    # Reference data
    # ------------------------------------------------------------------ #
    @tool
    def list_reference_data(
        self,
        category: Literal["parties", "lender_policies", "packages", "vocabularies", "all"] = "all",
    ) -> dict:
        """Return the directory, lender policies, package offer defaults and shared closed vocabularies.

        Pure read of the seeded reference rows; it creates no business record and changes no state.

        Args:
            category: One of parties, lender_policies, packages, vocabularies, or all; defaults to all.

        Returns:
            Dict with the requested sections: parties, lender_policies, packages, and the shared
            formats, priorities, request/route/order/license status vocabularies.
        """
        if category not in ("parties", "lender_policies", "packages", "vocabularies", "all"):
            return _refusal(
                "invalid_category",
                "category must be one of parties, lender_policies, packages, vocabularies, all.",
                "category",
            )
        payload: dict = {}
        if category in ("parties", "all"):
            payload["parties"] = [
                {
                    "party_id": row.party_id,
                    "name": row.name,
                    "role": row.role,
                    "active": row.active,
                }
                for row in (self.config.directory[key] for key in sorted(self.config.directory))
            ]
        if category in ("lender_policies", "all"):
            payload["lender_policies"] = [
                {
                    "library_id": row.library_id,
                    "returnable_lending": row.returnable_lending,
                    "formats": list(row.formats),
                    "default_priority": row.default_priority,
                }
                for row in (
                    self.config.lender_policies[key] for key in sorted(self.config.lender_policies)
                )
            ]
        if category in ("packages", "all"):
            payload["packages"] = [
                {
                    "package_code": row.package_code,
                    "display_name": row.display_name,
                    "default_title_count": row.default_title_count,
                    "default_annual_fee": row.default_annual_fee,
                    "currency": row.currency,
                    "default_term_start": row.default_term_start,
                    "default_term_end": row.default_term_end,
                }
                for row in (
                    self.config.package_offers[key] for key in sorted(self.config.package_offers)
                )
            ]
        if category in ("vocabularies", "all"):
            payload["formats"] = list(FORMAT_VALUES)
            payload["priorities"] = list(PRIORITY_VALUES)
            payload["request_statuses"] = list(REQUEST_STATUS_VALUES)
            payload["route_statuses"] = list(ROUTE_STATUS_VALUES)
            payload["license_order_statuses"] = list(ORDER_STATUS_VALUES)
            payload["license_statuses"] = list(LICENSE_STATUS_VALUES)
        return payload


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: stamp the consortium console's current instant.

    No consortium record changes status with time alone, so advancing the clock only
    updates current_time for later needed_by and in_term comparisons.
    """
    _parse_instant(new_time)
    updated = dict(state)
    updated["current_time"] = new_time.strip()
    return updated


DATABASE_SCHEMA = [
    DirectoryParty,
    LenderPolicy,
    PackageOffer,
    IllRequest,
    Route,
    LicenseOrder,
    License,
    MainModel,
]

TOOL_CLASS = DriftlessConsortium
