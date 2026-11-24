"""RidgelineElectric: the pole-owning electric cooperative's joint-use make-ready desk.

Receives NorthForkFiber's versioned make-ready applications, records pole surveys and
APPROVED/DENIED/CONDITIONAL determinations, and exports versioned make-ready responses.
"""

import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


INITIAL_TIME = "2026-04-06T13:00:00+00:00"
COMMUNICATIONS_SAFETY_CLEARANCE_M = 1.016
LOADING_LIMIT_PERCENT = 100.0
APPLICATION_STATUSES = ("SUBMITTED", "CORRECTED", "WITHDRAWN")
DECISIONS = ("APPROVED", "DENIED", "CONDITIONAL")
RESPONSE_ACTIONS = ("ISSUE", "CORRECT", "WITHDRAW", "REPLACE")

APPLICATION_WIRE_FIELDS = (
    "make_ready_id",
    "service_address_id",
    "pole_id",
    "attachment_type",
    "requested_height_m",
    "version",
    "supersedes_version",
    "status",
    "submitted_at",
)
RESPONSE_WIRE_FIELDS = (
    "make_ready_id",
    "application_version",
    "pole_id",
    "decision",
    "conditions",
    "version",
    "supersedes_version",
    "status",
    "completed_at",
)


# --------------------------------------------------------------------------- errors


