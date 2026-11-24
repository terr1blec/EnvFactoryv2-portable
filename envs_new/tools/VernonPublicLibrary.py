"""VernonPublicLibrary — interlibrary-loan desk environment.

State module and agent tools for Vernon Public Library (VPL-01): the borrowing-side
ILL desk of the 2026-27 Driftless Consortium resource-sharing year. The library
exports versioned patron ILL requests to Driftless Consortium, imports Badger
Courier delivery confirmations, records local loan due dates and exports versioned
return dispatches. It never routes requests and never takes courier custody.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared reference records and closed vocabularies
# ---------------------------------------------------------------------------

LIBRARY_ID = "VPL-01"
LIBRARY_NAME = "Vernon Public Library"
CONSORTIUM_ID = "DLC-01"
CONSORTIUM_NAME = "Driftless Consortium"
COURIER_ID = "BCL-03"
LENDER_LIBRARY_ID = "RUL-02"

REQUEST_FORMATS = ("BOOK", "DVD", "SCORE", "MAP", "KIT")
DELIVERY_CONDITIONS = ("GOOD", "DAMAGED", "MISSING")

OPENING_TIME = "2026-08-24T14:00:00+00:00"

RequestFormat = Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"]
RequestStatus = Literal["PENDING", "WITHDRAWN"]
DeliveryCondition = Literal["GOOD", "DAMAGED", "MISSING"]
DeliveryStatus = Literal["DELIVERED"]
ReturnStatus = Literal["READY_FOR_PICKUP", "CANCELLED"]
DraftStatus = Literal["DRAFT"]

KEY_SEP = "|"

# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------


def _row_key(business_id: str, version: int) -> str:
    """Deterministic storage key for one version of a versioned business record."""
    return f"{business_id}{KEY_SEP}{version}"


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_utc(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        return None
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_date(instant: datetime) -> date:
    """Calendar date in America/Chicago for a UTC instant."""
    try:
        from zoneinfo import ZoneInfo

        return instant.astimezone(ZoneInfo("America/Chicago")).date()
    except Exception:
        pass
    year = instant.year
    dst_start = datetime(
        _nth_sunday(year, 3, 2).year,
        _nth_sunday(year, 3, 2).month,
        _nth_sunday(year, 3, 2).day,
        8,
        0,
        tzinfo=timezone.utc,
    )
    end = _nth_sunday(year, 11, 1)
    dst_end = datetime(end.year, end.month, end.day, 7, 0, tzinfo=timezone.utc)
    offset = timedelta(hours=-5) if dst_start <= instant < dst_end else timedelta(hours=-6)
    return (instant + offset).date()


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class RequestDraft(BaseModel):
    """Local unsent working copy of a patron ILL request; no business version."""

    draft_id: str = Field(default="", description="Local draft identifier returned by create_request_draft.")
    patron_token: str = Field(default="", description="Opaque active local patron token; never a patron name.")
    title_id: str = Field(default="", description="Bibliographic identifier; fixed once the request is exported.")
    title: str = Field(default="", description="Title display text carried on the request wire.")
    author: str = Field(default="", description="Author display text carried on the request wire.")
    format: RequestFormat = Field(default="BOOK", description="One of BOOK, DVD, SCORE, MAP, KIT.")
    needed_by: str = Field(default="", description="Patron desired receipt date, YYYY-MM-DD in America/Chicago.")
    pickup_location: str = Field(default="", description="Requesting-library pickup display label; not a shared site code.")
    status: DraftStatus = Field(default="DRAFT", description="DRAFT while the draft exists.")


class IllRequestVersion(BaseModel):
    """One exported version of a VPL-owned ILL request wire sent to DLC-01."""

    request_id: str = Field(default="", description="Business ID; one ID identifies one request across versions.")
    request_version: int = Field(default=1, ge=1, description="Positive version; the highest stored version is current.")
    requesting_library_id: str = Field(default=LIBRARY_ID, description="Fixed VPL-01.")
    requesting_library_name: str = Field(default=LIBRARY_NAME, description="Fixed Vernon Public Library.")
    pickup_location: str = Field(default="", description="Pickup display label; mutable by a new version.")
    patron_token: str = Field(default="", description="Opaque local patron token; fixed under correction.")
    title_id: str = Field(default="", description="Bibliographic identifier; fixed under correction.")
    title: str = Field(default="", description="Title display text transmitted on every version.")
    author: str = Field(default="", description="Author display text transmitted on every version.")
    format: RequestFormat = Field(default="BOOK", description="One of BOOK, DVD, SCORE, MAP, KIT.")
    needed_by: str = Field(default="", description="Patron desired receipt date, YYYY-MM-DD in America/Chicago.")
    status: RequestStatus = Field(default="PENDING", description="PENDING on export; WITHDRAWN only by a later terminal version.")
    prior_request_version: Optional[int] = Field(
        default=None, description="Immediately preceding request_version, or null on v1."
    )


class DeliveryConfirmation(BaseModel):
    """One imported version of a Badger Courier delivery confirmation wire."""

    delivery_id: str = Field(default="", description="Badger Courier delivery business ID.")
    delivery_version: int = Field(default=1, ge=1, description="Positive version; the highest stored version is current.")
    dispatch_id: str = Field(default="", description="Ridgeway dispatch business ID copied from the courier wire.")
    dispatch_version: int = Field(default=1, ge=1, description="Dispatch version copied from the courier wire.")
    request_id: str = Field(default="", description="Known VPL request business ID.")
    request_version: int = Field(default=1, ge=1, description="Request version referenced by the courier.")
    delivered_to_library_id: str = Field(default=LIBRARY_ID, description="Receiving library; must be VPL-01.")
    delivered_at: str = Field(default="", description="ISO 8601 UTC timestamp of delivery.")
    received_by: str = Field(default="", description="Display label for the receiving desk; not a shared site code.")
    item_barcode: str = Field(default="", description="Opaque item barcode; fixed under correction.")
    condition: DeliveryCondition = Field(default="GOOD", description="GOOD, DAMAGED or MISSING.")
    status: DeliveryStatus = Field(default="DELIVERED", description="DELIVERED.")
    prior_delivery_version: Optional[int] = Field(
        default=None, description="Immediately preceding delivery_version, or null on v1."
    )


class ReturnDraft(BaseModel):
    """Local unsent working copy of a return dispatch; no business version."""

    return_draft_id: str = Field(default="", description="Local return draft identifier.")
    delivery_id: str = Field(default="", description="Current delivery confirmation selected as source of item fields.")
    dispatch_id: str = Field(default="", description="Copied from the selected delivery.")
    dispatch_version: int = Field(default=1, ge=1, description="Copied from the selected delivery.")
    request_id: str = Field(default="", description="Copied from the selected delivery.")
    request_version: int = Field(default=1, ge=1, description="Copied from the selected delivery.")
    item_barcode: str = Field(default="", description="Copied from the selected delivery; fixed on the return wire.")
    returned_by_library_id: str = Field(default=LIBRARY_ID, description="Fixed VPL-01.")
    return_date: str = Field(default="", description="Return date, YYYY-MM-DD in America/Chicago.")
    package_count: int = Field(default=1, ge=1, description="Positive number of packages.")
    status: DraftStatus = Field(default="DRAFT", description="DRAFT while the draft exists.")


class ReturnDispatchVersion(BaseModel):
    """One exported version of a VPL-owned return dispatch wire sent to BCL-03."""

    return_id: str = Field(default="", description="Business ID; one ID identifies one return dispatch across versions.")
    return_version: int = Field(default=1, ge=1, description="Positive version; the highest stored version is current.")
    dispatch_id: str = Field(default="", description="Fixed under correction; copied from the delivery.")
    dispatch_version: int = Field(default=1, ge=1, description="Fixed under correction; copied from the delivery.")
    request_id: str = Field(default="", description="Fixed under correction; copied from the delivery.")
    request_version: int = Field(default=1, ge=1, description="Fixed under correction; the version referenced by the delivery.")
    item_barcode: str = Field(default="", description="Fixed under correction; a different barcode needs a new return_id.")
    returned_by_library_id: str = Field(default=LIBRARY_ID, description="Fixed VPL-01.")
    return_date: str = Field(default="", description="Return date, YYYY-MM-DD in America/Chicago; mutable by a new version.")
    package_count: int = Field(default=1, ge=1, description="Positive package count; mutable by a new version.")
    status: ReturnStatus = Field(
        default="READY_FOR_PICKUP", description="READY_FOR_PICKUP on export; CANCELLED only by a later terminal version."
    )
    prior_return_version: Optional[int] = Field(
        default=None, description="Immediately preceding return_version, or null on v1."
    )


class PatronToken(BaseModel):
    """Local opaque token registry row; never placed on courier wires."""

    token: str = Field(default="", description="Opaque token such as PT-7F3A; unique for all time in this registry.")
    local_patron_ref: str = Field(default="", description="Opaque internal patron account reference; never a patron name.")
    active: bool = Field(default=True, description="True when usable for new request drafts.")


class LocalLoanTerm(BaseModel):
    """Local lender due date captured from the lender's item slip; not a wire field."""

    delivery_id: str = Field(default="", description="Delivery confirmation whose current version is DELIVERED.")
    request_id: str = Field(default="", description="Request associated with that delivery.")
    due_date: str = Field(default="", description="Lender's due date, YYYY-MM-DD in America/Chicago.")


