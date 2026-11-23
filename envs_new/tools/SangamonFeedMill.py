"""Sangamon Feed Mill receiving desk (MILL-SAN-03), Piatt County, Illinois.

The mill imports versioned elevator lot releases, records mill custody against the
certificate and aflatoxin evidence each release version cites, and exports versioned
ACCEPTED / DOWNGRADED / REJECTED receipt acceptances naming the exact release version.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo as _ZoneInfo

    _CHICAGO = _ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO = None

_OPENING_TIME = "2026-10-05T13:00:00+00:00"

_COMMODITY = "YELLOW_CORN"
_UNIT = "bu"
_DECISIONS = ("ACCEPTED", "DOWNGRADED", "REJECTED")
_REASON_CODES = ("MOISTURE", "AFLATOXIN", "DAMAGE", "WEIGHT_SHORT")
_TRANSPORT_MODES = ("ELEVATOR_TRUCK", "GROWER_TRUCK", "COMMON_CARRIER")
_RELEASE_STATUSES = ("ISSUED", "CORRECTED", "WITHDRAWN")
_DAY_CODES = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


# --------------------------------------------------------------------------- #
# small pure helpers
# --------------------------------------------------------------------------- #
def _dec(value) -> Decimal:
    """Decimal view of a JSON number using its decimal text, never binary drift."""
    return Decimal(str(value))


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _as_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return int(value)
    return None


def _as_float(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            return number
    return None


def _nullish(value) -> bool:
    if value is None:
        return True
    return isinstance(value, str) and value.strip().lower() == "null"


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valid_date(text) -> bool:
    if not isinstance(text, str) or not _DATE_RE.match(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _parse_instant(value):
    """Parse a timezone-aware ISO 8601 instant into an aware UTC datetime."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.tzinfo.utcoffset(parsed) is None:
        return None
    return parsed.astimezone(timezone.utc)


def _utc_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _chicago_local(moment: datetime) -> datetime:
    """America/Chicago wall clock for an aware instant (DST-aware, deterministic)."""
    utc = moment.astimezone(timezone.utc)
    if _CHICAGO is not None:
        try:
            return utc.astimezone(_CHICAGO)
        except Exception:  # pragma: no cover
            pass
    start = datetime.combine(_nth_sunday(utc.year, 3, 2), datetime.min.time(), tzinfo=timezone.utc).replace(hour=8)
    end = datetime.combine(_nth_sunday(utc.year, 11, 1), datetime.min.time(), tzinfo=timezone.utc).replace(hour=7)
    offset_hours = -5 if (start <= utc < end) else -6
    return utc.astimezone(timezone(timedelta(hours=offset_hours)))


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _release_key(release_id: str, version: int) -> str:
    return f"{release_id}#{version}"


def _release_wire(row: "ReceivedLotRelease") -> dict:
    return {
        "release_id": row.release_id,
        "release_version": row.release_version,
        "lot_id": row.lot_id,
        "commodity": row.commodity,
        "bushels": row.bushels,
        "unit": row.unit,
        "moisture_percent": row.moisture_percent,
        "official_certificate_id": row.official_certificate_id,
        "official_certificate_version": row.official_certificate_version,
        "aflatoxin_result_id": row.aflatoxin_result_id,
        "aflatoxin_ppb": row.aflatoxin_ppb,
        "ship_date": row.ship_date,
        "transport_mode": row.transport_mode,
        "status": row.status,
        "predecessor_release_version": row.predecessor_release_version,
    }


def _acceptance_wire(row: "ReceiptAcceptance") -> dict:
    return {
        "acceptance_id": row.acceptance_id,
        "acceptance_version": row.acceptance_version,
        "release_id": row.release_id,
        "release_version": row.release_version,
        "lot_id": row.lot_id,
        "received_bushels": row.received_bushels,
        "unit": row.unit,
        "decision": row.decision,
        "reason_code": row.reason_code,
        "received_at": row.received_at,
        "predecessor_acceptance_version": row.predecessor_acceptance_version,
    }


# --------------------------------------------------------------------------- #
# database schema
# --------------------------------------------------------------------------- #
class MillSite(BaseModel):
    site_id: Literal["MILL-SAN-03"] = Field(
        default="MILL-SAN-03", description="Buyer site identifier, fixed as MILL-SAN-03."
    )
    name: Literal["Sangamon Feed Mill"] = Field(
        default="Sangamon Feed Mill", description="Buyer site name, fixed as Sangamon Feed Mill."
    )
    time_zone: Literal["America/Chicago"] = Field(
        default="America/Chicago",
        description="IANA time zone used for receiving windows and calendar dates, fixed as America/Chicago.",
    )


class MillCornSpec(BaseModel):
    commodity: Literal["YELLOW_CORN"] = Field(
        default="YELLOW_CORN", description="Commodity covered by the spec, fixed as YELLOW_CORN."
    )
    basis_grade: Literal["U.S. NO. 2 YELLOW CORN"] = Field(
        default="U.S. NO. 2 YELLOW CORN",
        description="Reference grade context, fixed as U.S. NO. 2 YELLOW CORN.",
    )
    aflatoxin_max_ppb: float = Field(
        default=20.0,
        ge=0.0,
        description="Advisory maximum aflatoxin in ppb, inclusive; a deviation never forces a decision.",
    )
    moisture_max_percent: float = Field(
        default=15.0,
        ge=0.0,
        le=100.0,
        description="Advisory maximum moisture percent for No. 2 corn, inclusive; a deviation never forces a decision.",
    )
    weight_short_tolerance_percent: float = Field(
        default=0.5,
        ge=0.0,
        le=100.0,
        description="Simulator-local advisory weight-short tolerance in percent; the threshold is released bushels multiplied by (1 - tolerance/100) using unrounded values.",
    )


class ReceivingWindow(BaseModel):
    window_id: str = Field(description="Local receiving-window identifier such as RW-MON-FRI.")
    days_of_week: List[Literal["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]] = Field(
        description="Day abbreviations covered by the row."
    )
    open_time: str = Field(
        pattern=r"^\d{2}:\d{2}$", description="Local opening time HH:MM in America/Chicago."
    )
    close_time: str = Field(
        pattern=r"^\d{2}:\d{2}$", description="Local closing time HH:MM in America/Chicago."
    )
    active_from: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="First local calendar date the window is active, YYYY-MM-DD."
    )
    active_to: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Last local calendar date the window is active, YYYY-MM-DD."
    )
    time_zone: Literal["America/Chicago"] = Field(
        default="America/Chicago", description="IANA time zone of the window, fixed as America/Chicago."
    )


