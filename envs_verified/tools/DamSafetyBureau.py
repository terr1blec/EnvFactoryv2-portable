"""DamSafetyBureau: New Mexico dam-safety compliance console for Ocotillo Dam (NM-DS-0142)."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover
    from zoneinfo import ZoneInfo

    _DENVER_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    _DENVER_TZ = None


_WIRE_STATUSES = ("FINAL", "CORRECTED", "VOID")
_OPENING_TYPES = ("NOTICE_OF_DEFICIENCY", "ORDER_TO_REPAIR")
_CLOSING_TYPE = "DEFICIENCY_CLOSED"
_REVIEWER_ID = "INSP-001"
_OMITTED = "__OMITTED__"


# ---------------------------------------------------------------------------
# Errors and small validation helpers
# ---------------------------------------------------------------------------


class ToolError(Exception):
    """Domain refusal carrying the bureau's native error envelope payload."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _denver(moment: datetime) -> datetime:
    if _DENVER_TZ is not None:
        return moment.astimezone(_DENVER_TZ)
    return moment.astimezone(timezone(timedelta(hours=-7)))


def _text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ToolError("INVALID_INPUT", f"{field} must be a string.", field)
    if not value.strip():
        raise ToolError("INVALID_INPUT", f"{field} must be a non-empty string.", field)
    return value