def _opening_requests() -> Dict[str, IllRequestVersion]:
    row = IllRequestVersion(
        request_id="ILL-2026-0042",
        request_version=1,
        requesting_library_id=LIBRARY_ID,
        requesting_library_name=LIBRARY_NAME,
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
    return {_row_key(row.request_id, row.request_version): row}


def _opening_tokens() -> Dict[str, PatronToken]:
    row = PatronToken(token="PT-7F3A", local_patron_ref="PAT-0042", active=True)
    return {row.token: row}


class MainModel(BaseModel):
    """Complete Vernon Public Library ILL desk state."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Runtime-owned ISO 8601 UTC instant; tools compare timestamps against it.",
    )
    request_seq: int = Field(default=43, ge=1, description="Next numeric suffix for a new ILL request business ID.")
    return_seq: int = Field(default=1, ge=1, description="Next numeric suffix for a new return dispatch business ID.")
    request_draft_seq: int = Field(default=1, ge=1, description="Next numeric suffix for a new request draft ID.")
    return_draft_seq: int = Field(default=1, ge=1, description="Next numeric suffix for a new return draft ID.")
    requests: Dict[str, IllRequestVersion] = Field(
        default_factory=_opening_requests,
        description="Exported ILL request versions keyed by '<request_id>|<request_version>'.",
    )
    request_drafts: Dict[str, RequestDraft] = Field(
        default_factory=dict, description="Unsent request drafts keyed by draft_id."
    )
    deliveries: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Imported Badger Courier delivery versions keyed by '<delivery_id>|<delivery_version>'.",
    )
    returns: Dict[str, ReturnDispatchVersion] = Field(
        default_factory=dict,
        description="Exported return dispatch versions keyed by '<return_id>|<return_version>'.",
    )
    return_drafts: Dict[str, ReturnDraft] = Field(
        default_factory=dict, description="Unsent return drafts keyed by return_draft_id."
    )
    patron_tokens: Dict[str, PatronToken] = Field(
        default_factory=_opening_tokens, description="Local patron token registry keyed by token."
    )
    loan_terms: Dict[str, LocalLoanTerm] = Field(
        default_factory=dict, description="Local lender due dates keyed by delivery_id."
    )


AUTHORING_POLICY = {
    "seed": [
        "/requests",
        "/request_drafts",
        "/deliveries",
        "/returns",
        "/return_drafts",
        "/patron_tokens",
        "/loan_terms",
    ],
    "advance": ["/deliveries"],
    "protected": [
        "/current_time",
        "/request_seq",
        "/return_seq",
        "/request_draft_seq",
        "/return_draft_seq",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break version links, identity copies or references."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', not {mode!r}")

    requests = after.get("requests") or {}
    deliveries = after.get("deliveries") or {}
    returns = after.get("returns") or {}
    loan_terms = after.get("loan_terms") or {}
    tokens = after.get("patron_tokens") or {}

    def need(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError(message)

    by_request: Dict[str, List[dict]] = {}
    for key, row in requests.items():
        rid = row.get("request_id")
        ver = row.get("request_version")
        need(_is_text(rid), f"requests[{key}].request_id must be a non-empty string.")
        need(_is_int(ver) and ver >= 1, f"requests[{key}].request_version must be a positive integer.")
        prior = row.get("prior_request_version")
        if ver == 1:
            need(prior is None, f"requests[{key}].prior_request_version must be null on v1, not {prior!r}.")
        else:
            need(
                prior == ver - 1,
                f"requests[{key}].prior_request_version must be {ver - 1} for version {ver}, not {prior!r}.",
            )
        need(
            row.get("requesting_library_id") == LIBRARY_ID,
            f"requests[{key}].requesting_library_id must be {LIBRARY_ID}.",
        )
        need(
            row.get("requesting_library_name") == LIBRARY_NAME,
            f"requests[{key}].requesting_library_name must be {LIBRARY_NAME}.",
        )
        need(
            row.get("patron_token") in tokens,
            f"requests[{key}].patron_token {row.get('patron_token')!r} must exist in patron_tokens; add the token first.",
        )
        need(
            row.get("status") in ("PENDING", "WITHDRAWN"),
            f"requests[{key}].status must be PENDING or WITHDRAWN, not {row.get('status')!r}.",
        )
        need(
            row.get("format") in REQUEST_FORMATS,
            f"requests[{key}].format must be one of {', '.join(REQUEST_FORMATS)}, not {row.get('format')!r}.",
        )
        by_request.setdefault(rid, []).append(row)

    for rid in sorted(by_request):
        rows = sorted(by_request[rid], key=lambda r: r["request_version"])
        first = rows[0]
        for row in rows[1:]:
            key = _row_key(rid, row["request_version"])
            need(
                row.get("patron_token") == first.get("patron_token"),
                f"requests[{key}].patron_token cannot change across versions of {rid}; keep {first.get('patron_token')!r} "
                f"or withdraw and reissue under a new request_id.",
            )
            need(
                row.get("title_id") == first.get("title_id"),
                f"requests[{key}].title_id cannot change across versions of {rid}; keep {first.get('title_id')!r} "
                f"or withdraw and reissue under a new request_id.",
            )
        for row in rows[:-1]:
            need(
                row.get("status") == "PENDING",
                f"requests[{_row_key(rid, row['request_version'])}].status must be PENDING: WITHDRAWN is terminal "
                f"and may only be the highest version of {rid}.",
            )

    by_delivery: Dict[str, List[dict]] = {}
    for key, row in deliveries.items():
        did = row.get("delivery_id")
        ver = row.get("delivery_version")
        need(_is_text(did), f"deliveries[{key}].delivery_id must be a non-empty string.")
        need(_is_int(ver) and ver >= 1, f"deliveries[{key}].delivery_version must be a positive integer.")
        prior = row.get("prior_delivery_version")
        if ver == 1:
            need(prior is None, f"deliveries[{key}].prior_delivery_version must be null on v1, not {prior!r}.")
        else:
            need(
                prior == ver - 1,
                f"deliveries[{key}].prior_delivery_version must be {ver - 1} for version {ver}, not {prior!r}.",
            )
        rid = row.get("request_id")
        rver = row.get("request_version")
        known = [r["request_version"] for r in by_request.get(rid, [])]
        need(
            bool(known),
            f"deliveries[{key}].request_id {rid!r} must reference a stored exported request.",
        )
        need(
            rver in known,
            f"deliveries[{key}].request_version must be one of the stored versions {sorted(known)} of {rid}, not {rver!r}.",
        )
        need(
            row.get("delivered_to_library_id") == LIBRARY_ID,
            f"deliveries[{key}].delivered_to_library_id must be {LIBRARY_ID}.",
        )
        need(
            row.get("condition") in DELIVERY_CONDITIONS,
            f"deliveries[{key}].condition must be one of {', '.join(DELIVERY_CONDITIONS)}, not {row.get('condition')!r}.",
        )
        by_delivery.setdefault(did, []).append(row)

    for did in sorted(by_delivery):
        rows = sorted(by_delivery[did], key=lambda r: r["delivery_version"])
        first = rows[0]
        for row in rows[1:]:
            key = _row_key(did, row["delivery_version"])
            for field_name in ("dispatch_id", "request_id", "item_barcode"):
                need(
                    row.get(field_name) == first.get(field_name),
                    f"deliveries[{key}].{field_name} cannot change across versions of delivery {did}; "
                    f"keep {first.get(field_name)!r}.",
                )

    known_delivery_item = {
        (row.get("request_id"), row.get("dispatch_id"), row.get("item_barcode")) for row in deliveries.values()
    }
    by_return: Dict[str, List[dict]] = {}
    for key, row in returns.items():
        ret_id = row.get("return_id")
        ver = row.get("return_version")
        need(_is_text(ret_id), f"returns[{key}].return_id must be a non-empty string.")
        need(_is_int(ver) and ver >= 1, f"returns[{key}].return_version must be a positive integer.")
        prior = row.get("prior_return_version")
        if ver == 1:
            need(prior is None, f"returns[{key}].prior_return_version must be null on v1, not {prior!r}.")
        else:
            need(
                prior == ver - 1,
                f"returns[{key}].prior_return_version must be {ver - 1} for version {ver}, not {prior!r}.",
            )
        need(
            row.get("returned_by_library_id") == LIBRARY_ID,
            f"returns[{key}].returned_by_library_id must be {LIBRARY_ID}.",
        )
        need(
            (row.get("request_id"), row.get("dispatch_id"), row.get("item_barcode")) in known_delivery_item,
            f"returns[{key}] must copy request_id {row.get('request_id')!r}, dispatch_id {row.get('dispatch_id')!r} and "
            f"item_barcode {row.get('item_barcode')!r} from an imported delivery of this library.",
        )
        by_return.setdefault(ret_id, []).append(row)

    for ret_id in sorted(by_return):
        rows = sorted(by_return[ret_id], key=lambda r: r["return_version"])
        first = rows[0]
        for row in rows[1:]:
            key = _row_key(ret_id, row["return_version"])
            for field_name in ("dispatch_id", "request_id", "item_barcode", "returned_by_library_id"):
                need(
                    row.get(field_name) == first.get(field_name),
                    f"returns[{key}].{field_name} cannot change across versions of return {ret_id}; "
                    f"keep {first.get(field_name)!r}.",
                )
        for row in rows[:-1]:
            need(
                row.get("status") == "READY_FOR_PICKUP",
                f"returns[{_row_key(ret_id, row['return_version'])}].status must be READY_FOR_PICKUP: CANCELLED is "
                f"terminal and may only be the highest version of {ret_id}.",
            )

    for key, row in loan_terms.items():
        need(
            key == row.get("delivery_id"),
            f"loan_terms[{key}].delivery_id must equal the registry key {key!r}.",
        )
        current = sorted(by_delivery.get(key, []), key=lambda r: r["delivery_version"])
        need(
            bool(current),
            f"loan_terms[{key}].delivery_id must reference an imported delivery confirmation.",
        )
        need(
            row.get("request_id") == current[-1]["request_id"],
            f"loan_terms[{key}].request_id must be {current[-1]['request_id']!r} for delivery {key}.",
        )
        need(
            _parse_date(row.get("due_date")) is not None,
            f"loan_terms[{key}].due_date must be a valid YYYY-MM-DD date.",
        )


# ---------------------------------------------------------------------------
# Wire serializers (public response shape only)
# ---------------------------------------------------------------------------


def _request_wire(row: IllRequestVersion) -> dict:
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


def _delivery_wire(row: DeliveryConfirmation) -> dict:
    return {
        "delivery_id": row.delivery_id,
        "delivery_version": row.delivery_version,
        "dispatch_id": row.dispatch_id,
        "dispatch_version": row.dispatch_version,
        "request_id": row.request_id,
        "request_version": row.request_version,
        "delivered_to_library_id": row.delivered_to_library_id,
        "delivered_at": row.delivered_at,
        "received_by": row.received_by,
        "item_barcode": row.item_barcode,
        "condition": row.condition,
        "status": row.status,
        "prior_delivery_version": row.prior_delivery_version,
    }


def _return_wire(row: ReturnDispatchVersion) -> dict:
    return {
        "return_id": row.return_id,
        "return_version": row.return_version,
        "dispatch_id": row.dispatch_id,
        "dispatch_version": row.dispatch_version,
        "request_id": row.request_id,
        "request_version": row.request_version,
        "item_barcode": row.item_barcode,
        "returned_by_library_id": row.returned_by_library_id,
        "return_date": row.return_date,
        "package_count": row.package_count,
        "status": row.status,
        "prior_return_version": row.prior_return_version,
    }


def _request_draft_dict(row: RequestDraft) -> dict:
    return {
        "draft_id": row.draft_id,
        "patron_token": row.patron_token,
        "title_id": row.title_id,
        "title": row.title,
        "author": row.author,
        "format": row.format,
        "needed_by": row.needed_by,
        "pickup_location": row.pickup_location,
        "status": row.status,
    }


def _return_draft_dict(row: ReturnDraft) -> dict:
    return {
        "return_draft_id": row.return_draft_id,
        "delivery_id": row.delivery_id,
        "dispatch_id": row.dispatch_id,
        "dispatch_version": row.dispatch_version,
        "request_id": row.request_id,
        "request_version": row.request_version,
        "item_barcode": row.item_barcode,
        "returned_by_library_id": row.returned_by_library_id,
        "return_date": row.return_date,
        "package_count": row.package_count,
        "status": row.status,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class VernonPublicLibrary:
    """Interlibrary-loan desk of Vernon Public Library (VPL-01), Driftless Consortium."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _request_versions(self, request_id: str) -> List[IllRequestVersion]:
        rows = [row for row in self.config.requests.values() if row.request_id == request_id]
        rows.sort(key=lambda row: row.request_version)
        return rows

    def _current_request(self, request_id: str) -> Optional[IllRequestVersion]:
        rows = self._request_versions(request_id)
        return rows[-1] if rows else None

    def _delivery_versions(self, delivery_id: str) -> List[DeliveryConfirmation]:
        rows = [row for row in self.config.deliveries.values() if row.delivery_id == delivery_id]
        rows.sort(key=lambda row: row.delivery_version)
        return rows

    def _current_delivery(self, delivery_id: str) -> Optional[DeliveryConfirmation]:
        rows = self._delivery_versions(delivery_id)
        return rows[-1] if rows else None

    def _return_versions(self, return_id: str) -> List[ReturnDispatchVersion]:
        rows = [row for row in self.config.returns.values() if row.return_id == return_id]
        rows.sort(key=lambda row: row.return_version)
        return rows

    def _current_return(self, return_id: str) -> Optional[ReturnDispatchVersion]:
        rows = self._return_versions(return_id)
        return rows[-1] if rows else None

    def _delivery_ids(self) -> List[str]:
        return sorted({row.delivery_id for row in self.config.deliveries.values()})

    def _return_ids(self) -> List[str]:
        return sorted({row.return_id for row in self.config.returns.values()})

    def _current_delivered(self, delivery_id: str) -> Optional[DeliveryConfirmation]:
        current = self._current_delivery(delivery_id)
        if current is None:
            return None
        if current.status != "DELIVERED" or current.delivered_to_library_id != LIBRARY_ID:
            return None
        return current

    def _has_current_delivery(self, request_id: str) -> bool:
        for delivery_id in self._delivery_ids():
            current = self._current_delivery(delivery_id)
            if current is not None and current.request_id == request_id:
                return True
        return False

    def _delivery_for_return(self, row: ReturnDispatchVersion) -> Optional[DeliveryConfirmation]:
        """The current delivery record a return was copied from, matched on delivery identity."""
        for delivery_id in self._delivery_ids():
            current = self._current_delivery(delivery_id)
            if current is None:
                continue
            if current.dispatch_id == row.dispatch_id and current.request_id == row.request_id:
                return current
        return None

    def _active_return_for_delivery(self, delivery: DeliveryConfirmation) -> Optional[ReturnDispatchVersion]:
        """The current READY_FOR_PICKUP return for a delivery, matched on delivery identity, not on a copied barcode."""
        for return_id in self._return_ids():
            current = self._current_return(return_id)
            if current is None:
                continue
            if (
                current.status == "READY_FOR_PICKUP"
                and current.dispatch_id == delivery.dispatch_id
                and current.request_id == delivery.request_id
            ):
                return current
        return None

    def _active_return_draft_for_delivery(self, delivery_id: str) -> Optional[ReturnDraft]:
        for draft_id in sorted(self.config.return_drafts):
            draft = self.config.return_drafts[draft_id]
            if draft.delivery_id == delivery_id:
                return draft
        return None

    def _return_date_allowed(self, value: str, delivery: Optional[DeliveryConfirmation]) -> bool:
        parsed = _parse_date(value)
        if parsed is None:
            return False
        if delivery is None:
            return True
        delivered = _parse_utc(delivery.delivered_at)
        if delivered is None:
            return True
        return parsed >= _chicago_date(delivered)

    def _next_request_id(self) -> tuple:
        taken = {row.request_id for row in self.config.requests.values()}
        number = max(1, self.config.request_seq)
        while f"ILL-2026-{number:04d}" in taken:
            number += 1
        return f"ILL-2026-{number:04d}", number + 1

    def _next_return_id(self) -> tuple:
        taken = {row.return_id for row in self.config.returns.values()}
        number = max(1, self.config.return_seq)
        while f"RTN-2026-{number:04d}" in taken:
            number += 1
        return f"RTN-2026-{number:04d}", number + 1

    def _next_request_draft_id(self) -> tuple:
        number = max(1, self.config.request_draft_seq)
        while f"RQD-{number:04d}" in self.config.request_drafts:
            number += 1
        return f"RQD-{number:04d}", number + 1

    def _next_return_draft_id(self) -> tuple:
        number = max(1, self.config.return_draft_seq)
        while f"RTD-{number:04d}" in self.config.return_drafts:
            number += 1
        return f"RTD-{number:04d}", number + 1

    def _now(self) -> Optional[datetime]:
        return _parse_utc(self.config.current_time)

    # -- request wire -------------------------------------------------------

    @tool
    def export_ill_request(
        self,
        draft_id: Optional[str] = None,
        request_id: Optional[str] = None,
        pickup_location: Optional[str] = None,
        needed_by: Optional[str] = None,
        status: Optional[Literal["WITHDRAWN"]] = None,
    ) -> dict:
        """Export a complete ILL request wire to Driftless Consortium (DLC-01), as request_version 1 from an unsent draft or as the next version of an exported request.

        Args:
            draft_id: Unsent draft ID from create_request_draft; its patron token must still be active. Use exactly one of draft_id or request_id, and pass no other argument.
            request_id: Exported request business ID to revise; the highest stored request_version is current. Use exactly one of draft_id or request_id.
            pickup_location: Replacement pickup display label, only with request_id, only when it differs from the current value.
            needed_by: Replacement patron desired receipt date, YYYY-MM-DD in America/Chicago, only with request_id.
            status: Send WITHDRAWN to withdraw an existing request; only with request_id and no mutable override. A withdrawal is refused while a current delivery exists for the request.

        Returns: The complete new request wire (request_id, request_version, all wire fields, prior_request_version), or an error object when the request is unknown, already withdrawn, unchanged or not permitted.
        """
        if (draft_id is None) == (request_id is None):
            return _err(
                "invalid_identifier_selection",
                "Provide exactly one of draft_id or request_id.",
                "draft_id" if draft_id is None and request_id is None else "request_id",
            )

        if draft_id is not None:
            if not isinstance(draft_id, str):
                return _err("invalid_argument", "draft_id must be a string.", "draft_id")
            if pickup_location is not None or needed_by is not None or status is not None:
                return _err(
                    "mutable_overrides_not_allowed",
                    "A draft always exports request_version 1 with status PENDING; omit pickup_location, needed_by and status.",
                    "status",
                )
            draft = self.config.request_drafts.get(draft_id)
            if draft is None:
                return _err("unknown_draft", f"Request draft {draft_id} does not exist.", "draft_id")
            token = self.config.patron_tokens.get(draft.patron_token)
            if token is None or not token.active:
                return _err(
                    "inactive_patron_token",
                    f"Patron token {draft.patron_token} is unknown or inactive; update the draft with an active token before exporting.",
                    "patron_token",
                )
            if _parse_date(draft.needed_by) is None:
                return _err(
                    "invalid_date",
                    f"needed_by {draft.needed_by!r} is not a valid YYYY-MM-DD date.",
                    "needed_by",
                )
            if draft.format not in REQUEST_FORMATS:
                return _err(
                    "invalid_format",
                    f"format must be one of {', '.join(REQUEST_FORMATS)}.",
                    "format",
                )
            for field_name, value in (
                ("title_id", draft.title_id),
                ("title", draft.title),
                ("author", draft.author),
                ("pickup_location", draft.pickup_location),
            ):
                if not _is_text(value):
                    return _err("invalid_argument", f"{field_name} must be a non-empty string.", field_name)

            new_id, next_seq = self._next_request_id()
            row = IllRequestVersion(
                request_id=new_id,
                request_version=1,
                requesting_library_id=LIBRARY_ID,
                requesting_library_name=LIBRARY_NAME,
                pickup_location=draft.pickup_location,
                patron_token=draft.patron_token,
                title_id=draft.title_id,
                title=draft.title,
                author=draft.author,
                format=draft.format,
                needed_by=draft.needed_by,
                status="PENDING",
                prior_request_version=None,
            )
            requests = dict(self.config.requests)
            requests[_row_key(row.request_id, row.request_version)] = row
            drafts = dict(self.config.request_drafts)
            del drafts[draft_id]
            self.config.requests = requests
            self.config.request_drafts = drafts
            self.config.request_seq = next_seq
            return _request_wire(row)

        if not isinstance(request_id, str):
            return _err("invalid_argument", "request_id must be a string.", "request_id")
        current = self._current_request(request_id)
        if current is None:
            return _err("unknown_request", f"Request {request_id} has not been exported.", "request_id")
        if current.status == "WITHDRAWN":
            return _err(
                "request_withdrawn",
                f"Request {request_id} is already withdrawn and cannot be revised; reissue under a new request_id.",
                "request_id",
            )
        if status is not None and status != "WITHDRAWN":
            return _err(
                "invalid_status",
                "status may only be WITHDRAWN when revising an exported request; a correction keeps status PENDING.",
                "status",
            )

        next_version = current.request_version + 1
        if status == "WITHDRAWN":
            if pickup_location is not None or needed_by is not None:
                return _err(
                    "conflicting_parameters",
                    "A withdrawal transmits the current values; omit pickup_location and needed_by.",
                    "status",
                )
            if self._has_current_delivery(request_id):
                return _err(
                    "delivery_exists",
                    f"Request {request_id} has a current delivery; use the return workflow instead of withdrawing.",
                    "request_id",
                )
            row = IllRequestVersion(
                request_id=current.request_id,
                request_version=next_version,
                requesting_library_id=current.requesting_library_id,
                requesting_library_name=current.requesting_library_name,
                pickup_location=current.pickup_location,
                patron_token=current.patron_token,
                title_id=current.title_id,
                title=current.title,
                author=current.author,
                format=current.format,
                needed_by=current.needed_by,
                status="WITHDRAWN",
                prior_request_version=current.request_version,
            )
        else:
            if pickup_location is None and needed_by is None:
                return _err(
                    "nothing_to_change",
                    "Supply pickup_location or needed_by to correct the request, or status WITHDRAWN to withdraw it.",
                    "request_id",
                )
            new_pickup = current.pickup_location
            if pickup_location is not None:
                if not _is_text(pickup_location):
                    return _err("invalid_argument", "pickup_location must be a non-empty string.", "pickup_location")
                new_pickup = pickup_location
            new_needed = current.needed_by
            if needed_by is not None:
                if _parse_date(needed_by) is None:
                    return _err(
                        "invalid_date",
                        f"needed_by {needed_by!r} is not a valid YYYY-MM-DD date.",
                        "needed_by",
                    )
                new_needed = needed_by
            if new_pickup == current.pickup_location and new_needed == current.needed_by:
                return _err(
                    "nothing_to_change",
                    f"Request {request_id} already has pickup_location {current.pickup_location!r} and needed_by {current.needed_by!r}.",
                    "request_id",
                )
            row = IllRequestVersion(
                request_id=current.request_id,
                request_version=next_version,
                requesting_library_id=current.requesting_library_id,
                requesting_library_name=current.requesting_library_name,
                pickup_location=new_pickup,
                patron_token=current.patron_token,
                title_id=current.title_id,
                title=current.title,
                author=current.author,
                format=current.format,
                needed_by=new_needed,
                status="PENDING",
                prior_request_version=current.request_version,
            )

        requests = dict(self.config.requests)
        requests[_row_key(row.request_id, row.request_version)] = row
        self.config.requests = requests
        return _request_wire(row)

    # -- delivery import ----------------------------------------------------

    @tool
    def import_delivery_confirmation(
        self,
        delivery_id: str,
        delivery_version: int,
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
        prior_delivery_version: Optional[int],
    ) -> dict:
        """Import a complete Badger Courier delivery confirmation wire, preserving every version so the highest delivery_version is current.

        dispatch_id, dispatch_version, request_id, request_version and item_barcode are fixed for the delivery_id; a correction version may change only delivered_at, received_by, condition and status, and a mistyped barcode needs a new dispatch/delivery from Badger Courier.

        Args:
            delivery_id: Badger Courier delivery business ID.
            delivery_version: Positive integer version; the highest stored version for the ID is current.
            dispatch_id: Ridgeway dispatch business ID carried on the courier wire.
            dispatch_version: Positive dispatch version carried on the courier wire.
            request_id: VPL request business ID already exported to Driftless Consortium.
            request_version: Stored exported request version the courier referenced; it may be older than current.
            delivered_to_library_id: Receiving library; must be VPL-01.
            delivered_at: ISO 8601 UTC timestamp, for example 2026-10-05T15:20:00Z; it must not be later than the environment current time.
            received_by: Receiving desk display label; not a shared site code.
            item_barcode: Opaque item barcode; fixed for the delivery_id across versions.
            condition: GOOD, DAMAGED or MISSING.
            status: Must be DELIVERED.
            prior_delivery_version: Null on version 1, otherwise the immediately preceding delivery_version.

        Returns: The stored delivery wire exactly as received, or an error object for a duplicate or conflicting import, an identity field that differs from an earlier version, unknown request, bad enum or impossible timestamp.
        """
        for field_name, value in (
            ("delivery_id", delivery_id),
            ("dispatch_id", dispatch_id),
            ("request_id", request_id),
            ("delivered_to_library_id", delivered_to_library_id),
            ("delivered_at", delivered_at),
            ("received_by", received_by),
            ("item_barcode", item_barcode),
            ("condition", condition),
            ("status", status),
        ):
            if not _is_text(value):
                return _err("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
        if not _is_int(delivery_version) or delivery_version < 1:
            return _err(
                "invalid_version",
                "delivery_version must be a positive integer.",
                "delivery_version",
            )
        if not _is_int(dispatch_version) or dispatch_version < 1:
            return _err(
                "invalid_version",
                "dispatch_version must be a positive integer.",
                "dispatch_version",
            )
        if not _is_int(request_version) or request_version < 1:
            return _err(
                "invalid_version",
                "request_version must be a positive integer.",
                "request_version",
            )
        prior = prior_delivery_version
        if isinstance(prior, str) and prior.strip().lower() == "null":
            prior = None
        if prior is not None and (not _is_int(prior) or prior < 1):
            return _err(
                "invalid_version",
                "prior_delivery_version must be null or a positive integer.",
                "prior_delivery_version",
            )
        if delivery_version == 1:
            if prior is not None:
                return _err(
                    "invalid_prior_link",
                    "prior_delivery_version must be null on version 1.",
                    "prior_delivery_version",
                )
        elif prior != delivery_version - 1:
            return _err(
                "invalid_prior_link",
                f"prior_delivery_version must be {delivery_version - 1} for delivery_version {delivery_version}.",
                "prior_delivery_version",
            )
        if condition not in DELIVERY_CONDITIONS:
            return _err(
                "invalid_condition",
                f"condition must be one of {', '.join(DELIVERY_CONDITIONS)}.",
                "condition",
            )
        if status != "DELIVERED":
            return _err("invalid_status", "status must be DELIVERED on a delivery confirmation.", "status")
        if delivered_to_library_id != LIBRARY_ID:
            return _err(
                "wrong_receiving_library",
                f"delivered_to_library_id must be {LIBRARY_ID} for this library.",
                "delivered_to_library_id",
            )
        versions = self._request_versions(request_id)
        if not versions:
            return _err(
                "unknown_request",
                f"Request {request_id} has not been exported by this library.",
                "request_id",
            )
        stored_versions = [row.request_version for row in versions]
        if request_version not in stored_versions:
            return _err(
                "unknown_request_version",
                f"request_version {request_version} is not a stored version of {request_id}; stored versions are {stored_versions}.",
                "request_version",
            )
        delivered = _parse_utc(delivered_at)
        if delivered is None:
            return _err(
                "invalid_timestamp",
                f"delivered_at {delivered_at!r} is not an ISO 8601 UTC timestamp such as 2026-10-05T15:20:00Z.",
                "delivered_at",
            )
        now = self._now()
        if now is not None and delivered > now:
            return _err(
                "timestamp_in_future",
                f"delivered_at {delivered_at} is later than the current time {self.config.current_time}.",
                "delivered_at",
            )

        key = _row_key(delivery_id, delivery_version)
        existing = self.config.deliveries.get(key)
        if existing is not None:
            candidate = DeliveryConfirmation(
                delivery_id=delivery_id,
                delivery_version=delivery_version,
                dispatch_id=dispatch_id,
                dispatch_version=dispatch_version,
                request_id=request_id,
                request_version=request_version,
                delivered_to_library_id=delivered_to_library_id,
                delivered_at=delivered_at,
                received_by=received_by,
                item_barcode=item_barcode,
                condition=condition,
                status=status,
                prior_delivery_version=prior,
            )
            if existing.model_dump() == candidate.model_dump():
                return _err(
                    "duplicate_delivery",
                    f"Delivery {delivery_id} version {delivery_version} has already been imported unchanged.",
                    "delivery_id",
                )
            return _err(
                "version_conflict",
                f"Delivery {delivery_id} version {delivery_version} is already stored with different values; "
                f"send a higher delivery_version with prior_delivery_version {delivery_version} to correct it.",
                "delivery_version",
            )

        fixed_values = {
            "dispatch_id": dispatch_id,
            "dispatch_version": dispatch_version,
            "request_id": request_id,
            "request_version": request_version,
            "item_barcode": item_barcode,
        }
        for stored in self._delivery_versions(delivery_id):
            for field_name, value in fixed_values.items():
                stored_value = getattr(stored, field_name)
                if stored_value != value:
                    return _err(
                        "version_conflict",
                        f"{field_name} {value!r} contradicts stored {field_name} {stored_value!r} of delivery {delivery_id} "
                        f"version {stored.delivery_version}; only delivered_at, received_by, condition and status may change "
                        f"across delivery versions, so keep {stored_value!r} or request a new dispatch_id and delivery_id.",
                        field_name,
                    )

        row = DeliveryConfirmation(
            delivery_id=delivery_id,
            delivery_version=delivery_version,
            dispatch_id=dispatch_id,
            dispatch_version=dispatch_version,
            request_id=request_id,
            request_version=request_version,
            delivered_to_library_id=delivered_to_library_id,
            delivered_at=delivered_at,
            received_by=received_by,
            item_barcode=item_barcode,
            condition=condition,
            status=status,
            prior_delivery_version=prior,
        )
        deliveries = dict(self.config.deliveries)
        deliveries[key] = row
        self.config.deliveries = deliveries
        return _delivery_wire(row)

    # -- return wire --------------------------------------------------------

    @tool
    def export_return_dispatch(
        self,
        return_draft_id: Optional[str] = None,
        return_id: Optional[str] = None,
        return_date: Optional[str] = None,
        package_count: Optional[int] = None,
        status: Optional[Literal["CANCELLED"]] = None,
    ) -> dict:
        """Export a complete return dispatch wire to Badger Courier (BCL-03), as return_version 1 from an unsent draft or as the next version correcting or cancelling an exported return.

        Args:
            return_draft_id: Unsent return draft ID from create_return_draft; its delivery must still be the current DELIVERED confirmation. Use exactly one of return_draft_id or return_id, and pass no other argument.
            return_id: Exported return business ID to revise or cancel; the highest stored return_version is current.
            return_date: Replacement return date, YYYY-MM-DD in America/Chicago, not earlier than the delivery's local calendar date; only with return_id.
            package_count: Replacement positive package count; only with return_id.
            status: Send CANCELLED to cancel; only with return_id and no mutable overrides. Cancellation is record-level only: VPL receives no courier pickup acknowledgment.

        Returns: The complete new return wire (return_id, return_version, all wire fields, prior_return_version), or an error object when the draft, delivery or return is unusable, the new values are unchanged or a terminal state applies.
        """
        if (return_draft_id is None) == (return_id is None):
            return _err(
                "invalid_identifier_selection",
                "Provide exactly one of return_draft_id or return_id.",
                "return_draft_id" if return_draft_id is None and return_id is None else "return_id",
            )

        if return_draft_id is not None:
            if not isinstance(return_draft_id, str):
                return _err("invalid_argument", "return_draft_id must be a string.", "return_draft_id")
            if return_date is not None or package_count is not None or status is not None:
                return _err(
                    "mutable_overrides_not_allowed",
                    "A draft always exports return_version 1 with status READY_FOR_PICKUP; omit return_date, package_count and status.",
                    "status",
                )
            draft = self.config.return_drafts.get(return_draft_id)
            if draft is None:
                return _err("unknown_return_draft", f"Return draft {return_draft_id} does not exist.", "return_draft_id")
            delivery = self._current_delivered(draft.delivery_id)
            if delivery is None:
                return _err(
                    "delivery_not_delivered",
                    f"Delivery {draft.delivery_id} is not a current DELIVERED confirmation for {LIBRARY_ID}.",
                    "delivery_id",
                )
            active = self._active_return_for_delivery(delivery)
            if active is not None:
                return _err(
                    "return_already_active",
                    f"Return {active.return_id} version {active.return_version} is already READY_FOR_PICKUP for delivery {delivery.delivery_id}; cancel it before issuing a new return_id.",
                    "return_draft_id",
                )
            if _parse_date(draft.return_date) is None:
                return _err(
                    "invalid_date",
                    f"return_date {draft.return_date!r} is not a valid YYYY-MM-DD date.",
                    "return_date",
                )
            if not self._return_date_allowed(draft.return_date, delivery):
                return _err(
                    "invalid_date",
                    f"return_date {draft.return_date} precedes the delivery's local calendar date "
                    f"{_chicago_date(_parse_utc(delivery.delivered_at)).isoformat()}.",
                    "return_date",
                )
            if not _is_int(draft.package_count) or draft.package_count < 1:
                return _err(
                    "invalid_package_count",
                    "package_count must be a positive integer.",
                    "package_count",
                )
            new_id, next_seq = self._next_return_id()
            row = ReturnDispatchVersion(
                return_id=new_id,
                return_version=1,
                dispatch_id=delivery.dispatch_id,
                dispatch_version=delivery.dispatch_version,
                request_id=delivery.request_id,
                request_version=delivery.request_version,
                item_barcode=delivery.item_barcode,
                returned_by_library_id=LIBRARY_ID,
                return_date=draft.return_date,
                package_count=draft.package_count,
                status="READY_FOR_PICKUP",
                prior_return_version=None,
            )
            returns = dict(self.config.returns)
            returns[_row_key(row.return_id, row.return_version)] = row
            drafts = dict(self.config.return_drafts)
            del drafts[return_draft_id]
            self.config.returns = returns
            self.config.return_drafts = drafts
            self.config.return_seq = next_seq
            return _return_wire(row)

        if not isinstance(return_id, str):
            return _err("invalid_argument", "return_id must be a string.", "return_id")
        current = self._current_return(return_id)
        if current is None:
            return _err("unknown_return", f"Return {return_id} has not been exported.", "return_id")
        if current.status == "CANCELLED":
            return _err(
                "return_cancelled",
                f"Return {return_id} is already cancelled and cannot be revised; issue a new return_id.",
                "return_id",
            )
        if status is not None and status != "CANCELLED":
            return _err(
                "invalid_status",
                "status may only be CANCELLED when revising an exported return dispatch.",
                "status",
            )

        next_version = current.return_version + 1
        if status == "CANCELLED":
            if return_date is not None or package_count is not None:
                return _err(
                    "conflicting_parameters",
                    "A cancellation transmits the current values; omit return_date and package_count.",
                    "status",
                )
            row = ReturnDispatchVersion(
                return_id=current.return_id,
                return_version=next_version,
                dispatch_id=current.dispatch_id,
                dispatch_version=current.dispatch_version,
                request_id=current.request_id,
                request_version=current.request_version,
                item_barcode=current.item_barcode,
                returned_by_library_id=current.returned_by_library_id,
                return_date=current.return_date,
                package_count=current.package_count,
                status="CANCELLED",
                prior_return_version=current.return_version,
            )
        else:
            if return_date is None and package_count is None:
                return _err(
                    "nothing_to_change",
                    "Supply return_date or package_count to correct the return, or status CANCELLED to cancel it.",
                    "return_id",
                )
            delivery = self._delivery_for_return(current)
            new_date = current.return_date
            if return_date is not None:
                if _parse_date(return_date) is None:
                    return _err(
                        "invalid_date",
                        f"return_date {return_date!r} is not a valid YYYY-MM-DD date.",
                        "return_date",
                    )
                if not self._return_date_allowed(return_date, delivery):
                    return _err(
                        "invalid_date",
                        f"return_date {return_date} precedes the delivery's local calendar date "
                        f"{_chicago_date(_parse_utc(delivery.delivered_at)).isoformat()}.",
                        "return_date",
                    )
                new_date = return_date
            new_count = current.package_count
            if package_count is not None:
                if not _is_int(package_count) or package_count < 1:
                    return _err(
                        "invalid_package_count",
                        "package_count must be a positive integer.",
                        "package_count",
                    )
                new_count = package_count
            if new_date == current.return_date and new_count == current.package_count:
                return _err(
                    "nothing_to_change",
                    f"Return {return_id} already has return_date {current.return_date!r} and package_count {current.package_count}.",
                    "return_id",
                )
            row = ReturnDispatchVersion(
                return_id=current.return_id,
                return_version=next_version,
                dispatch_id=current.dispatch_id,
                dispatch_version=current.dispatch_version,
                request_id=current.request_id,
                request_version=current.request_version,
                item_barcode=current.item_barcode,
                returned_by_library_id=current.returned_by_library_id,
                return_date=new_date,
                package_count=new_count,
                status="READY_FOR_PICKUP",
                prior_return_version=current.return_version,
            )

        returns = dict(self.config.returns)
        returns[_row_key(row.return_id, row.return_version)] = row
        self.config.returns = returns
        return _return_wire(row)

    # -- request drafts -----------------------------------------------------

    @tool
    def create_request_draft(
        self,
        patron_token: str,
        title_id: str,
        title: str,
        author: str,
        format: Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"],
        needed_by: str,
        pickup_location: str,
    ) -> dict:
        """Create an unsent local patron ILL request draft for later editing, discard or export to Driftless Consortium.

        Args:
            patron_token: Known active token from the local patron token registry, such as PT-7F3A.
            title_id: Bibliographic identifier supplied by the operator; no external catalog lookup is performed.
            title: Title display text.
            author: Author display text.
            format: One of BOOK, DVD, SCORE, MAP, KIT.
            needed_by: Patron desired receipt date, YYYY-MM-DD in America/Chicago.
            pickup_location: Pickup display label such as Main Circulation; not a shared site code.

        Returns: The complete draft including the new draft_id, status DRAFT and every supplied field; no request_id or wire is created until export_ill_request.
        """
        token = self.config.patron_tokens.get(patron_token) if isinstance(patron_token, str) else None
        if token is None or not token.active:
            return _err(
                "inactive_patron_token",
                f"Patron token {patron_token!r} is unknown or inactive; list_patron_tokens shows usable tokens.",
                "patron_token",
            )
        for field_name, value in (
            ("title_id", title_id),
            ("title", title),
            ("author", author),
            ("pickup_location", pickup_location),
        ):
            if not _is_text(value):
                return _err("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
        if format not in REQUEST_FORMATS:
            return _err(
                "invalid_format",
                f"format must be one of {', '.join(REQUEST_FORMATS)}.",
                "format",
            )
        if _parse_date(needed_by) is None:
            return _err(
                "invalid_date",
                f"needed_by {needed_by!r} is not a valid YYYY-MM-DD date.",
                "needed_by",
            )

        draft_id, next_seq = self._next_request_draft_id()
        row = RequestDraft(
            draft_id=draft_id,
            patron_token=patron_token,
            title_id=title_id,
            title=title,
            author=author,
            format=format,
            needed_by=needed_by,
            pickup_location=pickup_location,
            status="DRAFT",
        )
        drafts = dict(self.config.request_drafts)
        drafts[draft_id] = row
        self.config.request_drafts = drafts
        self.config.request_draft_seq = next_seq
        return _request_draft_dict(row)

    @tool
    def update_request_draft(
        self,
        draft_id: str,
        patron_token: Optional[str] = None,
        title_id: Optional[str] = None,
        title: Optional[str] = None,
        author: Optional[str] = None,
        format: Optional[Literal["BOOK", "DVD", "SCORE", "MAP", "KIT"]] = None,
        needed_by: Optional[str] = None,
        pickup_location: Optional[str] = None,
    ) -> dict:
        """Change an unsent request draft, including correcting a mistyped title_id or patron_token before any wire exists.

        Args:
            draft_id: Request draft ID from create_request_draft or list_request_drafts.
            patron_token: Replacement token; must be a known active local patron token. Omit to retain.
            title_id: Replacement bibliographic identifier. Omit to retain.
            title: Replacement title display text. Omit to retain.
            author: Replacement author display text. Omit to retain.
            format: Replacement format, one of BOOK, DVD, SCORE, MAP, KIT. Omit to retain.
            needed_by: Replacement desired receipt date, YYYY-MM-DD in America/Chicago. Omit to retain.
            pickup_location: Replacement pickup display label. Omit to retain.

        Returns: The complete updated draft with status DRAFT; no wire, request_id or version is produced.
        """
        if not isinstance(draft_id, str):
            return _err("invalid_argument", "draft_id must be a string.", "draft_id")
        draft = self.config.request_drafts.get(draft_id)
        if draft is None:
            return _err("unknown_draft", f"Request draft {draft_id} does not exist.", "draft_id")
        supplied = (
            patron_token,
            title_id,
            title,
            author,
            format,
            needed_by,
            pickup_location,
        )
        if all(value is None for value in supplied):
            return _err(
                "nothing_to_change",
                "Supply at least one field to change on the draft.",
                "draft_id",
            )

        updates = {}
        if patron_token is not None:
            token = self.config.patron_tokens.get(patron_token) if isinstance(patron_token, str) else None
            if token is None or not token.active:
                return _err(
                    "inactive_patron_token",
                    f"Patron token {patron_token!r} is unknown or inactive.",
                    "patron_token",
                )
            updates["patron_token"] = patron_token
        for field_name, value in (("title_id", title_id), ("title", title), ("author", author), ("pickup_location", pickup_location)):
            if value is None:
                continue
            if not _is_text(value):
                return _err("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
            updates[field_name] = value
        if format is not None:
            if format not in REQUEST_FORMATS:
                return _err(
                    "invalid_format",
                    f"format must be one of {', '.join(REQUEST_FORMATS)}.",
                    "format",
                )
            updates["format"] = format
        if needed_by is not None:
            if _parse_date(needed_by) is None:
                return _err(
                    "invalid_date",
                    f"needed_by {needed_by!r} is not a valid YYYY-MM-DD date.",
                    "needed_by",
                )
            updates["needed_by"] = needed_by

        merged = draft.model_dump()
        merged.update(updates)
        row = RequestDraft(**merged)
        drafts = dict(self.config.request_drafts)
        drafts[draft_id] = row
        self.config.request_drafts = drafts
        return _request_draft_dict(row)

    @tool
    def discard_request_draft(self, draft_id: str) -> dict:
        """Remove an unsent request draft without creating a request wire, a withdrawal or a business version.

        Args:
            draft_id: Request draft ID from create_request_draft or list_request_drafts.

        Returns: The discarded draft_id with status DISCARDED; nothing was ever transmitted to Driftless Consortium.
        """
        if not isinstance(draft_id, str):
            return _err("invalid_argument", "draft_id must be a string.", "draft_id")
        if draft_id not in self.config.request_drafts:
            return _err(
                "unknown_draft",
                f"Request draft {draft_id} does not exist; exported drafts are read with list_requests.",
                "draft_id",
            )
        drafts = dict(self.config.request_drafts)
        del drafts[draft_id]
        self.config.request_drafts = drafts
        return {"draft_id": draft_id, "status": "DISCARDED"}

    @tool
    def list_request_drafts(self, draft_id: Optional[str] = None) -> dict:
        """List unsent request drafts, optionally filtered by draft_id, so the operator can update, discard or export one.

        Args:
            draft_id: Optional draft ID filter. Omit to return every unsent request draft.

        Returns: An object with a drafts list; each row carries draft_id, patron_token, title_id, title, author, format, needed_by, pickup_location and status DRAFT.
        """
        if draft_id is not None and not isinstance(draft_id, str):
            return _err("invalid_argument", "draft_id must be a string.", "draft_id")
        if draft_id is not None:
            draft = self.config.request_drafts.get(draft_id)
            rows = [_request_draft_dict(draft)] if draft is not None else []
            return {"drafts": rows}
        return {
            "drafts": [
                _request_draft_dict(self.config.request_drafts[key]) for key in sorted(self.config.request_drafts)
            ]
        }

    # -- return drafts ------------------------------------------------------

    @tool
    def create_return_draft(self, delivery_id: str, return_date: str, package_count: int) -> dict:
        """Create an unsent return dispatch draft from a current DELIVERED courier delivery so it can be exported to Badger Courier.

        Args:
            delivery_id: Current Badger Courier delivery confirmation whose dispatch, request and item fields are copied.
            return_date: Return date, YYYY-MM-DD in America/Chicago; it must not precede the delivery's local calendar date.
            package_count: Positive integer number of packages in the return handoff.

        Returns: The complete draft with the new return_draft_id, copied dispatch_id, dispatch_version, request_id, request_version, item_barcode, returned_by_library_id VPL-01 and status DRAFT.
        """
        if not isinstance(delivery_id, str):
            return _err("invalid_argument", "delivery_id must be a string.", "delivery_id")
        delivery = self._current_delivered(delivery_id)
        if delivery is None:
            return _err(
                "delivery_not_delivered",
                f"Delivery {delivery_id} is not a current DELIVERED confirmation for {LIBRARY_ID}; import it first.",
                "delivery_id",
            )
        active = self._active_return_for_delivery(delivery)
        if active is not None:
            return _err(
                "return_already_active",
                f"Return {active.return_id} version {active.return_version} is already READY_FOR_PICKUP for delivery {delivery_id}.",
                "delivery_id",
            )
        existing_draft = self._active_return_draft_for_delivery(delivery_id)
        if existing_draft is not None:
            return _err(
                "return_draft_exists",
                f"Return draft {existing_draft.return_draft_id} already exists for delivery {delivery_id}; update, export or discard it.",
                "delivery_id",
            )
        if _parse_date(return_date) is None:
            return _err(
                "invalid_date",
                f"return_date {return_date!r} is not a valid YYYY-MM-DD date.",
                "return_date",
            )
        if not self._return_date_allowed(return_date, delivery):
            return _err(
                "invalid_date",
                f"return_date {return_date} precedes the delivery's local calendar date "
                f"{_chicago_date(_parse_utc(delivery.delivered_at)).isoformat()}.",
                "return_date",
            )
        if not _is_int(package_count) or package_count < 1:
            return _err(
                "invalid_package_count",
                "package_count must be a positive integer.",
                "package_count",
            )

        draft_id, next_seq = self._next_return_draft_id()
        row = ReturnDraft(
            return_draft_id=draft_id,
            delivery_id=delivery.delivery_id,
            dispatch_id=delivery.dispatch_id,
            dispatch_version=delivery.dispatch_version,
            request_id=delivery.request_id,
            request_version=delivery.request_version,
            item_barcode=delivery.item_barcode,
            returned_by_library_id=LIBRARY_ID,
            return_date=return_date,
            package_count=package_count,
            status="DRAFT",
        )
        drafts = dict(self.config.return_drafts)
        drafts[draft_id] = row
        self.config.return_drafts = drafts
        self.config.return_draft_seq = next_seq
        return _return_draft_dict(row)

    @tool
    def update_return_draft(
        self,
        return_draft_id: str,
        return_date: Optional[str] = None,
        package_count: Optional[int] = None,
    ) -> dict:
        """Change the mutable return date or package count on an unsent return draft before export.

        Args:
            return_draft_id: Return draft ID from create_return_draft.
            return_date: Replacement return date, YYYY-MM-DD in America/Chicago, not earlier than the copied delivery's local calendar date. Omit to retain.
            package_count: Replacement positive package count. Omit to retain.

        Returns: The complete updated draft with status DRAFT; fixed fields such as item_barcode are unchanged and no wire exists yet.
        """
        if not isinstance(return_draft_id, str):
            return _err("invalid_argument", "return_draft_id must be a string.", "return_draft_id")
        draft = self.config.return_drafts.get(return_draft_id)
        if draft is None:
            return _err(
                "unknown_return_draft",
                f"Return draft {return_draft_id} does not exist.",
                "return_draft_id",
            )
        if return_date is None and package_count is None:
            return _err(
                "nothing_to_change",
                "Supply return_date or package_count to change the draft.",
                "return_draft_id",
            )
        updates = {}
        if return_date is not None:
            delivery = self._current_delivered(draft.delivery_id)
            if _parse_date(return_date) is None:
                return _err(
                    "invalid_date",
                    f"return_date {return_date!r} is not a valid YYYY-MM-DD date.",
                    "return_date",
                )
            if not self._return_date_allowed(return_date, delivery):
                return _err(
                    "invalid_date",
                    f"return_date {return_date} precedes the delivery's local calendar date "
                    f"{_chicago_date(_parse_utc(delivery.delivered_at)).isoformat()}.",
                    "return_date",
                )
            updates["return_date"] = return_date
        if package_count is not None:
            if not _is_int(package_count) or package_count < 1:
                return _err(
                    "invalid_package_count",
                    "package_count must be a positive integer.",
                    "package_count",
                )
            updates["package_count"] = package_count

        merged = draft.model_dump()
        merged.update(updates)
        row = ReturnDraft(**merged)
        drafts = dict(self.config.return_drafts)
        drafts[return_draft_id] = row
        self.config.return_drafts = drafts
        return _return_draft_dict(row)

    @tool
    def discard_return_draft(self, return_draft_id: str) -> dict:
        """Remove an unsent return draft without creating a return wire or consuming a return_id.

        Args:
            return_draft_id: Return draft ID from create_return_draft.

        Returns: The discarded return_draft_id with status DISCARDED; no return_id or version was created.
        """
        if not isinstance(return_draft_id, str):
            return _err("invalid_argument", "return_draft_id must be a string.", "return_draft_id")
        if return_draft_id not in self.config.return_drafts:
            return _err(
                "unknown_return_draft",
                f"Return draft {return_draft_id} does not exist; exported returns are read with list_return_dispatches.",
                "return_draft_id",
            )
        drafts = dict(self.config.return_drafts)
        del drafts[return_draft_id]
        self.config.return_drafts = drafts
        return {"return_draft_id": return_draft_id, "status": "DISCARDED"}

    # -- local loan term ----------------------------------------------------

    @tool
    def set_loan_due_date(self, delivery_id: str, due_date: str) -> dict:
        """Record or correct the local lender due date for a delivered item from the lender's item slip.

        Args:
            delivery_id: Current delivery confirmation for the received item; it must be DELIVERED to VPL-01.
            due_date: Lender's due date, YYYY-MM-DD in America/Chicago; it is a local loan term, not inferred from needed_by or delivered_at.

        Returns: The delivery_id, its request_id and the stored due_date; no request, delivery or return wire is altered.
        """
        if not isinstance(delivery_id, str):
            return _err("invalid_argument", "delivery_id must be a string.", "delivery_id")
        delivery = self._current_delivered(delivery_id)
        if delivery is None:
            return _err(
                "delivery_not_delivered",
                f"Delivery {delivery_id} is not a current DELIVERED confirmation for {LIBRARY_ID}.",
                "delivery_id",
            )
        if _parse_date(due_date) is None:
            return _err(
                "invalid_date",
                f"due_date {due_date!r} is not a valid YYYY-MM-DD date.",
                "due_date",
            )
        term = LocalLoanTerm(delivery_id=delivery.delivery_id, request_id=delivery.request_id, due_date=due_date)
        terms = dict(self.config.loan_terms)
        terms[delivery.delivery_id] = term
        self.config.loan_terms = terms
        return {"delivery_id": term.delivery_id, "request_id": term.request_id, "due_date": term.due_date}

    # -- patron tokens ------------------------------------------------------

    @tool
    def create_patron_token(self, token: str, local_patron_ref: str) -> dict:
        """Add a new active local patron token that identifies a patron on request drafts without exposing patron identity on wires.

        Args:
            token: New opaque token value, such as PT-8A2C; it must never have been used in this registry.
            local_patron_ref: Opaque internal patron account reference; never a patron name and never placed on a wire.

        Returns: The stored token, local_patron_ref and active true; no wire is produced.
        """
        if not _is_text(token):
            return _err("invalid_argument", "token must be a non-empty string.", "token")
        if not _is_text(local_patron_ref):
            return _err(
                "invalid_argument",
                "local_patron_ref must be a non-empty string.",
                "local_patron_ref",
            )
        if token in self.config.patron_tokens:
            return _err(
                "token_exists",
                f"Token {token} already exists in this registry and a token is never reused for another patron.",
                "token",
            )
        row = PatronToken(token=token, local_patron_ref=local_patron_ref, active=True)
        tokens = dict(self.config.patron_tokens)
        tokens[token] = row
        self.config.patron_tokens = tokens
        return {"token": row.token, "local_patron_ref": row.local_patron_ref, "active": row.active}

    @tool
    def deactivate_patron_token(self, token: str) -> dict:
        """Deactivate a local patron token so it can no longer be used for new request drafts or draft token changes.

        Args:
            token: Existing active local patron token, such as PT-7F3A.

        Returns: The token with active false; already exported requests keep their recorded token unchanged.
        """
        if not isinstance(token, str):
            return _err("invalid_argument", "token must be a string.", "token")
        row = self.config.patron_tokens.get(token)
        if row is None:
            return _err("unknown_token", f"Token {token} does not exist in this registry.", "token")
        if not row.active:
            return _err("token_inactive", f"Token {token} is already inactive.", "token")
        tokens = dict(self.config.patron_tokens)
        tokens[token] = PatronToken(token=row.token, local_patron_ref=row.local_patron_ref, active=False)
        self.config.patron_tokens = tokens
        return {"token": token, "active": False}

    # -- readback -----------------------------------------------------------

    @tool
    def list_requests(self, request_id: Optional[str] = None) -> dict:
        """Read exported ILL request business records with every stored wire version and the current version identified.

        Args:
            request_id: Optional request business ID filter, such as ILL-2026-0042. Omit to return all exported requests.

        Returns: An object with a requests list; each entry has request_id, current_version (the highest stored request_version) and versions in ascending order, each a complete wire object.
        """
        if request_id is not None and not isinstance(request_id, str):
            return _err("invalid_argument", "request_id must be a string.", "request_id")
        if request_id is not None:
            versions = self._request_versions(request_id)
            if not versions:
                return {"requests": []}
            return {
                "requests": [
                    {
                        "request_id": request_id,
                        "current_version": versions[-1].request_version,
                        "versions": [_request_wire(row) for row in versions],
                    }
                ]
            }
        ids = sorted({row.request_id for row in self.config.requests.values()})
        out = []
        for rid in ids:
            versions = self._request_versions(rid)
            out.append(
                {
                    "request_id": rid,
                    "current_version": versions[-1].request_version,
                    "versions": [_request_wire(row) for row in versions],
                }
            )
        return {"requests": out}

    @tool
    def list_delivery_confirmations(
        self,
        delivery_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> dict:
        """List imported Badger Courier delivery confirmations with every stored wire version, the current version and the local due date.

        Args:
            delivery_id: Optional delivery business ID filter, such as DLV-2026-0201. Omit to return all imported deliveries.
            request_id: Optional request business ID filter. Combine with delivery_id to narrow further.

        Returns: An object with a deliveries list; each entry has delivery_id, current_version (highest stored delivery_version), versions in ascending order and local_due_date or null.
        """
        for field_name, value in (("delivery_id", delivery_id), ("request_id", request_id)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_argument", f"{field_name} must be a string.", field_name)
        ids = self._delivery_ids()
        if delivery_id is not None:
            ids = [did for did in ids if did == delivery_id]
        if request_id is not None:
            filtered = []
            for did in ids:
                current = self._current_delivery(did)
                if current is not None and current.request_id == request_id:
                    filtered.append(did)
            ids = filtered
        out = []
        for did in ids:
            versions = self._delivery_versions(did)
            term = self.config.loan_terms.get(did)
            out.append(
                {
                    "delivery_id": did,
                    "current_version": versions[-1].delivery_version,
                    "versions": [_delivery_wire(row) for row in versions],
                    "local_due_date": term.due_date if term is not None else None,
                }
            )
        return {"deliveries": out}

    @tool
    def list_return_dispatches(
        self,
        return_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> dict:
        """Read exported return dispatch business records with every stored wire version and the current version identified.

        Args:
            return_id: Optional return business ID filter, such as RTN-2026-0001. Omit to return all exported return dispatches.
            request_id: Optional request business ID filter. Combine with return_id to narrow further.

        Returns: An object with a returns list; each entry has return_id, current_version (highest stored return_version) and versions in ascending order, each a complete wire object.
        """
        for field_name, value in (("return_id", return_id), ("request_id", request_id)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_argument", f"{field_name} must be a string.", field_name)
        ids = self._return_ids()
        if return_id is not None:
            ids = [rid for rid in ids if rid == return_id]
        if request_id is not None:
            filtered = []
            for rid in ids:
                current = self._current_return(rid)
                if current is not None and current.request_id == request_id:
                    filtered.append(rid)
            ids = filtered
        out = []
        for rid in ids:
            versions = self._return_versions(rid)
            out.append(
                {
                    "return_id": rid,
                    "current_version": versions[-1].return_version,
                    "versions": [_return_wire(row) for row in versions],
                }
            )
        return {"returns": out}

    @tool
    def list_patron_tokens(self, token: Optional[str] = None) -> dict:
        """List or look up local patron token registry rows for token discovery and deactivation; no patron name or contact detail is returned.

        Args:
            token: Optional token value filter, such as PT-7F3A. Omit to return every local patron token.

        Returns: An object with a tokens list; each row carries token, local_patron_ref and active, and the registry is unchanged.
        """
        if token is not None and not isinstance(token, str):
            return _err("invalid_argument", "token must be a string.", "token")
        if token is not None:
            row = self.config.patron_tokens.get(token)
            rows = [row] if row is not None else []
        else:
            rows = [self.config.patron_tokens[key] for key in sorted(self.config.patron_tokens)]
        return {
            "tokens": [
                {"token": row.token, "local_patron_ref": row.local_patron_ref, "active": row.active} for row in rows
            ]
        }


DATABASE_SCHEMA = [
    RequestDraft,
    IllRequestVersion,
    DeliveryConfirmation,
    ReturnDraft,
    ReturnDispatchVersion,
    PatronToken,
    LocalLoanTerm,
    MainModel,
]

TOOL_CLASS = VernonPublicLibrary