class ReceivedLotRelease(BaseModel):
    release_id: str = Field(description="Elevator-minted release identifier, echoed verbatim.")
    release_version: int = Field(
        ge=1, description="Version number at least 1; the highest received version for a release_id is current."
    )
    lot_id: str = Field(description="Elevator-minted lot identifier, echoed verbatim.")
    commodity: Literal["YELLOW_CORN"] = Field(
        default="YELLOW_CORN", description="Commodity shorthand, fixed as YELLOW_CORN."
    )
    bushels: float = Field(gt=0.0, description="Released quantity in decimal US bushels of 56 lb shelled corn.")
    unit: Literal["bu"] = Field(default="bu", description="Unit literal for bushels, fixed as bu.")
    moisture_percent: float = Field(ge=0.0, le=100.0, description="Released moisture percentage from 0 to 100.")
    official_certificate_id: str = Field(
        description="Official certificate identifier cited by the elevator on this release version."
    )
    official_certificate_version: int = Field(ge=1, description="Exact cited certificate version, at least 1.")
    aflatoxin_result_id: str = Field(
        description="Laboratory aflatoxin result identifier cited by the elevator on this release version."
    )
    aflatoxin_ppb: float = Field(
        ge=0.0, description="Aflatoxin value in ppb carried from the cited evidence; no separate unit key on the wire."
    )
    ship_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$", description="Calendar ship date YYYY-MM-DD in America/Chicago."
    )
    transport_mode: Literal["ELEVATOR_TRUCK", "GROWER_TRUCK", "COMMON_CARRIER"] = Field(
        description="Transport mode named by the elevator on this release version."
    )
    status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"] = Field(
        description="Release status; WITHDRAWN retires the version from new receipts and acceptances."
    )
    predecessor_release_version: Optional[int] = Field(
        default=None, ge=1, description="Version superseded by this one; null only on version 1."
    )
    received_by_mill_at: str = Field(
        description="Local import instant, not on the wire; used to keep a physical receipt from predating the release's arrival."
    )


class InboundReceipt(BaseModel):
    receipt_id: str = Field(description="Mill-minted local receipt identifier in the form RCP-2026-####.")
    release_id: str = Field(description="Release identifier this receipt was recorded against.")
    release_version: int = Field(
        ge=1, description="Exact release version originally received; amendable only before an acceptance exists."
    )
    lot_id: str = Field(description="Lot identifier copied from the received release version.")
    official_certificate_id: str = Field(
        description="Certificate identifier copied from the received release version at receipt time."
    )
    official_certificate_version: int = Field(
        ge=1, description="Certificate version copied from the received release version at receipt time."
    )
    aflatoxin_result_id: str = Field(
        description="Aflatoxin result identifier copied from the received release version at receipt time."
    )
    aflatoxin_ppb: float = Field(
        ge=0.0, description="Aflatoxin ppb value copied from the received release version at receipt time."
    )
    received_bushels: float = Field(
        gt=0.0, description="Measured inbound quantity in decimal US bushels; may exceed the release quantity."
    )
    unit: Literal["bu"] = Field(default="bu", description="Unit literal for received_bushels, fixed as bu.")
    received_at: str = Field(
        description="Timezone-aware instant at which grain entered mill custody; UTC Z is written on readback."
    )
    acceptance_state: Literal["AWAITING_DECISION", "DECIDED"] = Field(
        default="AWAITING_DECISION",
        description="AWAITING_DECISION until an acceptance version exists for the release_id, then DECIDED.",
    )


class ReceiptAcceptance(BaseModel):
    acceptance_id: str = Field(description="Mill-minted acceptance identifier in the form ACC-2026-####, reused across versions.")
    acceptance_version: int = Field(
        ge=1, description="Version number starting at 1 and increasing by one for each later acceptance on the same release_id."
    )
    release_id: str = Field(description="Release identifier whose version this disposition names.")
    release_version: int = Field(ge=1, description="Exact release version authorized by this acceptance version.")
    lot_id: str = Field(description="Lot identifier copied from the named release version.")
    received_bushels: float = Field(gt=0.0, description="Mill received quantity in decimal US bushels.")
    unit: Literal["bu"] = Field(default="bu", description="Unit literal, fixed as bu.")
    decision: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"] = Field(
        description="Mill disposition: ACCEPTED, DOWNGRADED or REJECTED."
    )
    reason_code: Optional[Literal["MOISTURE", "AFLATOXIN", "DAMAGE", "WEIGHT_SHORT"]] = Field(
        default=None, description="Null exactly when decision is ACCEPTED; otherwise the deviation named by the mill."
    )
    received_at: str = Field(
        description="Timezone-aware physical receipt instant; later versions preserve it unless the mill corrects its own record."
    )
    predecessor_acceptance_version: Optional[int] = Field(
        default=None, ge=1, description="Prior acceptance version superseded by this one; null only on version 1."
    )


def _default_windows() -> Dict[str, ReceivingWindow]:
    rows = [
        ReceivingWindow(
            window_id="RW-MON-FRI",
            days_of_week=["MON", "TUE", "WED", "THU", "FRI"],
            open_time="07:00",
            close_time="16:00",
            active_from="2026-09-01",
            active_to="2026-11-30",
        ),
        ReceivingWindow(
            window_id="RW-SAT",
            days_of_week=["SAT"],
            open_time="07:00",
            close_time="12:00",
            active_from="2026-09-01",
            active_to="2026-11-30",
        ),
    ]
    return {row.window_id: row for row in rows}


class SangamonFeedMillState(BaseModel):
    current_time: str = Field(
        default=_OPENING_TIME,
        description="Runtime-owned current instant; every tool stamps and reads 'now' from it and never advances it.",
    )
    site: MillSite = Field(default_factory=MillSite, description="The operator's buyer site row.")
    corn_spec: MillCornSpec = Field(default_factory=MillCornSpec, description="The mill's local corn purchase and receiving spec.")
    receiving_windows: Dict[str, ReceivingWindow] = Field(
        default_factory=_default_windows,
        description="Local receiving windows keyed by window_id, used to flag early or late arrivals.",
    )
    releases: Dict[str, ReceivedLotRelease] = Field(
        default_factory=dict,
        description="Verbatim received release versions keyed '<release_id>#<release_version>'.",
    )
    receipts: Dict[str, InboundReceipt] = Field(
        default_factory=dict, description="Mill custody records keyed by receipt_id."
    )
    acceptances: Dict[str, ReceiptAcceptance] = Field(
        default_factory=dict,
        description="Exported acceptance versions keyed '<acceptance_id>:<acceptance_version>'.",
    )
    receipt_seq: int = Field(
        default=0, ge=0, description="Runtime-owned counter for minting RCP-2026-#### receipt identifiers."
    )
    acceptance_seq: int = Field(
        default=0, ge=0, description="Runtime-owned counter for minting ACC-2026-#### acceptance identifiers."
    )


DATABASE_SCHEMA = [
    MillSite,
    MillCornSpec,
    ReceivingWindow,
    ReceivedLotRelease,
    InboundReceipt,
    ReceiptAcceptance,
    SangamonFeedMillState,
]


