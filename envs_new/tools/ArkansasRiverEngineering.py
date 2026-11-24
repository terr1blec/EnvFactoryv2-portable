"""ArkansasRiverEngineering — structural engineer of record for the Crosstown Arena
foundation (TUL-ARENA-2026, Tulsa).

Receives ASTM C39 cylinder-break strength reports from SoonerMaterialsLab, evaluates them
against the 4000 psi design basis, and exports versioned acceptance determinations to
CrosstownBuilders and TulsaBuildingInspection.
"""

import math
from datetime import datetime, timezone
from fractions import Fraction
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- constants

REPORT_STATUSES = ("PASS", "FAIL", "VOID")
DECISIONS = ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED")
RECIPIENTS = ("CrosstownBuilders", "TulsaBuildingInspection")
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


# --------------------------------------------------------------------------- errors


class _Refusal(Exception):
    """A controlled business refusal; nothing is written when it is raised."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise _Refusal(code, message, field)


# --------------------------------------------------------------------------- helpers


def _need_text(value, field: str) -> str:
    if not isinstance(value, str):
        _refuse("invalid_argument", f"{field} must be a string.", field)
    if not value.strip():
        _refuse("invalid_argument", f"{field} must not be empty.", field)
    return value


def _need_int(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("invalid_argument", f"{field} must be an integer (JSON number without a decimal point).", field)
    if value < minimum:
        _refuse("invalid_argument", f"{field} must be at least {minimum}.", field)
    return value


def _need_number(value, field: str, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("invalid_argument", f"{field} must be a JSON number.", field)
    if not math.isfinite(value):
        _refuse("invalid_argument", f"{field} must be a finite number.", field)
    if positive and value <= 0:
        _refuse("invalid_argument", f"{field} must be greater than zero.", field)
    return float(value)


def _need_choice(value, choices, field: str) -> str:
    if not isinstance(value, str):
        _refuse("invalid_argument", f"{field} must be a string.", field)
    if value not in choices:
        _refuse("invalid_argument", f"{field} must be one of {', '.join(choices)}.", field)
    return value


def _need_optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        _refuse("invalid_argument", f"{field} must be a string or null.", field)
    return value


def _need_flag(value, field: str) -> bool:
    if not isinstance(value, bool):
        _refuse("invalid_argument", f"{field} must be true or false.", field)
    return value


def _try_dt(value) -> Optional[datetime]:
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
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        _refuse("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp string.", field)
    parsed = _try_dt(value)
    if parsed is None:
        _refuse(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timestamp with an explicit UTC offset, for example 2026-07-14T15:30:00Z.",
            field,
        )
    return parsed


def _sort_instant(value) -> datetime:
    parsed = _try_dt(value)
    return parsed if parsed is not None else EPOCH


def _frac(value) -> Fraction:
    """Exact decimal value of a stored JSON number, never a binary-float approximation."""
    if isinstance(value, int) and not isinstance(value, bool):
        return Fraction(value)
    return Fraction(str(value))


# --------------------------------------------------------------------------- schema


class StrengthReport(BaseModel):
    report_id: str = Field(default="", description="Lab-issued report identity shared by all versions.")
    report_version: int = Field(default=1, ge=1, description="Lab-assigned version; highest stored is current.")
    report_status: Literal["PASS", "FAIL", "VOID"] = Field(
        default="PASS", description="Peer-asserted PASS | FAIL | VOID, stored verbatim."
    )
    project_id: str = Field(default="", description="Project the lab attributes the samples to.")
    ticket_id: str = Field(default="", description="Delivery ticket the samples came from, as received.")
    ticket_version: int = Field(default=1, ge=1, description="Exact delivery-ticket version cited by the lab.")
    mix_id: str = Field(default="", description="Mix design tested.")
    break_age_days: int = Field(default=28, ge=1, description="Specimen age at break in whole days.")
    compressive_strength_psi: float = Field(default=0.0, ge=0, description="Measured compressive strength in psi.")
    required_strength_psi: float = Field(default=0.0, ge=0, description="Required strength stated by the lab, psi.")
    tested_at: str = Field(default="", description="ISO 8601 UTC specimen break time, preserved across corrections.")
    received_at: str = Field(default="", description="Local import timestamp, outside the wire payload.")


class Delivery(BaseModel):
    recipient: str = Field(default="", description="CrosstownBuilders or TulsaBuildingInspection.")
    delivered_at: str = Field(default="", description="ISO 8601 UTC delivery timestamp.")


class AcceptanceDetermination(BaseModel):
    determination_id: str = Field(default="", description="Engineer-issued determination identity shared by versions.")
    determination_version: int = Field(default=1, ge=1, description="Allocated only at export; highest is current.")
    project_id: str = Field(default="", description="Project of the cited pour location.")
    report_id: str = Field(default="", description="Strength report identity this version relies on.")
    report_version: int = Field(default=1, ge=1, description="Exact report version relied on.")
    pour_location: str = Field(default="", description="Registered placing identifier this determination names.")
    decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"] = Field(
        default="ACCEPTED", description="ACCEPTED | ACCEPTED_WITH_CONDITIONS | REJECTED | REVOKED."
    )
    conditions: Optional[str] = Field(default=None, description="Null means no conditions.")
    effective_at: str = Field(default="", description="ISO 8601 UTC instant the determination takes effect.")
    exported_at: str = Field(default="", description="Local freeze timestamp, outside the wire payload.")
    deliveries: List[Delivery] = Field(
        default_factory=list, description="Local audit trail of deliveries, never part of the payload."
    )


class DeterminationDraft(BaseModel):
    draft_id: str = Field(default="", description="Local draft identity used by update, discard and export.")
    determination_id: str = Field(default="", description="Target determination identity.")
    report_id: str = Field(default="", description="Report the payload will cite.")
    report_version: int = Field(default=1, ge=1, description="Exact report version the payload will cite.")
    pour_location: str = Field(default="", description="Registered placing identifier the payload will name.")
    decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"] = Field(
        default="ACCEPTED", description="Decision the payload will carry."
    )
    conditions: Optional[str] = Field(default=None, description="Conditions text or null, mirroring the wire field.")
    effective_at: str = Field(default="", description="Planned effective instant, re-validated at export.")
    created_at: str = Field(default="", description="Local creation timestamp.")
    updated_at: str = Field(default="", description="Local timestamp of the last update.")


class PourLocation(BaseModel):
    pour_location: str = Field(default="", description="Placing identifier used on determinations.")
    project_id: str = Field(default="", description="Project owning the placing.")
    mix_id: str = Field(default="", description="Design mix required at this placing.")
    f_c_psi: float = Field(default=0.0, ge=0, description="Design compressive strength for the placing, psi.")
    description: str = Field(default="", description="Human-readable placing name.")


class DesignBasis(BaseModel):
    project_id: str = Field(default="", description="Project identity, TUL-ARENA-2026.")
    project_name: str = Field(default="", description="Project name, Crosstown Arena Foundation.")
    permit_id: str = Field(default="", description="City of Tulsa foundation permit, contextual only.")
    mix_id: str = Field(default="", description="Design mix identity, MD-17-2500.")
    mix_name: str = Field(default="", description="Human-readable mix name.")
    required_strength_psi: float = Field(default=0.0, ge=0, description="Design f'c in psi at the designated age.")
    testing_standard: str = Field(default="", description="Cylinder compressive strength standard, ASTM-C39.")
    acceptance_tolerance_psi: float = Field(default=0.0, ge=0, description="Individual-test tolerance in psi.")
    min_individual_strength_psi: float = Field(default=0.0, ge=0, description="Individual-test floor in psi.")
    designated_acceptance_age_days: int = Field(default=28, ge=1, description="Only age eligible for acceptance.")
    core_average_min_percent: float = Field(default=0.0, ge=0, description="Percent of f'c for a three-core average.")
    core_individual_min_percent: float = Field(default=0.0, ge=0, description="Percent of f'c for any single core.")


def _default_design_basis() -> Dict[str, DesignBasis]:
    basis = DesignBasis(
        project_id="TUL-ARENA-2026",
        project_name="Crosstown Arena Foundation",
        permit_id="TUL-BP-2026-0451",
        mix_id="MD-17-2500",
        mix_name="4000 psi foundation mix",
        required_strength_psi=4000.0,
        testing_standard="ASTM-C39",
        acceptance_tolerance_psi=500.0,
        min_individual_strength_psi=3500.0,
        designated_acceptance_age_days=28,
        core_average_min_percent=85.0,
        core_individual_min_percent=75.0,
    )
    return {basis.project_id: basis}


def _default_pour_locations() -> Dict[str, PourLocation]:
    location = PourLocation(
        pour_location="FOUNDATION-ZONE-B-TEST-PANEL",
        project_id="TUL-ARENA-2026",
        mix_id="MD-17-2500",
        f_c_psi=4000.0,
        description="Arena foundation test panel B",
    )
    return {location.pour_location: location}


class ArkansasRiverEngineeringState(BaseModel):
    current_time: str = Field(
        default="2026-06-15T13:00:00+00:00", description="Authoritative current instant, ISO 8601 UTC."
    )
    draft_seq: int = Field(default=0, ge=0, description="Counter backing local draft identifiers.")
    design_basis: Dict[str, DesignBasis] = Field(
        default_factory=_default_design_basis, description="Immutable project acceptance criteria by project_id."
    )
    pour_locations: Dict[str, PourLocation] = Field(
        default_factory=_default_pour_locations, description="Design-basis placing register keyed by pour_location."
    )
    strength_reports: Dict[str, StrengthReport] = Field(
        default_factory=dict, description="Received report versions keyed by report_id and version."
    )
    determinations: Dict[str, AcceptanceDetermination] = Field(
        default_factory=dict, description="Exported determination versions keyed by determination_id and version."
    )
    drafts: Dict[str, DeterminationDraft] = Field(
        default_factory=dict, description="Unsent determination drafts keyed by draft_id."
    )


DATABASE_SCHEMA = [
    StrengthReport,
    Delivery,
    AcceptanceDetermination,
    DeterminationDraft,
    PourLocation,
    DesignBasis,
    ArkansasRiverEngineeringState,
]


# --------------------------------------------------------------------------- authoring


AUTHORING_POLICY = {
    "seed": ["/strength_reports", "/determinations", "/drafts", "/draft_seq"],
    "advance": ["/determinations", "/drafts", "/draft_seq"],
    "protected": [
        "/design_basis",
        "/pour_locations",
        "/strength_reports/*/report_id",
        "/strength_reports/*/report_version",
        "/determinations/*/determination_id",
        "/determinations/*/determination_version",
    ],
    "collections": {
        "/drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DFT-"},
        "/pour_locations": {"key": "pour_location"},
    },
}


def _authoring_report_label(record: dict) -> str:
    return f"{record.get('report_id')} version {record.get('report_version')}"


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authored state without mutating it; raises ValueError on a domain violation."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode {mode!r}; expected 'seed' or 'advance'.")
    before = before or {}
    after = after or {}

    reports_before = before.get("strength_reports") or {}
    reports_after = after.get("strength_reports") or {}
    dets_before = before.get("determinations") or {}
    dets_after = after.get("determinations") or {}
    locations = after.get("pour_locations") or {}
    drafts = after.get("drafts") or {}

    seen_reports = {}
    for key, record in reports_after.items():
        identity = (record.get("report_id"), record.get("report_version"))
        if identity in seen_reports:
            raise ValueError(
                f"Strength report {_authoring_report_label(record)} is stored twice "
                f"(under {seen_reports[identity]!r} and {key!r}); one row per report_id + report_version is accepted."
            )
        seen_reports[identity] = key
        if record.get("report_status") not in REPORT_STATUSES:
            raise ValueError(
                f"Strength report {_authoring_report_label(record)} has report_status "
                f"{record.get('report_status')!r}; accepted values are PASS, FAIL, VOID."
            )
        age = record.get("break_age_days")
        if not isinstance(age, int) or age < 1:
            raise ValueError(
                f"Strength report {_authoring_report_label(record)} has break_age_days {age!r}; "
                "a positive integer number of days is required."
            )

    for key, record in reports_before.items():
        if reports_after.get(key) != record:
            raise ValueError(
                f"Strength report {_authoring_report_label(record)} is engineer-immutable and cannot be "
                "changed or removed after receipt; the lab must issue a higher report_version instead."
            )

    seen_dets = {}
    for key, record in dets_after.items():
        identity = (record.get("determination_id"), record.get("determination_version"))
        if identity in seen_dets:
            raise ValueError(
                f"Determination {record.get('determination_id')} version {record.get('determination_version')} "
                f"is stored twice (under {seen_dets[identity]!r} and {key!r})."
            )
        seen_dets[identity] = key
        label = f"{record.get('determination_id')} version {record.get('determination_version')}"
        if record.get("decision") not in DECISIONS:
            raise ValueError(
                f"Determination {label} has decision {record.get('decision')!r}; accepted values are "
                "ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED, REVOKED."
            )
        conditions = record.get("conditions")
        if record.get("decision") == "ACCEPTED_WITH_CONDITIONS":
            if not isinstance(conditions, str) or not conditions.strip():
                raise ValueError(
                    f"Determination {label} is ACCEPTED_WITH_CONDITIONS, so conditions must be non-empty text "
                    f"(received {conditions!r})."
                )
        elif conditions is not None:
            raise ValueError(
                f"Determination {label} is {record.get('decision')}, so conditions must be null "
                f"(received {conditions!r})."
            )
        cited = (record.get("report_id"), record.get("report_version"))
        if cited not in seen_reports:
            raise ValueError(
                f"Determination {label} cites strength report {record.get('report_id')} version "
                f"{record.get('report_version')}, which is not present in strength_reports; "
                "receive that report version first."
            )
        if record.get("pour_location") not in locations:
            raise ValueError(
                f"Determination {label} names pour_location {record.get('pour_location')!r}, which is not in "
                f"pour_locations; registered values are {sorted(locations)}."
            )
        for delivery in record.get("deliveries") or []:
            if delivery.get("recipient") not in RECIPIENTS:
                raise ValueError(
                    f"Determination {label} records a delivery to {delivery.get('recipient')!r}; only "
                    "CrosstownBuilders and TulsaBuildingInspection receive acceptance determinations."
                )

    for key, record in dets_before.items():
        current = dets_after.get(key)
        if current is None:
            raise ValueError(
                f"Determination {record.get('determination_id')} version {record.get('determination_version')} "
                "is a frozen exported version and cannot be removed; export a REVOKED version instead."
            )
        stripped_before = {k: v for k, v in record.items() if k != "deliveries"}
        stripped_after = {k: v for k, v in current.items() if k != "deliveries"}
        if stripped_before != stripped_after:
            raise ValueError(
                f"Determination {record.get('determination_id')} version {record.get('determination_version')} "
                "is frozen at export; its payload cannot be rewritten. Export a new version instead."
            )

    for draft_id, draft in drafts.items():
        label = f"draft {draft_id}"
        if draft.get("decision") not in DECISIONS:
            raise ValueError(
                f"Determination {label} has decision {draft.get('decision')!r}; accepted values are "
                "ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED, REVOKED."
            )
        conditions = draft.get("conditions")
        if draft.get("decision") == "ACCEPTED_WITH_CONDITIONS":
            if not isinstance(conditions, str) or not conditions.strip():
                raise ValueError(
                    f"Determination {label} is ACCEPTED_WITH_CONDITIONS, so conditions must be non-empty text."
                )
        elif conditions is not None:
            raise ValueError(
                f"Determination {label} is {draft.get('decision')}, so conditions must be null."
            )
        if (draft.get("report_id"), draft.get("report_version")) not in seen_reports:
            raise ValueError(
                f"Determination {label} cites strength report {draft.get('report_id')} version "
                f"{draft.get('report_version')}, which is not present in strength_reports."
            )
        if draft.get("pour_location") not in locations:
            raise ValueError(
                f"Determination {label} names pour_location {draft.get('pour_location')!r}, which is not in "
                f"pour_locations; registered values are {sorted(locations)}."
            )


# --------------------------------------------------------------------------- environment


class ArkansasRiverEngineering:
    """Structural engineer of record for the Crosstown Arena foundation."""

    def __init__(self, config: dict):
        self.config = ArkansasRiverEngineeringState(**config)

    # ----------------------------------------------------------------- internals

    def _now(self) -> datetime:
        parsed = _try_dt(self.config.current_time)
        return parsed if parsed is not None else EPOCH

    def _report_key(self, report_id: str, version: int) -> str:
        return f"{report_id}::v{version}"

    def _determination_key(self, determination_id: str, version: int) -> str:
        return f"{determination_id}::v{version}"

    def _versions_of(self, report_id: str) -> List[int]:
        return [r.report_version for r in self.config.strength_reports.values() if r.report_id == report_id]

    def _find_report(self, report_id: str, version: int) -> Optional[StrengthReport]:
        for record in self.config.strength_reports.values():
            if record.report_id == report_id and record.report_version == version:
                return record
        return None

    def _current_report(self, report_id: str) -> Optional[StrengthReport]:
        versions = self._versions_of(report_id)
        if not versions:
            return None
        return self._find_report(report_id, max(versions))

    def _current_determination(self, determination_id: str) -> Optional[AcceptanceDetermination]:
        versions = [
            d.determination_version
            for d in self.config.determinations.values()
            if d.determination_id == determination_id
        ]
        if not versions:
            return None
        target = max(versions)
        for record in self.config.determinations.values():
            if record.determination_id == determination_id and record.determination_version == target:
                return record
        return None

    def _find_determination(self, determination_id: str, version: int) -> Optional[AcceptanceDetermination]:
        for record in self.config.determinations.values():
            if record.determination_id == determination_id and record.determination_version == version:
                return record
        return None

    def _basis_for(self, project_id: str) -> Optional[DesignBasis]:
        return self.config.design_basis.get(project_id)

    def _any_basis(self) -> Optional[DesignBasis]:
        for key in sorted(self.config.design_basis):
            return self.config.design_basis[key]
        return None

    def _acceptance_age(self) -> int:
        basis = self._any_basis()
        return basis.designated_acceptance_age_days if basis is not None else 28

    def _report_view(self, record: StrengthReport) -> dict:
        current = max(self._versions_of(record.report_id)) if self._versions_of(record.report_id) else record.report_version
        return {
            "report_id": record.report_id,
            "report_version": record.report_version,
            "report_status": record.report_status,
            "project_id": record.project_id,
            "ticket_id": record.ticket_id,
            "ticket_version": record.ticket_version,
            "mix_id": record.mix_id,
            "break_age_days": record.break_age_days,
            "compressive_strength_psi": record.compressive_strength_psi,
            "required_strength_psi": record.required_strength_psi,
            "tested_at": record.tested_at,
            "received_at": record.received_at,
            "current_version": current,
            "is_current": record.report_version == current,
        }

    def _wire(self, record: AcceptanceDetermination) -> dict:
        return {
            "determination_id": record.determination_id,
            "determination_version": record.determination_version,
            "project_id": record.project_id,
            "report_id": record.report_id,
            "report_version": record.report_version,
            "pour_location": record.pour_location,
            "decision": record.decision,
            "conditions": record.conditions,
            "effective_at": record.effective_at,
        }

    def _series_for(self, pour_location: str, candidate: Optional[StrengthReport] = None) -> List[dict]:
        """Current 28-day tests attributed to a placing, ordered by tested_at then report_id."""
        cited: List[str] = []
        determination_ids = sorted({d.determination_id for d in self.config.determinations.values()})
        for determination_id in determination_ids:
            latest = self._current_determination(determination_id)
            if latest is None or latest.pour_location != pour_location:
                continue
            if latest.report_id not in cited:
                cited.append(latest.report_id)
        chosen: Dict[str, StrengthReport] = {}
        age = self._acceptance_age()
        for report_id in cited:
            current = self._current_report(report_id)
            if current is None or current.report_status == "VOID" or current.break_age_days != age:
                continue
            chosen[report_id] = current
        if candidate is not None:
            chosen[candidate.report_id] = candidate
        ordered = sorted(chosen.values(), key=lambda r: (_sort_instant(r.tested_at), r.report_id))
        return [
            {
                "report_id": r.report_id,
                "report_version": r.report_version,
                "compressive_strength_psi": r.compressive_strength_psi,
                "tested_at": r.tested_at,
                "strength": _frac(r.compressive_strength_psi),
            }
            for r in ordered
        ]

    @staticmethod
    def _triple_averages(series: List[dict]) -> List[Fraction]:
        averages = []
        for index in range(len(series) - 2):
            total = series[index]["strength"] + series[index + 1]["strength"] + series[index + 2]["strength"]
            averages.append(total / 3)
        return averages

    def _plain_accept_ok(self, pour_location: str) -> bool:
        """True when a placing's current test series clears the individual floor and every unrounded triple average."""
        location = self.config.pour_locations.get(pour_location)
        basis = self._basis_for(location.project_id) if location is not None else None
        if basis is None:
            return False
        floor = _frac(basis.min_individual_strength_psi)
        design = _frac(basis.required_strength_psi)
        series = self._series_for(pour_location)
        if any(entry["strength"] < floor for entry in series):
            return False
        return all(average >= design for average in self._triple_averages(series))

    def _peek_draft_id(self):
        number = self.config.draft_seq
        while True:
            number += 1
            candidate = f"DFT-{number:04d}"
            if candidate not in self.config.drafts:
                return number, candidate

    def _invalidate_versions(self, report_id: str, report_version: int) -> List[dict]:
        hits = []
        determination_ids = sorted({d.determination_id for d in self.config.determinations.values()})
        for determination_id in determination_ids:
            latest = self._current_determination(determination_id)
            if latest is None:
                continue
            if latest.report_id == report_id and latest.report_version < report_version:
                hits.append(
                    {
                        "determination_id": latest.determination_id,
                        "determination_version": latest.determination_version,
                        "report_id": latest.report_id,
                        "report_version": latest.report_version,
                    }
                )
        return hits

    def _validate_payload(
        self,
        determination_id,
        report_id,
        report_version,
        pour_location,
        decision,
        conditions,
        effective_at,
    ) -> dict:
        det_id = _need_text(determination_id, "determination_id")
        rid = _need_text(report_id, "report_id")
        version = _need_int(report_version, "report_version", minimum=1)
        location_id = _need_text(pour_location, "pour_location")
        decision_value = _need_choice(decision, DECISIONS, "decision")
        conditions_value = _need_optional_text(conditions, "conditions")
        effective_dt = _parse_instant(effective_at, "effective_at")

        report = self._find_report(rid, version)
        if report is None:
            versions = sorted(self._versions_of(rid))
            if versions:
                _refuse(
                    "unknown_report_version",
                    f"Report {rid} version {version} has not been received; stored versions are {versions}.",
                    "report_version",
                )
            _refuse("unknown_report_version", f"Report {rid} has not been received.", "report_id")

        current_version = max(self._versions_of(rid))
        if version != current_version:
            _refuse(
                "superseded_report_version",
                f"Report {rid} version {version} is superseded by version {current_version}; cite version {current_version}.",
                "report_version",
            )

        if decision_value == "ACCEPTED_WITH_CONDITIONS":
            if not conditions_value or not conditions_value.strip():
                _refuse(
                    "conditions_required",
                    "ACCEPTED_WITH_CONDITIONS requires non-empty conditions text describing the imposed measures.",
                    "conditions",
                )
        elif conditions_value is not None:
            _refuse(
                "conditions_not_allowed",
                f"conditions must be null for a {decision_value} determination.",
                "conditions",
            )

        if effective_dt > self._now():
            _refuse(
                "effective_at_in_future",
                f"effective_at {effective_at} is later than the current time {self.config.current_time}; "
                "a determination cannot be exported before it takes effect.",
                "effective_at",
            )
        tested_dt = _try_dt(report.tested_at)
        if tested_dt is not None and effective_dt < tested_dt:
            _refuse(
                "effective_at_before_report",
                f"effective_at {effective_at} precedes the cited report's tested_at {report.tested_at}.",
                "effective_at",
            )

        latest = self._current_determination(det_id)
        if latest is not None:
            latest_dt = _try_dt(latest.effective_at)
            if latest_dt is not None and effective_dt < latest_dt:
                _refuse(
                    "effective_at_before_previous_version",
                    f"effective_at {effective_at} precedes determination version {latest.determination_version} "
                    f"effective_at {latest.effective_at}; versions take effect in order.",
                    "effective_at",
                )

        if decision_value == "REVOKED":
            if latest is None:
                _refuse(
                    "unknown_determination",
                    f"Determination {det_id} has no exported version to revoke.",
                    "determination_id",
                )
            if location_id != latest.pour_location:
                _refuse(
                    "pour_location_mismatch",
                    f"A REVOKED version must keep pour_location {latest.pour_location} from version "
                    f"{latest.determination_version}; a different placing requires a new determination_id.",
                    "pour_location",
                )
            if rid != latest.report_id:
                _refuse(
                    "report_id_mismatch",
                    f"A REVOKED version must cite report_id {latest.report_id}, the basis of version "
                    f"{latest.determination_version}.",
                    "report_id",
                )
            location = self.config.pour_locations.get(location_id)
            project_id = location.project_id if location is not None else latest.project_id
            return {
                "report": report,
                "location": location,
                "effective_at": effective_at,
                "project_id": project_id,
            }

        if latest is not None and rid != latest.report_id:
            _refuse(
                "report_id_change_requires_revocation",
                f"Determination {det_id} already cites report_id {latest.report_id} (version "
                f"{latest.determination_version}); a cited report may only be corrected to a newer version of the same "
                f"report_id. A wrong cited report is retired by exporting a REVOKED version of {det_id} and issuing a "
                "determination under a new determination_id.",
                "report_id",
            )

        if report.report_status == "VOID":
            _refuse(
                "void_report",
                f"Report {rid} version {version} is VOID; a withdrawn report supports no determination.",
                "report_id",
            )
        age = self._acceptance_age()
        if report.break_age_days != age:
            _refuse(
                "ineligible_break_age",
                f"Report {rid} version {version} is a {report.break_age_days}-day break; only the "
                f"{age}-day result is eligible for an acceptance determination.",
                "report_id",
            )
        location = self.config.pour_locations.get(location_id)
        if location is None:
            _refuse(
                "unknown_pour_location",
                f"Pour location {location_id} is not in the engineer's register of structural placings.",
                "pour_location",
            )
        if location.project_id != report.project_id:
            _refuse(
                "pour_location_project_mismatch",
                f"Pour location {location_id} belongs to project {location.project_id}, but the report is for "
                f"project {report.project_id}.",
                "pour_location",
            )
        if location.mix_id != report.mix_id:
            _refuse(
                "pour_location_mix_mismatch",
                f"Pour location {location_id} is designed for mix {location.mix_id}, but the report tested mix "
                f"{report.mix_id}.",
                "pour_location",
            )
        basis = self._basis_for(location.project_id)
        if basis is None:
            _refuse(
                "no_design_basis",
                f"No design basis is registered for project {location.project_id}.",
                "pour_location",
            )
        if _frac(report.required_strength_psi) != _frac(basis.required_strength_psi):
            _refuse(
                "required_strength_mismatch",
                f"Report {rid} version {version} states required_strength_psi {report.required_strength_psi}, but "
                f"the design basis for {location.project_id} is {basis.required_strength_psi} psi; this report does "
                "not apply to the element.",
                "report_id",
            )
        if latest is not None and location_id != latest.pour_location:
            _refuse(
                "pour_location_change_requires_revocation",
                f"Determination {det_id} already names pour_location {latest.pour_location}; a wrong placing is "
                "retired by exporting a REVOKED version and issuing a determination under a new determination_id.",
                "pour_location",
            )

        strength = _frac(report.compressive_strength_psi)
        design = _frac(basis.required_strength_psi)
        floor = _frac(basis.min_individual_strength_psi)
        if decision_value == "ACCEPTED":
            if strength < design:
                _refuse(
                    "strength_below_design",
                    f"Report {rid} version {version} measured {report.compressive_strength_psi} psi, below the "
                    f"{basis.required_strength_psi} psi design strength; use ACCEPTED_WITH_CONDITIONS when the "
                    f"{basis.min_individual_strength_psi} psi individual floor is met.",
                    "decision",
                )
            series = self._series_for(location_id, report)
            breaches = [e for e in series if e["strength"] < floor]
            if breaches:
                _refuse(
                    "individual_floor_breach",
                    f"Pour location {location_id} has report {breaches[0]['report_id']} at "
                    f"{breaches[0]['compressive_strength_psi']} psi, below the "
                    f"{basis.min_individual_strength_psi} psi individual floor; plain ACCEPTED is blocked until that "
                    "report is corrected at or above the floor or voided.",
                    "decision",
                )
            low_averages = [a for a in self._triple_averages(series) if a < design]
            if low_averages:
                _refuse(
                    "three_test_average_below_design",
                    f"Pour location {location_id} has a three-consecutive-test average of "
                    f"{float(low_averages[0])} psi, below the {basis.required_strength_psi} psi design strength; plain "
                    "ACCEPTED is not available.",
                    "decision",
                )
        elif decision_value == "REJECTED":
            if strength >= floor:
                _refuse(
                    "rejection_not_supported",
                    f"Report {rid} version {version} measured {report.compressive_strength_psi} psi, at or above the "
                    f"{basis.min_individual_strength_psi} psi individual floor; REJECTED requires a strength below "
                    "that floor.",
                    "decision",
                )
        return {
            "report": report,
            "location": location,
            "effective_at": effective_at,
            "project_id": location.project_id,
        }

    # ----------------------------------------------------------------- tools

    @tool
    def import_strength_report(
        self,
        report_id: str,
        report_version: int,
        report_status: Literal["PASS", "FAIL", "VOID"],
        project_id: str,
        ticket_id: str,
        ticket_version: int,
        mix_id: str,
        break_age_days: int,
        compressive_strength_psi: float,
        required_strength_psi: float,
        tested_at: str,
    ) -> dict:
        """Receive one strength-report version exactly as SoonerMaterialsLab sent it, making it the current version of its report_id.

        Args:
            report_id: Lab report identity shared by all versions, e.g. SR-2026-0031.
            report_version: Lab-assigned integer version, at least 1; must exceed every version already held for report_id.
            report_status: PASS, FAIL or VOID as asserted by the lab; stored verbatim, VOID withdraws the version as a basis.
            project_id: Project the lab attributes the samples to, e.g. TUL-ARENA-2026.
            ticket_id: Delivery ticket the samples came from, e.g. DT-2026-0187; stored as received, not verified locally.
            ticket_version: Exact delivery-ticket version cited by the lab, at least 1.
            mix_id: Mix design tested, e.g. MD-17-2500.
            break_age_days: Specimen age at break in whole days; only 28 is the designated acceptance age.
            compressive_strength_psi: Measured compressive strength in psi, greater than zero.
            required_strength_psi: Required strength stated by the lab in psi, greater than zero.
            tested_at: ISO 8601 UTC specimen break time; may not be later than the current time.

        Returns:
            The stored report version with received_at, current_version and is_current, or an error object; a duplicate
            or out-of-order version is refused with no write.
        """
        try:
            rid = _need_text(report_id, "report_id")
            version = _need_int(report_version, "report_version", minimum=1)
            status = _need_choice(report_status, REPORT_STATUSES, "report_status")
            project = _need_text(project_id, "project_id")
            ticket = _need_text(ticket_id, "ticket_id")
            ticket_ver = _need_int(ticket_version, "ticket_version", minimum=1)
            mix = _need_text(mix_id, "mix_id")
            age = _need_int(break_age_days, "break_age_days", minimum=1)
            strength = _need_number(compressive_strength_psi, "compressive_strength_psi", positive=True)
            required = _need_number(required_strength_psi, "required_strength_psi", positive=True)
            tested_dt = _parse_instant(tested_at, "tested_at")

            if tested_dt > self._now():
                _refuse(
                    "future_report",
                    f"tested_at {tested_at} is later than the current time {self.config.current_time}; a break cannot "
                    "be received before it occurs.",
                    "tested_at",
                )
            held = self._versions_of(rid)
            if version in held:
                _refuse(
                    "duplicate_report_version",
                    f"Report {rid} version {version} has already been received.",
                    "report_version",
                )
            if held and version < max(held):
                _refuse(
                    "out_of_order_report_version",
                    f"Report {rid} version {version} is lower than the highest stored version {max(held)}; versions "
                    "arrive in increasing order and are never reused.",
                    "report_version",
                )

            record = StrengthReport(
                report_id=rid,
                report_version=version,
                report_status=status,
                project_id=project,
                ticket_id=ticket,
                ticket_version=ticket_ver,
                mix_id=mix,
                break_age_days=age,
                compressive_strength_psi=strength,
                required_strength_psi=required,
                tested_at=tested_at,
                received_at=self.config.current_time,
            )
            self.config.strength_reports[self._report_key(rid, version)] = record
            return self._report_view(record)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_strength_reports(
        self,
        report_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
        mix_id: Optional[str] = None,
        report_status: Optional[Literal["PASS", "FAIL", "VOID"]] = None,
        break_age_days: Optional[int] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read back received strength-report versions verbatim, with derived currentness, ordered by tested_at.

        Args:
            report_id: Restrict to versions of one report identity.
            ticket_id: Restrict to reports citing one delivery ticket.
            mix_id: Restrict to one mix design.
            report_status: Restrict to PASS, FAIL or VOID.
            break_age_days: Restrict to one specimen age in days.
            current_only: When true return only the highest stored version of each report_id; defaults to false.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            Object with items (each complete wire payload plus received_at, current_version and is_current), total,
            limit and offset.
        """
        try:
            rid = None if report_id is None else _need_text(report_id, "report_id")
            ticket = None if ticket_id is None else _need_text(ticket_id, "ticket_id")
            mix = None if mix_id is None else _need_text(mix_id, "mix_id")
            status = None if report_status is None else _need_choice(report_status, REPORT_STATUSES, "report_status")
            age = None if break_age_days is None else _need_int(break_age_days, "break_age_days", minimum=1)
            only_current = _need_flag(current_only, "current_only")
            page_size = _need_int(limit, "limit", minimum=1)
            if page_size > 200:
                _refuse("invalid_argument", "limit must be at most 200.", "limit")
            skip = _need_int(offset, "offset", minimum=0)

            records = list(self.config.strength_reports.values())
            if rid is not None:
                records = [r for r in records if r.report_id == rid]
            if ticket is not None:
                records = [r for r in records if r.ticket_id == ticket]
            if mix is not None:
                records = [r for r in records if r.mix_id == mix]
            if status is not None:
                records = [r for r in records if r.report_status == status]
            if age is not None:
                records = [r for r in records if r.break_age_days == age]
            if only_current:
                current = {}
                for record in records:
                    if record.report_id not in current or record.report_version > current[record.report_id]:
                        current[record.report_id] = record.report_version
                records = [
                    r for r in records if current.get(r.report_id) == r.report_version
                ]
            records.sort(key=lambda r: (_sort_instant(r.tested_at), r.report_id, r.report_version))
            total = len(records)
            window = records[skip: skip + page_size]
            return {
                "items": [self._report_view(r) for r in window],
                "total": total,
                "limit": page_size,
                "offset": skip,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def evaluate_strength_report(self, report_id: str, report_version: int) -> dict:
        """Expose the derived acceptance checks for one stored report version without writing anything.

        Args:
            report_id: Report identity, from list_strength_reports or an import response.
            report_version: Exact stored version to evaluate.

        Returns:
            Eligibility checks, ineligibility reasons, per-pour-location series evidence with recommended_decision, and
            the current determination versions this report version makes stale. Pure read; nothing is stored.
        """
        try:
            rid = _need_text(report_id, "report_id")
            version = _need_int(report_version, "report_version", minimum=1)
            report = self._find_report(rid, version)
            if report is None:
                versions = sorted(self._versions_of(rid))
                if versions:
                    _refuse(
                        "unknown_report_version",
                        f"Report {rid} version {version} has not been received; stored versions are {versions}.",
                        "report_version",
                    )
                _refuse("unknown_report_version", f"Report {rid} has not been received.", "report_id")

            current_version = max(self._versions_of(rid))
            is_current = version == current_version
            basis = self._basis_for(report.project_id) or self._any_basis()
            age = self._acceptance_age()
            checks = {
                "current_version": is_current,
                "not_void": report.report_status != "VOID",
                "project_matches_design_basis": basis is not None and report.project_id == basis.project_id,
                "required_strength_matches_design": basis is not None
                and _frac(report.required_strength_psi) == _frac(basis.required_strength_psi),
                "designated_acceptance_age": report.break_age_days == age,
            }
            reasons = []
            if not checks["current_version"]:
                reasons.append(
                    f"report_version_not_current: version {current_version} is the current version of {rid}."
                )
            if not checks["not_void"]:
                reasons.append("report_void: the lab withdrew this report version as a basis.")
            if not checks["project_matches_design_basis"]:
                reasons.append(
                    f"project_mismatch: the report names project {report.project_id}, which has no matching design basis."
                )
            if not checks["required_strength_matches_design"]:
                reasons.append(
                    f"required_strength_mismatch: the report states {report.required_strength_psi} psi required "
                    "strength, which does not match the design basis."
                )
            if not checks["designated_acceptance_age"]:
                reasons.append(
                    f"ineligible_break_age: a {report.break_age_days}-day break is not the designated {age}-day "
                    "acceptance age."
                )

            strength = _frac(report.compressive_strength_psi)
            design = _frac(basis.required_strength_psi) if basis is not None else Fraction(4000)
            floor = _frac(basis.min_individual_strength_psi) if basis is not None else Fraction(3500)

            locations = [
                loc
                for loc in self.config.pour_locations.values()
                if loc.project_id == report.project_id
            ]
            locations.sort(key=lambda loc: loc.pour_location)
            location_views = []
            any_mix_match = False
            for loc in locations:
                mix_matches = loc.mix_id == report.mix_id
                if mix_matches:
                    any_mix_match = True
                eligible_here = mix_matches and all(checks.values())
                if eligible_here:
                    series = self._series_for(loc.pour_location, report)
                    averages = self._triple_averages(series)
                    meets_flat = all(entry["strength"] >= floor for entry in series)
                    meets_average = all(average >= design for average in averages) if averages else None
                    if strength < floor:
                        recommended = "REJECTED"
                    elif strength >= design and meets_flat and (meets_average is not False):
                        recommended = "ACCEPTED"
                    else:
                        recommended = "ACCEPTED_WITH_CONDITIONS"
                else:
                    series = []
                    averages = []
                    meets_flat = strength >= floor
                    meets_average = None
                    recommended = None
                location_views.append(
                    {
                        "pour_location": loc.pour_location,
                        "mix_matches": mix_matches,
                        "series_size": len(series),
                        "three_test_averages": [float(average) for average in averages],
                        "meets_average_criterion": meets_average,
                        "meets_individual_floor": meets_flat,
                        "meets_design_strength": strength >= design,
                        "recommended_decision": recommended,
                    }
                )
            if not any_mix_match:
                reasons.append(
                    f"no_matching_pour_location: no registered placing for project {report.project_id} is designed "
                    f"for mix {report.mix_id}."
                )

            eligible = all(checks.values()) and any_mix_match
            invalidates = self._invalidate_versions(rid, version) if is_current else []
            return {
                "report_id": report.report_id,
                "report_version": report.report_version,
                "report_current_version": current_version,
                "is_current": is_current,
                "report_status": report.report_status,
                "break_age_days": report.break_age_days,
                "compressive_strength_psi": report.compressive_strength_psi,
                "required_strength_psi": report.required_strength_psi,
                "tested_at": report.tested_at,
                "cited_ticket": {"ticket_id": report.ticket_id, "ticket_version": report.ticket_version},
                "checks": checks,
                "eligible_for_determination": eligible,
                "ineligibility_reasons": reasons,
                "pour_locations": location_views,
                "invalidates_determination_versions": invalidates,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_pour_locations(self, project_id: Optional[str] = None, mix_id: Optional[str] = None) -> dict:
        """List the engineer's registered placing identifiers, because a strength report carries no pour location.

        Args:
            project_id: Restrict to one project, e.g. TUL-ARENA-2026.
            mix_id: Restrict to placings designed for one mix, e.g. MD-17-2500.

        Returns:
            Object with items (pour_location, project_id, mix_id, f_c_psi, description) and total; a determination may
            only name a registered location matching the cited report.
        """
        try:
            project = None if project_id is None else _need_text(project_id, "project_id")
            mix = None if mix_id is None else _need_text(mix_id, "mix_id")
            rows = list(self.config.pour_locations.values())
            if project is not None:
                rows = [r for r in rows if r.project_id == project]
            if mix is not None:
                rows = [r for r in rows if r.mix_id == mix]
            rows.sort(key=lambda r: r.pour_location)
            return {"items": [r.model_dump() for r in rows], "total": len(rows)}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_design_basis(self, project_id: str) -> dict:
        """Read the immutable project acceptance criteria used by every evaluation.

        Args:
            project_id: Project whose criteria are requested, e.g. TUL-ARENA-2026.

        Returns:
            The criteria row: design f'c, testing standard, individual-test tolerance and floor, designated acceptance
            age and core-adequacy percentages. An unknown project is refused.
        """
        try:
            project = _need_text(project_id, "project_id")
            basis = self._basis_for(project)
            if basis is None:
                _refuse(
                    "unknown_project",
                    f"No design basis is registered for project {project}; known projects are "
                    f"{sorted(self.config.design_basis)}.",
                    "project_id",
                )
            return basis.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def create_determination_draft(
        self,
        determination_id: str,
        report_id: str,
        report_version: int,
        pour_location: str,
        decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"],
        conditions: Optional[str],
        effective_at: str,
    ) -> dict:
        """Prepare the exact acceptance-determination payload for a new determination, a revision, or a revocation.

        Args:
            determination_id: Target determination identity: existing when revising or revoking, new for a fresh determination.
            report_id: Strength report to cite, from list_strength_reports; for an existing determination_id it must equal
                the latest exported version's report_id, since a wrong cited report is retired by REVOKED plus a new ID.
            report_version: Exact report version to cite; must be the current version of that report_id.
            pour_location: Registered placing identifier from list_pour_locations matching the report's project and mix;
                for an existing determination_id it must equal the latest exported version's pour_location.
            decision: ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED or REVOKED; REVOKED needs no lab supersession.
            conditions: Required non-empty text for ACCEPTED_WITH_CONDITIONS; null for every other decision.
            effective_at: ISO 8601 UTC instant the determination takes effect; not before the cited tested_at, not
                before the previous version's effective_at, and not after the current time.

        Returns:
            The stored draft with its draft_id; no determination_version is allocated. A refused call writes nothing.
        """
        try:
            det_id = _need_text(determination_id, "determination_id")
            for draft in self.config.drafts.values():
                if draft.determination_id == det_id:
                    _refuse(
                        "draft_already_open",
                        f"Draft {draft.draft_id} is already open for determination {det_id}; update, discard or "
                        "export it before preparing another.",
                        "determination_id",
                    )
            resolved = self._validate_payload(
                det_id, report_id, report_version, pour_location, decision, conditions, effective_at
            )
            number, draft_id = self._peek_draft_id()
            now = self.config.current_time
            location_row = resolved["location"]
            location_id = location_row.pour_location if location_row is not None else pour_location
            draft = DeterminationDraft(
                draft_id=draft_id,
                determination_id=det_id,
                report_id=resolved["report"].report_id,
                report_version=resolved["report"].report_version,
                pour_location=location_id,
                decision=decision,
                conditions=conditions,
                effective_at=effective_at,
                created_at=now,
                updated_at=now,
            )
            self.config.draft_seq = number
            self.config.drafts[draft_id] = draft
            return draft.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def update_determination_draft(
        self,
        draft_id: str,
        report_id: str,
        report_version: int,
        pour_location: str,
        decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"],
        conditions: Optional[str],
        effective_at: str,
    ) -> dict:
        """Replace the contents of an unsent draft before anything is exported, keeping its draft_id and creation time.

        Args:
            draft_id: Draft to replace, from create_determination_draft or list_determination_drafts.
            report_id: Strength report to cite; must remain the existing determination's report_id, because a wrong cited
                report is retired by a REVOKED version plus a determination under a new determination_id.
            report_version: Exact report version to cite; must be the current version of that report_id.
            pour_location: Registered placing identifier matching the report's project and mix; must remain the existing
                determination's pour_location.
            decision: ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED or REVOKED; REVOKED needs no lab supersession.
            conditions: Required non-empty text for ACCEPTED_WITH_CONDITIONS; null for every other decision.
            effective_at: ISO 8601 UTC effective instant, re-validated against the cited tested_at and the current time.

        Returns:
            The updated draft with a refreshed updated_at; every creation rule is re-run and a refused call writes
            nothing, leaving the previous draft contents intact.
        """
        try:
            target = _need_text(draft_id, "draft_id")
            draft = self.config.drafts.get(target)
            if draft is None:
                _refuse("unknown_draft", f"Draft {target} does not exist.", "draft_id")
            resolved = self._validate_payload(
                draft.determination_id,
                report_id,
                report_version,
                pour_location,
                decision,
                conditions,
                effective_at,
            )
            location_row = resolved["location"]
            location_id = location_row.pour_location if location_row is not None else pour_location
            updated = DeterminationDraft(
                draft_id=draft.draft_id,
                determination_id=draft.determination_id,
                report_id=resolved["report"].report_id,
                report_version=resolved["report"].report_version,
                pour_location=location_id,
                decision=decision,
                conditions=conditions,
                effective_at=effective_at,
                created_at=draft.created_at,
                updated_at=self.config.current_time,
            )
            self.config.drafts[target] = updated
            return updated.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def discard_determination_draft(self, draft_id: str) -> dict:
        """Abandon an unsent draft without allocating a determination version or notifying any recipient.

        Args:
            draft_id: Draft to discard, from create_determination_draft or list_determination_drafts.

        Returns:
            Object with the discarded draft_id and discarded=true; exported versions and the determination_id are
            untouched. An unknown draft_id is refused with no write.
        """
        try:
            target = _need_text(draft_id, "draft_id")
            if target not in self.config.drafts:
                _refuse("unknown_draft", f"Draft {target} does not exist.", "draft_id")
            del self.config.drafts[target]
            return {"draft_id": target, "discarded": True}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_determination_drafts(self, determination_id: Optional[str] = None) -> dict:
        """List open unsent drafts with their draft_ids, ordered by creation time.

        Args:
            determination_id: Restrict to drafts targeting one determination identity.

        Returns:
            Object with items (each draft including draft_id, determination_id, cited report, pour_location, decision,
            conditions and timestamps) and total.
        """
        try:
            det_id = None if determination_id is None else _need_text(determination_id, "determination_id")
            drafts = list(self.config.drafts.values())
            if det_id is not None:
                drafts = [d for d in drafts if d.determination_id == det_id]
            drafts.sort(key=lambda d: (_sort_instant(d.created_at), d.draft_id))
            return {"items": [d.model_dump() for d in drafts], "total": len(drafts)}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def export_acceptance_determination(self, draft_id: str) -> dict:
        """Freeze a validated draft into the next determination_version and deliver the identical payload to both recipients.

        Args:
            draft_id: Validated draft to freeze and deliver, from create_determination_draft or list_determination_drafts.

        Returns:
            The nine-key wire payload (determination_id, determination_version, project_id, report_id, report_version,
            pour_location, decision, conditions, effective_at). All draft rules are re-run first; a failed check keeps
            the draft and writes nothing.
        """
        try:
            target = _need_text(draft_id, "draft_id")
            draft = self.config.drafts.get(target)
            if draft is None:
                _refuse("unknown_draft", f"Draft {target} does not exist.", "draft_id")
            resolved = self._validate_payload(
                draft.determination_id,
                draft.report_id,
                draft.report_version,
                draft.pour_location,
                draft.decision,
                draft.conditions,
                draft.effective_at,
            )
            versions = [
                d.determination_version
                for d in self.config.determinations.values()
                if d.determination_id == draft.determination_id
            ]
            next_version = max(versions) + 1 if versions else 1
            now = self.config.current_time
            record = AcceptanceDetermination(
                determination_id=draft.determination_id,
                determination_version=next_version,
                project_id=resolved["project_id"],
                report_id=draft.report_id,
                report_version=draft.report_version,
                pour_location=draft.pour_location,
                decision=draft.decision,
                conditions=draft.conditions,
                effective_at=draft.effective_at,
                exported_at=now,
                deliveries=[Delivery(recipient=name, delivered_at=now) for name in RECIPIENTS],
            )
            self.config.determinations[
                self._determination_key(record.determination_id, record.determination_version)
            ] = record
            del self.config.drafts[target]
            return self._wire(record)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_acceptance_determinations(
        self,
        determination_id: Optional[str] = None,
        pour_location: Optional[str] = None,
        decision: Optional[Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"]] = None,
        report_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read back exported determination versions verbatim with currentness and whether each one authorizes the pour.

        Args:
            determination_id: Restrict to versions of one determination identity.
            pour_location: Restrict to one placing identifier.
            decision: Restrict to ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED or REVOKED.
            report_id: Restrict to versions citing one strength report.
            current_only: When true return only the highest version of each determination_id; defaults to false.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            Object with items (nine wire keys plus exported_at, deliveries, is_current, cited_report_current and
            authorizes), total, limit and offset. Superseded and revoked versions remain readable.
        """
        try:
            det_id = None if determination_id is None else _need_text(determination_id, "determination_id")
            location = None if pour_location is None else _need_text(pour_location, "pour_location")
            decision_value = None if decision is None else _need_choice(decision, DECISIONS, "decision")
            rid = None if report_id is None else _need_text(report_id, "report_id")
            only_current = _need_flag(current_only, "current_only")
            page_size = _need_int(limit, "limit", minimum=1)
            if page_size > 200:
                _refuse("invalid_argument", "limit must be at most 200.", "limit")
            skip = _need_int(offset, "offset", minimum=0)

            records = list(self.config.determinations.values())
            if det_id is not None:
                records = [r for r in records if r.determination_id == det_id]
            if location is not None:
                records = [r for r in records if r.pour_location == location]
            if decision_value is not None:
                records = [r for r in records if r.decision == decision_value]
            if rid is not None:
                records = [r for r in records if r.report_id == rid]

            highest = {}
            for record in self.config.determinations.values():
                if record.determination_id not in highest or record.determination_version > highest[record.determination_id]:
                    highest[record.determination_id] = record.determination_version
            if only_current:
                records = [r for r in records if highest.get(r.determination_id) == r.determination_version]

            records.sort(key=lambda r: (r.determination_id, r.determination_version))
            now = self._now()
            items = []
            for record in records:
                current_version = highest.get(record.determination_id)
                cited_versions = self._versions_of(record.report_id)
                cited_current = bool(cited_versions) and record.report_version == max(cited_versions)
                cited_report = self._find_report(record.report_id, record.report_version)
                effective_dt = _try_dt(record.effective_at)
                authorizes = bool(
                    current_version == record.determination_version
                    and record.decision in ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS")
                    and cited_current
                    and cited_report is not None
                    and cited_report.report_status != "VOID"
                    and effective_dt is not None
                    and effective_dt <= now
                )
                if authorizes and record.decision == "ACCEPTED":
                    authorizes = self._plain_accept_ok(record.pour_location)
                item = self._wire(record)
                item["exported_at"] = record.exported_at
                item["deliveries"] = [d.model_dump() for d in record.deliveries]
                item["is_current"] = current_version == record.determination_version
                item["cited_report_current"] = cited_current
                item["authorizes"] = authorizes
                items.append(item)
            total = len(items)
            return {
                "items": items[skip: skip + page_size],
                "total": total,
                "limit": page_size,
                "offset": skip,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def retransmit_determination_version(self, determination_id: str, determination_version: int) -> dict:
        """Re-deliver an already frozen determination version byte-for-byte to both recipients without a new version.

        Args:
            determination_id: Determination identity, from list_acceptance_determinations.
            determination_version: Exact frozen version to re-deliver, at least 1.

        Returns:
            The nine stored wire keys, unchanged. One delivery entry per recipient is appended to the version's local
            audit trail; the frozen payload and version number are never re-derived.
        """
        try:
            det_id = _need_text(determination_id, "determination_id")
            version = _need_int(determination_version, "determination_version", minimum=1)
            record = self._find_determination(det_id, version)
            if record is None:
                versions = [
                    d.determination_version
                    for d in self.config.determinations.values()
                    if d.determination_id == det_id
                ]
                if versions:
                    _refuse(
                        "unknown_determination_version",
                        f"Determination {det_id} has no exported version {version}; exported versions are "
                        f"{sorted(versions)}.",
                        "determination_version",
                    )
                _refuse("unknown_determination", f"Determination {det_id} has no exported version.", "determination_id")
            now = self.config.current_time
            record.deliveries.append(Delivery(recipient=RECIPIENTS[0], delivered_at=now))
            record.deliveries.append(Delivery(recipient=RECIPIENTS[1], delivered_at=now))
            return self._wire(record)
        except _Refusal as refusal:
            return refusal.payload()


TOOL_CLASS = ArkansasRiverEngineering
