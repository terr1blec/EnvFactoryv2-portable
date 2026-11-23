"""DelmarvaPoultryInspection — USDA FSIS in-plant inspection desk at Broadkill Processing (P-0142).

The desk receives the plant's versioned lot presentations, records local ante-mortem and
post-mortem tally evidence, and issues versioned PASS / RETAIN / CONDEMN / VOID dispositions
naming the exact presented lot version. The desk takes no custody, releases no product and
sets no production schedule.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # tzdata may be absent in a minimal runtime
    from zoneinfo import ZoneInfo

    _EASTERN_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN_ZONE = None

REFERENCE_TYPES = ("ESTABLISHMENT", "INSPECTOR", "CONDEMNATION_REASON", "SHARED_FLOCK")
RESULT_CODES = ("PASS", "RETAIN", "CONDEMN")
PRESENTATION_STATUSES = ("PRESENTED", "WITHDRAWN")
DISPOSITION_OPERATIONS = ("ISSUE", "CORRECT", "RESOLVE_RETAIN", "VOID")

CondemnationCode = Literal[
    "SEPTICEMIA",
    "AIRSACCULITIS",
    "CADAVER",
    "CONTAMINATION",
    "OVERSCALD",
    "BRUISE",
    "TUMOR",
    "SYNOVITIS",
    "ASCITES",
    "OTHER",
]

CONDEMNATION_CODES = (
    "SEPTICEMIA",
    "AIRSACCULITIS",
    "CADAVER",
    "CONTAMINATION",
    "OVERSCALD",
    "BRUISE",
    "TUMOR",
    "SYNOVITIS",
    "ASCITES",
    "OTHER",
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# refusals and small validators
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal that leaves the complete state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        body = {"success": False, "code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return body


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _as_str(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_PARAMETER", f"{field} must be a non-empty string", field)
    return value


def _as_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_PARAMETER", f"{field} must be a string", field)
    return value


def _as_int(value, field: str) -> int:
    if not _is_int(value):
        raise _Refusal("INVALID_PARAMETER", f"{field} must be an integer", field)
    return value


def _as_number(value, field: str) -> float:
    if not _is_number(value):
        raise _Refusal("INVALID_PARAMETER", f"{field} must be a finite number", field)
    return float(value)


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_PARAMETER", f"{field} must be a boolean", field)
    return value


def _as_choice(value, field: str, allowed, code: str = "INVALID_PARAMETER") -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(code, f"{field} must be one of {', '.join(allowed)}", field)
    return value


def _parse_date_value(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD format", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} must be a real calendar date in YYYY-MM-DD format", field)


def _parse_instant_value(value, field: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_INSTANT", f"{field} must be a timezone-aware ISO 8601 instant", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_INSTANT", f"{field} must be a timezone-aware ISO 8601 instant", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal("INVALID_INSTANT", f"{field} must include a timezone offset", field)
    return parsed


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _eastern(dt: datetime) -> datetime:
    """Convert an aware instant to America/New_York civil time."""
    utc = dt.astimezone(timezone.utc)
    if _EASTERN_ZONE is not None:
        return utc.astimezone(_EASTERN_ZONE)
    year = utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=7)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=6)
    offset = timedelta(hours=-4) if dst_start <= utc < dst_end else timedelta(hours=-5)
    return utc.astimezone(timezone(offset))


def _datestamp(value: date) -> str:
    return f"{value.year:04d}-{value.month:02d}{value.day:02d}"


def _next_serial_id(prefix: str, datestamp: str, taken: List[str]) -> str:
    pattern = re.compile("^" + re.escape(prefix) + re.escape(datestamp) + r"-(\d+)$")
    highest = 0
    for ident in taken:
        match = pattern.match(ident)
        if match:
            highest = max(highest, int(match.group(1)))
    candidate = highest + 1
    while f"{prefix}{datestamp}-{candidate:02d}" in taken:
        candidate += 1
    return f"{prefix}{datestamp}-{candidate:02d}"


def _key(ident: str, version: int) -> str:
    return f"{ident}@{version}"


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class Establishment(BaseModel):
    """Reference row binding the desk to Broadkill Processing P-0142."""

    establishment_number: str = Field(description="Official establishment number; P-0142.")
    name: str = Field(description="Establishment name.")
    complex_id: str = Field(description="Complex identifier; NTK-04.")
    poultry_class_code: str = Field(description="Poultry class code carried on the lot tally sheet; 01 for young chickens.")
    poultry_class_name: str = Field(description="Poultry class name.")
    inspection_system: Literal["NPIS", "SIS", "NELS", "NTI", "TRADITIONAL"] = Field(
        description="Inspection system in force at the establishment."
    )


class CondemnationReason(BaseModel):
    """A closed-catalog condemnation reason code."""

    reason_code: str = Field(description="Catalog reason code.")
    description: str = Field(description="Human-readable condition label.")
    active: bool = Field(description="Whether the code may be used on a disposition.")


class Inspector(BaseModel):
    """A credentialed FSIS inspector reference row."""

    inspector_id: str = Field(description="Local inspector identifier.")
    display_name: str = Field(description="Inspector display name.")
    title: str = Field(description="Inspector title.")
    establishment_number: str = Field(description="Establishment assignment; P-0142.")
    credential_status: Literal["ACTIVE", "INACTIVE"] = Field(description="Credential status.")


class SharedFlockReference(BaseModel):
    """Read-only peer-owned flock, grower and house context."""

    flock_id: str = Field(description="Shared flock identifier.")
    grower_id: str = Field(description="Shared grower identifier.")
    grower_name: str = Field(description="Grower name.")
    house_ids: List[str] = Field(description="Houses belonging to the grower site.")
    breed_code: str = Field(description="Breed code.")
    complex_id: str = Field(description="Complex identifier; NTK-04.")
    mill_id: str = Field(description="Feed mill identifier; MILL-DE-04.")
    plant_establishment: str = Field(description="Receiving plant establishment; P-0142.")


class InspectionPresentation(BaseModel):
    """A received Broadkill Processing inspection_request version, stored verbatim."""

    request_id: str = Field(description="Plant-owned presentation identifier.")
    request_version: int = Field(ge=1, description="Version within request_id.")
    status: Literal["PRESENTED", "WITHDRAWN"] = Field(description="PRESENTED versions are disposable; WITHDRAWN versions are not.")
    supersedes_version: Optional[int] = Field(description="Prior request_version corrected or withdrawn; null for the first version.")
    lot_id: str = Field(description="Plant kill-lot identifier.")
    flock_id: str = Field(description="Shared or future flock identifier.")
    grower_id: str = Field(description="Shared grower identifier.")
    establishment_number: str = Field(description="Official establishment number; P-0142.")
    basis_confirmation_id: str = Field(description="Hauler delivery-confirmation identifier cited by the plant.")
    basis_confirmation_version: int = Field(ge=1, description="Version of the cited delivery confirmation.")
    presentation_date: str = Field(description="America/New_York calendar date of presentation, YYYY-MM-DD.")
    kill_started_at: str = Field(description="Timezone-aware ISO 8601 instant the kill started.")
    birds_presented: int = Field(ge=1, description="Integer head presented for inspection.")
    live_weight_lb: float = Field(ge=0, description="Live weight in decimal lb.")
    feed_withdrawal_clear_date: Optional[str] = Field(
        description="America/New_York date feed withdrawal clears; null when no medicated feed applies."
    )
    flock_health_note: str = Field(description="Plant note accompanying the presentation.")
    issued_at: str = Field(description="Timezone-aware ISO 8601 instant the plant issued this version.")


class ConditionTallyEntry(BaseModel):
    """One local per-condition condemned count."""

    condition_code: CondemnationCode = Field(description="Condition code from the desk's condemnation catalog.")
    count: int = Field(ge=1, description="Integer birds condemned for this condition.")


class InspectionWorksheet(BaseModel):
    """Local lot-tally working evidence for one received presentation version."""

    worksheet_id: str = Field(description="Simulator-local worksheet identifier.")
    request_id: str = Field(description="Presentation identifier this evidence belongs to.")
    request_version: int = Field(ge=1, description="Presentation version this evidence belongs to.")
    antemortem_result: Optional[Literal["PASS", "RETAIN", "CONDEMN"]] = Field(
        default=None, description="Ante-mortem result; null until recorded."
    )
    antemortem_note: Optional[str] = Field(default=None, description="Local ante-mortem note.")
    postmortem_result: Optional[Literal["PASS", "RETAIN", "CONDEMN"]] = Field(
        default=None, description="Post-mortem result; null until recorded."
    )
    postmortem_note: Optional[str] = Field(default=None, description="Local post-mortem note.")
    condemned_count: Optional[int] = Field(default=None, ge=0, description="Individual birds condemned; null until post-mortem is recorded.")
    condemnation_reason_code: Optional[CondemnationCode] = Field(
        default=None, description="Predominant catalog reason; null when condemned_count is 0."
    )
    condition_tally: List[ConditionTallyEntry] = Field(default_factory=list, description="Local per-condition counts.")
    recorded_at: str = Field(description="Timezone-aware ISO 8601 instant of the last local update.")


class InspectionDisposition(BaseModel):
    """A versioned regulatory finding for exactly one presentation version."""

    disposition_id: str = Field(description="Stable across corrected, resolved and void versions.")
    disposition_version: int = Field(ge=1, description="Version within disposition_id.")
    status: Literal["PASS", "RETAIN", "CONDEMN", "VOID"] = Field(description="Disposition status.")
    supersedes_version: Optional[int] = Field(description="Prior disposition_version; null for version 1.")
    replaces_disposition_id: Optional[str] = Field(description="VOID disposition this record replaces; null when none.")
    void_reason: Optional[str] = Field(description="Reason for a VOID status; null for non-VOID records.")
    request_id: str = Field(description="Presentation identifier authorized by this disposition.")
    request_version: int = Field(ge=1, description="Exact presentation version authorized.")
    lot_id: str = Field(description="Kill lot named by the authorizing presentation.")
    establishment_number: str = Field(description="Official establishment; P-0142.")
    antemortem_result: Literal["PASS", "RETAIN", "CONDEMN"] = Field(description="Ante-mortem finding.")
    postmortem_result: Literal["PASS", "RETAIN", "CONDEMN"] = Field(description="Post-mortem finding.")
    condemned_count: int = Field(ge=0, description="Individual birds condemned.")
    condemnation_reason_code: Optional[CondemnationCode] = Field(
        description="Predominant catalog reason when condemned_count is greater than 0; null when 0."
    )
    inspection_record_number: str = Field(description="Simulator-local FSIS-P0142-YYYY-MMDD-NN inspection record number.")
    inspector_id: str = Field(description="Signed-in inspector-in-charge identifier.")
    inspection_date: str = Field(description="America/New_York calendar date of the determination, YYYY-MM-DD.")
    disposition_time: str = Field(description="Timezone-aware ISO 8601 instant of the determination.")
    issued_at: str = Field(description="Timezone-aware ISO 8601 instant the wire version was issued.")


def _default_establishments() -> Dict[str, Establishment]:
    return {
        "P-0142": Establishment(
            establishment_number="P-0142",
            name="Broadkill Processing",
            complex_id="NTK-04",
            poultry_class_code="01",
            poultry_class_name="Young Chickens",
            inspection_system="NPIS",
        )
    }


def _default_condemnation_reasons() -> Dict[str, CondemnationReason]:
    rows = [
        ("SEPTICEMIA", "Septicemia/toxemia"),
        ("AIRSACCULITIS", "Airsacculitis"),
        ("CADAVER", "Cadaver"),
        ("CONTAMINATION", "Contamination"),
        ("OVERSCALD", "Overscald"),
        ("BRUISE", "Bruise"),
        ("TUMOR", "Tumor"),
        ("SYNOVITIS", "Synovitis"),
        ("ASCITES", "Ascites"),
        ("OTHER", "Other condition"),
    ]
    return {code: CondemnationReason(reason_code=code, description=label, active=True) for code, label in rows}


def _default_inspectors() -> Dict[str, Inspector]:
    return {
        "INS-0142-IIC": Inspector(
            inspector_id="INS-0142-IIC",
            display_name="Dana R. Whitfield",
            title="Inspector-in-Charge",
            establishment_number="P-0142",
            credential_status="ACTIVE",
        )
    }


def _default_shared_flocks() -> Dict[str, SharedFlockReference]:
    return {
        "FLK-2026-0142": SharedFlockReference(
            flock_id="FLK-2026-0142",
            grower_id="GROWER-0142",
            grower_name="Willow Bend Farm",
            house_ids=["HOUSE-1", "HOUSE-2", "HOUSE-3", "HOUSE-4"],
            breed_code="ROSS-708",
            complex_id="NTK-04",
            mill_id="MILL-DE-04",
            plant_establishment="P-0142",
        )
    }


class DelmarvaPoultryInspectionState(BaseModel):
    """Complete desk state: references, received presentations, worksheets and dispositions."""

    current_time: str = Field(default="2026-09-07T13:00:00+00:00", description="Desk clock, timezone-aware ISO 8601 instant.")
    establishments: Dict[str, Establishment] = Field(default_factory=_default_establishments)
    condemnation_reasons: Dict[str, CondemnationReason] = Field(default_factory=_default_condemnation_reasons)
    inspectors: Dict[str, Inspector] = Field(default_factory=_default_inspectors)
    shared_flocks: Dict[str, SharedFlockReference] = Field(default_factory=_default_shared_flocks)
    presentations: Dict[str, InspectionPresentation] = Field(default_factory=dict)
    worksheets: Dict[str, InspectionWorksheet] = Field(default_factory=dict)
    dispositions: Dict[str, InspectionDisposition] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": [
        "/establishments",
        "/condemnation_reasons",
        "/inspectors",
        "/shared_flocks",
    ],
    "advance": [
        "/presentations",
    ],
    "protected": [
        "/establishments/*/establishment_number",
        "/condemnation_reasons/*/reason_code",
        "/inspectors/*/inspector_id",
        "/shared_flocks/*/flock_id",
        "/dispositions",
        "/worksheets",
    ],
    "collections": {
        "/establishments": {"key": "establishment_number"},
        "/condemnation_reasons": {"key": "reason_code"},
        "/inspectors": {"key": "inspector_id"},
        "/shared_flocks": {"key": "flock_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links Seed/Advance could break. Never mutates its inputs."""
    establishments = after.get("establishments") or {}
    if "P-0142" not in establishments:
        raise ValueError(
            "establishments must retain reference row P-0142 (Broadkill Processing); "
            f"accepted keys are {sorted(establishments)}"
        )

    for pointer, rows, field_name in (
        ("/establishments", establishments, "establishment_number"),
        ("/condemnation_reasons", after.get("condemnation_reasons") or {}, "reason_code"),
        ("/inspectors", after.get("inspectors") or {}, "inspector_id"),
        ("/shared_flocks", after.get("shared_flocks") or {}, "flock_id"),
    ):
        for key, row in rows.items():
            row_field = row.get(field_name) if isinstance(row, dict) else None
            if row_field != key:
                raise ValueError(
                    f"{pointer}/{key} is storage key {key!r} but its {field_name} is {row_field!r}; "
                    f"store each row under its own {field_name}"
                )

    presentations = after.get("presentations") or {}
    seen = set()
    for key, row in presentations.items():
        identity = (row.get("request_id"), row.get("request_version"))
        if key != _key(identity[0], identity[1]):
            raise ValueError(
                f"/presentations/{key} must be keyed request_id@request_version, "
                f"expected {_key(identity[0], identity[1])}"
            )
        if identity in seen:
            raise ValueError(
                f"/presentations/{key} repeats request_id {identity[0]} version {identity[1]}; "
                "received versions are unique per request_id and request_version"
            )
        seen.add(identity)
        if row.get("establishment_number") not in establishments:
            raise ValueError(
                f"/presentations/{key} names establishment_number {row.get('establishment_number')!r}; "
                f"accepted establishments are {sorted(establishments)}"
            )

    if mode == "advance":
        for key, row in (before.get("presentations") or {}).items():
            if key in presentations and presentations[key] != row:
                raise ValueError(
                    f"/presentations/{key} is an immutable received version; a plant change arrives as a new "
                    "request_version, so the stored version must stay unchanged"
                )

    for key, row in (after.get("worksheets") or {}).items():
        if key != _key(row.get("request_id"), row.get("request_version")):
            raise ValueError(f"/worksheets/{key} must be keyed request_id@request_version")
        if key not in presentations:
            raise ValueError(
                f"/worksheets/{key} references request_id {row.get('request_id')} version "
                f"{row.get('request_version')} which was never received"
            )

    for key, row in (after.get("dispositions") or {}).items():
        if key != _key(row.get("disposition_id"), row.get("disposition_version")):
            raise ValueError(f"/dispositions/{key} must be keyed disposition_id@disposition_version")
        cited = _key(row.get("request_id"), row.get("request_version"))
        if cited not in presentations:
            raise ValueError(
                f"/dispositions/{key} cites request_id {row.get('request_id')} version "
                f"{row.get('request_version')} which was never received; accepted citations are {sorted(presentations)}"
            )
        count = row.get("condemned_count")
        reason = row.get("condemnation_reason_code")
        if isinstance(count, int) and (count > 0) != (reason is not None):
            raise ValueError(
                f"/dispositions/{key} has condemned_count {count} with condemnation_reason_code {reason!r}; "
                "a catalog reason is required exactly when condemned_count is greater than 0"
            )


