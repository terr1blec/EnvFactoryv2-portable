"""Lumen Content license account desk (DriftlessConsortium ecosystem).

The vendor-side desk that imports versioned consortium license orders, prepares and
exports executed license confirmations, and issues versioned amendments or terminal
cancellations.  It holds reference data and license evidence only; it never manages
patron, ILL, courier or physical-loan records.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ORDER_STATUSES = ("SUBMITTED", "CANCELLED", "WITHDRAWN")
LICENSE_STATUSES = ("ACTIVE", "CANCELLED", "EXPIRED")
DRAFT_INTENTS = ("ISSUE", "AMEND", "CANCEL")
TERMINAL_ORDER_STATUSES = ("CANCELLED", "WITHDRAWN")
DEFAULT_TIME_ZONE = "America/Chicago"


# ---------------------------------------------------------------------------
# refusal envelope
# ---------------------------------------------------------------------------
class Refusal(Exception):
    """Native refusal carried back to the caller as an error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------
def _as_str(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string; got {value!r}.", field)
    return value


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an integer; got {value!r}.", field)
    if minimum is not None and value < minimum:
        raise Refusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}; got {value}.", field)
    return value


def _as_number(value, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a number; got {value!r}.", field)
    number = float(value)
    if not math.isfinite(number):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be finite; got {value!r}.", field)
    if minimum is not None and number < minimum:
        raise Refusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}; got {value!r}.", field)
    return number


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a boolean; got {value!r}.", field)
    return value


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD date string; got {value!r}.", field)
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise Refusal("INVALID_DATE", f"{field} must use the YYYY-MM-DD calendar format; got {value!r}.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Refusal("INVALID_DATE", f"{field} is not a valid calendar date: {value!r}.", field)


def _safe_date(value: str) -> Optional[date]:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _validate_url(value, field: str = "access_url") -> str:
    text = _as_str(value, field)
    lowered = text.lower()
    if not lowered.startswith("https://") or len(text) <= len("https://"):
        raise Refusal("INVALID_ACCESS_URL", f"{field} must be a non-empty HTTPS URL; got {text!r}.", field)
    return text


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _us_central_offset(utc_dt: datetime) -> timedelta:
    """Fallback US Central UTC offset (CDT -5 / CST -6) when tzdata is missing."""
    year = utc_dt.year
    march_first = date(year, 3, 1)
    second_sunday = march_first + timedelta(days=(6 - march_first.weekday()) % 7 + 7)
    nov_first = date(year, 11, 1)
    first_sunday = nov_first + timedelta(days=(6 - nov_first.weekday()) % 7)
    dst_start = datetime(second_sunday.year, second_sunday.month, second_sunday.day, 8, 0, tzinfo=timezone.utc)
    dst_end = datetime(first_sunday.year, first_sunday.month, first_sunday.day, 7, 0, tzinfo=timezone.utc)
    if dst_start <= utc_dt < dst_end:
        return timedelta(hours=-5)
    return timedelta(hours=-6)


# ---------------------------------------------------------------------------
# reference entities
# ---------------------------------------------------------------------------
class Consortium(BaseModel):
    consortium_id: str = Field(default="", description="Fixed licensee ID, DLC-01.")
    name: str = Field(default="", description="Display name of the licensee.")
    active: bool = Field(default=True, description="Whether this consortium may receive new confirmations.")
    currency: Literal["USD"] = Field(default="USD", description="Transaction currency; USD only.")
    time_zone: str = Field(default="America/Chicago", description="IANA time zone used for term dates and in-term derivation.")


class PackageOffer(BaseModel):
    package_code: str = Field(default="", description="Licensed package identifier.")
    display_name: str = Field(default="", description="Catalogue display name.")
    catalogue_title_count: int = Field(default=1, ge=1, description="Catalogue title baseline; used only for a variance indicator.")
    catalogue_annual_fee: float = Field(default=0.0, ge=0.0, description="Catalogue annual fee baseline in USD, compared exactly to the order fee.")
    currency: Literal["USD"] = Field(default="USD", description="Catalogue currency; USD only.")
    default_term_start: str = Field(default="", description="Default term start YYYY-MM-DD in America/Chicago.")
    default_term_end: str = Field(default="", description="Default term end YYYY-MM-DD in America/Chicago.")
    default_authorized_copies: int = Field(default=1, ge=1, description="Default concurrent authorized-copy count for a new confirmation draft.")
    default_access_url: str = Field(default="", description="Default HTTPS access URL granted for the package.")
    active: bool = Field(default=True, description="Whether the package may be confirmed.")


# ---------------------------------------------------------------------------
# imported peer-owned order versions
# ---------------------------------------------------------------------------
class LicenseOrderVersion(BaseModel):
    version_key: str = Field(default="", description="Storage key '<license_order_id>#v<license_order_version>' of this immutable imported version.")
    license_order_id: str = Field(default="", description="Fixed order business ID as received from the consortium.")
    license_order_version: int = Field(default=1, ge=1, description="Positive order version; the highest version is current.")
    consortium_id: str = Field(default="", description="Fixed licensee ID cited by the order.")
    package_code: str = Field(default="", description="Fixed package identifier cited by the order.")
    title_count: int = Field(default=1, ge=1, description="Positive negotiated title count; stays on the order.")
    term_start: str = Field(default="", description="Order term start YYYY-MM-DD in America/Chicago.")
    term_end: str = Field(default="", description="Order term end YYYY-MM-DD; strictly after term_start.")
    annual_fee: float = Field(default=0.0, ge=0.0, description="Non-negative annual fee in USD; stays on the order.")
    currency: Literal["USD"] = Field(default="USD", description="Order currency; USD only.")
    status: Literal["SUBMITTED", "CANCELLED", "WITHDRAWN"] = Field(default="SUBMITTED", description="Order status; CANCELLED and WITHDRAWN are terminal.")
    prior_license_order_version: Optional[int] = Field(default=None, description="Null on version 1; otherwise the immediately preceding order version.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC receipt timestamp; outside the wire.")
    is_current: bool = Field(default=False, description="True for the highest stored version of this license_order_id.")


# ---------------------------------------------------------------------------
# local unsent draft
# ---------------------------------------------------------------------------
class LicenseConfirmationDraft(BaseModel):
    draft_id: str = Field(default="", description="Local draft identifier allocated by prepare_license_confirmation.")
    intent: Literal["ISSUE", "AMEND", "CANCEL"] = Field(default="ISSUE", description="Draft intent: ISSUE, AMEND or CANCEL.")
    license_order_id: str = Field(default="", description="Order business ID being confirmed or amended.")
    license_order_version: int = Field(default=1, ge=1, description="Order version the exported license will cite.")
    license_id: Optional[str] = Field(default=None, description="Null for ISSUE; base license ID for AMEND or CANCEL.")
    base_license_version: Optional[int] = Field(default=None, description="Null for ISSUE; current base license version for AMEND or CANCEL.")
    consortium_id: str = Field(default="", description="Licensee ID copied from the order or base license.")
    package_code: str = Field(default="", description="Package code copied from the order or base license.")
    access_url: str = Field(default="", description="Proposed HTTPS access URL.")
    term_start: str = Field(default="", description="Proposed term start YYYY-MM-DD.")
    term_end: str = Field(default="", description="Proposed term end YYYY-MM-DD.")
    authorized_copies: int = Field(default=1, ge=1, description="Proposed concurrent authorized-copy count.")
    proposed_status: Literal["ACTIVE", "CANCELLED"] = Field(default="ACTIVE", description="ACTIVE for ISSUE or AMEND; CANCELLED for CANCEL.")


# ---------------------------------------------------------------------------
# executed license versions
# ---------------------------------------------------------------------------
class LicenseVersion(BaseModel):
    version_key: str = Field(default="", description="Storage key '<license_id>#v<license_version>' of this immutable exported version.")
    license_id: str = Field(default="", description="Fixed license business ID allocated on first issuance.")
    license_version: int = Field(default=1, ge=1, description="Positive license version; the highest version is current.")
    license_order_id: str = Field(default="", description="Fixed source order business ID.")
    license_order_version: int = Field(default=1, ge=1, description="Cited order version; mutable across license versions to a current SUBMITTED order version.")
    consortium_id: str = Field(default="", description="Fixed licensee ID.")
    package_code: str = Field(default="", description="Fixed licensed package code.")
    access_url: str = Field(default="", description="HTTPS access URL granted for the term.")
    term_start: str = Field(default="", description="Granted term start YYYY-MM-DD in America/Chicago.")
    term_end: str = Field(default="", description="Granted term end YYYY-MM-DD, inclusive through 23:59:59 local.")
    authorized_copies: int = Field(default=1, ge=1, description="Positive concurrent authorized-copy count.")
    status: Literal["ACTIVE", "CANCELLED", "EXPIRED"] = Field(default="ACTIVE", description="ACTIVE for issued or amended grants; CANCELLED is terminal; expiry is derived rather than emitted.")
    prior_license_version: Optional[int] = Field(default=None, description="Null on version 1; otherwise the immediately preceding license version.")
    exported_at: str = Field(default="", description="Local ISO 8601 UTC export timestamp; outside the wire.")
    is_current: bool = Field(default=False, description="True for the highest stored version of this license_id.")


# ---------------------------------------------------------------------------
# reference defaults
# ---------------------------------------------------------------------------
def _default_consortia() -> Dict[str, Consortium]:
    return {
        "DLC-01": Consortium(
            consortium_id="DLC-01",
            name="Driftless Consortium",
            active=True,
            currency="USD",
            time_zone=DEFAULT_TIME_ZONE,
        )
    }


def _default_package_offers() -> Dict[str, PackageOffer]:
    return {
        "PKG-DRIFTLESS-2026": PackageOffer(
            package_code="PKG-DRIFTLESS-2026",
            display_name="Driftless 2026-27 Digital Package",
            catalogue_title_count=1200,
            catalogue_annual_fee=48500.0,
            currency="USD",
            default_term_start="2026-09-01",
            default_term_end="2027-08-31",
            default_authorized_copies=1200,
            default_access_url="https://lumen.example/driftless",
            active=True,
        )
    }


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = Field(default="2026-08-24T14:00:00+00:00", description="Runtime-owned ISO 8601 instant used for every local stamp and calendar derivation.")
    consortia: Dict[str, Consortium] = Field(default_factory=_default_consortia, description="Licensee directory keyed by consortium_id.")
    package_offers: Dict[str, PackageOffer] = Field(default_factory=_default_package_offers, description="Lumen package catalogue keyed by package_code.")
    license_orders: Dict[str, LicenseOrderVersion] = Field(default_factory=dict, description="Imported order versions keyed by '<license_order_id>#v<version>'.")
    licenses: Dict[str, LicenseVersion] = Field(default_factory=dict, description="Exported license versions keyed by '<license_id>#v<version>'.")
    drafts: Dict[str, LicenseConfirmationDraft] = Field(default_factory=dict, description="Unsent confirmation drafts keyed by draft_id.")
    draft_seq: int = Field(default=0, ge=0, description="Counter for allocated draft identifiers.")
    license_seq: int = Field(default=0, ge=0, description="Counter for allocated license identifiers.")


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": ["/consortia", "/package_offers", "/license_orders", "/licenses"],
    "advance": [],
    "protected": [
        "/license_orders/*/version_key",
        "/license_orders/*/license_order_id",
        "/license_orders/*/license_order_version",
        "/license_orders/*/consortium_id",
        "/license_orders/*/package_code",
        "/licenses/*/version_key",
        "/licenses/*/license_id",
        "/licenses/*/license_order_id",
        "/licenses/*/consortium_id",
        "/licenses/*/package_code",
    ],
    "collections": {
        "/license_orders": {"key": "version_key"},
        "/licenses": {"key": "version_key"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DRF-2026-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Purely check version chains, fixed keys and cross-record links of authored state."""
    orders = after.get("license_orders") or {}
    licenses = after.get("licenses") or {}
    drafts = after.get("drafts") or {}

    if mode == "advance":
        for section in ("license_orders", "licenses", "drafts"):
            if (before.get(section) or {}) != (after.get(section) or {}):
                raise ValueError(
                    f"/{section} is committed license evidence and cannot be written by Advance; "
                    "use the import, draft and export tools instead."
                )

    by_order: Dict[str, List[dict]] = {}
    for key, row in orders.items():
        oid = row.get("license_order_id")
        ver = row.get("license_order_version")
        if row.get("version_key") != key:
            raise ValueError(f"license_orders[{key!r}].version_key must be {key!r}; got {row.get('version_key')!r}.")
        if key != f"{oid}#v{ver}":
            raise ValueError(f"license_orders[{key!r}] must be keyed '{oid}#v{ver}' for license_order_id {oid} version {ver}.")
        by_order.setdefault(oid, []).append(row)
    for oid, rows in by_order.items():
        rows.sort(key=lambda r: r["license_order_version"])
        base = rows[0]
        for row in rows:
            ver = row["license_order_version"]
            prior = row.get("prior_license_order_version")
            if row["consortium_id"] != base["consortium_id"]:
                raise ValueError(
                    f"license order {oid} version {ver}: consortium_id is fixed at {base['consortium_id']!r}; "
                    f"got {row['consortium_id']!r}."
                )
            if row["package_code"] != base["package_code"]:
                raise ValueError(
                    f"license order {oid} version {ver}: package_code is fixed at {base['package_code']!r}; "
                    f"got {row['package_code']!r}."
                )
            if ver == 1 and prior is not None:
                raise ValueError(f"license order {oid} version 1 must have prior_license_order_version null; got {prior!r}.")
            if ver > 1 and prior != ver - 1:
                raise ValueError(
                    f"license order {oid} version {ver} must have prior_license_order_version {ver - 1}; got {prior!r}."
                )
        highest = rows[-1]["license_order_version"]
        for row in rows:
            want = row["license_order_version"] == highest
            if bool(row.get("is_current")) != want:
                raise ValueError(
                    f"license order {oid} version {row['license_order_version']} is_current must be {want} "
                    f"(current version is {highest})."
                )

    by_license: Dict[str, List[dict]] = {}
    for key, row in licenses.items():
        lid = row.get("license_id")
        ver = row.get("license_version")
        if row.get("version_key") != key:
            raise ValueError(f"licenses[{key!r}].version_key must be {key!r}; got {row.get('version_key')!r}.")
        if key != f"{lid}#v{ver}":
            raise ValueError(f"licenses[{key!r}] must be keyed '{lid}#v{ver}' for license_id {lid} version {ver}.")
        by_license.setdefault(lid, []).append(row)
    for lid, rows in by_license.items():
        rows.sort(key=lambda r: r["license_version"])
        base = rows[0]
        for row in rows:
            ver = row["license_version"]
            prior = row.get("prior_license_version")
            if row["license_order_id"] != base["license_order_id"]:
                raise ValueError(
                    f"license {lid} version {ver}: license_order_id is fixed at {base['license_order_id']!r}; "
                    f"got {row['license_order_id']!r}."
                )
            if row["consortium_id"] != base["consortium_id"]:
                raise ValueError(
                    f"license {lid} version {ver}: consortium_id is fixed at {base['consortium_id']!r}; "
                    f"got {row['consortium_id']!r}."
                )
            if row["package_code"] != base["package_code"]:
                raise ValueError(
                    f"license {lid} version {ver}: package_code is fixed at {base['package_code']!r}; "
                    f"got {row['package_code']!r}."
                )
            if ver == 1 and prior is not None:
                raise ValueError(f"license {lid} version 1 must have prior_license_version null; got {prior!r}.")
            if ver > 1 and prior != ver - 1:
                raise ValueError(f"license {lid} version {ver} must have prior_license_version {ver - 1}; got {prior!r}.")
            okey = f"{row['license_order_id']}#v{row['license_order_version']}"
            if okey not in orders:
                raise ValueError(
                    f"license {lid} version {ver} cites license_order_version {row['license_order_id']} "
                    f"v{row['license_order_version']}, which is not stored."
                )
            cited = orders[okey]
            if cited["consortium_id"] != row["consortium_id"] or cited["package_code"] != row["package_code"]:
                raise ValueError(
                    f"license {lid} version {ver} must keep consortium_id {cited['consortium_id']!r} and "
                    f"package_code {cited['package_code']!r} of cited order {row['license_order_id']} "
                    f"v{row['license_order_version']}."
                )
        highest = rows[-1]["license_version"]
        for row in rows:
            want = row["license_version"] == highest
            if bool(row.get("is_current")) != want:
                raise ValueError(
                    f"license {lid} version {row['license_version']} is_current must be {want} "
                    f"(current version is {highest})."
                )

    for did, draft in drafts.items():
        if draft.get("draft_id") != did:
            raise ValueError(f"drafts[{did!r}].draft_id must be {did!r}; got {draft.get('draft_id')!r}.")
        okey = f"{draft.get('license_order_id')}#v{draft.get('license_order_version')}"
        if okey not in orders:
            raise ValueError(
                f"draft {did} cites license_order_version {draft.get('license_order_id')} "
                f"v{draft.get('license_order_version')}, which is not stored."
            )
        cited = orders[okey]
        if draft.get("consortium_id") != cited["consortium_id"] or draft.get("package_code") != cited["package_code"]:
            raise ValueError(
                f"draft {did} must keep consortium_id {cited['consortium_id']!r} and package_code "
                f"{cited['package_code']!r} of cited order {draft.get('license_order_id')} "
                f"v{draft.get('license_order_version')}."
            )
        if draft.get("intent") in ("AMEND", "CANCEL"):
            lid = draft.get("license_id")
            base_version = draft.get("base_license_version")
            if not lid or base_version is None:
                raise ValueError(f"draft {did} intent {draft.get('intent')} requires license_id and base_license_version.")
            if f"{lid}#v{base_version}" not in licenses:
                raise ValueError(f"draft {did} base license {lid} version {base_version} is not stored.")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class LumenContent:
    """Lumen Content's license account desk for the Driftless Consortium package."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        raw = self.config.current_time
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            parsed = datetime(2026, 8, 24, 14, 0, 0, tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _reference_consortium(self) -> Optional[Consortium]:
        if not self.config.consortia:
            return None
        for cid in sorted(self.config.consortia):
            if self.config.consortia[cid].active:
                return self.config.consortia[cid]
        return self.config.consortia[sorted(self.config.consortia)[0]]

    def _local_today(self) -> date:
        consortium = self._reference_consortium()
        tz_name = consortium.time_zone if consortium is not None else DEFAULT_TIME_ZONE
        now = self._now_dt()
        try:
            from zoneinfo import ZoneInfo

            return now.astimezone(ZoneInfo(tz_name)).date()
        except Exception:
            return (now + _us_central_offset(now)).date()

    def _commit(self, mutate) -> None:
        """Build the complete candidate state, validate it, then install it."""
        candidate = self.config.model_dump()
        mutate(candidate)
        try:
            rebuilt = MainModel(**candidate)
            rebuilt.model_dump()
        except Exception as exc:  # pragma: no cover - defensive
            raise Refusal("STATE_VALIDATION_FAILED", f"The resulting state is invalid: {exc}")
        self.config = rebuilt

    def _order_versions(self, license_order_id: str) -> List[LicenseOrderVersion]:
        rows = [r for r in self.config.license_orders.values() if r.license_order_id == license_order_id]
        rows.sort(key=lambda r: r.license_order_version)
        return rows

    def _current_order(self, license_order_id: str) -> Optional[LicenseOrderVersion]:
        rows = self._order_versions(license_order_id)
        return rows[-1] if rows else None

    def _license_versions(self, license_id: str) -> List[LicenseVersion]:
        rows = [r for r in self.config.licenses.values() if r.license_id == license_id]
        rows.sort(key=lambda r: r.license_version)
        return rows

    def _current_license(self, license_id: str) -> Optional[LicenseVersion]:
        rows = self._license_versions(license_id)
        return rows[-1] if rows else None

    def _active_license_for_order(self, license_order_id: str) -> Optional[str]:
        license_ids = sorted({r.license_id for r in self.config.licenses.values() if r.license_order_id == license_order_id})
        for license_id in license_ids:
            current = self._current_license(license_id)
            if current is not None and current.status == "ACTIVE":
                return license_id
        return None

    def _order_confirmable(self, row: LicenseOrderVersion) -> bool:
        if row.status != "SUBMITTED":
            return False
        offer = self.config.package_offers.get(row.package_code)
        if offer is None or not offer.active:
            return False
        consortium = self.config.consortia.get(row.consortium_id)
        if consortium is None or not consortium.active:
            return False
        return self._active_license_for_order(row.license_order_id) is None

    @staticmethod
    def _order_wire(row: LicenseOrderVersion) -> dict:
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
    def _license_wire(row: LicenseVersion) -> dict:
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

    def _order_row_view(self, row: LicenseOrderVersion) -> dict:
        view = self._order_wire(row)
        view["received_at"] = row.received_at
        view["is_current"] = row.is_current
        active_license_id = self._active_license_for_order(row.license_order_id)
        view["active_license_id"] = active_license_id
        view["has_active_license"] = active_license_id is not None
        view["confirmable"] = self._order_confirmable(row)
        return view

    def _license_flags(self, row: LicenseVersion) -> dict:
        today = self._local_today()
        starts = _safe_date(row.term_start)
        ends = _safe_date(row.term_end)
        in_term = bool(
            row.status == "ACTIVE"
            and starts is not None
            and ends is not None
            and starts <= today <= ends
        )
        expired = bool(ends is not None and today > ends)
        starts_in_future = bool(starts is not None and today < starts)
        cited = self.config.license_orders.get(f"{row.license_order_id}#v{row.license_order_version}")
        term_matches = bool(cited is not None and cited.term_start == row.term_start and cited.term_end == row.term_end)
        current_order = self._current_order(row.license_order_id)
        order_version_stale = bool(current_order is None or current_order.license_order_version != row.license_order_version)
        return {
            "in_term": in_term,
            "expired": expired,
            "starts_in_future": starts_in_future,
            "term_matches_order": term_matches,
            "order_version_stale": order_version_stale,
        }

    def _license_row_view(self, row: LicenseVersion) -> dict:
        view = self._license_wire(row)
        view["exported_at"] = row.exported_at
        view["is_current"] = row.is_current
        view.update(self._license_flags(row))
        return view

    def _draft_order(self, draft: LicenseConfirmationDraft) -> Optional[LicenseOrderVersion]:
        cited = self.config.license_orders.get(f"{draft.license_order_id}#v{draft.license_order_version}")
        if cited is not None:
            return cited
        return self._current_order(draft.license_order_id)

    def _draft_stale(self, draft: LicenseConfirmationDraft) -> bool:
        current_order = self._current_order(draft.license_order_id)
        if draft.intent == "ISSUE":
            if current_order is None:
                return True
            return not (
                current_order.license_order_version == draft.license_order_version
                and current_order.status == "SUBMITTED"
            )
        current_license = self._current_license(draft.license_id or "")
        if (
            current_license is None
            or draft.base_license_version is None
            or current_license.license_version != draft.base_license_version
            or current_license.status != "ACTIVE"
        ):
            return True
        if draft.intent == "AMEND" and draft.license_order_version != current_license.license_order_version:
            if current_order is None:
                return True
            return not (
                current_order.license_order_version == draft.license_order_version
                and current_order.status == "SUBMITTED"
            )
        return False

    def _draft_view(self, draft: LicenseConfirmationDraft) -> dict:
        order = self._draft_order(draft)
        offer = self.config.package_offers.get(draft.package_code)
        return {
            "draft_id": draft.draft_id,
            "intent": draft.intent,
            "license_order_id": draft.license_order_id,
            "license_order_version": draft.license_order_version,
            "license_id": draft.license_id,
            "base_license_version": draft.base_license_version,
            "consortium_id": draft.consortium_id,
            "package_code": draft.package_code,
            "access_url": draft.access_url,
            "term_start": draft.term_start,
            "term_end": draft.term_end,
            "authorized_copies": draft.authorized_copies,
            "proposed_status": draft.proposed_status,
            "stale": self._draft_stale(draft),
            "term_matches_order": bool(
                order is not None and order.term_start == draft.term_start and order.term_end == draft.term_end
            ),
            "title_count_matches_offer": bool(
                order is not None and offer is not None and order.title_count == offer.catalogue_title_count
            ),
            "annual_fee_matches_offer": bool(
                order is not None
                and offer is not None
                and _dec(order.annual_fee) == _dec(offer.catalogue_annual_fee)
            ),
        }

    def _next_draft_id(self):
        taken = set(self.config.drafts.keys())
        number = self.config.draft_seq
        while True:
            number += 1
            candidate = f"DRF-2026-{number:04d}"
            if candidate not in taken:
                return candidate, number

    def _next_license_id(self):
        taken = {r.license_id for r in self.config.licenses.values()}
        number = self.config.license_seq
        while True:
            number += 1
            candidate = f"LCN-2026-{number:04d}"
            if candidate not in taken:
                return candidate, number

    def _validated_license_fields(self, access_url, term_start, term_end, authorized_copies) -> dict:
        url = _validate_url(access_url)
        start = _parse_date(term_start, "term_start")
        end = _parse_date(term_end, "term_end")
        if end <= start:
            raise Refusal(
                "INVALID_TERM",
                f"term_end {end.isoformat()} must be strictly after term_start {start.isoformat()}.",
                "term_end",
            )
        copies = _as_int(authorized_copies, "authorized_copies", 1)
        return {
            "access_url": url,
            "term_start": start.isoformat(),
            "term_end": end.isoformat(),
            "authorized_copies": copies,
        }

    # ------------------------------------------------------------------
    # import
    # ------------------------------------------------------------------
    @tool
    def import_license_order(
        self,
        license_order_id: str,
        license_order_version: int,
        consortium_id: str,
        package_code: str,
        title_count: int,
        term_start: str,
        term_end: str,
        annual_fee: float,
        currency: str,
        status: Literal["SUBMITTED", "CANCELLED", "WITHDRAWN"],
        prior_license_order_version: Optional[int] = None,
    ) -> dict:
        """Import one DLC license-order version into Lumen's stored order authority.

        The flat consortium wire is accepted as-is; the highest license_order_version is
        current while a later-arriving lower version is kept as history. An exact duplicate
        or a same-version conflict is refused without writing, and no version later than a
        terminal current version is accepted. Import never creates or edits a license.

        Args:
            license_order_id: Order business ID from DLC's export_license_order; fixed across versions.
            license_order_version: Positive order version; version 1 starts at 1.
            consortium_id: Licensee ID; must match a Consortium reference and stay fixed.
            package_code: Package code; must match a PackageOffer reference and stay fixed.
            title_count: Positive negotiated title count.
            term_start: Order term start as YYYY-MM-DD in America/Chicago.
            term_end: Order term end as YYYY-MM-DD, strictly after term_start.
            annual_fee: Non-negative annual fee in USD.
            currency: USD only.
            status: SUBMITTED, CANCELLED or WITHDRAWN; CANCELLED and WITHDRAWN are terminal.
            prior_license_order_version: Null on version 1, otherwise the immediately preceding version.

        Returns:
            The stored version's wire fields plus received_at and is_current, or an error
            envelope carrying code DUPLICATE_IMPORT, VERSION_CONFLICT, INVALID_* or ORDER_TERMINAL.
        """
        try:
            return self._import_license_order(
                license_order_id,
                license_order_version,
                consortium_id,
                package_code,
                title_count,
                term_start,
                term_end,
                annual_fee,
                currency,
                status,
                prior_license_order_version,
            )
        except Refusal as refusal:
            return refusal.payload()

    def _import_license_order(
        self,
        license_order_id,
        license_order_version,
        consortium_id,
        package_code,
        title_count,
        term_start,
        term_end,
        annual_fee,
        currency,
        status,
        prior_license_order_version,
    ) -> dict:
        order_id = _as_str(license_order_id, "license_order_id")
        version = _as_int(license_order_version, "license_order_version", 1)
        cid = _as_str(consortium_id, "consortium_id")
        pkg = _as_str(package_code, "package_code")
        titles = _as_int(title_count, "title_count", 1)
        start = _parse_date(term_start, "term_start")
        end = _parse_date(term_end, "term_end")
        if end <= start:
            raise Refusal(
                "INVALID_TERM",
                f"term_end {end.isoformat()} must be strictly after term_start {start.isoformat()}.",
                "term_end",
            )
        fee = _as_number(annual_fee, "annual_fee", 0.0)
        cur = _as_str(currency, "currency")
        if cur != "USD":
            raise Refusal("INVALID_CURRENCY", "currency must be USD.", "currency")
        state = _as_str(status, "status")
        if state not in ORDER_STATUSES:
            raise Refusal(
                "INVALID_STATUS",
                "status must be one of SUBMITTED, CANCELLED, WITHDRAWN.",
                "status",
            )
        if prior_license_order_version is None:
            prior = None
        else:
            prior = _as_int(prior_license_order_version, "prior_license_order_version", 1)

        if cid not in self.config.consortia:
            raise Refusal(
                "UNKNOWN_CONSORTIUM",
                f"consortium_id {cid!r} is not a known Consortium reference; DLC-01 is the only licensee.",
                "consortium_id",
            )
        if pkg not in self.config.package_offers:
            raise Refusal(
                "UNKNOWN_PACKAGE",
                f"package_code {pkg!r} is not a known PackageOffer; PKG-DRIFTLESS-2026 is the only catalogue entry.",
                "package_code",
            )

        if version == 1:
            if prior is not None:
                raise Refusal(
                    "INVALID_PRIOR_VERSION",
                    "prior_license_order_version must be null on license order version 1.",
                    "prior_license_order_version",
                )
            if state != "SUBMITTED":
                raise Refusal(
                    "INVALID_STATUS",
                    "license order version 1 must have status SUBMITTED.",
                    "status",
                )
        else:
            if prior != version - 1:
                raise Refusal(
                    "INVALID_PRIOR_VERSION",
                    f"prior_license_order_version must be {version - 1} for license order version {version}; got {prior!r}.",
                    "prior_license_order_version",
                )

        key = f"{order_id}#v{version}"
        incoming = {
            "license_order_id": order_id,
            "license_order_version": version,
            "consortium_id": cid,
            "package_code": pkg,
            "title_count": titles,
            "term_start": start.isoformat(),
            "term_end": end.isoformat(),
            "annual_fee": fee,
            "currency": cur,
            "status": state,
            "prior_license_order_version": prior,
        }

        stored = self.config.license_orders.get(key)
        if stored is not None:
            if self._order_wire(stored) == incoming:
                raise Refusal(
                    "DUPLICATE_IMPORT",
                    f"License order {order_id} version {version} is already imported with identical values.",
                    "license_order_version",
                )
            raise Refusal(
                "VERSION_CONFLICT",
                f"License order {order_id} version {version} is already imported with different values; "
                "the first received values are preserved.",
                "license_order_version",
            )

        existing = self._order_versions(order_id)
        for row in existing:
            if row.consortium_id != cid:
                raise Refusal(
                    "FIXED_KEY_VIOLATION",
                    f"consortium_id is fixed at {row.consortium_id!r} for license order {order_id}; got {cid!r}.",
                    "consortium_id",
                )
            if row.package_code != pkg:
                raise Refusal(
                    "FIXED_KEY_VIOLATION",
                    f"package_code is fixed at {row.package_code!r} for license order {order_id}; got {pkg!r}.",
                    "package_code",
                )
        if existing:
            current = existing[-1]
            if current.status in TERMINAL_ORDER_STATUSES and version > current.license_order_version:
                raise Refusal(
                    "ORDER_TERMINAL",
                    f"License order {order_id} version {current.license_order_version} is {current.status}; "
                    "no later version can be accepted and a re-order requires a new license_order_id.",
                    "status",
                )

        received_at = self._now()
        payload = dict(incoming)
        payload["version_key"] = key
        payload["received_at"] = received_at
        payload["is_current"] = False

        def mutate(candidate: dict) -> None:
            rows = candidate["license_orders"]
            rows[key] = dict(payload)
            highest = max(
                r["license_order_version"]
                for r in rows.values()
                if r.get("license_order_id") == order_id
            )
            for row in rows.values():
                if row.get("license_order_id") == order_id:
                    row["is_current"] = row["license_order_version"] == highest

        self._commit(mutate)

        current = self._current_order(order_id)
        response = dict(incoming)
        response["received_at"] = received_at
        response["is_current"] = bool(current is not None and current.license_order_version == version)
        return response

    # ------------------------------------------------------------------
    # order discovery
    # ------------------------------------------------------------------
    @tool
    def list_license_orders(
        self,
        consortium_id: Optional[str] = None,
        package_code: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CANCELLED", "WITHDRAWN"]] = None,
        confirmable: Optional[bool] = None,
    ) -> dict:
        """List the current version of every imported license order, with confirmability.

        Read-only. Only current order versions are returned. Each row carries the full order
        wire, received_at, active_license_id, has_active_license and confirmable, where
        confirmable means a current SUBMITTED order on an active package and active
        consortium with no current ACTIVE license.

        Args:
            consortium_id: Optional current-version consortium filter; DLC-01 is the only licensee.
            package_code: Optional current-version package filter.
            status: Optional current-version status filter: SUBMITTED, CANCELLED or WITHDRAWN.
            confirmable: Optional filter; true returns confirmable orders only, false the complement.

        Returns:
            An object with orders (rows sorted by license_order_id) and count; rows expose
            license_order_id and license_order_version for follow-up reads and drafts.
        """
        try:
            return self._list_license_orders(consortium_id, package_code, status, confirmable)
        except Refusal as refusal:
            return refusal.payload()

    def _list_license_orders(self, consortium_id, package_code, status, confirmable) -> dict:
        if consortium_id is not None:
            consortium_id = _as_str(consortium_id, "consortium_id")
        if package_code is not None:
            package_code = _as_str(package_code, "package_code")
        if status is not None:
            status = _as_str(status, "status")
            if status not in ORDER_STATUSES:
                raise Refusal("INVALID_STATUS", "status must be one of SUBMITTED, CANCELLED, WITHDRAWN.", "status")
        if confirmable is not None:
            confirmable = _as_bool(confirmable, "confirmable")

        rows: List[dict] = []
        for order_id in sorted({r.license_order_id for r in self.config.license_orders.values()}):
            current = self._current_order(order_id)
            if current is None:
                continue
            if consortium_id is not None and current.consortium_id != consortium_id:
                continue
            if package_code is not None and current.package_code != package_code:
                continue
            if status is not None and current.status != status:
                continue
            view = self._order_row_view(current)
            if confirmable is not None and view["confirmable"] is not confirmable:
                continue
            rows.append(view)
        return {"orders": rows, "count": len(rows)}

    @tool
    def get_license_order(self, license_order_id: str) -> dict:
        """Read one license order business ID with every stored version and currentness.

        Read-only. Versions are returned in ascending order with the full order wire,
        received_at and is_current; commercial terms come from the stored peer order, never
        from a license.

        Args:
            license_order_id: Order business ID returned by import_license_order.

        Returns:
            An object with license_order_id, current_version, versions, active_license_id,
            has_active_license and confirmable, or an error envelope with NOT_FOUND.
        """
        try:
            order_id = _as_str(license_order_id, "license_order_id")
            rows = self._order_versions(order_id)
            if not rows:
                raise Refusal("NOT_FOUND", f"No stored license order {order_id!r}.", "license_order_id")
            current = rows[-1]
            active_license_id = self._active_license_for_order(order_id)
            versions = []
            for row in rows:
                view = self._order_wire(row)
                view["received_at"] = row.received_at
                view["is_current"] = row.is_current
                versions.append(view)
            return {
                "license_order_id": order_id,
                "current_version": current.license_order_version,
                "versions": versions,
                "active_license_id": active_license_id,
                "has_active_license": active_license_id is not None,
                "confirmable": self._order_confirmable(current),
            }
        except Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # draft lifecycle
    # ------------------------------------------------------------------
    @tool
    def prepare_license_confirmation(
        self,
        intent: Literal["ISSUE", "AMEND", "CANCEL"],
        license_order_id: Optional[str] = None,
        license_id: Optional[str] = None,
        license_order_version: Optional[int] = None,
        access_url: Optional[str] = None,
        term_start: Optional[str] = None,
        term_end: Optional[str] = None,
        authorized_copies: Optional[int] = None,
    ) -> dict:
        """Create an unsent confirmation draft from a confirmable order or an ACTIVE license.

        No license_id or license version is consumed. ISSUE needs a current SUBMITTED order on
        an active package and consortium with no current ACTIVE license; AMEND and CANCEL need
        a current ACTIVE license. Unsupplied fields default from the package catalogue (ISSUE)
        or the base license (AMEND), and CANCEL copies the base license unchanged.

        Args:
            intent: ISSUE, AMEND or CANCEL.
            license_order_id: Required for ISSUE; refused for AMEND and CANCEL.
            license_id: Required for AMEND or CANCEL; refused for ISSUE.
            license_order_version: AMEND only; cite this current SUBMITTED order version, or omit to retain the base license's cited version.
            access_url: Proposed HTTPS access URL; defaults from the package or base license. Refused for CANCEL.
            term_start: Proposed term start YYYY-MM-DD. Refused for CANCEL.
            term_end: Proposed term end YYYY-MM-DD, strictly after term_start. Refused for CANCEL.
            authorized_copies: Proposed concurrent authorized-copy count (>= 1). Refused for CANCEL.

        Returns:
            The draft with draft_id, proposed fields and derived stale, term_matches_order,
            title_count_matches_offer and annual_fee_matches_offer; pass draft_id to export.
        """
        try:
            return self._prepare_license_confirmation(
                intent,
                license_order_id,
                license_id,
                license_order_version,
                access_url,
                term_start,
                term_end,
                authorized_copies,
            )
        except Refusal as refusal:
            return refusal.payload()

    def _prepare_license_confirmation(
        self,
        intent,
        license_order_id,
        license_id,
        license_order_version,
        access_url,
        term_start,
        term_end,
        authorized_copies,
    ) -> dict:
        kind = _as_str(intent, "intent")
        if kind not in DRAFT_INTENTS:
            raise Refusal("INVALID_INTENT", "intent must be ISSUE, AMEND or CANCEL.", "intent")

        if kind == "ISSUE":
            if license_id is not None:
                raise Refusal("INVALID_ARGUMENT", "license_id must be omitted for an ISSUE draft.", "license_id")
            if license_order_version is not None:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "license_order_version is not accepted for an ISSUE draft; it always cites the current order version.",
                    "license_order_version",
                )
            if license_order_id is None:
                raise Refusal("INVALID_ARGUMENT", "license_order_id is required for an ISSUE draft.", "license_order_id")
            order_id = _as_str(license_order_id, "license_order_id")
            current = self._current_order(order_id)
            if current is None:
                raise Refusal("NOT_FOUND", f"No stored license order {order_id!r}.", "license_order_id")
            if current.status != "SUBMITTED":
                raise Refusal(
                    "ORDER_NOT_CONFIRMABLE",
                    f"License order {order_id} version {current.license_order_version} is {current.status}; "
                    "only a current SUBMITTED order can be confirmed.",
                    "status",
                )
            offer = self.config.package_offers.get(current.package_code)
            if offer is None or not offer.active:
                raise Refusal(
                    "PACKAGE_INACTIVE",
                    f"Package {current.package_code!r} is not an active PackageOffer and cannot be confirmed.",
                    "package_code",
                )
            consortium = self.config.consortia.get(current.consortium_id)
            if consortium is None or not consortium.active:
                raise Refusal(
                    "CONSORTIUM_INACTIVE",
                    f"Consortium {current.consortium_id!r} is not active and cannot receive a confirmation.",
                    "consortium_id",
                )
            active_license_id = self._active_license_for_order(order_id)
            if active_license_id is not None:
                raise Refusal(
                    "ACTIVE_LICENSE_EXISTS",
                    f"License {active_license_id} is already current ACTIVE for order {order_id}; "
                    "amend or cancel it instead of issuing another grant.",
                    "license_id",
                )
            fields = self._validated_license_fields(
                offer.default_access_url if access_url is None else access_url,
                current.term_start if term_start is None else term_start,
                current.term_end if term_end is None else term_end,
                offer.default_authorized_copies if authorized_copies is None else authorized_copies,
            )
            draft = LicenseConfirmationDraft(
                intent="ISSUE",
                license_order_id=order_id,
                license_order_version=current.license_order_version,
                license_id=None,
                base_license_version=None,
                consortium_id=current.consortium_id,
                package_code=current.package_code,
                proposed_status="ACTIVE",
                **fields,
            )
        elif kind == "AMEND":
            if license_order_id is not None:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "license_order_id must be omitted for an AMEND draft; the order is derived from license_id.",
                    "license_order_id",
                )
            if license_id is None:
                raise Refusal("INVALID_ARGUMENT", "license_id is required for an AMEND draft.", "license_id")
            base = self._require_amendable_license(_as_str(license_id, "license_id"))
            cited_version = base.license_order_version
            if license_order_version is not None:
                wanted = _as_int(license_order_version, "license_order_version", 1)
                current = self._current_order(base.license_order_id)
                if (
                    current is None
                    or current.license_order_version != wanted
                    or current.status != "SUBMITTED"
                ):
                    raise Refusal(
                        "ORDER_VERSION_NOT_CURRENT",
                        f"License order {base.license_order_id} version {wanted} is not the current SUBMITTED "
                        f"version (current is "
                        f"{current.license_order_version if current else 'missing'}"
                        f"{' ' + current.status if current else ''}); cite the current SUBMITTED version or omit it.",
                        "license_order_version",
                    )
                cited_version = wanted
            fields = self._validated_license_fields(
                base.access_url if access_url is None else access_url,
                base.term_start if term_start is None else term_start,
                base.term_end if term_end is None else term_end,
                base.authorized_copies if authorized_copies is None else authorized_copies,
            )
            draft = LicenseConfirmationDraft(
                intent="AMEND",
                license_order_id=base.license_order_id,
                license_order_version=cited_version,
                license_id=base.license_id,
                base_license_version=base.license_version,
                consortium_id=base.consortium_id,
                package_code=base.package_code,
                proposed_status="ACTIVE",
                **fields,
            )
        else:
            if license_order_id is not None:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "license_order_id must be omitted for a CANCEL draft; the order is derived from license_id.",
                    "license_order_id",
                )
            for name, value in (
                ("license_order_version", license_order_version),
                ("access_url", access_url),
                ("term_start", term_start),
                ("term_end", term_end),
                ("authorized_copies", authorized_copies),
            ):
                if value is not None:
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        f"{name} is not accepted for a CANCEL draft; a cancellation repeats the current ACTIVE license unchanged.",
                        name,
                    )
            if license_id is None:
                raise Refusal("INVALID_ARGUMENT", "license_id is required for a CANCEL draft.", "license_id")
            base = self._require_amendable_license(_as_str(license_id, "license_id"))
            draft = LicenseConfirmationDraft(
                intent="CANCEL",
                license_order_id=base.license_order_id,
                license_order_version=base.license_order_version,
                license_id=base.license_id,
                base_license_version=base.license_version,
                consortium_id=base.consortium_id,
                package_code=base.package_code,
                access_url=base.access_url,
                term_start=base.term_start,
                term_end=base.term_end,
                authorized_copies=base.authorized_copies,
                proposed_status="CANCELLED",
            )

        draft_id, number = self._next_draft_id()
        draft.draft_id = draft_id
        payload = draft.model_dump()

        def mutate(candidate: dict) -> None:
            candidate["draft_seq"] = number
            candidate["drafts"][draft_id] = dict(payload)

        self._commit(mutate)
        return self._draft_view(draft)

    def _require_amendable_license(self, license_id: str) -> LicenseVersion:
        current = self._current_license(license_id)
        if current is None:
            raise Refusal("NOT_FOUND", f"No stored license {license_id!r}.", "license_id")
        if current.status != "ACTIVE":
            raise Refusal(
                "LICENSE_TERMINAL",
                f"License {license_id} version {current.license_version} is {current.status}; "
                "cancelled grants are terminal, so a replacement must be issued under a new license_id "
                "against a current SUBMITTED order.",
                "license_id",
            )
        return current

    @tool
    def get_license_confirmation_draft(self, draft_id: str) -> dict:
        """Read one retained unsent draft with staleness and variance indicators.

        Read-only. The draft is not a wire and has no business effect. stale is true when an
        ISSUE draft's order version is no longer the current SUBMITTED version, when an AMEND
        or CANCEL base license is no longer the current ACTIVE version, or when an AMEND draft
        cites a non-base order version that is not the current SUBMITTED version.

        Args:
            draft_id: Draft identifier returned by prepare_license_confirmation.

        Returns:
            The draft fields plus stale, term_matches_order, title_count_matches_offer and
            annual_fee_matches_offer, or an error envelope with NOT_FOUND.
        """
        try:
            identifier = _as_str(draft_id, "draft_id")
            draft = self.config.drafts.get(identifier)
            if draft is None:
                raise Refusal("NOT_FOUND", f"No unsent draft {identifier!r}.", "draft_id")
            return self._draft_view(draft)
        except Refusal as refusal:
            return refusal.payload()

    @tool
    def update_license_confirmation_draft(
        self,
        draft_id: str,
        access_url: Optional[str] = None,
        term_start: Optional[str] = None,
        term_end: Optional[str] = None,
        authorized_copies: Optional[int] = None,
        license_order_version: Optional[int] = None,
    ) -> dict:
        """Correct an unsent ISSUE or AMEND draft, or refresh the order version it cites.

        At least one optional field must be supplied. CANCEL drafts cannot be updated and must
        be discarded and reprepared. An AMEND draft whose base license is no longer the current
        ACTIVE version is refused; discard and reprepare instead. No license version is consumed.

        Args:
            draft_id: Draft identifier to update.
            access_url: Replacement HTTPS access URL.
            term_start: Replacement term start YYYY-MM-DD.
            term_end: Replacement term end YYYY-MM-DD, strictly after term_start.
            authorized_copies: Replacement concurrent authorized-copy count (>= 1).
            license_order_version: ISSUE or AMEND only; the current SUBMITTED order version to cite.

        Returns:
            The updated draft with the same shape as prepare_license_confirmation, or an error
            envelope with NOT_FOUND, DRAFT_NOT_EDITABLE, NO_FIELDS or ORDER_VERSION_NOT_CURRENT.
        """
        try:
            return self._update_license_confirmation_draft(
                draft_id,
                access_url,
                term_start,
                term_end,
                authorized_copies,
                license_order_version,
            )
        except Refusal as refusal:
            return refusal.payload()

    def _update_license_confirmation_draft(
        self,
        draft_id,
        access_url,
        term_start,
        term_end,
        authorized_copies,
        license_order_version,
    ) -> dict:
        identifier = _as_str(draft_id, "draft_id")
        draft = self.config.drafts.get(identifier)
        if draft is None:
            raise Refusal("NOT_FOUND", f"No unsent draft {identifier!r}.", "draft_id")
        if draft.intent == "CANCEL":
            raise Refusal(
                "DRAFT_NOT_EDITABLE",
                f"Draft {identifier} is a CANCEL draft; a cancellation repeats the current ACTIVE license, "
                "so discard and reprepare it instead of editing it.",
                "draft_id",
            )
        if (
            access_url is None
            and term_start is None
            and term_end is None
            and authorized_copies is None
            and license_order_version is None
        ):
            raise Refusal("NO_FIELDS", "Supply at least one of access_url, term_start, term_end, authorized_copies or license_order_version.", "draft_id")

        updated = draft.model_copy(deep=True)

        if draft.intent == "AMEND":
            base = self._current_license(draft.license_id or "")
            if (
                base is None
                or draft.base_license_version is None
                or base.license_version != draft.base_license_version
                or base.status != "ACTIVE"
            ):
                raise Refusal(
                    "BASE_LICENSE_STALE",
                    f"Draft {identifier} was prepared from license {draft.license_id} version "
                    f"{draft.base_license_version}, which is no longer the current ACTIVE version; "
                    "discard and reprepare the draft.",
                    "license_id",
                )

        if license_order_version is not None:
            wanted = _as_int(license_order_version, "license_order_version", 1)
            current = self._current_order(updated.license_order_id)
            if current is None or current.license_order_version != wanted or current.status != "SUBMITTED":
                raise Refusal(
                    "ORDER_VERSION_NOT_CURRENT",
                    f"License order {updated.license_order_id} version {wanted} is not the current SUBMITTED "
                    f"version (current is {current.license_order_version if current else 'missing'}"
                    f"{' ' + current.status if current else ''}).",
                    "license_order_version",
                )
            updated.license_order_version = wanted

        fields = self._validated_license_fields(
            updated.access_url if access_url is None else access_url,
            updated.term_start if term_start is None else term_start,
            updated.term_end if term_end is None else term_end,
            updated.authorized_copies if authorized_copies is None else authorized_copies,
        )
        updated.access_url = fields["access_url"]
        updated.term_start = fields["term_start"]
        updated.term_end = fields["term_end"]
        updated.authorized_copies = fields["authorized_copies"]

        payload = updated.model_dump()

        def mutate(candidate: dict) -> None:
            candidate["drafts"][identifier] = dict(payload)

        self._commit(mutate)
        return self._draft_view(updated)

    @tool
    def discard_license_confirmation_draft(self, draft_id: str) -> dict:
        """Discard an unsent confirmation draft without touching orders or licenses.

        Read-only for order and license evidence; only the local unsent draft is removed. Use
        this after a correction, after an order is cancelled before confirmation, or to abandon
        a stale draft.

        Args:
            draft_id: Draft identifier returned by prepare_license_confirmation.

        Returns:
            An object with draft_id and discarded true, or an error envelope with NOT_FOUND.
        """
        try:
            identifier = _as_str(draft_id, "draft_id")
            if identifier not in self.config.drafts:
                raise Refusal("NOT_FOUND", f"No unsent draft {identifier!r}.", "draft_id")

            def mutate(candidate: dict) -> None:
                candidate["drafts"].pop(identifier, None)

            self._commit(mutate)
            return {"draft_id": identifier, "discarded": True}
        except Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # export
    # ------------------------------------------------------------------
    @tool
    def export_license_confirmation(self, draft_id: str) -> dict:
        """Execute an unsent draft and emit the flat Lumen-to-DLC license-confirmation wire.

        ISSUE allocates a new license_id and writes version 1 ACTIVE against the current
        SUBMITTED order with no other current ACTIVE license for that order. AMEND writes the
        next ACTIVE version and CANCEL writes the next CANCELLED version, both linking the
        replaced version and repeating every field. Any stale draft, inactive reference,
        terminal license or invalid field is refused with no write and no version consumed,
        and the draft is kept; on success the draft is deleted.

        Args:
            draft_id: Draft identifier returned by prepare_license_confirmation.

        Returns:
            The exported wire with license_id, license_version, license_order_id,
            license_order_version, consortium_id, package_code, access_url, term_start,
            term_end, authorized_copies, status and prior_license_version.
        """
        try:
            return self._export_license_confirmation(draft_id)
        except Refusal as refusal:
            return refusal.payload()

    def _export_license_confirmation(self, draft_id) -> dict:
        identifier = _as_str(draft_id, "draft_id")
        draft = self.config.drafts.get(identifier)
        if draft is None:
            raise Refusal("NOT_FOUND", f"No unsent draft {identifier!r}.", "draft_id")
        if self._draft_stale(draft):
            raise Refusal(
                "STALE_DRAFT",
                f"Draft {identifier} no longer matches current evidence; refresh it with "
                "update_license_confirmation_draft or discard and reprepare it.",
                "draft_id",
            )

        exported_at = self._now()

        if draft.intent == "ISSUE":
            order = self._current_order(draft.license_order_id)
            if order is None or order.license_order_version != draft.license_order_version:
                raise Refusal(
                    "STALE_DRAFT",
                    f"Draft {identifier} cites license order version {draft.license_order_version}, but the "
                    f"current version of {draft.license_order_id} is "
                    f"{order.license_order_version if order else 'missing'}; refresh or discard the draft.",
                    "license_order_version",
                )
            if order.status != "SUBMITTED":
                raise Refusal(
                    "ORDER_NOT_CONFIRMABLE",
                    f"License order {order.license_order_id} version {order.license_order_version} is "
                    f"{order.status}; only a current SUBMITTED order can be confirmed.",
                    "status",
                )
            offer = self.config.package_offers.get(order.package_code)
            if offer is None or not offer.active:
                raise Refusal(
                    "PACKAGE_INACTIVE",
                    f"Package {order.package_code!r} is not an active PackageOffer and cannot be confirmed.",
                    "package_code",
                )
            consortium = self.config.consortia.get(order.consortium_id)
            if consortium is None or not consortium.active:
                raise Refusal(
                    "CONSORTIUM_INACTIVE",
                    f"Consortium {order.consortium_id!r} is not active and cannot receive a confirmation.",
                    "consortium_id",
                )
            active_license_id = self._active_license_for_order(order.license_order_id)
            if active_license_id is not None:
                raise Refusal(
                    "ACTIVE_LICENSE_EXISTS",
                    f"License {active_license_id} is already current ACTIVE for order {order.license_order_id}; "
                    "amend or cancel it instead of issuing another grant.",
                    "license_id",
                )
            fields = self._validated_license_fields(
                draft.access_url, draft.term_start, draft.term_end, draft.authorized_copies
            )
            license_id, number = self._next_license_id()
            version = 1
            prior = None
            status = "ACTIVE"
            order_id = order.license_order_id
            order_version = order.license_order_version
            consortium_id = order.consortium_id
            package_code = order.package_code
        else:
            base = self._current_license(draft.license_id or "")
            if (
                base is None
                or draft.base_license_version is None
                or base.license_version != draft.base_license_version
                or base.status != "ACTIVE"
            ):
                raise Refusal(
                    "STALE_DRAFT",
                    f"Draft {identifier} was prepared from license {draft.license_id} version "
                    f"{draft.base_license_version}, which is no longer the current ACTIVE version; "
                    "discard and reprepare the draft.",
                    "license_id",
                )
            if draft.intent == "AMEND" and draft.license_order_version != base.license_order_version:
                order = self._current_order(base.license_order_id)
                if (
                    order is None
                    or order.license_order_version != draft.license_order_version
                    or order.status != "SUBMITTED"
                ):
                    raise Refusal(
                        "STALE_DRAFT",
                        f"Draft {identifier} cites license order version {draft.license_order_version}, which is "
                        f"not the current SUBMITTED version of {base.license_order_id}; refresh or discard the draft.",
                        "license_order_version",
                    )
            fields = self._validated_license_fields(
                draft.access_url, draft.term_start, draft.term_end, draft.authorized_copies
            )
            license_id = base.license_id
            version = base.license_version + 1
            prior = base.license_version
            status = "ACTIVE" if draft.intent == "AMEND" else "CANCELLED"
            order_id = base.license_order_id
            order_version = base.license_order_version if draft.intent == "CANCEL" else draft.license_order_version
            consortium_id = base.consortium_id
            package_code = base.package_code
            number = None

        key = f"{license_id}#v{version}"
        payload = {
            "version_key": key,
            "license_id": license_id,
            "license_version": version,
            "license_order_id": order_id,
            "license_order_version": order_version,
            "consortium_id": consortium_id,
            "package_code": package_code,
            "access_url": fields["access_url"],
            "term_start": fields["term_start"],
            "term_end": fields["term_end"],
            "authorized_copies": fields["authorized_copies"],
            "status": status,
            "prior_license_version": prior,
            "exported_at": exported_at,
            "is_current": True,
        }

        def mutate(candidate: dict) -> None:
            if number is not None:
                candidate["license_seq"] = number
            rows = candidate["licenses"]
            for row in rows.values():
                if row.get("license_id") == license_id:
                    row["is_current"] = False
            rows[key] = dict(payload)
            candidate["drafts"].pop(identifier, None)

        self._commit(mutate)

        return {
            "license_id": license_id,
            "license_version": version,
            "license_order_id": order_id,
            "license_order_version": order_version,
            "consortium_id": consortium_id,
            "package_code": package_code,
            "access_url": fields["access_url"],
            "term_start": fields["term_start"],
            "term_end": fields["term_end"],
            "authorized_copies": fields["authorized_copies"],
            "status": status,
            "prior_license_version": prior,
        }

    # ------------------------------------------------------------------
    # license discovery
    # ------------------------------------------------------------------
    @tool
    def list_licenses(
        self,
        license_order_id: Optional[str] = None,
        consortium_id: Optional[str] = None,
        package_code: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "CANCELLED", "EXPIRED"]] = None,
        in_term: Optional[bool] = None,
    ) -> dict:
        """List the current version of every exported license with derived access indicators.

        Read-only. Only current license versions are returned. in_term means the current status
        is ACTIVE and today's America/Chicago calendar date lies within the inclusive term;
        status is never rewritten. Filters apply to the current version.

        Args:
            license_order_id: Optional current-license source order filter.
            consortium_id: Optional current-license licensee filter.
            package_code: Optional current-license package filter.
            status: Optional current-license status filter: ACTIVE, CANCELLED or EXPIRED.
            in_term: Optional filter; true returns current ACTIVE licenses inside their term, false the complement.

        Returns:
            An object with licenses (rows sorted by license_id) and count; rows expose
            license_id and license_version for follow-up reads.
        """
        try:
            return self._list_licenses(license_order_id, consortium_id, package_code, status, in_term)
        except Refusal as refusal:
            return refusal.payload()

    def _list_licenses(self, license_order_id, consortium_id, package_code, status, in_term) -> dict:
        if license_order_id is not None:
            license_order_id = _as_str(license_order_id, "license_order_id")
        if consortium_id is not None:
            consortium_id = _as_str(consortium_id, "consortium_id")
        if package_code is not None:
            package_code = _as_str(package_code, "package_code")
        if status is not None:
            status = _as_str(status, "status")
            if status not in LICENSE_STATUSES:
                raise Refusal("INVALID_STATUS", "status must be one of ACTIVE, CANCELLED, EXPIRED.", "status")
        if in_term is not None:
            in_term = _as_bool(in_term, "in_term")

        rows: List[dict] = []
        for license_id in sorted({r.license_id for r in self.config.licenses.values()}):
            current = self._current_license(license_id)
            if current is None:
                continue
            if license_order_id is not None and current.license_order_id != license_order_id:
                continue
            if consortium_id is not None and current.consortium_id != consortium_id:
                continue
            if package_code is not None and current.package_code != package_code:
                continue
            if status is not None and current.status != status:
                continue
            view = self._license_row_view(current)
            if in_term is not None and view["in_term"] is not in_term:
                continue
            rows.append(view)
        return {"licenses": rows, "count": len(rows)}

    @tool
    def get_license(self, license_id: str) -> dict:
        """Read one license business ID with every stored version and linked order terms.

        Read-only. Versions are returned in ascending order with the full license wire,
        exported_at and is_current; the derived indicators describe the current version and
        never change stored status. order_terms come from the order version the current
        license cites.

        Args:
            license_id: License business ID returned by export_license_confirmation.

        Returns:
            An object with license_id, current_version, versions, in_term, expired,
            starts_in_future, term_matches_order, order_version_stale, order_terms, or an
            error envelope with NOT_FOUND.
        """
        try:
            identifier = _as_str(license_id, "license_id")
            rows = self._license_versions(identifier)
            if not rows:
                raise Refusal("NOT_FOUND", f"No stored license {identifier!r}.", "license_id")
            current = rows[-1]
            versions = []
            for row in rows:
                view = self._license_wire(row)
                view["exported_at"] = row.exported_at
                view["is_current"] = row.is_current
                versions.append(view)
            flags = self._license_flags(current)
            cited = self.config.license_orders.get(
                f"{current.license_order_id}#v{current.license_order_version}"
            )
            order_terms = None
            if cited is not None:
                order_terms = {
                    "license_order_id": cited.license_order_id,
                    "license_order_version": cited.license_order_version,
                    "title_count": cited.title_count,
                    "annual_fee": cited.annual_fee,
                    "currency": cited.currency,
                    "status": cited.status,
                }
            return {
                "license_id": identifier,
                "current_version": current.license_version,
                "versions": versions,
                "in_term": flags["in_term"],
                "expired": flags["expired"],
                "starts_in_future": flags["starts_in_future"],
                "term_matches_order": flags["term_matches_order"],
                "order_version_stale": flags["order_version_stale"],
                "order_terms": order_terms,
            }
        except Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # reference data
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Read the licensee, package catalogue, status vocabularies, currency and time zone.

        Read-only. The package catalogue supplies draft defaults only; negotiated order values
        remain authoritative for the order and never enter the license wire.

        Returns:
            An object with consortium, package_offers, order_statuses, license_statuses,
            draft_intents, currency and time_zone.
        """
        consortium = self._reference_consortium()
        offers = []
        for package_code in sorted(self.config.package_offers):
            offer = self.config.package_offers[package_code]
            offers.append(
                {
                    "package_code": offer.package_code,
                    "display_name": offer.display_name,
                    "catalogue_title_count": offer.catalogue_title_count,
                    "catalogue_annual_fee": offer.catalogue_annual_fee,
                    "currency": offer.currency,
                    "default_term_start": offer.default_term_start,
                    "default_term_end": offer.default_term_end,
                    "default_authorized_copies": offer.default_authorized_copies,
                    "default_access_url": offer.default_access_url,
                    "active": offer.active,
                }
            )
        return {
            "consortium": None
            if consortium is None
            else {
                "consortium_id": consortium.consortium_id,
                "name": consortium.name,
                "active": consortium.active,
                "currency": consortium.currency,
                "time_zone": consortium.time_zone,
            },
            "package_offers": offers,
            "order_statuses": list(ORDER_STATUSES),
            "license_statuses": list(LICENSE_STATUSES),
            "draft_intents": list(DRAFT_INTENTS),
            "currency": "USD",
            "time_zone": consortium.time_zone if consortium is not None else DEFAULT_TIME_ZONE,
        }


DATABASE_SCHEMA = [
    Consortium,
    PackageOffer,
    LicenseOrderVersion,
    LicenseConfirmationDraft,
    LicenseVersion,
    MainModel,
]

TOOL_CLASS = LumenContent