class _Refusal(Exception):
    """A controlled business refusal raised inside a tool body."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


# --------------------------------------------------------------------------- time


def _load_chicago_zone():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/Chicago")
    except Exception:
        return None


_CHICAGO_TZ = _load_chicago_zone()


def _nth_sunday(year: int, month: int, ordinal: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(days=7 * (ordinal - 1))


def _chicago_local(instant: datetime) -> datetime:
    """America/Chicago wall time for a UTC instant, deterministic without tzdata."""
    if _CHICAGO_TZ is not None:
        return instant.astimezone(_CHICAGO_TZ)
    dst_start = datetime.combine(_nth_sunday(instant.year, 3, 2), time(8, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(instant.year, 11, 1), time(7, 0), tzinfo=timezone.utc)
    offset = timedelta(hours=-5) if dst_start <= instant < dst_end else timedelta(hours=-6)
    return instant + offset


def _parse_utc(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp string", field)
    text = value.strip()
    if not text:
        raise _Refusal("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp string", field)
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-04-06T13:00:00Z",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be ISO 8601 UTC with a 'Z' or '+00:00' offset",
            field,
        )
    return parsed.astimezone(timezone.utc)


# ------------------------------------------------------------------ input coercion


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_text", f"{field} must be a non-empty string", field)
    return value


def _require_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_number", f"{field} must be a number", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_number", f"{field} must be a finite number", field)
    return number


def _require_number_list(value, field: str) -> List[float]:
    if not isinstance(value, list):
        raise _Refusal("invalid_list", f"{field} must be a list of numbers", field)
    return [_require_number(item, field) for item in value]


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_integer", f"{field} must be an integer", field)
    return int(value)


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_boolean", f"{field} must be true or false", field)
    return value


def _require_choice(value, field: str, allowed) -> str:
    text = _require_str(value, field)
    if text not in allowed:
        raise _Refusal("invalid_value", f"{field} must be one of {', '.join(allowed)}", field)
    return text


def _next_sequence_id(existing_keys, prefix: str) -> str:
    highest = 0
    for key in existing_keys:
        if not key.startswith(prefix):
            continue
        suffix = key[len(prefix):]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return f"{prefix}{highest + 1:04d}"


# --------------------------------------------------------------------------- models


class ExistingAttachment(BaseModel):
    owner: str = Field(default="", description="Owner of the existing attachment.")
    attachment_type: str = Field(default="", description="SUPPLY_CONDUCTOR, NEUTRAL, FIBER_STRAND, ...")
    height_m: float = Field(default=0.0, description="Measured attachment height in decimal meters.")


class Pole(BaseModel):
    pole_id: str = Field(default="", description="Pole reference ID, e.g. POL-4417.")
    name: str = Field(default="", description="Shared pole display name.")
    structure_class: str = Field(default="", description="NESC structure class.")
    nominal_length_m: float = Field(default=0.0, description="Nominal pole length in meters.")
    loading_district: str = Field(default="", description="NESC loading district of the structure.")
    existing_attachments: List[ExistingAttachment] = Field(
        default_factory=list, description="Existing attachment inventory in the field."
    )
    last_inspection_date: str = Field(default="", description="Last cyclical inspection, YYYY-MM-DD.")
    replacement_required: bool = Field(
        default=False, description="True when the pole must be replaced before adding an attachment."
    )
    structural_defect: bool = Field(
        default=False, description="True when a structural defect prevents attachment."
    )


class ServiceAddress(BaseModel):
    address_id: str = Field(default="", description="Shared service-address ID.")
    display_name: str = Field(default="", description="Shared service-address display name.")


class JointUseAgreement(BaseModel):
    agreement_id: str = Field(default="", description="Joint-use agreement ID.")
    counterparty: str = Field(default="", description="Attacher counterparty.")
    effective_year: int = Field(default=0, description="Agreement effective year.")
    permitted_attachment_types: List[str] = Field(
        default_factory=list, description="Attachment types the agreement permits."
    )
    survey_response_target_days: int = Field(
        default=0, description="Contractual survey/response target in days."
    )


class ReceivedMakeReadyApplication(BaseModel):
    record_key: str = Field(default="", description="Local storage key '<make_ready_id>#v<version>'.")
    make_ready_id: str = Field(default="", description="Peer business ID, stable across versions.")
    service_address_id: str = Field(default="", description="Shared service-address ID; fixed per business ID.")
    pole_id: str = Field(default="", description="Cooperative pole ID; fixed per business ID.")
    attachment_type: Literal["FIBER_STRAND"] = Field(default="FIBER_STRAND", description="Attachment type.")
    requested_height_m: float = Field(default=0.0, description="Requested attachment height, decimal meters.")
    version: int = Field(default=1, ge=1, description="Positive version; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version, null on version 1."
    )
    status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="Application version status."
    )
    submitted_at: str = Field(default="", description="ISO 8601 UTC source submission time.")
    received_at: str = Field(default="", description="Local receipt timestamp, audit only.")
    received_seq: int = Field(default=0, ge=0, description="Local receipt order, audit only.")


class PoleSurvey(BaseModel):
    survey_id: str = Field(default="", description="Local survey ID.")
    make_ready_id: str = Field(default="", description="Application business ID surveyed.")
    application_version: int = Field(default=1, ge=1, description="Exact upstream version evaluated.")
    pole_id: str = Field(default="", description="Pole derived from the surveyed application version.")
    survey_date: str = Field(default="", description="America/Chicago survey date, YYYY-MM-DD.")
    surveyed_at: str = Field(default="", description="ISO 8601 UTC field-survey time.")
    surveyor: str = Field(default="", description="Surveyor or crew name.")
    measured_existing_attachment_heights_m: List[float] = Field(
        default_factory=list, description="Measured existing attachment heights, decimal meters."
    )
    measured_usable_height_m: float = Field(default=0.0, description="Measured usable attachment height.")
    requested_height_achievable: bool = Field(
        default=False, description="Whether the requested height is achievable on this pole."
    )
    loading_utilization_percent: float = Field(
        default=0.0, description="Evaluated NESC load utilization as a decimal percent."
    )
    clearance_to_supply_m: float = Field(
        default=0.0, description="Vertical clearance to the lowest supply conductor, decimal meters."
    )
    classification: Literal["SIMPLE", "COMPLEX"] = Field(
        default="SIMPLE", description="Make-ready classification."
    )
    findings: str = Field(default="", description="Survey evidence text.")
    status: Literal["RECORDED", "SUPERSEDED"] = Field(default="RECORDED", description="Survey status.")
    supersedes_survey_id: Optional[str] = Field(
        default=None, description="Prior survey replaced by this correction, null when original."
    )


class MakeReadyDecision(BaseModel):
    decision_id: str = Field(default="", description="Local decision ID.")
    make_ready_id: str = Field(default="", description="Application business ID decided.")
    application_version: int = Field(default=1, ge=1, description="Upstream version decided.")
    pole_id: str = Field(default="", description="Pole derived from the application and survey.")
    survey_id: str = Field(default="", description="Authorizing survey ID.")
    decision: Literal["APPROVED", "DENIED", "CONDITIONAL"] = Field(
        default="APPROVED", description="Make-ready determination."
    )
    conditions: Optional[str] = Field(default=None, description="Conditions text; null means no conditions.")
    basis: str = Field(default="", description="Evidence and reasons for the determination.")
    decided_at: str = Field(default="", description="ISO 8601 UTC determination time.")
    status: Literal["PENDING", "EXPORTED", "SUPERSEDED", "DISCARDED"] = Field(
        default="PENDING", description="Decision lifecycle status."
    )
    exported_response_version: Optional[int] = Field(
        default=None, description="Response version created from this decision."
    )
    supersedes_decision_id: Optional[str] = Field(
        default=None, description="Prior decision for the same application version."
    )


class MakeReadyResponseVersion(BaseModel):
    record_key: str = Field(default="", description="Local storage key '<make_ready_id>#v<version>'.")
    make_ready_id: str = Field(default="", description="Application business ID answered.")
    application_version: int = Field(default=1, ge=1, description="Upstream version authorized or withdrawn.")
    pole_id: str = Field(default="", description="Pole answered; immutable for the business ID.")
    decision: Literal["APPROVED", "DENIED", "CONDITIONAL"] = Field(
        default="APPROVED", description="Exported determination."
    )
    conditions: Optional[str] = Field(default=None, description="Exported conditions; null means none.")
    version: int = Field(default=1, ge=1, description="Positive response version; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior response version, null on version 1."
    )
    status: Literal["COMPLETE", "CORRECTED", "WITHDRAWN"] = Field(
        default="COMPLETE", description="Response version status."
    )
    completed_at: str = Field(default="", description="ISO 8601 UTC response completion time.")


def _default_service_addresses() -> Dict[str, ServiceAddress]:
    return {
        "ADDR-1042": ServiceAddress(address_id="ADDR-1042", display_name="1420 Willow Lane"),
        "ADDR-1051": ServiceAddress(address_id="ADDR-1051", display_name="88 Mill Road"),
    }


def _default_poles() -> Dict[str, Pole]:
    return {
        "POL-4417": Pole(
            pole_id="POL-4417",
            name="Willow Lane pole 4417",
            structure_class="Class 4",
            nominal_length_m=10.7,
            loading_district="North Fork",
            existing_attachments=[
                ExistingAttachment(owner="RidgelineElectric", attachment_type="SUPPLY_CONDUCTOR", height_m=8.42),
                ExistingAttachment(owner="RidgelineElectric", attachment_type="NEUTRAL", height_m=7.9),
                ExistingAttachment(owner="NorthForkFiber", attachment_type="FIBER_STRAND", height_m=7.0),
            ],
            last_inspection_date="2025-09-18",
            replacement_required=False,
            structural_defect=False,
        ),
        "POL-4420": Pole(
            pole_id="POL-4420",
            name="Mill Road pole 4420",
            structure_class="Class 3",
            nominal_length_m=12.2,
            loading_district="North Fork",
            existing_attachments=[
                ExistingAttachment(owner="RidgelineElectric", attachment_type="SUPPLY_CONDUCTOR", height_m=8.9),
                ExistingAttachment(owner="RidgelineElectric", attachment_type="NEUTRAL", height_m=8.3),
            ],
            last_inspection_date="2025-10-02",
            replacement_required=True,
            structural_defect=False,
        ),
    }


def _default_agreement() -> JointUseAgreement:
    return JointUseAgreement(
        agreement_id="JUA-NFF-2026",
        counterparty="NorthForkFiber",
        effective_year=2026,
        permitted_attachment_types=["FIBER_STRAND"],
        survey_response_target_days=45,
    )


def _default_applications() -> Dict[str, ReceivedMakeReadyApplication]:
    return {
        "MR-2026-0003#v1": ReceivedMakeReadyApplication(
            record_key="MR-2026-0003#v1",
            make_ready_id="MR-2026-0003",
            service_address_id="ADDR-1042",
            pole_id="POL-4417",
            attachment_type="FIBER_STRAND",
            requested_height_m=7.2,
            version=1,
            supersedes_version=None,
            status="SUBMITTED",
            submitted_at="2026-04-06T13:00:00Z",
            received_at=INITIAL_TIME,
            received_seq=1,
        )
    }


class RidgelineElectricState(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="ISO 8601 UTC world clock.")
    applications: Dict[str, ReceivedMakeReadyApplication] = Field(
        default_factory=_default_applications, description="Received application versions by record_key."
    )
    poles: Dict[str, Pole] = Field(default_factory=_default_poles, description="Cooperative pole reference data.")
    service_addresses: Dict[str, ServiceAddress] = Field(
        default_factory=_default_service_addresses, description="Shared display-only address reference."
    )
    agreement: JointUseAgreement = Field(default_factory=_default_agreement, description="Joint-use agreement.")
    surveys: Dict[str, PoleSurvey] = Field(default_factory=dict, description="Pole surveys by survey_id.")
    decisions: Dict[str, MakeReadyDecision] = Field(
        default_factory=dict, description="Make-ready decisions by decision_id."
    )
    responses: Dict[str, MakeReadyResponseVersion] = Field(
        default_factory=dict, description="Exported response versions by record_key."
    )


AUTHORING_POLICY = {
    "seed": [
        "/applications",
        "/poles",
        "/service_addresses",
        "/agreement",
        "/surveys",
        "/decisions",
        "/responses",
    ],
    "advance": [],
    "protected": [
        "/applications/*/make_ready_id",
        "/applications/*/version",
        "/applications/*/submitted_at",
        "/responses/*/make_ready_id",
        "/responses/*/version",
        "/responses/*/completed_at",
    ],
    "collections": {
        "/applications": {"key": "record_key"},
        "/responses": {"key": "record_key"},
        "/surveys": {"key": "survey_id"},
        "/decisions": {"key": "decision_id"},
        "/poles": {"key": "pole_id"},
        "/service_addresses": {"key": "address_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; raises ValueError, never mutates."""
    before_apps = before.get("applications") or {}
    after_apps = after.get("applications") or {}
    after_surveys = after.get("surveys") or {}
    after_decisions = after.get("decisions") or {}
    after_responses = after.get("responses") or {}
    before_responses = before.get("responses") or {}

    for key, row in before_apps.items():
        new = after_apps.get(key)
        if new is None:
            raise ValueError(f"received application {key} cannot be removed")
        for field in APPLICATION_WIRE_FIELDS:
            if new.get(field) != row.get(field):
                raise ValueError(
                    f"application {key} field {field} was received as {row.get(field)!r} and cannot become "
                    f"{new.get(field)!r}; import a new version instead"
                )

    for key, row in before_responses.items():
        new = after_responses.get(key)
        if new is None:
            raise ValueError(f"exported response {key} cannot be removed")
        for field in RESPONSE_WIRE_FIELDS:
            if new.get(field) != row.get(field):
                raise ValueError(
                    f"exported response {key} field {field} was sent as {row.get(field)!r} and cannot become "
                    f"{new.get(field)!r}; export a new version instead"
                )

    grouped: Dict[str, List[dict]] = {}
    for row in after_apps.values():
        grouped.setdefault(row["make_ready_id"], []).append(row)
    for mid, rows in grouped.items():
        rows.sort(key=lambda item: item["version"])
        versions = [item["version"] for item in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(f"application {mid} versions {versions} must be contiguous from 1")
        for item in rows:
            expected = None if item["version"] == 1 else item["version"] - 1
            if item["supersedes_version"] != expected:
                raise ValueError(
                    f"application {mid} version {item['version']} field supersedes_version must be "
                    f"{expected!r}, got {item['supersedes_version']!r}"
                )
        first = rows[0]
        for item in rows[1:]:
            if item["service_address_id"] != first["service_address_id"] or item["pole_id"] != first["pole_id"]:
                raise ValueError(
                    f"application {mid} version {item['version']} must keep service_address_id "
                    f"{first['service_address_id']} and pole_id {first['pole_id']}; a different address or pole "
                    f"needs a producer WITHDRAWN and a new make_ready_id"
                )

    for sid, survey in after_surveys.items():
        app = after_apps.get(f"{survey['make_ready_id']}#v{survey['application_version']}")
        if app is None:
            raise ValueError(
                f"survey {sid} references application {survey['make_ready_id']} version "
                f"{survey['application_version']}, which was never received"
            )
        if survey["pole_id"] != app["pole_id"]:
            raise ValueError(
                f"survey {sid} field pole_id must be {app['pole_id']} from its application, got "
                f"{survey['pole_id']}"
            )
        prior_id = survey.get("supersedes_survey_id")
        if prior_id is not None:
            prior = after_surveys.get(prior_id)
            if prior is None:
                raise ValueError(f"survey {sid} field supersedes_survey_id {prior_id} is not a stored survey")
            if (prior["make_ready_id"], prior["application_version"]) != (
                survey["make_ready_id"],
                survey["application_version"],
            ):
                raise ValueError(
                    f"survey {sid} may only supersede a survey of the same application and version; "
                    f"{prior_id} covers {prior['make_ready_id']} version {prior['application_version']}"
                )

    pending: Dict[tuple, str] = {}
    for did, decision in after_decisions.items():
        survey = after_surveys.get(decision["survey_id"])
        if survey is None:
            raise ValueError(f"decision {did} references survey {decision['survey_id']}, which does not exist")
        if (survey["make_ready_id"], survey["application_version"], survey["pole_id"]) != (
            decision["make_ready_id"],
            decision["application_version"],
            decision["pole_id"],
        ):
            raise ValueError(
                f"decision {did} must match survey {decision['survey_id']}: make_ready_id "
                f"{survey['make_ready_id']}, application_version {survey['application_version']}, pole_id "
                f"{survey['pole_id']}"
            )
        conditions = decision.get("conditions")
        if decision["decision"] == "CONDITIONAL":
            if not (conditions or "").strip():
                raise ValueError(f"decision {did} is CONDITIONAL and needs non-empty conditions")
        elif conditions is not None:
            raise ValueError(
                f"decision {did} decision {decision['decision']} requires conditions null, got {conditions!r}"
            )
        if decision["status"] == "PENDING":
            slot = (decision["make_ready_id"], decision["application_version"])
            if slot in pending:
                raise ValueError(
                    f"decisions {pending[slot]} and {did} are both PENDING for application {slot[0]} version "
                    f"{slot[1]}; discard one before recording another"
                )
            pending[slot] = did

    rgrouped: Dict[str, List[dict]] = {}
    for row in after_responses.values():
        rgrouped.setdefault(row["make_ready_id"], []).append(row)
    for mid, rows in rgrouped.items():
        rows.sort(key=lambda item: item["version"])
        versions = [item["version"] for item in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(f"make-ready responses for {mid} versions {versions} must be contiguous from 1")
        if rows[0]["supersedes_version"] is not None:
            raise ValueError(f"make-ready response {mid} version 1 requires supersedes_version null")
        for item in rows[1:]:
            if item["supersedes_version"] != item["version"] - 1:
                raise ValueError(
                    f"make-ready response {mid} version {item['version']} field supersedes_version must be "
                    f"{item['version'] - 1}, got {item['supersedes_version']!r}"
                )
        for item in rows:
            app = after_apps.get(f"{mid}#v{item['application_version']}")
            if app is None:
                raise ValueError(
                    f"make-ready response {mid} version {item['version']} authorizes application version "
                    f"{item['application_version']}, which was never received"
                )
            if item["pole_id"] != app["pole_id"]:
                raise ValueError(
                    f"make-ready response {mid} version {item['version']} field pole_id must be "
                    f"{app['pole_id']}, got {item['pole_id']}"
                )


# -------------------------------------------------------------------- environment


class RidgelineElectric:
    """Joint-use desk of Ridgeline Electric Cooperative, the pole owner in North Fork County."""

    def __init__(self, config: dict):
        self.config = RidgelineElectricState(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time, "current_time")

    def _chicago_today(self) -> date:
        return _chicago_local(self._now()).date()

    def _address_name(self, address_id: str) -> Optional[str]:
        address = self.config.service_addresses.get(address_id)
        return address.display_name if address is not None else None

    def _applications_for(self, make_ready_id: str) -> List[ReceivedMakeReadyApplication]:
        rows = [a for a in self.config.applications.values() if a.make_ready_id == make_ready_id]
        rows.sort(key=lambda item: item.version)
        return rows

    def _current_application(self, make_ready_id: str):
        rows = self._applications_for(make_ready_id)
        return rows[-1] if rows else None

    def _responses_for(self, make_ready_id: str) -> List[MakeReadyResponseVersion]:
        rows = [r for r in self.config.responses.values() if r.make_ready_id == make_ready_id]
        rows.sort(key=lambda item: item.version)
        return rows

    def _latest_response(self, make_ready_id: str):
        rows = self._responses_for(make_ready_id)
        return rows[-1] if rows else None

    def _response_answers(self, make_ready_id: str, application_version: int) -> bool:
        latest = self._latest_response(make_ready_id)
        return (
            latest is not None
            and latest.status in ("COMPLETE", "CORRECTED")
            and latest.application_version == application_version
        )

    def _recorded_survey(self, make_ready_id: str, application_version: int):
        for survey in self.config.surveys.values():
            if (
                survey.make_ready_id == make_ready_id
                and survey.application_version == application_version
                and survey.status == "RECORDED"
            ):
                return survey
        return None

    def _response_target_date(self, submitted_at: str) -> date:
        submitted = _parse_utc(submitted_at, "submitted_at")
        return _chicago_local(submitted).date() + timedelta(
            days=self.config.agreement.survey_response_target_days
        )

    def _application_row(self, record: ReceivedMakeReadyApplication) -> dict:
        rows = self._applications_for(record.make_ready_id)
        current = rows[-1]
        is_current = record.version == current.version
        superseded_by = None
        if not is_current:
            superseded_by = next((row.version for row in rows if row.version > record.version), None)
        target = self._response_target_date(record.submitted_at)
        owed = current.status in ("SUBMITTED", "CORRECTED") and not self._response_answers(
            record.make_ready_id, current.version
        )
        return {
            "make_ready_id": record.make_ready_id,
            "service_address_id": record.service_address_id,
            "pole_id": record.pole_id,
            "attachment_type": record.attachment_type,
            "requested_height_m": record.requested_height_m,
            "version": record.version,
            "supersedes_version": record.supersedes_version,
            "status": record.status,
            "submitted_at": record.submitted_at,
            "service_address_name": self._address_name(record.service_address_id),
            "is_current": is_current,
            "superseded_by_version": superseded_by,
            "response_owed": owed,
            "response_target_date": target.isoformat(),
            "response_overdue": bool(owed and self._chicago_today() > target),
        }

    def _survey_row(self, survey: PoleSurvey) -> dict:
        current = self._current_application(survey.make_ready_id)
        is_current = (
            survey.status == "RECORDED"
            and current is not None
            and current.version == survey.application_version
            and current.status != "WITHDRAWN"
        )
        return {
            "survey_id": survey.survey_id,
            "make_ready_id": survey.make_ready_id,
            "application_version": survey.application_version,
            "pole_id": survey.pole_id,
            "survey_date": survey.survey_date,
            "surveyed_at": survey.surveyed_at,
            "surveyor": survey.surveyor,
            "measured_existing_attachment_heights_m": list(survey.measured_existing_attachment_heights_m),
            "measured_usable_height_m": survey.measured_usable_height_m,
            "requested_height_achievable": survey.requested_height_achievable,
            "loading_utilization_percent": survey.loading_utilization_percent,
            "clearance_to_supply_m": survey.clearance_to_supply_m,
            "classification": survey.classification,
            "findings": survey.findings,
            "status": survey.status,
            "supersedes_survey_id": survey.supersedes_survey_id,
            "is_current": is_current,
        }

    def _decision_is_stale(self, decision: MakeReadyDecision) -> bool:
        current = self._current_application(decision.make_ready_id)
        survey = self.config.surveys.get(decision.survey_id)
        if current is None or current.status == "WITHDRAWN":
            return True
        if current.version != decision.application_version:
            return True
        if survey is None or survey.status != "RECORDED":
            return True
        return survey.application_version != decision.application_version

    def _decision_row(self, decision: MakeReadyDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "make_ready_id": decision.make_ready_id,
            "application_version": decision.application_version,
            "pole_id": decision.pole_id,
            "survey_id": decision.survey_id,
            "decision": decision.decision,
            "conditions": decision.conditions,
            "basis": decision.basis,
            "decided_at": decision.decided_at,
            "status": decision.status,
            "exported_response_version": decision.exported_response_version,
            "supersedes_decision_id": decision.supersedes_decision_id,
            "is_stale": decision.status == "PENDING" and self._decision_is_stale(decision),
        }

    def _response_wire(self, record: MakeReadyResponseVersion) -> dict:
        return {
            "make_ready_id": record.make_ready_id,
            "application_version": record.application_version,
            "pole_id": record.pole_id,
            "decision": record.decision,
            "conditions": record.conditions,
            "version": record.version,
            "supersedes_version": record.supersedes_version,
            "status": record.status,
            "completed_at": record.completed_at,
        }

    def _response_row(self, record: MakeReadyResponseVersion) -> dict:
        latest = self._latest_response(record.make_ready_id)
        current = self._current_application(record.make_ready_id)
        is_current = latest is not None and latest.version == record.version
        if not is_current:
            reason = "superseded"
        elif record.status == "WITHDRAWN":
            reason = "response_withdrawn"
        elif record.decision == "DENIED":
            reason = "decision_denied"
        elif current is None:
            reason = "not_current"
        elif current.status == "WITHDRAWN":
            reason = "application_withdrawn"
        elif current.version != record.application_version:
            reason = "application_version_changed"
        elif record.status not in ("COMPLETE", "CORRECTED"):
            reason = "not_current"
        else:
            reason = None
        row = self._response_wire(record)
        row["is_current"] = is_current
        row["current_for_activation"] = reason is None
        row["activation_block_reason"] = reason
        return row

    def _validate_decision_evidence(self, decision: str, conditions: Optional[str],
                                    survey: PoleSurvey, pole: Pole) -> None:
        adverse = []
        if not survey.requested_height_achievable:
            adverse.append("requested height is not achievable")
        if survey.loading_utilization_percent > LOADING_LIMIT_PERCENT:
            adverse.append(
                f"loading utilization {survey.loading_utilization_percent}% exceeds {LOADING_LIMIT_PERCENT}%"
            )
        if survey.clearance_to_supply_m < COMMUNICATIONS_SAFETY_CLEARANCE_M:
            adverse.append(
                f"clearance {survey.clearance_to_supply_m} m is below {COMMUNICATIONS_SAFETY_CLEARANCE_M} m"
            )
        text = conditions.strip() if isinstance(conditions, str) else ""
        if decision == "APPROVED":
            if conditions is not None:
                raise _Refusal(
                    "conditions_not_allowed",
                    "conditions must be null for an APPROVED determination; the response carries none",
                    "conditions",
                )
            blockers = list(adverse)
            if pole.replacement_required:
                blockers.append(f"pole {pole.pole_id} requires replacement")
            if pole.structural_defect:
                blockers.append(f"pole {pole.pole_id} has a structural defect")
            if blockers:
                raise _Refusal(
                    "decision_contradicts_evidence",
                    f"APPROVED is not supported by survey {survey.survey_id} on {pole.pole_id}: "
                    + "; ".join(blockers),
                    "decision",
                )
        elif decision == "CONDITIONAL":
            if not text:
                raise _Refusal(
                    "conditions_required",
                    "a CONDITIONAL determination requires non-empty conditions text",
                    "conditions",
                )
            if pole.replacement_required or pole.structural_defect:
                raise _Refusal(
                    "decision_contradicts_evidence",
                    f"pole {pole.pole_id} requires replacement or has a structural defect; record DENIED",
                    "decision",
                )
            if not adverse:
                raise _Refusal(
                    "decision_contradicts_evidence",
                    f"CONDITIONAL requires an adverse survey finding; survey {survey.survey_id} meets every "
                    f"approval criterion, so record APPROVED",
                    "decision",
                )
        else:
            if conditions is not None:
                raise _Refusal(
                    "conditions_not_allowed",
                    "conditions must be null for a DENIED determination; retain the reasons in basis",
                    "conditions",
                )
            if not adverse and not pole.replacement_required and not pole.structural_defect:
                raise _Refusal(
                    "decision_contradicts_evidence",
                    f"DENIED requires an adverse survey finding, replacement_required or structural_defect; "
                    f"survey {survey.survey_id} on {pole.pole_id} shows none",
                    "decision",
                )

    # ------------------------------------------------------------ import (receive)

    @tool
    def import_make_ready_application(
        self,
        make_ready_id: str,
        service_address_id: str,
        pole_id: str,
        attachment_type: str,
        requested_height_m: float,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"],
        submitted_at: str,
    ) -> dict:
        """Receive one version of NorthForkFiber's make-ready application wire.

        Every version is stored verbatim; the highest version is current regardless of timestamp and
        lower versions stay as history. A wrong service address or pole needs a producer WITHDRAWN
        and a new make_ready_id, so those two fields cannot change across versions.

        Args:
            make_ready_id: Application business ID stable across versions, e.g. 'MR-2026-0004'.
            service_address_id: Shared service-address ID from the wire; fixed for the business ID.
            pole_id: Cooperative pole ID 'POL-4417' or 'POL-4420'; fixed for the business ID.
            attachment_type: Attachment type; the joint-use agreement permits FIBER_STRAND.
            requested_height_m: Requested attachment height in decimal meters, stored unrounded.
            version: Positive application version; version 1 is the original request.
            supersedes_version: null for version 1, otherwise the immediately prior version.
            status: SUBMITTED, CORRECTED or WITHDRAWN.
            submitted_at: Source submission time, ISO 8601 UTC, not later than current_time.

        Returns:
            The stored wire record plus service_address_name, is_current, superseded_by_version,
            response_owed, response_target_date and response_overdue; a receipt, not an approval.
            An exact duplicate version is refused with success=false and error.code.
        """
        try:
            return self._import_make_ready_application(
                make_ready_id,
                service_address_id,
                pole_id,
                attachment_type,
                requested_height_m,
                version,
                supersedes_version,
                status,
                submitted_at,
            )
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)

    def _import_make_ready_application(self, make_ready_id, service_address_id, pole_id, attachment_type,
                                       requested_height_m, version, supersedes_version, status,
                                       submitted_at) -> dict:
        mid = _require_str(make_ready_id, "make_ready_id")
        address = _require_str(service_address_id, "service_address_id")
        pole = _require_str(pole_id, "pole_id")
        kind = _require_str(attachment_type, "attachment_type")
        height = _require_number(requested_height_m, "requested_height_m")
        if height <= 0:
            raise _Refusal(
                "invalid_requested_height_m", "requested_height_m must be greater than 0 meters",
                "requested_height_m",
            )
        ver = _require_int(version, "version")
        if ver < 1:
            raise _Refusal("invalid_version", "version must be a positive integer", "version")
        prior = None if supersedes_version is None else _require_int(supersedes_version, "supersedes_version")
        if prior is not None and prior < 1:
            raise _Refusal("invalid_version", "supersedes_version must be a positive integer", "supersedes_version")
        state = _require_choice(status, "status", APPLICATION_STATUSES)
        submitted = _require_str(submitted_at, "submitted_at")
        submitted_dt = _parse_utc(submitted, "submitted_at")
        if submitted_dt > self._now():
            raise _Refusal(
                "submitted_at_after_current_time",
                f"submitted_at {submitted} is later than current_time {self.config.current_time}",
                "submitted_at",
            )
        if pole not in self.config.poles:
            raise _Refusal(
                "unknown_pole_id",
                f"pole_id {pole} is not a pole RidgelineElectric owns; known poles are "
                + ", ".join(sorted(self.config.poles)),
                "pole_id",
            )
        permitted = self.config.agreement.permitted_attachment_types
        if kind not in permitted:
            raise _Refusal(
                "attachment_type_not_permitted",
                f"attachment_type {kind} is not permitted by agreement "
                f"{self.config.agreement.agreement_id}; permitted types are " + ", ".join(permitted),
                "attachment_type",
            )
        if ver == 1:
            if prior is not None:
                raise _Refusal(
                    "invalid_supersedes_version",
                    "version 1 is the original application and requires supersedes_version null",
                    "supersedes_version",
                )
        else:
            if prior != ver - 1:
                raise _Refusal(
                    "invalid_supersedes_version",
                    f"version {ver} must set supersedes_version {ver - 1}, the immediately prior version",
                    "supersedes_version",
                )
            if f"{mid}#v{prior}" not in self.config.applications:
                raise _Refusal(
                    "unknown_supersedes_version",
                    f"version {ver} of {mid} supersedes version {prior}, which has not been received",
                    "supersedes_version",
                )
        key = f"{mid}#v{ver}"
        if key in self.config.applications:
            raise _Refusal(
                "duplicate_version",
                f"Application version already received: {mid} version {ver}",
                "version",
            )
        first = self.config.applications.get(f"{mid}#v1")
        if first is not None:
            if first.service_address_id != address:
                raise _Refusal(
                    "fixed_field_changed",
                    f"service_address_id is fixed at {first.service_address_id} for {mid}; a wrong address needs "
                    f"a producer WITHDRAWN and a new make_ready_id",
                    "service_address_id",
                )
            if first.pole_id != pole:
                raise _Refusal(
                    "fixed_field_changed",
                    f"pole_id is fixed at {first.pole_id} for {mid}; a wrong pole needs a producer WITHDRAWN "
                    f"and a new make_ready_id",
                    "pole_id",
                )
        received_seq = max([row.received_seq for row in self.config.applications.values()] + [0]) + 1
        record = ReceivedMakeReadyApplication(
            record_key=key,
            make_ready_id=mid,
            service_address_id=address,
            pole_id=pole,
            attachment_type=kind,
            requested_height_m=height,
            version=ver,
            supersedes_version=prior,
            status=state,
            submitted_at=submitted,
            received_at=self.config.current_time,
            received_seq=received_seq,
        )
        self.config.applications[key] = record
        return self._application_row(record)

    # -------------------------------------------------------------- application read

    @tool
    def list_make_ready_applications(
        self,
        make_ready_id: Optional[str] = None,
        pole_id: Optional[str] = None,
        current_only: bool = False,
        status: Optional[Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"]] = None,
    ) -> dict:
        """List received make-ready application versions with their contractual response flags.

        Rows are ordered by make_ready_id then version. response_owed is true while the current
        version is SUBMITTED or CORRECTED and no current COMPLETE/CORRECTED response authorizes it;
        response_target_date is the America/Chicago date of that row's submitted_at plus the
        agreement's 45-day target, and response_overdue compares it with today's Chicago date.

        Args:
            make_ready_id: Optional business ID; when supplied, its full version history is returned.
            pole_id: Optional pole ID filter, such as 'POL-4417'.
            current_only: When true, keep only the highest version of each business ID.
            status: Optional version status filter: SUBMITTED, CORRECTED or WITHDRAWN.

        Returns:
            {'applications': [...]} where each row carries all nine wire fields plus
            service_address_name, is_current, superseded_by_version, response_owed,
            response_target_date and response_overdue. No pagination in this scope.
        """
        try:
            flag = _require_bool(current_only, "current_only") if current_only is not None else False
            wanted_status = None
            if status is not None:
                wanted_status = _require_choice(status, "status", APPLICATION_STATUSES)
            wanted_id = None if make_ready_id is None else _require_str(make_ready_id, "make_ready_id")
            wanted_pole = None if pole_id is None else _require_str(pole_id, "pole_id")
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)
        records = sorted(
            self.config.applications.values(), key=lambda item: (item.make_ready_id, item.version)
        )
        current_versions = {
            mid: rows[-1].version
            for mid, rows in ((m, self._applications_for(m)) for m in {r.make_ready_id for r in records})
            if rows
        }
        rows = []
        for record in records:
            if wanted_id is not None and record.make_ready_id != wanted_id:
                continue
            if wanted_pole is not None and record.pole_id != wanted_pole:
                continue
            if wanted_status is not None and record.status != wanted_status:
                continue
            if flag and current_versions.get(record.make_ready_id) != record.version:
                continue
            rows.append(self._application_row(record))
        return {"applications": rows}

    # --------------------------------------------------------------------- surveys

    @tool
    def record_pole_survey(
        self,
        make_ready_id: str,
        application_version: int,
        surveyed_at: str,
        surveyor: str,
        measured_existing_attachment_heights_m: list,
        measured_usable_height_m: float,
        requested_height_achievable: bool,
        loading_utilization_percent: float,
        clearance_to_supply_m: float,
        classification: Literal["SIMPLE", "COMPLEX"],
        findings: str,
        supersedes_survey_id: Optional[str] = None,
    ) -> dict:
        """Record field pole-survey evidence for the current application version.

        The survey binds to that exact application version and derives the pole from it, so the
        caller cannot retarget a different pole. surveyed_at must be at or after the version's
        submitted_at and not later than current_time, and must be false-achievable when the measured
        usable height is below the requested height.

        Args:
            make_ready_id: Application business ID whose current version is being surveyed.
            application_version: Exact current version being surveyed; must equal the highest version.
            surveyed_at: ISO 8601 UTC field-survey time; the Chicago date becomes survey_date.
            surveyor: Surveyor or crew name.
            measured_existing_attachment_heights_m: List of measured existing attachment heights.
            measured_usable_height_m: Measured usable attachment height in decimal meters.
            requested_height_achievable: Whether the application's requested height is achievable.
            loading_utilization_percent: Evaluated NESC load utilization; 100.0 is the approval limit.
            clearance_to_supply_m: Vertical clearance to the lowest supply conductor; 1.016 m minimum.
            classification: Make-ready classification SIMPLE or COMPLEX.
            findings: Survey evidence text; keep specific denial reasons here.
            supersedes_survey_id: Prior RECORDED survey of the same version being corrected; omit for
                an original survey. A version with an exported response cannot be re-surveyed.

        Returns:
            The survey record including survey_id and is_current; cite survey_id when recording the
            decision. Refusals leave the state unchanged and carry error.code.
        """
        try:
            return self._record_pole_survey(
                make_ready_id,
                application_version,
                surveyed_at,
                surveyor,
                measured_existing_attachment_heights_m,
                measured_usable_height_m,
                requested_height_achievable,
                loading_utilization_percent,
                clearance_to_supply_m,
                classification,
                findings,
                supersedes_survey_id,
            )
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)

    def _record_pole_survey(self, make_ready_id, application_version, surveyed_at, surveyor,
                            measured_existing_attachment_heights_m, measured_usable_height_m,
                            requested_height_achievable, loading_utilization_percent,
                            clearance_to_supply_m, classification, findings,
                            supersedes_survey_id) -> dict:
        mid = _require_str(make_ready_id, "make_ready_id")
        ver = _require_int(application_version, "application_version")
        current = self._current_application(mid)
        if current is None:
            raise _Refusal(
                "unknown_make_ready_id",
                f"no make-ready application {mid} has been imported",
                "make_ready_id",
            )
        if current.status == "WITHDRAWN":
            raise _Refusal(
                "application_withdrawn",
                f"current version {current.version} of {mid} is WITHDRAWN; it cannot be surveyed",
                "make_ready_id",
            )
        if ver != current.version:
            raise _Refusal(
                "application_version_not_current",
                f"{mid} current version is {current.version}; version {ver} cannot be surveyed",
                "application_version",
            )
        surveyed = _require_str(surveyed_at, "surveyed_at")
        surveyed_dt = _parse_utc(surveyed, "surveyed_at")
        submitted_dt = _parse_utc(current.submitted_at, "submitted_at")
        if surveyed_dt < submitted_dt:
            raise _Refusal(
                "surveyed_at_before_submission",
                f"surveyed_at {surveyed} is earlier than the submission {current.submitted_at} of {mid} "
                f"version {ver}",
                "surveyed_at",
            )
        if surveyed_dt > self._now():
            raise _Refusal(
                "surveyed_at_after_current_time",
                f"surveyed_at {surveyed} is later than current_time {self.config.current_time}",
                "surveyed_at",
            )
        who = _require_str(surveyor, "surveyor")
        height_list = _require_number_list(measured_existing_attachment_heights_m,
                                           "measured_existing_attachment_heights_m")
        usable = _require_number(measured_usable_height_m, "measured_usable_height_m")
        if usable <= 0:
            raise _Refusal(
                "invalid_measured_usable_height_m",
                "measured_usable_height_m must be greater than 0 meters",
                "measured_usable_height_m",
            )
        achievable = _require_bool(requested_height_achievable, "requested_height_achievable")
        if usable < current.requested_height_m and achievable:
            raise _Refusal(
                "requested_height_inconsistent",
                f"measured_usable_height_m {usable} is below the requested {current.requested_height_m} m of "
                f"{mid} version {ver}, so requested_height_achievable must be false",
                "requested_height_achievable",
            )
        loading = _require_number(loading_utilization_percent, "loading_utilization_percent")
        if loading < 0:
            raise _Refusal(
                "invalid_loading_utilization_percent",
                "loading_utilization_percent must not be negative",
                "loading_utilization_percent",
            )
        clearance = _require_number(clearance_to_supply_m, "clearance_to_supply_m")
        kind = _require_choice(classification, "classification", ("SIMPLE", "COMPLEX"))
        notes = _require_str(findings, "findings")
        prior_id = None
        if supersedes_survey_id is not None:
            prior_id = _require_str(supersedes_survey_id, "supersedes_survey_id")

        recorded = self._recorded_survey(mid, ver)
        if prior_id is None:
            if recorded is not None:
                raise _Refusal(
                    "survey_exists",
                    f"survey {recorded.survey_id} is already RECORDED for {mid} version {ver}; pass "
                    f"supersedes_survey_id to correct it",
                    "supersedes_survey_id",
                )
        else:
            prior = self.config.surveys.get(prior_id)
            if prior is None:
                raise _Refusal(
                    "unknown_survey_id", f"survey {prior_id} does not exist", "supersedes_survey_id"
                )
            if prior.status != "RECORDED":
                raise _Refusal(
                    "survey_not_recorded",
                    f"survey {prior_id} is {prior.status}; only a RECORDED survey can be superseded",
                    "supersedes_survey_id",
                )
            if prior.make_ready_id != mid or prior.application_version != ver:
                raise _Refusal(
                    "survey_scope_mismatch",
                    f"survey {prior_id} covers {prior.make_ready_id} version {prior.application_version}, not "
                    f"{mid} version {ver}",
                    "supersedes_survey_id",
                )
            if self._response_answers(mid, ver):
                raise _Refusal(
                    "response_already_exported",
                    f"a current COMPLETE or CORRECTED response already authorizes {mid} version {ver}; "
                    f"withdraw it before re-surveying",
                    "supersedes_survey_id",
                )

        survey_id = _next_sequence_id(list(self.config.surveys), "SUR-")
        survey = PoleSurvey(
            survey_id=survey_id,
            make_ready_id=mid,
            application_version=ver,
            pole_id=current.pole_id,
            survey_date=_chicago_local(surveyed_dt).date().isoformat(),
            surveyed_at=surveyed,
            surveyor=who,
            measured_existing_attachment_heights_m=height_list,
            measured_usable_height_m=usable,
            requested_height_achievable=achievable,
            loading_utilization_percent=loading,
            clearance_to_supply_m=clearance,
            classification=kind,
            findings=notes,
            status="RECORDED",
            supersedes_survey_id=prior_id,
        )
        superseded = None
        if prior_id is not None:
            superseded = self.config.surveys[prior_id].model_copy(update={"status": "SUPERSEDED"})
        row = self._survey_row(survey)
        if superseded is not None:
            self.config.surveys[prior_id] = superseded
        self.config.surveys[survey_id] = survey
        return row

    @tool
    def list_pole_surveys(
        self,
        make_ready_id: Optional[str] = None,
        application_version: Optional[int] = None,
        status: Optional[Literal["RECORDED", "SUPERSEDED"]] = None,
    ) -> dict:
        """List pole surveys with currentness, supplying survey_id for a make-ready decision.

        Rows are ordered by make_ready_id, application_version then survey_id. A survey is current
        only while it is RECORDED for the application's current, non-withdrawn version.

        Args:
            make_ready_id: Optional application business ID filter.
            application_version: Optional upstream application-version filter.
            status: Optional survey status filter: RECORDED or SUPERSEDED.

        Returns:
            {'surveys': [...]} where each row carries the survey_id, application version and pole,
            all measured evidence, findings, status, supersedes_survey_id and is_current.
        """
        try:
            wanted_id = None if make_ready_id is None else _require_str(make_ready_id, "make_ready_id")
            wanted_version = None
            if application_version is not None:
                wanted_version = _require_int(application_version, "application_version")
            wanted_status = None
            if status is not None:
                wanted_status = _require_choice(status, "status", ("RECORDED", "SUPERSEDED"))
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)
        records = sorted(
            self.config.surveys.values(),
            key=lambda item: (item.make_ready_id, item.application_version, item.survey_id),
        )
        rows = []
        for survey in records:
            if wanted_id is not None and survey.make_ready_id != wanted_id:
                continue
            if wanted_version is not None and survey.application_version != wanted_version:
                continue
            if wanted_status is not None and survey.status != wanted_status:
                continue
            rows.append(self._survey_row(survey))
        return {"surveys": rows}

    # ------------------------------------------------------------------- decisions

    @tool
    def record_make_ready_decision(
        self,
        make_ready_id: str,
        survey_id: str,
        decision: Literal["APPROVED", "DENIED", "CONDITIONAL"],
        conditions: Optional[str],
        basis: str,
        decided_at: str,
    ) -> dict:
        """Record an APPROVED, DENIED or CONDITIONAL determination on a surveyed current version.

        The determination must agree with the survey and pole evidence: APPROVED needs the requested
        height achievable, loading at or below 100 percent, clearance at or above 1.016 m and no
        replacement or defect; CONDITIONAL needs non-empty conditions plus an adverse finding and no
        replacement or defect; DENIED needs conditions null plus an adverse finding, replacement or
        defect. Only one PENDING determination may exist per application version.

        Args:
            make_ready_id: Application business ID being decided.
            survey_id: RECORDED survey of that application's current version.
            decision: APPROVED, DENIED or CONDITIONAL.
            conditions: Conditions text; must be null for APPROVED and DENIED and non-empty for
                CONDITIONAL, which is the only place an adjusted attachment height can be expressed.
            basis: Evidence and reasons; a denial's specific reasons are retained here.
            decided_at: ISO 8601 UTC determination time, at or after the survey and not later.

        Returns:
            The PENDING decision record with decision_id, derived pole and application version,
            exported_response_version null, supersedes_decision_id and is_stale false.
        """
        try:
            return self._record_make_ready_decision(
                make_ready_id, survey_id, decision, conditions, basis, decided_at
            )
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)

    def _record_make_ready_decision(self, make_ready_id, survey_id, decision, conditions, basis,
                                    decided_at) -> dict:
        mid = _require_str(make_ready_id, "make_ready_id")
        sid = _require_str(survey_id, "survey_id")
        kind = _require_choice(decision, "decision", DECISIONS)
        if conditions is not None and not isinstance(conditions, str):
            raise _Refusal("invalid_text", "conditions must be a string or null", "conditions")
        basis_text = _require_str(basis, "basis")
        decided = _require_str(decided_at, "decided_at")
        decided_dt = _parse_utc(decided, "decided_at")
        survey = self.config.surveys.get(sid)
        if survey is None:
            raise _Refusal("unknown_survey_id", f"survey {sid} does not exist", "survey_id")
        if survey.make_ready_id != mid:
            raise _Refusal(
                "survey_scope_mismatch",
                f"survey {sid} covers application {survey.make_ready_id}, not {mid}",
                "survey_id",
            )
        current = self._current_application(mid)
        if current is None:
            raise _Refusal(
                "unknown_make_ready_id", f"no make-ready application {mid} has been imported", "make_ready_id"
            )
        if current.status == "WITHDRAWN":
            raise _Refusal(
                "application_withdrawn",
                f"current version {current.version} of {mid} is WITHDRAWN, so no determination can be recorded",
                "make_ready_id",
            )
        if survey.application_version != current.version:
            raise _Refusal(
                "survey_stale",
                f"survey {sid} covers version {survey.application_version} but {mid} current version is "
                f"{current.version}; record a new survey first",
                "survey_id",
            )
        if survey.status != "RECORDED":
            raise _Refusal(
                "survey_not_recorded",
                f"survey {sid} is {survey.status}; record a new survey before deciding",
                "survey_id",
            )
        if survey.pole_id != current.pole_id:
            raise _Refusal(
                "survey_scope_mismatch",
                f"survey {sid} covers pole {survey.pole_id} but application {mid} is for {current.pole_id}",
                "survey_id",
            )
        if decided_dt < _parse_utc(survey.surveyed_at, "surveyed_at"):
            raise _Refusal(
                "decided_at_before_survey",
                f"decided_at {decided} is earlier than survey {sid} taken at {survey.surveyed_at}",
                "decided_at",
            )
        if decided_dt > self._now():
            raise _Refusal(
                "decided_at_after_current_time",
                f"decided_at {decided} is later than current_time {self.config.current_time}",
                "decided_at",
            )
        for existing in self.config.decisions.values():
            if (
                existing.make_ready_id == mid
                and existing.application_version == current.version
                and existing.status == "PENDING"
            ):
                raise _Refusal(
                    "pending_decision_exists",
                    f"decision {existing.decision_id} is already PENDING for {mid} version {current.version}; "
                    f"amend or discard it",
                    "make_ready_id",
                )
        pole = self.config.poles.get(survey.pole_id)
        if pole is None:
            raise _Refusal(
                "unknown_pole_id", f"pole {survey.pole_id} is not owned by RidgelineElectric", "make_ready_id"
            )
        self._validate_decision_evidence(kind, conditions, survey, pole)
        siblings = [
            item
            for item in self.config.decisions.values()
            if item.make_ready_id == mid and item.application_version == current.version
        ]
        siblings.sort(key=lambda item: item.decision_id)
        decision_id = _next_sequence_id(list(self.config.decisions), "DEC-")
        record = MakeReadyDecision(
            decision_id=decision_id,
            make_ready_id=mid,
            application_version=current.version,
            pole_id=current.pole_id,
            survey_id=sid,
            decision=kind,
            conditions=conditions if kind == "CONDITIONAL" else None,
            basis=basis_text,
            decided_at=decided,
            status="PENDING",
            exported_response_version=None,
            supersedes_decision_id=siblings[-1].decision_id if siblings else None,
        )
        row = self._decision_row(record)
        self.config.decisions[decision_id] = record
        return row

    @tool
    def amend_make_ready_decision(
        self,
        decision_id: str,
        decision: Optional[Literal["APPROVED", "DENIED", "CONDITIONAL"]] = None,
        conditions: Optional[str] = None,
        basis: Optional[str] = None,
        decided_at: Optional[str] = None,
    ) -> dict:
        """Correct an unexported PENDING determination before it reaches the wire.

        Omitted arguments keep their stored value. Conditions text may only be carried by a
        CONDITIONAL determination, so switching to APPROVED or DENIED clears conditions to null and
        supplying conditions text for such a determination is refused. The amended determination is
        re-checked against the same survey and pole evidence.

        Args:
            decision_id: PENDING decision ID to amend.
            decision: Replacement determination APPROVED, DENIED or CONDITIONAL; omit to keep.
            conditions: Replacement conditions text for a CONDITIONAL determination; omit to keep.
            basis: Replacement evidence and reasons text; omit to keep.
            decided_at: Corrected ISO 8601 UTC determination time, at or after the survey and not later
                than current_time; omit to keep.

        Returns:
            The updated PENDING decision record with is_stale false. Stale, exported, superseded or
            discarded decisions are refused with error.code and no write.
        """
        try:
            return self._amend_make_ready_decision(decision_id, decision, conditions, basis, decided_at)
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)

    def _amend_make_ready_decision(self, decision_id, decision, conditions, basis, decided_at) -> dict:
        did = _require_str(decision_id, "decision_id")
        record = self.config.decisions.get(did)
        if record is None:
            raise _Refusal("unknown_decision_id", f"decision {did} does not exist", "decision_id")
        if record.status != "PENDING":
            raise _Refusal(
                "decision_not_pending",
                f"decision {did} is {record.status}; only a PENDING decision can be amended",
                "decision_id",
            )
        if decision is None and conditions is None and basis is None and decided_at is None:
            raise _Refusal(
                "no_changes",
                "supply at least one of decision, conditions, basis or decided_at",
                "decision_id",
            )
        if conditions is not None and not isinstance(conditions, str):
            raise _Refusal("invalid_text", "conditions must be a string or null", "conditions")
        new_decision = record.decision if decision is None else _require_choice(decision, "decision", DECISIONS)
        if new_decision == "CONDITIONAL":
            if conditions is not None:
                new_conditions = _require_str(conditions, "conditions")
            else:
                new_conditions = record.conditions
        else:
            if conditions is not None and conditions.strip():
                raise _Refusal(
                    "conditions_not_allowed",
                    f"conditions must be null for a {new_decision} determination",
                    "conditions",
                )
            new_conditions = None
        new_basis = record.basis if basis is None else _require_str(basis, "basis")
        new_decided = record.decided_at
        if decided_at is not None:
            new_decided = _require_str(decided_at, "decided_at")
        survey = self.config.surveys.get(record.survey_id)
        if survey is None:
            raise _Refusal(
                "unknown_survey_id", f"survey {record.survey_id} no longer exists", "decision_id"
            )
        current = self._current_application(record.make_ready_id)
        if current is None or current.status == "WITHDRAWN" or current.version != record.application_version:
            raise _Refusal(
                "decision_stale",
                f"decision {did} no longer matches the current application version; discard it and record a "
                f"new determination",
                "decision_id",
            )
        if survey.status != "RECORDED" or survey.application_version != record.application_version:
            raise _Refusal(
                "decision_stale",
                f"survey {record.survey_id} is no longer RECORDED for version {record.application_version}; "
                f"record a new survey before deciding",
                "decision_id",
            )
        decided_dt = _parse_utc(new_decided, "decided_at")
        if decided_dt < _parse_utc(survey.surveyed_at, "surveyed_at"):
            raise _Refusal(
                "decided_at_before_survey",
                f"decided_at {new_decided} is earlier than survey {survey.survey_id} taken at "
                f"{survey.surveyed_at}",
                "decided_at",
            )
        if decided_dt > self._now():
            raise _Refusal(
                "decided_at_after_current_time",
                f"decided_at {new_decided} is later than current_time {self.config.current_time}",
                "decided_at",
            )
        pole = self.config.poles.get(survey.pole_id)
        if pole is None:
            raise _Refusal("unknown_pole_id", f"pole {survey.pole_id} is not owned by RidgelineElectric", "decision_id")
        self._validate_decision_evidence(new_decision, new_conditions, survey, pole)
        updated = record.model_copy(
            update={
                "decision": new_decision,
                "conditions": new_conditions,
                "basis": new_basis,
                "decided_at": new_decided,
            }
        )
        row = self._decision_row(updated)
        self.config.decisions[did] = updated
        return row

    @tool
    def discard_make_ready_decision(self, decision_id: str) -> dict:
        """Discard an unexported PENDING determination so it is never exported.

        An exported determination cannot be discarded; retire its wire effect with
        export_make_ready_response action WITHDRAW instead.

        Args:
            decision_id: PENDING decision ID to discard.

        Returns:
            {'decision_id': ..., 'status': 'DISCARDED'}. A decision that is not PENDING is refused
            with error.code and no write.
        """
        try:
            did = _require_str(decision_id, "decision_id")
            record = self.config.decisions.get(did)
            if record is None:
                raise _Refusal("unknown_decision_id", f"decision {did} does not exist", "decision_id")
            if record.status != "PENDING":
                raise _Refusal(
                    "decision_not_pending",
                    f"decision {did} is {record.status}; only a PENDING decision can be discarded",
                    "decision_id",
                )
            self.config.decisions[did] = record.model_copy(update={"status": "DISCARDED"})
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)
        return {"decision_id": did, "status": "DISCARDED"}

    @tool
    def list_make_ready_decisions(
        self,
        make_ready_id: Optional[str] = None,
        status: Optional[Literal["PENDING", "EXPORTED", "SUPERSEDED", "DISCARDED"]] = None,
    ) -> dict:
        """List determinations with staleness, showing which ones already went out on the wire.

        Rows are ordered by make_ready_id, application_version then decision_id. is_stale is true only
        for a PENDING determination whose application version is no longer current or whose
        application is withdrawn or whose survey is no longer RECORDED for that version.

        Args:
            make_ready_id: Optional application business ID filter.
            status: Optional decision status filter: PENDING, EXPORTED, SUPERSEDED or DISCARDED.

        Returns:
            {'decisions': [...]} where each row carries decision_id, application version and pole,
            survey_id, the determination, conditions, basis, decided_at, status,
            exported_response_version, supersedes_decision_id and is_stale.
        """
        try:
            wanted_id = None if make_ready_id is None else _require_str(make_ready_id, "make_ready_id")
            wanted_status = None
            if status is not None:
                wanted_status = _require_choice(
                    status, "status", ("PENDING", "EXPORTED", "SUPERSEDED", "DISCARDED")
                )
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)
        records = sorted(
            self.config.decisions.values(),
            key=lambda item: (item.make_ready_id, item.application_version, item.decision_id),
        )
        rows = []
        for record in records:
            if wanted_id is not None and record.make_ready_id != wanted_id:
                continue
            if wanted_status is not None and record.status != wanted_status:
                continue
            rows.append(self._decision_row(record))
        return {"decisions": rows}

    # ------------------------------------------------------------------- responses

    @tool
    def export_make_ready_response(
        self,
        make_ready_id: str,
        action: Literal["ISSUE", "CORRECT", "WITHDRAW", "REPLACE"],
        completed_at: Optional[str] = None,
    ) -> dict:
        """Emit the next version of the make-ready response wire to NorthForkFiber.

        ISSUE creates version 1 COMPLETE from a PENDING determination on the current application
        version; CORRECT re-sends changed decision or conditions for the same application version as a
        higher CORRECTED version and preserves completed_at; WITHDRAW retires the current response with
        a higher WITHDRAWN version carrying its full prior values; REPLACE follows a withdrawal with a
        new COMPLETE version and a fresh completed_at. A changed upstream application version requires
        WITHDRAW then REPLACE.

        Args:
            make_ready_id: Application business ID answered.
            action: ISSUE, CORRECT, WITHDRAW or REPLACE.
            completed_at: ISO 8601 UTC response completion time, required for ISSUE and REPLACE, at or
                after the application's submitted_at and the survey's surveyed_at and not later than
                current_time; omit it for CORRECT and WITHDRAW.

        Returns:
            The nine wire keys only: make_ready_id, application_version, pole_id, decision, conditions,
            version, supersedes_version, status and completed_at. Refusals write nothing and leave
            determination statuses unchanged.
        """
        try:
            return self._export_make_ready_response(make_ready_id, action, completed_at)
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)

    def _export_make_ready_response(self, make_ready_id, action, completed_at) -> dict:
        mid = _require_str(make_ready_id, "make_ready_id")
        kind = _require_choice(action, "action", RESPONSE_ACTIONS)
        completed = None if completed_at is None else _require_str(completed_at, "completed_at")
        current = self._current_application(mid)
        if current is None:
            raise _Refusal(
                "unknown_make_ready_id", f"no make-ready application {mid} has been imported", "make_ready_id"
            )
        latest = self._latest_response(mid)
        if kind in ("ISSUE", "REPLACE"):
            if completed is None:
                raise _Refusal(
                    "completed_at_required", f"action {kind} requires completed_at", "completed_at"
                )
            completed_dt = _parse_utc(completed, "completed_at")
            if completed_dt > self._now():
                raise _Refusal(
                    "completed_at_after_current_time",
                    f"completed_at {completed} is later than current_time {self.config.current_time}",
                    "completed_at",
                )
        else:
            if completed is not None:
                raise _Refusal(
                    "completed_at_not_allowed",
                    f"action {kind} preserves the existing completed_at; omit completed_at",
                    "completed_at",
                )
            completed_dt = None

        if kind == "ISSUE":
            if latest is not None:
                raise _Refusal(
                    "response_exists",
                    f"{mid} already has response version {latest.version}; use CORRECT, WITHDRAW or REPLACE",
                    "action",
                )
        elif kind == "CORRECT":
            if latest is None:
                raise _Refusal(
                    "response_missing", f"{mid} has no response to correct; use ISSUE", "action"
                )
            if latest.status == "WITHDRAWN":
                raise _Refusal(
                    "response_withdrawn",
                    f"{mid} current response version {latest.version} is WITHDRAWN; use REPLACE",
                    "action",
                )
        elif kind == "WITHDRAW":
            if latest is None:
                raise _Refusal(
                    "response_missing", f"{mid} has no response to withdraw; use ISSUE", "action"
                )
            if latest.status == "WITHDRAWN":
                raise _Refusal(
                    "response_already_withdrawn",
                    f"{mid} current response version {latest.version} is already WITHDRAWN",
                    "action",
                )
        else:
            if latest is None or latest.status != "WITHDRAWN":
                raise _Refusal(
                    "response_not_withdrawn",
                    f"REPLACE requires a current WITHDRAWN response for {mid}",
                    "action",
                )

        decision = None
        survey = None
        if kind in ("ISSUE", "CORRECT", "REPLACE"):
            if current.status == "WITHDRAWN":
                raise _Refusal(
                    "application_withdrawn",
                    f"current application version {current.version} of {mid} is WITHDRAWN and cannot be answered",
                    "make_ready_id",
                )
            if kind == "CORRECT" and current.version != latest.application_version:
                raise _Refusal(
                    "application_version_changed",
                    f"response version {latest.version} answers application version "
                    f"{latest.application_version} but {mid} is now version {current.version}; use WITHDRAW "
                    f"then REPLACE",
                    "action",
                )
            pending = [
                item
                for item in self.config.decisions.values()
                if item.make_ready_id == mid
                and item.application_version == current.version
                and item.status == "PENDING"
            ]
            pending.sort(key=lambda item: item.decision_id)
            if not pending:
                raise _Refusal(
                    "decision_missing",
                    f"no PENDING determination exists for {mid} version {current.version}; record a decision "
                    f"first",
                    "make_ready_id",
                )
            decision = pending[0]
            survey = self.config.surveys.get(decision.survey_id)
            if (
                survey is None
                or survey.status != "RECORDED"
                or survey.application_version != current.version
            ):
                raise _Refusal(
                    "decision_stale",
                    f"determination {decision.decision_id} rests on a survey that is not RECORDED for "
                    f"{mid} version {current.version}; discard it, re-survey and record a new determination",
                    "make_ready_id",
                )
            if kind != "CORRECT":
                submitted_dt = _parse_utc(current.submitted_at, "submitted_at")
                if completed_dt < submitted_dt:
                    raise _Refusal(
                        "completed_at_before_submission",
                        f"completed_at {completed} is earlier than application {mid} version "
                        f"{current.version} submitted_at {current.submitted_at}",
                        "completed_at",
                    )
                if completed_dt < _parse_utc(survey.surveyed_at, "surveyed_at"):
                    raise _Refusal(
                        "completed_at_before_survey",
                        f"completed_at {completed} is earlier than survey {survey.survey_id} taken at "
                        f"{survey.surveyed_at}",
                        "completed_at",
                    )

        version = (latest.version if latest is not None else 0) + 1
        key = f"{mid}#v{version}"
        if key in self.config.responses:
            raise _Refusal(
                "response_version_conflict",
                f"response version {version} already exists for {mid}",
                "action",
            )
        if kind == "ISSUE":
            record = MakeReadyResponseVersion(
                record_key=key,
                make_ready_id=mid,
                application_version=current.version,
                pole_id=current.pole_id,
                decision=decision.decision,
                conditions=decision.conditions,
                version=version,
                supersedes_version=None,
                status="COMPLETE",
                completed_at=completed,
            )
        elif kind == "CORRECT":
            record = MakeReadyResponseVersion(
                record_key=key,
                make_ready_id=mid,
                application_version=latest.application_version,
                pole_id=latest.pole_id,
                decision=decision.decision,
                conditions=decision.conditions,
                version=version,
                supersedes_version=latest.version,
                status="CORRECTED",
                completed_at=latest.completed_at,
            )
        elif kind == "WITHDRAW":
            record = MakeReadyResponseVersion(
                record_key=key,
                make_ready_id=mid,
                application_version=latest.application_version,
                pole_id=latest.pole_id,
                decision=latest.decision,
                conditions=latest.conditions,
                version=version,
                supersedes_version=latest.version,
                status="WITHDRAWN",
                completed_at=latest.completed_at,
            )
        else:
            record = MakeReadyResponseVersion(
                record_key=key,
                make_ready_id=mid,
                application_version=current.version,
                pole_id=current.pole_id,
                decision=decision.decision,
                conditions=decision.conditions,
                version=version,
                supersedes_version=latest.version,
                status="COMPLETE",
                completed_at=completed,
            )

        updates: Dict[str, MakeReadyDecision] = {}
        if decision is not None:
            for item in self.config.decisions.values():
                if item.make_ready_id != mid:
                    continue
                if item.decision_id == decision.decision_id:
                    updates[item.decision_id] = item.model_copy(
                        update={"status": "EXPORTED", "exported_response_version": version}
                    )
                elif item.status == "EXPORTED":
                    updates[item.decision_id] = item.model_copy(update={"status": "SUPERSEDED"})
        wire = self._response_wire(record)
        for decision_id, updated in updates.items():
            self.config.decisions[decision_id] = updated
        self.config.responses[key] = record
        return wire

    @tool
    def list_make_ready_responses(
        self,
        make_ready_id: Optional[str] = None,
        current_only: bool = False,
        decision: Optional[Literal["APPROVED", "DENIED", "CONDITIONAL"]] = None,
        status: Optional[Literal["COMPLETE", "CORRECTED", "WITHDRAWN"]] = None,
    ) -> dict:
        """List exported response versions with the activation flags NorthForkFiber reads.

        Rows are ordered by make_ready_id then version. current_for_activation is true only for the
        current version that is COMPLETE or CORRECTED with an APPROVED or CONDITIONAL determination and
        whose application_version is the current, non-withdrawn application version.

        Args:
            make_ready_id: Optional business ID; when supplied, its full response history is returned.
            current_only: When true, keep only the highest response version per business ID.
            decision: Optional determination filter: APPROVED, DENIED or CONDITIONAL.
            status: Optional response status filter: COMPLETE, CORRECTED or WITHDRAWN.

        Returns:
            {'responses': [...]} where each row carries all nine wire fields plus is_current,
            current_for_activation and activation_block_reason (one of superseded, response_withdrawn,
            decision_denied, application_version_changed, application_withdrawn, not_current, or null).
        """
        try:
            wanted_id = None if make_ready_id is None else _require_str(make_ready_id, "make_ready_id")
            flag = _require_bool(current_only, "current_only") if current_only is not None else False
            wanted_decision = None
            if decision is not None:
                wanted_decision = _require_choice(decision, "decision", DECISIONS)
            wanted_status = None
            if status is not None:
                wanted_status = _require_choice(status, "status", ("COMPLETE", "CORRECTED", "WITHDRAWN"))
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)
        records = sorted(
            self.config.responses.values(), key=lambda item: (item.make_ready_id, item.version)
        )
        rows = []
        for record in records:
            if wanted_id is not None and record.make_ready_id != wanted_id:
                continue
            if wanted_decision is not None and record.decision != wanted_decision:
                continue
            if wanted_status is not None and record.status != wanted_status:
                continue
            row = self._response_row(record)
            if flag and not row["is_current"]:
                continue
            rows.append(row)
        return {"responses": rows}

    # ----------------------------------------------------------------- references

    @tool
    def list_poles(self, pole_id: Optional[str] = None) -> dict:
        """List RidgelineElectric's pole reference data for surveying and justifying a decision.

        Args:
            pole_id: Optional pole ID filter, such as 'POL-4417'; an unknown ID yields an empty list.

        Returns:
            {'poles': [...]} where each pole row carries pole_id, name, structure_class,
            nominal_length_m, loading_district, existing_attachments (owner, attachment_type, height_m),
            last_inspection_date, replacement_required and structural_defect.
        """
        try:
            wanted = None if pole_id is None else _require_str(pole_id, "pole_id")
        except _Refusal as exc:
            return _refusal(exc.code, exc.message, exc.field)
        rows = []
        for pole in sorted(self.config.poles.values(), key=lambda item: item.pole_id):
            if wanted is not None and pole.pole_id != wanted:
                continue
            rows.append(
                {
                    "pole_id": pole.pole_id,
                    "name": pole.name,
                    "structure_class": pole.structure_class,
                    "nominal_length_m": pole.nominal_length_m,
                    "loading_district": pole.loading_district,
                    "existing_attachments": [
                        {
                            "owner": attachment.owner,
                            "attachment_type": attachment.attachment_type,
                            "height_m": attachment.height_m,
                        }
                        for attachment in pole.existing_attachments
                    ],
                    "last_inspection_date": pole.last_inspection_date,
                    "replacement_required": pole.replacement_required,
                    "structural_defect": pole.structural_defect,
                }
            )
        return {"poles": rows}

    @tool
    def get_joint_use_agreement(self) -> dict:
        """Read the joint-use agreement that governs application intake and response targets.

        Returns:
            The singleton agreement with agreement_id, counterparty, effective_year,
            permitted_attachment_types and survey_response_target_days (45), the contractual window
            after which an owed response is flagged overdue.
        """
        agreement = self.config.agreement
        return {
            "agreement_id": agreement.agreement_id,
            "counterparty": agreement.counterparty,
            "effective_year": agreement.effective_year,
            "permitted_attachment_types": list(agreement.permitted_attachment_types),
            "survey_response_target_days": agreement.survey_response_target_days,
        }


DATABASE_SCHEMA = [
    ExistingAttachment,
    ServiceAddress,
    JointUseAgreement,
    Pole,
    ReceivedMakeReadyApplication,
    PoleSurvey,
    MakeReadyDecision,
    MakeReadyResponseVersion,
    RidgelineElectricState,
]

TOOL_CLASS = RidgelineElectric