# ---------------------------------------------------------------------------
# wire serializers
# ---------------------------------------------------------------------------


def _presentation_wire(row: InspectionPresentation) -> dict:
    return {
        "request_id": row.request_id,
        "request_version": row.request_version,
        "status": row.status,
        "supersedes_version": row.supersedes_version,
        "lot_id": row.lot_id,
        "flock_id": row.flock_id,
        "grower_id": row.grower_id,
        "establishment_number": row.establishment_number,
        "basis_confirmation_id": row.basis_confirmation_id,
        "basis_confirmation_version": row.basis_confirmation_version,
        "presentation_date": row.presentation_date,
        "kill_started_at": row.kill_started_at,
        "birds_presented": row.birds_presented,
        "live_weight_lb": row.live_weight_lb,
        "feed_withdrawal_clear_date": row.feed_withdrawal_clear_date,
        "flock_health_note": row.flock_health_note,
        "issued_at": row.issued_at,
    }


def _disposition_wire(row: InspectionDisposition) -> dict:
    return {
        "disposition_id": row.disposition_id,
        "disposition_version": row.disposition_version,
        "status": row.status,
        "supersedes_version": row.supersedes_version,
        "replaces_disposition_id": row.replaces_disposition_id,
        "void_reason": row.void_reason,
        "request_id": row.request_id,
        "request_version": row.request_version,
        "lot_id": row.lot_id,
        "establishment_number": row.establishment_number,
        "antemortem_result": row.antemortem_result,
        "postmortem_result": row.postmortem_result,
        "condemned_count": row.condemned_count,
        "condemnation_reason_code": row.condemnation_reason_code,
        "inspection_record_number": row.inspection_record_number,
        "inspector_id": row.inspector_id,
        "inspection_date": row.inspection_date,
        "disposition_time": row.disposition_time,
        "issued_at": row.issued_at,
    }


