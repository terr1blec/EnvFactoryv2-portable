"""NorthLoopDentalStudio - CAD design workspace for NorthLoop Dental Studio (STUDIO-007).

The studio receives versioned design orders from StoneArch Dental Lab (LAB-003),
records acceptance of one exact current order version, stages unsent design-file
drafts, and exports versioned digital design files (STL/PLY) back to the lab.
It holds no physical custody and makes no clinical decisions.
"""

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


ORDER_STATUSES = ("ORDERED", "CORRECTED", "CANCELLED")
REVISION_REASONS = ("INITIAL", "FIT", "MARGIN", "SHADE", "OTHER")
MATERIALS = ("ZIRCONIA", "LITHIUM_DISILICATE", "PFM", "HYBRID_CERAMIC")
SHADES = ("A1", "A2", "A3", "A3_5", "B1", "B2", "C1", "C2", "D2")
FILE_FORMATS = ("STL", "PLY")
FILE_STATUSES = ("DESIGNED", "REVISED")
DRAFT_STATUSES = ("OPEN", "EXPORTED", "DISCARDED")

STUDIO_ID = "STUDIO-007"
LAB_ID = "LAB-003"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
)

_ORDER_WIRE_FIELDS = (
    "design_order_id",
    "design_order_version",
    "supersedes_version",
    "status",
    "revision_reason",
    "case_id",
    "case_version",
    "lab_id",
    "material",
    "shade",
    "units",
    "design_due_date",
    "requested_at",
)

_FILE_WIRE_FIELDS = (
    "design_file_id",
    "design_file_version",
    "supersedes_version",
    "status",
    "design_order_id",
    "design_order_version",
    "case_id",
    "case_version",
    "studio_id",
    "file_format",
    "design_units",
    "designed_at",
)