def _integer(value: object, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError("INVALID_INPUT", f"{field} must be an integer >= {minimum}.", field)
    if value < minimum:
        raise ToolError("INVALID_INPUT", f"{field} must be an integer >= {minimum}.", field)
    return value


def _number(value: object, field: str, minimum: Optional[float] = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError("INVALID_INPUT", f"{field} must be a finite number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise ToolError("INVALID_INPUT", f"{field} must be a finite number.", field)
    if minimum is not None and number < minimum:
        raise ToolError("INVALID_INPUT", f"{field} must be >= {minimum}.", field)
    return number


def _calendar_date(value: object, field: str) -> date:
    text = _text(value, field)
    stripped = text.strip()
    try:
        if len(stripped) > 10 or "T" in stripped or "t" in stripped:
            return _denver(_parse_instant(stripped)).date()
        return datetime.strptime(stripped, "%Y-%m-%d").date()
    except ToolError:
        raise
    except Exception:
        raise ToolError(
            "INVALID_DATE",
            f"{field} must be a valid YYYY-MM-DD calendar date.",
            field,
        )


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class StateDamInventory(BaseModel):
    dam_id: str
    dam_name: str
    owner_id: str
    owner_name: str
    hazard_class: Literal["LOW", "SIGNIFICANT", "HIGH"]
    spillway_crest_elevation_ft: float
    normal_pool_elevation_ft: float
    datum: str


class Inspector(BaseModel):
    inspector_id: str
    role: str
    credential_status: str


class InspectionFiling(BaseModel):
    filing_id: str
    version: int = Field(ge=1)
    prior_version: Optional[int] = None
    status: Literal["FINAL", "CORRECTED", "VOID"]
    void_reason: Optional[str] = None
    dam_id: str
    owner_id: str
    filing_type: Literal["PERIODIC_INSPECTION"]
    report_id: str
    report_version: int = Field(ge=1)
    assessment_id: str
    assessment_version: int = Field(ge=1)
    inspection_date: str
    submitted_date: str


class RepairVerification(BaseModel):
    verification_id: str
    version: int = Field(ge=1)
    prior_version: Optional[int] = None
    status: Literal["FINAL", "CORRECTED", "VOID"]
    void_reason: Optional[str] = None
    verification_request_id: str
    verification_request_version: int = Field(ge=1)
    dam_id: str
    deficiency_id: str
    completion_id: str
    completion_version: int = Field(ge=1)
    verification_date: str
    verification_result: Literal["DEFICIENCY_REPAIRED", "REPAIR_INCOMPLETE"]
    post_repair_seepage_gpm: float
    recommendation: str


class ComplianceDetermination(BaseModel):
    determination_id: str
    version: int = Field(ge=1)
    prior_version: Optional[int] = None
    status: Literal["FINAL", "CORRECTED", "VOID"]
    void_reason: Optional[str] = None
    dam_id: str
    owner_id: str
    filing_id: str
    filing_version: int = Field(ge=1)
    deficiency_id: Optional[str] = None
    determination_type: Literal[
        "ACCEPTED", "NOTICE_OF_DEFICIENCY", "ORDER_TO_REPAIR", "DEFICIENCY_CLOSED"
    ]
    required_action: Optional[str] = None
    required_action_due_date: Optional[str] = None
    pool_restriction_elevation_ft: Optional[float] = None
    determination_date: str


class ComplianceReview(BaseModel):
    review_id: str
    review_kind: Literal["FILING", "VERIFICATION"]
    reviewer_id: str
    review_timestamp: str
    filing_id: str
    filing_version: int = Field(ge=1)
    verification_id: Optional[str] = None
    verification_version: Optional[int] = None
    deficiency_id: Optional[str] = None
    proposed_determination_type: Literal[
        "ACCEPTED", "NOTICE_OF_DEFICIENCY", "ORDER_TO_REPAIR", "DEFICIENCY_CLOSED"
    ]
    proposed_required_action: Optional[str] = None
    proposed_required_action_due_date: Optional[str] = None
    proposed_pool_restriction_elevation_ft: Optional[float] = None
    consumed_by_determination_id: Optional[str] = None
    consumed_at: Optional[str] = None


class DeficiencyRecord(BaseModel):
    deficiency_id: str
    dam_id: str
    origin_filing_id: str
    origin_filing_version: int = Field(ge=1)
    status: Literal["OPEN", "CLOSED", "INACTIVE"]
    current_open_determination_id: Optional[str] = None
    closure_determination_id: Optional[str] = None
    closure_supporting_verification_id: Optional[str] = None


def _default_inventory() -> Dict[str, StateDamInventory]:
    row = StateDamInventory(
        dam_id="NM-DS-0142",
        dam_name="Ocotillo Dam",
        owner_id="OID-014",
        owner_name="Cebolla Irrigation District",
        hazard_class="HIGH",
        spillway_crest_elevation_ft=6116.0,
        normal_pool_elevation_ft=6113.5,
        datum="NAVD88",
    )
    return {row.dam_id: row}


def _default_inspectors() -> Dict[str, Inspector]:
    rows = [
        Inspector(
            inspector_id="INSP-001",
            role="Dam Safety Engineer",
            credential_status="New Mexico PE, active",
        ),
        Inspector(
            inspector_id="INSP-002",
            role="Dam Safety Engineer",
            credential_status="New Mexico PE, active",
        ),
        Inspector(
            inspector_id="INSP-003",
            role="Review Engineer",
            credential_status="New Mexico PE, active",
        ),
    ]
    return {row.inspector_id: row for row in rows}


class DamSafetyBureauState(BaseModel):
    current_time: str = "2026-03-02T15:00:00+00:00"
    dam_inventory: Dict[str, StateDamInventory] = Field(default_factory=_default_inventory)
    inspectors: Dict[str, Inspector] = Field(default_factory=_default_inspectors)
    filings: Dict[str, Dict[int, InspectionFiling]] = Field(default_factory=dict)
    verifications: Dict[str, Dict[int, RepairVerification]] = Field(default_factory=dict)
    determinations: Dict[str, Dict[int, ComplianceDetermination]] = Field(default_factory=dict)
    reviews: Dict[str, ComplianceReview] = Field(default_factory=dict)
    deficiencies: Dict[str, DeficiencyRecord] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    StateDamInventory,
    Inspector,
    InspectionFiling,
    RepairVerification,
    ComplianceDetermination,
    ComplianceReview,
    DeficiencyRecord,
    DamSafetyBureauState,
]


AUTHORING_POLICY = {
    "seed": ["/dam_inventory", "/inspectors", "/filings", "/verifications"],
    "advance": ["/filings", "/verifications"],
    "protected": [
        "/dam_inventory/*/dam_id",
        "/dam_inventory/*/owner_id",
        "/dam_inventory/*/hazard_class",
        "/dam_inventory/*/spillway_crest_elevation_ft",
        "/dam_inventory/*/normal_pool_elevation_ft",
        "/dam_inventory/*/datum",
        "/determinations",
        "/reviews",
        "/deficiencies",
    ],
    "collections": {},
}


# ---------------------------------------------------------------------------
# Authoring invariants (Seed / Advance)
# ---------------------------------------------------------------------------


def _authoring_versions(collection: str, record_id: str, raw: object) -> Dict[int, dict]:
    if not isinstance(raw, dict):
        raise ValueError(
            f"{collection}/{record_id}: versions must be an object keyed by integer version."
        )
    out: Dict[int, dict] = {}
    for key, row in raw.items():
        try:
            number = int(key)
        except (TypeError, ValueError):
            raise ValueError(
                f"{collection}/{record_id}: version key {key!r} must be an integer >= 1."
            )
        if number < 1:
            raise ValueError(
                f"{collection}/{record_id}: version key {key!r} must be an integer >= 1."
            )
        if not isinstance(row, dict):
            raise ValueError(f"{collection}/{record_id} version {number}: must be an object.")
        out[number] = row
    return out


def _authoring_determination(
    record_id: str,
    version: int,
    row: dict,
    inventory: dict,
    filings: dict,
) -> None:
    label = f"determinations/{record_id} version {version}"
    dam = inventory.get(row.get("dam_id"))
    if dam is None:
        raise ValueError(
            f"{label}: dam_id {row.get('dam_id')!r} is not in the state dam inventory; "
            f"accepted dam_id is 'NM-DS-0142'."
        )
    if row.get("owner_id") != dam.get("owner_id"):
        raise ValueError(
            f"{label}: owner_id must match the state inventory owner "
            f"{dam.get('owner_id')!r}, got {row.get('owner_id')!r}."
        )
    filing_versions = _authoring_versions("filings", row.get("filing_id") or "", filings.get(row.get("filing_id")) or {})
    if row.get("filing_version") not in filing_versions:
        raise ValueError(
            f"{label}: filing_id {row.get('filing_id')!r} version {row.get('filing_version')!r} "
            f"is not a received inspection filing version."
        )
    dtype = row.get("determination_type")
    action = row.get("required_action")
    due = row.get("required_action_due_date")
    restriction = row.get("pool_restriction_elevation_ft")
    deficiency_id = row.get("deficiency_id")
    if dtype == "ACCEPTED":
        if deficiency_id is not None or action is not None or due is not None or restriction is not None:
            raise ValueError(
                f"{label}: an ACCEPTED determination requires deficiency_id, required_action, "
                f"required_action_due_date and pool_restriction_elevation_ft all null."
            )
    elif dtype == "DEFICIENCY_CLOSED":
        if not str(deficiency_id or "").strip() or action is not None or due is not None or restriction is not None:
            raise ValueError(
                f"{label}: a DEFICIENCY_CLOSED determination requires a non-null deficiency_id and "
                f"null required_action, required_action_due_date and pool_restriction_elevation_ft."
            )
    elif dtype in _OPENING_TYPES:
        if not str(deficiency_id or "").strip() or not str(action or "").strip() or not due:
            raise ValueError(
                f"{label}: a {dtype} determination requires deficiency_id, required_action and "
                f"required_action_due_date."
            )
        if str(due) < str(row.get("determination_date")):
            raise ValueError(
                f"{label}: required_action_due_date {due!r} must not be earlier than "
                f"determination_date {row.get('determination_date')!r}."
            )
        if restriction is not None:
            limit = min(
                float(dam.get("normal_pool_elevation_ft")),
                float(dam.get("spillway_crest_elevation_ft")),
            )
            if float(restriction) > limit:
                raise ValueError(
                    f"{label}: pool_restriction_elevation_ft {restriction} ft must not exceed "
                    f"{limit} ft (the lower of normal pool and spillway crest)."
                )
    else:
        raise ValueError(
            f"{label}: determination_type {dtype!r} must be ACCEPTED, NOTICE_OF_DEFICIENCY, "
            f"ORDER_TO_REPAIR or DEFICIENCY_CLOSED."
        )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the bureau's record links and version chains for Seed/Advance authors."""
    before = before or {}
    after = after or {}

    inventory = after.get("dam_inventory") or {}
    if not isinstance(inventory, dict):
        raise ValueError("dam_inventory: must be an object keyed by dam_id.")
    for key, row in inventory.items():
        if not isinstance(row, dict) or row.get("dam_id") != key:
            raise ValueError(
                f"dam_inventory row {key}: field dam_id must equal the collection key {key!r}."
            )
    otillo = inventory.get("NM-DS-0142")
    if otillo is None:
        raise ValueError(
            "dam_inventory: the state inventory row NM-DS-0142 (Ocotillo Dam) must remain present."
        )
    fixed = (
        ("dam_id", "NM-DS-0142"),
        ("owner_id", "OID-014"),
        ("hazard_class", "HIGH"),
        ("spillway_crest_elevation_ft", 6116.0),
        ("normal_pool_elevation_ft", 6113.5),
        ("datum", "NAVD88"),
    )
    for field_name, expected in fixed:
        if otillo.get(field_name) != expected:
            raise ValueError(
                f"dam_inventory/NM-DS-0142/{field_name}: must stay {expected!r}, "
                f"got {otillo.get(field_name)!r}."
            )

    for name in ("filings", "verifications", "determinations"):
        collection = after.get(name) or {}
        previous = before.get(name) or {}
        if not isinstance(collection, dict):
            raise ValueError(f"{name}: must be an object keyed by business ID.")
        for record_id, raw in collection.items():
            versions = _authoring_versions(name, record_id, raw)
            top = max(versions) if versions else 0
            for number in range(1, top + 1):
                if number not in versions:
                    raise ValueError(
                        f"{name}/{record_id}: version {number} is missing; stored versions must run "
                        f"1..{top} without gaps (add version {number} or renumber to {top + 1})."
                    )
            for number in sorted(versions):
                row = versions[number]
                label = f"{name}/{record_id} version {number}"
                if row.get("version") != number:
                    raise ValueError(
                        f"{label}: field version must be {number}, got {row.get('version')!r}."
                    )
                status = row.get("status")
                if number == 1:
                    if row.get("prior_version") is not None:
                        raise ValueError(
                            f"{label}: prior_version must be null on version 1, "
                            f"got {row.get('prior_version')!r}."
                        )
                    if status != "FINAL":
                        raise ValueError(f"{label}: status must be FINAL on version 1, got {status!r}.")
                else:
                    if row.get("prior_version") != number - 1:
                        raise ValueError(
                            f"{label}: prior_version must be {number - 1}, "
                            f"got {row.get('prior_version')!r}."
                        )
                    if status not in ("CORRECTED", "VOID"):
                        raise ValueError(
                            f"{label}: status must be CORRECTED or VOID, got {status!r}."
                        )
                    if versions[number - 1].get("status") == "VOID":
                        raise ValueError(
                            f"{label}: version {number - 1} is VOID and terminal; no later version "
                            f"of {record_id} is accepted."
                        )
                if status == "VOID":
                    if not str(row.get("void_reason") or "").strip():
                        raise ValueError(f"{label}: void_reason must be non-empty on a VOID version.")
                elif row.get("void_reason") is not None:
                    raise ValueError(
                        f"{label}: void_reason must be null unless status is VOID, "
                        f"got {row.get('void_reason')!r}."
                    )
            committed = _authoring_versions(name, record_id, previous.get(record_id) or {})
            for number, row in committed.items():
                if number not in versions:
                    raise ValueError(f"{name}/{record_id} version {number}: committed versions cannot be deleted.")
                if versions[number] != row:
                    raise ValueError(
                        f"{name}/{record_id} version {number}: committed version fields cannot be changed."
                    )
        if name == "filings":
            for record_id, raw in collection.items():
                for number, row in _authoring_versions(name, record_id, raw).items():
                    dam = inventory.get(row.get("dam_id"))
                    if dam is None:
                        raise ValueError(
                            f"filings/{record_id} version {number}: dam_id {row.get('dam_id')!r} is not "
                            f"in the state dam inventory (accepted: 'NM-DS-0142')."
                        )
                    if row.get("owner_id") != dam.get("owner_id"):
                        raise ValueError(
                            f"filings/{record_id} version {number}: owner_id must match the state "
                            f"inventory owner {dam.get('owner_id')!r}, got {row.get('owner_id')!r}."
                        )
                    if row.get("filing_type") != "PERIODIC_INSPECTION":
                        raise ValueError(
                            f"filings/{record_id} version {number}: filing_type must be "
                            f"'PERIODIC_INSPECTION', got {row.get('filing_type')!r}."
                        )
        if name == "verifications":
            for record_id, raw in collection.items():
                for number, row in _authoring_versions(name, record_id, raw).items():
                    if row.get("dam_id") not in inventory:
                        raise ValueError(
                            f"verifications/{record_id} version {number}: dam_id "
                            f"{row.get('dam_id')!r} is not in the state dam inventory "
                            f"(accepted: 'NM-DS-0142')."
                        )
        if name == "determinations":
            filings = after.get("filings") or {}
            for record_id, raw in collection.items():
                for number, row in _authoring_versions(name, record_id, raw).items():
                    _authoring_determination(record_id, number, row, inventory, filings)

    determinations = after.get("determinations") or {}
    for review_id, row in (after.get("reviews") or {}).items():
        if not isinstance(row, dict):
            raise ValueError(f"reviews/{review_id}: must be an object.")
        consumed = row.get("consumed_by_determination_id")
        if consumed is not None and consumed not in determinations:
            raise ValueError(
                f"reviews/{review_id}/consumed_by_determination_id: {consumed!r} does not exist in "
                f"determinations."
            )
    for deficiency_id, row in (after.get("deficiencies") or {}).items():
        if not isinstance(row, dict) or row.get("deficiency_id") != deficiency_id:
            raise ValueError(
                f"deficiencies row {deficiency_id}: field deficiency_id must equal the collection "
                f"key {deficiency_id!r}."
            )
        for field_name, allowed in (
            ("current_open_determination_id", _OPENING_TYPES),
            ("closure_determination_id", (_CLOSING_TYPE,)),
        ):
            reference = row.get(field_name)
            if reference is None:
                continue
            versions = _authoring_versions(
                "determinations", reference, determinations.get(reference) or {}
            )
            if not versions:
                raise ValueError(
                    f"deficiencies/{deficiency_id}/{field_name}: determination {reference!r} does "
                    f"not exist."
                )
            current = versions[max(versions)]
            if current.get("status") == "VOID" or current.get("determination_type") not in allowed:
                raise ValueError(
                    f"deficiencies/{deficiency_id}/{field_name}: determination {reference!r} must be "
                    f"current (non-VOID) with determination_type in {list(allowed)}."
                )
            if current.get("deficiency_id") != deficiency_id:
                raise ValueError(
                    f"deficiencies/{deficiency_id}/{field_name}: determination {reference!r} names "
                    f"deficiency {current.get('deficiency_id')!r}, not {deficiency_id!r}."
                )


def advance(state: dict, new_time: str) -> dict:
    """Advance the bureau clock; overdue status is derived on read, so nothing else changes."""
    state["current_time"] = new_time
    return state


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class DamSafetyBureau:
    """New Mexico Dam Safety Bureau compliance console for Ocotillo Dam (NM-DS-0142)."""

    def __init__(self, config: dict) -> None:
        self.config = DamSafetyBureauState(**config)

    # -- internal helpers ---------------------------------------------------

    @staticmethod
    def _current(versions: Optional[Dict[int, object]]):
        if not versions:
            return None
        return versions[max(versions.keys())]

    def _today(self) -> date:
        try:
            return _denver(_parse_instant(self.config.current_time)).date()
        except Exception:
            return date(2026, 3, 2)

    def _now_denver(self) -> str:
        try:
            return _denver(_parse_instant(self.config.current_time)).isoformat()
        except Exception:
            return "2026-03-02T08:00:00-07:00"

    def _filing_current(self, filing_id: str) -> Optional[InspectionFiling]:
        return self._current(self.config.filings.get(filing_id))

    def _verification_current(self, verification_id: str) -> Optional[RepairVerification]:
        return self._current(self.config.verifications.get(verification_id))

    def _determination_current(self, determination_id: Optional[str]):
        if not determination_id:
            return None
        return self._current(self.config.determinations.get(determination_id))

    def _restriction(self, value: object, dam: StateDamInventory) -> float:
        number = _number(value, "pool_restriction_elevation_ft")
        limit = min(dam.normal_pool_elevation_ft, dam.spillway_crest_elevation_ft)
        if number > limit:
            raise ToolError(
                "INVALID_RESTRICTION",
                f"pool_restriction_elevation_ft {number} ft is above {limit} ft, the lower of the "
                f"normal pool {dam.normal_pool_elevation_ft} ft and spillway crest "
                f"{dam.spillway_crest_elevation_ft} ft on {dam.dam_id}.",
                "pool_restriction_elevation_ft",
            )
        return number

    @staticmethod
    def _validate_chain(
        existing: Dict[int, object],
        version: int,
        prior_version: Optional[int],
        status: str,
        void_reason: Optional[str],
        label: str,
    ) -> None:
        if version == 1:
            if prior_version is not None:
                raise ToolError(
                    "INVALID_VERSION_CHAIN",
                    f"{label}: version 1 must carry prior_version null.",
                    "prior_version",
                )
            if status != "FINAL":
                raise ToolError(
                    "INVALID_VERSION_CHAIN",
                    f"{label}: version 1 must be FINAL.",
                    "status",
                )
            if void_reason is not None:
                raise ToolError(
                    "INVALID_VERSION_CHAIN",
                    f"{label}: void_reason must be null unless status is VOID.",
                    "void_reason",
                )
            return
        highest = max(existing.keys()) if existing else 0
        if version != highest + 1:
            raise ToolError(
                "INVALID_VERSION_CHAIN",
                f"{label}: version must be {highest + 1}, the next version after the highest "
                f"stored version {highest}.",
                "version",
            )
        if prior_version != version - 1:
            raise ToolError(
                "INVALID_VERSION_CHAIN",
                f"{label}: prior_version must be {version - 1}.",
                "prior_version",
            )
        predecessor = existing.get(version - 1)
        if predecessor is None:
            raise ToolError(
                "INVALID_VERSION_CHAIN",
                f"{label}: the predecessor version {version - 1} is not stored.",
                "prior_version",
            )
        if getattr(predecessor, "status", None) == "VOID":
            raise ToolError(
                "INVALID_VERSION_CHAIN",
                f"{label}: version {version - 1} is VOID and terminal; no later version is accepted.",
                "version",
            )
        if status not in ("CORRECTED", "VOID"):
            raise ToolError(
                "INVALID_VERSION_CHAIN",
                f"{label}: version {version} must be CORRECTED or VOID.",
                "status",
            )
        if status == "VOID":
            if not str(void_reason or "").strip():
                raise ToolError(
                    "VOID_REASON_REQUIRED",
                    f"{label}: a VOID version requires a non-empty void_reason.",
                    "void_reason",
                )
        elif void_reason is not None:
            raise ToolError(
                "INVALID_VERSION_CHAIN",
                f"{label}: void_reason must be null unless status is VOID.",
                "void_reason",
            )

    def _later_incomplete(self, dam_id: str, deficiency_id: str, after_date: str) -> bool:
        for verification_id in sorted(self.config.verifications):
            current = self._verification_current(verification_id)
            if current is None or current.status == "VOID":
                continue
            if current.dam_id != dam_id or current.deficiency_id != deficiency_id:
                continue
            if current.verification_result != "REPAIR_INCOMPLETE":
                continue
            if not after_date or current.verification_date > after_date:
                return True
        return False

    def _supporting_review(self, closure_id: str) -> Optional[ComplianceReview]:
        for review_id in sorted(self.config.reviews):
            review = self.config.reviews[review_id]
            if review.consumed_by_determination_id == closure_id and review.review_kind == "VERIFICATION":
                return review
        return None

    def _current_basis(self, determination: ComplianceDetermination) -> dict:
        filing_current = False
        if determination.filing_id:
            filing = self._filing_current(determination.filing_id)
            filing_current = (
                filing is not None
                and filing.status != "VOID"
                and filing.version == determination.filing_version
            )
        basis = {
            "filing_id": determination.filing_id,
            "filing_version": determination.filing_version,
            "filing_current": filing_current,
            "supporting_verification_id": None,
            "supporting_verification_current": None,
            "closure_evidence_current": None,
        }
        if determination.determination_type != _CLOSING_TYPE:
            return basis
        review = self._supporting_review(determination.determination_id)
        verification_id = review.verification_id if review is not None else None
        basis["supporting_verification_id"] = verification_id
        if verification_id is None:
            basis["supporting_verification_current"] = False
            basis["closure_evidence_current"] = False
            return basis
        verification = self._verification_current(verification_id)
        cited_version = review.verification_version if review is not None else None
        current_ok = (
            verification is not None
            and verification.status != "VOID"
            and verification.verification_result == "DEFICIENCY_REPAIRED"
            and (cited_version is None or verification.version == cited_version)
        )
        basis["supporting_verification_current"] = current_ok
        basis["closure_evidence_current"] = current_ok and not self._later_incomplete(
            determination.dam_id,
            determination.deficiency_id or "",
            verification.verification_date if verification is not None else "",
        )
        return basis

    def _closure_state(self, record: DeficiencyRecord):
        determination = self._determination_current(record.closure_determination_id)
        if determination is None or determination.status == "VOID":
            return record.closure_supporting_verification_id, False, False
        basis = self._current_basis(determination)
        return (
            basis["supporting_verification_id"],
            bool(basis["closure_evidence_current"]),
            bool(basis["filing_current"]),
        )

    def _effective_status(self, record: DeficiencyRecord) -> str:
        if record.status == "CLOSED":
            _, evidence_current, _ = self._closure_state(record)
            if not evidence_current:
                return "OPEN"
        return record.status

    def _rebuild_deficiency(self, deficiency_id: str) -> None:
        record = self.config.deficiencies.get(deficiency_id)
        if record is None:
            return
        openings = []
        closures = []
        for determination_id in sorted(self.config.determinations):
            current = self._current(self.config.determinations[determination_id])
            if current is None or current.status == "VOID":
                continue
            if current.dam_id != record.dam_id or current.deficiency_id != deficiency_id:
                continue
            if current.determination_type in _OPENING_TYPES:
                openings.append(current)
            elif current.determination_type == _CLOSING_TYPE:
                closures.append(current)
        openings.sort(key=lambda row: (row.determination_date, row.determination_id))
        closures.sort(key=lambda row: (row.determination_date, row.determination_id))
        latest_open = openings[-1] if openings else None
        latest_close = closures[-1] if closures else None

        if latest_open is not None:
            record.origin_filing_id = latest_open.filing_id
            record.origin_filing_version = latest_open.filing_version
            record.current_open_determination_id = latest_open.determination_id
        else:
            record.current_open_determination_id = None
            if latest_close is not None:
                record.origin_filing_id = latest_close.filing_id
                record.origin_filing_version = latest_close.filing_version

        if latest_close is not None:
            record.status = "CLOSED"
            record.closure_determination_id = latest_close.determination_id
            review = self._supporting_review(latest_close.determination_id)
            record.closure_supporting_verification_id = (
                review.verification_id if review is not None else None
            )
        else:
            record.status = "OPEN" if latest_open is not None else "INACTIVE"
            record.closure_determination_id = None
            record.closure_supporting_verification_id = None
        self.config.deficiencies[deficiency_id] = record

    def _validate_determination_record(self, record: ComplianceDetermination) -> None:
        dam = self.config.dam_inventory.get(record.dam_id)
        if dam is None:
            raise ToolError(
                "UNKNOWN_DAM",
                f"Dam {record.dam_id} is not in the state dam inventory.",
                "dam_id",
            )
        if record.owner_id != dam.owner_id:
            raise ToolError(
                "UNKNOWN_OWNER",
                f"Owner {record.owner_id} does not match the state inventory owner {dam.owner_id}.",
                "owner_id",
            )
        determination_type = record.determination_type
        if determination_type == "ACCEPTED":
            if record.deficiency_id is not None:
                raise ToolError(
                    "INVALID_DETERMINATION",
                    "An ACCEPTED determination must carry deficiency_id null.",
                    "deficiency_id",
                )
            if record.required_action is not None or record.required_action_due_date is not None:
                raise ToolError(
                    "INVALID_DETERMINATION",
                    "An ACCEPTED determination must carry required_action and "
                    "required_action_due_date null.",
                    "required_action",
                )
            if record.pool_restriction_elevation_ft is not None:
                raise ToolError(
                    "INVALID_DETERMINATION",
                    "An ACCEPTED determination must carry pool_restriction_elevation_ft null.",
                    "pool_restriction_elevation_ft",
                )
            return
        if determination_type == _CLOSING_TYPE:
            if not str(record.deficiency_id or "").strip():
                raise ToolError(
                    "INVALID_DETERMINATION",
                    "A DEFICIENCY_CLOSED determination requires a non-null deficiency_id.",
                    "deficiency_id",
                )
            if record.required_action is not None or record.required_action_due_date is not None:
                raise ToolError(
                    "INVALID_DETERMINATION",
                    "A DEFICIENCY_CLOSED determination must carry required_action and "
                    "required_action_due_date null.",
                    "required_action",
                )
            if record.pool_restriction_elevation_ft is not None:
                raise ToolError(
                    "INVALID_DETERMINATION",
                    "A DEFICIENCY_CLOSED determination must carry "
                    "pool_restriction_elevation_ft null.",
                    "pool_restriction_elevation_ft",
                )
            return
        if not str(record.deficiency_id or "").strip():
            raise ToolError(
                "INVALID_DETERMINATION",
                f"A {determination_type} determination requires a non-null deficiency_id.",
                "deficiency_id",
            )
        if not str(record.required_action or "").strip():
            raise ToolError(
                "INVALID_DETERMINATION",
                f"A {determination_type} determination requires non-empty required_action text.",
                "required_action",
            )
        if not str(record.required_action_due_date or "").strip():
            raise ToolError(
                "INVALID_DETERMINATION",
                f"A {determination_type} determination requires required_action_due_date.",
                "required_action_due_date",
            )
        if record.required_action_due_date < record.determination_date:
            raise ToolError(
                "INVALID_DATES",
                f"required_action_due_date {record.required_action_due_date} must not be earlier "
                f"than determination_date {record.determination_date}.",
                "required_action_due_date",
            )
        if record.pool_restriction_elevation_ft is not None:
            self._restriction(record.pool_restriction_elevation_ft, dam)

    def _review_usable(self, review: ComplianceReview) -> bool:
        if review.consumed_by_determination_id:
            return False
        if review.review_kind == "FILING":
            filing = self._filing_current(review.filing_id)
            if filing is None or filing.status == "VOID" or filing.version != review.filing_version:
                return False
            if review.proposed_determination_type in _OPENING_TYPES and review.deficiency_id:
                record = self.config.deficiencies.get(review.deficiency_id)
                if record is not None and record.status == "CLOSED":
                    return False
            return True
        verification = self._verification_current(review.verification_id or "")
        if (
            verification is None
            or verification.status == "VOID"
            or verification.version != review.verification_version
        ):
            return False
        if verification.verification_result != "DEFICIENCY_REPAIRED":
            return False
        record = self.config.deficiencies.get(review.deficiency_id or "")
        if record is None or record.status != "OPEN":
            return False
        if self._later_incomplete(
            verification.dam_id, verification.deficiency_id, verification.verification_date
        ):
            return False
        filing = self._filing_current(review.filing_id)
        if filing is None or filing.status == "VOID" or filing.version != review.filing_version:
            return False
        return True

    def _review_preview(self, review: ComplianceReview) -> dict:
        dam_id = None
        if review.review_kind == "FILING":
            filing = self._filing_current(review.filing_id)
            dam_id = filing.dam_id if filing is not None else None
        else:
            verification = self._verification_current(review.verification_id or "")
            dam_id = verification.dam_id if verification is not None else None
        dam = self.config.dam_inventory.get(dam_id or "")
        return {
            "determination_id": None,
            "version": 1,
            "prior_version": None,
            "status": "FINAL",
            "void_reason": None,
            "dam_id": dam_id,
            "owner_id": dam.owner_id if dam is not None else None,
            "filing_id": review.filing_id,
            "filing_version": review.filing_version,
            "deficiency_id": review.deficiency_id,
            "determination_type": review.proposed_determination_type,
            "required_action": review.proposed_required_action,
            "required_action_due_date": review.proposed_required_action_due_date,
            "pool_restriction_elevation_ft": review.proposed_pool_restriction_elevation_ft,
            "determination_date": None,
        }

    def _next_review_id(self) -> str:
        highest = 0
        for review_id in self.config.reviews:
            if review_id.startswith("REV-"):
                suffix = review_id[4:]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        while True:
            highest += 1
            candidate = f"REV-{highest:04d}"
            if candidate not in self.config.reviews:
                return candidate

    # -- receive filings ----------------------------------------------------

    @tool
    def import_inspection_filing(
        self,
        filing_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        dam_id: str,
        owner_id: str,
        filing_type: Literal["PERIODIC_INSPECTION"],
        report_id: str,
        report_version: int,
        assessment_id: str,
        assessment_version: int,
        inspection_date: str,
        submitted_date: str,
    ) -> dict:
        """Receive one version of the owner's periodic-inspection filing from CebollaIrrigation.

        Stores the wire verbatim under filing_id and version; every version is retained and the
        highest version is current. Version 1 must be FINAL; later versions must be CORRECTED or
        VOID, name the immediately preceding version in prior_version, and follow a non-VOID
        predecessor. Receipt creates no review and no determination.

        Args:
            filing_id: Owner filing business ID from the district wire, e.g. DSF-2026-0004.
            version: Wire version, integer >= 1; the next version must be the highest stored + 1.
            prior_version: Null on version 1, otherwise the replaced version number.
            status: FINAL for a first issue, CORRECTED for a reissue, VOID for terminal withdrawal.
            void_reason: Non-empty reason when status is VOID, otherwise null.
            dam_id: Must match a state dam inventory row; NM-DS-0142.
            owner_id: Must match that row's owner_id; OID-014.
            filing_type: PERIODIC_INSPECTION.
            report_id: Cited StillwaterDiving report ID, stored verbatim.
            report_version: Cited report version, integer >= 1.
            assessment_id: Cited CottonwoodEngineering assessment ID, stored verbatim.
            assessment_version: Cited assessment version, integer >= 1.
            inspection_date: America/Denver field-inspection date, YYYY-MM-DD.
            submitted_date: America/Denver filing date, not before inspection_date and not after
                the current Denver date.

        Returns:
            The stored 14-key InspectionFiling wire object for this version.
        """
        try:
            filing_id = _text(filing_id, "filing_id")
            version = _integer(version, "version")
            if prior_version is not None:
                prior_version = _integer(prior_version, "prior_version")
            if status not in _WIRE_STATUSES:
                raise ToolError(
                    "INVALID_INPUT", "status must be FINAL, CORRECTED or VOID.", "status"
                )
            if void_reason is not None:
                void_reason = _text(void_reason, "void_reason")
            dam_id = _text(dam_id, "dam_id")
            owner_id = _text(owner_id, "owner_id")
            if filing_type != "PERIODIC_INSPECTION":
                raise ToolError(
                    "INVALID_INPUT", "filing_type must be PERIODIC_INSPECTION.", "filing_type"
                )
            report_id = _text(report_id, "report_id")
            report_version = _integer(report_version, "report_version")
            assessment_id = _text(assessment_id, "assessment_id")
            assessment_version = _integer(assessment_version, "assessment_version")
            inspection = _calendar_date(inspection_date, "inspection_date")
            submitted = _calendar_date(submitted_date, "submitted_date")

            dam = self.config.dam_inventory.get(dam_id)
            if dam is None:
                raise ToolError(
                    "UNKNOWN_DAM",
                    f"dam_id {dam_id} is not in the state dam inventory; accepted dam_id is "
                    f"NM-DS-0142.",
                    "dam_id",
                )
            if owner_id != dam.owner_id:
                raise ToolError(
                    "UNKNOWN_OWNER",
                    f"owner_id {owner_id} does not match the state inventory owner {dam.owner_id}.",
                    "owner_id",
                )
            if submitted < inspection:
                raise ToolError(
                    "INVALID_DATES",
                    f"submitted_date {submitted.isoformat()} must not be earlier than "
                    f"inspection_date {inspection.isoformat()}.",
                    "submitted_date",
                )
            today = self._today()
            if submitted > today:
                raise ToolError(
                    "FUTURE_DATE",
                    f"submitted_date {submitted.isoformat()} is after the current America/Denver "
                    f"date {today.isoformat()}.",
                    "submitted_date",
                )

            record = InspectionFiling(
                filing_id=filing_id,
                version=version,
                prior_version=prior_version,
                status=status,
                void_reason=void_reason,
                dam_id=dam_id,
                owner_id=owner_id,
                filing_type="PERIODIC_INSPECTION",
                report_id=report_id,
                report_version=report_version,
                assessment_id=assessment_id,
                assessment_version=assessment_version,
                inspection_date=inspection.isoformat(),
                submitted_date=submitted.isoformat(),
            )
            existing = self.config.filings.get(filing_id, {})
            if version in existing:
                if existing[version].model_dump() == record.model_dump():
                    raise ToolError(
                        "DUPLICATE_IMPORT",
                        f"Inspection filing {filing_id} version {version} has already been imported.",
                        "filing_id",
                    )
                raise ToolError(
                    "CONFLICTING_VERSION",
                    f"Inspection filing {filing_id} version {version} already exists with different "
                    f"values; a reissue must use version {max(existing) + 1}.",
                    "version",
                )
            self._validate_chain(
                existing,
                record.version,
                record.prior_version,
                record.status,
                record.void_reason,
                f"Inspection filing {filing_id}",
            )
        except ToolError as exc:
            return exc.envelope()
        self.config.filings.setdefault(filing_id, {})[record.version] = record
        return record.model_dump()

    @tool
    def list_inspection_filings(self) -> dict:
        """List every received inspection filing and its current version.

        Returns one summary per filing business ID, including IDs whose current version is VOID.
        current_version is the highest stored version and current_status is that version's status;
        no filtering or pagination is applied.

        Returns:
            An object with a filings array (empty when nothing has been received) of summaries
            carrying filing_id, current_version, current_status, dam_id, owner_id, filing_type,
            inspection_date and submitted_date.
        """
        filings = []
        for filing_id in sorted(self.config.filings):
            current = self._current(self.config.filings[filing_id])
            if current is None:
                continue
            filings.append(
                {
                    "filing_id": current.filing_id,
                    "current_version": current.version,
                    "current_status": current.status,
                    "dam_id": current.dam_id,
                    "owner_id": current.owner_id,
                    "filing_type": current.filing_type,
                    "inspection_date": current.inspection_date,
                    "submitted_date": current.submitted_date,
                }
            )
        return {"filings": filings}

    @tool
    def read_inspection_filing(self, filing_id: str) -> dict:
        """Read every stored version of one received inspection filing.

        Args:
            filing_id: Filing business ID from list_inspection_filings or a determination citation.

        Returns:
            An object with filing_id, current_version, current_status and a versions array in
            ascending version order, each item the exact 14-key InspectionFiling wire.
        """
        try:
            filing_id = _text(filing_id, "filing_id")
        except ToolError as exc:
            return exc.envelope()
        versions = self.config.filings.get(filing_id)
        if not versions:
            return ToolError(
                "NOT_FOUND",
                f"No inspection filing with filing_id {filing_id} exists.",
                "filing_id",
            ).envelope()
        current = versions[max(versions)]
        return {
            "filing_id": filing_id,
            "current_version": current.version,
            "current_status": current.status,
            "versions": [versions[number].model_dump() for number in sorted(versions)],
        }

    # -- receive verifications ---------------------------------------------

    @tool
    def import_repair_verification(
        self,
        verification_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        verification_request_id: str,
        verification_request_version: int,
        dam_id: str,
        deficiency_id: str,
        completion_id: str,
        completion_version: int,
        verification_date: str,
        verification_result: Literal["DEFICIENCY_REPAIRED", "REPAIR_INCOMPLETE"],
        post_repair_seepage_gpm: float,
        recommendation: str,
    ) -> dict:
        """Receive one version of the engineer's post-repair verification from CottonwoodEngineering.

        Stores the wire verbatim under verification_id and version with the same version, status
        and predecessor rules as filings. The cited district verification request and contractor
        completion are stored verbatim and cannot be validated locally. Receipt closes nothing.

        Args:
            verification_id: Engineer verification business ID, e.g. EV-2026-0003.
            version: Wire version, integer >= 1; the next version must be the highest stored + 1.
            prior_version: Null on version 1, otherwise the replaced version number.
            status: FINAL for a first issue, CORRECTED for a reissue, VOID for terminal withdrawal.
            void_reason: Non-empty reason when status is VOID, otherwise null.
            verification_request_id: Cited district verification request ID, stored verbatim.
            verification_request_version: Cited request version, integer >= 1.
            dam_id: Must match a state dam inventory row; NM-DS-0142.
            deficiency_id: Deficiency being verified, non-empty.
            completion_id: Cited MesaGrouting repair completion ID, stored verbatim.
            completion_version: Cited completion version, integer >= 1.
            verification_date: America/Denver verification date, not after the current Denver date.
            verification_result: DEFICIENCY_REPAIRED or REPAIR_INCOMPLETE.
            post_repair_seepage_gpm: Decimal gallons per minute, >= 0; evidence only.
            recommendation: Engineer recommendation text.

        Returns:
            The stored 15-key RepairVerification wire object for this version.
        """
        try:
            verification_id = _text(verification_id, "verification_id")
            version = _integer(version, "version")
            if prior_version is not None:
                prior_version = _integer(prior_version, "prior_version")
            if status not in _WIRE_STATUSES:
                raise ToolError(
                    "INVALID_INPUT", "status must be FINAL, CORRECTED or VOID.", "status"
                )
            if void_reason is not None:
                void_reason = _text(void_reason, "void_reason")
            verification_request_id = _text(
                verification_request_id, "verification_request_id"
            )
            verification_request_version = _integer(
                verification_request_version, "verification_request_version"
            )
            dam_id = _text(dam_id, "dam_id")
            deficiency_id = _text(deficiency_id, "deficiency_id")
            completion_id = _text(completion_id, "completion_id")
            completion_version = _integer(completion_version, "completion_version")
            verified = _calendar_date(verification_date, "verification_date")
            if verification_result not in ("DEFICIENCY_REPAIRED", "REPAIR_INCOMPLETE"):
                raise ToolError(
                    "INVALID_INPUT",
                    "verification_result must be DEFICIENCY_REPAIRED or REPAIR_INCOMPLETE.",
                    "verification_result",
                )
            seepage = _number(post_repair_seepage_gpm, "post_repair_seepage_gpm", minimum=0.0)
            recommendation = _text(recommendation, "recommendation")

            dam = self.config.dam_inventory.get(dam_id)
            if dam is None:
                raise ToolError(
                    "UNKNOWN_DAM",
                    f"dam_id {dam_id} is not in the state dam inventory; accepted dam_id is "
                    f"NM-DS-0142.",
                    "dam_id",
                )
            today = self._today()
            if verified > today:
                raise ToolError(
                    "FUTURE_DATE",
                    f"verification_date {verified.isoformat()} is after the current America/Denver "
                    f"date {today.isoformat()}.",
                    "verification_date",
                )

            record = RepairVerification(
                verification_id=verification_id,
                version=version,
                prior_version=prior_version,
                status=status,
                void_reason=void_reason,
                verification_request_id=verification_request_id,
                verification_request_version=verification_request_version,
                dam_id=dam_id,
                deficiency_id=deficiency_id,
                completion_id=completion_id,
                completion_version=completion_version,
                verification_date=verified.isoformat(),
                verification_result=verification_result,
                post_repair_seepage_gpm=seepage,
                recommendation=recommendation,
            )
            existing = self.config.verifications.get(verification_id, {})
            if version in existing:
                if existing[version].model_dump() == record.model_dump():
                    raise ToolError(
                        "DUPLICATE_IMPORT",
                        f"Repair verification {verification_id} version {version} has already been "
                        f"imported.",
                        "verification_id",
                    )
                raise ToolError(
                    "CONFLICTING_VERSION",
                    f"Repair verification {verification_id} version {version} already exists with "
                    f"different values; a reissue must use version {max(existing) + 1}.",
                    "version",
                )
            self._validate_chain(
                existing,
                record.version,
                record.prior_version,
                record.status,
                record.void_reason,
                f"Repair verification {verification_id}",
            )
        except ToolError as exc:
            return exc.envelope()
        self.config.verifications.setdefault(verification_id, {})[record.version] = record
        return record.model_dump()

    @tool
    def list_repair_verifications(self) -> dict:
        """List every received repair verification and its current version and result.

        Returns one summary per verification business ID, including IDs whose current version is
        VOID; current_version is the highest stored version and current_status that version's
        status. No filtering or pagination is applied.

        Returns:
            An object with a verifications array (empty when nothing has been received) carrying
            verification_id, current_version, current_status, dam_id, deficiency_id,
            verification_date and verification_result.
        """
        verifications = []
        for verification_id in sorted(self.config.verifications):
            current = self._current(self.config.verifications[verification_id])
            if current is None:
                continue
            verifications.append(
                {
                    "verification_id": current.verification_id,
                    "current_version": current.version,
                    "current_status": current.status,
                    "dam_id": current.dam_id,
                    "deficiency_id": current.deficiency_id,
                    "verification_date": current.verification_date,
                    "verification_result": current.verification_result,
                }
            )
        return {"verifications": verifications}

    @tool
    def read_repair_verification(self, verification_id: str) -> dict:
        """Read every stored version of one received repair verification.

        Args:
            verification_id: Verification business ID from list_repair_verifications or a closure
                review.

        Returns:
            An object with verification_id, current_version, current_status and a versions array in
            ascending version order, each item the exact 15-key RepairVerification wire.
        """
        try:
            verification_id = _text(verification_id, "verification_id")
        except ToolError as exc:
            return exc.envelope()
        versions = self.config.verifications.get(verification_id)
        if not versions:
            return ToolError(
                "NOT_FOUND",
                f"No repair verification with verification_id {verification_id} exists.",
                "verification_id",
            ).envelope()
        current = versions[max(versions)]
        return {
            "verification_id": verification_id,
            "current_version": current.version,
            "current_status": current.status,
            "versions": [versions[number].model_dump() for number in sorted(versions)],
        }

    # -- bureau references --------------------------------------------------

    @tool
    def read_dam_inventory(self, dam_id: str) -> dict:
        """Read the bureau's state dam inventory row for a dam.

        Args:
            dam_id: State dam number; NM-DS-0142 for Ocotillo Dam.

        Returns:
            The StateDamInventory row with dam_name, owner_id, owner_name, hazard_class,
            spillway_crest_elevation_ft, normal_pool_elevation_ft (decimal feet on NAVD88) and
            datum.
        """
        try:
            dam_id = _text(dam_id, "dam_id")
        except ToolError as exc:
            return exc.envelope()
        row = self.config.dam_inventory.get(dam_id)
        if row is None:
            return ToolError(
                "NOT_FOUND",
                f"No state dam inventory row with dam_id {dam_id} exists.",
                "dam_id",
            ).envelope()
        return row.model_dump()

    @tool
    def list_inspectors(self) -> dict:
        """List the bureau inspector roster used to attribute reviews.

        Returns:
            An object with an inspectors array of roster rows carrying inspector_id, role and
            credential_status; the signed-in reviewing engineer is INSP-001.
        """
        return {
            "inspectors": [
                self.config.inspectors[key].model_dump()
                for key in sorted(self.config.inspectors)
            ]
        }

    # -- reviews ------------------------------------------------------------

    @tool
    def review_inspection_filing(
        self,
        filing_id: str,
        proposed_determination_type: Literal[
            "ACCEPTED", "NOTICE_OF_DEFICIENCY", "ORDER_TO_REPAIR"
        ],
        deficiency_id: Optional[str],
        proposed_required_action: Optional[str],
        proposed_required_action_due_date: Optional[str],
        proposed_pool_restriction_elevation_ft: Optional[float],
    ) -> dict:
        """Record the bureau's review and validated draft decision on a current inspection filing.

        Uses the current non-VOID version of the filing and refuses a VOID-current filing, a
        CLOSED deficiency, and a proposed decision whose nullability rules or restriction fail.
        The review is bureau-local, attributed to INSP-001 at the current time, and issues
        nothing until export_compliance_determination is called.

        Args:
            filing_id: Current non-VOID filing to review.
            proposed_determination_type: ACCEPTED, NOTICE_OF_DEFICIENCY or ORDER_TO_REPAIR.
            deficiency_id: Null for ACCEPTED; required non-empty for the two deficiency types,
                either a new ID or an existing OPEN or INACTIVE deficiency.
            proposed_required_action: Null for ACCEPTED; required non-empty action text otherwise.
            proposed_required_action_due_date: Null for ACCEPTED; required America/Denver due date
                (YYYY-MM-DD) otherwise.
            proposed_pool_restriction_elevation_ft: Null for ACCEPTED; optional NAVD88 restriction
                for the other types, not above normal pool or spillway crest.

        Returns:
            review_id, review_timestamp, review_kind, filing_id, filing_version, reviewer_id and a
            proposed_determination preview whose determination_id and determination_date are null.
        """
        try:
            filing_id = _text(filing_id, "filing_id")
            if proposed_determination_type not in (
                "ACCEPTED",
                "NOTICE_OF_DEFICIENCY",
                "ORDER_TO_REPAIR",
            ):
                raise ToolError(
                    "INVALID_DETERMINATION",
                    "proposed_determination_type must be ACCEPTED, NOTICE_OF_DEFICIENCY or "
                    "ORDER_TO_REPAIR for a filing review.",
                    "proposed_determination_type",
                )
            versions = self.config.filings.get(filing_id)
            if not versions:
                raise ToolError(
                    "NOT_FOUND",
                    f"No inspection filing with filing_id {filing_id} exists.",
                    "filing_id",
                )
            filing = versions[max(versions)]
            if filing.status == "VOID":
                raise ToolError(
                    "FILING_VOID",
                    f"Inspection filing {filing_id} is VOID at its current version {filing.version}; "
                    f"a VOID filing cannot support a determination.",
                    "filing_id",
                )
            dam = self.config.dam_inventory.get(filing.dam_id)
            if dam is None:
                raise ToolError(
                    "UNKNOWN_DAM",
                    f"Dam {filing.dam_id} is not in the state dam inventory.",
                    "dam_id",
                )
            recorded_deficiency_id: Optional[str] = None
            recorded_action: Optional[str] = None
            recorded_due: Optional[str] = None
            recorded_restriction: Optional[float] = None
            if proposed_determination_type == "ACCEPTED":
                if deficiency_id is not None:
                    raise ToolError(
                        "INVALID_DETERMINATION",
                        "An ACCEPTED determination must carry deficiency_id null.",
                        "deficiency_id",
                    )
                if proposed_required_action is not None:
                    raise ToolError(
                        "INVALID_DETERMINATION",
                        "An ACCEPTED determination must carry proposed_required_action null.",
                        "proposed_required_action",
                    )
                if proposed_required_action_due_date is not None:
                    raise ToolError(
                        "INVALID_DETERMINATION",
                        "An ACCEPTED determination must carry proposed_required_action_due_date "
                        "null.",
                        "proposed_required_action_due_date",
                    )
                if proposed_pool_restriction_elevation_ft is not None:
                    raise ToolError(
                        "INVALID_DETERMINATION",
                        "An ACCEPTED determination must carry "
                        "proposed_pool_restriction_elevation_ft null.",
                        "proposed_pool_restriction_elevation_ft",
                    )
            else:
                recorded_deficiency_id = _text(deficiency_id, "deficiency_id")
                recorded_action = _text(proposed_required_action, "proposed_required_action")
                if proposed_required_action_due_date is None:
                    raise ToolError(
                        "INVALID_DETERMINATION",
                        "proposed_required_action_due_date is required for NOTICE_OF_DEFICIENCY "
                        "and ORDER_TO_REPAIR.",
                        "proposed_required_action_due_date",
                    )
                recorded_due = _calendar_date(
                    proposed_required_action_due_date, "proposed_required_action_due_date"
                ).isoformat()
                if proposed_pool_restriction_elevation_ft is not None:
                    recorded_restriction = self._restriction(
                        proposed_pool_restriction_elevation_ft, dam
                    )
                existing = self.config.deficiencies.get(recorded_deficiency_id)
                if existing is not None and existing.status == "CLOSED":
                    raise ToolError(
                        "DEFICIENCY_CLOSED",
                        f"Deficiency {recorded_deficiency_id} is CLOSED; void its closure "
                        f"determination before issuing a further opening determination.",
                        "deficiency_id",
                    )

            review_id = self._next_review_id()
            review = ComplianceReview(
                review_id=review_id,
                review_kind="FILING",
                reviewer_id=_REVIEWER_ID,
                review_timestamp=self.config.current_time,
                filing_id=filing.filing_id,
                filing_version=filing.version,
                verification_id=None,
                verification_version=None,
                deficiency_id=recorded_deficiency_id,
                proposed_determination_type=proposed_determination_type,
                proposed_required_action=recorded_action,
                proposed_required_action_due_date=recorded_due,
                proposed_pool_restriction_elevation_ft=recorded_restriction,
                consumed_by_determination_id=None,
                consumed_at=None,
            )
            preview = self._review_preview(review)
        except ToolError as exc:
            return exc.envelope()
        self.config.reviews[review.review_id] = review
        return {
            "review_id": review.review_id,
            "review_timestamp": review.review_timestamp,
            "review_kind": review.review_kind,
            "filing_id": review.filing_id,
            "filing_version": review.filing_version,
            "reviewer_id": review.reviewer_id,
            "proposed_determination": preview,
        }

    @tool
    def review_repair_verification(self, verification_id: str) -> dict:
        """Record the bureau's closure review against a current repair verification.

        Uses the current non-VOID version of the verification. The current version must carry
        verification_result DEFICIENCY_REPAIRED for dam NM-DS-0142, the cited deficiency must
        exist and be OPEN, and no current verification for the same dam and deficiency may report
        REPAIR_INCOMPLETE with a later verification_date. The review closes nothing.

        Args:
            verification_id: Current non-VOID verification to review.

        Returns:
            review_id, review_timestamp, review_kind, verification_id, verification_version,
            reviewer_id and a proposed_determination preview of type DEFICIENCY_CLOSED with
            determination_id and determination_date null.
        """
        try:
            verification_id = _text(verification_id, "verification_id")
            versions = self.config.verifications.get(verification_id)
            if not versions:
                raise ToolError(
                    "NOT_FOUND",
                    f"No repair verification with verification_id {verification_id} exists.",
                    "verification_id",
                )
            verification = versions[max(versions)]
            if verification.status == "VOID":
                raise ToolError(
                    "VERIFICATION_VOID",
                    f"Repair verification {verification_id} is VOID at its current version "
                    f"{verification.version}; it cannot support a closure.",
                    "verification_id",
                )
            if verification.verification_result != "DEFICIENCY_REPAIRED":
                raise ToolError(
                    "INCOMPLETE_VERIFICATION",
                    f"Verification {verification_id} version {verification.version} reports "
                    f"REPAIR_INCOMPLETE; a REPAIR_INCOMPLETE verification cannot support a "
                    f"deficiency closure.",
                    "verification_id",
                )
            dam = self.config.dam_inventory.get(verification.dam_id)
            if dam is None:
                raise ToolError(
                    "UNKNOWN_DAM",
                    f"Dam {verification.dam_id} is not in the state dam inventory.",
                    "dam_id",
                )
            record = self.config.deficiencies.get(verification.deficiency_id)
            if record is None:
                raise ToolError(
                    "DEFICIENCY_NOT_FOUND",
                    f"No deficiency record for deficiency_id {verification.deficiency_id} exists; "
                    f"a closure needs a deficiency opened by a current NOTICE_OF_DEFICIENCY or "
                    f"ORDER_TO_REPAIR determination.",
                    "verification_id",
                )
            if record.status != "OPEN":
                raise ToolError(
                    "DEFICIENCY_NOT_OPEN",
                    f"Deficiency {record.deficiency_id} is {record.status}; only an OPEN deficiency "
                    f"can be closed.",
                    "verification_id",
                )
            if self._later_incomplete(
                verification.dam_id, verification.deficiency_id, verification.verification_date
            ):
                raise ToolError(
                    "INCOMPLETE_VERIFICATION",
                    f"A current verification for deficiency {verification.deficiency_id} reports "
                    f"REPAIR_INCOMPLETE after {verification.verification_date}; closure is not "
                    f"supported.",
                    "verification_id",
                )
            review_id = self._next_review_id()
            review = ComplianceReview(
                review_id=review_id,
                review_kind="VERIFICATION",
                reviewer_id=_REVIEWER_ID,
                review_timestamp=self.config.current_time,
                filing_id=record.origin_filing_id,
                filing_version=record.origin_filing_version,
                verification_id=verification.verification_id,
                verification_version=verification.version,
                deficiency_id=record.deficiency_id,
                proposed_determination_type="DEFICIENCY_CLOSED",
                proposed_required_action=None,
                proposed_required_action_due_date=None,
                proposed_pool_restriction_elevation_ft=None,
                consumed_by_determination_id=None,
                consumed_at=None,
            )
            preview = self._review_preview(review)
        except ToolError as exc:
            return exc.envelope()
        self.config.reviews[review.review_id] = review
        return {
            "review_id": review.review_id,
            "review_timestamp": review.review_timestamp,
            "review_kind": review.review_kind,
            "verification_id": review.verification_id,
            "verification_version": review.verification_version,
            "reviewer_id": review.reviewer_id,
            "proposed_determination": preview,
        }

    # -- export determinations ---------------------------------------------

    @tool
    def export_compliance_determination(
        self,
        determination_id: str,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        review_id: Optional[str],
        determination_date: Optional[str],
        void_reason: Optional[str],
        required_action: Optional[str] = None,
        required_action_due_date: Optional[str] = None,
        pool_restriction_elevation_ft: Optional[float] = _OMITTED,
    ) -> dict:
        """Issue, correct or void a versioned compliance determination for CebollaIrrigation.

        FINAL needs an unconsumed review_id and a new determination_id; all wire fields come from
        the review, the reviewed filing or verification must still be current, the closure path
        needs a current DEFICIENCY_REPAIRED verification and an OPEN deficiency, and the decision
        date must not be after today's America/Denver date or before the cited filing
        submitted_date (and, for closure, the verification_date). CORRECTED keeps the ID, subject,
        type and decision date and may change only action text, due date or restriction. VOID
        copies every other key, requires a void_reason and is terminal.

        Args:
            determination_id: New ID for FINAL; existing non-VOID ID for CORRECTED or VOID.
            status: FINAL, CORRECTED or VOID.
            review_id: Unconsumed review ID for FINAL; null for CORRECTED and VOID.
            determination_date: America/Denver decision date (YYYY-MM-DD) for FINAL; null for
                CORRECTED and VOID, which retain the prior date.
            void_reason: Non-empty reason for VOID; null for FINAL and CORRECTED.
            required_action: CORRECTED only; replacement action text, omitted to retain.
            required_action_due_date: CORRECTED only; replacement YYYY-MM-DD due date, omitted to
                retain.
            pool_restriction_elevation_ft: CORRECTED only; replacement NAVD88 elevation in feet,
                omitted to retain and null to clear.

        Returns:
            The exact 15-key ComplianceDetermination wire object for the new version.
        """
        try:
            determination_id = _text(determination_id, "determination_id")
            if status not in _WIRE_STATUSES:
                raise ToolError(
                    "INVALID_INPUT", "status must be FINAL, CORRECTED or VOID.", "status"
                )
            if status == "FINAL":
                if review_id is None:
                    raise ToolError(
                        "INVALID_INPUT", "review_id is required for a FINAL determination.", "review_id"
                    )
                review_id = _text(review_id, "review_id")
                if determination_date is None:
                    raise ToolError(
                        "INVALID_INPUT",
                        "determination_date is required for a FINAL determination.",
                        "determination_date",
                    )
                if void_reason is not None:
                    raise ToolError(
                        "INVALID_INPUT",
                        "void_reason must be null unless status is VOID.",
                        "void_reason",
                    )
                if (
                    required_action is not None
                    or required_action_due_date is not None
                    or pool_restriction_elevation_ft != _OMITTED
                ):
                    raise ToolError(
                        "INVALID_INPUT",
                        "required_action, required_action_due_date and "
                        "pool_restriction_elevation_ft are accepted only with status CORRECTED; a "
                        "FINAL determination takes its content from the review.",
                        "status",
                    )
                decision_date = _calendar_date(determination_date, "determination_date")
                if decision_date > self._today():
                    raise ToolError(
                        "FUTURE_DATE",
                        f"determination_date {decision_date.isoformat()} is after the current "
                        f"America/Denver date {self._today().isoformat()}.",
                        "determination_date",
                    )
                review = self.config.reviews.get(review_id)
                if review is None:
                    raise ToolError(
                        "NOT_FOUND",
                        f"No compliance review with review_id {review_id} exists.",
                        "review_id",
                    )
                if review.consumed_by_determination_id is not None:
                    raise ToolError(
                        "REVIEW_CONSUMED",
                        f"Review {review_id} already produced determination "
                        f"{review.consumed_by_determination_id}.",
                        "review_id",
                    )
                if determination_id in self.config.determinations:
                    raise ToolError(
                        "DUPLICATE_ID",
                        f"Determination {determination_id} already exists; issue a new business ID "
                        f"for a new decision or correct the existing one with status CORRECTED.",
                        "determination_id",
                    )
                if not self._review_usable(review):
                    raise ToolError(
                        "STALE_REVIEW",
                        f"Review {review_id} no longer rests on current evidence (cited filing or "
                        f"verification version, deficiency status or verification result changed).",
                        "review_id",
                    )
                filing = self._filing_current(review.filing_id)
                if filing is None:
                    raise ToolError(
                        "STALE_REVIEW",
                        f"The filing {review.filing_id} cited by review {review_id} is not stored.",
                        "review_id",
                    )
                if decision_date.isoformat() < filing.submitted_date:
                    raise ToolError(
                        "INVALID_DATES",
                        f"determination_date {decision_date.isoformat()} must not be earlier than "
                        f"the cited filing submitted_date {filing.submitted_date}.",
                        "determination_date",
                    )
                dam = self.config.dam_inventory.get(filing.dam_id)
                if dam is None:
                    raise ToolError(
                        "UNKNOWN_DAM", f"Dam {filing.dam_id} is not in the state dam inventory.", "dam_id"
                    )
                if review.review_kind == "VERIFICATION":
                    verification = self._verification_current(review.verification_id or "")
                    if verification is None:
                        raise ToolError(
                            "STALE_REVIEW",
                            f"The verification {review.verification_id} cited by review {review_id} "
                            f"is not stored.",
                            "review_id",
                        )
                    if decision_date.isoformat() < verification.verification_date:
                        raise ToolError(
                            "INVALID_DATES",
                            f"determination_date {decision_date.isoformat()} must not be earlier "
                            f"than the verified verification_date {verification.verification_date}.",
                            "determination_date",
                        )
                record = ComplianceDetermination(
                    determination_id=determination_id,
                    version=1,
                    prior_version=None,
                    status="FINAL",
                    void_reason=None,
                    dam_id=dam.dam_id,
                    owner_id=dam.owner_id,
                    filing_id=review.filing_id,
                    filing_version=review.filing_version,
                    deficiency_id=review.deficiency_id,
                    determination_type=review.proposed_determination_type,
                    required_action=review.proposed_required_action,
                    required_action_due_date=review.proposed_required_action_due_date,
                    pool_restriction_elevation_ft=review.proposed_pool_restriction_elevation_ft,
                    determination_date=decision_date.isoformat(),
                )
                self._validate_determination_record(record)
                if record.determination_type in _OPENING_TYPES and record.deficiency_id:
                    existing_record = self.config.deficiencies.get(record.deficiency_id)
                    if existing_record is not None and existing_record.status == "CLOSED":
                        raise ToolError(
                            "DEFICIENCY_CLOSED",
                            f"Deficiency {record.deficiency_id} is CLOSED; void its closure "
                            f"determination before opening it again.",
                            "deficiency_id",
                        )
                if record.determination_type == _CLOSING_TYPE:
                    existing_record = self.config.deficiencies.get(record.deficiency_id or "")
                    if existing_record is None or existing_record.status != "OPEN":
                        raise ToolError(
                            "DEFICIENCY_NOT_OPEN",
                            f"Deficiency {record.deficiency_id} must be OPEN to be closed.",
                            "deficiency_id",
                        )
                # ---- commit ----
                self.config.determinations.setdefault(determination_id, {})[1] = record
                review.consumed_by_determination_id = determination_id
                review.consumed_at = self.config.current_time
                self.config.reviews[review.review_id] = review
                if record.deficiency_id is not None:
                    if record.deficiency_id not in self.config.deficiencies:
                        self.config.deficiencies[record.deficiency_id] = DeficiencyRecord(
                            deficiency_id=record.deficiency_id,
                            dam_id=record.dam_id,
                            origin_filing_id=record.filing_id,
                            origin_filing_version=record.filing_version,
                            status="OPEN",
                            current_open_determination_id=None,
                            closure_determination_id=None,
                            closure_supporting_verification_id=None,
                        )
                    self._rebuild_deficiency(record.deficiency_id)
                return record.model_dump()

            if status == "CORRECTED":
                if review_id is not None:
                    raise ToolError(
                        "INVALID_INPUT",
                        "review_id must be null for CORRECTED; a correction does not consume a "
                        "review.",
                        "review_id",
                    )
                if determination_date is not None:
                    raise ToolError(
                        "INVALID_INPUT",
                        "determination_date must be null for CORRECTED; the decision date is "
                        "immutable.",
                        "determination_date",
                    )
                if void_reason is not None:
                    raise ToolError(
                        "INVALID_INPUT",
                        "void_reason must be null unless status is VOID.",
                        "void_reason",
                    )
                versions = self.config.determinations.get(determination_id)
                if not versions:
                    raise ToolError(
                        "NOT_FOUND",
                        f"No compliance determination with determination_id {determination_id} "
                        f"exists.",
                        "determination_id",
                    )
                current = versions[max(versions)]
                if current.status == "VOID":
                    raise ToolError(
                        "TERMINAL_DETERMINATION",
                        f"Determination {determination_id} version {current.version} is VOID and "
                        f"terminal; no later version is accepted.",
                        "determination_id",
                    )
                updated = current.model_copy(deep=True)
                changed = False
                if required_action is not None:
                    action_text = _text(required_action, "required_action")
                    if action_text != current.required_action:
                        changed = True
                    updated.required_action = action_text
                if required_action_due_date is not None:
                    due = _calendar_date(
                        required_action_due_date, "required_action_due_date"
                    ).isoformat()
                    if due != current.required_action_due_date:
                        changed = True
                    updated.required_action_due_date = due
                if pool_restriction_elevation_ft != _OMITTED:
                    if pool_restriction_elevation_ft is None:
                        if current.pool_restriction_elevation_ft is not None:
                            changed = True
                        updated.pool_restriction_elevation_ft = None
                    else:
                        restriction = _number(
                            pool_restriction_elevation_ft, "pool_restriction_elevation_ft"
                        )
                        if restriction != current.pool_restriction_elevation_ft:
                            changed = True
                        updated.pool_restriction_elevation_ft = restriction
                if not changed:
                    raise ToolError(
                        "NO_CHANGE",
                        f"Determination {determination_id} would be unchanged; a CORRECTED version "
                        f"must supply a different required_action, required_action_due_date or "
                        f"pool_restriction_elevation_ft.",
                        "determination_id",
                    )
                updated.version = current.version + 1
                updated.prior_version = current.version
                updated.status = "CORRECTED"
                updated.void_reason = None
                self._validate_determination_record(updated)
                versions[updated.version] = updated
                if updated.deficiency_id:
                    self._rebuild_deficiency(updated.deficiency_id)
                return updated.model_dump()

            # status == "VOID"
            if review_id is not None:
                raise ToolError(
                    "INVALID_INPUT",
                    "review_id must be null for VOID.",
                    "review_id",
                )
            if determination_date is not None:
                raise ToolError(
                    "INVALID_INPUT",
                    "determination_date must be null for VOID; the decision date is retained.",
                    "determination_date",
                )
            if (
                required_action is not None
                or required_action_due_date is not None
                or pool_restriction_elevation_ft != _OMITTED
            ):
                raise ToolError(
                    "INVALID_INPUT",
                    "required_action, required_action_due_date and "
                    "pool_restriction_elevation_ft are accepted only with status CORRECTED.",
                    "status",
                )
            if not str(void_reason or "").strip():
                raise ToolError(
                    "VOID_REASON_REQUIRED",
                    "A VOID determination requires a non-empty void_reason.",
                    "void_reason",
                )
            versions = self.config.determinations.get(determination_id)
            if not versions:
                raise ToolError(
                    "NOT_FOUND",
                    f"No compliance determination with determination_id {determination_id} exists.",
                    "determination_id",
                )
            current = versions[max(versions)]
            if current.status == "VOID":
                raise ToolError(
                    "TERMINAL_DETERMINATION",
                    f"Determination {determination_id} version {current.version} is already VOID and "
                    f"terminal.",
                    "determination_id",
                )
            voided = current.model_copy(deep=True)
            voided.version = current.version + 1
            voided.prior_version = current.version
            voided.status = "VOID"
            voided.void_reason = void_reason
            versions[voided.version] = voided
            if voided.deficiency_id:
                self._rebuild_deficiency(voided.deficiency_id)
            return voided.model_dump()
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_compliance_determinations(self) -> dict:
        """List every issued compliance determination and its current decision version.

        Returns one summary per determination business ID, including IDs whose current version is
        VOID; current_version is the highest stored version and current_status that version's
        status. No filtering or pagination is applied.

        Returns:
            An object with a determinations array (empty when nothing has been issued) carrying
            determination_id, current_version, current_status, determination_type, dam_id,
            deficiency_id, determination_date and pool_restriction_elevation_ft.
        """
        determinations = []
        for determination_id in sorted(self.config.determinations):
            current = self._current(self.config.determinations[determination_id])
            if current is None:
                continue
            determinations.append(
                {
                    "determination_id": current.determination_id,
                    "current_version": current.version,
                    "current_status": current.status,
                    "determination_type": current.determination_type,
                    "dam_id": current.dam_id,
                    "deficiency_id": current.deficiency_id,
                    "determination_date": current.determination_date,
                    "pool_restriction_elevation_ft": current.pool_restriction_elevation_ft,
                }
            )
        return {"determinations": determinations}

    @tool
    def read_compliance_determination(self, determination_id: str) -> dict:
        """Read every version of one compliance determination and its evidence currency.

        Args:
            determination_id: Determination business ID from list_compliance_determinations or a
                closure review.

        Returns:
            determination_id, current_version, current_status, current_basis (cited filing and
            whether it is still current, plus the closure's supporting verification and whether
            that evidence still stands) and a versions array of the exact 15-key wire objects.
        """
        try:
            determination_id = _text(determination_id, "determination_id")
        except ToolError as exc:
            return exc.envelope()
        versions = self.config.determinations.get(determination_id)
        if not versions:
            return ToolError(
                "NOT_FOUND",
                f"No compliance determination with determination_id {determination_id} exists.",
                "determination_id",
            ).envelope()
        current = versions[max(versions)]
        return {
            "determination_id": determination_id,
            "current_version": current.version,
            "current_status": current.status,
            "current_basis": self._current_basis(current),
            "versions": [versions[number].model_dump() for number in sorted(versions)],
        }

    @tool
    def read_compliance_review(self, review_id: str) -> dict:
        """Read one recorded review, its proposed decision and whether it can still be exported.

        Args:
            review_id: Review ID returned by review_inspection_filing or
                review_repair_verification.

        Returns:
            The whole review record with its proposed determination preview and a boolean
            is_usable that is false once consumed or once its cited filing, verification or
            deficiency evidence is no longer current.
        """
        try:
            review_id = _text(review_id, "review_id")
        except ToolError as exc:
            return exc.envelope()
        review = self.config.reviews.get(review_id)
        if review is None:
            return ToolError(
                "NOT_FOUND",
                f"No compliance review with review_id {review_id} exists.",
                "review_id",
            ).envelope()
        payload = review.model_dump()
        payload["is_usable"] = self._review_usable(review)
        payload["proposed_determination"] = self._review_preview(review)
        return payload

    # -- derived reads ------------------------------------------------------

    @tool
    def list_deficiencies(self) -> dict:
        """List bureau deficiency records with effective status, action and restriction.

        status is effective: a stored CLOSED deficiency becomes OPEN again when its supporting
        verification is no longer current and DEFICIENCY_REPAIRED or a later current verification
        for the same dam and deficiency reports REPAIR_INCOMPLETE; stored_status keeps the
        underlying value and stale_closure_determination_id names the closure to withdraw. Open
        rows carry the current opening determination's action, due date and restriction.

        Returns:
            An object with a deficiencies array carrying deficiency_id, dam_id, status,
            stored_status, origin filing citation, current open and closure determination
            citations, action, due date, restriction, overdue flags and closure-currency flags.
        """
        today = self._today()
        rows = []
        for deficiency_id in sorted(self.config.deficiencies):
            record = self.config.deficiencies[deficiency_id]
            effective = self._effective_status(record)
            open_determination = self._determination_current(
                record.current_open_determination_id
            )
            if open_determination is not None and open_determination.status == "VOID":
                open_determination = None
            closure_determination = self._determination_current(
                record.closure_determination_id
            )
            if closure_determination is not None and closure_determination.status == "VOID":
                closure_determination = None
            action = None
            due = None
            restriction = None
            is_overdue = False
            days_overdue = 0
            if effective == "OPEN" and open_determination is not None:
                action = open_determination.required_action
                due = open_determination.required_action_due_date
                restriction = open_determination.pool_restriction_elevation_ft
                if due:
                    try:
                        due_date = datetime.strptime(due, "%Y-%m-%d").date()
                    except Exception:
                        due_date = None
                    if due_date is not None and due_date < today:
                        is_overdue = True
                        days_overdue = (today - due_date).days
            stored_closed = record.status == "CLOSED"
            if stored_closed:
                supporting_id, evidence_current, basis_current = self._closure_state(record)
            else:
                supporting_id, evidence_current, basis_current = (
                    record.closure_supporting_verification_id,
                    None,
                    None,
                )
            rows.append(
                {
                    "deficiency_id": record.deficiency_id,
                    "dam_id": record.dam_id,
                    "status": effective,
                    "stored_status": record.status,
                    "origin_filing_id": record.origin_filing_id,
                    "origin_filing_version": record.origin_filing_version,
                    "current_open_determination_id": (
                        open_determination.determination_id
                        if open_determination is not None
                        else None
                    ),
                    "current_open_determination_version": (
                        open_determination.version if open_determination is not None else None
                    ),
                    "required_action": action,
                    "required_action_due_date": due,
                    "pool_restriction_elevation_ft": restriction,
                    "is_overdue": is_overdue,
                    "days_overdue": days_overdue,
                    "closure_determination_id": (
                        closure_determination.determination_id
                        if closure_determination is not None
                        else None
                    ),
                    "closure_determination_version": (
                        closure_determination.version if closure_determination is not None else None
                    ),
                    "supporting_verification_id": supporting_id,
                    "closure_evidence_current": evidence_current,
                    "closure_basis_current": basis_current,
                    "stale_closure_determination_id": (
                        record.closure_determination_id
                        if stored_closed and effective == "OPEN"
                        else None
                    ),
                }
            )
        return {"deficiencies": rows}

    @tool
    def get_pool_restriction(self, dam_id: str) -> dict:
        """Read the bureau's binding pool restriction for a dam.

        Considers only deficiencies whose effective status is OPEN. The binding restriction is the
        minimum unrounded pool_restriction_elevation_ft across their current opening determinations
        and is null when no effective open restriction applies.

        Args:
            dam_id: State dam number; NM-DS-0142 for Ocotillo Dam.

        Returns:
            dam_id, normal_pool_elevation_ft, spillway_crest_elevation_ft,
            binding_pool_restriction_elevation_ft, source_deficiency_ids and as_of (the current
            instant in America/Denver).
        """
        try:
            dam_id = _text(dam_id, "dam_id")
        except ToolError as exc:
            return exc.envelope()
        dam = self.config.dam_inventory.get(dam_id)
        if dam is None:
            return ToolError(
                "NOT_FOUND",
                f"No state dam inventory row with dam_id {dam_id} exists.",
                "dam_id",
            ).envelope()
        sources = []
        for deficiency_id in sorted(self.config.deficiencies):
            record = self.config.deficiencies[deficiency_id]
            if record.dam_id != dam_id:
                continue
            if self._effective_status(record) != "OPEN":
                continue
            determination = self._determination_current(record.current_open_determination_id)
            if determination is None or determination.status == "VOID":
                continue
            if determination.pool_restriction_elevation_ft is None:
                continue
            sources.append((determination.pool_restriction_elevation_ft, record.deficiency_id))
        binding = min(value for value, _ in sources) if sources else None
        return {
            "dam_id": dam.dam_id,
            "normal_pool_elevation_ft": dam.normal_pool_elevation_ft,
            "spillway_crest_elevation_ft": dam.spillway_crest_elevation_ft,
            "binding_pool_restriction_elevation_ft": binding,
            "source_deficiency_ids": [deficiency_id for _, deficiency_id in sources],
            "as_of": self._now_denver(),
        }


TOOL_CLASS = DamSafetyBureau