def _worksheet_wire(row: InspectionWorksheet, exists: Optional[bool] = True) -> dict:
    body = {
        "worksheet_id": row.worksheet_id,
        "request_id": row.request_id,
        "request_version": row.request_version,
        "antemortem_result": row.antemortem_result,
        "antemortem_note": row.antemortem_note,
        "postmortem_result": row.postmortem_result,
        "postmortem_note": row.postmortem_note,
        "condemned_count": row.condemned_count,
        "condemnation_reason_code": row.condemnation_reason_code,
        "condition_tally": [entry.model_dump() for entry in row.condition_tally],
        "recorded_at": row.recorded_at,
    }
    if exists is None:
        return body
    return {"exists": exists, **body}


def _empty_worksheet_wire(request_id: str, request_version: int) -> dict:
    return {
        "exists": False,
        "worksheet_id": None,
        "request_id": request_id,
        "request_version": request_version,
        "antemortem_result": None,
        "antemortem_note": None,
        "postmortem_result": None,
        "postmortem_note": None,
        "condemned_count": None,
        "condemnation_reason_code": None,
        "condition_tally": [],
        "recorded_at": None,
    }


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class DelmarvaPoultryInspection:
    """USDA FSIS in-plant inspection desk at Broadkill Processing (P-0142)."""

    def __init__(self, config: dict) -> None:
        self.config = DelmarvaPoultryInspectionState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant_value(self.config.current_time, "current_time")

    def _get_presentation(self, request_id: str, request_version: int) -> Optional[InspectionPresentation]:
        return self.config.presentations.get(_key(request_id, request_version))

    def _lot_presentations(self, lot_id: str) -> List[InspectionPresentation]:
        return [row for row in self.config.presentations.values() if row.lot_id == lot_id]

    def _current_presentation(self, lot_id: str) -> Optional[InspectionPresentation]:
        candidates = self._lot_presentations(lot_id)
        if not candidates:
            return None
        candidates.sort(
            key=lambda row: (
                _parse_instant_value(row.issued_at, "issued_at"),
                row.request_version,
                row.request_id,
            )
        )
        return candidates[-1]

    def _is_current_presentation(self, row: InspectionPresentation) -> bool:
        current = self._current_presentation(row.lot_id)
        if current is None:
            return False
        return _key(current.request_id, current.request_version) == _key(row.request_id, row.request_version)

    def _latest_presentation_version(self, request_id: str) -> Optional[int]:
        versions = [row.request_version for row in self.config.presentations.values() if row.request_id == request_id]
        return max(versions) if versions else None

    def _latest_presentation_instant(self, request_id: str) -> Optional[datetime]:
        instants = [
            _parse_instant_value(row.issued_at, "issued_at")
            for row in self.config.presentations.values()
            if row.request_id == request_id
        ]
        return max(instants) if instants else None

    def _current_dispositions(self) -> Dict[str, InspectionDisposition]:
        best: Dict[str, InspectionDisposition] = {}
        for row in self.config.dispositions.values():
            current = best.get(row.disposition_id)
            if current is None or row.disposition_version > current.disposition_version:
                best[row.disposition_id] = row
        return best

    def _active_disposition_for(self, request_id: str, request_version: int) -> Optional[InspectionDisposition]:
        for row in self._current_dispositions().values():
            if (
                row.request_id == request_id
                and row.request_version == request_version
                and row.status != "VOID"
            ):
                return row
        return None

    def _disposable(self, row: InspectionPresentation) -> bool:
        if row.status != "PRESENTED":
            return False
        if not self._is_current_presentation(row):
            return False
        return self._active_disposition_for(row.request_id, row.request_version) is None

    def _signed_in_inspector(self) -> str:
        candidates = sorted(
            (
                row
                for row in self.config.inspectors.values()
                if row.credential_status == "ACTIVE" and row.establishment_number == "P-0142"
            ),
            key=lambda row: row.inspector_id,
        )
        if not candidates:
            raise _Refusal(
                "INSPECTOR_UNAVAILABLE",
                "no ACTIVE credentialed inspector is assigned to establishment P-0142",
                "inspector_id",
            )
        return candidates[0].inspector_id

    def _editable_presentation(self, request_id, request_version) -> InspectionPresentation:
        request_id = _as_str(request_id, "request_id")
        request_version = _as_int(request_version, "request_version")
        row = self._get_presentation(request_id, request_version)
        if row is None:
            raise _Refusal(
                "PRESENTATION_NOT_FOUND",
                f"request_id {request_id} version {request_version} was not received",
                "request_version",
            )
        if not self._is_current_presentation(row):
            raise _Refusal(
                "PRESENTATION_NOT_CURRENT",
                f"request_version {request_version} is not the current presentation for lot {row.lot_id}",
                "request_version",
            )
        if row.status != "PRESENTED":
            raise _Refusal(
                "PRESENTATION_WITHDRAWN",
                f"request_id {request_id} version {request_version} is WITHDRAWN and cannot be inspected",
                "status",
            )
        if self._active_disposition_for(request_id, request_version) is not None:
            raise _Refusal(
                "DISPOSITION_LOCKED",
                f"request_id {request_id} version {request_version} already has a non-VOID disposition",
                "request_version",
            )
        return row

    def _validate_count_reason(self, birds_presented: int, count: int, reason) -> Optional[str]:
        if count < 0 or count > birds_presented:
            raise _Refusal(
                "INVALID_CONDEMNED_COUNT",
                f"condemned_count must be between 0 and birds_presented ({birds_presented})",
                "condemned_count",
            )
        if reason is not None:
            catalog = self.config.condemnation_reasons
            if not isinstance(reason, str) or reason not in catalog or not catalog[reason].active:
                raise _Refusal(
                    "INVALID_CONDEMNATION_REASON",
                    f"condemnation_reason_code {reason!r} is not an active condemnation reason in this desk's catalog",
                    "condemnation_reason_code",
                )
        if count > 0 and reason is None:
            raise _Refusal(
                "INVALID_CONDEMNATION_REASON",
                "condemnation_reason_code is required when condemned_count is greater than 0",
                "condemnation_reason_code",
            )
        if count == 0 and reason is not None:
            raise _Refusal(
                "INVALID_CONDEMNATION_REASON",
                "condemnation_reason_code must be null when condemned_count is 0",
                "condemnation_reason_code",
            )
        return reason

    def _validate_tally(self, tally, count: int, reason: Optional[str]) -> List[ConditionTallyEntry]:
        if tally is None:
            if count > 0:
                return [ConditionTallyEntry(condition_code=reason, count=count)]
            return []
        if not isinstance(tally, list):
            raise _Refusal(
                "INVALID_CONDITION_TALLY",
                "condition_tally must be a list of objects with condition_code and count",
                "condition_tally",
            )
        catalog = self.config.condemnation_reasons
        entries: List[ConditionTallyEntry] = []
        total = 0
        for raw in tally:
            if not isinstance(raw, dict):
                raise _Refusal(
                    "INVALID_CONDITION_TALLY",
                    "each condition_tally entry must be an object with condition_code and count",
                    "condition_tally",
                )
            code = raw.get("condition_code")
            if not isinstance(code, str) or code not in catalog or not catalog[code].active:
                raise _Refusal(
                    "INVALID_CONDITION_TALLY",
                    f"condition_tally condition_code {code!r} is not an active condemnation reason in this desk's catalog",
                    "condition_tally",
                )
            entry_count = raw.get("count")
            if not _is_int(entry_count) or entry_count <= 0:
                raise _Refusal(
                    "INVALID_CONDITION_TALLY",
                    f"condition_tally entry for {code} needs a positive integer count",
                    "condition_tally",
                )
            total += entry_count
            entries.append(ConditionTallyEntry(condition_code=code, count=entry_count))
        if total != count:
            raise _Refusal(
                "INVALID_CONDITION_TALLY",
                f"condition_tally counts sum to {total} but condemned_count is {count}",
                "condition_tally",
            )
        return entries

    def _next_worksheet_id(self, presentation_date: str) -> str:
        taken = [row.worksheet_id for row in self.config.worksheets.values()]
        stamp = _datestamp(_parse_date_value(presentation_date, "presentation_date"))
        return _next_serial_id("WS-", stamp, taken)

    def _next_disposition_identity(self, inspection_date: date):
        stamp = _datestamp(inspection_date)
        taken = [row.disposition_id for row in self.config.dispositions.values()]
        disposition_id = _next_serial_id("DSP-", stamp, taken)
        serial = disposition_id.rsplit("-", 1)[1]
        return disposition_id, f"FSIS-P0142-{stamp}-{serial}"

    def _validate_replacement(self, disposition_id: str) -> str:
        disposition_id = _as_str(disposition_id, "replaces_disposition_id")
        current = self._current_dispositions().get(disposition_id)
        if current is None:
            raise _Refusal(
                "INVALID_REPLACEMENT_LINK",
                f"disposition_id {disposition_id} was not issued by this desk",
                "replaces_disposition_id",
            )
        if current.status != "VOID":
            raise _Refusal(
                "INVALID_REPLACEMENT_LINK",
                f"disposition_id {disposition_id} is not VOID and cannot be replaced",
                "replaces_disposition_id",
            )
        for row in self.config.dispositions.values():
            if row.replaces_disposition_id == disposition_id:
                raise _Refusal(
                    "INVALID_REPLACEMENT_LINK",
                    f"disposition_id {disposition_id} is already named as a replacement target",
                    "replaces_disposition_id",
                )
        return disposition_id

    def _auto_replacement(self, request_id: str, request_version: int) -> Optional[str]:
        referenced = {
            row.replaces_disposition_id
            for row in self.config.dispositions.values()
            if row.replaces_disposition_id
        }
        candidates = [
            row
            for row in self._current_dispositions().values()
            if row.status == "VOID"
            and row.request_id == request_id
            and row.request_version == request_version
            and row.disposition_id not in referenced
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda row: (row.disposition_version, row.disposition_id))
        return candidates[-1].disposition_id

    def _severity(self, antemortem: str, postmortem: str) -> str:
        for level in ("CONDEMN", "RETAIN"):
            if antemortem == level or postmortem == level:
                return level
        return "PASS"

    def _worksheet_payload(self, existing: Optional[InspectionWorksheet], presentation: InspectionPresentation) -> dict:
        if existing is not None:
            return existing.model_dump()
        return {
            "worksheet_id": self._next_worksheet_id(presentation.presentation_date),
            "request_id": presentation.request_id,
            "request_version": presentation.request_version,
            "antemortem_result": None,
            "antemortem_note": None,
            "postmortem_result": None,
            "postmortem_note": None,
            "condemned_count": None,
            "condemnation_reason_code": None,
            "condition_tally": [],
            "recorded_at": self.config.current_time,
        }

    # -- import -------------------------------------------------------------

    @tool
    def import_inspection_request(
        self,
        request_id: str,
        request_version: int,
        status: Literal["PRESENTED", "WITHDRAWN"],
        supersedes_version: Optional[int],
        lot_id: str,
        flock_id: str,
        grower_id: str,
        establishment_number: str,
        basis_confirmation_id: str,
        basis_confirmation_version: int,
        presentation_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        kill_started_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        birds_presented: int,
        live_weight_lb: float,
        feed_withdrawal_clear_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]],
        flock_health_note: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one Broadkill Processing inspection_request version for a kill lot.

        Stores the plant's wire version verbatim so a PRESENTED lot can be inspected and
        disposed. A version is unique by request_id plus request_version; an exact duplicate is
        refused without writing. A WITHDRAWN or later presentation received after a disposition
        is stored without altering that disposition.

        Args:
            request_id: Plant-owned presentation identifier, stable across versions.
            request_version: Version within request_id, starting at 1.
            status: PRESENTED makes the version disposable; WITHDRAWN records that the plant pulled it.
            supersedes_version: Null for the first version; otherwise the highest version already received.
            lot_id: Plant kill-lot identifier; the desk holds no lot catalog.
            flock_id: Shared or future flock identifier, stored as received.
            grower_id: Shared grower identifier.
            establishment_number: Official establishment; only P-0142 is accepted.
            basis_confirmation_id: Hauler delivery-confirmation identifier cited by the plant.
            basis_confirmation_version: Version of the cited delivery confirmation, 1 or greater.
            presentation_date: America/New_York calendar date (YYYY-MM-DD) of the presentation.
            kill_started_at: Timezone-aware ISO 8601 instant the kill started.
            birds_presented: Integer head presented; must be positive.
            live_weight_lb: Live weight in decimal lb; must be non-negative.
            feed_withdrawal_clear_date: America/New_York date (YYYY-MM-DD) feed withdrawal clears, or null when no medicated feed applies.
            flock_health_note: Plant note accompanying the presentation.
            issued_at: Timezone-aware ISO 8601 instant the plant issued this version; not after the desk clock.

        Returns:
            The stored wire record with every field unchanged; a refusal returns success false with
            a code such as DUPLICATE_REQUEST_VERSION and leaves state unchanged.
        """
        try:
            return self._import_presentation(
                {
                    "request_id": request_id,
                    "request_version": request_version,
                    "status": status,
                    "supersedes_version": supersedes_version,
                    "lot_id": lot_id,
                    "flock_id": flock_id,
                    "grower_id": grower_id,
                    "establishment_number": establishment_number,
                    "basis_confirmation_id": basis_confirmation_id,
                    "basis_confirmation_version": basis_confirmation_version,
                    "presentation_date": presentation_date,
                    "kill_started_at": kill_started_at,
                    "birds_presented": birds_presented,
                    "live_weight_lb": live_weight_lb,
                    "feed_withdrawal_clear_date": feed_withdrawal_clear_date,
                    "flock_health_note": flock_health_note,
                    "issued_at": issued_at,
                }
            )
        except _Refusal as refusal:
            return refusal.payload()

    def _import_presentation(self, data: dict) -> dict:
        request_id = _as_str(data.get("request_id"), "request_id")
        request_version = _as_int(data.get("request_version"), "request_version")
        if request_version < 1:
            raise _Refusal("INVALID_PARAMETER", "request_version must be at least 1", "request_version")
        status = _as_choice(data.get("status"), "status", PRESENTATION_STATUSES)
        supersedes = data.get("supersedes_version")
        if supersedes is not None:
            supersedes = _as_int(supersedes, "supersedes_version")
        lot_id = _as_str(data.get("lot_id"), "lot_id")
        flock_id = _as_str(data.get("flock_id"), "flock_id")
        grower_id = _as_str(data.get("grower_id"), "grower_id")
        establishment_number = _as_str(data.get("establishment_number"), "establishment_number")
        basis_confirmation_id = _as_str(data.get("basis_confirmation_id"), "basis_confirmation_id")
        basis_confirmation_version = _as_int(data.get("basis_confirmation_version"), "basis_confirmation_version")
        if basis_confirmation_version < 1:
            raise _Refusal(
                "INVALID_PARAMETER",
                "basis_confirmation_version must be at least 1",
                "basis_confirmation_version",
            )
        _parse_date_value(data.get("presentation_date"), "presentation_date")
        _parse_instant_value(data.get("kill_started_at"), "kill_started_at")
        birds_presented = _as_int(data.get("birds_presented"), "birds_presented")
        if birds_presented <= 0:
            raise _Refusal("INVALID_PARAMETER", "birds_presented must be a positive integer", "birds_presented")
        live_weight_lb = _as_number(data.get("live_weight_lb"), "live_weight_lb")
        if live_weight_lb < 0:
            raise _Refusal("INVALID_PARAMETER", "live_weight_lb must be non-negative", "live_weight_lb")
        withdrawal = data.get("feed_withdrawal_clear_date")
        if withdrawal is not None:
            _parse_date_value(withdrawal, "feed_withdrawal_clear_date")
        flock_health_note = _as_text(data.get("flock_health_note"), "flock_health_note")
        issued = _parse_instant_value(data.get("issued_at"), "issued_at")

        key = _key(request_id, request_version)
        if key in self.config.presentations:
            raise _Refusal(
                "DUPLICATE_REQUEST_VERSION",
                f"request_id {request_id} version {request_version} is already imported",
                "request_version",
            )

        if establishment_number != "P-0142" or establishment_number not in self.config.establishments:
            raise _Refusal(
                "ESTABLISHMENT_MISMATCH",
                f"establishment_number must be P-0142, the establishment of this inspection desk; got {establishment_number!r}",
                "establishment_number",
            )

        if issued > self._now():
            raise _Refusal(
                "FUTURE_ISSUED_AT",
                f"issued_at {data.get('issued_at')} is after the desk clock {self.config.current_time}",
                "issued_at",
            )

        latest = self._latest_presentation_version(request_id)
        if latest is None:
            if supersedes is not None:
                raise _Refusal(
                    "INVALID_VERSION_SEQUENCE",
                    f"request_id {request_id} has no earlier version; supersedes_version must be null",
                    "supersedes_version",
                )
        else:
            if request_version <= latest:
                raise _Refusal(
                    "INVALID_VERSION_SEQUENCE",
                    f"request_id {request_id} already holds version {latest}; request_version must be greater",
                    "request_version",
                )
            if supersedes != latest:
                raise _Refusal(
                    "INVALID_VERSION_SEQUENCE",
                    f"supersedes_version must equal {latest}, the highest version received for request_id {request_id}",
                    "supersedes_version",
                )
            latest_instant = self._latest_presentation_instant(request_id)
            if latest_instant is not None and issued < latest_instant:
                raise _Refusal(
                    "STALE_ISSUED_AT",
                    f"issued_at {data.get('issued_at')} is earlier than a version already received for request_id {request_id}",
                    "issued_at",
                )

        record = InspectionPresentation(
            request_id=request_id,
            request_version=request_version,
            status=status,
            supersedes_version=supersedes,
            lot_id=lot_id,
            flock_id=flock_id,
            grower_id=grower_id,
            establishment_number=establishment_number,
            basis_confirmation_id=basis_confirmation_id,
            basis_confirmation_version=basis_confirmation_version,
            presentation_date=data.get("presentation_date"),
            kill_started_at=data.get("kill_started_at"),
            birds_presented=birds_presented,
            live_weight_lb=live_weight_lb,
            feed_withdrawal_clear_date=withdrawal,
            flock_health_note=flock_health_note,
            issued_at=data.get("issued_at"),
        )
        self.config.presentations[key] = record
        return _presentation_wire(record)

    # -- reads --------------------------------------------------------------

    @tool
    def list_inspection_requests(
        self,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        lot_id: Optional[str] = None,
        flock_id: Optional[str] = None,
        status: Optional[Literal["PRESENTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List and search received inspection_request versions with full wire fields.

        Each row carries current_for_lot (latest issued_at for its lot, ties by higher version then
        greater request_id) and disposable (current, PRESENTED and without a non-VOID disposition).
        Filters compose; newest issued_at first.

        Args:
            request_id: Optional exact presentation identifier.
            request_version: Optional exact version within request_id.
            lot_id: Optional exact kill-lot filter.
            flock_id: Optional exact flock filter.
            status: Optional PRESENTED or WITHDRAWN filter.
            current_only: When true, return only versions current for their lot; default false.
            limit: Maximum rows to return, 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            Object with items (wire records plus current_for_lot and disposable), total matching rows,
            limit and offset; pass offset plus limit to reach the next page.
        """
        try:
            if request_id is not None:
                request_id = _as_str(request_id, "request_id")
            if request_version is not None and not _is_int(request_version):
                raise _Refusal("INVALID_FILTER", "request_version must be an integer", "request_version")
            if lot_id is not None:
                lot_id = _as_str(lot_id, "lot_id")
            if flock_id is not None:
                flock_id = _as_str(flock_id, "flock_id")
            if status is not None:
                status = _as_choice(status, "status", PRESENTATION_STATUSES, code="INVALID_FILTER")
            current_only = _as_bool(current_only, "current_only")
            limit = _as_int(limit, "limit")
            offset = _as_int(offset, "offset")
            if limit < 1 or limit > 200:
                raise _Refusal("INVALID_FILTER", "limit must be between 1 and 200", "limit")
            if offset < 0:
                raise _Refusal("INVALID_FILTER", "offset must be zero or greater", "offset")

            rows = list(self.config.presentations.values())
            if request_id is not None:
                rows = [row for row in rows if row.request_id == request_id]
            if request_version is not None:
                rows = [row for row in rows if row.request_version == request_version]
            if lot_id is not None:
                rows = [row for row in rows if row.lot_id == lot_id]
            if flock_id is not None:
                rows = [row for row in rows if row.flock_id == flock_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]

            items = []
            for row in rows:
                current_for_lot = self._is_current_presentation(row)
                if current_only and not current_for_lot:
                    continue
                payload = _presentation_wire(row)
                payload["current_for_lot"] = current_for_lot
                payload["disposable"] = self._disposable(row)
                items.append(payload)

            items.sort(
                key=lambda item: (
                    _parse_instant_value(item["issued_at"], "issued_at"),
                    item["request_id"],
                    item["request_version"],
                ),
                reverse=True,
            )
            total = len(items)
            page = items[offset : offset + limit]
            return {"items": page, "total": total, "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_inspection_worksheet(self, request_id: str, request_version: int) -> dict:
        """Read the local ante-mortem and post-mortem tally evidence for one presentation version.

        Args:
            request_id: Presentation identifier.
            request_version: Exact presentation version.

        Returns:
            exists true with worksheet_id, antemortem_result/note, postmortem_result/note,
            condemned_count, condemnation_reason_code, condition_tally and recorded_at; exists false
            with null fields when no evidence has been recorded yet.
        """
        try:
            request_id = _as_str(request_id, "request_id")
            request_version = _as_int(request_version, "request_version")
            if self._get_presentation(request_id, request_version) is None:
                raise _Refusal(
                    "PRESENTATION_NOT_FOUND",
                    f"request_id {request_id} version {request_version} was not received",
                    "request_version",
                )
            worksheet = self.config.worksheets.get(_key(request_id, request_version))
            if worksheet is None:
                return _empty_worksheet_wire(request_id, request_version)
            return _worksheet_wire(worksheet, True)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_inspection_dispositions(
        self,
        disposition_id: Optional[str] = None,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        lot_id: Optional[str] = None,
        status: Optional[Literal["PASS", "RETAIN", "CONDEMN", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List and search issued disposition versions with full wire fields.

        Each row carries current (highest version not VOID for its disposition_id) and
        authorizes_current_presentation (current PASS naming the current presentation version of its
        lot). Filters compose; newest issued_at first.

        Args:
            disposition_id: Optional exact disposition identifier; returns its versions.
            request_id: Optional exact cited presentation identifier.
            request_version: Optional exact cited presentation version.
            lot_id: Optional exact kill-lot filter.
            status: Optional PASS, RETAIN, CONDEMN or VOID filter.
            current_only: When true, return only the current version of each disposition_id; default false.
            limit: Maximum rows to return, 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            Object with items (wire records plus current and authorizes_current_presentation), total
            matching rows, limit and offset; pass offset plus limit to reach the next page.
        """
        try:
            if disposition_id is not None:
                disposition_id = _as_str(disposition_id, "disposition_id")
            if request_id is not None:
                request_id = _as_str(request_id, "request_id")
            if request_version is not None and not _is_int(request_version):
                raise _Refusal("INVALID_FILTER", "request_version must be an integer", "request_version")
            if lot_id is not None:
                lot_id = _as_str(lot_id, "lot_id")
            if status is not None:
                status = _as_choice(status, "status", ("PASS", "RETAIN", "CONDEMN", "VOID"), code="INVALID_FILTER")
            current_only = _as_bool(current_only, "current_only")
            limit = _as_int(limit, "limit")
            offset = _as_int(offset, "offset")
            if limit < 1 or limit > 200:
                raise _Refusal("INVALID_FILTER", "limit must be between 1 and 200", "limit")
            if offset < 0:
                raise _Refusal("INVALID_FILTER", "offset must be zero or greater", "offset")

            current_map = self._current_dispositions()
            rows = list(self.config.dispositions.values())
            if disposition_id is not None:
                rows = [row for row in rows if row.disposition_id == disposition_id]
            if request_id is not None:
                rows = [row for row in rows if row.request_id == request_id]
            if request_version is not None:
                rows = [row for row in rows if row.request_version == request_version]
            if lot_id is not None:
                rows = [row for row in rows if row.lot_id == lot_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]

            items = []
            for row in rows:
                current_row = current_map.get(row.disposition_id)
                is_current = current_row is not None and current_row.disposition_version == row.disposition_version
                if current_only and not is_current:
                    continue
                authorizes = False
                if is_current and row.status == "PASS":
                    current_presentation = self._current_presentation(row.lot_id)
                    if current_presentation is not None:
                        authorizes = _key(current_presentation.request_id, current_presentation.request_version) == _key(
                            row.request_id, row.request_version
                        )
                payload = _disposition_wire(row)
                payload["current"] = is_current
                payload["authorizes_current_presentation"] = authorizes
                items.append(payload)

            items.sort(
                key=lambda item: (
                    _parse_instant_value(item["issued_at"], "issued_at"),
                    item["disposition_id"],
                    item["disposition_version"],
                ),
                reverse=True,
            )
            total = len(items)
            page = items[offset : offset + limit]
            return {"items": page, "total": total, "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_reference_data(
        self,
        reference_type: Literal["ESTABLISHMENT", "INSPECTOR", "CONDEMNATION_REASON", "SHARED_FLOCK"],
        id: Optional[str] = None,
    ) -> dict:
        """Read the desk's read-only reference rows.

        Args:
            reference_type: ESTABLISHMENT, INSPECTOR, CONDEMNATION_REASON or SHARED_FLOCK.
            id: Optional exact establishment_number, inspector_id, reason_code or flock_id; omit for all rows.

        Returns:
            reference_type plus items rows: establishment class and inspection system, inspector
            credential status, condemnation reason codes with active flags, or shared flock context.
            An unknown id returns an empty items list.
        """
        try:
            if not isinstance(reference_type, str) or reference_type not in REFERENCE_TYPES:
                raise _Refusal(
                    "INVALID_REFERENCE_TYPE",
                    "reference_type must be ESTABLISHMENT, INSPECTOR, CONDEMNATION_REASON or SHARED_FLOCK",
                    "reference_type",
                )
            if id is not None:
                id = _as_str(id, "id")
            if reference_type == "ESTABLISHMENT":
                rows = {key: row.model_dump() for key, row in self.config.establishments.items()}
            elif reference_type == "INSPECTOR":
                rows = {key: row.model_dump() for key, row in self.config.inspectors.items()}
            elif reference_type == "CONDEMNATION_REASON":
                rows = {key: row.model_dump() for key, row in self.config.condemnation_reasons.items()}
            else:
                rows = {key: row.model_dump() for key, row in self.config.shared_flocks.items()}
            if id is not None:
                rows = {key: row for key, row in rows.items() if key == id}
            return {"reference_type": reference_type, "items": [rows[key] for key in sorted(rows)]}
        except _Refusal as refusal:
            return refusal.payload()

    # -- local findings -----------------------------------------------------

    @tool
    def record_antemortem_finding(
        self,
        request_id: str,
        request_version: int,
        result: Literal["PASS", "RETAIN", "CONDEMN"],
        note: Optional[str] = None,
    ) -> dict:
        """Record the inspector-in-charge's ante-mortem finding for a current PRESENTED lot version.

        Requires the version to be the current presentation for its lot, PRESENTED and not yet
        covered by a non-VOID disposition. Creates or updates the local worksheet and stamps
        recorded_at with the desk clock.

        Args:
            request_id: Presentation identifier.
            request_version: Exact presentation version.
            result: PASS, RETAIN or CONDEMN.
            note: Optional local note; provided text replaces the existing note and an empty string clears it.

        Returns:
            The worksheet with worksheet_id, both findings, condemned_count, reason, condition_tally
            and recorded_at; refusals return success false with a code such as PRESENTATION_NOT_CURRENT.
        """
        try:
            presentation = self._editable_presentation(request_id, request_version)
            result = _as_choice(result, "result", RESULT_CODES)
            if note is not None:
                note = _as_text(note, "note")
            key = _key(presentation.request_id, presentation.request_version)
            existing = self.config.worksheets.get(key)
            payload = self._worksheet_payload(existing, presentation)
            payload["antemortem_result"] = result
            if note is not None:
                payload["antemortem_note"] = note if note != "" else None
            payload["recorded_at"] = self.config.current_time
            worksheet = InspectionWorksheet(**payload)
            self.config.worksheets[key] = worksheet
            return _worksheet_wire(worksheet, None)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def record_postmortem_finding(
        self,
        request_id: str,
        request_version: int,
        result: Literal["PASS", "RETAIN", "CONDEMN"],
        condemned_count: int,
        condemnation_reason_code: Optional[CondemnationCode] = None,
        condition_tally: Optional[List[Dict[str, Union[str, int]]]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the post-mortem lot tally, result, condemned head count and predominant reason.

        Applies the same current-PRESENTED and no-non-VOID-disposition preconditions as the
        ante-mortem tool. A catalog reason is required exactly when condemned_count is greater than 0.

        Args:
            request_id: Presentation identifier.
            request_version: Exact presentation version.
            result: PASS, RETAIN or CONDEMN; a PASS may carry a non-zero condemned_count.
            condemned_count: Individual birds condemned, 0 through the presented head count.
            condemnation_reason_code: Catalog code (for example SEPTICEMIA) when condemned_count is greater than 0; null when 0.
            condition_tally: Optional local per-condition entries with condition_code and positive integer count summing to condemned_count.
            note: Optional local note; provided text replaces the existing note and an empty string clears it.

        Returns:
            The worksheet with worksheet_id, both findings, condemned_count, reason, condition_tally
            and recorded_at; refusals return success false with a code such as INVALID_CONDEMNED_COUNT.
        """
        try:
            presentation = self._editable_presentation(request_id, request_version)
            result = _as_choice(result, "result", RESULT_CODES)
            count = _as_int(condemned_count, "condemned_count")
            reason = self._validate_count_reason(presentation.birds_presented, count, condemnation_reason_code)
            entries = self._validate_tally(condition_tally, count, reason)
            if note is not None:
                note = _as_text(note, "note")
            key = _key(presentation.request_id, presentation.request_version)
            existing = self.config.worksheets.get(key)
            payload = self._worksheet_payload(existing, presentation)
            payload["postmortem_result"] = result
            payload["condemned_count"] = count
            payload["condemnation_reason_code"] = reason
            payload["condition_tally"] = [entry.model_dump() for entry in entries]
            if note is not None:
                payload["postmortem_note"] = note if note != "" else None
            payload["recorded_at"] = self.config.current_time
            worksheet = InspectionWorksheet(**payload)
            self.config.worksheets[key] = worksheet
            return _worksheet_wire(worksheet, None)
        except _Refusal as refusal:
            return refusal.payload()

    # -- disposition wire ---------------------------------------------------

    @tool
    def export_inspection_disposition(
        self,
        operation: Literal["ISSUE", "CORRECT", "RESOLVE_RETAIN", "VOID"],
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        disposition_id: Optional[str] = None,
        condemned_count: Optional[int] = None,
        condemnation_reason_code: Optional[CondemnationCode] = None,
        condition_tally: Optional[List[Dict[str, Union[str, int]]]] = None,
        final_status: Optional[Literal["PASS", "CONDEMN"]] = None,
        void_reason: Optional[str] = None,
        replaces_disposition_id: Optional[str] = None,
    ) -> dict:
        """Issue or amend the versioned inspection_disposition wire to Broadkill Processing.

        ISSUE produces version 1 for a current PRESENTED lot version that has both ante- and
        post-mortem findings and no non-VOID disposition, setting status to the severity of the
        findings. CORRECT adds a version for a wrong condemned count or reason, keeping status,
        request version, inspection date, disposition time, inspector and record number.
        RESOLVE_RETAIN finalises a RETAIN as PASS or CONDEMN with a new determination time. VOID
        retires a disposition permanently with a reason. A PASS is a regulatory finding only: it
        transfers no custody, releases no product and sets no production schedule.

        Args:
            operation: ISSUE, CORRECT, RESOLVE_RETAIN or VOID.
            request_id: Required for ISSUE: the presentation identifier.
            request_version: Required for ISSUE: the exact presentation version.
            disposition_id: Required for CORRECT, RESOLVE_RETAIN and VOID.
            condemned_count: Required for CORRECT and RESOLVE_RETAIN; 0 through the presented head count.
            condemnation_reason_code: Required for CORRECT and RESOLVE_RETAIN when condemned_count is greater than 0; null when 0. Any supplied value must be an active catalog code.
            condition_tally: Optional for CORRECT and RESOLVE_RETAIN; entries with condition_code and positive count summing to condemned_count. Omitted stores one reason/count entry, or none when the count is 0.
            final_status: Required for RESOLVE_RETAIN: PASS or CONDEMN.
            void_reason: Required for VOID; must be non-empty.
            replaces_disposition_id: ISSUE only. Names a VOID disposition that no other record already replaces; omitted links the latest unreferenced VOID for the same presentation version, otherwise null.

        Returns:
            The agreed flat wire record for the new version with disposition_id,
            disposition_version, status and the cited request_id and request_version; refusals return
            success false and write nothing.
        """
        try:
            if not isinstance(operation, str) or operation not in DISPOSITION_OPERATIONS:
                raise _Refusal(
                    "INVALID_OPERATION",
                    "operation must be ISSUE, CORRECT, RESOLVE_RETAIN or VOID",
                    "operation",
                )
            if final_status is not None:
                final_status = _as_choice(
                    final_status,
                    "final_status",
                    ("PASS", "CONDEMN"),
                    code="INVALID_FINAL_STATUS",
                )
            if condemnation_reason_code is not None:
                catalog = self.config.condemnation_reasons
                if (
                    not isinstance(condemnation_reason_code, str)
                    or condemnation_reason_code not in catalog
                    or not catalog[condemnation_reason_code].active
                ):
                    raise _Refusal(
                        "INVALID_CONDEMNATION_REASON",
                        f"condemnation_reason_code {condemnation_reason_code!r} is not an active condemnation reason "
                        f"in this desk's catalog; accepted codes are {sorted(catalog)}",
                        "condemnation_reason_code",
                    )
            if void_reason is not None and not isinstance(void_reason, str):
                raise _Refusal("MISSING_VOID_REASON", "void_reason must be a non-empty reason", "void_reason")
            data = {
                "request_id": request_id,
                "request_version": request_version,
                "disposition_id": disposition_id,
                "condemned_count": condemned_count,
                "condemnation_reason_code": condemnation_reason_code,
                "condition_tally": condition_tally,
                "final_status": final_status,
                "void_reason": void_reason,
                "replaces_disposition_id": replaces_disposition_id,
            }
            if operation == "ISSUE":
                return self._issue_disposition(data)
            if operation == "CORRECT":
                return self._correct_disposition(data)
            if operation == "RESOLVE_RETAIN":
                return self._resolve_retain(data)
            return self._void_disposition(data)
        except _Refusal as refusal:
            return refusal.payload()

    def _issue_disposition(self, data: dict) -> dict:
        if data.get("request_id") is None:
            raise _Refusal("MISSING_PARAMETER", "request_id is required for ISSUE", "request_id")
        if data.get("request_version") is None:
            raise _Refusal("MISSING_PARAMETER", "request_version is required for ISSUE", "request_version")
        presentation = self._editable_presentation(data.get("request_id"), data.get("request_version"))
        worksheet = self.config.worksheets.get(_key(presentation.request_id, presentation.request_version))
        if worksheet is None or worksheet.antemortem_result is None or worksheet.postmortem_result is None:
            raise _Refusal(
                "MISSING_FINDINGS",
                "both ante-mortem and post-mortem findings must be recorded before a disposition is issued",
                "request_version",
            )
        if worksheet.condemned_count is None:
            raise _Refusal(
                "MISSING_FINDINGS",
                "the post-mortem condemned count must be recorded before a disposition is issued",
                "condemned_count",
            )
        count = worksheet.condemned_count
        reason = self._validate_count_reason(presentation.birds_presented, count, worksheet.condemnation_reason_code)
        status = self._severity(worksheet.antemortem_result, worksheet.postmortem_result)
        inspector_id = self._signed_in_inspector()
        now = self._now()
        inspection_date = _eastern(now).date()
        disposition_id, record_number = self._next_disposition_identity(inspection_date)

        requested_replacement = data.get("replaces_disposition_id")
        if requested_replacement is not None:
            replacement = self._validate_replacement(requested_replacement)
        else:
            replacement = self._auto_replacement(presentation.request_id, presentation.request_version)

        record = InspectionDisposition(
            disposition_id=disposition_id,
            disposition_version=1,
            status=status,
            supersedes_version=None,
            replaces_disposition_id=replacement,
            void_reason=None,
            request_id=presentation.request_id,
            request_version=presentation.request_version,
            lot_id=presentation.lot_id,
            establishment_number=presentation.establishment_number,
            antemortem_result=worksheet.antemortem_result,
            postmortem_result=worksheet.postmortem_result,
            condemned_count=count,
            condemnation_reason_code=reason,
            inspection_record_number=record_number,
            inspector_id=inspector_id,
            inspection_date=inspection_date.isoformat(),
            disposition_time=self.config.current_time,
            issued_at=self.config.current_time,
        )
        self.config.dispositions[_key(record.disposition_id, record.disposition_version)] = record
        return _disposition_wire(record)

    def _current_disposition_or_refuse(self, data: dict) -> InspectionDisposition:
        disposition_id = _as_str(data.get("disposition_id"), "disposition_id")
        current = self._current_dispositions().get(disposition_id)
        if current is None:
            raise _Refusal(
                "DISPOSITION_NOT_FOUND",
                f"disposition_id {disposition_id} was not issued by this desk",
                "disposition_id",
            )
        if current.status == "VOID":
            raise _Refusal(
                "DISPOSITION_VOID",
                f"disposition_id {disposition_id} is VOID and takes no further versions",
                "disposition_id",
            )
        return current

    def _cited_presentation_or_refuse(self, disposition: InspectionDisposition) -> InspectionPresentation:
        presentation = self._get_presentation(disposition.request_id, disposition.request_version)
        if presentation is None:
            raise _Refusal(
                "PRESENTATION_NOT_FOUND",
                f"request_id {disposition.request_id} version {disposition.request_version} was not received",
                "request_version",
            )
        return presentation

    def _correct_disposition(self, data: dict) -> dict:
        current = self._current_disposition_or_refuse(data)
        presentation = self._cited_presentation_or_refuse(current)
        if data.get("condemned_count") is None:
            raise _Refusal("MISSING_PARAMETER", "condemned_count is required for CORRECT", "condemned_count")
        count = _as_int(data.get("condemned_count"), "condemned_count")
        reason = self._validate_count_reason(presentation.birds_presented, count, data.get("condemnation_reason_code"))
        entries = self._validate_tally(data.get("condition_tally"), count, reason)

        payload = current.model_dump()
        payload["disposition_version"] = current.disposition_version + 1
        payload["supersedes_version"] = current.disposition_version
        payload["condemned_count"] = count
        payload["condemnation_reason_code"] = reason
        payload["issued_at"] = self.config.current_time
        record = InspectionDisposition(**payload)

        new_worksheet = None
        worksheet_key = _key(current.request_id, current.request_version)
        worksheet = self.config.worksheets.get(worksheet_key)
        if worksheet is not None:
            worksheet_payload = worksheet.model_dump()
            worksheet_payload["condemned_count"] = count
            worksheet_payload["condemnation_reason_code"] = reason
            worksheet_payload["condition_tally"] = [entry.model_dump() for entry in entries]
            worksheet_payload["recorded_at"] = self.config.current_time
            new_worksheet = InspectionWorksheet(**worksheet_payload)

        self.config.dispositions[_key(record.disposition_id, record.disposition_version)] = record
        if new_worksheet is not None:
            self.config.worksheets[worksheet_key] = new_worksheet
        return _disposition_wire(record)

    def _resolve_retain(self, data: dict) -> dict:
        current = self._current_disposition_or_refuse(data)
        if current.status != "RETAIN":
            raise _Refusal(
                "DISPOSITION_NOT_RETAINED",
                f"disposition_id {current.disposition_id} is {current.status}; RESOLVE_RETAIN requires a current RETAIN",
                "disposition_id",
            )
        final_status = data.get("final_status")
        if final_status is None:
            raise _Refusal("INVALID_FINAL_STATUS", "final_status must be PASS or CONDEMN", "final_status")
        if not isinstance(final_status, str) or final_status not in ("PASS", "CONDEMN"):
            raise _Refusal("INVALID_FINAL_STATUS", "final_status must be PASS or CONDEMN", "final_status")
        presentation = self._cited_presentation_or_refuse(current)
        if data.get("condemned_count") is None:
            raise _Refusal("MISSING_PARAMETER", "condemned_count is required for RESOLVE_RETAIN", "condemned_count")
        count = _as_int(data.get("condemned_count"), "condemned_count")
        reason = self._validate_count_reason(presentation.birds_presented, count, data.get("condemnation_reason_code"))
        entries = self._validate_tally(data.get("condition_tally"), count, reason)

        worksheet_key = _key(current.request_id, current.request_version)
        worksheet = self.config.worksheets.get(worksheet_key)
        if worksheet is None:
            raise _Refusal(
                "MISSING_FINDINGS",
                "the local worksheet is required to finalise a RETAIN disposition",
                "request_version",
            )
        base_antemortem = worksheet.antemortem_result if worksheet.antemortem_result is not None else current.antemortem_result
        antemortem = final_status if base_antemortem == "RETAIN" else base_antemortem

        now = self._now()
        inspection_date = _eastern(now).date()
        payload = current.model_dump()
        payload["disposition_version"] = current.disposition_version + 1
        payload["supersedes_version"] = current.disposition_version
        payload["status"] = final_status
        payload["antemortem_result"] = antemortem
        payload["postmortem_result"] = final_status
        payload["condemned_count"] = count
        payload["condemnation_reason_code"] = reason
        payload["inspection_date"] = inspection_date.isoformat()
        payload["disposition_time"] = self.config.current_time
        payload["issued_at"] = self.config.current_time
        record = InspectionDisposition(**payload)

        worksheet_payload = worksheet.model_dump()
        worksheet_payload["antemortem_result"] = antemortem
        worksheet_payload["postmortem_result"] = final_status
        worksheet_payload["condemned_count"] = count
        worksheet_payload["condemnation_reason_code"] = reason
        worksheet_payload["condition_tally"] = [entry.model_dump() for entry in entries]
        worksheet_payload["recorded_at"] = self.config.current_time
        new_worksheet = InspectionWorksheet(**worksheet_payload)

        self.config.dispositions[_key(record.disposition_id, record.disposition_version)] = record
        self.config.worksheets[worksheet_key] = new_worksheet
        return _disposition_wire(record)

    def _void_disposition(self, data: dict) -> dict:
        current = self._current_disposition_or_refuse(data)
        void_reason = data.get("void_reason")
        if not isinstance(void_reason, str) or void_reason.strip() == "":
            raise _Refusal("MISSING_VOID_REASON", "void_reason must be a non-empty reason", "void_reason")
        payload = current.model_dump()
        payload["disposition_version"] = current.disposition_version + 1
        payload["supersedes_version"] = current.disposition_version
        payload["status"] = "VOID"
        payload["void_reason"] = void_reason
        payload["issued_at"] = self.config.current_time
        record = InspectionDisposition(**payload)
        self.config.dispositions[_key(record.disposition_id, record.disposition_version)] = record
        return _disposition_wire(record)


DATABASE_SCHEMA = [
    Establishment,
    CondemnationReason,
    Inspector,
    SharedFlockReference,
    InspectionPresentation,
    ConditionTallyEntry,
    InspectionWorksheet,
    InspectionDisposition,
    DelmarvaPoultryInspectionState,
]

TOOL_CLASS = DelmarvaPoultryInspection