def _parse_date(value: str) -> Optional[date]:
    """Return the calendar date for a strict YYYY-MM-DD string, else None."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _parse_timestamp(value: str) -> Optional[datetime]:
    """Return the aware datetime for an ISO 8601 UTC wire timestamp, else None."""
    if not isinstance(value, str) or not _TS_RE.match(value):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _format_utc(moment: datetime) -> str:
    """Render an aware datetime as an ISO 8601 UTC wire timestamp."""
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _is_int(value) -> bool:
    """True only for genuine integers (booleans are not integers here)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the refusal envelope."""
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _order_key(design_order_id: str, version: int) -> str:
    return f"{design_order_id}#v{version}"


def _file_key(design_file_id: str, version: int) -> str:
    return f"{design_file_id}#v{version}"


class NetworkParty(BaseModel):
    """Reference row for a network identity used on studio wires."""

    party_id: Literal["LAB-003", "STUDIO-007"] = Field(
        description="Network party identifier: LAB-003 (StoneArch Dental Lab) or STUDIO-007 (NorthLoop Dental Studio)."
    )
    display_name: str = Field(
        default="", description="Human readable party name, e.g. StoneArch Dental Lab."
    )
    party_role: Literal["LAB", "STUDIO"] = Field(
        default="LAB", description="Role of the party: LAB or STUDIO."
    )


class DesignOrder(BaseModel):
    """One received version of a lab-owned design order (wire record plus local receipt state)."""

    design_order_id: str = Field(
        description="Lab-assigned design-order lineage identifier, stable across versions."
    )
    design_order_version: int = Field(
        ge=1, description="Integer version starting at 1 and increasing by one per correction or cancellation."
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null for version 1; otherwise the immediately prior version of the same design_order_id.",
    )
    status: Literal["ORDERED", "CORRECTED", "CANCELLED"] = Field(
        description="ORDERED, CORRECTED or CANCELLED; a highest CANCELLED version ends the lineage's designing eligibility."
    )
    revision_reason: Literal["INITIAL", "FIT", "MARGIN", "SHADE", "OTHER"] = Field(
        description="INITIAL on the first version; FIT, MARGIN, SHADE or OTHER on correcting versions."
    )
    case_id: str = Field(description="Case lineage identifier; cannot change within one design_order_id.")
    case_version: int = Field(ge=1, description="Exact case version this order instructs; cannot change within one design_order_id.")
    lab_id: Literal["LAB-003"] = Field(description="Lab party identifier; always LAB-003 for this studio.")
    material: Literal["ZIRCONIA", "LITHIUM_DISILICATE", "PFM", "HYBRID_CERAMIC"] = Field(
        description="Requested restoration material."
    )
    shade: Literal["A1", "A2", "A3", "A3_5", "B1", "B2", "C1", "C2", "D2"] = Field(
        description="Requested VITA classical shade designation."
    )
    units: int = Field(ge=1, description="Number of units to design.")
    design_due_date: str = Field(description="Calendar design due date in America/Chicago, YYYY-MM-DD.")
    requested_at: str = Field(description="ISO 8601 UTC request timestamp; unchanged across versions of the lineage.")
    received_at: str = Field(default="", description="Studio-local ISO 8601 UTC receipt timestamp; not part of the wire.")
    is_current: bool = Field(
        default=False, description="True exactly for the highest design_order_version stored for the design_order_id."
    )

    @field_validator("design_due_date")
    @classmethod
    def _validate_due_date(cls, value: str) -> str:
        if _parse_date(value) is None:
            raise ValueError("design_due_date must be a calendar date in YYYY-MM-DD format")
        return value

    @field_validator("requested_at", "received_at")
    @classmethod
    def _validate_timestamps(cls, value: str) -> str:
        if _parse_timestamp(value) is None:
            raise ValueError("timestamp must be ISO 8601 with a UTC offset")
        return value


class DesignAcceptance(BaseModel):
    """Studio-local record that the designer took on one exact design-order version."""

    design_order_id: str = Field(default="", description="Design-order lineage accepted by the designer.")
    design_order_version: int = Field(
        default=1, ge=1, description="Exact order version accepted; acceptance never transfers to another version."
    )
    accepted_at: str = Field(default="", description="ISO 8601 UTC acceptance timestamp taken from current_time.")

    @field_validator("accepted_at")
    @classmethod
    def _validate_accepted_at(cls, value: str) -> str:
        if _parse_timestamp(value) is None:
            raise ValueError("accepted_at must be ISO 8601 with a UTC offset")
        return value


class DesignFileDraft(BaseModel):
    """Unsent studio-local staging record for one design export against an exact order version."""

    draft_id: str = Field(default="", description="Internal draft identity; never exported.")
    design_order_id: str = Field(default="", description="Design-order lineage the draft cites.")
    design_order_version: int = Field(default=1, ge=1, description="Exact cited order version.")
    file_format: Literal["STL", "PLY"] = Field(default="STL", description="Mesh interchange format: STL or PLY.")
    design_units: int = Field(default=1, ge=1, description="Count of units designed; must equal the cited order version's units.")
    status: Literal["OPEN", "EXPORTED", "DISCARDED"] = Field(
        default="OPEN", description="OPEN while staging, EXPORTED once a design file was sent, DISCARDED if abandoned."
    )
    created_at: str = Field(default="", description="ISO 8601 UTC creation timestamp.")
    updated_at: str = Field(default="", description="ISO 8601 UTC last-update timestamp.")
    discarded_at: Optional[str] = Field(default=None, description="ISO 8601 UTC discard timestamp, else null.")

    @field_validator("created_at", "updated_at")
    @classmethod
    def _validate_timestamps(cls, value: str) -> str:
        if _parse_timestamp(value) is None:
            raise ValueError("draft timestamp must be ISO 8601 with a UTC offset")
        return value

    @field_validator("discarded_at")
    @classmethod
    def _validate_discarded_at(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and _parse_timestamp(value) is None:
            raise ValueError("discarded_at must be ISO 8601 with a UTC offset or null")
        return value


class DesignFile(BaseModel):
    """One exported version of a studio-owned digital design file (the outbound wire record)."""

    design_file_id: str = Field(description="Studio-owned design-file lineage identifier.")
    design_file_version: int = Field(ge=1, description="Integer version starting at 1 and increasing by one per export.")
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null on the first version; otherwise the immediately prior design_file_version of the same lineage.",
    )
    status: Literal["DESIGNED", "REVISED"] = Field(
        description="DESIGNED on the first export of a lineage, REVISED on every later export."
    )
    design_order_id: str = Field(description="Design-order lineage this file responds to; fixed within the lineage.")
    design_order_version: int = Field(ge=1, description="Exact order version this file responds to.")
    case_id: str = Field(description="Case lineage copied from the cited order; fixed within the lineage.")
    case_version: int = Field(ge=1, description="Case version copied from the cited order; fixed within the lineage.")
    studio_id: Literal["STUDIO-007"] = Field(default="STUDIO-007", description="Producing studio; always STUDIO-007.")
    file_format: Literal["STL", "PLY"] = Field(description="Mesh interchange format: STL or PLY.")
    design_units: int = Field(ge=1, description="Count of units designed; equals the cited order version's units.")
    designed_at: str = Field(description="ISO 8601 UTC export timestamp taken from current_time.")
    is_current: bool = Field(
        default=False, description="True exactly for the highest design_file_version stored for the design_file_id."
    )

    @field_validator("designed_at")
    @classmethod
    def _validate_designed_at(cls, value: str) -> str:
        if _parse_timestamp(value) is None:
            raise ValueError("designed_at must be ISO 8601 with a UTC offset")
        return value


def _default_design_orders() -> Dict[str, DesignOrder]:
    """Opening design order held by the studio: DES-2026-0033 v1, received but not yet accepted."""
    record = DesignOrder(
        design_order_id="DES-2026-0033",
        design_order_version=1,
        supersedes_version=None,
        status="ORDERED",
        revision_reason="INITIAL",
        case_id="CASE-2026-0412",
        case_version=1,
        lab_id=LAB_ID,
        material="ZIRCONIA",
        shade="A2",
        units=1,
        design_due_date="2026-07-23",
        requested_at="2026-07-20T13:40:00Z",
        received_at="2026-07-20T13:45:00Z",
        is_current=True,
    )
    return {_order_key(record.design_order_id, record.design_order_version): record}


def _default_network_parties() -> Dict[str, NetworkParty]:
    """Shared network identities this studio validates against."""
    lab = NetworkParty(party_id=LAB_ID, display_name="StoneArch Dental Lab", party_role="LAB")
    studio = NetworkParty(party_id=STUDIO_ID, display_name="NorthLoop Dental Studio", party_role="STUDIO")
    return {lab.party_id: lab, studio.party_id: studio}


class MainModel(BaseModel):
    """Complete state of the NorthLoop Dental Studio design workspace."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Studio clock; ISO 8601 timestamp the runtime advances. Tools never advance it.",
    )
    design_orders: Dict[str, DesignOrder] = Field(
        default_factory=_default_design_orders,
        description="Received design-order versions keyed by '<design_order_id>#v<version>'.",
    )
    acceptances: Dict[str, DesignAcceptance] = Field(
        default_factory=dict,
        description="Design acceptances keyed by '<design_order_id>#v<version>'.",
    )
    design_file_drafts: Dict[str, DesignFileDraft] = Field(
        default_factory=dict,
        description="Unsent design-file drafts keyed by draft_id.",
    )
    design_files: Dict[str, DesignFile] = Field(
        default_factory=dict,
        description="Exported design-file versions keyed by '<design_file_id>#v<version>'.",
    )
    network_parties: Dict[str, NetworkParty] = Field(
        default_factory=_default_network_parties,
        description="Static network reference rows keyed by party_id.",
    )
    design_file_seq: int = Field(
        default=170,
        ge=0,
        description="Last allocated DF-2026 numeric suffix; the next new lineage is formatted from the next value.",
    )
    draft_seq: int = Field(
        default=0,
        ge=0,
        description="Last allocated DFT- draft number.",
    )

    @field_validator("current_time")
    @classmethod
    def _validate_current_time(cls, value: str) -> str:
        if _parse_timestamp(value) is None:
            raise ValueError("current_time must be an ISO 8601 timestamp with a UTC offset")
        return value