AUTHORING_POLICY = {
    "seed": ["/site", "/corn_spec", "/receiving_windows", "/releases", "/receipts", "/acceptances"],
    "advance": ["/releases"],
    "protected": [
        "/current_time",
        "/receipt_seq",
        "/acceptance_seq",
        "/site/site_id",
        "/site/name",
        "/site/time_zone",
    ],
    "collections": {"/receipts": {"key": "receipt_id", "counter": "/receipt_seq"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored Seed/Advance writes (links and copied evidence)."""
    before_releases = before.get("releases") or {}
    after_releases = after.get("releases") or {}
    receipts = after.get("receipts") or {}
    acceptances = after.get("acceptances") or {}
    if not isinstance(after_releases, dict) or not isinstance(receipts, dict) or not isinstance(acceptances, dict):
        raise ValueError("releases, receipts and acceptances must be objects keyed by record id.")

    for key, old in before_releases.items():
        new = after_releases.get(key)
        if new is None:
            raise ValueError(
                f"Release row {key} ({old.get('release_id')} version {old.get('release_version')}) cannot be removed; "
                "keep it and import a later release version instead."
            )
        if new != old:
            raise ValueError(
                f"Release {old.get('release_id')} version {old.get('release_version')} is immutable; "
                "import a later release version instead of editing stored wire values."
            )

    release_index: Dict[str, Dict[int, dict]] = {}
    for row in after_releases.values():
        release_index.setdefault(row.get("release_id"), {})[int(row.get("release_version", 0))] = row

    for row in after_releases.values():
        version = int(row.get("release_version", 0))
        predecessor = row.get("predecessor_release_version")
        if version == 1:
            if predecessor is not None:
                raise ValueError(
                    f"Release {row.get('release_id')} version 1 must have predecessor_release_version null, got {predecessor}."
                )
        elif predecessor is None or not (1 <= int(predecessor) < version):
            raise ValueError(
                f"Release {row.get('release_id')} version {version} must name a predecessor_release_version between 1 and {version - 1}, got {predecessor}."
            )

    seen_release_ids: Dict[str, str] = {}
    for key, receipt in receipts.items():
        if key != receipt.get("receipt_id"):
            raise ValueError(
                f"Receipt stored under key {key} must be keyed by its receipt_id {receipt.get('receipt_id')}."
            )
        versions = release_index.get(receipt.get("release_id"), {})
        if int(receipt.get("release_version", 0)) not in versions:
            raise ValueError(
                f"Receipt {receipt.get('receipt_id')} names release {receipt.get('release_id')} version "
                f"{receipt.get('release_version')}, which is not stored; store that release version first."
            )
        release = versions[int(receipt.get("release_version", 0))]
        for field_name in (
            "lot_id",
            "official_certificate_id",
            "official_certificate_version",
            "aflatoxin_result_id",
            "aflatoxin_ppb",
        ):
            if receipt.get(field_name) != release.get(field_name):
                raise ValueError(
                    f"Receipt {receipt.get('receipt_id')} field {field_name}={receipt.get(field_name)!r} does not match "
                    f"release {release.get('release_id')} version {release.get('release_version')} value "
                    f"{release.get(field_name)!r}; copy the release value."
                )
        if receipt.get("release_id") in seen_release_ids:
            raise ValueError(
                f"Release {receipt.get('release_id')} already has receipt {seen_release_ids[receipt.get('release_id')]}; "
                "a release is received once, later corrections go through a new acceptance version."
            )
        seen_release_ids[receipt.get("release_id")] = receipt.get("receipt_id")

    chains: Dict[str, Dict[int, dict]] = {}
    chain_release: Dict[str, str] = {}
    for acceptance in acceptances.values():
        acceptance_id = acceptance.get("acceptance_id")
        chains.setdefault(acceptance_id, {})[int(acceptance.get("acceptance_version", 0))] = acceptance
        known_release = chain_release.setdefault(acceptance_id, acceptance.get("release_id"))
        if known_release != acceptance.get("release_id"):
            raise ValueError(
                f"Acceptance {acceptance_id} spans release {known_release} and {acceptance.get('release_id')}; "
                "one acceptance_id belongs to one release_id."
            )
        versions = release_index.get(acceptance.get("release_id"), {})
        if int(acceptance.get("release_version", 0)) not in versions:
            raise ValueError(
                f"Acceptance {acceptance_id} version {acceptance.get('acceptance_version')} names release "
                f"{acceptance.get('release_id')} version {acceptance.get('release_version')}, which is not stored."
            )
        release = versions[int(acceptance.get("release_version", 0))]
        if acceptance.get("lot_id") != release.get("lot_id"):
            raise ValueError(
                f"Acceptance {acceptance_id} version {acceptance.get('acceptance_version')} lot_id "
                f"{acceptance.get('lot_id')!r} does not match release lot_id {release.get('lot_id')!r}."
            )
        decision = acceptance.get("decision")
        reason = acceptance.get("reason_code")
        if decision == "ACCEPTED" and reason is not None:
            raise ValueError(
                f"Acceptance {acceptance_id} version {acceptance.get('acceptance_version')} is ACCEPTED, so reason_code must be null, got {reason!r}."
            )
        if decision in ("DOWNGRADED", "REJECTED") and reason not in _REASON_CODES:
            raise ValueError(
                f"Acceptance {acceptance_id} version {acceptance.get('acceptance_version')} is {decision}, so reason_code must be one of "
                f"{', '.join(_REASON_CODES)}, got {reason!r}."
            )

    release_chain_owner: Dict[str, str] = {}
    for acceptance_id, versions in chains.items():
        numbers = sorted(versions)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"Acceptance {acceptance_id} versions must run 1..{len(numbers)} without gaps, got {numbers}."
            )
        owner = chain_release[acceptance_id]
        if owner in release_chain_owner:
            raise ValueError(
                f"Release {owner} has acceptance {release_chain_owner[owner]} and acceptance {acceptance_id}; "
                "one release_id has one acceptance version chain."
            )
        release_chain_owner[owner] = acceptance_id
        for number in numbers:
            predecessor = versions[number].get("predecessor_acceptance_version")
            if number == 1:
                if predecessor is not None:
                    raise ValueError(
                        f"Acceptance {acceptance_id} version 1 must have predecessor_acceptance_version null, got {predecessor}."
                    )
            elif predecessor is None or int(predecessor) != number - 1:
                raise ValueError(
                    f"Acceptance {acceptance_id} version {number} must name predecessor_acceptance_version {number - 1}, got {predecessor}."
                )

    decided_releases = set(release_chain_owner)
    for receipt in receipts.values():
        expected = "DECIDED" if receipt.get("release_id") in decided_releases else "AWAITING_DECISION"
        if receipt.get("acceptance_state") != expected:
            raise ValueError(
                f"Receipt {receipt.get('receipt_id')} acceptance_state must be {expected} for release "
                f"{receipt.get('release_id')}, got {receipt.get('acceptance_state')!r}."
            )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class SangamonFeedMill:
    """Receiving desk of Sangamon Feed Mill (MILL-SAN-03), Piatt County, Illinois."""

    def __init__(self, config: dict):
        self.config = SangamonFeedMillState(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        now = _parse_instant(self.config.current_time)
        if now is None:
            now = _parse_instant(_OPENING_TIME)
        return now

    def _release_versions(self, release_id: str) -> Dict[int, ReceivedLotRelease]:
        found: Dict[int, ReceivedLotRelease] = {}
        for row in self.config.releases.values():
            if row.release_id == release_id:
                found[row.release_version] = row
        return found

    def _current_release(self, release_id: str) -> Optional[ReceivedLotRelease]:
        versions = self._release_versions(release_id)
        if not versions:
            return None
        return versions[max(versions)]

    def _release_row(self, release_id: str, version: int) -> Optional[ReceivedLotRelease]:
        return self._release_versions(release_id).get(version)

    def _receipt_entry(self, receipt_id: str):
        for key, row in self.config.receipts.items():
            if row.receipt_id == receipt_id:
                return key, row
        return None, None

    def _receipt_for_release(self, release_id: str):
        for key, row in self.config.receipts.items():
            if row.release_id == release_id:
                return key, row
        return None, None

    def _acceptance_chain(self, release_id: str) -> List[ReceiptAcceptance]:
        rows = [a for a in self.config.acceptances.values() if a.release_id == release_id]
        return sorted(rows, key=lambda a: (a.acceptance_id, a.acceptance_version))

    def _peek_receipt_id(self):
        seq = max(0, int(self.config.receipt_seq))
        while True:
            seq += 1
            candidate = f"RCP-2026-{seq:04d}"
            if candidate not in self.config.receipts:
                return candidate, seq

    def _peek_acceptance_id(self):
        seq = max(0, int(self.config.acceptance_seq))
        while True:
            seq += 1
            candidate = f"ACC-2026-{seq:04d}"
            if not any(a.acceptance_id == candidate for a in self.config.acceptances.values()):
                return candidate, seq

    def _arrival_window_status(self, received_at: str) -> str:
        moment = _parse_instant(received_at)
        if moment is None:
            return "OUTSIDE_SEASON"
        local = _chicago_local(moment)
        day_code = _DAY_CODES[local.weekday()]
        local_date = local.date().isoformat()
        local_time = local.strftime("%H:%M")
        any_active = False
        for window in sorted(self.config.receiving_windows.values(), key=lambda w: w.window_id):
            if not (window.active_from <= local_date <= window.active_to):
                continue
            any_active = True
            if day_code in window.days_of_week and window.open_time <= local_time <= window.close_time:
                return "WITHIN_WINDOW"
        return "OUTSIDE_WINDOW" if any_active else "OUTSIDE_SEASON"

    def _review(self, row: InboundReceipt) -> dict:
        spec = self.config.corn_spec
        release = self._release_row(row.release_id, row.release_version)
        received = _dec(row.received_bushels)
        if release is None:
            release_bushels = Decimal("0")
            moisture = Decimal("0")
        else:
            release_bushels = _dec(release.bushels)
            moisture = _dec(release.moisture_percent)
        tolerance = _dec(spec.weight_short_tolerance_percent)
        threshold = release_bushels * (Decimal("1") - tolerance / Decimal("100"))
        excess = received - release_bushels
        if excess < 0:
            excess = Decimal("0")
        return {
            "release_bushels": float(release_bushels),
            "moisture_percent": float(moisture),
            "moisture_max_percent": spec.moisture_max_percent,
            "aflatoxin_max_ppb": spec.aflatoxin_max_ppb,
            "weight_short_tolerance_percent": spec.weight_short_tolerance_percent,
            "weight_short_threshold_bu": float(_q2(threshold)),
            "weight_short_flagged": received < threshold,
            "excess_bushels": float(_q2(excess)),
        }

    def _receipt_wire(self, row: InboundReceipt) -> dict:
        return {
            "receipt_id": row.receipt_id,
            "release_id": row.release_id,
            "release_version": row.release_version,
            "lot_id": row.lot_id,
            "official_certificate_id": row.official_certificate_id,
            "official_certificate_version": row.official_certificate_version,
            "aflatoxin_result_id": row.aflatoxin_result_id,
            "aflatoxin_ppb": row.aflatoxin_ppb,
            "received_bushels": row.received_bushels,
            "unit": row.unit,
            "received_at": row.received_at,
            "acceptance_state": row.acceptance_state,
            "arrival_window_status": self._arrival_window_status(row.received_at),
        }

    # -- public tools -------------------------------------------------------
    @tool
    def import_lot_release(
        self,
        release_id: str,
        release_version: int,
        lot_id: str,
        commodity: Literal["YELLOW_CORN"],
        bushels: float,
        unit: Literal["bu"],
        moisture_percent: float,
        official_certificate_id: str,
        official_certificate_version: int,
        aflatoxin_result_id: str,
        aflatoxin_ppb: float,
        ship_date: str,
        transport_mode: Literal["ELEVATOR_TRUCK", "GROWER_TRUCK", "COMMON_CARRIER"],
        status: Literal["ISSUED", "CORRECTED", "WITHDRAWN"],
        predecessor_release_version: Optional[int],
    ) -> dict:
        """Receive one versioned elevator lot_release into the mill's release ledger.

        The payload is stored verbatim and the highest received release_version per
        release_id becomes current. A new release_id must start at version 1 with a null
        predecessor; an existing release_id accepts only its current version plus one,
        naming the current version as predecessor. An exact duplicate, a conflicting
        same-version import, a version gap and any invalid field are refused with no write.
        A WITHDRAWN version is accepted and retires that release version.

        Args:
            release_id: Elevator-minted release identifier; a new release id starts at version 1.
            release_version: Version number at least 1; for a known release_id must be current highest plus 1.
            lot_id: Elevator-minted lot identifier, stored verbatim.
            commodity: Must be YELLOW_CORN.
            bushels: Released quantity in decimal US bushels, greater than zero.
            unit: Must be the literal bu.
            moisture_percent: Released moisture percent from 0 to 100.
            official_certificate_id: Official certificate identifier cited by the elevator, stored verbatim.
            official_certificate_version: Cited certificate version, at least 1.
            aflatoxin_result_id: Aflatoxin result identifier cited by the elevator, stored verbatim.
            aflatoxin_ppb: Cited aflatoxin value in ppb, zero or greater.
            ship_date: Calendar ship date YYYY-MM-DD in America/Chicago.
            transport_mode: One of ELEVATOR_TRUCK, GROWER_TRUCK, COMMON_CARRIER.
            status: One of ISSUED, CORRECTED, WITHDRAWN.
            predecessor_release_version: Version superseded by this one; null only on version 1.

        Returns:
            The stored release with all fifteen wire keys, plus is_current and the local
            received_by_mill_at import instant used to bound receipts.
        """
        for name, value in (
            ("release_id", release_id),
            ("lot_id", lot_id),
            ("official_certificate_id", official_certificate_id),
            ("aflatoxin_result_id", aflatoxin_result_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("invalid_field", f"{name} must be a non-empty string.", name)
        if commodity != _COMMODITY:
            return _error("invalid_commodity", "commodity must be YELLOW_CORN for shelled yellow corn.", "commodity")
        if unit != _UNIT:
            return _error("invalid_unit", "unit must be the literal bu.", "unit")
        if transport_mode not in _TRANSPORT_MODES:
            return _error(
                "invalid_transport_mode",
                "transport_mode must be one of ELEVATOR_TRUCK, GROWER_TRUCK, COMMON_CARRIER.",
                "transport_mode",
            )
        if status not in _RELEASE_STATUSES:
            return _error("invalid_status", "status must be one of ISSUED, CORRECTED, WITHDRAWN.", "status")
        version = _as_int(release_version)
        if version is None or version < 1:
            return _error("invalid_version", "release_version must be an integer of at least 1.", "release_version")
        cert_version = _as_int(official_certificate_version)
        if cert_version is None or cert_version < 1:
            return _error(
                "invalid_certificate_version",
                "official_certificate_version must be an integer of at least 1.",
                "official_certificate_version",
            )
        released_bushels = _as_float(bushels)
        if released_bushels is None or released_bushels <= 0.0:
            return _error("invalid_bushels", "bushels must be a finite number greater than zero.", "bushels")
        moisture = _as_float(moisture_percent)
        if moisture is None or not (0.0 <= moisture <= 100.0):
            return _error("invalid_moisture", "moisture_percent must be a finite number from 0 to 100.", "moisture_percent")
        aflatoxin = _as_float(aflatoxin_ppb)
        if aflatoxin is None or aflatoxin < 0.0:
            return _error("invalid_aflatoxin", "aflatoxin_ppb must be a finite number of zero or greater.", "aflatoxin_ppb")
        if not _valid_date(ship_date):
            return _error("invalid_ship_date", "ship_date must be a real calendar date written YYYY-MM-DD.", "ship_date")
        if _nullish(predecessor_release_version):
            predecessor = None
        else:
            predecessor = _as_int(predecessor_release_version)
            if predecessor is None or predecessor < 1:
                return _error(
                    "invalid_predecessor",
                    "predecessor_release_version must be null or an integer of at least 1.",
                    "predecessor_release_version",
                )

        candidate = {
            "release_id": release_id,
            "release_version": version,
            "lot_id": lot_id,
            "commodity": _COMMODITY,
            "bushels": released_bushels,
            "unit": _UNIT,
            "moisture_percent": moisture,
            "official_certificate_id": official_certificate_id,
            "official_certificate_version": cert_version,
            "aflatoxin_result_id": aflatoxin_result_id,
            "aflatoxin_ppb": aflatoxin,
            "ship_date": ship_date,
            "transport_mode": transport_mode,
            "status": status,
            "predecessor_release_version": predecessor,
        }

        existing = self._release_versions(release_id)
        if not existing:
            if version != 1:
                return _error(
                    "release_version_gap",
                    f"Release {release_id} has no stored version yet, so a first import must be version 1, got {version}.",
                    "release_version",
                )
            if predecessor is not None:
                return _error(
                    "predecessor_mismatch",
                    f"Release {release_id} version 1 must carry predecessor_release_version null, got {predecessor}.",
                    "predecessor_release_version",
                )
        else:
            current_version = max(existing)
            if version in existing:
                stored = _release_wire(existing[version])
                if stored == candidate:
                    return _error(
                        "duplicate_release_version",
                        f"Release {release_id} version {version} is already stored with these exact values.",
                        "release_version",
                    )
                return _error(
                    "conflicting_release_version",
                    f"Release {release_id} version {version} is already stored with different values; "
                    f"import version {current_version + 1} naming {current_version} as predecessor instead.",
                    "release_version",
                )
            if version != current_version + 1:
                return _error(
                    "release_version_gap",
                    f"Release {release_id} current version is {current_version}, so the next accepted version is "
                    f"{current_version + 1}, got {version}.",
                    "release_version",
                )
            if predecessor != current_version:
                return _error(
                    "predecessor_mismatch",
                    f"Release {release_id} version {version} must name predecessor_release_version {current_version}, "
                    f"got {predecessor}.",
                    "predecessor_release_version",
                )

        row = ReceivedLotRelease(
            **candidate,
            received_by_mill_at=_utc_z(self._now()),
        )
        key = _release_key(release_id, version)
        suffix = 1
        while key in self.config.releases:
            suffix += 1
            key = f"{_release_key(release_id, version)}~{suffix}"
        self.config.releases[key] = row
        return {
            "release": _release_wire(row),
            "is_current": True,
            "received_by_mill_at": row.received_by_mill_at,
        }

    @tool
    def list_received_lot_releases(
        self,
        release_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        status: Optional[Literal["ISSUED", "CORRECTED", "WITHDRAWN"]] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read stored elevator release versions with every wire value and currentness.

        Pure read. current_only true returns only the highest received version per
        release_id; false returns every stored version. Rows are ordered by release_id and
        then release_version ascending.

        Args:
            release_id: Optional release identifier filter.
            lot_id: Optional lot identifier filter.
            status: Optional status filter, one of ISSUED, CORRECTED, WITHDRAWN.
            current_only: If true, return only the highest received version per release_id; default true.
            limit: Maximum rows to return, default 50 and never more than 200.
            offset: Rows to skip before returning results, default 0.

        Returns:
            A releases list of rows carrying all fifteen wire keys plus is_current and
            received_by_mill_at, and total counting every matching row before pagination.
        """
        if release_id is not None and not isinstance(release_id, str):
            return _error("invalid_filter", "release_id must be a string when supplied.", "release_id")
        if lot_id is not None and not isinstance(lot_id, str):
            return _error("invalid_filter", "lot_id must be a string when supplied.", "lot_id")
        if status is not None and status not in _RELEASE_STATUSES:
            return _error("invalid_filter", "status must be one of ISSUED, CORRECTED, WITHDRAWN.", "status")
        if not isinstance(current_only, bool):
            return _error("invalid_filter", "current_only must be a boolean.", "current_only")
        page_limit = _as_int(limit)
        if page_limit is None or page_limit < 1 or page_limit > 200:
            return _error("invalid_limit", "limit must be an integer between 1 and 200.", "limit")
        page_offset = _as_int(offset)
        if page_offset is None or page_offset < 0:
            return _error("invalid_offset", "offset must be an integer of zero or greater.", "offset")

        rows = sorted(self.config.releases.values(), key=lambda r: (r.release_id, r.release_version))
        current_map: Dict[str, int] = {}
        for row in rows:
            if row.release_version > current_map.get(row.release_id, 0):
                current_map[row.release_id] = row.release_version

        selected = []
        for row in rows:
            if release_id is not None and row.release_id != release_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if status is not None and row.status != status:
                continue
            if current_only and row.release_version != current_map[row.release_id]:
                continue
            selected.append(row)

        page = selected[page_offset: page_offset + page_limit]
        payload = []
        for row in page:
            item = _release_wire(row)
            item["is_current"] = row.release_version == current_map[row.release_id]
            item["received_by_mill_at"] = row.received_by_mill_at
            payload.append(item)
        return {"releases": payload, "total": len(selected)}

    @tool
    def record_inbound_receipt(
        self,
        release_id: str,
        release_version: int,
        received_bushels: float,
        received_at: str,
    ) -> dict:
        """Record mill custody of a released lot against one current release version.

        The release_id and release_version must name the current version of that release
        and its status must be ISSUED or CORRECTED (a WITHDRAWN current version blocks
        receipt). Only one receipt exists per release_id. received_at must be an aware ISO
        8601 instant no earlier than that release version's arrival at the mill and no
        later than the mill's current_time; out-of-window arrivals and quantities above the
        released bushels are recorded and flagged, never refused. No state is written on
        refusal.

        Args:
            release_id: Release identifier to receive; discover through list_received_lot_releases.
            release_version: Exact current release version to bind; discover through list_received_lot_releases.
            received_bushels: Measured inbound quantity in decimal US bushels, greater than zero.
            received_at: Timezone-aware instant at which grain entered mill custody.

        Returns:
            The receipt with the release's lot, certificate and aflatoxin evidence copied in,
            acceptance_state AWAITING_DECISION and arrival_window_status.
        """
        if not isinstance(release_id, str) or not release_id.strip():
            return _error("invalid_field", "release_id must be a non-empty string.", "release_id")
        version = _as_int(release_version)
        if version is None or version < 1:
            return _error("invalid_version", "release_version must be an integer of at least 1.", "release_version")
        measured = _as_float(received_bushels)
        if measured is None or measured <= 0.0:
            return _error(
                "invalid_received_bushels",
                "received_bushels must be a finite number greater than zero.",
                "received_bushels",
            )
        instant = _parse_instant(received_at)
        if instant is None:
            return _error(
                "invalid_received_at",
                "received_at must be a timezone-aware ISO 8601 instant such as 2026-10-09T18:40:00Z.",
                "received_at",
            )
        current = self._current_release(release_id)
        if current is None:
            return _error(
                "release_not_found",
                f"Release {release_id} has not been imported; import it with import_lot_release first.",
                "release_id",
            )
        if version != current.release_version:
            return _error(
                "release_version_not_current",
                f"Release {release_id} current version is {current.release_version}, got {version}; "
                "record the receipt against the current version.",
                "release_version",
            )
        if current.status == "WITHDRAWN":
            return _error(
                "release_withdrawn",
                f"Release {release_id} version {current.release_version} is WITHDRAWN and cannot be received; "
                "import the elevator's later replacement version first.",
                "release_id",
            )
        existing_key, existing = self._receipt_for_release(release_id)
        if existing is not None:
            return _error(
                "receipt_exists",
                f"Release {release_id} already has receipt {existing.receipt_id}; amend it with amend_inbound_receipt "
                "before any acceptance exists, otherwise export a new acceptance version.",
                "release_id",
            )
        arrived = _parse_instant(current.received_by_mill_at)
        if arrived is not None and instant < arrived:
            return _error(
                "received_at_before_release_import",
                f"received_at {_utc_z(instant)} is earlier than release {release_id} version "
                f"{current.release_version} arrival at the mill {current.received_by_mill_at}; "
                "the mill cannot receive a release it has not been sent.",
                "received_at",
            )
        now = self._now()
        if instant > now:
            return _error(
                "received_at_after_current_time",
                f"received_at {_utc_z(instant)} is later than the mill's current_time {_utc_z(now)}.",
                "received_at",
            )

        receipt_id, seq = self._peek_receipt_id()
        row = InboundReceipt(
            receipt_id=receipt_id,
            release_id=release_id,
            release_version=current.release_version,
            lot_id=current.lot_id,
            official_certificate_id=current.official_certificate_id,
            official_certificate_version=current.official_certificate_version,
            aflatoxin_result_id=current.aflatoxin_result_id,
            aflatoxin_ppb=current.aflatoxin_ppb,
            received_bushels=measured,
            unit=_UNIT,
            received_at=_utc_z(instant),
            acceptance_state="AWAITING_DECISION",
        )
        self.config.receipts[receipt_id] = row
        self.config.receipt_seq = seq
        return self._receipt_wire(row)

    @tool
    def amend_inbound_receipt(
        self,
        receipt_id: str,
        release_id: Optional[str] = None,
        release_version: Optional[int] = None,
        received_bushels: Optional[float] = None,
        received_at: Optional[str] = None,
    ) -> dict:
        """Correct an inbound receipt while it is still awaiting a decision.

        Allowed only while no acceptance version exists for the receipt's release_id. At
        least one change must be supplied. A binding change needs release_id and
        release_version together, must name the current version of that release with status
        ISSUED or CORRECTED, and no other receipt may already exist for that release. On a
        binding change the lot, certificate and aflatoxin evidence are re-copied from the
        new release version. Once an acceptance exists the tool refuses and the correction
        path becomes a new acceptance version.

        Args:
            receipt_id: Receipt identifier to amend; discover through list_inbound_receipts.
            release_id: Optional replacement release identifier; supply with release_version.
            release_version: Optional replacement release version; supply with release_id.
            received_bushels: Optional corrected measured quantity in decimal US bushels, greater than zero.
            received_at: Optional corrected timezone-aware receipt instant.

        Returns:
            The updated receipt with its release evidence, acceptance_state and the recomputed
            arrival_window_status.
        """
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return _error("invalid_field", "receipt_id must be a non-empty string.", "receipt_id")
        key, receipt = self._receipt_entry(receipt_id)
        if receipt is None:
            return _error(
                "receipt_not_found",
                f"Receipt {receipt_id} does not exist; discover receipts with list_inbound_receipts.",
                "receipt_id",
            )
        if receipt.acceptance_state != "AWAITING_DECISION" or self._acceptance_chain(receipt.release_id):
            return _error(
                "receipt_decided",
                f"Receipt {receipt_id} already has an acceptance version for release {receipt.release_id}; "
                "export a new acceptance version with export_receipt_acceptance instead of editing the receipt.",
                "receipt_id",
            )
        wants_binding = release_id is not None or release_version is not None
        if not wants_binding and received_bushels is None and received_at is None:
            return _error(
                "nothing_to_change",
                "Supply release_id and release_version together, received_bushels, or received_at to amend the receipt.",
                None,
            )
        if wants_binding and (release_id is None or release_version is None):
            return _error(
                "incomplete_binding",
                "release_id and release_version must be supplied together to change the receipt binding.",
                "release_version" if release_version is None else "release_id",
            )

        target_release = self._release_row(receipt.release_id, receipt.release_version)
        if wants_binding:
            if not isinstance(release_id, str) or not release_id.strip():
                return _error("invalid_field", "release_id must be a non-empty string.", "release_id")
            version = _as_int(release_version)
            if version is None or version < 1:
                return _error("invalid_version", "release_version must be an integer of at least 1.", "release_version")
            current = self._current_release(release_id)
            if current is None:
                return _error(
                    "release_not_found",
                    f"Release {release_id} has not been imported; import it with import_lot_release first.",
                    "release_id",
                )
            if version != current.release_version:
                return _error(
                    "release_version_not_current",
                    f"Release {release_id} current version is {current.release_version}, got {version}.",
                    "release_version",
                )
            if current.status == "WITHDRAWN":
                return _error(
                    "release_withdrawn",
                    f"Release {release_id} version {current.release_version} is WITHDRAWN and cannot back a receipt.",
                    "release_id",
                )
            other_key, other = self._receipt_for_release(release_id)
            if other is not None and other.receipt_id != receipt_id:
                return _error(
                    "receipt_exists",
                    f"Release {release_id} already has receipt {other.receipt_id}; one receipt exists per release.",
                    "release_id",
                )
            if self._acceptance_chain(release_id):
                return _error(
                    "receipt_decided",
                    f"Release {release_id} already has an exported acceptance version, so a receipt cannot be bound to it; "
                    "export a new acceptance version instead.",
                    "release_id",
                )
            target_release = current

        updates: Dict[str, object] = {}
        if target_release is None:
            return _error(
                "release_not_found",
                f"Receipt {receipt_id} names release {receipt.release_id} version {receipt.release_version}, which is not stored.",
                "release_id",
            )
        if wants_binding:
            updates.update(
                {
                    "release_id": target_release.release_id,
                    "release_version": target_release.release_version,
                    "lot_id": target_release.lot_id,
                    "official_certificate_id": target_release.official_certificate_id,
                    "official_certificate_version": target_release.official_certificate_version,
                    "aflatoxin_result_id": target_release.aflatoxin_result_id,
                    "aflatoxin_ppb": target_release.aflatoxin_ppb,
                }
            )
        if received_bushels is not None:
            measured = _as_float(received_bushels)
            if measured is None or measured <= 0.0:
                return _error(
                    "invalid_received_bushels",
                    "received_bushels must be a finite number greater than zero.",
                    "received_bushels",
                )
            updates["received_bushels"] = measured
        final_instant = _parse_instant(receipt.received_at)
        if received_at is not None:
            final_instant = _parse_instant(received_at)
            if final_instant is None:
                return _error(
                    "invalid_received_at",
                    "received_at must be a timezone-aware ISO 8601 instant such as 2026-10-09T18:40:00Z.",
                    "received_at",
                )
            updates["received_at"] = _utc_z(final_instant)
        arrived = _parse_instant(target_release.received_by_mill_at)
        if final_instant is not None and arrived is not None and final_instant < arrived:
            return _error(
                "received_at_before_release_import",
                f"received_at {_utc_z(final_instant)} is earlier than release {target_release.release_id} version "
                f"{target_release.release_version} arrival at the mill {target_release.received_by_mill_at}; "
                f"supply received_at on or after {target_release.received_by_mill_at}.",
                "received_at",
            )
        now = self._now()
        if final_instant is not None and final_instant > now:
            return _error(
                "received_at_after_current_time",
                f"received_at {_utc_z(final_instant)} is later than the mill's current_time {_utc_z(now)}.",
                "received_at",
            )

        updated = InboundReceipt.model_validate({**receipt.model_dump(), **updates})
        self.config.receipts[key] = updated
        return self._receipt_wire(updated)

    @tool
    def export_receipt_acceptance(
        self,
        release_id: str,
        release_version: int,
        received_bushels: float,
        decision: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"],
        reason_code: Optional[Literal["MOISTURE", "AFLATOXIN", "DAMAGE", "WEIGHT_SHORT"]],
        received_at: str,
    ) -> dict:
        """Export one versioned receipt_acceptance naming the exact release version decided.

        The release_version must be the current version of that release with status ISSUED
        or CORRECTED, and an inbound receipt must exist for the release_id. The first
        acceptance must repeat the receipt's release_version, received_bushels and
        received_at exactly; later versions reuse the acceptance_id, supersede by version
        and may carry a corrected quantity or receipt instant. reason_code must be null
        exactly when decision is ACCEPTED. The mill corn spec is advisory only and never
        forces or forbids a decision. Nothing is written on refusal.

        Args:
            release_id: Release identifier whose current version is being decided; discover through list_received_lot_releases.
            release_version: Exact current release version named by this acceptance.
            received_bushels: Mill received quantity in decimal US bushels, greater than zero.
            decision: One of ACCEPTED, DOWNGRADED, REJECTED.
            reason_code: Null when ACCEPTED; otherwise one of MOISTURE, AFLATOXIN, DAMAGE, WEIGHT_SHORT.
            received_at: Timezone-aware physical receipt instant in UTC; write it as 2026-10-09T18:40:00Z.

        Returns:
            The exported acceptance with its eleven wire keys: acceptance_id, acceptance_version,
            release ids, lot_id, received_bushels, unit, decision, reason_code, received_at and
            predecessor_acceptance_version.
        """
        if not isinstance(release_id, str) or not release_id.strip():
            return _error("invalid_field", "release_id must be a non-empty string.", "release_id")
        version = _as_int(release_version)
        if version is None or version < 1:
            return _error("invalid_version", "release_version must be an integer of at least 1.", "release_version")
        if decision not in _DECISIONS:
            return _error("invalid_decision", "decision must be one of ACCEPTED, DOWNGRADED, REJECTED.", "decision")
        if _nullish(reason_code):
            reason = None
        elif isinstance(reason_code, str) and reason_code in _REASON_CODES:
            reason = reason_code
        else:
            return _error(
                "invalid_reason_code",
                "reason_code must be null or one of MOISTURE, AFLATOXIN, DAMAGE, WEIGHT_SHORT.",
                "reason_code",
            )
        if decision == "ACCEPTED" and reason is not None:
            return _error(
                "reason_code_not_allowed",
                f"decision ACCEPTED requires reason_code null, got {reason}; use DOWNGRADED or REJECTED to name a deviation.",
                "reason_code",
            )
        if decision != "ACCEPTED" and reason is None:
            return _error(
                "reason_code_required",
                f"decision {decision} requires reason_code to be one of MOISTURE, AFLATOXIN, DAMAGE, WEIGHT_SHORT.",
                "reason_code",
            )
        measured = _as_float(received_bushels)
        if measured is None or measured <= 0.0:
            return _error(
                "invalid_received_bushels",
                "received_bushels must be a finite number greater than zero.",
                "received_bushels",
            )
        instant = _parse_instant(received_at)
        if instant is None:
            return _error(
                "invalid_received_at",
                "received_at must be a timezone-aware ISO 8601 instant such as 2026-10-09T18:40:00Z.",
                "received_at",
            )
        current_release = self._current_release(release_id)
        if current_release is None:
            return _error(
                "release_not_found",
                f"Release {release_id} has not been imported; import it with import_lot_release first.",
                "release_id",
            )
        if version != current_release.release_version:
            return _error(
                "release_version_not_current",
                f"Release {release_id} current version is {current_release.release_version}, got {version}; "
                "an acceptance names the current release version.",
                "release_version",
            )
        if current_release.status == "WITHDRAWN":
            return _error(
                "release_withdrawn",
                f"Release {release_id} version {current_release.release_version} is WITHDRAWN; no new acceptance may cite it. "
                "Import the elevator's later replacement version first.",
                "release_id",
            )
        receipt_key, receipt = self._receipt_for_release(release_id)
        if receipt is None:
            return _error(
                "receipt_required",
                f"Release {release_id} has no inbound receipt; record mill custody with record_inbound_receipt first.",
                "release_id",
            )
        now = self._now()
        if instant > now:
            return _error(
                "received_at_after_current_time",
                f"received_at {_utc_z(instant)} is later than the mill's current_time {_utc_z(now)}.",
                "received_at",
            )
        bound_release = self._release_row(receipt.release_id, receipt.release_version)
        if bound_release is not None:
            arrived = _parse_instant(bound_release.received_by_mill_at)
            if arrived is not None and instant < arrived:
                return _error(
                    "received_at_before_release_import",
                    f"received_at {_utc_z(instant)} is earlier than the receipt's release {bound_release.release_id} "
                    f"version {bound_release.release_version} arrival at the mill {bound_release.received_by_mill_at}.",
                    "received_at",
                )

        chain = self._acceptance_chain(release_id)
        if not chain:
            if receipt.release_version != version:
                return _error(
                    "receipt_mismatch",
                    f"The receipt for release {release_id} is bound to version {receipt.release_version}; the first "
                    f"acceptance must name release_version {receipt.release_version}.",
                    "release_version",
                )
            if _dec(receipt.received_bushels) != _dec(measured):
                return _error(
                    "receipt_mismatch",
                    f"The first acceptance must repeat the receipt's received_bushels {receipt.received_bushels}, "
                    "or amend the receipt first.",
                    "received_bushels",
                )
            if _parse_instant(receipt.received_at) != instant:
                return _error(
                    "receipt_mismatch",
                    f"The first acceptance must repeat the receipt's received_at {receipt.received_at} instant, "
                    "or amend the receipt first.",
                    "received_at",
                )
            acceptance_id, seq = self._peek_acceptance_id()
            next_version = 1
            predecessor = None
        else:
            latest = max(chain, key=lambda a: a.acceptance_version)
            acceptance_id = latest.acceptance_id
            next_version = latest.acceptance_version + 1
            predecessor = latest.acceptance_version
            seq = None
            if (
                latest.release_version == version
                and _dec(latest.received_bushels) == _dec(measured)
                and latest.decision == decision
                and latest.reason_code == reason
                and _parse_instant(latest.received_at) == instant
            ):
                return _error(
                    "duplicate_acceptance_version",
                    f"Acceptance {acceptance_id} version {latest.acceptance_version} already carries this exact disposition; "
                    "change the decision, received_bushels, release_version or received_at to export a new version.",
                    None,
                )

        row = ReceiptAcceptance(
            acceptance_id=acceptance_id,
            acceptance_version=next_version,
            release_id=release_id,
            release_version=version,
            lot_id=current_release.lot_id,
            received_bushels=measured,
            unit=_UNIT,
            decision=decision,
            reason_code=reason,
            received_at=_utc_z(instant),
            predecessor_acceptance_version=predecessor,
        )
        key = f"{acceptance_id}:{next_version}"
        suffix = 1
        while key in self.config.acceptances:
            suffix += 1
            key = f"{acceptance_id}:{next_version}~{suffix}"
        self.config.acceptances[key] = row
        if seq is not None:
            self.config.acceptance_seq = seq
        if receipt.acceptance_state != "DECIDED":
            self.config.receipts[receipt_key] = InboundReceipt.model_validate(
                {**receipt.model_dump(), "acceptance_state": "DECIDED"}
            )
        return _acceptance_wire(row)

    @tool
    def list_inbound_receipts(
        self,
        receipt_id: Optional[str] = None,
        release_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        acceptance_state: Optional[Literal["AWAITING_DECISION", "DECIDED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read mill custody records with advisory spec review and arrival-window status.

        Pure read. Each row repeats the receipt's release evidence and adds
        arrival_window_status computed against the mill receiving windows in
        America/Chicago, plus a review object built from the bound release version and the
        mill corn spec: release_bushels, moisture_percent, the advisory maxima,
        weight_short_threshold_bu (release bushels times 0.995, unrounded comparison, shown
        to two decimals), weight_short_flagged and excess_bushels. The review never gates
        an export. Rows are ordered by receipt_id.

        Args:
            receipt_id: Optional local receipt identifier filter.
            release_id: Optional release identifier filter.
            lot_id: Optional lot identifier filter.
            acceptance_state: Optional filter, one of AWAITING_DECISION, DECIDED.
            limit: Maximum rows to return, default 50 and never more than 200.
            offset: Rows to skip before returning results, default 0.

        Returns:
            A receipts list ordered by receipt_id, each with its evidence, arrival_window_status
            and advisory review object, and total counting matches before pagination.
        """
        for name, value in (("receipt_id", receipt_id), ("release_id", release_id), ("lot_id", lot_id)):
            if value is not None and not isinstance(value, str):
                return _error("invalid_filter", f"{name} must be a string when supplied.", name)
        if acceptance_state is not None and acceptance_state not in ("AWAITING_DECISION", "DECIDED"):
            return _error(
                "invalid_filter",
                "acceptance_state must be AWAITING_DECISION or DECIDED.",
                "acceptance_state",
            )
        page_limit = _as_int(limit)
        if page_limit is None or page_limit < 1 or page_limit > 200:
            return _error("invalid_limit", "limit must be an integer between 1 and 200.", "limit")
        page_offset = _as_int(offset)
        if page_offset is None or page_offset < 0:
            return _error("invalid_offset", "offset must be an integer of zero or greater.", "offset")

        rows = sorted(self.config.receipts.values(), key=lambda r: r.receipt_id)
        selected = []
        for row in rows:
            if receipt_id is not None and row.receipt_id != receipt_id:
                continue
            if release_id is not None and row.release_id != release_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if acceptance_state is not None and row.acceptance_state != acceptance_state:
                continue
            selected.append(row)
        page = selected[page_offset: page_offset + page_limit]
        payload = []
        for row in page:
            item = self._receipt_wire(row)
            item["review"] = self._review(row)
            payload.append(item)
        return {"receipts": payload, "total": len(selected)}

    @tool
    def list_receipt_acceptances(
        self,
        release_id: Optional[str] = None,
        lot_id: Optional[str] = None,
        decision: Optional[Literal["ACCEPTED", "DOWNGRADED", "REJECTED"]] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read exported acceptance versions with currentness against the release ledger.

        Pure read. current_only true returns only the highest acceptance_version per
        acceptance_id; false returns every version. is_current marks the highest version of
        its acceptance_id and release_is_current marks whether the named release_version is
        still the current version of its release_id, so a stale acceptance is visible. Rows
        are ordered by acceptance_id then acceptance_version ascending.

        Args:
            release_id: Optional release identifier filter.
            lot_id: Optional lot identifier filter.
            decision: Optional filter, one of ACCEPTED, DOWNGRADED, REJECTED.
            current_only: If true, return only the highest acceptance_version per acceptance_id; default true.
            limit: Maximum rows to return, default 50 and never more than 200.
            offset: Rows to skip before returning results, default 0.

        Returns:
            An acceptances list of rows carrying all eleven wire keys plus is_current and
            release_is_current, and total counting matches before pagination.
        """
        for name, value in (("release_id", release_id), ("lot_id", lot_id)):
            if value is not None and not isinstance(value, str):
                return _error("invalid_filter", f"{name} must be a string when supplied.", name)
        if decision is not None and decision not in _DECISIONS:
            return _error("invalid_filter", "decision must be one of ACCEPTED, DOWNGRADED, REJECTED.", "decision")
        if not isinstance(current_only, bool):
            return _error("invalid_filter", "current_only must be a boolean.", "current_only")
        page_limit = _as_int(limit)
        if page_limit is None or page_limit < 1 or page_limit > 200:
            return _error("invalid_limit", "limit must be an integer between 1 and 200.", "limit")
        page_offset = _as_int(offset)
        if page_offset is None or page_offset < 0:
            return _error("invalid_offset", "offset must be an integer of zero or greater.", "offset")

        rows = sorted(self.config.acceptances.values(), key=lambda a: (a.acceptance_id, a.acceptance_version))
        top_map: Dict[str, int] = {}
        for row in rows:
            if row.acceptance_version > top_map.get(row.acceptance_id, 0):
                top_map[row.acceptance_id] = row.acceptance_version
        current_release_map: Dict[str, int] = {}
        for row in self.config.releases.values():
            if row.release_version > current_release_map.get(row.release_id, 0):
                current_release_map[row.release_id] = row.release_version

        selected = []
        for row in rows:
            if release_id is not None and row.release_id != release_id:
                continue
            if lot_id is not None and row.lot_id != lot_id:
                continue
            if decision is not None and row.decision != decision:
                continue
            if current_only and row.acceptance_version != top_map[row.acceptance_id]:
                continue
            selected.append(row)
        page = selected[page_offset: page_offset + page_limit]
        payload = []
        for row in page:
            item = _acceptance_wire(row)
            item["is_current"] = row.acceptance_version == top_map[row.acceptance_id]
            item["release_is_current"] = current_release_map.get(row.release_id) == row.release_version
            payload.append(item)
        return {"acceptances": payload, "total": len(selected)}

    @tool
    def get_receiving_reference(self) -> dict:
        """Read the mill site, corn spec, receiving windows and closed disposition vocabularies.

        Pure read. The mill corn spec is advisory: aflatoxin at or below 20 ppb and moisture
        at or below 15.0 percent are the mill's supplied local spec, the 0.5 percent
        weight-short tolerance and the two harvest receiving windows are simulator-local
        reference choices, and weight-short compares received bushels against release
        bushels times 0.995 using unrounded values. None of these values gates an export.

        Returns:
            Site, corn_spec, receiving_windows ordered by window_id, plus the closed
            reason_codes, decisions and transport_modes lists.
        """
        site = self.config.site
        spec = self.config.corn_spec
        windows = sorted(self.config.receiving_windows.values(), key=lambda w: w.window_id)
        return {
            "site": {"site_id": site.site_id, "name": site.name, "time_zone": site.time_zone},
            "corn_spec": {
                "commodity": spec.commodity,
                "basis_grade": spec.basis_grade,
                "aflatoxin_max_ppb": spec.aflatoxin_max_ppb,
                "moisture_max_percent": spec.moisture_max_percent,
                "weight_short_tolerance_percent": spec.weight_short_tolerance_percent,
            },
            "receiving_windows": [
                {
                    "window_id": window.window_id,
                    "days_of_week": list(window.days_of_week),
                    "open_time": window.open_time,
                    "close_time": window.close_time,
                    "active_from": window.active_from,
                    "active_to": window.active_to,
                    "time_zone": window.time_zone,
                }
                for window in windows
            ],
            "reason_codes": list(_REASON_CODES),
            "decisions": list(_DECISIONS),
            "transport_modes": list(_TRANSPORT_MODES),
        }


TOOL_CLASS = SangamonFeedMill