AUTHORING_POLICY = {
    "seed": [
        "/design_orders",
        "/acceptances",
        "/design_file_drafts",
        "/design_files",
        "/network_parties",
    ],
    "advance": ["/design_orders"],
    "protected": [
        "/design_orders/*/design_order_id",
        "/design_orders/*/design_order_version",
        "/design_orders/*/requested_at",
        "/design_files/*/design_file_id",
        "/design_files/*/design_file_version",
        "/design_files/*/designed_at",
        "/acceptances/*/accepted_at",
    ],
    "collections": {
        "/design_file_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DFT-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check studio domain invariants for authored state; never mutates its inputs."""

    def fail(message: str) -> None:
        raise ValueError(message)

    orders = after.get("design_orders") or {}
    files = after.get("design_files") or {}
    acceptances = after.get("acceptances") or {}
    drafts = after.get("design_file_drafts") or {}

    # Committed history may never be rewritten or deleted.
    for key, old in (before.get("design_orders") or {}).items():
        new = orders.get(key)
        if new is None:
            fail(f"design order {key} cannot be removed; every received version stays readable")
        for field in _ORDER_WIRE_FIELDS:
            if old.get(field) != new.get(field):
                fail(
                    f"design order {key} field {field} is committed wire history: {old.get(field)!r} cannot become {new.get(field)!r}"
                )
    for key, old in (before.get("design_files") or {}).items():
        new = files.get(key)
        if new is None:
            fail(f"design file {key} is exported history and cannot be deleted; export a higher design_file_version instead")
        for field in _FILE_WIRE_FIELDS:
            if old.get(field) != new.get(field):
                fail(
                    f"design file {key} field {field} is committed wire history: {old.get(field)!r} cannot become {new.get(field)!r}"
                )
    for key, old in (before.get("acceptances") or {}).items():
        new = acceptances.get(key)
        if new is None:
            fail(f"acceptance {key} cannot be removed; acceptance history stays readable")
        if old.get("accepted_at") != new.get("accepted_at"):
            fail(f"acceptance {key} accepted_at {old.get('accepted_at')!r} cannot become {new.get('accepted_at')!r}")

    # Design-order lineages.
    lineages: Dict[str, List[dict]] = {}
    for key, record in orders.items():
        order_id = record.get("design_order_id")
        version = record.get("design_order_version")
        if key != _order_key(order_id, version):
            fail(f"design order entry {key} must be keyed '{_order_key(order_id, version)}'")
        expected = None if version == 1 else version - 1
        if record.get("supersedes_version") != expected:
            fail(
                f"design order {order_id} version {version} must set supersedes_version to {expected!r}, not {record.get('supersedes_version')!r}"
            )
        if record.get("lab_id") != LAB_ID:
            fail(f"design order {order_id} version {version} lab_id must be {LAB_ID}, not {record.get('lab_id')!r}")
        lineages.setdefault(order_id, []).append(record)
    for order_id, versions in lineages.items():
        versions.sort(key=lambda row: row["design_order_version"])
        anchor = versions[0]
        for record in versions:
            for field in ("case_id", "case_version", "lab_id", "requested_at"):
                if record.get(field) != anchor.get(field):
                    fail(
                        f"design order {order_id} version {record['design_order_version']} field {field}={record.get(field)!r} "
                        f"must match version {anchor['design_order_version']} value {anchor.get(field)!r}"
                    )
        top = versions[-1]["design_order_version"]
        for record in versions:
            want = record["design_order_version"] == top
            if bool(record.get("is_current")) != want:
                fail(
                    f"design order {order_id} version {record['design_order_version']} is_current must be {want} "
                    f"(highest stored version is {top})"
                )

    # Design-file lineages.
    file_lineages: Dict[str, List[dict]] = {}
    for key, record in files.items():
        file_id = record.get("design_file_id")
        version = record.get("design_file_version")
        if key != _file_key(file_id, version):
            fail(f"design file entry {key} must be keyed '{_file_key(file_id, version)}'")
        expected = None if version == 1 else version - 1
        if record.get("supersedes_version") != expected:
            fail(
                f"design file {file_id} version {version} must set supersedes_version to {expected!r}, not {record.get('supersedes_version')!r}"
            )
        if record.get("studio_id") != STUDIO_ID:
            fail(f"design file {file_id} version {version} studio_id must be {STUDIO_ID}, not {record.get('studio_id')!r}")
        if version == 1 and record.get("status") != "DESIGNED":
            fail(f"design file {file_id} version 1 status must be DESIGNED, not {record.get('status')!r}")
        if version > 1 and record.get("status") != "REVISED":
            fail(f"design file {file_id} version {version} status must be REVISED, not {record.get('status')!r}")
        file_lineages.setdefault(file_id, []).append(record)
    for file_id, versions in file_lineages.items():
        versions.sort(key=lambda row: row["design_file_version"])
        anchor = versions[0]
        for record in versions:
            for field in ("design_order_id", "case_id", "case_version", "studio_id"):
                if record.get(field) != anchor.get(field):
                    fail(
                        f"design file {file_id} version {record['design_file_version']} field {field}={record.get(field)!r} "
                        f"must match version {anchor['design_file_version']} value {anchor.get(field)!r}"
                    )
            order = orders.get(_order_key(record.get("design_order_id"), record.get("design_order_version")))
            if order is None:
                fail(
                    f"design file {file_id} version {record['design_file_version']} cites design order "
                    f"{record.get('design_order_id')} version {record.get('design_order_version')} which is not imported"
                )
            if record.get("case_id") != order.get("case_id") or record.get("case_version") != order.get("case_version"):
                fail(
                    f"design file {file_id} version {record['design_file_version']} cites case {record.get('case_id')} "
                    f"version {record.get('case_version')} but its order carries case {order.get('case_id')} "
                    f"version {order.get('case_version')}"
                )
            if record.get("design_units") != order.get("units"):
                fail(
                    f"design file {file_id} version {record['design_file_version']} design_units={record.get('design_units')!r} "
                    f"must equal design order {order.get('design_order_id')} version {order.get('design_order_version')} "
                    f"units={order.get('units')!r}"
                )
        top = versions[-1]["design_file_version"]
        for record in versions:
            want = record["design_file_version"] == top
            if bool(record.get("is_current")) != want:
                fail(
                    f"design file {file_id} version {record['design_file_version']} is_current must be {want} "
                    f"(highest stored version is {top})"
                )

    # Acceptances and drafts must point at received order versions.
    for key, record in acceptances.items():
        target = _order_key(record.get("design_order_id"), record.get("design_order_version"))
        if key != target:
            fail(f"acceptance entry {key} must be keyed '{target}'")
        if target not in orders:
            fail(
                f"acceptance {key} cites design order {record.get('design_order_id')} version "
                f"{record.get('design_order_version')} which is not imported"
            )
    for key, record in drafts.items():
        if key != record.get("draft_id"):
            fail(f"design file draft {key} must be keyed by its draft_id {record.get('draft_id')!r}")
        target = _order_key(record.get("design_order_id"), record.get("design_order_version"))
        order = orders.get(target)
        if order is None:
            fail(
                f"design file draft {key} cites design order {record.get('design_order_id')} version "
                f"{record.get('design_order_version')} which is not imported"
            )
        if record.get("status") == "OPEN" and record.get("design_units") != order.get("units"):
            fail(
                f"open design file draft {key} design_units={record.get('design_units')!r} must equal design order "
                f"{order.get('design_order_id')} version {order.get('design_order_version')} units={order.get('units')!r}"
            )


DATABASE_SCHEMA = [NetworkParty, DesignOrder, DesignAcceptance, DesignFileDraft, DesignFile, MainModel]


class NorthLoopDentalStudio:
    """CAD designer workspace for NorthLoop Dental Studio (STUDIO-007)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> str:
        """Studio clock as an ISO 8601 UTC wire timestamp."""
        moment = _parse_timestamp(self.config.current_time)
        if moment is None:
            raise ValueError("current_time is not a valid ISO 8601 timestamp")
        return _format_utc(moment)

    @staticmethod
    def _max_order_version(state: MainModel, design_order_id: str) -> Optional[int]:
        versions = [
            record.design_order_version
            for record in state.design_orders.values()
            if record.design_order_id == design_order_id
        ]
        return max(versions) if versions else None

    @classmethod
    def _order_is_current(cls, state: MainModel, record: DesignOrder) -> bool:
        return record.design_order_version == cls._max_order_version(state, record.design_order_id)

    @staticmethod
    def _max_file_version(state: MainModel, design_file_id: str) -> Optional[int]:
        versions = [
            record.design_file_version
            for record in state.design_files.values()
            if record.design_file_id == design_file_id
        ]
        return max(versions) if versions else None

    @classmethod
    def _file_is_current(cls, state: MainModel, record: DesignFile) -> bool:
        return record.design_file_version == cls._max_file_version(state, record.design_file_id)

    @classmethod
    def _acceptance_active(cls, state: MainModel, design_order_id: str, version: int) -> bool:
        record = state.design_orders.get(_order_key(design_order_id, version))
        if record is None:
            return False
        return record.status != "CANCELLED" and cls._order_is_current(state, record)

    @classmethod
    def _order_payload(cls, state: MainModel, record: DesignOrder) -> dict:
        payload = {
            "design_order_id": record.design_order_id,
            "design_order_version": record.design_order_version,
            "supersedes_version": record.supersedes_version,
            "status": record.status,
            "revision_reason": record.revision_reason,
            "case_id": record.case_id,
            "case_version": record.case_version,
            "lab_id": record.lab_id,
            "material": record.material,
            "shade": record.shade,
            "units": record.units,
            "design_due_date": record.design_due_date,
            "requested_at": record.requested_at,
            "received_at": record.received_at,
            "is_current": cls._order_is_current(state, record),
        }
        acceptance = state.acceptances.get(_order_key(record.design_order_id, record.design_order_version))
        if acceptance is None:
            payload["acceptance"] = None
        else:
            payload["acceptance"] = {
                "design_order_id": acceptance.design_order_id,
                "design_order_version": acceptance.design_order_version,
                "accepted_at": acceptance.accepted_at,
                "active": cls._acceptance_active(state, acceptance.design_order_id, acceptance.design_order_version),
            }
        return payload

    @classmethod
    def _file_payload(cls, state: MainModel, record: DesignFile) -> dict:
        return {
            "design_file_id": record.design_file_id,
            "design_file_version": record.design_file_version,
            "supersedes_version": record.supersedes_version,
            "status": record.status,
            "design_order_id": record.design_order_id,
            "design_order_version": record.design_order_version,
            "case_id": record.case_id,
            "case_version": record.case_version,
            "studio_id": record.studio_id,
            "file_format": record.file_format,
            "design_units": record.design_units,
            "designed_at": record.designed_at,
            "is_current": cls._file_is_current(state, record),
        }

    @staticmethod
    def _open_draft(state: MainModel, design_order_id: str, version: int) -> Optional[DesignFileDraft]:
        matches = [
            draft
            for draft in state.design_file_drafts.values()
            if draft.design_order_id == design_order_id
            and draft.design_order_version == version
            and draft.status == "OPEN"
        ]
        if not matches:
            return None
        matches.sort(key=lambda draft: draft.draft_id)
        return matches[0]

    def _commit(self, candidate: MainModel) -> Optional[dict]:
        """Validate a candidate state; return an error envelope instead of installing it when invalid."""
        try:
            validate_authoring(self.config.model_dump(), candidate.model_dump(), "tool")
        except ValueError as exc:
            return _error("state_invariant_violation", str(exc))
        self.config = candidate
        return None

    # -------------------------------------------------------------------- tools

    @tool
    def import_design_order(
        self,
        design_order_id: str,
        design_order_version: int,
        supersedes_version: Optional[int],
        status: Literal["ORDERED", "CORRECTED", "CANCELLED"],
        revision_reason: Literal["INITIAL", "FIT", "MARGIN", "SHADE", "OTHER"],
        case_id: str,
        case_version: int,
        lab_id: str,
        material: Literal["ZIRCONIA", "LITHIUM_DISILICATE", "PFM", "HYBRID_CERAMIC"],
        shade: Literal["A1", "A2", "A3", "A3_5", "B1", "B2", "C1", "C2", "D2"],
        units: int,
        design_due_date: str,
        requested_at: str,
    ) -> dict:
        """Receive one complete design-order wire version from StoneArch Dental Lab.

        Stores the version verbatim, recomputes currentness for the lineage (highest integer
        design_order_version wins; an older version arriving later is kept as history), and
        leaves acceptance null so the designer must accept the version before designing.
        An exact duplicate, a same-version value conflict, an identity change within the
        lineage, or any version above a CANCELLED head is refused without a write.

        Args:
            design_order_id: Lab-assigned lineage identifier, stable across versions.
            design_order_version: Integer version starting at 1.
            supersedes_version: Null for version 1, else the immediately prior version.
            status: ORDERED, CORRECTED or CANCELLED. Version 1 is ORDERED; later versions are CORRECTED or CANCELLED.
            revision_reason: INITIAL on version 1; FIT, MARGIN, SHADE or OTHER on corrections.
            case_id: Case lineage identifier; must match every version of this lineage.
            case_version: Exact case version; must match every version of this lineage.
            lab_id: Must be LAB-003 (StoneArch Dental Lab).
            material: ZIRCONIA, LITHIUM_DISILICATE, PFM or HYBRID_CERAMIC.
            shade: A1, A2, A3, A3_5, B1, B2, C1, C2 or D2.
            units: Number of units to design, at least 1.
            design_due_date: Design due date in America/Chicago as YYYY-MM-DD.
            requested_at: ISO 8601 UTC request timestamp, unchanged across the lineage.

        Returns:
            The stored version with all wire keys plus received_at, is_current and acceptance
            (null for a new version), or an error envelope naming the rejected field.
        """
        if not isinstance(design_order_id, str) or not design_order_id.strip():
            return _error("invalid_design_order_id", "design_order_id must be a non-empty string.", "design_order_id")
        if not _is_int(design_order_version) or design_order_version < 1:
            return _error(
                "invalid_design_order_version",
                "design_order_version must be an integer of at least 1.",
                "design_order_version",
            )
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _error(
                "invalid_supersedes_version",
                "supersedes_version must be null or an integer of at least 1.",
                "supersedes_version",
            )
        if status not in ORDER_STATUSES:
            return _error("invalid_status", "status must be ORDERED, CORRECTED or CANCELLED.", "status")
        if revision_reason not in REVISION_REASONS:
            return _error(
                "invalid_revision_reason",
                "revision_reason must be INITIAL, FIT, MARGIN, SHADE or OTHER.",
                "revision_reason",
            )
        if not isinstance(case_id, str) or not case_id.strip():
            return _error("invalid_case_id", "case_id must be a non-empty string.", "case_id")
        if not _is_int(case_version) or case_version < 1:
            return _error("invalid_case_version", "case_version must be an integer of at least 1.", "case_version")
        if lab_id != LAB_ID:
            return _error(
                "unknown_lab",
                f"lab_id must be {LAB_ID} (StoneArch Dental Lab); received {lab_id!r}.",
                "lab_id",
            )
        if material not in MATERIALS:
            return _error(
                "invalid_material",
                "material must be ZIRCONIA, LITHIUM_DISILICATE, PFM or HYBRID_CERAMIC.",
                "material",
            )
        if shade not in SHADES:
            return _error(
                "invalid_shade",
                "shade must be A1, A2, A3, A3_5, B1, B2, C1, C2 or D2.",
                "shade",
            )
        if not _is_int(units) or units < 1:
            return _error("invalid_units", "units must be an integer of at least 1.", "units")
        if _parse_date(design_due_date) is None:
            return _error(
                "invalid_design_due_date",
                "design_due_date must be a calendar date in YYYY-MM-DD format.",
                "design_due_date",
            )
        if _parse_timestamp(requested_at) is None:
            return _error(
                "invalid_requested_at",
                "requested_at must be an ISO 8601 timestamp carrying a UTC offset.",
                "requested_at",
            )

        if design_order_version == 1:
            if supersedes_version is not None:
                return _error(
                    "invalid_supersedes_version",
                    "design_order_version 1 must carry supersedes_version null.",
                    "supersedes_version",
                )
            if revision_reason != "INITIAL":
                return _error(
                    "invalid_revision_reason",
                    "design_order_version 1 must carry revision_reason INITIAL.",
                    "revision_reason",
                )
        else:
            if supersedes_version != design_order_version - 1:
                return _error(
                    "invalid_supersedes_version",
                    f"design_order_version {design_order_version} must carry supersedes_version "
                    f"{design_order_version - 1}.",
                    "supersedes_version",
                )
            if status == "ORDERED":
                return _error(
                    "invalid_status",
                    f"design_order_version {design_order_version} must be CORRECTED or CANCELLED.",
                    "status",
                )
            if status == "CORRECTED" and revision_reason == "INITIAL":
                return _error(
                    "invalid_revision_reason",
                    "A CORRECTED version must carry revision_reason FIT, MARGIN, SHADE or OTHER.",
                    "revision_reason",
                )

        existing = [
            record for record in self.config.design_orders.values() if record.design_order_id == design_order_id
        ]
        existing.sort(key=lambda record: record.design_order_version)
        if existing:
            anchor = existing[0]
            for name, incoming, agreed in (
                ("case_id", case_id, anchor.case_id),
                ("case_version", case_version, anchor.case_version),
                ("lab_id", lab_id, anchor.lab_id),
                ("requested_at", requested_at, anchor.requested_at),
            ):
                if incoming != agreed:
                    return _error(
                        "design_order_identity_mismatch",
                        f"Design order {design_order_id} field {name}={incoming!r} must match {agreed!r}, "
                        "already transmitted for this lineage; a new case or case version needs a new design_order_id.",
                        name,
                    )
            same = [record for record in existing if record.design_order_version == design_order_version]
            if same:
                prior = same[0]
                identical = (
                    prior.supersedes_version == supersedes_version
                    and prior.status == status
                    and prior.revision_reason == revision_reason
                    and prior.case_id == case_id
                    and prior.case_version == case_version
                    and prior.lab_id == lab_id
                    and prior.material == material
                    and prior.shade == shade
                    and prior.units == units
                    and prior.design_due_date == design_due_date
                    and prior.requested_at == requested_at
                )
                if identical:
                    return _error(
                        "duplicate_design_order",
                        f"Design order {design_order_id} version {design_order_version} has already been "
                        "imported with identical values.",
                        "design_order_version",
                    )
                return _error(
                    "design_order_version_conflict",
                    f"Design order {design_order_id} version {design_order_version} is already stored with "
                    "different values; a correction needs a higher design_order_version.",
                    "design_order_version",
                )
            head = existing[-1]
            if head.status == "CANCELLED" and design_order_version > head.design_order_version:
                return _error(
                    "design_order_lineage_cancelled",
                    f"Design order {design_order_id} version {head.design_order_version} is CANCELLED, which ends "
                    "this lineage; the lab must issue a new design_order_id.",
                    "design_order_id",
                )

        candidate = self.config.model_copy(deep=True)
        record = DesignOrder(
            design_order_id=design_order_id,
            design_order_version=design_order_version,
            supersedes_version=supersedes_version,
            status=status,
            revision_reason=revision_reason,
            case_id=case_id,
            case_version=case_version,
            lab_id=LAB_ID,
            material=material,
            shade=shade,
            units=units,
            design_due_date=design_due_date,
            requested_at=requested_at,
            received_at=self._now(),
            is_current=False,
        )
        candidate.design_orders[_order_key(design_order_id, design_order_version)] = record
        top_version = max(
            row.design_order_version
            for row in candidate.design_orders.values()
            if row.design_order_id == design_order_id
        )
        for row in candidate.design_orders.values():
            if row.design_order_id == design_order_id:
                row.is_current = row.design_order_version == top_version

        failure = self._commit(candidate)
        if failure is not None:
            return failure
        return self._order_payload(
            self.config, self.config.design_orders[_order_key(design_order_id, design_order_version)]
        )

    @tool
    def list_design_orders(
        self,
        design_order_id: Optional[str] = None,
        case_id: Optional[str] = None,
        case_version: Optional[int] = None,
        status: Optional[Literal["ORDERED", "CORRECTED", "CANCELLED"]] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List every received design-order version with full wire values, currentness and acceptance state.

        Read-only. Items are ordered by design_order_id ascending then design_order_version
        descending, filtered by any supplied identifier, status or currentness. Acceptance is
        null until record_design_acceptance runs for that exact version; a superseded or
        cancelled version keeps its acceptance with active=false.

        Args:
            design_order_id: Exact lineage filter.
            case_id: Exact case lineage filter.
            case_version: Exact case version filter.
            status: ORDERED, CORRECTED or CANCELLED filter.
            current_only: When true, return only versions that are current for their lineage.
            page: One-based result page, default 1.
            page_size: Results per page, default 20, maximum 100.

        Returns:
            An object with items (wire keys plus received_at, is_current, acceptance), the echoed
            page and page_size, and total matching versions for cursor navigation.
        """
        if not _is_int(page) or page < 1:
            return _error("invalid_pagination", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error("invalid_pagination", "page_size must be an integer between 1 and 100.", "page_size")
        if not isinstance(current_only, bool):
            return _error("invalid_current_only", "current_only must be true or false.", "current_only")
        if design_order_id is not None and not isinstance(design_order_id, str):
            return _error("invalid_design_order_id", "design_order_id must be a string.", "design_order_id")
        if case_id is not None and not isinstance(case_id, str):
            return _error("invalid_case_id", "case_id must be a string.", "case_id")
        if case_version is not None and not _is_int(case_version):
            return _error("invalid_case_version", "case_version must be an integer.", "case_version")
        if status is not None and status not in ORDER_STATUSES:
            return _error("invalid_status", "status must be ORDERED, CORRECTED or CANCELLED.", "status")

        records = list(self.config.design_orders.values())
        if design_order_id is not None:
            records = [record for record in records if record.design_order_id == design_order_id]
        if case_id is not None:
            records = [record for record in records if record.case_id == case_id]
        if case_version is not None:
            records = [record for record in records if record.case_version == case_version]
        if status is not None:
            records = [record for record in records if record.status == status]
        if current_only:
            records = [record for record in records if self._order_is_current(self.config, record)]
        records.sort(key=lambda record: (record.design_order_id, -record.design_order_version))

        total = len(records)
        start = (page - 1) * page_size
        window = records[start : start + page_size]
        return {
            "items": [self._order_payload(self.config, record) for record in window],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @tool
    def record_design_acceptance(self, design_order_id: str, design_order_version: int) -> dict:
        """Accept one exact current, non-cancelled design-order version so design work may start.

        Acceptance is bound to that single version and is the only precondition for saving a
        draft or exporting a design file. A later correction or cancellation leaves this
        acceptance readable but inactive, requiring fresh acceptance of the new current
        version. Re-accepting an already accepted version returns the original record.

        Args:
            design_order_id: Lineage identifier from list_design_orders.
            design_order_version: Exact current version from list_design_orders.

        Returns:
            The acceptance with design_order_id, design_order_version, accepted_at and active
            (true while that version is still the lineage's current non-cancelled version), or
            an error envelope when the version is missing, superseded or cancelled.
        """
        if not isinstance(design_order_id, str) or not design_order_id.strip():
            return _error("invalid_design_order_id", "design_order_id must be a non-empty string.", "design_order_id")
        if not _is_int(design_order_version) or design_order_version < 1:
            return _error(
                "invalid_design_order_version",
                "design_order_version must be an integer of at least 1.",
                "design_order_version",
            )

        key = _order_key(design_order_id, design_order_version)
        record = self.config.design_orders.get(key)
        if record is None:
            return _error(
                "design_order_not_found",
                f"Design order {design_order_id} version {design_order_version} has not been imported; "
                "import it before accepting it.",
                "design_order_version",
            )
        if not self._order_is_current(self.config, record):
            current = self._max_order_version(self.config, design_order_id)
            return _error(
                "design_order_not_current",
                f"Design order {design_order_id} version {design_order_version} is superseded by version "
                f"{current}; accept the current version instead.",
                "design_order_version",
            )
        if record.status == "CANCELLED":
            return _error(
                "design_order_cancelled",
                f"Design order {design_order_id} version {design_order_version} is CANCELLED and cannot be accepted.",
                "status",
            )

        existing = self.config.acceptances.get(key)
        if existing is not None:
            return {
                "design_order_id": existing.design_order_id,
                "design_order_version": existing.design_order_version,
                "accepted_at": existing.accepted_at,
                "active": self._acceptance_active(self.config, design_order_id, design_order_version),
            }

        candidate = self.config.model_copy(deep=True)
        candidate.acceptances[key] = DesignAcceptance(
            design_order_id=design_order_id,
            design_order_version=design_order_version,
            accepted_at=self._now(),
        )
        failure = self._commit(candidate)
        if failure is not None:
            return failure
        acceptance = self.config.acceptances[key]
        return {
            "design_order_id": acceptance.design_order_id,
            "design_order_version": acceptance.design_order_version,
            "accepted_at": acceptance.accepted_at,
            "active": self._acceptance_active(self.config, design_order_id, design_order_version),
        }

    @tool
    def save_design_file_draft(
        self,
        design_order_id: str,
        design_order_version: int,
        file_format: Literal["STL", "PLY"],
        design_units: int,
    ) -> dict:
        """Create or update the unsent design-file draft for the current accepted order version.

        The draft stays local: nothing reaches the lab until export_design_file runs. Saving
        again for the same order version overwrites the open draft (keeping created_at) so a
        format or unit-count mistake can be fixed before sending. A past design due date never
        blocks saving. No wire is emitted.

        Args:
            design_order_id: Lineage identifier of the accepted order.
            design_order_version: Exact current, accepted order version.
            file_format: Mesh interchange format, STL or PLY.
            design_units: Count of units designed; must equal the order version's units.

        Returns:
            The draft with design_order_id, design_order_version, file_format, design_units,
            status OPEN, created_at and updated_at, or an error envelope leaving the draft unchanged.
        """
        if not isinstance(design_order_id, str) or not design_order_id.strip():
            return _error("invalid_design_order_id", "design_order_id must be a non-empty string.", "design_order_id")
        if not _is_int(design_order_version) or design_order_version < 1:
            return _error(
                "invalid_design_order_version",
                "design_order_version must be an integer of at least 1.",
                "design_order_version",
            )
        if file_format not in FILE_FORMATS:
            return _error("invalid_file_format", "file_format must be STL or PLY.", "file_format")

        key = _order_key(design_order_id, design_order_version)
        record = self.config.design_orders.get(key)
        if record is None:
            return _error(
                "design_order_not_found",
                f"Design order {design_order_id} version {design_order_version} has not been imported.",
                "design_order_version",
            )
        if not self._order_is_current(self.config, record):
            current = self._max_order_version(self.config, design_order_id)
            return _error(
                "design_order_not_current",
                f"Design order {design_order_id} version {design_order_version} is superseded by version "
                f"{current}; design against the current version.",
                "design_order_version",
            )
        if record.status == "CANCELLED":
            return _error(
                "design_order_cancelled",
                f"Design order {design_order_id} version {design_order_version} is CANCELLED; no design may be staged for it.",
                "status",
            )
        if key not in self.config.acceptances:
            return _error(
                "acceptance_missing",
                f"Design order {design_order_id} version {design_order_version} has not been accepted; "
                "call record_design_acceptance first.",
                "design_order_version",
            )
        if not _is_int(design_units) or design_units < 1 or design_units != record.units:
            return _error(
                "design_units_mismatch",
                f"design_units must equal design order {design_order_id} version {design_order_version} "
                f"units={record.units}.",
                "design_units",
            )

        candidate = self.config.model_copy(deep=True)
        now = self._now()
        draft = self._open_draft(candidate, design_order_id, design_order_version)
        if draft is None:
            seq = candidate.draft_seq
            while True:
                seq += 1
                draft_id = f"DFT-{seq:04d}"
                if draft_id not in candidate.design_file_drafts:
                    break
            candidate.draft_seq = seq
            draft = DesignFileDraft(
                draft_id=draft_id,
                design_order_id=design_order_id,
                design_order_version=design_order_version,
                file_format=file_format,
                design_units=design_units,
                status="OPEN",
                created_at=now,
                updated_at=now,
                discarded_at=None,
            )
            candidate.design_file_drafts[draft_id] = draft
        else:
            draft.file_format = file_format
            draft.design_units = design_units
            draft.updated_at = now

        failure = self._commit(candidate)
        if failure is not None:
            return failure
        saved = self._open_draft(self.config, design_order_id, design_order_version)
        return {
            "design_order_id": saved.design_order_id,
            "design_order_version": saved.design_order_version,
            "file_format": saved.file_format,
            "design_units": saved.design_units,
            "status": saved.status,
            "created_at": saved.created_at,
            "updated_at": saved.updated_at,
        }

    @tool
    def discard_design_file_draft(self, design_order_id: str, design_order_version: int) -> dict:
        """Discard the unsent open draft for one exact order version without emitting any wire.

        Only an OPEN draft can be discarded; an already exported draft is refused because the
        design file it produced is permanent, and exported design files are never affected.

        Args:
            design_order_id: Lineage identifier whose open draft is discarded.
            design_order_version: Exact order version whose open draft is discarded.

        Returns:
            design_order_id, design_order_version, status DISCARDED and discarded_at, or an error
            envelope when no open draft exists for that order version.
        """
        if not isinstance(design_order_id, str) or not design_order_id.strip():
            return _error("invalid_design_order_id", "design_order_id must be a non-empty string.", "design_order_id")
        if not _is_int(design_order_version) or design_order_version < 1:
            return _error(
                "invalid_design_order_version",
                "design_order_version must be an integer of at least 1.",
                "design_order_version",
            )

        draft = self._open_draft(self.config, design_order_id, design_order_version)
        if draft is None:
            other = [
                row
                for row in self.config.design_file_drafts.values()
                if row.design_order_id == design_order_id and row.design_order_version == design_order_version
            ]
            if any(row.status == "EXPORTED" for row in other):
                return _error(
                    "draft_already_exported",
                    f"The draft for design order {design_order_id} version {design_order_version} was already "
                    "exported; an exported design file is retired only by a higher design_file_version.",
                    "design_order_version",
                )
            if other:
                return _error(
                    "draft_not_open",
                    f"The draft for design order {design_order_id} version {design_order_version} is no longer open.",
                    "design_order_version",
                )
            return _error(
                "draft_not_found",
                f"No design-file draft exists for design order {design_order_id} version {design_order_version}.",
                "design_order_version",
            )

        candidate = self.config.model_copy(deep=True)
        now = self._now()
        target = candidate.design_file_drafts[draft.draft_id]
        target.status = "DISCARDED"
        target.discarded_at = now
        target.updated_at = now

        failure = self._commit(candidate)
        if failure is not None:
            return failure
        discarded = self.config.design_file_drafts[draft.draft_id]
        return {
            "design_order_id": discarded.design_order_id,
            "design_order_version": discarded.design_order_version,
            "status": discarded.status,
            "discarded_at": discarded.discarded_at,
        }

    @tool
    def export_design_file(
        self,
        design_order_id: str,
        design_order_version: int,
        design_file_id: Optional[str] = None,
    ) -> dict:
        """Export the open draft as a complete versioned design-file wire to StoneArch Dental Lab.

        The order version must be current, ORDERED or CORRECTED, accepted, and the draft's unit
        count must equal the order's units. Omitting design_file_id starts a new DF-2026 lineage
        (status DESIGNED, supersedes_version null) and is refused if a lineage already exists for
        that design order; supplying an existing lineage of the same order, case and case version
        emits the next REVISED version superseding the previous one. The draft becomes EXPORTED.

        Args:
            design_order_id: Lineage identifier whose open draft is exported.
            design_order_version: Exact current accepted order version to respond to.
            design_file_id: Existing lineage to revise; omit to let the studio allocate a new DF-2026-#### lineage.

        Returns:
            The 12 design-file wire keys (design_file_id, design_file_version, supersedes_version,
            status, design_order_id, design_order_version, case_id, case_version, studio_id,
            file_format, design_units, designed_at), or an error envelope leaving the draft untouched.
        """
        if not isinstance(design_order_id, str) or not design_order_id.strip():
            return _error("invalid_design_order_id", "design_order_id must be a non-empty string.", "design_order_id")
        if not _is_int(design_order_version) or design_order_version < 1:
            return _error(
                "invalid_design_order_version",
                "design_order_version must be an integer of at least 1.",
                "design_order_version",
            )
        if design_file_id is not None and (not isinstance(design_file_id, str) or not design_file_id.strip()):
            return _error(
                "invalid_design_file_id",
                "design_file_id must be an existing DF-2026-#### lineage identifier, or omitted to allocate a new one.",
                "design_file_id",
            )

        key = _order_key(design_order_id, design_order_version)
        record = self.config.design_orders.get(key)
        if record is None:
            return _error(
                "design_order_not_found",
                f"Design order {design_order_id} version {design_order_version} has not been imported.",
                "design_order_version",
            )
        if not self._order_is_current(self.config, record):
            current = self._max_order_version(self.config, design_order_id)
            return _error(
                "design_order_not_current",
                f"Design order {design_order_id} version {design_order_version} is superseded by version "
                f"{current}; a design file must respond to the current order version.",
                "design_order_version",
            )
        if record.status == "CANCELLED":
            return _error(
                "design_order_cancelled",
                f"Design order {design_order_id} version {design_order_version} is CANCELLED; no design may be exported for it.",
                "status",
            )
        if key not in self.config.acceptances:
            return _error(
                "acceptance_missing",
                f"Design order {design_order_id} version {design_order_version} has not been accepted; "
                "call record_design_acceptance first.",
                "design_order_version",
            )
        draft = self._open_draft(self.config, design_order_id, design_order_version)
        if draft is None:
            return _error(
                "draft_not_found",
                f"No OPEN design-file draft exists for design order {design_order_id} version "
                f"{design_order_version}; save one with save_design_file_draft.",
                "design_order_version",
            )
        if not _is_int(draft.design_units) or draft.design_units != record.units:
            return _error(
                "design_units_mismatch",
                f"Draft design_units={draft.design_units} must equal design order {design_order_id} version "
                f"{design_order_version} units={record.units}.",
                "design_units",
            )

        candidate = self.config.model_copy(deep=True)
        if design_file_id is None:
            existing_for_order = sorted(
                {
                    row.design_file_id
                    for row in candidate.design_files.values()
                    if row.design_order_id == design_order_id
                }
            )
            if existing_for_order:
                return _error(
                    "design_file_lineage_exists",
                    f"Design file {existing_for_order[0]} already responds to design order {design_order_id}; "
                    "supply that design_file_id to export the next REVISED version.",
                    "design_file_id",
                )
            seq = candidate.design_file_seq
            while True:
                seq += 1
                new_file_id = f"DF-2026-{seq:04d}"
                if not any(row.design_file_id == new_file_id for row in candidate.design_files.values()):
                    break
            candidate.design_file_seq = seq
            file_id = new_file_id
            file_version = 1
            supersedes = None
            file_status = "DESIGNED"
        else:
            lineage = [row for row in candidate.design_files.values() if row.design_file_id == design_file_id]
            if not lineage:
                return _error(
                    "design_file_not_found",
                    f"Design file lineage {design_file_id} does not exist; omit design_file_id to allocate a new lineage.",
                    "design_file_id",
                )
            lineage.sort(key=lambda row: row.design_file_version)
            head = lineage[-1]
            if (
                head.design_order_id != design_order_id
                or head.case_id != record.case_id
                or head.case_version != record.case_version
            ):
                return _error(
                    "design_file_lineage_mismatch",
                    f"Design file {design_file_id} responds to design order {head.design_order_id} for case "
                    f"{head.case_id} version {head.case_version}; design order {design_order_id} for case "
                    f"{record.case_id} version {record.case_version} requires a new design_file_id.",
                    "design_file_id",
                )
            file_id = design_file_id
            file_version = head.design_file_version + 1
            supersedes = head.design_file_version
            file_status = "REVISED"

        now = self._now()
        exported = DesignFile(
            design_file_id=file_id,
            design_file_version=file_version,
            supersedes_version=supersedes,
            status=file_status,
            design_order_id=record.design_order_id,
            design_order_version=record.design_order_version,
            case_id=record.case_id,
            case_version=record.case_version,
            studio_id=STUDIO_ID,
            file_format=draft.file_format,
            design_units=draft.design_units,
            designed_at=now,
            is_current=True,
        )
        for row in candidate.design_files.values():
            if row.design_file_id == file_id:
                row.is_current = False
        candidate.design_files[_file_key(file_id, file_version)] = exported
        sent_draft = candidate.design_file_drafts[draft.draft_id]
        sent_draft.status = "EXPORTED"
        sent_draft.updated_at = now

        failure = self._commit(candidate)
        if failure is not None:
            return failure
        wire = self._file_payload(self.config, self.config.design_files[_file_key(file_id, file_version)])
        wire.pop("is_current", None)
        return wire

    @tool
    def list_design_files(
        self,
        design_file_id: Optional[str] = None,
        design_order_id: Optional[str] = None,
        case_id: Optional[str] = None,
        status: Optional[Literal["DESIGNED", "REVISED"]] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List every exported design-file version with full wire values, currentness and supersession links.

        Read-only. Items are ordered by design_file_id ascending then design_file_version
        descending; supersedes_version links each REVISED version to the one it replaced, and
        is_current marks the highest version of each lineage. Exported versions are never
        deleted, so history stays visible here.

        Args:
            design_file_id: Exact design-file lineage filter.
            design_order_id: Exact design-order lineage filter.
            case_id: Exact case lineage filter.
            status: DESIGNED or REVISED filter.
            current_only: When true, return only versions that are current for their lineage.
            page: One-based result page, default 1.
            page_size: Results per page, default 20, maximum 100.

        Returns:
            An object with items (the 12 wire keys plus is_current), the echoed page and page_size,
            and total matching versions for cursor navigation.
        """
        if not _is_int(page) or page < 1:
            return _error("invalid_pagination", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error("invalid_pagination", "page_size must be an integer between 1 and 100.", "page_size")
        if not isinstance(current_only, bool):
            return _error("invalid_current_only", "current_only must be true or false.", "current_only")
        if design_file_id is not None and not isinstance(design_file_id, str):
            return _error("invalid_design_file_id", "design_file_id must be a string.", "design_file_id")
        if design_order_id is not None and not isinstance(design_order_id, str):
            return _error("invalid_design_order_id", "design_order_id must be a string.", "design_order_id")
        if case_id is not None and not isinstance(case_id, str):
            return _error("invalid_case_id", "case_id must be a string.", "case_id")
        if status is not None and status not in FILE_STATUSES:
            return _error("invalid_status", "status must be DESIGNED or REVISED.", "status")

        records = list(self.config.design_files.values())
        if design_file_id is not None:
            records = [record for record in records if record.design_file_id == design_file_id]
        if design_order_id is not None:
            records = [record for record in records if record.design_order_id == design_order_id]
        if case_id is not None:
            records = [record for record in records if record.case_id == case_id]
        if status is not None:
            records = [record for record in records if record.status == status]
        if current_only:
            records = [record for record in records if self._file_is_current(self.config, record)]
        records.sort(key=lambda record: (record.design_file_id, -record.design_file_version))

        total = len(records)
        start = (page - 1) * page_size
        window = records[start : start + page_size]
        return {
            "items": [self._file_payload(self.config, record) for record in window],
            "page": page,
            "page_size": page_size,
            "total": total,
        }


TOOL_CLASS = NorthLoopDentalStudio
